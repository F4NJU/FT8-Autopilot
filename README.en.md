# FT8 AutoPilot

[![Lire le guide en français](docs/assets/francais.svg)](README.md)

**Windows + Android · FT8 and FT4 · WSJT-X AP1 included · Français / English**

[**FT8 AutoPilot v1.0.44 — WIP**](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.44) · January 2, 2027 · [Changelog](CHANGELOG.en.md)

[**Download the Windows installer**](https://github.com/F4NJU/FT8-Autopilot/releases/latest/download/FT8-AutoPilot-Setup.exe) · [Android APK v1.0.44](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/FT8-AutoPilot-Android.apk) · [SHA-256 checksums](https://github.com/F4NJU/FT8-Autopilot/releases/tag/v1.0.44)

The bundled engine is an unofficial fork of WSJT-X Improved PLUS. [Modified AP1-CQ1-R1 source code](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/AP1-CQ1-source.zip) · [Credits and licenses](docs/THIRD_PARTY.md)

[Quick overview](#quick-overview) · [Quick start](#quick-start) · [Full overview](#full-overview) · [Full guide](#full-guide)

## Quick overview

FT8 AutoPilot selects stations to reply to from local WSJT-X decodes and follows each QSO through the final exchange. You choose the priorities, starting band and rotation. In FT8, you can also call CQ or hunt DX targets. Online logbooks and DX services are optional.

**New in v1.0.44 · [Radio and protection](#radio-and-protection)**

- **FTX-1 in FT8.** AutoPilot can adjust drive on returning to receive mode after one full frame with reliable readings. It remembers the starting level by band and power setpoint.
- **Dial monitoring.** After a watchdog alert, the panel flags a persistent shift in the receive frequency. If the dial shifts during protected relearning, AutoPilot pauses drive increases.
- **[Android](#android-remote-control).** Monitor or control the station from your phone. The PC stays connected to the radio.

**Coming soon · WSJT-X AP1-CQ1-R2.** The TX watchdog will measure time elapsed since activation or the latest reset. [Version 1.0.44](CHANGELOG.en.md) still ships with R1.

**Coming soon · [Operating profiles](#operating-profiles).** Choose a preset or save your operating settings under a name. New installations will default to **3 initial calls** at most, then **4 transmissions per QSO stage**. Updates keep your settings by default.

> **AutoPilot starts disarmed.** Once armed, it can initiate multiple transmissions in succession. You remain responsible for your transmissions and for complying with local regulations. An online spot alone never triggers a call.

## Quick start

**Already installed?** Finish the QSO, disarm and click **Update** at the top of the window. After updating, check the station in receive mode as described in step 4. On the FTX-1, review the allowed bands and their order under **Preferences → Bands**. Before arming in FT8, check the power setting on the radio and the starting level under **Radio details → ALC profiles**.

**In the next version**, you’ll be able to choose a profile after the station setup wizard or when the installer restarts AutoPilot. Keep your settings or select **Balanced** for normal scoring and limits of 3 and 4 transmissions. To change only the limits, enter **2** and **3** in **Preferences → Replies → FT8 calls and repeats**. These settings count repeats after the first transmission.

1. **Install FT8 AutoPilot** on Windows and open it from the Start menu. Check the callsign and UDP port suggested in **Station setup**.
2. **Open WSJT-X AP1**, which starts minimized on a fresh installation. Check your callsign, grid locator, radio and audio devices. Enable **Quick Call** for automatic replies and apply the settings in the table below.
3. **In AutoPilot**, open **Preferences → Station**. Use the same callsign and UDP port. For your first QSO, select **Manual** under **Bands** and leave automatic log uploads off. Save your settings.
4. **Stay in receive mode.** Check the dial, incoming decodes and green AP1 indicator (**AP1-CQ1-R1** for v1.0.44, **AP1-CQ1-R2** for the next release). Open **Preferences → Log and tools → Diagnostics → Test station**. This check does not transmit or start a tuning cycle. The separate **Measure SWR** command transmits a carrier.
5. **Select Replies**, then choose **Start** above **Arm**. Leave it on **Current** to keep the dial frequency or use FT4. In FT8, a band selected here becomes the first destination when you arm.
6. **Check the antenna, power and TX audio level.** Click **Arm**, check the proposed mode and frequency, then confirm. Monitor the exchange. If the radio stays silent, open **Decisions**.

| WSJT-X AP1 tab | Setting |
| --- | --- |
| **Reporting** | UDP server `127.0.0.1`, default port `2237` |
| **Reporting** | Check **Accept UDP requests** |
| **General** | Check **Double-click on call sets Tx enable** |

**Immediate stop.** Click **Disarm** or press **F12** with AutoPilot in the foreground, including in the arming dialog. Verify that the radio returns to receive mode. Keep a physical cutoff within reach and leave the WSJT-X TX watchdog enabled. To finish the current contact first, click **Stop after this QSO**.

To explore the interface without connecting the radio, run `FT8-AutoPilot.exe --preview-ui` or launch [Apercu-AutoPilot.cmd](Apercu-AutoPilot.cmd) from the source tree. The preview uses simulated data.

## Full overview

**Operating profiles are coming soon.** Save your bands, schedule and filters as an “Evening” profile, then switch back to it after a DX hunt. All operating profiles share the radio’s ALC profiles.

**Decodes.** Hover over a decode or click it to see the candidate score, rejection reason or selection status at the time of decoding. A shortlisted station may never be called. Review the actual exchange in the local timeline under **Report → Simulation**. The session report counts WSJT-X watchdog events separately from AutoPilot limits.

**FTX-1 power.** In FT8, AutoPilot can return to the last good drive level if an increase lowers output power or ALC rises too high. It uses transmissions from normal operation.

**FTX-1 tuning.** SWR can peak during tuning and fall just before the carrier ends. AutoPilot needs two valid final readings below the limit to resume on the same band. If the band is excluded, the display shows **Changing band**, then **SWR exclusion** with the list of excluded bands. A separate manual SWR test logs power and raw SWR even when the carrier is too brief to read the meter.

In **CQ and direct callers**, other stations’ CQs and QRZs remain in the decode list and help identify busy frequencies. AutoPilot no longer presents them as candidates. MIX still considers them for replies.

**CQ and QSO results** separates answers to your own CQs from the contacts you initiate. Special calls show the band and age of the latest local decode. Android can notify you of changes while the dashboard is in the background. ALC relearning distinguishes AP1-confirmed protective cuts from manual slider changes.

You can adjust reply filters and priorities during the session. The SWR panel separates read-only inspection, testing with a carrier and resetting without arming. The Windows confirmation shows the selected mode. Once armed, you can browse other tabs without changing the session.

The Android dashboard shows RX/TX, band, AP1, the current QSO, recent decodes and available power, SWR and ALC readings. The graph plots decoded signals by audio frequency. While the app is open, notifications can report a logged QSO, DX target, SWR fault, disarm or lost connection.

### During a session

| Feature | What it does |
| --- | --- |
| **Replies** | Ranks stations, applies exclusions and follows the QSO. In FT8, each advance in the exchange starts a fresh count for the next stage. Click QRZ to open the current station’s profile. |
| **CQ** | Select CQ, alternate or MIX mode. Monitor confirmed transmissions, waits and available audio ranges. |
| **DX Hunt** | Gives priority to FT8 targets decoded locally. A spot from PSK Reporter or HamQTH can direct the radio to another band once the current QSO ends. The watchlist also accepts grid squares. |
| **FT8 starting band** | Sets up a frequency change for the next time you arm AutoPilot. You can choose a band independently of the rotation list. |
| **Band rotation** | Tries the other TX period if allowed, then looks for activity on your selected bands or follows a schedule. With Hamlib, both the radio and WSJT-X must confirm the new frequency. Scheduled bands can have individual UTC windows. |
| **Radio** | Monitors power, adjusts the audio level and protects against high SWR, depending on the radio and the readings Hamlib provides. The profile stores a stable level for each band. |
| **Logbooks and QSLs** | Sends new QSOs to enabled destinations, compares the local log with Wavelog and groups pending confirmations by callsign. |
| **DXCC** | Shows worked and confirmed entities by band and across all bands for the selected Wavelog profile. |
| **Report** | Compares QSO counts, unique callsigns and reply success rates by band, mode and UTC hour. |

Automatic replies still require a local decode. **Automatic CQ** is a separate option, off by default. Previous AP1 v1.0 builds still support replies. AutoPilot does not switch antennas or change the radio’s USB MOD gain.

### Reading the main window

**Map and rare stations.** The map keeps the selected row when a new QSO arrives. In the rare station list, another spot for a station already worked on that band preserves the contact’s UTC time.

The top panel shows the frequency, band, mode, UTC time and RX/TX state. The band next to the mode is the one WSJT-X reports. **Start** shows the selection for the next time you arm AutoPilot. The **ⓘ** button opens the installed version’s release notes, credits, licenses and source links. The **DF** graph plots the last 30 seconds of decodes by audio frequency. Bar height represents the signal-to-noise ratio.

**AP1 indicator.** The top panel shows the revision reported by the running WSJT-X instance. Hover over the orange exclamation mark to compare the reported and expected revisions. The warning does not interrupt a QSO. In the next release, R1 will still support local CQs with this warning. Remote arming and the station test will require R2. **About** identifies the bundled companion.

**Decisions** shows the three most recent events. It also lists up to three rejected callsigns with reasons, also shown on the phone. Next to it, **Report** shows results for the current session, the current UTC day or the last 7, 30 or 90 days. QSOs imported from the ADIF log count toward the totals. Only replies sent by AutoPilot count toward the reply success rate.

## Full guide

[Station](#station-and-ap1) · [Operating profiles](#operating-profiles) · [Replies](#choosing-who-to-work) · [CQ](#experimental-automatic-cq) · [Diagnostics](#diagnostics-and-simulation) · [Bands](#band-rotation) · [DX Hunt](#dx-hunt-and-qsls) · [Logbooks](#logbooks-and-missing-qsos) · [Radio](#radio-and-protection) · [Android](#android-remote-control) · [Troubleshooting](#troubleshooting)

In **Preferences**, press **Ctrl+F** to find a setting such as `SWR`, `Wavelog` or `rotation`. Use the language button in the title bar to switch languages.

### Station and AP1

**Windows and Hamlib.** If the connection to the local TCP port times out, AutoPilot checks whether it can reserve the port exclusively on `127.0.0.1`. It starts `rigctld` only if that check succeeds. An existing service must report the configured CAT port and baud rate. If the check fails, keep the radio in receive mode and follow [Troubleshooting](#troubleshooting).

**Stopping traffic.** Stopping cancels queued actions and asks WSJT-X to halt TX. With compatible Hamlib control, AutoPilot also requests PTT off and checks the result. If the stop remains unconfirmed, check the radio and CAT link before rearming. F12 works inside the AutoPilot window and its dialogs. It is not a system-wide shortcut.

**Coming soon · TX watchdog timing in AP1-CQ1-R2.** WSJT-X measures elapsed time using a monotonic clock (`std::chrono::steady_clock`). The timer starts when **Enable Tx** turns on and restarts whenever the watchdog resets, including when the message actually transmitted changes. Receive intervals between frames count while **Enable Tx** stays on. Repeating the same message does not reset the timer.

For example, setting **WSJT-X → Settings → General → Tx watchdog** to **4 minutes** gives **240 seconds** from the last start or reset, regardless of the starting second on the clock. The duration remains configurable and the update preserves your setting. Keep the protections active. The fix leaves **Enable Wait features** and the tune watchdog unchanged.

**WSJT-X TX watchdog.** When a new watchdog alert interrupts a contact, AutoPilot discards queued replies. If TX is active or enabled, it requests a stop and waits for fresh RX confirmation with TX disabled. Even if WSJT-X already reports RX, AutoPilot waits at least one period from the alert (15 s in FT8, 7.5 s in FT4). If RX remains unconfirmed after 2 s or WSJT-X turns **Enable Tx** back on or reports a transmission during the pause, AutoPilot requests another stop and disarms. During this pause, new decodes cannot trigger a reply, even for direct calls or rare stations. AutoPilot does not queue them for later.

**Dial frequency after a watchdog alert.** During the pause, if two WSJT-X receive reports at least two seconds apart show the same shifted dial frequency on the same band, the panel shows both frequencies and the difference in Hz. The visual warning clears when the original frequency returns, the receive dial changes again or tracking ends. Compare the WSJT-X and radio dials. This difference alone cannot establish what caused the stop or which RF frequency was actually transmitted.

**Preferences → Station → Station setup** reopens the first-run assistant. It reads local WSJT-X and AP1 profiles, shows the configured radio and available COM ports, and suggests a callsign and a local UDP port. Check the profile name. The assistant does not open a serial port or change WSJT-X. Save your preferences to apply the changes.

The first time AutoPilot starts the bundled engine, it copies your existing WSJT-X settings into a separate AP1 profile if that profile does not already exist. Your original profile stays intact. AutoPilot closes only the instance it started.

In **Preferences → Station → WSJT-X startup**, leave **Application** blank to use the bundled AP1 engine. To start WSJT-X yourself, clear **Start WSJT-X minimized with AutoPilot**. Check that the intended instance sends its decodes to the selected UDP port.

**Check the running version.** Look for the green indicator next to the band. In **Preferences → Log and tools → Diagnostics → Open logs**, look for `[WSJTX] revision=260818-AP1-CQ1-R1` for v1.0.44 or `[WSJTX] revision=260818-AP1-CQ1-R2` for the next release.

**AP1 recovery.** Before automatic startup, AutoPilot checks the path, recognizes the catalogued legacy AP1 executable and verifies the bundled build against its expected checksum. Other custom builds remain supported. The top panel confirms the connected revision. If a warning appears, finish the QSO and disarm. In RX, click **Use bundled version** (**Bundled AP1** on small screens) and confirm. Close WSJT-X yourself, restart AutoPilot and check the green indicator. The button saves the choice without closing the running instance. Reinstall AutoPilot if the bundled copy is missing or modified.

### Operating profiles

**Coming soon · Preferences → Station → Operating profiles.** The profile picker opens once after the first setup wizard or when the installer restarts the app, including after an update. **Keep my settings** is the default. The picker stays closed on regular launches.

**Presets** change only the three settings below. FT8 limits include the first transmission.

| Preset | Maximum initial calls | Maximum transmissions per QSO stage | Ranking |
| --- | ---: | ---: | --- |
| Balanced | 3 | 4 | Normal score |
| Quick calls | 2 | 3 | Strongest signal |
| Patient DX | 5 | 6 | Farthest first |

A **personal profile** also saves timers, reply and duplicate rules, DX priorities and targets, CQ settings, band rotation frequencies and schedules, adaptive options and the propagation filter. Your callsign, exclusion lists, radio settings, SWR and ALC protection, logbooks and keys stay unchanged.

1. Finish the QSO, disarm and apply any pending changes. Use **Save current profile** to give your settings a name. You can rename that profile, replace it with your current settings or delete it.
2. Select a profile and review the summary. To keep your current settings under a name, tick the checkbox before clicking **Use this profile**. AutoPilot checks that the station is idle and disarmed, then automatically keeps a copy of the previous operating settings, even without a name.
3. To go back, select **Before the last switch**. Each switch replaces this copy. AutoPilot stays disarmed. Check the mode and bands before arming it again.

Personal profiles and the previous settings are stored in `traffic-profiles.json` next to `settings.json`. A [settings backup](#backups-updates-and-support) includes active settings and ALC profiles. The operating profile library stays in its own file.

### Choosing who to work

In **Preferences → Replies**, set the receive threshold, blocklist, geographic preferences and rules for direct calls.

- **Stations already worked** — choose **Never**, **If the station calls me** or **Always**. To skip a callsign you have worked on any band or day, enable **Exclude all previously worked stations across all bands** and check the ADIF log path under **Log and tools → Logbook**.
- **Favor good propagation paths (SFI / Kp)** — AutoPilot uses SFI, Kp, time and distance to rank ordinary CQs.
- **Rare stations only** — filters out ordinary stations. To keep making regular QSOs while giving priority to selected targets, use **DX Hunt → Priorities**.

**Temporary priorities.** In **Decodes**, right-click each station to prioritize it. Eligible local CQs take priority in insertion order, even with DX Hunt off. An absent station does not block the next one. Priority direct calls and exclusions still apply. Click the priority indicator to remove an entry or clear the list. Logging a QSO removes only that station. Disarming clears temporary priorities and keeps the permanent DX watchlist.

**Stopping.** When armed, the starting band selector gives way to **Stop after this QSO**. AutoPilot finishes the current exchange, including the final transmission, then disarms even if the attempt fails. While waiting it accepts no new QSO and suspends normal rotation. If idle, it disarms immediately. **Cancel stop** resumes normal operation. **Disarm** remains available throughout.

### Selection, waiting callers and reports

**Busy bands.** Windows processes up to 16 packets per pass and checks the 8 ms budget after each new decode. A change in arming state or a status message ends the batch. Packets stay in arrival order. Final selection uses the priorities in effect when the window closes. The CQ audio frequency search keeps its clearance thresholds and distinguishes both periods.

Under **Preferences → Replies**, choose **Normal score**, **Strongest signal** (highest SNR) or **Farthest first**. Direct callers marked as priority, temporary targets and DX ranking come first. The regular score breaks ties.

Distance uses your own grid and the grid in the decoded message. Unknown distances rank last. A nonzero **Minimum CQ distance** drops CQs when either grid is missing. Direct callers are still eligible. Country centres are never substituted.

**Preferences → Replies → FT8 calls and repeats**

**Coming soon.** The fields count repeats **after the first transmission**. The new defaults apply only to new installations. Updates preserve your settings, including **No limit**.

| Setting | Repeats | Maximum including the first transmission |
| --- | --- | --- |
| **Initial call repeats** | 2 | 3 calls to the same station without a reply |
| **Repeats per QSO stage** | 3 | 4 transmissions at each stage of the exchange |

With **0**, only one transmission is allowed. **No limit** removes the cap for that field. Other safeguards remain active.

- **Counting.** AutoPilot counts one transmission per FT8 slot when WSJT-X reports an actual TX for that station. Multiple status reports for the same frame count once. Turning on **Enable Tx** alone does not count. Each advance in the exchange starts a fresh count. A reply to the third call still allows four transmissions at the next stage.
- **Dial shift.** The count follows the same station on the same band if WSJT-X reports a shift in 500 Hz steps, up to 2 kHz from the starting dial. This check can stop repeats. It never retunes the radio.
- **Last opportunity to reply.** At the limit, AutoPilot listens until about 0.5 s before the end of the RX slot. If the exchange has not progressed, it requests a stop before the next transmission. If processing runs late, it requests a stop as soon as it detects the missed deadline. Selection waits for confirmed RX with TX disabled.
- **Pause for this callsign.** After a stop at the limit, `stalled_qso_cooldown_seconds` controls how long to wait before calling that station again (default 300 s or 5 minutes). AutoPilot can select another station as soon as RX is confirmed. Final 73 retries after a repeated RRR or RR73, cycles without progress and the WSJT-X TX watchdog keep their own rules.
- **Finishing a QSO.** Contacts logged by WSJT-X stay in the history. To close the current exchange, the log entry must match the station, band, mode and timing of that exchange. Audio offsets are accepted. AutoPilot retries a final 73 only within the retry window, while WSJT-X is receiving with TX disabled and no other station selected. If WSJT-X has yet to confirm a return to RX after the final transmission when the safety timeout expires, AutoPilot requests a halt and disarms.
- **Maximum queued call age** keeps direct callers for 1 to 600 s from the latest decode (default 30 s). Choose 120 s for two minutes. After 15 s AutoPilot needs a fresh decode before replying.

In the exclusions group, enter comma-separated callsigns. **Do not call** stops AutoPilot from initiating contact with these stations. **Ignore their direct calls** blocks incoming calls only. **Exclude both ways** keeps the previous blacklist. No priority overrides these exclusions.

All three fields accept an exact callsign, a prefix (`DL*`), a suffix (`*/R`), an entity (`DXCC:EA8` or `DXCC:Canary Islands`) or a continent (`CONT:NA`). Use AF, AN, AS, EU, NA, OC or SA. Country and continent depend on local CTY data. Unknown stations remain eligible under those two criteria. Outgoing exclusions also apply to remote targets.

The queue shows the age of the last direct call. Hover for all callers. Stale decodes must be refreshed. Entries expire after 30 seconds without an update by default. A band or mode change or a WSJT-X Clear can also remove them. During a QSO, only clicking **QRZ** opens the browser.

Session details show the last pair of reports and the median **received − sent** difference in dB. For example, −12 sent and −8 received gives +4 dB. Only complete numeric FT8/FT4 pairs logged by WSJT-X count. This difference alone cannot diagnose station performance.

### Experimental automatic CQ

On Windows, **Arm** uses the visible tab. **Replies** answers eligible CQs even if automatic CQ was previously enabled. **DX Hunt** starts or resumes hunting with the displayed priorities and keeps an existing targeted hunt. **CQ** uses the selected mode below. Arming from Replies or CQ stops any running hunt after confirmation.

**After a dial, mode or WSJT-X instance change**, AutoPilot clears candidates and queued callers from the previous session. A fresh decode is required even on the same band. A quick reply to a rare station also waits for settling and attenuation confirmation.

**Decode mode.** A message with a missing, unsupported or mismatched mode cannot trigger a reply or finish the QSO. When choosing a CQ audio frequency, AutoPilot also avoids signals labelled `FT8` in full on both even and odd periods. Only the WSJT-X `~` marker can establish an FT8 listening period.

**Invalid time or frequency offset (DT or DF).** For replies, AutoPilot preserves the exact decoded audio frequency from 1 to 4,000 Hz. The absolute time offset must be less than one period, 15 s for FT8 or 7.5 s for FT4. An invalid DT blocks a reply. If the DF is usable, CQ avoids that signal on both even and odd periods without counting the frame as a valid listening period.

**Band excluded for high SWR.** Arming on the current dial is refused even without automatic profiles. Choose another band under **Start**. Manually returning to an excluded band during operation disarms AutoPilot. In CQ, MIX and alternating modes, an available CAT reader must confirm the primary FT8 dial before a CQ or reply. **Replies** retains its secondary frequencies.

Check **Starting mode** before confirming. Switching tabs while waiting for the dial frequency cancels the request. Once armed, **Active mode** remains visible while you browse other tabs. Disarm before choosing another mode. On Android, the **Traffic** selector remains independent of the tab displayed on the PC.

In **CQ**, select a mode and the TX DF search option. Arming from this tab applies the confirmed choice. **Apply** saves it without arming. **Cancel** restores the previous choice. These changes preserve session SWR exclusions.

Select **CQ and direct callers** to call at most once every 30 s. In **Alternate CQ and replies**, AutoPilot sets aside every other cycle for ordinary replies and spaces CQs at least 60 s apart. Active hunting suspends CQ.

In **MIX**, AutoPilot processes local decodes under your reply rules. If no eligible candidate remains when collection ends, it can call CQ. If decoding is still in progress or the decision window has closed, CQ waits for another slot. A spot alone never triggers a reply.

In **CQ and direct callers**, PSK Reporter spots remain visible. Neither a rare callsign nor an unconfirmed DXCC entity triggers a band change. AutoPilot only replies to stations calling you directly, even if you have temporarily prioritized another callsign. Scheduled rotation continues even when no TX DF is clear. Starting a hunt manually suspends this mode. Spot tracking remains available in MIX, in alternate mode and when automatic CQ is disabled.

**CQ → CQ timing** · Minimum initial listening per band is 30, 60, 90 or 120 s (default 60 s). Choose 1 to 20 CQs per series. Set the interval between CQ starts and the pause after the last TX slot from 30 to 600 s in 30 s steps. The next CQ must respect both delays and the new parity. **Earliest CQ** counts down in minutes and seconds assuming enough decodes. A dash means no estimate is available. A direct caller or a busy TX DF can still delay TX.

**By default, after three unanswered CQs**, AutoPilot listens for 30 s following the end of the third TX slot and switches from even periods (seconds 00 and 30) to odd periods (15 and 45), or vice versa. Alternate mode keeps its additional 30 s cycle for ordinary replies. An eligible direct caller takes priority, resets the counter and cancels the planned switch. Even periods remain the default after a band change. In v1.0.39, automatic search may select odd periods when even periods are crowded.

A direct reply in the receive period following a confirmed CQ overrides an earlier observation of that caller working someone else. A conflicting exchange in the same period, a cooldown after an abandoned QSO or an exclusion still blocks it. The R1 companion uses **Quick Call** even with **Hold Tx Freq** off.

**Primary frequencies only.** In CQ, MIX and alternate modes, replies, rotation and hunting also stay on primary FT8 frequencies. Custom frequencies are ignored in these modes. On 20 m, for example, AutoPilot uses **14.074 MHz** and excludes 14.090 MHz. From a secondary channel, select a starting band to move to its primary before the first call. **Current** refuses to arm. Manually moving to a secondary channel disarms AutoPilot. To return to normal replies, disarm and arm again from **Replies**.

Use [AP1-CQ1](docs/AP1-CQ1.md) locally in standard FT8 mode with the correct callsign and grid, the first message tab and the standard “CQ CALL GRID” Tx6. Check frequency, antenna and power before arming. If the companion is incompatible, stay disarmed and check your AP1 version.

**Choosing the TX DF.** By default, allow at least one minute of listening after arming or changing bands. Each CQ requires reliable decodes in at least two periods per parity, including the most recently completed period. The 30 s option reduces this minimum to one per parity. The most recent period is still mandatory. A period already in progress on arrival does not count. The two-minute history can include one extra 15 s period during the switch because the radio cannot listen while transmitting.

The TX DF stays between 500 and 2,500 Hz. For the first CQ, AutoPilot keeps the current setting if it is **at least 150 Hz** from every decoded signal. A fixed TX DF always requires this clearance. If clearance is insufficient and **Find a clear audio frequency for CQ** is enabled, AutoPilot picks the point farthest from the signals, with **at least 90 Hz** of clearance. It then keeps the previous CQ tone as long as those 90 Hz remain available, even across a parity change. Uncertain or late decodes can rule out a frequency.

**Search by parity.** AutoPilot prefers a gap clear on both sequences. If the best even clearance is below 150 Hz, a larger usable odd gap can delay the first CQ by 15 s. When no common gap qualifies, the 90 Hz minimum applies to the transmit sequence. An opposite-period signal can therefore appear at the same spot on the waterfall. Uncertain, partial or late decodes block both sequences. AutoPilot checks again before transmitting. Fixed TX DF still requires 150 Hz on both sequences.

If no suitable tone is available, CQ waits. Two minutes of failed clearance checks with sufficient decodes can trigger a move to the next eligible band if rotation is enabled. UTC windows, SWR exclusions, receive checks and primary frequencies still apply. Without an eligible alternative, CQ keeps listening. Missing decodes alone cannot trigger this shortcut. The display indicates whether the fixed TX DF is busy or the search found no tone with 90 Hz of clearance. The log records waits and frequency choices. Keep an eye on the waterfall because AutoPilot only sees decodes from WSJT-X. Failure to confirm TX or the return to RX triggers a safety stop.

**Five-minute diagnostics.** The panel counts CQs for which WSJT-X reported both TX and a return to RX on the current band. It displays the latest slot outcome. Hover over the summary to see counts by reason and estimated clear ranges between 500 and 2,500 Hz. Decode end is measured in milliseconds relative to the FT8 slot boundary. A positive value means decoding finished late. A dash means no measurement is available. TX status does not measure radiated power. In v1.0.39, the PC and phone show the minimum listening time remaining, the next possible slot, the nearest signal to the TX DF and the best clearance per parity. For example, **40/90 Hz** means 40 Hz available with 90 Hz required. New activity or a safety check may still prevent TX.

### Diagnostics and simulation

**Local history.** Session reports and band rotation query only the relevant parts of local history. The indexes use a little more disk space. At startup, AutoPilot skips distance calculations for known contacts and avoids rebuilding ADIF records for reports. Valid hours range from 00 to 23. For midnight, use `000000` with the new date.

**Timeline.** In **Report → Simulation**, check **My FT8 exchanges in order** and open ALL.TXT. The timeline groups up to 240 messages by attempt over the 24 hours ending at the selected UTC time, even after a gap in activity. Leave the field blank to end the 24 hours at the last valid FT8 entry in the file. Compare reports, repeats and the final 73. Callsigns in angle brackets are recognized. A 73 alone does not prove a QSO was logged. Playback stays local and does not control the radio.

Choose **Feedback → Create a local ZIP without sending it** to review diagnostics before sharing. Alongside incident captures, the archive includes up to 192 event codes from the last three minutes, without raw messages. The GitHub form opens separately. While disarmed, AutoPilot still shows candidates without counting previews as TX failures.

**Decisions** shows the active mode and why the station is waiting. The latest command includes the UTC time and callsign or CQ. Check for a rejection, then look for **Enable Tx**, TX and the return to RX reported by WSJT-X. After 31 seconds without a matching TX, check Quick Call and AP1. **PTT —** means the reading is unavailable. Check output power on the radio. The anonymous ZIP includes yes/no indicators for these steps without callsigns or message text.

**TX incidents.** A rejected, failed or interrupted command, an unconfirmed CQ or a reply without observed TX after 31 seconds triggers a local capture. **Decisions** shows the number held in memory. The diagnostic ZIP includes up to five incidents per session for the current session and available records from the previous one. Each contains at most 32 events over 90 seconds, with relative times and predefined codes. No TX retry or automatic upload.

In **Report → CQ and QSO results**, a CQ counts after WSJT-X reports TX then RX. The rate measures the share of CQs followed by at least one valid direct caller in the next slot. Multiple callers count once per CQ. Completed and abandoned attempts refer to replies sent by AutoPilot. An ongoing exchange is excluded from abandonments. The new counters do not infer historical CQs or abandonments from ADIF.

In **Report → Simulation**, open the local ALL.TXT file from the WSJT-X log directory. To review an older session enter a UTC end time in YYMMDD_HHMMSS format and select **Replay**. Compare the last 120 FT8 RX slots up to that time with the TX recorded in the next slot on the same dial. Select a row to inspect rejections. Choose **Direct callers only** to exclude incoming CQs.

**My filters, priorities and local logbook** applies a copy of current settings, including session priorities and active DX Hunt targets. Only local QSOs logged before the simulated slot count as duplicates, following your band and date rules. Replay reuses lookups within each run. Click **Replay** again to include logbook changes. Clear this option to compare with basic selection.

Each slot is independent and assumes an idle station. Settings and DXCC confirmations reflect the start of the replay. Historical spots, rig readings and full QSO sequences are not reconstructed. Replay sends no radio commands and never writes to the logbook. An armed live session continues independently.

### Supervised FTX‑1 background test

**Coming soon.** The station test will require **AP1-CQ1-R2**, including the receive-only check.

Add `--power-trace` to log the raw voltage (VDD) and current (IDD) indicators in receive. During an authorized transmission, `[POWER-TRACE]` lines alternate these readings after protection checks and include elapsed time, audio offset, attenuation, output power, ALC and SWR. Compare readings within each frame and exclude PTT release. The 0–255 CAT scale does not give volts or amps. This option alone cannot start a transmission and does not change drive control. An unavailable reading ends the test.

For a Windows source installation with the GUI dependencies installed, close FT8 AutoPilot while receiving. From the project’s Python environment, run `python -m wsjtx_autopilot.station_test --band 20m --watts 65`. This checks the current band, AP1 link, PTT and power setting, prints the log path and exits without arming. An occupied UDP port prevents startup.

**Only with the operator at the radio**, add `--live --seconds 360` to allow a band change in receive followed by real FT8 replies on the primary dial. Set the power on the radio beforehand (65 W maximum). AutoPilot compares CAT and Hamlib setpoints and requires an audio profile and a band permitted by the rotation schedule. SWR and ALC protection remain active. The session sends no CQs, runs no tuning cycle and makes no further band changes. Real contacts use the configured logbooks.

The duration ranges from 90 to 600 seconds. The final minute is reserved for the current contact. At the deadline AutoPilot requests a stop even during an unfinished contact. The first WSJT-X watchdog trip ends the test without rearming. To interrupt the session, press Ctrl+C in its terminal or run `python -m wsjtx_autopilot.station_test --stop` in a second terminal in the same environment. It prints the path to the `DISARM_AUTOPILOT` file created in the active profile. Verify the return to receive before removing the file to allow future arming. Test mode also monitors FT8-AutoPilot when data is still stored in WSJTX-AutoPilot. F12 only works in the desktop interface. Monitor the radio, keep a physical cutoff within reach and check that it returns to receive.

### Band rotation

Set **Start** while AutoPilot is disarmed. **Current** keeps the displayed frequency. Selecting a band leaves the radio untouched until you confirm arming. If the radio is outside the usual FT8 frequencies, keep WSJT-X in FT8 mode and the radio in receive mode. Select **20m**, for example, then click **Arm** and confirm. AutoPilot requests 14.074 MHz (or your configured frequency) and waits for WSJT-X to confirm the frequency and, when required, the TX profile. If confirmation fails, AutoPilot disarms.

**After startup or a settings change.** If the dial frequency is missing, AutoPilot asks WSJT-X for it on the first heartbeat and ignores replayed decodes. With a starting band selected, click **Arm** once. AutoPilot stays disarmed and waits up to 15 seconds before showing the confirmation prompt. You can click **Cancel**. If the wait times out, check the UDP connection and the WSJT-X dial, then try again. No frequency change is sent without confirmation.

The selection stays in place for the next time you arm AutoPilot during the same session. It leaves the rotation list and mode unchanged. Bands excluded for high SWR remain blocked. Selecting a starting band does not trigger automatic antenna tuning.

In **Preferences → Bands**, select the bands your antenna supports for adaptive scanning and DX hunting. **Scheduled rotation has its own list.** Check that list before arming as well.

| Mode | When the band changes |
| --- | --- |
| **Manual** | You choose the band. To stay there, also pause DX hunting and remote station tracking. |
| **Activity-based** | AutoPilot considers recent decodes and, if enabled, your local results at the same UTC hour over the past 30 days. |
| **Scheduled rotation** | AutoPilot follows the list in the order and at the interval you set. |
| **Activity and rotation** | Adaptive scanning stays active. The scheduled interval replaces the maximum time on a band. |

**UTC windows.** In **Preferences → Bands**, select scheduled rotation or the combined mode and fill in the band order. Under **UTC windows**, choose a band, check **Limit** and set its start and end. For example, use 08:00–18:00 for 20 m and 18:00–08:00 for 40 m. The end time is excluded. Unchecked bands in the list are available all day. With no limits the previous behavior is unchanged.

With any limit enabled, automatic band changes including DX Hunt stay within the open bands on this list. Overlapping windows keep the programmed rotation order. AutoPilot finishes an ongoing QSO before leaving a closed band. If all windows are closed it waits in receive mode and shows the next opening when available. SWR exclusions still apply. With radio profiles enabled, a band without a saved profile can enter rotation when learning is available. UTC windows and DX Hunt follow this rule.

With learning enabled in activity-based mode, listening time matters. Silent minutes count, the last seven days carry more weight and brief openings have less influence. Hover over the next band to see the sample duration and stations decoded per minute at this UTC hour. Scheduled order and SWR exclusions still apply.

If you request a frequency change on arming, the rotation timer starts when WSJT-X confirms the frequency. If the starting band is outside the list, scheduled rotation then moves to the first available band on the list. With **Current**, the timer starts on arming. A manual band change also restarts it. An ongoing QSO, enabled TX or a radio that is still settling delays the switch. If the requested frequency is not confirmed, AutoPilot disarms. Bands excluded for high SWR stay out of rotation for the session.

**After TX.** Scheduled and activity-based rotation wait at least two seconds after the return to receive mode. When Hamlib controls the dial, AutoPilot checks the radio again when WSJT-X reports the target. Automatic replies stay on hold until both agree and any required TX profile is ready.

If confirmation is missing after the timeout (five seconds by default), **Retrying via AP1** indicates a single retry. This requires a recent AP1 heartbeat, confirmed PTT off and both dials on either the original or the requested frequency. If the second check fails, AutoPilot disarms. Check the radio, WSJT-X and the CAT connection before rearming.

**Window closes during a band change.** AutoPilot checks the destination until the TX profile is confirmed. If the window closes after a band change request, the radio may already have moved. AutoPilot cancels the retry, disarms and displays **UTC** next to the unconfirmed frequency. Check both dials and select an open band before rearming.

### DX Hunt and QSLs

In special calls, **LOCAL DECODE** expires after 60 seconds and clears on a dial change, mode change or disconnect. PSK Reporter spots expire independently by band using your configured timeout. Hover over the row for UTC times. The hunt status shows the age of the last successful HamQTH check and flags delays. A prior spot never counts as a local decode.

**DX Hunt → DXCC → Refresh Wavelog** reads the selected profile. Each entity counts once per band and once overall. A confirmation applies to the band of the matching QSO. Select a row to see which entities still need confirmation. Identification uses the local CTY file or prefix rules. Unclassified QSOs are counted separately. This view does not send anything.

1. Under **DX Hunt → Priorities**, enter targets such as `3Y0K, TM*, EA8, Japan` to track a callsign, a prefix, a DXCC entity and a country. You can leave the list empty. Add `@JN` for the whole field or `@JN29` for a single square. The @ distinguishes a grid from a prefix. A remote spot uses the transmitting station’s locator. A local decode is still required to call.
2. Set the priority order. By default, **Watchlist** comes first, followed by **Missing DXCCs** and **Special callsigns**. Among DXCC entities, those you have never worked take priority over those you have worked but have yet to confirm.
3. Click **Start hunting**. Arming is a separate step. Click **Pause** to edit the list or **Stop** to restore your usual reply settings.

**One target on several bands.** The hunt keeps the latest spot for each callsign and band. It uses your priorities first, then the freshest report, then the configured band order to break ties. If 15 m is excluded for SWR, a valid 20 m spot remains available. A report from another receiver never replaces the local decode required before calling.

Direct calls still take priority. AutoPilot waits for the current QSO to end before changing bands, then listens for the target for **1 minute**. If it gets no usable decode, rotation resumes and the same callsign cannot trigger another band change for **5 minutes**. You can still reply if you decode the station locally.

**Spot-driven frequency changes.** After a transmission, both DX Hunt and Replies observe the same two-second RX settling period used for band rotation. AutoPilot then checks the spot and dial frequency again before any QSY.

To identify countries, AutoPilot uses the `cty.dat` file selected under **Log and tools → Logbook**, if available, together with a built-in prefix list.

**Directed CQs.** When the file omits a DXCC number, AutoPilot compares primary prefixes. Two empty fields never qualify as a match. For example, in mainland France the filter accepts general calls, `CQ F` and `CQ EU`, and skips `CQ RU`, `CQ DL` and `CQ JA`.

**DX Hunt sources.** The PC can run without a spotting account or API key. Missing DXCC priorities still use your Wavelog logbook.

| Source | How it is used |
| --- | --- |
| [PSK Reporter](https://www.mqtt.pskreporter.info/band.html) | Live FT8 reports on allowed bands during a hunt. Transmitter locators support grid targets. |
| [HamQTH](https://www.hamqth.com/developers) | On refresh and about once a minute during mixed hunting, the PC checks up to 200 recent digital spots. It keeps explicit FT8 reports whose frequency matches the band. |
| [Public afu.tools calendar](https://afu.tools/en/api) | Current DX announcements, cached for 12 hours. An announcement alone never grants priority. Hover over a row to see original sources. |

**Special callsigns** combines observations into one row per callsign after matching a current announcement to an FT8 report. Hover over a row for bands, UTC times and sources. Spots outside the calendar can still match personal or DXCC targets. Double-click a station or select **Track all** to switch to exclusive tracking.

If a feed fails, the panel identifies it. The saved calendar can be used for up to seven days within the activity dates. Valid observations remain visible. Cached history alone cannot trigger a new band change. A fresh spot can direct listening to an allowed FT8 frequency. Only an eligible local decode permits a reply.

An existing [afu.tools key](https://afu.tools/en/api) remains optional and adds historical data. Leave it empty under **Preferences → Replies → Special callsigns and DX Hunt** to use public feeds only. The history setting limits the observations kept. The cluster may cover a shorter period.

After [setting up Wavelog](#logbooks-and-missing-qsos), open **DX Hunt → Pending QSLs**. Select a callsign and click **QRZ** to open its profile. **Requested today** records today’s date without sending a request. Double-click a date or note to edit it. Once Wavelog records a confirmation by any method, the entry disappears at the next sync. Notes stay on this PC.

[Detailed DX Hunt and QSL guide (French)](docs/CHASSE_DX_PROJET.md)

### Logbooks and missing QSOs

Open **Preferences → Log and tools → Automatic logging**. All destinations are off by default. Once enabled, they receive new QSOs logged by WSJT-X on this PC under your callsign, **even when AutoPilot is disarmed**. A decode, a 73 on its own or an ADIF import never triggers an upload.

AutoPilot ignores a `QSOLogged` notification if the remote callsign or mode is missing, the frequency is zero or a timestamp cannot be converted to UTC. The notification cannot close the current QSO or mark the station as worked. The grid and signal reports remain optional.

**Duplicate checks at startup.** Synchronization reads the ADIF log in blocks. If WSJT-X is still writing the last contact, AutoPilot waits for the next sync to read the complete record. For the daily filter, a QSO that ends after midnight UTC counts on the day it ends, just as it does during live operation. If the end time is missing, AutoPilot uses the start of the contact. Wavelog catch-up still identifies the QSO by its start date and time.

| Destination | Setup |
| --- | --- |
| Wavelog | API v2 URL, token and station profile number |
| QRZ Logbook | Logbook API key and a compatible subscription |
| LoTW | TQSL application, valid certificate and exact station name |
| Log4OM | Local `ADIF_MESSAGE` UDP input, suggested port `2235` |
| ADIF file | An `.adi` or `.adif` file separate from the WSJT-X log |

**Read-only Wavelog access.** Search for `Wavelog` with **Ctrl+F** to display the fields without enabling uploads. DXCC hunting and QSL tracking require `station:read`, `qso:read` and `confirmation:read`. Add `qso:write` only if you want to upload contacts.

Avoid sending the same QSO to a logbook from multiple programs, particularly Wavelog Gate. To recover a missing QSO, open **Wavelog catch-up**, choose the UTC date range and click **Compare**. Check the station profile and select the contacts you want to upload. **Upload selected** checks again for duplicates. If an upload fails, open **Delivery history** and check the destination logbook before retrying.

**Duplicates and retries.** For each configured destination, the local queue identifies a QSO by both callsigns, UTC start date and time to the second, band and mode. Changing the audio offset on the same band does not create another upload. If you retry an interrupted upload, a late result from the first attempt can no longer overwrite the retry result. Always check the remote logbook first, since it may have accepted the original upload without confirming it.

### Radio and protection

**Last TX.** For example, `PO 41.0/65 W · ALC max. 0.27 · 42.8 → 39.2 W` means a median output of 41 W with 65 W requested. The arrow compares the medians of the first and last three usable readings. It requires at least nine uninterrupted valid power/ALC pairs, with PTT observed on and no conflicting PTT reading. A final zero at release is ignored. This comparison is for diagnostics only. The `[HAMLIB] TX measurements` log entry also shows starting and ending attenuation.

The anonymous ZIP reports separate counts for PTT release timeouts, command rejections and transport errors. The `ptt_rx_after_failed_command` counter shows how many failed commands were followed by a confirmed PTT-off reading.

- **FTX-1 PTT release.** AutoPilot sends the stop request to WSJT-X AP1 and then to the radio. For a recognized FTX-1, it allows up to 100 ms of extra time for the stop acknowledgement, giving 350 ms at the default setting. Split replies share the same deadline. AutoPilot checks PTT independently of the acknowledgement. The log separates acknowledgement time (`ack_wait_ms`) from verification time (`readback_ms`).
- **Unverified SWR during TX.** With SWR protection enabled, a missing or invalid SWR reading at 1 W or more breaks the run of low-power frames and prevents profile validation for that frame. Protective reductions remain available. A zero reading as PTT releases does not block the next frame.
- **Incomplete Hamlib readings.** A single gap in power or ALC readings or a dip below 1 W during a frame resets the low-power count and prevents saving the drive level. A single trailing zero is allowed. A malformed power setting from Hamlib also blocks a drive increase. Protective reductions keep priority. ALC-only control remains available when the radio does not support conversion to watts.

**Frame-by-frame FT8 power control on the FTX-1.** AutoPilot uses this control when it identifies an FTX-1, ALC control and SWR protection are enabled, and Hamlib reports the power setpoint in watts and a numeric SWR. Drive stays fixed during transmission. AutoPilot uses frames from normal operation.

- **Starting level by band and power.** A single complete, stable frame near the setpoint can establish the starting audio level. The setting learned on 20 m at 50 W stays separate from the one for the same band at 65 W.
- **If there is no matching starting level**, an older band-wide protective setting may apply too much attenuation. AutoPilot can start from the validated reference with two extra steps of attenuation (0.2 dB). Receive checks and the session’s protective limits take priority.
- **On each return to receive mode**, one complete frame with reliable readings is enough to adjust drive. With the default step and low ALC, AutoPilot can reduce ATT by up to 6 steps below 65% of the setpoint, 4 below 75%, 2 below 80% and 1 near the target. Lower ATT increases drive. AP1 must confirm each adjustment.
- **Required readings.** AutoPilot checks PTT, simultaneous power, ALC and SWR samples, and agreement between the Hamlib and radio power setpoints. With 5 to 9 valid readings, or SWR above 1.5 but below the configured limit, drive can increase by just one step. An incomplete frame, a missing reading or an ALC peak blocks increases.
- **If an adjustment makes things worse**, AutoPilot can return to the last good level. With 50 W requested, it may hold 40 to 45 W if ALC limits the increase or if more drive causes power to drop. ALC and SWR protection take priority.

**Standard control.** The existing rules still apply if the radio is not identified as an FTX-1 or the mode is not FT8. After a substantial drive cut confirmed by AP1, three stable frames at 80% to under 85% of the setpoint can establish a separate protective start. Open **Radio details → ALC profiles** to compare the starting level and validated reference. If the saved profile cannot be sent or AP1 does not acknowledge it, automatic operation stays blocked even after a manual band change.

**Reading the ALC relearning counter.** The counts below describe standard control. Frame-by-frame FT8 control can adjust drive without waiting for two or three transmissions. Percentages refer to the requested power.

| Display | What it tracks |
| --- | --- |
| **Low power** | 1/3 or 2/3 before a possible audio adjustment. After a saved protective start, 1/2 means the first FT8 frame in the pair qualifies for a faster adjustment. |
| **Protected start** | Three qualifying frames from 80% to under 85% can establish a conservative starting level. |
| **TX in range** | Three qualifying frames between 85% and 103% can validate the new reference. |

When no count is active, **Minimum target** shows the lower validation threshold in watts. **Waiting for readings** appears if the setpoint is unknown. A transmission interrupted before any readings resets the count. Any frequency change discards the readings and resets the count, even on the same band.

**Provisional ATT after a dial shift.** In FT8 on the FTX-1, the attenuation (ATT) confirmed by AP1 during protected relearning can remain well above the band reference. If the dial shifts within the same band, for example on 20 m, the panel shows **Relearning paused** and the original frequency. Drive cannot increase on the shifted frequency. The visual warning after a watchdog alert is independent.

1. Relearning can resume only on the original FT8 dial frequency within the same armed session. Once the QSO and any pause have ended, the panel shows **Waiting for RX/AP1 confirmation**. AutoPilot waits for two stable RX reports at least two seconds apart with no TX scheduled.
2. Before and after querying AP1, AutoPilot checks the CAT frequency, PTT off, numeric SWR support and unchanged power setpoint. The same AP1 instance must confirm the exact ATT in under two seconds. This read-only check leaves the slider and profile untouched and never rearms AutoPilot, changes frequency or starts a tuning cycle.
3. The count restarts at zero. Only new, reliable frames count. Standard relearning requires three before a drive increase. Disarming or moving the slider manually cancels the pending restart.

If **Resume unconfirmed** appears, drive increases remain blocked. Check the AP1 connection. For an unexplained **ATT deviation**, compare the current level with the reference in **Radio details → ALC profiles** before changing gain.

**FTX-1 setup.** For automatic profile learning, enable Hamlib, SWR protection, automatic ALC control and per-band audio attenuation restoration. Under **Preferences → Radio → Transmission**, check the tuner setting. **As reported by the radio** follows the FTX-1 selection. Monitor the first transmission and leave the audio slider unchanged.

Set the radio, CAT port and baud rate under **Preferences → Radio**. Audio control and protection settings are under **Transmission**.

**External ATU-100 tuner · experimental.** This option is off by default. When enabled, WSJT-X AP1 can transmit a carrier after a band change. Monitor the radio. AutoPilot requests a stop five seconds after the initial request, even if the start acknowledgement is delayed. If the start is unconfirmed at three seconds, the stop is unconfirmed at eight seconds or the dial changes, AutoPilot requests a stop and disarms. Software deadlines cannot guarantee a physical cutoff. This option is independent of the FTX-1 internal tuner.

**Audio level confirmation.** If the level is unknown when you save a profile, AutoPilot waits up to two seconds for the same WSJT-X AP1 instance to reply. A change of frequency, mode or instance, an active transmission or a scheduled TX cancels the save. A late reply can refresh the displayed level without changing the profile. To try again, wait until the radio is receiving and save the profile again.

- **ALC profiles.** See **Radio details → ALC profiles**. With restoration enabled, existing profiles take precedence. AP1 must confirm the stored level within two seconds of arming.
- **First visit without a profile.** When arming or changing bands, AutoPilot checks PTT, the CAT and WSJT-X dials, requested power and numeric SWR support in receive mode. It asks AP1 for at least 6 dB of attenuation and 0.6 dB more than the highest validated attenuation. Without a reference it starts at 7 dB. Any higher current attenuation is retained. Traffic waits for AP1 confirmation. USB MOD gain stays unchanged.
- **Band profile learning.** AutoPilot uses normal transmissions. Under standard control, validating the reference requires an observed active PTT, at least three reliable simultaneous power, ALC and SWR samples, and a majority of power readings within the 85–103% target range without warnings. In FT8 on an FTX-1, the first stable frame in range can establish a missing reference. The **ATT by FT8 setpoint** column lists the starting levels learned separately for each power setting. Levels 12 or more steps from the reference are ignored at the start of a new session.
- **If learning fails.** Inconsistent meter readings interrupt traffic. Once receive mode is confirmed, rotation moves to another eligible band and skips the affected band until disarm. AutoPilot disarms if rotation is off or no other band qualifies. Zero power throughout the transmission, missing AP1 confirmation or uncertain PTT cause a safety stop. Excessive SWR still triggers normal SWR protection.
- **Power.** ALC control adjusts the audio level when the radio returns to receive mode. If Hamlib reports 0 W throughout a transmission sequence (at least three readings), an armed AutoPilot with ALC control enabled requests a TX halt and disarms. Check the power on the radio before arming again. A 0 W reading alone does not rule out an actual transmission.
- **FTX-1 Optima.** When AutoPilot detects the SPA-1 with Hamlib 4.7.0 through 4.7.2, it applies the [corrected Hamlib curve](https://github.com/Hamlib/Hamlib/commit/90ff19026d9690c0f10ad813bb9b9dcf38615ddb) to raw RM5 readings. For example, 50 maps to 5 W instead of 8 W. Invalid RM5 readings cannot validate SWR. Other configurations keep Hamlib’s watt readings. Power settings and safety thresholds stay unchanged.
- **Standard power range.** With normal ALC, the audio level stays put between 85% and 103% of the requested power, or 42.5 to 51.5 W for a 50 W setting. AutoPilot uses the median of valid readings for each transmission.
- **After an overload.** On the same band and in the same mode, AutoPilot keeps the stricter drive limit if Hamlib reports 64.999 W and then 65 W, for example. Readings from different setpoints do not count together towards a drive increase. The audio setting stays unchanged during the frame.
- **Standard audio adjustments.** A drive increase normally requires three consecutive low transmissions at the same frequency, mode, power setting and attenuation. Near the target (75–110%), ordinary corrections use 0.1 dB steps. A higher audio level is saved only after a stable transmission confirms it.
- **ALC peaks.** A single peak is reported for information. Intermittent peaks trigger a warning. Both prevent a gain increase. Sustained high ALC takes priority over power and reduces drive at the first return to receive mode. Sustained saturation causes a larger cut. AutoPilot avoids retrying an overloaded setting on the same band, mode and power setting during the session.
- **Standard ALC relearning.** If an automatic drive cut moves attenuation at least 12 steps (1.2 dB) above the validated reference, AutoPilot waits for AP1 confirmation in RX. Three consecutive in-range transmissions at the same dial frequency, mode, requested power and attenuation can establish the reduced setting as the new reference. Active PTT and consistent power, ALC and numeric SWR readings are required. An unsuitable transmission resets the counter. A brief declining peak at the start can be accepted when saving a reduction. It remains visible and prevents any increase.

**Standard protected start in FT8.** After a saved protective start, two stable low-power frames 28 to 32 seconds apart may allow an adjustment in RX. Depending on the readings, the step can reach 0.3 dB from 55% to under 65% of the setpoint, then 0.2 dB up to but excluding 80%. The configured step size remains an upper limit. Further increases require AP1 confirmation and a measured power gain. After a dial shift or an overload, three comparable low-power frames without peaks can restore up to 0.1 dB of drive.

Relearning never initiates a transmission. A manual slider change, band or mode change, disconnection or disarm cancels tracking. If you see “Drive increase blocked” outside relearning, check the profile and levels before changing gain.

#### FTX-1 recovery after a high SWR trip

**During operation**, AutoPilot requests a TX halt when SWR protection trips. It waits for WSJT-X to clear **Enable Tx** and for the radio to return to RX before starting a recovery tune. Under **FTX-1 tuner after a high SWR trip**, choose **As reported by the radio** to follow the tuner setting reported over CAT. Check the TUNE indicator before forcing a selection. An ordinary band change never starts a Hamlib tuning cycle.

**End of tuning.** AutoPilot polls every 200 ms when CAT permits. It discards stale readings if more than 400 ms separate consecutive RF samples or the last RF sample and the first zero-power reading. The tuner can report ready up to one second after the last RF sample. A new burst starts a fresh set of readings. The tuner must stay ready with the carrier off for at least 0.5 s. AutoPilot confirms RX, PTT off and restoration of the power setting. If a check fails, it disarms.

| SWR readings under RF | Action in v1.0.44 |
| --- | --- |
| Both final readings valid, fresh and below the limit | AutoPilot can resume on the same band after the remaining checks. |
| Both final readings valid, fresh and at or above the limit | AutoPilot excludes the band for the session and looks for another band. |
| Exactly one reading during the entire tuning cycle, valid, fresh and at or above the limit | AutoPilot excludes the band for the session as a precaution and looks for another band. |
| A lone low reading, stale, missing or conflicting data, or only one usable reading out of several | AutoPilot disarms and keeps the band available. Check the antenna system and match before rearming. |

A single reading never confirms a match. SWR at 0 W does not count. The log shows timing for each reading. [Station tests and replay of the short 10 m carrier](docs/TESTS_STATION.md).

**Successful tune on the same band.** If high SWR interrupts protected ALC relearning, AutoPilot reads the attenuation back from AP1 without changing it. It disarms unless AP1 replies with a valid value and the radio is in RX on the same dial frequency. Only new readings count and ALC and SWR protection remain active. Under standard control, only the first adjustment of up to 0.2 dB remains available after two frames following automatic tuning.

**After an exclusion.** In both cases AutoPilot tries the next eligible band in the configured order without tuning again. Only bands allowed for the antenna qualify. Scheduled rotation also requires a band on the schedule with an open UTC window. If none qualifies, AutoPilot disarms and keeps the exclusions.

AutoPilot checks RX, the UTC window and the dial reported by WSJT-X. If Hamlib handled the change, a fresh CAT reading must confirm the dial. With automatic profiles enabled, AP1 must confirm the new band’s drive level. AutoPilot then rechecks the window, dial and PTT. Missing or conflicting confirmation disarms AutoPilot.

### Android remote control

1. Click **Update** on the PC. On your phone (Android 8 or later), [download the FT8 AutoPilot v1.0.44 APK](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/FT8-AutoPilot-Android.apk) and open it to install. The demo runs without a station.
2. On the same network, select the PC’s private IPv4 address in the **Android** window. For remote access via Tailscale, connect both devices to the same private network and pair using the PC’s VPN address. If needed, allow TCP 47836 on that private network only. Never forward a public port on the router.
3. Display the QR code and scan it directly from the PC. The code works once and expires in two minutes. Keep it private. The phone encrypts the saved connection using Android Keystore. Windows protects its key and the token digest under your Windows account. The phone needs no logbook credentials.
4. Access starts in read-only mode. Allow Android controls on the PC to operate the station. To restore the connection and permissions when AutoPilot starts, enable that option on the PC. Otherwise resume the link manually. Restarting or updating the phone app preserves the pairing.
5. Before arming, check the expected AP1 revision (R1 in v1.0.44, R2 required in the next release), frequency, traffic mode, starting band and the PC’s rotation lists. Confirm on the phone. You can also control DX Hunt, tap a callsign to change its priority, stop after the QSO or request an immediate TX halt. Verify RX on the rig.
6. **Keep the app open and the phone unlocked.** After a remote arm, eight seconds without contact triggers a TX halt request and disarm on the PC. Check the rig to confirm RF has stopped. A locally armed session stays under PC control. Reconnecting never rearms the station.
7. If the address changes, resume the link on the new private address and update it on the phone. To change phones or remove access, revoke the phone on the PC. Only one phone can be paired. Forget the station on Android before pairing again.

The app checks for updates at launch and also offers a manual check. Disarm and confirm the download. The app checks SHA-256, package name, version and signing identity before offering installation. Android may ask you to allow this source and confirm installation.

#### Background alerts

Update both the PC and the phone. Allow Android notifications and enable **Background alerts** on the connected phone. Use the ongoing notification to stop monitoring. The service checks the station roughly every four seconds for logged QSOs, DX targets, SWR faults, unconfirmed returns to RX, disarms and lost links. Android or network outages may delay alerts.

Monitoring never extends remote arming. Keep the app in the foreground to control the station. Monitoring is optional and must be started again after the service stops. Pairing and the Tailscale network stay unchanged.

#### Phone band controls and SWR checks

- **Bands** offers primary FT8 dials. Disarm, wait for RX and confirm the destination. The PC uses CAT if available or local AP1 otherwise. Wait for dial confirmation. This does not start tuning or arm the station. Excluded bands stay blocked.
- **Rotation** lets you choose Manual, Activity, Schedule or Both. Tap bands in the desired order for each list and set scheduled dwell time in minutes. Select at least one band for each active list. Amber UTC windows are locked on the phone and edited on the PC. Save while disarmed. SWR exclusions are preserved.
- **Reply filters** controls previously worked calls, rare stations, favorable paths, special calls and unconfirmed DXCCs. Tap a decoded callsign to prioritize or temporarily ignore it.
- **SWR check** shows the threshold, exclusions and latest available readings. A reading without RF cannot confirm the antenna match. Once the fault is corrected, **Reset without arming** clears all session SWR exclusions and the fault. Arming is a separate action.
- **Measure SWR** transmits after confirmation. This experimental test requires a recognized FTX-1, Hamlib, SWR protection, the expected local AP1 revision (R1 in v1.0.44, R2 in the next release), a clear primary FT8 frequency and a disarmed station in RX. The PC verifies a setpoint of at most 5 W, then requests a stop after two valid readings, on the first high SWR reading or at 2 s. High SWR excludes the band. The test never starts the tuner.
- **Reading the test log.** After the stop request, look for `[SWR_TEST]` in the PC log. Each entry gives elapsed milliseconds, power in watts, raw SWR and the decision. Both `over_5.5W` (above 5.5 W) and `invalid_power` (missing or invalid power) trigger a stop. Only `accepted` readings count toward the SWR result. The `rm5` field shows the raw power reading when the correction is active.
- Run the first test at the radio with a suitable dummy load. During measurement, **Stop TX** is available on the phone and replaces **Arm** on the PC. The 2 s limit applies to the software stop request. Watch actual power and verify RX. If PTT or AP1 stop remains uncertain, stop locally and check the radio. Original power is restored only after the carrier stops and RX is confirmed. Results retain the test frequency and UTC time.

### Troubleshooting

If arming fails, follow the message about the mode, PTT, SWR, CAT, dial or TX profile. After sleep or a lost UDP session, wait for fresh Heartbeat and Status messages from the same WSJT-X instance. AutoPilot retries an unavailable UDP port and checks an enabled CAT link in receive mode. Check the dial and rearm manually. If the COM number changed, update it under **Radio**.

| Symptom | What to check first |
| --- | --- |
| **Hamlib could not confirm the CAT port or baud rate** | Stay disarmed in receive mode. Under **Preferences → Radio**, compare the COM port and baud rate with the radio settings. Check for another program using the port, then run **Test station** again. |
| CAT port missing from the Windows list | Check radio power, the USB data cable and the selected port. Run **Station diagnostics** again in receive with AutoPilot disarmed. If the port is listed, compare the configured baud rate with the radio setting. |
| **AP1 not detected** or no decodes | Check the WSJT-X instance, address and UDP port in the [quick start](#quick-start). |
| **!** next to AP1 | Finish any QSO and disarm AutoPilot. Select **Use bundled version**. Close WSJT-X in RX, restart AutoPilot and wait for the green AP1 indicator (R1 in v1.0.44, R2 in the next release). |
| Stations visible but no replies | Check both WSJT-X checkboxes, the armed state, filters and recent **Decisions**. |
| Start refused or frequency unconfirmed | Check that WSJT-X is in FT8 mode, the radio is receiving and **Enable Tx** is off. Check the CAT or AP1 connection and any SWR exclusions. Compare the radio’s frequency with the WSJT-X display before arming again. |
| Band unchanged | Read the reason for the delay in the main window. Check the allowed bands, ALC profiles and SWR exclusions. |
| Unexpected disarm | Open **Test station → Last TX**. AutoPilot disarms after more than 45 seconds without UDP traffic. Wait for the connection to return before arming manually. |
| QSL or DXCC data unavailable | Check the profile and token permissions, then click **Refresh Wavelog**. |

### Backups, updates and support

- **Backup** under **Log and tools** creates a private `.ft8backup` file for the same Windows account on the same PC. It contains settings, ALC profiles, language and keys. QSO logs, QSL notes and the WSJT-X profile remain separate. Before restoring, disarm AutoPilot and turn off **Enable Tx**.
- The [changelog](CHANGELOG.en.md) lists changes by version. The [latest release](https://github.com/F4NJU/FT8-Autopilot/releases/latest) describes new features and tests still needed.
- **Update** downloads the installer with your approval and verifies its SHA-256 checksum before offering to install it.
- When AutoPilot restarts after an in-app update, select **See what’s new** to read the changelog or **Close** to continue. The prompt will not return on the next launch. Reopen the notes offline in your interface language from **ⓘ → See what’s new**.
- To [report an issue](https://github.com/F4NJU/FT8-Autopilot/issues), include the version, band and steps to reproduce the problem. Use **Diagnostics → Export anonymous ZIP**. Keep your keys, backups and raw logs private.

Logs are stored in `%LOCALAPPDATA%\FT8-AutoPilot\logs`. Fresh installations of v1.0.19 and later store preferences in `%APPDATA%\FT8-AutoPilot\settings.json`. Upgrades reuse your existing folders to preserve settings, language, keys, QSOs and pending uploads. You do not need to move any files.

### Development and licensing

GitHub CI checks the SHA-256 of the published AP1 portable archive before extraction. It then verifies the bundled executables, DLLs and notices against the inventory. The Windows installer is built separately.

[Station test checklist in French](docs/TESTS_STATION.md) · [AP1 binary inventory, notices and matching source archives](docs/AP1-INVENTORY.json)

**WSJT-X AP1** is an unofficial fork of [WSJT-X Improved PLUS 3.2.0](https://sourceforge.net/projects/wsjt-x-improved/), distributed under GNU GPL v3. Thanks to Joe Taylor K1JT, Steve Franke K9AN, Bill Somerville G4WJS, Uwe Risse DG2YCB for Improved PLUS, and all contributors. F4NJU added UDP commands for replies, TX period, dial frequency and audio attenuation. These changes were recorded on September 3, 2026 and released in AP1 v1.0 on October 20, 2026.

[Bundled AP1-CQ1-R1 source](https://github.com/F4NJU/FT8-Autopilot/releases/download/v1.0.44/AP1-CQ1-source.zip) · [Building AP1-CQ1-R1](docs/AP1-CQ1.md) · [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html)

FT8 AutoPilot is distributed under GPL-3.0-or-later, without warranty. Open **ⓘ → Local licenses** to view the installed licenses.

With Python 3.12 or later, install the dependencies and run the tests from the repository root on Windows.

```powershell
python -m pip install -e ".[gui,test,build]"
python -m pytest -q
```

[Bundling AP1](docs/AP1_BUNDLING.md) · [Direct reply protocol](docs/WSJTX_DIRECT_REPLY.md) · [Preparing a release](docs/RELEASE_CHECKLIST.md) · [GPL-3.0-or-later license](LICENSE)
