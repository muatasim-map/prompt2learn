"""Small, deterministic SRT writer for language-specific lesson captions."""

from __future__ import annotations

from pathlib import Path
from typing import Mapping, Sequence
import json
import shutil

from p2l.core.language_config import normalize_language
from p2l.media.cache_keys import compute_subtitle_cache_key
from p2l.media.media_paths import SUBTITLE_CACHE_DIR


def _timestamp(seconds: float) -> str:
    total_ms = max(0, round(float(seconds or 0) * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    millis = rem % 1000
    seconds_part = rem // 1000
    return f"{hours:02d}:{minutes:02d}:{seconds_part:02d},{millis:03d}"


def write_srt(
    scenes: Sequence[dict],
    durations: Mapping[int, float] | None,
    output_path: str | Path,
    language: str = "en",
) -> Path:
    """Write one caption per scene, preserving Unicode and language identity."""
    language = normalize_language(language)
    cache_payload = json.dumps(
        {"scenes": [str(s.get("text") or "") for s in scenes],
         "durations": dict(durations or {})},
        ensure_ascii=False,
        sort_keys=True,
    )
    cache_path = SUBTITLE_CACHE_DIR / f"{compute_subtitle_cache_key(cache_payload, language)}.srt"
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists():
        shutil.copyfile(cache_path, path)
        return path

    cursor = 0.0
    blocks = []
    for index, scene in enumerate(scenes, 1):
        text = str(scene.get("text") or "").strip()
        if not text:
            continue
        duration = float((durations or {}).get(index) or scene.get("duration") or 2.0)
        end = cursor + max(0.5, duration)
        blocks.append(f"{len(blocks) + 1}\n{_timestamp(cursor)} --> {_timestamp(end)}\n{text}\n")
        cursor = end

    content = "\n".join(blocks)
    path.write_text(content, encoding="utf-8-sig")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, cache_path)
    return path


__all__ = ["write_srt"]
