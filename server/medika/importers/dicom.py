"""DICOM imaging: single files, folders, zips, imaging CDs with a DICOMDIR.

Owner: importers. Reads every file's header (not its pixels), groups by study and series,
then decodes only the slices it shows: the middle one, or three spread through a CT or MR
series (a strip of 25%, 50% and 75%), windowed the way the file asks (or by percentiles when
it does not say). One ``imaging`` record per series, keyed by the series UID so importing
the same disc twice changes nothing. Pixel decoders: pydicom's own plus ``python-gdcm``
(Apache-2.0) for JPEG lossless, JPEG-LS and JPEG 2000. The patient name in the files is used
only to suggest who the images belong to.
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from medika.contracts import PatientHint
from medika.importers import safety
from medika.importers.base import BaseImporter, ImportProblem, JobContext, commit_drafts
from medika.importers.common import Draft, clean_text, hint, parse_when, plausible, tidy_name

MAX_SLICE_BYTES = 512 * 1024**2
DICOMDIR_UID = "1.2.840.10008.1.3.10"
MODALITY = {
    "CT": "CT scan", "MR": "MRI", "CR": "X-ray", "DX": "X-ray", "DR": "X-ray", "RG": "X-ray",
    "US": "Ultrasound", "MG": "Mammogram", "NM": "Nuclear medicine scan", "PT": "PET scan",
    "XA": "Angiogram", "RF": "Fluoroscopy", "OT": "Scan image", "SC": "Scan image",
    "IO": "Dental X-ray", "PX": "Dental X-ray", "OP": "Eye image", "OPT": "Eye scan (OCT)",
    "ES": "Endoscopy image", "XC": "Photo", "BMD": "Bone density scan", "SR": "Imaging report",
}


def is_dicom_head(head: bytes, name: str = "") -> bool:
    if len(head) >= 132 and head[128:132] == b"DICM":
        return True
    return name.lower().endswith((".dcm", ".dicom")) and len(head) > 8


@dataclass
class Slice:
    where: str  # path or zip entry name
    meta: dict[str, Any]


@dataclass
class Series:
    uid: str
    slices: list[Slice] = field(default_factory=list)


class _Source:
    """Yields (name, bytes) for each candidate DICOM file; reads one slice on demand."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.zf = None
        self.items: list[Any] = []
        if path.is_dir():
            self.items = list(safety.walk_folder(path))
        else:
            with open(path, "rb") as f:
                magic = f.read(4)
            if magic == b"PK\x03\x04":
                self.zf = safety.open_zip(path)
                self.items = safety.entries(self.zf)
            else:
                self.items = [path]

    def name(self, item: Any) -> str:
        return item.name if isinstance(item, safety.Entry) else str(item)

    def head(self, item: Any) -> bytes:
        if self.zf is not None:
            return safety.head_of_entry(self.zf, item, 132)
        with open(item, "rb") as f:
            return f.read(132)

    def read(self, item: Any) -> bytes:
        if self.zf is not None:
            return safety.read_entry(self.zf, item, MAX_SLICE_BYTES)
        if Path(item).stat().st_size > MAX_SLICE_BYTES:
            raise ImportProblem("One of these images is too large to read.")
        return Path(item).read_bytes()

    def by_name(self, name: str) -> Any:
        for it in self.items:
            if self.name(it) == name:
                return it
        raise KeyError(name)

    def close(self) -> None:
        if self.zf is not None:
            self.zf.close()


def _meta(ds: Any) -> dict[str, Any]:
    def g(k: str) -> Any:
        v = ds.get(k)
        if v is None:
            return None
        if hasattr(v, "original_string") or type(v).__name__ == "PersonName":
            return str(v)
        if isinstance(v, (list, tuple)) or type(v).__name__ == "MultiValue":
            return [float(x) for x in v] if k == "ImagePositionPatient" else str(v)
        return v

    keys = ("StudyInstanceUID", "SeriesInstanceUID", "Modality", "StudyDate", "StudyTime",
            "StudyDescription", "SeriesDescription", "BodyPartExamined", "PatientName",
            "PatientBirthDate", "PatientSex", "InstanceNumber", "SliceLocation",
            "ImagePositionPatient", "NumberOfFrames", "Rows", "Columns", "InstitutionName",
            "Manufacturer", "SeriesNumber", "SliceThickness", "SOPClassUID", "ProtocolName")
    out = {k: g(k) for k in keys}
    out["has_pixels"] = out.get("Rows") is not None
    return {k: (v if isinstance(v, (str, int, float, list, bool)) or v is None else str(v)) for k, v in out.items()}


