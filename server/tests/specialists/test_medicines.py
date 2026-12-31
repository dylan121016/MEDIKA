"""Medicine clean-up and RxNorm normalisation (the shipped public-domain table)."""

import pytest

from medika.specialists import medicines


@pytest.mark.parametrize(
    ("mention", "ingredient", "rxcui"),
    [
        ("Zoloft", "sertraline", "36437"),
        ("SERTRALINE 50MG TABLETS", "sertraline", "36437"),
        ("Children's Tylenol", "acetaminophen", "161"),
        ("ventolin", "albuterol", "435"),
        ("Glucophage", "metformin", "6809"),
        ("atorvastatin calcium", "atorvastatin", "83367"),
        ("Eliquis", "apixaban", "1364430"),
    ],
)
def test_normalise_brands_salts_and_strengths(mention, ingredient, rxcui):
    n = medicines.normalise(mention)
    assert n is not None
    assert (n.ingredient, n.rxcui) == (ingredient, rxcui)


def test_multi_ingredient_brand_without_single_code():
    n = medicines.normalise("Tylenol PM")
    assert n is not None and n.ingredient == "acetaminophen / diphenhydramine" and n.rxcui is None


def test_unknown_word_is_not_normalised():
    assert medicines.normalise("Delgado") is None


def test_lab_analyte_with_value_is_a_test_not_a_medicine():
    text = "Glucose 128 mg/dL (H)\nPotassium 4.6 mmol/L"
    assert medicines.classify(text, 0, 7) == "test"
    assert medicines.classify(text, 22, 31) == "test"


@pytest.mark.parametrize(("text", "mention"), [
    ("Take 1 tablet PRN.", "PRN"), ("Rx# 4471902", "4471902"), ("I saw Mrs. Rosa Delgado.", "Delgado"),
    ("Synthroid 88 mcg", "mcg"),
])
def test_noise_is_dropped(text, mention):
    i = text.find(mention)
    assert medicines.classify(text, i, i + len(mention)) is None


def test_find_known_catches_capitals_brands_and_vaccines_but_not_words():
    text = "SERTRALINE 50MG. Gave zyrtec. Tdap 05/2021, flu shot today. Grace felt better today."
    found = {text[s:e]: kind for s, e, kind in medicines.find_known(text)}
    assert found == {"SERTRALINE": "medication", "zyrtec": "medication", "Tdap": "vaccine", "flu shot": "vaccine"}


def test_vaccine_codes():
    assert medicines.vaccine("MMR") == ("measles, mumps and rubella vaccine (MMR)", "03")
    assert medicines.vaccine("COVID-19 vaccine")[1] == "213"
    assert medicines.vaccine("aspirin") is None


def test_trim_dose():
    t = "Synthroid 88 mcg"
    assert t[:medicines.trim_dose(t, 0, len(t))] == "Synthroid"


def test_a_strength_in_percent_is_not_a_lab_result():
    text = "Use hydrocortisone 1% cream twice daily. HbA1c 7.4% today."
    assert medicines.classify(text, 4, 18) == "medication"


@pytest.mark.parametrize("text", ["HPV positive", "had varicella at age 5", "pneumococcal pneumonia",
                                  "polio as a child", "hepatitis B carrier"])
def test_disease_words_alone_are_not_vaccines(text):
    assert [k for *_, k in medicines.find_known(text) if k == "vaccine"] == []
