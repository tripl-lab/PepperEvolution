# Changelog

PepperEvolution is pre-1.0: versions are `0.MINOR.PATCH`, with a new minor version for each milestone-sized step and patch versions for fixes in between. The bridge (`robot_bridge/pepper_bridge.py`) carries the same number as the host (`src/__init__.py`); a test keeps them equal.

**1.0** will mean Pepper can be left running in the lab as a presence: Milestones 4 (world model) and 5 (memory and people) done, and a week of unattended daily use without a safety incident or a restart. See [docs/ROADMAP.md](docs/ROADMAP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 0.8.0 (unreleased): beamforming, a steady camera stream, glances towards voices, a map and places

Built offline after the 2026-10-22 robot session; nothing below has run on the robot yet. The bridge version changed,
so the next deploy needs `python robot_bridge/deploy.py --install-autostart`. All the new switches are off by
default.

- **`scripts/stt_server.py` serves Cohere Transcribe 2 and 2 Nano** as well as 03-2026, told apart by the model
  folder's `config.json` (`--mode verbatim|clean` for 2). Checked on Pepper's audio on 2026-12-07 and not adopted:
  level with 03-2026 on read speech in fan noise, no invented text on noise alone (03: 11 % of clips), but no text on 18
  of 472 session utterances, mostly short phrases at a distance. Numbers in `docs/HANDOFF.md`.
- **`scripts/grade_utterances.py`**: blind grading of recorded utterances. It plays each clip and shows the candidate
  texts unlabelled and shuffled; `--score` gives word errors per recogniser. Watching Transcribe 2 is #41.

- **A preflight before robot sessions.** `scripts/preflight.py` only reads. It checks:
  - the bridge's health, battery and emergency stop;
  - the bridge's newer routes (follow-me's stop count, timelines, the sync chirp);
  - the front sonar with the floor clear;
  - Alien3's decision and speech servers;
  - the speech models, Choregraphe's timelines, who is enrolled (counts only), free disk, and the switches that are on.

  `deploy.py --status` now also says whether the code on the robot matches this checkout, which the version
  string cannot show.
