"""De-identification rules and redaction, with model output simulated."""

from medika.specialists import deid
from medika.specialists.deidentifier import redact_with
from medika.specialists.spans import Span


def test_rules_alone_find_structured_identifiers():
    text = ("MRN: 00482913  DOB: 04/22/1958  SSN 512-44-9087  call (937) 555-0148 or "
            "1-800-555-0199, m.okafor58@examplemail.com, https://portal.example.org/x  Age: 93")
    found = {text[s.start:s.end]: s.label for s in deid.rule_spans(text)}
    assert found["00482913"] == "id_number"
    assert found["04/22/1958"] == "birth_date"
    assert found["512-44-9087"] == "id_number"
    assert found["(937) 555-0148"] == "phone"
    assert found["1-800-555-0199"] == "phone"
    assert found["m.okafor58@examplemail.com"] == "email"
    assert found["https://portal.example.org/x"] == "url"
    assert found["93"] == "age"


def test_clinical_dates_ages_and_values_are_kept():
    text = "Seen 11/03/2026, age 54. LDL 131 mg/dL, A1c 7.4%. Lisinopril 20 mg."
    assert deid.combine(text, []) == []


def test_name_pieces_join_and_other_mentions_follow():
    text = "Name: GUTIERREZ, ELENA M  Age: 93\nDaughter Lucia Gutierrez visits. Mrs. Gutierrez is better."
    model = [Span(6, 15, "last_name", 0.97), Span(17, 22, "first_name", 0.97),
             Span(43, 48, "first_name", 0.97), Span(49, 58, "last_name", 0.97)]
    redacted, ents = redact_with(text, model)
    assert redacted == "Name: [name]  Age: [age 90+]\nDaughter [name] visits. Mrs. [name] is better."
    assert {e.label for e in ents} == {"name", "age"}


def test_model_date_after_dob_becomes_birth_date():
    text = "Patient DOB 7 March 2019, seen 12/01/2026."
    spans = deid.combine(text, deid.model_spans([(12, 24, "date", 0.8), (31, 41, "date", 0.9)]))
    assert [(text[s.start:s.end], s.label) for s in spans] == [("7 March 2019", "birth_date")]


def test_rule_label_wins_over_model_label():
    text = "Call me at 415.555.0187 tonight."
    spans = deid.combine(text, deid.model_spans([(11, 23, "street_address", 0.5)]))
    assert [(s.label) for s in spans] == ["phone"]


def test_organizations_can_be_kept():
    text = "Seen at Lakeside Imaging Center."
    model = deid.model_spans([(8, 31, "company_name", 0.99)])
    assert deid.combine(text, model)[0].label == "organization"
    assert deid.combine(text, model, keep_organizations=True) == []


def test_entities_never_carry_the_identifier_itself():
    text = "Patient: Rose Tran, phone 415-555-0100."
    redacted, ents = redact_with(text, [Span(9, 13, "first_name", 0.9), Span(14, 18, "last_name", 0.9)])
    assert "Rose" not in redacted and "415-555-0100" not in redacted
    assert all(e.text.startswith("[") for e in ents)
    assert {text[e.start:e.end] for e in ents} == {"Rose Tran", "415-555-0100"}


def test_a_name_that_is_also_a_word_only_blanks_the_name():
    text = "Will said the rash will fade. Will takes cetirizine."
    redacted, _ = redact_with(text, [Span(0, 4, "first_name", 0.9)])
    assert redacted == "[name] said the rash will fade. [name] takes cetirizine."
