"""Batch optimizations must preserve eligibility, tie ordering and CQ vetoes."""
import logging
from dataclasses import replace
from datetime import timedelta
from itertools import pairwise
from random import Random
from unittest.mock import patch

import pytest
from test_candidate_window import engine, event
from test_runtime import NOW, decode, status

from wsjtx_autopilot.config import AppConfig
from wsjtx_autopilot.engine.cq_cycle import CqCycle, audio_channel, best_channel
from wsjtx_autopilot.engine.decision import DecisionEngine
from wsjtx_autopilot.engine.dx_hunt import DEFAULT_ORDER
from wsjtx_autopilot.engine.models import CooldownKind
from wsjtx_autopilot.engine.scoring import CandidateScorer, ScoringPreferences


@pytest.mark.parametrize("strategy", ["score", "signal", "distance"])
def test_cq_batch_ranks_once_at_close_using_latest_priorities(strategy, caplog):
    caplog.set_level(logging.INFO)
    scorer = CandidateScorer(ScoringPreferences(selection_strategy=strategy, local_grid="JN29"))
    app = DecisionEngine(AppConfig(candidate_collection_seconds=0), scorer=scorer)
    app.dx.configure(True, "JA1XYZ", DEFAULT_ORDER)
    with patch.object(app, "_selection_key", wraps=app._selection_key) as rank:
        for i in range(26):
            app.observe(event(f"CQ K1AA{chr(65+i)} FN31", observed_at=NOW), NOW)
        app.observe(event("CQ JA1XYZ PM95", observed_at=NOW), NOW)
        assert rank.call_count == 0
        app.toggle_priority("K1AAC")
        assert app.decide(NOW).station == "K1AAC"
        assert rank.call_count == 27


def test_preemption_log_uses_remaining_cqs_after_withdrawal(caplog):
    caplog.set_level(logging.INFO)
    app = engine()
    app.observe(event("CQ K1ABC FN31", snr=1, observed_at=NOW), NOW)
    app.observe(event("CQ DL1ABC JO40", snr=-10, observed_at=NOW), NOW)
    assert app.note_station_working_other(event("ON4ABC K1ABC -12", observed_at=NOW))
    app.observe(event("F4NJU JA1XYZ PM95", observed_at=NOW), NOW)
    assert "candidate preempted old=DL1ABC type=CQ new=JA1XYZ" in caplog.text
    assert app.decide(NOW + timedelta(seconds=1)).station == "JA1XYZ"


def test_delayed_candidate_expires_before_duplicate_marker_at_strict_boundary():
    app = engine(stale_decode_seconds=5)
    app.observe(event("CQ DL1ABC JO40", observed_at=NOW), NOW)
    delayed = event("CQ JA1XYZ PM95", observed_at=NOW - timedelta(seconds=4), identity="late")
    app.observe(delayed, NOW)
    app._prune(NOW + timedelta(seconds=1))
    assert set(app._candidates) == {"DL1ABC", "JA1XYZ"}
    app._prune(NOW + timedelta(seconds=1, microseconds=1))
    assert set(app._candidates) == {"DL1ABC"}
    fresh = NOW + timedelta(seconds=5)
    assert app.observe(replace(delayed, observed_at=fresh), fresh) is None
    assert app.last_observation.reason == "duplicate decode"
    assert app.observe(replace(delayed, observed_at=fresh), fresh + timedelta(microseconds=1))
    assert set(app._candidates) == {"JA1XYZ"}


def test_cooldown_refresh_preserves_earliest_deadline_and_expires_at_equality():
    app = engine()
    for call, delay in (("DL1ABC", 15), ("JA1XYZ", 5), ("JA1XYZ", 20), ("ON4XYZ", 10)):
        app._set_station_cooldown(call, NOW, delay, CooldownKind.REMOTE_BUSY_OTHER_QSO, "test")
    app._prune(NOW + timedelta(seconds=5))
    assert len(app._cooldowns) == 3
    app._prune(NOW + timedelta(seconds=10))
    assert set(app._cooldowns) == {"DL1ABC", "JA1XYZ"}
    app._prune(NOW + timedelta(seconds=20))
    assert not app._cooldowns


