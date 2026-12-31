"""Elapsed time and sleep are independent of background work in a live vault."""
import pytest

from medika.contracts import MemberCreate, SettingsPatch, SSEEvent
from medika.db import profile_session
from medika.sse import sse_response


@pytest.fixture
def vault(app):
    return app.state.services.vault


@pytest.fixture
def clocks(monkeypatch):
    now = [10_000.0, 20_000.0]
    monkeypatch.setattr(profile_session, "_now", lambda: tuple(now))
    return now


def test_inactive_profile_expires_even_with_reads(client, clocks):
    mid = client.post("/api/members", json={"name": "Ada", "notes": "Private text"}).json()["id"]
    person = "/api/members/" + mid
    assert client.get("/api/settings").json()["profile_lock_minutes"] == 5
    assert client.put(person + "/lock", json={"passcode": "2468"}).is_success
    assert client.post(person + "/unlock", json={"passcode": "2468"}).json()["unlocked"]
    session = "/api/profile-session"
    status = client.get(session).json()
    assert set(status) == {"generation", "remaining_ms"} and status["remaining_ms"] == 300_000
    clocks[0] += 299
    assert client.get(person).json()["notes"] == "Private text"
    assert client.get(person + "/overview").is_success
    assert client.get(session).json()["remaining_ms"] == 1000
    clocks[0] += 1
    assert client.get(person + "/overview").status_code == 423
    assert "Private text" not in client.get(person).text
    assert not client.post(session, json={"action": "activity"}).json()["remaining_ms"]
    assert client.get(session).json()["generation"] > status["generation"]


@pytest.mark.parametrize("delta", [(60, 0), (0, 61), (1, -40)])
def test_deadline_includes_machine_sleep_and_clock_rollback(vault, clocks, delta):
    mid = vault.create_member(MemberCreate(name="A")).id
    vault.update_settings(SettingsPatch(profile_lock_minutes=1))
    vault.set_lock(mid, "pass")
    vault.unlock(mid, "pass")
    clocks[0] += delta[0]
    clocks[1] += delta[1]
    assert vault.is_locked(mid)
    assert not vault.profile_session("activity").remaining_ms
    assert not vault.lock_status(mid).unlocked


def test_only_visible_activity_keeps_a_session_alive_and_may_not_reopen(vault, clocks):
    a, b = [vault.create_member(MemberCreate(name=n)).id for n in ("A", "B")]
    for mid in (a, b):
        vault.set_lock(mid, "pass")
        vault.unlock(mid, "pass")
    clocks[1] += 280
    assert vault.profile_session("activity").remaining_ms == 300_000
    clocks[1] += 60
    assert not vault.is_locked(a) and not vault.is_locked(b)
    # Reducing the setting applies to current sessions as well.
    vault.update_settings(SettingsPatch(profile_lock_minutes=1))
    assert vault.profile_session("activity").remaining_ms == 0
    assert vault.is_locked(a) and vault.is_locked(b)


def test_lock_all_includes_removed_profiles(client, app, clocks):
    v = app.state.services.vault
    a, b, c = [v.create_member(MemberCreate(name=n)).id for n in ("A", "B", "C")]
    v.delete_member(b)
    for mid in (a, b):
        v.set_lock(mid, "pass")
        v.unlock(mid, "pass")
    assert client.post("/api/profile-session", json={"action": "lock"}).json()["remaining_ms"] == 0
    assert v.is_locked(a) and v.is_locked(b) and not v.is_locked(c)
    assert client.post("/api/profile-session", json={"action": "open"}).status_code == 422
    for minutes in (True, 0, 31, "bad"):
        assert client.put("/api/settings", json={"profile_lock_minutes": minutes}).status_code == 422
    assert client.put("/api/settings", json={"profile_lock_minutes": 15}).json()["profile_lock_minutes"] == 15
    assert client.put("/api/settings", json={"profile_lock_minutes": None}).json()["profile_lock_minutes"] == 5


def test_close_during_passcode_verification_wins(vault, monkeypatch):
    from medika.errors import MemberLocked
    mid = vault.create_member(MemberCreate(name="A")).id
    vault.set_lock(mid, "hint")
    verify = vault._verify_passcode

    def interrupted(*args):
        ok = verify(*args)
        vault.profile_session("lock")
        return ok

    monkeypatch.setattr(vault, "_verify_passcode", interrupted)
    with pytest.raises(MemberLocked):
        vault.unlock(mid, "hint")
    assert vault.is_locked(mid)


async def test_already_streaming_response_stops_on_profile_lock(vault):
    mid = vault.create_member(MemberCreate(name="A")).id
    vault.set_lock(mid, "hint")
    vault.unlock(mid, "hint")
    closed = []

    async def events():
        try:
            yield SSEEvent.token("Before.")
            vault.lock_again(mid)
            yield ("emergency", {"headline": "Get help now"})
            yield SSEEvent.token("Private text")
        finally:
            closed.append(True)

    response = sse_response(events(), vault=vault)
    body = b"".join([part async for part in response.body_iterator])
    assert b"Private text" not in body
    assert b"Before." in body and b"locked" in body and b"Get help now" in body and closed
