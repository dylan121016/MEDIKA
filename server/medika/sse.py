"""Server-sent events over HTTP (GET or POST).

Wire format per event::

    event: <name>\\n
    data: <one line of JSON>\\n
    \\n

Keep-alive comment lines (``: ping``) are sent every ``keepalive`` seconds while the producer
is quiet. If the producer raises, the stream ends with an ``error`` event in plain words
instead of a broken connection. When the client goes away the producer is closed, so its
``finally`` blocks run (use them to stop generation).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator, Callable
from typing import Any

from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from medika.contracts import SSEEvent, Vault
from medika.errors import MEDIKAError

log = logging.getLogger(__name__)

# Event names (design §7). Keep in step with contracts.SSEEventName and web/src/api/types.ts.
EMERGENCY = "emergency"
CONTEXT = "context"
STATUS = "status"
TOKEN = "token"
SUMMARY = "summary"
SECOND_LOOK = "second_look"
DONE = "done"
ERROR = "error"
IMPORT = "import"
MODEL = "model"

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-store",
    "X-Accel-Buffering": "no",
}

GENERIC_ERROR = "Something went wrong on this Mac. Please try again."


def encode(event: str, data: Any) -> bytes:
    if isinstance(data, BaseModel):
        payload = data.model_dump_json()
    else:
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event}\ndata: {payload}\n\n".encode()


def encode_event(ev: SSEEvent) -> bytes:
    return encode(ev.event, ev.data)


async def _frames(
    events: AsyncIterator[SSEEvent | tuple[str, Any]], keepalive: float,
    access: Callable[[], bool] | None = None,
) -> AsyncIterator[bytes]:
    it = aiter(events)
    pending: asyncio.Task | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(anext(it))
            done, _ = await asyncio.wait({pending}, timeout=keepalive)
            if not done:
                yield b": ping\n\n"
                continue
            task, pending = pending, None
            try:
                ev = task.result()
            except StopAsyncIteration:
                return
            except MEDIKAError as exc:
                yield encode(ERROR, {"message": exc.message})
                return
            except Exception:
                log.exception("SSE producer failed")
                yield encode(ERROR, {"message": GENERIC_ERROR})
                return
            # A model can continue producing tokens after someone closes a
            # profile. The emergency warning itself must always get through.
            event_name = ev.event if isinstance(ev, SSEEvent) else ev[0]
            if access and event_name != EMERGENCY and not access():
                yield encode(ERROR, {"code": "locked", "message": "A profile locked. Unlock it to continue."})
                return
            if isinstance(ev, SSEEvent):
                yield encode_event(ev)
            else:
                name, data = ev
                yield encode(name, data)
    finally:
        if pending is not None:
            pending.cancel()
            with contextlib.suppress(BaseException):
                await pending
        aclose = getattr(it, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()


def sse_response(
    events: AsyncIterator[SSEEvent | tuple[str, Any]], *, keepalive: float = 15.0,
    vault: Vault | None = None,
) -> StreamingResponse:
    """Wrap an async iterator of ``SSEEvent`` (or ``(name, data)`` pairs) as a response."""
    access = None
    if vault is not None:
        generation = vault.profile_session().generation

        def access() -> bool:
            return generation == vault.profile_session().generation

    return StreamingResponse(
        _frames(events, keepalive, access), media_type="text/event-stream", headers=SSE_HEADERS
    )
