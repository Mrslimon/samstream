# Reference

Entities, actions and how often data updates. Every action's full field list is in Developer Tools → Actions (or `custom_components/samstream/services.yaml`).

## Entities

One device per TV. `has_entity_name` throughout, so names read as *TV name: entity name*.

| Platform | Entities |
|---|---|
| `media_player` | The TV itself: power, volume, mute, source, app, playback keys, and [playing or paused](features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv) where the TV can tell. The target for every [action](#actions). |
| `binary_sensor` | Developer Mode, Samstream app installed, Local control connected, TV camera privacy shutter, Energy saving (TV menu), Energy saving mode (SmartThings), Motion, and (local control) accessibility toggles: Voice guide, High contrast, Colour inversion, Greyscale |
| `sensor` | Developer host IP, Current app, TV settings (plus one hidden sensor per Quick Settings item: picture mode, sound mode, sleep timer and so on), and (local control) Channel, Ambient light, Sound detected, Remote battery (disabled by default), Wi-Fi signal, Screen orientation |
| `select` | (local control) Input, Picture mode, Sound mode, Sound output, listed by the TV's own names |
| `switch` | Art Mode (Frame, with local control) |
| `button` | Install Samstream app, Download app logos, Refresh TV settings, Return to previous, Guide, Channel list, Sources, Menu, Home screen |
| `update` | Samstream TV app: installed version vs. the one bundled in this integration; `install` updates it in place |
| `notify` | `notify.send_message` shows a native TV notification, or a short full-screen message if the TV cannot take one |

Entities marked *local control* need it paired; without it they stay unavailable rather than
failing. Most of them are also unavailable while the TV is off.

- **Energy saving (TV menu)** is the TV's own *Energy Saving Solution* item from its Quick
  Settings. It is read only when you press **Refresh TV settings** (or call
  `samstream.refresh_settings`), never polled, so it shows the value as of that press; its
  `last_refreshed` attribute says when. Local control is not needed.
- **TV settings** holds everything that read returned, one attribute per Quick Settings item
  (`energysavingsolution`, `picturemode`, `soundmode`, `soundoutput`, `aitech` for AI mode,
  `gamemode`, `sleeptimer`, `subtitle`, `picture_setup` for brightness, and `auracast` where
  the TV has it). Its state is the time of the last refresh. The Wi-Fi network name and
  Bluetooth devices from that list are left out, and so are items the TV sends as a single
  greyed-out entry (the QN800C sends its picture mode that way; use the Picture mode select
  instead).
- **Energy saving mode (SmartThings)** is a different value: the energy-saving field
  SmartThings reports over local control. It does not follow the menu item above (on a 2024
  Frame the menu said On while this said off). While the TV is off it still shows what the TV
  last reported, as long as the TV keeps its local-control connection.
- **Remote battery** is disabled by default: the tested TVs (QN800C, 2024 Frame) list a
  battery resource but never answered it, so the sensor could only show unavailable. Enable
  it if your TV reports one.

## Actions

All target a `media_player.*` entity. The full field reference is in Developer Tools → Actions
(or `services.yaml`).

| Action | What it does |
|---|---|
| `samstream.show_notification` | Samsung's own corner notification with a chime, over whatever is playing, with an optional `icon` or `image` (small thumbnail, or a bigger box with `image_size`). |
| `samstream.show_message` | Full-screen info/warning/alert/success card, with a sound (media library chime or TTS) and a duration. |
| `samstream.update_message` | Changes the text shown over a camera or message, without reloading. |
| `samstream.play_stream` | Opens Samstream and plays a camera (turning the TV on first if needed), with an optional message and duration. With something already playing it appears in a corner over it, unless `corner: false`. |
| `samstream.stop_stream` | Removes the corner camera, or returns to what was on before (reopens and resumes the app, or powers off again). |
| `samstream.launch_app` | Opens an app, or brings it to the front. |
| `samstream.close_app` | Closes an app; the TV returns to what was on screen before. |
| `samstream.open_url` | Opens a link: YouTube links play in the YouTube app, anything else opens in the TV's browser. |
| `samstream.send_keys` | Presses remote keys in sequence (`KEY_HOME`, `KEY_DOWN`, ...). |
| `samstream.hold_key` | Presses and holds one key, for long-press menus or fast seeking. |
| `samstream.send_text` | Types into the TV's on-screen keyboard (open the field first). |
| `samstream.pointer` | Moves the TV's pointer and/or clicks, in apps that show one (the web browser). |
| `samstream.art_mode` | Frame: toggles between normal TV and Art Mode. |
| `samstream.list_art` / `select_art` / `upload_art` | List stored Frame artwork (with thumbnail links, for a dashboard picker), show one by content id, or upload a new image. |
| `samstream.install_app` / `uninstall_app` | Installs/removes the signed Samstream app over Developer Mode; returns the TV's log. |
| `samstream.local_control_request` | Advanced: a raw `get`/`post`/`push`/`reply` against one of the TV's local-control resources. Needs local control on. |
| `samstream.refresh_settings` | Reads the TV's Quick Settings now (as the **Refresh TV settings** button does) and returns them; updates Energy saving (TV menu) and TV settings. |

## Data updates

- The media player and most sensors check the TV every 10 seconds (power, volume, mute,
  current app, playing or paused); change this from 3 to 300 seconds under **Configure → Network**. The app list
  refreshes every 30 minutes, or on demand.
- With **local control** paired, the TV connects to Home Assistant's local OCF endpoint and
  pushes changes as they happen (power, input, app on screen and most diagnostic sensors).
  What it does not push (channel, picture and sound mode) is re-read every 20 seconds. Volume
  and mute still follow the check interval while the TV answers it.
- Camera streams, messages and notifications are sent when an automation calls them.
- The TV's Quick Settings (Energy saving (TV menu), TV settings) are read only when
  **Refresh TV settings** is pressed or `samstream.refresh_settings` runs.
