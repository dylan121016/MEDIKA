"""Pure policy: memory pressure, model choice, install plans, Qwen links."""

from __future__ import annotations

from pathlib import Path

import pytest

from medika import config
from medika.runtime import catalog
from medika.runtime.memory import GIB, MemorySample, PressurePolicy, parse_free_pct, parse_swapusage

from rt_helpers import install


def S(t, level=1, swap_gb=11.0):
    return MemorySample(t=t, level=level, swap_used=int(swap_gb * GIB))


def test_parse_sysctl_output():
    text = "total = 13312.00M  used = 11638.38M  free = 1673.62M  (encrypted)"
    assert parse_swapusage(text) == int(11638.38 * 1024**2)
    assert parse_swapusage("total = 0.00M  used = 0.00M  free = 0.00M") == 0
    assert parse_swapusage("garbage") == 0
    assert parse_free_pct("System-wide memory free percentage: 91%") == 91


def test_high_but_steady_swap_does_not_trigger():
    # The development Mac sat at 11.6 GB swap used with normal pressure: not a signal.
    p = PressurePolicy()
    p.reset(S(0, swap_gb=11.6))
    for t in range(30, 3600, 30):
        assert p.observe(S(t, swap_gb=11.6)) is None


def test_sustained_warning_triggers_but_a_blip_does_not():
    p = PressurePolicy(warn_seconds=120)
    p.reset(S(0))
    assert p.observe(S(30, level=2)) is None
    assert p.observe(S(60, level=1)) is None  # blip over
    for t in (90, 120, 150, 180):
        assert p.observe(S(t, level=2)) is None
    assert p.observe(S(210, level=2)) is not None  # 120 s continuous since t=90


def test_critical_twice_in_a_row_triggers():
    p = PressurePolicy(critical_samples=2)
    p.reset(S(0))
    assert p.observe(S(30, level=4)) is None
    assert p.observe(S(60, level=4)) == "critical memory pressure"


