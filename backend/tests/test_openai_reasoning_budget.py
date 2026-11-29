import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


from p2l.llm.config import ModelRoles
from p2l.llm.llm_service import LLMError, LLMService


def _response(content, finish_reason, reasoning_tokens=0):
    usage = SimpleNamespace(
        prompt_tokens=10, completion_tokens=reasoning_tokens or 5,
        completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning_tokens),
    )
    choice = SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=usage)


class _Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **options):
        self.requests.append(options)
        return self.responses.pop(0)


@pytest.fixture
def luna(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    # "high" is no longer a selectable route, but the budget guard still applies
    # to any provider call that carries it.
    model = "openai/gpt-6-luna"
    return LLMService(ModelRoles(
        provider="openai", script=model, storyboard=model, animation=model, repair=model,
        fallback=None, script_effort="high", storyboard_effort="high",
        animation_effort="high", repair_effort="high",
    ))


def test_high_effort_gets_larger_budget_and_bare_model_id(luna):
    client = _Client([_response('{"ok": true}', "stop")])
    luna._generate_openai(client, "sys", "prompt", role="storyboard")
    request = client.requests[0]
    assert request["model"] == "gpt-6-luna"
    assert request["reasoning_effort"] == "high"
    assert request["max_completion_tokens"] == 32000


def test_reasoning_exhaustion_retries_once_with_lower_effort(luna):
    # Job da3dc525: 16000 reasoning tokens, finish_reason=length, no content.
    client = _Client([_response("", "length", 32000), _response('{"ok": true}', "stop")])
    result = luna._generate_openai(client, "sys", "prompt", role="storyboard")
    assert result.text == '{"ok": true}'
    assert [r["reasoning_effort"] for r in client.requests] == ["high", "medium"]
    assert client.requests[1]["max_completion_tokens"] == 16000


def test_gives_up_after_low_effort_still_empty(luna):
    client = _Client([_response("", "length")] * 3)
    with pytest.raises(LLMError, match="no answer content"):
        luna._generate_openai(client, "sys", "prompt", role="storyboard")
    assert [r["reasoning_effort"] for r in client.requests] == ["high", "medium", "low"]
