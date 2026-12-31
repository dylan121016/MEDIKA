"""Where the vault key lives. Owner: vault.

- ``KeychainKeyStore``: the macOS login Keychain, through ``/usr/bin/security`` (a generic
  password; the secret goes over stdin, never on a command line). Used for the real vault.
- ``FileKeyStore``: a 0600 file next to the vault. Used for tests, development vaults
  (``medika serve --vault PATH``) and anywhere ``MEDIKA_KEYSTORE=file`` is set. It keeps the
  database unreadable to anything that copies only ``medika.db``, but it is not a secret
  from someone who has the whole folder.

``default_key_store(home)`` picks: ``$MEDIKA_KEYSTORE`` (``keychain`` | ``file``) when set;
otherwise the file store under pytest or for any vault other than the default
``~/Library/Application Support/MEDIKA``; the Keychain for the real vault. Tests can never
reach the login Keychain unless they ask for it by name.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Protocol

from medika import config

SECURITY = "/usr/bin/security"
ENV_KEYSTORE = "MEDIKA_KEYSTORE"


class KeyStoreError(Exception):
    """The key store could not be read or written (Keychain locked, access denied...)."""


class KeyStore(Protocol):
    kind: str

    def get(self) -> bytes | None: ...
    def set(self, key: bytes) -> None: ...
    def delete(self) -> None: ...


class FileKeyStore:
    kind = "file"

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def get(self) -> bytes | None:
        try:
            text = self.path.read_text().strip()
        except FileNotFoundError:
            return None
        try:
            key = bytes.fromhex(text)
        except ValueError as exc:
            raise KeyStoreError("the vault key file is damaged") from exc
        if len(key) != 32:
            raise KeyStoreError("the vault key file is damaged")
        return key

    def set(self, key: bytes) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(key.hex())
        os.replace(tmp, self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


class KeychainKeyStore:
    """A generic password in a macOS keychain (the login keychain unless ``keychain`` is
    given). The account name is derived from the vault path, so two vaults never share a
    key."""

    kind = "keychain"
    SERVICE = config.KEYCHAIN_SERVICE

    def __init__(self, home: Path, *, keychain: Path | None = None) -> None:
        digest = hashlib.sha256(str(Path(home).expanduser().resolve()).encode()).hexdigest()[:16]
        self.account = f"vault-{digest}"
        self.keychain = str(keychain) if keychain else None

    def _run(self, args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(
                [SECURITY, *args], input=stdin, capture_output=True, text=True, timeout=30
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise KeyStoreError(f"could not reach the Keychain: {exc}") from exc

    def _get_from(self, service: str) -> bytes | None:
        args = ["find-generic-password", "-s", service, "-a", self.account, "-w"]
        if self.keychain:
            args.append(self.keychain)
        res = self._run(args)
        if res.returncode == 44:  # errSecItemNotFound
            return None
        if res.returncode != 0:
            raise KeyStoreError(f"the Keychain refused ({res.returncode}): {res.stderr.strip()}")
        try:
            key = bytes.fromhex(res.stdout.strip())
        except ValueError as exc:
            raise KeyStoreError("the Keychain item is damaged") from exc
        if len(key) != 32:
            raise KeyStoreError("the Keychain item is damaged")
        return key

    def get(self) -> bytes | None:
        return self._get_from(self.SERVICE)

    def set(self, key: bytes) -> None:
        # `security -i` reads commands from stdin, so the key never appears in `ps`.
        # Service and account contain no spaces or quotes that need escaping except the
        # service name, which is quoted.
        cmd = (
            f'add-generic-password -U -s "{self.SERVICE}" -a {self.account} '
            f'-l "{config.APP_NAME}" -D "application password" -w {key.hex()}'
        )
        if self.keychain:
            cmd += f' "{self.keychain}"'
        res = self._run(["-i"], stdin=cmd + "\n")
        if res.returncode != 0 or "error" in (res.stderr or "").lower():
            raise KeyStoreError(f"could not save the key in the Keychain: {res.stderr.strip()}")
        if self.get() != key:
            raise KeyStoreError("the Keychain did not keep the key")

    def delete(self) -> None:
        args = ["delete-generic-password", "-s", self.SERVICE, "-a", self.account]
        if self.keychain:
            args.append(self.keychain)
        res = self._run(args)
        if res.returncode not in (0, 44):
            raise KeyStoreError(f"could not remove the key from the Keychain: {res.stderr.strip()}")


def is_default_home(home: Path) -> bool:
    try:
        return Path(home).expanduser().resolve() == config.DEFAULT_HOME.expanduser().resolve()
    except OSError:
        return False


def default_key_store(home: Path) -> KeyStore:
    mode = os.environ.get(ENV_KEYSTORE, "").strip().lower()
    file_store = FileKeyStore(Path(home) / "vault.key")
    if mode == "file":
        return file_store
    if mode == "keychain":
        return KeychainKeyStore(home)
    if "PYTEST_CURRENT_TEST" in os.environ or not is_default_home(home):
        return file_store
    return KeychainKeyStore(home)
