"""Provider-neutral native tool calling (function calling) loop.

One tool definition (:class:`ToolSpec`), one loop (:func:`run_tool_loop`), and a
thin adapter per provider that speaks its native function-calling format:

* OpenAI / DeepSeek — Chat Completions ``tools`` + ``tool`` messages. DeepSeek
  thinking mode requires ``reasoning_content`` to be sent back on every
  assistant turn of the same request, so the adapter keeps it.
* Gemini — ``FunctionDeclaration`` with automatic function calling disabled;
  the model's whole ``Content`` is appended back so thought signatures survive.
* Claude — Messages API ``tools`` + ``tool_result`` blocks.

The runner executes every tool. The loop ends when the model calls the
terminal tool and ``execute`` accepts it, or when the round budget runs out.
Every call is reported through the service's status sink (tokens included), so
cost and behaviour land in the job log. Nothing here raises for a model that
misbehaves; it returns a :class:`ToolLoopResult` with ``stop_reason`` set so the
caller can fall back to the one-shot flow.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from p2l.llm.errors import (
    CAT_RATE_LIMIT,
    CAT_TRANSIENT,
    LLMError,
    _categorize,
    _safe_error_message,
)
from p2l.llm.model_ids import provider_model_id

# execute(name, args) -> (result text for the model, accepted terminal call?)
Executor = Callable[[str, dict], Tuple[str, bool]]

_MAX_RESULT_CHARS = 6000


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema object


@dataclass
class ToolLoopResult:
    submitted: Optional[dict] = None
    stop_reason: str = "error"  # submitted | max_rounds | no_tool_call | error
    rounds: int = 0
    calls: List[dict] = field(default_factory=list)
    model: str = ""
    provider: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    error: Optional[str] = None
    final_text: str = ""


_NUDGE = ("Use the tools. Check your code with the check tools, then call "
          "`{terminal}` with the final code. Do not answer in plain text.")


def _clip(text: str) -> str:
    text = str(text or "")
    return text if len(text) <= _MAX_RESULT_CHARS else text[:_MAX_RESULT_CHARS] + "\n...[truncated]"


def _parse_args(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        value = json.loads(raw, strict=False)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {"__unparsed__": str(raw)[:200]}


MAX_REQUEST_ATTEMPTS = 4
MAX_RETRY_WAIT_SECONDS = 65  # a per-minute quota clears within a minute


def retry_wait_seconds(exc: BaseException, attempt: int) -> int:
    """Seconds to wait before retrying: the server's own hint when it gave one.

    A Gemini free-tier 429 says ``retry_after=30s``; waiting less just burns
    another attempt, so honour the hint (bounded), else back off 8s per attempt.
    """
    from p2l.llm.errors import quota_details

    hint = quota_details(exc).get("retry_after_seconds")
    if hint:
        return min(MAX_RETRY_WAIT_SECONDS, int(hint) + 2)
    return 8 * attempt


def _with_retry(service, fn, *, provider: str, model: str, role: str):
    """One request with a short bounded retry on rate limits / transient errors."""
    last: Optional[BaseException] = None
    for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
        try:
            with service._concurrency_guard():
                return fn()
        except Exception as exc:  # categorize like the one-shot path
            last = exc
            category = _categorize(exc)
            if category in (CAT_RATE_LIMIT, CAT_TRANSIENT) and attempt < MAX_REQUEST_ATTEMPTS:
                wait = retry_wait_seconds(exc, attempt)
                service._emit(provider=provider, model=model, role=role,
                              note=f"tool loop {category}; retrying in {wait}s")
                time.sleep(wait)
                continue
            raise LLMError(_safe_error_message(exc), category=category, model=model)
    raise LLMError(_safe_error_message(last) if last else "tool request failed", model=model)


# --------------------------------------------------------------------------- #
# Adapters: each returns (calls, text, in_tokens, out_tokens) per round and
# keeps its own provider-native message history.
# --------------------------------------------------------------------------- #
class _OpenAIAdapter:
    def __init__(self, service, client, provider: str, model: str, role: str, system: str, prompt: str, tools):
        self.service, self.client, self.provider, self.model, self.role = service, client, provider, model, role
        self.messages: List[dict] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        self.tools = [{"type": "function", "function": {
            "name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]
        self.effort = service.roles.effort_for(role)

    def step(self):
        options: Dict[str, Any] = {
            "model": provider_model_id(self.provider, self.model),
            "messages": self.messages,
            "tools": self.tools,
        }
        if self.provider == "deepseek":
            options["max_tokens"] = self.service._deepseek_max_tokens(self.role)
            options["extra_body"] = {"thinking": {"type": "enabled" if self.effort else "disabled"}}
            if self.effort:
                options["reasoning_effort"] = self.effort
        else:
            options["max_completion_tokens"] = 32000 if self.effort in ("high", "xhigh") else 16000
            if getattr(self, "reasoning_off", False):
                options["reasoning_effort"] = "none"
            elif self.effort:
                options["reasoning_effort"] = self.effort
        def _create():
            try:
                return self.client.chat.completions.create(**options)
            except Exception as exc:  # noqa: BLE001
                text = str(exc)
                # Some OpenAI models (gpt-6.1-terra) refuse function tools on
                # Chat Completions while reasoning_effort is set. Run the tool
                # loop with reasoning off; the probe results do the checking.
                if (self.provider == "openai" and "reasoning_effort" in options
                        and "reasoning_effort" in text and "function tools" in text.lower()):
                    options["reasoning_effort"] = "none"
                    return self.client.chat.completions.create(**options)
                raise

        response = _with_retry(self.service, _create,
                               provider=self.provider, model=self.model, role=self.role)
        if self.provider == "openai" and options.get("reasoning_effort") == "none":
            self.reasoning_off = True  # keep it off for the rest of the loop
        msg = response.choices[0].message
        tool_calls = list(getattr(msg, "tool_calls", None) or [])
        assistant: Dict[str, Any] = {"role": "assistant", "content": getattr(msg, "content", None) or ""}
        reasoning = getattr(msg, "reasoning_content", None)
        if reasoning and self.provider == "deepseek":
            assistant["reasoning_content"] = reasoning
        if tool_calls:
            assistant["tool_calls"] = [{
                "id": c.id, "type": "function",
                "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"},
            } for c in tool_calls]
        self.messages.append(assistant)
        usage = getattr(response, "usage", None)
        calls = [(c.id, c.function.name, _parse_args(c.function.arguments)) for c in tool_calls]
        return (calls, assistant["content"],
                int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0))

    def add_results(self, results):
        for call_id, name, text in results:
            self.messages.append({"role": "tool", "tool_call_id": call_id, "content": text})

    def nudge(self, text):
        self.messages.append({"role": "user", "content": text})


class _GeminiAdapter:
    def __init__(self, service, model: str, role: str, system: str, prompt: str, tools):
        from google.genai import types

        self.types, self.service, self.model, self.role = types, service, model, role
        self.client = service._client()
        self.contents: List[Any] = [types.Content(role="user", parts=[types.Part(text=prompt)])]
        config_kwargs = dict(
            system_instruction=system,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description,
                                          parameters_json_schema=t.parameters) for t in tools])],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        thinking = service.roles.effort_for(role)
        if thinking:
            from p2l.llm.llm_service import gemini_thinking_config

            config_kwargs["thinking_config"] = gemini_thinking_config(thinking)
        self.config = types.GenerateContentConfig(**config_kwargs)

    def step(self):
        response = _with_retry(
            self.service,
            lambda: self.client.models.generate_content(model=self.model, contents=self.contents, config=self.config),
            provider="gemini", model=self.model, role=self.role)
        candidate = (response.candidates or [None])[0]
        content = getattr(candidate, "content", None)
        if content is not None:
            self.contents.append(content)  # keeps thought signatures
        calls = []
        for i, part in enumerate(getattr(content, "parts", None) or []):
            fc = getattr(part, "function_call", None)
            if fc is not None:
                calls.append((getattr(fc, "id", None) or f"call_{i}", fc.name, dict(fc.args or {})))
        text = "".join(getattr(p, "text", "") or "" for p in (getattr(content, "parts", None) or [])
                       if not getattr(p, "thought", False))
        usage = getattr(response, "usage_metadata", None)
        return (calls, text, int(getattr(usage, "prompt_token_count", 0) or 0),
                int(getattr(usage, "candidates_token_count", 0) or 0))

    def add_results(self, results):
        parts = [self.types.Part.from_function_response(name=name, response={"result": text})
                 for _call_id, name, text in results]
        self.contents.append(self.types.Content(role="user", parts=parts))

    def nudge(self, text):
        self.contents.append(self.types.Content(role="user", parts=[self.types.Part(text=text)]))


class _ClaudeAdapter:
    def __init__(self, service, client, model: str, role: str, system: str, prompt: str, tools):
        self.service, self.client, self.model, self.role, self.system = service, client, model, role, system
        self.messages: List[dict] = [{"role": "user", "content": prompt}]
        self.tools = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]

    def step(self):
        response = _with_retry(self.service, lambda: self.client.messages.create(
            model=self.model, max_tokens=16000, system=self.system,
            messages=self.messages, tools=self.tools,
        ), provider="claude", model=self.model, role=self.role)
        blocks = list(response.content or [])
        self.messages.append({"role": "assistant", "content": [b.model_dump() if hasattr(b, "model_dump") else b
                                                                for b in blocks]})
        calls = [(b.id, b.name, dict(b.input or {})) for b in blocks if getattr(b, "type", "") == "tool_use"]
        text = "".join(getattr(b, "text", "") or "" for b in blocks if getattr(b, "type", "") == "text")
        usage = getattr(response, "usage", None)
        return (calls, text, int(getattr(usage, "input_tokens", 0) or 0),
                int(getattr(usage, "output_tokens", 0) or 0))

    def add_results(self, results):
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": text} for call_id, _n, text in results]})

    def nudge(self, text):
        self.messages.append({"role": "user", "content": text})


def _make_adapter(service, provider: str, client: Any, role: str, system: str, prompt: str, tools):
    model = service.roles.for_role(role)
    if provider == "gemini":
        return _GeminiAdapter(service, model, role, system, prompt, tools), model, "gemini"
    if provider in ("openai", "deepseek", "deepseek-v4"):
        active = service.roles.provider if service.roles.provider in ("openai", "deepseek") else "openai"
        return _OpenAIAdapter(service, client or service._openai_client(), active, model, role,
                              system, prompt, tools), model, active
    if provider == "claude":
        if client is None:
            raise LLMError("Claude tool loop needs a client", model=model)
        return _ClaudeAdapter(service, client, model, role, system, prompt, tools), model, "claude"
    raise LLMError(f"tool calling not supported for provider {provider}", model=model)


def run_tool_loop(
    service,
    *,
    role: str,
    system: str,
    prompt: str,
    provider: str,
    tools: List[ToolSpec],
    execute: Executor,
    terminal_tool: str = "submit",
    max_rounds: int = 5,
    client: Any = None,
) -> ToolLoopResult:
    """Run a bounded native tool-calling conversation. Never raises."""
    result = ToolLoopResult()
    try:
        adapter, result.model, result.provider = _make_adapter(
            service, provider, client, role, system, prompt, tools)
    except Exception as exc:
        result.error = str(exc)
        return result

    known = {t.name for t in tools}
    nudged = False
    for round_no in range(1, max_rounds + 1):
        result.rounds = round_no
        try:
            service.check_budget()
            calls, text, in_tok, out_tok = adapter.step()
        except Exception as exc:
            result.stop_reason, result.error = "error", str(exc)[:500]
            return result
        result.input_tokens += in_tok
        result.output_tokens += out_tok
        result.final_text = text or result.final_text
        service._emit(usage=True, provider=result.provider, model=result.model, role=role,
                      input_tokens=in_tok, output_tokens=out_tok, tool_round=round_no)
        if not calls:
            if nudged or round_no == max_rounds:
                result.stop_reason = "no_tool_call"
                return result
            nudged = True
            adapter.nudge(_NUDGE.format(terminal=terminal_tool))
            continue

        outputs = []
        for call_id, name, args in calls:
            if name not in known:
                outputs.append((call_id, name, f"Unknown tool `{name}`. Available: {', '.join(sorted(known))}."))
                result.calls.append({"round": round_no, "tool": name, "ok": False, "summary": "unknown tool"})
                continue
            try:
                text_out, accepted = execute(name, args)
            except Exception as exc:  # a tool bug must not end the scene
                text_out, accepted = f"Tool error: {type(exc).__name__}: {exc}"[:500], False
            text_out = _clip(text_out)
            result.calls.append({"round": round_no, "tool": name, "ok": accepted or name != terminal_tool,
                                 "summary": text_out.splitlines()[0][:160] if text_out else "",
                                 "detail": text_out[:700]})
            service._emit(provider=result.provider, model=result.model, role=role, tool_call=name,
                          note=f"tool {name}: {text_out.splitlines()[0][:120] if text_out else ''}")
            if name == terminal_tool and accepted:
                result.submitted = args
                result.stop_reason = "submitted"
                return result
            outputs.append((call_id, name, text_out))
        if round_no == max_rounds - 1:
            outputs = [(cid, n, t + f"\n\nLAST ROUND: call `{terminal_tool}` now with your best code.")
                       for cid, n, t in outputs]
        adapter.add_results(outputs)

    result.stop_reason = "max_rounds"
    return result


__all__ = ["ToolLoopResult", "ToolSpec", "run_tool_loop"]
