# EZVIZ camera in the face/body pipeline: preparation plan

Status: PLAN ONLY (2026-11-19). Nothing below is switched on yet.

## What already exists (do not rebuild)
- `faceid` container (ha-server :8099): YuNet face detector, SFace recognizer, YOLOX person detector, Youtu ReID body model;
  sightings, named people, undo/ignore/rename, stats, face learning from named sightings, Faces dashboard.
- `ezviz-bridge` container (ha-server, `/srv/hamain/ezviz-bridge`): Hikvision **Linux HCNetSDK** (`sdk/libhcnetsdk.so`) logs in to
  the camera on :8000, publishes PTZ + SD-card sensors over MQTT and mirrors each new SD clip to
  `/srv/hamain/Home/config/ezviz-rec/YYYY-MM-DD/HHMMSS.mp4`.
  Limits found: it only lists **today and yesterday**, and deletes day folders older than `RETENTION_DAYS=14`.
- Live RTSP works (`/Streaming/Channels/101` 1080p, `/102` sub stream); the HA entity is `camera.192_168_1_27`.
- Clips are ~3.5 MB each (45 s). Server has ~248 GB free, 12 cores, ~14 GB RAM (faceid ~1 GB, ollama up to 6 GB).

## Design decisions
1. **One people database, two cameras.** Face embeddings are camera-independent, so `people` (SFace) is shared: a person named from the
   doorbell/DVR is recognised by the EZVIZ and the other way round. A sighting gets a `cam` field (`ch1` = Hikvision DVR stairs,
   `ezviz` = behind the door); the Faces page shows it and the stats split by camera.
   **Same person, separate training per camera.** Each stored face sample is tagged with the camera it came from. When a camera
   recognises someone it first compares with its own samples (same lighting, angle, resolution) and then with the other camera's, with
   a slightly stricter bar for cross-camera matches until that camera has its own samples. Stats show samples per person per camera.
2. **Body models are per camera.** Body re-identification does not transfer between viewpoints (measured: stairs overhead vs doorbell
   close-up). Body galleries are keyed `<cam>:<name>`; the EZVIZ is **face-first** (it films people from the front, behind the door).
3. **A separate "profile" for EZVIZ, same code.** Per-camera settings instead of a forked model: source (RTSP url / clip dir), motion
   trigger, geometry (strict frontal faces, no relaxed side-face rule needed), min face size, whether to run body, thresholds.
4. **No human classification from this camera.** Motion starts the run; faceid itself decides "person present" with the person/face
   detector on the main stream (same incremental 5 s chunks, stops early when sure). Trigger source: EZVIZ motion entity if the HA
   `ezviz` integration exposes one, otherwise a frame-difference check on the sub stream (cheap, 512x288).
5. **Training data = last 2 months only**, from the SD card via the Linux SDK, stored in a separate archive that is never pruned
   by the 14-day rule (`/srv/hamain/ezviz-archive`, own prune at ~62 days).

## Preparation steps (in order)
1. **Backfill downloader** (extend `bridge.py` or a one-off script using the same ctypes calls): list the SD card day by day for the
   last ~62 days, download missing clips to `/srv/hamain/ezviz-archive/YYYY-MM-DD/HHMMSS.mp4`, resumable, rate limited so the
   camera stays responsive. First report: clips per day and total size before downloading everything.
2. **Raise the bridge retention / split storage** so live mirroring and the training archive do not fight (14 days stays for HA
   playback; the archive keeps 62).
3. **faceid multi-camera scaffold:** `cam` on sightings; camera profile table; per-camera body gallery key; `/video` and `/event`
   take `cam`; Faces page gets a camera filter. Existing data migrates as `cam=ch1`.
4. **Replay on the archive** with the EZVIZ profile (same resumable `analyse_many`), results land in the waiting list for you to name;
   named faces are shared with the DVR automatically.
5. **Live trigger + TV/phone messages** for the EZVIZ (same Processing / name / Unknown flow).
6. **Measure before trusting:** per-person confidence on EZVIZ frames, false accept rate on people you marked "not someone I know".

## Automation interface (what HA sees)
- `sensor.door_person` / the verdict webhook gain `cam` (`ch1` or `ezviz`); the logbook line names the camera.
- One HA event per verdict: `faceid_person_seen` with `name`, `cam`, `conf`, `source` (face/body), `frames`, so a trigger can be
  "Islam seen by ezviz" or "anyone known seen by any camera". Per-person helper sensors (`last seen`, `where`) for dashboards.
- Automations stay in HA packages, not in faceid, so you can write "if Islam is recognised by the EZVIZ then X" without touching the model.

## Automations the shared identities enable
- "Welcome home": recognised family member at the door camera -> lights / greeting, no phone buzz.
- Different message per person; "unknown at the door while armed" -> alert with the cropped face.
- Visitor log per person (who, when, which camera) from the sightings.

## Auto-disarm (security-sensitive, off by default)
Face recognition can be fooled by a photo or a phone screen, and it makes a mistake sometimes, so disarming must never rely on
recognition alone. Proposed minimum before it is allowed to disarm Alarmo:
- face match only (never body), >= 95% confidence, **in at least 2 different frames** at least 2 s apart, same person both times;
- the person is on an explicit allow-list (`can_disarm`), you choose who;
- only the EZVIZ behind the door (front faces), only while armed in a "away/night" mode with an entry delay running;
- a second signal agrees: the door contact opened, or that person's phone is home (geofence), or the TV/phone asks "disarm?" with
  one tap;
- every disarm is logged with the frames and sent to your phone; a wrong-person report (Undo) disables auto-disarm until you re-enable it.
Start with "recognised -> notify + offer a one-tap disarm button", and only later automatic.

## Questions for you (answers change the design)
1. Where is the camera mounted / does it see the person for several seconds, and how many motion clips per day does the SD card
   hold? (step 1 will measure the second one.)
2. Is the SD card recording continuously or only on motion? (changes how many clips exist and how to trigger live.)
3. Which people should be allowed to disarm, and which alarm modes?
4. OK to raise `RETENTION_DAYS` / add the separate archive on ha-server (about 10-20 GB, estimate until step 1 measures it)?
