"""Model requests don't log chart data or assume vocabularies match."""
import json
from types import SimpleNamespace

import httpx
import pytest

from medika.errors import ModelUnavailable
from medika.runtime.client import stream_completion


@pytest.mark.parametrize("model,mode,expected", [
    ("medgemma-2-e4b-q4_k_m", "none", [[100, False]]),
    ("medgemma-2-e4b-q4_k_m", "high", None),
    ("medgemma-2-26b-q4_k_m", "none", None),
    ("unknown", "none", None),
])
async def test_channel_control_only_for_installed_vocabulary(model, mode, expected):
    proc = SimpleNamespace(spec=SimpleNamespace(id=model), base_url="http://stub", headers={})

    def handle(request):
        assert json.loads(request.content).get("logit_bias") == expected
        return httpx.Response(200, text="data: [DONE]\n\n")

    body = {"reasoning_effort": mode}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        events = [event async for event in stream_completion(client, proc, body)]
    assert events[-1].kind == "done" and events[-1].model == model
    assert "logit_bias" not in body  # the manager can retry with another model


@pytest.mark.parametrize("status", [500, 200])
async def test_runtime_errors_never_echo_prompt_to_log(status, caplog):
    proc = SimpleNamespace(spec=SimpleNamespace(id="local"), base_url="http://stub", headers={})

    def handle(request):
        return httpx.Response(status, text='data: {"error":"chart text should be private"}\n\n')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ModelUnavailable):
            _ = [event async for event in stream_completion(client, proc, {})]
    assert "chart text" not in caplog.text


@pytest.mark.parametrize("tail", ["", 'data: {"choices": BROKEN\n\ndata: [DONE]\n\n'])
async def test_cut_off_or_lost_stream_frame_cannot_finalize_the_reply(tail):
    proc = SimpleNamespace(spec=SimpleNamespace(id="local"), base_url="http://stub", headers={})

    def handle(request):
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"You should"}}]}\n\n' + tail)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        events = []
        with pytest.raises(ModelUnavailable) as exc:
            async for event in stream_completion(client, proc, {}):
                events.append(event)
        assert exc.value.code == "incomplete"
        assert [e.kind for e in events] == ["text"]
