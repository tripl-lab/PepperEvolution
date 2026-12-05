"""
The animation library for the mind (#40).

On 2026-12-04, "go ahead and dance" produced a 2-3 s gesture: the mind knew only a short list of gestures. Two
libraries were unused:

- the robot's installed animations (``animations/...`` behaviours, 396 on our Pepper), listed by the bridge at
  start-up and saved with the session;
- Choregraphe's box library: 99 Pepper keyframe timelines (dances, animals, music, sports, moods, dialogue gestures).
  They are Choregraphe's, so they are read from the local Choregraphe install at runtime (``CHOREGRAPHE_LIBRARY``)
  and never copied into this repository. Only each box's own joint timeline is played, through the bridge
  (``/motion/timeline``): never the boxes inside it, so no base moves (Saxophone, Football and Tai Chi Chuan have
  "Move To" boxes), no sounds and no LEDs.

``AnimationLibrary`` browses both by category and finds a name the mind asks for. Names and categories come from the
paths; nothing here invents what an animation looks like.
"""

import difflib
import math
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

DEFAULT_LIBRARY = "~/.local/opt/pepper-sim/choregraphe-suite-2.5.10.7-linux64/share/choregraphe/libraries/box"
TIMELINE_PREFIX = "timeline/"
FIRST_KEY = 0.6  # seconds: a timeline whose first key comes sooner is delayed, so no joint jumps to it
LONG = 5.0  # seconds: longer showpieces need room (``AnimationLibrary.needs_room``)
HAND = "Hand"  # LHand and RHand keys are 0 (closed) to 1 (open), not degrees

# Shown in the prompt and first in a browse: the dances and showpieces, as named in Choregraphe's library
FAVOURITES = (
    "Disco",
    "Headbang",
    "Tai Chi Chuan",
    "Guitar",
    "Saxophone",
    "Elephant",
    "Gorilla",
    "Mouse",
    "Golf",
    "Football",
    "Mystical",
    "TakePicture",
    "Vacuum",
)


