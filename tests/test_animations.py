"""
Tests for the animation library (src/ai/animations.py, #40). The box files here are made up for the test; nothing
from Choregraphe's library is copied into the repository.
"""

import math
import os
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.ai.animations import FIRST_KEY, AnimationLibrary, installed_category, load_timelines, parse_timeline

BOX = """<?xml version="1.0" encoding="UTF-8" ?>
<ChoregrapheBox xar_version="3">
    <Box name="root" id="1" x="0" y="0">
        <Timeline enable="1" fps="25" start_frame="1" end_frame="-1" size="{size}">
            <ActuatorList model="">
                <ActuatorCurve name="value" actuator="LShoulderPitch" recordable="1" mute="0" unit="0">
                    <Key frame="{first}" value="90" />
                    <Key frame="{last}" value="0" />
                </ActuatorCurve>
                <ActuatorCurve name="value" actuator="LHand" recordable="1" mute="0" unit="1">
                    <Key frame="{first}" value="0.2" />
                    <Key frame="{last}" value="0.9" />
                </ActuatorCurve>
                <ActuatorCurve name="value" actuator="HeadYaw" recordable="1" mute="1" unit="0">
                    <Key frame="{first}" value="30" />
                </ActuatorCurve>
            </ActuatorList>
        </Timeline>
        <Box name="Move To" id="2" x="0" y="0">
            <Timeline enable="1" fps="25" start_frame="1" end_frame="-1" size="10">
                <ActuatorList model="">
                    <ActuatorCurve name="value" actuator="RShoulderPitch" recordable="1" mute="0" unit="0">
                        <Key frame="5" value="10" />
                    </ActuatorCurve>
                </ActuatorList>
            </Timeline>
        </Box>
    </Box>
</ChoregrapheBox>
"""


def write_box(root, parts, first=25, last=400):
    folder = os.path.join(root, *parts)
    os.makedirs(folder)
    with open(os.path.join(folder, "box.xar"), "w") as fh:
        fh.write(BOX.format(size=last, first=first, last=last))


@pytest.fixture
def library_root(tmp_path):
    root = str(tmp_path)
    write_box(root, ["Animation", "Entertainment", "Dances", "Pepper", "Disco"])
    write_box(root, ["Animation", "Entertainment", "Dances", "NAO", "Disco"])  # NAO's: left out
    write_box(root, ["Animation", "Dialog animations", "Affirmation", "Pepper", "SlowBowWithArms_01"], 1, 40)
    return root


class TestTimelines:
    def test_reads_pepper_boxes_only(self, library_root):
        timelines = load_timelines(library_root)
        assert sorted(timelines) == ["Disco", "SlowBowWithArms_01"]
        assert timelines["Disco"].category == "dances"
        assert timelines["SlowBowWithArms_01"].category == "dialogue: affirmation"

    def test_the_box_own_joints_only_in_radians(self, library_root):
        disco = load_timelines(library_root)["Disco"]
        assert disco.names == ["LShoulderPitch", "LHand"]  # muted curve and the inner "Move To" box left out
        assert disco.times[0] == [1.0, 16.0] and disco.seconds == 16.0
        assert disco.angles[0] == [pytest.approx(math.pi / 2), 0.0] and disco.angles[1] == [0.2, 0.9]

    def test_an_early_first_key_is_delayed(self, library_root):
        bow = load_timelines(library_root)["SlowBowWithArms_01"]
        assert bow.times[0][0] == pytest.approx(FIRST_KEY)

    def test_no_library_no_timelines(self, tmp_path):
        assert load_timelines(str(tmp_path / "missing")) == {} and load_timelines(None) == {}

    def test_a_box_without_a_timeline(self, tmp_path):
        path = tmp_path / "box.xar"
        path.write_text('<ChoregrapheBox><Box name="root" id="1" x="0" y="0" /></ChoregrapheBox>')
        assert parse_timeline(str(path), "x") is None


