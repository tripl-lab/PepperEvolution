"""
Follow me (#18): Pepper follows one person at walking distance, slowly, until told to stop.

Asked for on the robot on 2026-10-01 ("can you follow me back into my office?"). The mind calls it as one tool
(``follow_person``, switch ``FOLLOW_ME``, off by default); it returns when the follow ends, with why.

How it steers (docs/SAFETY.md, "Follow me"): the host, not NAOqi's ALTracker. Every quarter second it reads the
bridge's ``/sensors`` (fresh people with direction and distance, sonar, touch, pose: the ``people`` events are
debounced and only change in 0.5 m steps), and makes one short move at a time through the ordinary ``/move/turn``
and ``/move/forward``. So every step passes the bridge's guards (halted, resting, the 0.45 m sonar check, the speed
clamp) with NAOqi's collision protection on, and a step is never longer than 0.4 m at 0.3 m/s.

- ``plan_step()`` is pure: turn to face the person when they are more than 15° off, otherwise drive so that at
  least ``TARGET`` (1.0 m) is left by the person's distance and ``KEEP`` (0.8 m) by the front sonar; never
  backwards.
- ``explicit_request()`` is pure: only a person's own words this turn ("follow me", "come with me") start it, never
  a sensor event, a greeting or Pepper's own initiative.
- ``Follower`` runs it: face tracking paused and the head straight (the camera looks where the body drives), a
  watcher reading the sensors during every move, and an end at once on "stop" (the stop intent, ``robot.stop()``,
  or a ``/stop`` from any client, seen by the bridge's ``stops`` count), an emergency stop, a head touch or a
  bumper, the person lost for more than ``LOST_AFTER`` (2 s), a move cut short or refused, ``ARRIVED_AFTER`` (8 s)
  without a move (they are within reach: arrived; or the sonar holds Pepper back: blocked), or the time limit.
"""

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from ..world.frames import Pose, pose_from

MAX_SPEED = 0.3  # m/s, every drive (the bridge allows up to 0.55)
KEEP = 0.8  # metres: never drive closer to the person than this (nor, by the front sonar, to anything ahead)
TARGET = 1.0  # metres: a drive leaves at least this much to the person, by their distance
STEP_MAX = 0.4  # metres per drive: the sonar guard is checked before each one
STEP_MIN = 0.1  # metres: a shorter drive is not worth making
TURN_WITHIN = 15.0  # degrees: further off than this, turn to face them before driving
START_RANGE = 3.0  # metres: the person to follow must be this close when it starts (the detector's range)
START_WITHIN = 60.0  # degrees either side of straight ahead
MATCH_METRES = 0.8  # how far the person may have moved between two readings (a quarter second apart) and still match
LOST_AFTER = 2.0  # seconds without seeing the person: stop
MAX_SECONDS = 90.0  # time limit of one follow
MIN_SECONDS = 10.0
ARRIVED_AFTER = 8.0  # seconds the person stands within reach without Pepper needing to move: they have arrived
POLL = 0.25  # seconds between sensor readings

HEAD_SENSORS = ("head_front", "head_middle", "head_rear")

ASKED = re.compile(
    r"\bfollow(?:ing)? (?:me|us)\b|\bcome (?:with|along with) me\b|\bcome along\b|\bwalk with me\b", re.I
)
NOT_ASKED = re.compile(
    r"\b(?:don'?t|do not|can'?t|cannot|won'?t|shouldn'?t|stop|quit|no longer|never|not)\s+(?:\w+\s+){0,2}?(?:follow|come|walk)",
    re.I,
)
NOTES = re.compile(r"\[[^\]]*\]")  # the host's notes in a turn ("[Already started: ...]"), not the person's words
POLITE = re.compile(r"\bwhy (?:don'?t|do not) you\b", re.I)  # "why don't you follow me" is a request


def explicit_request(source: Optional[str], text: Optional[str]) -> bool:
    """True only for a person's own words this turn that ask Pepper to follow them (typed or spoken); never for a
    sensor event, a greeting or Pepper's initiative (source ``event``), and never for "don't follow me"."""
    if source not in ("user", "voice") or not text:
        return False
    words = POLITE.sub("please", NOTES.sub(" ", text))
    return bool(ASKED.search(words)) and not NOT_ASKED.search(words)


