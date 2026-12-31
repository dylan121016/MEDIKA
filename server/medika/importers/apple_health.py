"""Apple Health ``export.zip`` (iPhone Health app → your picture → Export All Health Data).

Owner: importers. Format notes and sources: ``fixtures/public/apple_health/format_notes.txt``.

How it reads a multi-gigabyte export in constant memory:

- ``export.xml`` is streamed straight out of the zip (never unpacked to disk) through a
  small byte filter into expat's SAX interface: no element tree is ever built, so there is
  nothing to clear and memory does not grow with the file. (Design asked for iterparse with
  element clearing; SAX is the same idea without the tree, and is faster.)
- The byte filter drops the internal DTD (it is malformed in some iOS 16 exports and we
  never need it, which also rules out entity tricks), strips control characters that make
  some exports invalid XML, and repairs the iOS 16.0 ``WorkoutStatistics`` duplicate
  ``startDate`` bug.
- High-volume types (heart rate, steps, distance, energy, HRV, oxygen, breathing rate,
  sleep, exercise) become one ``vital`` per day. Sums are kept per source and the busiest
  source wins, so an iPhone and a Watch counting the same steps are not added together.
  Sleep is one record per night (by wake date), from the source with the most sleep.
  Memory is bounded by the number of days, not samples.
- Body measurements, blood pressure (paired from ``Correlation``), temperature, glucose
  (rolled up only on days with continuous-monitor volumes) and VO2 max are one record each.
- ``clinical-records/*.json`` go through the FHIR mapper; ``electrocardiograms/*.csv``
  become ECG records with a drawn preview; ``export_cda.xml`` and ``workout-routes/`` are
  ignored (the same data again, and maps).
- Dedupe keys use type + local day (+ time and value for single readings), never the file,
  so importing next month's export updates the same rows.
"""

from __future__ import annotations

import asyncio
import csv
import io
import re
import xml.parsers.expat as expat
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Any

from medika.contracts import PatientHint
from medika.importers import safety
from medika.importers.base import BaseImporter, ImportProblem, JobContext, UnsafeAssignment, commit_drafts
from medika.importers.common import Draft, bp_flag_for, clean_text, hint, lab_flag, parse_number, parse_when, who

CHUNK = 1024 * 1024
HK_Q = "HKQuantityTypeIdentifier"
HK_C = "HKCategoryTypeIdentifier"

# type -> (title, LOINC, how): how = "sum" | "mean" | "single"
TYPES: dict[str, tuple[str, str | None, str]] = {
    "StepCount": ("Steps", "55423-8", "sum"),
    "DistanceWalkingRunning": ("Walking and running distance", None, "sum"),
    "DistanceCycling": ("Cycling distance", None, "sum"),
    "FlightsClimbed": ("Flights climbed", None, "sum"),
    "ActiveEnergyBurned": ("Active energy", "41981-2", "sum"),
    "AppleExerciseTime": ("Exercise minutes", "55411-3", "sum"),
    "HeartRate": ("Heart rate", "8867-4", "mean"),
    "RestingHeartRate": ("Resting heart rate", "40443-4", "mean"),
    "WalkingHeartRateAverage": ("Walking heart rate", None, "mean"),
    "HeartRateVariabilitySDNN": ("Heart rate variability", "80404-7", "mean"),
    "OxygenSaturation": ("Oxygen saturation", "59408-5", "mean"),
    "RespiratoryRate": ("Breathing rate", "9279-1", "mean"),
    "VO2Max": ("Cardio fitness (VO2 max)", "60842-2", "single"),
    "BodyMass": ("Weight", "29463-7", "single"),
    "Height": ("Height", "8302-2", "single"),
    "BodyMassIndex": ("BMI", "39156-5", "single"),
    "BodyFatPercentage": ("Body fat", "41982-0", "single"),
    "LeanBodyMass": ("Lean body mass", None, "single"),
    "WaistCircumference": ("Waist", "8280-0", "single"),
    "BodyTemperature": ("Temperature", "8310-5", "single"),
    "BasalBodyTemperature": ("Basal body temperature", None, "single"),
    "BloodGlucose": ("Blood glucose", "2339-0", "glucose"),
}
FRACTION_TYPES = {"OxygenSaturation", "BodyFatPercentage"}  # exported as 0.97 with unit "%"
FLAG_ROLLUPS = {"RestingHeartRate", "OxygenSaturation"}  # daily means worth flagging
GLUCOSE_SINGLE_MAX = 12  # more readings a day than this = a continuous monitor: roll up
SLEEP_ASLEEP = {
    "HKCategoryValueSleepAnalysisAsleep", "HKCategoryValueSleepAnalysisAsleepUnspecified",
    "HKCategoryValueSleepAnalysisAsleepCore", "HKCategoryValueSleepAnalysisAsleepDeep",
    "HKCategoryValueSleepAnalysisAsleepREM",
}
SLEEP_STAGE = {
    "HKCategoryValueSleepAnalysisAsleepCore": "core", "HKCategoryValueSleepAnalysisAsleepDeep": "deep",
    "HKCategoryValueSleepAnalysisAsleepREM": "rem", "HKCategoryValueSleepAnalysisAwake": "awake",
    "HKCategoryValueSleepAnalysisInBed": "in_bed",
}
WORKOUT_NAMES = {
    "Running": "Running", "Walking": "Walking", "Cycling": "Cycling", "Swimming": "Swimming",
    "Yoga": "Yoga", "Hiking": "Hiking", "FunctionalStrengthTraining": "Strength training",
    "TraditionalStrengthTraining": "Strength training", "HighIntensityIntervalTraining": "HIIT",
    "Elliptical": "Elliptical", "Rowing": "Rowing", "Dance": "Dance", "Pilates": "Pilates",
    "CoreTraining": "Core training", "MixedCardio": "Cardio", "Tennis": "Tennis",
    "Soccer": "Soccer", "Basketball": "Basketball", "Golf": "Golf", "StairClimbing": "Stairs",
    "CrossTraining": "Cross training", "Cooldown": "Cooldown", "Other": "Workout",
}


