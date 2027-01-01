"""Radio panel tests using synthetic snapshots with no backend or visible window."""

import pytest
from PySide6.QtWidgets import QApplication

from wsjtx_autopilot.gui.main_window import MainWindow
from wsjtx_autopilot.tx_diagnostics import TxDiagnosis

DETAILS = "PO 42.1/65 W · ALC max. 0.21"


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    window = MainWindow(preview=True)
    try:
        yield window
    finally:
        window.close()
        app.processEvents()


def show_state(panel, **values):
    radio = dict(connected=True, relearning=0, protective_progress=0, low_progress=0, low_required=3)
    radio.update(values)
    panel._show_adaptive(dict(panel._last_adaptive, current_band="20m", ftx1=radio))


@pytest.mark.parametrize(("count", "required", "message"), [
    (1, 2, "Départ protégé · nouvelle mesure attendue · {}"),
    (1, 3, "Puissance basse · observation 1/3 · {}"),
    (2, 3, "Puissance basse · observation 2/3 · {}"),
])
def test_low_power_count_appears_once_without_losing_measurements(panel, count, required, message):
    show_state(panel, low_progress=count, low_required=required, tx_diagnosis=TxDiagnosis(message, DETAILS, False))
    for language, label, last in (("fr", "Puissance basse", "Dernier TX"), ("en", "Low power", "Last TX")):
        panel.language.choose(language)
        assert panel.radio_warning.text() == f"ALC · 20m · {label} {count}/{required}"
        assert panel.ftx1_status.text().endswith(f"{last} · {DETAILS}")


@pytest.mark.parametrize(("values", "fr", "en"), [
    ({"protective_progress": 2}, "Départ protégé 2/3", "Protected start 2/3"),
    ({"relearning": 1}, "TX dans la cible 1/3", "TX in range 1/3"),
    ({"alc_target_min_watts": 55.25}, "Minimum visé 55.25 W", "Minimum target 55.25 W"),
    ({"alc_target_min_watts": None}, "En attente de mesures", "Waiting for readings"),
])
def test_profile_progress_and_zero_state(panel, values, fr, en):
    show_state(panel, **values)
    for language, label in (("fr", fr), ("en", en)):
        panel.language.choose(language)
        assert panel.radio_warning.text().endswith("20m · " + label)
        assert "0/3" not in panel.radio_warning.text()


def test_alerts_and_ordinary_low_power_diagnosis_survive(panel):
    warning = TxDiagnosis("Saturation ALC prolongée · {}", DETAILS, True)
    show_state(panel, low_progress=1, tx_diagnosis=warning)
    assert "Saturation ALC prolongée" in panel.radio_warning.text()
    show_state(panel, relearning=None, profile_warning=True, current_tx_audio_attenuation=60,
               tx_diagnosis=TxDiagnosis("Puissance basse · observation 1/3 · {}", DETAILS, False))
    assert "Écart d’ATT" in panel.radio_warning.text()
    assert "Puissance basse · observation 1/3" in panel.ftx1_status.text()
    show_state(panel, relearning=None, increase_blocked=True)
    assert "Hausse audio bloquée" in panel.radio_warning.text()


@pytest.mark.parametrize("radio", [None, {"connected": True, "increase_blocked": True}])
def test_watchdog_rx_notice_is_visible_with_or_without_hamlib(panel, radio):
    state = dict(panel._last_adaptive, current_band="20m", ftx1=radio, watchdog_rx_change=(14_074_000, 14_073_500))
    panel._show_adaptive(state)
    for language, label in (("fr", "RX après watchdog"), ("en", "RX after watchdog")):
        panel.language.choose(language)
        text = panel.radio_warning.text()
        assert f"{label} · 14.074000 → 14.073500 MHz (-500 Hz)" in text
        if radio:
            assert "ALC" in text
    panel._show_adaptive(dict(state, watchdog_rx_change=None))
    assert "watchdog" not in panel.radio_warning.text()


@pytest.mark.parametrize(("reason", "fr", "en"), [
    ("dial", "ATT 60 provisoire · Réapprentissage suspendu · Fréquence attendue 14.074000 MHz",
     "Provisional ATT 60 · Relearning paused · Expected frequency 14.074000 MHz"),
    ("waiting", "ATT 60 provisoire · Vérification RX/AP1 en attente",
     "Provisional ATT 60 · Waiting for RX/AP1 confirmation"),
    ("unverified", "ATT 60 provisoire · Reprise non confirmée · Hausse bloquée · Vérifier AP1",
     "Provisional ATT 60 · Resume unconfirmed · Drive increase blocked · Check AP1"),
    ("disarmed", "Dernière ATT 60 provisoire · Désarmé", "Last provisional ATT 60 · Disarmed"),
])
def test_provisional_audio_supersedes_profile_alerts_and_old_low_count(panel, reason, fr, en):
    show_state(panel, relearning=None, paused_audio=(reason, 60, 14_074_000), current_tx_audio_attenuation=60,
               profile_warning=True, increase_blocked=True,
               tx_diagnosis=TxDiagnosis("Puissance basse · observation 2/3 · {}", DETAILS, False))
    for language, text in (("fr", fr), ("en", en)):
        panel.language.choose(language)
        assert panel.radio_warning.text() == text
        assert DETAILS in panel.ftx1_status.text()
        assert "2/3" not in panel.ftx1_status.text()


def test_lost_provisional_tracking_restores_real_attenuation_alerts(panel):
    show_state(panel, relearning=None, paused_audio=("disarmed", 60, 14_074_000), profile_warning=True)
    assert "Désarmé" in panel.radio_warning.text()
    show_state(panel, relearning=None, paused_audio=None, profile_warning=True, current_tx_audio_attenuation=61)
    assert "Écart d’ATT" in panel.radio_warning.text()
    assert "provisoire" not in panel.radio_warning.text()
    show_state(panel, relearning=None, paused_audio=None, increase_blocked=True)
    assert "Hausse audio bloquée" in panel.radio_warning.text()


def test_paused_audio_and_watchdog_change_clear_independently(panel):
    radio = dict(paused_audio=("dial", 60, 14_074_000), current_tx_audio_attenuation=60)
    state = dict(panel._last_adaptive, current_band="20m", ftx1=radio, watchdog_rx_change=(14_074_000, 14_073_500))
    panel._show_adaptive(state)
    assert "RX après watchdog · 14.074000 → 14.073500 MHz (-500 Hz)" in panel.radio_warning.text()
    assert "Fréquence attendue 14.074000 MHz" in panel.radio_warning.text()
    panel._show_adaptive(dict(state, ftx1=dict(radio, paused_audio=None)))
    assert "watchdog" in panel.radio_warning.text() and "provisoire" not in panel.radio_warning.text()
    panel._show_adaptive(dict(state, watchdog_rx_change=None))
    assert "provisoire" in panel.radio_warning.text() and "watchdog" not in panel.radio_warning.text()
