"""Constants, paths, memory tiers and the model catalogue.

Paths are resolved at call time (never at import time) so tests can point ``MEDIKA_HOME``
at a temporary directory with ``monkeypatch.setenv`` and every caller follows.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from medika import __version__

APP_NAME = "MEDIKA"
# Keychain service for the vault key.
KEYCHAIN_SERVICE = "MEDIKA vault key"
WORDMARK = "medika."  # lowercase with a full stop (design §2)
TAGLINE = "Care begins at home."
VERSION = __version__

HOST = "127.0.0.1"  # the server never binds anything else
TOKEN_HEADER = "X-MEDIKA-Token"
TOKEN_COOKIE = "medika_token"
TOKEN_QUERY = "token"
# The native shell proves itself with this header on shell-only endpoints (L5 reset nonce).
# The shell generates the secret per launch and passes it in the environment, not argv.
SHELL_HEADER = "X-MEDIKA-Shell"
ENV_SHELL_SECRET = "MEDIKA_SHELL_SECRET"
READY_PREFIX = "MEDIKA_READY"  # `medika serve` prints "MEDIKA_READY <url>" once listening

ENV_HOME = "MEDIKA_HOME"
ENV_MODELS_DIR = "MEDIKA_MODELS_DIR"  # share downloaded models across dev vaults
ENV_QWEN_DIR = "MEDIKA_QWEN_DIR"  # existing Qwen4 GGUF files; skips that download

def _default_home() -> Path:
    """Where MEDIKA keeps everything, per platform: Application Support on macOS,
    %LOCALAPPDATA% on Windows, XDG data home elsewhere."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


DEFAULT_HOME = _default_home()

# Family avatar colours: sage, clay, oat and forest tints, assigned at creation (stored by
# name in members.color). Hex values live in web/src/styles/tokens.css as --avatar-<name>.
AVATAR_COLORS: tuple[str, ...] = (
    "sage", "clay", "oat", "forest", "sage-deep", "clay-deep", "oat-deep", "forest-deep",
)

# Defaults for settings stored in the meta table (see contracts.Settings).
DEFAULT_EMERGENCY_NUMBER = "120"
DEFAULT_CRISIS_NUMBER = "120"  # China has one emergency number; brain owns the per-country table
DEFAULT_COUNTRY = "CN"
DEFAULT_KEEP_LOADED_MINUTES = 30
DOCTOR_CONTEXT = 32_768
CLERK_CONTEXT = 32_768


# ---------------------------------------------------------------- paths


def vault_dir() -> Path:
    """The vault (MEDIKA home). ``MEDIKA_HOME`` overrides; all tests must set it."""
    env = os.environ.get(ENV_HOME)
    return Path(env).expanduser() if env else DEFAULT_HOME.expanduser()


def ensure_vault_dir(path: Path | None = None) -> Path:
    """Create the vault with mode 0700 (design §5 privacy rule 4) and return it."""
    p = path or vault_dir()
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(p, 0o700)
    return p


def db_path(home: Path | None = None) -> Path:
    """The vault database."""
    return (home or vault_dir()) / "medika.db"


def files_dir(home: Path | None = None) -> Path:
    """Originals, content-addressed by sha256 (owned by the vault builder)."""
    return (home or vault_dir()) / "files"


def previews_dir(home: Path | None = None) -> Path:
    return (home or vault_dir()) / "previews"


def models_dir(home: Path | None = None) -> Path:
    """Downloaded GGUFs. ``MEDIKA_MODELS_DIR`` overrides (so dev vaults share one copy)."""
    env = os.environ.get(ENV_MODELS_DIR)
    if env:
        return Path(env).expanduser()
    return (home or vault_dir()) / "models"


def logs_dir(home: Path | None = None) -> Path:
    return (home or vault_dir()) / "logs"


def run_dir(home: Path | None = None) -> Path:
    """Per-launch state: llama-server pids/ports. Safe to delete when MEDIKA is not running."""
    return (home or vault_dir()) / "run"


