"""Database connection and migrations. Owner: vault.

The vault itself (``contracts.Vault``) is ``medika.db.vault.open_vault(home)``; this module is
the low-level layer under it.

Rules every caller can rely on:

- ``connect(path, key=None)`` returns a connection with a dict-like row factory, foreign
  keys ON, WAL journal, a 5 s busy timeout, and the vault file at mode 0600. With ``key``
  (32 raw bytes) the database is opened with SQLCipher (``sqlcipher3``); without it, plain
  SQLite. Both drivers speak the same DB-API, but their exception classes differ: catch
  ``DB_ERRORS`` / ``INTEGRITY_ERRORS`` from here, never ``sqlite3.*`` directly.
- Connections are not shared between threads; open one per thread or per unit of work.
- ``migrate()`` is idempotent and safe to call on every start.
"""

from __future__ import annotations

import os
import sqlite3
from importlib import resources
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 9

SQLITE_HEADER = b"SQLite format 3\x00"

try:  # SQLCipher build of SQLite (zlib licence wrapper, BSD-style SQLCipher community)
    import sqlcipher3 as _sqlcipher  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - depends on the environment
    _sqlcipher = None

DB_ERRORS: tuple[type[Exception], ...] = (sqlite3.DatabaseError,) + (
    (_sqlcipher.DatabaseError,) if _sqlcipher else ()
)
INTEGRITY_ERRORS: tuple[type[Exception], ...] = (sqlite3.IntegrityError,) + (
    (_sqlcipher.IntegrityError,) if _sqlcipher else ()
)


class WrongKey(Exception):
    """The database is encrypted and the key does not open it (or it is not a database)."""


def sqlcipher_available() -> bool:
    return _sqlcipher is not None


def is_plain_sqlite(path: Path) -> bool:
    """True when ``path`` is an unencrypted SQLite database (an encrypted one has no header)."""
    try:
        with open(path, "rb") as f:
            return f.read(16) == SQLITE_HEADER
    except FileNotFoundError:
        return False


def schema_sql() -> str:
    return resources.files(__package__).joinpath("schema.sql").read_text(encoding="utf-8")


def _ensure_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        # Create it 0600 before SQLite opens it: SQLite gives the -wal and -shm files the
        # database file's mode, so they are 0600 too.
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))


def connect(path: Path, key: bytes | None = None) -> Any:
    """Open (creating if needed) the vault database at ``path``.

    ``key`` given: SQLCipher with a raw 256-bit key (no passphrase derivation, so opening
    is instant). Raises ``WrongKey`` if the key does not open an existing file.
    """
    _ensure_file(path)
    if key is None:
        conn = sqlite3.connect(
            path, timeout=5.0, isolation_level=None, check_same_thread=False
        )
        conn.row_factory = sqlite3.Row
    else:
        if _sqlcipher is None:
            raise RuntimeError("SQLCipher is not installed")
        if len(key) != 32:
            raise ValueError("vault key must be 32 bytes")
        conn = _sqlcipher.connect(
            str(path), timeout=5.0, isolation_level=None, check_same_thread=False
        )
        conn.row_factory = _sqlcipher.Row
        conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        try:  # a wrong key only shows on the first read
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except DB_ERRORS as exc:
            conn.close()
            raise WrongKey(str(exc)) from exc
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def get_meta(conn: Any, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else row["value"]


def set_meta(conn: Any, key: str, value: str | None) -> None:
    """Set a meta key; ``None`` deletes it."""
    if value is None:
        conn.execute("DELETE FROM meta WHERE key = ?", (key,))
    else:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def current_version(conn: Any) -> int:
    has_meta = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
    ).fetchone()
    if not has_meta:
        return 0
    value = get_meta(conn, "schema_version")
    return int(value) if value else 0


# Version 2 (vault builder): keep each record's extra search text so the contentless FTS
# index can be rebuilt (after VACUUM, restore or encryption); profile passcodes (lead L5);
# visit questions (D35); import needs and patient hints (D40); indexes for lookups by file
# and import.
MIGRATION_2 = [
    "ALTER TABLE records ADD COLUMN search_text TEXT",
    """CREATE TABLE member_locks (
      member_id TEXT PRIMARY KEY REFERENCES members(id) ON DELETE CASCADE,
      salt TEXT NOT NULL,
      hash TEXT NOT NULL,
      created_at TEXT NOT NULL
    )""",
    "ALTER TABLE visits ADD COLUMN questions_json TEXT",  # Visit.questions (D35)
    "ALTER TABLE imports ADD COLUMN needs TEXT",  # member | password | review (D40)
    "ALTER TABLE imports ADD COLUMN patient_json TEXT",
    "ALTER TABLE imports ADD COLUMN suggested_member_id TEXT",
    "CREATE INDEX records_file ON records(file_id)",
    "CREATE INDEX records_import ON records(import_id)",
    "CREATE INDEX records_member_time ON records(member_id, occurred_at)",
]