# ---------------------------------------------------------------- finding the export


@dataclass
class ExportSource:
    """Where the export's parts are: a zip, a folder, or a bare export.xml."""

    path: Path
    zf: zipfile.ZipFile | None = None
    xml_entry: safety.Entry | None = None
    xml_path: Path | None = None
    clinical: list[Any] = field(default_factory=list)  # Entry or Path
    ecgs: list[Any] = field(default_factory=list)

    @property
    def xml_size(self) -> int:
        if self.xml_entry is not None:
            return self.xml_entry.size
        return self.xml_path.stat().st_size if self.xml_path else 0

    def open_xml(self) -> IO[bytes]:
        if self.zf is not None and self.xml_entry is not None:
            return safety.open_entry(self.zf, self.xml_entry)  # type: ignore[return-value]
        assert self.xml_path is not None
        return open(self.xml_path, "rb")

    def read(self, item: Any) -> bytes:
        if self.zf is not None:
            return safety.read_entry(self.zf, item, 64 * 1024**2)
        return Path(item).read_bytes()

    def name_of(self, item: Any) -> str:
        return item.basename if isinstance(item, safety.Entry) else Path(item).name

    def close(self) -> None:
        if self.zf is not None:
            self.zf.close()


def _is_health_head(head: bytes) -> bool:
    return b"<HealthData" in head or b"DOCTYPE HealthData" in head


def _xml_candidates(names: list[str]) -> list[str]:
    """export.xml (or its localised name), never export_cda.xml; inside apple_health_export
    first, then anything at the top level."""
    xs = [n for n in names if n.lower().endswith(".xml") and not n.lower().endswith("export_cda.xml")
          and "/workout-routes/" not in n.lower()]
    xs.sort(key=lambda n: (0 if n.lower().endswith("/export.xml") or n.lower() == "export.xml" else 1, n.count("/"), n))
    return xs


def find_export(path: Path) -> ExportSource | None:
    if path.is_dir():
        files = list(safety.walk_folder(path))
        rel = {f.relative_to(path).as_posix(): f for f in files}
        for name in _xml_candidates(list(rel)):
            with open(rel[name], "rb") as fh:
                if _is_health_head(fh.read(8192)):
                    src = ExportSource(path, xml_path=rel[name])
                    base = name.rsplit("/", 1)[0] + "/" if "/" in name else ""
                    src.clinical = [rel[n] for n in sorted(rel) if n.startswith(base + "clinical-records/") and n.lower().endswith(".json")]
                    src.ecgs = [rel[n] for n in sorted(rel) if n.startswith(base + "electrocardiograms/") and n.lower().endswith(".csv")]
                    return src
        return None
    try:
        with open(path, "rb") as fh:
            head = fh.read(8192)
    except OSError:
        return None
    if head[:4] != b"PK\x03\x04":
        return ExportSource(path, xml_path=path) if _is_health_head(head) else None
    zf = safety.open_zip(path)
    items = safety.entries(zf)
    by_name = {e.name: e for e in items}
    for name in _xml_candidates(list(by_name))[:12]:
        e = by_name[name]
        try:
            h = safety.head_of_entry(zf, e, 8192)
        except Exception:
            continue
        if _is_health_head(h):
            base = name.rsplit("/", 1)[0] + "/" if "/" in name else ""
            src = ExportSource(path, zf=zf, xml_entry=e)
            src.clinical = [by_name[n] for n in sorted(by_name)
                            if n.startswith(base + "clinical-records/") and n.lower().endswith(".json")]
            src.ecgs = [by_name[n] for n in sorted(by_name)
                        if n.startswith(base + "electrocardiograms/") and n.lower().endswith(".csv")]
            return src
    zf.close()
    return None


# ---------------------------------------------------------------- the byte filter

