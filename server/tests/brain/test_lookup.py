"""Quick lookup is a local reference reader with no saved conversation."""
import pytest


@pytest.mark.parametrize("query,topic", [
    ("What can I do when my throat hurts?", "Sore Throat"),
    ("Why does my belly hurt?", "Abdominal Pain"),
    ("Sleep better", "Healthy Sleep"),
    ("Headache", "Headache"),
    ("What is ferritin?", "Ferritin"),
])
def test_topic_matches_and_no_chat(client, query, topic):
    previous = client.get("/api/conversations").json()
    result = client.post("/api/ask/lookup", json={"content": query})
    assert result.status_code == 200
    items = result.json()["topics"]
    assert items[0]["title"] == topic
    assert items[0]["summary"] and items[0]["source"]
    assert all("cancer" not in item["title"].lower() for item in items)
    assert client.get("/api/references/" + items[0]["reference_id"]).status_code == 200
    if topic == "Healthy Sleep":
        assert any("better sleep" in title for title in items[0]["sections"])
    if topic == "Ferritin":
        assert items[0]["question"]
    assert client.get("/api/conversations").json() == previous


def test_emergency_precedes_any_lookup(client):
    reply = client.post("/api/ask/lookup", json={
        "content": "I have squeezing pressure in the middle of my chest and a cold sweat. Heartburn?"})
    assert reply.json()["emergency"]["level"] == "emergency"
    assert reply.json()["topics"] == []


def test_no_guess_for_vague_words_or_overlong_question(client):
    for text in ("What should I do?", "it was fine", "can I ask anything?", "blood pressure"):
        body = client.post("/api/ask/lookup", json={"content": text}).json()
        assert not body["topics"], body
    assert client.post("/api/ask/lookup", json={"content": "a" * 4001}).status_code == 422
