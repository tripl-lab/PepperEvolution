"""
Opt-in checks of the bridge against a real NAOqi: the headless virtual Pepper
(``scripts/virtual_pepper.sh``) or, with care, the robot itself.

    PEPPER_VIRTUAL_BRIDGE=http://127.0.0.1:8899 pytest tests/test_virtual_naoqi.py -v

Everything here is skipped unless ``PEPPER_VIRTUAL_BRIDGE`` is set. The
desktop NAOqi has no hardware layer, so the tests only assert what both a
virtual and a physical robot can satisfy; the checks that differ (audio,
animations, camera) accept either outcome and print what they saw.
"""

import asyncio
import os

import pytest
import pytest_asyncio

from src.pepper.audio_stream import AudioStream
from src.pepper.bridge_client import BridgeClient, BridgeError
from src.pepper.event_stream import EventStream

BASE = os.environ.get("PEPPER_VIRTUAL_BRIDGE", "")
API_KEY = os.environ.get("BRIDGE_API_KEY", "")

pytestmark = pytest.mark.skipif(not BASE, reason="set PEPPER_VIRTUAL_BRIDGE=http://host:port to run against a NAOqi")


@pytest_asyncio.fixture
async def client():  # one client per test: each test runs on its own event loop
    c = BridgeClient(BASE, api_key=API_KEY, timeout=30, action_timeout=90)
    await c.connect()
    yield c
    await c.close()


def ws_url(path: str) -> str:
    return BASE.replace("http://", "ws://").replace("https://", "wss://").rstrip("/") + path


class TestAgainstRealNaoqi:
    async def test_health_and_status(self, client):
        health = await client.health()
        assert health["naoqi_connected"] is True and health["version"]
        status = await client.status()
        assert status["language"] and status["autonomous_life"] in ("solitary", "interactive", "safeguard", "disabled")
        assert "awareness" in status and "halted" in status

    async def test_prepare_disables_life_and_wakes(self, client):
        result = await client.prepare("disabled", True, "Stand", True)
        assert result["awake"] is True and result["autonomous_life"]["state"] == "disabled"
        assert result["posture"]["posture"] == "Stand"
        assert result.get("errors") == [], result.get("errors")
        awareness = result["awareness"]
        assert awareness["enabled"] is True and awareness["tracking_mode"] == "Head"
        print("stimuli:", awareness["stimuli"], "unavailable:", awareness.get("stimuli_unavailable"))
        status = await client.status()
        assert status["awake"] is True and status["autonomous_life"] == "disabled"

    async def test_speech_plain_animated_and_language(self, client):
        plain = await client.speak("Hello from the test", animated=False)
        assert plain["spoken"] == "Hello from the test" and plain["duration"] >= 0
        animated = await client.speak("Nice to meet you", animated=True)
        assert animated["animated"] is True
        try:
            french = await client.speak("Bonjour", language="fr", animated=False)
            assert french["language"] == "fr"
        except BridgeError as exc:  # the physical robot here only has English and Chinese voices
            assert "not installed" in str(exc)
            print("no French voice:", exc)
        assert (await client.status())["language"] == "English"
        await client.stop_speaking()
        assert (await client.set_volume(50))["level"] == 50

    async def test_head_moves_within_the_pepper_envelope(self, client):
        moved = await client.move_head(20, -10)
        assert moved["yaw"] == 20.0 and moved["pitch"] == -10.0 and "awareness_paused" in moved
        clamped = await client.move_head(0, 60)
        assert clamped["pitch"] == 25.5
        far = await client.move_head(200, 0)
        assert far["yaw"] == 119.5
        await client.move_head(0, 0)

    async def test_head_move_waits_until_the_head_has_stopped(self, client):
        result = await client.move_head(60, -15, 0.2)
        assert result["settled"] is True and result["waited"] > 0.5  # a real 60 degree turn takes time
        quick = await client.move_head(0, 0, 0.6, wait=False)
        assert "settled" not in quick

    async def test_neutral_pose_after_a_gesture(self, client):
        result = await client.neutral_pose()
        assert result.get("joints") == 15 or result.get("skipped")

    async def test_base_moves_complete_and_stop(self, client):
        turn = await client.move_turn(20)
        assert turn["completed"] is True
        sensors = await client.get_sensors()
        if sensors["obstacle"]:
            pytest.skip("something is in front of the robot; not driving")
        forward = await client.move_forward(0.1)
        assert forward["completed"] is True
        back = await client.move_forward(-0.1)
        assert back["completed"] is True
        assert (await client.stop())["ok"] is True
        assert (await client.set_posture("Stand"))["reached"] is True

    async def test_awareness_options_reach_naoqi(self, client):
        result = await client.set_awareness(
            True, tracking_mode="Head", engagement_mode="SemiEngaged", stimuli=["People"]
        )
        assert result["tracking_mode"] == "Head" and result["engagement_mode"] == "SemiEngaged"
        assert result["stimuli"] == ["People"]
        assert (await client.status())["awareness"] is True
        with pytest.raises(BridgeError):
            await client.set_awareness(True, tracking_mode="Spin")
        assert (await client.set_awareness(False))["enabled"] is False

    async def test_leds(self, client):
        assert (await client.set_eye_leds(color="blue"))["rgb"] == "#0000ff"
        assert (await client.set_chest_leds(r=1, g=0.5, b=0))["rgb"] == "#ff8000"
        await client.set_eye_leds(color="white")

    async def test_animations(self, client):
        installed = await client.list_animations()
        print("installed animations:", len(installed))
        if not installed:
            with pytest.raises(BridgeError) as info:  # the desktop build has no animation package
                await client.play_animation("animations/Stand/Gestures/Hey_1")
            print("animation error:", info.value)
        else:
            wave = "animations/Stand/Gestures/Hey_1"
            name = wave if wave in installed else next(a for a in installed if "/Gestures/" in a)
            result = await client.play_animation(name)
            assert result["animation"] == name and result["completed"] is True

    async def test_camera(self, client):
        try:
            shot = await client.take_picture(0, 1)
        except BridgeError as exc:
            print("no camera:", exc)
            return
        assert shot["width"] > 0 and shot["image"]
        assert shot["head_still"] is True  # the bridge waited for a still head before the shot

    async def test_emergency_stop_and_recovery(self, client):
        stopped = await client.emergency_stop()
        assert stopped["halted"] is True
        assert (await client.status())["halted"] is True
        with pytest.raises(BridgeError):
            await client.move_forward(0.1)
        with pytest.raises(BridgeError):
            await client.move_head(10, 0)
        woke = await client.wake_up()
        assert woke["halted"] is False and woke["awake"] is True
        await client.move_head(0, 0)

    async def test_event_stream(self, client):
        stream = EventStream(ws_url("/ws/events"), api_key=API_KEY)
        received = []

        async def on_event(kind, data):
            received.append(kind)

        stream.on_any(on_event)
        await stream.start()
        try:
            for _ in range(50):
                if "sensors" in received:
                    break
                await asyncio.sleep(0.1)
            await client.speak("event check", animated=False)
            await asyncio.sleep(0.5)
        finally:
            await stream.stop()
        assert "sensors" in received and received.count("speech") >= 2

    async def test_audio_stream_starts_or_fails_cleanly(self, client):
        stream = AudioStream(ws_url("/ws/audio"), api_key=API_KEY)
        frames = []

        async def on_audio(pcm):
            frames.append(len(pcm))

        stream.on_audio(on_audio)
        await stream.start()
        try:
            for _ in range(80):
                if (stream.streaming and frames) or stream.last_error:
                    break
                await asyncio.sleep(0.1)
            streaming, error = stream.streaming, stream.last_error  # stop() resets both
        finally:
            await stream.stop()
        assert streaming or error, "neither frames nor an error within 8 s"
        if streaming:
            assert frames and all(n % 2 == 0 for n in frames)  # whole 16-bit samples
            print("audio: streaming, frame sizes", sorted(set(frames)))
        else:
            print("audio:", error)
        await asyncio.sleep(0.5)
        info = await client.audio_stream_info()
        assert info["clients"] == 0


