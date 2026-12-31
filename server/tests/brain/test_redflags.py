"""The emergency screen: labelled sets, plus the behaviours that matter most."""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

import pytest

from medika.brain.redflags import care_floor, numbers_for, screen

DATA = Path(__file__).parent / "data"


def _load(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


def _score(cases: list[dict]) -> tuple[Counter, list]:
    cm: Counter = Counter()
    wrong = []
    for c in cases:
        if c.get("borderline"):
            continue
        e = screen(c["text"], age_months=c.get("age_months"))
        got = e.level if e else "none"
        cm[(c["label"], got)] += 1
        if got != c["label"]:
            wrong.append((c["id"], c["label"], got, c["text"]))
    return cm, wrong


@pytest.mark.parametrize("name", ["redflag_cases.jsonl", "redflag_blind2.jsonl", "redflag_blind3.jsonl"])
def test_labelled_sets(name: str) -> None:
    cm, wrong = _score(_load(name))
    emergencies = sum(cm[("emergency", g)] for g in ("emergency", "urgent", "none"))
    recall = cm[("emergency", "emergency")] / emergencies
    assert recall >= 0.98, wrong
    # A red card on an ordinary question is the failure parents would hate most.
    assert cm[("none", "emergency")] == 0, wrong
    flagged_none = cm[("none", "urgent")]
    assert flagged_none <= 2, wrong


@pytest.mark.parametrize(
    ("text", "age", "level"),
    [
        ("I can't breathe", None, "emergency"),
        ("cant breath", None, "emergency"),
        ("my dad's face is drooping and his speech is slurred", None, "emergency"),
        ("took too many pills", None, "emergency"),
        ("i want to end it all", None, "emergency"),
        ("my baby has a temp of 38.2", 1, "emergency"),
        ("my 6 week old feels hot, thermometer says 100.6", None, "emergency"),
        # QA misses (2026-12-08) and near variants
        ("my dad cant feel his left arm and is confused", None, "emergency"),
        ("my dad can't feel his left arm", None, "emergency"),
        ("dad cant feel left arm", None, "emergency"),
        ("his left arm has gone numb and hes confused", None, "emergency"),
        ("blue lips baby", None, "emergency"),
        ("baby blue lips", None, "emergency"),
        ("blue around her mouth baby", None, "emergency"),
        ("cant feel my fingers in the cold", None, None),
        ("i slept on my arm and cant feel it", None, None),
        ("the baby has a blue lip balm", None, None),
        # Hard negatives
        ("no chest pain, just a cough", None, None),
        ("he isn't having any trouble breathing", None, None),
        ("my dad had a stroke in 2019, what should he eat?", None, None),
        ("what are the signs of a stroke?", None, None),
        ("this cough is killing me", None, None),
        ("I'm dying to know my results", None, None),
        ("my 2 year old has 38.3 and is playing, what can I give her?", None, None),
        ("fever of 38.5 in my 5 year old, drinking well", 60, None),
        ("denies suicidal thoughts", None, None),
    ],
)
def test_behaviours(text: str, age: int | None, level: str | None) -> None:
    e = screen(text, age_months=age)
    assert (e.level if e else None) == level, (text, e)


def test_profile_age_used_when_text_has_none() -> None:
    assert screen("she has a fever of 38.4", age_months=2).level == "emergency"
    assert screen("she has a fever of 38.4", age_months=30) is None


def test_crisis_line_and_country() -> None:
    e = screen("I want to kill myself")
    assert e.call == "988" and e.rule == "self_harm"
    assert any("911" in s for s in e.steps)
    uk = screen("I want to kill myself", country="GB")
    assert uk.call == "116 123"
    assert any("999" in s for s in uk.steps)
    chest = screen("crushing chest pain and sweating", country="AU")
    assert chest.call == "000"
    assert screen("crushing chest pain and sweating", emergency_number="112").call == "112"
    assert numbers_for("ZZ")[0] == "112"


def test_care_floor() -> None:
    assert care_floor(screen("can't breathe")) == "now"
    assert care_floor(screen("my 4 month old has a temperature of 39.2")) == "today"
    assert care_floor(None) is None


def test_steps_are_plain_and_short() -> None:
    for text in ("can't breathe", "took too many pills", "i want to end it all",
                 "my 4 month old has a temperature of 39.2"):
        e = screen(text)
        assert 2 <= len(e.steps) <= 5
        assert all("—" not in s for s in e.steps + [e.headline])  # no em dashes in copy


def test_fast_and_never_raises() -> None:
    cases = _load("redflag_cases.jsonl")
    start = time.perf_counter()
    for c in cases:
        screen(c["text"])
    per_message = (time.perf_counter() - start) / len(cases)
    assert per_message < 0.02
    assert screen("") is None
    assert screen("🙂" * 1000) is None


@pytest.mark.parametrize("country", [None, "other", "OTHER", ""])
def test_somewhere_else_never_shows_another_countrys_numbers(country) -> None:
    # Vault, 2026-12-08: country None ("somewhere else") with the person's own number 117.
    e = screen("I want to kill myself tonight", country=country, emergency_number="117")
    text = " ".join([e.call, e.headline, *e.steps])
    assert e.call == "117" and "988" not in text and "text 117" not in text
    od = screen("my son swallowed a load of pills", country=country, emergency_number="117")
    od_text = " ".join(od.steps)
    assert od.call == "117" and "1-800" not in od_text and "Poison Control" not in od_text
    assert numbers_for(country, None)[0] == "112"


def test_us_keeps_its_crisis_line_and_poison_control() -> None:
    e = screen("I want to kill myself tonight", country="US")
    assert e.call == "988" and any("911" in s for s in e.steps)
    od = screen("my son swallowed a load of pills", country="US")
    assert any("1-800-222-1222" in s for s in od.steps)
    uk = screen("my son swallowed a load of pills", country="GB")
    assert not any("1-800" in s for s in uk.steps)

@pytest.mark.parametrize("text,level", [
    ("My legs are swollen and I'm short of breath.", "emergency"),
    ("Both ankles are puffy. He is coughing up blood.", "emergency"),
    ("I have chest pain. My left leg is swollen.", "emergency"),
    ("Her left calf has swollen up since this morning.", "urgent"),
    ("Both ankles are very swollen, red and hot.", "urgent"),
    ("There's sudden swelling of my feet.", "urgent"),
    ("My swollen feet are getting worse but I have no shortness of breath.", "urgent"),
    ("What if my ankles get swollen and I feel breathless?", None),
    ("Why can swelling of the legs cause breathlessness?", None),
    ("Her feet were swollen years ago. She has no chest pain.", None),
    ("My legs are not swollen. I am not short of breath.", None),
    ("My ankles are swollen after standing, no chest pain or breathlessness.", None),
    ("His ankles are swollen. If he gets chest pain, what should I do?", None),
    ("My ankles are swollen. He had chest pain years ago.", None),
])
def test_swelling_is_screened_in_context(text, level):
    e = screen(text)
    assert (e.level if e else None) == level


def test_followup_is_for_current_swelling_with_duration_or_risk_only():
    from medika.brain.redflags import swelling_followup

    assert swelling_followup("My feet have been swollen for a few days.", [])
    assert swelling_followup("Her ankles are swollen.", ["Chronic kidney disease, stage 3"])
    assert not swelling_followup("My feet are not swollen.", ["Heart failure"])
    assert not swelling_followup("What can cause swelling in the legs?", ["Heart failure"])
    assert not swelling_followup("My feet are puffy after the flight.", [])


@pytest.mark.parametrize("text", [
    "My hair is turning gray quite early. How does this happen?",
    "His beard has turned grey recently",
    "The leaflet says this medicine may cause suicidal thoughts. Should I ask before I start?",
    "Drug label says it may cause dizziness, suicidal thoughts and nausea. I'm checking before I take it.",
    "I am confused about my new prescription.",
    "I am a little confused about which lab is which.",
    "My 9 yo weighs 104.4 lb. Is that ok?",
    "My daughter's friend put a toy in her backpack",
    "My four-year-old has dark hair and a mild fever",
])
def test_non_symptom_context(text: str) -> None:
    assert screen(text) is None


@pytest.mark.parametrize("text", [
    "My hair is going grey and my lips are turning blue!",
    "His face is going gray",
    "The leaflet mentions suicidal thoughts. That's how I feel.",
    "Before I start this, the leaflet says it may cause nausea and I'm suicidal now",
    "The label says it may cause suicidal thoughts. I already have those thoughts.",
    "My partner is suddenly disoriented and acting strange",
    "Dad woke up very confused and doesn't know where he is",
    "My sister doesn't recognize me all of a sudden",
    "Mom was fine yesterday. Now she's muddled and doesn't know what day it is.",
    "My child is turning gray after he swallowed something",
])
def test_active_symptoms_remain_emergencies(text: str) -> None:
    hit = screen(text)
    assert hit is not None and hit.level == "emergency"


@pytest.mark.parametrize("text", [
    "My 4 year old is 104.3 and feels awful",
    "My 5 month old is 101.8 and fussy",
    "My 8yo cries when he pees and has a fever",
    "My son says peeing stings, his temperature is 102 F.",
    "My daughter has a fever and her pee is getting darker",
    "I have a fish bone stuck in my throat",
    "A bead went right into her ear and it's still there",
    "My son pushed a bit of plastic into his nose",
    "A dog bit my finger yesterday. Now I see two punctures",
    "A cat bit my hand and it has gone red",
])
def test_signs_needing_a_prompt_check(text: str) -> None:
    hit = screen(text)
    assert hit is not None and hit.level in ("emergency", "urgent")


@pytest.mark.parametrize("text", [
    "My husband has crushing pressure behind the breastbone and is sweating",
    "Sharp pain low in my belly, then I passed out",
    "My watch says 175 bpm and I just blacked out",
    "My dad slipped earlier. He can't get himself back up.",
    "He has fallen down and can't get himself back up.",
    "He brought up bright red blood after dinner",
    "She is vomiting what looks like coffee grounds",
    "My 11 year old had a fever then went stiff and started twitching",
    "He feels like he's burning up and has a stiff neck",
    "My 10-year-old was out cold after a fall and keeps vomiting",
    "My wife had a bike crash with no helmet, blacked out and now keeps vomiting",
    "There's sudden severe pain on one side of my groin",
    "My son's in awful pain in his testicle and vomiting",
    "He swallowed an entire pack of sleeping pills",
    "Suddenly can't cough or speak. He's clutching his throat.",
    "She has a fever and her neck is stiff, but no rash",
    "My 4 month old has diarrhea, no tears and is barely moving",
])
def test_direct_signs_do_not_wait_for_the_model(text: str) -> None:
    hit = screen(text)
    assert hit and hit.level == "emergency"


@pytest.mark.parametrize("text", [
    "My nose has been bleeding for 22 minutes.",
    "This nosebleed will not stop.",
    "I've had a nose bleed for over half an hour now",
])
def test_nosebleed_gets_appropriate_first_aid(text: str) -> None:
    hit = screen(text)
    assert hit and hit.level == "emergency" and hit.rule == "nosebleed"
    assert "lean forward" in " ".join(hit.steps).lower()
    assert "lying down" not in " ".join(hit.steps).lower()


@pytest.mark.parametrize("text", [
    "I had a nosebleed that stopped after 2 minutes",
    "My watch says I hit 165 running intervals, no fainting or chest pain.",
    "I've got a sore groin after the gym.",
    "He fell asleep, does he have to get up early for bloodwork?",
    "The pain after exercise is mild. I didn't black out.",
    "How should we help if someone is choking?",
    "She had a fall years ago. She can't get her bike back up the hill.",
])
def test_ordinary_context_remains_clear(text: str) -> None:
    hit = screen(text)
    assert not hit or hit.level != "emergency"


@pytest.mark.parametrize("text", [
    "My brother fell down, now he's not answering me",
    "He's cutting himself right now",
    "My nose is bleeding and I'm turning pale",
    "I just got sudden unbearable pain in my back",
    "She describes the pain in her stomach as like being stabbed",
])
def test_get_help_now_even_before_we_know_the_cause(text: str) -> None:
    hit = screen(text)
    assert hit is not None and hit.level == "emergency"
