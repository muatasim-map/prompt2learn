"""LLM error type, error categories, and safe error messages (no secrets)."""

from __future__ import annotations
import re
from typing import Optional
from google.genai import errors as genai_errors


# Error categories surfaced to callers / status (safe, non-sensitive labels).
CAT_RATE_LIMIT = "rate_limit"


CAT_TRANSIENT = "transient"


CAT_TIMEOUT = "timeout"


CAT_UNAVAILABLE_MODEL = "unavailable_model"


CAT_INVALID_OUTPUT = "invalid_output"


CAT_BAD_REQUEST = "bad_request"


CAT_OTHER = "other"


CAT_BUDGET = "budget_exceeded"  # per-job spend cap reached; never retried


class LLMError(RuntimeError):
    """A safe, categorized LLM failure (no secrets in the message)."""

    def __init__(self, message: str, category: str = CAT_OTHER, model: Optional[str] = None):
        super().__init__(message)
        self.category = category
        self.model = model


_QUOTA_ID_RE = re.compile(r"['\"]quotaId['\"]\s*:\s*['\"]([^'\"]+)['\"]")


_QUOTA_VALUE_RE = re.compile(r"['\"]quotaValue['\"]\s*:\s*['\"]([^'\"]+)['\"]")


_RETRY_DELAY_RE = re.compile(r"['\"]retryDelay['\"]\s*:\s*['\"](\d+)s['\"]")


def quota_details(exc: BaseException) -> dict:
    """Extract safe quota metadata from a Gemini 429 (no secrets involved).

    Turns an opaque "rate_limit" into something actionable: *which* quota was hit
    (per-minute vs per-day, free tier vs paid), its limit, and the server's own
    suggested retry delay.
    """
    raw = str(exc)
    out: dict = {}
    for key, pattern in (("quota_id", _QUOTA_ID_RE), ("quota_value", _QUOTA_VALUE_RE)):
        match = pattern.search(raw)
        if match:
            out[key] = match.group(1)
    delay = _RETRY_DELAY_RE.search(raw)
    if delay:
        out["retry_after_seconds"] = int(delay.group(1))
    qid = out.get("quota_id", "")
    if "PerDay" in qid:
        out["scope"] = "per-day"
    elif "PerMinute" in qid:
        out["scope"] = "per-minute"
    if "FreeTier" in qid:
        out["tier"] = "free"
    return out


def _safe_error_message(exc: BaseException) -> str:
    """Produce a short, secret-free description of an exception."""
    code = getattr(exc, "code", None)
    status = getattr(exc, "status", None) or getattr(exc, "status_code", None)
    name = exc.__class__.__name__
    base = f"{name}: {status or ''} ({code})".strip() if (code or status) else name

    # OpenAI/DeepSeek SDK errors carry the provider's reason in ``body``
    # (e.g. "Invalid model ID."); without it a 400 was just "BadRequestError".
    body = getattr(exc, "body", None)
    detail = None
    if isinstance(body, dict):
        err = body.get("error") if isinstance(body.get("error"), dict) else body
        detail = err.get("message") if isinstance(err, dict) else None
    if detail:
        detail = re.sub(r"(sk|AQ)[-.][A-Za-z0-9_\-.]{8,}", "<redacted>", str(detail))
        detail = re.sub(r"https?://\S+", "<provider URL>", detail)
        base = f"{base} - {detail[:200]}"

    quota = quota_details(exc)
    if quota:
        bits = []
        if quota.get("quota_id"):
            bits.append(f"quota={quota['quota_id']}")
        if quota.get("quota_value"):
            bits.append(f"limit={quota['quota_value']}")
        if quota.get("retry_after_seconds"):
            bits.append(f"retry_after={quota['retry_after_seconds']}s")
        if quota.get("scope") == "per-day":
            bits.append("NOTE: this is a DAILY cap — it will not clear by retrying now")
        base = f"{base} [{'; '.join(bits)}]"
    return base


def _categorize(exc: BaseException) -> str:
    """Map an exception to a safe error category.

    HTTP 400 / ``INVALID_ARGUMENT`` means *our request* was malformed (for
    example an unsupported ``response_schema``) — it is deliberately NOT
    reported as ``unavailable_model``, which previously disguised a schema bug
    as a missing model.
    """
    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "").upper()
    message = str(getattr(exc, "message", "") or "").upper()
    name = exc.__class__.__name__.upper()

    if code == 429 or "RESOURCE_EXHAUSTED" in status or "RESOURCE_EXHAUSTED" in message:
        return CAT_RATE_LIMIT
    if code == 404 or "NOT_FOUND" in status:
        return CAT_UNAVAILABLE_MODEL
    if code == 400 or "INVALID_ARGUMENT" in status:
        return CAT_BAD_REQUEST
    if code in (500, 502, 503, 504) or isinstance(exc, genai_errors.ServerError):
        return CAT_TRANSIENT
    if "TIMEOUT" in name or "TIMEOUT" in message:
        return CAT_TIMEOUT
    # Transport-level connection resets are transient and worth retrying.
    if "CONNECT" in name or "CONNECTION" in name:
        return CAT_TRANSIENT
    return CAT_OTHER