def scan(src: _Source, ctx: JobContext | None = None) -> tuple[dict[str, Series], int]:
    import pydicom
    from pydicom.errors import InvalidDicomError

    series: dict[str, Series] = {}
    skipped = 0
    total = len(src.items)
    for i, item in enumerate(src.items):
        if ctx:
            ctx.check()
            ctx.progress(0.05 + 0.55 * i / max(total, 1), "Looking through the images…")
        name = src.name(item)
        base = name.rsplit("/", 1)[-1].upper()
        if base == "DICOMDIR":
            continue
        try:
            head = src.head(item)
        except Exception:
            skipped += 1
            continue
        if not is_dicom_head(head, name):
            continue
        try:
            data = src.read(item) if src.zf is not None else None
            ds = pydicom.dcmread(io.BytesIO(data) if data is not None else str(item),
                                 stop_before_pixels=True, force=not head[128:132] == b"DICM")
        except (InvalidDicomError, Exception):
            skipped += 1
            continue
        if str(getattr(ds.get("file_meta", None) or ds, "MediaStorageSOPClassUID", "")) == DICOMDIR_UID:
            continue
        m = _meta(ds)
        if not m["has_pixels"]:
            skipped += 1
            continue
        uid = m.get("SeriesInstanceUID") or f"{m.get('StudyInstanceUID')}-{m.get('SeriesNumber')}-{m.get('Modality')}"
        series.setdefault(uid, Series(uid)).slices.append(Slice(name, m))
    return series, skipped


def _order(s: Series) -> list[Slice]:
    def key(sl: Slice) -> tuple:
        m = sl.meta
        pos = m.get("ImagePositionPatient")
        z = pos[2] if isinstance(pos, list) and len(pos) == 3 else m.get("SliceLocation")
        return (m.get("InstanceNumber") if m.get("InstanceNumber") is not None else 10**9,
                z if isinstance(z, (int, float)) else 0, sl.where)
    return sorted(s.slices, key=key)


