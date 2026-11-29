"""Centralized LLM invocation layer with Gemini reliability controls.

Responsibilities:

* One place that talks to Gemini / Claude / OpenAI, driven by :mod:`config`
  role-based model routing.
* **Gemini transient-failure handling** that does not stack duplicate retry
  systems: the ``google-genai`` SDK's own tenacity-based retry (configured via
  ``HttpRetryOptions``) provides bounded exponential backoff with jitter for
  429/5xx/timeout. This module adds, *around* that single retry system:
    - a per-model cooldown after repeated 429 / ``RESOURCE_EXHAUSTED``;
    - a bounded in-process concurrency limit (semaphore);
    - fallback to a configured model only after the primary's retry policy is
      exhausted — never a silent quality downgrade;
    - structured, secret-free status events (selected model, attempt/category,
      cooldown state, fallback reason).

No API keys, auth headers, or raw prompt/response content are ever logged.
"""

from __future__ import annotations

import random
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Tuple

from google import genai
from google.genai import types as genai_types

from p2l.llm.config import ModelRoles, RetryPolicy, gemini_api_key, get_retry_policy
from p2l.llm.model_ids import (  # noqa: F401  (moved; re-exported for callers/tests)
    provider_model_id,
)
from p2l.llm.errors import (  # noqa: F401  (moved; re-exported for callers/tests)
    CAT_BAD_REQUEST,
    CAT_BUDGET,
    CAT_INVALID_OUTPUT,
    CAT_OTHER,
    CAT_RATE_LIMIT,
    CAT_TIMEOUT,
    CAT_TRANSIENT,
    CAT_UNAVAILABLE_MODEL,
    LLMError,
    _QUOTA_ID_RE,
    _QUOTA_VALUE_RE,
    _RETRY_DELAY_RE,
    _categorize,
    _safe_error_message,
    quota_details,
)

StatusCallback = Optional[Callable[[dict], None]]


_RETRIABLE_HTTP = [408, 429, 500, 502, 503, 504]

# Categories worth retrying on the SAME model. ``bad_request`` (a malformed
# request such as an unsupported response schema) and ``unavailable_model``
# (404) are deterministic — retrying them only wastes quota and time.
_RETRYABLE_CATEGORIES = frozenset(
    {CAT_RATE_LIMIT, CAT_TRANSIENT, CAT_TIMEOUT, CAT_INVALID_OUTPUT}
)


@dataclass(frozen=True)
class LLMResult:
    text: str
    model: str
    provider: str
    used_fallback: bool = False
    fallback_reason: Optional[str] = None
    # Real token usage from the provider's own response (0 when the SDK didn't
    # report it, e.g. a provider without usage metadata) — feeds cost/analytics
    # reporting. Never estimated/guessed: either the provider told us, or it's 0.
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    finish_reason: Optional[str] = None


# --------------------------------------------------------------------------- #
# Process-global cooldown + concurrency state (shared across job threads)
# --------------------------------------------------------------------------- #
_state_lock = threading.Lock()
_cooldown_until: dict = {}      # model_id -> epoch seconds until which it is cooled down
_rate_limit_hits: dict = {}     # model_id -> consecutive 429 count
_semaphore: Optional[threading.BoundedSemaphore] = None
_semaphore_limit: int = 0


_GEMINI_THINKING_LEVELS = {
    "minimal": "MINIMAL", "low": "LOW", "medium": "MEDIUM", "high": "HIGH",
}


def gemini_thinking_config(level: str):
    """Build the Gemini ``ThinkingConfig`` for a level name (low/medium/high)."""
    key = _GEMINI_THINKING_LEVELS.get((level or "").strip().lower())
    if key is None:
        raise ValueError(f"unknown Gemini thinking level: {level!r}")
    return genai_types.ThinkingConfig(thinking_level=getattr(genai_types.ThinkingLevel, key))


