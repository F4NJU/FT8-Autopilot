# Contrôle radio Hamlib et sécurité FTX-1

## Scope

Radio control and meter readings use a local Hamlib `rigctld` connection. The
operator selects the radio model, CAT port, and baud rate. AutoPilot validates
an already-running `rigctld` against that CAT port and baud rate before reusing
it, so a stale daemon cannot silently control another configured radio.

The FTX-1-specific tuner path is enabled only after Hamlib reports the real
FTX-1 CAT identity. Other radios remain on generic Hamlib commands. AutoPilot
never changes USB MOD GAIN.

## Band profiles

Profiles contain only the WSJT-X `tx_audio_attenuation` used for each band.
The old `usb_mod_gain` settings field is read only for compatibility with
existing configuration files and is never applied to the radio.
In **Préférences > Radio > Émission**, enable the option to restore the saved
audio attenuation for each band. If a forced hop cannot restore a
profile, automatic TX stays blocked until an explicit operator ARM. A failed
radio frequency command does not discard the calls already heard.

## Manual band changes

AutoPilot leaves antenna selection to the operator and the radio. Legacy
antenna preferences are ignored. Audio attenuation profiles and SWR protection
remain independent. Selecting another band manually restarts the dwell timer,
even outside the scan list. At timeout the rotation returns to an allowed
band. SWR exclusions still apply.

## Propagation-aware scanning

Automatic band scanning favors bands that are favorable at the station's
locator and at the current UTC time. Unfavorable bands are not discarded: they
remain in a short probe round. Two distinct recent decodes on such a band make
it favorable again for the session, so a band like 15 m can still be used at
night when it is really open. Daytime probes are 160/80/60 m; nighttime probes
are 15/12/10/6 m. The option and the decode threshold are configurable in
**Préférences > Bandes > Propagation**.

During a transmission, AutoPilot ignores the first 1.5 seconds, then samples
Hamlib ALC, SWR, and RF power. At the end of the transmit period it adjusts the
WSJT-X audio attenuation one small step in either direction to keep ALC inside
the configured window. Samples without RF power are excluded from ALC learning.

SWR protection remains active during the transmit period. Only readings with
measurable RF power are considered valid SWR samples. Consecutive valid
readings at or above the configured threshold send Halt Tx immediately and
wait for a confirmed return to RX. On the FTX-1, WSJT-X and hardware PTT
must both indicate RX before AutoPilot requests a carrier.

## FTX-1 tuner verification

Under **Préférences > Radio > Émission**, select the internal Optima tuner,
the external tuner or the default radio-reported path. See the [Yaesu CAT
reference, page 7](https://www.yaesu.com/Files/4CB1CAF6-1018-01AF-FABABCA11697FC7F/FTX-1_CAT_OM_ENG_2507-B.pdf#page=7).
AutoPilot reads `AC;` before each recovery. With Optima selected and `AC101;`
reported it requests `AC001;`, then reads the state again. Only a confirmed
`AC001;` permits `AC003;`. The external path uses `AC101;` and `AC103;`.
An ATAS response, unknown state or selection mismatch blocks the carrier.
An ordinary band change never requests a Hamlib tuner cycle.

An active CAT state and measurable RF are both required. The tuner must
return to ready on the same path and RF must fall below 0.25 W before
recovery can succeed. AutoPilot checks that the original power was restored.
Disarming cancels a pending cycle. During a cycle it requests tuner stop,
checks the FTX-1 response and falls back to PTT off if unconfirmed.

The last two RF-valid SWR samples must both be below the configured limit. A
confirmed failed match excludes only the current band for the session and tries
the next allowed band. Missing tuner confirmation or insufficient meter data
stops and disarms AutoPilot without excluding the band.

When SWR protection is enabled, AutoPilot refuses to arm if Hamlib cannot
identify the configured radio. This avoids presenting an armed state while the
antenna protection is unavailable.
