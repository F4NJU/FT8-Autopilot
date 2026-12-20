"""An isolated, illustrative station, without a backend, network or saved settings."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from wsjtx_autopilot.special_calls import SpecialCallActivity, SpecialCallSnapshot

from .viewmodels import ActivityRow, SessionQsoMapPoint, StatusView


def populate(window) -> None:
    window.setWindowTitle("FT8 AutoPilot · Démonstration hors connexion")
    window.connection.setText("DÉMO  ·  Hors ligne")
    window.arm_button.setEnabled(False)
    window.arm_button.setToolTip("Émission désactivée en démonstration")
    for button in (*window._profile_control_buttons, window.update_button,
                   window.feedback_button, window.hunt_panel.refresh_button, window.hunt_panel.hunt_button):
        button.setEnabled(False)
    window._show_status(StatusView("14.074000 MHz", "FT8", "-", "RX", "JN29"))
    window._show_adaptive({
        "ap1_available": True, "state": "NORMAL", "current_band": "20m", "next_band": "17m",
        "current_tx_first": False, "opportunities": {
            "viable_count": 8, "quiet_elapsed_seconds": 47, "quiet_remaining_seconds": 133,
        },
        "antenna_safety": {"level": "ok"},
        "ftx1": {"radio_model": "FTX-1", "connected": True, "power_watts": 10, "alc": 0.21, "swr": 1.2,
                 "swr_protection": "numeric", "current_tx_audio_attenuation": 118, "saved_tx_audio_attenuation": 118},
    })
    now = datetime.now(timezone.utc)
    now = now.replace(second=now.second // 15 * 15, microsecond=0)
    samples = (
        (-8, 427, "CQ DL3ABC JO62"), (-16, 1870, "IK2XYZ PA1AB RR73"), (-6, 1341, "CQ DX JA1XYZ PM95"),
        (3, 953, "F4NJU EA5ABC IM98"), (-14, 1112, "CQ OH2ABC KP20"), (-3, 2300, "CQ G4XYZ IO91"),
        (-18, 600, "K1ABC F5XYZ -14"), (-9, 2015, "CQ SP3ABC JO81"), (-11, 2586, "HB9XYZ IZ2ABC 73"),
        (1, 299, "CQ ON4XYZ JO20"), (-17, 1460, "CQ DX ZL2ABC RE78"), (-6, 1756, "CQ OE3XYZ JN88"),
        (-21, 790, "PA2ABC W1XYZ R-11"), (-7, 2670, "CQ CT1ABC IN50"), (-13, 1189, "G0XYZ OE1ABC RR73"),
        (4, 516, "CQ F6ABC JN18"), (-9, 1675, "CQ DL1XYZ JO31"), (-19, 2150, "CQ PY2ABC GG66"),
        (-8, 680, "CQ EA3XYZ JN11"), (-12, 1435, "CQ DX W2ABC FN31"), (-4, 1910, "CQ HB9ABC JN47"),
        (-10, 2840, "CQ LX1XYZ JN39"), (-3, 875, "CQ G3ABC IO92"), (-2, 2410, "CQ F5ABC JN05"),
    )
    for index, (snr, df, message) in reversed(list(enumerate(samples))):
        when = now - timedelta(seconds=15 * (index // 12))
        window._add_activity(ActivityRow(when, snr, df, "FT8", message, False, (), ""))
    # Keep the sample frame visible while exploring the other tabs.
    window.decode_scale.expiry.stop()
    stations = (("TM8RAD", "France"), ("DL100FT", "Allemagne"), ("EG8DX", "Espagne"),
                ("PA75ABC", "Pays-Bas"), ("GB0FT", "Angleterre"), ("II2DX", "Italie"))
    calls = []
    for i, (call, country) in enumerate(stations):
        when = now - timedelta(minutes=i * 3)
        band = ("20m", "17m", "40m")[i % 3]
        window._add_rare_mqtt_spot(SimpleNamespace(callsign=call, band=band, observed_at=when))
        calls.append(SpecialCallActivity.from_json({
            "callsign": call, "country": country, "bands": [band], "active_hours_utc": [when.hour],
            "last_ft8_seen": when.isoformat(), "path_score": 82 - i * 7, "evidence": ["Données simulées"],
        }))
    hunt = window.hunt_panel
    hunt.set_snapshot(SpecialCallSnapshot(now, tuple(calls)))
    hunt.status.setText("Démonstration · Indicatifs et horaires simulés")
    hunt.details.setText("La chasse est désactivée en démonstration.")
    hunt.filter_country.currentIndexChanged.connect(lambda: hunt.hunt_button.setEnabled(False))
    hunt.hunt_button.setEnabled(False)
    for i, (call, grid) in enumerate((("JA1XYZ", "PM95"), ("W2ABC", "FN31"), ("F5ABC", "JN05"))):
        window._add_session_qso_map_point(SessionQsoMapPoint(now - timedelta(minutes=12 - i * 5), call, grid, "20m", "FT8"))
    window._show_session_diagnostics({
        "candidates_selected": 7, "replies_sent": 5, "qso_completed": 3, "reply_success_percent": 60,
        "candidates_refused": 2, "stations_busy": 1,
        "recent": ["DL3ABC · En attente du prochain cycle", "F5ABC · QSO journalisé", "W2ABC · QSO journalisé"],
    })
    window._update_reply_mode_summary()
    window.statusBar().showMessage("Démonstration hors connexion  ·  Données simulées  ·  Commandes radio désactivées")
