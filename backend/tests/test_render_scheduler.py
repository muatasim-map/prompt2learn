"""Behavioural tests for bounded Manim compile admission."""

from __future__ import annotations

import threading
import time

from p2l.rendering.render_scheduler import RenderScheduler


def test_fallback_waits_for_active_compile_and_blocks_new_normal_work():
    """A recovery render gets an exclusive, quiet renderer once requested."""
    scheduler = RenderScheduler(max_normal_compiles=2)
    primary_started = threading.Event()
    release_primary = threading.Event()
    fallback_started = threading.Event()
    second_primary_started = threading.Event()

    def primary():
        primary_started.set()
        assert release_primary.wait(2)
        return "primary", None

    def fallback():
        fallback_started.set()
        return "fallback", None

    normal_thread = threading.Thread(
        target=lambda: scheduler.compile(1, "primary", primary), daemon=True,
    )
    normal_thread.start()
    assert primary_started.wait(1)

    fallback_thread = threading.Thread(
        target=lambda: scheduler.compile(2, "fallback", fallback), daemon=True,
    )
    fallback_thread.start()
    for _ in range(50):
        if scheduler.snapshot()["waiting_fallbacks"]:
            break
        time.sleep(0.01)
    assert scheduler.snapshot()["waiting_fallbacks"] == 1

    second_thread = threading.Thread(
        target=lambda: scheduler.compile(
            3, "primary", lambda: (second_primary_started.set(), ("late", None))[1]
        ),
        daemon=True,
    )
    second_thread.start()
    time.sleep(0.05)
    assert not fallback_started.is_set()
    assert not second_primary_started.is_set()

    release_primary.set()
    normal_thread.join(1)
    fallback_thread.join(1)
    second_thread.join(1)
    assert fallback_started.is_set()
    assert second_primary_started.is_set()


def test_timeout_moves_remaining_compiles_into_conservative_serial_mode():
    """One timeout must prevent further parallel CPU-heavy Manim work."""
    events = []
    scheduler = RenderScheduler(max_normal_compiles=2, event_sink=events.append)

    scheduler.compile(1, "primary", lambda: (None, "Timeout: compilation exceeded 120 seconds"))

    assert scheduler.snapshot()["mode"] == "degraded"
    assert scheduler.snapshot()["normal_limit"] == 1
    assert any(event["event"] == "scheduler_degraded" for event in events)

    active = 0
    peak_active = 0
    lock = threading.Lock()
    started = threading.Event()

    def constrained_compile():
        nonlocal active, peak_active
        with lock:
            active += 1
            peak_active = max(peak_active, active)
            started.set()
        time.sleep(0.05)
        with lock:
            active -= 1
        return "ok", None

    first = threading.Thread(target=lambda: scheduler.compile(2, "primary", constrained_compile))
    second = threading.Thread(target=lambda: scheduler.compile(3, "repair", constrained_compile))
    first.start()
    assert started.wait(1)
    second.start()
    first.join(1)
    second.join(1)

    assert peak_active == 1


def test_snapshot_reports_compile_and_recovery_counters():
    scheduler = RenderScheduler(max_normal_compiles=2)

    scheduler.compile(1, "primary", lambda: ("ok", None))
    scheduler.compile(2, "fallback", lambda: ("fallback", None))
    scheduler.compile(3, "repair", lambda: (None, "Timeout: compilation exceeded 120 seconds"))

    snapshot = scheduler.snapshot()
    assert snapshot["total_compiles"] == 3
    assert snapshot["fallback_compiles"] == 1
    assert snapshot["timeout_count"] == 1
    assert snapshot["peak_active_compiles"] == 1
