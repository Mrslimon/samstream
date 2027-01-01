# Troubleshooting and known limitations

## Troubleshooting

- **Art actions fail with no Allow prompt on the TV:** the TV only pairs its remote and art
  channels with a client in its own subnet. From another VLAN the connection times out at once.

**The TV keeps asking "Allow?"**

- A popup named `HomeAssistant` comes from Home Assistant's built-in *Samsung Smart TV*
  integration, not Samstream (ours is `Home Assistant Samstream`). Samstream already does
  everything it does, so remove it: **Settings → Devices & services → Samsung Smart TV →
  ⋮ → Disable** (or Delete), then clear old `HomeAssistant` entries in the TV's *Device
  Connection Manager*. Point any automation that used its `media_player` at Samstream's.

**A camera or message is slow to open**

- Slow only from the Home screen? Samstream has to find out which app is on screen, and a TV
  with many apps answers slowly. Since 0.4.3 it waits at most 6 seconds.
- A slow *current app* sensor: lower the check interval under **Configure → Network**.
- A black corner box for several seconds before the picture shows is the camera taking time to send its first full frame, mostly cameras reached through a bridge such as Neolink. Point a Generic Camera at Home Assistant's go2rtc restream (`rtsp://127.0.0.1:18554/generic_<entry_id>`) with **Preload camera stream** on, and use that camera for the corner. With 0.5.0 the debug log line `timing: …` shows where the time goes. Thanks to wsonnenws-afk for measuring this (#30).

**A camera does not show, and the log says `Refused a request from the Samstream TV app`**

