"""L9: MEDIKA never starts a download by itself. Starting the server and reading the model
list, status and events makes zero outbound connections, even with a half-finished
download on disk."""

from __future__ import annotations

import json
import socket

import pytest
from fastapi.testclient import TestClient

from medika import config
from medika.app import create_app
from medika.db.testing import accept_consent
from medika.events import network
from medika.testing import TEST_TOKEN


@pytest.fixture
def no_sockets(monkeypatch):
    """Record every attempt to open a network connection that is not loopback."""
    attempts: list = []
    real_connect = socket.socket.connect
    real_create = socket.create_connection

    def connect(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost") and not isinstance(address, str):
            attempts.append(address)
            raise OSError("outbound connection blocked in this test")
        return real_connect(self, address)

    def create_connection(address, *a, **kw):
        if address[0] not in ("127.0.0.1", "::1", "localhost"):
            attempts.append(address)
            raise OSError("outbound connection blocked in this test")
        return real_create(address, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    return attempts


def test_starting_and_listing_makes_no_outbound_requests(medika_home, no_sockets, monkeypatch):
    monkeypatch.setenv("MEDIKA_HF_ENDPOINT", "http://192.0.2.1")  # TEST-NET: never reachable
    # A download interrupted in an earlier launch: it must not resume by itself.
    spec = next(s for s in config.MODEL_CATALOGUE if s.id == "medgemma-2-e4b-q4_k_m")
    d = config.models_dir() / spec.family
    d.mkdir(parents=True)
    part = d / (spec.main_file + ".part")
    with open(part, "wb") as fh:
        fh.truncate(spec.files[0].bytes)
    (d / (spec.main_file + ".state")).write_text(json.dumps([0]))

    before = network.outbound_since_launch
    app = create_app(token=TEST_TOKEN)  # the real factories, real ModelManager
    accept_consent(app)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert c.get("/api/status").status_code == 200
        models = c.get("/api/models").json()
        assert models and all(m["state"] in ("missing", "ready") for m in models)
        assert c.get("/api/settings").status_code == 200
        with c.stream("GET", "/api/models/events") as r:
            for line in r.iter_lines():
                if line.startswith("data:"):
                    break
        manager = app.state.services.models
        assert not manager._downloads  # nothing queued, nothing resumed
        assert manager._current is None  # nothing loaded either
    assert network.outbound_since_launch == before
    assert no_sockets == []
    assert part.stat().st_size == spec.files[0].bytes  # the partial is untouched
