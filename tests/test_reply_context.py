"""Memory-only regressions for replies during and after a dial change."""
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_cq_cycle import ENDPOINT, NOW, commands, populate, radio
from test_hunt import target
from test_runtime import decode, status

TX = {4, 24, 26}


def ready(mode):
    app, wire = radio(mode=mode)
    populate(app, "K1ABC ON4ABC -08")
    wire.sent.clear()
    return app, wire


@pytest.mark.parametrize("mode", ["off", "cq", "mix", "alternate"])
def test_current_dial_exclusion_cannot_be_bypassed_without_profiles(mode):
    app, wire = radio(mode=mode)
    app._swr_excluded_bands.add("20m")
    assert not app.arm_control()
    assert not app.control.armed and "ROS" in app.arm_failure
    assert "20m" in app._swr_excluded_bands and not TX.intersection(commands(wire))


@pytest.mark.parametrize("mode", ["off", "cq", "mix", "alternate"])
def test_manual_move_to_excluded_band_blocks_direct_reply(mode):
    app, wire = ready(mode)
    app._swr_excluded_bands.add("40m")
    app.handle(replace(status(""), dial_frequency=7_074_000, decoding=False), NOW, ENDPOINT)
    app.handle(decode("F4NJU S51DD -10", -10, 1700), NOW + timedelta(milliseconds=50), ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=1))
    assert not TX.intersection(commands(wire))
    assert "40m" in app._swr_excluded_bands
    assert not app.control.armed


@pytest.mark.parametrize("mode", ["off", "cq", "alternate", "mix"])
def test_excluded_origin_can_still_leave_for_explicit_safe_start(mode):
    app, wire = radio(mode=mode)
    app._swr_excluded_bands.add("20m")
    assert app.arm_control("40m")
    app.handle(replace(status(""), decoding=False), NOW - timedelta(seconds=64), ENDPOINT)
    assert app.control.armed and app.control.profile_pending
    app.handle(replace(status(""), dial_frequency=7_074_000, decoding=False), NOW - timedelta(seconds=63), ENDPOINT)
    assert app.control.armed and not app.control.profile_pending
    assert app._swr_excluded_bands == {"20m"} and not TX.intersection(commands(wire))


@pytest.mark.parametrize("mode,text,new_dial", [
    ("off", "CQ EA7CTA IM66", 14_090_000), ("off", "F4NJU S51DD -10", 14_090_000),
    ("off", "CQ EA7CTA IM66", 7_074_000), ("mix", "CQ EA7CTA IM66", 7_074_000),
    ("cq", "F4NJU S51DD -10", 7_074_000),
])
def test_old_candidate_does_not_follow_manual_qsy(mode, text, new_dial):
    app, wire = ready(mode)
    app.handle(decode(text, -10, 1700), NOW, ENDPOINT)
    assert app.engine.collecting
    app.handle(replace(status(""), dial_frequency=new_dial, decoding=False), NOW + timedelta(milliseconds=50), ENDPOINT)
    app.handle(None, NOW + timedelta(milliseconds=600))
    assert 4 not in commands(wire) and not app.engine.collecting
    assert app.control.armed


@pytest.mark.parametrize("mode", ["cq", "mix", "alternate"])
def test_direct_reply_in_cq_modes_rechecks_cat_before_sending(mode):
    app, wire = ready(mode)
    app.ftx1_band_drive = SimpleNamespace(cat=SimpleNamespace(read_frequency=lambda: 14_090_000))
    app.handle(decode("F4NJU S51DD -10", -10, 1700), NOW, ENDPOINT)
    app.handle(None, NOW + timedelta(milliseconds=600))
    assert not TX.intersection(commands(wire))
    assert not app.control.armed


@pytest.mark.parametrize("mode", ["off", "cq", "mix", "alternate"])
@pytest.mark.parametrize("mismatch", ["mode", "instance", "endpoint"])
def test_decode_outside_active_ft8_session_cannot_trigger_reply(mode, mismatch):
    app, wire = ready(mode)
    old = decode("F4NJU S51DD -10", -10, 1700)
    if mismatch == "mode":
        old = replace(old, mode="+")
    if mismatch == "instance":
        old = replace(old, header=replace(old.header, instance_id="other"))
    source = ("127.0.0.1", 9999) if mismatch == "endpoint" else ENDPOINT
    # Outside the scheduled CQ slot, only a Reply could trigger a transmission.
    app.handle(old, NOW + timedelta(seconds=2), source)
    app.handle(None, NOW + timedelta(seconds=2.6))
    assert not TX.intersection(commands(wire))
    assert not app.engine.collecting
    assert "session" in app.decode_feedback[0]


@pytest.mark.parametrize("mode", ["off", "cq", "mix", "alternate"])
def test_new_local_direct_on_confirmed_dial_still_works(mode):
    app, wire = ready(mode)
    app.ftx1_band_drive = SimpleNamespace(cat=SimpleNamespace(read_frequency=lambda: 7_074_000))
    app.handle(replace(status(""), dial_frequency=7_074_000, decoding=False), NOW, ENDPOINT)
    app.handle(decode("F4NJU S51DD -10", -10, 1700), NOW + timedelta(milliseconds=50), ENDPOINT)
    app.handle(None, NOW + timedelta(milliseconds=600))
    assert app.control.armed and commands(wire).count(4) == 1
    assert 26 not in commands(wire)


@pytest.mark.parametrize("block", ["none", "settling", "attenuation", "excluded"])
def test_rare_station_fast_path_obeys_reply_holds(block):
    app, wire = ready("off")
    app.config = replace(app.config, allowed_auto_hop_bands=("20m",))
    app.set_reply_rare_targets((target("TM85VGC", "20m"),))
    app.set_remote_hunt_enabled(True)
    if block == "settling":
        app._band_resume_at = NOW + timedelta(seconds=10)
    if block == "attenuation":
        app.pending_tx_audio_attenuation = 64
    if block == "excluded":
        app._swr_excluded_bands.add("20m")
    app.handle(decode("K1ABC TM85VGC -08", -10, 1550), NOW, ENDPOINT)
    assert commands(wire).count(4) == int(block == "none")


@pytest.mark.parametrize("failure", [OSError, ValueError, OverflowError])
def test_dial_readback_failure_cancels_cq_mode_reply(failure):
    app, wire = ready("cq")

    def failed_read():
        raise failure()

    app.ftx1_band_drive = SimpleNamespace(cat=SimpleNamespace(read_frequency=failed_read))
    app.handle(decode("F4NJU S51DD -10", -10, 1700), NOW, ENDPOINT)
    app.handle(None, NOW + timedelta(milliseconds=600))
    assert not app.control.armed and not TX.intersection(commands(wire))


def test_ordinary_replies_keep_secondary_dial_when_it_is_current():
    app, wire = ready("off")
    app.handle(replace(status(""), dial_frequency=14_090_000, decoding=False), NOW, ENDPOINT)
    app.handle(decode("CQ EA7CTA IM66", -10, 900), NOW + timedelta(milliseconds=100), ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=1))
    assert app.control.armed and commands(wire).count(4) == 1


def test_unchanged_status_keeps_current_collection():
    app, wire = ready("off")
    app.handle(decode("CQ EA7CTA IM66", -10, 900), NOW, ENDPOINT)
    app.handle(replace(status(""), decoding=False), NOW + timedelta(milliseconds=100), ENDPOINT)
    app.handle(None, NOW + timedelta(seconds=1))
    assert app.control.armed and commands(wire).count(4) == 1
