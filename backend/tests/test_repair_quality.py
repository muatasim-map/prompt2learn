import json

from p2l.authoring.repair_quality import assess_repair
from types import SimpleNamespace

from p2l.authoring import manim_generator as mg


ORIGINAL = """from manim import *
from visual_primitives import *
class LessonScene(Scene):
    def construct(self):
        matrix = matrix_label([['a', 'b'], ['c', 'd']])
        self.play(Create(matrix))
        self.play(Indicate(matrix))
"""


def test_repair_accepts_same_scene_that_preserves_structured_math_and_beats():
    repaired = ORIGINAL.replace("Indicate(matrix)", "matrix.animate.scale(1.05)")
    result = assess_repair(
        ORIGINAL, repaired, "LessonScene", "LessonScene",
        {"learning_goal": "Use a determinant matrix"},
    )
    assert result.accepted is True


def test_repair_rejects_changed_class_or_scene_dimension():
    repaired = ORIGINAL.replace("class LessonScene(Scene)", "class Other(ThreeDScene)")
    result = assess_repair(
        ORIGINAL, repaired, "LessonScene", "Other", None,
    )
    assert result.accepted is False
    assert "class_name_changed" in result.reasons
    assert "scene_base_changed" in result.reasons


def test_repair_rejects_loss_of_required_structured_math():
    repaired = ORIGINAL.replace("matrix_label([['a', 'b'], ['c', 'd']])", "Text('A')")
    result = assess_repair(
        ORIGINAL, repaired, "LessonScene", "LessonScene",
        {"learning_goal": "Use a determinant matrix"},
    )
    assert result.accepted is False
    assert "required_matrix_removed" in result.reasons


def test_repair_rejects_dropping_most_animation_beats():
    repaired = ORIGINAL.replace("        self.play(Indicate(matrix))\n", "")
    repaired = repaired.replace("        self.play(Create(matrix))\n", "")
    result = assess_repair(ORIGINAL, repaired, "LessonScene", "LessonScene", None)
    assert result.accepted is False
    assert "animation_beats_dropped" in result.reasons


def test_repair_rejects_fallback_source():
    repaired = ORIGINAL.replace("class LessonScene(Scene)", "class FallbackCardScene1(Scene)")
    result = assess_repair(ORIGINAL, repaired, "LessonScene", "FallbackCardScene1", None)
    assert result.accepted is False
    assert "fallback_scene" in result.reasons


def test_repair_workflow_requests_one_corrected_candidate_after_quality_rejection():
    class Service:
        def __init__(self):
            self.calls = 0

        def generate(self, **_kwargs):
            self.calls += 1
            content = (
                ORIGINAL.replace("matrix_label([['a', 'b'], ['c', 'd']])", "Text('A')")
                if self.calls == 1 else ORIGINAL
            )
            return SimpleNamespace(
                text=json.dumps({"content": content, "class_name": "LessonScene"}),
                model="repair-model",
            )

    result = mg.fix_manim_code(
        Service(), ORIGINAL, "NameError: test", "LessonScene", "gemini",
        storyboard_entry={"learning_goal": "Use a determinant matrix"},
    )
    assert result is not None
    assert "matrix_label" in result["content"]
