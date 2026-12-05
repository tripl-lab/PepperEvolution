"""
Looking for someone (#39): one routine instead of the mind improvising turns.

On 2026-12-04 the mind, asked to face or find someone, turned a little, looked, turned again (30°, then 60°, then
90° for someone 180° away behind it), and the head ran ahead of the body during searches. The tester's direction:
take the audio direction, turn with head and body aligned, confirm with the camera, and keep going if nobody is
there. That is this routine; the mind calls it as one tool (``find_person``) and gets back what was seen.

- ``search_stops()`` is pure: where the body and head point at each stop, so it can be replayed on recorded
  sessions. Body headings are relative to where the body pointed when the search began.
- ``PersonSearch`` runs it on the robot: face tracking paused, head straight while the body turns (head and body
  aligned), a hold at each stop for the camera and people detector, stop at the first person near where the head
  points, then the body turns to face them. It never drives; coming closer stays the mind's call, after a sighting.

How far to trust the voice direction (``glance.voice_tier``): CLEAR and LIKELY directions are turned to first;
a ROUGH one (median 72° off on 2026-12-04) only decides which way the sweep goes first.
"""

import asyncio
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from ..world.frames import clock_hour, wrap_deg
from .glance import CLEAR, LIKELY, ROUGH

ALIGN = 15.0  # degrees: a direction closer than this to where the body points needs no body turn
SIDE = 40.0  # degrees: head either side of the body at each body heading; the camera sees about 55° across, so
# head 0 and ±40 cover about ±67°, and body headings 120° apart join up into a full circle
AROUND = 120.0  # degrees between body headings when sweeping on
HOLD = 1.6  # seconds at each stop: the stream sends about one frame a second while someone is in view
SEEN_WITHIN = 30.0  # degrees: someone this close to where the head points counts as found there
VOICE_FRESH = 60.0  # seconds: an older voice reading no longer says where the speaker is
MAX_STOPS = 9  # one circle at most


def search_stops(bearing: Optional[float], tier: Optional[str]) -> List[Tuple[float, float]]:
    """(body heading, head yaw) for each stop, degrees, left positive; body headings relative to the start.

    With a CLEAR or LIKELY direction: face it with the body (head straight), then look to either side of it, then
    sweep on round the rest of the circle. Without one, or with a ROUGH one: look ahead and to either side, then
    sweep on, starting on the side the rough reading points to."""
    trusted = bearing is not None and tier in (CLEAR, LIKELY)
    if trusted:
        first = float(bearing) if abs(float(bearing)) >= ALIGN else 0.0  # type: ignore[arg-type]
        lean = 1.0 if (bearing or 0.0) >= 0 else -1.0
    else:
        first = 0.0
        lean = -1.0 if (bearing is not None and tier == ROUGH and bearing < 0) else 1.0
    stops: List[Tuple[float, float]] = []
    for body in (first, first + lean * AROUND, first - lean * AROUND):
        body = round(wrap_deg(body), 1)
        # look towards the voice's side first at the first heading; on later ones, towards the unsearched side
        for head in (0.0, lean * SIDE, -lean * SIDE):
            stops.append((body, head))
    return stops[:MAX_STOPS]


def seen_near(people_yaws: Sequence[Optional[float]], head_yaw: float) -> Optional[float]:
    """The body-frame yaw of the person nearest to where the head points, if anyone is within SEEN_WITHIN."""
    near = [float(y) for y in people_yaws if y is not None and abs(float(y) - head_yaw) <= SEEN_WITHIN]
    return min(near, key=lambda y: abs(y - head_yaw)) if near else None


def where_words(bearing: float, distance: Optional[float]) -> str:
    """'your 2 o'clock, about 1.5 m away' (body frame)."""
    away = f", about {distance:.1f} m away" if distance is not None else ""
    return f"your {clock_hour(bearing)} o'clock{away}"


