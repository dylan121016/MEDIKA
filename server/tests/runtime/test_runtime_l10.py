"""L10 with the real catalogue and tiers: Q8_0 is the 64 GB default, BF16 is only a choice
below 96 GB. Files are sparse (exact sizes, no disk used); nothing is started."""

from __future__ import annotations

from rt_helpers import StubVault, install

from medika import config
from medika.runtime import catalog
from medika.runtime.manager import LlamaModelManager

Q4, Q8, BF16 = "medgemma-2-26b-q4_k_m", "medgemma-2-26b-q8_0", "medgemma-2-26b-bf16"
E4B, QWEN = "medgemma-2-e4b-q4_k_m", "qwen4-35b-a3b-q4_k_m"
HELPERS = {s.id for s in config.MODEL_CATALOGUE if s.role == "specialist"}


def manager(home, memory_gb, vault=None):
    return LlamaModelManager(home, vault or StubVault(), memory_gb=memory_gb)


def test_64_gb_recommends_q8_and_offers_only_the_lighter_version(medika_home):
    m = manager(medika_home, 64)
    st = {s.id: s for s in m.status()}
    assert {i for i, s in st.items() if s.recommended} == {Q8} | HELPERS
    assert [i for i in m.followups()] == [Q4]  # L11: the clerk is never offered
    assert not st[QWEN].recommended and not st[QWEN].optional_followup
    assert (st[QWEN].label, st[QWEN].note) == ("Separate document reader", catalog.CLERK_NOTE)
    assert not st[BF16].recommended and not st[BF16].optional_followup
    assert st[BF16].label == "Full precision"
    assert st[BF16].note == "Needs almost all of a 64 GB Mac's memory. No more accurate in our tests."
    assert (st[Q8].label, st[Q4].label) == ("Recommended", "Lighter")
    assert st[E4B].label == "Small" and all(st[h].label for h in HELPERS)
    for s in st.values():  # plain words, no model names; the note never repeats the label
        words = f"{s.label} {s.note}"
        for name in ("MedGemma", "Qwen", "Q8", "Q4", "BF16", "OpenMed"):
            assert name not in words
        if s.label and s.note:
            assert s.label.lower() not in s.note.lower()


def test_bf16_wording_follows_the_memory(medika_home):
    note = {mem: next(s for s in manager(medika_home, mem).status() if s.id == BF16)
            for mem in (32, 64, 128)}
    assert note[32].note == "Too large for this Mac's memory."
    assert note[64].note == catalog.BF16_NOTE_64 and not note[64].recommended
    assert note[128].recommended and note[128].label == "Full precision"  # the >= 96 GB tier
    q8_at_128 = next(s for s in manager(medika_home, 128).status() if s.id == Q8)
    assert q8_at_128.label == "Standard"  # Q8 is "Recommended" only where it is the default
    q4_at_32 = next(s for s in manager(medika_home, 32).status() if s.id == Q4)
    assert q4_at_32.label == "Lighter" and q4_at_32.recommended
    assert manager(medika_home, 128).followups() == [Q8]


def test_existing_bf16_install_moves_to_q8_unless_chosen(medika_home, models_dir):
    install(BF16)
    vault = StubVault()
    m = manager(medika_home, 64, vault)
    assert m.choice().doctor == BF16  # only copy on disk: still used
    install(Q8)
    assert m.choice().doctor == Q8  # Q8 on disk and no choice: L10 default
    vault.meta["doctor_model"] = BF16  # an explicit choice always wins
    assert m.choice().doctor == BF16


def test_installer_plan_fetches_q8_by_default_and_bf16_on_request(medika_home, models_dir):
    big = 10**13
    plan = catalog.plan_install(memory_gb=64, free_bytes=big)
    assert plan.models == tuple(sorted(HELPERS, key=[s.id for s in config.MODEL_CATALOGUE].index)) + (Q8,)
    q8 = config.model_spec(Q8)
    assert plan.need_bytes == q8.size_bytes + sum(config.model_spec(h).size_bytes for h in HELPERS)
    assert catalog.plan_install(memory_gb=64, free_bytes=big, quality="best").models[-1] == BF16
    assert catalog.plan_install(memory_gb=128, free_bytes=big).models[-1] == BF16


def test_the_document_reader_is_used_only_when_turned_on(medika_home, models_dir):
    """L11: an install with it on disk keeps using the main helper until the person turns it on."""
    install(Q8)
    install(QWEN)
    vault = StubVault()
    m = manager(medika_home, 64, vault)
    assert m.choice().clerk is None and m.model_for("clerk") == Q8  # no swapping
    vault.meta["use_document_reader"] = "1"
    assert m.choice().clerk == QWEN and m.model_for("clerk") == QWEN
    vault.meta["use_document_reader"] = "0"
    assert m.model_for("clerk") == Q8
    small = manager(medika_home, 32, vault)  # a tier without one: never used, said plainly
    vault.meta["use_document_reader"] = "1"
    assert small.model_for("clerk") == small.model_for("doctor")
    assert next(s for s in small.status() if s.id == QWEN).note == "Too large for this Mac's memory."