@dataclass
class Timeline:
    """One Choregraphe box's joint timeline: per joint, times (s) and angles (radians; hands 0-1)."""

    name: str
    category: str
    seconds: float
    names: List[str] = field(default_factory=list)
    times: List[List[float]] = field(default_factory=list)
    angles: List[List[float]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return TIMELINE_PREFIX + self.name


def _words(name: str) -> str:
    """'StrongNodArmsUpAndDown_LeanLeft_01' -> 'strong nod arms up and down, lean left'."""
    name = re.sub(r"_?0*\d+$", "", name)
    parts = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", p).lower() for p in name.split("_") if p]
    return ", ".join(parts)


def _timeline_category(parts: List[str]) -> str:
    """Path parts between 'Animation' and 'Pepper': ['Entertainment', 'Dances'] -> 'dances';
    ['Dialog animations', 'Affirmation'] -> 'dialogue: affirmation'; ['Moods', 'Positive'] -> 'moods: positive'."""
    parts = [p for p in parts if p not in ("Animation",)]
    if parts and parts[0] == "Entertainment":
        return parts[1].lower() if len(parts) > 1 else "entertainment"
    if parts and parts[0] == "Dialog animations":
        return "dialogue: " + (parts[1].lower() if len(parts) > 1 else "other")
    return ": ".join(p.lower() for p in parts) or "other"


def parse_timeline(path: str, category: str) -> Optional[Timeline]:
    """The box's own joint timeline (not those of boxes inside it), or None if it has none."""
    root = ET.parse(path).getroot()
    box = root.find("Box")
    tl = box.find("Timeline") if box is not None else None
    if tl is None or tl.find("ActuatorList") is None:
        return None
    fps = float(tl.get("fps") or 25)
    names, times, angles = [], [], []
    for curve in tl.iter("ActuatorCurve"):
        if curve.get("mute") == "1":
            continue
        keys = sorted((int(k.get("frame")), float(k.get("value"))) for k in curve.findall("Key"))
        if not keys:
            continue
        joint = curve.get("actuator")
        hand = joint.endswith(HAND) or curve.get("unit") == "1"
        names.append(joint)
        times.append([frame / fps for frame, _ in keys])
        angles.append([value if hand else math.radians(value) for _, value in keys])
    if not names:
        return None
    first = min(t[0] for t in times)
    if first < FIRST_KEY:
        times = [[t + FIRST_KEY - first for t in joint] for joint in times]
    name = os.path.basename(os.path.dirname(path))
    seconds = round(max(t[-1] for t in times), 1)
    return Timeline(name=name, category=category, seconds=seconds, names=names, times=times, angles=angles)


def load_timelines(root: Optional[str]) -> Dict[str, Timeline]:
    """Every Pepper timeline under a Choregraphe box library (``.../libraries/box``), by name; {} if absent."""
    if not root:
        return {}
    root = os.path.expanduser(root)
    found: Dict[str, Timeline] = {}
    if not os.path.isdir(root):
        return found
    for folder, _, files in os.walk(root):
        if "box.xar" not in files:
            continue
        parts = os.path.relpath(folder, root).split(os.sep)
        if len(parts) < 2 or parts[-2] != "Pepper":
            continue  # NAO's boxes, and boxes that are not animations
        try:
            timeline = parse_timeline(os.path.join(folder, "box.xar"), _timeline_category(parts[:-2]))
        except (ET.ParseError, OSError, ValueError):
            continue
        if timeline is not None:
            found[timeline.name] = timeline
    return found


def installed_category(path: str) -> str:
    """'animations/Stand/Emotions/Positive/Happy_4' -> 'emotions: positive'; 'animations/Stand/Gestures/Hey_1' ->
    'gestures'. Animations for sitting or other postures are marked so."""
    parts = path.split("/")[1:-1]
    posture = parts[0] if parts else ""
    rest = [p.lower() for p in parts[1:]]
    category = ": ".join(rest) or "other"
    return category if posture == "Stand" else f"{category} ({posture.lower() or 'other'})"


class AnimationLibrary:
    """Both libraries, browsable by category, for the mind's ``browse_animations`` and ``play_animation``."""

    def __init__(self, installed: List[str], timelines: Dict[str, Timeline]):
        self.installed = sorted(installed)
        self.timelines = timelines

    def entries(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for name in sorted(self.timelines, key=lambda n: (n not in FAVOURITES, n)):
            t = self.timelines[name]
            out.append({"name": t.key, "category": t.category, "seconds": t.seconds, "what": _words(t.name)})
        for path in self.installed:
            out.append({"name": path, "category": installed_category(path), "what": _words(path.rsplit("/", 1)[-1])})
        return out

    def categories(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for entry in self.entries():
            counts[entry["category"]] = counts.get(entry["category"], 0) + 1
        return dict(sorted(counts.items()))

    def browse(self, category: Optional[str] = None, query: Optional[str] = None, limit: int = 40) -> Dict[str, Any]:
        """Without arguments, the categories and their sizes; with a category or words, the matching animations."""
        if not category and not query:
            return {"categories": self.categories(), "favourites": self.favourites()}
        entries = self.entries()
        if category:
            wanted = category.lower().strip()
            entries = [e for e in entries if wanted in e["category"]]
        if query:
            words = query.lower().split()
            entries = [e for e in entries if all(w in (e["name"] + " " + e["what"]).lower() for w in words)]
        return {"animations": entries[:limit], "more": max(0, len(entries) - limit)}

    def favourites(self) -> List[str]:
        return [self.timelines[n].key for n in FAVOURITES if n in self.timelines]

    def find(self, requested: str) -> Tuple[Optional[Any], Optional[str]]:
        """(Timeline or installed path, None), or (None, an error with suggestions)."""
        requested = requested.strip()
        if not requested:
            return None, "name is required"
        bare = requested[len(TIMELINE_PREFIX) :] if requested.startswith(TIMELINE_PREFIX) else requested
        for name, timeline in self.timelines.items():
            if name.lower() == bare.lower():
                return timeline, None
        lowered = requested.lower()
        for path in self.installed:
            if path.lower() == lowered or path.lower().endswith("/" + lowered):
                return path, None
        names = [t.key for t in self.timelines.values()] + self.installed
        tails = {n.rsplit("/", 1)[-1].lower(): n for n in names}
        close = difflib.get_close_matches(bare.lower(), list(tails), n=3, cutoff=0.6)
        hint = f" Did you mean: {', '.join(tails[c] for c in close)}?" if close else ""
        return None, f"No animation called {requested!r}.{hint} browse_animations lists them."

    @staticmethod
    def needs_room(timeline: Timeline) -> bool:
        """Long showpieces sweep the arms and bend at the hip: they need nobody within reach."""
        return timeline.seconds > LONG
