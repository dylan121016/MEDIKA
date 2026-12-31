"""The openFDA medicine reference: build, lookup, interaction passages.

Unit tests use three made-up label records shaped like openFDA's. The real-data tests run
the 32 interacting and 15 non-interacting pairs in medicine_pairs.py against a reference
built from openFDA, and skip when none is installed (MEDIKA_REAL_MODELS_DIR, default the
app's models folder; build it with `medika medicines build`)."""

import asyncio
import os
from pathlib import Path

import pytest
from medicine_pairs import HELDOUT_NEGATIVE, HELDOUT_POSITIVE, NEGATIVE, POSITIVE

from medika.contracts import SpecialistInput
from medika.specialists import load_specialists
from medika.specialists import medicine_labels as ML


def _rec(set_id, generic, kind, brand, **sections):
    return {"set_id": set_id, "effective_time": "20260101",
            "openfda": {"generic_name": [generic], "brand_name": [brand], "manufacturer_name": ["Example Labs"],
                        "product_type": ["HUMAN PRESCRIPTION DRUG" if kind == "rx" else "HUMAN OTC DRUG"]},
            **{k: [v] for k, v in sections.items()}}


FAKE = {
    "aaa": _rec("aaa", "WARFARIN SODIUM", "rx", "Examplarin",
                indications_and_usage="Prevents blood clots.",
                drug_interactions="7.3 Drugs that Increase Bleeding Risk Concomitant use of NSAIDs increases the "
                                  "risk of bleeding. Monitor INR closely. 7.4 Other No dose adjustment is needed "
                                  "when given with cetirizine.",
                warnings_and_cautions="Symptoms were not relieved by antihistamines in one case."),
    "bbb": _rec("bbb", "IBUPROFEN", "otc", "Examprofen",
                purpose="Pain reliever", warnings="Stomach bleeding warning: the chance is higher if you take "
                "a blood thinning (anticoagulant) drug.",
                ask_doctor_or_pharmacist="you are taking a diuretic"),
    "ccc": _rec("ccc", "CETIRIZINE", "otc", "Examtec", purpose="Antihistamine",
                warnings="Do not use if allergic."),
}


@pytest.fixture
def reference(monkeypatch, tmp_path):
    monkeypatch.setattr(ML, "LABEL_LIST", tmp_path / "list.tsv")
    (tmp_path / "list.tsv").write_text("# test\nwarfarin\trx\taaa\nibuprofen\totc\tbbb\ncetirizine\totc\tccc\n")
    path = ML.build(records=FAKE)
    assert path == ML.default_path() and path.exists()
    yield path
    ML._store.cache_clear()


def test_lookup_by_brand_and_sections(reference):
    info = ML.lookup_medicine("Advil")  # an RxNorm brand of ibuprofen
    assert info.ingredient == "ibuprofen"
    assert [s.title for s in info.labels[0].sections] == ["Purpose", "Warnings", "Ask a doctor or pharmacist before use if you are"]
    assert info.labels[0].url.endswith("setid=bbb")
    assert "pharmacist" in info.disclaimer


def test_interactions_find_class_mentions_both_ways(reference):
    rep = ML.interactions_between(["warfarin", "Advil"])
    p = rep.pairs[0].passages
    found = {(x.about, x.matched, x.via) for x in p}
    assert ("warfarin", "NSAIDs", "NSAIDs (anti-inflammatory pain relievers)") in found
    assert ("ibuprofen", "anticoagulant", "blood thinners (anticoagulants)") in found
    nsaid = next(x for x in p if x.matched == "NSAIDs")
    assert nsaid.heading and nsaid.heading.startswith("7.3")
    assert "Concomitant use of NSAIDs" in nsaid.text


def test_a_no_change_statement_is_marked_and_a_passing_word_is_ignored(reference):
    rep = ML.interactions_between(["warfarin", "cetirizine"])
    p = rep.pairs[0].passages
    # "No dose adjustment ... cetirizine" is kept but marked; "not relieved by antihistamines"
    # (a warning, no interaction words) is not a passage at all
    assert [x.says_no_change for x in p] == [True]
    assert "antihistamines" not in " ".join(x.text for x in p)


