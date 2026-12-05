"""
Tests for sitting or standing and the head pitch (src/world/posture.py, #39).
"""

import math

from src.world.model import WorldModel
from src.world.posture import CAMERA_HEIGHT, DEFAULT_PITCH, PITCH_RANGE, face_height, look_pitch, posture


def facing_pitch(height, distance):
    """The head pitch NAOqi would report for a face at ``height`` and ``distance``."""
    return math.degrees(math.atan2(CAMERA_HEIGHT - height, distance))


class TestPosture:
    def test_face_height(self):
        assert abs(face_height(2.0, facing_pitch(1.65, 2.0)) - 1.65) < 1e-9
        assert face_height(None, 5.0) is None and face_height(2.0, None) is None

    def test_sitting_and_standing(self):
        assert posture(1.5, facing_pitch(1.15, 1.5)) == "sitting"
        assert posture(1.0, facing_pitch(1.65, 1.0)) == "standing"
        assert posture(None, -10.0) is None


class TestLookPitch:
    def test_default_until_a_few_faces(self):
        assert look_pitch([]) == DEFAULT_PITCH
        assert look_pitch([1.2, 1.2]) == DEFAULT_PITCH

    def test_seated_room_looks_lower_than_a_standing_one(self):
        seated = look_pitch([1.1, 1.15, 1.2, 1.6])
        standing = look_pitch([1.6, 1.65, 1.7])
        assert seated > standing  # down is positive
        assert PITCH_RANGE[0] <= standing <= PITCH_RANGE[1] and PITCH_RANGE[0] <= seated <= PITCH_RANGE[1]
        assert standing < -10 and seated > -3

    def test_world_model_uses_recent_people(self):
        world = WorldModel()
        assert world.look_pitch() == DEFAULT_PITCH
        for _ in range(3):
            world.update_people(1, [{"id": 1, "distance": 1.5, "pitch": facing_pitch(1.15, 1.5), "yaw": 0.0}])
        assert world.look_pitch() > -3
        assert "sitting" in world.summary()
