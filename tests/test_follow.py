"""
Tests for follow me (src/ai/follow.py, #18): the step planner, the explicit-request gate, and every stop condition
of the routine against a simulated robot and person (docs/SAFETY.md, "Follow me").
"""

import asyncio
import math
import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.ai.follow import (
    KEEP,
    MAX_SPEED,
    STEP_MAX,
    TARGET,
    TURN_WITHIN,
    Follower,
    Sighting,
    explicit_request,
    match,
    pick_start,
    plan_step,
    sightings,
)
from src.pepper.bridge_client import BridgeError
from src.world.model import WorldModel


class TestPlanStep:
    def test_turns_to_face_them_first(self):
        assert plan_step(40.0, 2.0).turn == 40.0 and plan_step(40.0, 2.0).drive == 0
        assert plan_step(-TURN_WITHIN - 1, 2.0).turn < 0

    def test_drives_a_short_step_when_ahead_and_far(self):
        step = plan_step(5.0, 3.0)
        assert step.turn == 0 and step.drive == STEP_MAX

    def test_waits_when_close_enough(self):
        assert plan_step(0.0, TARGET + 0.05).idle
        assert plan_step(0.0, 0.5).idle  # closer than KEEP: never backwards, just wait

    def test_the_front_sonar_also_limits_the_drive(self):
        assert plan_step(0.0, 3.0, sonar_front=1.2).drive == pytest.approx(0.4)
        assert plan_step(0.0, 3.0, sonar_front=1.0).drive == pytest.approx(0.2)
        assert plan_step(0.0, 3.0, sonar_front=0.85).idle  # the person's legs, or a door frame: KEEP from it too

    def test_no_drive_ends_within_keep(self):
        for d in [x / 20 for x in range(0, 100)]:
            for sonar in (None, 0.3, 0.9, 1.3, 2.5):
                step = plan_step(0.0, d, sonar)
                assert step.drive >= 0
                if step.drive:
                    assert d - step.drive >= TARGET - 1e-9 >= KEEP
                    assert sonar is None or sonar - step.drive >= KEEP - 1e-9
                    assert step.drive <= STEP_MAX


class TestExplicitRequest:
    @pytest.mark.parametrize(
        "text",
        ["Follow me", "Pepper, can you follow me back into my office?", "come with me", "why don't you follow me"],
    )
    def test_asked(self, text):
        assert explicit_request("voice", text) and explicit_request("user", text)

    @pytest.mark.parametrize(
        "text", ["don't follow me", "stop following me", "I have a follow-up question", "what's next?", ""]
    )
    def test_not_asked(self, text):
        assert not explicit_request("voice", text)

    def test_never_from_an_event_greeting_or_initiative(self):
        assert not explicit_request("event", "[Sensor event] follow me")
        assert not explicit_request(None, "follow me")

    def test_the_hosts_notes_are_not_the_persons_words(self):
        assert not explicit_request("voice", "[Already started: follow me] what time is it?")


class TestSightings:
    def test_placed_in_the_odometry_frame(self):
        pose, people = sightings({"pose": [1.0, 0.0, math.pi / 2], "people": [{"yaw": 0.0, "distance": 2.0}]})
        assert people[0].point == pytest.approx((1.0, 2.0))

    def test_people_without_a_distance_are_left_out(self):
        assert sightings({"people": [{"yaw": 3.0, "distance": None}, {"distance": 1.0}]})[1] == []

    def test_start_with_the_nearest_in_front(self):
        people = [Sighting(0, 2.5, (2.5, 0)), Sighting(10, 1.2, (1.2, 0.2)), Sighting(120, 0.9, (-0.5, 0.8))]
        assert pick_start(people).distance == 1.2
        assert pick_start([Sighting(0, 3.5, (3.5, 0))]) is None

    def test_match_by_position_not_id(self):
        people = [Sighting(0, 2.0, (2.0, 0.0)), Sighting(30, 1.0, (0.87, 0.5))]
        assert match(people, (1.9, 0.1)).distance == 2.0
        assert match(people, (5.0, 5.0)) is None