def to_png8(ds: Any) -> Any:
    """A displayable 8-bit PIL image of one slice (middle frame of a multi-frame)."""
    import numpy as np
    from PIL import Image
    from pydicom.pixels import apply_modality_lut, apply_voi_lut

    arr = ds.pixel_array
    frames = int(ds.get("NumberOfFrames") or 1)
    photometric = str(ds.get("PhotometricInterpretation") or "MONOCHROME2")
    samples = int(ds.get("SamplesPerPixel") or 1)
    if frames > 1:
        arr = arr[frames // 2]
    if samples == 3 or (arr.ndim == 3 and arr.shape[-1] == 3):
        a = arr.astype(np.float32)
        if a.max() > 255:
            a = a / a.max() * 255
        return Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGB")
    a = apply_modality_lut(arr, ds)
    if "WindowCenter" in ds and "WindowWidth" in ds:
        try:
            a = apply_voi_lut(a, ds, index=0)
        except Exception:
            pass
    a = a.astype(np.float32)
    lo, hi = np.percentile(a, 0.5), np.percentile(a, 99.5)
    if hi <= lo:
        lo, hi = float(a.min()), float(a.max()) or 1.0
    a = ((a - lo) / max(hi - lo, 1e-6) * 255).clip(0, 255)
    if photometric == "MONOCHROME1":
        a = 255 - a
    return Image.fromarray(a.astype(np.uint8), "L")


def montage(images: list[Any], height: int = 512) -> Any:
    from PIL import Image

    scaled = []
    for im in images:
        r = height / im.height
        scaled.append(im.convert("RGB").resize((max(1, int(im.width * r)), height)))
    gap = 6
    w = sum(i.width for i in scaled) + gap * (len(scaled) - 1)
    out = Image.new("RGB", (w, height), (20, 20, 20))
    x = 0
    for im in scaled:
        out.paste(im, (x, 0))
        x += im.width + gap
    return out


def _png(img: Any, max_side: int = 1400) -> bytes:
    im = img.copy()
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def series_title(m: dict[str, Any]) -> str:
    mod = (m.get("Modality") or "").upper()
    base = MODALITY.get(mod, "Imaging")
    desc = clean_text(m.get("StudyDescription") or m.get("SeriesDescription") or m.get("BodyPartExamined") or "")
    if desc and desc.isupper():
        words = {"WO": "without", "W/O": "without", "W/": "with", "W": "with", "CONTRAST": "contrast"}
        desc = " ".join(words.get(w, w if len(w) <= 3 else w.capitalize()) for w in desc.split())
    if desc and base.split()[0].lower() not in desc.lower():
        return f"{base}: {desc}"
    return desc or base


class DicomImporter(BaseImporter):
    name = "dicom"
    source = "dicom"
    heavy = True

    def sniff(self, path: Path) -> float:
        if path.is_dir():
            files = list(_first(safety.walk_folder(path), 200))
            if any(f.name.upper() == "DICOMDIR" for f in files):
                return 0.97
            dic = sum(1 for f in files if _file_is_dicom(f))
            return 0.9 if files and dic / len(files) >= 0.5 else 0.0
        try:
            with open(path, "rb") as f:
                head = f.read(132)
        except OSError:
            return 0.0
        if head[:4] == b"PK\x03\x04":
            return sniff_zip(path)
        if is_dicom_head(head, path.name):
            return 0.97
        return 0.0

    def identify(self, path: Path) -> PatientHint | None:
        src = _Source(path)
        try:
            import pydicom

            for item in src.items[:400]:
                name = src.name(item)
                if name.rsplit("/", 1)[-1].upper() == "DICOMDIR":
                    continue
                head = src.head(item)
                if not is_dicom_head(head, name):
                    continue
                try:
                    data = src.read(item) if src.zf is not None else None
                    ds = pydicom.dcmread(io.BytesIO(data) if data is not None else str(item), stop_before_pixels=True, force=True)
                except Exception:
                    continue
                if ds.get("PatientName") or ds.get("PatientBirthDate"):
                    return hint(tidy_name(str(ds.get("PatientName") or "")), ds.get("PatientBirthDate"), ds.get("PatientSex"))
        finally:
            src.close()
        return None

    async def run(self, ctx: JobContext) -> None:
        await asyncio.to_thread(self._run, ctx)

    def _run(self, ctx: JobContext) -> None:
        import pydicom

        ctx.progress(0.02, "Opening the images…", force=True)
        src = _Source(ctx.path)
        try:
            series, skipped = scan(src, ctx)
            if not series:
                raise ImportProblem("MEDIKA could not find any images it can show in this file.")
            single = not ctx.path.is_dir() and src.zf is None
            patients = {(s.slices[0].meta.get("PatientName") or "") for s in series.values()}
            first = next(iter(series.values())).slices[0].meta
            ctx.patient = hint(tidy_name(first.get("PatientName")), first.get("PatientBirthDate"), first.get("PatientSex"))
            drafts: list[Draft] = []
            for n, s in enumerate(series.values()):
                ctx.check()
                ctx.progress(0.6 + 0.35 * n / len(series), "Making previews…")
                ordered = _order(s)
                m = ordered[len(ordered) // 2].meta
                mod = (m.get("Modality") or "").upper()
                picks = [ordered[len(ordered) // 2]]
                if mod in ("CT", "MR", "PT", "NM") and len(ordered) >= 3:
                    picks = [ordered[len(ordered) // 4], ordered[len(ordered) // 2], ordered[(3 * len(ordered)) // 4]]
                images = []
                rep_bytes = None
                for p in picks:
                    try:
                        data = src.read(src.by_name(p.where)) if not single else ctx.path.read_bytes()
                        ds = pydicom.dcmread(io.BytesIO(data), force=True)
                        images.append(to_png8(ds))
                        if p is ordered[len(ordered) // 2]:
                            rep_bytes = data
                    except Exception:
                        continue
                if single and ctx.file_id:
                    fid = ctx.file_id
                elif rep_bytes is not None:
                    fid = ctx.vault.add_file(rep_bytes, original_name=f"{series_title(m)}.dcm",
                                             mime="application/dicom", kind="dicom").id
                else:
                    fid = ctx.file_id
                if images and fid:
                    preview = images[0] if len(images) == 1 else montage(images)
                    ctx.vault.set_file_preview(fid, _png(preview))
                when = plausible(parse_when(f"{m.get('StudyDate') or ''}{str(m.get('StudyTime') or '')[:6]}"
                                            if m.get("StudyTime") and m.get("StudyDate") else m.get("StudyDate")))
                count = sum(int(sl.meta.get("NumberOfFrames") or 1) for sl in s.slices)
                desc = clean_text(m.get("SeriesDescription") or "")
                summary = f"{MODALITY.get(mod, mod or 'Imaging')}, {count} image{'s' if count != 1 else ''}"
                if desc:
                    summary += f" ({desc})"
                drafts.append(Draft(
                    kind="imaging", title=series_title(m), summary=summary, occurred_at=when,
                    status="completed", provider=clean_text(m.get("InstitutionName")) or None, file_id=fid,
                    search_text=" ".join(str(x) for x in (m.get("StudyDescription"), desc, m.get("BodyPartExamined"), mod) if x),
                    detail={
                        "modality": mod or None, "study": m.get("StudyDescription"), "series": desc or None,
                        "body_part": m.get("BodyPartExamined"), "images": count,
                        "size": f"{m.get('Columns')}x{m.get('Rows')}" if m.get("Rows") else None,
                        "slice_thickness": m.get("SliceThickness"), "manufacturer": m.get("Manufacturer"),
                        "series_number": m.get("SeriesNumber"), "study_uid": m.get("StudyInstanceUID"),
                        "series_uid": s.uid, "archive_file_id": ctx.file_id if not single else None,
                        "preview_slices": len(images) or None,
                    },
                    key=f"dicom|{s.uid}",
                ))
            if len(drafts) == 1:
                n = drafts[0].detail.get("images") or 1
                ctx.title = f"{drafts[0].title}, {n} image{'s' if n != 1 else ''}"
            else:
                ctx.title = f"Imaging disc, {len(drafts)} scans"
            commit_drafts(ctx, _not_smaller(ctx, drafts))
            notes = []
            if len([p for p in patients if p]) > 1:
                notes.append(f"These images name {len([p for p in patients if p])} different people. "
                             "You can move any of them to the right person.")
            if skipped:
                notes.append(f"{skipped} file{'s' if skipped != 1 else ''} could not be read and {'were' if skipped != 1 else 'was'} skipped.")
            ctx.note = " ".join(notes) or None
        finally:
            src.close()


def _not_smaller(ctx: JobContext, drafts: list[Draft]) -> list[Draft]:
    """Never let a part of a study replace the whole: re-adding one slice of a 24-image CT
    keeps the 24-image record as it is (it is counted as already in MEDIKA)."""
    from medika.contracts import RecordQuery

    have: dict[str, int] = {}
    cursor = None
    while True:
        page = ctx.vault.list_records(RecordQuery(member_id=ctx.member_id, kinds=["imaging"], limit=500, cursor=cursor))
        for r in page.items:
            uid = (r.detail or {}).get("series_uid")
            if uid:
                have[uid] = max(have.get(uid, 0), int((r.detail or {}).get("images") or 0))
        cursor = page.next_cursor
        if not cursor:
            break
    keep = []
    for d in drafts:
        uid = d.detail.get("series_uid")
        if uid in have and have[uid] >= int(d.detail.get("images") or 0):
            ctx.already["images"] = ctx.already.get("images", 0) + 1
            continue
        keep.append(d)
    return keep


def _first(it: Iterator[Any], n: int) -> Iterator[Any]:
    for i, x in enumerate(it):
        if i >= n:
            return
        yield x


def _file_is_dicom(p: Path) -> bool:
    try:
        with open(p, "rb") as f:
            return is_dicom_head(f.read(132), p.name)
    except OSError:
        return False


def sniff_zip(path: Path) -> float:
    try:
        zf = safety.open_zip(path)
    except ImportProblem:
        return 0.0
    with zf:
        try:
            items = safety.entries(zf)
        except ImportProblem:
            return 0.0
        if any(e.basename.upper() == "DICOMDIR" for e in items):
            return 0.95
        sample = items[:200]
        dic = 0
        for e in sample:
            try:
                if is_dicom_head(safety.head_of_entry(zf, e, 132), e.name):
                    dic += 1
            except Exception:
                continue
        if sample and (dic / len(sample) >= 0.6 or dic >= 20):
            return 0.9
    return 0.0