_CONTROL_BYTES = bytes([*range(0, 9), 11, 12, *range(14, 32)])
_DUP_START = re.compile(rb'(<WorkoutStatistics\b[^>]*?\bstartDate="[^"]*")([^>]*?)\bstartDate=')


class _Filter:
    """Yields cleaned chunks of export.xml: no DOCTYPE, no control bytes, no duplicate
    startDate in WorkoutStatistics. Chunks end at a '>' so tags are never split."""

    def __init__(self, raw: IO[bytes]) -> None:
        self.raw = raw
        self.consumed = 0  # raw bytes read so far (for honest progress)

    def __iter__(self) -> Iterator[bytes]:
        carry = b""
        doctype_done = False
        while True:
            block = self.raw.read(CHUNK)
            self.consumed += len(block)
            data = carry + block
            if not block:
                if data:
                    yield self._clean(data)
                return
            if not doctype_done:
                i = data.find(b"<!DOCTYPE")
                if i == -1:
                    if b"<HealthData" in data or len(data) > 4 * CHUNK:
                        doctype_done = True
                    else:
                        carry = data
                        continue
                else:
                    j = data.find(b"]>", i)
                    if j == -1:
                        j2 = data.find(b">", i)  # a DOCTYPE without an internal subset
                        if j2 != -1 and b"[" not in data[i:j2]:
                            data = data[:i] + data[j2 + 1:]
                            doctype_done = True
                        elif len(data) > 4 * CHUNK:
                            raise ImportProblem("This Health export looks damaged. Try exporting it again.")
                        else:
                            carry = data
                            continue
                    else:
                        data = data[:i] + data[j + 2:]
                        doctype_done = True
            cut = data.rfind(b">")
            if cut == -1:
                carry = data
                continue
            out, carry = data[: cut + 1], data[cut + 1:]
            yield self._clean(out)

    @staticmethod
    def _clean(b: bytes) -> bytes:
        b = b.translate(None, _CONTROL_BYTES)
        if b"<WorkoutStatistics" in b:
            b = _DUP_START.sub(rb"\1\2endDate=", b)
        return b


# ---------------------------------------------------------------- aggregation


def _num(s: str | None) -> float | None:
    if s is None:
        return None
    try:
        return float(s)
    except ValueError:
        return parse_number(s.replace(",", "."))


_EPOCH_CACHE: dict[str, float] = {}


def _epoch(s: str) -> float | None:
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S %z").timestamp()
    except ValueError:
        w = parse_when(s)
        if not w:
            return None
        try:
            return datetime.fromisoformat(w).timestamp()
        except ValueError:
            return None


def _norm_unit(t: str, unit: str | None, value: float) -> tuple[float, str | None]:
    """Apple's units -> what labcatalog understands (values converted only where needed)."""
    u = unit or ""
    if t in FRACTION_TYPES and u == "%" and value <= 1.0:
        return value * 100.0, "%"
    if u.startswith("mmol<") and u.endswith(">/L"):
        return value, "mmol/L"
    if u == "ft":
        return value * 12.0, "in"
    if u == "st":
        return value * 14.0, "lb"
    if u == "count/min":
        return value, "/min"
    if u == "count" and t in ("StepCount", "FlightsClimbed"):
        return value, None
    if u == "Cal":
        return value, "kcal"
    if u == "count" and t == "BodyMassIndex":
        return value, "kg/m2"
    if u == "degF":
        return value, "°F"
    if u == "degC":
        return value, "°C"
    return value, unit


class _Mean:
    __slots__ = ("n", "total", "lo", "hi", "unit", "sources")

    def __init__(self) -> None:
        self.n, self.total, self.lo, self.hi, self.unit = 0, 0.0, float("inf"), float("-inf"), None
        self.sources: set[str] = set()

    def add(self, v: float, unit: str | None, src: str) -> None:
        self.n += 1
        self.total += v
        self.lo = min(self.lo, v)
        self.hi = max(self.hi, v)
        self.unit = self.unit or unit
        if len(self.sources) < 8:
            self.sources.add(src)


