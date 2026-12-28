# Setup and configuration

The three-step version is on the [front page](../README.md#quick-start). This page has the details.

## Installation

[![Open Samstream in the store](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Mrslimon&repository=samstream&category=integration)

1. **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**: search **Samstream**,
   **Download**.
2. Restart Home Assistant.
3. **Settings → Devices & services → Add integration → Samstream.**

Not in the search? Store **⋮ → Custom repositories**, add `https://github.com/Mrslimon/samstream`
as an **Integration**, and install from there. Manual install: copy `custom_components/samstream`
into `config/custom_components/`, then do steps 2 and 3.

> **Already have the built-in *Samsung Smart TV* integration for this TV?** Disable it. Samstream
> replaces it, and it is the usual cause of repeated "Allow?" popups on the TV.

### Installing the TV app with another tool

If your TV's Developer Mode host is `127.0.0.1` (TV-Store), Home Assistant cannot reach it for the
first install. Set the host to Home Assistant's address once, press **Install Samstream app**, and
set it back: later updates go through the helper app on the TV. Start those yourself, from the
update entity or the button: Samstream may open for a few seconds.

To never change the host, run **Developer tools → Actions → `samstream.export_app`** for the TV (admins only). A
notification gives a download link for `Samstream.wgt`, unsigned and with this TV's settings.
If Home Assistant installed Samstream on the TV before, delete it there first: the TV refuses
a copy signed by someone else. Sign and install it with your tool, and repeat after an update that changes the TV app. It holds
the TV's Samstream secret, so do not share it. Native notifications and the corner camera need a
second app that only Home Assistant installs, so they are not part of this download.

## Supported devices

- **Works on Tizen 9 first, and on older TVs too.** The main test TVs are a 2023 QN800C and a 2024
  Frame (Tizen 9). Users have also reported Samstream working on a 2019 Q80 and a 2019 RU7020
  (Tizen 5), a 2020 Q65T, a 2021 AU9000, a 2024 Q64D and a 2025 QN80F, and local control setup on a
  2026 S90H. Not every feature has been tried on every one of them. TVs from 2019 (Tizen 5) on are
  expected to work.
- **2020 Q70T (QN65Q70TAFXZA):** reported working by [CCOSTAN](https://github.com/CCOSTAN): the
  native notifier installs and shows a live corner camera preview while a Roku plays over HDMI
  (on a locally patched 0.4.4).
- **2017 and 2018 (Tizen 3 and 4):** they have no .NET apps, so no native notifications or corner
  camera. On a 2017 Frame (UE65LS003), [@wbaeck](https://github.com/wbaeck) confirmed install,
  full-screen camera without sound, text messages, volume and art actions. See the
  [older TVs table](../README.md#older-tvs-what-we-know-so-far).
- **2016 (Tizen 2.4):** a separate build of the TV app, installed automatically, since 0.5.1b10
  (beta). Not confirmed on a TV yet. The camera plays without sound. This TV refuses a
  self-signed HTTPS certificate, so it needs an `http://` Home Assistant address. 2015 and
  older: untested.
- **Local control (OCF)** needs the TV's SmartThings service, which very old models lack. They
  work with everything else.

On the TV you need:

- **Developer Mode** (so Home Assistant can install the app).
- A free **Samsung account** sign-in, once per Home Assistant.
- **Power On with Mobile** (Wake-on-LAN), to wake a sleeping TV.

## Configuration

Everything is set up through the UI; there is no YAML configuration.

**Adding a TV:**

1. Enter the TV's IP (or pick it from discovery).
2. **Developer Mode:** Home Assistant checks it can install over `sdb`. If not, it shows the
   exact screen to set, with the IP split into the TV's four boxes (reversed for right-to-left
   menus).
3. **Samsung sign-in**, once: issues the certificate the TV app is signed with. It covers every
   TV afterwards, lasts a year, and warns before it expires.
4. The Samstream TV app installs by itself.
5. **Local control (optional):** pair with an on-screen PIN. If Home Assistant cannot reach the
   TV directly (a container without host networking), it offers a small helper to run once
   from a computer on the TV's network.

**Options** (Configure on an added TV), by section:

| Section | Parameters |
|---|---|
| Network | the TV's IP, Wake-on-LAN target, how often to check the TV |
| App signing | re-run the Samsung sign-in; import/export certificates |
| TV app | extra apps to pin, UI language, theme, auto-update |
| Local control | pair / reconnect / release; port and advertised host, for unusual networks |
| Voice bridge | turn the per-TV webhook on/off, show the reply on the TV |
| Playback | resume playback after a takeover; what "off" means on a Frame (fully off or Art Mode) |
| Cameras | the cameras in the TV app; corner view on or off, corner, box size, how the picture fills it (fit, fill or stretch), time on screen; text position and size |

### IP Control (optional)

A second, direct line to the TV on your own network, for switching inputs.

1. Turn the TV on (not in Art Mode).
2. On the TV: **Settings → Connection → Network → Expert Settings → IP Remote**, turn it on.
3. In Home Assistant: **Configure** → **IP Control** → **Pair now**, then select **Allow** on the TV.

The **IP control** sensor is on while the TV answers this way. `select_source` then switches HDMI 1 to 4 and Live TV directly, and the player shows the current input. An input with nothing switched on is refused with a message. Where the TV does not accept it, Samstream falls back to what it did before. New in 0.4.7b5 and not yet widely tried: input switching was checked on a 2023 QN800C.

## Removing a TV

Delete the device as usual (**Settings → Devices & services → Samstream → the TV → ⋮ →
Delete**). If local control is paired, Samstream first hands the TV back to SmartThings
(`doxm`/`pstat` ownership release) before the device disappears, so the TV is never left
owned by a Home Assistant that no longer has it configured. If the TV can't be reached at
that moment, removal still proceeds: a **Repairs** entry explains that the release couldn't
be confirmed and what to do (retry while it's awake, or remove it from the SmartThings app).

The same release happens if you just turn local control off from **Configure → Local
control → Remove**, without deleting the device.