def test_unknown_medicines_are_listed_not_guessed(reference):
    rep = ML.interactions_between(["warfarin", "unobtainium"])
    assert rep.not_in_reference == ["unobtainium"] and rep.pairs == []


async def test_specialist_run_renders_plain_text(reference, medika_home):
    ref = load_specialists(medika_home)[2]
    assert ref.available() and "medicines" in ref.capabilities
    out = await ref.run("medicines", SpecialistInput(text="warfarin, ibuprofen"))
    assert "What the labels say" in out.text and "NSAIDs" in out.text and ML.ATTRIBUTION in out.text
    one = await ref.run("medicines", SpecialistInput(text="cetirizine"))
    assert "Antihistamine" in one.text


def test_unavailable_without_a_reference(medika_home):
    ref = load_specialists(medika_home)[2]
    assert ref.available() is False
    with pytest.raises(Exception):
        asyncio.run(ref.run("medicines", SpecialistInput(text="warfarin")))


def test_shipped_list_maps_to_rxnorm_ingredients():
    from medika.specialists import medicines

    rows = ML.read_label_list()
    assert len(rows) > 350
    known = {v[0] for v in medicines._table().values()}
    assert all(ing in known for ing, _, _ in rows)
    assert {k for _, k, _ in rows} == {"rx", "otc"}


REAL = Path(os.environ.get("MEDIKA_REAL_MODELS_DIR", "~/Library/Application Support/MEDIKA/models")).expanduser()
real = pytest.mark.skipif(not (REAL / "specialists" / ML.DB_NAME).exists(), reason="no medicine reference built")


@real
@pytest.mark.parametrize(("a", "b", "why"), POSITIVE + HELDOUT_POSITIVE)
def test_known_interacting_pairs_have_label_passages(monkeypatch, a, b, why):
    monkeypatch.setenv("MEDIKA_MODELS_DIR", str(REAL))
    rep = ML.interactions_between([a, b])
    assert rep.not_in_reference == []
    real_passages = [p for p in rep.pairs[0].passages if not p.says_no_change]
    assert real_passages, why


@real
@pytest.mark.parametrize(("a", "b"), NEGATIVE + HELDOUT_NEGATIVE)
def test_pairs_without_a_known_interaction_have_no_warning_passages(monkeypatch, a, b):
    monkeypatch.setenv("MEDIKA_MODELS_DIR", str(REAL))
    rep = ML.interactions_between([a, b])
    assert [p.text for p in rep.pairs[0].passages if not p.says_no_change] == []


def test_label_store_is_safe_from_many_threads(reference):
    """Found in the installed app: two requests reading at once raised sqlite3 errors."""
    import threading

    store = ML.LabelStore(reference)
    errors: list[BaseException] = []

    def read():
        try:
            for _ in range(300):
                for name in ("warfarin", "ibuprofen", "cetirizine"):
                    assert store.labels(name)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=read) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors


# ---------------------------------------------------------------- dose forms and tables (2026-12-08)

AMLO_TABLE = (
    "<table><caption>Table 5: Effect of Coadministered Drugs on Exampravastatin</caption>"
    "<tr><th>Coadministered drug</th><th>Dose</th><th>AUC ratio</th><th>Cmax ratio</th></tr>"
    "<tr><td>Diltiazem 240 mg QD</td><td>40 mg SD</td><td>1.51</td><td>1.00</td></tr>"
    "<tr><td>Amlodipine 10 mg</td><td>80 mg SD</td><td>1.18</td><td>0.91</td></tr>"
    "<tr><td>Cimetidine 300 mg QID</td><td>10 mg QD</td><td>1.00</td><td>0.89</td></tr></table>"
)
PROSE_TABLE = (
    "<table><caption>Table 2: Drugs that Increase the Risk of Myopathy</caption>"
    "<tr><td>Gemfibrozil</td></tr><tr><td>Clinical Impact:</td><td>The risk of myopathy is increased with "
    "concomitant use of gemfibrozil.</td></tr><tr><td>Intervention:</td><td>Avoid gemfibrozil.</td></tr></table>"
)


def _form_rec(set_id, generic, brand, panel, **sections):
    rec = _rec(set_id, generic, "rx", brand, **sections)
    rec["openfda"]["route"] = ["ORAL"]
    rec["package_label_principal_display_panel"] = [panel]
    return rec