def test_cq_history_pruned_once_per_burst_without_losing_vetoes():
    cycle = CqCycle()
    cycle.update_status(status(""), NOW)
    packet = decode("CQ K1ABC FN31", -10, 500)
    with patch.object(cycle, "prune", wraps=cycle.prune) as prune:
        for i in range(60):
            cycle.listen(replace(packet, delta_frequency=500+i, low_confidence=i % 2 == 0),
                         NOW + timedelta(seconds=12, milliseconds=i))
        assert prune.call_count == 1
        even, odd = cycle.occupancy(NOW.timestamp() + 12.5)
        assert even == set(range(500, 560))
        assert odd == set(range(500, 560, 2))
        cycle.listen(replace(packet, delta_frequency=900), NOW + timedelta(seconds=13))
        assert prune.call_count == 2
        cycle.listen(replace(packet, delta_frequency=950), NOW + timedelta(seconds=12))
        assert prune.call_count == 3


def test_cq_prunes_again_when_extra_history_ends_in_the_same_second():
    cycle = CqCycle()
    cycle.update_status(status(""), NOW)
    packet = decode("CQ K1ABC FN31", -10, 500)
    cycle.listen(packet, NOW + timedelta(seconds=10))
    cycle.attempts = cycle.series_limit
    cycle.next_at = int(NOW.timestamp()) + 135
    now = NOW + timedelta(seconds=132)
    late = replace(packet, decode_time=(NOW + timedelta(seconds=120)).time(), delta_frequency=900)
    cycle.listen(late, now)
    assert set(cycle.heard) == {500, 900}
    cycle.answered()
    cycle.listen(replace(late, delta_frequency=950), now + timedelta(milliseconds=50))
    assert set(cycle.heard) == {900, 950}
    assert int(NOW.timestamp()) not in cycle.periods


def test_best_channel_matches_full_distance_calculation_including_ties():
    rng = Random(31)
    samples = [set(), {1500}, {400, 600, 2400, 2600}, {400, 1200, 1800, 2600}, {5, 4000}]
    samples.extend(set(rng.sample(range(1, 4000), count)) for count in range(1, 80))
    for tones in samples:
        def distance(tone):
            return min((abs(tone - other) for other in tones), default=3000)

        centers = [(a + b) // 2 for a, b in pairwise(sorted(tones))]
        options = [500, 2500] + [tone for tone in centers if 500 <= tone <= 2500]
        best = max(options, key=lambda tone: (distance(tone), -abs(1500 - tone)))
        assert best_channel(tones) == (distance(best), best)
        for current in (499, 500, 1300, 2500, 2501):
            for search, keep in ((False, False), (True, False), (True, True)):
                expected = best if search and distance(best) >= 90 else None
                if 500 <= current <= 2500 and distance(current) >= (90 if search and keep else 150):
                    expected = current
                assert audio_channel(tones, current, search, keep=keep) == expected


@pytest.mark.parametrize("parity", [0, 1])
def test_diagnostics_reuse_only_the_selected_sequence_margin(parity):
    cycle = CqCycle()
    cycle.update_status(status(""), NOW)
    cycle.next_at = int(NOW.timestamp()) + 15 * parity
    packet = decode("CQ K1ABC FN31", -10, 500)
    cycle.listen(packet, NOW + timedelta(seconds=12))
    next_slot = NOW + timedelta(seconds=15)
    cycle.listen(replace(packet, delta_frequency=1500, decode_time=next_slot.time()),
                 next_slot + timedelta(seconds=12))
    with patch("wsjtx_autopilot.engine.cq_cycle.best_channel", wraps=best_channel) as best:
        report = cycle.diagnostics(next_slot + timedelta(seconds=12), True)
        assert report["margins"] == (2000, 1000)
        assert report["margin"] == report["margins"][parity]
        assert best.call_count == 2
