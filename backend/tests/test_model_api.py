"""API contract for model choice: defaults, hybrid composition, removed routes."""
import pytest

from p2l.api import main
from p2l.llm.llm_service import gemini_thinking_config


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(main, "check_runtime_readiness",
                        lambda: {"ready": True, "failed_checks": [], "checks": {}})
    monkeypatch.setattr("p2l.core.app_build.build_info", lambda: {"stale": False})
    captured = {}

    def fake_start(*args):
        captured["args"] = args
        return "model-job"

    monkeypatch.setattr(main, "start_video_generation", fake_start)
    return main.app.test_client(), captured


def _post(client, **extra):
    return client.post("/api/generate", json={"topic": "Vectors", **extra})


def test_default_model_is_flash_lite_medium(api):
    client, captured = api
    assert _post(client).status_code == 202
    assert captured["args"][2] == "flash-lite-medium"


def test_hybrid_is_composed_from_story_and_coder(api):
    client, captured = api
    r = _post(client, llm_provider="hybrid", story_model="flash-lite", coder_model="sol")
    assert r.status_code == 202
    assert captured["args"][2] == "hybrid:flash-lite+sol"


@pytest.mark.parametrize("extra", [
    {"llm_provider": "gemterra"},
    {"llm_provider": "deepgem"},
    {"llm_provider": "luna-high"},
    {"llm_provider": "hybrid"},
    {"llm_provider": "hybrid", "story_model": "terra"},
    {"llm_provider": "hybrid", "story_model": "terra", "coder_model": "gemterra"},
])
def test_removed_or_incomplete_models_get_a_clear_400(api, extra):
    client, captured = api
    r = _post(client, **extra)
    assert r.status_code == 400
    assert r.json["details"]["field"] == "llm_provider"
    assert "flash-lite-medium" in r.json["details"]["supported"]
    assert "args" not in captured


def test_missing_key_is_reported_before_the_job_starts(api, monkeypatch):
    client, captured = api
    monkeypatch.delenv("OPENAI_API_KEY")
    r = _post(client, llm_provider="terra-low")
    assert r.status_code == 503
    assert "OPENAI_API_KEY" in r.json["error"]
    assert "args" not in captured


@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_gemini_thinking_level_maps_to_sdk_enum(level):
    assert gemini_thinking_config(level).thinking_level.value == level.upper()


def test_unknown_thinking_level_is_rejected():
    with pytest.raises(ValueError):
        gemini_thinking_config("extreme")


def test_gemini_request_carries_the_thinking_level():
    from p2l.llm.config import resolve_model_roles
    from p2l.llm.llm_service import LLMService

    seen = {}

    class FakeModels:
        def generate_content(self, model, contents, config):
            seen["thinking"] = config.thinking_config
            seen["model"] = model
            from types import SimpleNamespace
            return SimpleNamespace(text='{"ok": 1}', usage_metadata=None)

    svc = LLMService(resolve_model_roles("flash-lite-high"))
    svc._gemini_client = type("C", (), {"models": FakeModels()})()
    svc._raw_gemini_call("gemini-3.5-flash-lite", "s", "p", None, thinking="high")
    assert seen["thinking"].thinking_level.value == "HIGH"