FORMS = {
    "liq": _form_rec("liq", "AMLODIPINE", "Examliqva", "NDC 1-2 Examliqva (amlodipine) oral solution 1 mg/mL",
                     indications_and_usage="Lowers blood pressure."),
    "tab": _form_rec("tab", "AMLODIPINE BESYLATE", "Amlodipine Besylate", "Amlodipine Besylate Tablets USP 5 mg",
                     indications_and_usage="Lowers blood pressure."),
    "sta": _form_rec(
        "sta", "EXAMPRAVASTATIN", "Exampravastatin", "Exampravastatin Tablets 10 mg",
        drug_interactions=(
            "7.1 Drugs that Increase the Risk of Myopathy Table 2: Drugs that Increase the Risk of Myopathy "
            "Gemfibrozil Clinical Impact: The risk of myopathy is increased with concomitant use of gemfibrozil. "
            "Intervention: Avoid gemfibrozil. 7.2 Other Drugs Table 5: Effect of Coadministered Drugs on "
            "Exampravastatin Coadministered drug Dose AUC ratio Cmax ratio Diltiazem 240 mg QD 40 mg SD 1.51 1.00 "
            "Amlodipine 10 mg 80 mg SD 1.18 0.91 Cimetidine 300 mg QID 10 mg QD 1.00 0.89 Antacids reduced "
            "exposure slightly.")),
}
FORMS["sta"]["drug_interactions_table"] = [PROSE_TABLE, AMLO_TABLE]


@pytest.fixture
def form_reference(monkeypatch, tmp_path):
    monkeypatch.setattr(ML, "LABEL_LIST", tmp_path / "list.tsv")
    (tmp_path / "list.tsv").write_text(
        "# test\n"
        "amlodipine\trx\ttab\t20260101\tAMLODIPINE\tX\ttablet\tdefault\n"
        "amlodipine\trx\tliq\t20260101\tAMLODIPINE\tX\tliquid\talt\n"
        "pravastatin\trx\tsta\t20260101\tX\tX\ttablet\tdefault\n")
    ML.build(records=FORMS)
    yield
    ML._store.cache_clear()


@pytest.mark.parametrize(("written", "form"), [
    ("amlodipine", "tablet"), ("Amlodipine 5 mg tablet", "tablet"), ("NORVASC 10MG TABS", "tablet"),
    ("amlodipine oral solution 1 mg/mL", "liquid"), ("Amlodipine 1 mg/mL", "liquid"),
])
def test_label_matches_the_records_form_and_never_a_liquid_for_a_tablet(form_reference, written, form):
    labels = ML.lookup_medicine(written).labels
    assert [lab.form for lab in labels] == [form]


def test_selector_prefers_the_common_generic_tablet_over_a_branded_liquid():
    import importlib.util

    path = Path(ML.__file__).parent / "data" / "select_labels.py"
    spec = importlib.util.spec_from_file_location("select_labels", path)
    sel = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sel)

    def cand(set_id, form, app, brand, er=False, year="2026"):
        return dict(set_id=set_id, effective_time=year + "0101", present=["drug_interactions", "warnings_and_cautions"],
                    app=app, route="ORAL", brand=brand, generic="AMLODIPINE", manufacturer="X", form=form, er=er,
                    is_generic=app.startswith("ANDA"), size=1)

    cs = [cand("norliqva", "liquid", "NDA214439", "NORLIQVA", year="2026"),
          cand("glumetza", "tablet", "NDA021748", "GLUMETZA", er=True)] + [
        cand(f"g{i}", "tablet", "ANDA076846", "Amlodipine Besylate", year="2025") for i in range(4)] + [
        cand(f"s{i}", "liquid", "ANDA111111", "Amlodipine", year="2025") for i in range(2)]
    best, extras = sel.choose(cs, "rx")
    assert best["set_id"].startswith("g") and best["form"] == "tablet" and not best["er"]
    assert extras == {}  # 3 liquids: an extra oral liquid label needs at least 5 (and 10%)
    # an auto-injector beside many vials is kept as an extra label
    inj = [dict(cand(f"v{i}", "injection", "ANDA1", "Epinephrine"), route="INTRAMUSCULAR") for i in range(6)]
    auto = [dict(cand(f"a{i}", "autoinjector", "ANDA2", "Epinephrine"), route="INTRAMUSCULAR") for i in range(3)]
    best, extras = sel.choose(inj + auto, "rx")
    assert best["form"] == "injection" and set(extras) == {"autoinjector"}


