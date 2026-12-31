"""Shared fixtures (owner: foundation). Area tests live in tests/<area>/.

Every test runs with ``MEDIKA_HOME`` (and ``MEDIKA_MODELS_DIR``) pointing at a fresh
temporary directory, so nothing ever touches the real vault.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medika.app import create_app
from medika.db.testing import accept_consent
from medika.testing import TEST_TOKEN, FakeModelManager


@pytest.fixture(autouse=True)
def medika_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "vault"
    monkeypatch.setenv("MEDIKA_HOME", str(home))
    monkeypatch.setenv("MEDIKA_MODELS_DIR", str(tmp_path / "models"))
    return home


@pytest.fixture
def fake_models() -> FakeModelManager:
    return FakeModelManager()


@pytest.fixture
def app(medika_home: Path, fake_models: FakeModelManager):
    """The app with the agreement already accepted (the consent gate lets requests through).
    For the first-run state, build your own with ``create_app`` and do not accept it."""
    application = create_app(token=TEST_TOKEN, model_manager=fake_models)
    accept_consent(application)
    return application


@pytest.fixture
def client(app) -> TestClient:
    """Authenticated client (sends X-MEDIKA-Token on every request)."""
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        yield c


@pytest.fixture
def anon(app) -> TestClient:
    """Client with no token."""
    with TestClient(app, follow_redirects=False) as c:
        yield c
