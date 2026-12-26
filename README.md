<p align="center">
  <img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/custom_components/samstream/brand/icon@2x.png" width="200" alt="Samstream">
</p>

<h1 align="center">Samstream</h1>

<p align="center">
  <b>Your Samsung TV, fully inside Home Assistant.</b><br>
  <b>100% local: no cloud service, no account on the TV, nothing leaves your network.</b><br>
  Cameras on the big screen with buttons that control your home, native TV notifications, live full-screen messages, a touchpad,<br>
  Frame art and app-aware automations.
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Default-41BDF5.svg" alt="HACS Default"></a>
  <a href="https://github.com/Mrslimon/samstream/releases/latest"><img src="https://img.shields.io/github/v/release/Mrslimon/samstream" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue.svg" alt="Apache 2.0"></a>
</p>

<p align="center"><img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/docs/media/camera-stream.gif" width="420" alt="A door camera opened on the TV from Home Assistant"></p>

Samstream is more than a remote: it puts things **on** the screen. It ships its own signed Tizen
app, installed for you by Home Assistant, and hands the TV back to what you were watching when it
is done. More pictures are in the [feature gallery](docs/features.md#gallery).

## Local, with no cloud

Everything runs inside your home network, between Home Assistant and the TV:

- **Cameras, messages and notifications** go straight from Home Assistant to the TV. No cloud
  service relays them, and nothing is uploaded.
- **Control and state** use the TV's own local interfaces. With the optional local control, the TV
  even pushes changes to Home Assistant itself, without Samsung's cloud.
- **No account on the TV, no subscription, no telemetry.** Your cameras never leave your network.
- The one cloud step is a free Samsung sign-in, **once**, at setup, to sign the TV app. After
  that, the internet can be unplugged and it keeps working.

## Quick start

[![Open Samstream in the store](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Mrslimon&repository=samstream&category=integration)

1. **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**: search **Samstream**,
   **Download**, then restart Home Assistant.
2. **Settings → Devices & services → Add integration → Samstream.** Enter the TV's IP.
3. Follow the prompts: turn on **Developer Mode** on the TV, sign in once with a free Samsung
   account, and the TV app installs by itself.

Not in the search, or a manual install? See [Setup](docs/setup.md#installation). Using the built-in
*Samsung Smart TV* integration for this TV? Disable it: it is the usual cause of repeated "Allow?"
popups.

Works on Tizen 9 first and on TVs from 2019 on; see [supported devices](docs/setup.md#supported-devices).

### Older TVs: what we know so far

There is one Samstream for every TV: Home Assistant installs the right TV app by itself.

| TV | What users report | What does not work |
|---|---|---|
| **2019** (Tizen 5) | Everything but local control works on one RU7100 | Local control: that TV rejects Home Assistant's certificate, so it never connects. Other 2019 models are not confirmed either way |
| **2018** (Tizen 4) | The app installs and opens | Local control: on two TVs it pairs but never connects. No corner camera or native notifications |
| **2017** (Tizen 3), one 2017 Frame | Install, full-screen camera (no sound), text messages, volume, listing and choosing art | Pictures in messages and source switching; returning to Art Mode is unreliable. The camera grid got a fix in 0.5.1b9 (beta), not tried yet. No corner camera or native notifications. A second 2017 TV could not install the app |
| **2016** (Tizen 2.4) | One user got a live camera with their own patch; it is built in from 0.5.1b10 (beta) and not yet confirmed | Camera sound; needs an `http://` Home Assistant address |
| **2015 and older** | Nothing yet | |

Tried one? [Tell us how it went](https://github.com/Mrslimon/samstream/issues).

## New in 0.6

| | |
|---|---|
| 🔘 **[Buttons on the TV](#control-your-home-with-a-button-on-the-tv)** | See who is at the door and unlock it with the TV remote, with a confirm step and a PIN |
| ⚡ **Faster "on"** | Home Assistant no longer waits for the slow reads before showing the TV as on |
| ⏯️ **[Playing or paused](docs/features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv)** | Added for the 2020 Q60T and the 2021 AU7100 series |
| 📺 **[Older TVs](#older-tvs-what-we-know-so-far)** | Camera fixed on 2017 TVs, and a TV app made for 2016 |
| 🔒 **[HTTPS for the TV only](docs/features.md#https-for-the-tv-only)** | Encrypt the TV's camera and button without moving Home Assistant to HTTPS (beta) |

[Everything that changed](CHANGELOG.md).

## Control your home with a button on the TV

The doorbell rings, the camera appears on the TV, and the remote in your hand unlocks the door.
Press **OK** on the button, confirm, enter your PIN, and Home Assistant runs **your** automation.
It can unlock a door, open a gate, switch a light, or anything else.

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
          button_close: true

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

**Use a PIN for anything that opens your home.** The PIN is checked in Home Assistant and never
sent to the TV, but over plain HTTP someone who controls your network could read it.

| Option | What it does |
|---|---|
| `button` | The text on the button |
| `button_action` | The name your automation listens for |
| `button_confirm` | A question to answer before anything happens |
| `button_pin` | A PIN to enter on the TV |
| `button_close` | Close the camera after a confirmed press |
| `button_https_only` | Refuse the button unless the TV uses HTTPS |
| `corner: true` | Show it on the corner box over what you watch (experimental) |

[How it is protected, and what it does not protect against](docs/features.md#-a-button-on-the-camera-see-who-it-is-then-act).

## See it in action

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

## What you can do

Each example is a Home Assistant automation or action. Replace the entity IDs with yours.

### Show a camera when someone is at the door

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

If something is already playing, the camera appears in a corner box over it. The video keeps
playing. [More about cameras](docs/features.md#-any-home-assistant-camera-on-your-tv).

### Put the camera in a corner you choose

```yaml
actions:
  - action: samstream.play_stream
    target:
      entity_id: media_player.living_room_tv
    data:
      camera: camera.front_door
      corner_position: top_left    # top_left, top_right, bottom_left, bottom_right
      corner_size: medium          # small, medium, large (default)
      corner_orientation: portrait # a tall box for a doorbell
      duration: 30
```

[Corner camera details and limits](docs/features.md#-in-a-corner-over-what-you-are-watching).

### Send a full-screen message, then update it

```yaml
actions:
  - action: samstream.show_message
    target:
      entity_id: media_player.living_room_tv
    data:
      title: "Front door"
      message: "Someone is at the door"
      severity: warning          # info, warning, alert, success
      duration: 60
      return_to_previous: true   # reopen and resume what was playing
  - delay: "00:00:05"
  - action: samstream.update_message
    target:
      entity_id: media_player.living_room_tv
    data:
      message: "A courier is holding a parcel"
```

[Messages in full](docs/features.md#-full-screen-messages-you-can-rewrite-while-they-are-showing).

### Pop up a quiet Samsung notification

```yaml
actions:
  - action: samstream.show_notification
    target:
      entity_id: media_player.living_room_tv
    data:
      title: "Washing machine"
      message: "The laundry is done"
      icon: washer
    continue_on_error: true   # a TV that is off must not stop the automation
```

It draws over whatever is playing and nothing pauses. [Icons, pictures and sizes](docs/features.md#-native-samsung-notifications).

### Dim the lights when Netflix starts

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
```

[Automations that know what you are watching](docs/features.md#-automations-that-know-what-you-are-watching).

### Lights up when the movie is paused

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
```

Playing and paused are read from the TV, on [supported models](docs/features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv).

### Open an app or a video from a script

```yaml
actions:
  - action: samstream.open_url      # YouTube links play in the YouTube app
    target:
      entity_id: media_player.living_room_tv
    data:
      url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
  - action: samstream.launch_app
    target:
      entity_id: media_player.living_room_tv
    data:
      app_id: "3201907018807"       # Netflix
```

[Links](docs/features.md#-send-links-to-the-tv) and [the remote card with a touchpad](docs/features.md#-a-real-remote-and-a-touchpad).

### Switch the Frame to Art Mode when the room goes quiet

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

[Browse, upload and crop art](docs/features.md#%EF%B8%8F-the-frame-your-art-your-frame).

## How it compares

| | Samstream | [Samsung Smart TV](https://www.home-assistant.io/integrations/samsungtv/) (built in) | [SamsungTV Smart](https://github.com/ollo69/ha-samsungtv-smart) | [TheFab21 fork](https://github.com/TheFab21/ha-samsungtv-smart) |
|---|:---:|:---:|:---:|:---:|
| Power, volume, mute, keys, app launching | ✅ | ✅ | ✅ | ✅ |
| Know which app is on screen | ✅ (any app, also on slow TVs) | – | ✅ | ✅ |
| Open web links and YouTube videos | ✅ | – | ✅ | partial |
| Home Assistant as the TV's local OCF (SmartThings protocol) endpoint | ✅ | – | – | – |
| Live **camera streams** on the TV, with sound | ✅ | – | – | – |
| **Camera in a corner** while the app keeps playing ([details](docs/features.md#-in-a-corner-over-what-you-are-watching)): 4 corners, 3 sizes, over whatever is playing | ✅ | – | – | – |
| Corner picture **fit, fill or stretch**, per TV or per call (new in 0.4.3) | ✅ | – | – | – |
| **Text over the camera**, with its position and size | ✅ | – | – | – |
| **Buttons on the TV** that run your automations, with confirm and PIN | ✅ | – | – | – |
| **Full-screen messages**, with text you can update live | ✅ | – | – | – |
| Message **sound**: a chime from the media library or text-to-speech | ✅ | – | – | – |
| **Native TV notification** with your own text | ✅ | – | – | – |
| **Return** to what was playing afterwards: reopens the app and resumes it, or turns the TV off again if it was off | ✅ | – | – | – |
| **Touchpad** / pointer control and an on-screen keyboard | ✅ | – | – | – |
| **Playing / paused** state, read from the TV itself ([details](docs/features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv)) | ✅ on [supported models](docs/features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv) | – | – | – |
| Real **inputs and HDMI names** as sources, and Picture / Sound mode selects (with local control) | ✅ | – | – | – |
| **Frame art** from HA | list, show, upload, crop, mattes | – | on/off | list, upload, mattes, slideshow, brightness |
| Signs and installs its own TV app from Home Assistant, with **per-user Samsung sign-in** | ✅ | – | – | – |
| **Several cameras at once** on one full-screen picture, with one sound camera | ✅ | – | – | – |
| **Tall corner box** for doorbells that film upright (new in 0.5.1b1) | ✅ | – | – | – |
| Notification **icons and pictures**, with size and position | ✅ | – | – | – |
| Hide the LIVE badge and the clock, so only the **picture** shows | ✅ | – | – | – |
| Corner camera that **stays over Art Mode** on a Frame | ✅ | – | – | – |
| The TV's **picture and sound settings as sensors**, and **Light sensor** and **Dog bark detection** switches | ✅ | – | – | – |
| **Reset a stuck TV** from the SmartThings owner, from Home Assistant | ✅ | – | – | – |
| **Diagnose a camera** step by step, and **Download diagnostics** with a contact log | ✅ | – | – | – |
| Keeps its own TV app up to date, only when nothing else is on screen | ✅ | – | – | – |
| English and Arabic UI, right to left included | ✅ | – | – | – |

<sub>✅ documented by the project · – not found in its documentation. Based on each project's own
README or docs page, checked November 2026. Something out of date? Please open an issue.</sub>

More on this, and what the local OCF part is, in [How it compares](docs/comparison.md).

## Documentation

| Page | What is in it |
|---|---|
| [Features](docs/features.md) | Every feature with pictures and examples |
| [Setup and configuration](docs/setup.md) | Install options, supported devices, adding a TV, options, IP Control, removing a TV |
| [Reference](docs/reference.md) | Entities, actions, how often data updates |
| [Troubleshooting](docs/troubleshooting.md) | Fixes for common problems and known limitations |
| [How it compares](docs/comparison.md) | Side by side with the other Samsung integrations, and what the local OCF part is |
| [Development](docs/development.md) | Repository layout, tests, building |
| [Credits](docs/credits.md) | What Samstream builds on, contributors and closed issues |
| [Changelog](CHANGELOG.md) | What changed in each release |

Found a bug? Attach **Download diagnostics** (Settings → Devices & services → Samstream → the TV →
⋮) to an issue. Secrets are removed.

## License

[Apache License 2.0](LICENSE).
