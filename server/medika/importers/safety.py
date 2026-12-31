"""Opening zips and folders safely: no zip-slip, no bombs, no symlinks, size caps.

Owner: importers. Every archive a person drops in goes through here before any importer
reads a member. Rules:

- Names are cleaned: absolute paths, ``..``, drive letters and backslashes cannot escape;
  ``__MACOSX/``, AppleDouble ``._*`` files and ``.DS_Store`` are ignored.
- Symlink entries and encrypted entries are skipped (encrypted: a plain message).
- Caps: entry count, per-entry and total uncompressed size, and a compression-ratio check;
  sizes are enforced on the bytes actually read, never trusted from the header.
- Nested zips are opened one level deep at most.
"""

from __future__ import annotations

import os
import shutil
import stat
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from medika.importers.base import ImportProblem

MAX_ENTRIES = 50_000
MAX_ENTRY_BYTES = 4 * 1024**3  # one file inside a zip (Apple Health export.xml can be GBs)
MAX_TOTAL_BYTES = 20 * 1024**3
MAX_RATIO = 400  # uncompressed / compressed, for entries over RATIO_MIN_BYTES
RATIO_MIN_BYTES = 16 * 1024**2
MAX_FOLDER_FILES = 20_000
MAX_EXTRACT_BYTES = 8 * 1024**3  # what we will unpack to disk for a mixed zip
CHUNK = 1024 * 1024

IGNORED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", ".localized"}


def safe_name(name: str) -> str | None:
    """A clean relative POSIX path for a zip entry, or None to skip it."""
    n = name.replace("\\", "/")
    parts = []
    for p in PurePosixPath(n).parts:
        if p in ("", ".", "/"):
            continue
        if p == ".." or ":" in p[:2]:
            return None
        parts.append(p)
    if not parts:
        return None
    if parts[0] == "__MACOSX" or parts[-1].startswith("._") or parts[-1] in IGNORED_NAMES:
        return None
    return "/".join(parts)


@dataclass
class Entry:
    info: zipfile.ZipInfo
    name: str  # cleaned

    @property
    def size(self) -> int:
        return self.info.file_size

    @property
    def basename(self) -> str:
        return self.name.rsplit("/", 1)[-1]


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return info.create_system == 3 and stat.S_ISLNK(mode)


def zip_is_locked(path: Path) -> bool:
    """True when the zip's files are password protected (ZipCrypto or AES)."""
    try:
        with zipfile.ZipFile(path) as zf:
            infos = [i for i in zf.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, OSError):
        return False
    return bool(infos) and sum(1 for i in infos if i.flag_bits & 0x1) * 2 >= len(infos)


def unlock_zip(path: Path, password: str, dest: Path) -> Path:
    """Copy a password-protected zip to ``dest`` as an ordinary (stored) zip, checking every
    safety rule on the way. Raises NeedsPassword when the password is wrong."""
    import pyzipper

    from medika.importers.base import NeedsPassword

    try:
        src = pyzipper.AESZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ImportProblem("This zip file is damaged or incomplete. Try downloading it again.") from exc
    pw = password.encode("utf-8")
    total = 0
    with src, zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as out:
        infos = src.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ImportProblem("This zip has too many files in it to add at once. Try a smaller one.")
        for info in infos:
            if info.is_dir() or _is_symlink(info):
                continue
            name = safe_name(info.filename)
            if name is None:
                continue
            try:
                raw = src.open(info, pwd=pw if info.flag_bits & 0x1 else None)
            except RuntimeError as exc:  # "Bad password for file"
                raise NeedsPassword("That password did not open the zip. Please check it and try again.") from exc
            except NotImplementedError as exc:
                raise ImportProblem("This zip uses a kind of protection MEDIKA cannot open.") from exc
            zi = zipfile.ZipInfo(name, date_time=info.date_time)
            with raw, out.open(zi, "w", force_zip64=True) as w:
                read = 0
                while True:
                    try:
                        block = raw.read(CHUNK)
                    except RuntimeError as exc:
                        raise NeedsPassword("That password did not open the zip. Please check it and try again.") from exc
                    if not block:
                        break
                    read += len(block)
                    total += len(block)
                    if read > MAX_ENTRY_BYTES or total > MAX_TOTAL_BYTES:
                        raise ImportProblem("This zip is too large for MEDIKA to read in one go.")
                    w.write(block)
    return dest


