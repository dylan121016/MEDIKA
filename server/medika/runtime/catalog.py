"""Where model files live, which are installed, and which model each role uses.

Layout: ``models_dir()/<spec.family>/<file name>`` (the layout the lead's first downloads
already use). The installer links an existing Qwen4 copy (``MEDIKA_QWEN_DIR``) into the same
layout with symlinks; at run time ``MEDIKA_QWEN_DIR`` is also honoured directly.

"Installed" means every file of the spec exists with exactly the catalogue byte size. That
check is a ``stat`` per file: no hashing and no network (downloads verify sha256 before a
file gets its final name).
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from medika import config
from medika.config import MemoryTier, ModelSpec

# Higher is more accurate (and bigger).
QUALITY_RANK = {"BF16": 4, "Q8_0": 3, "Q6_K": 2, "Q4_K_M": 1}

# Installer --quality values → quant of the main model.
QUALITY_FLAGS = {"q4": "Q4_K_M", "q8": "Q8_0", "best": "BF16"}


def family_dir(spec: ModelSpec, models: Path | None = None) -> Path:
    return (models or config.models_dir()) / (spec.family or spec.id)


def file_path(spec: ModelSpec, name: str, models: Path | None = None) -> Path:
    """Where ``name`` of ``spec`` is (or will be) on disk."""
    local = family_dir(spec, models) / name
    qwen = os.environ.get(config.ENV_QWEN_DIR)
    if qwen and spec.role == "clerk" and not local.exists():
        candidate = Path(qwen).expanduser() / name
        if candidate.exists():
            return candidate
    return local


def file_installed(spec: ModelSpec, name: str, size: int, models: Path | None = None) -> bool:
    try:
        return file_path(spec, name, models).stat().st_size == size
    except OSError:
        return False


def is_installed(spec: ModelSpec, models: Path | None = None) -> bool:
    return all(file_installed(spec, f.name, f.bytes, models) for f in spec.files)


def installed_ids(models: Path | None = None) -> set[str]:
    return {s.id for s in config.MODEL_CATALOGUE if is_installed(s, models)}


def rank(spec: ModelSpec) -> int:
    return QUALITY_RANK.get(spec.quant, 0)


def variants(family: str) -> list[ModelSpec]:
    """Every catalogue entry of one family, best first."""
    return sorted(
        (s for s in config.MODEL_CATALOGUE if s.family == family), key=rank, reverse=True
    )


def current_tier(*, memory_gb: float | None = None) -> MemoryTier:
    return config.tier_for(config.system_memory_gb() if memory_gb is None else memory_gb)


def tier_fallback(tier: MemoryTier) -> str | None:
    """The tier's lighter main model for sustained memory pressure (``MemoryTier.fallback``)."""
    return tier.fallback


# ---------------------------------------------------------------- words for people (Advanced)

_SPECIALIST_WORDS = {
    "openmed-disease-108m": ("Condition finder",
                             "Spots conditions and symptoms in notes and documents."),
    "openmed-pharma-33m": ("Medicine finder", "Spots medicines and doses in notes and documents."),
    "openmed-pii-33m": ("Privacy filter",
                        "Takes names, dates and numbers out before you share a summary."),
}
CLERK_NOTE = ("Reads scanned documents instead of the main helper. "
              "No more accurate in our tests, and takes 33 GB.")
BF16_NOTE_64 = "Needs almost all of a 64 GB Mac's memory. No more accurate in our tests."


