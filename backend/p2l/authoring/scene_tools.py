"""Tools a scene-coding model can call to check its own Manim code.

The runner executes every tool; the model only sees measured facts:

* ``dry_run``      compile the scene without rendering frames: pass, or the exact
                   error with the offending source lines;
* ``check_layout`` text/shape geometry measured from the real scene: text outside
                   the safe frame, overlapping labels, too-small text, and any
                   storyboard "must show" item that never appears;
* ``check_timing`` seconds of real motion against the narration, and the frozen
                   tail that the runner would pad with a still frame;
* ``submit``       the final code. Accepted only if it validates and compiles.

``dry_run``, ``check_layout`` and ``check_timing`` share one probe per code
version (about 4 s, no frames written). The tools only report; they never edit
motion. Every limit is a constant here so behaviour is bounded and testable.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from p2l.llm.llm_tools import ToolSpec
from p2l.rendering.manim_preflight import preflight_manim_source
from p2l.core.schemas import ScriptValidationError, parse_manim_code
from p2l.authoring.style_enforcer import enforce_style

SAFE_X, SAFE_Y = 6.5, 3.5          # matches the prompt's safe margins
EDGE_TOLERANCE = 0.25              # to_edge() titles sit ~0.1 past the safe line
FRAME_X, FRAME_Y = 7.11, 4.0       # beyond this the text is cut off
MIN_FONT_SIZE = 22
OVERLAP_FRACTION = 0.15            # of the smaller label's area
FREEZE_FLAG_SECONDS = 1.5          # frozen tail worth reporting
MAX_PROBES = 6                     # real compiles per scene
PROBE_TIMEOUT = 90
MAX_ISSUES = 6
MAX_SUBMIT_REFUSALS = 2            # layout gate: refuse submit at most this often

_CODE_PARAM = {
    "type": "object",
    "properties": {"code": {"type": "string", "description": "Complete Python source of the scene."}},
    "required": ["code"],
}

TOOL_SPECS: List[ToolSpec] = [
    ToolSpec("dry_run",
             "Compile the scene without rendering. Returns pass, or the exact error and source lines.",
             _CODE_PARAM),
    ToolSpec("check_layout",
             "Measure the real scene geometry: text outside the safe frame, overlapping labels, "
             "text smaller than 22, and storyboard must-show items that never appear.",
             _CODE_PARAM),
    ToolSpec("check_timing",
             "Measure seconds of real motion against the narration and report any frozen tail.",
             _CODE_PARAM),
    ToolSpec("submit",
             "Submit the final scene code. Accepted only if it validates and compiles.",
             {"type": "object",
              "properties": {"code": {"type": "string"},
                             "class_name": {"type": "string", "description": "Scene subclass name."}},
              "required": ["code", "class_name"]}),
]

TOOL_INSTRUCTIONS = """TOOLS (the runner executes them; they only report measured facts):
- dry_run(code): compile check, no rendering. When it compiles it ALSO returns the layout and timing reports.
- check_layout(code): text outside the safe frame, overlapping labels, text under 22, missing must-show items.
- check_timing(code): real motion seconds vs the narration, and any frozen tail.
- submit(code, class_name): the final answer.
Workflow: write the scene and call dry_run on it (one report: compile, layout, timing),
fix what it reports, then call dry_run again on the FIXED code and submit once LAYOUT prints PASS:
submit is refused until check_layout passes for that exact code. Do not put the code in plain text. At most
{rounds} rounds; submit before the last one. The runner pads any time left after your
last motion with a still frame, so spread your animation across the narration instead."""


def _scene_class(code: str) -> Optional[str]:
    import ast

    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    name = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            name = node.name
    return name


def _with_primitives_import(code: str) -> str:
    lines = code.splitlines()
    at = next((i + 1 for i, ln in enumerate(lines) if ln.strip().startswith("from manim import")), 0)
    lines.insert(at, "from visual_primitives import *")
    return "\n".join(lines)


def _intersection_fraction(a: list, b: list) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return (w * h) / smaller if smaller > 0 else 0.0


def _numbered(code: str, lines: List[int], radius: int = 1) -> str:
    src = code.splitlines()
    out = []
    for line in lines[:2]:
        for n in range(max(1, line - radius), min(len(src), line + radius) + 1):
            out.append(f"  L{n}: {src[n - 1].strip()[:140]}")
    return "\n".join(out)


class SceneToolbox:
    """Executes the scene tools for one scene. One instance per scene."""

    def __init__(
        self,
        work_dir: Path,
        scene_index: int,
        audio_duration: Optional[float],
        must_show: Optional[List[str]] = None,
        runner: Optional[Callable[[Path, str], dict]] = None,
    ) -> None:
        self.work_dir = Path(work_dir)
        self.scene_index = scene_index
        self.audio_duration = float(audio_duration) if audio_duration else None
        self.must_show = [m for m in (must_show or []) if isinstance(m, str) and m.strip()]
        self._runner = runner or self._run_probe
        self._cache: Dict[str, dict] = {}
        self.probes = 0
        self.last_submit: Optional[dict] = None
        self.submit_refusals = 0
        self.best_compiled: Optional[dict] = None  # compiled code with the fewest layout issues
        self._best_issues: Optional[int] = None
        self.last_report: Optional[dict] = None

    # ----- probe ---------------------------------------------------------- #
    def _run_probe(self, path: Path, class_name: str) -> dict:
        from p2l.rendering.concat_video import _manim_env, _run_process_tree

        out_path = path.with_suffix(".probe.json")
        media = self.work_dir / f"_probe_media_{self.scene_index}"
        runner = Path(__file__).resolve().parents[1] / "rendering" / "scene_probe_runner.py"
        try:
            out_path.unlink()
        except OSError:
            pass
        try:
            _run_process_tree(
                [sys.executable, str(runner), str(path), class_name, str(out_path), str(media)],
                timeout=PROBE_TIMEOUT, env=_manim_env(self.work_dir),
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error_type": "Timeout",
                    "error": f"Timeout: the scene did not finish building within {PROBE_TIMEOUT}s "
                             "(too many objects or per-frame updates)."}
        except Exception as exc:
            return {"ok": False, "error_type": type(exc).__name__, "error": str(exc)[:300]}
        try:
            return json.loads(out_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"ok": False, "error_type": "ProbeFailed", "error": "probe produced no report"}

    def probe(self, code: str, class_name: Optional[str] = None) -> Tuple[dict, str, Optional[str]]:
        """Return (report, styled_code, early_error). Cached per code version."""
        code, _ = enforce_style(code)
        syntax = preflight_manim_source(code, "")
        if not syntax["ok"] and syntax["diagnostics"][0]["line"]:
            d = syntax["diagnostics"][0]
            detail = _numbered(code, [d["line"]])
            return {}, code, f"FAIL: SyntaxError line {d['line']}: {d['message']}\n{detail}"
        cls = class_name or _scene_class(code) or ""
        # Same deterministic validation/fixes the render path applies.
        try:
            code = parse_manim_code({"content": code, "class_name": cls}).content
        except ScriptValidationError as exc:
            if "visual_primitives helper(s) used without import" not in str(exc):
                return {}, code, f"FAIL: {str(exc)[:500]}"
            code = _with_primitives_import(code)
            try:
                code = parse_manim_code({"content": code, "class_name": cls}).content
            except ScriptValidationError as exc2:
                return {}, code, f"FAIL: {str(exc2)[:500]}"
        key = hashlib.sha1(code.encode("utf-8")).hexdigest()
        if key in self._cache:
            return self._cache[key], code, None
        check = preflight_manim_source(code, cls)
        if not check["ok"]:
            d = check["diagnostics"][0]
            detail = _numbered(code, [d["line"]]) if d.get("line") else ""
            return {}, code, f"FAIL: line {d['line']}: {d['message']}. {d['hint']}\n{detail}".rstrip()
        if self.probes >= MAX_PROBES:
            return {}, code, f"FAIL: probe budget used ({MAX_PROBES}). Submit your best code now."
        self.probes += 1
        path = self.work_dir / f"_probe_scene_{self.scene_index}.py"
        path.write_text(code, encoding="utf-8")
        report = self._runner(path, cls)
        report["class_name"] = cls
        self._cache[key] = report
        if report.get("ok"):
            # Prefer code whose layout issues are known and fewest; a new,
            # unchecked version only replaces one with known issues if none known.
            if self.best_compiled is None or self._best_issues is None:
                self.best_compiled = {"content": code, "class_name": cls}
            self.last_report = report
        return report, code, None

    def ending_summary(self, limit: int = 8) -> str:
        """Objects on screen at the end of the accepted scene (for continuity)."""
        report = self.last_report or {}
        items = []
        for obj in (report.get("final", {}) or {}).get("top", [])[:limit]:
            x0, y0, x1, y1 = obj["box"]
            label = f" '{obj['text']}'" if obj.get("text") else ""
            items.append(f"{obj['type']}{label} at ({(x0 + x1) / 2:.1f}, {(y0 + y1) / 2:.1f}) "
                         f"size {x1 - x0:.1f}x{y1 - y0:.1f}")
        return "; ".join(items)

    # ----- tools ---------------------------------------------------------- #
    def _error_text(self, report: dict, code: str) -> str:
        scene_lines = []
        for entry in report.get("scene_lines", []):
            import re
            m = re.search(r"line (\d+)", entry)
            if m:
                scene_lines.append(int(m.group(1)))
        detail = _numbered(code, scene_lines)
        tail = (report.get("traceback") or "").splitlines()[-4:]
        return f"FAIL: {report.get('error', 'scene failed')}\n" + (detail + "\n" if detail else "") + \
            ("\n".join(tail) if not detail else "")

    def dry_run(self, code: str) -> str:
        """Compile, and when it compiles also report layout and timing in one go.

        The model used to spend one round on each of dry_run, check_layout and
        check_timing; one combined report leaves the rounds for fixing.
        """
        report, code, early = self.probe(code)
        if early:
            return early
        if not report.get("ok"):
            return self._error_text(report, code).rstrip()
        head = f"PASS: compiles. {report.get('total', 0):.1f}s of motion, {len(report.get('beats', []))} beats."
        return "\n".join([head, "LAYOUT: " + self.check_layout(code), "TIMING: " + self.check_timing(code)])

    def check_layout(self, code: str) -> str:
        report, code, early = self.probe(code)
        if early:
            return early
        if not report.get("ok"):
            return self._error_text(report, code).rstrip()
        issues: List[str] = []
        seen = set()
        snapshots = report.get("snapshots", []) + [{"t": report.get("total", 0), **report.get("final", {})}]

        def add(msg: str, key=None) -> None:
            key = key or msg
            if key not in seen and len(issues) < MAX_ISSUES:
                seen.add(key)
                issues.append(msg)

        shown_text = set()
        for snap in snapshots:
            texts = snap.get("texts", [])
            t = snap.get("t", 0)
            for item in texts:
                label = item.get("text") or item.get("type")
                shown_text.add((item.get("text") or "").lower())
                x0, y0, x1, y1 = item["box"]
                lim_x, lim_y = SAFE_X + EDGE_TOLERANCE, SAFE_Y + EDGE_TOLERANCE
                clipped = x0 < -FRAME_X or x1 > FRAME_X or y0 < -FRAME_Y or y1 > FRAME_Y
                if clipped or x0 < -lim_x or x1 > lim_x or y0 < -lim_y or y1 > lim_y:
                    kind = "CLIPPED (cut off by the frame)" if clipped else "OUTSIDE safe frame"
                    add(f"{kind}: '{label}' box x[{x0:.1f},{x1:.1f}] y[{y0:.1f},{y1:.1f}] at t={t:.1f}s; "
                        f"keep text within x +/-{SAFE_X}, y +/-{SAFE_Y} (move or scale it).", key=("out", label))
                fs = item.get("font_size") or 0
                if 0 < fs < MIN_FONT_SIZE:
                    add(f"TOO SMALL: '{label}' font_size {fs:.0f}; use at least {MIN_FONT_SIZE}.", key=("small", label))
            for i in range(len(texts)):
                for j in range(i + 1, len(texts)):
                    frac = _intersection_fraction(texts[i]["box"], texts[j]["box"])
                    if frac > OVERLAP_FRACTION:
                        a = texts[i].get("text") or texts[i]["type"]
                        b = texts[j].get("text") or texts[j]["type"]
                        add(f"OVERLAP {frac:.0%}: '{a}' and '{b}' at t={t:.1f}s; separate them "
                            "(next_to, shift, or remove one before showing the other).", key=("overlap", a, b))
        corpus = " ".join(shown_text)
        for needle in self.must_show:
            words = [w for w in needle.lower().replace("-", " ").split() if len(w) > 2]
            if words and not any(w in corpus for w in words):
                add(f"MISSING must-show item: '{needle}' never appears as visible text; "
                    "show it as a labelled object (a drawn object counts when it carries that label).")
        try:
            from p2l.rendering import scene_checks

            facts = scene_checks.analyze_scene_code(code)
            if not facts.parse_error and scene_checks.needs_motion_revision(facts):
                gone = ", ".join(facts.discarded_names[:3]) or f"{facts.fadeout_count} objects"
                add(f"NO TRANSFORM: objects are faded out and rebuilt ({gone}); transform the existing "
                    "object into its next state (Transform/ReplacementTransform/TransformFromCopy).")
            if not facts.parse_error and facts.text_morphs:
                pairs = ", ".join(f"{a}->{b}" for _v, a, b in facts.text_morphs[:2])
                add(f"TEXT SMEAR: Transform between different Text objects ({pairs}) overprints glyphs; "
                    "use FadeOut/FadeIn or TransformMatchingShapes for related labels.")
        except Exception:
            pass
        self._layout_seen()[hashlib.sha1(code.encode("utf-8")).hexdigest()] = len(issues)
        if self._best_issues is None or len(issues) <= self._best_issues:
            self._best_issues = len(issues)
            cls = report.get("class_name") or _scene_class(code) or ""
            self.best_compiled = {"content": code, "class_name": cls}
        if not issues:
            return "PASS: no overlaps, nothing outside the safe frame, text sizes fine."
        return f"{len(issues)} issue(s):\n- " + "\n- ".join(issues)

    def check_timing(self, code: str) -> str:
        report, code, early = self.probe(code)
        if early:
            return early
        if not report.get("ok"):
            return self._error_text(report, code).rstrip()
        beats = report.get("beats", [])
        motion = [b for b in beats if b["kind"] == "play"]
        total = float(report.get("total", 0))
        last_motion_end = max([b["end"] for b in motion], default=0.0)
        explicit_wait = sum(b["end"] - b["start"] for b in beats if b["kind"] == "wait")
        lines = [f"Scene runs {total:.1f}s; motion ends at {last_motion_end:.1f}s; "
                 f"{explicit_wait:.1f}s are explicit waits."]
        target = self.audio_duration
        if target:
            tail = max(0.0, target - last_motion_end)
            lines.append(f"Narration is {target:.1f}s.")
            if total > target * 1.05:
                lines.append(f"TOO LONG: {total - target:.1f}s over the narration. Shorten run_times or waits.")
            if tail > FREEZE_FLAG_SECONDS:
                lines.append(f"FROZEN TAIL: {tail:.1f}s after the last motion the screen is still. "
                             "Spread animation across the narration, or add a meaningful final beat.")
            if total <= target * 1.05 and tail <= FREEZE_FLAG_SECONDS:
                lines.append("PASS: motion fills the narration.")
        else:
            lines.append("No narration length known; no frozen-tail check.")
        return "\n".join(lines)

    def _layout_seen(self) -> dict:
        if not hasattr(self, "_layout_results"):
            self._layout_results = {}
        return self._layout_results

    def submit(self, code: str, class_name: str) -> Tuple[str, bool]:
        report, styled, early = self.probe(code, class_name or None)
        if early:
            return "REJECTED: " + early, False
        if not report.get("ok"):
            return "REJECTED: " + self._error_text(report, styled).rstrip(), False
        # Layout gate: only code whose exact version passed check_layout is
        # accepted, but never more than MAX_SUBMIT_REFUSALS refusals, and not
        # once the probe budget is spent (the scene must still ship).
        seen = self._layout_seen()
        issues = seen.get(hashlib.sha1(styled.encode("utf-8")).hexdigest())
        if issues != 0 and self.submit_refusals < MAX_SUBMIT_REFUSALS and self.probes < MAX_PROBES:
            self.submit_refusals += 1
            why = ("this exact code has not been through check_layout" if issues is None
                   else f"check_layout still reports {issues} issue(s) for this exact code")
            return (f"REJECTED: {why}. Fix the issues, call check_layout on the final code, and "
                    "submit only when it prints PASS."), False
        self.last_submit = {"content": styled, "class_name": report.get("class_name") or class_name}
        self.last_report = report
        return "ACCEPTED", True

    # ----- executor for the loop ----------------------------------------- #
    def execute(self, name: str, args: dict) -> Tuple[str, bool]:
        code = args.get("code")
        if not isinstance(code, str) or not code.strip():
            return "Missing `code` argument: pass the complete Python source.", False
        if name == "dry_run":
            return self.dry_run(code), False
        if name == "check_layout":
            return self.check_layout(code), False
        if name == "check_timing":
            return self.check_timing(code), False
        if name == "submit":
            return self.submit(code, str(args.get("class_name") or ""))
        return f"Unknown tool {name}", False


__all__ = ["SceneToolbox", "TOOL_INSTRUCTIONS", "TOOL_SPECS"]
