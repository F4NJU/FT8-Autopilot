# FT8 AutoPilot changelog

## Unreleased

### Operating profiles

- Choose a profile after the first setup or when the installer restarts the app. Updates keep your settings by default and still offer to show the changelog. You can reopen **Preferences → Station → Operating profiles** at any time.
- Three presets change only the initial call limit, the transmission limit per QSO stage and the ranking. **Balanced** uses 3 and 4 with normal scoring, **Quick calls** uses 2 and 3 with strongest signals first, and **Patient DX** uses 5 and 6 with distant stations first. Limits include the first transmission.
- Save, rename, replace or delete personal profiles. You can name your current settings before switching. AutoPilot also keeps a copy of the previous operating settings. It checks that the station is idle and disarmed and leaves it disarmed. All profiles share protection settings, ALC profiles and accounts.

### FT8 replies · Call and repeat limits

- Repeat limits still apply to the same station after a dial shift in 500 Hz steps on the same band, up to 2 kHz. This check never retunes the radio.
- New installations default to **3 initial calls** at most and **4 transmissions per QSO stage**. In **Preferences → Replies**, these limits correspond to 2 and 3 repeats after the first transmission. Updates preserve saved settings, including **No limit**.
- Each FT8 slot counts at most once. Progress starts a new count for the next stage. Final 73 retries and the WSJT-X watchdog remain independent.
- At the limit, AutoPilot listens until about 0.5 s before the end of the RX slot. Without progress, it requests a stop and waits for confirmed RX before selecting another station. If processing runs late, it requests a stop as soon as it detects the missed deadline. The pause for that callsign remains configurable (default 300 s).

### WSJT-X AP1-CQ1-R2 · TX watchdog

- The watchdog measures elapsed time using a monotonic clock (`std::chrono::steady_clock`). Timing starts with **Enable Tx** and restarts on each reset, including when the transmitted message changes. Receive intervals count while **Enable Tx** stays on.
- A 4-minute setting means 240 seconds regardless of the starting second. The update preserves the selected duration, protections and **Enable Wait features** setting.
- R1 still supports local CQs with a version warning. Remote arming and the station test require R2.

## [v1.0.44](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.44) — January 2, 2027

### FTX-1 in FT8 · Power control

- **Frame-by-frame adjustment.** On an identified FTX-1, AutoPilot can adjust drive in RX after the first usable full frame. This requires active ALC control and SWR protection, a readable power setpoint and numeric SWR. Steps get smaller near the setpoint. AP1 confirms each adjustment. If performance deteriorates, AutoPilot can return to the last good level. ALC and SWR protection take priority.
- **Starting level by band and power.** One stable frame near the setpoint can establish the starting level. If an older band-wide protective setting applies too much attenuation, AutoPilot can use the validated reference with two extra steps of attenuation, subject to receive checks and session protections. Other modes and unidentified radios keep the previous rules.
- **ALC counter.** The panel distinguishes low-power observations, protected starts and profile validation. When no count is active, it shows the minimum target if the setpoint is known.

### Dial frequency and station selection

- **After a TX watchdog alert**, if WSJT-X still reports a different frequency in RX on the same band, the panel shows both frequencies and the difference in Hz. This visual indication cannot establish the cause of the stop or the actual transmitted RF frequency.
- **Provisional ATT.** A dial shift within the same band pauses protected relearning and blocks drive increases. Back on the original frequency in the same session, AutoPilot verifies RX and asks AP1 to read back the provisional ATT. Only new, reliable frames count. Resuming leaves the slider and profile untouched.
- **DX Hunt and Replies.** After a transmission, frequency changes suggested by a spot wait for the same two-second RX settling period used for band rotation.
- **Directed CQs.** AutoPilot uses the primary prefix for each entity when `cty.dat` omits DXCC numbers. Missing numbers no longer allow replies to calls directed at another country.

### Station checks still to run

During normal supervised operation, check the following without deliberately triggering a warning or fault.

