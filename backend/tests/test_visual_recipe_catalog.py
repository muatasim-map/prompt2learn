from p2l.authoring.visual_recipe_catalog import build_visual_recipe_section, select_visual_recipe
from p2l.authoring.manim_generator import _build_generation_prompt


def test_matrix_recipe_is_selected_for_cramers_rule():
    recipe = select_visual_recipe(
        "Replace one column and evaluate the determinant in Cramer's rule.",
        {"learning_goal": "Solve a 2x2 matrix system"},
        ["linear_algebra"],
    )
    assert recipe == "structured_matrix"
    section = build_visual_recipe_section(
        "Cramer's rule", {"learning_goal": "determinant"}, ["linear_algebra"]
    )
    assert "matrix_label([" in section
    assert "fraction_label('Dx'" in section


def test_graph_recipe_is_selected_for_calculus_without_math_matrix_leakage():
    section = build_visual_recipe_section(
        "Show how a tangent gives instantaneous gradient.",
        {"learning_goal": "Interpret the derivative on a graph"},
        ["calculus"],
    )
    assert "Axes(" in section
    assert "matrix_label" not in section


def test_circuit_recipe_is_selected_for_electricity():
    section = build_visual_recipe_section(
        "Explain current through a simple circuit.",
        {"learning_goal": "Relate potential difference and current"},
        ["electricity"],
    )
    assert "Line" in section
    assert "Arrow" in section


def test_chart_recipe_uses_bounded_chart_composer():
    section = build_visual_recipe_section(
        "Compare the values in a bar chart.",
        {"learning_goal": "Interpret a data visualization"},
        ["statistics"],
    )
    assert select_visual_recipe("A bar chart of frequencies", {}, ["statistics"]) == "chart"
    assert "build_chart_data" in section
    assert "at most 8" in section


def test_complex_plane_recipe_uses_verified_2d_system():
    section = build_visual_recipe_section(
        "Plot the complex number z on the complex plane.",
        {"learning_goal": "Connect modulus and argument to geometry"},
        ["algebra"],
    )
    assert select_visual_recipe("Explain real and imaginary parts") == "complex_plane"
    assert "build_complex_plane" in section
    assert "Stay in 2D" in section


def test_graph_transform_recipe_is_distinct_from_tangent_recipe():
    section = build_visual_recipe_section(
        "Translate the graph of y=f(x) and compare the phase shift.",
        {"learning_goal": "Explain a graph transformation"},
        ["algebra"],
    )
    assert select_visual_recipe("Reflect graph across the y-axis") == "graph_transform"
    assert "transformed_function" in section
    assert "g(x)" in section


def test_general_scene_receives_no_recipe():
    assert build_visual_recipe_section(
        "Welcome to the lesson.", {"learning_goal": "Introduce the topic"}, ["general"]
    ) == ""


def test_generation_prompt_includes_relevant_recipe_when_budget_allows():
    prompt = _build_generation_prompt(
        "Use Cramer's rule to find x.",
        "Replace the first coefficient column and show the quotient.",
        None, 8.0, "Cramer's rule", "Solve a 2x2 system",
        "A determinant ratio gives the unknown.",
        storyboard_entry={
            "learning_goal": "Use a determinant to solve for x",
            "primary_domain_tag": "linear_algebra",
            "dimension": "2d",
        },
    )
    assert "VERIFIED VISUAL RECIPE — STRUCTURED MATRIX" in prompt
