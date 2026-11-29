"""Native tool-calling loop, scene toolbox and fallbacks (offline, fake clients)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


from p2l.llm.config import ModelRoles
from p2l.llm.llm_service import CAT_BUDGET, LLMError, LLMService
from p2l.llm.llm_tools import ToolSpec, run_tool_loop
from p2l.authoring.scene_tools import TOOL_SPECS, SceneToolbox

GOOD = (
    "from manim import *\n"
    "class Demo(Scene):\n"
    "    def construct(self):\n"
    "        a = Text('Gravity', font_size=36)\n"
    "        self.play(Write(a), run_time=1)\n"
)


# --------------------------------------------------------------------------- #
# fake OpenAI-compatible client
# --------------------------------------------------------------------------- #
def _call(name, args, cid="c1"):
    return SimpleNamespace(id=cid, function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def _resp(tool_calls=None, content="", reasoning=None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls, reasoning_content=reasoning)
    usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="tool_calls")], usage=usage)


class _Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **options):
        self.requests.append(json.loads(json.dumps(options, default=str)))
        return self.responses.pop(0)


@pytest.fixture
def deepseek(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    events = []
    svc = LLMService(ModelRoles(
        provider="deepseek", script="deepseek-flash", storyboard="deepseek-flash",
        animation="deepseek-flash", repair="deepseek-flash", fallback=None,
        script_effort="high", storyboard_effort="high", animation_effort="high",
        repair_effort="high"), status=events.append)
    svc.events = events
    return svc


ECHO = [ToolSpec("check", "check code", {"type": "object", "properties": {"code": {"type": "string"}}}),
        ToolSpec("submit", "final", {"type": "object", "properties": {"code": {"type": "string"}}})]


def test_loop_runs_tools_then_accepts_submit(deepseek):
    client = _Client([
        _resp([_call("check", {"code": "x"})], reasoning="thinking..."),
        _resp([_call("submit", {"code": "final"}, "c2")]),
    ])
    seen = []

    def execute(name, args):
        seen.append(name)
        return ("PASS", name == "submit")

    result = run_tool_loop(deepseek, role="animation", system="sys", prompt="p", provider="deepseek",
                           tools=ECHO, execute=execute, client=client)
    assert result.stop_reason == "submitted" and result.submitted == {"code": "final"}
    assert seen == ["check", "submit"] and result.rounds == 2
    assert result.input_tokens == 200
    # tools sent natively; DeepSeek reasoning_content is passed back
    assert client.requests[0]["tools"][0]["function"]["name"] == "check"
    second = client.requests[1]["messages"]
    assistant = [m for m in second if m["role"] == "assistant"][0]
    assert assistant["reasoning_content"] == "thinking..."
    assert any(m["role"] == "tool" and m["content"] == "PASS" for m in second)
    # usage is reported per round for cost accounting
    assert sum(1 for e in deepseek.events if e.get("usage")) == 2


def test_rejected_submit_is_fed_back_and_round_cap_holds(deepseek):
    client = _Client([_resp([_call("submit", {"code": "bad"})])] * 3)
    result = run_tool_loop(deepseek, role="animation", system="s", prompt="p", provider="deepseek",
                           tools=ECHO, execute=lambda n, a: ("REJECTED: no", False),
                           client=client, max_rounds=3)
    assert result.stop_reason == "max_rounds" and result.submitted is None
    assert len(client.requests) == 3
    last_tool_msgs = [m for m in client.requests[2]["messages"] if m["role"] == "tool"]
    assert "LAST ROUND" in last_tool_msgs[-1]["content"]


def test_plain_text_answer_gets_one_nudge_then_stops(deepseek):
    client = _Client([_resp(None, content="here is code"), _resp(None, content="again")])
    result = run_tool_loop(deepseek, role="animation", system="s", prompt="p", provider="deepseek",
                           tools=ECHO, execute=lambda n, a: ("", False), client=client)
    assert result.stop_reason == "no_tool_call" and len(client.requests) == 2


def test_provider_error_returns_result_not_exception(deepseek):
    class Boom:
        chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(ValueError("bad"))))

    result = run_tool_loop(deepseek, role="animation", system="s", prompt="p", provider="deepseek",
                           tools=ECHO, execute=lambda n, a: ("", False), client=Boom())
    assert result.stop_reason == "error" and result.submitted is None


def test_budget_cap_stops_new_calls(deepseek):
    def sink(event):
        pass

    sink.budget_exceeded = lambda: "Job spend cap reached"
    deepseek.status = sink
    with pytest.raises(LLMError) as exc:
        deepseek.check_budget()
    assert exc.value.category == CAT_BUDGET
    client = _Client([_resp([_call("submit", {"code": "x"})])])
    result = run_tool_loop(deepseek, role="animation", system="s", prompt="p", provider="deepseek",
                           tools=ECHO, execute=lambda n, a: ("ACCEPTED", True), client=client)
    assert result.stop_reason == "error" and "cap" in result.error and client.requests == []


def test_no_cap_by_default(deepseek, monkeypatch):
    from p2l.jobs import video_generator as vg

    monkeypatch.delenv("P2L_MAX_JOB_COST_USD", raising=False)
    assert vg._job_budget_message("any-job") is None
    monkeypatch.setenv("P2L_MAX_JOB_COST_USD", "0.5")
    vg._job_spend["cap-job"] = 0.6
    assert "cap reached" in vg._job_budget_message("cap-job")
    vg._job_spend.pop("cap-job", None)


# --------------------------------------------------------------------------- #
# scene toolbox (fake probe runner — no Manim subprocess)
# --------------------------------------------------------------------------- #
def _report(**over):
    base = {"ok": True, "total": 4.0,
            "beats": [{"kind": "play", "start": 0, "end": 1.0}, {"kind": "wait", "start": 1.0, "end": 4.0}],
            "snapshots": [{"t": 1.0, "texts": [
                {"type": "Text", "text": "Gravity", "box": [-1, -0.2, 1, 0.2], "font_size": 36},
                {"type": "Text", "text": "Weight", "box": [-0.8, -0.2, 1.2, 0.2], "font_size": 18},
                {"type": "Text", "text": "edge", "box": [6.0, 0, 7.6, 0.4], "font_size": 30}]}],
            "final": {"texts": [], "shapes": [], "top": [{"type": "Text", "text": "Gravity", "box": [-1, -0.2, 1, 0.2]}]}}
    base.update(over)
    return base


def _toolbox(tmp_path, report=None, **kw):
    calls = []

    def runner(path, cls):
        calls.append(cls)
        return dict(report or _report())

    box = SceneToolbox(tmp_path, 1, kw.pop("audio", 10.0), runner=runner, **kw)
    box.runner_calls = calls
    return box


def test_layout_reports_overlap_small_text_offscreen_and_missing_items(tmp_path):
    box = _toolbox(tmp_path, must_show=["normal force"])
    out = box.check_layout(GOOD)
    assert "OVERLAP" in out and "'Gravity' and 'Weight'" in out
    assert "TOO SMALL: 'Weight'" in out
    assert "CLIPPED (cut off by the frame): 'edge'" in out
    assert "MISSING must-show item: 'normal force'" in out


def test_timing_reports_frozen_tail_and_probe_is_shared(tmp_path):
    box = _toolbox(tmp_path)
    out = box.check_timing(GOOD)
    assert "FROZEN TAIL: 9.0s" in out
    box.check_layout(GOOD)
    box.dry_run(GOOD)
    assert box.probes == 1 and len(box.runner_calls) == 1  # one probe per code version


def test_submit_accepts_only_compiling_code(tmp_path):
    bad = _toolbox(tmp_path, report={"ok": False, "error": "NameError: name 'Foo' is not defined",
                                     "scene_lines": ['File "x.py", line 5, in construct']})
    text, accepted = bad.submit(GOOD, "Demo")
    assert not accepted and "NameError" in text and "L5:" in text
    good = _toolbox(tmp_path)
    good.submit_refusals = 99  # layout gate has its own test
    text, accepted = good.submit(GOOD, "Demo")
    assert accepted and good.last_submit["class_name"] == "Demo"
    assert "Gravity" in good.ending_summary()


def test_syntax_error_is_reported_with_line(tmp_path):
    box = _toolbox(tmp_path)
    out = box.dry_run(GOOD.replace("def construct(self):", "def construct(self)"))
    assert out.startswith("FAIL: SyntaxError line 3") and box.probes == 0


def test_probe_budget_is_bounded(tmp_path):
    box = _toolbox(tmp_path)
    for i in range(8):
        box.dry_run(GOOD + f"\n# v{i}\n")
    assert box.probes == 6


def test_tool_specs_are_the_four_scene_tools():
    assert [t.name for t in TOOL_SPECS] == ["dry_run", "check_layout", "check_timing", "submit"]
    for spec in TOOL_SPECS:
        assert spec.parameters["type"] == "object" and "code" in spec.parameters["properties"]


# --------------------------------------------------------------------------- #
# generate_manim_code: tool path, then one-shot fallback
# --------------------------------------------------------------------------- #
class _Svc:
    def __init__(self, loop_result, one_shot_text):
        self.roles = SimpleNamespace(animation="m")
        self.loop_result = loop_result
        self.one_shot_text = one_shot_text
        self.calls = []

    def run_tools(self, **kw):
        self.calls.append(("tools", kw["system"], kw["prompt"]))
        if self.loop_result == "submit":
            kw["execute"]("check_layout", {"code": GOOD})
            for _ in range(3):  # a refusal from the layout gate is retried, as a model would
                if kw["execute"]("submit", {"code": GOOD, "class_name": "Demo"})[1]:
                    break
        return SimpleNamespace(stop_reason="submitted" if self.loop_result == "submit" else "error",
                               rounds=2, calls=[], model="m", error=None if self.loop_result == "submit" else "x",
                               input_tokens=1, output_tokens=1)

    def generate(self, **kw):
        self.calls.append(("one_shot", kw["system"], kw["prompt"]))
        return SimpleNamespace(text=self.one_shot_text, model="m")


def _patch_probe(monkeypatch):
    from p2l.authoring import scene_tools

    monkeypatch.setattr(scene_tools.SceneToolbox, "_run_probe", lambda self, p, c: _report())


def test_tool_path_used_and_static_rules_move_to_system(monkeypatch, tmp_path):
    from p2l.authoring import manim_generator as mg

    _patch_probe(monkeypatch)
    svc = _Svc("submit", "")
    res = mg.generate_manim_code(svc, "narration", "anim", 1, "deepseek", audio_duration=8,
                                 tool_workdir=str(tmp_path))
    assert res["tools_checked"] and res["class_name"] == "Demo"
    kind, system, prompt = svc.calls[0]
    assert kind == "tools" and len(svc.calls) == 1
    assert "IMPLEMENTATION CONTRACT" in system and "IMPLEMENTATION CONTRACT" not in prompt
    assert "RESPONSE FORMAT (JSON)" not in prompt and "TOOLS (the runner" in prompt


def test_failed_tool_loop_falls_back_to_one_shot(monkeypatch, tmp_path):
    from p2l.authoring import manim_generator as mg

    _patch_probe(monkeypatch)
    svc = _Svc("fail", json.dumps({"content": GOOD, "class_name": "Demo"}))
    res = mg.generate_manim_code(svc, "narration", "anim", 1, "deepseek", audio_duration=8,
                                 tool_workdir=str(tmp_path))
    assert [c[0] for c in svc.calls] == ["tools", "one_shot"]
    assert res["content"] and not res.get("tools_checked")
    assert "IMPLEMENTATION CONTRACT" in svc.calls[1][1]  # cached prefix in one-shot too


def test_tool_calling_can_be_switched_off(monkeypatch, tmp_path):
    from p2l.authoring import manim_generator as mg

    monkeypatch.setenv("P2L_TOOL_CALLING", "0")
    svc = _Svc("submit", json.dumps({"content": GOOD, "class_name": "Demo"}))
    mg.generate_manim_code(svc, "n", "a", 1, "deepseek", tool_workdir=str(tmp_path))
    assert [c[0] for c in svc.calls] == ["one_shot"]


def test_submit_waits_for_a_passing_layout_check_but_never_forever(tmp_path, monkeypatch):
    from p2l.authoring import scene_tools

    box = scene_tools.SceneToolbox.__new__(scene_tools.SceneToolbox)
    box.probes, box.best_compiled, box.last_report, box.last_submit, box.submit_refusals = 1, None, None, None, 0
    ok = {"ok": True, "class_name": "S"}
    monkeypatch.setattr(box, "probe", lambda code, cls=None: (ok, code, None))
    code = "class S: pass"
    assert box.submit(code, "S")[1] is False          # never layout-checked
    key = scene_tools.hashlib.sha1(code.encode()).hexdigest()
    box._layout_seen()[key] = 2                        # checked, still has issues
    assert box.submit(code, "S")[1] is False
    assert box.submit(code, "S")[1] is True            # refusal cap reached
    box.submit_refusals = 0
    box._layout_seen()[key] = 0                        # PASS
    assert box.submit(code, "S")[1] is True