- Compare the radio’s power reading with the logged power, ALC, SWR and ATT. Check that adjustments occur in RX with AP1 confirmation and that the starting level matches the band and setpoint.
- If the dial shifts, check for a warning after a watchdog alert, suspended drive increases and an ATT readback on returning to the original frequency.
- Check the RX delay before a spot-driven band change and directed CQ filtering with a `cty.dat` file that lacks DXCC numbers.

## [v1.0.43](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.43) — January 1, 2027

### FTX-1 · Recovery after a high SWR trip

- If high SWR interrupts protected ALC relearning, AutoPilot reads the AP1 attenuation after a successful tune without changing it. It disarms unless AP1 replies with a valid value and RX is confirmed on the same frequency. The two- or three-frame count restarts with ALC and SWR protection unchanged.
- After a high SWR trip, a single valid, fresh reading at or above the limit can trigger a precautionary exclusion for the session. It must be the only SWR reading under RF in the entire FTX-1 tuning cycle. AutoPilot checks that tuning has ended, RX has resumed, PTT is off and the power setting is confirmed.
- For both this precautionary exclusion and a failure confirmed by two high readings, AutoPilot tries the next eligible band in the configured order without tuning again. If none qualifies, it stops and keeps the exclusion.
- A single reading never permits a restart on the same band. AutoPilot stops if the only reading is low, data is missing, stale or conflicting, or RX is unconfirmed.
- The status bar shows **Changing band**, then **SWR exclusion** with the excluded bands. When AP1 confirms the profile, AutoPilot rechecks the rotation window, dial and PTT.

## [v1.0.42](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.42) — January 1, 2027

### Windows · Arming issue fixed

- **A slow response from Windows on Hamlib’s local TCP port could block arming.** In that case, AutoPilot now verifies that the port is free before starting Hamlib, then checks the configured serial port and baud rate.
- Diagnostics distinguish a CAT port missing from the Windows list from a failed Hamlib check. Fragmented replies no longer extend the read deadline. AutoPilot requests a normal shutdown of the WSJT-X instance it started.

### Operating on busy bands

- AutoPilot processes decodes in small batches and ranks candidates when the window closes. CQ finds free audio space faster and avoids signals marked `FT8`, even if only their DT is invalid.
- The interface skips redundant updates. The map keeps the selection and the QSO’s UTC time when another spot arrives. Extreme DF values no longer stall the chart.
- Changing frequency, mode or WSJT-X instance clears queued calls. Only current-session decodes with a valid mode, DT and DF can trigger a reply or retry. Rare stations follow the same waiting periods.
- **QSO completion.** Final 73 detection recognizes callsigns in angle brackets. Late RRR or RR73 messages no longer restart the exchange. Old log entries or contacts on a different band or mode no longer close the current QSO. If RX remains unconfirmed after logging during an outgoing RR73, AutoPilot requests a halt.

### Stopping, band rotation and SWR

- **F12** also works in the arming dialog while the app is in the foreground. AutoPilot cancels pending actions, requests HaltTx and, where supported by Hamlib, requests PTT release and checks its state. The log separates command and readback timing.
- After a WSJT-X TX watchdog alert, AutoPilot waits for RX with **Enable Tx** off and skips at least one period. Missing confirmation or an unexpected restart during the pause triggers another stop and disarms AutoPilot.
- Rotation respects UTC windows, scheduled order and SWR exclusions even without automatic profiles. It cancels changes to unavailable bands and rechecks the dial and PTT at profile confirmation. CQ, MIX and alternating modes also check the CAT dial before replies. The propagation filter handles polar day and night.
- **FTX-1 Optima internal tuning verified on 40 m, inconclusive on 10 m.** AutoPilot waits for **Enable Tx** to clear before tuning. It aims to sample SWR every 200 ms and discards stale final readings after gaps over 400 ms. After fallback, resuming requires confirmed RX, dial frequency and the AP1 profile if enabled.
- When only one final SWR reading under RF is usable, AutoPilot reports **1 of 2**, disarms and keeps the band available. The log shows elapsed time since the tuning command returned. Check the antenna system before retrying on 10 m.
- **External ATU-100, experimental and off by default.** The warning explains that a carrier may be transmitted. AutoPilot requests a stop five seconds after the initial request. Late confirmations and replies from another port can no longer resume traffic.

