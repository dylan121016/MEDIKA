"""Encryption helpers for the vault. Owner: vault.

- ``new_key()``: a random 256-bit vault key (SQLCipher raw key; files are sealed with a
  subkey derived from it).
- ``FileCipher``: streaming AES-256-GCM for stored originals and previews, in 64 KiB
  chunks, so a multi-gigabyte Apple Health export never has to fit in memory.
- ``seal_stream`` / ``open_stream``: the same chunked format under a key derived from a
  passphrase (scrypt), for portable backups that do not depend on this Mac's Keychain.

Chunk format (the STREAM construction): every chunk is sealed with AES-GCM under nonce =
``prefix(7 random bytes) || counter(4 bytes, big-endian) || last(1 byte)``; the ``last``
byte stops truncation, the counter stops reordering.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import struct
from collections.abc import Iterable, Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

PLAIN_CHUNK = 64 * 1024
TAG = 16
FILE_MAGIC = b"HVF1"
BACKUP_MAGIC = b"MEDIKABK1\n"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1


class DecryptError(Exception):
    """Wrong key or passphrase, or the data was changed or cut short."""


def new_key() -> bytes:
    return os.urandom(32)


def subkey(key: bytes, purpose: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"medika " + purpose).derive(key)


def _nonce(prefix: bytes, counter: int, last: bool) -> bytes:
    return prefix + struct.pack(">I", counter) + (b"\x01" if last else b"\x00")


class _Sealer:
    """Incremental sealing: ``feed`` bytes as they come, then ``finish``."""

    def __init__(self, aead: AESGCM, out: BinaryIO, header: bytes) -> None:
        self._aead, self._out, self._header = aead, out, header
        self._prefix = os.urandom(7)
        out.write(header + self._prefix)
        self._counter = 0
        self._buf = bytearray()
        self._pending: bytes | None = None
        self.total = 0

    def _emit(self, block: bytes, last: bool) -> None:
        if self._counter >= 2**32 - 1:
            raise ValueError("file too large to seal")
        self._out.write(self._aead.encrypt(_nonce(self._prefix, self._counter, last), block, self._header))
        self._counter += 1

    def feed(self, data: bytes) -> None:
        self._buf += data
        self.total += len(data)
        while len(self._buf) > PLAIN_CHUNK:
            if self._pending is not None:
                self._emit(self._pending, False)
            self._pending = bytes(self._buf[:PLAIN_CHUNK])
            del self._buf[:PLAIN_CHUNK]

    def finish(self) -> int:
        if self._pending is not None:
            if self._buf:
                self._emit(self._pending, False)
                self._emit(bytes(self._buf), True)
            else:
                self._emit(self._pending, True)
        else:
            self._emit(bytes(self._buf), True)  # may be empty: still authenticated
        return self.total


def _seal(aead: AESGCM, chunks: Iterable[bytes], out: BinaryIO, header: bytes) -> int:
    """Write ``header + prefix`` then the sealed chunks. Returns plaintext bytes written."""
    sealer = _Sealer(aead, out, header)
    for chunk in chunks:
        sealer.feed(chunk)
    return sealer.finish()


def _open(aead: AESGCM, src: BinaryIO, header: bytes) -> Iterator[bytes]:
    got = src.read(len(header) + 7)
    if len(got) != len(header) + 7 or got[: len(header)] != header:
        raise DecryptError("not a MEDIKA encrypted file")
    prefix = got[len(header):]
    size = PLAIN_CHUNK + TAG
    counter = 0
    current = src.read(size)
    while True:
        nxt = src.read(size)
        last = not nxt
        try:
            yield aead.decrypt(_nonce(prefix, counter, last), current, header)
        except InvalidTag as exc:
            raise DecryptError("wrong key, or the file was changed or cut short") from exc
        if last:
            return
        counter += 1
        current = nxt


class FileCipher:
    """Seals stored originals and previews with a subkey of the vault key."""

    def __init__(self, key: bytes) -> None:
        self._aead = AESGCM(subkey(key, b"files v1"))
        self._name_key = subkey(key, b"file names v1")

    def encrypt_stream(self, chunks: Iterable[bytes], out: BinaryIO) -> int:
        return _seal(self._aead, chunks, out, FILE_MAGIC)

    def decrypt_stream(self, src: BinaryIO) -> Iterator[bytes]:
        return _open(self._aead, src, FILE_MAGIC)

    def blob_name(self, sha256_hex: str) -> str:
        """Stored file name: keyed, so the folder does not reveal which documents are there."""
        return hmac.new(self._name_key, sha256_hex.encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- passphrase backups


def _passphrase_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(passphrase.encode("utf-8"))


def _backup_sealer(passphrase: str, out: BinaryIO) -> _Sealer:
    salt = os.urandom(16)
    params = {"kdf": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P, "salt": salt.hex(),
              "cipher": "aes-256-gcm-stream", "chunk": PLAIN_CHUNK}
    header = BACKUP_MAGIC + json.dumps(params, separators=(",", ":")).encode() + b"\n"
    aead = AESGCM(_passphrase_key(passphrase, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P))
    return _Sealer(aead, out, header)


def seal_stream(passphrase: str, chunks: Iterable[bytes], out: BinaryIO) -> int:
    """Write a passphrase-sealed stream: magic, a JSON line with the KDF, then chunks."""
    sealer = _backup_sealer(passphrase, out)
    for chunk in chunks:
        sealer.feed(chunk)
    return sealer.finish()


def is_sealed_backup(src: BinaryIO) -> bool:
    pos = src.tell()
    head = src.read(len(BACKUP_MAGIC))
    src.seek(pos)
    return head == BACKUP_MAGIC


def open_stream(passphrase: str, src: BinaryIO) -> Iterator[bytes]:
    """Yield the plaintext of a passphrase-sealed stream. Raises ``DecryptError``."""
    start = src.tell()
    if src.read(len(BACKUP_MAGIC)) != BACKUP_MAGIC:
        raise DecryptError("not a MEDIKA backup")
    line = src.readline(4096)
    try:
        params = json.loads(line)
        salt = bytes.fromhex(params["salt"])
        n, r, p = int(params["n"]), int(params["r"]), int(params["p"])
    except (ValueError, KeyError, TypeError) as exc:
        raise DecryptError("this backup's header is damaged") from exc
    if n > 2**20 or r > 32 or p > 16:
        raise DecryptError("this backup asks for unreasonable settings")
    header = BACKUP_MAGIC + line
    aead = AESGCM(_passphrase_key(passphrase, salt, n, r, p))
    src.seek(start)
    return _open(aead, src, header)


class SealingWriter:
    """A write-only file object that seals everything written to it (for ``zipfile``).

    It has no ``tell``/``seek``, so ``zipfile`` writes in streaming mode."""

    def __init__(self, passphrase: str, out: BinaryIO) -> None:
        self._sealer = _backup_sealer(passphrase, out)
        self.closed = False

    def write(self, data: bytes) -> int:
        self._sealer.feed(bytes(data))
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self._sealer.finish()

    def __enter__(self) -> SealingWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
