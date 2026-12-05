"""
Sitting or standing, and where to point the head (#39).

On 2026-12-04, at tables of seated students, the resting head pitch (18° up) suited standing people: the camera
"mostly saw the ceiling lights", at most two people were in view at once, and the count flickered. NAOqi's people
reports give each person's distance and the head pitch that would face them, so their face height follows:
``CAMERA_HEIGHT - distance * tan(pitch)``. Over eight recorded sessions those heights fell in two groups, about
1.05-1.25 m (seated) and 1.5-1.7 m (standing); SEATED_BELOW splits them.

Pure functions; the world model keeps the recent heights (``WorldModel.look_pitch``).
"""

import math
import statistics
from typing import Iterable, Optional

CAMERA_HEIGHT = 1.12  # metres: Pepper's forehead camera with the head level
SEATED_BELOW = 1.40  # metres: a face lower than this is someone sitting (or a child)
LOOK_DISTANCE = 2.0  # metres: the head is pitched for faces this far away
DEFAULT_PITCH = -12.0  # degrees (down positive): with a camera about 44° tall this sees standing faces from about
# 1 m and seated ones from about 1 m to across the room; the old -18° missed seated people
PITCH_RANGE = (-20.0, 0.0)  # degrees: never further up than standing faces close by, never down at the floor
MIN_HEIGHTS = 3  # face heights needed before they decide the pitch


def face_height(distance: Optional[float], pitch: Optional[float]) -> Optional[float]:
    """Height of a face (metres) from its distance and the head pitch facing it (degrees, down positive)."""
    if distance is None or pitch is None or distance <= 0:
        return None
    return CAMERA_HEIGHT - float(distance) * math.tan(math.radians(float(pitch)))


def posture(distance: Optional[float], pitch: Optional[float]) -> Optional[str]:
    """'sitting' or 'standing', or None without a distance and pitch."""
    height = face_height(distance, pitch)
    if height is None:
        return None
    return "sitting" if height < SEATED_BELOW else "standing"


def look_pitch(heights: Iterable[float]) -> float:
    """The head pitch (degrees, down positive) that looks at the typical face height of the people seen lately."""
    heights = [h for h in heights if h is not None]
    if len(heights) < MIN_HEIGHTS:
        return DEFAULT_PITCH
    typical = statistics.median(heights)
    pitch = math.degrees(math.atan2(CAMERA_HEIGHT - typical, LOOK_DISTANCE))
    return round(max(PITCH_RANGE[0], min(PITCH_RANGE[1], pitch)), 1)
