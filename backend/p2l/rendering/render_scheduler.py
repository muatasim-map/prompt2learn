"""Bounded admission control for CPU-heavy Manim compilation.

The video workflow may generate code concurrently, but launching multiple
compilers after a timeout makes recovery slower and less reliable on a local
machine.  This scheduler deliberately has one small responsibility: decide
when a compile callback may run.  It owns no jobs, files, or subprocesses.
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Optional, TypeVar

from p2l.rendering.scene_render_policy import is_timeout_error


T = TypeVar("T")


class RenderScheduler:
    """Give fallback work exclusive access and degrade safely after timeouts."""

    def __init__(
        self,
        max_normal_compiles: int = 1,
        event_sink: Optional[Callable[[dict], None]] = None,
    ) -> None:
        self._max_normal_compiles = max(1, int(max_normal_compiles))
        self._normal_limit = self._max_normal_compiles
        self._event_sink = event_sink
        self._condition = threading.Condition()
        self._active = 0
        self._exclusive = False
        self._waiting_fallbacks = 0
        self._mode = "healthy"
        self._total_compiles = 0
        self._fallback_compiles = 0
        self._timeout_count = 0
        self._peak_active_compiles = 0

    def snapshot(self) -> dict:
        """Return a stable, diagnostic-only view safe to store in job metadata."""
        with self._condition:
            return {
                "mode": self._mode,
                "normal_limit": self._normal_limit,
                "active_compiles": self._active,
                "waiting_fallbacks": self._waiting_fallbacks,
                "exclusive_compile": self._exclusive,
                "total_compiles": self._total_compiles,
                "fallback_compiles": self._fallback_compiles,
                "timeout_count": self._timeout_count,
                "peak_active_compiles": self._peak_active_compiles,
            }

    def compile(self, scene_index: int, kind: str, operation: Callable[[], T]) -> T:
        """Run ``operation`` once it is safe for its recovery priority.

        ``kind`` is one of ``primary``, ``repair``, or ``fallback``.  Fallback
        work is intentionally exclusive: it waits for an in-flight compile and
        prevents a newly queued normal compile from jumping ahead of recovery.
        """
        is_fallback = kind == "fallback"
        queued_at = time.monotonic()
        with self._condition:
            if is_fallback:
                self._waiting_fallbacks += 1
                while self._exclusive or self._active:
                    self._condition.wait()
                self._waiting_fallbacks -= 1
                self._exclusive = True
                self._fallback_compiles += 1
            else:
                while (
                    self._exclusive
                    or self._waiting_fallbacks
                    or self._active >= self._normal_limit
                ):
                    self._condition.wait()
                self._active += 1
            self._total_compiles += 1
            self._peak_active_compiles = max(
                self._peak_active_compiles,
                self._active + (1 if self._exclusive else 0),
            )

        self._emit("compile_admitted", scene_index, kind, queued_at)
        try:
            result = operation()
            self._degrade_after_timeout(scene_index, kind, result)
            return result
        finally:
            with self._condition:
                if is_fallback:
                    self._exclusive = False
                else:
                    self._active -= 1
                self._condition.notify_all()

    def _degrade_after_timeout(self, scene_index: int, kind: str, result: T) -> None:
        """A timeout is a congestion signal; remaining renders become serial."""
        error = result[1] if isinstance(result, tuple) and len(result) > 1 else None
        if not is_timeout_error(error):
            return
        with self._condition:
            self._timeout_count += 1
            if self._mode == "degraded":
                return
            self._mode = "degraded"
            self._normal_limit = 1
            self._condition.notify_all()
        self._emit("scheduler_degraded", scene_index, kind, None)

    def _emit(self, event: str, scene_index: int, kind: str, queued_at: Optional[float]) -> None:
        if not self._event_sink:
            return
        payload = {
            "event": event,
            "scene": scene_index,
            "kind": kind,
            **self.snapshot(),
        }
        if queued_at is not None:
            payload["queue_seconds"] = round(time.monotonic() - queued_at, 3)
        try:
            self._event_sink(payload)
        except Exception:
            pass