def wording(spec: ModelSpec, tier: MemoryTier, memory_gb: float) -> tuple[str | None, str | None]:
    """``ModelStatus.label`` and ``note`` (L10, lead's words): plain, never a model name, and
    the note never repeats the label."""
    if spec.role == "specialist":
        return _SPECIALIST_WORDS.get(spec.id, (None, None))
    if spec.role == "clerk":  # L11: a choice in Advanced only, off unless turned on
        if tier.clerk != spec.id:
            return ("Separate document reader", "Too large for this Mac's memory.")
        return ("Separate document reader", CLERK_NOTE)
    size = f"Takes about {spec.size_gb:.0f} GB of disk space."
    if spec.family.endswith("e4b"):
        return ("Small", f"For Macs with less than 24 GB. {size}")
    if spec.quant == "Q4_K_M":
        if spec.id == tier.fallback:
            return ("Lighter", f"MEDIKA switches to it when memory is tight. {size}")
        return ("Lighter", f"For Macs with 24 to 47 GB. {size}")
    if spec.quant == "Q8_0":
        if spec.id == tier.doctor:
            return ("Recommended", f"The best fit for this Mac. {size}")
        if spec.id == tier.fallback:
            return ("Standard", f"MEDIKA switches to it when memory is tight. {size}")
        return ("Standard", f"For Macs with 48 GB or more. {size}")
    if spec.quant == "BF16":
        if memory_gb >= 96:
            return ("Full precision", f"For Macs with 96 GB or more. {size}")
        if memory_gb >= 64:
            return ("Full precision", BF16_NOTE_64)
        return ("Full precision", "Too large for this Mac's memory.")
    return (None, None)


# ---------------------------------------------------------------- installer flags, remembered

INSTALL_FILE = "install.json"  # in MEDIKA_HOME, written by the installer


@dataclass(frozen=True)
class InstallChoice:
    """The installer's --lite / --small / --quality, so the app agrees with what was
    installed (recommended downloads, default main model). Settings.doctor_model still wins."""

    lite: bool = False
    small: bool = False
    quality: str | None = None  # q4 | q8 | best
    qwen_dir: str | None = None  # an existing clerk copy to link instead of downloading


def read_install_choice(home: Path) -> InstallChoice:
    try:
        raw = json.loads((home / INSTALL_FILE).read_text())
        quality = raw.get("quality")
        qwen = raw.get("qwen_dir")
        return InstallChoice(
            lite=bool(raw.get("lite")), small=bool(raw.get("small")),
            quality=quality if quality in QUALITY_FLAGS else None,
            qwen_dir=qwen if isinstance(qwen, str) and qwen else None,
        )
    except (OSError, ValueError, AttributeError):
        return InstallChoice()


def known_qwen_dir(home: Path) -> Path | None:
    """An existing copy of the clerk the person pointed MEDIKA at: ``MEDIKA_QWEN_DIR``, else
    the one the installer remembered in ``install.json``. Never searched for."""
    raw = os.environ.get(config.ENV_QWEN_DIR) or read_install_choice(home).qwen_dir
    return Path(raw).expanduser() if raw else None


def reuse_existing_clerk(home: Path, clerk_id: str, models: Path | None = None) -> bool:
    """Link a complete known copy of the clerk into the models folder. True if linked."""
    src = known_qwen_dir(home)
    if src is None or not _qwen_complete(src, clerk_id):
        return False
    link_qwen(src, clerk_id, models)
    return True


def write_install_choice(home: Path, choice: InstallChoice) -> None:
    home.mkdir(parents=True, exist_ok=True)
    tmp = home / (INSTALL_FILE + ".tmp")
    tmp.write_text(json.dumps(asdict(choice)))
    tmp.replace(home / INSTALL_FILE)


def effective_tier(
    memory_gb: float, *, lite: bool = False, small: bool = False, quality: str | None = None
) -> MemoryTier:
    """The memory tier after the installer's flags: ``quality`` swaps the main model for
    that level of the same family (and drops the fallback if it differs from the tier's)."""
    tier = config.tier_for(memory_gb, lite=lite, small=small)
    if quality and not small:
        quant = QUALITY_FLAGS[quality]
        family = config.model_spec(tier.doctor).family
        pick = next((s for s in variants(family) if s.quant == quant), None)
        if pick is not None and pick.id != tier.doctor:
            tier = replace(tier, doctor=pick.id, fallback=None)
    return tier