- **The second-voice signal no longer outlasts the tester (#25, `SECOND_VOICE`).** The enrolled voice now counts as
  heard in a clip only when the whole clip scores 0.40 or more against it, or two of its 1.5 s windows do; one window
  was enough before. On 2026-11-26 two of a visitor's clips had one window at 0.404 and 0.405, and the signal stayed
  armed for 11 minutes after the tester went quiet. Replayed through the gate: the last turn with the second voice
  active came 343 s after the tester's last clip instead of 643 s (the end of the session), on 43 of 74 turns instead
  of 65, one more of the visitor's sentences answered (71 of 74); 2026-11-19 (solo) and 2026-12-04 unchanged. Turn
  records carry the second-best window (`high2`).
- **Voice ID naming a student as the tester (#39): measured, not changed.** No rule on the scores separates them
  (docs/MEMORY.md, "Identity").
- **Follow me (#18, `FOLLOW_ME`, off by default).** Asked for on the robot on 2026-10-01 ("can you follow me back
  into my office?").
  - The mind's `follow_person` tool (`src/ai/follow.py`) follows the person in front, and returns when the follow
    ends, with why. It starts only when the person's own words in that turn ask for it ("follow me", "come with
    me"), checked in code: never in a sensor, greeting or initiative turn, never on "don't follow me".
  - The host steers, in short steps: about every 0.25 s it reads `/sensors`, then turns to face the person or
    drives up to 0.4 m at 0.3 m/s, leaving at least 1.0 m by their distance and 0.8 m by the front sonar. A drive is cut if
    they come within 0.8 m. Each step goes through the ordinary `/move/turn` and `/move/forward`, so the sonar
    guard and NAOqi's collision protection apply to each one. `ALTracker`'s Move mode was not used; the reasons are
    in docs/ROADMAP.md, Milestone 3.
  - It ends at once on "stop" (by voice, `robot.stop()`, or `/stop` from any client), an emergency stop, a head
    touch, a bumper, the person unseen for over 2 s, a step cut short or refused, 8 s without a step (arrived, or
    blocked by the sonar), or 90 s. One follow per request: one that ended is not restarted in the same turn.
    "Stop following me" and "don't follow me" are now the stop intent, so they never wait behind the turn.
  - Bridge: `/sensors` carries `stops`, a count of `/stop`, `/emergency_stop` and halts, so the host sees a stop
    from another client even between steps. Needs a plain `deploy.py`.
  - Tested offline (every stop condition, against a simulated base and person) and on the virtual Pepper, with a
    pretend person written into ALMemory. There, someone walking away and to the side was followed in 0.4 m steps
    at 0.3 m/s and the follow ended "arrived" 1.0 m from them; a `/stop` from another client, both mid-drive and
    while waiting, ended it, and so did a head touch. Not yet on the robot (docs/HANDOFF.md).
- **Errors on the chest, and a thinking gesture (#1, both off by default).**
  - `CHEST_ERRORS`: the chest LED turns red after a turn that failed and off after the next turn that worked. A turn
    fails when the mind's call fails, or when Pepper says it lost its train of thought or got carried away.
  - `THINKING_GESTURE=also|instead`: when the mind is slow (`BACKCHANNEL_AFTER`), Pepper plays the Thinking_1
    gesture, either with the spoken filler or in place of it. The arms go back down after the turn, as for any
    gesture.
- **Autostart after a cold boot (#35).** The likely cause of the bridge not starting on 2026-10-27: `watchdog.pid`
  survives a reboot, and the watchdog took any live process with that PID for itself and exited at once.
  `deploy.py --status` made the same mistake. Both now count only a live process that is running `watchdog.sh`.
  `deploy.py --stop` killed whatever process the PID files named; it now kills only the watchdog or the bridge.
  Tested with a stale PID file naming another live process. Not yet confirmed by a cold boot on the robot.
- **The animation library for the mind (#40, `ANIMATION_LIBRARY`, off by default).** On 2026-12-04 "go ahead and
  dance" produced a 2-3 s gesture.
  - `src/ai/animations.py` reads Choregraphe's 99 Pepper timelines (3 dances, 3 animals, 2 music, 2 sports, 3 fun,
    9 moods, 77 dialogue gestures) from the local Choregraphe install at start-up (`CHOREGRAPHE_LIBRARY`); none of
    them is copied into the repository. With the robot's installed animations they form one library, by category.
  - The mind's `play_animation` takes any of them; `browse_animations` lists categories or finds by words; the dances
    and showpieces are named in the tool, so "dance for us" plays Disco (16.5 s) rather than a gesture.
  - The bridge plays a timeline through `ALMotion.angleInterpolation` (`POST /motion/timeline`): joints only, never
    the wheels. Only each box's own timeline is played, so the "Move To" boxes in Saxophone, Football and Tai Chi
    Chuan, and all sounds and LEDs, are left out. At most 60 s; `/stop` ends it.
  - Long timelines (over 5 s) are refused when Pepper is known not to be standing, or when someone the camera sees is
    within 1 m (it sees only ahead; the mind asks people to give room).
  - On the virtual Pepper: Disco ran 16.7 s, Elephant 7.3 s, and "stop" ended Tai Chi Chuan at once.
  - At every start the installed animations and the other installed behaviours (for dance apps outside
    `animations/`) are saved with the session (`installed_behaviors.json`) and as the latest list in
    `results/robot/`.
- **A sync chirp for external cameras (#39, `SYNC_CHIRP`, off by default).** At the start and end of a recorded
  session, Pepper's speaker plays a 0.6 s sweep from 800 to 4000 Hz (bridge: `POST /sync/chirp`, through
  ALAudioPlayer, with the microphone stream muted so the chirp never reaches speech recognition).
  - `events.jsonl` gets `sync_chirp` with the host time of the chirp, estimated from the request's round trip and the
    bridge's own timings, and its uncertainty.
  - `scripts/find_sync_chirp.py` finds the chirps in a camera's audio, gives the camera's t=0 in wall time and the
    drift between start and end. On synthetic noise it finds the chirp to within half a millisecond.
  - On 2026-12-04 the GoPro was lined up by matching utterance clips, to about 0.1 s; the chirp makes that one step.
  - An older bridge answers 404: the session goes on and the event says it was not played.
- **One room model for the mind (#39).** The "Around you" line now lists everyone remembered out of view (up to
  four, from the last two minutes), also while someone is in view, each as a clock direction from where the body
  points now, with the turn to face them, distance and age. Before, only the most recent person was given, and only
  when nobody was in view.
  - The positions are the tracks Pepper already kept in the odometry frame, so they stay true through turns. After
    an unexpected move nobody is placed.
  - A name appears only on a track whose face was recognised: on 2026-12-04 a voice alone put a student's name on
    the tester.
  - The prompt tells the mind to use this line and never to work positions out from the turns it remembers making.
  - People in view are also given as clock directions.
- **Sitting or standing, and the head pitch to suit (#39, `src/world/posture.py`).** On 2026-12-04, at tables of
  seated students, the resting pitch (18° up) mostly showed the ceiling lights.
  - Each person's face height now follows from NAOqi's distance and facing pitch. Over eight recorded sessions the
    heights fell into two groups, about 1.05-1.25 m and 1.5-1.7 m, so a face below 1.4 m counts as sitting. The
    "Around you" line says "sitting" or "standing".
  - The head's resting and searching pitch now comes from the face heights of the last five minutes, aimed at faces
    2 m away and kept between 20° up and level. On 2026-12-04 that would have been about 2° up instead of 18°.
  - Until three faces have been measured, the default is 12° up, which sees standing people from about 1 m and
    seated ones across the room.
- **Finding people as one routine (#39, `PERSON_SEARCH`, off by default).** The mind's `find_person` tool
  (`src/ai/search.py`) replaces improvised turning and looking:
  - The body turns towards the voice (clear or likely direction) or a clock position the person gave, with the head
    straight so the two stay together. It looks for 1.6 s, then 40° to either side, then sweeps on round with body
    headings 120° apart, up to one full circle. It stops at the first person seen and turns to face them.
  - It never drives. Face tracking is paused for it and resumed after; "stop" ends it.
  - People seen are read from the tracks in the odometry frame, so a report from before a turn turns with Pepper.
  - Replayed on the 46 voice turns of 2026-12-04 with known truth: the speaker was in view at the first stop for 10
    of 12 clear and 9 of 12 likely readings, and by the third stop for 34 of 46 overall, with one body turn at the
    median. On that day the mind needed four turns for someone behind it.
- **Safer upgrades of the decision models.** After an Ollama upgrade refused the stored models (2026-11-16):
  - The client keeps the server's own reason for a failure.
  - The first warm-up records the server version and model digests in `session.json` (`decide`), and says loudly when the models don't work.
  - `DECIDE_SERVERS` gives a model its own server, so two Ollama processes can't evict each other's models.
  - `scripts/compare_decide.py` replays every recorded judgement through the live server and a candidate, and fails when too many verdicts flip.
  - Procedure: `docs/SETUP_PROFILES.md`, "Upgrading the decision models".
- **Expect, then check, first slice (#30, `EXPECTATIONS`, off by default).**
  - Before a turn towards someone it knew about, or a drive towards someone ahead, working memory notes what should change (`src/world/expectations.py`). Afterwards it compares that with the people detector.
  - A mismatch becomes a timeline "surprise", is recorded in `events.jsonl`, and reaches the mind's "Around you" line for a minute.
  - The bridge reports people only on change, so a report from before the move is turned with Pepper. Its distances are dropped, and a drive is judged by the distance measured when the bridge reports poses.
  - `scripts/replay_expectations.py` replayed the recorded sessions:
    - face: 13 expectations, 8 met, 4 surprised, 1 cancelled
    - closer: 5 expectations, 1 met, 2 surprised, 2 cancelled

    One surprise is a real wrong turn: Pepper turned -5 degrees "to face" someone the detector then placed at -47 degrees.
  - Built by DeepSeek-V4-Flash on SHARCNET Brine from a spec, reviewed and corrected by Claude.
- **The orchestrator, first part (#37, `docs/ORCHESTRATOR.md`, `src/orchestra/`).** Recording and policy only; Pepper
  behaves as before.
  - Each turn line has a `turn_id`, its `path`, and for the mind: engine, model, prompt and tool hashes, the state
    block and text as sent, history ids, and per-call timing and usage.
  - `outcomes.jsonl` records what later showed about a turn: stopped, repeated, repeated after being ignored, errors,
    failed tools.
  - A default-deny registry of destinations (`src/orchestra/engines.py`), kept in step with `docs/DATA_FLOWS.md` by a
    test. The host refuses at start-up a mind not cleared for live data (OpenAI, Brine).
  - `session.json` per session: presence `unknown` until marked with `scripts/mark_session.py`. Replays to Brine need
    `solo`.
  - The turn's branching is now pure functions (`src/orchestra/route.py`). `scripts/replay_decisions.py` recomputed
    all 21 recorded sessions: 276 of 276 gate verdicts and 275 of 277 paths agree (the other two predate later fixes).
  - Blind marks are kept as labels (`scripts/collect_marks.py`).
  - Phase 2a: an evaluation set drawn from the ledger (`src/orchestra/evalset.py`, `scripts/build_evalset.py`),
    solo sessions only, keys and flags but never text, with a held-out share that stays fixed between builds; and
    the promotion bar as a pure function (`src/orchestra/promotion.py`, exact sign test on blind marks).
- **DeepSeek on SHARCNET Brine compared with Sonnet (`scripts/compare_minds.py`, `scripts/score_minds.py`,
  `AI_API_KEY_FILE`).** 190 replayed solo turns: 4× faster to the first word, but actions claimed without the tool
  in 18 turns (Sonnet 0); blind marks 7 to Sonnet's 12, 6 equal. Sonnet stays.
- **Look around for the second voice (`LOOK_AROUND`).** With two voices heard and fewer than two people in view, a
  short head-only sweep looks for the other person.
- **Voice identification, and no more joining in on side talk (#14, #25, `VOICE_ID`, `SECOND_VOICE`, need
  `MEMORY_DIR`).** A person's voiceprint can be enrolled from recordings of them alone (`scripts/enroll_identity.py`, a
  consent note required) and is kept in the long-term store: a new `identity` table, schema version 3, shared with the
  face side to come (`src/identity/compare.py`). It goes with the person on "forget me". Someone whose written consent
  is recorded stays until forgotten; everyone else keeps the 90-day rule. Unknown voices leave nothing, and audio is
  never kept. With `VOICE_ID` the mind is told "The voice sounds like *name*." when confident. With `SECOND_VOICE`, a
  voice unlike the enrolled one heard near it ends the gate's in-conversation bypass for 60 s. Held out, on one
  two-person session: 21 of 22 conversation clips answered became 5, and 12 of 12 solo clips became 11; 32 of 32 solo
  clips of the tester on other days or microphones were named, none flagged; none of 30 other speakers was named
  (docs/MEMORY.md, "Identity", with what these numbers do not show). Runs on the host's CPU, off the audio loop; turn
  records and `review_session.py` show each decision. A routed stop or quiet command gets past the second-voice rule.
- **Voice readings in time for the turn (`VOICE_ID_URL`).** `scripts/stt_server.py` also serves the speaker model
  (`POST /embed`, stateless, nothing kept or logged, about 1 GB of GPU memory, Cohere no slower). From the desktop a
  reading took a median of 0.08 s (p90 0.105 s, none over 0.25 s) instead of 0.51 s (p90 1.1 s; 99 % over the 0.25 s
  for a name, 51 % over the 0.5 s for the gate), so the waits stay as they are. Vectors match the CPU's (lowest cosine
  0.999997, scores within 0.0003, no decision changed on 132 clips), so the thresholds stand. The host's CPU takes over
  if the server fails or takes over 0.4 s, and reads for the next 30 s.
- **Face identification (#14, `FACE_ID`, needs `MEMORY_DIR` and the camera stream;
  `requirements-face.txt`).** YuNet 2x + InsightFace `w600k_r50` on the host's CPU, on its own thread, dropping frames
  while busy: the mean of a face's three best cosines against the person's gallery at 0.45, and 3 of the last 5
  different frames to count. The whole gallery is kept in the person's one identity row, as the threshold was validated
  on it (`scripts/enroll_identity.py --face-gallery`). It goes with the person on "forget me" and is re-read for every
  frame. Working memory gets who, with a bearing that puts them on the right track, and the "Around you" line says
  "*name* is here (you know them: say recall to look them up)"; voice and face make one mention. Faces that match
  nobody leave nothing, not even a score. A social cue, never authentication: a photo will match, and nothing depends on
  it (docs/SAFETY.md). Replay of 752 solo frames through this code: 78-90 % of frames with a face matched (73-84 % with
  a gallery from the other stream only), 12 ms a frame without a face and 170 ms with one on 2 threads. The weights are
  for non-commercial research only.
- **Camera stream: no more doubled frames.** A client reconnecting at another rate (the host, when someone comes into
  view) while the bridge's loop slept left two loops running, sending twice the asked rate: 254 of 715 frames on
  2026-11-05 were byte-identical to the one before. The old loop now ends. Also fixes that loop's ending being able to
  stop the new one. Needs a deploy; not yet on the robot.
- **Beamforming over the four head microphones (#34, `BEAMFORM`).** The bridge streams all four microphones on request
  (`/ws/audio?channels=4`, resampled to 16 kHz on the robot), and the host beamforms them into one channel before
  speech recognition: a streaming MVDR beamformer that learns the fans' noise from quiet moments and the voice's
  direction from speech, with no microphone geometry needed. Offline on four-channel recordings from the robot: 4-8 dB
  more speech above noise once adapted, and Nemotron's word errors 24.9 % on the front microphone against 19.5 % on
  the first pass. Head turns reset what it learned about the voice; pauses while Pepper speaks restart its buffers.
  Neural denoisers were tried first and made recognition worse (18 % to 33 % word errors), so there is none.
- **`RECORD_MICROPHONES`** keeps the four microphones of a session (`microphones.wav` in the session folder, 16 kHz),
  so the beamformer can be tuned again offline.
- **A second pass over each utterance (`STT_SECOND_PASS`).** Nemotron keeps listening live (partials, end of speech,
  barge-in); when it finishes an utterance, Cohere Transcribe (open, Apache 2.0, int8 through sherpa-onnx, on the
  desktop's CPU) reads the same audio again and its text is answered. Offline on 2026-11-01: read speech mixed with
  Pepper's own fan noise at the session median of 11 dB, 3.4 % word errors for Nemotron and 1.5 % for Cohere; on the
  232 recorded session utterances Whisper sided with Cohere 56 times and with Nemotron 11 times where they differed.
  It costs about 0.65 s after the end of speech (1.1 s for long utterances). Fan noise alone makes it write fillers,
  so it only reads what Nemotron already found words in; empty, failed or late (3 s) results keep Nemotron's text, and
  recordings keep both. `scripts/stt_server.py` serves the model from a GPU machine in the lab: the full
  Hugging Face model in bf16 on Alien3's RTX 5090 answers in about 0.09 s for 6 s of speech, including the network
  (1.3 % word errors at 11 dB, against 1.5 % for the int8 package); `STT_SECOND_PASS=http://alien3:11436,<local folder>` tries Alien3 first
  and the desktop's copy when Alien3 does not answer.
- **The mind no longer turns its body unasked.** The voice line offered "turn -45 to face it" even for one located
  sound, which is often 40-56° off (#31), and on the robot Pepper turned the wrong way and overshot. A rough direction
  (under 3 sounds, or spread over 15°) now says so and offers no turn, and the prompt says to turn only when asked.
  On the recorded situations with the real model: unasked turns 5 of 5 to 0 of 5, and "come to me" still turns 5 of 5.
- **`RECORD_CAMERA`** keeps every frame the camera streams (`camera/` in the session folder, with the head's angles
  and the people count in `camera/frames.jsonl`); with `WATCH_ROOM` the camera is recorded for the whole session. The
  review script counts the frames.
- **A map and remembered places (#36, `MAP`, needs `MEMORY_DIR`).** The bridge exposes NAOqi's own exploration and
  localization (`/map`, `/map/explore`, `/map/load`, `/map/localize`, `/map/go`, `/map/image`); `/stop` and the
  emergency stop also end an exploration or a navigation. An operator explores from the web UI's new map panel (radius
  1-8 m, after a confirmation); the long-term store keeps the map, Pepper's last position on it and the places named
  on it, and at start-up Pepper relocalizes where it last was. A "Where you are on your map" line goes into every
  turn, arriving at and leaving places into the timeline, and the mind gets `go_to_place`, `remember_place`,
  `forget_place` and `i_am_at_place` (never exploring). The map panel draws the map with Pepper and the places, and
  has save-place-here, go, "Pepper is at" and explore. Checked against the method shapes in NAOqi 2.5's docs, a fake
  NAOqi and a fake bridge with a pretend office and open space; not yet on the robot.
- **A microphone on the host (#34, `LOCAL_MICROPHONE`).** Speech recognition can listen to a microphone plugged into
  the desktop instead of Pepper's head, for example a wireless clip-on worn on Pepper's chest, away from the fans. It
  records through `parecord` (PipeWire or PulseAudio; `default` or a source name from `pactl list short sources`) as
  16 kHz mono. It is muted while Pepper speaks: while a `/speak` the host sent is under way (and 0.5 s after), and
  while the bridge stops sending the head microphones, which it does for speech from any source. The robot's stream
  stays connected for that. With `RECORD_MICROPHONES` the session keeps `local_microphone.wav` (everything, also
  while muted); with `BEAMFORM` as well, the head microphones are recorded alongside, for comparing all three offline.
  It also works with the fake bridge, for trying a microphone at the desk.
- **A steady camera stream (#33, `WATCH_ROOM`).** While nobody is in view the camera keeps streaming at 0.5 fps. A
  cheap change check on every frame decides when to look closer: a changed view asks where the nearest person is and
  brings the next scene note forward. Nothing wakes the mind; what is found goes into working memory.
- **Glances towards voices (#33, `VOICE_GLANCES`, with `SOUND_DIRECTION` and `WATCH_ROOM`).** When someone speaks from
  where Pepper sees nobody, its head turns that way so the camera can find them; head only. Replayed on the
  2026-10-20 and 2026-10-22 sessions: no glance on 2026-10-20 in the office, three on 2026-10-22, including one
  towards a voice 94° to the left and one for a whole stretch of side talk.

## Unreleased (fixes from the 2026-10-20 robot session)

0.6.0 and 0.7.0 ran on the robot for the first time (results in `docs/HANDOFF.md`). Fixed during and after the session:

- **Tablet subtitles never showed.** The tablet checks the subtitle page with `HEAD` before loading it, and the bridge answered 405, so the tablet stayed on its idle screen. The page now answers `HEAD`, and the last subtitle clears 8 s after it was shown.
- **Sound direction switched off after a bridge restart** (deploy or watchdog). The host now asks for it again on every reconnect.
- **Two answers to Pepper's own question went unanswered.** A 4 s sighting of a second "person" (a monitor) had turned off the alone-with-Pepper rule. A crowd now counts once it has lasted 5 s, and until 60 s after it ended rather than after it began.
- **A fragment answered after the unfinished-sentence hold starts no action.** "I was going to say that", just after "turn left", had turned Pepper again.
- **End of a turn after 1.2 s of silence instead of 1.0 s.** 1.0 s cut people off mid-thought (2026-10-20); 1.4 s, tried on the robot on 2026-10-22, felt a little long to the tester.
- **The direction of the voice being answered now wins over where someone was last seen** when Pepper turns to an out-of-view speaker. On 2026-10-22 the voice line said 85° left (right) and a 20 s old sighting said 15° right; Pepper went right.
- **A bare "enough" no longer silences a reply.** "Good enough?" "Enough" had cut Pepper off; "that's enough" still works.
- **Initiative may follow up an unanswered question 90 s after the last initiative.** Lingering still waits 3 minutes.
- **Pointing opens the hand** instead of making a fist.
- **Turn records keep `voice`, `parts` and `unfinished`.** They had been dropped.

## 0.7.0 (2026-10-09): conversation fixes, pointing, the camera fallback, a watchdog, initiative

Built offline after the 2026-10-08 robot session, each measured on recorded data, the virtual Pepper or both. The robot test comes next session (`docs/HANDOFF.md`, "Before the next robot session").

- **Waiting for the rest of an unfinished sentence** (#26, `WAIT_FOR_UNFINISHED`, on):
  - The problem: about one utterance in fifteen ended mid-sentence ("...onto the", "Can you"), and Pepper answered the fragment.
  - The fix: a word rule holds such a fragment for 2.5 s and joins it to what follows. A model judgement could not separate them.
  - On the 151 recorded utterances the rule caught 10 of 11 cut-offs and held none of the 140 complete ones.
  - With the real recogniser at real-time pace, speech resuming within about 3 s was joined.
- **Shorter replies** (#19): one or two sentences, then stop and listen. Replaying 37 recorded turns through the model (`scripts/bench_reply_length.py`), replies went from about 3 sentences to 2.3, and those of four or more from 41-43 % to 19-22 %.
- **Pointing and looking at a spot in a photo** (#28, #6):
  - Bridge `/pose/point` aims the arm with `ALTracker.pointAt`, looking the same way. On the virtual Pepper the arm landed within 2-6° of the direction asked.
  - New tools `point_at` (a spot in the last photo, the person, or a direction) and `look_at` (a spot in the last photo).
  - The photo geometry agreed with the people detector within about 5° on two recorded photos.
- **Come to me, camera fallback** (#24):
  - The camera stream stays open while someone is talking with Pepper, and each frame carries the head's angles.
  - When the detector has lost everyone, Clef Flash says which third of the frame the nearest real person is in, and that becomes a remembered direction.
  - Together with voice direction (#12) and remembered positions (#27), all three pieces of #24 are built.
- **Bridge watchdog** (#15): `watchdog.sh` starts the bridge (deploy and autostart) and starts it again if it exits or stops answering `/health`. "deploy.py --stop" stands it down first. On the desktop NAOqi:
  - killed with -9: back in about 5 s;
  - frozen: replaced in 34 s;
  - stopped deliberately: stayed down.
- **Initiative** (`INITIATIVE`, off by default): a first, small reflection loop that may let Pepper say one short thing unprompted.
  - Two rules: someone lingering quietly, or a question left unanswered.
  - At most once every 3 minutes, and never after "be quiet".
  - Replayed on the 58 minutes recorded on 2026-10-08, it fired three times, none during real conversations.
- **Basecamp:** `scripts/basecamp_sync.py` keeps the TRiPL project's Pepper section in step with the repository (2026-10-09). It mirrors the process documentation and keeps a to-do list as the running log of milestones, issues, robot sessions and releases.

## 0.6.0 (2026-10-08): memory

A place where remembering goes, built offline after the 2026-10-08 robot session (design: `docs/MEMORY.md`, tracking issue #29). Working memory and long-term memory share one vocabulary (`Observation`, `Event`) and one way in (`WorldModel.observe()`); readers are pure views; nothing on the read path calls a model; only the mind speaks. The robot test comes next session (`docs/HANDOFF.md`, "Before the next robot session").

- **Long-term memory** (`src/memory/`, `MEMORY_DIR`, off by default):
  - A SQLite store of people who agreed to be remembered, facts about them and the lab, and a short record of each session.
  - The mind's new tools: `remember_person`, `remember`, `recall` and `forget_person`.
  - Consent is checked in code against what Pepper heard in the last two minutes: a yes to its question, or a request to be remembered, and never side talk. The words are kept as the consent note.
  - "Forget me" deletes at once. People and their facts expire after 90 days unless renewed.
  - `scripts/memory_admin.py` lists, shows and forgets.
  - Tested end to end with the real model on the virtual Pepper: remember, recall, forget, a refusal, a lab fact.
- **Remembering where people were** (#27):
  - Pepper's pose in NAOqi's odometry frame comes from the bridge, or is dead-reckoned from its own moves.
  - The host keeps its own person tracks.
  - The "Around you" line says where someone out of view was last seen ("about 90° to your right ... (turn -90 to face where they were)", "they may have moved since" after 30 s).
  - Replaying the 12 sessions of 2026-10-08: when someone came back into view, memory had predicted their direction within a median of 7° (28 of 36 within 20°; the 3 misses were people who had moved). For the "turn towards me" that took four turns on the day, it would have said "turn -90".
- **Bridge (0.6.0):**
  - The pose in sensors snapshots, people events and move results, plus a settled `pose` event.
  - Opt-in sound localisation: `POST /sound/localization` and `sound` events with a body-frame direction. Pepper's own speech is dropped.
- **Where a voice came from** (#12, #24, `SOUND_DIRECTION`, off by default): each spoken turn gets "The voice you are answering came from about 50° to your left (turn 50 to face it)". The speaker is attached to the person in that direction, or remembered as someone heard, for "come to me".
- **Scene notes** (#11, `SCENE_NOTES`, off by default until tried on the robot):
  - Two models, each doing what it is good at. Clef Flash says who is where; a benchmark on 12 hand-labelled frames got 11 of 12 people counts right in 0.14 s. A generative model counted reflections as people.
  - `qwen3.5:4b` describes only the place and the objects.
  - A look about every 20 s while someone is in view, about 0.5 s each.
- **Working memory's timeline:**
  - It holds heard and said utterances, arrivals, greetings, camera events and moves, for the `recall` tool.
  - Every gated turn records Pepper's last sentence, so the addressee judgement can be re-benchmarked with it (#25).
- `scripts/replay_world.py` rebuilds working memory from a session folder and compares the "Around you" lines.
- The model cannot point and now says so (#28). Base moves from the web UI go through the robot, so memory knows about them.
- The default model is Sonnet 5.5 at medium effort, the choice made on the robot.
- The recording notice adds "I only remember you from one day to the next if you say yes when I ask. Say 'forget me' any time and I will."

## 0.5.1 (2026-10-08): first robot session with system one

Fixes from the robot session on 2026-10-08 (`docs/HANDOFF.md`, "Robot session 2026-10-08"); each was reviewed from the session records and re-tested on the robot the same day unless noted.

- **Handshake that holds**: NAOqi's Give_3 gesture dropped the arm at once. The bridge's `/pose/offer_hand` holds the right hand out for up to 15 s, notices it being taken (the shoulder current drops when a hand takes the arm's weight, or the hand is shaken, or the touch sensor), shakes gently and lowers the arms; Pepper speaks without body language while the hand is out. The router's "shake hands" and a new `offer_hand` tool use it; the result is recorded. A gentle grip is not detectable from the arm (#23).
- **Command router on the robot**: actions start about 0.25 s after the transcript (32 on the day). A routed "look at me" looks at once, in the background, and passes the whole request on (it used to end the turn, and later made the words wait 1.5 s for face tracking to switch on). Routed head moves are followed by the look-back. A failed routed action is no longer reported as done.
- **Addressee gate**: in a conversation (Pepper answered within 20 s) the bar is 0.4. Right after Pepper asked a question it is 0.2. With at most one person seen for a minute, anything said within a minute of Pepper's last reply is answered, because alone with Pepper the gate had dropped 12 of 38 things said to it. Re-tested: 10 of 11 answered, and the one miss led to the one-minute window.
- **Turning to face people**: the "Around you" direction says it is measured from where the body points now and gives the turn ("turn -75 to face them"), since the model had added an earlier turn on top. Photos carry the measured head direction, since face tracking moves the head without commands. The take_photo result says where the head pointed relative to the body. Re-tested: a person at 67°, Pepper turned 70°.
- **People reports follow sideways moves** (direction and distance steps in the bridge's change detection); "come to me" had driven straight at a position 18 s old.
- **Camera events**: a threshold per kind; holding something up counts from 0.6 (it scored 0.68-0.77 and was missed at 0.7).
- **Decision models down**: the client says so once, answers at once for 30 s and retries, instead of a warning per camera frame and a 0.8 s wait per turn when the host is unreachable. A minute with the models stopped: every turn answered, no errors.
- **Review script**: shows handshakes, whether the speaker was alone with Pepper, and how much of a slow first word was waiting for the previous turn.
- Measured: the camera stream at 1 fps costs the robot 5-22 % of a core and about 45-50 KB/s.
- A printable recording notice for people near Pepper (`docs/signs/`).

## 0.5.0 (2026-10-03): system one in the loop

Built and tested offline (unit tests, NAOqi's desktop build, replays of real sessions against the local models); the robot test is on 2026-10-06 (`docs/HANDOFF.md`, issue #22).

- **Situation judgements** (`src/decide/`, `DECIDE_URL`): a client for local decision models (Ollama `/v1/systemone`) that fails open after 0.8 s and keeps the models warm.
- **Addressee gate**: open-microphone speech is answered only when it seems meant for Pepper (Nimble; p ≥ 0.6, or 0.4 while someone looks at Pepper); side talk gets no reply, the head turns to the speaker. Replaying the 2026-10-01 session with two visitors through the production code: 21 of 22 right, 53 ms.
- **Command router**: head moves, gestures, turns in place, stop, be quiet and look at me start about 0.15 s after the transcript instead of 3-4 s; Claude still does the words, and its repeat of the same action is absorbed. Replay: 19 of 20 startable commands, no wrong actions, none on questions, 123 ms; with real Sonnet on the fake robot, one 90° turn for "turn left ninety degrees" and one 30° turn for "a little bit farther".
- **Camera judgements**: the bridge streams small frames over `/ws/camera`; while someone is in view the host sends about one a second to Clef Flash (waving? showing something? facing?), into the world model and the "Around you" line, with events that let Pepper react to a wave. About 145 ms per frame end to end on the desktop build.
- **Session records** (`SESSION_DIR`): one folder per run with the log, audio, photos, `turns.jsonl` and `events.jsonl`; `scripts/review_session.py` prints a timed transcript with flags.
- **Setup guide** (`docs/SETUP_PROFILES.md`): running with cloud models only (Claude plus a laptop) or with a local GPU machine for the judgements, and what each piece adds.

- **Situation judgements tested** (not yet wired in): local decision models (Ollama's Nimble and Clef Flash on the Creative AI Hub) told addressed from side talk in 21 of 22 real utterances in under 0.1 s, and answered four questions about a camera frame in 0.25 s. See `docs/ARCHITECTURE.md`.

- **Look back after looking away**: after a turn that moved the head ("look left, what's there?"), Pepper faces the person again: face tracking resumes at once instead of after 8 s, or the head turns to the nearest person, or, with nobody in view, looks out at the room. Reported from a second Pepper.
- **Photos show where Pepper looked**: on the robot, face tracking locked on a person pulled the head back from 70° to the face within a second, before the photo was taken, even while paused; the bridge now switches tracking off for deliberate head moves (8 s) and photos (1 s). The bridge reports the measured head angles, the model is told when its head did not arrive, and the state block says how old the last photo is and whether the head has moved since (an old photo had been described as the current view). Verified on the robot: the photo after "look left" measured 60° and showed the office.
- **Coming to people and driving on request**: the "Around you" line gives each person's direction in the turn tool's terms ("about 20° to your left"), and the model is told how to come to someone (turn, then drive their distance minus 0.6 m). It no longer checks the sensors before every drive (the bridge's sonar guard and NAOqi's collision avoidance already stop it), saving a model round trip per move.
- Session logs keep full tool results and every sentence Pepper says ("Saying: ..."), for reviewing sessions.
- **Photo log** for test sessions: `PHOTO_RECORD_DIR` keeps every photo with its measured head angle and sharpness (local, git-ignored).
- Contributor guide rewritten (`CONTRIBUTING.md`), `AGENTS.md` for AI coding assistants, issue templates (bug report, robot test report, feature) and a pull request template.

## 0.4.0 (2026-09-29): greeting newcomers, head reflexes, sharp photos, autostart

- **Sharp photos**: `/move/head` waits until the head has arrived and stopped (about 1.3 s for a 60° turn); `/picture` pauses face tracking for the shot, waits for a still head and drops the first frame; the host scores each photo's sharpness, retakes a blurry one once and tells the model if it is still blurry. Built offline; measurement on the robot next session.
- **Neutral pose** after gestures and animations: arms and legs return to StandInit (`/posture/neutral`), the head is left to tracking.
- **Bridge autostart**: `deploy.py --install-autostart` installs a NAOqi package whose `autorun` service starts the bridge at every boot, through the same `launch.sh` that `deploy.py` uses. Tested on NAOqi's desktop build, including a cold start.
- Face tracking at start-up no longer follows sounds (`People` and `Touch` only).

- **Greeting newcomers** (Milestone 4): the world model raises an arrival when someone appears after nobody was in view for 20 s, and Pepper greets them in one short line if they are close and looking at it, with a 90 s cooldown and no greeting during a conversation (`GREET_NEWCOMERS`, `GREET_COOLDOWN`). Tested on the robot in the open room: picked up at 2.9 m, head turns at once, speech about 2 s later.
- **Head reflexes**: Pepper turns its head to a newcomer as soon as it sees them, and looks back out at the room (straight ahead, 18° up) 3 s after the last person leaves. With `PEPPER_AWARENESS=true`, NAOqi face tracking runs while someone is in view and is switched off for an empty room, where it used to park the head looking at the floor. The bridge reports the head direction to face each person.
- **Local models through Ollama** (`OLLAMA_URL`): a streaming provider with photos, `scripts/bench_llm.py` for raw latency, and local models in `scripts/compare_models.py`. Qwen3-VL on an RTX 5090 is about twice as fast as Claude to first words but not yet reliable about looking before describing.
- Sonnet 5.5 chosen for spoken turns (typed and blind spoken rounds on the robot).
- `deploy.py` waits for the old bridge to exit before starting the new one.

## 0.3.0 (2026-09-23): first sessions on the robot, world model begins

- **First contact with the physical Pepper** (Milestone 0 complete): every bridge endpoint, base moves with odometry, touch, bumpers, people, tablet, head tracking, camera, microphone and emergency stop verified on Pepper 1.8A with NAOqi 2.5.10.7.
- Five fixes that only the hardware showed: the deploy script sets NAOqi's Python path; the emergency stop really rests the robot (a `rest()` straight after `killAll()` is ignored); looping animations are stopped after 20 s; "stop" silences animated speech in about a second instead of eight; microphone frames are 85 ms.
- Tested against NAOqi's own desktop build first (`scripts/virtual_pepper.sh`, `tests/test_virtual_naoqi.py`), which found three more bridge bugs.
- Voice latency: the model speaks first and gestures inline; fillers cover silent tool calls and voice turns; the model knows the full date.
- Model comparison on the robot (`scripts/compare_models.py`): Sonnet 5 at medium effort chosen for spoken turns.
- Speech-to-text comparison on recordings from a noisy open room (`scripts/compare_stt.py`): NVIDIA Nemotron streaming chosen (6 % word errors against 37 % for the previous model); streamed utterances are saved with transcripts for tuning.
- **World model, first slice** (Milestone 4): debounced people events with distance, gaze and zone; `src/world/model.py`; an "Around you" line in the model's state on every turn.
- Docs: `docs/ARCHITECTURE.md` (the target design), `docs/SAFETY.md`, `docs/HANDOFF.md`.

## 0.2.0 (2026-09-10): reactive layer and voice input

First labelled v2.2. Local intents ("stop", "be quiet", "look at me") answered without a model; eye-colour state signals; spoken fillers; microphone streaming from the bridge muted while Pepper speaks; speech-to-text on the host (sherpa-onnx, faster-whisper); hold-to-talk in the web UI.

## 0.1.0 (2026-09-08): rewrite

First labelled v2.1. A new bridge on the robot (every NAOqi call off the event loop, safety bounds, emergency stop) and a new host (FastAPI, Claude with streaming tool calls, replies spoken sentence by sentence, photos as image tool results), replacing an earlier prototype that had never run on the robot.

## Before 0.1

A 2025 prototype, kept on the `Bridge-mode` branch.
