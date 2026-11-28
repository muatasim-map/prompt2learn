"""Deterministic acceptance checks for LLM-produced Manim repairs."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Optional

from p2l.rendering import scene_checks


@dataclass(frozen=True)
class RepairAssessment:
    """Whether a repaired scene is safe to replace the failed candidate."""

    accepted: bool
    reasons: list[str] = field(default_factory=list)


def _scene_base(code: str, class_name: str) -> Optional[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name != class_name:
            continue
        if not node.bases:
            return ""
        base = node.bases[0]
        return base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
    return ""


def _requires_structured_math(scene_intent: Optional[dict]) -> tuple[bool, bool]:
    text = " ".join(str(value or "") for value in (scene_intent or {}).values()).lower()
    matrix = any(token in text for token in ("cramer", "matrix", "determinant", "ax=b"))
    fraction = any(token in text for token in ("fraction", "quotient", "numerator", "denominator"))
    return matrix, fraction


def assess_repair(
    original_code: str,
    repaired_code: str,
    original_class_name: str,
    repaired_class_name: str,
    scene_intent: Optional[dict] = None,
) -> RepairAssessment:
    """Reject repairs that compile by discarding the visual teaching contract."""
    reasons: list[str] = []
    original_facts = scene_checks.analyze_scene_code(original_code)
    repaired_facts = scene_checks.analyze_scene_code(repaired_code)
    if repaired_facts.parse_error:
        reasons.append("repair_unparseable")
        return RepairAssessment(False, reasons)

    if repaired_class_name != original_class_name:
        reasons.append("class_name_changed")
    original_base = _scene_base(original_code, original_class_name)
    repaired_base = _scene_base(repaired_code, repaired_class_name)
    # Initial source-validation repairs can start from syntactically invalid
    # code, where the original base is unknowable. Enforce the invariant only
    # when that original fact exists.
    if original_base and original_base != repaired_base:
        reasons.append("scene_base_changed")
    if repaired_class_name.startswith("Fallback"):
        reasons.append("fallback_scene")

    matrix_required, fraction_required = _requires_structured_math(scene_intent)
    original_lower = original_code.lower()
    repaired_lower = repaired_code.lower()
    if (matrix_required or "matrix_label" in original_lower) and "matrix_label" not in repaired_lower:
        reasons.append("required_matrix_removed")
    if (fraction_required or "fraction_label" in original_lower) and "fraction_label" not in repaired_lower:
        reasons.append("required_fraction_removed")

    if (original_facts.play_call_count >= 2 and repaired_facts.play_call_count
            < max(1, original_facts.play_call_count - 1)):
        reasons.append("animation_beats_dropped")

    if re.search(r"(?:VGroup|Group) of \d+ subobjects", repaired_code):
        reasons.append("placeholder_mobject_label")
    return RepairAssessment(not reasons, reasons)