class Aggregator:
    """Everything the parser accumulates. Bounded by days x types, not by samples."""

    def __init__(self, emit: Callable[[Draft], None], *, sex: str | None = None,
                 birth_date: str | None = None) -> None:
        self.emit = emit
        self.sex = sex
        self.birth = birth_date
        self.sums: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        self.sum_units: dict[str, str | None] = {}
        self.means: dict[tuple[str, str], _Mean] = {}
        self.glucose_raw: dict[str, list[tuple[str, float, str | None, str]]] = defaultdict(list)
        self.sleep: dict[tuple[str, str], list[tuple[float, float, str]]] = defaultdict(list)
        self.workouts: dict[str, list[tuple[str, float, float | None, float | None]]] = defaultdict(list)
        self.activity: dict[str, dict[str, Any]] = {}
        self.bp: dict[tuple[str, str], dict[str, Any]] = {}
        self._recent: dict[tuple[str, str], tuple[str, set]] = {}  # (type, source) -> (day, seen)
        self.me: dict[str, str] = {}
        self.records = 0
        self.min_day: str | None = None
        self.max_day: str | None = None

    # -- one Record (top level or inside a Correlation)
    def record(self, a: dict[str, str]) -> None:
        typ = a.get("type", "")
        self.records += 1
        if typ.startswith(HK_Q):
            t = typ[len(HK_Q):]
        elif typ == HK_C + "SleepAnalysis":
            self._sleep(a)
            return
        else:
            return
        if t in ("BloodPressureSystolic", "BloodPressureDiastolic"):
            self._bp_part(a, t)
            return
        spec = TYPES.get(t)
        if spec is None:
            return
        v = _num(a.get("value"))
        start = a.get("startDate") or ""
        if v is None or len(start) < 10:
            return
        day = start[:10]
        src = a.get("sourceName") or "?"
        v, unit = _norm_unit(t, a.get("unit"), v)
        how = spec[2]
        self._days(day)
        if how == "sum":
            k = (t, src)
            sig = (start, a.get("endDate"), v)
            rec = self._recent.get(k)
            if rec is None or rec[0] != day:
                rec = (day, set())
                self._recent[k] = rec
            if sig in rec[1]:
                return  # an exact duplicate sample
            rec[1].add(sig)
            self.sums[(t, day)][src] += v
            self.sum_units.setdefault(t, unit)
        elif how == "mean":
            m = self.means.get((t, day))
            if m is None:
                m = self.means[(t, day)] = _Mean()
            m.add(v, unit, src)
        elif how == "glucose":
            m = self.means.get((t, day))
            if m is None:
                m = self.means[(t, day)] = _Mean()
            m.add(v, unit, src)
            raw = self.glucose_raw[day]
            if len(raw) <= GLUCOSE_SINGLE_MAX:
                raw.append((start, v, unit, src))
        else:
            self.emit(self._single(t, spec, a, v, unit))

    def _days(self, day: str) -> None:
        if self.min_day is None or day < self.min_day:
            self.min_day = day
        if self.max_day is None or day > self.max_day:
            self.max_day = day

    def _single(self, t: str, spec: tuple[str, str | None, str], a: dict[str, str], v: float,
                unit: str | None) -> Draft:
        title, code, _ = spec
        when = parse_when(a.get("startDate"))
        flag = lab_flag(v, None, None, title=title, code=code, unit=unit, kind="vital",
                        sex=self.sex, birth_date=self.birth, when=a.get("startDate"))
        return Draft(
            kind="vital", title=title, code_system="LOINC" if code else None, code=code,
            occurred_at=when, value_num=round(v, 2), unit=unit, flag=flag,  # type: ignore[arg-type]
            detail={"source": a.get("sourceName")},
            key=f"ah|{t}|{a.get('startDate')}|{v:.4g}",
        )

    def _bp_part(self, a: dict[str, str], t: str) -> None:
        start = a.get("startDate") or ""
        k = (start, a.get("sourceName") or "?")
        slot = self.bp.setdefault(k, {})
        v = _num(a.get("value"))
        if v is not None:
            slot["s" if t.endswith("Systolic") else "d"] = v

    def _sleep(self, a: dict[str, str]) -> None:
        val = a.get("value", "")
        s, e = a.get("startDate"), a.get("endDate")
        if not s or not e:
            return
        stage = "asleep" if val in SLEEP_ASLEEP else SLEEP_STAGE.get(val)
        if stage is None:
            return
        es, ee = _epoch(s), _epoch(e)
        if es is None or ee is None or ee <= es or ee - es > 86400:
            return
        night = e[:10]  # sleep belongs to the morning you wake up
        detail_stage = SLEEP_STAGE.get(val, "asleep")
        self.sleep[(night, a.get("sourceName") or "?")].append((es, ee, detail_stage if stage == "asleep" else stage))
        self._days(night)

    def workout(self, a: dict[str, str], stats: dict[str, tuple[float, str | None]]) -> None:
        start = a.get("startDate") or ""
        if len(start) < 10:
            return
        kind = (a.get("workoutActivityType") or "").replace("HKWorkoutActivityType", "")
        name = WORKOUT_NAMES.get(kind) or re.sub(r"(?<!^)(?=[A-Z])", " ", kind).capitalize() or "Workout"
        dur = _num(a.get("duration"))
        if dur is not None and (a.get("durationUnit") or "min") == "s":
            dur /= 60
        if dur is None:
            es, ee = _epoch(start), _epoch(a.get("endDate") or "")
            dur = (ee - es) / 60 if es and ee else None
        dist = _num(a.get("totalDistance"))
        dunit = a.get("totalDistanceUnit")
        if dist is None:
            for k, (v, u) in stats.items():
                if k.startswith("Distance"):
                    dist, dunit = v, u
        energy = _num(a.get("totalEnergyBurned"))
        if energy is None and "ActiveEnergyBurned" in stats:
            energy = stats["ActiveEnergyBurned"][0]
        self.workouts[start[:10]].append((name, dur or 0.0, dist, energy, dunit))  # type: ignore[arg-type]
        self._days(start[:10])

    def activity_summary(self, a: dict[str, str]) -> None:
        day = a.get("dateComponents")
        if not day or len(day) < 10:
            return
        self.activity[day[:10]] = a
        self._days(day[:10])

    def correlation(self, a: dict[str, str], parts: list[dict[str, str]]) -> None:
        if a.get("type") != "HKCorrelationTypeIdentifierBloodPressure":
            return
        for p in parts:
            t = (p.get("type") or "")[len(HK_Q):]
            if t in ("BloodPressureSystolic", "BloodPressureDiastolic"):
                # The same readings appear again at the top level: one slot per time+source
                self._bp_part({**p, "startDate": a.get("startDate") or p.get("startDate", "")}, t)

    # -- the end: daily roll-ups
    def finish(self) -> None:
        # Apple's own daily activity figures win over our sums for those days.
        auth: dict[tuple[str, str], tuple[float, str | None]] = {}
        for day, a in self.activity.items():
            if (v := _num(a.get("activeEnergyBurned"))) is not None and v > 0:
                unit = "kcal" if a.get("activeEnergyBurnedUnit") in ("Cal", "kcal", None) else a.get("activeEnergyBurnedUnit")
                auth[("ActiveEnergyBurned", day)] = (v, unit)
            if (v := _num(a.get("appleExerciseTime"))) is not None and v > 0:
                auth[("AppleExerciseTime", day)] = (v, "min")
            if (v := _num(a.get("appleStandHours"))) is not None and v > 0:
                self.emit(Draft(kind="vital", title="Stand hours", occurred_at=day, value_num=v, unit="h",
                                detail={"goal": _num(a.get("appleStandHoursGoal"))},
                                key=f"ah|StandHours|{day}"))
        for (t, day), per_src in self.sums.items():
            title, code, _ = TYPES[t]
            if (t, day) in auth:
                continue
            src, v = max(per_src.items(), key=lambda kv: kv[1])
            self.emit(Draft(
                kind="vital", title=title, code_system="LOINC" if code else None, code=code,
                occurred_at=day, value_num=round(v, 2), unit=self.sum_units.get(t),
                summary=_sum_summary(title, v, self.sum_units.get(t), len(per_src)),
                detail={"daily": True, "source": src, "sources": sorted(per_src)[:8]},
                key=f"ah|{t}|{day}",
            ))
        for (t, day), (v, unit) in auth.items():
            title, code, _ = TYPES[t]
            self.emit(Draft(
                kind="vital", title=title, code_system="LOINC" if code else None, code=code,
                occurred_at=day, value_num=round(v, 2), unit=unit,
                summary=_sum_summary(title, v, unit, 1), detail={"daily": True, "source": "Activity"},
                key=f"ah|{t}|{day}",
            ))
        for (t, day), m in self.means.items():
            title, code, how = TYPES[t]
            if how == "glucose" and m.n <= GLUCOSE_SINGLE_MAX:
                for start, v, unit, src in self.glucose_raw.get(day, []):
                    self.emit(Draft(
                        kind="vital", title=title, code_system="LOINC", code=code,
                        occurred_at=parse_when(start), value_num=round(v, 2), unit=unit,
                        flag=lab_flag(v, None, None, title="Glucose", code="2339-0", unit=unit, kind="vital",  # type: ignore[arg-type]
                                      sex=self.sex, birth_date=self.birth, when=start),
                        detail={"source": src}, key=f"ah|{t}|{start}|{v:.4g}",
                    ))
                continue
            avg = m.total / m.n
            flag = None
            if t in FLAG_ROLLUPS:
                flag = lab_flag(avg, None, None, title=title, code=code, unit=m.unit, kind="vital",
                                sex=self.sex, birth_date=self.birth, when=day)
            self.emit(Draft(
                kind="vital", title=title, code_system="LOINC" if code else None, code=code,
                occurred_at=day, value_num=round(avg, 2), unit=m.unit, flag=flag,  # type: ignore[arg-type]
                summary=f"Average {avg:.0f}, lowest {m.lo:.0f}, highest {m.hi:.0f} ({m.n:,} readings)"
                if m.n > 1 else None,
                detail={"daily": True, "min": round(m.lo, 2), "max": round(m.hi, 2), "readings": m.n,
                        "sources": sorted(m.sources)},
                key=f"ah|{t}|{day}",
            ))
        self._finish_sleep()
        for day, ws in self.workouts.items():
            total = sum(w[1] for w in ws)
            parts = []
            for name, dur, dist, energy, dunit in ws:
                bit = f"{name} {dur:.0f} min"
                if dist:
                    bit += f", {dist:.1f} {dunit or ''}".rstrip()
                parts.append(bit)
            self.emit(Draft(
                kind="vital", title="Workouts", occurred_at=day, value_num=round(total, 1), unit="min",
                summary="; ".join(parts),
                detail={"daily": True, "workouts": [
                    {"type": n, "minutes": round(d, 1), "distance": dist, "distance_unit": du, "energy": e}
                    for n, d, dist, e, du in ws]},
                key=f"ah|Workouts|{day}",
            ))
        for (start, src), bp in self.bp.items():
            s, d = bp.get("s"), bp.get("d")
            if s is None or d is None:
                continue
            text = f"{s:g}/{d:g}"
            self.emit(Draft(
                kind="vital", title="Blood pressure", code_system="LOINC", code="85354-9",
                occurred_at=parse_when(start), value_num=s, value_text=text, unit="mmHg",
                flag=bp_flag_for(s, d, birth_date=self.birth, when=start),
                detail={"systolic": s, "diastolic": d, "source": src},  # type: ignore[arg-type]
                key=f"ah|BloodPressure|{start}|{text}",
            ))

    def _finish_sleep(self) -> None:
        nights: dict[str, list[tuple[str, list[tuple[float, float, str]]]]] = defaultdict(list)
        for (night, src), ivs in self.sleep.items():
            nights[night].append((src, ivs))
        for night, by_src in nights.items():
            best = None
            for src, ivs in by_src:
                asleep = _union([(s, e) for s, e, st in ivs if st not in ("awake", "in_bed")])
                if best is None or asleep > best[1]:
                    best = (src, asleep, ivs)
            if best is None:
                continue
            src, asleep, ivs = best
            in_bed = _union([(s, e) for s, e, st in ivs if st == "in_bed"])
            if asleep <= 0 and in_bed <= 0:
                continue
            stages = {st: round(_union([(s, e) for s, e, x in ivs if x == st]) / 3600, 2)
                      for st in ("core", "deep", "rem", "awake")}
            hours = asleep / 3600 if asleep > 0 else in_bed / 3600
            self.emit(Draft(
                kind="vital", title="Sleep", code_system="LOINC", code="93832-4", occurred_at=night,
                value_num=round(hours, 2), unit="h",
                summary=f"{int(hours)} h {int(round((hours % 1) * 60))} min asleep"
                + (f" ({stages['deep']:.1f} h deep, {stages['rem']:.1f} h REM)" if stages["deep"] or stages["rem"] else ""),
                detail={"daily": True, "source": src, "in_bed_hours": round(in_bed / 3600, 2) or None,
                        **{f"{k}_hours": v for k, v in stages.items() if v}, "time_in_bed_only": asleep <= 0},
                key=f"ah|Sleep|{night}",
            ))