def open_zip(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ImportProblem("This zip file is damaged or incomplete. Try downloading it again.") from exc
    except OSError as exc:
        raise ImportProblem("MEDIKA could not open this zip file.") from exc


def entries(zf: zipfile.ZipFile) -> list[Entry]:
    """The zip's safe, regular-file entries, after checking the caps."""
    infos = zf.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ImportProblem("This zip has too many files in it to add at once. Try a smaller one.")
    out: list[Entry] = []
    total = 0
    any_encrypted = False
    for info in infos:
        if info.is_dir() or _is_symlink(info):
            continue
        name = safe_name(info.filename)
        if name is None:
            continue
        if info.flag_bits & 0x1:
            any_encrypted = True
            continue
        if info.file_size > MAX_ENTRY_BYTES:
            raise ImportProblem("One file in this zip is too large for MEDIKA to read.")
        if (info.file_size > RATIO_MIN_BYTES and info.compress_size
                and info.file_size / info.compress_size > MAX_RATIO):
            raise ImportProblem("This zip does not look right (it expands far too much), so MEDIKA did not open it.")
        total += info.file_size
        out.append(Entry(info, name))
    if total > MAX_TOTAL_BYTES:
        raise ImportProblem("This zip is too large for MEDIKA to read in one go.")
    if not out and any_encrypted:
        raise ImportProblem("This zip file is password protected. Download it again without a password, then add it.")
    return out


class _Capped:
    """A file-like reader that stops at ``limit`` bytes actually read (bomb guard)."""

    def __init__(self, raw, limit: int) -> None:
        self.raw, self.limit, self.read_bytes = raw, limit, 0

    def read(self, n: int = -1) -> bytes:
        data = self.raw.read(n if n is not None and n >= 0 else CHUNK)
        self.read_bytes += len(data)
        if self.read_bytes > self.limit:
            raise ImportProblem("This zip does not look right (a file is larger than it says), so MEDIKA stopped.")
        return data

    def close(self) -> None:
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def open_entry(zf: zipfile.ZipFile, entry: Entry) -> _Capped:
    """Stream one member; reads past the declared size (plus slack) raise."""
    return _Capped(zf.open(entry.info), entry.size + 1024)


def read_entry(zf: zipfile.ZipFile, entry: Entry, limit: int = 256 * 1024**2) -> bytes:
    if entry.size > limit:
        raise ImportProblem(f"{entry.basename} is too large to read whole.")
    with open_entry(zf, entry) as f:
        chunks = []
        while block := f.read(CHUNK):
            chunks.append(block)
        return b"".join(chunks)


def head_of_entry(zf: zipfile.ZipFile, entry: Entry, n: int = 4096) -> bytes:
    with zf.open(entry.info) as f:
        return f.read(n)


def extract_all(zf: zipfile.ZipFile, items: list[Entry], dest: Path) -> list[Path]:
    """Unpack ``items`` under ``dest`` (which must be empty and private). Returns the paths."""
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    root = dest.resolve()
    out: list[Path] = []
    total = 0
    for e in items:
        target = (root / e.name).resolve()
        if not target.is_relative_to(root):
            continue  # belt and braces after safe_name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open_entry(zf, e) as src, open(target, "wb") as dst:
            while block := src.read(CHUNK):
                total += len(block)
                if total > MAX_EXTRACT_BYTES:
                    raise ImportProblem("This zip is too large for MEDIKA to unpack.")
                dst.write(block)
        os.chmod(target, 0o600)
        out.append(target)
    return out


# ---------------------------------------------------------------- folders


SF_DATALESS = 0x40000000  # macOS: the file's contents are in the cloud, not on this Mac
CLOUD_PLACEHOLDER = ("This file is still in iCloud or another cloud folder. Open it once in Finder so "
                     "it downloads, then add it again.")


def is_cloud_placeholder(p: Path) -> bool:
    """An iCloud Drive or File Provider (Dropbox, Google Drive, OneDrive) file whose contents
    are not on this Mac yet. Reading one would start a download and could wait for minutes,
    so MEDIKA asks the person to download it first."""
    name = p.name
    if name.startswith(".") and name.endswith(".icloud"):
        return True  # older iCloud Drive: ".report.pdf.icloud" stands in for report.pdf
    try:
        return bool(getattr(os.lstat(p), "st_flags", 0) & SF_DATALESS)
    except OSError:
        return False


def placeholder_name(p: Path) -> str:
    n = p.name
    if n.startswith(".") and n.endswith(".icloud"):
        return n[1:-len(".icloud")]
    return n


def walk_folder(root: Path, *, max_files: int = MAX_FOLDER_FILES) -> Iterator[Path]:
    """Regular files under ``root``: never follows symlinks, skips hidden and special files.
    Cloud placeholders are yielded too (``is_cloud_placeholder``), so a plan can say which
    files are not downloaded yet instead of quietly leaving them out."""
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__MACOSX")
        for fn in sorted(filenames):
            stub = fn.startswith(".") and fn.endswith(".icloud") and not fn.startswith("._")
            if not stub and (fn.startswith(".") or fn in IGNORED_NAMES or fn.startswith("._")):
                continue
            p = Path(dirpath) / fn
            try:
                st = p.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue  # symlinks, sockets, devices, fifos
            count += 1
            if count > max_files:
                raise ImportProblem("This folder has too many files to add at once. Try a smaller folder.")
            yield p


def zip_folder(root: Path, files: list[Path], dest: Path) -> Path:
    """Store ``files`` (under ``root``) in an uncompressed zip at ``dest``, keeping their
    relative paths. Used to keep a DICOM CD or an Apple Health folder as one original."""
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for f in files:
            zf.write(f, arcname=f.relative_to(root).as_posix())
    os.chmod(dest, 0o600)
    return dest


def rmtree_quiet(p: Path) -> None:
    shutil.rmtree(p, ignore_errors=True)
