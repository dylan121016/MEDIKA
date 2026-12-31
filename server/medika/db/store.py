"""``SqliteVault``: the implementation of ``contracts.Vault``. Owner: vault.

Use ``medika.db.vault.open_vault(home)`` to get one; this module holds the class.

Threading: every thread gets its own connection (WAL lets readers run while a writer
writes); writes take one process-wide lock and run in ``BEGIN IMMEDIATE`` transactions, so
a bulk import never makes the ask stream wait for a read.

Files: originals are stored content-addressed under ``files/<sha[:2]>/<sha>``. When the vault
has a file cipher, they are encrypted at rest and ``file_path`` returns a decrypted copy in
``run/plain/`` (wiped on open and close): treat that path as read-only and short-lived.
"""

from __future__ import annotations

import atexit
import base64
import math
import contextlib
import hashlib
import io
import json
import logging
import mimetypes
import os
import re
import shutil
import tempfile
import threading
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from medika import config, db
from medika.contracts import (
    Conversation,
    Emergency,
    ConversationCreate,
    ConversationDetail,
    FileKind,
    FileRef,
    Import,
    ImportCreate,
    ImportMoveResult,
    ImportStatus,
    LockStatus,
    ProfileSessionStatus,
    ResetNonce,
    VaultUsage,
    ImportUpdate,
    LabLocation,
    LabPoint,
    LabSeries,
    result_revision,
    Member,
    MemberCreate,
    MemberPatch,
    Message,
    MessageIn,
    Overview,
    Record,
    RecordIn,
    RecordKind,
    RecordPage,
    RecordPatch,
    RecordQuery,
    ReviewRequest,
    Settings,
    SettingsPatch,
    TimelineMonth,
    UpsertResult,
    UpsertSummary,
    VaultInfo,
    Visit,
    VisitCreate,
    VisitPatch,
    new_id,
    now_iso,
)
from medika.db import labcatalog
from medika.db.profile_session import ProfileSession
from medika.errors import BadRequest, Conflict, Forbidden, MemberLocked, NotFound

log = logging.getLogger(__name__)

CHUNK = 1 << 20  # streaming copy / hash size
FTS_FILE_TEXT_LIMIT = 8000
FTS_VERSION = 2  # bump when what goes into the index changes; open() rebuilds it once  # characters of a linked file's text added to the search index

RECORD_COLS = (
    "id", "member_id", "kind", "title", "summary", "occurred_at", "ended_at", "status",
    "code_system", "code", "value_num", "value_text", "unit", "ref_low", "ref_high",
    "ref_text", "flag", "detail_json", "provider", "source", "import_id", "file_id",
    "dedupe_key", "confidence", "reviewed", "created_at", "updated_at", "held",
)
MEMBER_COLS = tuple(c for c in Member.model_fields if c not in ("locked", "unlocked"))
VISIT_COLS = tuple(c for c in Visit.model_fields if c != "questions")
CONV_COLS = tuple(Conversation.model_fields)

# Columns an upsert replaces on conflict (keeps id, member_id, dedupe_key, created_at, reviewed).
_UPSERT_REPLACE = tuple(
    c for c in RECORD_COLS if c not in ("id", "member_id", "dedupe_key", "created_at", "reviewed")
) + ("search_text",)

# Where a record came from. When the same item arrives again (same dedupe key) from a
# source that is not strictly better, e.g. a photo of a page already read from the PDF's
# text, the existing provenance stays: a reviewed row, or one at equal or higher
# confidence, keeps its confidence, import, file and source. The values are the same.
_PROVENANCE = frozenset({"confidence", "import_id", "file_id", "source"})
_KEEP_EXISTING = (
    "(records.reviewed = 1 OR COALESCE(records.confidence, 0) >= COALESCE(excluded.confidence, 0))"
)

_DOCUMENT_KINDS = ("document", "imaging")  # an import's original, held with its review
COUNTRY_ELSEWHERE = "other"  # meta value for Settings.country None ("somewhere else")


class TooManyTries(Forbidden):
    """Five wrong passcodes in a row: 429 ``too_many_tries`` with ``retry_after_seconds``."""

    status, code = 429, "too_many_tries"

    def __init__(self, retry_after: int) -> None:
        super().__init__(
            f"Too many tries. Please wait {retry_after} seconds and try again.",
            code="too_many_tries", status=429,
        )
        self.retry_after_seconds = retry_after

    def body(self) -> dict:
        body = super().body()
        body["error"]["retry_after_seconds"] = self.retry_after_seconds
        return body