- The TV app's requests are answered only when they come straight from the TV's own address.
  A reverse proxy, NAT (a guest or NATed VLAN), or a container network that hides the source
  address (Docker Desktop on Windows or macOS, rootless Docker or Podman) gets in the way. Set
  Home Assistant's **internal URL** (Settings → System → Network) to Home Assistant's own IPv4
  address and port, let the TV connect to it without NAT, and give a Home Assistant container
  host networking. The log line names the address the request came from.
  The one proxy that works is the one set up for [HTTPS for the TV only](features.md#https-for-the-tv-only).

**Install and setup**

- **"The TV did not show the notification":** turn the TV on, open the Samstream app once, try
  again. Still failing: press **Install Samstream app** on the device page.
- **"Developer Mode needed" keeps showing:** the host IP in the TV's Developer Mode screen
  must match Home Assistant's LAN address exactly, and the TV needs a full restart after
  changing it. The repair card spells out the IP, reversed for right-to-left menus.
- **Install or app signing says the TV does not accept installs, even after a restart:** with
  the TV on another network or VLAN, a source NAT rule on the router can replace Home
  Assistant's address with the router's. The TV accepts only the Developer Mode host IP, so
  exempt Home Assistant's traffic to the TV on port `26101` from NAT. Thanks to marcoeloy for
  finding this (#53).
- **`install failed: 118`, or a newly added TV won't install:** sign in again under
  **Configure → App signing → Sign in with Samsung**. A certificate only covers the TVs it was
  issued for. On a 2017 or 2018 TV, if it still fails, attach the TV log from the Home Assistant
  log to an issue.
- **"Invalid format of certificate in signature":** check the TV's date and time, and that the
  TV can reach the internet. A DNS rule that blocks Samsung's time servers can leave the clock
  in 1970. Then do the full Developer Mode restart (hold power until the logo) and install again.

**Local control**

- **Won't connect:** the TV must reach Home Assistant on `5684/tcp`. In Docker, publish that
  port or use host networking; a **Repairs** entry names the fix.
- **Worked, then stopped:** open **Configure → Local control** and pair again (the TV was reset
  or re-added in SmartThings).
- **"No server Finished from the TV", even after a power cycle:** add the TV in the SmartThings
  app, remove it again right away, then pair again. That resets what a power cycle does not.

**Reporting a bug:** attach **Download diagnostics** (Settings → Devices & services → Samstream →
the TV → ⋮). Secrets are removed.

## Known limitations

Samsung's TVs set some hard limits. Samstream works around what it can; these remain.

**On the TV**

- **A 2020 Frame may not wake with local control on.** One QE50LS03T stopped answering after a
  night or two with it on, and woke normally with it off (#12). If yours does this, use
  **Configure → Local control → Turn off and hand the TV back to SmartThings**.
- **Native notifications need a running notifier.** It starts with the Samstream app, so open
  the app once after the TV restarts. A corner camera also starts it when needed (Developer Mode
  and app signing set up in Home Assistant). Notifications show only while the screen is on.
- **The corner camera is pictures, not video.** The TV's video decoder belongs to the app
  underneath, so the box shows about 8 pictures a second without sound, and the remote cannot
  close it. The text sits at its top or bottom (*Middle* counts as bottom).
- **No exact volume over an optical, ARC/eARC or Q-Symphony soundbar.** The cable carries sound one way and the TV
  reports volume 0, so with local control the volume slider is hidden while the output is
  optical; volume up and down remain. Whether they move the soundbar depends on your setup.
- **Playing or paused is known only on some TVs.** It comes from the video decoder and the
  readings differ by model ([details](features.md#%EF%B8%8F-playing-or-paused-read-from-the-tv)). Where the TV
  cannot tell, Samstream pauses the app and presses Play afterwards; a pause made through Home
  Assistant is remembered, but one made with the TV's own remote is not. Turn off *Resume
  playback afterwards* if that resumes apps you had paused.
- **Live TV and HDMI look like "the last app"** without local control. The TV keeps reporting
  the last app as visible after you switch to Live TV or an input, so going back can reopen
  that app instead of staying on Live TV. With local control, Samstream switches back to the
  input.
- **Typing needs the TV's own keyboard.** *Type on TV* works in the browser and sign-in
  fields; apps with their own on-screen keyboard (YouTube) ignore it.
- **The pointer needs an app that shows one** (the web browser). Elsewhere a click opens the
  TV's own pointer panel.
- **Camera sound plays full screen only**, sent to the TV as AAC; a corner camera is silent.
  Switch it off under **Configure → Cameras → Camera sound**. Video is H.264, or H.265
  where the TV supports it; MJPEG cameras are not supported.
- **A 2019 (Tizen 5) TV may refuse local control.** One RU7100 stores our certificate and still
  rejects the connection; the Home Assistant log then says `TLS connection failed to start`.
- **Local control depends on the TV's SmartThings service**, which some very old models lack
  or disable; those TVs work with everything except the local-control entities and the
  push-based updates.

**Setup**

- **Developer Mode is required** to install the TV app, and it allows **one** computer: its
  host IP must be Home Assistant's. After turning it on or changing the IP, the TV needs a
  full restart (hold the power button; on The Frame, unplug it for 30 s).
- **Right-to-left menus** (Arabic and others) can store the Developer Mode IP backwards on
  some models; Home Assistant detects this and explains the fix.
- **Samsung certificate:** a free Samsung account sign-in issues it, valid for a year
  (Home Assistant warns before it expires). Each new TV needs one more sign-in; it then
  covers every TV.
- **Waking the TV** needs *Power On with Mobile* (Wake-on-LAN) on the TV. With Home Assistant
  in Docker, discovery and Wake-on-LAN broadcasts may not reach the TV: add the TV by IP and
  set the Wake-on-LAN target under *Configure → Network*.
- **A TV on a network cable** reports its Wi-Fi MAC address. Samstream finds the Ethernet
  one by itself while the TV is on. If Home Assistant cannot see the TV's network (Docker
  bridge, another subnet), enter it under *Configure → Network → Wired MAC address*.
- **The dashboard card** appears once a TV is added (Home Assistant loads the integration
  only then).
- **App logos** come from each app's public website icon; apps without a known site keep a
  letter tile, and you can add your own image.
