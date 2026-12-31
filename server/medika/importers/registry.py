"""Which importer reads a file, and how a dropped zip or folder becomes import units.

Owner: importers. A zip or folder that *is* one thing (an Apple Health export, an imaging
CD, a FHIR or C-CDA download) stays one import. Anything else is unpacked safely
(``safety.py``) and each file becomes its own import, so one bad file never sinks the rest;
DICOM files found inside are kept together as one study.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from medika.contracts import Source
from medika.errors import MEDIKAError
from medika.importers import safety
from medika.importers.apple_health import AppleHealthImporter, find_export
from medika.importers.base import BaseImporter, ImportProblem
from medika.importers.ccda import CcdaImporter, _xdm_wrapping
from medika.importers.dicom import DicomImporter, _file_is_dicom
from medika.importers.fhir import FhirImporter
from medika.importers.image import ImageImporter
from medika.importers.pdf import PdfImporter
from medika.importers.text import TextImporter

IMPORTERS: tuple[BaseImporter, ...] = (
    AppleHealthImporter(), DicomImporter(), FhirImporter(), CcdaImporter(), PdfImporter(),
    ImageImporter(), TextImporter(),
)
BY_SOURCE: dict[str, BaseImporter] = {i.source: i for i in IMPORTERS}
MIN_SCORE = 0.25
OFFICE = {".xlsx", ".pptx", ".pages", ".numbers", ".key", ".odt", ".ods", ".epub", ".doc", ".xls"}
MAX_DEPTH = 2  # a zip inside a zip is opened; deeper nesting is not


def pick(path: Path) -> tuple[BaseImporter | None, float]:
    best: tuple[BaseImporter | None, float] = (None, 0.0)
    for imp in IMPORTERS:
        try:
            s = imp.sniff(path)
        except Exception:
            s = 0.0
        if s > best[1]:
            best = (imp, s)
    return best if best[1] >= MIN_SCORE else (None, best[1])


@dataclass
class Unit:
    """One import to create: a file to store, and the importer that will read it."""

    path: Path
    source: Source | None  # None = nothing can read it
    label: str
    problem: str | None = None
    locked: bool = False  # a password-protected zip: waits for the password before reading
    origin: str | None = None  # the zip or folder it came from, in words ("family_records.zip")
    kept: bool = False  # nothing reads it, but the file is kept and the row says so (not a failure)


def within(container: str, outer: str | None) -> str:
    """'hospital.zip' inside 'family_records.zip' -> 'hospital.zip in family_records.zip'."""
    return container if not outer else f"{container} in {outer}"


def _is_zip(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return f.read(4) == b"PK\x03\x04"
    except OSError:
        return False


MEDIA = (".mov", ".mp4", ".m4v", ".avi", ".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg")


def _unsupported(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in (".doc", ".pages", ".odt"):
        return "MEDIKA cannot read this word-processor format yet. Save it as a PDF or a .docx and add that instead."
    if ext in (".xls", ".xlsx", ".numbers"):
        return "For lab results, export this spreadsheet as CSV with Test and Result columns. You can also save it as a PDF."
    if ext in (".mov", ".mp4", ".m4v", ".avi"):
        return "MEDIKA does not keep videos. A photo or a PDF works instead."
    return "MEDIKA does not know how to read this kind of file."


def plan(path: Path, workdir: Path, *, label: str | None = None, source: Source | None = None,
         depth: int = 0, origin: str | None = None) -> list[Unit]:
    """Turn one dropped file or folder into import units. ``workdir`` is a private scratch
    folder the caller deletes after the units' files are stored."""
    label = label or path.name
    if not path.is_dir() and safety.is_cloud_placeholder(path):
        return [Unit(path, None, safety.placeholder_name(path), safety.CLOUD_PLACEHOLDER, origin=origin)]
    if path.is_file() and path.stat().st_size == 0:
        return [Unit(path, None, label, "This file is empty.", origin=origin)]
    if not path.is_dir() and is_docx(path):
        return [Unit(path, "text", label, origin=origin)]  # a Word document is a zip of XML: read as text
    if path.suffix.lower() in OFFICE:  # office files are zips inside: kept, not read
        return [Unit(path, None, label, _unsupported(path), origin=origin, kept=True)]
    if not path.is_dir() and _is_zip(path) and safety.zip_is_locked(path):
        return [Unit(path, guess_locked_source(path), label, locked=True, origin=origin)]
    if source is not None and not path.is_dir() and not _is_zip(path):
        return [Unit(path, source, label, origin=origin)]
    if path.is_dir():
        return _plan_folder(path, workdir, label, depth, origin)
    if _is_zip(path):
        return _plan_zip(path, workdir, label, source, depth, origin)
    imp, _ = pick(path)
    if imp is None:
        from medika.importers.ccda import skipped_quietly

        # A document MEDIKA cannot read is kept and said so; programs, media and the like
        # dropped on their own are not records: said plainly, not kept (QA).
        not_a_record = path.suffix.lower() in MEDIA or skipped_quietly(path.name)
        return [Unit(path, None, label, _unsupported(path), origin=origin, kept=not not_a_record)]
    return [Unit(path, imp.source, label, origin=origin)]