_STOPWORDS = frozenset(
    """a an and are as at be been but by can could did do does for from had has have how i if
    in into is it its me my of on or our should so than that the their them there these they
    this to was we were what when where which who why will with would you your yours about
    any anything been being tell show give please much many any whats""".split()
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------- small helpers


def _json(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    elif isinstance(value, list):
        value = [v.model_dump(mode="json") if hasattr(v, "model_dump") else v for v in value]
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except ValueError:
        return default


def _check_date(value: str | None, what: str) -> None:
    if value is None:
        return
    if not _DATE_RE.match(value):
        raise BadRequest(f"The {what} should look like 2024-03-01.")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise BadRequest(f"The {what} is not a real date.") from exc


def _to_bound(value: str) -> str:
    """Upper bound for ``occurred_at <= to``: a bare date includes the whole day."""
    return value + "T99" if len(value) == 10 else value


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "item"


def age_years(birth: str | None, today: date | None = None) -> float | None:
    """Age in years with a fraction (months / 12), for age-banded ranges; None if unknown."""
    months = age_on(birth, today)[1]
    return None if months is None else months / 12


def age_at(birth: str | None, when: str | None) -> float | None:
    """Age in years (with a fraction) on the date of a result, not today: children's ranges
    move with age. None when the birth date or the result's date is unknown or before birth."""
    if not birth:
        return None
    try:
        on = date.fromisoformat(when[:10]) if when else date.today()
    except ValueError:
        on = date.today()
    return age_years(birth, on)


def age_on(birth: str | None, today: date | None = None) -> tuple[int | None, int | None]:
    """Whole years and whole months between ``birth`` (YYYY-MM-DD) and ``today``."""
    if not birth:
        return None, None
    try:
        b = date.fromisoformat(birth[:10])
    except ValueError:
        return None, None
    t = today or date.today()
    months = (t.year - b.year) * 12 + (t.month - b.month) - (1 if t.day < b.day else 0)
    if months < 0:
        return None, None
    return months // 12, months


def fts_query(text: str) -> str | None:
    """Turn a question into a safe FTS5 query: quoted tokens joined by OR, prefix-matched.

    Raw text in MATCH fails on apostrophes, hyphens and colons, and implicit AND finds
    nothing for a whole sentence, so the brain can pass questions as they are.
    """
    tokens = [t for t in re.findall(r"\w+", text.casefold()) if t]
    useful = [t for t in tokens if t not in _STOPWORDS and (len(t) > 1 or t.isdigit())]
    if not useful:
        useful = [t for t in tokens if len(t) > 1]
    if not useful:
        return None
    # Lab synonyms ("sugar", "a1c", "kidney function") need no expansion here: the index
    # body of every lab record already carries its catalogue name and synonyms.
    seen = dict.fromkeys(useful)
    parts = [f'"{t}"*' if len(t) >= 3 and not t.isdigit() else f'"{t}"' for t in seen]
    return " OR ".join(parts)


def sniff_kind(name: str | None, mime: str | None, head: bytes) -> FileKind:
    lower = (name or "").lower()
    if head.startswith(b"%PDF") or lower.endswith(".pdf") or mime == "application/pdf":
        return "pdf"
    if len(head) > 132 and head[128:132] == b"DICM" or lower.endswith((".dcm", ".dicom")):
        return "dicom"
    if (
        head.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"II*\x00", b"MM\x00*"))
        or head[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc")
        or (head.startswith(b"RIFF") and head[8:12] == b"WEBP")
        or (mime or "").startswith("image/")
    ):
        return "image"
    if head.startswith(b"PK\x03\x04"):
        return "apple_health" if "export" in lower or "health" in lower else "other"
    sample = head[:4096].decode("utf-8", "ignore")
    stripped = sample.lstrip("﻿ \t\r\n")
    if stripped.startswith(("{", "[")) and '"resourceType"' in sample:
        return "fhir"
    if lower.endswith(".ndjson") and '"resourceType"' in sample:
        return "fhir"
    if stripped.startswith("<") and "ClinicalDocument" in sample:
        return "ccda"
    if stripped.startswith("<") and "HealthData" in sample:
        return "apple_health"
    if lower.endswith((".txt", ".md", ".markdown", ".csv", ".tsv", ".hl7", ".hl7v2", ".oru", ".er7")) or (mime or "").startswith("text/"):
        return "text"
    if head and b"\x00" not in head[:1024]:
        try:
            head[:1024].decode("utf-8")
            return "text"
        except UnicodeDecodeError:
            pass
    return "other"


# ---------------------------------------------------------------- the vault


class SqliteVault:
    """``contracts.Vault`` on SQLite (or SQLCipher when ``key`` is given)."""

    def __init__(
        self,
        home: Path,
        *,
        key: bytes | None = None,
        file_cipher: Any | None = None,
        key_store: Any | None = None,
    ) -> None:
        self.home = Path(home)
        self._key = key
        self._cipher = file_cipher  # medika.db.crypto.FileCipher or None
        self._key_store = key_store
        self.encrypted = key is not None
        self.db_path = config.db_path(self.home)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._conns_lock = threading.Lock()
        self._conns: list[Any] = []
        self._gen = 0
        self._closed = False
        self._profiles = ProfileSession()
        self._staged_imports: dict[str, list[str]] = {}  # conversation id -> import ids
        self._who_cache: dict[str, tuple[str | None, float | None]] = {}
        self._staged_lock = threading.Lock()
        self._reset_nonces: dict[str, tuple[str, float]] = {}
        self._filevault: tuple[float, bool | None] | None = None
        self._prepare_dirs()
        conn = self._conn()
        with self._write_lock:
            db.migrate(conn)
        # Decrypted copies (file_path) must not outlive the process, even if nobody calls
        # close(): wipe them at interpreter exit too (a hard kill is covered by the wipe at
        # the next open).
        atexit.register(shutil.rmtree, str(self.plain_dir), True)
        # The search index's contents changed (numbers became searchable): rebuild once.
        if self.get_meta("fts_version") != str(FTS_VERSION):
            self.rebuild_search_index()
            self.set_meta("fts_version", str(FTS_VERSION))

    # ------------------------------------------------------------ plumbing

    def _prepare_dirs(self) -> None:
        config.ensure_vault_dir(self.home)
        for d in (self.files_dir, self.previews_dir):
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker = self.home / ".metadata_never_index"  # keep Spotlight out of the vault
        if not marker.exists():
            marker.touch(mode=0o600)
        self._wipe_plain_cache()

    @property
    def files_dir(self) -> Path:
        return config.files_dir(self.home)

    @property
    def previews_dir(self) -> Path:
        return config.previews_dir(self.home)

    @property
    def plain_dir(self) -> Path:
        return config.run_dir(self.home) / "plain"

    def _wipe_plain_cache(self) -> None:
        shutil.rmtree(self.plain_dir, ignore_errors=True)

    def _conn(self) -> Any:
        if self._closed:
            raise RuntimeError("the vault is closed")
        local = self._local
        conn = getattr(local, "conn", None)
        if conn is None or getattr(local, "gen", -1) != self._gen:
            conn = db.connect(self.db_path, self._key)
            local.conn, local.gen, local.depth = conn, self._gen, 0
            with self._conns_lock:
                self._conns.append(conn)
        return conn

    @contextlib.contextmanager
    def _tx(self) -> Iterator[Any]:
        """A write transaction (nested calls join the outer one)."""
        with self._write_lock:
            conn = self._conn()
            local = self._local
            if local.depth:
                local.depth += 1
                try:
                    yield conn
                finally:
                    local.depth -= 1
                return
            conn.execute("BEGIN IMMEDIATE")
            local.depth = 1
            try:
                yield conn
            except BaseException:
                local.depth = 0
                conn.execute("ROLLBACK")
                raise
            local.depth = 0
            conn.execute("COMMIT")

    def _q(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        return self._conn().execute(sql, params).fetchall()

    def _one(self, sql: str, params: Sequence[Any] = ()) -> Any:
        return self._conn().execute(sql, params).fetchone()

    def _close_connections(self) -> None:
        with self._conns_lock:
            conns, self._conns = self._conns, []
        self._gen += 1
        for c in conns:
            with contextlib.suppress(Exception):
                c.close()

    def close(self) -> None:
        with self._write_lock:
            self._close_connections()
            self._closed = True
        self._wipe_plain_cache()

    async def aclose(self) -> None:
        self.close()

    # ------------------------------------------------------------ meta and settings

    def get_meta(self, key: str) -> str | None:
        return db.get_meta(self._conn(), key)

    def set_meta(self, key: str, value: str | None) -> None:
        with self._tx() as conn:
            db.set_meta(conn, key, value)

    def get_settings(self) -> Settings:
        rows = {r["key"]: r["value"] for r in self._q("SELECT key, value FROM meta")}
        s = Settings()
        data = s.model_dump()
        if v := rows.get("emergency_number"):
            data["emergency_number"] = v
        if v := rows.get("country"):
            data["country"] = None if v == COUNTRY_ELSEWHERE else v
        if (v := rows.get("appearance")) in ("system", "light", "dark"):
            data["appearance"] = v
        # Every on/off setting (second_look, use_document_reader, ...): stored '1' / '0'.
        for name, f in Settings.model_fields.items():
            if isinstance(f.default, bool) and (v := rows.get(name)) is not None:
                low = v.strip().lower()
                if low in ("1", "true", "yes"):
                    data[name] = True
                elif low in ("0", "false", "no"):
                    data[name] = False
        if (v := rows.get("units")) in ("us", "metric"):
            data["units"] = v
        if v := rows.get("doctor_model"):
            data["doctor_model"] = v
        if v := rows.get("profile_lock_minutes"):
            with contextlib.suppress(ValueError):
                data["profile_lock_minutes"] = max(1, min(30, int(v)))
        if v := rows.get("keep_loaded_minutes"):
            with contextlib.suppress(ValueError):
                data["keep_loaded_minutes"] = max(0, min(24 * 60, int(v)))
        return Settings(**data)

    def update_settings(self, patch: SettingsPatch) -> Settings:
        changes = patch.model_dump(exclude_unset=True)
        values: dict[str, str | None] = {}
        for k, v in changes.items():
            if k == "country" and (v is None or str(v).strip().lower() == "other"):
                values[k] = COUNTRY_ELSEWHERE  # "somewhere else": no country numbers
            elif v is None:
                values[k] = None  # back to the default
            elif k == "emergency_number":
                number = str(v).strip()
                if not re.fullmatch(r"[0-9+*#][0-9 +*#-]{0,19}", number):
                    raise BadRequest("The emergency number should be digits, like 911 or 112.")
                values[k] = number
            elif k == "country":
                country = str(v).strip().upper()
                if not re.fullmatch(r"[A-Z]{2}", country):
                    raise BadRequest("The country should be a two-letter code, like US or GB.")
                values[k] = country
            elif isinstance(v, bool):  # second_look, use_document_reader, ...
                values[k] = "1" if v else "0"
            elif k == "doctor_model":
                doctors = {m.id for m in config.MODEL_CATALOGUE if m.role == "doctor"}
                if v not in doctors:
                    raise BadRequest("MEDIKA does not know that quality level.")
                values[k] = v
            else:
                values[k] = str(v)
        with self._tx() as conn:
            for k, v in values.items():
                db.set_meta(conn, k, v)
        result = self.get_settings()
        if "profile_lock_minutes" in changes:
            self._profiles.update_timeout(result.profile_lock_minutes)
        return result

    def filevault_on(self) -> bool | None:
        """FileVault status from ``fdesetup status`` (cached for a minute); None = unknown."""
        now = time.monotonic()
        if self._filevault and now - self._filevault[0] < 60:
            return self._filevault[1]
        result: bool | None = None
        try:
            import subprocess

            out = subprocess.run(
                ["/usr/bin/fdesetup", "status"], capture_output=True, text=True, timeout=3
            ).stdout
            if "FileVault is On" in out:
                result = True
            elif "FileVault is Off" in out:
                result = False
        except (OSError, subprocess.SubprocessError):
            result = None
        self._filevault = (now, result)
        return result

    def info(self) -> VaultInfo:
        return VaultInfo(encrypted=self.encrypted, filevault=self.filevault_on(), path=str(self.home),
                         key_store=self._key_store.kind if self._key_store else None)

    # ------------------------------------------------------------ members

    def _member_row(self, row: Any) -> Member:
        locked = self._one("SELECT 1 FROM member_locks WHERE member_id = ?", (row["id"],)) is not None
        return Member(
            **{c: row[c] for c in MEMBER_COLS},
            locked=locked, unlocked=locked and self._profiles.contains(row["id"]),
        )

    def list_members(self, *, include_archived: bool = False) -> list[Member]:
        sql = "SELECT * FROM members"
        if not include_archived:
            sql += " WHERE archived_at IS NULL"
        sql += " ORDER BY created_at, id"
        return [self._member_row(r) for r in self._q(sql)]

    def get_member(self, member_id: str) -> Member:
        row = self._one("SELECT * FROM members WHERE id = ?", (member_id,))
        if row is None:
            raise NotFound("That family member is not in MEDIKA.")
        return self._member_row(row)

    def _require_member(self, conn: Any, member_id: str) -> None:
        if conn.execute("SELECT 1 FROM members WHERE id = ?", (member_id,)).fetchone() is None:
            raise NotFound("That family member is not in MEDIKA.")

    def _check_member_fields(self, data: dict[str, Any]) -> None:
        if "color" in data and data["color"] is not None and data["color"] not in config.AVATAR_COLORS:
            raise BadRequest("That avatar colour is not one MEDIKA knows.")
        _check_date(data.get("birth_date"), "birth date")
        for k in ("height_cm", "weight_kg"):
            v = data.get(k)
            if v is not None and not (0 < v < 1000):
                raise BadRequest("That measurement does not look right.")

    def create_member(self, data: MemberCreate) -> Member:
        fields = data.model_dump()
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise BadRequest("Please give a name.")
        self._check_member_fields(fields)
        now = now_iso()
        with self._tx() as conn:
            if not fields.get("color"):
                used = Counter(
                    r["color"] for r in conn.execute(
                        "SELECT color FROM members WHERE archived_at IS NULL"
                    )
                )
                fields["color"] = min(config.AVATAR_COLORS, key=lambda c: (used[c], config.AVATAR_COLORS.index(c)))
            fields.update(id=new_id(), created_at=now, updated_at=now, archived_at=None)
            fields.pop("locked", None)
            fields.pop("unlocked", None)
            cols = list(MEMBER_COLS)
            conn.execute(
                f"INSERT INTO members({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [fields.get(c) for c in cols],
            )
        return self.get_member(fields["id"])

    def update_member(self, member_id: str, patch: MemberPatch) -> Member:
        changes = patch.model_dump(exclude_unset=True)
        if "name" in changes:
            if changes["name"] is None or not changes["name"].strip():
                raise BadRequest("Please give a name.")
            changes["name"] = changes["name"].strip()
        if "color" in changes and changes["color"] is None:
            raise BadRequest("Please pick an avatar colour.")
        self._check_member_fields(changes)
        with self._tx() as conn:
            self._require_member(conn, member_id)
            previous = None
            if "photo_file_id" in changes:
                previous = conn.execute("SELECT photo_file_id FROM members WHERE id = ?", (member_id,)).fetchone()[0]
            if changes:
                changes["updated_at"] = now_iso()
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(
                    f"UPDATE members SET {sets} WHERE id = ?", [*changes.values(), member_id]
                )
            gone = self._drop_orphan_files(conn, [previous] if previous else [], keep_imports=True)
        for fid, sha in gone:
            self._remove_file_blobs(fid, sha)
        self._who_cache.pop(member_id, None)
        return self.get_member(member_id)

    def unarchive_member(self, member_id: str) -> Member:
        with self._tx() as conn:
            self._require_member(conn, member_id)
            conn.execute(
                "UPDATE members SET archived_at = NULL, updated_at = ? WHERE id = ?",
                (now_iso(), member_id),
            )
        return self.get_member(member_id)

    def delete_member(self, member_id: str, *, purge: bool = False) -> None:
        with self._tx() as conn:
            self._require_member(conn, member_id)
            if not purge:
                now = now_iso()
                conn.execute(
                    "UPDATE members SET archived_at = COALESCE(archived_at, ?), updated_at = ? "
                    "WHERE id = ?",
                    (now, now, member_id),
                )
                return
            file_ids = {
                r["file_id"] for r in conn.execute(
                    "SELECT DISTINCT file_id FROM records WHERE member_id = ? AND file_id IS NOT NULL",
                    (member_id,),
                )
            }
            photo = conn.execute(
                "SELECT photo_file_id FROM members WHERE id = ?", (member_id,)
            ).fetchone()["photo_file_id"]
            if photo:
                file_ids.add(photo)
            # The title and surrounding turns can quote the person too. Remove
            # the entire affected discussion. Legacy whole-family conversations
            # did not record who was included, so treat them as shared.
            chats = conn.execute(
                "SELECT id FROM conversations WHERE member_id = ? "
                "UNION SELECT m.conversation_id FROM messages m JOIN conversations c ON c.id=m.conversation_id "
                "WHERE (m.scope_json IS NULL AND c.member_id IS NULL) "
                "OR EXISTS (SELECT 1 FROM json_each(m.scope_json) WHERE value = ?) "
                "OR EXISTS (SELECT 1 FROM json_each(m.sources_json) s "
                "JOIN records r ON r.id = json_extract(s.value, '$.record_id') WHERE r.member_id = ?)",
                (member_id, member_id, member_id),
            ).fetchall()
            for (cid,) in chats:
                for r in conn.execute("SELECT attachments_json FROM messages WHERE conversation_id = ?", (cid,)):
                    file_ids.update(_loads(r["attachments_json"], []))
                conn.execute("DELETE FROM conversations WHERE id = ?", (cid,))
            conn.execute(
                "DELETE FROM records_fts WHERE rowid IN (SELECT rowid FROM records WHERE member_id = ?)",
                (member_id,),
            )
            conn.execute("DELETE FROM records WHERE member_id = ?", (member_id,))
            conn.execute("DELETE FROM visits WHERE member_id = ?", (member_id,))
            for r in conn.execute("SELECT id, file_id FROM imports WHERE member_id = ?", (member_id,)).fetchall():
                if r["file_id"]:
                    file_ids.add(r["file_id"])
                still = conn.execute("SELECT 1 FROM records WHERE import_id = ?", (r["id"],)).fetchone()
                if still:
                    conn.execute("UPDATE imports SET member_id = NULL WHERE id = ?", (r["id"],))
                else:
                    conn.execute("DELETE FROM imports WHERE id = ?", (r["id"],))
            conn.execute("DELETE FROM member_locks WHERE member_id = ?", (member_id,))
            conn.execute("DELETE FROM members WHERE id = ?", (member_id,))
            orphans = []
            for fid in file_ids:
                row = conn.execute("SELECT sha256 FROM files WHERE id = ?", (fid,)).fetchone()
                if row is not None and not self._file_in_use(conn, fid):
                    orphans.append((fid, row["sha256"]))
                    conn.execute("DELETE FROM files WHERE id = ?", (fid,))
        self._profiles.close(member_id)
        self._who_cache.pop(member_id, None)
        for fid, sha in orphans:
            self._remove_file_blobs(fid, sha)

    def _file_in_use(self, conn: Any, file_id: str) -> bool:
        checks = (
            ("SELECT 1 FROM records WHERE file_id = ? LIMIT 1", file_id),
            ("SELECT 1 FROM imports WHERE file_id = ? LIMIT 1", file_id),
            ("SELECT 1 FROM members WHERE photo_file_id = ? LIMIT 1", file_id),
            ("SELECT 1 FROM messages WHERE attachments_json LIKE ? LIMIT 1", f'%"{file_id}"%'),
        )
        return any(conn.execute(sql, (p,)).fetchone() for sql, p in checks)

    def match_member(self, name: str | None, birth_date: str | None = None) -> Member | None:
        def tokens(text: str | None) -> set[str]:
            text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
            return {t for t in re.findall(r"[a-z]+", text.lower()) if len(t) > 1}

        wanted = tokens(name)
        if not wanted and not birth_date:
            return None
        scored: list[tuple[int, Member]] = []
        for m in self.list_members():
            score = 0
            if birth_date and m.birth_date:
                if m.birth_date == birth_date[:10]:
                    score += 3
                else:
                    continue  # a different birth date rules them out
            overlap = len(wanted & tokens(m.name))
            if overlap:
                score += 1 + min(overlap, 2)
            if score:
                scored.append((score, m))
        if not scored:
            return None
        scored.sort(key=lambda s: -s[0])
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None  # ambiguous: let the person choose
        return scored[0][1]

    # ------------------------------------------------------------ profile passcode (lead L5)
    # A soft lock that keeps casual eyes out, not separate encryption. The secret is an
    # scrypt hash in member_locks. Access expires on inactivity and at shutdown.

    _SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
    _MAX_TRIES = 5
    _LOCKOUT_SECONDS = 30.0
    NONCE_SECONDS = 300

    def _hash_passcode(self, passcode: str, salt: bytes) -> bytes:
        return hashlib.scrypt(passcode.encode("utf-8"), salt=salt, **self._SCRYPT)

    def _verify_passcode(self, conn: Any, member_id: str, passcode: str | None) -> bool:
        row = conn.execute("SELECT salt, hash FROM member_locks WHERE member_id = ?", (member_id,)).fetchone()
        if row is None or not passcode:
            return False
        import hmac

        tries = getattr(self, "_tries", None)
        if tries is None:
            tries = self._tries = {}
        count, since = tries.get(member_id, (0, 0.0))
        if count >= self._MAX_TRIES and time.monotonic() - since < self._LOCKOUT_SECONDS:
            wait = max(1, math.ceil(self._LOCKOUT_SECONDS - (time.monotonic() - since)))
            raise TooManyTries(wait)
        ok = hmac.compare_digest(
            self._hash_passcode(passcode, bytes.fromhex(row["salt"])), bytes.fromhex(row["hash"])
        )
        if ok:
            tries.pop(member_id, None)
        else:
            tries[member_id] = (count + 1, time.monotonic())
        return ok

    def profile_session(self, action: str = "check") -> ProfileSessionStatus:
        if action == "lock":
            self._profiles.clear()
            self._reset_nonces.clear()
        return self._profiles.status(activity=action == "activity")

    def lock_status(self, member_id: str) -> LockStatus:
        m = self.get_member(member_id)
        return LockStatus(member_id=member_id, locked=m.locked, unlocked=m.unlocked)

    def is_locked(self, member_id: str) -> bool:
        """True while a passcode-protected profile is closed."""
        if self._profiles.contains(member_id):
            return False
        return self._one("SELECT 1 FROM member_locks WHERE member_id = ?", (member_id,)) is not None

    def check_access(self, member_id: str) -> None:
        """Raise ``MemberLocked`` (HTTP 423) for a locked profile's data."""
        if self.is_locked(member_id):
            name = self._one("SELECT name FROM members WHERE id = ?", (member_id,))
            who = name["name"] if name else "This profile"
            raise MemberLocked(f"{who}'s profile is locked. Enter the passcode to open it.")

    def set_lock(self, member_id: str, passcode: str, current: str | None = None) -> LockStatus:
        if len(passcode) < 4:
            raise BadRequest("Please use at least 4 characters.")
        with self._tx() as conn:
            self._require_member(conn, member_id)
            exists = conn.execute("SELECT 1 FROM member_locks WHERE member_id = ?", (member_id,)).fetchone()
            if exists and not self._verify_passcode(conn, member_id, current):
                raise Forbidden("That is not the current passcode.", code="wrong_passcode")
            salt = os.urandom(16)
            conn.execute(
                "INSERT INTO member_locks(member_id, salt, hash, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(member_id) DO UPDATE SET salt = excluded.salt, hash = excluded.hash",
                (member_id, salt.hex(), self._hash_passcode(passcode, salt).hex(), now_iso()),
            )
        self._profiles.close(member_id)
        return self.lock_status(member_id)

    def unlock(self, member_id: str, passcode: str) -> LockStatus:
        generation = self._profiles.status().generation
        conn = self._conn()
        self.get_member(member_id)
        if conn.execute("SELECT 1 FROM member_locks WHERE member_id = ?", (member_id,)).fetchone() is None:
            return self.lock_status(member_id)
        if not self._verify_passcode(conn, member_id, passcode):
            raise Forbidden("That passcode did not match.", code="wrong_passcode")
        if not self._profiles.open(member_id, self.get_settings().profile_lock_minutes, generation):
            raise MemberLocked("Profiles locked while you were signing in. Enter the passcode to try again.")
        return self.lock_status(member_id)

    def lock_again(self, member_id: str) -> LockStatus:
        """Close an unlocked profile again (until the next unlock)."""
        self._profiles.close(member_id)
        return self.lock_status(member_id)

    def create_reset_nonce(self, member_id: str) -> ResetNonce:
        self.get_member(member_id)
        nonce = base64.urlsafe_b64encode(os.urandom(24)).decode().rstrip("=")
        expires = datetime.now(UTC) + timedelta(seconds=self.NONCE_SECONDS)
        self._reset_nonces[member_id] = (nonce, time.monotonic() + self.NONCE_SECONDS)
        return ResetNonce(nonce=nonce, expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def remove_lock(
        self, member_id: str, *, passcode: str | None = None, reset_nonce: str | None = None
    ) -> LockStatus:
        import hmac

        if (passcode is None) == (reset_nonce is None):
            raise BadRequest("Send either the current passcode or a reset code, not both.")
        with self._tx() as conn:
            self._require_member(conn, member_id)
            if conn.execute("SELECT 1 FROM member_locks WHERE member_id = ?", (member_id,)).fetchone() is None:
                return self.lock_status(member_id)
            if reset_nonce is not None:
                stored = self._reset_nonces.pop(member_id, None)
                if (
                    stored is None or time.monotonic() > stored[1]
                    or not hmac.compare_digest(stored[0].encode(), reset_nonce.encode())
                ):
                    raise Forbidden("That reset has expired. Please try again.", code="wrong_passcode")
            elif not self._verify_passcode(conn, member_id, passcode):
                raise Forbidden("That passcode did not match.", code="wrong_passcode")
            conn.execute("DELETE FROM member_locks WHERE member_id = ?", (member_id,))
        self._profiles.close(member_id)
        return self.lock_status(member_id)

    def check_file_access(self, file_id: str) -> None:
        """An attachment can belong to a private chat even without a record."""
        if not self._hidden_members():
            return
        for r in self._q(
            "SELECT member_id FROM records WHERE file_id = ? "
            "UNION SELECT member_id FROM imports WHERE file_id = ? AND member_id IS NOT NULL "
            "UNION SELECT id FROM members WHERE photo_file_id = ?",
            (file_id, file_id, file_id),
        ):
            self.check_access(r["member_id"])
        for r in self._q(
            "SELECT DISTINCT m.conversation_id FROM messages m, json_each(m.attachments_json) f WHERE f.value = ?",
            (file_id,),
        ):
            self.check_conversation_access(r["conversation_id"])

    # ------------------------------------------------------------ usage

    def usage(self) -> VaultUsage:
        from medika.events import network

        def tree_bytes(root: Path) -> int:
            total = 0
            if root.exists():
                for dirpath, _dirs, files in os.walk(root):
                    for f in files:
                        with contextlib.suppress(OSError):
                            total += os.lstat(os.path.join(dirpath, f)).st_size
            return total

        db_bytes = sum(
            Path(str(self.db_path) + sfx).stat().st_size
            for sfx in ("", "-wal", "-shm") if Path(str(self.db_path) + sfx).exists()
        )
        return VaultUsage(
            records=self._one("SELECT count(*) FROM records")[0],
            files=self._one("SELECT count(*) FROM files")[0],
            db_bytes=db_bytes,
            files_bytes=tree_bytes(self.files_dir) + tree_bytes(self.previews_dir),
            models_bytes=tree_bytes(config.models_dir(self.home)),
            listening=network.listening,
            outbound_since_launch=network.outbound_since_launch,
        )

    # ------------------------------------------------------------ files

    def _blob_path(self, sha: str) -> Path:
        name = self._cipher.blob_name(sha) if self._cipher is not None else sha
        return self.files_dir / name[:2] / name

    def _file_row(self, row: Any) -> FileRef:
        return FileRef(
            id=row["id"], sha256=row["sha256"], original_name=row["original_name"],
            mime=row["mime"], bytes=row["bytes"], kind=row["kind"],
            has_preview=bool(row["preview_path"]), has_text=bool(row["text"]),
            created_at=row["created_at"],
        )

    def add_file(
        self,
        src: Path | bytes,
        *,
        original_name: str | None = None,
        mime: str | None = None,
        kind: FileKind | None = None,
    ) -> FileRef:
        if isinstance(src, (bytes, bytearray, memoryview)):
            stream: BinaryIO = io.BytesIO(bytes(src))
        else:
            path = Path(src)
            if not path.is_file():
                raise BadRequest("That file could not be found.")
            original_name = original_name or path.name
            stream = open(path, "rb")  # noqa: SIM115
        try:
            head = stream.read(8192)
            stream.seek(0)
            tmp_dir = self.files_dir / ".incoming"
            tmp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp_name = tempfile.mkstemp(dir=tmp_dir)
            tmp = Path(tmp_name)
            try:
                h = hashlib.sha256()
                size = 0
                with os.fdopen(fd, "wb") as out:
                    def chunks() -> Iterator[bytes]:
                        nonlocal size
                        while block := stream.read(CHUNK):
                            h.update(block)
                            size += len(block)
                            yield block
                    if self._cipher is not None:
                        self._cipher.encrypt_stream(chunks(), out)
                    else:
                        for block in chunks():
                            out.write(block)
                sha = h.hexdigest()
                if mime is None and original_name:
                    mime = mimetypes.guess_type(original_name)[0]
                kind = kind or sniff_kind(original_name, mime, head)
                if mime is None:
                    mime = {"pdf": "application/pdf", "fhir": "application/fhir+json",
                            "ccda": "application/xml", "text": "text/plain"}.get(kind)
                    if kind == "image":
                        mime = _image_mime(head)
                # Only publishing a finished blob needs the write lock. In
                # particular, encryption above does not block other writers.
                with self._tx() as conn:
                    row = conn.execute("SELECT * FROM files WHERE sha256 = ?", (sha,)).fetchone()
                    dest = self._blob_path(sha)
                    if row is None or not dest.exists():
                        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                        os.chmod(tmp, 0o600)
                        os.replace(tmp, dest)
                    if row is None:
                        fid = new_id()
                        conn.execute(
                            "INSERT INTO files(id, sha256, original_name, mime, bytes, kind, created_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (fid, sha, original_name, mime, size, kind, now_iso()),
                        )
                        row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
                    elif original_name and not row["original_name"]:
                        conn.execute("UPDATE files SET original_name = ? WHERE id = ?", (original_name, row["id"]))
                        row = conn.execute("SELECT * FROM files WHERE id = ?", (row["id"],)).fetchone()
                    return self._file_row(row)
            finally:
                tmp.unlink(missing_ok=True)
        finally:
            stream.close()

    def _file_db_row(self, file_id: str) -> Any:
        row = self._one("SELECT * FROM files WHERE id = ?", (file_id,))
        if row is None:
            raise NotFound("That document is not in MEDIKA.")
        return row

    def get_file(self, file_id: str) -> FileRef:
        return self._file_row(self._file_db_row(file_id))

    def list_files(self) -> list[FileRef]:
        return [self._file_row(r) for r in self._q("SELECT * FROM files ORDER BY created_at")]

    def _plain_copy(self, blob: Path, name: str) -> Path:
        """Decrypt ``blob`` into the per-launch cache and return that path."""
        dest = self.plain_dir / name
        if dest.exists():
            return dest
        self.plain_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.plain_dir.parent, 0o700)
        fd, tmp_name = tempfile.mkstemp(dir=self.plain_dir)
        try:
            with os.fdopen(fd, "wb") as out, open(blob, "rb") as src:
                for block in self._cipher.decrypt_stream(src):
                    out.write(block)
            os.chmod(tmp_name, 0o400)
            os.replace(tmp_name, dest)
        finally:
            Path(tmp_name).unlink(missing_ok=True)
        return dest

    def file_path(self, file_id: str) -> Path:
        row = self._file_db_row(file_id)
        blob = self._blob_path(row["sha256"])
        if not blob.exists():
            raise NotFound("That document's file is missing from the vault.")
        if self._cipher is None:
            return blob
        suffix = Path(row["original_name"] or "").suffix.lower()[:10]
        return self._plain_copy(blob, f"{file_id}{suffix}")

    def iter_file(self, file_id: str) -> Iterator[bytes]:
        """The original's bytes, decrypted on the fly (for serving without a plain copy)."""
        row = self._file_db_row(file_id)
        blob = self._blob_path(row["sha256"])
        if not blob.exists():
            raise NotFound("That document's file is missing from the vault.")
        return self._iter_blob(blob)

    def read_file(self, file_id: str) -> bytes:
        return b"".join(self.iter_file(file_id))

    def _iter_blob(self, blob: Path) -> Iterator[bytes]:
        with open(blob, "rb") as f:
            if self._cipher is None:
                while block := f.read(CHUNK):
                    yield block
            else:
                yield from self._cipher.decrypt_stream(f)

    def file_text(self, file_id: str) -> str | None:
        return self._file_db_row(file_id)["text"]

    def set_file_text(self, file_id: str, text: str) -> None:
        with self._tx() as conn:
            if conn.execute("SELECT 1 FROM files WHERE id = ?", (file_id,)).fetchone() is None:
                raise NotFound("That document is not in MEDIKA.")
            conn.execute("UPDATE files SET text = ? WHERE id = ?", (text, file_id))
            for r in conn.execute("SELECT rowid FROM records WHERE file_id = ?", (file_id,)).fetchall():
                self._index(conn, r["rowid"])

    def _preview_blob(self, file_id: str) -> Path:
        return self.previews_dir / f"{file_id}.png"

    def set_file_preview(self, file_id: str, png: bytes) -> None:
        self._file_db_row(file_id)
        dest = self._preview_blob(file_id)
        fd, tmp_name = tempfile.mkstemp(dir=self.previews_dir)
        try:
            with os.fdopen(fd, "wb") as out:
                if self._cipher is not None:
                    self._cipher.encrypt_stream(iter([png]), out)
                else:
                    out.write(png)
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, dest)
        finally:
            Path(tmp_name).unlink(missing_ok=True)
        (self.plain_dir / f"{file_id}.preview.png").unlink(missing_ok=True)
        with self._tx() as conn:
            conn.execute(
                "UPDATE files SET preview_path = ? WHERE id = ?",
                (f"previews/{file_id}.png", file_id),
            )

    def preview_path(self, file_id: str) -> Path | None:
        row = self._file_db_row(file_id)
        if not row["preview_path"]:
            return None
        blob = self._preview_blob(file_id)
        if not blob.exists():
            return None
        if self._cipher is None:
            return blob
        return self._plain_copy(blob, f"{file_id}.preview.png")

    def iter_preview(self, file_id: str) -> Iterator[bytes] | None:
        row = self._file_db_row(file_id)
        blob = self._preview_blob(file_id)
        if not row["preview_path"] or not blob.exists():
            return None
        return self._iter_blob(blob)

    def _remove_file_blobs(self, file_id_or_sha: str, sha: str | None = None) -> None:
        if sha:
            # A simultaneous re-import can claim the same content after
            # the old file row was removed but before its cleanup ran.
            with self._tx() as conn:
                if not conn.execute("SELECT 1 FROM files WHERE sha256 = ?", (sha,)).fetchone():
                    self._blob_path(sha).unlink(missing_ok=True)
        self._preview_blob(file_id_or_sha).unlink(missing_ok=True)
        for p in self.plain_dir.glob(f"{file_id_or_sha}*") if self.plain_dir.exists() else ():
            p.unlink(missing_ok=True)

    def seal_plain_files(self) -> int:
        """Encrypt originals and previews left plain (a vault made before encryption)."""
        if self._cipher is None:
            return 0
        from medika.db.crypto import FILE_MAGIC

        sealed = 0
        for row in self._q("SELECT id, sha256 FROM files"):
            plain_blob = self.files_dir / row["sha256"][:2] / row["sha256"]
            target = self._blob_path(row["sha256"])
            if plain_blob.exists() and plain_blob != target:
                self._seal_into(plain_blob, target)
                plain_blob.unlink()
                sealed += 1
            preview = self._preview_blob(row["id"])
            if preview.exists():
                with open(preview, "rb") as f:
                    is_sealed = f.read(len(FILE_MAGIC)) == FILE_MAGIC
                if not is_sealed:
                    self._seal_into(preview, preview)
                    sealed += 1
        return sealed

    def _seal_into(self, src: Path, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp_name = tempfile.mkstemp(dir=dest.parent)
        try:
            with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
                self._cipher.encrypt_stream(iter(lambda: f.read(CHUNK), b""), out)
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, dest)
        finally:
            Path(tmp_name).unlink(missing_ok=True)

    def delete_file(self, file_id: str) -> None:
        """Remove a stored original that nothing refers to any more."""
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
            if row is None:
                raise NotFound("That document is not in MEDIKA.")
            if self._file_in_use(conn, file_id):
                raise Conflict("That document is still used by a record.")
            conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
        self._remove_file_blobs(file_id, row["sha256"])

    # ------------------------------------------------------------ records

    def _record_row(self, row: Any) -> Record:
        data = {c: row[c] for c in RECORD_COLS}
        data["detail"] = _loads(data.pop("detail_json"), {})
        data["reviewed"] = bool(data["reviewed"])
        data["held"] = bool(data["held"])
        if data["kind"] in ("lab", "vital"):
            data["display_name"], data["display_unit"] = labcatalog.display(
                data["title"], data["code"], data["unit"], kind=data["kind"])
            if data["value_num"] is not None:
                sex, birth = self._who(data["member_id"])
                age = age_at(birth, data["occurred_at"] or data["created_at"])
                data["flag"] = _noted_flag(
                    data["flag"], data["value_num"], data["ref_low"], data["ref_high"],
                    title=data["title"], code=data["code"], unit=data["unit"], kind=data["kind"],
                    sex=sex, age=age, ref_text=data["ref_text"],
                )[0]
        return Record(**data)

    def _who(self, member_id: str) -> tuple[str | None, str | None]:
        """Sex and birth date of a member for flags and notes, cached (cleared on member
        edits). Ages are taken on each result's own date (``age_at``)."""
        hit = self._who_cache.get(member_id)
        if hit is None:
            row = self._one("SELECT sex, birth_date FROM members WHERE id = ?", (member_id,))
            hit = (row["sex"], row["birth_date"]) if row else (None, None)
            self._who_cache[member_id] = hit
        return hit

    def _fts_values(self, conn: Any, row: Any) -> tuple[str, str, str, str]:
        body_parts: list[str] = []
        if row["search_text"]:
            body_parts.append(row["search_text"])
        detail = _loads(row["detail_json"], {})
        if detail:
            body_parts.append(" ".join(_flatten_text(detail)))
        for extra in (row["provider"], row["code"], row["ref_text"], row["unit"]):
            if extra:
                body_parts.append(str(extra))
        lab = labcatalog.lookup(title=row["title"], code=row["code"], unit=row["unit"]) if row["kind"] in ("lab", "vital") else None
        if lab is not None:
            body_parts.append(" ".join((lab.name, *lab.synonyms)))
        if row["file_id"]:
            f = conn.execute("SELECT text FROM files WHERE id = ?", (row["file_id"],)).fetchone()
            if f and f["text"]:
                body_parts.append(f["text"][:FTS_FILE_TEXT_LIMIT])
        values = " ".join(filter(None, [row["value_text"], *_searchable_numbers(row, lab)]))
        return (row["title"] or "", row["summary"] or "", values, "\n".join(body_parts))

    def _index(self, conn: Any, rowid: int) -> None:
        conn.execute("DELETE FROM records_fts WHERE rowid = ?", (rowid,))
        row = conn.execute("SELECT * FROM records WHERE rowid = ?", (rowid,)).fetchone()
        if row is None:
            return
        conn.execute(
            "INSERT INTO records_fts(rowid, title, summary, value_text, body) VALUES (?, ?, ?, ?, ?)",
            (rowid, *self._fts_values(conn, row)),
        )

    def rebuild_search_index(self) -> int:
        """Re-create the full-text index from the records table (after VACUUM or restore)."""
        with self._tx() as conn:
            conn.execute("DELETE FROM records_fts")
            rowids = [r[0] for r in conn.execute("SELECT rowid FROM records").fetchall()]
            for rowid in rowids:
                self._index(conn, rowid)
        return len(rowids)

    def _dedupe_key(self, rec: RecordIn) -> str:
        basis = json.dumps(
            [rec.kind, rec.title.strip().casefold(), rec.occurred_at, rec.value_num,
             rec.value_text, rec.unit, rec.source, rec.code],
            separators=(",", ":"),
        )
        return "auto:" + hashlib.sha256(basis.encode()).hexdigest()[:32]

    def _sex_birth(self, conn: Any, member_id: str) -> tuple[str | None, str | None]:
        row = conn.execute("SELECT sex, birth_date FROM members WHERE id = ?", (member_id,)).fetchone()
        if row is None:
            return None, None
        return row["sex"], row["birth_date"]

    def _upsert(
        self, conn: Any, rec: RecordIn, members: dict[str, tuple[str | None, str | None]]
    ) -> UpsertResult:
        if rec.member_id not in members:
            self._require_member(conn, rec.member_id)
            members[rec.member_id] = self._sex_birth(conn, rec.member_id)
        sex, birth = members[rec.member_id]
        age = age_at(birth, rec.occurred_at)
        if rec.file_id and conn.execute("SELECT 1 FROM files WHERE id = ?", (rec.file_id,)).fetchone() is None:
            raise NotFound("That document is not in MEDIKA.")
        if rec.import_id and conn.execute("SELECT 1 FROM imports WHERE id = ?", (rec.import_id,)).fetchone() is None:
            raise NotFound("That import is not in MEDIKA.")
        now = now_iso()
        data = rec.model_dump()
        data["dedupe_key"] = rec.dedupe_key or self._dedupe_key(rec)
        data["detail_json"] = _json(data.pop("detail") or None)
        data["reviewed"] = int(bool(data["reviewed"]))
        data["held"] = int(bool(data["held"]) and not data["reviewed"])
        if (
            not data["held"] and not data["reviewed"] and rec.import_id
            and rec.kind in _DOCUMENT_KINDS and self._import_in_review(conn, rec.import_id)
        ):
            data["held"] = 1  # the original of a file waiting for review waits with it
        if data["flag"] is None and labcatalog.series_key(rec.title, rec.code) == labcatalog.BP_KEY:
            sys_v, dia_v = _bp_values(rec.value_num, rec.value_text, rec.detail)
            data["flag"] = labcatalog.bp_flag(sys_v, dia_v) if age is None or age >= 18 else None
        if data["flag"] is None:
            data["flag"] = labcatalog.compute_flag(
                rec.value_num, rec.ref_low, rec.ref_high, title=rec.title, code=rec.code,
                unit=rec.unit, kind=rec.kind, sex=sex, age=age, ref_text=rec.ref_text,
            )
        # An unconfirmed read never rewrites what the person already has (QA pass 4): when it
        # matches a visible record and is held (or the record was confirmed or typed by
        # hand and the import is waiting for review), it becomes a held *proposal* beside
        # the record, which a review can apply ("Update it?") only when explicitly ticked.
        existing = conn.execute(
            "SELECT * FROM records WHERE member_id = ? AND dedupe_key = ?", (rec.member_id, data["dedupe_key"])
        ).fetchone()
        if existing is not None and not existing["held"] and not data["reviewed"]:
            protected = bool(existing["reviewed"]) or existing["source"] == "manual"
            in_review = bool(rec.import_id) and self._import_in_review(conn, rec.import_id)
            if data["held"] or (protected and in_review):
                changes = _differences(existing, data)
                if not changes:  # nothing new: the record stands as it is
                    return UpsertResult(record=self._record_row(existing), created=False)
                detail = _loads(data["detail_json"], {})
                detail.update(updates=existing["id"], changes=changes)
                # the importer's own wording wins ("MEDIKA already has Metformin as on hold…")
                detail.setdefault("review_reason", "This would change a record you already have.")
                data["detail_json"] = _json(detail)
                data["held"] = 1
                data["dedupe_key"] = f"{data['dedupe_key']}#update"  # one proposal per record
        new = new_id()
        data.update(id=new, created_at=now, updated_at=now)
        cols = [*RECORD_COLS, "search_text"]
        sets = ", ".join(
            f"{c} = CASE WHEN {_KEEP_EXISTING} THEN records.{c} ELSE excluded.{c} END"
            if c in _PROVENANCE
            # once visible (or confirmed), a record never goes back into review
            else "held = CASE WHEN records.held = 0 OR records.reviewed = 1 THEN 0 ELSE excluded.held END"
            if c == "held" else f"{c} = excluded.{c}"
            for c in _UPSERT_REPLACE
        )
        row = conn.execute(
            f"INSERT INTO records({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
            f"ON CONFLICT(member_id, dedupe_key) DO UPDATE SET {sets} "
            "RETURNING rowid, id",
            [data.get(c) for c in cols],
        ).fetchone()
        rowid, rid = row[0], row[1]
        self._index(conn, rowid)
        full = conn.execute("SELECT * FROM records WHERE rowid = ?", (rowid,)).fetchone()
        return UpsertResult(record=self._record_row(full), created=rid == new)

    def upsert_record(self, rec: RecordIn) -> UpsertResult:
        with self._tx() as conn:
            return self._upsert(conn, rec, {})

    def upsert_records(self, recs: Sequence[RecordIn]) -> UpsertSummary:
        created = updated = 0
        ids: list[str] = []
        created_ids: list[str] = []
        members: dict[str, tuple[str | None, str | None]] = {}
        with self._tx() as conn:
            for rec in recs:
                res = self._upsert(conn, rec, members)
                ids.append(res.record.id)
                if res.created:
                    created += 1
                    created_ids.append(res.record.id)
                else:
                    updated += 1
        return UpsertSummary(created=created, updated=updated, ids=ids, created_ids=created_ids)

    def get_record(self, record_id: str) -> Record:
        row = self._one("SELECT * FROM records WHERE id = ?", (record_id,))
        if row is None:
            raise NotFound("That record is not in MEDIKA.")
        self.check_access(row["member_id"])
        return self._record_row(row)

    def update_record(self, record_id: str, patch: RecordPatch) -> Record:
        changes = patch.model_dump(exclude_unset=True)
        for k in ("member_id", "kind", "title"):
            if k in changes and changes[k] is None:
                raise BadRequest(f"A record needs a {k.replace('_id', '')}.")
        if "title" in changes:
            changes["title"] = changes["title"].strip()
            if not changes["title"]:
                raise BadRequest("A record needs a title.")
        if "detail" in changes:
            changes["detail_json"] = _json(changes.pop("detail") or None)
        if "reviewed" in changes:
            changes["reviewed"] = int(bool(changes["reviewed"]))
            if changes["reviewed"]:
                changes["held"] = 0  # confirmed: shown everywhere
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()
            if row is None:
                raise NotFound("That record is not in MEDIKA.")
            if "member_id" in changes and changes["member_id"] != row["member_id"]:
                self._require_member(conn, changes["member_id"])
                clash = conn.execute(
                    "SELECT 1 FROM records WHERE member_id = ? AND dedupe_key = ? AND id != ?",
                    (changes["member_id"], row["dedupe_key"], record_id),
                ).fetchone()
                if clash:
                    raise Conflict("That person already has this record.")
            value_fields = {"value_num", "ref_low", "ref_high", "ref_text", "unit"}
            if "flag" not in changes and value_fields & changes.keys():
                merged = {k: row[k] for k in row.keys()} | changes
                sex, birth = self._sex_birth(conn, merged["member_id"])
                age = age_at(birth, merged["occurred_at"] or merged["created_at"])
                changes["flag"] = labcatalog.compute_flag(
                    merged["value_num"], merged["ref_low"], merged["ref_high"],
                    title=merged["title"], code=merged["code"], unit=merged["unit"],
                    kind=merged["kind"], sex=sex, age=age, ref_text=merged["ref_text"],
                )
            if changes:
                changes["updated_at"] = now_iso()
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE records SET {sets} WHERE id = ?", [*changes.values(), record_id])
                self._index(conn, self._rowid(conn, record_id))
        return self.get_record(record_id)

    def _rowid(self, conn: Any, record_id: str) -> int:
        return conn.execute("SELECT rowid FROM records WHERE id = ?", (record_id,)).fetchone()[0]

    def delete_record(self, record_id: str) -> None:
        """Delete one record; when it was the last thing using its document, the document
        and its preview go too."""
        with self._tx() as conn:
            row = conn.execute("SELECT rowid, file_id FROM records WHERE id = ?", (record_id,)).fetchone()
            if row is None:
                raise NotFound("That record is not in MEDIKA.")
            conn.execute("DELETE FROM records_fts WHERE rowid = ?", (row[0],))
            conn.execute("DELETE FROM records WHERE rowid = ?", (row[0],))
            gone = self._drop_orphan_files(conn, [row["file_id"]] if row["file_id"] else [])
        for fid, sha in gone:
            self._remove_file_blobs(fid, sha)

    def _drop_orphan_files(self, conn: Any, file_ids: Sequence[str], *,
                           keep_imports: bool = False) -> list[tuple[str, str]]:
        """Delete files no record, photo or message uses any more (inside a transaction).
        A finished import keeps its card but loses the link; a file an import is still
        reading is kept. Removing a chat or replacing a profile photo must never
        remove an import, even a finished one. Returns (id, sha256) for blob removal."""
        gone: list[tuple[str, str]] = []
        for fid in dict.fromkeys(file_ids):
            f = conn.execute("SELECT sha256 FROM files WHERE id = ?", (fid,)).fetchone()
            if f is None:
                continue
            in_use = (
                conn.execute("SELECT 1 FROM records WHERE file_id = ? LIMIT 1", (fid,)).fetchone()
                or conn.execute("SELECT 1 FROM members WHERE photo_file_id = ? LIMIT 1", (fid,)).fetchone()
                or conn.execute("SELECT 1 FROM messages WHERE attachments_json LIKE ? LIMIT 1",
                                (f'%"{fid}"%',)).fetchone()
                or conn.execute(
                    "SELECT 1 FROM imports WHERE file_id = ? AND (? OR status IN ('queued', 'reading', 'needs_review')) "
                    "LIMIT 1", (fid, keep_imports)).fetchone()
            )
            if in_use:
                continue
            conn.execute("UPDATE imports SET file_id = NULL WHERE file_id = ?", (fid,))
            conn.execute("DELETE FROM files WHERE id = ?", (fid,))
            gone.append((fid, f["sha256"]))
        return gone

    def _hidden_members(self) -> list[str]:
        """Locked members not unlocked this launch: left out of whole-family reads (L5)."""
        locked = [r[0] for r in self._q("SELECT member_id FROM member_locks")]
        return [m for m in locked if not self._profiles.contains(m)]

    def list_records(self, query: RecordQuery) -> RecordPage:
        where: list[str] = []
        params: list[Any] = []
        if query.member_id:
            self.check_access(query.member_id)
            where.append("r.member_id = ?")
            params.append(query.member_id)
        else:
            hidden = self._hidden_members()
            if hidden:
                where.append(f"r.member_id NOT IN ({','.join('?' * len(hidden))})")
                params.extend(hidden)
            where.append("r.member_id IN (SELECT id FROM members WHERE archived_at IS NULL)")
        if query.kinds:
            where.append(f"r.kind IN ({','.join('?' * len(query.kinds))})")
            params.extend(query.kinds)
        if query.from_:
            where.append("r.occurred_at >= ?")
            params.append(query.from_)
        if query.to:
            where.append("r.occurred_at <= ?")
            params.append(_to_bound(query.to))
        if query.status:
            where.append("r.status = ?")
            params.append(query.status)
        if query.import_id:
            where.append("r.import_id = ?")
            params.append(query.import_id)
        if query.reviewed is not None:
            where.append("r.reviewed = ?")
            params.append(int(query.reviewed))
        if query.held is True:
            where.append("r.held = 1")
        elif query.held is False or not query.import_id:
            where.append("r.held = 0")  # waiting for review: only in that import's list
        if query.q and query.q.strip():
            match = fts_query(query.q)
            if match is None:
                return RecordPage(items=[], next_cursor=None)
            where.append("r.rowid IN (SELECT rowid FROM records_fts WHERE records_fts MATCH ?)")
            params.append(match)
        if query.cursor:
            try:
                sort_key, last_id = json.loads(base64.urlsafe_b64decode(query.cursor.encode()))
            except (ValueError, TypeError) as exc:
                raise BadRequest("That page link is no longer valid.") from exc
            where.append("(COALESCE(r.occurred_at, '') < ? OR (COALESCE(r.occurred_at, '') = ? AND r.id < ?))")
            params.extend([sort_key, sort_key, last_id])
        sql = "SELECT r.* FROM records r"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY COALESCE(r.occurred_at, '') DESC, r.id DESC LIMIT ?"
        params.append(query.limit + 1)
        rows = self._q(sql, params)
        items = [self._record_row(r) for r in rows[: query.limit]]
        cursor = None
        if len(rows) > query.limit:
            last = items[-1]
            cursor = base64.urlsafe_b64encode(
                json.dumps([last.occurred_at or "", last.id]).encode()
            ).decode()
        return RecordPage(items=items, next_cursor=cursor)

    def records_for_file(self, file_id: str, *, member_id: str | None = None) -> list[Record]:
        """Every record that uses a stored document, held or not (for importers: re-imports
        and the model's carry-over). Not for showing to people."""
        sql, params = "SELECT * FROM records WHERE file_id = ?", [file_id]
        if member_id:
            sql += " AND member_id = ?"
            params.append(member_id)
        return [self._record_row(r) for r in self._q(sql + " ORDER BY created_at, id", params)]

    def member_records(self, member_id: str) -> list[Record]:
        """Every record of one person, oldest first (exports)."""
        self.get_member(member_id)
        self.check_access(member_id)
        rows = self._q(
            "SELECT * FROM records WHERE member_id = ? AND held = 0 "
            "ORDER BY COALESCE(occurred_at, created_at), id",
            (member_id,),
        )
        return [self._record_row(r) for r in rows]

    def fhir_bundle(self, member_id: str) -> dict[str, Any]:
        from medika.db.fhir import member_bundle

        records = self.member_records(member_id)
        return member_bundle(self.get_member(member_id), records)

    def search_records(
        self,
        text: str,
        *,
        member_id: str | None = None,
        kinds: Sequence[RecordKind] | None = None,
        limit: int = 20,
    ) -> list[Record]:
        match = fts_query(text or "")
        if match is None:
            return []
        where = ["records_fts MATCH ?", "r.held = 0"]
        params: list[Any] = [match]
        if member_id:
            self.check_access(member_id)
            where.append("r.member_id = ?")
            params.append(member_id)
        else:
            hidden = self._hidden_members()
            if hidden:
                where.append(f"r.member_id NOT IN ({','.join('?' * len(hidden))})")
                params.extend(hidden)
            where.append("r.member_id IN (SELECT id FROM members WHERE archived_at IS NULL)")
        if kinds:
            where.append(f"r.kind IN ({','.join('?' * len(kinds))})")
            params.extend(kinds)
        params.append(max(1, min(limit, 500)))
        rows = self._q(
            "SELECT r.* FROM records_fts JOIN records r ON r.rowid = records_fts.rowid "
            f"WHERE {' AND '.join(where)} "
            "ORDER BY bm25(records_fts, 10.0, 3.0, 2.0, 1.0), COALESCE(r.occurred_at, '') DESC "
            "LIMIT ?",
            params,
        )
        return [self._record_row(r) for r in rows]

    # ------------------------------------------------------------ series, timeline, overview

    def lab_series(
        self,
        member_id: str,
        *,
        key: str | None = None,
        kinds: Sequence[RecordKind] = ("lab",),
        file_id: str | None = None,
    ) -> list[LabSeries]:
        member = self.get_member(member_id)
        kinds = list(kinds) or ["lab"]
        self.check_access(member_id)
        if file_id is not None:
            self.check_file_access(file_id)
            if kinds != ["lab"]:
                raise BadRequest("Choose lab results to read a report.")
        rows = self._q(
            f"SELECT * FROM records WHERE member_id = ? AND kind IN ({','.join('?' * len(kinds))}) "
            "AND held = 0 AND (value_num IS NOT NULL OR COALESCE(TRIM(value_text), '') != '') "
            "ORDER BY COALESCE(occurred_at, created_at), id",
            [member_id, *kinds],
        )
        bp, rows = _blood_pressure(rows, birth=member.birth_date)
        prefer = self.get_settings().units
        groups: dict[str, list[Any]] = defaultdict(list)
        for r in rows:
            if r["value_num"] is not None or (r["value_text"] or "").strip():  # words count too
                groups[labcatalog.series_key(r["title"], r["code"], r["unit"])].append(r)
        out: list[LabSeries] = [bp] if bp is not None and (key is None or key == bp.key) else []
        for base_key, members in groups.items():
            if file_id is not None and not any(r["file_id"] == file_id for r in members):
                continue
            for series in _build_series(base_key, members, sex=member.sex, birth=member.birth_date,
                                        prefer=prefer, file_id=file_id):
                if key is not None and series.key != key:
                    continue
                if file_id is not None and not any(p.location for p in series.points):
                    continue
                out.append(series)
        out.sort(key=lambda s: (s.latest.date, s.title), reverse=True)
        return out

    def timeline(
        self,
        member_id: str,
        *,
        from_: str | None = None,
        to: str | None = None,
        kinds: Sequence[RecordKind] | None = None,
    ) -> list[TimelineMonth]:
        self.get_member(member_id)
        self.check_access(member_id)
        where = ["member_id = ?", "held = 0"]
        params: list[Any] = [member_id]
        if kinds:
            where.append(f"kind IN ({','.join('?' * len(kinds))})")
            params.extend(kinds)
        if from_:
            where.append("COALESCE(occurred_at, created_at) >= ?")
            params.append(from_)
        if to:
            where.append("COALESCE(occurred_at, created_at) <= ?")
            params.append(_to_bound(to))
        rows = self._q(
            f"SELECT * FROM records WHERE {' AND '.join(where)} "
            "ORDER BY COALESCE(occurred_at, created_at) DESC, id DESC",
            params,
        )
        months: dict[str, list[Record]] = {}
        for r in rows:
            month = (r["occurred_at"] or r["created_at"])[:7]
            months.setdefault(month, []).append(self._record_row(r))
        return [TimelineMonth(month=m, items=items) for m, items in months.items()]

    def overview(self, member_id: str) -> Overview:
        member = self.get_member(member_id)
        self.check_access(member_id)
        age, months = age_on(member.birth_date)

        def recs(sql: str, params: Sequence[Any] = ()) -> list[Record]:
            return [
                self._record_row(r)
                for r in self._q(f"SELECT * FROM records WHERE member_id = ? AND held = 0 AND {sql}",
                                 [member_id, *params])
            ]

        newest = "ORDER BY COALESCE(occurred_at, created_at) DESC, id DESC"
        conditions = recs(f"kind = 'condition' AND COALESCE(status, 'active') NOT IN ('resolved', 'stopped', 'completed') {newest}")
        medications = recs(f"kind = 'medication' AND status = 'active' {newest}")
        allergies = recs(f"kind = 'allergy' AND COALESCE(status, 'active') NOT IN ('resolved', 'stopped') {newest}")
        recent_labs = recs(f"kind = 'lab' {newest} LIMIT 10")
        immunizations = recs(f"kind = 'immunization' {newest}")
        vitals: dict[str, Record] = {}
        for r in recs(f"kind = 'vital' {newest}"):
            vitals.setdefault(r.title, r)
        counts = {
            r["kind"]: r["n"]
            for r in self._q(
                "SELECT kind, count(*) AS n FROM records WHERE member_id = ? AND held = 0 GROUP BY kind",
                (member_id,)
            )
        }
        today = date.today().isoformat()
        visit_row = self._one(
            "SELECT * FROM visits WHERE member_id = ? AND visit_date >= ? "
            "ORDER BY visit_date, created_at LIMIT 1",
            (member_id, today),
        )
        return Overview(
            member=member, age=age, age_months=months, conditions=_dedupe_titles(conditions),
            medications=_dedupe_titles(medications), allergies=_dedupe_titles(allergies),
            recent_labs=recent_labs, vitals=vitals, immunizations=immunizations,
            upcoming_visit=self._visit_row(visit_row) if visit_row else None, counts=counts,
        )

    # ------------------------------------------------------------ imports

    def _import_row(self, row: Any) -> Import:
        return Import(
            id=row["id"], member_id=row["member_id"], source=row["source"], label=row["label"],
            status=row["status"], progress=row["progress"] or 0.0, message=row["message"],
            counts=_loads(row["counts_json"], {}), file_id=row["file_id"],
            needs=row["needs"], patient=_loads(row["patient_json"], None),
            suggested_member_id=row["suggested_member_id"], origin=row["origin"],
            already_had=_loads(row["already_had_json"], {}), batch_id=row["batch_id"],
            matched_ids=_loads(row["matched_json"], []),
            created_at=row["created_at"], finished_at=row["finished_at"],
        )

    def manual_labs(self, member_id: str, readings: Sequence[RecordIn], *, confirm: bool) -> list[bool]:
        """Match the other importers' keys without replacing a report or hand correction."""
        with self._tx() as conn:
            self._require_member(conn, member_id)
            self.check_access(member_id)
            seen: set[str] = set()
            duplicates = []
            members = {}
            for r in readings:
                if (r.member_id != member_id or r.source != "manual" or r.kind != "lab"
                        or r.import_id or r.file_id or not r.dedupe_key or not r.reviewed or r.held):
                    raise BadRequest("Check these lab results before saving.")
                repeated = r.dedupe_key in seen or conn.execute(
                    "SELECT 1 FROM records WHERE member_id = ? AND dedupe_key = ?",
                    (member_id, r.dedupe_key),
                ).fetchone() is not None
                duplicates.append(repeated)
                seen.add(r.dedupe_key)
                if confirm and not repeated:
                    self._upsert(conn, r, members)
            self.check_access(member_id)
            return duplicates

    def import_iphone(self, member_id: str, readings: Sequence[RecordIn]) -> Import:
        """Nothing lands before confirmation. A repeat never rewrites reviewed results."""
        with self._tx() as conn:
            self._require_member(conn, member_id)
            self.check_access(member_id)
            row = self.create_import(ImportCreate(
                source="apple_health", member_id=member_id, label="Apple Health from iPhone"))
            added, existing = Counter(), Counter()
            changed = 0
            members = {}
            for r in readings:
                if (r.member_id != member_id or r.source != "apple_health" or r.kind not in ("lab", "vital")
                        or r.import_id or r.file_id or not r.dedupe_key):
                    raise BadRequest("These readings cannot be added to this profile.")
                prior = conn.execute(
                    "SELECT source, reviewed, held, value_num, detail_json FROM records "
                    "WHERE member_id = ? AND dedupe_key = ?", (member_id, r.dedupe_key),
                ).fetchone()
                kind = "labs" if r.kind == "lab" else "vitals"
                if prior is not None:
                    # Update partial daily totals from an earlier phone transfer.
                    # Never replace a hand correction, held row, document or ZIP import.
                    if (not r.detail.get("daily") or prior["reviewed"] or prior["held"]
                            or prior["source"] != "apple_health" or prior["value_num"] == r.value_num
                            or _loads(prior["detail_json"], {}).get("source") != "MEDIKA for iPhone"):
                        existing[kind] += 1
                        continue
                    changed += 1
                else:
                    added[kind] += 1
                self._upsert(conn, r.model_copy(update={"import_id": row.id}), members)
            self.check_access(member_id)
            n = sum(added.values())
            message = [f"Added {n:,} new reading{'s' if n != 1 else ''}."]
            if changed:
                message.append(f"Updated {changed:,} daily measurement{'s' if changed != 1 else ''}.")
            if existing:
                message.append(f"Already in MEDIKA: {sum(existing.values()):,}.")
            return self.update_import(row.id, ImportUpdate(
                status="done", progress=1, finished_at=now_iso(), message=" ".join(message),
                counts=dict(added), already_had=dict(existing),
            ))

    def create_import(self, data: ImportCreate) -> Import:
        iid = new_id()
        with self._tx() as conn:
            if data.member_id:
                self._require_member(conn, data.member_id)
            if data.file_id and conn.execute("SELECT 1 FROM files WHERE id = ?", (data.file_id,)).fetchone() is None:
                raise NotFound("That document is not in MEDIKA.")
            conn.execute(
                "INSERT INTO imports(id, member_id, source, label, status, progress, file_id, origin, "
                "batch_id, created_at) VALUES (?, ?, ?, ?, 'queued', 0, ?, ?, ?, ?)",
                (iid, data.member_id, data.source, data.label, data.file_id,
                 (data.origin or "").strip() or None, data.batch_id, now_iso()),
            )
        return self.get_import(iid)

    def get_import(self, import_id: str) -> Import:
        row = self._one("SELECT * FROM imports WHERE id = ?", (import_id,))
        if row is None:
            raise NotFound("That import is not in MEDIKA.")
        return self._import_row(row)

    def list_imports(
        self, *, limit: int = 50, statuses: Sequence[ImportStatus] | None = None
    ) -> list[Import]:
        sql, params = "SELECT * FROM imports", []
        if statuses:
            sql += f" WHERE status IN ({','.join('?' * len(statuses))})"
            params.extend(statuses)
        rows = self._q(sql + " ORDER BY created_at DESC, id DESC LIMIT ?", [*params, max(1, limit)])
        return [self._import_row(r) for r in rows]

    def update_import(self, import_id: str, update: ImportUpdate) -> Import:
        changes = update.model_dump(exclude_unset=True)
        discard = changes.pop("discard_file", False)
        if discard and changes.get("status") != "failed":
            raise BadRequest("A file can be discarded only when an import fails.")
        gone = []
        if "counts" in changes:
            changes["counts_json"] = _json(changes.pop("counts") or {})
        if "patient" in changes:
            changes["patient_json"] = _json(changes.pop("patient"))
        if "already_had" in changes:
            changes["already_had_json"] = _json(changes.pop("already_had") or {})
        if "matched_ids" in changes:
            ids = list(dict.fromkeys(i for i in (changes.pop("matched_ids") or []) if i))
            changes["matched_json"] = _json(ids) if ids else None
        if changes.get("status") is None:
            changes.pop("status", None)
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM imports WHERE id = ?", (import_id,)).fetchone()
            if row is None:
                raise NotFound("That import is not in MEDIKA.")
            for k in ("member_id", "suggested_member_id"):
                if changes.get(k):
                    self._require_member(conn, changes[k])
            if (
                changes.get("member_id") and "needs" not in changes and row["needs"] == "member"
            ):
                changes["needs"] = None  # the person said who it is about
            if (
                changes.get("status") in ("done", "failed", "needs_review")
                and "finished_at" not in changes and not row["finished_at"]
            ):
                changes["finished_at"] = now_iso()
            if discard:
                changes.update(file_id=None, patient_json=None, suggested_member_id=None)
            if changes.get("status") == "done" and "progress" not in changes:
                changes["progress"] = 1.0
            if changes:
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE imports SET {sets} WHERE id = ?", [*changes.values(), import_id])
            # The import's own document (and scans) wait with its results while it needs a
            # review, and come back when the review is over.
            was_in_review = row["needs"] == "review" or row["status"] == "needs_review"
            if self._import_in_review(conn, import_id):
                self._set_document_hold(conn, import_id, True)
            elif was_in_review or changes.get("status") == "done":
                self._set_document_hold(conn, import_id, False)
            if discard and row["file_id"]:
                gone = self._drop_orphan_files(conn, [row["file_id"]], keep_imports=True)
        for fid, sha in gone:
            self._remove_file_blobs(fid, sha)
        return self.get_import(import_id)

    def review_import(self, import_id: str, review: ReviewRequest) -> Import:
        with self._tx() as conn:
            imp = conn.execute("SELECT * FROM imports WHERE id = ?", (import_id,)).fetchone()
            if imp is None:
                raise NotFound("That import is not in MEDIKA.")
            if review.member_id:
                self._require_member(conn, review.member_id)
            for rid in {*review.accept, *review.reject}:
                r = conn.execute("SELECT import_id FROM records WHERE id = ?", (rid,)).fetchone()
                if r is None or r["import_id"] != import_id:
                    raise NotFound("One of those records is not part of this import.")
            for rid in review.reject:
                r = conn.execute("SELECT rowid, kind FROM records WHERE id = ?", (rid,)).fetchone()
                if r["kind"] in _DOCUMENT_KINDS:
                    continue  # leaving out what was read never deletes the original itself
                conn.execute("DELETE FROM records_fts WHERE rowid = ?", (r["rowid"],))
                conn.execute("DELETE FROM records WHERE rowid = ?", (r["rowid"],))
            now = now_iso()
            checked = set(review.checked)
            for rid in review.accept:
                if rid in review.reject:
                    continue
                if self._apply_proposal(conn, rid, ticked=rid in checked, now=now):
                    continue  # a proposed change: applied (or left waiting if not ticked)
                row = conn.execute("SELECT rowid, member_id, dedupe_key FROM records WHERE id = ?", (rid,)).fetchone()
                target = review.member_id or row["member_id"]
                if target != row["member_id"]:
                    clash = conn.execute(
                        "SELECT rowid FROM records WHERE member_id = ? AND dedupe_key = ? AND id != ?",
                        (target, row["dedupe_key"], rid),
                    ).fetchone()
                    if clash:  # the person already has it: keep theirs, drop this copy
                        conn.execute("DELETE FROM records_fts WHERE rowid = ?", (row["rowid"],))
                        conn.execute("DELETE FROM records WHERE rowid = ?", (row["rowid"],))
                        continue
                conn.execute(
                    "UPDATE records SET reviewed = 1, held = 0, member_id = ?, updated_at = ? WHERE id = ?",
                    (target, now, rid),
                )
            if review.member_id:
                conn.execute("UPDATE imports SET member_id = ? WHERE id = ?", (review.member_id, import_id))
            if review.treat_as:
                # "Keep just the picture" / "keep it as an image": exactly one visible record
                # of that kind with the file attached, and nothing that was read from it.
                owner = review.member_id or imp["member_id"]
                if not owner or not imp["file_id"]:
                    raise BadRequest("Please choose who this belongs to first.")
                for r in conn.execute(
                    "SELECT rowid FROM records WHERE import_id = ? AND reviewed = 0 AND held = 1 "
                    f"AND kind NOT IN ({','.join('?' * len(_DOCUMENT_KINDS))})",
                    (import_id, *_DOCUMENT_KINDS),
                ).fetchall():  # never confirmed: they go
                    conn.execute("DELETE FROM records_fts WHERE rowid = ?", (r["rowid"],))
                    conn.execute("DELETE FROM records WHERE rowid = ?", (r["rowid"],))
                originals = conn.execute(
                    f"SELECT rowid FROM records WHERE file_id = ? AND member_id = ? "
                    f"AND kind IN ({','.join('?' * len(_DOCUMENT_KINDS))}) ORDER BY created_at, rowid",
                    (imp["file_id"], owner, *_DOCUMENT_KINDS),
                ).fetchall()
                if originals:  # turn the existing original into the chosen kind, keep one
                    keep = originals[0]["rowid"]
                    conn.execute(
                        "UPDATE records SET kind = ?, held = 0, reviewed = 1, updated_at = ? WHERE rowid = ?",
                        (review.treat_as, now, keep),
                    )
                    self._index(conn, keep)
                    for extra in originals[1:]:
                        conn.execute("DELETE FROM records_fts WHERE rowid = ?", (extra["rowid"],))
                        conn.execute("DELETE FROM records WHERE rowid = ?", (extra["rowid"],))
                else:
                    f = conn.execute("SELECT * FROM files WHERE id = ?", (imp["file_id"],)).fetchone()
                    self._upsert(conn, RecordIn(
                        member_id=owner, kind=review.treat_as,
                        title=imp["label"] or (f["original_name"] if f else None) or "Document",
                        occurred_at=imp["created_at"][:10], source=imp["source"], import_id=import_id,
                        file_id=imp["file_id"], dedupe_key=f"file:{imp['file_id']}:{review.treat_as}",
                        confidence=1.0, reviewed=True,
                    ), {})
            pending = conn.execute(
                "SELECT count(*) FROM records WHERE import_id = ? AND reviewed = 0 "
                "AND (held = 1 OR COALESCE(confidence, 1) < 1) "
                "AND kind NOT IN ('document', 'imaging')",  # the original follows its review
                (import_id,),
            ).fetchone()[0]
            if imp["status"] == "needs_review" and pending == 0:
                conn.execute(
                    "UPDATE imports SET status = 'done', progress = 1, needs = NULL, "
                    "finished_at = COALESCE(finished_at, ?) WHERE id = ?",
                    (now, import_id),
                )
                self._set_document_hold(conn, import_id, False)
        return self.get_import(import_id)

    # ------------------------------------------------------------ imports as people see them

    def import_visible(self, imp: Import) -> bool:
        """False for a locked person's import (its label, counts and patient name are theirs)."""
        return not (imp.member_id and self.is_locked(imp.member_id))

    def _apply_proposal(self, conn: Any, rid: str, *, ticked: bool, now: str) -> bool:
        """If ``rid`` is a proposal to change an existing record: apply it when the person
        ticked it (the record keeps the old values in ``detail.history``), else leave it
        waiting. Returns False when ``rid`` is an ordinary record."""
        prop = conn.execute("SELECT rowid AS rid_, * FROM records WHERE id = ?", (rid,)).fetchone()
        pdetail = _loads(prop["detail_json"], {}) if prop else {}
        target_id = pdetail.get("updates")
        if not target_id:
            return False
        if not ticked:
            return True  # "Keep all" never applies a change to what the person has
        target = conn.execute("SELECT rowid AS rid_, * FROM records WHERE id = ?", (target_id,)).fetchone()
        changes = pdetail.get("changes") or {}
        clean = {k: v for k, v in pdetail.items() if k not in _PROPOSAL_KEYS}
        if target is None or target["member_id"] != prop["member_id"]:
            # the record went meanwhile, or the proposal was moved to someone else: it
            # becomes a record of its own and never patches another person's record
            conn.execute(
                "UPDATE records SET held = 0, reviewed = 1, detail_json = ?, updated_at = ? WHERE id = ?",
                (_json(clean) if clean else None, now, rid),
            )
            self._index(conn, prop["rid_"])
            return True
        sets: dict[str, Any] = {}
        for field_name in changes:
            if field_name.startswith("detail."):
                continue
            sets[field_name] = prop[field_name]
        tdetail = _loads(target["detail_json"], {})
        for field_name, (_old, new_value) in changes.items():
            if field_name.startswith("detail."):
                tdetail[field_name[7:]] = new_value
        tdetail.setdefault("history", []).append(
            {"at": now, "import_id": prop["import_id"], "source": prop["source"], "changes": changes}
        )
        sets.update(detail_json=_json(tdetail), flag=prop["flag"], updated_at=now, reviewed=1)
        conn.execute(
            f"UPDATE records SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?",
            [*sets.values(), target_id],
        )
        self._index(conn, target["rid_"])
        conn.execute("DELETE FROM records_fts WHERE rowid = ?", (prop["rid_"],))
        conn.execute("DELETE FROM records WHERE rowid = ?", (prop["rid_"],))
        return True

    @staticmethod
    def _import_in_review(conn: Any, import_id: str) -> bool:
        row = conn.execute("SELECT status, needs FROM imports WHERE id = ?", (import_id,)).fetchone()
        return row is not None and (row["needs"] == "review" or row["status"] == "needs_review")

    def _set_document_hold(self, conn: Any, import_id: str, held: bool) -> None:
        """Hold (or release) an import's document and imaging rows. The search index needs
        no change: every search filters on ``held``."""
        kinds = ",".join("?" * len(_DOCUMENT_KINDS))
        if held:
            conn.execute(
                f"UPDATE records SET held = 1 WHERE import_id = ? AND kind IN ({kinds}) AND reviewed = 0",
                (import_id, *_DOCUMENT_KINDS),
            )
        else:
            conn.execute(
                f"UPDATE records SET held = 0 WHERE import_id = ? AND kind IN ({kinds})",
                (import_id, *_DOCUMENT_KINDS),
            )

    def visible_imports(
        self, *, limit: int = 50, statuses: Sequence[ImportStatus] | None = None
    ) -> list[Import]:
        """``list_imports`` for the API: a locked person's imports are left out (L5)."""
        hidden = set(self._hidden_members())
        rows = self.list_imports(limit=limit + len(hidden) * 50 if hidden else limit, statuses=statuses)
        return [i for i in rows if i.member_id not in hidden][:limit]

    def get_import_checked(self, import_id: str) -> Import:
        """``get_import`` for the API: 423 for a locked person's import."""
        imp = self.get_import(import_id)
        if imp.member_id:
            self.check_access(imp.member_id)
        return imp

    def move_import(self, import_id: str, member_id: str) -> ImportMoveResult:
        """Give every record of an import (and the import) to another family member. A record
        the person already has (same dedupe key) is kept once. Reports what really moved:
        an import with no records of its own (a file that only repeated what MEDIKA had)
        moves nothing and stays where it was."""
        imp = self.get_import_checked(import_id)
        target = self.get_member(member_id)
        self.check_access(member_id)
        moved = dupes = 0
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT rowid, id, member_id, dedupe_key FROM records WHERE import_id = ?", (import_id,)
            ).fetchall()
            # A duplicate file made no rows of its own: what it stands for are the existing
            # records it matched (the same person's; never someone else's).
            own = {r["id"] for r in rows}
            matched = [i for i in imp.matched_ids if i not in own]
            if matched and imp.member_id:
                rows += conn.execute(
                    # never a record the person confirmed for this person
                    f"SELECT rowid, id, member_id, dedupe_key FROM records WHERE id IN "
                    f"({','.join('?' * len(matched))}) AND member_id = ? AND reviewed = 0",
                    (*matched, imp.member_id),
                ).fetchall()
            for r in rows:
                self.check_access(r["member_id"])
            for r in rows:
                if r["member_id"] == member_id:
                    continue
                clash = conn.execute(
                    "SELECT 1 FROM records WHERE member_id = ? AND dedupe_key = ? AND id != ?",
                    (member_id, r["dedupe_key"], r["id"]),
                ).fetchone()
                if clash:
                    conn.execute("DELETE FROM records_fts WHERE rowid = ?", (r["rowid"],))
                    conn.execute("DELETE FROM records WHERE rowid = ?", (r["rowid"],))
                    dupes += 1
                    continue
                conn.execute(
                    "UPDATE records SET member_id = ?, updated_at = ? WHERE rowid = ?",
                    (member_id, now_iso(), r["rowid"]),
                )
                moved += 1
            if rows:
                # The person said who it is for: the import's old hints go.
                conn.execute(
                    "UPDATE imports SET member_id = ?, message = ?, suggested_member_id = NULL, "
                    "patient_json = NULL, "
                    "needs = CASE WHEN needs = 'member' THEN NULL ELSE needs END WHERE id = ?",
                    (member_id, f"Moved to {target.name}.", imp.id),
                )
        self._who_cache.pop(member_id, None)
        name = target.name
        if not rows:
            owner = self._one("SELECT name FROM members WHERE id = ?", (imp.member_id,)) if imp.member_id else None
            message = ("Nothing to move. Everything in this file was already in MEDIKA"
                       + (f" for {owner['name']}." if owner else ".")
                       + " It added no records of its own.")
        elif moved == 0 and dupes == 0:
            message = f"These records are already {name}'s."
        else:
            n = f"{moved} record{'s' if moved != 1 else ''}"
            message = f"Moved {n} to {name}."
            if dupes:
                message += f" {dupes} {'were' if dupes != 1 else 'was'} already in {name}'s records."
        return ImportMoveResult(import_=self.get_import(import_id), moved=moved,
                                already_had=dupes, message=message)

    def delete_import(self, import_id: str, *, records: bool = True) -> None:
        """Remove an import. ``records=True`` also deletes every record it made, and the
        document and preview when nothing else uses them; ``False`` keeps the records."""
        self.get_import_checked(import_id)
        with self._tx() as conn:
            imp = conn.execute("SELECT * FROM imports WHERE id = ?", (import_id,)).fetchone()
            file_ids = [imp["file_id"]] if imp["file_id"] else []
            rows = conn.execute(
                "SELECT rowid, member_id, file_id FROM records WHERE import_id = ?", (import_id,)
            ).fetchall()
            for r in rows:
                self.check_access(r["member_id"])
            if records:
                for r in rows:
                    if r["file_id"]:
                        file_ids.append(r["file_id"])
                    conn.execute("DELETE FROM records_fts WHERE rowid = ?", (r["rowid"],))
                    conn.execute("DELETE FROM records WHERE rowid = ?", (r["rowid"],))
            else:
                conn.execute("UPDATE records SET import_id = NULL WHERE import_id = ?", (import_id,))
            conn.execute("UPDATE imports SET file_id = NULL WHERE id = ?", (import_id,))
            conn.execute("DELETE FROM imports WHERE id = ?", (import_id,))
            gone = self._drop_orphan_files(conn, file_ids)
        for fid, sha in gone:
            self._remove_file_blobs(fid, sha)

    def archived_members(self) -> list[Member]:
        return [m for m in self.list_members(include_archived=True) if m.archived_at]

    def conversation_owner(self, conversation_id: str) -> str | None:
        """Who a conversation is about (no lock check; NotFound when it does not exist)."""
        row = self._one("SELECT member_id FROM conversations WHERE id = ?", (conversation_id,))
        if row is None:
            raise NotFound("That conversation is not in MEDIKA.")
        return row["member_id"]

    # ------------------------------------------------------------ conversations

    def _conv_row(self, row: Any) -> Conversation:
        return Conversation(**{c: row[c] for c in CONV_COLS})

    def _message_row(self, row: Any) -> Message:
        import_ids = _loads(row["imports_json"], [])
        if import_ids:  # leave out imports deleted since (for example by a purge)
            found = {
                r[0] for r in self._q(
                    f"SELECT id FROM imports WHERE id IN ({','.join('?' * len(import_ids))})", import_ids
                )
            }
            import_ids = [i for i in import_ids if i in found]
        scope = _loads(row["scope_json"], None)
        return Message(
            import_ids=import_ids, scope_member_ids=scope,
            answered_for=scope[0] if row["role"] == "assistant" and scope and len(scope) == 1 else None,
            id=row["id"], conversation_id=row["conversation_id"], role=row["role"],
            content=row["content"], attachments=_loads(row["attachments_json"], []),
            emergency=_loads(row["emergency_json"], None), summary=_loads(row["summary_json"], None),
            sources=_loads(row["sources_json"], []), second_look=_loads(row["second_look_json"], None),
            model=row["model"], created_at=row["created_at"],
        )

    def create_conversation(self, data: ConversationCreate) -> Conversation:
        cid, now = new_id(), now_iso()
        with self._tx() as conn:
            if data.member_id:
                self._require_member(conn, data.member_id)
            conn.execute(
                "INSERT INTO conversations(id, member_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (cid, data.member_id, data.title, now, now),
            )
        return self._conv_row(self._one("SELECT * FROM conversations WHERE id = ?", (cid,)))

    def _private_conversations(self, conversation_id: str | None = None) -> set[str]:
        """No title, history, attachment or model context from a closed profile.

        Older messages did not record their scope. They may have switched
        people without citing records, so those chats wait for all unlocks.
        """
        hidden = self._hidden_members()
        if not hidden:
            return set()
        sql = (
            "SELECT c.id FROM conversations c WHERE (c.member_id IN (SELECT value FROM json_each(?)) "
            "OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id=c.id AND "
            "(m.scope_json IS NULL OR NOT json_valid(m.scope_json) OR EXISTS "
            "(SELECT 1 FROM json_each(m.scope_json) WHERE value IN (SELECT value FROM json_each(?))))))"
        )
        params = [_json(hidden), _json(hidden)]
        if conversation_id:
            sql += " AND c.id = ?"
            params.append(conversation_id)
        return {row[0] for row in self._q(sql, params)}

    def check_conversation_access(self, conversation_id: str) -> None:
        if self._private_conversations(conversation_id):
            raise MemberLocked("This conversation includes a locked profile. Unlock it in Family to continue.")

    def include_message_members(self, message_id: str, member_ids: Sequence[str]) -> None:
        """Extend the question's scope when an attachment changes who it is about."""
        if not member_ids:
            return
        with self._tx() as conn:
            row = conn.execute("SELECT scope_json FROM messages WHERE id = ?", (message_id,)).fetchone()
            if row is None:
                raise NotFound("That message is not in MEDIKA.")
            if row["scope_json"] is None:
                return
            previous = set(_loads(row["scope_json"], []))
            extra = set(member_ids) - previous
            if extra:
                for mid in extra:
                    self._require_member(conn, mid)
                conn.execute("UPDATE messages SET scope_json = ? WHERE id = ?",
                             (_json(sorted(previous | extra)), message_id))

    def get_conversation(self, conversation_id: str) -> ConversationDetail:
        row = self._one("SELECT * FROM conversations WHERE id = ?", (conversation_id,))
        if row is None:
            raise NotFound("That conversation is not in MEDIKA.")
        if row["member_id"]:
            self.check_access(row["member_id"])
        self.check_conversation_access(conversation_id)
        msgs = self._q(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at, rowid", (conversation_id,)
        )
        return ConversationDetail(conversation=self._conv_row(row), messages=[self._message_row(m) for m in msgs])

    def list_conversations(self, *, member_id: str | None = None) -> list[Conversation]:
        if member_id:
            self.check_access(member_id)
            rows = self._q(
                "SELECT * FROM conversations WHERE member_id = ? ORDER BY updated_at DESC, id DESC", (member_id,)
            )
        else:
            rows = self._q("SELECT * FROM conversations ORDER BY updated_at DESC, id DESC")
        private = self._private_conversations()
        return [self._conv_row(r) for r in rows if r["id"] not in private]

    def update_conversation(self, conversation_id: str, *, title: str | None = None) -> Conversation:
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                ((title or "").strip() or None, now_iso(), conversation_id),
            )
            if cur.rowcount == 0:
                raise NotFound("That conversation is not in MEDIKA.")
        return self._conv_row(self._one("SELECT * FROM conversations WHERE id = ?", (conversation_id,)))

    def delete_conversation(self, conversation_id: str) -> None:
        with self._tx() as conn:
            photos = [r[0] for r in conn.execute(
                "SELECT DISTINCT f.value FROM messages m, json_each(m.attachments_json) f "
                "WHERE m.conversation_id = ?", (conversation_id,))]
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            if cur.rowcount == 0:
                raise NotFound("That conversation is not in MEDIKA.")
            gone = self._drop_orphan_files(conn, photos, keep_imports=True)
        for fid, sha in gone:
            self._remove_file_blobs(fid, sha)

    def update_message(self, message_id: str, *, emergency: Emergency | None) -> Message:
        """Set (or clear) the emergency card on a saved message, e.g. one raised by the
        model check after the question was saved. Only ``emergency_json`` changes."""
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE messages SET emergency_json = ? WHERE id = ?", (_json(emergency), message_id)
            )
            if cur.rowcount == 0:
                raise NotFound("That message is not in MEDIKA.")
        return self._message_row(self._one("SELECT * FROM messages WHERE id = ?", (message_id,)))

    def is_fresh(self) -> bool:
        """Nothing of the family's here yet: no people, records, files or conversations."""
        return not any(
            self._one(f"SELECT 1 FROM {t} LIMIT 1")  # noqa: S608 (fixed names)
            for t in ("members", "records", "files", "conversations")
        )

    def valid_import_ids(self, ids: Sequence[str]) -> list[str]:
        """The ids that name an existing import the person may see (not a locked member's),
        in order, without duplicates. Anything else is dropped quietly."""
        out: list[str] = []
        for iid in dict.fromkeys(i for i in ids if isinstance(i, str) and i):
            row = self._one("SELECT member_id FROM imports WHERE id = ?", (iid,))
            if row is None or (row["member_id"] and self.is_locked(row["member_id"])):
                continue
            out.append(iid)
        return out

    def stage_message_imports(self, conversation_id: str, import_ids: Sequence[str]) -> list[str]:
        """Remember import ids for the next user message added to this conversation (the
        API stages them; the brain then saves the question). Returns the ids kept."""
        ids = self.valid_import_ids(import_ids)
        with self._staged_lock:
            if ids:
                self._staged_imports[conversation_id] = ids
            else:
                self._staged_imports.pop(conversation_id, None)
        return ids

    def clear_staged_imports(self, conversation_id: str) -> None:
        with self._staged_lock:
            self._staged_imports.pop(conversation_id, None)

    def add_message(self, msg: MessageIn) -> Message:
        mid, now = new_id(), now_iso()
        import_ids = self.valid_import_ids(msg.import_ids) if msg.import_ids else []
        if msg.role == "user":
            with self._staged_lock:
                staged = self._staged_imports.pop(msg.conversation_id, [])
            import_ids = list(dict.fromkeys([*import_ids, *staged]))
        with self._tx() as conn:
            conv = conn.execute("SELECT * FROM conversations WHERE id = ?", (msg.conversation_id,)).fetchone()
            if conv is None:
                raise NotFound("That conversation is not in MEDIKA.")
            scope = set(msg.scope_member_ids if msg.scope_member_ids is not None
                        else [conv["member_id"]] if conv["member_id"] else [])
            for profile_id in scope:
                self._require_member(conn, profile_id)
            # Preserve the real owner of each attachment and cited source,
            # even when a future move changes its attribution.
            for source in msg.sources:
                if source.record_id:
                    row = conn.execute("SELECT member_id FROM records WHERE id = ?", (source.record_id,)).fetchone()
                    if row and row[0]:
                        scope.add(row[0])
            for iid in import_ids:
                row = conn.execute("SELECT member_id FROM imports WHERE id = ?", (iid,)).fetchone()
                if row and row[0]:
                    scope.add(row[0])
            for fid in msg.attachments:
                scope.update(row[0] for row in conn.execute(
                    "SELECT member_id FROM records WHERE file_id = ? UNION SELECT member_id FROM imports "
                    "WHERE file_id = ? AND member_id IS NOT NULL", (fid, fid)))
            conn.execute(
                "INSERT INTO messages(id, conversation_id, role, content, attachments_json, emergency_json, "
                "summary_json, sources_json, second_look_json, model, imports_json, created_at, scope_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    mid, msg.conversation_id, msg.role, msg.content,
                    _json(msg.attachments) if msg.attachments else None, _json(msg.emergency),
                    _json(msg.summary), _json(msg.sources) if msg.sources else None,
                    _json(msg.second_look), msg.model, _json(import_ids) if import_ids else None, now, _json(sorted(scope)),
                ),
            )
            title = conv["title"]
            if not title and msg.role == "user":
                text = " ".join(msg.content.split())
                title = text if len(text) <= 60 else text[:57].rsplit(" ", 1)[0] + "…"
            conn.execute(
                "UPDATE conversations SET updated_at = ?, title = ? WHERE id = ?", (now, title, msg.conversation_id)
            )
        return self._message_row(self._one("SELECT * FROM messages WHERE id = ?", (mid,)))

    # ------------------------------------------------------------ visits

    def _visit_row(self, row: Any) -> Visit:
        return Visit(**{c: row[c] for c in VISIT_COLS}, questions=_loads(row["questions_json"], []))

    def create_visit(self, data: VisitCreate) -> Visit:
        _check_date(data.visit_date[:10] if data.visit_date else None, "visit date")
        vid, now = new_id(), now_iso()
        with self._tx() as conn:
            self._require_member(conn, data.member_id)
            conn.execute(
                "INSERT INTO visits(id, member_id, title, clinician, visit_date, reason, questions_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (vid, data.member_id, data.title.strip(), data.clinician, data.visit_date, data.reason,
                 _json(list(dict.fromkeys(q.strip() for q in data.questions if q.strip()))), now, now),
            )
        return self.get_visit(vid)

    def get_visit(self, visit_id: str) -> Visit:
        row = self._one("SELECT * FROM visits WHERE id = ?", (visit_id,))
        if row is None:
            raise NotFound("That visit is not in MEDIKA.")
        self.check_access(row["member_id"])
        return self._visit_row(row)

    def list_visits(self, *, member_id: str | None = None) -> list[Visit]:
        order = "ORDER BY COALESCE(visit_date, '') DESC, created_at DESC"
        if member_id:
            self.check_access(member_id)
            rows = self._q(f"SELECT * FROM visits WHERE member_id = ? {order}", (member_id,))
        else:
            hidden = self._hidden_members()
            rows = [r for r in self._q(f"SELECT * FROM visits {order}") if r["member_id"] not in hidden]
        return [self._visit_row(r) for r in rows]

    def update_visit(self, visit_id: str, patch: VisitPatch) -> Visit:
        changes = patch.model_dump(exclude_unset=True)
        if "title" in changes and not (changes["title"] or "").strip():
            raise BadRequest("A visit needs a title.")
        if changes.get("visit_date"):
            _check_date(changes["visit_date"][:10], "visit date")
        if "questions" in changes:
            qs = [q.strip() for q in (changes.pop("questions") or []) if q and q.strip()]
            changes["questions_json"] = _json(qs)
        additions = changes.pop("add_questions", None)
        if additions and "questions_json" in changes:
            raise BadRequest("Choose whether to add questions or replace them.")
        with self._tx() as conn:
            row = conn.execute("SELECT * FROM visits WHERE id = ?", (visit_id,)).fetchone()
            if row is None:
                raise NotFound("That visit is not in MEDIKA.")
            self.check_access(row["member_id"])
            if additions:
                questions = _loads(row["questions_json"], [])
                for q in additions:
                    if q.strip() and q.strip() not in questions:
                        questions.append(q.strip())
                changes["questions_json"] = _json(questions)
            if changes:
                changes["updated_at"] = now_iso()
                sets = ", ".join(f"{k} = ?" for k in changes)
                conn.execute(f"UPDATE visits SET {sets} WHERE id = ?", [*changes.values(), visit_id])
        return self.get_visit(visit_id)

    def delete_visit(self, visit_id: str) -> None:
        with self._tx() as conn:
            if conn.execute("DELETE FROM visits WHERE id = ?", (visit_id,)).rowcount == 0:
                raise NotFound("That visit is not in MEDIKA.")

    # ------------------------------------------------------------ whole vault (see backup.py)

    def export_zip(self, dest: Path, *, passphrase: str | None = None) -> Path:
        from medika.db import backup

        return backup.export_vault(self, Path(dest), passphrase=passphrase)

    def restore_zip(self, src: Path, *, passphrase: str | None = None) -> None:
        from medika.db import backup

        backup.restore_vault(self, Path(src), passphrase=passphrase)

    def erase(self, *, include_models: bool = False) -> None:
        """Delete the database, originals, previews and key, then start a fresh empty vault.

        Leaves the install alone (``app/ venv/ bin/ runtime/ tools/ cache/`` under the same
        home). ``include_models`` also removes the models folder; stop model servers first
        (the API asks the ModelManager)."""
        with self._write_lock:
            self._close_connections()
            for suffix in ("", "-wal", "-shm", "-journal"):
                Path(str(self.db_path) + suffix).unlink(missing_ok=True)
            run = config.run_dir(self.home)
            for d in (self.files_dir, self.previews_dir, run / "plain", run / "transfer", run / "imports"):
                shutil.rmtree(d, ignore_errors=True)
            self._who_cache.clear()
            if include_models:
                models = config.models_dir(self.home)
                # Only the vault's own models folder: a shared MEDIKA_MODELS_DIR elsewhere
                # (development) is left to the ModelManager.
                if models.resolve().is_relative_to(self.home.resolve()):
                    shutil.rmtree(models, ignore_errors=True)
            self._profiles.clear()
            self._reset_nonces.clear()
            if self._key_store is not None:
                with contextlib.suppress(Exception):
                    self._key_store.delete()
                if self._key is not None:  # a fresh key for the fresh vault
                    from medika.db import crypto

                    self._key = crypto.new_key()
                    self._key_store.set(self._key)
                    self._cipher = crypto.FileCipher(self._key) if self._cipher is not None else None
            self._prepare_dirs()
            db.migrate(self._conn())

    # ------------------------------------------------------------ table dumps (backup.py)

    def _dump_table(self, table: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self._q(f"SELECT * FROM {table}")]  # noqa: S608 (fixed names)