# Version 3 (vault builder, from the lead): where an import's file came from (a zip or
# folder name), shown on the import card.
MIGRATION_3 = [
    "ALTER TABLE imports ADD COLUMN origin TEXT",
]


# Version 4 (vault builder, from the lead): imports started with a chat question, so the
# "Added ... to ...'s records" chip survives reopening a conversation.
MIGRATION_4 = [
    "ALTER TABLE messages ADD COLUMN imports_json TEXT",
]


# Version 5 (vault builder, from the lead's QA round): records read from a document wait
# for the person's confirmation ("held") and stay out of Health, Today, search, answers and
# briefs until accepted.
MIGRATION_5 = [
    "ALTER TABLE records ADD COLUMN held INTEGER NOT NULL DEFAULT 0",
    "CREATE INDEX records_held ON records(held) WHERE held = 1",
]


# Version 6 (vault builder, for importers): honest counts and one answer per drop.
MIGRATION_6 = [
    "ALTER TABLE imports ADD COLUMN already_had_json TEXT",
    "ALTER TABLE imports ADD COLUMN batch_id TEXT",
    "CREATE INDEX imports_batch ON imports(batch_id) WHERE batch_id IS NOT NULL",
]


# Version 7 (vault builder, for importers): existing records an import matched, so moving
# a duplicate import moves what it stands for.
MIGRATION_7 = [
    "ALTER TABLE imports ADD COLUMN matched_json TEXT",
]

# The third choice for sex is "other" (it was stored as "intersex").
MIGRATION_8 = [
    "UPDATE members SET sex = 'other' WHERE sex = 'intersex'",
]


# Version 9. A message can use several profiles, including one different
# from the original conversation owner. NULL = unknown legacy scope, [] = no
# profile data. This column is included automatically in encrypted backups.
MIGRATION_9 = [
    "ALTER TABLE messages ADD COLUMN scope_json TEXT",
    "CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id)",
]


def _apply(conn: Any, statements: list[str], version: int) -> None:
    conn.execute("BEGIN IMMEDIATE")
    try:
        # executescript would COMMIT our BEGIN, so run statements one by one.
        for statement in statements:
            conn.execute(statement)
        set_meta(conn, "schema_version", str(version))
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def migrate(conn: Any) -> int:
    """Bring the database to ``SCHEMA_VERSION``; returns the resulting version."""
    version = current_version(conn)
    if version > SCHEMA_VERSION:
        raise RuntimeError(
            f"vault schema version {version} is newer than this MEDIKA ({SCHEMA_VERSION})"
        )
    if version == 0:
        _apply(conn, _split_sql(schema_sql()), 1)
        version = 1
    if version == 1:
        _apply(conn, MIGRATION_2, 2)
        version = 2
    if version == 2:
        _apply(conn, MIGRATION_3, 3)
        version = 3
    if version == 3:
        _apply(conn, MIGRATION_4, 4)
        version = 4
    if version == 4:
        _apply(conn, MIGRATION_5, 5)
        version = 5
    if version == 5:
        _apply(conn, MIGRATION_6, 6)
        version = 6
    if version == 6:
        _apply(conn, MIGRATION_7, 7)
        version = 7
    if version == 7:
        _apply(conn, MIGRATION_8, 8)
        version = 8
    if version == 8:
        exists = any(r[1] == "scope_json" for r in conn.execute("PRAGMA table_info(messages)"))
        _apply(conn, MIGRATION_9[1:] if exists else MIGRATION_9, 9)
        version = 9
    return version


def _split_sql(script: str) -> list[str]:
    """Split a schema script into complete statements (no triggers with inner ';' yet)."""
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            stripped = "\n".join(
                ln for ln in buffer.splitlines() if not ln.strip().startswith("--")
            ).strip()
            if stripped:
                statements.append(stripped)
            buffer = ""
    if buffer.strip() and not all(
        ln.strip().startswith("--") or not ln.strip() for ln in buffer.splitlines()
    ):
        raise ValueError("schema.sql ends with an incomplete statement")
    return statements


def open_db(home: Path, key: bytes | None = None) -> Any:
    """Connect to ``home``'s database and migrate it. Convenience for the app and tests."""
    from medika.config import db_path

    conn = connect(db_path(home), key)
    migrate(conn)
    return conn