def _plan_zip(path: Path, workdir: Path, label: str, source: Source | None, depth: int,
              origin: str | None = None) -> list[Unit]:
    if source is not None:
        return [Unit(path, source, label, origin=origin)]
    try:
        with zipfile.ZipFile(path) as zf0:
            dd = [n for n in zf0.namelist() if n.rsplit("/", 1)[-1].upper().split(";")[0] == "DICOMDIR"]
            if dd and all(zf0.open(n).read(16)[:1] == b"\x30" and _CMS_ENVELOPED in zf0.open(n).read(16)
                          for n in dd):
                return [Unit(path, None, label, ENCRYPTED_DISC, origin=origin)]
    except (zipfile.BadZipFile, OSError, RuntimeError):
        pass
    imp, score = pick(path)  # Apple Health, DICOM, FHIR or C-CDA zips stay whole
    if imp is not None and imp.source in ("apple_health", "dicom", "fhir", "ccda"):
        return [Unit(path, imp.source, label, origin=origin)]
    if depth >= MAX_DEPTH:
        return [Unit(path, None, label, "This zip is inside too many other zips for MEDIKA to open.", origin=origin)]
    zf = safety.open_zip(path)
    with zf:
        items = [e for e in safety.entries(zf) if not _xdm_wrapping(e.name)]
        if not items:
            return [Unit(path, None, label, "This zip has nothing in it MEDIKA can read.", origin=origin)]
        dest = workdir / f"z{depth}-{abs(hash(str(path))) % 10**8}"
        files = safety.extract_all(zf, items, dest)
    dicoms = [f for f in files if _file_is_dicom(f)]
    units = _plan_items(dest, [f for f in files if f not in set(dicoms)], workdir, label, depth, origin)
    if dicoms:
        units.insert(0, Unit(_pack(dest, dicoms, workdir, "imaging"), "dicom", "Images", origin=within(label, origin)))
    if not units:
        return [Unit(path, None, label, "MEDIKA could not find anything it can read in this zip.", origin=origin)]
    return _one_drop(units, label, origin, within(label, origin))


def _plan_folder(root: Path, workdir: Path, label: str, depth: int, origin: str | None = None) -> list[Unit]:
    src = find_export(root)
    if src is not None:
        # An unzipped Apple Health export: keep only what MEDIKA reads (export_cda.xml and
        # the workout maps are as big again and add nothing).
        keep = [src.xml_path, *src.clinical, *src.ecgs]
        src.close()
        return [Unit(_pack(root, [p for p in keep if p], workdir, "apple_health_export"), "apple_health", label,
                     origin=origin)]
    files = list(safety.walk_folder(root))
    clouded = [f for f in files if safety.is_cloud_placeholder(f)]
    if clouded:  # not downloaded yet: say so per file, read the rest
        files = [f for f in files if f not in set(clouded)]
        here_ = within(f"the {label} folder", origin)
        pending = [Unit(f, None, safety.placeholder_name(f), safety.CLOUD_PLACEHOLDER, origin=here_) for f in clouded]
        if not files:
            return pending
        return pending + _plan_folder_files(root, files, workdir, label, depth, origin)
    if not files:
        return [Unit(root, None, label, "This folder is empty.", origin=origin)]
    return _plan_folder_files(root, files, workdir, label, depth, origin)


_CMS_ENVELOPED = bytes.fromhex("06092a864886f70d010703")  # PKCS#7 enveloped-data OID


def _cms_encrypted(f: Path) -> bool:
    """An IHE PDI disc encrypted with a CMS envelope keeps its file names (DICOMDIR stays
    DICOMDIR) but its files start with the envelope, not DICOM (DICOM PS3.10 8.5)."""
    try:
        with open(f, "rb") as fh:
            head = fh.read(16)
    except OSError:
        return False
    return head[:1] == b"\x30" and _CMS_ENVELOPED in head