def system_memory_gb() -> float:
    """Physical memory in binary GB (2^30 bytes: a "64 GB" machine says 64.0).

    Memory tiers compare against this. Model and download sizes use decimal GB (10^9),
    like Finder."""
    if sys.platform == "win32":
        try:
            import ctypes

            class _Memory(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _Memory()
            status.dwLength = ctypes.sizeof(status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return 0.0
            return round(status.ullTotalPhys / 2**30, 1)
        except Exception:
            return 0.0
    try:
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        return 0.0
    return round(total / 2**30, 1)


# ---------------------------------------------------------------- models

ModelRoleName = Literal["doctor", "clerk", "specialist"]


@dataclass(frozen=True)
class ModelFile:
    name: str
    bytes: int
    kind: Literal["weights", "mmproj"] = "weights"


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str  # shown only in Settings → Advanced and /api/models
    role: ModelRoleName
    hf_repo: str
    files: tuple[ModelFile, ...]
    context: int
    licence: str
    # Main weights file passed to `llama-server -m`. For split GGUFs this is the first part;
    # llama.cpp finds the rest next to it.
    main_file: str
    family: str = ""  # variants of one model share a family, e.g. "medgemma-2-26b"
    quant: str = ""  # "Q4_K_M" | "Q8_0" | "BF16"
    notes: str = ""
    revision: str | None = None  # Hugging Face commit to pin; None = main

    @property
    def size_bytes(self) -> int:
        return sum(f.bytes for f in self.files)

    @property
    def size_gb(self) -> float:
        return round(self.size_bytes / 1e9, 1)

    @property
    def mmproj(self) -> str | None:
        return next((f.name for f in self.files if f.kind == "mmproj"), None)


_MEDGEMMA_TERMS = "Google Health AI Developer Foundations terms"
_26B_REPO = "ggml-org/medgemma-2-26B-A4B-it-GGUF"
_26B_MMPROJ_Q8 = ModelFile("mmproj-medgemma-2-26B-A4B-it-Q8_0.gguf", 806_408_160, "mmproj")
_26B_MMPROJ_BF16 = ModelFile("mmproj-medgemma-2-26B-A4B-it-BF16.gguf", 1_194_828_000, "mmproj")


def _medgemma_26b(quant: str, weight_bytes: int, mmproj: ModelFile) -> ModelSpec:
    weights = f"medgemma-2-26B-A4B-it-{quant}.gguf"
    return ModelSpec(
        id=f"medgemma-2-26b-{quant.lower()}",
        name=f"MedGemma 2 26B ({quant})",
        role="doctor",
        hf_repo=_26B_REPO,
        files=(ModelFile(weights, weight_bytes), mmproj),
        main_file=weights,
        family="medgemma-2-26b",
        quant=quant,
        context=DOCTOR_CONTEXT,
        licence=_MEDGEMMA_TERMS,
    )


# File names and byte sizes verified from the public Hugging Face tree API on 2026-12-07
# (see docs/architecture.md). Do not guess new entries; verify and record them first.
_CORE_CATALOGUE: tuple[ModelSpec, ...] = (
    # Three quality levels of the main model; MEMORY_TIERS picks one.
    _medgemma_26b("Q4_K_M", 16_392_451_136, _26B_MMPROJ_Q8),  # 17.2 GB with projector
    _medgemma_26b("Q8_0", 26_859_860_832, _26B_MMPROJ_Q8),  # 27.7 GB
    _medgemma_26b("BF16", 50_505_136_992, _26B_MMPROJ_BF16),  # 51.7 GB
    ModelSpec(
        id="medgemma-2-e4b-q4_k_m",
        name="MedGemma 2 E4B (Q4_K_M)",
        role="doctor",
        hf_repo="ggml-org/medgemma-2-E4B-it-GGUF",
        files=(
            ModelFile("medgemma-2-E4B-it-Q4_K_M.gguf", 5_648_984_352),
            ModelFile("mmproj-medgemma-2-E4B-it-Q8_0.gguf", 559_874_688, "mmproj"),
        ),
        main_file="medgemma-2-E4B-it-Q4_K_M.gguf",
        family="medgemma-2-e4b",
        quant="Q4_K_M",
        context=DOCTOR_CONTEXT,
        licence=_MEDGEMMA_TERMS,
        notes="Measured: ~4.5 GB resident at -c 16384, 27-30 tok/s on M5 Pro.",
    ),
    ModelSpec(
        id="qwen4-35b-a3b-q4_k_m",
        name="Qwen4 35B-A3B (Q4_K_M)",
        role="clerk",
        hf_repo="ggml-org/Qwen4-35B-A3B-GGUF",
        files=(
            ModelFile("Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf", 10_948_032),
            ModelFile("Qwen4-35B-A3B-Q4_K_M-00002-of-00003.gguf", 27_989_660_224),
            ModelFile("Qwen4-35B-A3B-Q4_K_M-00003-of-00003.gguf", 4_897_230_240),
            ModelFile("mmproj-Qwen4-35B-A3B-Q8_0.gguf", 614_194_208, "mmproj"),
        ),
        main_file="Qwen4-35B-A3B-Q4_K_M-00001-of-00003.gguf",
        family="qwen4-35b-a3b",
        quant="Q4_K_M",
        context=CLERK_CONTEXT,
        licence="Apache-2.0 (check the model card at download time)",
        notes="Q4_K_M is 32.9 GB on disk, larger than design §3 first assumed (D12).",
    ),
)


# Specialist add-ons come from medika/specialists/catalogue.py (their owner's source of truth),
# imported on first use so config stays cheap and free of import cycles. Display names for
# Settings → Advanced; the files, sizes and revisions are not duplicated here.
_SPECIALIST_NAMES = {
    "openmed-disease-108m": "OpenMed DiseaseDetect 108M (MLX)",
    "openmed-pharma-33m": "OpenMed PharmaDetect 33M (MLX)",
    "openmed-pii-33m": "OpenMed PII ClinicalE5 33M 8-bit (MLX)",
}
_SPECIALIST_NOTES = {
    "openmed-disease-108m": "Specialist add-on; the tagger needs both openmed-disease-108m "
    "and openmed-pharma-33m.",
    "openmed-pharma-33m": "Specialist add-on; the tagger needs both openmed-disease-108m "
    "and openmed-pharma-33m.",
    "openmed-pii-33m": "Specialist add-on: the privacy filter.",
}


def _specialist_specs() -> tuple[ModelSpec, ...]:
    try:
        from medika.specialists.catalogue import ADDONS
    except ModuleNotFoundError as exc:
        if exc.name and "medika.specialists".startswith(exc.name):
            return ()
        raise
    specs: list[ModelSpec] = []
    seen: set[str] = set()
    for addon in ADDONS:
        for repo in addon.repos:
            if repo.id in seen:
                continue
            seen.add(repo.id)
            specs.append(ModelSpec(
                id=repo.id,
                name=_SPECIALIST_NAMES.get(repo.id, repo.hf_repo),
                role="specialist",
                hf_repo=repo.hf_repo,
                files=tuple(ModelFile(f.name, f.bytes) for f in repo.files),
                main_file="weights.safetensors",
                family=f"specialists/{repo.id}",  # → models_dir()/specialists/<id>/
                context=0,
                licence=repo.licence,
                notes=_SPECIALIST_NOTES.get(repo.id, "Specialist add-on."),
                revision=repo.revision,
            ))
    return tuple(specs)


def model_catalogue() -> tuple[ModelSpec, ...]:
    """Every model MEDIKA knows: doctors, the clerk, then the specialist add-ons."""
    cached = globals().get("MODEL_CATALOGUE")
    if cached is None:
        cached = _CORE_CATALOGUE + _specialist_specs()
        globals()["MODEL_CATALOGUE"] = cached
    return cached


def __getattr__(name: str):
    # ``config.MODEL_CATALOGUE`` is built on first access (PEP 562). Tests may still
    # monkeypatch it like a plain attribute.
    if name == "MODEL_CATALOGUE":
        return model_catalogue()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def model_spec(model_id: str) -> ModelSpec:
    for spec in model_catalogue():
        if spec.id == model_id:
            return spec
    raise KeyError(model_id)


# ---------------------------------------------------------------- memory tiers (design §3, §13)
# Data, not code: which model each Mac gets is decided only by this table (lead decisions
# L2, L3). Edit a row to change a choice; tier_for() just picks the row.

ClerkPolicy = Literal["none", "swap"]
# "none": no clerk model in this tier; the doctor reads documents.
# "swap": the clerk is never co-resident with the doctor. For a batch of import jobs the
#         runtime unloads the doctor, loads the clerk, runs the jobs, unloads the clerk, and
#         reloads the doctor on next use.


@dataclass(frozen=True)
class MemoryTier:
    name: str
    min_gb: float  # inclusive, in advertised GB (system_memory_gb)
    max_gb: float | None  # exclusive; None = no upper bound
    doctor: str  # MODEL_CATALOGUE id
    fallback: str | None  # doctor to switch to under sustained memory pressure or swap growth
    clerk: str | None  # MODEL_CATALOGUE id this tier may use; None = the doctor reads documents
    clerk_policy: ClerkPolicy
    clerk_by_default: bool  # installed by default (the installer's --lite turns it off)
    resident_gb: float  # approximate memory while the doctor is loaded (BF16 is memory-mapped)
    note: str = ""
    specialists_by_default: bool = True  # the add-ons are small (0.6 GB): every tier installs them


_DOCTOR_E4B = "medgemma-2-e4b-q4_k_m"
_DOCTOR_Q4 = "medgemma-2-26b-q4_k_m"
_DOCTOR_Q8 = "medgemma-2-26b-q8_0"
_DOCTOR_BF16 = "medgemma-2-26b-bf16"
_CLERK = "qwen4-35b-a3b-q4_k_m"

MEMORY_TIERS: tuple[MemoryTier, ...] = (
    MemoryTier(
        "small", 0, 24, doctor=_DOCTOR_E4B, fallback=None,
        clerk=None, clerk_policy="none", clerk_by_default=False, resident_gb=7,
    ),
    MemoryTier(
        "standard", 24, 48, doctor=_DOCTOR_Q4, fallback=None,
        clerk=None, clerk_policy="none", clerk_by_default=False, resident_gb=19,
    ),
    MemoryTier(
        "large", 48, 64, doctor=_DOCTOR_Q8, fallback=_DOCTOR_Q4,
        clerk=_CLERK, clerk_policy="swap", clerk_by_default=False, resident_gb=30,
        note="Clerk optional (Settings → Advanced); never beside the doctor.",
    ),
    MemoryTier(
        "xl", 64, 96, doctor=_DOCTOR_Q8, fallback=_DOCTOR_Q4,
        clerk=_CLERK, clerk_policy="swap", clerk_by_default=False, resident_gb=30,
        note="L10: Q8_0, not BF16. Measured on a 64 GB Mac: Q8_0 passed 34/40 family questions "
             "(numbers 40/40), BF16 33/40 (numbers 38/40) while leaving 5% memory free and "
             "20 GB of swap. BF16 stays a choice in Settings → Advanced.",
    ),
    MemoryTier(
        "xxl", 96, None, doctor=_DOCTOR_BF16, fallback=_DOCTOR_Q8,
        clerk=_CLERK, clerk_policy="swap", clerk_by_default=False, resident_gb=54,
        note="L10: BF16 is the default only where it leaves room (96 GB and up); not measured "
             "on such a Mac yet.",
    ),
)

# Installer flag --small forces this tier.
SMALL_TIER = "small"


def recommended_ids(tier: MemoryTier, doctor_model: str | None = None) -> set[str]:
    """Catalogue ids the first run installs (``ModelStatus.recommended``): the tier's doctor,
    or the user's ``Settings.doctor_model`` choice, plus the specialist add-ons when the tier
    installs them. The fallback and clerk come later (``followup_ids``)."""
    ids = {doctor_model or tier.doctor}
    if tier.specialists_by_default:
        ids |= {s.id for s in model_catalogue() if s.role == "specialist"}
    return ids


def followup_ids(tier: MemoryTier, *, lite: bool = False) -> list[str]:
    """Catalogue ids fetched in the background after the first run
    (``ModelStatus.optional_followup``), in order: the tier's lighter fallback, then the
    clerk where the tier installs it by default. None with ``--lite``."""
    if lite:
        return []
    ids = [tier.fallback, tier.clerk if tier.clerk_by_default else None]
    return [i for i in ids if i is not None]


def tier_for(memory_gb: float, *, lite: bool = False, small: bool = False) -> MemoryTier:
    """Pick the memory tier. Installer flags: ``small`` forces the small tier; ``lite`` drops
    the clerk entirely (the doctor reads documents)."""
    if small:
        tier = next(t for t in MEMORY_TIERS if t.name == SMALL_TIER)
    else:
        tier = next(
            t for t in MEMORY_TIERS
            if memory_gb >= t.min_gb and (t.max_gb is None or memory_gb < t.max_gb)
        )
    if lite and tier.clerk is not None:
        tier = replace(tier, clerk=None, clerk_policy="none", clerk_by_default=False)
    return tier
