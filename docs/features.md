# Features

Every feature with a picture and a copy-paste example. The short version is on the [front page](../README.md#what-you-can-do); the full action list is in the [reference](reference.md).

## Gallery

<table>
  <tr>
    <th width="50%">📹 Any camera on the big screen</th>
    <th width="50%">🚨 Full-screen messages, live</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/camera-stream.gif" width="400" alt="A door camera opened on the TV from Home Assistant"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/fullscreen-message.gif" width="360" alt="A full-screen message on the TV"></td>
  </tr>
  <tr>
    <th>🪟 In a corner, over what you watch</th>
    <th>🔔 Native Samsung notifications</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/corner-camera.gif" width="400" alt="A YouTube video playing while the door camera appears in a corner box over it"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/native-notification.jpg" width="400" alt="A native TV notification with custom text"></td>
  </tr>
  <tr>
    <th>⚡ Turn the TV on from Home Assistant</th>
    <th>🍿 Open Netflix, the lights go cinema</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/turn-on.gif" width="400" alt="The TV waking from a Home Assistant dashboard"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/netflix-cinema.gif" width="380" alt="Netflix launched from the Samstream card while an automation switches the lights off"></td>
  </tr>
  <tr>
    <th colspan="2">🖼️ The Frame: change your art from Home Assistant</th>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/frame-art-mode.gif" width="300" alt="Picking a different artwork on The Frame from a Home Assistant dashboard, and the TV changing"></td>
  </tr>
</table>

## See it in action

### 📹 Any Home Assistant camera, on your TV

Samsung TVs do not take your camera streams by themselves. Samstream's TV app does: pick a
camera, add a line of text, and the TV shows it, then goes back to what was playing. It turns
the TV on first if needed.

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/camera-stream.gif" width="400" alt="A door camera opened on the TV from the Samstream card, with a text overlay"></p>

```yaml
automation:
  - alias: "Doorbell camera on the living room TV"
    triggers:
      - trigger: state
        entity_id: binary_sensor.front_door_motion
        to: "on"
    actions:
      - action: samstream.play_stream
        target:
          entity_id: media_player.living_room_tv
        data:
          camera: camera.front_door
          label: "Front door"
          message: "Someone is at the door"
          duration: 30
```

Only want it when the TV is already on? Wrap the action in a condition. Anything else in the
automation, such as a phone notification, still runs:

```yaml
    actions:
      - if:
          - condition: not
            conditions:
              - condition: state
                entity_id: media_player.living_room_tv
                state: ["off", "unavailable"]
        then:
          - action: samstream.play_stream
            target:
              entity_id: media_player.living_room_tv
            data:
              camera: camera.front_door
              duration: 30
```

A Frame counts as on while it shows art. With local control, you can also require its Art Mode
switch to be `off`.

### 🪟 In a corner, over what you are watching

When something is already playing, the camera appears in a bordered box in a corner. The video
underneath keeps playing, the remote keeps controlling it, and the box goes away by itself.

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/corner-camera.jpg" width="600" alt="A photo of a TV playing a video, with the door camera and a caption in a box at the top right"></p>

This is the default: a large box at the top right, large text at the bottom, for 30 seconds.
Change the corner, the box size, where the text sits, how big it is and how long the box stays
under **Configure → Cameras**. An action can override some of these:

```yaml
actions:
  - action: samstream.play_stream
    target:
      entity_id: media_player.living_room_tv
    data:
      camera: camera.front_door
      message: "Someone is at the door"
      corner: true                 # false: always full screen
      corner_position: top_left    # top_left, top_right, bottom_left, bottom_right
      corner_size: medium          # small, medium, large (default)
      corner_orientation: portrait # landscape (default) or portrait: a tall box for a doorbell
      corner_fit: fill             # contain (default), cover (crop) or fill (stretch)
      corner_in_art_mode: true     # a Frame showing art: stay in a corner over it
      duration: 30
```

With the TV off, the camera opens full screen. So does the Home screen when local control can
tell it apart; without it, the corner is used there too. If the TV refuses the corner box (an
older TV app, say), the camera opens full screen instead.

A Frame showing art also gets the camera full screen when local control can tell that it is in Art
Mode. To keep the art and show the corner box over it, turn on **Corner camera over Art Mode**
under **Configure → Cameras**, or set `corner_in_art_mode: true` in the action.

For the full-screen camera, `fit: contain | cover | fill` sets the picture for that call only (a
square doorbell on a 16:9 TV, say), and `hud: false` hides the LIVE badge, clock and remote hints
until a key is pressed. Neither changes what the remote's Up key has saved.

Good to know:

- The box shows fast pictures (about 8 a second), not video, and has no sound.
- The TV remote cannot close it. It ends after `duration` (or the configured time, 30 seconds by
  default), or with `samstream.stop_stream`.
- Tried on a QN800C over YouTube, Live TV and HDMI. Netflix, The Frame and other models have
  not been tried yet: reports are welcome. If nothing appears on your TV, set `corner: false`
  or turn the option off.

### 🔘 A button on the camera: see who it is, then act

Put a button over the camera. The viewer presses **OK**, confirms (with a PIN, if you set one),
and Home Assistant fires the `samstream_action` event. Your own automation decides what happens.

```yaml
automation:
  - alias: "Doorbell on the TV, with an unlock button"
    triggers:
      - trigger: state
        entity_id: binary_sensor.front_door_doorbell
        to: "on"
    actions:
      - action: samstream.play_stream
        target:
          entity_id: media_player.living_room_tv
        data:
          camera: camera.front_door
          duration: 60
          button: "Unlock door"
          button_action: unlock_front_door
          button_confirm: "Unlock the front door?"
          button_pin: !secret tv_door_pin   # 4 to 8 digits, in quotes in secrets.yaml

  - alias: "Unlock when confirmed on the TV"
    triggers:
      - trigger: event
        event_type: samstream_action
        event_data:
          action: unlock_front_door
          entity_id: media_player.living_room_tv
          camera: camera.front_door
    actions:
      - action: lock.unlock
        target:
          entity_id: lock.front_door
```

A button uses the full screen unless you ask for the corner, and needs the Samstream TV app
installed again after updating.

**Close after confirming**

Add `button_close: true` and the camera closes about 2 seconds after a confirmed press, going back
to what was on before (or closing Samstream with `return_to_previous: false`).

**On the corner box (experimental, not yet tried on a real TV)**

Add `corner: true` to the action above. When something else is playing, the camera shows in the
corner with **OK: Unlock door** on it. **OK** opens the camera full screen, where the confirm
message and PIN work as usual. **Back** closes the box.

**Unlock without leaving the corner (opt-in):** add `button_in_corner: true` too. **OK** asks once
more (with your confirm message), a second **OK** runs the action and the box closes. There is no
PIN here, so anyone holding the TV remote can do it while the box is up. Press **Install Samstream
app** again after updating.

While that box is on screen it holds the remote: the other keys do not reach the app underneath,
and that app may pause. TVs that cannot give the box its own window show the full screen instead.

**HTTPS only**

Add `button_https_only: true` to refuse the button unless the TV reaches Home Assistant over
HTTPS. It needs an `https` internal URL served by Home Assistant itself, or a
[TV address](#https-for-the-tv-only),
with a certificate the TV accepts. After changing the URL, press **Install Samstream app** again.

**How it is protected**

- The TV cannot choose what runs. It can only return the one-time key of the button Home
  Assistant put on screen.
- A button works once. It ends after 2 minutes at most (sooner with a short `duration`), when
  the camera is closed, or when another camera or message replaces it.
- Home Assistant takes a press only from that TV's address.
- The PIN is checked in Home Assistant and never sent to the TV. Five wrong tries lock that
  TV's buttons for 10 minutes.

**What it does not protect against**

- **Use a PIN for anything that opens your home.** Without one, anyone holding the remote can
  press the button.
- Unless you set up HTTPS, the TV talks to Home Assistant over plain HTTP on your network.
  Someone who already controls your network could read the key or the PIN.
- Anyone who may run actions in your Home Assistant can show a button. Keep `entity_id` and
  `camera` in the event trigger, as above, and do not reuse an `action` name between doors.

#### HTTPS for the TV only

You can give the TV app an HTTPS address of its own and leave Home Assistant on HTTP for
everything else (beta, not yet tried on a real TV). **You bring the HTTPS side:** Samstream
makes no certificates and runs no HTTPS server, and we cannot help set up a proxy, a domain or
a certificate.

1. Run a reverse proxy on your network with a certificate your TV trusts (a self-signed one
   will not work). It must pass WebSockets and send `X-Forwarded-For` and `X-Forwarded-Proto`.
2. Tell Home Assistant to trust it, in `configuration.yaml`, then restart:

   ```yaml
   http:
     use_x_forwarded_for: true
     trusted_proxies:
       - 192.168.1.20 # the proxy's address, nothing wider
   ```

3. Set **Configure → Network → TV address (HTTPS)** to the proxy's address, for example
   `https://ha.example.com`.
4. Press **Install Samstream app**, then add `button_https_only: true` to your action.

The TV must reach the proxy without NAT, so Home Assistant still sees the TV's own address. The
corner box keeps using the internal URL over HTTP; with `button_https_only`, nothing is
accepted until the camera is full screen on HTTPS.

### 🚨 Full-screen messages you can rewrite while they are showing

Info, warning, alert or success cards, with a chime or text-to-speech. Change the text as often
as you like without reloading anything: show "Someone is at the door" now, and the AI
description of the visitor when it arrives.

<table>
  <tr>
    <th width="50%">Show it</th>
    <th width="50%">Update it live</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/fullscreen-message.gif" width="360" alt="A full-screen warning message sent to the TV"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/update-message.gif" width="380" alt="The text of the message changing while it stays on screen"></td>
  </tr>
</table>

```yaml
actions:
  - action: samstream.show_message
    target:
      entity_id: media_player.living_room_tv
    data:
      title: "Front door"
      message: "Someone is at the door"
      severity: warning
      duration: 60
      return_to_previous: true   # reopen and resume what was playing
  - delay: "00:00:05"            # ...your AI analysis runs here
  - action: samstream.update_message
    target:
      entity_id: media_player.living_room_tv
    data:
      message: "A courier is holding a parcel"
```

The same `update_message` changes the text over a camera too.

### 🔔 Native Samsung notifications

Samsung's own corner popup, with its chime, drawn **over whatever is playing**. Nothing pauses,
nothing closes.

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/native-notification.jpg" width="600" alt="A photo of a TV with Samsung's notification popup at the top right reading Movement at the door"></p>

```yaml
actions:
  - action: samstream.show_notification
    target:
      entity_id: media_player.living_room_tv
    data:
      title: "Washing machine"
      message: "The laundry is done"
      icon: washer              # optional, see the list below
    continue_on_error: true   # a TV that is off must not stop the automation
```

Two optional fields change the picture beside the text:

- `icon` picks one of the bundled pictures: `samstream` (the default), `rocket`, `camera`,
  `leak`, `door`, `window`, `washer`, `doorbell`, `motion`, `smoke`, `fire`, `bell`, `warning`,
  `info`, `bulb`, `thermometer`, `package`, `kitchen` or `car`.
- `image` is an `http://` or `https://` address of a picture, for example a camera snapshot
  (`http://homeassistant.local:8123/local/front-door.jpg`). The TV downloads it and shows it
  instead of the icon. If the TV cannot fetch it, the notification still appears, with the icon.
  Other kinds of address (`file:`, `javascript:` and so on) are refused.

The notification's own picture is a small thumbnail. To show a **bigger picture**, add
`image_size`:

```yaml
    data:
      title: "Front door"
      message: "Someone is at the door"
      image: "http://homeassistant.local:8123/local/front-door.jpg"
      image_size: large        # thumbnail (the default), small, medium or large
      image_position: center   # top_left, top_right, bottom_left, bottom_right or center
      image_fit: contain       # contain, cover or fill
      chime: true              # Samsung's notification sound
      duration: 20             # seconds
```

- `thumbnail` is the notification's own picture, with the Samsung chime.
- `small`, `medium` and `large` show the picture in a box over the screen, the same sizes as the
  corner camera, in a card that looks like Samsung's own toast, with your title, icon and message
  under it. It is drawn by the Samstream app, so it plays the TV's notification sound itself
  (`chime: false` for silence), and it goes away after `duration` seconds (the **Cameras**
  setting if left empty).
- `image_position` and `image_fit` also default to the **Cameras** setting. `contain` shows the
  whole picture with bars if needed, `cover` fills the box and crops the rest, `fill` stretches it.
- The picture is a JPEG or PNG of at most 8 MB. If the TV cannot fetch it, or the app on the TV
  is too old to draw it, you get the ordinary notification with the icon instead.
- The box is a window of its own, and over the **Home screen** a Frame left Home for the channel
  behind it (Samsung TV Plus) when one opened. So when the TV was on Home, Samstream presses
  **Home** again a few seconds after the box is gone, but only if the TV did leave Home for
  Samsung TV Plus or Live TV and is still there. If you opened an app or an input yourself in the
  meantime, or the TV was not on Home to begin with, nothing is pressed. For no jump at all, use the plain notification
  (`thumbnail`) on Home.

The pictures ship inside the notifier, so after updating Samstream, press **Install Samstream
app** once more to put the new ones on the TV.

The TV must be on, and the Samstream app must have been opened once since the TV last
restarted. If you would rather always get *something* on screen, use `notify.send_message` on
the TV's notify entity: it sends the native notification and falls back to a short full-screen
message.

### 🎬 Automations that know what you are watching

`sensor.<tv>_current_app` names the app on screen. Start Netflix and the room becomes a cinema;
leave it and the lights come back.

```yaml
automation:
  - alias: "Cinema mode"
    triggers:
      - trigger: state
        entity_id: sensor.living_room_tv_current_app
        to: "Netflix"
    actions:
      - action: light.turn_off
        target:
          area_id: living_room

  - alias: "Lights back after Netflix"
    triggers:
      - trigger: state
        entity_id: sensor.living_room_tv_current_app
        from: "Netflix"
    actions:
      - action: light.turn_on
        target:
          area_id: living_room

  - alias: "TV muted: bring up a soft light"
    triggers:
      - trigger: state
        entity_id: media_player.living_room_tv
        attribute: is_volume_muted
        to: true
    actions:
      - action: light.turn_on
        target:
          entity_id: light.living_room_lamp
        data:
          brightness_pct: 20
```

It works the other way too: open any installed app from a script, a button, a voice command or
the card.

```yaml
actions:
  - action: samstream.launch_app
    target:
      entity_id: media_player.living_room_tv
    data:
      app_id: "3201907018807"   # Netflix
```

### ⏯️ Playing or paused, read from the TV

Apps on the TV do not tell Home Assistant whether they are playing. Samstream's notifier reads it
from the TV's video decoder instead, so it needs no help from the app. The media player shows
`playing` or `paused`, and `on` on the Home screen, when no video is running or when the TV
cannot tell. Menus that play previews by themselves read as `playing`.

```yaml
automation:
  - alias: "Movie paused: lights up"
    triggers:
      - trigger: state
        entity_id: media_player.living_room_tv
        to: "paused"
        for: 1
    actions:
      - action: light.turn_on
        target:
          area_id: living_room
        data:
          brightness_pct: 40

  - alias: "Movie playing: lights down"
    triggers:
      - trigger: state
        entity_id: media_player.living_room_tv
        to: "playing"
    actions:
      - action: light.turn_off
        target:
          area_id: living_room
```

The TV marks which decoder reading it has as soon as the notifier starts; there is nothing to set
up. The media player's `playback_line` attribute names it:

| `playback_line` | Measured on | Checked with |
|---|---|---|
| `sdp_dv` | QE55Q64D (Tizen 9), by [@Blacksuite](https://github.com/Blacksuite) | Netflix, YouTube, Plex, Live TV, HDMI, with their own probe app |
| `sdp_ovde` | QN800C (Tizen 9) | YouTube (playing, paused), Samsung TV Plus (playing), app menus; HDMI not yet |
| `imvq-mfc-dec` | GU55AU7199 (2021, Tizen 6.0) | YouTube (~125/s playing), a 25 fps IPTV app (25/s), paused 0; paused and no video both read 0, so an app's own menu reads as paused |
| `sdp_dvde` | QE55Q60T (2020, Tizen 5.5) | Prime Video (~75/s playing, 23–25/s paused, 0 in the menu) |
| no attribute | the TV cannot tell, or the notifier is not running | the media player stays `on` / `off` |

Good to know:

- While Samstream shows its own camera or message, the media player stays `on`.
- Where the TV can tell, the state is `playing` or `paused` rather than `on`: in automations,
  test for "not `off`", and trigger on `from: "off"` to catch the TV turning on.
- While an app or input is in front, the state is asked every second. Turning on and changing
  apps follow the check interval (10 seconds by default, down to 3 under
  **Configure → Network**).
- It needs the notifier, which Home Assistant starts when it finds the TV on without it. That
  needs Developer Mode and app signing set up in Home Assistant.
- The thresholds are model specific. If your TV reports the wrong state, open an issue with the
  integration's diagnostics, which include the reading and its rate.

### 🎮 A real remote and a touchpad

The dashboard card has the D-pad, OK, Back, Home, Menu, volume, mute, every installed app with
its logo, typing (Arabic included) and a touchpad that moves the TV's pointer. Show only the
parts you want, in any order.

<table>
  <tr>
    <th width="50%">Remote</th>
    <th width="50%">Touchpad pointer</th>
  </tr>
  <tr>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/remote.gif" width="380" alt="Navigating the TV with the remote buttons on the card"></td>
    <td align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/touchpad.gif" width="380" alt="Moving the TV pointer by dragging on the card's touchpad"></td>
  </tr>
</table>

Add it from the dashboard's card picker (**Samstream**), or as `type: custom:samstream-card`.

### 🔗 Send links to the TV

A YouTube link plays that video in the TV's own YouTube app (Home Assistant needs internet for
this). Any other link opens in the TV's browser.

```yaml
actions:
  - action: samstream.open_url
    target:
      entity_id: media_player.living_room_tv
    data:
      url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
```

Your own videos play too: pick anything from Home Assistant's media library.

### 🖼️ The Frame: your art, your frame

- Browse the artwork stored on the TV, with thumbnails, and show any piece.
- Upload your own picture from Home Assistant: drag to crop, zoom, pick the border (matte)
  style and colour, and preview it before it reaches the TV.
- Change the border of a stored artwork, toggle Art Mode, and schedule it all.

```yaml
actions:
  - action: samstream.upload_art
    target:
      entity_id: media_player.frame_tv
    data:
      path: "www/art/sunset.jpg"
      show: true
  - action: samstream.select_art
    target:
      entity_id: media_player.frame_tv
    data:
      content_id: "MY_F0003"
      matte: "shadowbox_sand"
```

### And more

- ⏯️ **Playing or paused**, read from the TV itself, on [supported
  models](#%EF%B8%8F-playing-or-paused-read-from-the-tv).
- ↩️ **Seamless takeover.** Samstream pauses what you were watching, shows the camera or
  message, then reopens the app and resumes it, switches back to HDMI or Live TV (with
  local control), or switches the TV off again if it was off.
- 🗣️ **Voice bridge.** Each TV can have a webhook; whatever calls it is routed through Assist
  and the answer is shown or spoken.
- 📦 **Easy install and updates.** Home Assistant installs the TV app, signed with your own
  Samsung certificate, and offers new versions as a regular `update` entity.
- 🌍 **English and Arabic**, right to left included.

## More ideas

- **Whole-home alerts:** a leak, a smoke alarm or an open door as a full-screen alert with a
  chime or TTS, on every TV at once.
- **Quiet reminders:** laundry done, parcel arrived or dinner ready as a native notification
  that does not interrupt the film.
- **Frame as ambient display:** rotate curated artwork on a schedule, or drop into Art Mode
  once the room goes quiet:

```yaml
automation:
  - alias: "Frame: Art Mode once the living room goes quiet after sunset"
    triggers:
      - trigger: state
        entity_id: binary_sensor.living_room_presence
        to: "off"
        for: "00:10:00"
    conditions:
      - condition: sun
        after: sunset
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.living_room_frame_art_mode
```
