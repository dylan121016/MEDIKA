"""The optional add-ons MEDIKA knows about: what each does, its files, size and licence.

Nothing here downloads or imports anything heavy. The runtime downloads the files (one
catalogue entry per Hugging Face repository) into ``models_dir()/specialists/<entry id>/``;
an add-on is ready when every file of every entry it needs is on disk with the right size
and its Python libraries are installed (the ``specialists`` extra).

File names and byte sizes were read from the public Hugging Face API on 2026-12-07 (see
docs/architecture.md). Revisions are pinned so a later upload cannot change what runs.
"""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path

from medika import config


@dataclass(frozen=True)
class RepoFile:
    name: str
    bytes: int


@dataclass(frozen=True)
class Repo:
    """One download: a Hugging Face model repository at a pinned revision."""

    id: str  # folder name under models/specialists/, and the catalogue id for the runtime
    hf_repo: str
    revision: str
    files: tuple[RepoFile, ...]
    licence: str
    licence_url: str

    @property
    def size_bytes(self) -> int:
        return sum(f.bytes for f in self.files)


@dataclass(frozen=True)
class AddOn:
    id: str
    name: str  # Settings → Advanced only
    summary: str  # what it does, in plain words
    repos: tuple[Repo, ...]
    licence: str
    evidence: str  # one line: what we measured (docs/specialists.md has the details)

    @property
    def size_bytes(self) -> int:
        return sum(r.size_bytes for r in self.repos)

    @property
    def size_gb(self) -> float:
        return round(self.size_bytes / 1e9, 2)


_APACHE = "Apache-2.0"
_APACHE_URL = "https://www.apache.org/licenses/LICENSE-2.0"

DISEASE_REPO = Repo(
    id="openmed-disease-108m",
    hf_repo="OpenMed/OpenMed-NER-DiseaseDetect-BioClinical-108M-mlx",
    revision="d9e1a24c2ad320d6b44e441b1a37a0dd76c73118",
    files=(
        RepoFile("config.json", 1_303),
        RepoFile("id2label.json", 54),
        RepoFile("openmed-mlx.json", 602),
        RepoFile("tokenizer.json", 669_187),
        RepoFile("tokenizer_config.json", 633),
        RepoFile("weights.safetensors", 430_909_062),
    ),
    licence=_APACHE,
    licence_url="https://huggingface.co/OpenMed/OpenMed-NER-DiseaseDetect-BioClinical-108M-mlx",
)

PHARMA_REPO = Repo(
    id="openmed-pharma-33m",
    hf_repo="OpenMed/OpenMed-NER-PharmaDetect-ElectraMed-33M-mlx",
    revision="ce6fad358ae4859eca3348795e9a7812ab16d093",
    files=(
        RepoFile("config.json", 1_288),
        RepoFile("id2label.json", 48),
        RepoFile("openmed-mlx.json", 599),
        RepoFile("tokenizer.json", 711_661),
        RepoFile("tokenizer_config.json", 553),
        RepoFile("weights.safetensors", 132_874_070),
    ),
    licence=_APACHE,
    licence_url="https://huggingface.co/OpenMed/OpenMed-NER-PharmaDetect-ElectraMed-33M-mlx",
)

PII_REPO = Repo(
    id="openmed-pii-33m",
    hf_repo="OpenMed/OpenMed-PII-ClinicalE5-Small-33M-v1-mlx-q8",
    revision="7965dd2a28a602aea660804e294fcb5f815dfcce",
    files=(
        RepoFile("config.json", 6_680),
        RepoFile("id2label.json", 2_598),
        RepoFile("openmed-mlx.json", 654),
        RepoFile("tokenizer.json", 711_494),
        RepoFile("tokenizer_config.json", 470),
        RepoFile("weights.safetensors", 37_621_445),
    ),
    licence=_APACHE,
    licence_url="https://huggingface.co/OpenMed/OpenMed-PII-ClinicalE5-Small-33M-v1-mlx-q8",
)

TAGGER = AddOn(
    id="openmed-tagger",
    name="OpenMed condition and medicine tagger",
    summary=(
        "Finds conditions, symptoms and medicines in notes and scanned documents, so they "
        "can be searched and filed. Knows when a note says something is absent or about a "
        "relative."
    ),
    repos=(DISEASE_REPO, PHARMA_REPO),
    licence=_APACHE,
    evidence="On synthetic notes it had not seen: conditions F1 0.95, medicines F1 0.98; about 8 ms a note.",
)

DEIDENTIFIER = AddOn(
    id="openmed-deid",
    name="OpenMed privacy filter",
    summary=(
        "Removes names, addresses, phone numbers, birth dates and record numbers from a "
        "summary before you share it. Keeps the health details and visit dates."
    ),
    repos=(PII_REPO,),
    licence=_APACHE,
    evidence="Found every identifier in 84 across two synthetic sets; blanked 1 of 43 health words.",
)

ADDONS: tuple[AddOn, ...] = (TAGGER, DEIDENTIFIER)

# Python libraries the add-ons import (the `specialists` extra). find_spec only looks.
REQUIRED_MODULES = ("mlx", "openmed", "tokenizers")


def specialists_dir(home: Path | None = None) -> Path:
    return config.models_dir(home) / "specialists"


def repo_dir(repo: Repo, home: Path | None = None) -> Path:
    return specialists_dir(home) / repo.id


def repo_installed(repo: Repo, home: Path | None = None) -> bool:
    """Every file present with the expected size (a half-finished download is not ready)."""
    d = repo_dir(repo, home)
    try:
        return all((d / f.name).stat().st_size == f.bytes for f in repo.files)
    except OSError:
        return False


def libraries_installed() -> bool:
    try:
        return all(importlib.util.find_spec(m) is not None for m in REQUIRED_MODULES)
    except (ImportError, ValueError):
        return False


def addon_ready(addon: AddOn, home: Path | None = None) -> bool:
    return libraries_installed() and all(repo_installed(r, home) for r in addon.repos)


def describe(home: Path | None = None) -> list[dict]:
    """Plain data for Settings → Advanced (through the lead's/runtime's API)."""
    return [
        {
            "id": a.id,
            "name": a.name,
            "summary": a.summary,
            "size_gb": a.size_gb,
            "licence": a.licence,
            "evidence": a.evidence,
            "downloads": [r.id for r in a.repos],
            "ready": addon_ready(a, home),
            "libraries_installed": libraries_installed(),
        }
        for a in ADDONS
    ]
