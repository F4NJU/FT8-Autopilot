"""Optional Wavelog/LoTW, special-call, space-weather and PSK Reporter panels."""

from __future__ import annotations

import sqlite3
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone

from wsjtx_autopilot.config import AppPaths
from wsjtx_autopilot.special_calls import SpecialCallCatalog
from wsjtx_autopilot.special_calls.public_dx import combine
from wsjtx_autopilot.worked.bands import BandResolver

from .dx import DxPoller, Notes
from .hunt import PskReporterMqttPoller, SpaceWeatherPoller, SpecialCallPoller, WavelogLotwPoller


class IntegrationPanelMixin:
    def _change_dx(self, mode):
        panel = self.dx_panel
        if mode == "start":
            new = deepcopy(self._settings)
            new.dx_targets = panel.targets.text()
            new.dx_order = panel.order.currentData()
            try:
                if not self._preview:
                    self._store.save(new)
            except OSError:
                self.statusBar().showMessage(self.language("Sauvegarde des priorités impossible."), 6000)
                return False
            self._settings = new
            panel.load(new)
            if panel.state != "loading":
                self._refresh_dx()
        self._dx_retry.stop()
        panel.set_mode(mode)
        self._update_reply_mode_summary()
        self.dx_mode_requested.emit(mode, self._settings.dx_targets, self._settings.dx_order)
        if self._pskreporter_mqtt:
            self._pskreporter_mqtt.dx_enabled = panel.running
        if not self._preview:
            self._reconcile_reply_pollers(self._settings)
        return True

    def _refresh_dx_if_used(self):
        if self.dx_panel.running or self.dx_panel.currentIndex() in (2, 3) or self.dx_panel.log is not None:
            self._refresh_dx()

    def _refresh_dx(self):
        panel = self.dx_panel
        if self._dx_poller is not None or self._preview or self.logbooks.closing:
            return
        if not self._settings.wavelog_api_url or not self._settings.wavelog_api_token:
            panel.state = "missing"
            panel.render()
            return
        panel.state = "loading"
        panel.feedback.setProperty("editError", False)
        panel.render()
        self._dx_poller = DxPoller(deepcopy(self._settings))
        self._dx_poller.finished.connect(self._dx_done)
        self._dx_poller.finished.connect(self._dx_poller.deleteLater)
        self._dx_poller.start()

    def _dx_done(self):
        poller, self._dx_poller = self._dx_poller, None
        if self.logbooks.closing:
            return
        s = self._settings
        if any(getattr(poller.settings, k) != getattr(s, k) for k in (
                "local_callsign", "wavelog_api_url", "wavelog_api_token", "autolog_wave_profile", "cty_dat_path")):
            self._refresh_dx_if_used()
            return
        log = poller.result
        panel = self.dx_panel
        if log is not None:
            notes = Notes(self._store.path.with_name("qsl-notes.sqlite3"), s.wavelog_api_url, log.profile, s.local_callsign)
            try:
                panel.set_log(log, notes)
            except sqlite3.Error:
                panel.set_log(None)
                log = None
        if log is None:
            panel.state = "error"
            panel.render()
        self.dx_log_received.emit(log)

    def _restart_special_refresh_timer(self) -> None:
        interval_ms = max(5, self._settings.special_calls_refresh_minutes) * 60_000
        self._special_refresh_timer.setInterval(interval_ms)
        self._special_refresh_timer.start()

    def _restart_wavelog_refresh_timer(self) -> None:
        interval_ms = max(5, self._settings.wavelog_lotw_refresh_minutes) * 60_000
        self._wavelog_refresh_timer.setInterval(interval_ms)
        self._wavelog_refresh_timer.start()

    def _refresh_wavelog_lotw(self) -> None:
        if self._settings.autolog_wave and not self._settings.wavelog_unconfirmed_dxcc_only:
            return
        if self._wavelog_lotw_poller is not None and self._wavelog_lotw_poller.isRunning():
            return
        if not self._settings.wavelog_api_url or not self._settings.wavelog_api_token:
            if self._settings.wavelog_unconfirmed_dxcc_only:
                self.statusBar().showMessage("DXCC LoTW : renseigne l’URL et le jeton dans Préférences → Journal et outils → Wavelog", 7000)
            return
        from wsjtx_autopilot.wavelog import WavelogLotwCatalog

        paths = AppPaths.from_environment().ensure_directories()
        self._wavelog_lotw_poller = WavelogLotwPoller(
            WavelogLotwCatalog(paths.data_dir / "wavelog_lotw_confirmations.json"),
            self._settings.wavelog_api_url,
            self._settings.wavelog_api_token,
        )
        self._wavelog_lotw_poller.completed.connect(self._wavelog_lotw_updated)
        self._wavelog_lotw_poller.finished.connect(self._wavelog_lotw_poller.deleteLater)
        self._wavelog_lotw_poller.start()

    def _wavelog_lotw_updated(self, snapshot: object) -> None:
        self.wavelog_lotw_updated_requested.emit(snapshot)
        self._wavelog_lotw_poller = None

    def _show_wavelog_lotw_state(self, entities: int, unresolved: int, available: bool, warning: str) -> None:
        if not available:
            if self._settings.wavelog_unconfirmed_dxcc_only:
                self.statusBar().showMessage(
                    self.language("DXCC LoTW · Synchronisation indisponible ({}) · Appels bloqués par sécurité",
                                  self.language.message(warning or "aucun cache")),
                    9000,
                )
            return
        suffix = f" · cache ({warning})" if warning else ""
        detail = self.language(" · {} indicatif(s) non résolu(s)", unresolved) if unresolved else ""
        self.statusBar().showMessage(self.language("Wavelog LoTW · {} DXCC validés{}{}", entities, detail, suffix), 7000)

    def _refresh_cluster(self):
        if (not self.dx_panel.running or self._preview or self.logbooks.closing
                or not self._settings.allowed_auto_hop_bands):
            return
        if self._cluster_at and (datetime.now(timezone.utc) - self._cluster_at).total_seconds() < 55:
            self.dx_spots_received.emit(self._cluster_spots)
            return
        self._refresh_special_calls(cluster_only=True)

    def _refresh_special_calls(self, *, cluster_only=False) -> None:
        if self._special_call_poller is not None:
            if not cluster_only:
                self._refresh_special_pending = True
            return
        paths = AppPaths.from_environment().ensure_directories()
        panel = self.hunt_panel
        if not cluster_only:
            panel.refresh_button.setEnabled(False)
            panel.status.setText(self.language("Vérification des calendriers DX, clusters et PSK Reporter…"))
        self._special_call_poller = SpecialCallPoller(
            SpecialCallCatalog(paths.data_dir / "special_calls.json"),
            "" if cluster_only else self._settings.special_calls_api_key,
            self._settings.special_calls_lookback_minutes,
            self._settings.allowed_auto_hop_bands,
            self._local_grid,
            previous=panel._snapshot if panel._has_snapshot else None,
            calendar=self._dx_calendar if cluster_only and self._dx_calendar else None,
        )
        self._special_call_poller.completed.connect(self._special_calls_updated)
        self._special_call_poller.finished.connect(self._special_call_poller.deleteLater)
        self._special_call_poller.start()

    def _watched_calls(self):
        return tuple(sorted(set(self.hunt_panel.all_callsigns()) | self._dx_calendar.keys()))

    def _with_live_spots(self, snapshot):
        now = datetime.now(timezone.utc)
        bands = self._settings.allowed_auto_hop_bands
        minutes = self._settings.special_calls_lookback_minutes
        self._dx_live = {key: spot for key, spot in self._dx_live.items()
                         if spot.band in bands and 0 <= (now - spot.observed_at).total_seconds() <= minutes * 60}
        activities = combine(snapshot.activities, self._dx_calendar, self._dx_live.values(), bands, now, minutes)
        ranked = SpecialCallCatalog.visible_ranked(activities, bands, now, self._local_grid)
        return replace(snapshot, activities=ranked)

    def _special_calls_updated(self, snapshot) -> None:
        poller, self._special_call_poller = self._special_call_poller, None
        if self.logbooks.closing:
            return
        sources = poller.sources
        if self._refresh_special_pending:
            self._refresh_special_pending = False
            self._refresh_special_calls()
            return
        if sources.calendar is not None:
            self._dx_calendar = sources.calendar
        self._cluster_at = datetime.now(timezone.utc)
        self._cluster_spots = sources.spots
        self.dx_panel.cluster_online = sources.cluster_ok
        if sources.cluster_ok:
            self.dx_panel.cluster_success = self._cluster_at
        self.hunt_panel.refresh_button.setEnabled(True)
        snapshot = self._with_live_spots(snapshot)
        self.hunt_panel.set_snapshot(snapshot)
        self.special_calls_updated_requested.emit(snapshot.activities)
        if self.dx_panel.running and sources.cluster_ok:
            self.dx_spots_received.emit(sources.spots)
        if self._pskreporter_mqtt is not None:
            self._pskreporter_mqtt.set_callsigns(self._watched_calls())
            self._pskreporter_mqtt.set_discovery_bands(self._unconfirmed_dxcc_discovery_bands())

    def _special_psk_spot(self, spot):
        # A first live report can verify a scheduled call even during a cluster outage.
        now = datetime.now(timezone.utc)
        if (spot.band not in self._settings.allowed_auto_hop_bands
                or not 0 <= (now - spot.observed_at).total_seconds() <= self._settings.pskreporter_mqtt_spot_max_age_seconds
                or (spot.frequency_hz is not None and BandResolver().resolve(spot.frequency_hz) != spot.band)):
            return
        panel = self.hunt_panel
        existing = next((row for row in panel._snapshot.activities if row.callsign == spot.callsign), None)
        if not existing and spot.callsign not in self._dx_calendar:
            return
        key = spot.callsign, spot.band
        previous = self._dx_live.get(key)
        if previous and previous.observed_at >= spot.observed_at:
            return
        self._dx_live[key] = spot
        if not existing or spot.band not in existing.bands or "PSK Reporter" not in existing.sources:
            snapshot = self._with_live_spots(panel._snapshot)
            if not any(row.callsign == spot.callsign for row in snapshot.activities):
                return
            panel.set_snapshot(snapshot)
            self.special_calls_updated_requested.emit(snapshot.activities)
            if self.dx_panel.running:
                self.dx_spots_received.emit((spot,))
        panel.note_remote_spot(spot)
        self._add_rare_mqtt_spot(spot)
        self.remote_spot_received.emit(spot)

    def _refresh_space_weather(self) -> None:
        if self._space_weather_poller is not None and self._space_weather_poller.isRunning():
            return
        self._space_weather_poller = SpaceWeatherPoller()
        self._space_weather_poller.completed.connect(self._space_weather_updated)
        self._space_weather_poller.finished.connect(self._space_weather_poller.deleteLater)
        self._space_weather_poller.start()

    def _space_weather_updated(self, snapshot: object) -> None:
        self.space_weather_updated_requested.emit(snapshot)
        if self._settings.prioritize_favorable_path_in_reply:
            solar_flux = getattr(snapshot, "solar_flux", None)
            kp = getattr(snapshot, "kp", None)
            warning = str(getattr(snapshot, "warning", ""))
            if solar_flux is not None or kp is not None:
                details = " · ".join(
                    value for value in (
                        f"SFI {float(solar_flux):.0f}" if solar_flux is not None else "",
                        f"Kp {float(kp):.1f}" if kp is not None else "",
                    ) if value
                )
                self.statusBar().showMessage(self.language("Réponses · Chemin favorable · {}", details), 6000)
            elif warning:
                self.statusBar().showMessage(self.language("Réponses · Chemin favorable sans données NOAA ({})", warning), 7000)
        self._space_weather_poller = None

    def _update_reply_mode_summary(self) -> None:
        enabled: list[str] = []
        mode = self._tab_mode()
        if self._armed:
            mode = "hunt" if self.hunt_panel.is_hunting else "dx" if self.dx_panel.running else self._settings.cq_mode
        heading = self.language("Mode actif · {}" if self._armed else "Mode de départ · {}", self._traffic_label(mode))
        if mode != "off":
            self.reply_mode_summary.setText(heading)
            return
        if self._settings.prioritize_special_calls_in_reply:
            enabled.append("Priorité rares")
        if self._settings.rare_stations_only:
            enabled.append("Rares uniquement")
        if self._settings.wavelog_unconfirmed_dxcc_only:
            enabled.append("DXCC LoTW")
        if self._settings.prioritize_favorable_path_in_reply:
            enabled.append("Chemin favorable")
        if self._settings.exclude_previously_worked_calls:
            enabled.append("Historique exclu")
        self.reply_mode_summary.setText(
            " · ".join([heading, *(self.language(label) for label in enabled)])
        )

    def _unconfirmed_dxcc_discovery_bands(self) -> tuple[str, ...]:
        if not self._settings.wavelog_unconfirmed_dxcc_only and not self.dx_panel.running:
            return ()
        return tuple(self._settings.allowed_auto_hop_bands)

    def _start_pskreporter_mqtt(self) -> None:
        if self._pskreporter_mqtt is not None and self._pskreporter_mqtt.isRunning():
            self._pskreporter_mqtt.dx_enabled = self.dx_panel.running
            self._pskreporter_mqtt.set_callsigns(self._watched_calls())
            self._pskreporter_mqtt.set_discovery_bands(self._unconfirmed_dxcc_discovery_bands())
            return
        self._pskreporter_mqtt = PskReporterMqttPoller(
            self._watched_calls(),
            self._unconfirmed_dxcc_discovery_bands(),
        )
        self._pskreporter_mqtt.dx_enabled = self.dx_panel.running
        self._pskreporter_mqtt.dx_batch.connect(self._worker.dx_spots)
        self._pskreporter_mqtt.spot_received.connect(self._special_psk_spot)
        self._pskreporter_mqtt.discovery_spot_received.connect(self.unconfirmed_dxcc_remote_spot_received)
        self._pskreporter_mqtt.state_changed.connect(self.hunt_panel.set_mqtt_state)
        self._pskreporter_mqtt.state_changed.connect(self._dx_mqtt_status)
        self._pskreporter_mqtt.finished.connect(self._dx_mqtt_finished)
        self._pskreporter_mqtt.finished.connect(self._pskreporter_mqtt.deleteLater)
        self._pskreporter_mqtt.start()

    def _dx_mqtt_status(self, message):
        self.dx_panel.online = message == "MQTT PSK Reporter connecté"

    def _dx_mqtt_finished(self):
        if self.sender() is self._pskreporter_mqtt:
            self._pskreporter_mqtt = None
            self.dx_panel.online = False
            if self.dx_panel.running and not self.logbooks.closing:
                self._dx_retry.start(15000)

    def _stop_pskreporter_mqtt(self) -> None:
        if self._pskreporter_mqtt is not None and self._pskreporter_mqtt.isRunning():
            self._pskreporter_mqtt.requestInterruption()

    def _start_target_hunt(self, callsign: str) -> None:
        activities = tuple(item for item in self.hunt_panel.activities() if item.callsign == callsign)
        if activities:
            if self.dx_panel.mode != "stop":
                self._change_dx("stop")
            self.hunt_requested.emit(activities, callsign)
            self.statusBar().showMessage(self.language("Chasse ciblée · {} · En attente d’un décodage local", callsign), 8000)

    def _start_all_hunt(self, activities) -> None:
        if self.dx_panel.mode != "stop":
            self._change_dx("stop")
        self.hunt_requested.emit(tuple(activities), "")
        self.statusBar().showMessage("Chasse automatique des indicatifs spéciaux actifs", 8000)

    def _show_hunt_state(self, active: bool, target: str) -> None:
        self.hunt_panel.set_hunting(active, target)
        self._update_reply_mode_summary()
        if not active:
            self.statusBar().showMessage("Chasse arrêtée", 5000)