def _union(ivs: list[tuple[float, float]]) -> float:
    if not ivs:
        return 0.0
    ivs = sorted(ivs)
    total, cs, ce = 0.0, ivs[0][0], ivs[0][1]
    for s, e in ivs[1:]:
        if s > ce:
            total += ce - cs
            cs, ce = s, e
        else:
            ce = max(ce, e)
    return total + (ce - cs)


def _sum_summary(title: str, v: float, unit: str | None, sources: int) -> str | None:
    if title == "Steps":
        return f"{v:,.0f} steps"
    return None


# ---------------------------------------------------------------- the parser


class Parser:
    """SAX handlers over the filtered byte stream."""

    def __init__(self, agg: Aggregator) -> None:
        self.agg = agg
        self.in_corr: dict[str, str] | None = None
        self.corr_parts: list[dict[str, str]] = []
        self.in_workout: dict[str, str] | None = None
        self.workout_stats: dict[str, tuple[float, str | None]] = {}
        self.clinical_paths: list[str] = []

    def start(self, name: str, a: dict[str, str]) -> None:
        if name == "Record":
            if self.in_corr is not None:
                self.corr_parts.append(a)
                return
            if self.in_workout is not None:
                return  # v17: also top-level, counted there
            self.agg.record(a)
        elif name == "Correlation":
            self.in_corr, self.corr_parts = a, []
        elif name == "Workout":
            self.in_workout, self.workout_stats = a, {}
        elif name == "WorkoutStatistics" and self.in_workout is not None:
            t = (a.get("type") or "")[len(HK_Q):]
            v = _num(a.get("sum") or a.get("average"))
            if v is not None:
                self.workout_stats[t] = (v, a.get("unit"))
        elif name == "ActivitySummary":
            self.agg.activity_summary(a)
        elif name == "Me":
            self.agg.me = a
        elif name == "ClinicalRecord":
            if a.get("resourceFilePath"):
                self.clinical_paths.append(a["resourceFilePath"])

    def end(self, name: str) -> None:
        if name == "Correlation" and self.in_corr is not None:
            self.agg.correlation(self.in_corr, self.corr_parts)
            self.in_corr, self.corr_parts = None, []
        elif name == "Workout" and self.in_workout is not None:
            self.agg.workout(self.in_workout, self.workout_stats)
            self.in_workout = None

    def feed_all(self, stream: _Filter, on_chunk: Callable[[], None] | None = None) -> None:
        p = expat.ParserCreate()
        p.buffer_text = False
        p.StartElementHandler = self.start
        p.EndElementHandler = self.end
        p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)

        def no_entities(*_a: Any) -> None:
            raise ImportProblem("This Health export contains something unexpected, so MEDIKA stopped reading it.")

        p.EntityDeclHandler = no_entities
        try:
            for chunk in stream:
                p.Parse(chunk, False)
                if on_chunk:
                    on_chunk()
            p.Parse(b"", True)
        except expat.ExpatError as exc:
            if self.agg.records > 0:
                # A truncated or damaged tail: keep what was read, say so.
                raise _Partial(str(exc)) from exc
            raise ImportProblem("This Health export looks damaged. Try exporting it again from your iPhone.") from exc