def test_a_measurement_table_is_taken_out_and_pointed_to(form_reference):
    lab = ML.lookup_medicine("pravastatin").labels[0]
    sec = next(s for s in lab.sections if s.key == "drug_interactions")
    assert "1.18 0.91" not in sec.text and "[Table: Table 5: Effect of Coadministered Drugs" in sec.text
    assert "Avoid gemfibrozil" in sec.text  # a table of sentences stays
    assert sec.tables[0]["rows"][:2] == ["Coadministered drug", "Diltiazem 240 mg QD"]
    rep = ML.interactions_between(["pravastatin", "Amlodipine 5 mg tablet"])
    (p,) = rep.pairs[0].passages
    assert p.in_table and "lists Amlodipine in a table" in p.text and "Table 5" in p.text
    assert p.url.endswith("setid=sta")
    text = ML.render(rep)
    assert "SD" not in text and "dailymed" in text


def test_a_flattened_table_row_is_never_quoted():
    assert ML.looks_like_table("40 mg SD 1.37 1.16 Diltiazem 240 mg QD , 28 days 40 mg SD 1.51 1.00 "
                               "Erythromycin 500 mg QID Four times daily , 7 days 10 mg SD 1.33 1.38")
    assert not ML.looks_like_table("For patients taking amiodarone, amlodipine, or ranolazine, do not exceed "
                                   "ZOCOR 20 mg daily [see Dosage and Administration (2.5)].")
    assert not ML.looks_like_table("Concomitant use of strong CYP3A4 inhibitors ( 4 , 7.1 ) Concomitant use "
                                   "of cyclosporine, danazol or gemfibrozil ( 2.3 , 4 , 7.1 )")


# ---------------------------------------------------------------- routes and devices (QA 2026-12-08)

def _dev_rec(set_id, generic, kind, brand, route, panel, **sections):
    rec = _rec(set_id, generic, kind, brand, **sections)
    rec["openfda"]["route"] = [route]
    rec["package_label_principal_display_panel"] = [panel]
    return rec


DEVICES = {
    "vial": _dev_rec("vial", "EPINEPHRINE", "rx", "Adrenalin", "INTRAVENOUS", "Epinephrine Injection USP 1 mg/mL vial",
                     indications_and_usage="Indicated to increase mean arterial blood pressure in adult patients "
                                           "with hypotension associated with septic shock."),
    "auto": _dev_rec("auto", "EPINEPHRINE", "rx", "Epinephrine", "INTRAMUSCULAR",
                     "Epinephrine Injection, USP Auto-Injector 0.15 mg",
                     indications_and_usage="Emergency treatment of allergic reactions (Type I) including anaphylaxis."),
    "inh": _dev_rec("inh", "ALBUTEROL SULFATE", "rx", "Albuterol", "RESPIRATORY (INHALATION)",
                    "Albuterol Sulfate Inhalation Aerosol 90 mcg per actuation, 200 metered inhalations",
                    indications_and_usage="Treatment or prevention of bronchospasm."),
    "neb": _dev_rec("neb", "ALBUTEROL SULFATE", "rx", "Albuterol", "RESPIRATORY (INHALATION)",
                    "Albuterol Sulfate Inhalation Solution 2.5 mg/3 mL for nebulizer",
                    indications_and_usage="Relief of bronchospasm (nebulized)."),
    "nas": _dev_rec("nas", "FLUTICASONE PROPIONATE", "otc", "Fluticasone", "NASAL", "Fluticasone propionate nasal spray 50 mcg",
                    purpose="Allergy symptom reliever", warnings="Only for use in the nose."),
    "cream": _dev_rec("cream", "HYDROCORTISONE", "otc", "Hydrocortisone", "TOPICAL", "Hydrocortisone Cream 1%",
                      purpose="Anti-itch", warnings="For external use only."),
    "htab": _dev_rec("htab", "HYDROCORTISONE", "rx", "Hydrocortisone", "ORAL", "Hydrocortisone Tablets USP 10 mg",
                     indications_and_usage="Adrenocortical insufficiency."),
    "prop": _dev_rec("prop", "PROPRANOLOL HYDROCHLORIDE", "rx", "Propranolol", "ORAL", "Propranolol Tablets 40 mg",
                     drug_interactions="Patients on beta-blockers may be unresponsive to the usual doses of "
                                       "epinephrine used to treat allergic reactions."),
}