class TestLibrary:
    @pytest.fixture
    def library(self, library_root):
        installed = ["animations/Stand/Gestures/Hey_1", "animations/Stand/Waiting/AirGuitar_1", "animations/Sit/X_1"]
        return AnimationLibrary(installed, load_timelines(library_root))

    def test_categories_and_favourites(self, library):
        listing = library.browse()
        assert listing["categories"]["dances"] == 1 and listing["categories"]["gestures"] == 1
        assert listing["favourites"] == ["timeline/Disco"]
        assert installed_category("animations/Sit/X_1") == "other (sit)"

    def test_browse_by_category_and_words(self, library):
        assert [a["name"] for a in library.browse("dances")["animations"]] == ["timeline/Disco"]
        assert [a["name"] for a in library.browse(query="guitar")["animations"]] == [
            "animations/Stand/Waiting/AirGuitar_1"
        ]
        assert library.browse("affirmation")["animations"][0]["what"] == "slow bow with arms"

    def test_find(self, library):
        assert library.find("timeline/disco")[0].name == "Disco"
        assert library.find("Hey_1")[0] == "animations/Stand/Gestures/Hey_1"
        missing, error = library.find("Dsico")
        assert missing is None and "timeline/Disco" in error

    def test_long_ones_need_room(self, library):
        assert library.needs_room(library.find("Disco")[0])
        assert not library.needs_room(library.find("SlowBowWithArms_01")[0])


class TestTool:
    @pytest.fixture
    def executor(self, library_root):
        from src.ai.tool_executor import ToolExecutor
        from src.world.model import WorldModel

        robot = MagicMock()
        robot.play_timeline = AsyncMock(return_value={"completed": True})
        robot.play_animation = AsyncMock(return_value={})
        robot.animations = []
        robot.state = MagicMock(posture="Stand")
        robot.refresh_state = AsyncMock()
        ex = ToolExecutor(robot, world=WorldModel())
        ex.library = AnimationLibrary(["animations/Stand/Gestures/Hey_1"], load_timelines(library_root))
        return ex

    async def test_plays_a_timeline(self, executor):
        outcome = await executor.execute("play_animation", {"name": "timeline/Disco"})
        assert outcome.ok and executor.robot.play_timeline.await_args.args[0] == ["LShoulderPitch", "LHand"]

    async def test_plays_an_installed_one(self, executor):
        assert (await executor.execute("play_animation", {"name": "Hey_1"})).ok
        executor.robot.play_animation.assert_awaited_once_with("animations/Stand/Gestures/Hey_1")

    async def test_a_long_one_needs_nobody_close(self, executor):
        executor.world.update_people(1, [{"id": 1, "distance": 0.6, "yaw": 0.0}])
        outcome = await executor.execute("play_animation", {"name": "Disco"})
        assert not outcome.ok and "step back" in outcome.data["error"]
        executor.robot.play_timeline.assert_not_awaited()
        assert (await executor.execute("play_animation", {"name": "SlowBowWithArms_01"})).ok  # short: fine

    async def test_a_long_one_needs_standing(self, executor):
        executor.robot.state.posture = "Crouch"
        outcome = await executor.execute("play_animation", {"name": "Disco"})
        assert not outcome.ok and "standing" in outcome.data["error"]

    async def test_unknown_posture_is_not_refused(self, executor):
        for posture in ("unknown", "Unknown", "StandInit"):
            executor.robot.state.posture = posture
            assert (await executor.execute("play_animation", {"name": "Disco"})).ok, posture
        executor.robot.refresh_state.assert_awaited()  # the posture is fresh, not from the 10 s loop

    async def test_every_advertised_gesture_still_plays(self, executor):
        from src.ai.tools import KNOWN_ANIMATIONS

        for name in KNOWN_ANIMATIONS:  # the library's installed list is short here; the fixed list still resolves
            outcome = await executor.execute("play_animation", {"name": name})
            assert outcome.ok, name

    async def test_stopped_early(self, executor):
        executor.robot.play_timeline = AsyncMock(return_value={"completed": False})
        assert not (await executor.execute("play_animation", {"name": "SlowBowWithArms_01"})).ok

    async def test_browse(self, executor):
        outcome = await executor.execute("browse_animations", {"category": "dances"})
        assert outcome.ok and outcome.data["animations"][0]["name"] == "timeline/Disco"


class TestManager:
    def test_switch_replaces_play_animation_and_adds_browse(self, mock_robot, mock_ai_provider, library_root):
        from src.ai.manager import AIManager

        m = AIManager(mock_robot, mock_ai_provider)
        m.use_animation_library(AnimationLibrary([], load_timelines(library_root)))
        names = [t["name"] for t in m.tools]
        assert names.count("play_animation") == 1 and "browse_animations" in names
        play = next(t for t in m.tools if t["name"] == "play_animation")
        assert "timeline/Disco" in play["description"] and "Animations" in m.system_prompt
