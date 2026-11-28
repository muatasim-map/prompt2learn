"""Check generated Manim source before rendering."""

import ast


def preflight_manim_source(source: str, class_name: str) -> dict:
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        return {"ok": False, "diagnostics": [{
            "line": error.lineno or 0,
            "message": error.msg,
            "hint": "Fix the Python syntax before rendering.",
        }]}
    if not any(isinstance(node, ast.ClassDef) and node.name == class_name for node in tree.body):
        return {"ok": False, "diagnostics": [{
            "line": 0,
            "message": f"Scene class {class_name} is missing.",
            "hint": "Define the requested scene class.",
        }]}
    return {"ok": True, "diagnostics": []}
