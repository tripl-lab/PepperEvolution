"""#1: the chest LED after a failed turn, and a thinking gesture while the mind is slow."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from src.ai.manager import THINKING_ANIMATION, AIManager
from src.ai.models import ERROR_TEXT, AIResponse


def text(t, stop="end_turn"):
    return AIResponse(text=t, tool_calls=[], stop_reason=stop, model="m")


@pytest.fixture
def manager(mock_robot, mock_ai_provider):
    mock_robot.set_chest_color = AsyncMock(return_value={})
    mock_robot.last_chest_color = None
    m = AIManager(mock_robot, mock_ai_provider, speak_responses=False, tablet_subtitles=False, chest_errors=True)
    return m


class TestChest:
    async def test_red_after_a_failed_turn_and_off_after_a_good_one(self, manager, mock_ai_provider):
        mock_ai_provider.chat = AsyncMock(return_value=text("", stop="max_tokens"))
        result = await manager.process_user_input("hello")
        assert ERROR_TEXT in result["text"]
        manager.robot.set_chest_color.assert_awaited_once_with("red")
        mock_ai_provider.chat = AsyncMock(return_value=text("Hi."))
        await manager.process_user_input("hello again")
        assert manager.robot.set_chest_color.await_args.args == ("off",)
        await manager.process_user_input("and again")
        assert manager.robot.set_chest_color.await_count == 2  # nothing to change

    async def test_a_colour_chosen_before_comes_back(self, manager, mock_ai_provider):
        manager.robot.last_chest_color = "green"
        mock_ai_provider.chat = AsyncMock(return_value=text("", stop="max_tokens"))
        await manager.process_user_input("hello")
        mock_ai_provider.chat = AsyncMock(return_value=text("Hi."))
        await manager.process_user_input("hello again")
        assert manager.robot.set_chest_color.await_args.args == ("green",)

    async def test_an_exception_from_the_mind_shows_too(self, manager, mock_ai_provider):
        mock_ai_provider.chat = AsyncMock(side_effect=RuntimeError("API down"))
        try:
            await manager.process_user_input("hello")
        except RuntimeError:
            pass
        manager.robot.set_chest_color.assert_awaited_with("red")

    async def test_off_by_default(self, mock_robot, mock_ai_provider):
        mock_robot.set_chest_color = AsyncMock()
        m = AIManager(mock_robot, mock_ai_provider, speak_responses=False, tablet_subtitles=False)
        mock_ai_provider.chat = AsyncMock(return_value=text("", stop="max_tokens"))
        await m.process_user_input("hello")
        mock_robot.set_chest_color.assert_not_awaited()


class TestThinking:
    async def _slow_turn(self, mock_robot, mock_ai_provider, mode):
        mock_robot.play_animation = AsyncMock(return_value={})
        m = AIManager(mock_robot, mock_ai_provider, speak_responses=True, tablet_subtitles=False, thinking_gesture=mode)
        m.backchannel_after = 0.01
        fillers = []

        async def slow(**kwargs):
            await asyncio.sleep(0.1)
            return text("Here.")

        mock_ai_provider.chat = slow
        from src.ai import speech

        original = speech.SpeechStreamer.say_filler

        async def record(self, t):
            fillers.append(t)

        speech.SpeechStreamer.say_filler = record
        try:
            await m.process_user_input("what is it", source="voice")
        finally:
            speech.SpeechStreamer.say_filler = original
        await asyncio.sleep(0.05)
        return m, fillers

    async def test_also(self, mock_robot, mock_ai_provider):
        m, fillers = await self._slow_turn(mock_robot, mock_ai_provider, "also")
        mock_robot.play_animation.assert_awaited_with(THINKING_ANIMATION)
        assert fillers

    async def test_instead(self, mock_robot, mock_ai_provider):
        m, fillers = await self._slow_turn(mock_robot, mock_ai_provider, "instead")
        mock_robot.play_animation.assert_awaited_with(THINKING_ANIMATION)
        assert not fillers

    async def test_off(self, mock_robot, mock_ai_provider):
        m, fillers = await self._slow_turn(mock_robot, mock_ai_provider, "off")
        mock_robot.play_animation.assert_not_awaited()
        assert fillers