class SimRobot:
    """A base that turns and drives (in small ticks, stoppable) and one person, as /sensors would report them."""

    TICK = 0.005

    def __init__(self, person=(1.6, 0.0)):
        self.x = self.y = self.theta = 0.0
        self.person = person  # odometry (x, y), or None when nobody is in view
        self.walk = (0.0, 0.0)  # person's velocity, m/s
        self.halted = False
        self.stops = 0  # host-side count (PepperRobot.stops)
        self.bridge_stops = 0  # the bridge's count (/sensors "stops")
        self.touch = {"head_front": False, "head_middle": False, "head_rear": False}
        self.bumpers = {"front_left": False, "front_right": False, "back": False}
        self.drives = []  # (distance, speed)
        self.turns = []
        self.closest = math.inf  # nearest the base ever came to the person
        self.moving = False
        self._stop = False
        self.complete = True  # False: the next move is cut short (collision protection)
        self.refuse = False  # True: the next drive is refused (the sonar guard)
        self.sonar_front = None  # a fixed front sonar reading (None: no reading)
        self._last = time.monotonic()

    def _advance(self):
        now = time.monotonic()
        dt, self._last = now - self._last, now
        if self.person is not None:
            self.person = (self.person[0] + self.walk[0] * dt, self.person[1] + self.walk[1] * dt)
            self.closest = min(self.closest, math.hypot(self.person[0] - self.x, self.person[1] - self.y))

    async def read_sensors(self):
        self._advance()
        people = []
        if self.person is not None:
            dx, dy = self.person[0] - self.x, self.person[1] - self.y
            yaw = math.degrees(math.atan2(dy, dx) - self.theta)
            yaw = (yaw + 180) % 360 - 180
            if abs(yaw) <= 60:
                people = [{"id": 9, "yaw": round(yaw, 1), "distance": round(math.hypot(dx, dy), 2)}]
        return {
            "pose": [self.x, self.y, self.theta],
            "people": people,
            "sonar": {"front": self.sonar_front, "back": None},
            "touch": dict(self.touch),
            "bumpers": dict(self.bumpers),
            "stops": self.bridge_stops,
        }

    async def move_head(self, yaw, pitch, speed=0.2, wait=True):
        return {}

    async def turn(self, angle):
        self.turns.append(angle)
        self.moving = True
        await asyncio.sleep(self.TICK * 4)
        self.theta += math.radians(angle)
        self.moving = False
        return {"completed": True}

    async def move_forward(self, distance, speed=0.3):
        if self.refuse:
            raise BridgeError("not moving: front sonar shows an obstacle at 0.40 m")
        self.drives.append((distance, speed))
        self._stop = False
        self.moving = True
        done = 0.0
        try:
            for _ in range(8):
                if self._stop or not self.complete:
                    return {"completed": False}
                await asyncio.sleep(self.TICK)
                part = distance / 8
                self.x += part * math.cos(self.theta)
                self.y += part * math.sin(self.theta)
                done += part
                self._advance()
            return {"completed": True}
        finally:
            self.moving = False

    async def stop(self):
        self.stops += 1
        self.bridge_stops += 1
        self._stop = True
        return {}


def make_follower(robot, stop=lambda: False):
    async def pause():
        return True

    resumed = AsyncMock()
    f = Follower(robot, pause, resumed, stop, pitch=lambda: -5.0)
    f.poll = 0.01
    f.lost_after = 0.15
    f.arrived_after = 0.15
    f.seconds_range = (0.0, 5.0)
    f.resumed = resumed
    return f


