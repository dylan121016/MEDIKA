"""``open_vault(home) -> Vault``: the factory ``app.py`` calls (design D1). Owner: vault.

Encryption at rest (design §5 privacy 4): when SQLCipher (``sqlcipher3``) and
``cryptography`` are installed, the database is a SQLCipher file opened with a random
256-bit key, and originals and previews are sealed with AES-256-GCM under a subkey of it.
The normal app requires working encryption and a key store. A failed Keychain
operation must never create a plaintext database or serve a plaintext vault.

A plain vault (from an older build, or one made while the Keychain was unavailable) is
converted in place the next time it opens with encryption available.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from medika import config, db
from medika.db.keys import FileKeyStore, KeyStore, default_key_store, is_default_home
from medika.db.store import SqliteVault

log = logging.getLogger(__name__)

ENV_ENCRYPT = "MEDIKA_ENCRYPT"


class EncryptionUnavailable(RuntimeError):
    """Required encryption libraries are missing. Never downgrade protection."""


class VaultKeyMissing(RuntimeError):
    """The database is encrypted but its key is not where MEDIKA keeps it."""


def encryption_available() -> bool:
    if not db.sqlcipher_available():
        return False
    try:
        import cryptography.hazmat.primitives.ciphers.aead  # noqa: F401
    except ImportError:
        return False
    return True


def open_vault(
    home: Path,
    *,
    test: bool = False,
    encrypted: bool | None = None,
    key_store: KeyStore | None = None,
) -> SqliteVault:
    """Open (creating if needed) the vault at ``home``.

    Encryption is required unless explicitly disabled for development.
    ``test=True`` forces a file key store in the vault folder.
    ``key_store`` overrides where the key lives.
    """
    from medika.db import crypto

    home = config.ensure_vault_dir(Path(home))
    path = config.db_path(home)
    store: KeyStore = key_store or (FileKeyStore(home / "vault.key") if test else default_key_store(home))
    allow_plain = encrypted is False or (
        encrypted is None and os.environ.get(ENV_ENCRYPT, "").strip() == "0"
        and (test or not is_default_home(home))
    )
    exists = path.exists() and path.stat().st_size > 0
    already_encrypted = exists and not db.is_plain_sqlite(path)
    if allow_plain and not already_encrypted:
        return SqliteVault(home)
    if not encryption_available():
        raise EncryptionUnavailable("This copy of MEDIKA needs SQLCipher and cryptography to open the vault.")

    if already_encrypted:
        key = store.get()
        if key is None:
            raise VaultKeyMissing(
                f"{config.APP_NAME}'s vault is encrypted and its key is missing "
                f"({store.kind} key store). Restore a backup, or erase the vault to start again."
            )
        return _open_encrypted(home, key, store)

    # Read or persist the key before creating or migrating any database.
    key = store.get()
    if key is None:
        key = crypto.new_key()
        store.set(key)

    if exists:
        _MARKER(home).touch(mode=0o600)  # finish the job on next open if we stop midway
        _encrypt_plain_database(path, key)
    return _open_encrypted(home, key, store)


def _MARKER(home: Path) -> Path:
    return home / ".encrypting"


def _open_encrypted(home: Path, key: bytes, store: KeyStore) -> SqliteVault:
    from medika.db import crypto

    vault = SqliteVault(home, key=key, file_cipher=crypto.FileCipher(key), key_store=store)
    marker = _MARKER(home)
    if marker.exists():  # a plain vault was converted: rebuild the index, seal the files
        vault.rebuild_search_index()
        vault.seal_plain_files()
        marker.unlink(missing_ok=True)
    return vault


def _encrypt_plain_database(path: Path, key: bytes) -> None:
    """Convert a plain SQLite vault to SQLCipher in place (``sqlcipher_export``)."""
    import sqlcipher3  # type: ignore[import-not-found]

    tmp = path.with_name(path.name + ".encrypting")
    for p in (tmp, Path(str(tmp) + "-wal"), Path(str(tmp) + "-shm")):
        p.unlink(missing_ok=True)
    os.close(os.open(tmp, os.O_CREAT | os.O_WRONLY, 0o600))
    conn = sqlcipher3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute(f"ATTACH DATABASE ? AS encrypted KEY \"x'{key.hex()}'\"", (str(tmp),))
        conn.execute("SELECT sqlcipher_export('encrypted')")
        conn.execute("DETACH DATABASE encrypted")
    finally:
        conn.close()
    os.replace(tmp, path)
    for sfx in ("-wal", "-shm"):
        Path(str(path) + sfx).unlink(missing_ok=True)
    log.info("vault database encrypted in place")
