# Which way each function talks to the TV (review, 2026-12-07)

Read from code by a separate review agent; nothing here was newly measured on a TV.
OCF = local control, IPC = IP Control, MBFF = mobilebff, WS = websocket keys.

## Order today, and where IPC could help

| Function | Today | Recommended |
|---|---|---|
| Power state | REST :8001 | keep; OCF push as trigger |
| Turn off / on | KEY_POWER (WS), WoL | fresh state check first; IPC power if a live test passes |
| Volume, mute | UPnP, then OCF (read only) | UPnP, then IPC (reads and writes measured) |
| Current app, app list, launch | OCF/REST, sdb, REST then WS | keep |
| Current input | OCF, then IPC | needs live test (Home, apps) |
| Select input | OCF, IPC, MBFF, WS keys | done |
| Camera/message return to input | OCF, then keys | add IPC |
| Art Mode | OCF read, KEY_POWER | add IPC after a Frame test |
| Picture, sound, output selects; channel | OCF only | IPC could add them without OCF |
| Quick Settings sensors | MBFF on request | keep; IPC could poll modes |
| Art library | art channel | keep |
| Notifications, corner view | notifier app (sdb) | keep |
| Full-screen camera and messages | Samstream app | keep |
| Keys, text, pointer | WS | IPC key fallback (untested) |

## Open findings

- Without OCF a stale REST app can hide the real input.
- Return after a camera ignores IPC.
- Parse error (-32700) is read as a revoked token.
- IPC failures are not in the diagnostics contact log.
- README says apps refresh every 6 hours; the code says 30 minutes.

Fixed the same day: Frame turn off in Art Mode (not yet tried on a Frame); IPC fallback when OCF fails, stale app after a switch, poll
backing off while a switch is running, no retry for 60 s after silence, and
-32002 no longer final when the TV lists a live device on that input.

## Not offered yet, possible over IPC

Volume/mute without UPnP, picture/sound/size/speaker without OCF, channel,
picture sliders, firmware version in device info, real power off and reboot,
Art Mode without OCF. Setters other than input, volume and mute are untested.

## Needs a live TV test

What the input read says on Home, in an app, in Art Mode and after standby;
-32002 on a Frame; power on/off; artModeControl; speaker and channel values.