@dataclass(frozen=True)
class Choice:
    doctor: str | None  # catalogue id, None = nothing installed
    clerk: str | None  # None = the doctor does the clerk's jobs
    reason: str  # for logs and Settings → Advanced


def choose_doctor(
    tier: MemoryTier,
    installed: set[str],
    *,
    override: str | None = None,
    fallback: str | None = None,
    memory_gb: float | None = None,
) -> tuple[str | None, str]:
    """Pick the main model: the user's choice if installed, else the tier's choice (or the
    pressure fallback) if installed, else the best installed lower quality level of the
    same family, else any installed main model that fits in memory."""
    doctors = [s for s in config.MODEL_CATALOGUE if s.role == "doctor"]
    if override and override in installed and any(s.id == override for s in doctors):
        return override, "chosen in Settings"
    target_id = tier.doctor
    reason = "recommended for this Mac"
    if fallback and not override:
        target_id, reason = fallback, "lighter version while memory is tight"
    if target_id in installed:
        return target_id, reason
    target = config.model_spec(target_id)
    lower = [s for s in variants(target.family) if rank(s) < rank(target) and s.id in installed]
    if lower:
        return lower[0].id, "best installed version"
    mem = config.system_memory_gb() if memory_gb is None else memory_gb
    others = [s for s in doctors if s.id in installed]
    fits = [s for s in others if s.size_bytes / 1e9 <= mem * 0.75]
    if fits:
        return max(fits, key=lambda s: s.size_bytes).id, "installed version that fits"
    if others:
        return min(others, key=lambda s: s.size_bytes).id, "only installed version"
    return None, "nothing installed"


def choose(
    tier: MemoryTier,
    installed: set[str],
    *,
    override: str | None = None,
    fallback: str | None = None,
    memory_gb: float | None = None,
    clerk_enabled: bool = False,
) -> Choice:
    """``clerk_enabled`` is the person's explicit choice (L11): the separate document reader
    is used only when it is installed **and** turned on; otherwise the main helper reads
    documents and nothing is swapped."""
    doctor, reason = choose_doctor(
        tier, installed, override=override, fallback=fallback, memory_gb=memory_gb
    )
    clerk = tier.clerk if clerk_enabled and tier.clerk and tier.clerk in installed else None
    return Choice(doctor=doctor, clerk=clerk, reason=reason)


# ---------------------------------------------------------------- install plan


@dataclass(frozen=True)
class Plan:
    tier: str
    models: tuple[str, ...]  # download order: the first one makes MEDIKA usable
    dropped: tuple[str, ...]  # left out for lack of disk space
    need_bytes: int  # still to download for `models`
    free_bytes: int
    note: str = ""


def file_keys(spec: ModelSpec) -> set[str]:
    """Where each of ``spec``'s files lives, as ``family/name``: two models share a file
    only if both live in the same folder (the 26B levels' Q8_0 projector). Name alone is not
    enough: the three specialists each have their own ``config.json``."""
    return {f"{spec.family or spec.id}/{f.name}" for f in spec.files}


def missing_bytes(spec: ModelSpec, models: Path | None = None, *, skip: set[str] | None = None) -> int:
    """Bytes still to fetch for ``spec`` (files already complete count as zero; ``skip``
    holds ``file_keys`` another planned model already fetches, such as a shared projector)."""
    total = 0
    for f in spec.files:
        if skip is not None and f"{spec.family or spec.id}/{f.name}" in skip:
            continue
        if not file_installed(spec, f.name, f.bytes, models):
            total += f.bytes
    return total


def recommended(tier: MemoryTier, override: str | None = None) -> set[str]:
    """``ModelStatus.recommended`` (lead decision): what the installer fetches and MEDIKA
    needs to be usable: the main model (the person's choice, else the tier's) and the
    specialist add-ons. Everything else is a follow-up."""
    return set(config.recommended_ids(tier, override))