ENCRYPTED_DISC = ("This imaging disc is encrypted, and MEDIKA can't open it. Ask the imaging center for a copy "
                  "without encryption, or for the images through their sharing site.")


def _plan_folder_files(root: Path, files: list[Path], workdir: Path, label: str, depth: int,
                       origin: str | None) -> list[Unit]:
    dicomdir = [f for f in files if f.name.upper().split(";")[0] == "DICOMDIR"]
    if dicomdir and all(_cms_encrypted(d) for d in dicomdir):
        return [Unit(root, None, label, ENCRYPTED_DISC, origin=origin)]
    whole = _whole_folder(root, files, workdir, label)
    if whole is not None:
        whole.origin = origin
        return [whole]
    here = within(f"the {label} folder", origin)
    dicoms = [f for f in files if f.name.upper() == "DICOMDIR" or _file_is_dicom(f)]
    units: list[Unit] = []
    rest = files
    if dicoms:
        # An imaging CD is the folder that holds a DICOMDIR, or (without one) a folder whose
        # whole contents are mostly images (at least 20, and 80% of its files). Each CD is
        # one import; inside a CD only a radiology report (a PDF) is kept besides the images,
        # never the viewer's icons, licences or settings. DICOM files outside any CD are
        # grouped by the folder they sit in. Everything else in a family folder is read as
        # usual, so a CD in a subfolder never hides the rest.
        cds = _cd_roots(root, files, dicoms)
        groups: dict[Path, list[Path]] = {}
        for f in dicoms:
            home = next((c for c in cds if c == f.parent or c in f.parents), None)
            groups.setdefault(home if home is not None else f.parent, []).append(f)
        only = len(groups) == 1 and all(f in set(dicoms) or _under(f, cds) for f in files)
        for folder, members in sorted(groups.items()):
            images = [f for f in members if f.name.upper() != "DICOMDIR" or folder in cds]
            whole_drop = only or folder == root
            units.append(Unit(_pack(folder if folder in cds else root, images, workdir, "imaging"), "dicom",
                              label if whole_drop else folder.name, origin=origin if whole_drop else here))
        dset = set(dicoms)
        explicit = {c for c in cds if (c / "DICOMDIR").exists() or (c / "dicomdir").exists()}
        rest = [f for f in files if f not in dset and _keep_beside_images(f, cds, explicit)]
    units += _plan_items(root, rest, workdir, label, depth, origin, folder=True)
    if not units:
        return [Unit(root, None, label, "MEDIKA could not find anything it can read in this folder.", origin=origin)]
    return _one_drop(units, label, origin, within(f"the {label} folder", origin))