async def when(condition, timeout=2.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "condition never came true"
        await asyncio.sleep(0.002)


class TestFollower:
    async def test_follows_someone_walking_away_slowly_and_keeps_its_distance(self):
        robot = SimRobot(person=(1.3, 0.0))
        robot.walk = (1.5, 1.0)  # walks away (fast in simulated time), off to the left
        follower = make_follower(robot)
        task = asyncio.create_task(follower.run())
        await when(lambda: len(robot.drives) >= 3 and robot.turns)
        robot.walk = (0.0, 0.0)  # and stops
        report = await asyncio.wait_for(task, 5)
        assert report["followed"] and report["ended"] == "arrived" and report["metres_driven"] > 0
        assert robot.turns, "turned to keep facing them as they drifted"
        assert all(speed <= MAX_SPEED for _, speed in robot.drives) and MAX_SPEED <= 0.3
        assert all(0 < d <= STEP_MAX for d, _ in robot.drives)
        assert robot.closest >= KEEP
        follower.resumed.assert_awaited_once()  # face tracking back on

    async def test_nobody_in_front_does_not_start(self):
        robot = SimRobot(person=None)
        report = await make_follower(robot).run()
        assert report["followed"] is False and robot.drives == [] and robot.turns == []
        assert "cannot see anyone" in report["note"]

    async def test_someone_behind_or_far_does_not_start(self):
        robot = SimRobot(person=(4.0, 0.0))
        assert (await make_follower(robot).run())["followed"] is False

    async def test_halted_does_not_start(self):
        robot = SimRobot()
        robot.halted = True
        report = await make_follower(robot).run()
        assert report["followed"] is False and robot.drives == []

    async def test_stop_said_mid_drive_cuts_the_move(self):
        robot = SimRobot(person=(1.6, 0.0))
        robot.walk = (1.0, 0.0)
        said = []
        follower = make_follower(robot, stop=lambda: bool(said))
        task = asyncio.create_task(follower.run())
        await when(lambda: robot.moving and robot.drives)
        said.append("stop")  # the stop intent: the turn's abort
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "stop" and robot.stops >= 1  # the drive in flight was stopped

    async def test_robot_stop_while_waiting_ends_it(self):
        robot = SimRobot(person=(TARGET, 0.0))  # close enough: no move, Pepper waits
        follower = make_follower(robot)
        follower.arrived_after = 10.0
        task = asyncio.create_task(follower.run())
        await when(lambda: follower.running)
        await asyncio.sleep(0.03)
        robot.stops += 1  # PepperRobot.stop(): the web UI's stop button, the stop intent
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "stop" and robot.drives == []

    async def test_a_bridge_stop_from_another_client_ends_it(self):
        robot = SimRobot(person=(TARGET, 0.0))
        follower = make_follower(robot)
        follower.arrived_after = 10.0
        task = asyncio.create_task(follower.run())
        await when(lambda: follower.running)
        robot.bridge_stops += 1  # POST /stop to the bridge, not through this host
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "stop"

    async def test_a_bridge_stop_mid_drive_is_reported_as_a_stop(self):
        robot = SimRobot(person=(2.5, 0.0))
        follower = make_follower(robot)
        task = asyncio.create_task(follower.run())
        await when(lambda: robot.moving and robot.drives)
        robot.bridge_stops += 1  # POST /stop from the web UI: the drive returns cut short
        robot._stop = True
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "stop" and len(robot.drives) == 1

    async def test_its_own_stop_for_keeping_distance_is_not_a_stop(self):
        robot = SimRobot(person=(1.5, 0.0))
        follower = make_follower(robot)
        follower.arrived_after = 0.1
        task = asyncio.create_task(follower.run())
        await when(lambda: robot.moving and robot.drives)
        robot.person = (robot.x + 0.75, 0.0)  # they stepped back towards Pepper mid-drive
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "arrived" and robot.stops == 1  # the step was cut, the follow went on

    async def test_head_touch_in_the_sensors_ends_it(self):
        robot = SimRobot(person=(TARGET, 0.0))
        follower = make_follower(robot)
        follower.arrived_after = 10.0
        task = asyncio.create_task(follower.run())
        await when(lambda: follower.running)
        robot.touch["head_middle"] = True
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "head_touch" and "head" in report["note"]

    async def test_a_head_touch_event_cuts_a_drive_at_once(self):
        robot = SimRobot(person=(2.0, 0.0))
        robot.walk = (1.0, 0.0)
        follower = make_follower(robot)
        task = asyncio.create_task(follower.run())
        await when(lambda: robot.moving and robot.drives)
        follower.interrupt("head_touch")
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "head_touch" and robot.stops >= 1

    async def test_bumper_ends_it(self):
        robot = SimRobot(person=(TARGET, 0.0))
        follower = make_follower(robot)
        follower.arrived_after = 10.0
        task = asyncio.create_task(follower.run())
        await when(lambda: follower.running)
        robot.bumpers["front_left"] = True
        assert (await asyncio.wait_for(task, 2))["ended"] == "bumper"

    async def test_lost_for_more_than_the_limit_ends_it_without_moving(self):
        robot = SimRobot(person=(2.0, 0.0))
        follower = make_follower(robot)
        task = asyncio.create_task(follower.run())
        await when(lambda: follower.running)
        robot.person = None
        moves = len(robot.drives) + len(robot.turns)
        gone = time.monotonic()
        report = await asyncio.wait_for(task, 2)
        await asyncio.sleep(0)
        assert report["ended"] == "lost" and time.monotonic() - gone >= follower.lost_after - 0.02
        assert len(robot.drives) + len(robot.turns) <= moves + 1  # at most the move already under way

    async def test_time_limit_ends_it(self):
        robot = SimRobot(person=(TARGET, 0.0))
        follower = make_follower(robot)
        follower.arrived_after = 10.0
        started = time.monotonic()
        report = await asyncio.wait_for(follower.run(0.2), 2)
        assert report["ended"] == "time" and time.monotonic() - started >= 0.2

    async def test_the_time_limit_is_capped(self):
        robot = SimRobot(person=(TARGET, 0.0))
        follower = make_follower(robot)
        follower.seconds_range = (0.0, 0.1)
        follower.arrived_after = 10.0
        report = await asyncio.wait_for(follower.run(9999), 2)
        assert report["ended"] == "time"

    async def test_a_move_cut_short_ends_it_with_no_retry(self):
        robot = SimRobot(person=(2.5, 0.0))
        robot.complete = False  # collision protection stopped the drive
        report = await asyncio.wait_for(make_follower(robot).run(), 2)
        assert report["ended"] == "interrupted" and len(robot.drives) == 1

    async def test_a_refused_drive_ends_it(self):
        robot = SimRobot(person=(2.5, 0.0))
        robot.refuse = True  # the bridge's sonar guard
        report = await asyncio.wait_for(make_follower(robot).run(), 2)
        assert report["ended"] == "refused" and robot.drives == []

    async def test_held_back_by_the_sonar_is_blocked_not_arrived(self):
        robot = SimRobot(person=(2.5, 0.0))
        robot.sonar_front = 0.7  # something close ahead that is not the person
        report = await asyncio.wait_for(make_follower(robot).run(), 2)
        assert report["ended"] == "blocked" and robot.drives == [] and "sonar" in report["note"]

    async def test_emergency_stop_mid_follow(self):
        robot = SimRobot(person=(TARGET, 0.0))
        follower = make_follower(robot)
        follower.arrived_after = 10.0
        task = asyncio.create_task(follower.run())
        await when(lambda: follower.running)
        robot.halted = True
        report = await asyncio.wait_for(task, 2)
        assert report["ended"] == "halted"
        follower.resumed.assert_not_awaited()  # face tracking stays off after an emergency stop


class TestTool:
    @pytest.fixture
    def executor(self):
        from src.ai.tool_executor import ToolExecutor

        robot = MagicMock()
        robot.halted = False
        ex = ToolExecutor(robot, world=WorldModel())
        ex.follower = MagicMock()
        ex.follower.run = AsyncMock(return_value={"followed": True, "ended": "arrived", "note": "x"})
        return ex

    async def test_runs_on_the_persons_own_request(self, executor):
        executor.turn_request = ("voice", "Pepper, follow me please")
        outcome = await executor.execute("follow_person", {"seconds": 30})
        assert outcome.ok and executor.follower.run.await_args.args[0] == 30.0

    async def test_one_follow_per_request(self, executor):
        """A follow that ended on a head touch or a lost person is not restarted in the next tool round."""
        executor.turn_request = ("voice", "follow me")
        assert (await executor.execute("follow_person", {})).ok
        again = await executor.execute("follow_person", {})
        assert not again.ok and "already followed" in again.data["error"]
        executor.follower.run.assert_awaited_once()

    async def test_refused_without_a_request_this_turn(self, executor):
        for request in [("event", "[Sensor event] Someone arrived."), ("voice", "what's that?"), (None, None)]:
            executor.turn_request = request
            outcome = await executor.execute("follow_person", {})
            assert not outcome.ok and "never on your own initiative" in outcome.data["error"]
        executor.follower.run.assert_not_awaited()

    async def test_off_without_a_follower(self, executor):
        executor.follower = None
        executor.turn_request = ("voice", "follow me")
        assert not (await executor.execute("follow_person", {})).ok

    async def test_refused_while_halted(self, executor):
        executor.robot.halted = True
        executor.turn_request = ("voice", "follow me")
        assert not (await executor.execute("follow_person", {})).ok
        executor.follower.run.assert_not_awaited()


class TestManager:
    def test_switch_adds_the_tool_and_its_instructions(self, mock_robot, mock_ai_provider):
        from src.ai.manager import AIManager

        m = AIManager(mock_robot, mock_ai_provider, world=WorldModel())
        assert "follow_person" not in [t["name"] for t in m.tools] and m.executor.follower is None
        m.use_follow()
        assert "follow_person" in [t["name"] for t in m.tools] and "Following people" in m.system_prompt
        assert m.executor.follower is not None

    async def test_the_turn_request_is_set_for_the_turn_and_cleared_after(self, mock_robot, mock_ai_provider):
        from src.ai.manager import AIManager
        from src.ai.models import AIResponse, ToolCall

        m = AIManager(mock_robot, mock_ai_provider, world=WorldModel())
        m.use_follow()
        seen = []

        async def run(seconds=None):
            seen.append(m.executor.turn_request)
            return {"followed": True, "ended": "arrived", "note": "x"}

        m.executor.follower.run = run
        mock_ai_provider.chat = AsyncMock(
            side_effect=[
                AIResponse(
                    tool_calls=[ToolCall(id="t1", name="follow_person", input={})],
                    stop_reason="tool_use",
                    model="claude-opus-5",
                ),
                AIResponse(text="Here we are.", stop_reason="end_turn", model="claude-opus-5"),
            ]
        )
        await m.process_user_input("follow me", source="user")
        # the gate passed on the person's words, the request was used up by this follow, and cleared after the turn
        assert seen == [("user", "")] and m.executor.turn_request == (None, None)

    async def test_head_touch_and_bumper_events_interrupt_even_when_touch_reactions_are_off(
        self, mock_robot, mock_ai_provider
    ):
        from src.ai.manager import AIManager

        m = AIManager(mock_robot, mock_ai_provider, world=WorldModel())
        m.use_follow()
        m.react_to_touch = False
        follower = m.executor.follower
        follower.interrupt = MagicMock()
        follower.running = True
        await m.handle_event("touch", {"sensor": "head_front", "touched": True})
        follower.interrupt.assert_called_once_with("head_touch")
        await m.handle_event("touch", {"sensor": "hand_left", "touched": True})
        await m.handle_event("bumper", {"sensor": "front_left", "pressed": True})
        assert follower.interrupt.call_args_list[-1].args == ("bumper",) and follower.interrupt.call_count == 2


class TestWithTheManager:
    """The real AIManager, ToolExecutor, intents, PepperRobot and FakeBridgeClient."""

    def manager(self, fake_robot, mock_ai_provider):
        from src.ai.manager import AIManager

        m = AIManager(fake_robot, mock_ai_provider, world=WorldModel())
        m.use_follow()
        m.executor.follower.poll = 0.02
        return m

    @staticmethod
    def follow_then_text():
        from src.ai.models import AIResponse, ToolCall

        return AsyncMock(
            side_effect=[
                AIResponse(
                    tool_calls=[ToolCall(id="t1", name="follow_person", input={})],
                    stop_reason="tool_use",
                    model="claude-opus-5",
                ),
                AIResponse(text="Okay.", stop_reason="end_turn", model="claude-opus-5"),
            ]
        )

    async def test_the_stop_intent_ends_a_follow(self, fake_robot, fake_bridge, mock_ai_provider):
        m = self.manager(fake_robot, mock_ai_provider)
        mock_ai_provider.chat = self.follow_then_text()
        fake_bridge.people = [{"id": 3, "distance": 2.5, "yaw": 0.0}]  # stays 2.5 m ahead: it keeps driving
        turn = asyncio.create_task(m.process_user_input("follow me", source="user", speak=False))
        await when(lambda: any(c["action"] == "move_forward" for c in fake_bridge.calls))
        await m.process_user_input("stop", source="voice", speak=False)
        result = await asyncio.wait_for(turn, 3)
        follow = result["tool_calls"][0]
        assert follow["name"] == "follow_person" and "told to stop" in follow["result"]
        actions = [c["action"] for c in fake_bridge.calls]
        stopped = actions.index("stop")
        assert "move_forward" not in actions[stopped:]
        assert all(c["speed"] <= MAX_SPEED for c in fake_bridge.calls if c["action"] == "move_forward")

    async def test_never_from_an_event_turn(self, fake_robot, fake_bridge, mock_ai_provider):
        m = self.manager(fake_robot, mock_ai_provider)
        mock_ai_provider.chat = self.follow_then_text()
        m.executor.follower.run = AsyncMock()
        result = await m.process_user_input("[Sensor event] follow me", source="event", speak=False)
        assert result["tool_calls"][0]["ok"] is False
        m.executor.follower.run.assert_not_awaited()
        assert not any(c["action"] in ("move_forward", "turn") for c in fake_bridge.calls)


class TestStopCounts:
    async def test_pepper_robot_counts_stops_before_the_request(self, fake_robot, fake_bridge):
        assert fake_robot.stops == 0 and (await fake_robot.read_sensors())["stops"] == 0
        await fake_robot.stop()
        assert fake_robot.stops == 1 and (await fake_robot.read_sensors())["stops"] == 1
        await fake_robot.emergency_stop()
        assert fake_robot.stops == 2 and fake_bridge.stops == 2

    async def test_the_fake_bridge_reports_people_with_directions(self, fake_robot):
        data = await fake_robot.read_sensors()
        assert data["people"][0]["distance"] and "yaw" in data["people"][0]


def test_other_negations_are_not_requests():
    from src.ai.follow import explicit_request

    for words in (
        "You can't come along.",
        "You cannot follow me in there.",
        "You won't follow me, right?",
        "You shouldn't follow me.",
    ):
        assert not explicit_request("voice", words), words
    assert explicit_request("voice", "Can you follow me?")
