"""Contracts for the bounded, reusable Phase 1 visual systems."""

import math

import pytest

from p2l_runtime.visual_systems import (
    build_chart_data,
    complex_point_data,
    transform_graph_point,
    transformed_function,
)


def test_chart_data_is_deterministic_and_supports_two_bounded_series():
    data = build_chart_data(
        ["A", "B", "C"],
        {"before": [2, 4, 3], "after": [3, 5, 4]},
    )

    assert data.categories == ("A", "B", "C")
    assert data.series_names == ("before", "after")
    assert data.series[1].values == (3.0, 5.0, 4.0)
    assert data.y_min == 0.0
    assert data.y_max >= 5.0
    assert data.y_max == build_chart_data(
        ["A", "B", "C"],
        {"before": [2, 4, 3], "after": [3, 5, 4]},
    ).y_max


def test_chart_data_rejects_unbounded_or_malformed_inputs():
    with pytest.raises(ValueError, match="8 categories"):
        build_chart_data([str(i) for i in range(9)], list(range(9)))
    with pytest.raises(ValueError, match="2 series"):
        build_chart_data(["A"], {"a": [1], "b": [2], "c": [3]})
    with pytest.raises(ValueError, match="finite"):
        build_chart_data(["A"], [math.inf])
    with pytest.raises(ValueError, match="same number"):
        build_chart_data(["A", "B"], [1])


def test_chart_data_keeps_line_series_on_the_same_contract():
    data = build_chart_data(["t0", "t1", "t2"], [0, 1, 0], kind="line")

    assert data.kind == "line"
    assert data.series[0].values == (0.0, 1.0, 0.0)


def test_complex_plane_data_exposes_geometric_evidence():
    point = complex_point_data(3 + 4j)

    assert point.real == pytest.approx(3.0)
    assert point.imag == pytest.approx(4.0)
    assert point.magnitude == pytest.approx(5.0)
    assert point.angle == pytest.approx(math.atan2(4, 3))


def test_graph_transform_preserves_auditable_point_relationship():
    transformed = transform_graph_point(
        (2.0, 3.0), scale=(2.0, -1.0), shift=(1.0, 4.0)
    )

    assert transformed == pytest.approx((5.0, 1.0))


def test_transformed_function_uses_the_same_domain_and_mapping():
    target = transformed_function(
        lambda x: x * x,
        scale=(2.0, 1.0),
        shift=(1.0, 3.0),
    )

    # y = f((x - 1) / 2) + 3 at x=5 -> 7.
    assert target(5.0) == pytest.approx(7.0)