def _get_semaphore(limit: int) -> threading.BoundedSemaphore:
    global _semaphore, _semaphore_limit
    with _state_lock:
        if _semaphore is None or _semaphore_limit != limit:
            _semaphore = threading.BoundedSemaphore(limit)
            _semaphore_limit = limit
        return _semaphore


def _now() -> float:
    return time.time()


# One step down per retry when reasoning exhausts the output budget.
_LOWER_EFFORT = {"xhigh": "high", "high": "medium", "medium": "low"}


class LLMService:
    """Provider-agnostic generation entry point with Gemini reliability logic."""

    def __init__(
        self,
        roles: ModelRoles,
        policy: Optional[RetryPolicy] = None,
        status: StatusCallback = None,
        strict: bool = False,
    ) -> None:
        self.roles = roles
        self.policy = policy or get_retry_policy()
        self.status = status
        # Strict mode: retry ONLY the exact selected model; never switch model
        # or provider, never use a fallback.
        self.strict = strict
        self._gemini_client: Optional[genai.Client] = None

    # -- status ---------------------------------------------------------- #
    def _emit(self, **fields: Any) -> None:
        if self.status:
            try:
                self.status(fields)
            except Exception:  # status must never break generation
                pass

    def check_budget(self) -> None:
        """Raise CAT_BUDGET when the job's spend cap is reached.

        The job's status sink may carry a ``budget_exceeded()`` callable
        (see video_generator._make_llm_status); without one there is no cap.
        """
        guard = getattr(self.status, "budget_exceeded", None)
        message = guard() if callable(guard) else None
        if isinstance(message, str) and message:
            raise LLMError(message, category=CAT_BUDGET)

    # -- cooldown bookkeeping ------------------------------------------- #
    def _is_cooling(self, model: str) -> bool:
        with _state_lock:
            until = _cooldown_until.get(model, 0)
            return until > _now()

    def _cooldown_remaining(self, model: str) -> float:
        with _state_lock:
            return max(0.0, _cooldown_until.get(model, 0) - _now())

    def _record_success(self, model: str) -> None:
        with _state_lock:
            _rate_limit_hits.pop(model, None)
            _cooldown_until.pop(model, None)

    def _record_rate_limit(self, model: str) -> float:
        """Increment 429 counter; set cooldown when the threshold is crossed.

        Returns the cooldown seconds applied (0 if not yet cooling down).
        """
        with _state_lock:
            hits = _rate_limit_hits.get(model, 0) + 1
            _rate_limit_hits[model] = hits
            if hits >= self.policy.cooldown_threshold:
                _cooldown_until[model] = _now() + self.policy.cooldown_seconds
                _rate_limit_hits[model] = 0
                return self.policy.cooldown_seconds
        return 0.0

    # -- concurrency ----------------------------------------------------- #
    @contextmanager
    def _concurrency_guard(self):
        sem = _get_semaphore(self.policy.max_concurrency)
        sem.acquire()
        try:
            yield
        finally:
            sem.release()

    # -- gemini ---------------------------------------------------------- #
    def _client(self) -> genai.Client:
        if self._gemini_client is None:
            key = gemini_api_key()
            if not key:
                raise LLMError(
                    "Gemini API key not configured", category=CAT_UNAVAILABLE_MODEL
                )
            # IMPORTANT: this layer owns retrying so that attempt number and
            # backoff wait are *visible* in job progress. The SDK's own retry is
            # therefore limited to a single attempt — the two retry systems must
            # never stack, which would multiply wait time and burn quota.
            retry_options = genai_types.HttpRetryOptions(
                attempts=1,
                httpStatusCodes=_RETRIABLE_HTTP,
            )
            self._gemini_client = genai.Client(
                api_key=key,
                http_options=genai_types.HttpOptions(
                    retry_options=retry_options,
                    timeout=self.policy.http_timeout_ms,
                ),
            )
        return self._gemini_client

    def _raw_gemini_call(
        self,
        model: str,
        system: str,
        prompt: str,
        response_schema: Any = None,
        thinking: str = "",
    ) -> Tuple[str, int, int]:
        """Returns ``(text, input_tokens, output_tokens)``.

        Token counts come straight from the response's own ``usage_metadata`` —
        this is the SDK reporting what it actually billed, not an estimate.
        """
        config_kwargs: dict = {
            "system_instruction": system,
            "response_mime_type": "application/json",
        }
        if response_schema is not None:
            # SDK accepts Pydantic models / list[Model] as response_schema.
            config_kwargs["response_schema"] = response_schema
        if thinking:
            config_kwargs["thinking_config"] = gemini_thinking_config(thinking)
        config = genai_types.GenerateContentConfig(**config_kwargs)
        response = self._client().models.generate_content(
            model=model, contents=prompt, config=config
        )
        text = (response.text or "").strip()
        if not text:
            raise LLMError("empty response from Gemini", category=CAT_INVALID_OUTPUT, model=model)
        usage = getattr(response, "usage_metadata", None)
        input_tokens = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        return text, input_tokens, output_tokens

    def _gemini_candidates(self, role: str) -> List[Tuple[str, bool]]:
        """Models to try, in order. In strict mode this is exactly one model."""
        primary = self.roles.for_role(role)
        candidates: List[Tuple[str, bool]] = [(primary, False)]
        if self.strict:
            return candidates  # never switch model/provider in strict mode
        fb = self.roles.fallback
        if self.policy.fallback_enabled and fb and fb != primary:
            candidates.append((fb, True))
        return candidates

    def _backoff_delay(self, attempt: int) -> float:
        """Exponential backoff with jitter, capped by the policy max delay."""
        base = self.policy.initial_delay * (self.policy.exp_base ** attempt)
        capped = min(base, self.policy.max_delay)
        return capped + random.uniform(0.0, self.policy.jitter)

    def _try_model(
        self, model: str, role: str, system: str, prompt: str, response_schema: Any
    ) -> Tuple[Optional[str], Optional[LLMError], int, int]:
        """Attempt one model with bounded, *visible* retries. Same model only.

        Returns ``(text, error, input_tokens, output_tokens)`` — the token
        counts are 0 on any failure path (no call succeeded, nothing to report).
        """
        attempts = max(1, self.policy.attempts)
        last_error: Optional[LLMError] = None
        attempt = 0
        cooldown_waits = 0

        while attempt < attempts:
            if self._is_cooling(model):
                remaining = self._cooldown_remaining(model)
                # A daily quota will never clear by waiting — fail fast with the
                # actionable message instead of stalling the job.
                if last_error is not None and getattr(last_error, "quota_scope", None) == "per-day":
                    return None, last_error, 0, 0
                self._emit(
                    provider="gemini", model=model, role=role, attempt=attempt + 1,
                    cooldown=True, cooldown_seconds=round(remaining, 1),
                    note=f"{model} cooling down ({remaining:.0f}s left)",
                )
                # Strict mode waits the cooldown out rather than downgrading. A
                # pure wait does not consume the attempt budget (bounded by
                # cooldown_waits) so the model still gets its full retries.
                if self.strict and cooldown_waits < attempts:
                    cooldown_waits += 1
                    time.sleep(max(0.0, min(remaining, self.policy.cooldown_seconds)) + 0.25)
                    continue
                return None, last_error or LLMError(f"{model} in cooldown", CAT_RATE_LIMIT, model), 0, 0

            attempt += 1

            self._emit(
                provider="gemini", model=model, role=role, attempt=attempt,
                max_attempts=attempts,
                note=(f"using {model} (attempt {attempt}/{attempts})"
                      if attempt > 1 else f"using {model}"),
            )
            try:
                with self._concurrency_guard():
                    thinking = self.roles.effort_for(role)
                    extra = {"thinking": thinking} if thinking else {}
                    text, in_tok, out_tok = self._raw_gemini_call(
                        model, system, prompt, response_schema, **extra)
                self._record_success(model)
                return text, None, in_tok, out_tok
            except LLMError as exc:
                last_error = exc
            except Exception as exc:
                last_error = LLMError(_safe_error_message(exc), _categorize(exc), model)
                # Remember the quota scope so a DAILY cap fails fast instead of
                # sleeping through cooldowns that cannot possibly clear.
                last_error.quota_scope = quota_details(exc).get("scope")

            category = last_error.category
            if category == CAT_RATE_LIMIT:
                self._record_rate_limit(model)
                if getattr(last_error, "quota_scope", None) == "per-day":
                    self._emit(
                        provider="gemini", model=model, role=role, attempt=attempt,
                        error_category=category,
                        note=(f"{model} DAILY quota exhausted — retrying cannot help; "
                              "fails now with an actionable error"),
                    )
                    return None, last_error, 0, 0

            retryable = category in _RETRYABLE_CATEGORIES
            if not retryable or attempt >= attempts:
                self._emit(
                    provider="gemini", model=model, role=role, attempt=attempt,
                    error_category=category,
                    note=(f"{model} failed: {category}"
                          + ("" if retryable else " (not retryable)")),
                )
                return None, last_error, 0, 0

            wait = self._backoff_delay(attempt - 1)
            self._emit(
                provider="gemini", model=model, role=role, attempt=attempt,
                max_attempts=attempts, error_category=category,
                retry_in_seconds=round(wait, 1),
                note=(f"{model} {category}; retry {attempt + 1}/{attempts} "
                      f"in {wait:.1f}s"),
            )
            time.sleep(wait)

        return None, last_error, 0, 0

    def _generate_gemini(
        self, role: str, system: str, prompt: str, response_schema: Any
    ) -> LLMResult:
        last_error: Optional[LLMError] = None

        for model, is_fallback in self._gemini_candidates(role):
            if is_fallback:
                reason = last_error.category if last_error else "primary_failed"
                self._emit(
                    provider="gemini", model=model, role=role,
                    fallback=True, fallback_reason=reason,
                    note=f"falling back to {model} ({reason})",
                )

            text, error, in_tok, out_tok = self._try_model(model, role, system, prompt, response_schema)
            if text is not None:
                return LLMResult(
                    text=text, model=model, provider="gemini",
                    used_fallback=is_fallback,
                    fallback_reason=(last_error.category if (is_fallback and last_error) else None),
                    input_tokens=in_tok, output_tokens=out_tok,
                )
            last_error = error

        if last_error is None:
            last_error = LLMError("Gemini generation failed", CAT_OTHER)
        if self.strict:
            # Make it unmistakable that no downgrade was attempted.
            raise LLMError(
                f"{last_error} [strict mode: retried only {self.roles.for_role(role)}; "
                f"no fallback model or provider was used]",
                category=last_error.category,
                model=last_error.model or self.roles.for_role(role),
            )
        raise last_error

    # -- claude / openai (single-model, SDK-native retry) --------------- #
    def _generate_claude(self, client: Any, system: str, prompt: str) -> LLMResult:
        model = self.roles.script  # single model for all roles
        self._emit(provider="claude", model=model, note=f"using {model}")
        try:
            response = client.messages.create(
                model=model,
                max_tokens=4000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
            )
            text = response.content[0].text.strip()
            usage = getattr(response, "usage", None)
            input_tokens = int(getattr(usage, "input_tokens", 0) or 0) if usage else 0
            output_tokens = int(getattr(usage, "output_tokens", 0) or 0) if usage else 0
        except Exception as exc:
            raise LLMError(_safe_error_message(exc), category=_categorize(exc), model=model)
        if not text:
            raise LLMError("empty response from Claude", category=CAT_INVALID_OUTPUT, model=model)
        return LLMResult(text=text, model=model, provider="claude",
                         input_tokens=input_tokens, output_tokens=output_tokens)

    def _openai_client(self) -> Any:
        """OpenAI-compatible client for the route's own provider."""
        import os
        from openai import OpenAI
        if self.roles.provider == "deepseek":
            api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY")
            base_url = os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
        else:  # never send an OpenAI route to DeepSeek because both keys exist
            api_key = os.getenv("OPENAI_API_KEY")
            base_url = os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        return OpenAI(api_key=api_key, base_url=base_url)

    def run_tools(self, **kwargs):
        """Native tool-calling loop for ``role`` (see :mod:`llm_tools`)."""
        from p2l.llm.llm_tools import run_tool_loop

        return run_tool_loop(self, **kwargs)

    def _deepseek_max_tokens(self, role: str) -> int:
        """Return a bounded output budget for a DeepSeek V4 Flash pipeline role."""
        if role == "script":
            return 6000
        if role == "storyboard":
            return 7000
        if role == "repair":
            return 5000
        return 8000 if self.roles.effort_for(role) == "max" else 6500

    def _generate_openai(
        self,
        client: Any,
        system: str,
        prompt: str,
        role: str = "script",
        response_schema: Any = None,
    ) -> LLMResult:
        model = self.roles.for_role(role)
        if client is None:
            client = self._openai_client()

        active_provider = self.roles.provider
        self._emit(provider=active_provider, model=model, role=role, note=f"using {model}")

        reasoning_effort = self.roles.effort_for(role)
        is_deepseek_v4 = active_provider == "deepseek" and model in {"deepseek-v4-flash", "deepseek-flash"}
        last_exc = None
        for attempt in range(1, 6):
            try:
                request_options = {
                    # UI routes label models "openai/gpt-6-luna" (router style);
                    # the direct OpenAI API rejects that ("Invalid model ID").
                    "model": provider_model_id(active_provider, model),
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                }
                if is_deepseek_v4:
                    request_options["max_tokens"] = self._deepseek_max_tokens(role)
                    # V4 Flash defaults to thinking mode. Make the fast script
                    # path explicit, while retaining high/max for scene code.
                    request_options["extra_body"] = {
                        "thinking": {"type": "enabled" if reasoning_effort else "disabled"}
                    }
                    if reasoning_effort:
                        request_options["reasoning_effort"] = reasoning_effort
                    if response_schema is not None:
                        request_options["response_format"] = {"type": "json_object"}
                else:
                    # Reasoning tokens share this budget. At "high", gpt-6-luna
                    # spent all 16k on reasoning for the storyboard and returned
                    # nothing (job da3dc525), so give high effort more room.
                    request_options["max_completion_tokens"] = (
                        32000 if active_provider == "openai" and reasoning_effort in ("high", "xhigh") else 16000
                    )
                    if active_provider == "openai" and reasoning_effort:
                        request_options["reasoning_effort"] = reasoning_effort

                request_started = time.monotonic()
                self._emit(
                    provider=active_provider,
                    model=model,
                    role=role,
                    request_started=True,
                    note=f"{model} request started",
                )
                response = client.chat.completions.create(
                    **request_options,
                )
                elapsed_seconds = round(time.monotonic() - request_started, 2)
                msg = response.choices[0].message
                content = getattr(msg, "content", None)
                reasoning = getattr(msg, "reasoning_content", None)
                if reasoning:
                    self._emit(provider="deepseek", model=model, note=f"Thinking Mode active ({len(reasoning)} chars reasoning)")
                usage = getattr(response, "usage", None)
                input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
                output_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
                details = getattr(usage, "completion_tokens_details", None)
                reasoning_tokens = int(getattr(details, "reasoning_tokens", 0) or 0) if details else 0
                finish_reason = getattr(response.choices[0], "finish_reason", None)
                self._emit(
                    provider=active_provider,
                    model=model,
                    role=role,
                    request_completed=True,
                    elapsed_seconds=elapsed_seconds,
                    finish_reason=finish_reason,
                    note=f"{model} response received in {elapsed_seconds:.1f}s",
                )
                retry_without_thinking = (
                    is_deepseek_v4 and reasoning_effort and finish_reason == "length" and attempt < 5
                )
                lower_effort = _LOWER_EFFORT.get(reasoning_effort or "")
                retry_with_less_reasoning = (
                    active_provider == "openai" and finish_reason == "length"
                    and not (content and content.strip()) and lower_effort and attempt < 5
                )
                if retry_with_less_reasoning:
                    self._emit(
                        usage=True, provider=active_provider, model=model, role=role,
                        input_tokens=input_tokens, output_tokens=output_tokens,
                        reasoning_tokens=reasoning_tokens, finish_reason=finish_reason,
                    )
                    self._emit(provider=active_provider, model=model, role=role,
                               note=(f"Reasoning used the whole output budget with no answer. "
                                     f"Retrying with reasoning effort {lower_effort} (was {reasoning_effort})."))
                    reasoning_effort = lower_effort
                    continue
                if retry_without_thinking or not (content and content.strip()):
                    # Thinking and scene code share the output budget. Give the
                    # same model one chance to spend that budget on the answer.
                    self._emit(
                        usage=True, provider=active_provider, model=model, role=role,
                        input_tokens=input_tokens, output_tokens=output_tokens,
                        reasoning_tokens=reasoning_tokens, finish_reason=finish_reason,
                    )
                    if retry_without_thinking:
                        reasoning_effort = ""
                        self._emit(provider=active_provider, model=model, role=role,
                                   note="Output limit reached. Retrying with thinking disabled.")
                        continue
                    raise LLMError(
                        f"{model} returned no answer content (finish reason: {finish_reason or 'unknown'})",
                        category=CAT_INVALID_OUTPUT, model=model,
                    )
                return LLMResult(text=content.strip(), model=model, provider=active_provider,
                                 input_tokens=input_tokens, output_tokens=output_tokens,
                                 reasoning_tokens=reasoning_tokens,
                                 finish_reason=finish_reason)
            except LLMError:
                raise
            except Exception as exc:
                cat = _categorize(exc)
                last_exc = exc
                if cat in (CAT_RATE_LIMIT, CAT_TRANSIENT) and attempt < (2 if active_provider == "openai" else 5):
                    sleep_time = 12 * attempt
                    self._emit(provider=active_provider, model=model, role=role, note=f"rate limit hit, waiting {sleep_time}s (attempt {attempt}/5)")
                    time.sleep(sleep_time)
                    continue
                raise LLMError(_safe_error_message(exc), category=cat, model=model)
        raise LLMError(_safe_error_message(last_exc) if last_exc else "OpenAI failed", category=CAT_RATE_LIMIT, model=model)

    # -- public API ------------------------------------------------------ #
    def generate(
        self,
        role: str,
        system: str,
        prompt: str,
        provider: str,
        client: Any = None,
        response_schema: Any = None,
    ) -> LLMResult:
        """Generate text for ``role`` using the configured provider."""
        self.check_budget()
        if provider == "gemini":
            result = self._generate_gemini(role, system, prompt, response_schema)
        elif provider == "claude":
            result = self._generate_claude(client, system, prompt)
        elif provider in ("openai", "deepseek", "deepseek-v4"):
            result = self._generate_openai(
                client, system, prompt, role=role, response_schema=response_schema,
            )
        else:
            raise LLMError(f"unknown provider: {provider}", category=CAT_OTHER)

        # Real usage is reported once per successful call. The orchestration
        # status sink records it, then job_analytics aggregates the event log.
        self._emit(
            usage=True, provider=result.provider, model=result.model, role=role,
            input_tokens=result.input_tokens, output_tokens=result.output_tokens,
            reasoning_tokens=result.reasoning_tokens, finish_reason=result.finish_reason,
        )
        return result


def reset_reliability_state() -> None:
    """Clear cooldown/concurrency state — used by tests for isolation."""
    global _semaphore, _semaphore_limit
    with _state_lock:
        _cooldown_until.clear()
        _rate_limit_hits.clear()
        _semaphore = None
        _semaphore_limit = 0