### FTX-1 · Power and audio profiles

- On the Optima with SPA-1 and Hamlib 4.7.0 through 4.7.2, the power meter uses the corrected curve. The manual SWR test logs RM5, estimated watts, raw SWR, timing and rejection reasons from the first sample. The 5.5 W cutoff remains active.
- After AP1 confirms a substantial drive reduction, three stable transmissions can establish a protected starting level while preserving the reference. At that level, two verified FT8 frames well below target can allow a first increase of up to 0.2 dB.
- A setpoint truncated by 1 mW no longer bypasses the overload limit. Invalid settings or incomplete power, ALC or protected SWR readings block drive increases and profile validation. Protective reductions remain available.
- AutoPilot rejects late, out-of-range or unrelated AP1 confirmations. Manual save requests expire after two seconds. An unconfirmed profile blocks resumption, including after a manual band change.

### Logbooks, reports and diagnostics

- Block reads, batched writes and targeted lookups speed up ADIF import, reports and band activity calculations. Incomplete records, invalid times and tags inside comments no longer create false duplicates. The daily filter uses the end of a QSO that crosses midnight UTC.
- Incomplete or incorrectly dated `QSOLogged` messages are ignored. A late logbook response can no longer overwrite the result of a retry. Wavelog catch-up filters repeated selections and tolerates extra spaces around FT8 and FT4.
- Click a decode to see the reason for the decision. **Last TX** compares the start and end of usable frames. **Report → Simulation** loads the ALL.TXT timeline faster and shows the 24 hours up to the selected UTC time, even after a gap in traffic.
- **Feedback** separates local export from the GitHub form. The anonymous ZIP includes up to three minutes of event codes and distinguishes PTT timeouts, rejected commands, transport failures and confirmed returns to RX. Disarmed previews no longer displace real TX incidents.
- The supervised background test available from Windows sources defaults to RX. Single-band FT8 replies require explicit opt-in. `--power-trace` details each frame. `--stop` locates the active profile after migration. A watchdog alert, fault or timeout stops the test, followed by checks for RX and PTT release.

### Remaining checks