class _Partial(Exception):
    pass


def read_me(src: ExportSource) -> dict[str, str]:
    """Just the <Me> element (date of birth, sex), reading at most a few MB."""
    found: dict[str, str] = {}

    class _Stop(Exception):
        pass

    def start(name: str, a: dict[str, str]) -> None:
        if name == "Me":
            found.update(a)
            raise _Stop
        if name in ("Record", "Workout", "Correlation"):
            raise _Stop

    p = expat.ParserCreate()
    p.StartElementHandler = start
    with src.open_xml() as raw:
        f = _Filter(raw)
        try:
            for i, chunk in enumerate(f):
                p.Parse(chunk, False)
                if i > 8:
                    break
        except (_Stop, expat.ExpatError):
            pass
    return found


# ---------------------------------------------------------------- ECG


def parse_ecg(data: bytes, name: str) -> tuple[Draft, bytes | None] | None:
    text = data.decode("utf-8-sig", "replace")
    head: dict[str, str] = {}
    samples: list[float] = []
    for row in csv.reader(io.StringIO(text)):
        if not row or not any(c.strip() for c in row):
            continue
        if len(row) == 1 or (len(row) >= 1 and not row[0].strip() and len(row) == 2 and not row[1].strip()):
            v = _num(row[0].strip()) if row[0].strip() else None
            if v is not None:
                samples.append(v)
            continue
        if samples:
            continue
        head[row[0].strip()] = ",".join(row[1:]).strip()
    when = parse_when(head.get("Recorded Date"))
    classification = clean_text(head.get("Classification")) or None
    rate = _num((re.match(r"\s*([\d.]+)", head.get("Sample Rate", "")) or [None, None])[1])
    if not when:
        return None
    png = draw_ecg(samples, rate or 512.0) if samples else None
    symptoms = clean_text(head.get("Symptoms")) or None
    summary = classification or "ECG"
    if symptoms:
        summary += f". Symptoms noted: {symptoms}"
    d = Draft(
        kind="imaging", title="ECG", summary=summary, occurred_at=when, status="completed",
        value_text=classification,
        detail={"lead": head.get("Lead"), "sample_rate": rate, "device": head.get("Device"),
                "software": head.get("Software Version"), "seconds": round(len(samples) / (rate or 512), 1) if samples else None,
                "source": "Apple Watch"},
        search_text=f"ECG {classification or ''} {symptoms or ''}",
        key=f"ah|ECG|{head.get('Recorded Date')}",
    )
    return d, png