def followups(tier: MemoryTier, *, lite: bool = False, override: str | None = None) -> list[str]:
    """Fetched by the app in the background after first run, in this order: the tier's
    lighter fallback (so the memory-pressure switch has something to switch to), then the
    clerk where the tier installs it by default. Never with ``--lite``. No fallback when the
    person picked a main model other than the tier's."""
    out = list(config.followup_ids(tier, lite=lite))
    if override is not None and override != tier.doctor and tier.fallback in out:
        out.remove(tier.fallback)  # the fallback belongs to the tier's main model
    return out


def plan_install(
    *,
    memory_gb: float,
    free_bytes: int,
    lite: bool = False,
    small: bool = False,
    quality: str | None = None,
    qwen_dir: Path | None = None,
    models: Path | None = None,
    margin: int = 2 * 10**9,
) -> Plan:
    """What the installer downloads: only what makes MEDIKA usable (lead decision). The
    three small specialist add-ons first, then the tier's main model. The fallback and the
    clerk are follow-ups the app fetches in the background (``followups``).

    If the main model does not fit the free disk, the tier's lighter fallback is used as
    the main model instead, then the smallest level of the family. The add-ons stay in
    every plan (0.6 GB). ``quality`` (q4|q8|best) picks the main model's level.
    """
    tier = effective_tier(memory_gb, lite=lite, small=small, quality=quality)
    doctor = config.model_spec(tier.doctor)
    helpers = [s.id for s in config.MODEL_CATALOGUE if s.role == "specialist"] \
        if getattr(tier, "specialists_by_default", False) else []
    wanted = helpers + [doctor.id]

    def need(ids: list[str]) -> int:
        seen: set[str] = set()
        total = 0
        for mid in ids:
            spec = config.model_spec(mid)
            total += missing_bytes(spec, models, skip=seen)
            seen.update(file_keys(spec))
        return total

    candidates = [wanted]
    fallback = tier_fallback(tier)
    if fallback and fallback != doctor.id:
        candidates.append(helpers + [fallback])
    smallest = variants(doctor.family)[-1].id
    if helpers + [smallest] not in candidates:
        candidates.append(helpers + [smallest])
    for ids in candidates:
        if need(ids) + margin <= free_bytes:
            dropped = [m for m in wanted if m not in ids]
            note = (
                "There is not enough free disk space for the best version, so MEDIKA is "
                "getting a lighter one. You can change this later in Settings."
                if dropped else ""
            )
            return Plan(tier.name, tuple(ids), tuple(dropped), need(ids), free_bytes, note)
    return Plan(tier.name, (), tuple(wanted), need(helpers + [smallest]), free_bytes,
                "There is not enough free disk space to get MEDIKA ready.")


def _qwen_complete(qwen_dir: Path, clerk_id: str) -> bool:
    spec = config.model_spec(clerk_id)
    for f in spec.files:
        try:
            if (qwen_dir / f.name).stat().st_size != f.bytes:
                return False
        except OSError:
            return False
    return True


def link_qwen(qwen_dir: Path, clerk_id: str, models: Path | None = None) -> list[Path]:
    """Symlink an existing Qwen4 copy into the models layout. Never copies, moves or
    changes the source files. Returns the links made; raises if any file is missing."""
    spec = config.model_spec(clerk_id)
    if not _qwen_complete(qwen_dir, clerk_id):
        raise FileNotFoundError(f"{qwen_dir} does not hold every {spec.id} file at full size")
    dest = family_dir(spec, models)
    dest.mkdir(parents=True, exist_ok=True)
    made = []
    for f in spec.files:
        link = dest / f.name
        target = (qwen_dir / f.name).resolve()
        if link.is_symlink() or not link.exists():
            if link.is_symlink():
                link.unlink()
            link.symlink_to(target)
            made.append(link)
    return made
