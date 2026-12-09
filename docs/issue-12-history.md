# Issue #12: full history (2020 Frame that will not wake)

Read-only audit, 2026-12-08. Sources: the issue thread (`gh issue view 12 --comments`), both
diagnostics files attached to it, `CHANGELOG.md`, the git tags, the code at `2dbcbe8` plus the
uncommitted tree, and web sources cited inline. All times are UTC unless marked local. The reporter
is in Europe/Amsterdam (UTC+1 in December).

Identifiers from the diagnostics are deliberately left out of this file: serial number, DUIDs,
UUIDs, MAC/BLE addresses, IP addresses and the config entry ID.

## 1. The TV

| Fact | Value | Source |
|---|---|---|
| Model | QE50LS03TASXXN, The Frame, 50", model code `20_NIKEM_FRAME`, year 2020, software model `LS03T` | diagnostics `device_info`, `/sec/tv/deviceinfo` |
| Platform | Tizen, platform version 5.5 | `/oic/p` `mnos`, `mnpv` (same in both files) |
| Firmware | `T-NKMDEUC-2743.0` (provisioning reports `T-NKMDEUC-2743.0;23.08.10.0`) | `/oic/p` `mnfv`, `/sec/provisioninginfo` (same in both files) |
| Infolink | `T-INFOLINK2020-1015` | `/sec/tv/deviceinfo` |
| Network | wired Ethernet | `device_info.network_type`, reporter's comment 2026-12-05 |
| Developer Mode | on, developer host set to the Home Assistant machine | `device_info` |
| Ownership | OCF-owned, onboarded by Samstream (provisioning session id starts with `samstream`) | `/sec/provisioninginfo` |
| Country | Netherlands | `/sec/tv/deviceinfo` |

Firmware status (web): Samsung NL's support page for this model lists one firmware download,
version **2743.0**, modified 15.09.2026, with no release notes
(https://www.samsung.com/nl/support/model/QE50LS03TASXXN/; read through WebFetch's summary, so the
exact page wording is unverified). The TV runs 2743.0, which as far as that page shows is the
latest. A firmware update is not an available fix.

Tizen version (web): Samsung's developer overview maps Tizen 5.5 to 2020 models
(https://developer.samsung.com/smarttv/develop/overview.html; seen in a search result snippet, not
fetched). That matches `mnpv: 5.5` in the diagnostics.

## 2. Timeline

| When (UTC) | Event | Evidence |
|---|---|---|
| 2026-12-02 ~11:23 | v0.4.0 tagged (0.4.0 to 0.4.3 all tagged that day) | `git tag --sort=creatordate` |
| **2026-12-02 11:47:00.8** | **Local control (OCF cloud takeover) onboarded on this TV** | Session id. See §4 |
| **2026-12-02 11:47:11** | **This config entry created** | The entry ID is a ULID, and its time prefix decodes to this |
| 2026-12-03 21:51 | v0.4.4 tagged | git tag |
| 2026-12-04 08:28 | Issue opened on 0.4.4, HA 2026.11.3. Reports `play_stream` showing nothing, and "ever since I set up the connection with Samstream, the TV no longer wakes up if it has been turned off for an extended period". The power has to be pulled in the morning | issue body |
| 2026-12-04 08:51 | Maintainer asks for a disable test (or a 60 s interval), how the TV is turned off, the standby light, and logs | comment |
| 2026-12-04 09:54 | Samsung author/distributor certificates issued. This is likely the "reinstall and reconfigure". The entry was kept, so the OCF session was kept too | `signing.not_before` |
| 2026-12-05 16:26 | Reporter: "If I disable Samstream the problem does not appear". The 60 s interval test had no result yet. Turns off with the Frame remote, always to Art Mode, and the motion sensor puts it in standby. Samstream is set to "art". Wired. "Normally the red light is on, but now there's no red light and the remote does nothing." `play_stream` works after the reinstall | comment |
| 2026-12-05 17:03 | Maintainer: install 0.4.7b1 (adds `contact_log`), keep 60 s | comment |
| 2026-12-06 20:19 | Reporter installs 0.4.7b1 | comment |
| 2026-12-06 20:30 | Maintainer: try 0.4.7b3 (Art Mode return fix) | comment |
| 2026-12-07 07:02 | Reporter on 0.4.7b3: "red light is on but when start the tv with the Samsung remote control it goes dead". Power-cycled. The emailed diagnostics never arrived | comment |
| 2026-12-07 09:29 | Reporter: the IP under "Network and TV check interval" was wrong. Corrected it, and "the problem still exists" | comment |
| 2026-12-07 17:22 | **Attachment (2)** uploaded. It was captured about 09:25 | comment, `contact_log` |
| 2026-12-07 18:23 | Maintainer: the file covers 08:18 to 09:25 and the interval in it is 10 s. Asks for 60 s and points to 0.4.7b5 (corner over Art Mode) | comment |
| 2026-12-07 18:19 | v0.4.7b5 tagged | git tag |
| 2026-12-08 05:45 | Reporter on 0.4.7b5: same symptom. Red light on, the remote press makes it "go dead", power cycle fixes it. **Attachment (3)** uploaded. It was captured about 05:43 | comment, `contact_log` |

