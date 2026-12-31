"""Encryption at rest: SQLCipher database, sealed originals, key stores, migration."""

from __future__ import annotations

import io
import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medika import db
from medika.app import create_app
from medika.contracts import MemberCreate, RecordIn
from medika.db import crypto
from medika.db.keys import FileKeyStore, KeychainKeyStore, default_key_store
from medika.db.vault import VaultKeyMissing, open_vault
from medika.testing import TEST_TOKEN


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch: pytest.MonkeyPatch):
    """Fail loudly if anything here reaches /usr/bin/security (the login Keychain)."""
    real = subprocess.run

    def guarded(args, *a, **kw):
        if args and str(args[0]).endswith("security"):
            raise AssertionError(f"test touched the Keychain: {args}")
        return real(args, *a, **kw)

    monkeypatch.setattr(subprocess, "run", guarded)


def _fill(v):
    m = v.create_member(MemberCreate(name="Ada"))
    f = v.add_file(b"%PDF-1.4 CONFIDENTIAL lab report " * 5000, original_name="labs.pdf")
    v.set_file_preview(f.id, b"\x89PNG CONFIDENTIAL preview")
    v.upsert_record(RecordIn(member_id=m.id, kind="lab", title="Hemoglobin", value_num=11.2, unit="g/dL",
                             source="pdf", file_id=f.id, dedupe_key="hb"))
    return m, f


def _all_bytes(root: Path) -> bytes:
    return b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file())


def test_database_and_files_are_encrypted(tmp_path: Path) -> None:
    home = tmp_path / "v"
    v = open_vault(home, test=True)
    assert v.encrypted and v.info().encrypted
    m, f = _fill(v)
    assert not db.is_plain_sqlite(home / "medika.db")
    on_disk = _all_bytes(home / "files") + _all_bytes(home / "previews") + (home / "medika.db").read_bytes()
    assert b"CONFIDENTIAL" not in on_disk and b"Hemoglobin" not in on_disk
    assert not any(f.sha256 in p.name for p in (home / "files").rglob("*"))  # names are keyed
    # reading works, and file_path gives a short-lived plain copy under run/plain
    assert v.read_file(f.id).startswith(b"%PDF-1.4 CONFIDENTIAL")
    p = v.file_path(f.id)
    assert p.is_relative_to(home / "run" / "plain") and p.read_bytes() == v.read_file(f.id)
    v.close()
    assert not p.exists()
    v2 = open_vault(home, test=True)
    assert v2.search_records("hemoglobin")[0].member_id == m.id
    v2.close()


def test_wrong_or_missing_key(tmp_path: Path) -> None:
    home = tmp_path / "v"
    v = open_vault(home, test=True)
    _fill(v)
    v.close()
    with pytest.raises(db.WrongKey):
        db.connect(home / "medika.db", os.urandom(32))
    (home / "vault.key").unlink()
    with pytest.raises(VaultKeyMissing):
        open_vault(home, test=True)


def test_plain_vault_is_encrypted_on_open(tmp_path: Path) -> None:
    home = tmp_path / "v"
    v = open_vault(home, test=True, encrypted=False)
    assert not v.encrypted
    m, f = _fill(v)
    v.close()
    assert db.is_plain_sqlite(home / "medika.db")
    assert b"CONFIDENTIAL" in _all_bytes(home / "files")
    v = open_vault(home, test=True)
    assert v.encrypted and not db.is_plain_sqlite(home / "medika.db")
    assert b"CONFIDENTIAL" not in _all_bytes(home / "files") + _all_bytes(home / "previews")
    assert v.read_file(f.id).startswith(b"%PDF-1.4 CONFIDENTIAL")
    assert v.preview_path(f.id).read_bytes() == b"\x89PNG CONFIDENTIAL preview"
    assert [r.title for r in v.search_records("hemoglobin")] == ["Hemoglobin"]
    v.close()


def test_encryption_can_be_turned_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIKA_ENCRYPT", "0")
    v = open_vault(tmp_path / "v", test=True)
    assert not v.encrypted and v.info().encrypted is False
    v.close()


