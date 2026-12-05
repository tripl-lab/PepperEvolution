"""
Tests for the search routine (src/ai/search.py, #39): audio direction, then body and head turned together, then the
camera, then sweep on.
"""

import math
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.ai.glance import CLEAR, LIKELY, ROUGH
from src.ai.search import AROUND, MAX_STOPS, SIDE, PersonSearch, search_stops, seen_near
from src.world.frames import clock_bearing, wrap_deg
from src.world.model import WorldModel


class TestSearchStops:
    def test_a_clear_voice_is_faced_with_the_body_first(self):
        stops = search_stops(150.0, CLEAR)
        assert stops[0] == (150.0, 0.0)  # body turned, head straight: aligned
        assert stops[1:3] == [(150.0, SIDE), (150.0, -SIDE)]

    def test_a_voice_almost_ahead_needs_no_body_turn(self):
        assert search_stops(10.0, LIKELY)[0] == (0.0, 0.0)

    def test_one_full_circle_at_most(self):
        for bearing, tier in ((150.0, CLEAR), (None, None), (-60.0, ROUGH), (-20.0, LIKELY)):
            stops = search_stops(bearing, tier)
            assert len(stops) == MAX_STOPS
            bodies = sorted({round(wrap_deg(b - stops[0][0]), 3) for b, _ in stops})
            assert bodies == sorted(round(wrap_deg(x), 3) for x in (0.0, AROUND, -AROUND))

    def test_a_rough_voice_only_decides_which_way_to_sweep(self):
        stops = search_stops(-60.0, ROUGH)
        assert stops[0] == (0.0, 0.0)  # no turn towards a rough reading
        assert stops[1] == (0.0, -SIDE) and stops[3][0] == -AROUND  # but its side first

    def test_every_direction_is_covered(self):
        """Head ±40° at body headings 120° apart, with a camera about 55° wide: no gap round the circle."""
        stops = search_stops(None, None)
        for target in range(-180, 180, 5):
            assert any(abs(wrap_deg(body + head - target)) <= 27.5 + 1e-6 for body, head in stops), target


class TestHelpers:
    def test_clock_bearing(self):
        assert clock_bearing(12) == 0 and clock_bearing(3) == -90 and clock_bearing(9) == 90
        assert clock_bearing(6) == 180 and clock_bearing(10) == 60

    def test_seen_near(self):
        assert seen_near([5.0, None, 70.0], 0.0) == 5.0
        assert seen_near([50.0], 0.0) is None
        assert seen_near([], 40.0) is None


class FakeRobot:
    """Turns move the pose; the people detector reports whoever is within the camera's view at each look."""

    def __init__(self, world: WorldModel, person_heading_deg=None, clock=None):
        self.world = world
        self.person = person_heading_deg  # absolute direction of the one person in the room, or None
        self.halted = False
        self.head = 0.0
        self.turns = []
        self.heads = []
        self.clock = clock

    async def turn(self, angle):
        self.turns.append(angle)
        p = self.world.pose
        self.world.pose = type(p)(p.x, p.y, p.theta + math.radians(angle), p.at, p.source)
        return {"completed": True}

    async def move_head(self, yaw, pitch, speed=0.2, wait=True):
        self.head = yaw
        self.heads.append((yaw, pitch))
        people = []
        if self.person is not None:
            bearing = wrap_deg(self.person - math.degrees(self.world.pose.theta))
            if abs(bearing - yaw) <= 27.5:
                people = [{"id": 1, "yaw": bearing, "distance": 1.5}]
        self.world.handle_people(len(people), people)
        return {"yaw": yaw}


def make_search(world, robot, stop=lambda: False):
    async def pause():
        return True

    resumed = AsyncMock()
    s = PersonSearch(robot, world, pause, resumed, stop, pitch=lambda: -5.0)
    s.hold = 0.0
    s.resumed = resumed
    return s