Mapping to releases:
- First setup was probably on **0.4.0** (or 0.3.1 if HACS lagged), from the tag times.
- The issue was reported on **0.4.4**.
- Local control became default-on in setup only in 0.4.5b1. In 0.4.0 to 0.4.4 the reporter must
  have opted in. Whether the flow defaulted it on cannot be read from these files.

## 3. The two diagnostics files

Only two files are on GitHub: `... (2).json` and `... (3).json`. Earlier ones were sent by email
reply and never reached the issue. Both are the same config entry.

| Field | Attachment (2) | Attachment (3) | Change |
|---|---|---|---|
| Captured | 2026-12-07 ~09:25 | 2026-12-08 ~05:43 | |
| Integration | 0.4.7b3 | 0.4.7b5 | upgraded |
| TV app | 0.16.7 | 0.16.9 | auto-updated |
| HA | 2026.11.3, HAOS 18.4, aarch64 | same | |
| `scan_interval` | **10** | **60** | the 60 s test was really applied only for the second night |
| `local_control` | true | true | |
| `frame_power` | art | art | |
| `corner_view` | true (top_right, large, 30 s) | same | |
| `corner_in_art_mode` | (absent) | **true** | new option in b5 |
| `wol_target` | the TV's own address | same | |
| `auto_update`, `resume_playback` | true | true | |
| Cameras | 3 (Ring via MQTT, 2 Tapo) | same | |
| `local_control.listening` / `tv_connected` | true / true | true / true | |
| `tv.app_id` at capture | Samstream app | Art Mode | |
| `samstream_app.last_command` | play, "Voordeur" (doorbell) | **null**: no TV-app command since HA last started | |
| Firmware, Tizen | 2743.0, 5.5 | same | no change |
| `/oic/p` `st` | 2026-12-07 09:20:42 | 2026-12-08 05:38:24 | see below |
| Provisioning `laststatus` | see §3.2 | see §3.2 | |

`/oic/p` `st` appears to be the TV's boot time. In attachment (3) it is 11 s before the first
"poll: on" after the reported power cycle (that match is my inference). So the TV cold-booted at
05:38:24 on 12-08 and at 09:20:42 on 12-07.

