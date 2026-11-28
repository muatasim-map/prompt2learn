"""Bounded, reusable visual systems for high-value 2D explainers.

The functions in this module keep data validation and geometry decisions
deterministic, while the optional Manim builders stay deliberately small.  A
generated scene can import these helpers instead of inventing chart, complex
plane, or graph-transformation geometry from scratch.

The module is application-side guidance as well as a render-time utility.  It
does not change request schemas or create a fixed scene template.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple, Union


Number = Union[int, float]


def _finite(value: Number, field_name: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must contain finite numbers")
    return number


def _nice_upper(value: float) -> float:
    """Return a stable, readable upper bound without hiding the data range."""
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    base = value / (10 ** exponent)
    step = 1.0 if base <= 1 else 2.0 if base <= 2 else 5.0 if base <= 5 else 10.0
    return step * (10 ** exponent)


@dataclass(frozen=True)
class ChartSeries:
    """One named, aligned chart series."""

    name: str
    values: Tuple[float, ...]


@dataclass(frozen=True)
class ChartData:
    """Validated chart data with a deterministic display scale."""

    categories: Tuple[str, ...]
    series: Tuple[ChartSeries, ...]
    y_min: float
    y_max: float
    kind: str = "bar"

    @property
    def series_names(self) -> Tuple[str, ...]:
        return tuple(item.name for item in self.series)


def build_chart_data(
    categories: Sequence[object],
    values: Union[Sequence[Number], Mapping[object, Sequence[Number]]],
    *,
    kind: str = "bar",
    series_name: str = "value",
) -> ChartData:
    """Validate and normalize a small chart (up to 8 categories, 2 series).

    ``values`` may be one numeric sequence or a mapping of at most two named
    series.  Labels are kept exactly as supplied after trimming; the renderer
    may choose a shorter display label while retaining the full metadata.
    """
    labels = tuple(str(label).strip() for label in categories)
    if not labels or any(not label for label in labels):
        raise ValueError("chart requires non-empty category labels")
    if len(labels) > 8:
        raise ValueError("chart supports at most 8 categories")
    if isinstance(values, Mapping):
        if not values:
            raise ValueError("chart requires at least one series")
        if len(values) > 2:
            raise ValueError("chart supports at most 2 series")
        raw_series = tuple((str(name).strip() or "series", sequence)
                           for name, sequence in values.items())
    else:
        raw_series = ((str(series_name).strip() or "value", values),)

    series = []
    flattened = []
    for name, sequence in raw_series:
        numbers = tuple(_finite(item, "chart values") for item in sequence)
        if len(numbers) != len(labels):
            raise ValueError("each chart series must contain the same number of values")
        series.append(ChartSeries(name=name, values=numbers))
        flattened.extend(numbers)

    lower = min(0.0, min(flattened))
    upper = max(0.0, max(flattened))
    span = upper - lower
    padding = max(span * 0.08, 1.0 if span == 0 else span * 0.02)
    y_min = 0.0 if lower >= 0 else -_nice_upper(abs(lower) + padding)
    y_max = _nice_upper(upper + padding)
    chart_kind = str(kind).strip().lower()
    if chart_kind not in {"bar", "line"}:
        raise ValueError("chart kind must be 'bar' or 'line'")
    return ChartData(labels, tuple(series), y_min, y_max, chart_kind)


def chart_bar_geometry(
    data: ChartData, *, plot_width: float = 8.0, plot_height: float = 4.0
) -> Tuple[Dict[str, float], ...]:
    """Return stable bar positions in plot-local coordinates for testing/layout."""
    if data.kind != "bar":
        raise ValueError("bar geometry requires ChartData(kind='bar')")
    count = len(data.categories)
    series_count = len(data.series)
    group_width = plot_width / max(count, 1)
    bar_width = group_width * 0.72 / series_count
    baseline = plot_height * (-data.y_min / (data.y_max - data.y_min))
    result = []
    for category_index in range(count):
        for series_index, series in enumerate(data.series):
            value = series.values[category_index]
            height = plot_height * value / (data.y_max - data.y_min)
            result.append({
                "category_index": float(category_index),
                "series_index": float(series_index),
                "x": (category_index + 0.5) * group_width
                    + (series_index - (series_count - 1) / 2) * bar_width,
                "baseline": baseline,
                "height": height,
                "value": value,
                "width": bar_width,
            })
    return tuple(result)


def build_bar_chart(
    data: ChartData,
    axes=None,
    *,
    colors: Optional[Sequence[object]] = None,
    show_values: bool = True,
):
    """Build a compact bar chart from validated data using stable rectangles."""
    if data.kind != "bar":
        raise ValueError("build_bar_chart requires ChartData(kind='bar')")
    from manim import Axes, DOWN, UP, Rectangle, Text, VGroup, WHITE, BLUE, ORANGE

    if axes is None:
        axes = Axes(
            x_range=[-0.5, len(data.categories) - 0.5, 1],
            y_range=[data.y_min, data.y_max, (data.y_max - data.y_min) / 4],
            x_length=8,
            y_length=4.5,
            axis_config={"include_numbers": False},
        )
    palette = tuple(colors or (BLUE, ORANGE))
    bars = VGroup()
    category_labels = VGroup()
    value_labels = VGroup()
    count = len(data.categories)
    series_count = len(data.series)
    group_width = 0.72 / max(series_count, 1)
    baseline = axes.c2p(0, 0)[1]
    for category_index, category in enumerate(data.categories):
        center_x = category_index
        label = Text(category, color=WHITE, font_size=22)
        label_width = max(0.35, (axes.x_length / max(count, 1)) * 0.72)
        if label.width > label_width:
            label.scale_to_fit_width(label_width)
        label.next_to(axes.c2p(center_x, data.y_min), DOWN, buff=0.18)
        category_labels.add(label)
        for series_index, series in enumerate(data.series):
            value = series.values[category_index]
            bar_width = group_width * 0.85
            left = center_x + (series_index - (series_count - 1) / 2) * group_width
            x0 = axes.c2p(left - bar_width / 2, 0)[0]
            x1 = axes.c2p(left + bar_width / 2, 0)[0]
            top = axes.c2p(left, value)[1]
            height = abs(top - baseline)
            bar = Rectangle(
                width=max(0.04, abs(x1 - x0)),
                height=max(0.04, height),
                stroke_color=palette[series_index % len(palette)],
                fill_color=palette[series_index % len(palette)],
                fill_opacity=0.72,
            )
            bar.move_to(axes.c2p(left, value / 2))
            bars.add(bar)
            if show_values:
                rendered_value = f"{value:g}"
                value_label = Text(rendered_value, font_size=22)
                if value_label.width > max(0.35, bar.width * 1.6):
                    value_label.scale_to_fit_width(max(0.35, bar.width * 1.6))
                value_label.next_to(bar, DOWN if value < 0 else UP, buff=0.08)
                value_labels.add(value_label)
    chart = VGroup(axes, bars, category_labels, value_labels)
    chart.axes = axes
    chart.bars = bars
    chart.category_labels = category_labels
    chart.value_labels = value_labels
    chart.data = data
    return chart


def build_line_chart(
    data: ChartData,
    axes=None,
    *,
    colors: Optional[Sequence[object]] = None,
    show_points: bool = True,
):
    """Build aligned line series on one persistent set of axes."""
    if data.kind != "line":
        raise ValueError("build_line_chart requires ChartData(kind='line')")
    from manim import Axes, Dot, DOWN, Text, VGroup, WHITE, BLUE, ORANGE

    if axes is None:
        axes = Axes(
            x_range=[-0.5, len(data.categories) - 0.5, 1],
            y_range=[data.y_min, data.y_max, (data.y_max - data.y_min) / 4],
            x_length=8,
            y_length=4.5,
            axis_config={"include_numbers": False},
        )
    palette = tuple(colors or (BLUE, ORANGE))
    graphs = VGroup()
    points = VGroup()
    labels = VGroup()
    for index, category in enumerate(data.categories):
        label = Text(category, color=WHITE, font_size=22)
        label_width = max(0.35, (axes.x_length / max(len(data.categories), 1)) * 0.72)
        if label.width > label_width:
            label.scale_to_fit_width(label_width)
        label.next_to(axes.c2p(index, data.y_min), DOWN, buff=0.18)
        labels.add(label)
    for series_index, series in enumerate(data.series):
        color = palette[series_index % len(palette)]
        graph = axes.plot(
            lambda x, series=series: _line_interpolate(series.values, x),
            x_range=[0, max(len(data.categories) - 1, 0.001)],
            color=color,
        )
        graphs.add(graph)
        if show_points:
            for index, value in enumerate(series.values):
                points.add(Dot(axes.c2p(index, value), color=color, radius=0.06))
    chart = VGroup(axes, graphs, points, labels)
    chart.axes = axes
    chart.graphs = graphs
    chart.points = points
    chart.category_labels = labels
    chart.data = data
    return chart


def _line_interpolate(values: Sequence[float], x: float) -> float:
    """Piecewise-linear interpolation used only for the verified line chart."""
    if len(values) == 1:
        return float(values[0])
    left = max(0, min(len(values) - 2, int(math.floor(x))))
    fraction = x - left
    return float(values[left] + fraction * (values[left + 1] - values[left]))


@dataclass(frozen=True)
class ComplexPointData:
    value: complex
    real: float
    imag: float
    magnitude: float
    angle: float


def complex_point_data(value: complex) -> ComplexPointData:
    """Return the auditable real/imaginary, modulus, and argument components."""
    point = complex(value)
    return ComplexPointData(
        value=point,
        real=point.real,
        imag=point.imag,
        magnitude=abs(point),
        angle=math.atan2(point.imag, point.real),
    )


def build_complex_plane(
    value: complex,
    *,
    x_range: Sequence[Number] = (-4, 4, 1),
    y_range: Sequence[Number] = (-4, 4, 1),
    show_projections: bool = True,
):
    """Build a 2D complex-plane vector and optional projections."""
    from manim import Arrow, ComplexPlane, DashedLine, Dot, RIGHT, UP, VGroup, BLUE, ORANGE

    point = complex_point_data(value)
    plane = ComplexPlane(x_range=list(x_range), y_range=list(y_range))
    origin = plane.n2p(0)
    endpoint = plane.n2p(point.value)
    vector = Arrow(origin, endpoint, buff=0, color=BLUE)
    marker = Dot(endpoint, color=ORANGE)
    objects = [plane, vector, marker]
    projections = VGroup()
    if show_projections:
        projections.add(
            DashedLine(endpoint, plane.n2p(point.real), color=ORANGE),
            DashedLine(endpoint, plane.n2p(point.imag * 1j), color=ORANGE),
        )
        objects.append(projections)
    system = VGroup(*objects)
    system.plane = plane
    system.vector = vector
    system.point = marker
    system.projections = projections
    system.data = point
    return system


def transform_graph_point(
    point: Tuple[Number, Number],
    *,
    scale: Tuple[Number, Number] = (1.0, 1.0),
    shift: Tuple[Number, Number] = (0.0, 0.0),
) -> Tuple[float, float]:
    """Apply a visible affine graph transform to one point."""
    sx, sy = (_finite(item, "graph scale") for item in scale)
    tx, ty = (_finite(item, "graph shift") for item in shift)
    if sx == 0 or sy == 0:
        raise ValueError("graph scale values must be non-zero")
    x, y = (_finite(item, "graph point") for item in point)
    return sx * x + tx, sy * y + ty


def transformed_function(
    function: Callable[[float], float],
    *,
    scale: Tuple[Number, Number] = (1.0, 1.0),
    shift: Tuple[Number, Number] = (0.0, 0.0),
) -> Callable[[float], float]:
    """Return ``g(x) = sy*f((x-tx)/sx)+ty`` for a stable graph comparison."""
    sx, sy = (_finite(item, "graph scale") for item in scale)
    tx, ty = (_finite(item, "graph shift") for item in shift)
    if sx == 0 or sy == 0:
        raise ValueError("graph scale values must be non-zero")

    def transformed(x: float) -> float:
        return sy * float(function((float(x) - tx) / sx)) + ty

    return transformed


def build_graph_pair(
    axes,
    function: Callable[[float], float],
    *,
    scale: Tuple[Number, Number] = (1.0, 1.0),
    shift: Tuple[Number, Number] = (0.0, 0.0),
    x_range: Optional[Sequence[Number]] = None,
    source_color=None,
    target_color=None,
):
    """Plot a source and transformed curve on the same stable axes."""
    from manim import BLUE, ORANGE, VGroup

    domain = list(x_range) if x_range is not None else list(axes.x_range[:2])
    source = axes.plot(function, x_range=domain, color=source_color or BLUE)
    target = axes.plot(
        transformed_function(function, scale=scale, shift=shift),
        x_range=domain,
        color=target_color or ORANGE,
    )
    pair = VGroup(axes, source, target)
    pair.axes = axes
    pair.source_graph = source
    pair.target_graph = target
    return pair


@dataclass(frozen=True)
class PanelBounds:
    """Safe, auditable 16:9 bounding box and inner margins for one panel."""

    panel_index: int
    center: Tuple[float, float]
    width: float
    height: float
    inner_margin: float
    content_width: float
    content_height: float
    title_position: Tuple[float, float]


@dataclass(frozen=True)
class TwoPanelLayoutData:
    """Validated layout geometry for a deterministic two-panel composition."""

    orientation: str
    panel_a_bounds: PanelBounds
    panel_b_bounds: PanelBounds
    panel_a_title: str
    panel_b_title: str

    @property
    def panels(self) -> Tuple[PanelBounds, PanelBounds]:
        return (self.panel_a_bounds, self.panel_b_bounds)


@dataclass
class MatchedObjectLink:
    """Explicit ownership and link metadata for transforming an object between panels."""

    source_panel: int
    target_panel: int
    source_mobject: object
    target_mobject: object
    link_type: str = "transform"  # "transform" or "copy"


def build_two_panel_geometry(
    orientation: str = "left_right",
    *,
    panel_a_title: str = "",
    panel_b_title: str = "",
    panel_count: int = 2,
) -> TwoPanelLayoutData:
    """Compute safe 16:9 layout geometry for a two-panel comparison.

    Supports only 'left_right' (left/right) and 'top_bottom' (top/bottom).
    Rejects any request for more than two panels.
    """
    if panel_count != 2:
        raise ValueError("Two-panel compositor supports exactly 2 panels")

    raw_orient = str(orientation).strip().lower().replace("/", "_").replace("-", "_")
    if raw_orient in {"left_right", "horizontal", "lr"}:
        norm_orient = "left_right"
    elif raw_orient in {"top_bottom", "vertical", "tb"}:
        norm_orient = "top_bottom"
    else:
        raise ValueError(
            f"Unsupported panel layout orientation '{orientation}'. Must be 'left_right' or 'top_bottom'."
        )

    title_a = str(panel_a_title or "").strip()
    title_b = str(panel_b_title or "").strip()

    if norm_orient == "left_right":
        # Left/Right 16:9 safe frame geometry (x in [-7.11, +7.11], y in [-4.0, +4.0])
        w, h, margin = 6.40, 6.80, 0.35
        cw, ch = w - 2 * margin, h - 2 * margin
        bounds_a = PanelBounds(
            panel_index=0,
            center=(-3.50, 0.0),
            width=w,
            height=h,
            inner_margin=margin,
            content_width=cw,
            content_height=ch,
            title_position=(-3.50, 2.85),
        )
        bounds_b = PanelBounds(
            panel_index=1,
            center=(3.50, 0.0),
            width=w,
            height=h,
            inner_margin=margin,
            content_width=cw,
            content_height=ch,
            title_position=(3.50, 2.85),
        )
    else:
        # Top/Bottom 16:9 safe frame geometry
        w, h, margin = 13.20, 3.35, 0.30
        cw, ch = w - 2 * margin, h - 2 * margin
        bounds_a = PanelBounds(
            panel_index=0,
            center=(0.0, 1.925),
            width=w,
            height=h,
            inner_margin=margin,
            content_width=cw,
            content_height=ch,
            title_position=(0.0, 3.10),
        )
        bounds_b = PanelBounds(
            panel_index=1,
            center=(0.0, -1.925),
            width=w,
            height=h,
            inner_margin=margin,
            content_width=cw,
            content_height=ch,
            title_position=(0.0, -0.75),
        )

    return TwoPanelLayoutData(
        orientation=norm_orient,
        panel_a_bounds=bounds_a,
        panel_b_bounds=bounds_b,
        panel_a_title=title_a,
        panel_b_title=title_b,
    )


def link_panel_objects(
    source_mobject: object,
    target_mobject: object,
    *,
    source_panel: int = 0,
    target_panel: int = 1,
    link_type: str = "transform",
) -> MatchedObjectLink:
    """Create an explicit matched-object link between panel elements."""
    if source_panel not in (0, 1) or target_panel not in (0, 1):
        raise ValueError("Panel indices must be 0 or 1")
    if link_type not in ("transform", "copy"):
        raise ValueError("Link type must be 'transform' or 'copy'")
    return MatchedObjectLink(
        source_panel=source_panel,
        target_panel=target_panel,
        source_mobject=source_mobject,
        target_mobject=target_mobject,
        link_type=link_type,
    )


def build_two_panel_layout(
    orientation: str = "left_right",
    *,
    panel_a_title: str = "",
    panel_b_title: str = "",
    language: str = "en",
    show_borders: bool = True,
    colors: Optional[Sequence[object]] = None,
):
    """Build a 2D two-panel compositor with safe margins and title containers."""
    from p2l.core.language_config import language_profile
    from manim import BLUE, RoundedRectangle, Text, VGroup, WHITE, GREY_D, BLUE_C, PURPLE_C

    data = build_two_panel_geometry(
        orientation=orientation,
        panel_a_title=panel_a_title,
        panel_b_title=panel_b_title,
    )
    profile = language_profile(language)
    palette = tuple(colors or (BLUE_C, PURPLE_C))

    def _make_panel_group(bounds: PanelBounds, title_text: str, color_idx: int):
        fill_col = palette[color_idx % len(palette)]
        rect = RoundedRectangle(
            width=bounds.width,
            height=bounds.height,
            corner_radius=0.25,
            color=fill_col if show_borders else GREY_D,
            fill_color="#090d16",
            fill_opacity=0.85,
            stroke_width=2.0 if show_borders else 1.0,
        )
        rect.move_to([bounds.center[0], bounds.center[1], 0])

        title_grp = VGroup()
        if title_text:
            t_obj = Text(
                title_text,
                font=profile.font,
                font_size=22,
                color=WHITE,
            )
            max_title_w = max(0.5, bounds.content_width * 0.9)
            if t_obj.width > max_title_w:
                t_obj.scale_to_fit_width(max_title_w)
            t_obj.move_to([bounds.title_position[0], bounds.title_position[1], 0])
            title_grp.add(t_obj)

        content_grp = VGroup()
        panel_vgrp = VGroup(rect, title_grp, content_grp)
        panel_vgrp.bg = rect
        panel_vgrp.title = title_grp
        panel_vgrp.content = content_grp
        panel_vgrp.bounds = bounds
        return panel_vgrp

    panel_a = _make_panel_group(data.panel_a_bounds, data.panel_a_title, 0)
    panel_b = _make_panel_group(data.panel_b_bounds, data.panel_b_title, 1)

    layout_group = VGroup(panel_a, panel_b)
    layout_group.panel_a = panel_a
    layout_group.panel_b = panel_b
    layout_group.data = data
    layout_group.links = []
    layout_group.active_panel = None

    return layout_group


def focus_panel(
    layout: object,
    active_panel: int,
    *,
    dim_opacity: float = 0.35,
    highlight_color: Optional[object] = None,
) -> object:
    """Focus one panel (0 or 1) by emphasizing it and dimming the other panel."""
    if active_panel not in (0, 1):
        raise ValueError("active_panel must be 0 (Panel A) or 1 (Panel B)")

    panel_a = getattr(layout, "panel_a", None)
    panel_b = getattr(layout, "panel_b", None)
    if panel_a is None or panel_b is None:
        raise ValueError("Invalid layout object provided to focus_panel")

    active = panel_a if active_panel == 0 else panel_b
    inactive = panel_b if active_panel == 0 else panel_a

    if hasattr(active, "set_opacity"):
        active.set_opacity(1.0)
    if hasattr(inactive, "set_opacity"):
        inactive.set_opacity(dim_opacity)

    setattr(layout, "active_panel", active_panel)
    return layout


def restore_panel_focus(layout: object) -> object:
    """Restore full opacity to both panels in the layout."""
    panel_a = getattr(layout, "panel_a", None)
    panel_b = getattr(layout, "panel_b", None)
    if panel_a is None or panel_b is None:
        raise ValueError("Invalid layout object provided to restore_panel_focus")

    if hasattr(panel_a, "set_opacity"):
        panel_a.set_opacity(1.0)
    if hasattr(panel_b, "set_opacity"):
        panel_b.set_opacity(1.0)

    setattr(layout, "active_panel", None)
    return layout


__all__ = [
    "ChartData", "ChartSeries", "ComplexPointData", "build_chart_data",
    "chart_bar_geometry", "build_bar_chart", "build_line_chart", "complex_point_data",
    "build_complex_plane", "transform_graph_point", "transformed_function",
    "build_graph_pair",
    "PanelBounds", "TwoPanelLayoutData", "MatchedObjectLink",
    "build_two_panel_geometry", "build_two_panel_layout", "link_panel_objects",
    "focus_panel", "restore_panel_focus",
]

