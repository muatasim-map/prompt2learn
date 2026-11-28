import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


from p2l.authoring import manim_generator
from p2l.core.schemas import ScriptValidationError, parse_manim_code_from_text

VALID = "from manim import *\n\nclass S(Scene):\n    def construct(self):\n        self.play(Create(Square()))\n"
BROKEN = "from manim import *\n\nclass S(Scene):\n    def construct(self):\n        self.play(Create(Square(), run_time=1, Circle()))\n"


def test_raw_newlines_and_tabs_inside_json_string_are_accepted():
    # Job 177d7bde scene 3: "invalid JSON: Invalid control character".
    raw = '{"class_name": "S", "content": "' + VALID.replace("    ", "\t") + '"}'
    with pytest.raises(json.JSONDecodeError):
        json.loads(raw)
    code = parse_manim_code_from_text(raw)
    assert code.class_name == "S"


def test_prose_around_json_is_ignored():
    raw = "Here is the scene:\n" + json.dumps({"class_name": "S", "content": VALID}) + "\nHope this helps."
    assert parse_manim_code_from_text(raw).class_name == "S"


def test_backticks_inside_code_string_do_not_truncate_json():
    content = VALID + "        # ```not a fence```\n"
    raw = json.dumps({"class_name": "S", "content": content})
    assert parse_manim_code_from_text(raw).content == content


def test_syntax_error_reports_offending_source_lines():
    raw = json.dumps({"class_name": "S", "content": BROKEN})
    with pytest.raises(ScriptValidationError) as info:
        parse_manim_code_from_text(raw)
    message = str(info.value)
    assert "positional argument follows keyword argument" in message
    assert "L5: self.play(Create(Square(), run_time=1, Circle()))" in message


class _Service:
    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []

    def generate(self, *, prompt, **_):
        self.prompts.append(prompt)
        return SimpleNamespace(text=self.replies.pop(0), model="fake")


def test_second_repair_works_on_the_invalid_first_repair(monkeypatch):
    monkeypatch.setattr(
        manim_generator, "assess_repair",
        lambda *a, **k: SimpleNamespace(accepted=True, reasons=[]),
    )
    first = json.dumps({"class_name": "S", "content": BROKEN})
    second = json.dumps({"class_name": "S", "content": VALID})
    service = _Service([first, second])
    out = manim_generator.fix_manim_code(
        service=service, original_code="ORIGINAL_SOURCE_MARKER", error_message="NameError: x",
        class_name="S", provider="fake",
    )
    assert out and out["content"] == VALID
    assert len(service.prompts) == 2
    assert "Circle()))" in service.prompts[1]          # repairs the candidate
    assert "ORIGINAL_SOURCE_MARKER" not in service.prompts[1]
    assert "positional argument follows keyword" in service.prompts[1]