@pytest.fixture
def device_reference(monkeypatch, tmp_path):
    monkeypatch.setattr(ML, "LABEL_LIST", tmp_path / "list.tsv")
    rows = ["epinephrine\trx\tvial\tx\tx\tx\tinjection\tdefault", "epinephrine\trx\tauto\tx\tx\tx\tautoinjector\talt",
            "albuterol\trx\tinh\tx\tx\tx\tinhaler\tdefault", "albuterol\trx\tneb\tx\tx\tx\tnebuliser\talt",
            "fluticasone\totc\tnas\tx\tx\tx\tnasal\tdefault", "hydrocortisone\totc\tcream\tx\tx\tx\ttopical\tdefault",
            "hydrocortisone\trx\thtab\tx\tx\tx\ttablet\tdefault", "propranolol\trx\tprop\tx\tx\tx\ttablet\tdefault"]
    (tmp_path / "list.tsv").write_text("# test\n" + "\n".join(rows) + "\n")
    ML.build(records=DEVICES)
    yield
    ML._store.cache_clear()


def test_qa_auto_injector_never_gets_the_hospital_vial_label(device_reference):
    """QA, 2026-12-08: "Epinephrine auto-injector 0.15 mg" showed the vial's septic-shock label."""
    for written in ("Epinephrine auto-injector 0.15 mg", "EpiPen Jr 0.15 mg", "epinephrine autoinjector"):
        info = ML.lookup_medicine(written)
        assert [lab.set_id for lab in info.labels] == ["auto"], written
        assert "anaphylaxis" in ML.render(info) and "septic shock" not in ML.render(info)
    # a vial written as such still gets the vial's label
    assert [lab.set_id for lab in ML.lookup_medicine("epinephrine 1 mg/mL injection vial").labels] == ["vial"]


def test_no_label_for_the_form_says_so_instead_of_showing_another_form(device_reference, monkeypatch):
    # the reference has only the vial: an auto-injector gets no label, a plain sentence and a search link
    st = ML.store()
    monkeypatch.setattr(st, "labels", lambda ing: [lab for lab in ML.LabelStore.labels(st, ing) if lab.set_id != "auto"])
    info = ML.lookup_medicine("Epinephrine auto-injector 0.15 mg")
    assert info.labels == [] and info.form == "autoinjector"
    assert info.note.startswith("MEDIKA has no label for this form of epinephrine (auto-injector)")
    assert info.search_url.startswith("https://dailymed.nlm.nih.gov/dailymed/search.cfm?")
    assert "septic shock" not in ML.render(info) and "dailymed" in ML.render(info)
    # and the check of several medicines lists it as not in the reference, rather than reading the vial's label
    rep = ML.interactions_between(["Epinephrine auto-injector 0.15 mg", "propranolol"])
    assert rep.not_in_reference == ["Epinephrine auto-injector 0.15 mg"] and rep.pairs == []


@pytest.mark.parametrize(("written", "set_id"), [
    ("Albuterol HFA inhaler 90 mcg", "inh"), ("Ventolin", "inh"), ("albuterol 2.5 mg/3 mL nebuliser solution", "neb"),
    ("Fluticasone nasal spray 50 mcg", "nas"), ("Flonase", "nas"),
    ("Hydrocortisone cream 1%", "cream"), ("hydrocortisone 10 mg tablet", "htab"),
])
def test_inhaler_nasal_spray_and_cream_get_their_own_forms_label(device_reference, written, set_id):
    assert [lab.set_id for lab in ML.lookup_medicine(written).labels] == [set_id]


def test_interaction_check_reads_the_form_matched_label(device_reference):
    rep = ML.interactions_between(["Epinephrine auto-injector 0.15 mg", "propranolol"])
    assert rep.not_in_reference == []
    assert {p.set_id for p in rep.pairs[0].passages} <= {"auto", "prop"}
    assert any(p.about == "propranolol" and "epinephrine" in p.matched.lower() for p in rep.pairs[0].passages)
