# Changelog

Every release's section below is what Home Assistant shows in the update dialog.

## 0.6.2b3 (2027-01-01)

- **Fixed:** Turning on a TV connected by network cable. It reports its Wi-Fi
  address, so Wake-on-LAN missed it. Samstream now finds the cable's address by
  itself while the TV is on and wakes both; there is nothing to set (#73, thanks
  @Geosr600). If Home Assistant cannot see the TV's network (Docker bridge,
  another subnet), type it under **Configure → Network → Wired MAC address**.
- **Confirmed:** `button_in_corner` works on a real TV (QLED Q90T, 2020)
  (#72, thanks @figafado-cmyk).

## 0.6.2b2 (2026-12-31)

- **New (experimental, not yet tried on a real TV):** `button_in_corner: true`
  unlocks from the corner box with two presses of **OK**, then closes it (#72).
  Off by default and not available with a PIN. Press **Install Samstream app**
  again to get it.
- **Fixed:** **Camera sound** could not be turned off: the setting was never saved (#71).
- **Fixed:** A camera removed under **Configure → Cameras** came back after saving (#71).
- **Fixed:** A camera that was not ready when Samstream started (Frigate loading
  later) was missing from the TV app until a reload (#71).

## 0.6.2b1 (2026-12-30)

- **Fixed:** The diagnostics download no longer includes the TV's serial number,
  device IDs or Bluetooth address (#48).
- **New:** Diagnostics list the rate of every video decoder counter, to find the
  right one for TVs that always read `playing` (#70). This needs the new helper
  app: press **Install Samstream app** once. It does not fix the state yet.

## 0.6.1 (2026-12-30)

Everything since 0.6.0 in one stable release. **To get the helper app fixes, press *Install Samstream app* once on each TV.** Security: if you installed the TV app from the 0.6.1b7 beta and use `127.0.0.1` as the Developer Mode host, do that install with Home Assistant's address as the host.

### 🔌 Local control

- **Fixed:** A 2022 Frame (Tizen 6.5) could drop the connection over the keep-alive answer. A TV from 2023 or later is no longer given that answer by mistake (#37).
- **Fixed:** Setting up local control on a 2026 TV (seen on an S95H) could fail although the TV had already connected (#67).
- **Changed:** When a TV pairs but never connects, the log and the setup screen now say more about why and what to do (#67). Diagnostics show the keep-alive messages.
- **Changed:** Local certificates now start in 1970, so a TV whose clock is behind does not see them as not yet valid. Whether this helps the 2019 TVs that report `unknown_ca` is not confirmed (#34, #57, #64).

### 📺 Cameras and back to your app

- **Fixed:** A camera opened right after Back now shows on TVs that ignored that first launch (#63, thanks @liltof).
- **Fixed:** Closing a camera returns to the app you were watching on TVs that report the last HDMI input or land on Samsung TV Plus (#60, thanks @liltof).
- **Fixed:** Prime Video on older TVs could show as "Other app" (#64).

### 🧩 Helper app and installing

- **New:** The TV app can be installed and updated while the Developer Mode host stays `127.0.0.1`, through the helper app already on the TV (#61, #66, thanks @PeterLinuxOSS). The first install still needs Home Assistant's address as the host.
- **Fixed:** The corner camera and notifications no longer stop after standby on TVs where Home Assistant cannot start the helper app over sdb (#61, #62, thanks @PeterLinuxOSS).
- **Fixed:** On older TVs the first corner camera or picture after the helper app started could stay invisible (#62).
- **Fixed:** An unanswered "Allow" popup on the TV is no longer shown again and again (#68, thanks @PeterLinuxOSS).

## 0.6.1b9 (2026-12-29)

- **Fixed:** When nobody answers the TV's "Allow" popup, it is no longer shown
  a second time right away, and starting the helper app no longer brings it back
  every few minutes. It can come back after the TV has been off.
- **Fixed:** Setting up local control on a 2026 TV (seen on an S95H) could fail
  although the TV had already connected: Samstream sent the address again and
  the TV dropped the connection.

## 0.6.1b8 (2026-12-28)

- **Security fix for 0.6.1b7:** the TV now holds no key that can open developer
  access through the helper app. It only checks Home Assistant's signature, so
  reading your network during an install gives nothing away. If you installed
  the TV app from 0.6.1b7 and use `127.0.0.1` as the Developer Mode host, press
  **Install Samstream app** once more with Home Assistant's address there.

## 0.6.1b7 (2026-12-28)

- **New:** The TV app can be installed and updated while the Developer Mode host
  stays `127.0.0.1`, through the helper app that is already on the TV (#61,
  thanks @PeterLinuxOSS). The first version with this still has to be installed
  the old way, with Home Assistant's address: press **Install Samstream app**
  once, then set the host back.

## 0.6.1b6 (2026-12-28)

For TVs that pair for local control but never connect (#67).

- The log shows the TV's setup status before and after the cloud address is
  written, waits a little longer when the TV has not moved, and warns when it
  probably will not connect.
- The "TV did not connect" screen says what to do: add the TV in SmartThings,
  delete it there, then set up local control again.


## 0.6.1b5 (2026-12-28)

- **Fixed:** On older TVs the first corner camera or picture after the helper app started could stay invisible (#62).
- **Fixed:** A TV whose Developer Mode host shuts Home Assistant out (127.0.0.1) can have the helper app started again over the remote channel (#62).

## 0.6.1b4 (2026-12-28)

A test for the 2019 TVs that reject local control with `unknown_ca` (#34, #57,
#64). It may not be the cause.

- The local cloud's certificates now start in 1970, so a TV whose clock is
  behind no longer sees them as not yet valid. An existing CA is re-dated with
  the same key: paired TVs stay paired. A TV that rejected the certificate must
  be released and paired again.
- The debug log shows the TV's clock as its hello reports it, and how the TV
  filed each credential (type, usage and encoding, never its data).

## 0.6.1b3 (2026-12-28)

- **Fixed:** Prime Video on older TVs could show as "Other app": Samstream now also looks for its other app ID (#64).

## 0.6.1b2 (2026-12-27)

- **Fixed:** A camera opened right after Back now shows even when the TV ignores the first launch because Samstream is still closing (seen on a 2021 QN95A), and Back from it still returns to the app you were watching.

## 0.6.1b1 (2026-12-27)

### 🔌 Local control

- **Fixed:** A TV from 2023 or later is no longer given the keep-alive answer meant for Tizen 6.5 TVs, even if Home Assistant saved that mark for it earlier (#37).
- **Changed:** Diagnostics now show the TV's keep-alive messages, our answers, and which of our requests it left unanswered.

### 📺 Back to the app you were watching

- **Fixed:** On a TV whose IP Control keeps naming the last HDMI input while an app is open (a 2021 QN95A says "HDMI2" over Plex), the camera went back to that HDMI input instead of the app. The app the TV reports now wins.
- **Fixed:** OK on the corner box's button now remembers the app under the box, so closing the camera after the button goes back to it.
- **Fixed:** Back on the full-screen camera reopens the app underneath when the TV lands elsewhere (a 2021 QN95A always lands on Samsung TV Plus).

### 📌 Corner camera and notifications

- **Fixed:** The corner camera and notifications no longer stop after standby when the TV's Developer Mode is off or its host is `127.0.0.1`: the helper app is left running, because Home Assistant could not start it again (#61, thanks @PeterLinuxOSS). A 2020 or 2021 Frame still quits it for a quiet night.

## 0.6.0 (2026-12-26)

Everything since 0.5.0 in one stable release. **After updating, press *Install Samstream app* once on each TV.**

### 🔘 Buttons on your TV that control your home

- **New:** Put a button over a camera. The viewer presses OK, confirms (with a PIN if you like), and Home Assistant runs your own automation: unlock the door, open the gate, switch a light (#55, thanks @mtchecker). [How to set it up](https://github.com/Mrslimon/samstream#control-your-home-with-a-button-on-the-tv).
- **New:** `button_close: true` closes the camera after a confirmed press, and `button_https_only: true` refuses the button over plain HTTP.
- **New, experimental:** the button on the corner camera. Not yet tried on a real TV.
- **New:** **TV address (HTTPS)** gives the TV app an HTTPS address of its own, through your own reverse proxy (#58). Not yet tried on a real TV.

### ⚡ A TV that shows "on" without the wait

- **Faster:** Power on is published before the slow reads of volume and apps. A 2020 Q60T that took 41 to 44 seconds was measured by the contributor at under a second with an earlier version of this change (thanks @PierfrancescoArdino, #59).
- **Fixed:** Source and channel follow input changes sooner, and Live TV no longer shows the previous HDMI input.
- **Fixed:** The helper app is now told to quit when you turn the TV off from Home Assistant, not only when it goes off by itself.
- **Note for 2020 and 2021 Frame owners:** the faster wake can read a TV's state just after it reported being off. If your Frame stops waking, please tell us in [#12](https://github.com/Mrslimon/samstream/issues/12).

### 📺 More TVs

- **New:** Playing and paused on the 2020 Q60T (#46) and the 2021 AU7100 series (#42, thanks @fadizg).
- **New:** A separate TV app for 2016 TVs, from a patch by @ksleontiev (#43). Camera sound is missing there.
- **Fixed:** The camera plays on 2017 TVs instead of stopping on one picture (#39), without sound.
- **Fixed:** A tall doorbell picture no longer leaves a blank corner box (#31).
- **Fixed:** Older TVs that report no power state are no longer shown on while off, or off while on (#32, #43).

### 🔊 Sound, 🖼️ Frame and 🛠️ everyday fixes

- **Fixed:** Volume works better with soundbars and AV receivers (#44, #48, #52, thanks @reitermarkus).
- **Fixed:** **Fully off** really turns a Frame off (#35, thanks @rouxton), and art actions work on TVs with Art Mode that do not call themselves a Frame (#38).
- **Fixed:** A TV with no MAC address no longer breaks every update (#50, thanks @jaydeep-pipaliya).
- **New:** `samstream.export_app` hands you the TV app to install with your own tool (#14, #47).
- **New:** A much fuller diagnostics file, and clearer messages when local control, sign-in or an install fails.

### 🔐 Local control

- **Fixed:** Several setup and connection fixes for 2019 and 2022 TVs (#34, #37, #41). These models are not all confirmed working yet.
- **Changed:** 2020 and 2021 Frames are read less often and left quiet while off, and there is a **Silent helper app** option, off by default, for a Frame that does not wake (#12). That problem is not proven fixed.

## 0.5.1b25 (2026-12-25, beta)

### 🤫 Silent helper app, to try on a Frame that does not wake (#12)

- **New:** **Silent helper app** under the TV app settings, off by default. The helper app on the TV is started only to show a camera box or a notification and is told to quit afterwards, so nothing of it stays running. Playing or paused is not reported while it is on. Not yet tried on a real TV, and not proven to fix #12 (thanks @MichelM-HA).

## 0.5.1b24 (2026-12-25, beta)

### 🔘 Corner button when Home Assistant cannot be reached

After updating, press **Install Samstream app** once on each TV: the fix needs TV app 0.17.9.

- **Fixed:** Pressing OK on the corner box when the TV could not reach Home Assistant opened the Samstream welcome screen instead of staying on what was playing (#58, thanks @mtchecker). The box now stays, without its button, and closes on its own. Not yet tried on a real TV.

## 0.5.1b23 (2026-12-25, beta)

### 🔒 HTTPS for the TV only

No TV app update; press **Install Samstream app** only after setting the new address.

- **New:** **Configure → Network → TV address (HTTPS)** gives the TV app an HTTPS address of its own, so the camera and its button can be encrypted while Home Assistant stays on HTTP for everything else (#58, thanks @mtchecker). You provide the reverse proxy and certificate: see [HTTPS for the TV only](https://github.com/Mrslimon/samstream/blob/main/docs/features.md#https-for-the-tv-only). Not yet tried on a real TV.

## 0.5.1b22 (2026-12-25, beta)

### 📺 Older TVs: shown as off while on, and camera freezes

If you have a 2015 or 2016 TV, press **Install Samstream app** once on it after updating: the camera change needs TV app 0.17.8.

- **Fixed:** A TV that reports no power state was shown as off while on when it refused the volume request, for example with its sound on a receiver (#43, thanks @ksleontiev).
- **Changed:** On 2015 and 2016 TVs a camera stream that falls 15 seconds behind is opened again. Not yet tried on such a TV (#43).
- **Changed:** When reading the TV's settings times out, the error now says that this read causes the TV's permission prompt. The prompt itself can still appear (#45).
- **Help:** Install errors and the troubleshooting page now mention NAT rules between networks or VLANs (#53, thanks @marcoeloy).

## 0.5.1b21 (2026-12-24, beta)

### 🔘 Close the camera after its button

No TV app reinstall needed.

- **New:** `button_close: true` closes the full-screen camera shortly after the button is confirmed (#55, thanks @mtchecker).

## 0.5.1b20 (2026-12-23, beta)

### 🔊 Exact volume on soundbars that ignore it

No TV app reinstall needed if you already installed it from 0.5.1b19.

- **Fixed:** Some Bluetooth soundbars accept an exact volume and then ignore it. Samstream now reads the volume back and uses the volume keys if it did not move (#52, thanks @reitermarkus).

## 0.5.1b19 (2026-12-23, beta)

### 🔘 Camera button on the corner box and HTTPS only, channel sensor fixed

After updating, press **Install Samstream app** once on each TV: the changes need TV app 0.17.7.

- **Fixed:** With local control switched on but not connected, the channel sensor stayed empty even though IP Control reported the channel (#54).
- **New:** `button_https_only` refuses the camera button unless the TV reaches Home Assistant over HTTPS (#55).
- **New, experimental:** `corner: true` with a button puts it on the corner camera: OK opens the camera full screen, Back closes the box (#55). The box holds the remote while it shows. Not yet tried on a real TV.

## 0.5.1b18 (2026-12-23, beta)

### 🔘 A button on the camera

After updating, press **Install Samstream app** once on each TV: the button needs TV app 0.17.6.

- **New:** `play_stream` can put a button over the camera. The viewer presses OK, confirms (or enters a PIN), and Home Assistant fires the `samstream_action` event for your own automation, for example to unlock the door (#55). The setup and what it does and does not protect against are in [the guide](https://github.com/Mrslimon/samstream/blob/main/docs/features.md). Not yet tried on a real TV.

## 0.5.1b17 (2026-12-23, beta)

### 🛠️ Fixes from the latest reports

After updating, press **Install Samstream app** once on each TV: the helper changes (#12, #46) reach the TV only then.

- **Fixed:** A TV that reports its MAC address as `none`, such as a 2020 Q60T, no longer makes every update fail, and turning it on works again (#50, thanks @jaydeep-pipaliya).
- **New:** The 2020 Q60T reports playing and paused (#46, thanks @PierfrancescoArdino).
- **Changed:** The notification helper on the TV now quits when the TV goes to standby and starts again when it comes on (#12).
- **Fixed:** When the TV refuses an exact volume, such as with a Bluetooth soundbar, the volume slider now presses volume up or down to get there (#52).
- **Changed:** If a TV hangs up during the Developer Mode connection, Samstream now also tries a second way of saying hello. Not yet tested on a TV that needs it (#53).
- **Changed:** The TV's answer to a sound output change is now in the debug log, to find out why some TVs ignore it (#48).
- **Fixed:** A failed Samsung sign-in now writes the reason to the Home Assistant log (#49).

## 0.5.1b16 (2026-12-21, beta)

### 📦 Install with your own tool, and fewer prompts

- **New:** `samstream.export_app` gives you the TV app as an unsigned .wgt with your TV's settings, to install with another tool (#47, #14).
- **Fixed:** With a Q-Symphony soundbar the volume slider is hidden instead of failing (#48).
- **Fixed:** A TV that never answers the input-names read is no longer asked again after every restart, and you can turn that read off under **Configure** (#45).
- **Fixed:** A TV Home Assistant already knows is not told "unauthorized" when it asks something before signing in again (#37).
- **New:** The log says why a TV broke off the local-control TLS connection (#34).

## 0.5.1b15 (2026-12-18, beta)

### 🖼️ Gentler on a 2020 or 2021 Frame

- **Changed:** While a 2020 or 2021 Frame is awake, Samstream now re-reads its state over local control every 50 seconds instead of every 20, about 2.5 times fewer requests. A tester's Frame still died overnight with the quiet-at-night mode of 0.5.1b11, so this tests whether the load while it is awake is the cause. Other TVs are unchanged ([#12](https://github.com/Mrslimon/samstream/issues/12)).

## 0.5.1b14 (2026-12-17, beta)

### 🔐 Checking that the TV really stored our certificate

- **New:** After the pairing PIN, Samstream now reads the TV's credentials back and checks that our certificate authority was stored. The result is in the Home Assistant log at info level (`onboard: trust CA as ... stored: ...`) ([#34](https://github.com/Mrslimon/samstream/issues/34)).
- **Changed:** If the TV did not store it, Samstream writes it once more under the name the OCF standard uses (`oic.sec.cred.trustca`). A 2019 TV rejected our certificate with `unknown_ca` although the write went out, so this is a guess at why; it is not tested on that TV.

## 0.5.1b13 (2026-12-15, beta)

### 🔧 Setting up local control again after a try that did not connect

- **Fixed:** Every time you pressed Submit on "Set up local control", Samstream made a new owner ID. A TV this Home Assistant already owned could then not be handed back, and the hand-back failed with "no server Finished" ([#34](https://github.com/Mrslimon/samstream/issues/34)). The owner ID is now kept.
- **Changed:** When setup owns the TV but the TV never connects, Samstream now hands the TV back, so the next try gets a PIN again. Before, the retry said SmartThings owned the TV and only a Smart Hub reset cleared it. Not tested on a real TV yet.

## 0.5.1b12 (2026-12-15, beta)

### 🔊 Volume with a receiver, and older TVs that look on while off

- **Changed:** When the TV's sound goes to an AV receiver over HDMI eARC, the volume slider is hidden, like for an optical soundbar. Volume up, down and mute still work and reach the receiver ([#44](https://github.com/Mrslimon/samstream/issues/44)).
- **Changed:** A TV older than 2018 that reports no power state is now shown as off when its volume service stops answering, instead of staying "on" because it is still on the network ([#32](https://github.com/Mrslimon/samstream/issues/32)). Not tested on such a TV yet.

## 0.5.1b11 (2026-12-15, beta)

### 🌙 A Frame that stays dead overnight, and a 2022 Frame that drops local control

- **Changed:** On a 2020 or 2021 Frame, Local control now goes quiet while the TV is in standby or not answering: Samstream stops serving the TV's local-control link and opens it again when the TV is back on ([#12](https://github.com/Mrslimon/samstream/issues/12)). Every TV that signs in no longer gets a burst of reads while it reports it is off, and a sign-out from the TV is now handled. This is an experiment for a Frame that needs a power cycle in the morning; it is not confirmed to cure it.
- **Changed:** A 2022 Frame (Tizen 6.5) that drops local control right after its keep-alive gets both of its keep-alive messages answered the way Samsung's own code expects ([#37](https://github.com/Mrslimon/samstream/issues/37)). Other TVs keep today's answer. This may not stop the drops.
- **New:** The diagnostics file now says how every local-control connection ended (the TV closed it, sent Release or Abort with its text, a TLS error, or we closed it), and decodes the TV's own cloud log into times. The journal times were blacked out before; that is fixed.
- **New:** Home Assistant shows a repair when LocalThings or SmartThings also control the same TV while Local control is on, and a notice on a 2020/2021 Frame with Local control on. The other Samsung integrations are only listed in diagnostics.
- **New (temporary, for [#32](https://github.com/Mrslimon/samstream/issues/32)):** the action `samstream.power_probe` runs a guided one-off test of how a TV behaves when it is turned on and off, and saves one file to send us. It only reads from the TV.

## 0.5.1b10 (2026-12-14, beta)

### 📺 2016 TVs (Tizen 2.4): a TV app of their own

- **New:** A 2016 TV showed a black screen with the Samstream app ([#43](https://github.com/Mrslimon/samstream/issues/43)). Samstream now installs a separate build made for its old engine, from the patch by [@ksleontiev](https://github.com/ksleontiev), who got it working on a UE49KS7000. This port of it has not been tried on a TV yet. The camera plays without sound, and the Home Assistant address must be `http://`. Newer TVs get the same app as before.

## 0.5.1b9 (2026-12-14, beta)

### 🛠️ TVs set up by host name, older TVs, and a quiet TV while it is off

- **Fixed:** Local control setup failed with `no HelloVerifyRequest from the TV` when the TV was added by a host name instead of an IP address ([#41](https://github.com/Mrslimon/samstream/issues/41), [#32](https://github.com/Mrslimon/samstream/issues/32)). The same applies to the LAN helper.
- **Changed:** Local control sends nothing to a TV that reported it is off. This is meant for a Frame that is dead in the morning until the power is cut ([#12](https://github.com/Mrslimon/samstream/issues/12)); it is not confirmed to cure it.
- **Fixed:** Installing the TV app on a 2016 TV (Tizen 2.4) stopped with "No DUID" ([#43](https://github.com/Mrslimon/samstream/issues/43)), and the app now goes to the folder that TV uses. The TV app itself does not run on a 2016 TV yet.
- **Fixed:** A camera whose H.264 level the TV does not offer is now re-encoded instead of sent as it is ([#43](https://github.com/Mrslimon/samstream/issues/43)).
- **Fixed:** The camera grid on a 2017 TV (Tizen 3.0) showed only its label ([#39](https://github.com/Mrslimon/samstream/issues/39)). Not tried on a TV.
- **New:** The debug log says when a camera is opened full screen and whether a corner box was asked for ([#31](https://github.com/Mrslimon/samstream/issues/31)).
- **New:** playing or paused on the 2021 AU7100 series (checked on a GU55AU7199, Tizen 6.0), whose decoder line is `imvq-mfc-dec`. It counts once per frame (about 125 per second on YouTube, 25 on a 25 fps stream) and 0 when paused. This TV has no line that tells paused from no video, so inside an app with nothing playing it reads as paused; the Home screen still reads as on. Thanks @fadizg ([#42](https://github.com/Mrslimon/samstream/pull/42)).

## 0.5.1b8 (2026-12-13, beta)

### 📺 Camera on a 2017 TV (Tizen 3.0): a moving picture instead of one still

- **Fixed:** On a 2017 TV (Tizen 3.0) the camera showed one picture and then stopped with a decode error ([#39](https://github.com/Mrslimon/samstream/issues/39)). The app now loads there, and asks for a stream whose every fragment starts on a key frame, which that TV needs. Home Assistant then re-encodes the camera with a key frame every half second. On Tizen 3.0 the camera plays **without sound**, because the live camera sound still broke playback there. Newer TVs are not affected. Checked on a 2017 Frame (UE65LS003).

### 🖼️ Art actions and Tizen 6.5

- **Fixed:** Art actions now work on a TV that has Art Mode but does not report itself as a Frame, such as the 2026 S99H ([#38](https://github.com/Mrslimon/samstream/issues/38)).
- **Changed:** A Tizen 6.5 TV's local control profile is now kept across restarts ([#37](https://github.com/Mrslimon/samstream/issues/37)).

## 0.5.1b7 (2026-12-12, beta)

### 🖼️ Local control on a 2022 Frame (Tizen 6.5): keeps the connection longer

- **Changed:** A 2022 Frame connected and dropped seconds later ([#37](https://github.com/Mrslimon/samstream/issues/37)). Its owner, @ToBeHH, found two causes: it refuses our answer to its keep-alive, and it hangs up on an empty device profile. Samstream now notices a TV that repeats the same keep-alive and answers it the way that TV accepts, and then also gives it its own device profile back. Other TVs are answered as before. **This is not a full fix yet:** the TV still dropped in the reporter's tests with both changes made by hand.

## 0.5.1b6 (2026-12-12, beta)

### 🔎 A TV that goes dead overnight: a fuller diagnostics file

- **New:** **Download diagnostics** now says what happened to the TV's connection during the night, so the next report shows the cause. The file lists every time the TV connected to or left local control (with how long it lasted and how much was sent each way), each power change the TV reported, and, when the TV does not answer the regular check, why: the error and whether the TV's ports refuse a connection (the TV is awake) or time out (its network is gone). It also says when the log began. The log keeps 400 lines (was 200) and nothing about the TV changes. This is for a Frame that is dead in the morning until the power is cut ([#12](https://github.com/Mrslimon/samstream/issues/12)).

## 0.5.1b5 (2026-12-12, beta)

### 🚪 Corner camera: blank picture from a tall doorbell

- **Fixed:** A doorbell that sends a 1600x2200 picture (a Eufy, [#31](https://github.com/Mrslimon/samstream/issues/31)) showed a blank corner box. The log said "Could not open encoder" and no picture ever reached the TV. Samstream now tells ffmpeg to accept that kind of picture when it makes the JPEG frames. I could not reproduce it with my own ffmpeg, so this is not confirmed on a real doorbell: please test and report back.

## 0.5.1b4 (2026-12-09, beta)

### 🔎 Local control: say what the TV sent back

- **Changed:** When the TV does not answer the first step of local control pairing, the error now says what reached Home Assistant: nothing at all, or a refusal with its alert code, and from which port. It was only "no HelloVerifyRequest from the TV" before. Nothing about pairing itself changed. This is for a 2018 TV that never gets past the PIN ([#32](https://github.com/Mrslimon/samstream/issues/32)); please run the setup again and paste the full line.

## 0.5.1b3 (2026-12-09, beta)

### 🖼️ Frame: Fully off really turns it off

- **Fixed:** With **Turning the Frame off** set to **Fully off**, turning a Frame off now really switches it off. It used to send one held Power press, which recent Frame firmware reads as a short press: the TV went to or left Art Mode, or stayed in the app on screen. Power is now pressed 40 times, 0.1 s apart, then released, as Home Assistant's own Samsung TV integration does. Found and fixed by [@rouxton](https://github.com/rouxton) ([#35](https://github.com/Mrslimon/samstream/issues/35), [#36](https://github.com/Mrslimon/samstream/pull/36)), who saw the same sequence switch a 2024 Frame (TQ55LS03) off through the core integration. This build is checked by unit tests only; please report back on a Frame.

## 0.5.1b2 (2026-12-09, beta)

### 📺 Older Tizen local control, and a hint about the Samsung sign-in

- **Changed:** Local control setup on an older TV (Tizen 5, 2019) now checks that the TV moved on after the cloud address was saved. If it did not, setup writes the address again, up to three times, before it gives up. This is meant for a TV that accepted the PIN and saved the address but never connected (#34). It follows the notes from a TV that needed several writes. It is not tested on a Tizen 5 TV.
- **Fixed:** The Developer Mode step in setup now says that installing the Samstream app needs a one-time Samsung account sign-in. It is done in **Samstream → Configure → App signing → Sign in with Samsung**, not on the TV. Local control alone needs no Samsung account (#32).

## 0.5.1b1 (2026-12-09, beta)

### 🚪 Tall corner box and a one-line LAN helper

- **New:** `corner_orientation: portrait` on `play_stream` shows the corner camera as a tall box, for a doorbell that films upright. Three sizes follow `corner_size`: small, medium and large (#31). Checked on a 2023 QN800C over YouTube. Not tested with a real portrait doorbell.
- **New:** The local control setup shows one line to run on a computer with no browser, for example a server you reach over SSH. It downloads the LAN helper from Home Assistant's address and starts it (#32). The line is built and unit tested. It has not been run on a headless machine.
- **Fixed:** The README explains a slow corner camera start and how to speed it up with go2rtc preload (#30).

## 0.5.0 (2026-12-09)

### 🧰 Reset a stuck TV, sensor switches, and many fixes

- **New:** Reset the TV's SmartThings owner from Home Assistant, in the local control setup (the **Reset the TV's owner** option). The TV shows an OK pop-up that you must answer within 90 seconds. Use it for a TV that stays stuck on a failed pairing (#16). It is a reset, not a promise to fix every pairing problem.
- **New:** Two switches under Configuration: **Light sensor** and **Dog bark detection** (the TV's own sound sensor listens for barking only), plus a **Dog bark detected** sensor (#21). The light switch was checked on a TV. The bark detection was not tested with a real dog.
- **New:** `live_badge: false` on `play_stream` and `play_grid` hides the LIVE label. Together with `hud: false` the camera shows with nothing on top (#25).
- **New:** The TV app shows a **Loading camera** spinner while a camera starts, and its welcome text is easier to read.
- **New:** The debug log of the corner camera now says where the wait for the first picture went: connection, camera source, ffmpeg, first picture (#30).
- **Fixed:** With IP Control and no local control, a camera over an HDMI input now goes back to that HDMI input when it ends (#29). Checked on a 2023 QN800C with Home, Live TV and apps, not with a connected HDMI device.
- **Fixed:** The TV app update no longer installs while another app or an HDMI input is on screen. It waits for Home or Art Mode.
- **Fixed:** A TV that does not give its input names is asked only a few times in a row, so the Allow pop-up stops coming back (#33, #11). The Sources button still asks.
- **Fixed:** IP Control answering "Parse error" is no longer taken for a revoked token, so it no longer raises the repair.
- **Fixed:** The IP Control answers and failures now show in the diagnostics contact log, so reports can say whether the TV answered.
- **Fixed:** The Wake-on-LAN target cannot be the TV's own address (a sleeping TV does not hear a packet sent there). Use the network's broadcast address (#12).
- **Fixed:** The TV app's **Play camera** button no longer resumes a stream that ended with its play. With no cameras set up, the home screen says how to add one.
- **Fixed:** A repeated `play_stream` of the camera already on screen now follows its `hud` and `live_badge` settings.
- **Fixed:** The TV app retries a failed connection twice before giving up (the `websocket error` some TVs showed right after an update). This could not be reproduced here, so it is a safety net.
- **Fixed:** The README says the app list refreshes every 30 minutes (it said 6 hours).
- **Not planned:** WebRTC camera streams (#26). A go2rtc or ring-mqtt RTSP stream works.

## 0.4.7b5 (2026-12-07, beta)

### 🔌 IP Control, and no more home screen flash

- **New:** Optional IP Control. Samstream already does almost everything without it, so we had not enabled this way before; some TVs need it, so from now on you can turn it on. It is offered when you add a TV and under **Configure**, and has its own **IP control** sensor. Turn on **IP Remote** on the TV, select **Allow** once, and Home Assistant switches inputs directly and shows the current one. It may help on TVs that do not list their inputs (#9), not yet tried on one. The TV's input switching was checked on a 2023 QN800C with a test script; pairing and switching from Home Assistant have not been tried on a TV yet. A 2024 Frame is reported not to switch inputs this way.
- **New:** With IP Control, the channel number is shown without local control.
- **New:** On a Frame with local control, a corner camera can stay over Art Mode: **Configure → Cameras → Corner camera over Art Mode**, or `corner_in_art_mode: true` in `play_stream` (#12). Not yet tried on a Frame.
- **Fixed:** A full screen camera or message no longer flashes the Samstream home screen first; the screen stays black until the picture arrives (#28). This is in the TV app (now 0.16.9), which updates by itself when the TV is on and Samstream is not on screen. Not yet tried on a TV, so please report how it looks. Thank you to [liltof](https://github.com/liltof) for the report and the photo.
- **Fixed:** Turn off on a Frame already in Art Mode no longer switches it back to TV, and turn off no longer wakes a TV already in standby. Not yet tried on a Frame.
- **Fixed:** An install refused with "Invalid format of certificate in signature" now says what to check: the TV's date, time and internet access (#20). Thank you to [bexem](https://github.com/bexem).

## 0.4.7b4 (2026-12-06, beta)

### 🧱 A fix for a camera grid that freezes after a few minutes

- **Fixed:** A `play_grid` picture could freeze after a few minutes, with `QuotaExceededError` from the TV in the debug log (#25). The TV app now drops video it has already played even while new data is waiting. If the TV's video buffer still fills up, it makes room and carries on. This is in the TV app (now 0.16.8), which updates by itself when the TV is on and Samstream is not on screen. The freeze did not happen on the test TV, so please report how it runs on yours. Thank you to [mbankovic](https://github.com/mbankovic) for the report and the log.
- **New:** With debug logging on, a long stream now reports to the log once a minute.

## 0.4.7b3 (2026-12-06, beta)

### 📺 Several cameras on the TV, and Art Mode comes back

- **Fixed:** On a Frame that was in Art Mode, `play_stream` with `return_to_previous` ended on the Smart Hub instead of Art Mode (#27). Samstream now remembers Art Mode and presses the power key to go back to it, also when the viewer leaves with Back.
- **New:** `samstream.play_grid` shows two to four cameras at once in one picture, full screen (#25). Home Assistant's ffmpeg tiles them, so the TV decodes a single video. Each camera can have its own `fit` (`contain`, `cover`, `fill`), `orientation: portrait` is for a TV mounted on its side, and `audio_camera` picks the one camera whose sound you hear (silent without it). A camera that does not open shows a "CAMERA ERROR" tile instead of stopping the grid. Picking a camera with the remote is not part of it yet.

## 0.4.7b2 (2026-12-05, beta)

### 🛠️ Works again on Home Assistant 2026.6 and newer

- **Fixed:** Samstream failed to set up on Home Assistant 2026.6 and newer, with `cannot import name 'MediaPlayerDeviceClass'` or `'NotifyEntityFeature'` in the log (#23). Home Assistant moved those two names, and Samstream now imports them from where they live. If you edited the files by hand as a workaround, this update replaces them. Thank you to [mbankovic](https://github.com/mbankovic) for the report and the exact fix, and to [Shiroe-95](https://github.com/Shiroe-95) for the pull request with a test (#24).

## 0.4.7b1 (2026-12-05, beta)

### 🔎 What Samstream does with a TV that stops waking up

- **New:** **Download diagnostics** has a `contact_log`: the last lines of what Samstream did with the TV, oldest first, with UTC times. It has the answers to the regular check ("on", "standby", or "no answer" with the kind of error and the slowest wait) and the power commands Samstream sent (turn on, turn off, the Art Mode key, Wake-on-LAN). The same line repeated is counted instead of listed again, so a night of checks is a few lines. It needs no debug logging. It is for a TV that sometimes does not wake after a long time off (#12): download the diagnostics after the TV is stuck, and the file shows the last thing Samstream did before.

## 0.4.6 (2026-12-05)

The stable release of everything tested in the 0.4.5 and 0.4.6 betas. Thank you to everyone who
tried a beta and sent logs.

**Check your network if the TV reaches Home Assistant through a proxy, NAT or a container
network.** The TV app's requests now get an answer only when they come straight from the TV (see
*Stricter checks on TV relay requests* below). On a typical home network with the TV and Home
Assistant on the same LAN, nothing changes.

### 🔒 Stricter checks on TV relay requests

Reported privately by [CCOSTAN](https://github.com/CCOSTAN); see the [security advisory](https://github.com/Mrslimon/samstream/security/advisories/GHSA-r7px-j7hw-gq89).

- **Changed:** the addresses the Samstream TV app uses (its settings, its commands, the
  full-screen camera stream and the corner camera picture) now answer only a connection that
  comes straight from the TV, from the address Samstream has for it. Forwarded headers from a
  proxy are not taken into account. A TV set up by name instead of IP address is looked up.
- **Changed:** the corner camera picture now has a one-off address that is valid only while its
  box is on the TV. It stops when the box's time is up, when `stop_stream` closes it, or when
  another camera or a full-screen camera replaces it. Home Assistant no longer saves a corner
  camera's stream address.
- **Who needs to change something:** the TV must reach Home Assistant directly, with its own IP
  address. If the TV gets to Home Assistant through a reverse proxy, NAT (a guest or NATed VLAN),
  or a container network that hides the source address (Docker Desktop on Windows or macOS,
  rootless Docker or Podman, for example), the camera no longer shows and the log says
  `Refused a request from the Samstream TV app of …`, with the address it came from. To fix it,
  set Home Assistant's **internal URL** (Settings > System > Network) to Home Assistant's own
  address and port, let the TV connect to it without NAT, and if Home Assistant runs in a
  container, give the container host networking. If the address in the log is an IPv6 address,
  set the internal URL to Home Assistant's IPv4 address.

### 📹 Cameras that show

- **Fixed:** `samstream.play_stream` showed a blank corner box for cameras whose stream is an
  HTTP or MPEG-TS address (Eufy, for example). ffmpeg was asked for RTSP over TCP on every source,
  and it refuses that option on anything but RTSP. It is now asked only for `rtsp://` and
  `rtsps://` sources. Thanks to RedFred69 for the report and the fix
  ([#13](https://github.com/Mrslimon/samstream/issues/13)).
- **Fixed:** cameras whose source is a raw H.264 stream (Eufy Mega Security gives `live.h264`)
  have no timestamps. Samstream now opens them with the camera's own stream options, as Home
  Assistant does (`use_wallclock_as_timestamps`), instead of letting ffmpeg guess the frame rate
  ([#13](https://github.com/Mrslimon/samstream/issues/13),
  [#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** some cameras (a Eufy gateway) hand out a short-lived signed stream address. The
  corner picture reconnects by itself, and it kept reopening the first, expired address. Each
  reconnect now asks the camera for a new one
  ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** a black picture from cameras larger than the TV's decoder takes. When Samstream has
  to re-encode, it now fits the picture inside 1920x1080 as ordinary 4:2:0 video (a 2K doorbell at
  2560x1920, for example). A copied picture taller than 2160 pixels or wider than 4096 (a portrait
  doorbell at 1600x2200) is re-encoded too
  ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** on some TVs (a 2019 Q80 for one) the corner camera showed its frame and caption but no
  picture. The TV app's data folder did not exist there, so no picture could be saved. The app now
  creates the folder, and falls back to the cache folder if it can't
  ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** a camera stream that stops by itself while it is on the TV (the camera or its source
  went away) now ends the camera properly. The TV app clears the picture first and tells Home
  Assistant, which returns the TV the same way as at the end of `duration`. Before, the picture
  froze, and the TV could show "Please turn off and on and then try again (10000)" and drop to
  Home ([#19](https://github.com/Mrslimon/samstream/issues/19), to be confirmed on a 2022 Frame).

### 🖥️ Full-screen camera: your choice of picture and controls

- **New:** `samstream.play_stream` takes `fit: contain | cover | fill` for the full-screen
  camera. It applies to that call only, so a square doorbell can fill the screen without changing
  how your other cameras look. Pressing Up on the remote still changes and saves the fit. A corner
  camera keeps using `corner_fit` ([#17](https://github.com/Mrslimon/samstream/issues/17)).
- **New:** `hud: false` shows only the picture, without the LIVE badge, clock or remote hints.
  Any key on the remote brings them back
  ([#18](https://github.com/Mrslimon/samstream/issues/18)).
- **Fixed:** pressing Play camera in the TV app did nothing when no camera was set up. It now says
  where to add one (Configure → Cameras).

### 🔎 Finding out why a camera stays blank

- **New:** `samstream.diagnose_camera` opens a camera the way Samstream does (corner picture, the
  same source again, full screen copied and re-encoded, a plain decode with and without the
  camera's own options) and returns what ffmpeg found in each. It needs no TV. Run it once and
  attach the log ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Fixed:** `samstream.diagnose_camera` failed with "not a valid option at 'entity_id'" when the Actions page sent an empty target. It now ignores those fields; a misspelt field is still refused ([#15](https://github.com/Mrslimon/samstream/issues/15)).
- **Changed:** the debug log now says what ffmpeg found in the camera stream and what is sent to
  the TV (codec, size, copied or re-encoded). It also says who ended a stream (the TV or ffmpeg),
  ffmpeg's exit code and last error lines, how much was sent, and how long the first picture
  took. A camera address with `access_token=` or `key=` in it is hidden in the log.
- **Changed:** the TV app reports what it saw to the log as `TV app:` lines (the picture size it
  decoded, frames shown). It also says why it dropped each corner picture connection, as
  `TV app corner picture, last connection`.

### 🔌 Inputs, scrolling and local control

- **New:** inputs are listed under the names the TV itself shows ("PC", "HDMI1", "TV"), read from
  the TV with no local control. Selecting one switches straight to it. If the TV does not answer,
  the old fixed list is used.
- **New:** the `pointer` action can scroll (`scroll` up or down, `scroll_steps`), like a mouse
  wheel.
- **New:** once local control connects, the TV shows a native Samsung notification ("Samstream is
  set up") when the notifier is installed. Otherwise it shows the on-screen message as before.
- **Changed:** "Set up local control" is on by default in setup.
- **Fixed:** local control on 2018 TVs that stop answering on port 5683. Samstream now also uses
  the port the TV answers a multicast search from, and it looks up the secure port and device ID
  again after you type the PIN. It no longer reports a release as done while the TV still has an
  owner ([#16](https://github.com/Mrslimon/samstream/issues/16)).
- **Changed:** some TVs send `connect` on the Quick Settings channel but never `ready` (a 2022
  Q70BA did). Samstream now asks for the input list anyway instead of giving up
  ([#9](https://github.com/Mrslimon/samstream/issues/9)).

### 🔑 Pairing and installs

- **Changed:** for each connection to the TV, the debug log says whether a saved pairing token was
  used and whether the TV handed out a new one. This helps to find out why some TVs ask for
  permission again ([#11](https://github.com/Mrslimon/samstream/issues/11)).
- **New:** when the TV refuses an install because of the certificate, the log says what the
  certificates look like (issuer, validity, key size, number of TVs, never the email or the TV
  IDs). **Download diagnostics** has the same summary under `signing`
  ([#20](https://github.com/Mrslimon/samstream/issues/20)).

### 🎨 Look

- **Changed:** the Samstream TV app is light blue instead of orange.

**After updating, restart Home Assistant.** The TV app is now 0.16.7. Open **Samstream** on the TV
once from Home Assistant, or press **Install Samstream app**, so the TV gets it (with *auto-update*
on it updates itself).

## 0.4.6b2 (2026-12-05, beta)

### 🔒 Stricter checks on TV relay requests

- **Changed:** the addresses the Samstream TV app uses (its settings, its commands, the full-screen camera stream and the corner camera picture) now answer only a connection that comes straight from the TV, from the address Samstream has for it. Forwarded headers from a proxy are not taken into account. A TV set up by name instead of IP address is looked up.
- **Changed:** the corner camera picture now has a one-off address that is valid only while its box is on the TV. It stops when the box's time is up, when `stop_stream` closes it, or when another camera or a full-screen camera replaces it. Home Assistant no longer saves a corner camera's stream address.
- **Who needs to change something:** the TV must reach Home Assistant directly, with its own IP address. If the TV gets to Home Assistant through a reverse proxy, NAT (a guest or NATed VLAN), or a container network that hides the source address (Docker Desktop on Windows or macOS, rootless Docker or Podman, for example), the camera no longer shows and the log says `Refused a request from the Samstream TV app of …`, with the address it came from. To fix it, set Home Assistant's **internal URL** (Settings > System > Network) to Home Assistant's own address and port, let the TV connect to it without NAT, and if Home Assistant runs in a container, give the container host networking. If the address in the log is an IPv6 address, set the internal URL to Home Assistant's IPv4 address.
- No TV app update is needed for this.

## 0.4.6b1 (2026-12-05, beta)

### 🖼️ A corner picture that stayed blank on some TVs

- **Fixed:** on some TVs (a 2019 Q80 for one) the corner camera showed its frame and caption but no picture. The TV app's data folder did not exist there, so no picture could be saved, and the app reconnected every second. The app now creates the folder, and falls back to the cache folder if it can't (TV app 0.16.7). Open **Samstream** on the TV once from Home Assistant, or press **Install Samstream app**, to update the TV (#15).

## 0.4.5b10 (2026-12-05, beta)

### 🔎 Why the corner picture stays blank on some TVs

- **New:** the TV app (0.16.6, and its native notifier) now tells Home Assistant why it dropped each corner picture connection. It adds a short note to its next request, and the log shows it as `TV app corner picture, last connection`. A TV that keeps closing the connection after one picture shows the reason there (#15).
- Open **Samstream** on the TV once from Home Assistant, or press **Install Samstream app**, so the TV gets the new app.

## 0.4.5b9 (2026-12-05, beta)

### 📷 Tall cameras, and a fix for `diagnose_camera`

- **Fixed:** a camera picture taller than 2160 pixels (a portrait doorbell at 1600x2200 is one) was passed to the TV at full size when its stream was labelled level 5.1, and the TV showed black. Anything bigger than 4096x2160 is now re-encoded to fit (#15).
- **Fixed:** `samstream.diagnose_camera` failed with "not a valid option at 'entity_id'" when the Actions page sent an empty target. It now ignores those fields; a misspelt field is still refused (#15).

### 🔑 Install failures: certificate details

- **New:** when the TV refuses an install because of the certificate, the log now says what the certificates look like (issuer, validity, key size, number of TVs, never the email or the TV IDs). **Download diagnostics** has the same summary under `signing` (#20).

## 0.4.5b8 (2026-12-05, beta)

### 🔎 A camera test that needs no TV, and a new source on every reconnect

- **New:** `samstream.diagnose_camera` opens a camera the way Samstream does (corner picture, the same source again, full screen copied and re-encoded, plain decode with and without the camera's own options) and returns what ffmpeg found in each. Run it once and attach the log (#15).
- **Fixed:** some cameras (Eufy gateway) hand out a short-lived signed stream address. Samstream kept the first one, so the corner picture, which reconnects by itself, reopened an expired address over and over. Each reconnect now asks the camera for a new one (#15).

## 0.4.5b7 (2026-12-05, beta)

### 🔎 Why the corner picture of a Eufy doorbell stays blank

- **Changed:** the debug log line for a corner (picture) stream now says who ended it (the TV or ffmpeg), ffmpeg's exit code, how many pictures and kilobytes were sent, and how long the first picture took. The full-screen line gets the same: fragments and kilobytes sent, and ffmpeg's exit code. In the last log the Eufy corner stream was opened again every second or so and the log could not say why.

## 0.4.5b6 (2026-12-05, beta)

### 🔎 Eufy doorbells: open the stream the way Home Assistant does, and say what the TV sees

- **Fixed:** cameras whose source is a raw H.264 stream (Eufy Mega Security gives `live.h264`) have no timestamps. Home Assistant opens them with `use_wallclock_as_timestamps`; Samstream did not, so ffmpeg guessed 25 frames a second. Samstream now reads the camera's own stream options and passes that one on (#13, #15).
- **Changed:** the debug log now describes what ffmpeg found in the camera stream (format, size, frame rate) and what is sent to the TV (codec, size, re-encoded or copied) in a `TV stream from ... opened` line.
- **Changed:** the TV app sends the TV's first stream reports to the log as `TV app:` lines: the picture size it decoded and how many frames it showed. A black screen with `frames 0` means the TV refuses the picture; frames above 0 point at the way it is drawn. The TV app is version 0.16.5, so open it once from Home Assistant to update it.

## 0.4.5b5 (2026-12-05, beta)

### 🖥️ Full-screen camera: your choice of picture and controls

- **New:** `samstream.play_stream` takes `fit: contain | cover | fill` for the full-screen camera. It applies to that call only, so a square doorbell can fill the screen without changing how your other cameras look. Pressing Up on the remote still changes and saves the fit as before. A corner camera keeps using `corner_fit` (#17).
- **New:** `samstream.play_stream` takes `hud: false` to show only the picture, without the LIVE badge, clock or remote hints. Any key on the remote brings them back (#18).
- **Fixed:** a camera stream that stops by itself while it is on the TV (the camera or its source went away) now ends the camera properly. The TV app clears the picture first and tells Home Assistant, which returns the TV the same way as at the end of `duration`. Before, the picture froze and the TV could show "Please turn off and on and then try again (10000)" and drop to Home (#19, to be confirmed on a 2022 Frame).
- **Changed:** the debug log now says whether the camera source or the TV ended a stream and after how many seconds, and records what the TV app saw (`TV app: ...`). The TV app is version 0.16.4, so open it once from Home Assistant to update it.

## 0.4.5b4 (2026-12-04, beta)

### 🖼️ Black picture from 2K cameras

- **Fixed:** a camera whose picture is larger than 1080p (a 2K doorbell at 2560x1920, for example) showed a black screen on some TVs even though Samstream reported a first frame. When Samstream has to re-encode the picture, it now fits it inside 1920x1080 as ordinary 4:2:0 video (#15).
- **Fixed:** opening the Samstream app on the TV and pressing Play camera did nothing when no camera was set up. It now says where to add one (Configure → Cameras). The TV app is version 0.16.3, so open it once from Home Assistant to update it.

## 0.4.5b3 (2026-12-04, beta)

### 🪵 Debug logs that say why

- **Fixed:** local control (OCF) on 2018 TVs that stop answering on port 5683. Samstream now also talks to the port the TV answers a multicast search from, looks up the secure port and device ID again after you type the PIN, and no longer reports a release as done while the TV still has an owner (#16).
- **Changed:** if the TV's Quick Settings channel sends `connect` but never `ready` (a 2022 Q70BA did), Samstream asks for the input list anyway instead of giving up. The debug log now names every event the TV sent (#9).
- **Changed:** the debug log now includes ffmpeg's last error lines when a camera picture or stream stops, with any token in the address hidden. A camera address with `access_token=` or `key=` is no longer written to the log (#15).
- **Changed:** the debug log says, for each connection to the TV, whether Samstream used a saved pairing token and whether the TV handed out a new one. It helps to find out why some TVs ask for permission again (#11).

## 0.4.5b2 (2026-12-04, beta)

### 🎥 Camera streams that are not RTSP

- **Fixed:** `samstream.play_stream` showed a blank corner box for cameras whose stream is an HTTP or MPEG-TS address (Eufy, for example). Samstream asked ffmpeg for RTSP over TCP on every source, and ffmpeg refuses that option on anything but RTSP. It is now only asked for `rtsp://` and `rtsps://` sources. Thanks to RedFred69 for the report and the fix (#13).

## 0.4.5b1 (2026-12-04, beta)

### 🔌 Input names and scrolling

- **New:** inputs are listed under the names the TV itself shows ("PC", "HDMI1", "TV"), read from the TV with no local control. Selecting one switches straight to it. If the TV does not answer, the old fixed list is used.
- **New:** the `pointer` action can scroll (`scroll` up or down, `scroll_steps`), like a mouse wheel.
- **New:** after local control connects, the TV shows a native Samsung notification ("Samstream is set up") when the notifier is installed, else the on-screen message as before.
- **Changed:** "Set up local control" is on by default in setup.
- **Changed:** the Samstream TV app (0.16.2) is light blue instead of orange.

## 0.4.4 (2026-12-03)

### ⚙️ TV settings on request

- **New:** a **Refresh TV settings** button (in the device's Diagnostic section, beside the settings sensors) and a `samstream.refresh_settings` action read the
  TV's Quick Settings once, over the same connection the SmartThings app uses, and return them.
  Nothing is polled.
- **New:** **Energy saving (TV menu)** shows the TV's *Energy Saving Solution* setting as of the
  last refresh, with a `last_refreshed` attribute. A diagnostic **TV settings** sensor holds
  the rest (sound mode, sound output, AI mode, game mode, sleep timer, subtitles, brightness,
  and picture mode when the TV sends it).
- **Changed:** the older energy-saving sensor is now named **Energy saving mode (SmartThings)**.
  It is a SmartThings field and does not follow the menu setting. While the TV is off it now
  shows what the TV last reported instead of going unavailable.
- **New:** every Quick Settings item now has its own diagnostic sensor (picture mode,
  brightness, sound mode, sound output, AI mode, game mode, subtitles, Auracast, sleep timer,
  audio language), enabled but hidden from default dashboards. Items the TV greys out are included, with `dimmed` and
  `placeholder` attributes: a placeholder is a single greyed-out option, which may be a
  stand-in rather than the real value. A stand-in never replaces a real value.
- **Changed:** **Remote battery** is disabled by default. The tested TVs list it but never
  answer it, even with the TV on.
- **Changed:** **Wi-Fi signal** and **Developer host** are enabled by default for new installs.

### 🔔 Pictures in notifications

- **New:** `samstream.show_notification` takes an optional `icon` and `image`
  ([#10](https://github.com/Mrslimon/samstream/issues/10)).
  - `icon` chooses a bundled picture: `samstream` (the default), `rocket`, `camera`, `leak`,
    `door`, `window`, `washer`, `doorbell`, `motion`, `smoke`, `fire`, `bell`, `warning`, `info`,
    `bulb`, `thermometer`, `package`, `kitchen` or `car`. Most are full colour.
  - `image` is an `http://` or `https://` address the TV downloads and shows instead, such as a
    camera snapshot. If the TV cannot fetch it, the icon is shown. Other kinds of address are
    refused.
- **New:** `image_size` (`thumbnail`, `small`, `medium` or `large`), `image_position` (the four
  corners or `center`), `image_fit` (`contain`, `cover` or `fill`), `chime` and `duration` show
  the picture big, in a card that looks like Samsung's own toast, instead of the notification's
  small thumbnail. The card plays the TV's own notification sound (`chime: false` turns it
  off). If the TV cannot fetch the picture, or its app is too old, you get the ordinary
  notification with the icon. Over the Home screen the card made a Frame leave Home for Live TV, so
  when the TV was on Home and left it for Samsung TV Plus or Live TV, Samstream presses Home
  again a few seconds after the card (never if the TV was elsewhere, went to an app or input, or
  you moved on yourself).
- **Changed:** the notifier on the TV stops a picture download after 8 MB or 8 seconds, no
  longer freezes the screen while it waits, gives every picture and icon file a new name, and
  cleans up after itself: its files in the TV's data folder are wiped at start and trimmed after
  every notification (at most 12 files, 32 MB, 5 minutes).
- The new pictures live in the notifier on the TV. After updating, press **Install Samstream
  app** once so the TV gets them; until then the icon names are accepted but show the logo.
- The pictures are from [Fluent UI Emoji](https://github.com/microsoft/fluentui-emoji) and
  [Tabler Icons](https://github.com/tabler/tabler-icons), both MIT. The old `info` picture was
  the Samstream logo and is now an information sign.

## 0.4.3 (2026-12-02)

0.4.0 to 0.4.3 all came out today, so this lists what changed since the 0.4.0 betas. If you
update from 0.4.0, 0.4.1 or 0.4.2, the first section is new to you.

### 🚀 Camera and messages open faster (new in 0.4.3)

- **Fixed:** on a TV with many apps, a camera or message sent from the Home screen could wait
  over a minute. Samstream was asking the TV about every installed app to learn which one was
  on screen, at the same time as its regular status check. It now waits at most 6 seconds and
  never starts a second full look while one is running
  ([#7](https://github.com/Mrslimon/samstream/issues/7)).
- The one thing it can miss: an app you opened in the last minute or two may not be noticed
  when a camera comes up on a slow TV.
- **Repeated "Allow?" popups on the TV** named `HomeAssistant` come from Home Assistant's
  built-in *Samsung Smart TV* integration, not Samstream. Samstream replaces it, so disable
  it. The README's installation and troubleshooting sections now say how.
- The README is shorter: a smaller comparison table and grouped installation, setup and
  troubleshooting steps.

### 🖼️ Corner camera fits the box (new in 0.4.3)

- **New:** *Corner camera picture* under Configure → Cameras, with the TV app's three modes: **Fit**
  (the whole picture, with bars if the shape differs, the default), **Fill (crop)** and
  **Stretch**. Before, a camera that was not 16:9 always had bars in the corner box. `play_stream`
  also takes `corner_fit` for one call.
- The corner follows this Home Assistant setting. The TV app's own Fit choice (changed with the
  remote) stays on the TV and is not read by Home Assistant.

### 📺 HDMI names (0.4.2)

- **New:** a setting for TVs whose inputs are called `HDMI1`, not `HDMI 1`. Turn on *HDMI inputs
  without a space* under Configure → Network, and the source list and the dashboard card show
  `HDMI1` to `HDMI4`. Either spelling still works when you choose a source
  ([#9](https://github.com/Mrslimon/samstream/issues/9)).
- With **local control** on, the TV reports the exact names of its inputs itself, and no setting
  is needed.

### 🔐 Security (0.4.1)

- **Sign in with Samsung:** the one-time code is now 16 characters instead of 8, and an address
  that guesses ten wrong codes in a minute is turned away for a while. The code was already
  short-lived and only works on your own network.

### 0.4.0 (earlier today)

Faster app detection on slow TVs, playing or paused read from the TV, and 2017 and 2018 TV
support. Read the 0.4.0 notes below first if you are coming from 0.3.1 or earlier: the media
player is now `playing` or `paused` instead of `on` where the TV can tell, which may change
your automations.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0.

## 0.4.2 (2026-12-02)

0.4.1 and 0.4.2 came out together, so this lists both. If you update straight from 0.4.0, you
get everything below.

### 🔐 Security (from 0.4.1)

- **Sign in with Samsung:** the one-time code is now 16 characters instead of 8, and an address
  that guesses ten wrong codes in a minute is turned away for a while. The code was already
  short-lived and only works on your own network.

### 📺 HDMI names (new in 0.4.2)

- **New:** a setting for TVs whose inputs are called `HDMI1`, not `HDMI 1`. Turn on *HDMI inputs
  without a space* under Configure → Network, and the source list and the dashboard card show
  `HDMI1` to `HDMI4`. Either spelling still works when you choose a source
  ([#9](https://github.com/Mrslimon/samstream/issues/9)).
- With **local control** on, the TV reports the exact names of its inputs itself, and no setting
  is needed. Without local control the TV does not tell Samstream what it calls them, which is
  why this is a setting.

**Coming from 0.3.1 or earlier?** Read the 0.4.0 notes first: the media player is now `playing`
or `paused` instead of `on` where the TV can tell, which may change your automations.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0.

## 0.4.1 (2026-12-02)

A small security release after a review of the integration. Nothing else changes.

- **Sign in with Samsung:** the one-time code is now 16 characters instead of 8, and an address
  that guesses ten wrong codes in a minute is turned away for a while. The code was already
  short-lived and only works on your own network.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0.

## 0.4.0 (2026-12-02)

The stable release of everything tested in the 0.4.0 betas, plus fixes from the reports on them.
Thank you to everyone who tried a beta and sent logs.

**Check your automations:** where the TV can tell, the media player is now `playing` or `paused`
instead of `on`. A condition such as `state: "on"` should become "not `off`". A trigger
`to: "on"`, or the *turned on* device trigger, will not fire when the TV wakes straight into
playback: trigger on `from: "off"` instead.

### ⏯️ Playing or paused

- The media player shows `playing` or `paused`, read from the TV's video decoder, including a
  pause made with the TV's own remote. It follows the TV about a second or two after the picture
  changes. In testing, that short delay was a help: a light that follows `playing` and `paused`
  did not flicker with every press of the remote.
- A video preview on a thumbnail (YouTube, for example) counts as `playing`, because the TV is
  playing it. The Home screen reads `on`.
- Known on a QE55Q64D and a QN800C; other TVs behave as before. Idea and first probe by
  [@Blacksuite](https://github.com/Blacksuite) ([#3](https://github.com/Mrslimon/samstream/pull/3)).

### 📹 Cameras

- A camera opened full screen plays its sound, where the camera has any (a corner camera stays
  silent). Switch it off under Configure → Cameras → Camera sound. Confirmed on a real TV by a
  reporter ([#7](https://github.com/Mrslimon/samstream/issues/7)).
- The first picture arrives sooner, and opening a camera asks the TV what is on screen once.
- **Fixed:** on a TV with many apps that answers slowly, opening a camera or reading the current
  app could take ten seconds or more, because Home Assistant asked about every installed app one
  after another (a minute and a half in one log) and the launch waited in the same queue. It now
  asks about Samstream's own app first, stops at the first app on screen, and on a slow TV checks
  only the apps that were running last time, with a full look every 30 seconds.
- **Fixed:** some 2021 TVs started the app but the action failed, because the TV's reply could
  not be read. Thanks [@Apertur3](https://github.com/Apertur3) for the fix
  ([#8](https://github.com/Mrslimon/samstream/pull/8)).

### 📺 Inputs and older TVs

- **Fixed:** choosing a source now accepts "HDMI1", "hdmi 1" and "HDMI 1" alike, so a TV that
  names its inputs without a space works ([#9](https://github.com/Mrslimon/samstream/issues/9)).
- **2017 and 2018 TVs (beta):** the certificate's device profile is installed before the app,
  which TVs on Tizen 4.0 and older need (the likely cause of `install failed: 118`), and 2017 TVs
  get their theme colors. Not yet confirmed on a real 2017 or 2018 TV; please report what you see
  in [#6](https://github.com/Mrslimon/samstream/issues/6). These TVs have no .NET apps, so native
  notifications and the corner camera are not available there.
- A refused install writes the TV's own install log to the Home Assistant log.

### 🔑 Pairing token

- A new token from the TV is now saved. This may stop the TV asking for permission again after a
  Home Assistant restart.
- The token is hidden in the log. Earlier versions wrote it there with debug logging on, so
  remove it from any older log before sharing it.
- With debug logging on, the log shows how long each step of opening a camera takes.

**Signed in with Samsung before 0.4.0 on a TV from 2018 or earlier?** Open Samstream → Configure →
App signing, sign in again, then press **Install Samstream app**.

**After updating, restart Home Assistant.** The TV app stays at 0.16.0; with *auto-update* on it
updates itself, otherwise accept the *Samstream TV app* update.

## 0.4.0b3 (2026-11-29)

A third beta: camera sound and a faster start. Coming from 0.3.1, read the automation note under
0.4.0b2 first.

- **New:** a camera opened full screen plays its sound, where the camera has any. Switch it off
  under Configure → Cameras → Camera sound. A corner camera stays silent. If a TV or camera
  cannot play the sound, the picture opens without it. Not yet heard on a real TV.
- **Faster picture:** on two test cameras Home Assistant now has the first frame in about 1.3
  seconds with sound (about 2.7 on the first opening after a restart if the video must be
  converted), where it took up to 6. The corner camera starts sooner too.
- **Faster:** opening a camera asks the TV what is on screen once instead of twice, no longer
  waits for a status refresh after waking the TV, and goes full screen after at most 6 seconds
  of waiting for a corner-camera helper that does not start.
- **Fixed:** some 2021 TVs started the app but the action failed, because the TV's reply could
  not be read. Thanks [@Apertur3](https://github.com/Apertur3) for the fix
  ([#8](https://github.com/Mrslimon/samstream/pull/8)).

**After updating, restart Home Assistant.** The TV app must update too (0.16.0).

## 0.4.0b2 (2026-11-29)

A second beta, fixing what testing 0.4.0b1 on a QN800C showed.

**Check your automations:** where the TV can tell, the media player is now `playing` or `paused`
instead of `on`. A condition such as `state: "on"` should become "not `off`". A trigger
`to: "on"`, or the *turned on* device trigger, will not fire when the TV wakes straight into
playback: trigger on `from: "off"` instead. Everything else new since 0.3.1 is under 0.4.0b1.

### ⏯️ Playing or paused

- **Fixed:** Samsung TV Plus read as `paused` while it was playing. It runs on a second video
  decoder, which is now counted too.
- **Fixed:** the state stayed unknown after the TV had been in standby or the TV app had updated,
  until Samstream was opened on the TV. Home Assistant now starts the notifier itself.
- **Faster:** while an app or input is in front, playing or paused is asked every second, so a
  pause shows within a few seconds. This is one small request to the TV; it stops on the Home
  screen, in Samstream and while the TV is off.
- The Home screen reads `on`, also while a preview plays behind it.
- A paused video no longer drops back to `on` now and then (seen with 25 fps video).

**After updating, restart Home Assistant.** The TV app must update too (0.15.1).

## 0.4.0b1 (2026-11-28)

A beta, for testing before 0.4.0.

**Check your automations:** where the TV can tell, the media player is now `playing` or `paused`
instead of `on`. A condition such as `state: "on"` should become "not `off`". A trigger
`to: "on"`, or the *turned on* device trigger, will not fire when the TV wakes straight into
playback: trigger on `from: "off"` instead.

### ⏯️ Playing or paused, read from the TV

- The media player now shows `playing` or `paused`, read from the TV's video decoder, so it needs
  no help from the app. The TV marks which reading it has (`playback_line` attribute) when the
  notifier starts.
- Play/pause and camera takeovers follow what the TV is really doing, including a pause made with
  the TV's own remote.
- Known readings: `sdp_dv` (QE55Q64D) and `sdp_ovde` (QN800C, YouTube). Other TVs behave as before.

Idea, measurements and first probe by [@Blacksuite](https://github.com/Blacksuite)
([#3](https://github.com/Mrslimon/samstream/pull/3)). Thank you!

### 📺 Older TVs: 2017 and 2018 (beta)

Not yet confirmed on a real 2017 or 2018 TV. Please report what you see in
[#6](https://github.com/Mrslimon/samstream/issues/6).

- **Install:** TVs on Tizen 4.0 and older now get the certificate's device profile before the app,
  which they need to accept it. This is the likely cause of `install failed: 118`.
- **Colors:** on 2017 TVs (Tizen 3.0), whose browser is too old for CSS variables, the app now
  gets its theme colors. Some spacing may still look off.
- **No notifier on Tizen 3.0:** these TVs have no .NET apps, so native notifications and the
  corner camera are not available. Messages show full screen in the Samstream app.
- A refused install now writes the TV's own install log to the Home Assistant log.

**Signed in with Samsung before this version?** On a TV from 2018 or earlier, open
Samstream → Configure → App signing and sign in again, then press **Install Samstream app**.
Imported certificates need `device-profile.xml` in the same folder.

**After updating, restart Home Assistant.** The TV app must update too (0.15.0).

## 0.3.1 (2026-11-28)

### 🏠 Back to what you were watching, not Home

- **Fixed:** after a camera had been shown in a corner, a later full-screen camera ended on the
  Home screen instead of returning to the app you were watching. Messages and videos return the
  same way, so they were most likely affected too. The corner box now gets a window of its own,
  which is removed with the box.

Reproduced and checked on a QN800C (Tizen 9). TVs that cannot open a second window draw the box as
in 0.3.0, so on those the fix may not apply.

### 📺 Corner or full screen

- With local control on, an app the TV names in front now counts as something playing, and a second
  camera sent while the box is still up stays in the corner. This is aimed at a report from an S90H
  ([issue #4](https://github.com/Mrslimon/samstream/issues/4)) that is **not yet confirmed fixed**.

**After updating, restart Home Assistant.** The TV app must update too (0.14.1): with *auto-update*
on it installs by itself, otherwise accept the *Samstream TV app* update.

## 0.3.0 (2026-11-28)

### 🪟 The camera in a corner, over what you are watching

**This changes what `play_stream` does by default.** When something is already playing, the camera
now appears in a bordered box in a corner. Nothing pauses or closes, the remote keeps working, and
the box goes away after `duration`, or after 30 seconds.

- **To keep the full-screen camera:** turn off *Show cameras in a corner* under
  **Configure → Cameras**, or add `corner: false` to the action. The dashboard card has a
  *Full screen* tick box.
- **Settings** (Configure → Cameras): corner, box size, time on screen, text position and text
  size. The defaults are top right, a large box and large text. An action can set `corner`,
  `corner_position` and `corner_size`.
- **The TV app must update too** (0.14.0). With *auto-update* on it installs by itself; otherwise
  accept the *Samstream TV app* update, or press **Install Samstream app**. Until then the camera
  opens full screen.
- The old *TV picture in a corner* mode (Live TV and HDMI only) is replaced. Automations that
  still send `tv_corner` keep working: `off` means full screen, a corner name picks the corner.
- With the TV off the camera opens full screen, and so does the Home screen when local control
  can tell it apart.

The box shows about 8 pictures a second without sound, and the TV remote cannot close it. Tried on
a QN800C over YouTube, Live TV and HDMI; **Netflix, The Frame and other models are untried**. If
nothing appears on your TV, use `corner: false` and please open an issue.

### 💬 Text over cameras

- Messages over a camera now sit at the **bottom** of the screen instead of the middle. Position
  (bottom, middle, top) and size (normal, large, extra large) are settings. In the corner box the
  text is at the top or the bottom.

### 🔊 Optical soundbars (a test for issue #5)

With local control on and the sound going to the **optical** output, the volume slider is now hidden
and only volume up and down are offered, because the TV reports volume 0 there. The media player
also has `sound_output` and `sound_output_type` attributes. **Not yet confirmed on a real optical
soundbar.**

## 0.2.8 (2026-11-26)

### 🔢 Local control accepts shorter TV PINs

- **Fixed:** local control setup rejected any PIN that was not 8 digits. A 2026 S90H shows
  **4 digits**, and setup now accepts 4 to 8.

Confirmed by a user: local control sets up on that S90H. TVs with an 8-digit PIN work as before.

Also: the README now shows how to [play a camera only when the TV is already
on](https://github.com/Mrslimon/samstream#-any-home-assistant-camera-on-your-tv).

## 0.2.7 (2026-11-26)

### ↩️ Back to your HDMI input after the camera

For TVs with local control on (the *Local control connected* sensor is on):

- **Fixed:** after a camera, message or video over **HDMI or Live TV**, the TV now switches back
  to that input, both when Home Assistant ends it and when you press Back. Before, it could
  reopen the last app or stay on an empty screen.
- **Fixed:** *TV picture in a corner* is no longer turned off because the TV still listed the
  last app as visible while an input was on screen.

Confirmed by a user on an S90H: returning to the previous screen works as expected.

Without local control nothing changes: Samsung does not tell Home Assistant which input is on.

Also: the `npx samstream-signin` sign-in helper is now on npm (the command used to fail with
a 404).

## 0.2.6 (2026-11-26)

### ⚡ Local control is instant now, even after the TV sits quiet

If your app sensor only moved at every check interval with local control on, this fixes it.

- **Fixed:** a connected TV with nothing new to report was treated as disconnected after a
  minute. The local-control sensor turned off, its entities became unavailable and everything
  fell back to polling.
- **Fixed:** a TV that signed in again within a few seconds could get a connection that never
  subscribed to changes.
- **Better:** channel and picture and sound mode, which the TV does not push, are re-read
  over local control every 20 seconds instead of only when it connects.
- **Fixed:** `app_id` now stays the same ID that `samstream.launch_app` uses (for YouTube,
  `111299001912`) whether it comes from polling or local control. If an automation matched the
  Tizen package ID (like `9Ur5IzDKqV.TizenYouTube`), change it to the number.

Volume and mute on the media player still follow the check interval.

## 0.2.5 (2026-11-25)

### 🔔 Native TV notifications as their own action

- **New:** `samstream.show_notification` shows Samsung's corner notification, with its chime,
  over whatever is playing. Nothing pauses or closes.
- A new README with demo clips of every feature.

## 0.2.4 (2026-11-19)

- **New:** choose how often Home Assistant checks the TV (3 to 300 seconds).
- **Better:** with local control, on and off are picked up right away.
- **Better:** door cameras start faster.
- 🎨 New icon and logo.

## 0.2.3 (2026-11-10)

- 🔒 Security hardening: tighter checks on file paths and `play_stream`, no more reaching into
  go2rtc, and more secrets removed from diagnostics.

## 0.2.2 (2026-11-04)

- **Fixed:** local-control pairing finds the TV again when a retry is needed.

## 0.2.1 (2026-11-04)

- **Fixed:** camera video whose H.264 level the TV cannot play is converted automatically.
- **Better:** Left and Right in camera setup step through a fixed, ordered list from the start.
- New icon, and the license is now Apache-2.0.

## 0.1.0 (2026-11-04)

- 🎉 First public release.
