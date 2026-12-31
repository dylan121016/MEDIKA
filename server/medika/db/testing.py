"""A real vault on a temporary folder, for any builder's tests. Owner: vault.

    from medika.db.testing import temp_vault

    def test_something(tmp_path):
        vault = temp_vault(tmp_path)          # or: with temp_vault() as vault: ...
        me = vault.create_member(MemberCreate(name="Ada"))

Never touches the macOS Keychain or the real vault.
"""

from __future__ import annotations

import contextlib
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

from medika.db.vault import open_vault


class _TempVault(contextlib.AbstractContextManager):
    def __init__(self, base: Path | None, encrypted: bool | None) -> None:
        self._owned = base is None
        root = Path(tempfile.mkdtemp(prefix="medika-test-")) if base is None else Path(base)
        self.home = root / "vault"
        self.vault = open_vault(self.home, test=True, encrypted=encrypted)

    def __getattr__(self, name: str):
        return getattr(self.vault, name)

    def __enter__(self):
        return self.vault

    def __exit__(self, *exc) -> None:
        self.vault.close()
        if self._owned:
            shutil.rmtree(self.home.parent, ignore_errors=True)


def temp_vault(base: Path | None = None, *, encrypted: bool | None = None):
    """A fresh vault under ``base`` (e.g. pytest's ``tmp_path``) or a new temp folder.

    Returns the vault itself when ``base`` is given; with no ``base`` use it as a context
    manager so the folder is removed afterwards. ``encrypted``: None = whatever the
    installed libraries allow (as in the app), True = require SQLCipher, False = plain.
    """
    tv = _TempVault(base, encrypted)
    return tv if base is None else tv.vault


@contextlib.contextmanager
def temp_vault_ctx(encrypted: bool | None = None) -> Iterator:
    with _TempVault(None, encrypted) as v:
        yield v


CONSENT_TIME = "2026-01-01T00:00:00Z"


def accept_consent(target) -> None:
    """Record the agreement as accepted, so the consent gate (medika.api.consent) lets API
    requests through. ``target`` is an app (from ``create_app``) or a vault."""
    v = getattr(getattr(getattr(target, "state", None), "services", None), "vault", None) or target
    if v.get_meta("consent_accepted_at") is None:
        v.set_meta("consent_accepted_at", CONSENT_TIME)
