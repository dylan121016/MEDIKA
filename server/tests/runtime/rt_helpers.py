"""Helpers shared by the runtime tests (imported by conftest and tests)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

from medika import config
from medika.config import MemoryTier, ModelFile, ModelSpec
from medika.contracts import Settings

FAKE_SERVER = Path(__file__).with_name("fake_llama_server.py")


# ---------------------------------------------------------------- tiny catalogue

SHARED_MMPROJ = ModelFile("mmproj-fam-Q8_0.gguf", 300, "mmproj")


def _doctor(quant: str, size: int, mmproj: ModelFile = SHARED_MMPROJ) -> ModelSpec:
    name = f"fam-{quant}.gguf"
    return ModelSpec(
        id=f"fam-{quant.lower()}", name=f"Fam ({quant})", role="doctor", hf_repo="test/fam",
        files=(ModelFile(name, size), mmproj), main_file=name, family="fam", quant=quant,
        context=32768, licence="test",
    )


CATALOGUE = (
    _doctor("Q4_K_M", 1000),
    _doctor("Q8_0", 2000),
    _doctor("BF16", 4000, ModelFile("mmproj-fam-BF16.gguf", 600, "mmproj")),
    ModelSpec(
        id="small-q4_k_m", name="Small (Q4_K_M)", role="doctor", hf_repo="test/small",
        files=(ModelFile("small.gguf", 500), ModelFile("mmproj-small.gguf", 100, "mmproj")),
        main_file="small.gguf", family="small", quant="Q4_K_M", context=32768, licence="test",
    ),
    ModelSpec(
        id="clerk-q4_k_m", name="Clerk (Q4_K_M)", role="clerk", hf_repo="test/clerk",
        files=(
            ModelFile("clerk-00001-of-00002.gguf", 50),
            ModelFile("clerk-00002-of-00002.gguf", 700),
            ModelFile("mmproj-clerk.gguf", 80, "mmproj"),
        ),
        main_file="clerk-00001-of-00002.gguf", family="clerk", quant="Q4_K_M",
        context=32768, licence="test",
    ),
    ModelSpec(
        id="helper-x", name="Helper", role="specialist", hf_repo="test/helper",
        files=(ModelFile("config.json", 20), ModelFile("weights.safetensors", 400)),
        main_file="weights.safetensors", family="specialists/helper-x", context=0,
        licence="test", revision="abc123",
    ),
    ModelSpec(  # same file names as helper-x, in its own folder: nothing is shared
        id="helper-y", name="Helper 2", role="specialist", hf_repo="test/helper-y",
        files=(ModelFile("config.json", 30), ModelFile("weights.safetensors", 500)),
        main_file="weights.safetensors", family="specialists/helper-y", context=0,
        licence="test", revision="def456",
    ),
)


TIERS = (
    MemoryTier("small", 0, 24, doctor="small-q4_k_m", fallback=None, clerk=None,
               clerk_policy="none", clerk_by_default=False, resident_gb=7),
    MemoryTier("standard", 24, 48, doctor="fam-q4_k_m", fallback=None, clerk=None,
               clerk_policy="none", clerk_by_default=False, resident_gb=20),
    MemoryTier("large", 48, 64, doctor="fam-q8_0", fallback="fam-q4_k_m", clerk="clerk-q4_k_m",
               clerk_policy="swap", clerk_by_default=False, resident_gb=30),
    MemoryTier("xl", 64, None, doctor="fam-bf16", fallback="fam-q8_0", clerk="clerk-q4_k_m",
               clerk_policy="swap", clerk_by_default=False, resident_gb=55),  # L11
)




def install(spec_id: str, models: Path | None = None) -> None:
    """Create a model's files at their exact catalogue sizes."""
    spec = config.model_spec(spec_id)
    d = (models or config.models_dir()) / spec.family
    d.mkdir(parents=True, exist_ok=True)
    for f in spec.files:
        with open(d / f.name, "wb") as fh:
            fh.truncate(f.bytes)


class StubVault:
    def __init__(self, keep_loaded_minutes: int = 30) -> None:
        self.meta: dict[str, str] = {}
        self.keep = keep_loaded_minutes

    def get_meta(self, key: str) -> str | None:
        return self.meta.get(key)

    def set_meta(self, key: str, value: str | None) -> None:
        if value is None:
            self.meta.pop(key, None)
        else:
            self.meta[key] = value

    def get_settings(self) -> Settings:
        return Settings(
            keep_loaded_minutes=self.keep,
            doctor_model=self.meta.get("doctor_model"),
            use_document_reader=self.meta.get("use_document_reader") == "1",  # like the vault
        )


class FakeLlama:
    def __init__(self, path: Path, log: Path) -> None:
        self.path = path
        self.log = log

    def events(self, kind: str | None = None) -> list[dict]:
        if not self.log.exists():
            return []
        out = [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]
        return [e for e in out if kind is None or e["event"] == kind]

    def starts(self) -> list[dict]:
        return self.events("start")

    def last_pid(self) -> int:
        return self.starts()[-1]["pid"]

    def requests(self) -> list[dict]:
        return [e["body"] for e in self.events("request")]


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return bool(out.stdout.strip()) and not out.stdout.strip().startswith("Z")


def wait_for(predicate, timeout: float = 10.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


async def await_for(predicate, timeout: float = 10.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(interval)
    return predicate()