class PersonSearch:
    """Runs a search on the robot (see the module docstring). Built by the AIManager when ``PERSON_SEARCH`` is on."""

    def __init__(
        self,
        robot: Any,
        world: Any,
        pause_tracking: Callable[[], Awaitable[bool]],
        resume_tracking: Callable[[], Awaitable[None]],
        should_stop: Callable[[], bool],
        pitch: Callable[[], float],
        faces_seen: Optional[Callable[[float], List[Optional[float]]]] = None,
        clock: Callable[[], float] = time.monotonic,
        event: Optional[Callable[..., None]] = None,
    ):
        self.robot = robot
        self.world = world
        self.pause_tracking = pause_tracking  # True when tracking was on and is now paused
        self.resume_tracking = resume_tracking
        self.should_stop = should_stop  # "stop" was said, or the robot is halted
        self.pitch = pitch  # head pitch to look at: suits the people around (sitting or standing)
        self.faces_seen = faces_seen
        self._clock = clock
        self._event = event or (lambda kind, **data: None)
        self.hold = HOLD

    def voice(self) -> Tuple[Optional[float], Optional[str]]:
        """The latest voice reading as a body-frame bearing now (the body may have turned since), and its tier."""
        reading = getattr(self.world, "last_voice", None)
        if not reading or self._clock() - reading["at"] > VOICE_FRESH:
            return None, None
        return round(self.world.pose.bearing_of(reading["heading"]), 1), reading["tier"]

    def _in_view(self, since: float) -> List[Tuple[float, Optional[float]]]:
        """(body-frame bearing, distance) of the people and faces seen at this stop. People come from the tracks,
        which are kept in the odometry frame: the bridge reports people only on change, so a person still in view
        after a turn keeps a report from before it, and only the track turns with Pepper."""
        pose = self.world.pose
        seen: List[Tuple[float, Optional[float]]] = []
        for track in self.world.tracker.present():
            if getattr(track, "heard_only", False):
                continue
            bearing = track.bearing(pose)
            if bearing is not None:
                seen.append((bearing, track.distance_from(pose)))
        if self.faces_seen is not None:
            seen += [(float(b), None) for b in self.faces_seen(since) if b is not None]
        return seen

    async def run(self, bearing: Optional[float] = None, tier: Optional[str] = None) -> Dict[str, Any]:
        """Search, starting from ``bearing`` (body frame now) or the latest voice; returns what the mind is told."""
        given = bearing is not None
        if not given:
            bearing, tier = self.voice()
        elif tier is None:
            tier = CLEAR  # a direction the person or the mind gave: turn to it
        stops = search_stops(bearing, tier)
        pitch = self.pitch()
        self._event("search_start", bearing=bearing, tier=tier, stops=len(stops))
        body = 0.0  # where the body points, relative to the start
        looked = 0
        found: Optional[float] = None
        distance: Optional[float] = None
        stopped = ""
        paused = await self.pause_tracking()
        try:
            for heading, head in stops:
                if self.should_stop():
                    stopped = "stop"
                    break
                turn = round(wrap_deg(heading - body), 1)
                if abs(turn) >= 1.0:
                    await self.robot.move_head(0.0, pitch, speed=0.2, wait=False)  # head with the body, not ahead
                    result = await self.robot.turn(turn)
                    if isinstance(result, dict) and result.get("completed", True) is False:
                        stopped = "turn_interrupted"
                        break
                    body = heading
                await self.robot.move_head(head, pitch, speed=0.2, wait=True)
                since = self._clock()
                await asyncio.sleep(self.hold)
                looked += 1
                seen = self._in_view(since)
                found = seen_near([b for b, _ in seen], head)
                if found is not None:
                    distance = next((d for b, d in seen if b == found), None)
                    break
            turned = body
            if found is not None and not self.should_stop():
                await self.robot.move_head(0.0, pitch, speed=0.2, wait=False)
                if abs(found) >= ALIGN:  # face them with the body, head straight: head and body aligned
                    result = await self.robot.turn(round(found, 1))
                    if not (isinstance(result, dict) and result.get("completed", True) is False):
                        turned = body + found
            elif found is None and not stopped and bearing is not None and tier in (CLEAR, LIKELY):
                back = round(wrap_deg(stops[0][0] - body), 1)  # nobody: face the voice's direction again
                await self.robot.move_head(0.0, pitch, speed=0.2, wait=False)
                if abs(back) >= 1.0:
                    await self.robot.turn(back)
                turned = stops[0][0]
            elif not stopped:
                await self.robot.move_head(0.0, pitch, speed=0.2, wait=False)
        finally:
            if paused and not getattr(self.robot, "halted", False):
                await self.resume_tracking()
        turned = round(wrap_deg(turned), 1)
        self._event("search", found=found is not None, looked=looked, turned=turned, stopped=stopped or None)
        return self._report(found, distance, looked, turned, stopped, bearing, tier, given)

    def _report(
        self,
        found: Optional[float],
        distance: Optional[float],
        looked: int,
        turned: float,
        stopped: str,
        bearing: Optional[float],
        tier: Optional[str],
        given: bool,
    ) -> Dict[str, Any]:
        data: Dict[str, Any] = {"found": found is not None, "stops_looked": looked, "body_turned": turned}
        if stopped == "stop":
            data["note"] = "You stopped searching because you were told to stop."
            return data
        if stopped == "turn_interrupted":
            data["note"] = "A turn was interrupted (an obstacle, collision protection or a stop); nobody was found yet."
            return data
        if bearing is None:
            start = "You had no direction to start from, so you looked around"
        elif given:
            start = "You turned the way you were told and looked"
        elif tier in (CLEAR, LIKELY):
            start = "You turned towards the voice and looked"
        else:
            start = "The voice's direction was too rough to turn to, so you looked around"
        if found is not None:
            data["seen"] = "straight ahead of you (12 o'clock)" if abs(found) < ALIGN else where_words(found, distance)
            data["note"] = (
                f"{start}, and saw someone; you now face them. Take a photo if you need to be sure it is the person "
                "you were looking for before you drive towards them."
            )
        else:
            data["note"] = (
                f"{start} all round and saw nobody. Do not drive anywhere: ask them to say something or wave, and "
                "search again."
            )
            if bearing is not None and tier in (CLEAR, LIKELY):
                data["note"] += " Your body faces the voice's direction again."
        return data
