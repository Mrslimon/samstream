# Return to previous: review and redesign (2026-12-08)

Scope: how Samstream remembers what the TV showed before `play_stream`, `play_grid`,
`show_message`, `play_media` (and the corner box), and how it puts that back after
`stop_stream`, the `duration` timer, the end of a video, or Back on the TV. Read from
`custom_components/samstream/media_player.py` (working tree, including the uncommitted
#29 fix), `coordinator.py`, `tv_session.py`, `button.py`, `tv-app/src/app.ts` and
`main.ts`, `tests/test_return.py`, `tests/test_ip_control.py`,
`tests/test_local_control.py::test_returns_to_the_input_the_tv_reported`, and issues
#19, #27, #29. Closed issues the "previous"/"return" searches found were also checked:
#13 and #15 (blank Eufy stream), #7 (audio), #23 (imports) are not about returning; #1
(4-digit PIN) only has the reporter's "return to previous now works as expected" with
local control on. Not read: the notifier .NET code, `stream_relay.py` beyond what the
return touches.

Evidence labels used below:

- **code**: read in the source, with file:line. Line numbers are the working tree.
- **ran**: the return tests pass on the working tree in WSL:
  `pytest tests/test_return.py tests/test_ip_control.py tests/test_update.py
  tests/test_corner.py tests/test_local_control.py::test_returns_to_the_input_the_tv_reported`
  gave `97 passed`. None of the bugs below is exercised by those tests.
- **TV?**: what the TV does is a guess and needs a live check.

## 1. Verdict on the uncommitted #29 fix

It is right for the reporter's case and wrong in two others.

What it does (code, `media_player.py:1502-1511`, `1545-1551`, `1473-1481`): after the
REST foreground check, if the app named is `None` or Samsung TV Plus, ask IP Control for
the input; if it starts with `HDMI`, remember it, and on return close Samstream, wait
2 s, `inputSourceControl` it (falling back to `KEY_HDMIn`).

Right: the #29 reporter (QN95A, local control off, IP Control paired) is on HDMI 2, the
REST check names nothing or TV Plus, IP Control says `HDMI2` (the reporter confirms
`source` showed the HDMI's name, so IP Control answers there). The fix returns to HDMI 2
in both branches. The old code either relaunched TV Plus and pressed Play, or closed
Samstream and let the TV fall onto TV Plus. Both match "ended on TV Plus". Which of the
two it was is not known: the issue has no debug log.

Wrong or incomplete:

1. **Not gated on local control (warning, code).** `_async_hdmi_under` runs whenever
   `_ocf_on_input()` is None, which includes local control on with the TV on Home
   (`content_input == "webapp"`). With both channels paired, a camera over Home now asks
   IP Control, and if IP Control reports the last HDMI used, the TV is switched to HDMI
   after the camera instead of staying on Home. What IP Control reports on Home is
   **TV?** (the 12-07 IP Control notes list "source shown on Home vs Live TV vs HDMI1"
   as a pending live check). Fix: only consult IP Control when `coordinator.ocf_state()
   is None`.
2. **Home with IP Control only (warning, TV?).** The same hazard without local control:
   Home gives front `None`, IP Control is asked, and a last-used HDMI wins. If IP
   Control reports the last physical input on Home, the fix turns a correct return to
   Home into a wrong switch to HDMI. Live check needed before release.
3. **Stale app hole (warning, code + repo note).** The fix lets "a real app named there"
   win. But the REST `visible` flag is the signal known to lie here:
   `tests/test_local_control.py:716` says "REST still calls the last app visible after
   switching to an input". If the reporter opened YouTube before switching to HDMI 2,
   front returns YouTube, `_async_hdmi_under` returns None, and the return relaunches
   YouTube and presses Play. Only TV Plus is special-cased.
4. **`TV` is dropped (info, code).** Live TV under IP Control reports `TV`; the fix
   ignores everything not starting with `HDMI`, so Live TV is still not restored. That is
   defensible only because `TV` may also mean TV Plus (**TV?**).
5. **Latency (info, code).** The IP Control read happens before Samstream launches. On
   a TV where IP Control is silent it adds up to 3 s (`IP_CONTROL_POLL_TIMEOUT`,
   `coordinator.py:63`) to a doorbell camera appearing, and starts the 60 s back-off.
6. **Test gap (code).** The new test calls `_async_remember_screen` and
   `_async_return_to_input` directly. It does not go through `stop_stream`, the timer or
   Back, and has no Home case and no both-channels case.

Also in the working tree, `update.py:_screen_idle` (auto-update gate): with IP Control
paired and no local control, Home has `app_id None` and `ip_input` set to whatever IP
Control reports there, so if that is `TV` or an HDMI the auto-update never runs (**TV?**).
And a Frame in Art Mode without local control reads idle (IP Control refuses the input
read there, `coordinator.py:319-322`), against its own docstring.

Recommendation: ship the fix with the `ocf_state() is None` gate, run the IP Control
live checks in section 5 first, and add the Home and both-channels cases to the test.

## 2. The matrix: starting screen x channels, today

"Full screen" only happens with `corner: false`, `show_message`, `play_grid`,
`play_media`, the TV off, or a corner the notifier refuses. Without local control Home
counts as "something playing" and gets the corner (`media_player.py:1132-1133`), so
those Home cells only matter for the full-screen cases.

Legend: OK = right by code; BUG = wrong by code; RISK = right or wrong depending on TV
behaviour (live check); NONE = no signal exists, wrong by necessity.

| Start screen | Local control only | IP Control only (working tree) | Both | Neither |
|---|---|---|---|---|
| App playing | REST names app, Pause, return relaunches + Play. OK. OCF knows the app but is not used for it (RISK if REST lags) | Same. RISK: if REST lags (`None`) and IP Control reports an HDMI, the TV is switched to HDMI | Same as local | OK; RISK on REST lag (then nothing is paused and the return only closes Samstream) |
| App paused | Notifier says paused: no Pause, no Play. OK | Same. OK | OK | Same. In every column, when the notifier is not running a pause from the remote is unknown: Pause then Play, so the app starts playing. BUG (minor) |
| Home | OCF says Home, but REST is asked; stale app => relaunch + Play. RISK | Front `None`, IP asked; last HDMI => switch to HDMI. RISK (new with fix) | Same IP hazard: the fix is not gated on OCF. BUG by code, harm depends on TV | Close Samstream, Home. OK; stale REST app => relaunch. RISK |
| HDMI | OCF input => close, `select_input`. OK (tested) | IP `HDMIn` => close, IP select, else `KEY_HDMIn`. OK for #29; stale REST app => relaunch app. BUG | OCF wins. OK | NONE: close; lands on TV Plus/Home (#29 symptom) |
| Live TV | OCF `dtv` => `select_input`. OK. Key fallback `source_key` handles only `TV*`, not `dtv` (RISK, value unverified) | IP `TV` ignored => close, lands Home or TV Plus. BUG | OCF. OK | NONE: close, lands somewhere |
| Samsung TV Plus | It is an app (`webapp`): REST names it => relaunch + Play (Pause/Play on a live channel: RISK) | Front TV Plus, IP `TV` => relaunch. OK | Same | Same if REST sees it; else close (lands TV Plus by luck) |
| Art Mode (Frame) | `ocf.art_mode` => close, 2 s, refresh, power key if not back. OK by code (#27 fix, reporter has not confirmed) | Not detected: Art Mode is only read from OCF. Close => Smart Hub. BUG (#27 again) | OCF. OK | Same BUG; `_async_in_art_mode()` (art channel, IP Control) exists but is not used |
| TV off (unreachable) | Wake, camera, close + power off verified. OK. Frame default `frame_power: art` => ends in Art Mode, not off. BUG on Frames | Same | Same | Same |
| Standby (REST answers, power off) | Same path as off (`coordinator.py:264`). OK, Frame BUG as above | Same | Same | Same |

Cross-cutting cases that break every column (all **code**):

| Case | What happens | Where |
|---|---|---|
| `update_message` then Back, end of video, or stream end | `set_command` bumps the seq; HA keeps the old `_play_seq`; the TV app reports the new seq (`main.ts:156` `playSeq = seq`); `_on_closed` and `_on_ended` drop it (`seq != self._play_seq`). No return. Without `duration`, `_interruption` is never cleared | `media_player.py:1395`, `1599`, `1607` |
| Stale `_interruption` | Nothing clears it when the TV goes off, the viewer leaves with Home/another app, or Back is dropped (row above). While set: `state` is stuck `on` (`314`), the corner is never used (`1114`), and the next takeover reuses it (`1309-1315`). A TV woken from off then "returns" to yesterday's app and stays on | `media_player.py:1309-1315` |
| Back vs stop disagree | Back with the TV woken from off does nothing (TV stays on); stop turns it off. Back resumes the app and presses power for Art Mode even with `return_to_previous: false`; only its input branch checks the flag | `1613-1619` vs `1413-1439` |
| Second takeover | Overwrites `return_to_previous` after the first call already paused (or did not pause) the app | `1315` |
| Launch fails | `_interruption` dropped, but Pause was already sent: the app stays paused | `1330-1333`, `1566-1568` |
| Timer or Back during a new takeover | Services are serialised by `PARALLEL_UPDATES = 1` (HA `helpers/service.py:791` calls `async_request_call`, which takes the `parallel_updates` semaphore, `helpers/entity.py:1741-1742`), but `_async_timed_return` and `_on_closed` are not. A doorbell during a return's 2-3 s sleep: the new camera snapshots Samstream as "nothing", then the old return switches input / presses power / presses Play over it. Second variant: if the new call's `set_command(play)` lands before the old stop's `set_command(stop)` (`1412`), the stop replaces the play and the new camera closes at once | `1757-1762`, `1605-1619`, `1474`, `1464`, `1431` |
| Timer after the viewer turned the TV off | `_async_samstream_in_front` returns True when the TV does not answer (`1580`), so the return still tries to relaunch the app. Whether a REST launch wakes a TV in standby is **TV?** | `1576-1581` |
| Return never checked | Every restore is fire-and-forget with fixed sleeps (2 s input, 3 s Play). Only Art Mode re-reads once. A wrong end state is never seen, which is why each one comes back as an issue | `1429-1443` |

#19 is not a return bug: that reporter uses `return_to_previous: false`, so ending on
Home is what the code is told to do. The issue is the stream ending under the app (TV
app stream-end path, `app.ts:471-493`).

## 3. Root design flaws

1. **No single reading of the screen.** "What is on screen" is decided in at least six
   places, each with its own precedence: `state`/`source` (`306-354`),
   `_async_something_playing` (`1104-1134`), `_async_remember_screen` (`1513-1574`),
   `_async_in_art_mode` (`497-519`), `_on_home`/`_on_content_layer`/`_screen_key`
   (`1627-1642`), and `update._screen_idle`. #27 fixed Art Mode in one of them, #29 fixes
   HDMI in one of them; the others still disagree.
2. **The snapshot is a bag of optional fields.** `_Interruption` holds `was_on`,
   `previous_app`, `ocf_input`, `ip_input`, `art_mode`, `resume`, `return_to_previous`,
   which are really one choice of "what kind of screen" plus details. Their priority is
   encoded only in if/elif order, written twice, in a different order: `stop_stream`
   checks Art Mode before the app, `_on_closed` checks the app before Art Mode.
3. **Two restore paths.** `stop_stream` and `_on_closed` each implement the return.
   Every fix has to land in both, and the flag checks already differ.
4. **No lifecycle.** The snapshot has no owner, no expiry and no generation number. It is
   tied to `_play_seq`, which `update_message` breaks, and it survives the TV going off.
5. **Signals are trusted in the wrong order.** The REST `visible` flag (known to lag and
   to keep naming the last app) is asked before or instead of stronger signals: OCF's
   own app id and Home, IP Control's input, the art channel. "Unknown" and "Home" are the
   same `None`.
6. **Restore is open loop.** Close and hope Tizen lands right, then act after a fixed
   sleep. Where Tizen lands after `close_app` depends on the screen (Art Mode -> Smart
   Hub in #27; HDMI -> TV Plus in #29) and is written down nowhere.
7. **`return_to_previous` means two things** (pause now, restore later) and is
   silently overwritten by a later call.

## 4. Redesign: one snapshot, one reader, one restore

### Types

```python
ScreenKind = Literal["off", "art", "home", "app", "input", "unknown"]

@dataclass(frozen=True)
class Screen:
    kind: ScreenKind
    app_id: str | None = None     # kind == "app"
    input_id: str | None = None   # kind == "input": "HDMI2", "TV"/"dtv"
    paused: bool | None = None    # app only; None = cannot tell
    seen_by: Literal["ocf", "ip", "art", "rest", "power"] = "rest"

@dataclass
class Takeover:
    screen: Screen
    restore: bool                 # return_to_previous of the FIRST call
    paused_by_us: bool            # we sent Pause
    generation: int               # bumped per takeover; stale callbacks no-op
    first_seq: int                # any TV report with seq >= first_seq belongs here
```

### One reader: `async def read_screen() -> Screen`

Fixed precedence, each step only when the one before cannot tell:

1. Power: `data.is_on` false => `off`.
2. Art Mode: OCF `art_mode`, else (Frames only) art channel, else IP Control
   `art_mode()`: the existing `_async_in_art_mode`.
3. Fresh OCF: `content_input` not `webapp` => `input`; `webapp` + Home app => `home`;
   `webapp` + app => `app` (OCF's id, via `_store_app_id`).
4. IP Control, **only when OCF is absent**: `HDMIn` => `input`. When REST names an app
   and IP Control names an HDMI, which one wins is decided by live check L2; until then,
   keep today's "the app wins" and log the disagreement.
5. REST foreground: app => `app`; nothing => `home` if `app_source == "tv"`, else
   `unknown`.

`_async_something_playing`, `state`/`source`, `_HomeReturn` and `_screen_idle` all call
the same reader (or its pure, poll-time twin over `SamstreamState`), so they cannot
disagree again. `_HomeReturn` stays a separate mechanism (it is about a card over Home,
not a takeover) but reads the screen through the same function.

### One restore: `async def restore(t: Takeover, how: Literal["stop", "timer", "ended", "back"])`

| `screen.kind` | Action | Then verify (re-read once after ~3 s) |
|---|---|---|
| `off` | close Samstream (skip if `back`), power off; a Frame gets a full off if it was in standby | `off` |
| `art` | close (skip if `back`); if not back in Art Mode, power key | `art` |
| `input` | close (skip if `back`); select by OCF, else IP Control, else key | same `input_id` |
| `app` | `stop`/`timer`/`ended`: relaunch; `back`: none. Play only if `paused_by_us` | same app |
| `home` | close (skip if `back`) | `home`; if TV Plus/Live TV instead, press Home |
| `unknown` | close only (do no harm) | log only |

`restore=False` means: close Samstream (or nothing on Back), and Play only if
`paused_by_us`. It never presses power and never switches input. A failed verify is
logged at warning with the screen read, which turns the next issue report into a
one-line diagnosis. At most one corrective retry, for `input` and `home`.

### Lifecycle

- One `asyncio.Lock` around capture and restore, used by services and by the timer,
  ended and Back callbacks.
- TV reports are matched by `seq >= first_seq` of the current takeover, so
  `update_message` and re-triggers keep Back and end-of-video working.
- The takeover is dropped when: a restore runs; the TV is seen off; two polls in a row
  show Samstream not in front; `open_url` runs. A later takeover snapshots fresh.
- A second takeover keeps the first snapshot and the first `restore` flag.
- Launch failure: if `paused_by_us`, press Play before raising.

### Tests

Table-driven, one parametrised test: start screen (9 rows) x channels (local, IP, both,
neither) x exit (`stop`, `timer`, `ended`, `back`), asserting the action sequence on the
mocked TV. Expected rows come from section 2 with the BUGs fixed. Plus:

1. Back after `update_message` returns (regression for the seq bug).
2. Ended after `update_message` returns.
3. TV seen off during a takeover drops it; next camera snapshots fresh and can use the
   corner.
4. Viewer leaves via another app: two polls later the takeover is gone.
5. Second takeover keeps the first snapshot and the first `return_to_previous`.
6. Launch failure after Pause presses Play.
7. Timer return racing a new `play_stream` (lock): the new camera stays up.
8. `return_to_previous: false` with Back: no power key, no input switch.
9. Frame woken from standby goes fully off, not to Art Mode.
10. Art Mode detected over the art channel and over IP Control without OCF.
11. Home with both channels, IP reporting HDMI: stays on Home.
12. Verify mismatch logs one warning with the screen read.
13. Reader unit tests: precedence table, one case per row of the reader.

### Size

- Production: `Screen`, `Takeover`, reader and restore about 250-350 lines in
  `media_player.py` (or a new `screen.py`), replacing about 300 lines of
  `_Interruption`, `_async_remember_screen`, `_async_return_to_*`, the restore half of
  `async_stop_stream` and `_on_closed`. Net change roughly zero.
- Tests: about 200 lines for the matrix and the 13 cases, replacing the per-case tests
  in `test_return.py` that the matrix covers.
- About two days of work plus one live session for the checks below. The TV-side app
  needs no change for this.

## 5. Live checks needed (TV behaviour, not verifiable from code)

| # | Question | Decides |
|---|---|---|
| L1 | What IP Control `inputSource` reports on Home after using HDMI | IP-only and both Home cells; the #29 gate; `_screen_idle` |
| L2 | What it reports with an app open over an HDMI input | App cells with IP Control |
| L3 | What it reports on TV Plus vs the tuner, and where `select_input TV` goes | Live TV and TV Plus cells |
| L4 | Whether it answers in Art Mode (code says refused) | Art Mode reader step |
| L5 | Where `close_app` lands without local control, from HDMI, Live TV, TV Plus, Home | Every "close" cell; whether a Home press is needed |
| L6 | Whether a Frame goes back to Art Mode by itself later than 2 s after the close | Whether the power key flips it out again (#27) |
| L7 | Whether the corner box over Home moves the TV to TV Plus (seen for the picture card on a Frame) | Corner over Home |
| L8 | Whether a relaunched app keeps its position, and what Pause/Play do on TV Plus | App and TV Plus cells |
| L9 | Whether selecting the input over IP Control while Samstream is in front avoids the TV Plus flash of close-then-switch | Order of the `input` restore |
| L10 | What `OcfTvState.input_source` holds on the tuner (`dtv`, `TV1`?) | The key fallback for Live TV |
| L11 | Whether a REST app launch wakes a TV in standby | The timer-after-power-off row |

Run L1 to L5 on the QN800C with a device on HDMI before shipping the #29 fix.
