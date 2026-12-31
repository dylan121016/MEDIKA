"""``ModelClient`` over llama-server's OpenAI-compatible ``/v1/chat/completions``.

A client is bound to a **role** (doctor or clerk), not to a process: every request goes
through the manager, which loads (or swaps in) the right model first and queues requests so
only one runs at a time. A client handed out before an idle unload, a crash restart, a
quality change or a doctor/clerk swap keeps working.

Verified behaviour this code relies on (docs/architecture.md):

- MedGemma 2 thinks; reasoning arrives in ``reasoning_content`` and counts against
  ``max_tokens``. With thinking on we add ``THINKING_ALLOWANCE`` tokens on top of the
  caller's ``max_tokens`` (which is meant for the visible answer), and ``chat()`` retries once
  with thinking off if the reasoning still ate the whole budget.
- ``json_schema`` forces thinking off (D6); the JSON is parsed before returning.
- Images go to the last user message as ``image_url`` data URLs.
- ``chat()`` is built on the streaming path so the timeout is per chunk (a 32K-token prompt
  on the large model takes well over a minute before the first token), not per request.
- Closing a ``stream()`` early closes the HTTP connection, which stops generation.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from medika.contracts import (
    ChatMessage,
    ChatResult,
    ImageInput,
    ModelRole,
    StreamChunk,
    ToolCall,
    ToolSpec,
    Usage,
)
from medika.errors import BadRequest, MEDIKAError, ModelUnavailable

if TYPE_CHECKING:
    from medika.runtime.manager import LlamaModelManager
    from medika.runtime.server import LlamaProcess

log = logging.getLogger(__name__)

THINKING_ALLOWANCE = 2048  # extra tokens for reasoning when thinking is on
MAX_COMPLETION = 16_384  # never ask for more than half the 32K context
TIMEOUT = httpx.Timeout(connect=10.0, read=600.0, write=60.0, pool=10.0)

GONE = "MEDIKA lost its place for a moment. Please try again."
TOO_LONG = "That is more than MEDIKA can read at once. Please try something shorter."
UNREADABLE = "MEDIKA could not read that clearly. Please try again."
NO_PICTURES = "MEDIKA cannot look at pictures on this Mac yet."


class ModelOutputError(MEDIKAError):
    """The model answered, but not in the shape asked for (bad JSON)."""

    status, code = 502, "model_output"


# ---------------------------------------------------------------- request building


def _mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    raise BadRequest("MEDIKA can read PNG, JPEG, WebP and GIF pictures.")


def image_url(img: ImageInput) -> str:
    data = Path(img).read_bytes() if isinstance(img, (str, Path)) else bytes(img)
    return f"data:{_mime(data)};base64,{base64.b64encode(data).decode('ascii')}"


def wire_messages(
    messages: Sequence[ChatMessage], images: Sequence[ImageInput] | None = None
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        d: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.role == "assistant" and m.tool_calls:
            d["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)},
                }
                for tc in m.tool_calls
            ]
        if m.role == "tool":
            d["tool_call_id"] = m.tool_call_id
            if m.name:
                d["name"] = m.name
        out.append(d)
    if images:
        idx = next((i for i in range(len(out) - 1, -1, -1) if out[i]["role"] == "user"), None)
        if idx is None:
            raise BadRequest("A picture needs a question to go with it.")
        parts: list[dict[str, Any]] = [{"type": "text", "text": out[idx]["content"]}]
        parts += [{"type": "image_url", "image_url": {"url": image_url(i)}} for i in images]
        out[idx]["content"] = parts
    return out


def build_body(
    messages: Sequence[ChatMessage],
    *,
    tools: Sequence[ToolSpec] | None,
    json_schema: dict[str, Any] | None,
    thinking: bool,
    max_tokens: int,
    temperature: float | None,
    images: Sequence[ImageInput] | None,
    thinking_budget: int | None = None,
) -> dict[str, Any]:
    if json_schema is not None:
        thinking = False  # D6: verified empty content otherwise
    budget = max_tokens + (THINKING_ALLOWANCE if thinking else 0)
    body: dict[str, Any] = {
        "messages": wire_messages(messages, images),
        "max_tokens": min(budget, MAX_COMPLETION),
        "stream": True,
        "stream_options": {"include_usage": True},
        "chat_template_kwargs": {"enable_thinking": thinking},
    }
    if not thinking:
        body["reasoning_effort"] = "none"
    elif thinking_budget is not None:
        # Caps reasoning per request (brain measured on build 12977 with the 26B Q8_0:
        # `thinking_budget_tokens` works; `reasoning_budget` and the template kwarg do not).
        body["thinking_budget_tokens"] = max(0, int(thinking_budget))
    if temperature is not None:
        body["temperature"] = temperature
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name, "description": t.description, "parameters": t.parameters,
                },
            }
            for t in tools
        ]
    if json_schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "result", "schema": json_schema, "strict": True},
        }
    return body


# ---------------------------------------------------------------- response parsing


def parse_arguments(raw: str) -> dict[str, Any] | None:
    """Tool-call arguments → dict. Repairs the usual damage (code fences, text around the
    object, a missing closing brace); None when it cannot."""
    text = raw.strip()
    if not text:
        return {}
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1], text + "}"):
        try:
            value = json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    return None


class _ToolAccumulator:
    def __init__(self) -> None:
        self.parts: dict[int, dict[str, str]] = {}

    def add(self, delta: dict[str, Any]) -> None:
        idx = delta.get("index", len(self.parts))
        part = self.parts.setdefault(idx, {"id": "", "name": "", "arguments": ""})
        if delta.get("id"):
            part["id"] = delta["id"]
        fn = delta.get("function") or {}
        if fn.get("name"):
            part["name"] += fn["name"]
        if fn.get("arguments"):
            part["arguments"] += fn["arguments"]

    def drain(self) -> list[ToolCall]:
        calls = []
        for idx in sorted(self.parts):
            p = self.parts[idx]
            args = parse_arguments(p["arguments"])
            if args is None or not p["name"]:
                log.warning("dropping a tool call with unreadable arguments")
                continue
            calls.append(ToolCall(id=p["id"] or f"call_{idx}", name=p["name"], arguments=args))
        self.parts.clear()
        return calls


async def stream_completion(
    http: httpx.AsyncClient, proc: LlamaProcess, body: dict[str, Any]
) -> AsyncIterator[StreamChunk]:
    """POST one streaming completion and turn the SSE into StreamChunks."""
    # In this GGUF, token 100 is <|channel>. Some llama.cpp builds
    # still start a hidden channel with reasoning_effort=none (including
    # for constrained JSON). A long hidden preface can eat the triage
    # timeout. Limit this workaround to the exact tested vocabulary.
    if proc.spec.id == "medgemma-2-e4b-q4_k_m" and body.get("reasoning_effort") == "none":
        body = {**body, "logit_bias": [[100, False]]}
    url = f"{proc.base_url}/v1/chat/completions"
    tools = _ToolAccumulator()
    finish: str | None = None
    usage: Usage | None = None
    ended = False
    async with http.stream("POST", url, json=body, headers=proc.headers) as resp:
        if resp.status_code != 200:
            detail = (await resp.aread()).decode("utf-8", "replace")
            # A server error can echo chart text. Never copy it into the log.
            log.warning("llama-server returned HTTP %s", resp.status_code)
            if resp.status_code == 400 and "context" in detail.lower():
                raise BadRequest(TOO_LONG, code="too_long")
            raise ModelUnavailable(GONE)
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                ended = True
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                # A lost word (for example a negation) can reverse the
                # meaning of an answer. Never join text over a missing frame.
                raise ModelUnavailable(GONE, code="incomplete") from None
            if not isinstance(obj, dict):
                raise ModelUnavailable(GONE, code="incomplete")
            if "error" in obj:
                msg = str(obj["error"])
                log.warning("llama-server stream error")
                raise BadRequest(TOO_LONG, code="too_long") if "context" in msg.lower() \
                    else ModelUnavailable(GONE)
            if obj.get("usage"):
                u = obj["usage"]
                usage = Usage(
                    prompt_tokens=u.get("prompt_tokens", 0),
                    completion_tokens=u.get("completion_tokens", 0),
                )
            for choice in obj.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("reasoning_content"):
                    yield StreamChunk(kind="reasoning", text=delta["reasoning_content"])
                if delta.get("content"):
                    yield StreamChunk(kind="text", text=delta["content"])
                for tc in delta.get("tool_calls") or []:
                    tools.add(tc)
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
    if not ended and not finish:
        raise ModelUnavailable(GONE, code="incomplete")
    for call in tools.drain():
        yield StreamChunk(kind="tool_call", tool_call=call)
    yield StreamChunk(kind="done", finish_reason=finish, usage=usage, model=proc.spec.id)


# ---------------------------------------------------------------- the client


class LlamaClient:
    """``contracts.ModelClient`` for one role. Get it from ``ensure_loaded(role)``."""

    def __init__(self, manager: LlamaModelManager, role: ModelRole) -> None:
        self._manager = manager
        self.role = role

    @property
    def model_id(self) -> str:
        return self._manager.model_for(self.role) or ""

    @property
    def vision(self) -> bool:
        return self._manager.has_vision(self.role)

    def __repr__(self) -> str:
        return f"LlamaClient(role={self.role!r}, model={self.model_id!r})"

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] | None = None,
        thinking: bool = True,
        max_tokens: int = 4096,
        temperature: float | None = None,
        images: Sequence[ImageInput] | None = None,
        json_schema: dict[str, Any] | None = None,
        thinking_budget: int | None = None,
    ) -> AsyncIterator[StreamChunk]:
        if images and not self.vision:
            raise BadRequest(NO_PICTURES, code="no_vision")
        body = build_body(
            messages, tools=tools, json_schema=json_schema, thinking=thinking,
            max_tokens=max_tokens, temperature=temperature, images=images,
            thinking_budget=thinking_budget,
        )
        async with self._manager.lease(self.role) as lease:
            yielded = False
            for attempt in range(2):
                proc = lease.process
                try:
                    # Keep prompts, images and the launch token on the
                    # loopback connection even if HTTP_PROXY is configured.
                    async with httpx.AsyncClient(timeout=TIMEOUT, trust_env=False) as http:
                        async for chunk in stream_completion(http, proc, body):
                            yielded = True
                            yield chunk
                    return
                except (httpx.TransportError, ModelUnavailable) as exc:
                    if isinstance(exc, httpx.TransportError) and not yielded:
                        # Did the server die? Its exit can lag the broken connection.
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(proc.wait(), 2.0)
                    if yielded or attempt == 1 or proc.alive:
                        log.warning("request to %s failed (%s)", proc.spec.id, type(exc).__name__)
                        raise ModelUnavailable(GONE, code="incomplete" if yielded else None) from exc
                    # The server died before answering: restart it (once) and retry.
                    await lease.recover()

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] | None = None,
        json_schema: dict[str, Any] | None = None,
        thinking: bool = True,
        max_tokens: int = 2048,
        temperature: float | None = None,
        images: Sequence[ImageInput] | None = None,
        thinking_budget: int | None = None,
    ) -> ChatResult:
        """``thinking_budget`` caps the reasoning tokens of a thinking request (None = no cap)."""
        result = await self._collect(
            messages, tools=tools, json_schema=json_schema, thinking=thinking,
            max_tokens=max_tokens, temperature=temperature, images=images,
            thinking_budget=thinking_budget,
        )
        if (
            thinking and json_schema is None and not result.content and not result.tool_calls
            and result.finish_reason == "length"
        ):
            log.info("reasoning used the whole budget; retrying without thinking")
            result = await self._collect(
                messages, tools=tools, json_schema=None, thinking=False,
                max_tokens=max_tokens, temperature=temperature, images=images,
            )
        if json_schema is None and not result.content and not result.tool_calls:
            # Seen once with the small model right after a tool result: an empty "stop".
            log.info("empty answer; asking once more")
            result = await self._collect(
                messages, tools=tools, json_schema=None, thinking=thinking,
                max_tokens=max_tokens, temperature=temperature, images=images,
                thinking_budget=thinking_budget,
            )
        if json_schema is not None:
            for attempt in range(2):
                try:
                    json.loads(result.content)
                    break
                except (json.JSONDecodeError, ValueError):
                    if attempt == 1:
                        raise ModelOutputError(UNREADABLE) from None
                    result = await self._collect(
                        messages, tools=tools, json_schema=json_schema, thinking=False,
                        max_tokens=max_tokens, temperature=0.0, images=images,
                    )
        return result

    async def _collect(self, messages, **kw) -> ChatResult:
        text: list[str] = []
        reasoning: list[str] = []
        calls: list[ToolCall] = []
        finish = None
        usage = Usage()
        model_id = ""
        stream = self.stream(messages, **kw)
        try:
            async for chunk in stream:
                if chunk.kind == "text":
                    text.append(chunk.text)
                elif chunk.kind == "reasoning":
                    reasoning.append(chunk.text)
                elif chunk.kind == "tool_call" and chunk.tool_call:
                    calls.append(chunk.tool_call)
                elif chunk.kind == "done":
                    finish = chunk.finish_reason
                    usage = chunk.usage or usage
                    model_id = chunk.model or self.model_id
        finally:
            await stream.aclose()
        return ChatResult(
            content="".join(text).strip(),
            reasoning="".join(reasoning).strip() or None,
            tool_calls=calls,
            finish_reason=finish,
            usage=usage,
            model=model_id or self.model_id,
        )
