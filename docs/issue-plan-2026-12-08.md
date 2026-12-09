# Open issues: plan, 2026-12-08

14 open issues, 0 open PRs. Latest pre-release: 0.4.7b5. b5 shipped with IP Control (from HA),
corner over Art Mode, Frame turn-off and the black boot never tried by us on a TV.
liltof has since confirmed the black boot (#28) and IP Control pairing and switching.

## Fix now (cause known from code or reports)

| # | Problem | Cause | Fix | Self-test |
|---|---------|-------|-----|-----------|
| 29 | Return goes to TV Plus, not HDMI | `_async_remember_screen` / `_async_return_to_input` read only OCF, never IP Control `ip_input` | Fall back to `ip_input` to remember and to switch back | QN800C, PC on HDMI1, local control off |
| 28 (side) | App auto-update drops Netflix to Home | `update.py` `_auto_update_due` only skips when Samstream is on screen | Install only on Home or Art Mode, never over another app or input | Unit test, then one TV run with Netflix open |
| 28 (side) | `websocket error` right after an update | unknown | Reproduce first | Update, then play at once |

## Reproduce, then fix

| # | Problem | How we test without the reporter |
|---|---------|----------------------------------|
| 30 | ~10 s black before picture | Test RTSP source with a 10 s key frame interval; read the `first after %s s` log line. Likely fix: show a snapshot first |
| 19 | Dialog 10000 when stream ends | Test RTSP source that stops at 45 s (stands in for Ring); run on the 2024 Frame |
| 25 | Grid freezes after minutes | 4 test feeds at higher bitrate, 60 min on QN800C and Frame |
| 27 | Art Mode not restored | `play_stream` from Art Mode on the 2024 Frame |
| 9  | HDMI names and switching (Q70BA) | IP Control switch and current input on QN800C, PC on HDMI1 |
| 12 | 2020 Frame will not wake | See below |
| 11 | Permission popup returns | Revoke on our TV, restart HA, watch connection log and Device Connection Manager |

### #12
The 12-08 diagnostics show no HTTP answer from 22:44 to 05:38 UTC (413 polls, about one a minute),
so the 60 s interval did not help. Local control was on, with the TV connected to HA.
Next split: one night with local control off, polling unchanged. Same night, our 2024 Frame with
his options. Our Frame is a different year, so a pass there proves little.

## Cannot test here

| # | Waiting since | Ask |
|---|---------------|-----|
| 20 | 12-07 | MBj1703: TV clock and internet (solved for the second reporter) |
| 6  | 12-03 | 2017 TV: retry, and check clock and internet |
| 16 | 12-05 | 2018 OCF: new debug log from adrianoamalfi |
| 26 | 12-06 | Ring is WebRTC only: did ring-mqtt or go2rtc work? Add this to the README |
| 21 | ours | Research on our TV, low priority (feature) |
| 25 (remote tile pick) | - | Feature, after the freeze is settled |

## Self-test setup (build once)

1. Test cameras: mediamtx + ffmpeg on ha-server, added as Generic Cameras: long key frames,
   ends at 45 s, four-feed soak. Check mediamtx's official release before installing.
2. `.dev/livetest.py`: call the HA actions on a chosen TV, read back source and app, collect the
   log lines `first frame on the TV`, `first after`, `still playing`, print pass or fail.
3. Matrix: QN800C (2023) and the 2024 Frame. Tests: play, grid, corner, corner over Art Mode,
   return to HDMI, return to Art Mode, turn off, IP Control, auto-update.

Needs a person: PC on HDMI1, someone to look at the screen (state reads do not prove the picture),
and a time when the TVs are free.

## Order

1. Self-test setup.
2. #29 and the auto-update gate.
3. Run the b5 matrix, plus #19, #27, #25 soak, #30 timing.
4. Release 0.4.7b6, reply on each issue.
5. Promote 0.4.7 stable once the matrix passes.

## Proposed, only with approval

- Close #28 (confirmed) after moving its two side notes to a new issue.
- Close #6, #20, #26 after 14 days of silence, with a note that they can be reopened.
