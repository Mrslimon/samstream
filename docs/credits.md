# Credits, contributors and closed issues

## Credits

Built with help of [Claude](https://claude.ai).

It builds on the work of others:

- [Tizen Notifier](https://github.com/busycursor/tizen-notifier) by busycursor (MIT), which
  inspired the corner camera. Samstream's overlay window follows its approach
  ([license notice](../custom_components/samstream/bundled/THIRD-PARTY-NOTICES.md)).
- [Fluent UI Emoji](https://github.com/microsoft/fluentui-emoji) by Microsoft and
  [Tabler Icons](https://github.com/tabler/tabler-icons) by Paweł Kuna (both MIT), the pictures
  you can choose for a notification
  ([license notice](../tv-app/notifier-dotnet/res/icons/THIRD-PARTY.md)).
- [samsungtvws](https://github.com/xchwarze/samsung-tv-ws-api) for the TV's WebSocket and REST APIs.
- [Apps2Samsung](https://github.com/Apps2Samsung/Apps2Samsung) and
  [Jellyfin2Samsung](https://github.com/Jellyfin2Samsung/Samsung-Jellyfin-Installer), whose
  per-user Samsung certificate technique Samstream follows.
- [Readex Pro](https://fonts.google.com/specimen/Readex+Pro) (SIL Open Font License) for Arabic
  and Latin text on the TV.

### Contributors

These people sent code, documentation or a discovery that is now part of Samstream.

- [Blacksuite](https://github.com/Blacksuite) discovered that the video decoder's interrupt rate
  shows playing or paused, measured it, and contributed the probe
  ([#3](https://github.com/Mrslimon/samstream/pull/3)) that playback state is built on.
- [Apertur3](https://github.com/Apertur3) fixed app launches on TVs whose reply could not be
  read ([#8](https://github.com/Mrslimon/samstream/pull/8)).
- [Shiroe-95](https://github.com/Shiroe-95) fixed the imports that broke Samstream on older Home
  Assistant versions ([#24](https://github.com/Mrslimon/samstream/pull/24)).
- [CCOSTAN](https://github.com/CCOSTAN) reported, privately and with a proposed fix, that the TV
  relay addresses did not check who was asking and that corner picture addresses stayed valid too
  long ([security advisory](https://github.com/Mrslimon/samstream/security/advisories/GHSA-r7px-j7hw-gq89)).
  Fixed in 0.4.6. Also documented the corner camera on a 2020 Q70T
  ([#22](https://github.com/Mrslimon/samstream/pull/22)).
- [rouxton](https://github.com/rouxton) found why "Fully off" did nothing on recent Frame firmware and
  fixed it by repeating the Power press the way Home Assistant's own Samsung TV integration does
  ([#35](https://github.com/Mrslimon/samstream/issues/35), [#36](https://github.com/Mrslimon/samstream/pull/36)).
- [wbaeck](https://github.com/wbaeck) made the camera play on 2017 TVs (Tizen 3.0), tested on a
  2017 Frame ([#39](https://github.com/Mrslimon/samstream/issues/39), [#40](https://github.com/Mrslimon/samstream/pull/40)).
- [fadizg](https://github.com/fadizg) measured and added playing or paused on the AU7100 series
  ([#42](https://github.com/Mrslimon/samstream/pull/42)).
- [PierfrancescoArdino](https://github.com/PierfrancescoArdino) reported the Q60T's missing MAC
  address ([#50](https://github.com/Mrslimon/samstream/issues/50)) and added playing or paused on it
  ([#46](https://github.com/Mrslimon/samstream/pull/46)).
  They also made a waking TV show as on without the wait
  ([#59](https://github.com/Mrslimon/samstream/pull/59)).
- [jaydeep-pipaliya](https://github.com/jaydeep-pipaliya) fixed the failing updates on a TV that
  reports its MAC address as `none` ([#51](https://github.com/Mrslimon/samstream/pull/51)).

### Thanks

These people shaped Samstream with ideas, careful reports and tests on their own TVs.

- [ssander96](https://github.com/ssander96) asked for the corner camera
  ([#4](https://github.com/Mrslimon/samstream/issues/4)) and pointed to Tizen Notifier.
- [mbankovic](https://github.com/mbankovic) reported the compatibility break
  ([#23](https://github.com/Mrslimon/samstream/issues/23)) and asked for several cameras on one
  screen ([#25](https://github.com/Mrslimon/samstream/issues/25)), which became `play_grid`.
- [liltof](https://github.com/liltof) tested IP Control and the black start screen on a 2021
  QN95A, and caught the TV app updating itself while Netflix played
  ([#28](https://github.com/Mrslimon/samstream/issues/28)).
- [wsonnenws-afk](https://github.com/wsonnenws-afk) measured where the 10 seconds before a camera
  picture go ([#30](https://github.com/Mrslimon/samstream/issues/30)), which led to the timing line
  in the debug log and the go2rtc tip.
- [ericrall](https://github.com/ericrall) asked for the per-call `fit` and `hud` options
  ([#17](https://github.com/Mrslimon/samstream/issues/17),
  [#18](https://github.com/Mrslimon/samstream/issues/18)).
- [RoninByte](https://github.com/RoninByte) tested the corner camera with a Eufy doorbell
  ([#15](https://github.com/Mrslimon/samstream/issues/15)) and asked for the tall corner box
  ([#31](https://github.com/Mrslimon/samstream/issues/31)).
- [TechnoFan1](https://github.com/TechnoFan1) traced why a 2025 Frame ended on the Smart Hub after a
  stream, described the Power key workaround, and confirmed the fix
  ([#27](https://github.com/Mrslimon/samstream/issues/27)).
- [sschlinke](https://github.com/sschlinke) reported the repeated authorization pop-ups with a clear
  guess at the cause, and tested the fix ([#33](https://github.com/Mrslimon/samstream/issues/33)).
- [reitermarkus](https://github.com/reitermarkus) reported the volume slider problems with
  soundbars and suggested stepping with the volume keys
  ([#5](https://github.com/Mrslimon/samstream/issues/5), [#52](https://github.com/Mrslimon/samstream/issues/52)).

## Issues closed

Thank you to everyone who reported something. These issues are closed, with what came of each one.

- [#1](https://github.com/Mrslimon/samstream/issues/1) by [ToddAlvord](https://github.com/ToddAlvord): A 2026 S90H shows a 4-digit PIN and setup wanted 8. Setup now takes 4 to 8 digits (0.2.8).
- [#2](https://github.com/Mrslimon/samstream/issues/2) by [ToddAlvord](https://github.com/ToddAlvord): Only show a stream when the TV is already on. Samstream turns the TV on on purpose, so it is answered with a condition in your automation rather than a change.
- [#4](https://github.com/Mrslimon/samstream/issues/4) by [ssander96](https://github.com/ssander96): A live doorbell camera in a small pop-up. This became the corner camera.
- [#5](https://github.com/Mrslimon/samstream/issues/5) by [reitermarkus](https://github.com/reitermarkus): No volume control with a soundbar on the optical output. The TV cannot read that volume, so the slider is hidden there and volume up and down are used (0.3.0).
- [#6](https://github.com/Mrslimon/samstream/issues/6) by [homegeekcoder](https://github.com/homegeekcoder): Installing on a 2017 QE65Q7FAM (Tizen 3.0) failed with error 118. Closed without a reply after newer versions were offered, so it is not confirmed fixed. Reopen it if it still happens.
- [#7](https://github.com/Mrslimon/samstream/issues/7) by [andkaran](https://github.com/andkaran): Camera streams without audio, and the TV app taking 5 to 10 seconds to start. The slow launch is fixed (0.4.3).
- [#9](https://github.com/Mrslimon/samstream/issues/9) by [Nick493756](https://github.com/Nick493756): "HDMI1" instead of "HDMI 1". The TV's own input names are used, and IP Control can switch inputs (0.4.7b5).
- [#10](https://github.com/Mrslimon/samstream/issues/10) by [mattbratt](https://github.com/mattbratt): An image and an icon for `samstream.show_notification` (0.4.4).
- [#13](https://github.com/Mrslimon/samstream/issues/13) by [RedFred69](https://github.com/RedFred69): `play_stream` failed for cameras with an HTTP stream, because an RTSP-only option was added to every source (0.4.5b2).
- [#14](https://github.com/Mrslimon/samstream/issues/14) by [JaronStrypsteen](https://github.com/JaronStrypsteen): adding Samstream to Apps2Samsung. Closed as not planned: the Developer Mode host field holds one address, so installing the TV app still needs it pointed at Home Assistant.
- [#15](https://github.com/Mrslimon/samstream/issues/15) by [RoninByte](https://github.com/RoninByte): a Eufy doorbell showed a blank corner picture and a black full screen. Full screen works, and the corner works once the TV app can save its pictures (0.4.6b1, TV app 0.16.7).
- [#17](https://github.com/Mrslimon/samstream/issues/17) by [ericrall](https://github.com/ericrall): A per-call `fit` (contain, cover or fill) for square cameras on `play_stream` (0.4.5b5).
- [#18](https://github.com/Mrslimon/samstream/issues/18) by [ericrall](https://github.com/ericrall): A `hud: false` option to show only the camera picture (0.4.5b5).
- [#19](https://github.com/Mrslimon/samstream/issues/19) by [ericrall](https://github.com/ericrall): A 2022 Frame showed error 10000 when a camera ended. Changes went into 0.4.5b5, but they were not confirmed on that TV.
- [#20](https://github.com/Mrslimon/samstream/issues/20) by [MBj1703](https://github.com/MBj1703): An install refused with "Invalid format of certificate" on a 2023 QN95C. It was the TV's date and time; the error now says what to check (0.4.7b5).
- [#23](https://github.com/Mrslimon/samstream/issues/23) by [mbankovic](https://github.com/mbankovic): Wrong imports on Home Assistant 2026.6.4, fixed by [#24](https://github.com/Mrslimon/samstream/pull/24).
- [#25](https://github.com/Mrslimon/samstream/issues/25) by [mbankovic](https://github.com/mbankovic): Several cameras at once on the TV. This became `play_grid` (0.4.7b3), with a per-camera fit, a sound camera and a smaller video buffer.
- [#26](https://github.com/Mrslimon/samstream/issues/26) by [bpizzato-eng](https://github.com/bpizzato-eng): A Ring doorbell camera. Closed as not planned: WebRTC streams are not supported. A go2rtc or ring-mqtt RTSP stream works.
- [#27](https://github.com/Mrslimon/samstream/issues/27) by [TechnoFan1](https://github.com/TechnoFan1): A 2025 Frame did not go back to Art Mode after a stream and ended on the Smart Hub. Samstream now remembers Art Mode and returns to it (0.5.0).
- [#28](https://github.com/Mrslimon/samstream/issues/28) by [liltof](https://github.com/liltof): The TV app's home screen flashed before a full screen camera. The screen now stays black until the picture arrives (0.4.7b5).
- [#29](https://github.com/Mrslimon/samstream/issues/29) by [liltof](https://github.com/liltof): `return_to_previous` went to Samsung TV Plus instead of the HDMI input. With IP Control it now goes back to the input, confirmed on a 2021 QN95A (0.5.0).
- [#30](https://github.com/Mrslimon/samstream/issues/30) by [wsonnenws-afk](https://github.com/wsonnenws-afk): About 10 seconds of black box before the picture. It was the wait for the camera's first full frame; the go2rtc preload tip is now in the README.
- [#31](https://github.com/Mrslimon/samstream/issues/31) by [RoninByte](https://github.com/RoninByte): A tall corner box for doorbells (0.5.1b1) and a fix for the blank picture from a 1600x2200 camera (0.5.1b5).
- [#33](https://github.com/Mrslimon/samstream/issues/33) by [sschlinke](https://github.com/sschlinke): Repeated authorization pop-ups on the TV. Samstream now stops asking for the input names after 3 failures in a row (0.5.0).
- [#34](https://github.com/Mrslimon/samstream/issues/34) by [C4-Dimitri](https://github.com/C4-Dimitri): Local control never connected on a 2019 RU7100. That TV does not accept Samstream's certificate, so local control does not work on it; the docs now say so (0.5.1b16).
- [#35](https://github.com/Mrslimon/samstream/issues/35) by [rouxton](https://github.com/rouxton): "Fully off" did not switch off recent Frames. Fixed by [#36](https://github.com/Mrslimon/samstream/pull/36) (0.5.1b3).
- [#38](https://github.com/Mrslimon/samstream/issues/38) by [tacognito](https://github.com/tacognito): Art actions were blocked on an S99H, which does not report itself as a Frame. They work now, confirmed by the reporter (0.5.1b8).
- [#39](https://github.com/Mrslimon/samstream/issues/39) by [wbaeck](https://github.com/wbaeck): A 2017 Frame showed one camera picture and then a decode error. Fixed by [#40](https://github.com/Mrslimon/samstream/pull/40) (0.5.1b8).
- [#41](https://github.com/Mrslimon/samstream/issues/41) by [l3enjamin](https://github.com/l3enjamin): Local control setup failed when the TV was added by host name. The name is now resolved first (0.5.1b9).
- [#44](https://github.com/Mrslimon/samstream/issues/44) by [PottiMc](https://github.com/PottiMc): The volume slider did nothing with an eARC receiver. It is hidden there now, and volume up, down and mute work (0.5.1b12).
- [#50](https://github.com/Mrslimon/samstream/issues/50) by [PierfrancescoArdino](https://github.com/PierfrancescoArdino): A 2020 Q60T reports its MAC address as `none`, which made every update fail. Fixed by [#51](https://github.com/Mrslimon/samstream/pull/51) (0.5.1b17).
