# How Samstream compares

## Why Samstream

Samstream is more than a remote: it puts things **on** the screen. It ships its own signed Tizen app, installed for you by Home Assistant, and hands the
TV back to what you were watching when it is done.

| | Samstream | [Samsung Smart TV](https://www.home-assistant.io/integrations/samsungtv/) (built in) | [SamsungTV Smart](https://github.com/ollo69/ha-samsungtv-smart) | [TheFab21 fork](https://github.com/TheFab21/ha-samsungtv-smart) |
|---|:---:|:---:|:---:|:---:|
| Power, volume, mute, keys, app launching | ✅ | ✅ | ✅ | ✅ |
| Know which app is on screen | ✅ (any app, also on slow TVs) | – | ✅ | ✅ |
| Open web links and YouTube videos | ✅ | – | ✅ | partial |
| Home Assistant as the TV's local OCF (SmartThings protocol) endpoint | ✅ | – | – | – |
| Live **camera streams** on the TV, with sound | ✅ | – | – | – |
| **Camera in a corner** while the app keeps playing ([details](features.md#-in-a-corner-over-what-you-are-watching)): 4 corners, 3 sizes, over whatever is playing | ✅ | – | – | – |
| Corner picture **fit, fill or stretch**, per TV or per call (new in 0.4.3) | ✅ | – | – | – |
| **Text over the camera**, with its position and size | ✅ | – | – | – |
| **Full-screen messages**, with text you can update live | ✅ | – | – | – |
| Message **sound**: a chime from the media library or text-to-speech | ✅ | – | – | – |
| **Native TV notification** with your own text | ✅ | – | – | – |
| **Return** to what was playing afterwards: reopens the app and resumes it, or turns the TV off again if it was off | ✅ | – | – | – |
| **Touchpad** / pointer control and an on-screen keyboard | ✅ | – | – | – |
| **Playing / paused** state, read from the TV itself ([details](features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv)) | ✅ on [supported models](features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv) | – | – | – |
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

### The local part

SmartThings controls Samsung TVs over **OCF**. We reverse engineered the TV's side of it so
that **Home Assistant itself is the endpoint the TV connects to**: the app on screen, the input
and power changes are pushed the moment they happen, without Samsung's cloud.

It is optional, and it has one trade-off: while it is on, the SmartThings app cannot control
that TV. One click releases the TV back to SmartThings. Everything else in Samstream works
without it.
