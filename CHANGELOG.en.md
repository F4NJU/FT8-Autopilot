# FT8 AutoPilot changelog

## Unreleased

- **Busy bands on Windows.** New decodes are handled in small batches, ranking takes place at window close and CQ audio gap selection is faster. Protections and priorities remain active.
- **Interface.** Fewer duplicate updates, preserved map selection and retained UTC contact times when another spot arrives.
- **Reports and rotation.** Faster ADIF history loading, ALL.TXT timeline and band activity calculations. ADIF hours of 24 are rejected. Fixed polar day and night in the propagation filter.
- **Station.** Diagnostics distinguish an unlisted Windows CAT port from a failed Hamlib check. Configuration reads have a bounded timeout even with fragmented replies. **Last TX** compares the beginning and end of usable transmissions without changing audio drive.

- **Power regulation.** A whole-watt setting truncated by 1 mW in Hamlib can no longer bypass a previous overload limit. Tested in simulation with a 65 W setting and output falling from 43 to 39 W.

- **External ATU-100.** The warning now explains that enabling this option can trigger a transmission. The five-second timer starts with the carrier request. Late confirmations and replies from another port can no longer resume traffic. The option remains off by default.

- **Windows audio profiles.** Out-of-range AP1 confirmations and replies from another instance or port can no longer change the level. Pending manual saves expire after two seconds. A late ALC confirmation or one received after a dial change cannot overwrite the profile.

- **Windows decodes.** Invalid DT or DF values can no longer trigger a reply or a final exchange retry. Extreme frequency offsets no longer stall the chart. CQ still avoids a signal when only its time offset is invalid.

- **Replies and CQ.** Decodes with an unrecognized mode no longer inherit the receiver mode, trigger replies or finish an exchange. CQ audio frequency selection also avoids signals explicitly labelled `FT8`.

- **Windows logbooks.** AutoPilot discards incomplete `QSOLogged` notifications and invalid Qt timestamps before recording a contact. The next valid contact is processed normally.

- **Hamlib on Windows.** Invalid frequencies can no longer confirm radio identification or a band change. A malformed power setting or a gap in power or ALC readings during a frame prevents increasing drive and validating the profile. Protective reductions remain available.

- **ADIF import.** Block reads and batched writes speed up synchronization. Unfinished records and tags inside comments no longer create false duplicates. The daily filter uses the end of a QSO when it crosses midnight UTC.

- **Simulation.** The 24-hour timeline respects the selected UTC end time even after gaps in activity. ALL.TXT replay reuses timestamps and logbook lookups across decodes while checking each slot separately.

- **Band rotation.** Pending automatic changes are cancelled if the UTC window closes or the destination becomes unavailable. AutoPilot also checks the frequency and PTT when the TX profile is confirmed for Hamlib-controlled rotation.

- **Logbooks.** Each retry keeps its own result even if the previous attempt finishes late. Wavelog catch-up filters repeated selections and recognises FT8 and FT4 despite extra spaces in mode fields.

- **QSO completion.** Old log entries and contacts on another band or mode no longer close the current exchange. Late RRR or RR73 messages no longer trigger another 73. AutoPilot requests a halt if RX remains unconfirmed after a contact is logged during an outgoing RR73.

- **Replies and CQ.** Queued calls expire on dial, mode or WSJT-X instance changes. AutoPilot filters out-of-session decodes and respects settling delays for rare stations.
- **Safeguards.** SWR exclusions also apply without automatic profiles. CQ, MIX and alternating modes now check the CAT dial before replies as well.

- **High SWR fallback.** AutoPilot waits for **Enable Tx** to clear before tuning. Fallback follows the allowed bands, scheduled order and UTC windows. Resuming requires verified reception, dial frequency and, when enabled, the new band's AP1 drive profile. Missing confirmation blocks operation and preserves the exclusions.

- **Anonymous diagnostics.** The ZIP distinguishes PTT timeouts, rejected commands and transport errors. It also counts confirmed returns to receive after failed commands.

- **FTX-1.** PTT release is sent immediately. The acknowledgement gets a bounded time allowance and its timing is logged separately from PTT readback.
- **Drive control.** When SWR protection is active, a frame with unverified SWR during RF can no longer authorize a drive increase or validate a profile.

- **End of test.** The supervised test now recognizes a planned stop after the final contact and still verifies receive mode and PTT release.

- **FTX-1 diagnostics.** The supervised test now accepts `--power-trace` to compare output power, ALC, SWR and raw supply readings throughout each frame.

- **FTX-1 power control.** When restoring a saved protective level, two verified FT8 frames well below target can allow a first increase of up to 0.2 dB. The log shows minimum, median and maximum power per frame.
- **Supervised background test from Windows sources.** Receive checks by default, explicit opt-in for single-band FT8 replies, CAT and Hamlib setpoint comparison and automatic stop on watchdog, faults or timeout. The `--stop` command locates the active profile, including upgraded installations.
- **WSJT-X TX watchdog.** After a watchdog stop, wait for RX with TX disabled and skip one period before calling again. A missing confirmation or unexpected restart triggers another stop and disarms AutoPilot. The pause also covers direct calls and rare stations, even if WSJT-X already reports RX when the alert arrives.

- **FTX-1 Optima.** Corrected the SPA-1 power meter with Hamlib 4.7.0–4.7.2. The SWR test logs raw RM5 and estimated watts. The 5.5 W cutoff is unchanged.

- **Manual SWR test.** The PC log now records power, raw SWR, timing and the reason for rejected readings, including a stop on the first sample. Protection thresholds and time limits are unchanged.

- **FTX-1 tuning.** SWR is sampled under RF every 200 ms when possible. A gap over 400 ms between the final readings or before the power drop is detected invalidates older readings. Insufficient evidence stops operation without excluding the band. Logs include CAT read duration and excessive gaps.

- **Stopping.** F12 also works in the Windows arming dialog. AutoPilot cancels pending actions, requests HaltTx and checks PTT independently where Hamlib supports it.
- **FTX-1.** After a substantial drive cut confirmed by AP1, three stable transmissions can establish a protected starting level while preserving the reference. A failed profile request or missing acknowledgment blocks automatic resumption, including after a manual band change.
- **Finishing a QSO.** Final 73 detection handles callsigns in angle brackets. Repeats no longer leave the application waiting indefinitely. A timeout never creates a QSO.
- **Diagnostics.** See the decision for each decode, review local FT8 exchanges in ALL.TXT and export up to three minutes of event codes in the ZIP. Feedback separates local export from the GitHub form. Disarmed previews no longer displace real TX incidents.
- **Windows.** More reliable Hamlib startup with serial port and baud rate checks. AutoPilot requests a normal shutdown of the WSJT-X instance it started.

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
