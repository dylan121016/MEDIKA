"""Fixtures for the runtime tests: a fake llama-server, a tiny model catalogue, a stub vault."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest
from rt_helpers import CATALOGUE, FAKE_SERVER, TIERS, FakeLlama, StubVault

from medika import config


@pytest.fixture
def catalogue(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(config, "MODEL_CATALOGUE", CATALOGUE)
    monkeypatch.setattr(config, "MEMORY_TIERS", TIERS)
    return CATALOGUE


@pytest.fixture
def models_dir(medika_home: Path) -> Path:
    d = config.models_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


@pytest.fixture
def vault() -> StubVault:
    return StubVault()


@pytest.fixture
def fake_llama(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeLlama:
    exe = tmp_path / "bin" / "llama-server"
    exe.parent.mkdir()
    exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{FAKE_SERVER}" "$@"\n')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    log = tmp_path / "fake-llama.jsonl"
    monkeypatch.setenv("MEDIKA_LLAMA_SERVER", str(exe))
    monkeypatch.setenv("FAKE_LLAMA_LOG", str(log))
    monkeypatch.setenv("FAKE_LLAMA_LOAD_SECONDS", "0.3")
    return FakeLlama(exe, log)
