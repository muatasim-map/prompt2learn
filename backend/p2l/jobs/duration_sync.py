"""Pure source transforms that pin a scene's runtime to its measured narration."""

from __future__ import annotations
import ast
from pathlib import Path
from typing import Optional


def _cap_terminal_wait(code_content: str, target_seconds: float) -> str:
    """Cap a final numeric ``self.wait`` at the narration boundary.

    Generated scenes sometimes get the animation arithmetic right and then add
    a long final hold anyway. The old duration shim could only add time, so that
    hold pushed every following scene later than its narration. Replacing only
    the terminal hold preserves every explanatory animation while preventing
    the overrun.
    """
    try:
        tree = ast.parse(code_content)
    except SyntaxError:
        return code_content

    terminal = None
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        construct = next(
            (
                item for item in node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == "construct"
            ),
            None,
        )
        if not construct or not construct.body:
            continue
        candidate = construct.body[-1]
        if not isinstance(candidate, ast.Expr) or not isinstance(candidate.value, ast.Call):
            continue
        call = candidate.value
        if (
            isinstance(call.func, ast.Attribute)
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == "self"
            and call.func.attr == "wait"
            and call.args
            and isinstance(call.args[0], ast.Constant)
            and isinstance(call.args[0].value, (int, float))
        ):
            terminal = candidate
            requested = float(call.args[0].value)
            break

    if terminal is None:
        return code_content

    lines = code_content.splitlines()
    original = lines[terminal.lineno - 1]
    indent = original[: len(original) - len(original.lstrip())]
    replacement = [
        f"{indent}# Cap the terminal hold at the measured narration boundary.",
        f"{indent}_p2l_before_hold = (self.renderer.time if "
        f"(hasattr(self, 'renderer') and self.renderer) else self.time)",
        f"{indent}_p2l_hold_remaining = max(0.0, {target_seconds:.4f} - _p2l_before_hold)",
        f"{indent}if _p2l_hold_remaining > 0:",
        f"{indent}    self.wait(min({requested:.4f}, _p2l_hold_remaining))",
    ]
    end = terminal.end_lineno or terminal.lineno
    lines[terminal.lineno - 1:end] = replacement
    return "\n".join(lines)


def _locate_construct_method(code_content: str) -> Optional[tuple[int, str]]:
    """Return (line index after ``construct``'s body, body indentation).

    Uses the AST so helpers such as ``construct_hexagon``, nested defs or a
    duplicated module cannot be mistaken for the rendered ``Scene.construct``;
    the old line scan spliced into the gap between duplicated copies and broke
    indentation (job 2df81194, scenes 5/7/9).
    """
    import ast

    try:
        tree = ast.parse(code_content)
    except SyntaxError:
        return None
    lines = code_content.splitlines()
    found = None
    # Models sometimes emit the whole module twice; Python binds the LAST
    # top-level class definition, so the sync must go into that one.
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "construct" and item.body:
                first = lines[item.body[0].lineno - 1]
                found = (item.end_lineno, first[: len(first) - len(first.lstrip())])
    return found


def append_duration_sync(
    code_content: str,
    audio_duration: Optional[float],
    timing_path: Optional[Path] = None,
) -> str:
    """Align the scene to the narration length, and RECORD how much was padded.

    Exact audio/video sync is preserved (the remainder is still waited out), but
    the pre-pad animation length is written to ``timing_path`` so the pipeline can
    detect a frozen tail and regenerate the scene with more visual beats instead
    of silently shipping a still frame. Padding is the fallback, never the plan.
    """
    if not audio_duration:
        return code_content

    code_content = _cap_terminal_wait(code_content, float(audio_duration))
    lines = code_content.splitlines()
    located = _locate_construct_method(code_content)
    if located is None:
        return code_content
    insert_idx, indentation = located

    timing_literal = repr(str(timing_path).replace("\\", "/")) if timing_path else "None"
    sync_code = f"""
{indentation}# Programmatic duration sync to match audio exactly (records pad length)
{indentation}try:
{indentation}    _curr_time = self.renderer.time if (hasattr(self, 'renderer') and self.renderer) else self.time
{indentation}    _target = {audio_duration:.4f}
{indentation}    _pad = max(0.0, _target - _curr_time)
{indentation}    _timing_path = {timing_literal}
{indentation}    if _timing_path:
{indentation}        try:
{indentation}            import json as _json
{indentation}            with open(_timing_path, 'w', encoding='utf-8') as _tf:
{indentation}                _json.dump({{'animation_seconds': round(float(_curr_time), 3),
{indentation}                            'target_seconds': round(float(_target), 3),
{indentation}                            'pad_seconds': round(float(_pad), 3)}}, _tf)
{indentation}        except Exception:
{indentation}            pass
{indentation}    if _pad > 0:
{indentation}        self.wait(_pad)
{indentation}except Exception:
{indentation}    pass
"""
    lines.insert(insert_idx, sync_code)
    return "\n".join(lines)