class TestTimelinesAndChirp:
    """#40 and #39 against the desktop NAOqi: a keyframe timeline plays and stops; the chirp plays."""

    async def test_a_timeline_plays_and_stop_ends_it(self, client):
        import asyncio

        await client.prepare()
        names = ["LShoulderPitch", "RShoulderPitch"]
        times = [[1.0, 2.0], [1.0, 2.0]]
        angles = [[0.5, 1.4], [0.5, 1.4]]
        result = await client.play_timeline(names, times, angles)
        assert result["completed"] is True and 1.8 <= result["duration"] <= 3.5
        long_times = [[1.0, 20.0], [1.0, 20.0]]
        task = asyncio.ensure_future(client.play_timeline(names, long_times, angles))
        await asyncio.sleep(2.0)
        await client.stop()
        result = await asyncio.wait_for(task, timeout=5)
        assert result["completed"] is False and result["duration"] < 6

    async def test_head_keys_hold_tracking_and_it_comes_back(self, client):
        import asyncio

        await client.prepare()
        await client.set_awareness(True)
        result = await client.play_timeline(
            ["HeadYaw", "HeadPitch"], [[1.0, 2.0], [1.0, 2.0]], [[0.4, 0.0], [0.1, 0.0]]
        )
        assert result["completed"] is True
        status = await client.status()
        assert status.get("awareness") is True  # held off for the timeline, reported as on (held, not disabled)
        await asyncio.sleep(2.5)  # the hold ends 1 s after the timeline
        assert (await client.status()).get("awareness") is True

    async def test_never_the_wheels(self, client):
        with pytest.raises(BridgeError, match="not a joint"):
            await client.play_timeline(["WheelFL"], [[1.0]], [[0.0]])

    async def test_sync_chirp(self, client):
        result = await client.sync_chirp()
        assert result["seconds"] == 0.6 and result["played_s"] > 0.3

    async def test_stops_are_counted_and_a_stop_cuts_a_drive(self, client):
        """Follow me (#18): /sensors counts stops from any client, and /stop ends a moveTo in flight."""
        before = (await client.get_sensors())["stops"]
        assert (await client.stop())["ok"] is True
        assert (await client.get_sensors())["stops"] == before + 1
        if (await client.get_sensors())["obstacle"]:
            pytest.skip("something is in front of the robot; not driving")
        drive = asyncio.ensure_future(client.move_forward(0.4, 0.1))  # about 4 s at 0.1 m/s
        await asyncio.sleep(1.0)
        await client.stop()
        result = await asyncio.wait_for(drive, 10)
        assert result["completed"] is False and result["speed"] == 0.1
        assert (await client.get_sensors())["stops"] == before + 2
        await client.move_forward(-0.05)  # back roughly to where it was