# ---------------------------------------------------------------- series building


def _num_words(value: float) -> list[str]:
    """How a number may be typed: 188, 187.6, 5.7 (FTS splits "5.7" into 5 and 7, as it
    splits the query, so both match)."""
    out = [f"{value:.2f}".rstrip("0").rstrip("."), str(round(value))]
    if abs(value) < 1000:
        out.append(f"{value:.1f}".rstrip("0").rstrip("."))
    return list(dict.fromkeys(out))


# A measurement stored in metric is also findable by the number people see in US units.
_ALSO_AS = {"kg": "lb", "cm": "in", "°C": "°F", "lb": "kg", "in": "cm", "°F": "°C"}


def _searchable_numbers(row: Any, lab: Any) -> list[str]:
    """Words for a lab's or measurement's value, so "188", "188 lb" and "5.7" find it."""
    if row["kind"] not in ("lab", "vital") or row["value_num"] is None:
        return []
    value, unit = float(row["value_num"]), row["unit"]
    words = _num_words(value)
    shown = labcatalog.display(row["title"], row["code"], unit, kind=row["kind"])[1]
    words += [w for w in (unit, shown) if w]
    other = _ALSO_AS.get(labcatalog.norm_unit(unit))
    if other and lab is not None:
        converted = labcatalog.convert(value, unit, other, lab)
        if converted is not None:
            words += [*_num_words(converted), other]
    return words


