<p align="center">
  <img src="https://raw.githubusercontent.com/Mrslimon/samstream/main/custom_components/samstream/brand/icon@2x.png" width="200" alt="Samstream">
</p>

<h1 align="center">Samstream</h1>

<p align="center">
  <b>Your Samsung TV, fully inside Home Assistant.</b><br>
  Cameras on the big screen, native TV notifications, live full-screen messages, a touchpad,<br>
  Frame art and app-aware automations, with optional local OCF control and no cloud.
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