@dataclass(frozen=True)
class Step:
    turn: float = 0.0  # degrees, left positive
    drive: float = 0.0  # metres, forward only

    @property
    def idle(self) -> bool:
        return not self.turn and not self.drive


def plan_step(bearing: float, distance: float, sonar_front: Optional[float] = None) -> Step:
    """One move towards a person at ``bearing`` (degrees, body frame) and ``distance`` (metres): a turn to face
    them, or a forward drive that leaves at least TARGET by their distance and KEEP by the front sonar (which sees
    the person's legs, or whatever else is ahead), or nothing."""
    if abs(bearing) > TURN_WITHIN:
        return Step(turn=round(bearing, 1))
    drive = min(STEP_MAX, distance - TARGET)
    if sonar_front is not None:
        drive = min(drive, sonar_front - KEEP)
    if drive < STEP_MIN:
        return Step()
    return Step(drive=round(drive, 2))


@dataclass
class Sighting:
    bearing: float  # degrees, body frame, now
    distance: float
    point: Tuple[float, float]  # odometry frame (where the bridge reported a pose; body frame otherwise)


def sightings(snapshot: Dict[str, Any]) -> Tuple[Pose, List[Sighting]]:
    """People in a /sensors snapshot with a direction and a distance, placed in the odometry frame."""
    pose = pose_from(snapshot.get("pose"), 0.0) or Pose()  # without a pose (an old bridge): the body frame
    out = []
    for p in snapshot.get("people") or []:
        yaw, distance = p.get("yaw"), p.get("distance")
        if yaw is None or distance is None:
            continue
        out.append(Sighting(float(yaw), float(distance), pose.to_odom(float(yaw), float(distance))))
    return pose, out


def pick_start(people: List[Sighting]) -> Optional[Sighting]:
    """The person to follow: the nearest one in front, within START_RANGE."""
    near = [s for s in people if s.distance <= START_RANGE and abs(s.bearing) <= START_WITHIN]
    return min(near, key=lambda s: s.distance) if near else None


def match(people: List[Sighting], last: Tuple[float, float]) -> Optional[Sighting]:
    """The sighting nearest to where the person was last seen, if within MATCH_METRES (NAOqi renumbers people)."""

    def gap(s: Sighting) -> float:
        return ((s.point[0] - last[0]) ** 2 + (s.point[1] - last[1]) ** 2) ** 0.5

    near = [s for s in people if gap(s) <= MATCH_METRES]
    return min(near, key=gap) if near else None


ENDINGS = {
    "stop": "You stopped following because you were told to stop.",
    "halted": "You stopped: the emergency stop was pressed.",
    "head_touch": "Someone touched your head, so you stopped following.",
    "bumper": "Your bumper hit something, so you stopped following.",
    "lost": "You lost sight of them for more than two seconds and stopped. If they want you to go on, they should "
    "stand in front of you and ask again.",
    "blocked": "Something close in front of you (your front sonar) kept you from driving, so you stopped following. "
    "Say so; they may need to move it, or lead you another way.",
    "arrived": "They stopped near you and stayed, so you stopped following: you have arrived.",
    "time": "You reached the time limit for following and stopped. Ask whether they want you to go on.",
    "interrupted": "A move was cut short (an obstacle, collision protection or a stop), so you stopped following.",
    "refused": "You were not allowed to drive (an obstacle in front, or you are resting), so you stopped following.",
    "error": "You could not read your sensors, so you stopped following.",
}