def _plan_items(base: Path, files: list[Path], workdir: Path, label: str, depth: int, origin: str | None,
                *, folder: bool = False) -> list[Unit]:
    """The files of one download (a zip's contents, or a dropped folder), grouped by what
    they are rather than by name (vendors name things differently and rename them):
    every C-CDA together is one record, with the PDFs beside it kept as its printable copies;
    every FHIR file together is one record; nested zips are opened; photos, PDFs and text
    are read one by one; viewers, installers, stylesheets and readmes are skipped quietly;
    anything else is kept but not read, and the row says so."""
    from medika.importers.ccda import _xdm_person, copy_of_document, is_cda_head, skipped_quietly, viewer_asset
    from medika.importers.fhir import _is_fhir_head

    def head(f: Path) -> bytes:
        try:
            with open(f, "rb") as fh:
                return fh.read(16384)
        except OSError:
            return b""

    here = within(f"the {label} folder", origin) if folder else within(label, origin)
    items = []
    for f in files:
        rel = f.relative_to(base).as_posix() if base in f.parents or f.parent == base else f.name
        if _xdm_wrapping(rel) or skipped_quietly(rel):
            continue
        if f.suffix.lower() == ".txt" and f.stat().st_size < 200 and "content not available" in f.read_text(
                errors="ignore").lower():
            continue  # FollowMyHealth's placeholder for a document it could not export
        items.append(f)
    from medika.importers.ccda import is_copy_beside

    def rel_(f: Path) -> str:
        return f.relative_to(base).as_posix() if base in f.parents else f.name

    cdas = [f for f in items if f.suffix.lower() == ".xml" and is_cda_head(head(f))]
    fhir = [f for f in items if f.suffix.lower() in (".json", ".ndjson") and _is_fhir_head(head(f))]
    pdfs = [f for f in items if f.suffix.lower() == ".pdf" and is_copy_beside([rel_(c) for c in cdas], rel_(f))]
    units: list[Unit] = []
    if cdas:
        # one record per person, however many documents (an XDM's DOC0001…, MEDITECH's
        # CCDA folder, Oracle Health's XML beside its PDF); its PDFs are printable copies.
        # A proxy's Epic download has one IHE_XDM folder per person (ALEX1, SAM1).
        people: dict[str, list[Path]] = {}
        for c in cdas:
            r = rel_(c)
            people.setdefault(_xdm_person(r) if "ihe_xdm/" in r.lower() else "", []).append(c)
        for n, (who, docs) in enumerate(sorted(people.items())):
            extra = pdfs if n == 0 else []  # the printable copies travel with the first record
            units.append(Unit(_pack(base, docs + extra, workdir, "health-record"), "ccda",
                              label if len(people) == 1 else f"{label} ({who})", origin=here))
    if fhir:
        units.append(Unit(_pack(base, fhir, workdir, "fhir"), "fhir", label, origin=here))
    taken = set(cdas) | set(fhir) | set(pdfs)
    for f in items:
        if f in taken:
            continue
        if (cdas or fhir) and (f.suffix.lower() in (".htm", ".html") or viewer_asset(rel_(f))
                               or copy_of_document([rel_(c) for c in cdas], rel_(f))):
            continue  # the viewer page, its pictures and styles, or another copy of a document
        if _is_zip(f) and not is_docx(f):
            try:
                units.extend(plan(f, workdir, label=f.name, depth=depth + 1, origin=here))
            except MEDIKAError as exc:
                units.append(Unit(f, None, f.name, exc.message, origin=here))
            continue
        if f.suffix.lower() in OFFICE:
            units.append(Unit(f, None, f.name, _unsupported(f), origin=here, kept=True))
            continue
        imp, _ = pick(f)
        if imp is None:
            if f.suffix.lower() in MEDIA:
                continue  # videos and audio are not records
            units.append(Unit(f, None, f.name, _unsupported(f), origin=here, kept=True))
            continue
        units.append(Unit(f, imp.source, f.name, origin=here))
    kept = [u for u in units if u.kept]
    if len(kept) > 10:
        # many files nothing reads (an encrypted imaging disc, an app's database folder):
        # one plain line, not a row each
        units = [u for u in units if not u.kept]
        units.append(Unit(base, None, label, f"MEDIKA can't read {len(kept)} of the files in this download "
                          "(they may be encrypted or in a format MEDIKA doesn't know). They were left out.",
                          origin=here))
    return units


def _one_drop(units: list[Unit], label: str, origin: str | None, here: str) -> list[Unit]:
    """A drop that became one import reads as the thing dropped (its own name, its own
    origin); several imports from one drop all carry the drop as their origin, so they show
    as one row."""
    if len(units) == 1:
        u = units[0]
        if u.label == label and u.origin in (within(label, origin), within(f"the {label} folder", origin)):
            u.origin = origin  # the whole drop is one record: it reads as the thing dropped
        return units
    for u in units:  # several imports from one drop all name the drop, so they show as one row
        if u.origin == origin:
            u.origin = here
    return units


VIEWER_DIRS = re.compile(r"(?i)^(viewer|viewers|program|programs|bin|lib|tools|resources|autorun|setup|"
                         r"software|dicomviewer|.*viewer.*|java|jre)$")
VIEWER_EXT = {".exe", ".dll", ".inf", ".ini", ".ico", ".js", ".css", ".htm", ".html", ".bat", ".sh",
              ".jar", ".cfg", ".xml", ".dat", ".lic", ".txt", ".png", ".gif", ".bmp", ".app", ".plist"}


def _keep_beside_images(f: Path, cds: set[Path], explicit: set[Path]) -> bool:
    """Files that share a folder with an imaging disc. Outside any disc: everything. Inside a
    disc with a DICOMDIR: only PDFs (a radiology report). Inside a disc found by its images:
    a PDF always; otherwise anything that is not viewer software (no files under a VIEWER-like
    folder, no icons, settings or licence text)."""
    home = next((c for c in cds if c == f.parent or c in f.parents), None)
    if home is None:
        return True
    if f.suffix.lower() == ".pdf":
        return True
    if home in explicit:
        return False
    rel_dirs = f.relative_to(home).parts[:-1]
    if any(VIEWER_DIRS.match(d) for d in rel_dirs):
        return False
    return f.suffix.lower() not in VIEWER_EXT


def _under(f: Path, roots: set[Path]) -> bool:
    return any(r == f.parent or r in f.parents for r in roots)


