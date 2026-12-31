"""Portable backups: export the whole vault to one file, restore it anywhere. Owner: vault.

The archive is a zip:

    manifest.json        app, version, schema_version, created_at, counts
    db/<table>.jsonl     one JSON object per row, every table except the search index
    files/<sha256>       originals, decrypted (the backup has its own encryption)
    previews/<file_id>.png

With a passphrase (the app always uses one) the zip is sealed with AES-256-GCM under a key
derived from the passphrase with scrypt (``medika.db.crypto``), so the backup does not
depend on this Mac's Keychain: any Mac with MEDIKA and the passphrase can restore it.

Restore replaces everything in one transaction: originals are written first, then the
rows swap, then the search index is rebuilt; a failure leaves the old vault as it was.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from medika import config, db
from medika.db import crypto
from medika.errors import BadRequest

if TYPE_CHECKING:
    from medika.db.store import SqliteVault

FORMAT = "medika-backup"
FORMAT_VERSION = 1
# Restore order respects foreign keys; records_fts is rebuilt, never copied.
TABLES = ("meta", "files", "members", "member_locks", "imports", "records", "conversations",
          "messages", "visits")
SKIP_META = {"schema_version"}


class WrongPassphrase(BadRequest):
    code = "wrong_passphrase"


def backup_filename(passphrase: bool = True) -> str:
    stamp = datetime.now().strftime("%Y-%m-%d")
    return f"{config.APP_NAME}-backup-{stamp}" + (".medikabackup" if passphrase else ".zip")


def _rows(vault: SqliteVault, table: str) -> Iterator[bytes]:
    for row in vault._dump_table(table):
        yield json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"


def _write_zip(vault: SqliteVault, out: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for table in TABLES:
            n = 0
            with zf.open(f"db/{table}.jsonl", "w", force_zip64=True) as entry:
                for line in _rows(vault, table):
                    entry.write(line)
                    n += 1
            counts[table] = n
        for f in vault._dump_table("files"):
            with zf.open(f"files/{f['sha256']}", "w", force_zip64=True) as entry:
                try:
                    for chunk in vault.iter_file(f["id"]):
                        entry.write(chunk)
                except Exception:  # noqa: BLE001 - a missing original should not stop a backup
                    continue
            previews = vault.iter_preview(f["id"])
            if previews is not None:
                with zf.open(f"previews/{f['id']}.png", "w") as entry:
                    for chunk in previews:
                        entry.write(chunk)
        manifest = {
            "format": FORMAT, "format_version": FORMAT_VERSION, "app": config.APP_NAME,
            "version": config.VERSION, "schema_version": db.SCHEMA_VERSION,
            "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "counts": counts,
        }
        zf.writestr("manifest.json", json.dumps(manifest, indent=2))
    return counts


def export_vault(vault: SqliteVault, dest: Path, *, passphrase: str | None = None) -> Path:
    """Write the backup to ``dest`` (a file path, or a folder to put a dated file in)."""
    dest = Path(dest)
    if dest.is_dir():
        dest = dest / backup_filename(passphrase is not None)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as raw:
            if passphrase is not None:
                if len(passphrase) < 8:
                    raise BadRequest("Please use a passphrase of at least 8 characters.")
                with crypto.SealingWriter(passphrase, raw) as sealed:
                    _write_zip(vault, sealed)
            else:
                _write_zip(vault, raw)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return dest


@contextlib.contextmanager
def _opened_zip(vault: SqliteVault, src: Path, passphrase: str | None) -> Iterator[zipfile.ZipFile]:
    """The backup as a readable zip; a sealed one is decrypted to a private temp file."""
    with open(src, "rb") as f:
        sealed = crypto.is_sealed_backup(f)
    if not sealed:
        try:
            with zipfile.ZipFile(src) as zf:
                yield zf
        except zipfile.BadZipFile as exc:
            raise BadRequest("That file is not a MEDIKA backup.") from exc
        return
    if not passphrase:
        raise WrongPassphrase("This backup is protected. Please enter its passphrase.")
    work = config.run_dir(vault.home)
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(dir=work, suffix=".zip")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f:
            try:
                for chunk in crypto.open_stream(passphrase, f):
                    out.write(chunk)
            except crypto.DecryptError as exc:
                raise WrongPassphrase(
                    "That passphrase does not open this backup, or the file is damaged."
                ) from exc
        with zipfile.ZipFile(tmp_name) as zf:
            yield zf
    finally:
        Path(tmp_name).unlink(missing_ok=True)


def _read_jsonl(zf: zipfile.ZipFile, name: str) -> Iterator[dict[str, Any]]:
    try:
        entry = zf.open(name)
    except KeyError:
        return
    with entry:
        for line in entry:
            if line.strip():
                yield json.loads(line)


def restore_vault(vault: SqliteVault, src: Path, *, passphrase: str | None = None) -> dict[str, int]:
    with _opened_zip(vault, Path(src), passphrase) as zf:
        try:
            manifest = json.loads(zf.read("manifest.json"))
        except (KeyError, ValueError) as exc:
            raise BadRequest("That file is not a MEDIKA backup.") from exc
        if manifest.get("format") != FORMAT:
            raise BadRequest("That file is not a MEDIKA backup.")
        if int(manifest.get("schema_version", 0)) > db.SCHEMA_VERSION:
            raise BadRequest("This backup comes from a newer MEDIKA. Please update MEDIKA first.")
        return _restore(vault, zf)


_SHA = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[0-9A-Za-z]{1,64}$")


def _restore(vault: SqliteVault, zf: zipfile.ZipFile) -> dict[str, int]:
    names = set(zf.namelist())
    files = list(_read_jsonl(zf, "db/files.jsonl"))
    # Paths are built from these values: refuse anything that is not a plain id or hash
    # before writing a single byte (a crafted backup must not reach outside the vault).
    for f in files:
        if not isinstance(f.get("sha256"), str) or not _SHA.match(f["sha256"]) or \
                not isinstance(f.get("id"), str) or not _ID.match(f["id"]):
            raise BadRequest("This backup is damaged and cannot be restored.")
    # 1. originals and previews first (new names never clash with what is in use).
    staged: list[Path] = []
    for f in files:
        member = f"files/{f['sha256']}"
        if member in names:
            dest = vault._blob_path(f["sha256"])
            if not dest.exists():
                _write_blob(vault, zf, member, dest)
                staged.append(dest)
        pmember = f"previews/{f['id']}.png"
        if pmember in names:
            _write_blob(vault, zf, pmember, vault._preview_blob(f["id"]))
    # 2. swap the rows in one transaction.
    counts: dict[str, int] = {}
    with vault._write_lock:
        try:
            with vault._tx() as conn:
                columns = {
                    t: [r[1] for r in conn.execute(f"PRAGMA table_info({t})")] for t in TABLES
                }
                conn.execute("DELETE FROM records_fts")
                for table in reversed(TABLES):
                    if table == "meta":
                        conn.execute("DELETE FROM meta WHERE key NOT IN ('schema_version')")
                    else:
                        conn.execute(f"DELETE FROM {table}")
                for table in TABLES:
                    n = 0
                    for row in (files if table == "files" else _read_jsonl(zf, f"db/{table}.jsonl")):
                        if table == "meta" and row.get("key") in SKIP_META:
                            continue
                        cols = [c for c in row if c in columns[table]]
                        if not cols:
                            continue
                        conn.execute(
                            f"INSERT INTO {table}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                            [row[c] for c in cols],
                        )
                        n += 1
                    counts[table] = n
                rowids = [r[0] for r in conn.execute("SELECT rowid FROM records").fetchall()]
                for rowid in rowids:
                    vault._index(conn, rowid)
        except BaseException:
            for p in staged:
                p.unlink(missing_ok=True)
            raise
        vault._profiles.clear()
        vault._reset_nonces.clear()
        vault._who_cache.clear()
    # 3. remove originals nothing refers to any more.
    keep = {vault._blob_path(f["sha256"]) for f in files}
    keep_previews = {vault._preview_blob(f["id"]) for f in files}
    for p in vault.files_dir.rglob("*"):
        if p.is_file() and p not in keep and ".incoming" not in p.parts:
            p.unlink(missing_ok=True)
    for p in vault.previews_dir.glob("*.png"):
        if p not in keep_previews:
            p.unlink(missing_ok=True)
    shutil.rmtree(vault.plain_dir, ignore_errors=True)
    return counts


def _write_blob(vault: SqliteVault, zf: zipfile.ZipFile, member: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent)
    try:
        with os.fdopen(fd, "wb") as out, zf.open(member) as src:
            chunks = iter(lambda: src.read(1 << 20), b"")
            if vault._cipher is not None:
                vault._cipher.encrypt_stream(chunks, out)
            else:
                for chunk in chunks:
                    out.write(chunk)
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, dest)
    finally:
        Path(tmp_name).unlink(missing_ok=True)
