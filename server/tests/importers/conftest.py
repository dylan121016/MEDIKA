"""Shared fixtures for the importer tests. Every test gets a real temporary vault."""

from __future__ import annotations

import pytest

from medika.contracts import MemberCreate
from medika.db.testing import temp_vault
from medika.importers import build_import_queue
from medika.testing import FakeModelManager

@pytest.fixture
def vault(tmp_path):
    v = temp_vault(tmp_path)
    yield v
    v.close()


@pytest.fixture
def jane(vault):
    return vault.create_member(MemberCreate(name="Jane Doe", birth_date="1984-03-09", sex="female"))


@pytest.fixture
def models():
    return FakeModelManager(available=False)


@pytest.fixture
async def queue(vault, models):
    q = build_import_queue(vault, models, [])
    await q.start()
    yield q
    await q.aclose()