def draw_ecg(samples: list[float], rate: float) -> bytes:
    """A paper-style strip: three rows of ten seconds."""
    from PIL import Image, ImageDraw

    px_per_s = 100
    rows = 3
    w, row_h = int(10 * px_per_s) + 40, 220
    img = Image.new("RGB", (w, rows * row_h + 20), (255, 250, 246))
    dr = ImageDraw.Draw(img)
    for x in range(20, w - 19, 20):  # 0.2 s grid
        dr.line([(x, 0), (x, img.height)], fill=(242, 214, 205) if (x - 20) % 100 else (230, 180, 165))
    for y in range(0, img.height, 20):
        dr.line([(0, y), (w, y)], fill=(242, 214, 205))
    per_row = int(10 * rate)
    ordered = sorted(samples) if samples else [0.0]
    med = ordered[len(ordered) // 2]
    reach = max(ordered[-1] - med, med - ordered[0], 1e-6)
    for r in range(rows):
        seg = samples[r * per_row:(r + 1) * per_row]
        if not seg:
            break
        mid = 20 + r * row_h + row_h // 2
        pts = []
        step = max(1, len(seg) // (10 * px_per_s * 2))
        for i in range(0, len(seg), step):
            x = 20 + i / rate * px_per_s
            y = mid - (seg[i] - med) / reach * (row_h * 0.45)
            pts.append((x, y))
        if len(pts) > 1:
            dr.line(pts, fill=(41, 45, 42), width=2)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------- the importer


def _clinical_records(src: ExportSource, ctx: JobContext | None = None) -> Iterator[dict]:
    """Read attached provider exports locally. A malformed entry has no usable facts."""
    from medika.importers import fhir

    for item in src.clinical:
        if ctx:
            ctx.check()
        try:
            yield from fhir.resources_from_bytes(src.read(item), src.name_of(item))
        except UnsafeAssignment:
            raise
        except (ImportProblem, ValueError):
            continue


def _identity(src: ExportSource, clinical: PatientHint | None = None) -> PatientHint | None:
    from medika.importers.identity import PatientCheck

    me = read_me(src)
    check = PatientCheck()
    check.observe(hint(None, me.get("HKCharacteristicTypeIdentifierDateOfBirth") or None,
                       me.get("HKCharacteristicTypeIdentifierBiologicalSex")))
    check.observe(clinical)
    return check.patient


class AppleHealthImporter(BaseImporter):
    name = "apple_health"
    source = "apple_health"
    heavy = True

    def sniff(self, path: Path) -> float:
        try:
            src = find_export(path)
        except ImportProblem:
            return 0.0
        if src is None:
            return 0.0
        src.close()
        return 0.99

    def identify(self, path: Path) -> PatientHint | None:
        src = find_export(path)
        if src is None:
            return None
        try:
            from medika.importers import fhir

            return _identity(src, fhir.check_patient(_clinical_records(src)))
        finally:
            src.close()

    async def run(self, ctx: JobContext) -> None:
        await asyncio.to_thread(self._run, ctx)

    def _run(self, ctx: JobContext) -> None:
        src = find_export(ctx.path)
        if src is None:
            raise ImportProblem("MEDIKA could not find the Health data in this file. "
                                "Make sure it is the export.zip from the Health app.")
        try:
            self._read(ctx, src)
        finally:
            src.close()

    def _read(self, ctx: JobContext, src: ExportSource) -> None:
        total = max(src.xml_size, 1)
        buf: list[Draft] = []

        def emit(d: Draft) -> None:
            buf.append(d)
            if len(buf) >= 2000:
                commit_drafts(ctx, buf)
                buf.clear()

        w = who(ctx.vault, ctx.member_id)
        # Validate all clinical identities before the streaming XML importer
        # can commit even the first batch of Health measurements.
        result = None
        if src.clinical:
            from medika.importers import fhir

            result = fhir.map_resources(_clinical_records(src, ctx), member_sex=w.sex, birth_date=w.birth_date)
            ctx.patient = _identity(src, result.patient)
        agg = Aggregator(emit, sex=w.sex, birth_date=w.birth_date)
        parser = Parser(agg)
        ctx.progress(0.01, "Opening your Health export…", force=True)
        partial = False
        with src.open_xml() as raw:
            stream = _Filter(raw)

            def tick() -> None:
                frac = min(stream.consumed / total, 1.0)
                ctx.progress(0.02 + 0.78 * frac, f"Reading your Health data… {int(frac * 100)}%")

            try:
                parser.feed_all(stream, tick)
            except _Partial:
                partial = True
        me = agg.me
        if me and ctx.patient is None:
            ctx.patient = hint(None, me.get("HKCharacteristicTypeIdentifierDateOfBirth") or None,
                               me.get("HKCharacteristicTypeIdentifierBiologicalSex"))
        ctx.progress(0.8, "Adding up each day…", force=True)
        agg.finish()
        commit_drafts(ctx, buf)
        buf.clear()
        if result is not None:
            ctx.progress(0.88, "Reading your health records…", force=True)
            for d in result.drafts:
                d.detail = {**d.detail, "via": "Health Records"}
            fhir.store_attachments(ctx, result)
            commit_drafts(ctx, result.drafts)
            ctx.review = any(d.held for d in result.drafts)
        if src.ecgs:
            ctx.progress(0.95, "Reading your ECGs…", force=True)
            ecg_drafts = []
            for item in src.ecgs:
                ctx.check()
                data = src.read(item)
                parsed = parse_ecg(data, src.name_of(item))
                if parsed is None:
                    continue
                d, png = parsed
                fref = ctx.vault.add_file(data, original_name=src.name_of(item), mime="text/csv", kind="other")
                if png:
                    ctx.vault.set_file_preview(fref.id, png)
                d.file_id = fref.id
                ecg_drafts.append(d)
            commit_drafts(ctx, ecg_drafts)
        if agg.records == 0 and not src.clinical and not src.ecgs:
            raise ImportProblem("This Health export has no data in it yet.")
        span = ""
        if agg.min_day and agg.max_day:
            span = f" from {agg.min_day[:4]} to {agg.max_day[:4]}" if agg.min_day[:4] != agg.max_day[:4] else f" from {agg.min_day[:4]}"
        ctx.note = f"Read {agg.records:,} Health measurements{span}, saved as daily summaries."
        ctx.title = "Apple Health export" + (f", {agg.min_day[:4]}" if agg.min_day and agg.min_day[:4] == (agg.max_day or "")[:4]
                                             else f", {agg.min_day[:4]} to {agg.max_day[:4]}" if agg.min_day and agg.max_day else "")
        if result and result.excluded_results:
            ctx.note += " Check your final reports for incomplete or unsupported observations left out of MEDIKA."
        if partial:
            ctx.note += " The end of the file was damaged, so the last part could not be read."
