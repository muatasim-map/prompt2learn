"""Retry/backoff policy for provider calls."""

from __future__ import annotations
from dataclasses import dataclass
from p2l.core.env import _env_bool, _env_float, _env_int


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded retry + cooldown + concurrency policy for Gemini."""

    attempts: int = 4
    initial_delay: float = 1.0
    max_delay: float = 30.0
    exp_base: float = 2.0
    jitter: float = 1.0
    cooldown_threshold: int = 2  # consecutive 429s before a model is cooled down
    cooldown_seconds: float = 60.0
    max_concurrency: int = 2
    fallback_enabled: bool = True
    # Per-HTTP-call timeout (ms). Without this, google-genai has NO deadline of
    # its own: a hung socket blocks generate_content() until the OS's own TCP
    # retransmission ceiling gives up (observed: ~60 minutes on Windows). This
    # is the deadline that makes our own bounded retry/backoff logic actually
    # reachable — retries can't run while the call itself never returns.
    http_timeout_ms: int = 120_000


def get_retry_policy() -> RetryPolicy:
    """Build the Gemini retry/cooldown/concurrency policy from the environment."""
    return RetryPolicy(
        attempts=max(1, _env_int("GEMINI_RETRY_ATTEMPTS", 4)),
        initial_delay=_env_float("GEMINI_RETRY_INITIAL_DELAY", 1.0),
        max_delay=_env_float("GEMINI_RETRY_MAX_DELAY", 30.0),
        exp_base=_env_float("GEMINI_RETRY_EXP_BASE", 2.0),
        jitter=_env_float("GEMINI_RETRY_JITTER", 1.0),
        cooldown_threshold=max(1, _env_int("GEMINI_COOLDOWN_THRESHOLD", 2)),
        cooldown_seconds=_env_float("GEMINI_COOLDOWN_SECONDS", 60.0),
        max_concurrency=max(1, _env_int("GEMINI_MAX_CONCURRENCY", 2)),
        fallback_enabled=_env_bool("LLM_FALLBACK_ENABLED", True),
        http_timeout_ms=max(5_000, _env_int("GEMINI_HTTP_TIMEOUT_MS", 120_000)),
    )
