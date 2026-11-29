"""Scene tool loop: fewer wasted rounds, better fallback, invented colour names."""
from p2l.authoring.scene_tools import SceneToolbox
from p2l.authoring.style_enforcer import enforce_style, snap_colors

CLEAN = {"ok": True, "total": 8.0,
         "beats": [{"kind": "play", "start": 0, "end": 7.5}, {"kind": "wait", "start": 7.5, "end": 8.0}],
         "snapshots": [{"t": 1.0, "texts": [{"type": "Text", "text": "Lift", "box": [-1, -0.2, 1, 0.2], "font_size": 36}]}],
         "final": {"texts": [], "shapes": [], "top": []}}
MESSY = dict(CLEAN, snapshots=[{"t": 1.0, "texts": [
    {"type": "Text", "text": "A", "box": [-1, -0.2, 1, 0.2], "font_size": 36},
    {"type": "Text", "text": "B", "box": [-0.8, -0.2, 1.2, 0.2], "font_size": 36}]}])

CODE_A = "from manim import *\nclass S(Scene):\n    def construct(self):\n        self.add(Text('a'))\n"
CODE_B = CODE_A.replace("'a'", "'b'")
CODE_C = CODE_A.replace("'a'", "'c'")


def _box(tmp_path, reports):
    it = iter(reports)

    def runner(path, cls):
        return dict(next(it))

    return SceneToolbox(tmp_path, 1, 8.0, runner=runner)


def test_dry_run_returns_compile_layout_and_timing_in_one_report(tmp_path):
    out = _box(tmp_path, [CLEAN]).dry_run(CODE_A)
    assert out.startswith("PASS: compiles.")
    assert "LAYOUT: PASS" in out and "TIMING: Scene runs" in out


def test_one_clean_dry_run_is_enough_for_submit(tmp_path):
    box = _box(tmp_path, [CLEAN])
    box.dry_run(CODE_A)
    msg, accepted = box.submit(CODE_A, "S")
    assert accepted and msg == "ACCEPTED"


def test_dry_run_failure_is_just_the_error(tmp_path):
    box = _box(tmp_path, [{"ok": False, "error": "NameError: x", "error_type": "NameError"}])
    out = box.dry_run(CODE_A)
    assert out.startswith("FAIL: NameError") and "LAYOUT" not in out


def test_best_compiled_is_the_version_with_fewest_layout_issues(tmp_path):
    box = _box(tmp_path, [CLEAN, MESSY, MESSY])
    box.check_layout(CODE_A)            # 0 issues
    box.check_layout(CODE_B)            # overlap -> issues
    box.probe(CODE_C)                   # newest, never checked
    assert box.best_compiled["content"].count("'a'") == 1


def test_unchecked_newer_code_is_kept_when_nothing_was_measured(tmp_path):
    box = _box(tmp_path, [CLEAN, CLEAN])
    box.probe(CODE_A)
    box.probe(CODE_B)
    assert "'b'" in box.best_compiled["content"]


def test_invented_colour_names_snap_to_the_palette_instead_of_failing():
    code, swaps = snap_colors("a = ORANGE_D\nb = CYAN\nc = AMBER\nd = BLUE_C\n")
    assert "ORANGE_D" not in code and "CYAN" not in code and "AMBER" not in code
    assert len(swaps) == 4
    styled, _ = enforce_style("from manim import *\nclass S(Scene):\n    def construct(self):\n"
                              "        self.add(Circle(color=ORANGE_D))\n")
    assert "ORANGE_D" not in styled


def test_real_manim_shade_names_are_not_treated_as_invented():
    from p2l.authoring.style_enforcer import _manim_color_names, invented_shade_base

    names = _manim_color_names()
    assert invented_shade_base("BLUE_C", names) is None
    assert invented_shade_base("ORANGE_D", names) == "ORANGE"


def test_retry_waits_for_the_servers_retry_hint_not_a_fixed_backoff():
    from p2l.llm.llm_tools import MAX_RETRY_WAIT_SECONDS, retry_wait_seconds

    class Quota429(Exception):
        pass

    hinted = Quota429("429 RESOURCE_EXHAUSTED {'retryDelay': '30s'}")
    assert retry_wait_seconds(hinted, 1) == 32
    assert retry_wait_seconds(Quota429("429 RESOURCE_EXHAUSTED {'retryDelay': '900s'}"), 1) == MAX_RETRY_WAIT_SECONDS
    assert retry_wait_seconds(Quota429("boom"), 2) == 16


def test_tool_loop_retries_a_rate_limit_then_succeeds(monkeypatch):
    from p2l.llm import llm_tools
    from p2l.llm.errors import CAT_RATE_LIMIT

    sleeps, calls = [], []
    monkeypatch.setattr(llm_tools.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(llm_tools, "_categorize", lambda exc: CAT_RATE_LIMIT)

    class Svc:
        def _concurrency_guard(self):
            import contextlib
            return contextlib.nullcontext()

        def _emit(self, **kw):
            pass

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("429 {'retryDelay': '20s'}")
        return "ok"

    assert llm_tools._with_retry(Svc(), flaky, provider="gemini", model="m", role="animation") == "ok"
    assert sleeps == [22, 22]


def test_near_static_and_edge_clipped_scenes_are_repaired_without_advisory_mode():
    from p2l.quality import visual_qa
    from p2l.rendering.scene_render_policy import visual_repair_reason

    for flag in (visual_qa.FLAG_NO_CHANGE, visual_qa.FLAG_EDGE_CLIP):
        got = visual_repair_reason({"flags": [flag], "blank": False}, 10.0, allow_advisory=False)
        assert got and "Visual QA found" in got[1]
    assert visual_repair_reason({"flags": [visual_qa.FLAG_LONG_STATIC_RUN]}, 10.0) is None