def _flatten_text(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _flatten_text(v)
    elif isinstance(value, list):
        for v in value:
            yield from _flatten_text(v)
    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
        yield str(value)


def _dedupe_titles(records: list[Record]) -> list[Record]:
    """Newest first already; keep one record per (casefolded) title."""
    seen: set[str] = set()
    out = []
    for r in records:
        k = r.title.strip().casefold()
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def _image_mime(head: bytes) -> str | None:
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"GIF8"):
        return "image/gif"
    if head[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc"):
        return "image/heic"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "image/tiff"
    return None


def _lab_location(source: str, detail: dict) -> LabLocation:
    """Use the same page conventions as the single-record viewer, including legacy photos."""
    page = detail.get("source_page")
    older = detail.get("page")
    if page is None and type(older) is int and older >= 0 and (
        detail.get("read_from") == "picture" and not detail.get("ocr")
    ):
        page = older + 1
    if page is None and older is None and source == "image":
        page = 1
    if type(page) is not int or not 1 <= page <= 2**31 - 1:
        page = None
    line = detail.get("evidence")
    if not isinstance(line, str) or not 1 <= len(line.strip()) <= 400 or "\0" in line:
        line = None
    box = detail.get("box")
    if not (page and isinstance(box, list) and len(box) == 4
            and all(type(n) in (float, int) and 0 <= n <= 1 for n in box)
            and box[2] > 0 and box[3] > 0
            and box[0] + box[2] <= 1.00001 and box[1] + box[3] <= 1.00001):
        box = None
    return LabLocation(page=page, line=line.strip() if line else None, box=box)


def _build_series(
    base_key: str, rows: list[Any], *, sex: str | None = None, birth: str | None = None,
    prefer: str | None = None, file_id: str | None = None,
) -> list[LabSeries]:
    """One series per test, in one unit (QA pass 4): the unit Settings asks for (US
    conventional or metric) when the table knows the test, else the unit most results came
    in. Never the newest result's unit, so one report from abroad does not flip a whole
    history. Results are converted only where the conversion is standard. A result in a
    real but unconvertible unit gets its own series; a misread unit is repaired ("mg/dI")
    or, when it cannot be, left out of the chart (it is still in Records) rather than
    starting a new series."""
    lab = labcatalog.lookup(title=rows[-1]["title"], code=rows[-1]["code"], unit=rows[-1]["unit"])
    if lab is None:
        lab = labcatalog.lookup(title=rows[-1]["title"], code=rows[-1]["code"])
    if lab is not None and lab.key != base_key:
        lab = None  # grouped apart by its unit (e.g. Lp(a) in nmol/L): not that table entry's series
    words = [r for r in rows if r["value_num"] is None]  # results in words: no conversion
    rows = [r for r in rows if r["value_num"] is not None]
    units = [labcatalog.repair_unit(r["unit"], lab) for r in rows]
    target = labcatalog.preferred_unit(lab, prefer)
    if target is None:
        candidates = [u for u in units if u] or [
            labcatalog.norm_unit(r["unit"]) for r in words if r["unit"]]
        counts = Counter(candidates)
        if counts:  # most results; on a tie, the one used most recently
            best = max(counts.values())
            target = next(u for u in reversed(candidates) if counts.get(u) == best)
        else:
            target = ""
    buckets: dict[str, list[tuple[Any, float | None, float | None, float | None, str]]] = defaultdict(list)
    for r, unit in zip(rows, units, strict=True):
        # Do not quietly assign a unit to an unlabelled number.
        missing = not unit and target and r["kind"] == "lab"
        value = None if missing else labcatalog.convert(r["value_num"], unit, target, lab)
        if value is None:
            if lab is not None and unit and not labcatalog.known_unit(unit):
                continue  # a misread unit: not a new series
            buckets[unit].append((r, r["value_num"], r["ref_low"], r["ref_high"], unit))
            continue
        lo = labcatalog.convert(r["ref_low"], unit, target, lab)
        hi = labcatalog.convert(r["ref_high"], unit, target, lab)
        buckets[target].append((r, value, lo, hi, unit))
    for r in words:  # they join the main series, with their own words and flag
        buckets[target].append((r, None, r["ref_low"], r["ref_high"], labcatalog.norm_unit(r["unit"])))
    out: list[LabSeries] = []
    for unit, items in buckets.items():
        if not items:
            continue
        def test_date(row: Any) -> str:
            return row["occurred_at"] or ("" if row["kind"] == "lab" else row["created_at"])

        items.sort(key=lambda it: (test_date(it[0]), it[0]["id"]))
        key = base_key if unit == target else f"{base_key}--{_slug(unit or 'no-unit')}"
        latest_row = items[-1][0]
        points = []
        for r, value, p_lo, p_hi, own in items:
            when = test_date(r)
            age = age_at(birth, when)
            # Compute in the original unit at full precision. A different display
            # preference or a later report must never rewrite an earlier flag.
            flag, note = _noted_flag(
                r["flag"], r["value_num"], r["ref_low"], r["ref_high"],
                title=r["title"], code=r["code"], unit=own,
                kind=r["kind"], sex=sex, age=age, ref_text=r["ref_text"],
            )
            origin = None
            if value is None:
                p_lo = p_hi = None  # e.g. <5 mmol/L is text, never converted to mg/dL
            elif p_lo is not None or p_hi is not None:
                origin = "record"
            elif lab and (unit or not lab.unit) and not r["ref_text"]:
                p_lo, p_hi = labcatalog.typical_range(lab, unit, sex, age)
                if p_lo is not None or p_hi is not None:
                    origin = "guide"
            if r["ref_text"] and not origin:
                origin = "record"
            # Unconverted lab values and their bounds are as precise as the source,
            # even when a FHIR record has no formatting metadata.
            if own != unit or r["kind"] != "lab":
                value, p_lo, p_hi = _round(value), _round(p_lo), _round(p_hi)
            source_id = r["file_id"] if r["kind"] == "lab" and r["source"] in ("pdf", "image") else None
            detail = _loads(r["detail_json"], {})
            points.append(LabPoint(
                file_id=source_id,
                location=_lab_location(r["source"], detail) if file_id and source_id == file_id else None,
                date=when[:10], value=value, flag=flag, record_id=r["id"], note=note,
                text=(r["value_text"] or "").strip() or None if value is None else None,
                ref_low=p_lo, ref_high=p_hi,
                range_source=origin, ref_text=r["ref_text"], original_unit=r["unit"],
                original_value=r["value_num"], provider=r["provider"], source=r["source"],
                test_code=r["code"], revision=result_revision(detail),
            ))
        shown_unit = _display_unit(unit, items)
        title, display_unit = labcatalog.display(
            latest_row["title"], latest_row["code"], shown_unit, kind=latest_row["kind"])
        out.append(LabSeries(
            key=key, title=title,
            guide=labcatalog.reading_guide(lab.key) if lab else None,
            code=(lab.loinc if lab else None) or latest_row["code"],
            unit=shown_unit, display_unit=display_unit, latest=points[-1],
            ref_low=points[-1].ref_low, ref_high=points[-1].ref_high, points=points,
            what=lab.what if lab else None, search_terms=list(lab.synonyms) if lab else [],
            count=len(points),
            note=points[-1].note,
        ))
    return out


_BP_TEXT = re.compile(r"^\s*(\d{2,3}(?:\.\d+)?)\s*/\s*(\d{2,3}(?:\.\d+)?)")


def _blood_pressure(rows: list[Any], *, birth: str | None = None) -> tuple[LabSeries | None, list[Any]]:
    """Blood pressure as one series of pairs (value = systolic, value2 = diastolic).

    Accepts a "Blood pressure" record (value_num systolic with ``detail.diastolic``, or
    value_text "120/80"), or separate systolic and diastolic records with the same time.
    Unpaired systolic or diastolic readings stay in their own series.
    """
    pairs: list[tuple[str, float, float | None, Any, str | None]] = []  # time, sys, dia, row, flag
    sys_rows: dict[str, Any] = {}
    dia_rows: dict[str, Any] = {}
    rest: list[Any] = []
    for r in rows:
        key = labcatalog.series_key(r["title"], r["code"])
        when = r["occurred_at"] or r["created_at"]
        if key == labcatalog.BP_KEY:
            sys_v, dia_v = _bp_values(r["value_num"], r["value_text"], _loads(r["detail_json"], {}))
            if sys_v is not None:
                pairs.append((when, sys_v, dia_v, r, r["flag"]))
            continue
        if key == "bp_systolic" and r["value_num"] is not None:
            sys_rows[when] = r
            continue
        if key == "bp_diastolic" and r["value_num"] is not None:
            dia_rows[when] = r
            continue
        rest.append(r)
    for when, srow in sys_rows.items():
        drow = dia_rows.pop(when, None)
        if drow is None:
            rest.append(srow)
        else:
            sv, dv = srow["value_num"], drow["value_num"]
            adult_then = (a := age_at(birth, when)) is None or a >= 18
            flag = labcatalog.bp_flag(sv, dv) if adult_then else _worse(srow["flag"], drow["flag"])
            pairs.append((when, sv, dv, srow, flag))
    rest.extend(dia_rows.values())
    rest.sort(key=lambda r: ((r["occurred_at"] or r["created_at"]), r["id"]))
    if not pairs:
        return None, rest
    pairs.sort(key=lambda p: (p[0], p[3]["id"]))
    points = [
        LabPoint(
            date=when[:10], value=_round(sv), value2=_round(dv),
            flag=flag, record_id=r["id"],
        )
        for when, sv, dv, r, flag in pairs
    ]
    last_age = age_at(birth, pairs[-1][0])
    lo, hi = (90, 129) if last_age is None or last_age >= 18 else (None, None)
    return LabSeries(
        key=labcatalog.BP_KEY, title="Blood pressure", code="85354-9", unit="mmHg",
        display_unit=labcatalog.display("Blood pressure", "85354-9", "mmHg", kind="vital")[1],
        latest=points[-1], ref_low=lo, ref_high=hi, points=points, count=len(points),
    ), rest


def _noted_flag(
    stored: str | None, value: float | None, ref_low: float | None, ref_high: float | None,
    **kw: Any,
) -> tuple[str | None, str | None]:
    """(flag, note) for one value. A stored flag stands, except where the table has a
    plain-words note for this value (an adult resting pulse of 50 to 59): then the flag is
    recomputed by medika.knowledge.labs.flag, so it is no longer shown as low. Critical flags
    always stand. With no stored flag, the flag is computed the same way."""
    note = labcatalog.range_note(value, title=kw.get("title"), code=kw.get("code"),
                                 unit=kw.get("unit"), age=kw.get("age"))
    if stored in ("critical_low", "critical_high"):
        return stored, note
    if stored is None or note is not None:
        return labcatalog.compute_flag(value, ref_low, ref_high, **kw), note
    return stored, note


_PROPOSAL_KEYS = frozenset({"updates", "changes", "review_reason"})
# What makes a read a *change* to a record (not wording, titles, or how it was read).
_COMPARED = ("status", "value_num", "value_text", "unit", "ref_low", "ref_high", "occurred_at", "ended_at")
_DETAIL_COMPARED = frozenset({"dose", "strength", "frequency", "route", "sig", "instructions",
                              "systolic", "diastolic"})


def _same(field_name: str, old: Any, new: Any) -> bool:
    if isinstance(new, (int, float)) and isinstance(old, (int, float)):
        return abs(float(new) - float(old)) <= 1e-6 * max(1.0, abs(float(old)))
    if field_name == "unit":
        return labcatalog.norm_unit(old) == labcatalog.norm_unit(new)
    if field_name in ("occurred_at", "ended_at") and old and new:
        return str(old)[:10] == str(new)[:10]
    if isinstance(old, str) and isinstance(new, str):
        return " ".join(old.split()).casefold() == " ".join(new.split()).casefold()
    return old == new


def _differences(existing: Any, incoming: dict[str, Any]) -> dict[str, list[Any]]:
    """{field: [old, new]} where an incoming read would change a record: values, units,
    ranges, status, dates and medicine dose and timing (``detail.<key>``). Fields the read
    leaves empty, titles, summaries and reading notes are not changes."""
    out: dict[str, list[Any]] = {}
    for f in _COMPARED:
        new_value = incoming.get(f)
        if new_value is None or new_value == "" or _same(f, existing[f], new_value):
            continue
        out[f] = [existing[f], new_value]
    old_d = _loads(existing["detail_json"], {})
    new_d = _loads(incoming.get("detail_json"), {})
    for k in _DETAIL_COMPARED:
        v = new_d.get(k)
        if v in (None, "", [], {}) or _same(k, old_d.get(k), v):
            continue
        out[f"detail.{k}"] = [old_d.get(k), v]
    return out


def _bp_values(value_num: float | None, value_text: str | None, detail: dict | None) -> tuple[float | None, float | None]:
    detail = detail or {}
    sys_v, dia_v = value_num, detail.get("diastolic", detail.get("value2"))
    m = _BP_TEXT.match(value_text or "")
    if m:
        sys_v = sys_v if sys_v is not None else float(m.group(1))
        dia_v = dia_v if dia_v is not None else float(m.group(2))
    try:
        return (
            float(sys_v) if sys_v is not None else None,
            float(dia_v) if dia_v is not None else None,
        )
    except (TypeError, ValueError):
        return None, None


_FLAG_RANK = {None: 0, "normal": 1, "low": 2, "high": 2, "abnormal": 2, "critical_low": 3, "critical_high": 3}


def _worse(a: str | None, b: str | None) -> str | None:
    return a if _FLAG_RANK.get(a, 0) >= _FLAG_RANK.get(b, 0) else b


def _display_unit(unit: str, items: list[tuple[Any, float | None, float | None, float | None, str]]) -> str | None:
    """The unit as the sources wrote it (the most used spelling; on a tie the latest), not
    our normalised form. UCUM codes ("Cel", "mm[Hg]") show the plain spelling instead."""
    if not unit:
        return None
    spellings = [
        r["unit"] for r, *_ in items
        if r["unit"] and labcatalog.norm_unit(r["unit"]) == unit
        and not (re.search(r"[\[\]{}]", r["unit"]) or r["unit"] in ("Cel", "/min", "/d"))
    ]
    if not spellings:
        return labcatalog.pretty_unit(unit)
    counts = Counter(spellings)
    best = max(counts.values())
    return next(sp for sp in reversed(spellings) if counts[sp] == best)


def _round(value: float | None) -> float | None:
    """Round a converted measurement for display, keeping small values nonzero."""
    if value is None:
        return None
    if abs(value) < 0.01:
        return float(f"{value:.4g}")
    if abs(value) >= 100:
        return round(value, 1)
    if abs(value) >= 1:
        return round(value, 2)
    return round(value, 4)