def test_swap_growth_must_be_large_and_recent():
    p = PressurePolicy(swap_growth=2 * GIB, swap_recent=GIB // 2, window=300)
    p.reset(S(0, swap_gb=5))
    assert p.observe(S(30, swap_gb=6)) is None
    assert p.observe(S(60, swap_gb=7.5)) is not None  # +2.5 since load, +1.5 in window

    q = PressurePolicy(swap_growth=2 * GIB, swap_recent=GIB // 2, window=300)
    q.reset(S(0, swap_gb=5))
    q.observe(S(30, swap_gb=7.5))  # grew early...
    fired = [q.observe(S(t, swap_gb=7.5)) for t in range(400, 1000, 30)]
    assert fired[-1] is None  # ...but stopped growing: not still a problem


# ---------------------------------------------------------------- choice


def tier(name):
    return next(t for t in config.MEMORY_TIERS if t.name == name)


def test_choose_prefers_override_then_tier_then_lower_quality(catalogue):
    xl = tier("xl")
    everything = {s.id for s in catalogue}
    assert catalog.choose_doctor(xl, everything, memory_gb=64)[0] == "fam-bf16"
    assert catalog.choose_doctor(xl, everything, override="fam-q4_k_m", memory_gb=64)[0] == "fam-q4_k_m"
    # an override that is not a main model (set through PUT /api/settings) is ignored
    assert catalog.choose_doctor(xl, everything, override="clerk-q4_k_m", memory_gb=64)[0] == "fam-bf16"
    assert catalog.choose_doctor(xl, everything, override="nonsense", memory_gb=64)[0] == "fam-bf16"
    # an override that is not installed is ignored
    assert catalog.choose_doctor(xl, {"fam-q8_0"}, override="fam-bf16", memory_gb=64)[0] == "fam-q8_0"
    # the pressure fallback applies only without an override
    assert catalog.choose_doctor(xl, everything, fallback="fam-q8_0", memory_gb=64)[0] == "fam-q8_0"
    assert catalog.choose_doctor(
        xl, everything, override="fam-bf16", fallback="fam-q8_0", memory_gb=64
    )[0] == "fam-bf16"
    # tier choice missing → best lower quality of the family
    assert catalog.choose_doctor(xl, {"fam-q4_k_m", "small-q4_k_m"}, memory_gb=64)[0] == "fam-q4_k_m"
    # nothing of the family → another installed model that fits
    assert catalog.choose_doctor(xl, {"small-q4_k_m"}, memory_gb=64)[0] == "small-q4_k_m"
    assert catalog.choose_doctor(xl, set(), memory_gb=64)[0] is None


def test_clerk_only_when_installed_and_turned_on(catalogue):
    both = {"fam-bf16", "fam-q8_0", "fam-q4_k_m", "clerk-q4_k_m"}
    # L11: on disk is not enough; the person must turn it on
    assert catalog.choose(tier("xl"), both).clerk is None
    assert catalog.choose(tier("xl"), {"fam-bf16"}, clerk_enabled=True).clerk is None
    assert catalog.choose(tier("xl"), both, clerk_enabled=True).clerk == "clerk-q4_k_m"
    assert catalog.choose(tier("large"), both, clerk_enabled=True).clerk == "clerk-q4_k_m"
    assert catalog.choose(tier("standard"), both, clerk_enabled=True).clerk is None


def test_tier_fallback(catalogue):
    assert catalog.tier_fallback(tier("xl")) == "fam-q8_0"
    assert catalog.tier_fallback(tier("large")) == "fam-q4_k_m"
    assert catalog.tier_fallback(tier("standard")) is None


# ---------------------------------------------------------------- install plan


def test_plan_is_helpers_then_main_and_degrades_with_disk(catalogue, models_dir):
    big = 10**12
    plan = catalog.plan_install(memory_gb=64, free_bytes=big, margin=0)
    assert plan.models == ("helper-x", "helper-y", "fam-bf16")  # fallback and clerk are follow-ups
    assert plan.need_bytes == 950 + (4000 + 600)
    lighter = catalog.plan_install(memory_gb=64, free_bytes=950 + 2300, margin=0)
    assert lighter.models == ("helper-x", "helper-y", "fam-q8_0") and "fam" not in lighter.note
    tiny = catalog.plan_install(memory_gb=64, free_bytes=950 + 1300, margin=0)
    assert tiny.models == ("helper-x", "helper-y", "fam-q4_k_m")  # the helpers always stay
    none = catalog.plan_install(memory_gb=64, free_bytes=10, margin=0)
    assert none.models == () and "disk" in none.note
    assert "lighter" in lighter.note


def test_plan_flags(catalogue, models_dir):
    big = 10**12
    def models(**kw):
        return catalog.plan_install(free_bytes=big, **kw).models

    assert models(memory_gb=64, lite=True) == ("helper-x", "helper-y", "fam-bf16")
    assert models(memory_gb=64, small=True) == ("helper-x", "helper-y", "small-q4_k_m")
    assert models(memory_gb=64, quality="q4") == ("helper-x", "helper-y", "fam-q4_k_m")
    assert models(memory_gb=16) == ("helper-x", "helper-y", "small-q4_k_m")
    assert models(memory_gb=32) == ("helper-x", "helper-y", "fam-q4_k_m")
    assert models(memory_gb=48) == ("helper-x", "helper-y", "fam-q8_0")

    def tier(n):
        return next(t for t in config.MEMORY_TIERS if t.name == n)

    assert catalog.followups(tier("xl")) == ["fam-q8_0"]  # L11: never the clerk
    assert catalog.followups(tier("xl"), lite=True) == []
    assert catalog.followups(tier("xl"), override="fam-q4_k_m") == []
    assert catalog.followups(tier("large")) == ["fam-q4_k_m"]  # clerk optional at 48 GB
    assert catalog.followups(tier("standard")) == []
    # already-installed files cost nothing
    install("fam-q8_0")
    install("fam-bf16")
    plan = catalog.plan_install(memory_gb=64, free_bytes=big, lite=True)
    assert plan.need_bytes == 950


def test_link_qwen_symlinks_and_never_touches_the_source(catalogue, models_dir, tmp_path):
    src = tmp_path / "other-project" / "qwen"
    src.mkdir(parents=True)
    spec = config.model_spec("clerk-q4_k_m")
    for f in spec.files:
        (src / f.name).write_bytes(b"x" * f.bytes)
    before = {p.name: p.stat().st_mtime_ns for p in src.iterdir()}
    links = catalog.link_qwen(src, "clerk-q4_k_m")
    assert len(links) == 3 and all(p.is_symlink() for p in links)
    assert catalog.is_installed(spec)
    assert {p.name: p.stat().st_mtime_ns for p in src.iterdir()} == before
    # incomplete copy is refused
    (src / spec.files[1].name).write_bytes(b"short")
    with pytest.raises(FileNotFoundError):
        catalog.link_qwen(src, "clerk-q4_k_m")


def test_qwen_dir_env_is_honoured_at_run_time(catalogue, models_dir, tmp_path, monkeypatch):
    src = tmp_path / "q"
    src.mkdir()
    spec = config.model_spec("clerk-q4_k_m")
    for f in spec.files:
        (src / f.name).write_bytes(b"x" * f.bytes)
    assert not catalog.is_installed(spec)
    monkeypatch.setenv("MEDIKA_QWEN_DIR", str(src))
    assert catalog.is_installed(spec)
    assert catalog.file_path(spec, spec.main_file) == src / spec.main_file


def test_installer_flags_are_remembered(catalogue, models_dir, medika_home, vault):
    from rt_helpers import StubVault

    from medika.runtime.manager import LlamaModelManager

    m = LlamaModelManager(medika_home, StubVault(), memory_gb=64)
    assert {s.id for s in m.status() if s.recommended} == {"fam-bf16", "helper-x", "helper-y"}
    assert m.followups() == ["fam-q8_0"]
    catalog.write_install_choice(medika_home, catalog.InstallChoice(small=True))
    assert {s.id for s in m.status() if s.recommended} == {"small-q4_k_m", "helper-x", "helper-y"}
    catalog.write_install_choice(medika_home, catalog.InstallChoice(lite=True, quality="q4"))
    assert {s.id for s in m.status() if s.recommended} == {"fam-q4_k_m", "helper-x", "helper-y"}
    assert m.followups() == []  # --lite: main model and helpers only, ever
    install("fam-q4_k_m")
    install("fam-bf16")
    assert m.choice().doctor == "fam-q4_k_m"  # what the person installed, not the biggest
    assert m.tier().fallback is None
    (medika_home / catalog.INSTALL_FILE).write_text("not json")
    assert catalog.read_install_choice(medika_home) == catalog.InstallChoice()