class Follower:
    """Runs a follow on the robot (see the module docstring). Built by the AIManager when ``FOLLOW_ME`` is on."""

    def __init__(
        self,
        robot: Any,
        pause_tracking: Callable[[], Awaitable[bool]],
        resume_tracking: Callable[[], Awaitable[None]],
        should_stop: Callable[[], bool],
        pitch: Callable[[], float],
        clock: Callable[[], float] = time.monotonic,
        event: Optional[Callable[..., None]] = None,
    ):
        self.robot = robot
        self.pause_tracking = pause_tracking
        self.resume_tracking = resume_tracking
        self.should_stop = should_stop  # "stop" was said this turn (the turn's abort), or the robot is halted
        self.pitch = pitch
        self._clock = clock
        self._event = event or (lambda kind, **data: None)
        self.poll = POLL
        self.lost_after = LOST_AFTER
        self.arrived_after = ARRIVED_AFTER
        self.seconds_range = (MIN_SECONDS, MAX_SECONDS)
        self.running = False
        self._interrupted: Optional[str] = None
        self._moving: Optional[asyncio.Task] = None
        self._own_stops = 0  # stops this routine sent itself (to end a step), not someone's "stop"
        self._robot_stops = 0
        self._bridge_stops: Optional[int] = None

    # -- stop conditions --------------------------------------------------------------------------------------------

    def interrupt(self, reason: str):
        """From outside (a head touch or bumper event): end the follow now, and cut a move in flight."""
        if not self.running or self._interrupted:
            return
        self._interrupted = reason
        if self._moving is not None and not self._moving.done():
            asyncio.ensure_future(self._stop_move())

    async def _stop_move(self):
        self._own_stops += 1
        try:
            await self.robot.stop()
        except Exception:  # noqa: BLE001 - the move ends anyway when the bridge answers; nothing else to do
            pass

    def _ending(self, snapshot: Optional[Dict[str, Any]], deadline: float, last_seen: float) -> Optional[str]:
        if getattr(self.robot, "halted", False):
            return "halted"
        if self._interrupted:
            return self._interrupted
        if self.should_stop() or int(getattr(self.robot, "stops", 0)) > self._robot_stops + self._own_stops:
            return "stop"
        if snapshot is not None:
            stops = snapshot.get("stops")
            if isinstance(stops, int) and self._bridge_stops is not None:
                if stops > self._bridge_stops + self._own_stops:
                    return "stop"  # a /stop from another client (the web UI, a script), even between moves
            touch = snapshot.get("touch") or {}
            if any(touch.get(name) for name in HEAD_SENSORS):
                return "head_touch"
            if any((snapshot.get("bumpers") or {}).values()):
                return "bumper"
        if self._clock() - last_seen > self.lost_after:
            return "lost"
        if self._clock() >= deadline:
            return "time"
        return None

    # -- the routine ------------------------------------------------------------------------------------------------

    async def run(self, seconds: Optional[float] = None) -> Dict[str, Any]:
        """Follow the nearest person in front until a stop condition; returns what the mind is told."""
        low, high = self.seconds_range
        limit = high if seconds is None else max(low, min(high, float(seconds)))
        if getattr(self.robot, "halted", False):
            return {"followed": False, "note": ENDINGS["halted"]}
        self._interrupted = None
        self._own_stops = 0
        self._robot_stops = int(getattr(self.robot, "stops", 0))
        try:
            snapshot: Optional[Dict[str, Any]] = await self.robot.read_sensors()
        except Exception as exc:  # noqa: BLE001
            return {"followed": False, "note": f"{ENDINGS['error']} ({str(exc)[:120]})"}
        stops = (snapshot or {}).get("stops")
        self._bridge_stops = stops if isinstance(stops, int) else None
        _, people = sightings(snapshot or {})
        target = pick_start(people)
        if target is None:
            return {
                "followed": False,
                "note": "You cannot see anyone in front of you within 3 m, so you did not start. Ask them to stand "
                "in front of you, about a metre away, and say 'follow me' again.",
            }
        started = self._clock()
        deadline = started + limit
        last_seen = started
        driven = 0.0
        steps = 0
        idle_since: Optional[float] = None
        ended: Optional[str] = None
        self._event("follow_start", distance=target.distance, bearing=target.bearing, limit=limit)
        paused = False
        try:
            self.running = True
            paused = await self.pause_tracking()
            await self.robot.move_head(0.0, self.pitch(), speed=0.2, wait=False)  # the camera looks where it drives
            while True:
                ended = self._ending(snapshot, deadline, last_seen)
                if ended:
                    break
                step = plan_step(target.bearing, target.distance, ((snapshot or {}).get("sonar") or {}).get("front"))
                fresh = self._clock() - last_seen <= self.poll * 2  # seen in the latest reading
                if step.idle or not fresh:
                    if step.idle and fresh:
                        idle_since = self._clock() if idle_since is None else idle_since
                        if self._clock() - idle_since >= self.arrived_after:
                            # near enough to them, or held back by the sonar while they are still further away
                            ended = "blocked" if plan_step(target.bearing, target.distance).drive else "arrived"
                            break
                    await asyncio.sleep(self.poll)  # close enough, or not seen just now: look again
                else:
                    idle_since = None
                    outcome, target, last_seen, watched = await self._move(step, deadline, target, last_seen)
                    snapshot = watched or snapshot
                    steps += 1
                    if isinstance(outcome, str):
                        ended = outcome
                        break
                    driven += float(outcome.get("driven", 0.0))
                try:
                    snapshot = await self.robot.read_sensors()
                except Exception:  # noqa: BLE001
                    ended = "error"
                    break
                seen = match(sightings(snapshot or {})[1], target.point)
                if seen is not None:
                    target, last_seen = seen, self._clock()
        finally:
            self.running = False
            self._moving = None
            if paused and not getattr(self.robot, "halted", False):
                await self.resume_tracking()
        seconds_followed = round(self._clock() - started, 1)
        self._event("follow", ended=ended, seconds=seconds_followed, driven=round(driven, 2), steps=steps)
        return {
            "followed": True,
            "ended": ended,
            "seconds": seconds_followed,
            "metres_driven": round(driven, 2),
            "note": ENDINGS.get(ended or "", "You stopped following."),
        }

    async def _move(
        self, step: Step, deadline: float, target: Sighting, last_seen: float
    ) -> Tuple[Any, Sighting, float, Optional[Dict[str, Any]]]:
        """Run one move while reading the sensors. Cut it short on any stop condition (the follow ends: returns why),
        or when the person comes closer than KEEP during a drive (only this step ends). Returns (why the follow ends,
        or {"driven": metres}; the latest sighting; when it was seen; the latest sensor reading)."""
        snapshot: Optional[Dict[str, Any]] = None
        reason = self._ending(None, deadline, last_seen)
        if reason:  # a stop that came in after the last reading: no move at all
            return reason, target, last_seen, None
        if step.turn:
            task = asyncio.ensure_future(self.robot.turn(step.turn))
        else:
            task = asyncio.ensure_future(self.robot.move_forward(step.drive, MAX_SPEED))
        self._moving = task
        too_close = False
        try:
            while not task.done():
                done, _ = await asyncio.wait({task}, timeout=self.poll)
                if done:
                    break
                try:
                    snapshot = await self.robot.read_sensors()
                except Exception:  # noqa: BLE001 - the move itself is still guarded by the bridge
                    snapshot = None
                if snapshot is not None:
                    seen = match(sightings(snapshot)[1], target.point)
                    if seen is not None:
                        target, last_seen = seen, self._clock()
                        if step.drive and seen.distance < KEEP and not too_close:
                            too_close = True  # they stopped or came back: this step ends, not the follow
                            await self._stop_move()
                            continue
                reason = self._ending(snapshot, deadline, last_seen)
                if reason:
                    await self._stop_move()
                    break
            try:
                result = await task
            except Exception:  # noqa: BLE001 - a refused move (sonar guard, resting): the follow ends
                return reason or self._ending(snapshot, deadline, last_seen) or "refused", target, last_seen, snapshot
        finally:
            self._moving = None
        reason = reason or self._ending(snapshot, deadline, last_seen)
        if reason:
            return reason, target, last_seen, snapshot
        completed = not (isinstance(result, dict) and result.get("completed", True) is False)
        if not completed and not too_close:
            try:  # cut short by whom? A /stop from another client shows in the bridge's count
                snapshot = await self.robot.read_sensors()
            except Exception:  # noqa: BLE001
                pass
            reason = self._ending(snapshot, deadline, last_seen) if snapshot is not None else None
            return reason or "interrupted", target, last_seen, snapshot  # an obstacle, collision protection: no retry
        return {"driven": step.drive if completed else 0.0}, target, last_seen, snapshot