class TestPersonSearch:
    async def test_finds_someone_behind_from_a_clear_voice_in_one_turn(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=170.0)
        world.last_voice = {"heading": math.radians(160.0), "tier": CLEAR, "at": world.now()}
        report = await make_search(world, robot).run()
        assert report["found"] is True
        assert robot.turns == [160.0]  # one turn towards the voice; 10° off is close enough to see and face
        assert all(pitch == -5.0 for _, pitch in robot.heads)
        assert report["stops_looked"] == 1

    async def test_sweeps_on_when_the_voice_was_off(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=-100.0)
        world.last_voice = {"heading": math.radians(90.0), "tier": CLEAR, "at": world.now()}
        report = await make_search(world, robot).run()
        assert report["found"] is True and "o'clock" in report["seen"]
        assert robot.turns[0] == 90.0 and len(robot.turns) >= 2

    async def test_nobody_anywhere_faces_the_voice_again_and_never_drives(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=None)
        world.last_voice = {"heading": math.radians(60.0), "tier": LIKELY, "at": world.now()}
        search = make_search(world, robot)
        report = await search.run()
        assert report["found"] is False and report["stops_looked"] == MAX_STOPS
        assert abs(wrap_deg(math.degrees(world.pose.theta)) - 60.0) < 1e-6  # back towards the voice
        assert "Do not drive" in report["note"]
        search.resumed.assert_awaited_once()  # face tracking back on

    async def test_a_given_clock_direction_wins(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=-90.0)
        world.last_voice = {"heading": math.radians(90.0), "tier": CLEAR, "at": world.now()}
        report = await make_search(world, robot).run(clock_bearing(3))
        assert robot.turns == [-90.0] and report["found"]

    async def test_an_old_voice_is_not_used(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=None)
        world.last_voice = {"heading": math.radians(90.0), "tier": CLEAR, "at": world.now() - 600}
        search = make_search(world, robot)
        assert search.voice() == (None, None)

    async def test_stop_ends_it(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=None)
        world.last_voice = {"heading": math.radians(90.0), "tier": CLEAR, "at": world.now()}
        report = await make_search(world, robot, stop=lambda: True).run()
        assert report["found"] is False and robot.turns == [] and "stop" in report["note"]

    async def test_a_report_from_before_the_turn_turns_with_pepper(self):
        world = WorldModel()
        robot = FakeRobot(world, person_heading_deg=None)
        world.handle_people(1, [{"id": 7, "yaw": 0.0, "distance": 2.0}])  # someone ahead before the turn
        robot.move_head = AsyncMock(return_value={})  # no new report after it: the bridge reports only on change
        world.last_voice = {"heading": math.radians(120.0), "tier": CLEAR, "at": world.now()}
        report = await make_search(world, robot).run()
        # the person is still "in view" by the last report, but 120° away now: not where the head looks; the sweep
        # finds them again when the body comes round to them
        assert report["found"] is True and robot.turns[0] == 120.0 and len(robot.turns) >= 2


class TestTool:
    @pytest.fixture
    def executor(self):
        from src.ai.tool_executor import ToolExecutor

        ex = ToolExecutor(MagicMock(), world=WorldModel())
        ex.searcher = MagicMock()
        ex.searcher.run = AsyncMock(return_value={"found": True})
        return ex

    async def test_clock_and_yaw(self, executor):
        await executor.execute("find_person", {"clock": 3})
        assert executor.searcher.run.await_args.args[0] == -90
        await executor.execute("find_person", {"yaw": 200})
        assert executor.searcher.run.await_args.args[0] == -160
        await executor.execute("find_person", {})
        assert executor.searcher.run.await_args.args[0] is None
        assert not (await executor.execute("find_person", {"clock": 13})).ok

    async def test_off_without_a_searcher(self, executor):
        executor.searcher = None
        assert not (await executor.execute("find_person", {})).ok


class TestManager:
    def test_switch_adds_the_tool_and_its_instructions(self, mock_robot, mock_ai_provider):
        from src.ai.manager import AIManager

        m = AIManager(mock_robot, mock_ai_provider, world=WorldModel())
        assert "find_person" not in [t["name"] for t in m.tools]
        m.use_search()
        assert "find_person" in [t["name"] for t in m.tools] and "Finding people" in m.system_prompt
        assert m.executor.searcher is not None