def test_default_key_store_never_keychain_in_tests(medika_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(default_key_store(medika_home), FileKeyStore)
    from medika import config

    assert isinstance(default_key_store(config.DEFAULT_HOME.expanduser()), FileKeyStore)  # pytest
    monkeypatch.setenv("MEDIKA_KEYSTORE", "keychain")
    assert isinstance(default_key_store(medika_home), KeychainKeyStore)
    monkeypatch.setenv("MEDIKA_KEYSTORE", "file")
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert isinstance(default_key_store(config.DEFAULT_HOME.expanduser()), FileKeyStore)
    monkeypatch.delenv("MEDIKA_KEYSTORE")
    assert isinstance(default_key_store(medika_home), FileKeyStore)  # not the default home
    assert isinstance(default_key_store(config.DEFAULT_HOME.expanduser()), KeychainKeyStore)


def test_app_opens_encrypted_vault_without_keychain(medika_home: Path) -> None:
    app = create_app(token=TEST_TOKEN)
    with TestClient(app, headers={"X-MEDIKA-Token": TEST_TOKEN}) as c:
        assert c.get("/api/status").json()["vault"]["encrypted"] is True
    assert (medika_home / "vault.key").exists()
    assert oct((medika_home / "vault.key").stat().st_mode & 0o777) == "0o600"
    app.state.services.vault.close()


def test_erase_rotates_the_key(tmp_path: Path) -> None:
    home = tmp_path / "v"
    v = open_vault(home, test=True)
    _fill(v)
    old = (home / "vault.key").read_text()
    v.erase()
    assert (home / "vault.key").read_text() != old
    assert v.list_members() == [] and not any((home / "files").rglob("*.pdf"))
    v.create_member(MemberCreate(name="Fresh"))
    v.close()
    assert open_vault(home, test=True).list_members()[0].name == "Fresh"


@pytest.mark.parametrize("size", [0, 1, crypto.PLAIN_CHUNK, crypto.PLAIN_CHUNK + 1, 3 * crypto.PLAIN_CHUNK])
def test_file_cipher_round_trip_and_tamper(size: int) -> None:
    c = crypto.FileCipher(crypto.new_key())
    data = os.urandom(size)
    out = io.BytesIO()
    c.encrypt_stream([data[:100], data[100:]], out)
    sealed = out.getvalue()
    assert b"".join(c.decrypt_stream(io.BytesIO(sealed))) == data
    if size > crypto.PLAIN_CHUNK:  # dropping the last chunk is detected
        cut = sealed[: 4 + 7 + crypto.PLAIN_CHUNK + crypto.TAG]
        with pytest.raises(crypto.DecryptError):
            b"".join(c.decrypt_stream(io.BytesIO(cut)))
    flipped = bytearray(sealed)
    flipped[-1] ^= 1
    with pytest.raises(crypto.DecryptError):
        b"".join(c.decrypt_stream(io.BytesIO(bytes(flipped))))
    with pytest.raises(crypto.DecryptError):
        b"".join(crypto.FileCipher(crypto.new_key()).decrypt_stream(io.BytesIO(sealed)))


def test_passphrase_backup_stream() -> None:
    out = io.BytesIO()
    with crypto.SealingWriter("a long passphrase", out) as w:
        w.write(b"x" * 100_000)
        w.write(b"y")
    out.seek(0)
    assert crypto.is_sealed_backup(out)
    assert b"".join(crypto.open_stream("a long passphrase", out)) == b"x" * 100_000 + b"y"
    out.seek(0)
    with pytest.raises(crypto.DecryptError):
        b"".join(crypto.open_stream("not it", out))


def test_interrupted_encryption_finishes_on_next_open(tmp_path: Path) -> None:
    from medika.db.vault import _MARKER, _encrypt_plain_database

    home = tmp_path / "v"
    v = open_vault(home, test=True, encrypted=False)
    _, f = _fill(v)
    v.close()
    key = crypto.new_key()
    FileKeyStore(home / "vault.key").set(key)
    _MARKER(home).touch()
    _encrypt_plain_database(home / "medika.db", key)  # ...and the process died here
    assert b"CONFIDENTIAL" in _all_bytes(home / "files")
    v = open_vault(home, test=True)
    assert not _MARKER(home).exists()
    assert b"CONFIDENTIAL" not in _all_bytes(home / "files")
    assert v.read_file(f.id).startswith(b"%PDF-1.4 CONFIDENTIAL")
    assert [r.title for r in v.search_records("hemoglobin")] == ["Hemoglobin"]
    v.close()


def test_v2_encrypted_vault_gains_origin_without_data_loss(tmp_path: Path) -> None:
    """An existing vault from the previous schema (v2, encrypted) opens on v3 intact."""
    home = tmp_path / "v"
    home.mkdir(mode=0o700)
    key = crypto.new_key()
    FileKeyStore(home / "vault.key").set(key)
    conn = db.connect(home / "medika.db", key)
    db._apply(conn, db._split_sql(db.schema_sql()), 1)
    db._apply(conn, db.MIGRATION_2, 2)
    now = "2026-12-01T00:00:00Z"
    conn.execute("INSERT INTO members(id, name, color, created_at, updated_at) VALUES ('01M1','Ada','sage',?,?)", (now, now))
    conn.execute(
        "INSERT INTO imports(id, member_id, source, label, status, created_at, needs) "
        "VALUES ('01I1', '01M1', 'pdf', 'labs.pdf', 'needs_review', ?, 'review')", (now,))
    conn.execute(
        "INSERT INTO records(id, member_id, kind, title, source, import_id, dedupe_key, created_at, updated_at) "
        "VALUES ('01R1', '01M1', 'lab', 'TSH', 'pdf', '01I1', 'k', ?, ?)", (now, now))
    conn.close()

    v = open_vault(home, test=True)
    assert v.encrypted and db.current_version(v._conn()) == db.SCHEMA_VERSION >= 3
    imp = v.get_import("01I1")
    assert (imp.label, imp.needs, imp.origin, imp.member_id) == ("labs.pdf", "review", None, "01M1")
    assert v.get_record("01R1").title == "TSH" and v.get_member("01M1").name == "Ada"
    v.close()


def test_v3_encrypted_vault_gains_message_imports(tmp_path: Path) -> None:
    """A vault on schema v3 (encrypted) opens on v4 with its messages intact."""
    home = tmp_path / "v"
    home.mkdir(mode=0o700)
    key = crypto.new_key()
    FileKeyStore(home / "vault.key").set(key)
    conn = db.connect(home / "medika.db", key)
    db._apply(conn, db._split_sql(db.schema_sql()), 1)
    db._apply(conn, db.MIGRATION_2, 2)
    db._apply(conn, db.MIGRATION_3, 3)
    now = "2026-12-01T00:00:00Z"
    conn.execute("INSERT INTO conversations(id, title, created_at, updated_at) VALUES ('01C1', 'LDL', ?, ?)", (now, now))
    conn.execute(
        "INSERT INTO messages(id, conversation_id, role, content, attachments_json, created_at) "
        "VALUES ('01G1', '01C1', 'user', 'How is my LDL?', '[\"01F1\"]', ?)", (now,))
    conn.execute("INSERT INTO imports(id, source, status, created_at, origin) VALUES ('01I1','pdf','done',?,'a.zip')", (now,))
    conn.close()

    v = open_vault(home, test=True)
    assert db.current_version(v._conn()) == db.SCHEMA_VERSION >= 4
    msg = v.get_conversation("01C1").messages[0]
    assert (msg.content, msg.attachments, msg.import_ids) == ("How is my LDL?", ["01F1"], [])
    assert v.get_import("01I1").origin == "a.zip"
    v.close()


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("operation", ["get", "set"])
def test_key_store_failure_never_opens_or_creates_plaintext(tmp_path, existing, operation):
    from medika.db.keys import KeyStoreError

    home = tmp_path / "vault"
    path = home / "medika.db"
    if existing:
        plain = open_vault(home, encrypted=False, test=True)
        _fill(plain)
        plain.close()
    before = path.read_bytes() if existing else None

    class Denied:
        kind = "keychain"

        def get(self):
            if operation == "get":
                raise KeyStoreError("access denied")
            return None

        def set(self, key):
            raise KeyStoreError("access denied")

    with pytest.raises(KeyStoreError, match="access denied"):
        open_vault(home, key_store=Denied())
    assert (path.read_bytes() if path.exists() else None) == before
    assert not (home / "vault.key").exists()
    assert not (home / ".encrypting").exists()
    recovered = open_vault(home, test=True)
    assert recovered.encrypted
    assert len(recovered.list_members()) == int(existing)
    recovered.close()


def test_encryption_is_required_before_a_key_or_records_are_written(tmp_path, monkeypatch):
    from medika.db import vault as module

    monkeypatch.setattr(module, "encryption_available", lambda: False)
    home = tmp_path / "vault"
    with pytest.raises(module.EncryptionUnavailable):
        open_vault(home, test=True)
    assert not (home / "vault.key").exists() and not (home / "medika.db").exists()


def test_development_environment_cannot_disable_encryption_in_default_home(tmp_path, monkeypatch):
    from medika import config

    home = tmp_path / "personal"
    monkeypatch.setattr(config, "DEFAULT_HOME", home)
    monkeypatch.setenv("MEDIKA_ENCRYPT", "0")
    v = open_vault(home, key_store=FileKeyStore(home / "qa.key"))
    try:
        assert v.encrypted and v.info().key_store == "file"
        assert not db.is_plain_sqlite(home / "medika.db")
    finally:
        v.close()


@pytest.mark.parametrize("failure,code", [
    ("keychain", 81), ("libraries", 82), ("missing", 83), ("wrong", 83),
])
def test_startup_returns_recovery_code_and_no_raw_keychain_log(monkeypatch, capsys, failure, code):
    from medika import app, cli
    from medika.db.keys import KeyStoreError
    from medika.db.vault import EncryptionUnavailable

    error = {"keychain": KeyStoreError, "libraries": EncryptionUnavailable,
             "missing": VaultKeyMissing, "wrong": db.WrongKey}[failure]

    def fail(**kwargs):
        raise error("Private diagnostic sentinel")

    monkeypatch.setattr(app, "create_app", fail)
    assert cli.serve(0, "token-sentinel", None, "warning") == code
    captured = capsys.readouterr()
    assert not captured.out and "MEDIKA" in captured.err
    assert "sentinel" not in captured.err and "Traceback" not in captured.err