- Under supervision, check the protected start after a restart, transmissions on other bands and CQ on a primary frequency. At a 65 W setpoint, compare the start and end of each frame against the radio display and an independent power meter.
- Test the external ATU-100 separately on a suitable bench and check the Android features. See the [station checklist in French](https://github.com/F4NJU/FT8-Autopilot/blob/v1.0.42/docs/TESTS_STATION.md).

## [v1.0.41](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.41) — December 28, 2026

### CQ timing and FT8 repeats

- **CQ → CQ timing** controls initial listening, CQ spacing, series length and pause. The panel shows the earliest possible CQ and progress through the series. Defaults are unchanged.
- In **CQ and direct callers**, CQ and QRZ decodes still inform TX DF selection without appearing as candidates.
- **Replies → FT8 calls and repeats** groups queued caller age, optional initial call and exchange repeat limits, cycles without progress and 73 retries. Replies still require a fresh decode.

### FTX-1 · ALC relearning

- After an automatic drive cut of at least 1.2 dB relative to the reference, three stable in-range transmissions can validate the new AP1-confirmed level. The dashboard shows progress.
- Low power never validates a profile. Three comparable low-power transmissions without peaks permit a 0.1 dB recovery step. Overload and SWR protection remain active.
- Manual changes, late confirmations and inconsistent readings cannot establish a new reference.

## [v1.0.40](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.40) — December 27, 2026

### DX Hunt, TX diagnostics and replay

- **Multiband DX Hunt** keeps the latest spot per callsign and band. Selection respects your priorities, report age and exclusions. Calling still requires a local decode.
- **TX diagnostics** automatically retain up to five timelines per session in anonymous diagnostics. Monitoring is passive and never retries a transmission.
- **Personal replay** applies current filters, priorities and DX targets. It checks duplicates against the read-only local logbook using only QSOs logged before each replayed slot.

- On PC and Android, **Decisions** tracks the mode, wait reason, rejections, Enable Tx, TX and RX reported by WSJT-X, plus PTT where available. Anonymous diagnostics include boolean indicators.
- **DX Hunt** distinguishes fresh local decodes from per-band spots. HamQTH delays are visible and a silent MQTT connection is restarted during a hunt.
- **Report** adds CQ response rates, completed QSOs and abandoned attempts by band. Offline simulation replays reply selection from ALL.TXT without radio commands.
- **Android** adds optional read-only monitoring with an ongoing notification and a stop action. It cannot extend remote arming. Private access through Tailscale is unchanged.
- Rig and phone checks remain on the [station checklist](docs/TESTS_STATION.md).

## [v1.0.39](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.39) — December 27, 2026

### Keyless DX Hunt

- The public afu.tools calendar is matched against FT8 spots from HamQTH and PSK Reporter. An existing key remains optional for additional history.
- Mixed hunting checks HamQTH about once a minute. Duplicate reports are merged and the source is shown while listening. Band permissions, safety checks and the local decode requirement still apply.
- Other sources continue if a feed fails. History is never replayed as a new spot.
- Station checks remain pending for following a target after a QSO and resuming rotation when no local decode arrives.

### CQ, diagnostics and AP1 companion

- Automatic CQ search evaluates even and odd periods separately. Minimum clearance remains 90 Hz on the TX sequence and 150 Hz on both sequences for fixed TX DF.
- Two minutes without a usable tone can advance an enabled rotation. Missing decodes alone cannot trigger an early move.
- Windows and Android show wait times, clearances and rejection reasons. The next slot remains conditional.
- Startup checks the WSJT-X path and bundled AP1 executable. On a warning, **Use bundled version** prepares the next startup without closing any programs.
- Station checks remain pending on a crowded band, on the phone and with an older WSJT-X instance in receive mode.

### Windows arming

- Arm now follows the visible tab and names the mode before confirmation. Replies exits CQ, DX Hunt starts or resumes hunting, and CQ uses the selected submode.
- Browsing tabs during a QSO keeps the active mode. Changing CQ settings preserves SWR exclusions without restarting the engine. Android still uses Traffic for remote arming.

### Android band controls and SWR checks

- Change FT8 bands without arming, edit both ordered rotation lists and scheduled dwell time while retaining UTC windows and SWR exclusions.
- Adjust reply filters, prioritize decoded callers or ignore them temporarily.
- Inspect SWR, reset without arming or run a separate experimental FTX-1 measurement. Stop TX is available on both devices. The test transmits after confirmation, with a verified setpoint of at most 5 W and a stop request within two seconds.
- At the radio, use a suitable dummy load to verify output power, RX return, power restoration and QSY without tuning. No real RF testing has been performed for this version.

## [v1.0.38](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.38) — December 26, 2026

### Android remote control · v1.0.38

- Private read-only access by default, single-use QR pairing and encrypted reconnection after restart or upgrade. Grant or revoke access on the PC.
- Live dashboard, decodes, foreground alerts, traffic controls, rotation, priorities and DX Hunt. After remote arming, the PC requests a TX halt and disarms after eight seconds without contact.
- Automatic update checks at launch. Android validates the download and signing identity before installation.
- Test the camera, cellular VPN, reconnect and actual return to RX under direct station supervision. Test in-app updates once a newer Android release is available.

### Connected AP1 version · v1.0.37

- The top panel shows **AP1-CQ1-R1** in green when the running WSJT-X instance reports the expected revision. An orange exclamation mark flags a different or unknown revision. Hover to compare builds and see how to switch back.
- The indicator clears on disconnect or after 35 seconds without a fresh heartbeat. A version warning does not interrupt radio operation.
- Station check pending in receive mode. Verify the indicator after restarting WSJT-X and compare the tooltip with the revision in the session log.

## [v1.0.36](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.36) — December 26, 2026

### What’s new after an update · v1.0.36

- On restart after an in-app update, **See what’s new** opens the changelog for the installed version. Choose **Close** to skip it. The prompt will not return on the next launch.
- Notes are available offline in English and French. Reopen them from **About → See what’s new**.
- Still to check during the next Windows update from inside the app, using both a current profile and a legacy WSJTX-AutoPilot profile.

### FTX-1 profile learning · v1.0.35

- When arming or changing bands, AutoPilot can learn a missing profile with AP1, Hamlib, SWR protection and ALC regulation. Existing profiles take precedence.
- AutoPilot starts with extra attenuation and checks it in receive mode. Learning uses regular transmissions only. The interface identifies provisional profiles and excluded bands.
- Adjustments stay in memory until power, ALC, SWR and PTT checks pass. If readings disagree, rotation continues on another band after RX is confirmed. Radio safeguards take precedence.
- Station test pending under supervision. Switch from 15 m to 10 m without a profile, check the provisional level and TX readings, then verify the saved profile on the next visit.

### CQ replies and station selection · v1.0.34

- A fresh direct reply in the period following a confirmed CQ can override the wait for a previously busy station. Cooldowns after an abandoned attempt and same-period conflicts still apply.
- AP1-CQ1-R1 handles standard direct replies with **Quick Call** enabled even when **Hold Tx Freq** is off. UDP Reply is limited to loopback and the matching instance. Modified sources are included.
- **MIX** answers eligible local CQs and can call CQ if collection ends without a candidate. CQ-only and alternating modes keep their timing.
- CQ diagnostics show confirmed transmissions over five minutes, reasons for waiting, estimated audio ranges and decoding completion.
- Temporary priorities retain their order. Exclusions accept prefixes, suffixes, entities and continents.
- Station checks pending under supervision. Verify the first reply after CQ, TX confirmation and return to RX, MIX on a busy band and individual priority removal.

### CQ and TX DF selection

- The main **CQ** tab now holds traffic mode and TX DF search settings. **Enable automatic CQ** offers three CQ modes. Clear it to resume regular replies. Saved choices are preserved. When armed, the controls lock and the panel shows status, last TX DF, streak and next parity.
- In CQ and direct calls mode, PSK Reporter spots for rare callsigns and unconfirmed DXCCs no longer divert rotation. Temporary priority never initiates a reply to another station’s CQ. Direct calls remain eligible.
- After three unanswered CQs, AutoPilot listens for 30 seconds from the end of the last TX slot and switches parity. An eligible direct reply resets the counter and cancels the switch. Alternating mode retains its regular reply cycle.
- Each CQ requires at least two even and two odd periods with reliable decodes, including the last completed period. Partial periods on arrival do not count. The 120-second history can extend to 135 seconds at switchover.
- Fixed TX DF and the initial setting require 150 Hz clearance. Automatic search can use the best available gap with at least 90 Hz clearance and keep it across parity changes while clear. AutoPilot explains when no space is available.
- The log records the previous and selected TX DF, nearest decode and separation. Check the waterfall for signals that were not decoded.

### Starting band

- On connection AutoPilot asks WSJT-X for a missing dial frequency and ignores old decodes replayed with that request.
- With a starting band selected, **Arm** waits up to 15 seconds for the frequency before requesting confirmation. You can cancel the wait. Arming is never automatic.
- Check in RX after changing settings, especially starting on 20 m from 15 m and loading the destination profile.

### Automatic tuning and SWR protection

- AutoPilot polls the FTX-1 more frequently during tuning, waits for at least half a second of stable RX and checks PTT before deciding.
- If the carrier drops just before the tuner reports completion, readings are retained for up to one second from the last RF sample. A new carrier starts a fresh series. Zero-watt readings never count.
- Two consecutive final readings under carrier must both meet or exceed the threshold to exclude a band. Two below it allow operation to resume. Missing or conflicting readings disarm AutoPilot without excluding the band or retrying the tune.
- The log preserves the readings in order. Verify on the radio during a naturally occurring event. Never create high SWR for testing.
