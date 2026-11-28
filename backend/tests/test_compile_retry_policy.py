from p2l.jobs import video_generator as vg
from p2l.rendering import scene_render_policy as render_policy
from types import SimpleNamespace

from p2l.media.media_paths import JobWorkspace


def test_compile_error_signature_ignores_unstable_traceback_context():
    first = "Traceback line 10\nIndentationError: unexpected indent"
    second = "Traceback line 99\nIndentationError: unexpected indent"

    assert vg._compile_error_signature(first) == vg._compile_error_signature(second)


def test_compile_error_signature_distinguishes_different_failures():
    indentation = "IndentationError: unexpected indent"
    missing_name = "NameError: name 'CYAN' is not defined"

    assert vg._compile_error_signature(indentation) != vg._compile_error_signature(missing_name)


def test_exhausted_timeout_uses_bounded_fallback_instead_of_failing_video():
    assert vg._should_use_fallback_card("Timeout: compilation exceeded 120 seconds") is True


def test_non_timeout_compile_failure_can_use_emergency_fallback():
    assert vg._should_use_fallback_card("NameError: name 'Circle' is not defined") is True


def test_emergency_fallbacks_are_not_eligible_for_shared_scene_cache():
    assert render_policy.should_cache_rendered_scene("LessonScene4") is True
    assert render_policy.should_cache_rendered_scene("FallbackCardScene4") is False
    assert render_policy.should_cache_rendered_scene("FallbackValveScene4") is False


def test_fallback_uses_reviewed_scene_text_instead_of_english_generic_labels():
    code, _ = render_policy.generate_fallback_card_code(
        4,
        {"objective": "Storyboard-only summary"},
        7.0,
        "ta",
        scene={
            "chapter": "மோட்டார் எப்படி சுழலுகிறது",
            "objective": "காந்த விசை கம்பியைத் தள்ளுகிறது",
        },
    )

    assert "மோட்டார் எப்படி சுழலுகிறது" in code
    assert "காந்த விசை கம்பியைத் தள்ளுகிறது" in code
    assert "Key Conceptual Point" not in code


def test_repeated_timeout_keeps_placeholder_out_of_the_video(
    monkeypatch, tmp_path,
):
    ws = JobWorkspace("timeout-fallback", base_dir=tmp_path).create()
    compile_calls = []

    monkeypatch.setattr(vg, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(vg, "_write_job_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(vg, "_apply_motion_gate", lambda **kwargs: (
        kwargs["code"], kwargs["class_name"]
    ))
    monkeypatch.setattr(vg, "_apply_text_morph_gate", lambda **kwargs: (
        kwargs["code"], kwargs["class_name"]
    ))
    monkeypatch.setattr(vg.manim_generator, "generate_manim_code", lambda **kwargs: {
        "content": "from manim import *\nclass Demo(Scene):\n    def construct(self): pass",
        "class_name": "Demo",
        "model": "test-model",
        "raw_received": True,
    })
    monkeypatch.setattr(vg.manim_generator, "fix_manim_code", lambda **kwargs: {
        "content": "from manim import *\nclass Demo(Scene):\n    def construct(self): pass",
        "class_name": "Demo",
    })

    def fake_compile(code_path, class_name, media_dir, **kwargs):
        compile_calls.append(class_name)
        return None, "Timeout: compilation exceeded 120 seconds"

    monkeypatch.setattr(vg, "compile_video", fake_compile)

    result, _, class_name, failure = vg._generate_and_compile(
        ws=ws,
        service=SimpleNamespace(roles=SimpleNamespace(animation="test-model")),
        provider="gemini",
        client=None,
        index=1,
        total=1,
        job_id="timeout-fallback",
        scene={"text": "lesson", "animation": "diagram"},
        audio_duration=8.0,
        previous_context=None,
        storyboard_entry={"objective": "Explain the key relationship"},
        global_style="",
        ledger_summary="",
    )

    assert result is None
    assert class_name == "Demo"
    assert failure["error_category"] == "render_failed"
    assert compile_calls == ["Demo", "Demo"]


def test_compile_attempts_are_routed_through_the_scheduler(monkeypatch, tmp_path):
    ws = JobWorkspace("scheduler-route", base_dir=tmp_path).create()
    admitted = []

    class RecordingScheduler:
        def compile(self, scene_index, kind, operation):
            admitted.append((scene_index, kind))
            return operation()

    monkeypatch.setattr(vg, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(vg, "_write_job_log", lambda *args, **kwargs: None)
    monkeypatch.setattr(vg, "_apply_motion_gate", lambda **kwargs: (
        kwargs["code"], kwargs["class_name"]
    ))
    monkeypatch.setattr(vg, "_apply_text_morph_gate", lambda **kwargs: (
        kwargs["code"], kwargs["class_name"]
    ))
    monkeypatch.setattr(vg.manim_generator, "generate_manim_code", lambda **kwargs: {
        "content": "from manim import *\nclass Demo(Scene):\n    def construct(self): pass",
        "class_name": "Demo", "model": "test-model", "raw_received": True,
    })

    output = tmp_path / "scene.mp4"
    output.write_bytes(b"video")
    monkeypatch.setattr(vg, "compile_video", lambda *args, **kwargs: (str(output), None))

    result, _, _, failure = vg._generate_and_compile(
        ws=ws,
        service=SimpleNamespace(roles=SimpleNamespace(animation="test-model")),
        provider="gemini", client=None, index=1, total=1, job_id="scheduler-route",
        scene={"text": "lesson", "animation": "diagram"}, audio_duration=8.0,
        previous_context=None, storyboard_entry=None, global_style="", ledger_summary="",
        compile_scheduler=RecordingScheduler(),
    )

    assert result == str(output)
    assert failure is None
    assert admitted == [(1, "primary")]