Other custom integrations installed (names and versions only; the files cannot show whether they
have an entry for this TV):
- `samsungtv_smart` 0.14.5 (ollo69)
- `localthings` 0.41.0: local OCF/DTLS control of Samsung appliances, with a TV media player that
  "requires an existing OCF credential" (https://github.com/mbillow/localthings, via WebFetch summary)
- `localtuya`, `tapo_control`, `browser_mod` and others

The built-in `samsungtv` and `smartthings` integrations are not listed in diagnostics either way.

### 3.1 contact_log

`contact_log` lives in memory and starts again whenever the entry reloads. It records only REST
polls of port 8001 and the power commands: turn on, turn off, the Art Mode key, Wake-on-LAN. It
does **not** record OCF (local control) connections, reads or errors, `play_stream`,
`show_notification`, or notifier starts over sdb
(`custom_components/samstream/coordinator.py:220-265`, `media_player.py:439,523,1811,2074`).

The error names mean:
- `HttpApiError` is `samsungtvws` wrapping any `aiohttp.ClientConnectionError`: refused,
  unreachable, or reset (`.venv/.../samsungtvws/async_rest.py`).
- `TimeoutError` means no answer within about 10 s.

**Attachment (2)** (0.4.7b3, 10 s), starting at a reload at 08:18:
- 08:18 to 08:31: on (57 polls).
- 08:31 to 09:16: TV off. It alternates between `standby` (REST answers) for 1 to 2 min and
  no answer for 6 to 19 min. `TimeoutError` appears at each switch.
- 09:17:07: "command: turn on". Then 5× "Wake-on-LAN again" up to 09:20:40, all with no answer.
- 09:20:53 to 09:25: on.

The boot time of 09:20:42 says the TV cold-booted 11 s before it answered. That fits the
reporter's power cycle. It cannot rule out the TV cold-booting from the last Wake-on-LAN.

Two readings:
- (a) The TV wedged within about 46 min of going to standby.
- (b) HA could not wake a 2020 Frame in deep standby (normal, see §5), and the user power-cycled
  without first trying the Samsung remote.

The file cannot tell these apart.

**Attachment (3)** (0.4.7b5, 60 s), starting at an HA start at 19:02 on 12-07:
- 19:02 to 21:38: on (155 polls), Art Mode or TV.
- 21:39 to 22:43: alternating `standby`, no answer, and occasional `TimeoutError`.
- **22:44 to 05:37: no answer, every poll (413), `HttpApiError`, slowest 3.17 s.** The 3 s fits a
  failed ARP or host-unreachable, which means the TV's network was down.
- No command lines at all overnight. Samstream sent no turn on, turn off, Art Mode key or
  Wake-on-LAN. `last_command: null` adds that no `play_stream` reached the TV app since 19:02.
- 05:38:35 onward: on, after the power cycle (boot at 05:38:24).

This is the only file that covers a whole failing night.

### 3.2 The TV's own cloud-agent log (`/sec/provisioninginfo` `laststatus`)

This is the strongest TV-side evidence. It is a ring of the last 10 status codes with Unix times,
written by the TV's SmartThings/OCF agent. The meanings below are **inferred** from the pattern.
Neither `docs/ocf-local-protocol.md` nor any other repo doc defines them:
- `CS01`, `CS20`, `CS21`: cloud connect, sign-in sent, sign-in accepted.
- `CE20-3`: sign-in error.
- `ES21`: an Easy Setup resource was read.

Attachment (2):
```
09:02:22 CS01, 09:02:22 CS20, 09:02:52 CE20-3        <- TV off; HA saw "no answer"
09:20:46 CS01, CS20, CS21                             <- 4 s after the 09:20:42 boot
09:25:15-16 ES21 x4                                   <- diagnostics download
```

Attachment (3):
```
23:49:10 CE20-3                                       <- TV off; HA saw "no answer" all night
00:52:40 CS01, CS20       (no CS21 follows, nothing else until the power cycle)
05:38:27 CS01, CS20, CS21                             <- 3 s after the 05:38:24 boot
05:43:18 ES21 x4                                      <- diagnostics download
```

What this shows:
- The TV's agent was awake and **dialling Home Assistant's local cloud during the stuck periods**,
  failing to sign in: CE20-3 30 s after CS20 at 09:02, and CE20-3 at 23:49.
- At 00:52 it began a sign-in that never completed or failed. That was the last thing it logged
  before the power cycle.
- After a cold boot it signs in to HA within 3 to 4 s. HA answers sign-in instantly when the token
  matches (`ocf/cloud.py:664-681`). So a 30 s sign-in failure means the TV could not reach HA, or
  its own TLS/TCP stalled. It does not mean HA refused it (inference).
- Only 10 entries are kept. That none appear before 23:49 says nothing about earlier hours.
- `ES21` x4 appears exactly when diagnostics ran. `read_all` reads four Easy Setup resources
  (`/CoapCloudConfResURI`, `/DevConfResURI`, `/EasySetupResURI`, `/WiFiConfResURI`), so diagnostics
  themselves write to the TV's provisioning log (inference, timing match only).

## 4. Question 3: was local control on from the start?

**Yes. Local control was on before the problem was reported, and from the first day.**

- The config entry ID is a ULID created 2026-12-02 11:47:11.
- Onboarding writes `sessionid = "samstream" + f"{int(time.time()*10) % 1000000:06d}"`
  (`lib/aiosamstream/src/aiosamstream/ocf/onboard.py:626`). That format has existed since
  `7b980bf` (2026-10-27).
- The TV's stored session suffix maps to a time of exactly 2026-12-02 **11:47:00.8**, or to times
  27.8 h apart.
- That is 10.5 s before the entry was created, which is what the setup flow's
  "hold the TV before the entry exists" path does (`custom_components/samstream/ocf.py:182-192`).
- The other candidate times (12-01 08:00, 12-03 15:33, 12-04 19:20, 12-05 23:07, 12-07 02:53) do
  not match any entry creation.
- The TV is still connected under this entry's token in both files, so onboarding was never redone.
  The 12-04 "reinstall" kept the entry and the OCF session.

So on every failing night we have data for, the TV was OCF-owned by Samstream, pointed at HA's
local cloud, and **off Samsung's SmartThings cloud**: one owner only (`docs/ocf-local-protocol.md:20`).
That includes the nights before the 12-04 report, the 12-06/07 night and the 12-07/08 night.
In attachment (2), the first diagnostics we have, `local_control` is true, listening, and connected.

### Does the history support the lead suspect (`ocf/cloud.py`)?

What the code does (verified by reading):
- After every sign-in, HA registers OBSERVE on 19 state resources.
- Every 20 s (`REFRESH_INTERVAL`) it re-reads `/sec/tv/contentinfo` and every resource that
  answered without push (`_keep_current`, `cloud.py:593-615`).
- It sends a CoAP PING after 20 s of silence (`IDLE_PING`, `cloud.py:733-738`).
- None of this knows the TV's power state. It runs for as long as the TV holds a connection,
  in standby too.
- Neither 20 s interval follows `scan_interval`.

What the history says, test by test:

| Test | Result | What it separates |
|---|---|---|
| Integration disabled ("problem does not appear", reporter 12-05; number of nights unknown) | no failure | Unload stops the REST polls **and** the OCF server (`__init__.py:519-523` -> `async_unregister`, server stops with its last listener). The TV then dials a closed port. **Does not split REST from OCF.** |
| REST poll 10 s -> 60 s (attachment 3) | still fails | Removes REST poll *rate* as the explanation (6x fewer polls). OCF cadence unchanged at 20 s. Mildly favours OCF; does not clear REST. |
| No commands overnight (attachment 3) | still fails | Rules out turn on / off / Art key / WoL / `play_stream` from Samstream that night. |
| `corner_in_art_mode` off (night 2) vs on (night 3) | both fail | Not that option. |
| Cloud-agent log (§3.2) | TV dialled HA and failed during the stuck window | The OCF agent is active in standby and in trouble at the time of the wedge. **Correlation, not cause**: a TV whose network is wedged for another reason would log the same. |

Verdict on question 3: the history is **consistent with** the OCF session as cause and is the
only Samstream path that (a) is on whenever the problem happens, (b) keeps running at a fixed 20 s
cadence regardless of the poll setting, and (c) is visibly involved in the TV's own log at the
moment of failure. It is **not established**: no test so far turns local control off while
leaving the rest on, and `contact_log` cannot see OCF at all.

Other Samstream paths not excluded:
- The REST poll itself, at any rate.
- Developer Mode with HA as the developer host, which the reporter enabled for Samstream.
- The TV app being installed.
- The cloud takeover as such, as distinct from HA's 20 s traffic: the TV is no longer on
  Samsung's cloud. Some 2020 Frames are said to rely on SmartThings to wake reliably (§5).

## 5. Web research

"Source says" lines are quotes or close paraphrase of the page. "Inference" lines are mine.

- **2020/2021 Frames drop off the network in standby.** Source says: "Older Frames (notably the
  2020 and 2021 models) drop off the network entirely in standby ... their network chip powers
  down, so they stop answering everything incoming", while "2024+ Frames keep their network
  interface alive in standby" (TheFab21 fork of ha-samsungtv-smart, README,
  https://github.com/TheFab21/ha-samsungtv-smart). The same README has a troubleshooting entry,
  "Art Mode won't turn on from standby (some 2020 Frames)", saying "an automation ... tries to turn
  a Frame on from standby and it never wakes" and recommending the SmartThings or Wake-on-LAN power
  method. *Inference:* the overnight "no answer" in attachment (3) is normal for this model and
  is not itself evidence of a wedge. HA failing to wake the TV (attachment 2) is a known
  2020-Frame limitation, separate from the reporter's symptom, where the TV's **own remote** fails.
