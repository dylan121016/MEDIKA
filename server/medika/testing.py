"""Fakes for tests, so every builder can work without a model. Owner: foundation.

``FakeModelClient`` follows the ModelClient contract, including the verified quirks that
matter to callers: reasoning arrives separately from text, and json_schema forces thinking
off. Canned behaviour:

- ``chat(..., json_schema=...)`` returns ``json_response`` (default: CANNED_CARD) as JSON.
- ``chat``/``stream`` with ``tools`` and no tool result yet in ``messages`` returns one call
  to the first tool, with ``tool_arguments``. Once a ``tool`` message is present it answers.
- Otherwise it returns ``answer`` (default: CANNED_ANSWER, prose then a medika-card fence).
  ``stream`` splits it into small chunks, so the fence arrives across several chunks, which
  is what the brain's stripper must handle.

Every call is recorded in ``client.calls`` for assertions.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

from medika.config import (
    followup_ids,
    model_catalogue,
    recommended_ids,
    system_memory_gb,
    tier_for,
)
from medika.contracts import (
    ANSWER_CARD_FENCE,
    ANSWER_SECTIONS,
    AnswerCard,
    ChatMessage,
    ChatResult,
    ImageInput,
    ModelRole,
    ModelStatus,
    Possibility,
    StreamChunk,
    ToolCall,
    ToolSpec,
    Usage,
)
from medika.errors import ModelUnavailable
from medika.events import EventHub

TEST_TOKEN = "test-token"  # the token the shared test fixtures use

CANNED_CARD = AnswerCard(
    kind="symptom",
    care="routine",
    care_reason="Nothing here sounds urgent, and it is worth mentioning at the next check-up.",
    possibilities=[
        Possibility(
            name="Tension headache",
            why_it_fits="Comes on late in the day and feels like a band.",
            why_it_may_not="Would usually ease with rest.",
            common=True,
        ),
        Possibility(
            name="Not drinking enough water",
            why_it_fits="Busy days and warm weather.",
            why_it_may_not="Would usually come with thirst.",
            common=True,
        ),
    ],
    at_home=["Drink a glass of water.", "Rest somewhere quiet and dim."],
    watch_for=["The worst headache of your life", "Weakness on one side or trouble speaking"],
    ask_the_doctor=["Could anything I take be causing this?"],
)

CANNED_REASONING = "The person describes a mild headache. Nothing points to a red flag."
CANNED_PROSE = (
    f"## {ANSWER_SECTIONS[0]}\n\n"
    "Nothing in your records mentions headaches before.\n\n"
    f"## {ANSWER_SECTIONS[1]}\n\n"
    "Most headaches like this are tension headaches, "
    "and they usually ease with rest and water.\n\n"
    "Worth a call to the doctor if it keeps coming back or wakes you at night.\n\n"
)
CANNED_ANSWER = (
    CANNED_PROSE
    + f"```{ANSWER_CARD_FENCE}\n"
    + CANNED_CARD.model_dump_json(indent=2)
    + "\n```\n"
)


def _chunks(text: str, size: int = 12) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _wants_tool(messages: Sequence[ChatMessage], tools: Sequence[ToolSpec] | None) -> bool:
    return bool(tools) and not any(m.role == "tool" for m in messages)


class FakeModelClient:
    def __init__(
        self,
        *,
        model_id: str = "fake-doctor",
        role: ModelRole = "doctor",
        vision: bool = True,
        answer: str = CANNED_ANSWER,
        reasoning: str = CANNED_REASONING,
        json_response: Any = None,
        tool_arguments: dict[str, Any] | None = None,
        chunk_size: int = 12,
        delay: float = 0.0,
    ) -> None:
        self.model_id = model_id
        self.role = role
        self.vision = vision
        self.answer = answer
        self.reasoning = reasoning
        self.json_response = json_response
        self.tool_arguments = tool_arguments if tool_arguments is not None else {"query": "LDL"}
        self.chunk_size = chunk_size
        self.delay = delay
        self.calls: list[dict[str, Any]] = []

    def _tool_call(self, tools: Sequence[ToolSpec]) -> ToolCall:
        n = sum(1 for c in self.calls if c.get("returned_tool_call"))
        return ToolCall(id=f"call_{n + 1}", name=tools[0].name, arguments=dict(self.tool_arguments))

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
        if json_schema is not None:
            thinking = False  # contract: json_schema forces thinking off
        call = {
            "method": "chat", "messages": list(messages), "tools": tools,
            "json_schema": json_schema, "thinking": thinking, "max_tokens": max_tokens,
            "images": list(images or []),
            # what the real client would send as thinking_budget_tokens (None if not thinking)
            "thinking_budget": thinking_budget if thinking else None,
        }
        self.calls.append(call)
        if self.delay:
            await asyncio.sleep(self.delay)
        reasoning = self.reasoning if thinking else None
        if json_schema is not None:
            payload = self.json_response if self.json_response is not None else CANNED_CARD
            content = (
                payload.model_dump_json() if hasattr(payload, "model_dump_json")
                else json.dumps(payload)
            )
            return ChatResult(content=content, finish_reason="stop", model=self.model_id,
                              usage=Usage(prompt_tokens=100, completion_tokens=50))
        if _wants_tool(messages, tools):
            call["returned_tool_call"] = True
            return ChatResult(
                content="", reasoning=reasoning, tool_calls=[self._tool_call(tools)],
                finish_reason="tool_calls", model=self.model_id,
                usage=Usage(prompt_tokens=100, completion_tokens=20),
            )
        return ChatResult(
            content=self.answer, reasoning=reasoning, finish_reason="stop",
            model=self.model_id, usage=Usage(prompt_tokens=100, completion_tokens=200),
        )

    async def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] | None = None,
        thinking: bool = True,
        max_tokens: int = 4096,
        temperature: float | None = None,
        images: Sequence[ImageInput] | None = None,
        thinking_budget: int | None = None,
    ) -> AsyncIterator[StreamChunk]:
        call = {
            "method": "stream", "messages": list(messages), "tools": tools,
            "thinking": thinking, "max_tokens": max_tokens, "images": list(images or []),
            "thinking_budget": thinking_budget if thinking else None,
        }
        self.calls.append(call)
        if thinking:
            for piece in _chunks(self.reasoning, self.chunk_size):
                if self.delay:
                    await asyncio.sleep(self.delay)
                yield StreamChunk(kind="reasoning", text=piece)
        if _wants_tool(messages, tools):
            call["returned_tool_call"] = True
            yield StreamChunk(kind="tool_call", tool_call=self._tool_call(tools))
            yield StreamChunk(kind="done", finish_reason="tool_calls")
            return
        for piece in _chunks(self.answer, self.chunk_size):
            if self.delay:
                await asyncio.sleep(self.delay)
            yield StreamChunk(kind="text", text=piece)
        yield StreamChunk(
            kind="done", finish_reason="stop",
            usage=Usage(prompt_tokens=100, completion_tokens=200),
        )


class FakeModelManager:
    """A ModelManager with one loaded doctor and (optionally) a clerk; no processes."""

    def __init__(
        self,
        doctor: FakeModelClient | None = None,
        clerk: FakeModelClient | None = None,
        *,
        available: bool = True,
        memory_gb: float | None = None,  # pick the tier as if this Mac had this much memory
    ) -> None:
        self.doctor = doctor or FakeModelClient()
        self.clerk = clerk
        self.available = available
        self.loaded: set[str] = set()
        self.hub: EventHub[ModelStatus] = EventHub()
        tier = tier_for(memory_gb if memory_gb is not None else system_memory_gb())
        wanted = recommended_ids(tier)
        later = set(followup_ids(tier))
        self._states: dict[str, ModelStatus] = {
            spec.id: ModelStatus(
                role=spec.role, id=spec.id, name=spec.name, size_gb=spec.size_gb,
                state="ready" if available and spec.id == tier.doctor else "missing",
                recommended=spec.id in wanted,
                optional_followup=spec.id in later,
            )
            for spec in model_catalogue()
        }

    def status(self) -> list[ModelStatus]:
        return list(self._states.values())

    def _set(self, model_id: str, **changes: Any) -> ModelStatus:
        st = self._states[model_id].model_copy(update=changes)
        self._states[model_id] = st
        self.hub.publish(st)
        return st

    async def ensure_loaded(self, role: ModelRole) -> FakeModelClient:
        if not self.available:
            raise ModelUnavailable("MEDIKA is still getting ready. Please finish setting up first.")
        self.loaded.add(role)
        if role == "clerk" and self.clerk is not None:
            return self.clerk
        return self.doctor

    async def unload(self, role: ModelRole) -> None:
        self.loaded.discard(role)

    async def download(self, model_id: str) -> None:
        self._set(model_id, state="downloading", progress=0.0)
        self._set(model_id, state="ready", progress=1.0)

    async def cancel(self, model_id: str) -> None:
        self._set(model_id, state="missing", progress=0.0)

    async def delete(self, model_id: str) -> None:
        self._set(model_id, state="missing", progress=0.0)

    def events(self) -> AsyncIterator[ModelStatus]:
        return self.hub.subscribe()

    async def aclose(self) -> None:
        self.hub.close()
