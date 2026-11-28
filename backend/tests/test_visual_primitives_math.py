"""Contracts for lightweight, no-LaTeX mathematical visual primitives."""

import ast
from pathlib import Path

import pytest

from p2l_runtime import visual_primitives as vp
from manim import RIGHT


MATH_EXPORTS = {
    "MathLabel",
    "NumericReadout",
    "math_label",
    "markup_math_label",
    "fraction_label",
    "radical_label",
    "vector_label",
    "matrix_label",
    "numeric_readout",
    "set_scene_background",
}


def test_math_primitives_are_available_to_generated_wildcard_imports():
    assert MATH_EXPORTS <= set(vp.__all__)


def test_math_label_supports_unicode_notation_and_stays_in_the_safe_frame():
    label = vp.math_label("E = mc² · α ≤ π")

    assert isinstance(label, vp.MathLabel)
    assert label.width <= vp.safe_width()
    assert label.height <= vp.safe_height()


def test_math_label_normalizes_unicode_and_rejects_blank_content():
    label = vp.math_label("e\u0301")

    assert label.text == "é"
    with pytest.raises(ValueError, match="non-empty"):
        vp.math_label("   ")


def test_visual_primitives_remain_parseable_on_supported_python_39():
    source = Path(vp.__file__).read_text(encoding="utf-8")

    ast.parse(source, feature_version=(3, 9))


def test_math_labels_keep_rtl_ltr_and_markup_notation_in_separate_safe_objects():
    arabic_prose = vp.math_label("السرعة")
    tamil_prose = vp.math_label("வேகம்")
    equation = vp.math_label("v = Δx / Δt")
    chemical = vp.markup_math_label("H<sub>2</sub>O")

    for label in (arabic_prose, tamil_prose, equation, chemical):
        assert label.width > 0
        assert label.width <= vp.safe_width()


def test_fraction_label_exposes_stable_structural_parts():
    fraction = vp.fraction_label("ΔV", "Δt")

    assert fraction.numerator.get_center()[1] > fraction.denominator.get_center()[1]
    assert fraction.bar.width >= max(fraction.numerator.width, fraction.denominator.width)


def test_radical_label_exposes_the_symbol_bar_and_radicand():
    radical = vp.radical_label("x² + 1")

    assert radical.symbol.width > 0
    assert radical.overbar.width >= radical.radicand.width
    assert radical.overbar.get_center()[1] > radical.radicand.get_center()[1]


def test_vector_label_keeps_arrow_label_and_components_separate():
    vector = vp.vector_label("F", direction=RIGHT, magnitude=2.0, components=["Fₓ", "Fᵧ"])

    assert vector.arrow.width > 1.5
    assert vector.label.width > 0
    assert len(vector.components) == 2


def test_vector_label_normalizes_direction_and_rejects_invalid_vectors():
    vector = vp.vector_label("v", direction=[3, 4, 0], magnitude=2.5)

    assert vector.arrow.get_length() == pytest.approx(2.5)
    with pytest.raises(ValueError, match="direction"):
        vp.vector_label("v", direction=[0, 0, 0])
    with pytest.raises(ValueError, match="magnitude"):
        vp.vector_label("v", magnitude=0)


def test_matrix_label_limits_shape_and_exposes_cells_and_brackets():
    matrix = vp.matrix_label([["a", "b"], ["c", "d"]])

    assert len(matrix.cells) == 4
    assert len(matrix.left_bracket) == 3
    assert len(matrix.right_bracket) == 3
    assert matrix.left_bracket.height >= matrix.cells.height
    assert matrix.right_bracket.height >= matrix.cells.height

    with pytest.raises(ValueError, match="4"):
        vp.matrix_label([[str(column) for column in range(5)]])


def test_numeric_readout_updates_a_value_without_a_latex_dependency():
    readout = vp.numeric_readout(12.5, unit="m/s", decimal_places=1)

    assert readout.get_value() == pytest.approx(12.5)
    assert readout.unit.width > 0
    assert readout.set_value(14.0).get_value() == pytest.approx(14.0)
    with pytest.raises(ValueError, match="finite"):
        readout.set_value(float("inf"))


def test_scene_background_uses_a_polished_near_black_default():
    class _Scene:
        class _Camera:
            background_color = None

        camera = _Camera()

    scene = _Scene()

    assert vp.set_scene_background(scene) is scene
    assert scene.camera.background_color == vp.DEFAULT_SCENE_BACKGROUND