- **HA turn-on failures on Frames.** Source says: a Frame on wired Ethernet could not be turned
  back on from HA (official integration, samsungtv_smart, manual WoL). A later reply says a newer
  UI added "an option in settings > network > expert settings to let networked devices like phones
  control your TV", and enabling it made the integration and WoL work again
  (https://community.home-assistant.io/t/frame-tv-cant-turn-on-after-power-off/871050, 2025). The
  model year is not stated. This is about HA waking the TV, not a TV dead to its own remote.
- **2020 Frame needing the plug pulled.** A search result snippet (the page did not render through
  WebFetch, so this is unverified) for the Samsung EU community thread "Samsung Frame TV (2020)
  turns off unexpectedly while in Art mode" describes a 2020 owner whose only way back was to
  unplug, sometimes the One Connect power cord, and Samsung replaced the set
  (https://eu.community.samsung.com/t5/tv/samsung-frame-tv-2020-turns-off-unexpectedly-while-in-art-mode/m-p/2298071).
  *Inference:* hardware or firmware wedges needing a power pull exist on 2020 Frames without any
  HA integration. They are a real alternative that the disable test argues against but cannot
  exclude after one or a few nights.
- **Motion-sensor / Art Mode wake problems on 2020 Frames.** A search snippet (not fetched)
  describes a 2020 65" Frame where Art Mode does not come back on with motion in the morning,
  worked around by turning off energy saving and motion detection
  (https://eu.community.samsung.com/t5/tv/art-mode-the-frame-65-2020-does-not-turn-on-automatically/td-p/2706591).
  The reporter's Frame also goes to standby by its motion sensor.
- **Samsung generic advice** for "will not turn on": unplug for 30 s, avoid surge protectors; a
  blinking light that persists suggests hardware
  (https://www.samsung.com/levant/support/tv-audio-video/how-to-troubleshoot-samsung-tv-that-will-not-turn-on/,
  search snippet).
- **Not found:**
  - any public report tying Developer Mode, a SmartThings local cloud, `samsungtv_smart` or
    `localtuya`-type polling to a 2020 Frame that ignores its own remote until unplugged;
  - any Samsung release notes for 2743.0;
  - any documentation of the `CS`/`CE`/`ES` provisioning codes.

None of the searches included any identifier from the diagnostics.

## 6. Findings ranked

1. **warning: contact_log is blind to the lead suspect.** It records REST polls and power
   commands only (`coordinator.py:220-265`). The OCF sign-ins, disconnects, read timeouts and the
   20 s reads that run in standby leave no trace, and neither does the TV's `laststatus` ring.
   *Fix:*
   - Log OCF sign-in, detach (with how long the connection lasted) and a request timeout through
     `note_contact`. Repeats are already merged into one line, so this stays cheap.
   - Snapshot `/sec/provisioninginfo` `laststatus` on every sign-in.
   - *Proof:* a night's file then shows whether HA held a session and kept reading while REST said
     standby, and what the TV logged just before the wedge.
2. **warning: the 20 s OCF reads ignore power state.** `_keep_current` and `IDLE_PING` run while
   the TV is in standby (`cloud.py:593-615,733-738`). Samsung's own cloud is not known to read a
   standby TV every 20 s; that is an inference, since the TV sets an 8-minute keepalive itself
   (`docs/ocf-local-protocol.md:330`). *Fix to consider, which also serves as the A/B test:* pause
   the re-reads and the idle ping while the REST poll says standby or no answer, and only answer
   the TV's own requests and pings.
3. **warning: the decisive test has not been run.** Run one night with **Configure -> local
   control off** and everything else unchanged, as `docs/issue-plan-2026-12-08.md` already plans.
   - Turning it off stops the server (`ocf.py:164-165`, `_async_drop`), so the TV dials a closed
     port, exactly as in the "disabled" test, while REST polling continues.
   - Ask for two or three nights, since the failure is not every night: on 12-07 one occurred within
     an hour.
   - Ask the reporter to say each morning whether the **Samsung remote** worked. "HA could not
     turn it on" is a different and expected failure on this model (§5).
4. **warning: diagnostics publish unredacted identifiers.** Both public attachments contain fields
   `TO_REDACT` misses (`diagnostics.py:31-72`):
   - the TV serial (`x.com.samsung.tv.sn`) and both DUIDs (`entry.data.duid`, `x.com.samsung.tv.duid`);
   - the UDN, the OCF device id (`ocf_device_uuid`, `di`, `pi`, `targetDi`, `easysetupdi`) and `tglogid`;
   - the BLE address `x.com.samsung.provisioning.bleaddr`;
   - the device UUID in `device_info.uuid`;
   - the TV and HA addresses (`host`, `wol_target`, `developer_ip`, `local_control.address`).

   The maintainer may want to offer the reporter to delete and re-upload, and extend `TO_REDACT`
   (values not repeated here).
5. **info: diagnostics write to the TV's provisioning log.** The four Easy Setup reads produce
   `ES21` entries (timing match). They also push older cloud entries out of the 10-entry ring, the
   most useful TV-side log. *Fix:* read `/sec/provisioninginfo` first and skip the Easy Setup
   resources in `read_all`.
6. **info: possible confounders, still unasked.**
   - Does `samsungtv_smart` or `localthings` (both installed) have an entry for this TV?
   - Is the built-in `samsungtv` or `smartthings` integration set up for it?
   - What do the TV's energy-saving and motion-sensor settings say?
   - Is "Power On with Mobile" / network standby on (`/sec/tv/tvonwithmobile/enable` answers 4.04
     on this TV)?
7. **info: n is small.** The "disabled = fine" result is one reporter sentence with an unknown
   number of nights, and "ever since I set up" was not tested against a pre-Samstream baseline. A
   2020-Frame hardware or firmware wedge (§5) stays a live alternative until a local-control-off
   night passes and a local-control-on night fails again.

## 7. What I could not verify

- The exact pre-12-04 version and whether the 0.4.0 setup flow showed local control as on by
  default. Tag times suggest 0.4.0. The onboarding itself is verified.
- Whether `/oic/p` `st` is boot time. It is inferred from two matches with known power-ups.
- The meaning of `CS01`/`CS20`/`CS21`/`CE20-3`/`ES21`, which are undocumented.
- Whether this TV still re-dials the cloud every few seconds while on, as the `cloud.py` docstring
  says. The ring shows no re-dial for 4 to 5 min after each boot, but re-dials may not be logged.
- Samsung community thread bodies: they render with JavaScript and WebFetch got only titles.
  Their content above comes from search snippets.
- Nothing about this TV was run or probed. Audit mode, read-only.
