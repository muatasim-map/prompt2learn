"""GemTerra: Gemini plans + simple scenes, Terra low builds object-heavy scenes."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


from p2l.llm import config
from p2l.llm.config import (
    GEMTERRA_UI_VALUE, gemterra_scene_is_heavy, hybrid_scene_roles,
    resolve_model_roles, resolve_model_selection, route_hybrid_scenes,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_API_KEY", "test")


def _entry(**over):
    base = {"visual_complexity": "low", "dimension": "2d", "must_show": ["title"],
            "visual_metaphor": "a title card", "composition": "centred text",
            "primary_motion": "fade in", "primary_objects": ["title text"]}
    base.update(over)
    return base


def test_roles_gemini_plans_and_is_a_strict_hybrid_selection():
    roles = resolve_model_roles("gemterra")
    assert roles.provider == "gemini"
    assert roles.script == roles.storyboard == "gemini-3.5-flash-lite"
    selection = resolve_model_selection("gemterra")
    assert selection.strict and selection.is_hybrid
    assert selection.display_model == "GemTerra"
    assert selection.audit()["hybrid"]["coder_model"] == "openai/gpt-6.1-terra"


def test_missing_keys_are_reported(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(config.ProviderUnavailableError):
        resolve_model_roles("gemterra")


def test_terra_tier_roles_are_openai_low():
    selection = resolve_model_selection("gemterra")
    heavy = route_hybrid_scenes([_entry(visual_complexity="high")], selection)[0]
    roles = hybrid_scene_roles(heavy, selection)
    assert roles.provider == "openai" and roles.animation == roles.repair == "openai/gpt-6.1-terra"
    assert roles.animation_effort == "low"
    light = route_hybrid_scenes([_entry()], selection)[0]
    assert hybrid_scene_roles(light, selection).provider == "gemini"


@pytest.mark.parametrize("override, heavy", [
    ({}, False),                                           # text-light stays on Gemini
    ({"visual_complexity": "medium"}, True),
    ({"visual_complexity": None}, True),                   # missing tag -> Terra
    ({"visual_complexity": "banana"}, True),               # unclear tag -> Terra
    ({"dimension": "3d"}, True),
    ({"dimension": "2.5d"}, True),
    ({"must_show": ["a", "b", "c"]}, True),
    ({"primary_objects": ["number line", "label"]}, True),
    ({"visual_metaphor": "a graph of area"}, True),
    ({"primary_motion": "write the formula"}, True),
])
def test_scene_weight_rules_only_ever_send_scenes_up(override, heavy):
    assert gemterra_scene_is_heavy(_entry(**override))[0] is heavy


def test_missing_storyboard_entry_goes_to_terra():
    assert gemterra_scene_is_heavy(None)[0] is True


def test_routes_carry_model_tier_and_reason():
    selection = resolve_model_selection("gemterra")
    routes = route_hybrid_scenes([_entry(), _entry(dimension="3d")], selection)
    assert [r.tier for r in routes] == ["fast", "visual"]
    assert routes[0].model == "gemini-3.5-flash-lite" and routes[1].model == "openai/gpt-6.1-terra"
    assert "3D" in routes[1].reason and routes[1].reasoning_effort == "low"


def test_ui_lists_gemterra_and_defaults_to_flash_lite():
    options = (ROOT.parent / "frontend/src/config/options.ts").read_text(encoding="utf-8")
    assert 'value: "gemterra"' in options and "Terra Low builds the object-heavy scenes" in options
    assert 'DEFAULT_MODEL = "gemini-3.5-flash-lite"' in options
    assert 'DEFAULT_DURATION = "120"' in options


def test_storyboard_prompt_defines_low_complexity_narrowly():
    text = (ROOT / "p2l/planning/storyboard.py").read_text(encoding="utf-8")
    assert "use low ONLY" in text


# --------------------------------------------------------------------------- #
# handover inside _generate_and_compile
# --------------------------------------------------------------------------- #
def _svc(name, provider):
    return SimpleNamespace(roles=SimpleNamespace(animation=name, provider=provider), strict=False)


def _run(monkeypatch, tmp_path, first, second):
    from p2l.jobs import video_generator as vg

    calls = []

    def fake_generate(service, **kw):
        calls.append((service.roles.animation, kw["provider"], kw["tool_only"], kw["tool_max_rounds"]))
        return (first if len(calls) == 1 else second)

    monkeypatch.setattr(vg.manim_generator, "generate_manim_code", fake_generate)
    monkeypatch.setattr(vg, "update_job_status", lambda *a, **k: None)
    monkeypatch.setattr(vg, "_write_job_log", lambda *a, **k: None)
    monkeypatch.setattr(vg, "_domain_routing_audit", lambda *a, **k: {
        "primary_domain_tag": "g", "secondary_domain_tags": [], "dimension": "2d",
        "prompt_tokens_estimate": 1})
    monkeypatch.setattr(vg, "_make_llm_status", lambda *a, **k: None)
    ws = SimpleNamespace(scene_code=lambda i: tmp_path / "code" / f"scene_{i:03d}.py")
    gem, terra = _svc("gemini-3.5-flash-lite", "gemini"), _svc("openai/gpt-6.1-terra", "openai")
    out = vg._generate_and_compile(
        ws, gem, "gemini", "gem-client", 1, 1, "job", {"text": "t", "animation": "a"}, 8.0,
        None, None, "style", "", handover=(terra, "openai", "terra-client"),
    )
    return calls, out


def test_gemini_failure_hands_the_scene_to_terra(monkeypatch, tmp_path):
    failure = {"content": "", "error_category": "tool_loop_failed", "error_message": "tool loop ended: max_rounds"}
    calls, out = _run(monkeypatch, tmp_path, failure, {"content": "", "error_category": "x", "error_message": "y"})
    assert calls[0] == ("gemini-3.5-flash-lite", "gemini", True, 3)
    assert calls[1] == ("openai/gpt-6.1-terra", "openai", False, None)
    assert out[0] is None  # Terra's own failure is reported, not retried again


def test_checked_gemini_code_is_not_regenerated(monkeypatch, tmp_path):
    good = {"content": "", "tools_checked": False}
    # An unchecked result also hands over (only tool-checked code is trusted).
    calls, _ = _run(monkeypatch, tmp_path, good, {"content": ""})
    assert len(calls) == 2


def test_openai_tool_loop_retries_with_reasoning_off_when_tools_are_refused():
    from p2l.llm import llm_tools

    seen = []

    class _Completions:
        def create(self, **opts):
            seen.append(opts.get("reasoning_effort"))
            if opts.get("reasoning_effort") != "none":
                raise RuntimeError("400 - Function tools with reasoning_effort are not supported "
                                   "for gpt-6.1-terra; set reasoning_effort to 'none'")
            msg = SimpleNamespace(content="done", tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)],
                                   usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))

    client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))
    service = SimpleNamespace(roles=SimpleNamespace(effort_for=lambda role: "low"),
                              policy=None, status=None)
    adapter = llm_tools._OpenAIAdapter(service, client, "openai", "openai/gpt-6.1-terra",
                                       "animation", "sys", "user", [])
    llm_tools._with_retry = lambda svc, fn, **k: fn()
    adapter.step()
    adapter.step()
    assert seen == ["low", "none", "none"]