def _cd_roots(root: Path, files: list[Path], dicoms: list[Path]) -> set[Path]:
    """Folders that are imaging discs: those holding a DICOMDIR, else folders whose whole
    subtree is mostly DICOM (>= 20 images, >= 80% of files). Nested discs count once, at the
    outermost folder. The dropped folder itself is a disc only when it is mostly images."""
    dset = set(dicoms)
    found = {f.parent for f in dicoms if f.name.upper() == "DICOMDIR"}
    total: dict[Path, int] = {}
    dic: dict[Path, int] = {}
    for f in files:
        d = f.parent
        while True:
            total[d] = total.get(d, 0) + 1
            if f in dset:
                dic[d] = dic.get(d, 0) + 1
            if d == root or root not in d.parents:
                break
            d = d.parent
    implied = {d for d, n in dic.items() if n >= 20 and n / total[d] >= 0.8}
    if root in implied and len(implied) > 1:
        implied.discard(root)  # the dropped folder is a disc only when nothing inside it is
    found |= implied
    return {d for d in found if not any(o in d.parents for o in found)}


def is_docx(p: Path) -> bool:
    if p.suffix.lower() not in (".docx", ".docm", ".dotx") and not _is_zip(p):
        return False
    try:
        with zipfile.ZipFile(p) as zf:
            return "word/document.xml" in zf.namelist()
    except (zipfile.BadZipFile, OSError):
        return False


def guess_locked_source(path: Path) -> Source:
    """What a password-protected zip probably holds, from its (unencrypted) file names. Only
    a label until it is opened; the content decides once the password is given."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n.lower() for n in zf.namelist() if not n.endswith("/")]
    except (zipfile.BadZipFile, OSError):
        return "ccda"
    if any(n.endswith("export.xml") and "apple_health_export" in n for n in names):
        return "apple_health"
    if any(n.rsplit("/", 1)[-1] == "dicomdir" or n.endswith(".dcm") for n in names):
        return "dicom"
    if names and all(n.endswith((".json", ".ndjson")) for n in names):
        return "fhir"
    if any("ihe_xdm" in n or n.endswith(".xml") for n in names):
        return "ccda"
    if names and all(n.endswith(".pdf") for n in names):
        return "pdf"
    return "ccda"


def _whole_folder(root: Path, files: list[Path], workdir: Path, label: str) -> Unit | None:
    """A dropped folder that is one download, kept as one import: a portal's IHE XDM folder
    (Safari unzips downloads), or a folder of FHIR files."""
    from medika.importers.ccda import is_cda_head
    from medika.importers.fhir import _is_fhir_head

    def head(f: Path) -> bytes:
        try:
            with open(f, "rb") as fh:
                return fh.read(4096)
        except OSError:
            return b""

    rels = [(f, f.relative_to(root).as_posix()) for f in files]
    meaningful = [(f, r) for f, r in rels if not _xdm_wrapping(r)]
    if not meaningful:
        return None
    xdm = any("ihe_xdm" in r.lower() for _, r in rels)
    cdas = [f for f, r in meaningful if r.lower().endswith(".xml") and is_cda_head(head(f))]
    pdfs = [f for f, r in meaningful if r.lower().endswith(".pdf")]
    if cdas and (len(cdas) == len(meaningful) or (xdm and len(cdas) + len(pdfs) == len(meaningful))):
        return Unit(_pack(root, cdas + (pdfs if xdm else []), workdir, "health-record"), "ccda", label)
    fh = [f for f, r in meaningful if r.lower().endswith((".json", ".ndjson")) and _is_fhir_head(head(f))]
    if len(fh) >= 2 and len(fh) == len(meaningful):
        return Unit(_pack(root, fh, workdir, "fhir"), "fhir", label)
    return None


def _pack(root: Path, files: list[Path], workdir: Path, name: str) -> Path:
    dest = workdir / f"{name}-{len(list(workdir.glob(name + '*')))}.zip"
    common = Path(*_common_parts([f.parent for f in files])) if files else root
    try:
        safety.zip_folder(common, files, dest)
    except ValueError:
        safety.zip_folder(root, files, dest)
    return dest


def _common_parts(paths: list[Path]) -> tuple[str, ...]:
    parts = [p.parts for p in paths]
    out: list[str] = []
    for group in zip(*parts, strict=False):
        if all(g == group[0] for g in group):
            out.append(group[0])
        else:
            break
    return tuple(out) or ("/",)


def check_zip_readable(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            zf.testzip()
    except zipfile.BadZipFile as exc:
        raise ImportProblem("This zip file is damaged or incomplete. Try downloading it again.") from exc
