"""Subprocess entry point: run one generated scene in Manim dry-run mode and
report real timing and on-screen geometry as JSON.

    python scene_probe_runner.py <scene.py> <ClassName> <out.json> <media_dir>

No frames are written. ``Scene.play``/``Scene.wait`` are wrapped to record
when motion happens (from the renderer's own clock) and to snapshot the
bounding boxes of visible text and shapes after every beat. Used by the
``dry_run`` / ``check_layout`` / ``check_timing`` tools in scene_tools.py.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import traceback
import warnings

warnings.filterwarnings("ignore")

TEXT_TYPES = {"Text", "MarkupText", "Paragraph", "_TextTex", "_TexPart", "DecimalNumber",
              "Integer", "MathLabel", "NumericReadout", "Tex", "MathTex", "Title"}


def _visible(m) -> bool:
    try:
        fill = max([float(x) for x in m.get_fill_opacities()] or [0])
        stroke = max([float(x) for x in m.get_stroke_opacities()] or [0])
        return max(fill, stroke) > 0.05 and len(getattr(m, "points", [])) > 0
    except Exception:
        return True


def _box(m):
    try:
        left = m.get_critical_point((-1, 0, 0))[0]
        right = m.get_critical_point((1, 0, 0))[0]
        bottom = m.get_critical_point((0, -1, 0))[1]
        top = m.get_critical_point((0, 1, 0))[1]
        return [round(float(left), 3), round(float(bottom), 3), round(float(right), 3), round(float(top), 3)]
    except Exception:
        return None


def _text_of(m) -> str:
    for attr in ("original_text", "tex_string", "text"):
        value = getattr(m, attr, None)
        if isinstance(value, str) and value.strip():
            return value.strip()[:40]
    return ""


def _walk(mob, texts, depth=0):
    """Collect visible text mobjects, treating each text as atomic."""
    if depth > 12:
        return
    name = type(mob).__name__
    if name in TEXT_TYPES:
        if any(_visible(s) for s in mob.get_family()):
            b = _box(mob)
            if b and (b[2] - b[0]) > 0.01:
                texts.append({"type": name, "text": _text_of(mob), "box": b,
                              "font_size": round(float(getattr(mob, "font_size", 0) or 0), 1)})
        return
    for sub in getattr(mob, "submobjects", []):
        _walk(sub, texts, depth + 1)


def _snapshot(scene):
    texts, shapes, top = [], [], []
    for mob in list(scene.mobjects):
        kind = type(mob).__name__
        box = _box(mob)
        if box and (box[2] - box[0]) + (box[3] - box[1]) > 0.02:
            top.append({"type": kind, "text": _text_of(mob), "box": box})
            if kind not in TEXT_TYPES and any(_visible(s) for s in mob.get_family()):
                shapes.append({"type": kind, "box": box})
        _walk(mob, texts)
    return {"texts": texts[:40], "shapes": shapes[:40], "top": top[:30]}


def main() -> int:
    path, class_name, out_path, media_dir = sys.argv[1:5]
    report = {"ok": False, "beats": [], "snapshots": []}
    try:
        from manim import Scene, Wait, config, tempconfig

        orig_play = Scene.play

        def clock(scene):
            return float(getattr(scene.renderer, "time", 0.0) or 0.0)

        def play(self, *args, **kwargs):
            start = clock(self)
            out = orig_play(self, *args, **kwargs)
            is_wait = bool(args) and all(isinstance(a, Wait) for a in args)
            report["beats"].append({"kind": "wait" if is_wait else "play",
                                    "start": round(start, 3), "end": round(clock(self), 3)})
            if not is_wait and len(report["snapshots"]) < 60:
                report["snapshots"].append({"t": round(clock(self), 3), **_snapshot(self)})
            return out

        Scene.play = play  # Scene.wait plays a Wait animation, so it lands here too

        spec = importlib.util.spec_from_file_location("p2l_probe_scene", path)
        module = importlib.util.module_from_spec(spec)
        with tempconfig({"dry_run": True, "quality": "low_quality", "media_dir": media_dir,
                         "disable_caching": True, "verbosity": "ERROR", "progress_bar": "none"}):
            spec.loader.exec_module(module)
            scene_cls = getattr(module, class_name)
            scene = scene_cls()
            scene.render()
            report["frame"] = [float(config.frame_width), float(config.frame_height)]
            report["total"] = round(clock(scene), 3)
            report["final"] = _snapshot(scene)
        report["ok"] = True
    except BaseException as exc:  # report every failure as data
        tb = traceback.format_exc()
        report["error_type"] = type(exc).__name__
        report["error"] = f"{type(exc).__name__}: {exc}"[:600]
        # Keep the frames that point into the scene file.
        lines = [ln for ln in tb.splitlines() if "p2l_probe_scene" in ln or path in ln]
        report["traceback"] = "\n".join(tb.splitlines()[-12:])
        report["scene_lines"] = lines[-4:]
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
