"""Regenerate MEDIKA's generated test fixtures (synthetic data only).

    cd server && uv run --all-extras python ../fixtures/build.py          # everything small
    cd server && uv run --all-extras python ../fixtures/build.py --big PATH [--mb 520]

Deterministic: fixed seeds, fixed dates, reportlab invariant mode, so a rebuild produces the
same bytes and git shows no churn (except the password-protected PDF, whose AES salt is
random by design, and the HEIC, which macOS writes). Public samples in ``public/`` are fetched, not built; see
``README.md`` and ``public/SOURCES.json``.

The Apple Health writer is importable on its own (``write_apple_health``), stdlib only, so
tests can stream a 500 MB+ export to a temporary folder without keeping one in git.

Every generated document carries a visible "SYNTHETIC TEST DATA" line. The lab layouts
imitate the column structure of common US lab reports so the parsers meet realistic
tables; they are not copies of any real report and name no real patient.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import random
import shutil
import subprocess
import sys
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "generated"
PUBLIC = HERE / "public"
SYNTHETIC = "SAMPLE - SYNTHETIC TEST DATA - NOT A REAL REPORT"

PERSON = {"name": "Jane Q Doe", "last": "DOE", "first": "JANE", "dob": date(1984, 3, 9), "sex": "F"}


# ================================================================ zips with fixed timestamps

ZIP_TIME = (2026, 11, 15, 9, 0, 0)


def _zinfo(name: str, level: int | None = None) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(name, date_time=ZIP_TIME)
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    if level is not None:
        zi._compresslevel = level  # the attribute zipfile reads in Python 3.12
    return zi


def _put(zf: zipfile.ZipFile, name: str, data: "bytes | str | Path") -> None:
    """Add a member with a fixed timestamp (zipfile otherwise stamps the current time)."""
    if isinstance(data, Path):
        data = data.read_bytes()
    zf.writestr(_zinfo(name), data)


# ================================================================ Apple Health

# Our own DOCTYPE block, shaped like the one Apple writes at the top of export.xml (an internal
# subset with ELEMENT/ATTLIST declarations and a version comment). MEDIKA never reads it; it
# is here so the parser meets the same structure as a real export. Apple's own text is not
# copied (no licence). The "broken" one imitates the iOS 16.0 defects (an ATTLIST without its
# closing ">", a stray attribute line) that make strict XML parsers stop.
HEALTH_DOCTYPE = """<!DOCTYPE HealthData [
<!-- HealthKit Export Version: 17 (synthetic declaration written for MEDIKA's tests) -->
<!ELEMENT HealthData (ExportDate,Me,(Record|Correlation|Workout|ActivitySummary|ClinicalRecord)*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT ExportDate EMPTY>
<!ATTLIST ExportDate value CDATA #REQUIRED>
<!ELEMENT Me EMPTY>
<!ATTLIST Me
  HKCharacteristicTypeIdentifierDateOfBirth CDATA #REQUIRED
  HKCharacteristicTypeIdentifierBiologicalSex CDATA #REQUIRED
  HKCharacteristicTypeIdentifierBloodType CDATA #REQUIRED
  HKCharacteristicTypeIdentifierFitzpatrickSkinType CDATA #REQUIRED
  HKCharacteristicTypeIdentifierCardioFitnessMedicationsUse CDATA #IMPLIED>
<!ELEMENT Record ((MetadataEntry|HeartRateVariabilityMetadataList)*)>
<!ATTLIST Record
  type CDATA #REQUIRED unit CDATA #IMPLIED value CDATA #IMPLIED sourceName CDATA #REQUIRED
  sourceVersion CDATA #IMPLIED device CDATA #IMPLIED creationDate CDATA #IMPLIED
  startDate CDATA #REQUIRED endDate CDATA #REQUIRED>
<!ELEMENT MetadataEntry EMPTY>
<!ATTLIST MetadataEntry key CDATA #REQUIRED value CDATA #REQUIRED>
<!ELEMENT HeartRateVariabilityMetadataList (InstantaneousBeatsPerMinute*)>
<!ELEMENT InstantaneousBeatsPerMinute EMPTY>
<!ATTLIST InstantaneousBeatsPerMinute bpm CDATA #REQUIRED time CDATA #REQUIRED>
<!ELEMENT Correlation ((MetadataEntry|Record)*)>
<!ATTLIST Correlation type CDATA #REQUIRED sourceName CDATA #REQUIRED sourceVersion CDATA #IMPLIED
  device CDATA #IMPLIED creationDate CDATA #IMPLIED startDate CDATA #REQUIRED endDate CDATA #REQUIRED>
<!ELEMENT Workout ((MetadataEntry|WorkoutEvent|WorkoutRoute|WorkoutStatistics)*)>
<!ATTLIST Workout workoutActivityType CDATA #REQUIRED duration CDATA #IMPLIED durationUnit CDATA #IMPLIED
  sourceName CDATA #REQUIRED sourceVersion CDATA #IMPLIED device CDATA #IMPLIED
  creationDate CDATA #IMPLIED startDate CDATA #REQUIRED endDate CDATA #REQUIRED>
<!ELEMENT WorkoutEvent EMPTY>
<!ATTLIST WorkoutEvent type CDATA #REQUIRED date CDATA #REQUIRED duration CDATA #IMPLIED durationUnit CDATA #IMPLIED>
<!ELEMENT WorkoutStatistics EMPTY>
<!ATTLIST WorkoutStatistics type CDATA #REQUIRED startDate CDATA #REQUIRED endDate CDATA #REQUIRED
  average CDATA #IMPLIED minimum CDATA #IMPLIED maximum CDATA #IMPLIED sum CDATA #IMPLIED unit CDATA #IMPLIED>
<!ELEMENT WorkoutRoute ((MetadataEntry|FileReference)*)>
<!ATTLIST WorkoutRoute sourceName CDATA #REQUIRED sourceVersion CDATA #IMPLIED creationDate CDATA #IMPLIED
  startDate CDATA #REQUIRED endDate CDATA #REQUIRED>
<!ELEMENT FileReference EMPTY>
<!ATTLIST FileReference path CDATA #REQUIRED>
<!ELEMENT ActivitySummary EMPTY>
<!ATTLIST ActivitySummary dateComponents CDATA #IMPLIED activeEnergyBurned CDATA #IMPLIED
  activeEnergyBurnedGoal CDATA #IMPLIED activeEnergyBurnedUnit CDATA #IMPLIED appleMoveTime CDATA #IMPLIED
  appleMoveTimeGoal CDATA #IMPLIED appleExerciseTime CDATA #IMPLIED appleExerciseTimeGoal CDATA #IMPLIED
  appleStandHours CDATA #IMPLIED appleStandHoursGoal CDATA #IMPLIED>
<!ELEMENT ClinicalRecord EMPTY>
<!ATTLIST ClinicalRecord type CDATA #REQUIRED identifier CDATA #REQUIRED sourceName CDATA #REQUIRED
  sourceURL CDATA #REQUIRED fhirVersion CDATA #REQUIRED receivedDate CDATA #REQUIRED
  resourceFilePath CDATA #REQUIRED>
]>"""
HEALTH_DOCTYPE_BROKEN = HEALTH_DOCTYPE.replace(
    "<!ATTLIST ExportDate value CDATA #REQUIRED>", "<!ATTLIST ExportDate value CDATA #REQUIRED"
).replace("]>", "  device CDATA #IMPLIED\n<!ELEMENT MetadataEntry EMPTY>>\n]>")


def _tz_for(d: date) -> timezone:
    """US Pacific: DST until 2026-11-01 (first Sunday of November), PDT/PST otherwise."""
    y = d.year
    # second Sunday in March .. first Sunday in November
    mar = date(y, 3, 8 + (6 - date(y, 3, 8).weekday()) % 7)
    nov = date(y, 11, 1 + (6 - date(y, 11, 1).weekday()) % 7)
    return timezone(timedelta(hours=-7 if mar <= d < nov else -8))


def _ts(dt: datetime) -> str:
    """Apple's export format: 'yyyy-MM-dd HH:mm:ss Z' with the offset in force then."""
    tz = _tz_for(dt.date())
    off = tz.utcoffset(None)
    sign = "-" if off < timedelta(0) else "+"
    mins = abs(int(off.total_seconds())) // 60
    return dt.strftime("%Y-%m-%d %H:%M:%S") + f" {sign}{mins // 60:02d}{mins % 60:02d}"


WATCH = "Jane’s Apple Watch"  # Apple uses a curly apostrophe
PHONE = "Jane’s iPhone"
WATCH_DEV = ("&lt;&lt;HKDevice: 0x600002f1c0a0&gt;, name:Apple Watch, manufacturer:Apple Inc., "
             "model:Watch, hardware:Watch7,4, software:11.1&gt;")
PHONE_DEV = ("&lt;&lt;HKDevice: 0x600002f1c140&gt;, name:iPhone, manufacturer:Apple Inc., "
             "model:iPhone, hardware:iPhone17,1, software:27.1&gt;")


def _rec(typ: str, src: str, unit: str | None, value: str, start: datetime, end: datetime,
         dev: str | None = None, ver: str = "27.1", children: str = "") -> str:
    u = f' unit="{unit}"' if unit else ""
    d = f' device="{dev}"' if dev else ""
    attrs = (f'<Record type="{typ}" sourceName="{src}" sourceVersion="{ver}"{d}{u} '
             f'creationDate="{_ts(end + timedelta(seconds=40))}" startDate="{_ts(start)}" '
             f'endDate="{_ts(end)}" value="{value}"')
    if children:
        return f" {attrs}>\n{children} </Record>\n"
    return f" {attrs}/>\n"


def _day_records(d: date, rnd: random.Random, *, hr_every_min: int, rich: bool) -> list[str]:
    out: list[str] = []
    base = datetime(d.year, d.month, d.day)
    Q = "HKQuantityTypeIdentifier"
    # heart rate from the watch, all day
    for m in range(0, 24 * 60, hr_every_min):
        t = base + timedelta(minutes=m)
        hour = m / 60
        bpm = 58 + 14 * math.sin((hour - 4) / 24 * 2 * math.pi) + rnd.gauss(0, 4)
        if 7 <= hour < 7.6 and d.toordinal() % 2 == 0:
            bpm += 60  # morning run
        child = '  <MetadataEntry key="HKMetadataKeyHeartRateMotionContext" value="1"/>\n' if rich and m % 60 == 0 else ""
        out.append(_rec(Q + "HeartRate", WATCH, "count/min", f"{bpm:.0f}", t, t, WATCH_DEV, "11.1", child))
    # steps: iPhone and Watch both count the same walking (overlapping), hourly
    for h in range(8, 21):
        s = base + timedelta(hours=h)
        e = s + timedelta(minutes=55)
        steps = max(0, int(rnd.gauss(520, 180)))
        out.append(_rec(Q + "StepCount", PHONE, "count", str(steps), s, e, PHONE_DEV))
        out.append(_rec(Q + "StepCount", WATCH, "count", str(int(steps * 1.04)), s, e, WATCH_DEV, "11.1"))
        out.append(_rec(Q + "DistanceWalkingRunning", WATCH, "mi", f"{steps * 1.04 * 0.00045:.4f}", s, e, WATCH_DEV, "11.1"))
        out.append(_rec(Q + "ActiveEnergyBurned", WATCH, "Cal", f"{steps * 0.045:.3f}", s, e, WATCH_DEV, "11.1"))
    if not rich:
        return out
    out.append(_rec(Q + "RestingHeartRate", WATCH, "count/min", str(56 + rnd.randint(-3, 3)),
                    base + timedelta(hours=6), base + timedelta(hours=23, minutes=59), None, "11.1"))
    out.append(_rec(Q + "WalkingHeartRateAverage", WATCH, "count/min", str(98 + rnd.randint(-6, 6)),
                    base + timedelta(hours=8), base + timedelta(hours=20), None, "11.1"))
    for h in (2, 9, 15):
        t = base + timedelta(hours=h)
        beats = "".join(
            f'   <InstantaneousBeatsPerMinute bpm="{60 + rnd.randint(-5, 5)}" time="{(t + timedelta(seconds=i)).strftime("%I:%M:%S.00 %p")}"/>\n'
            for i in range(0, 50, 7))
        child = f"  <HeartRateVariabilityMetadataList>\n{beats}  </HeartRateVariabilityMetadataList>\n"
        out.append(_rec(Q + "HeartRateVariabilitySDNN", WATCH, "ms", f"{42 + rnd.gauss(0, 8):.3f}",
                        t, t + timedelta(minutes=1), WATCH_DEV, "11.1", child))
    for h in (1, 3, 5, 13):
        t = base + timedelta(hours=h, minutes=12)
        out.append(_rec(Q + "OxygenSaturation", WATCH, "%", f"{rnd.choice([0.95, 0.96, 0.97, 0.98, 0.99])}", t, t, WATCH_DEV, "11.1"))
    for h in range(0, 6):
        t = base + timedelta(hours=h, minutes=30)
        out.append(_rec(Q + "RespiratoryRate", WATCH, "count/min", f"{14 + rnd.gauss(0, 1):.1f}", t, t + timedelta(minutes=10), WATCH_DEV, "11.1"))
    out.append(_rec(Q + "FlightsClimbed", PHONE, "count", str(rnd.randint(2, 14)), base + timedelta(hours=12), base + timedelta(hours=12, minutes=30), PHONE_DEV))
    out.append(_rec(Q + "AppleExerciseTime", WATCH, "min", str(rnd.randint(10, 45)), base + timedelta(hours=7), base + timedelta(hours=7, minutes=40), WATCH_DEV, "11.1"))
    # sleep for the night ending this morning: iPhone in bed, Watch stages
    night_start = base - timedelta(hours=1, minutes=10)  # 22:50 the evening before
    out.append(_rec("HKCategoryTypeIdentifierSleepAnalysis", PHONE, None, "HKCategoryValueSleepAnalysisInBed",
                    night_start, base + timedelta(hours=7), PHONE_DEV))
    t = night_start + timedelta(minutes=20)
    cycle = ["AsleepCore", "AsleepDeep", "AsleepCore", "AsleepREM", "Awake"]
    while t < base + timedelta(hours=6, minutes=50):
        for stage in cycle:
            mins = {"AsleepCore": 35, "AsleepDeep": 22, "AsleepREM": 25, "Awake": 3}[stage] + rnd.randint(-5, 5)
            e = min(t + timedelta(minutes=mins), base + timedelta(hours=6, minutes=50))
            out.append(_rec("HKCategoryTypeIdentifierSleepAnalysis", WATCH, None,
                            f"HKCategoryValueSleepAnalysis{stage}", t, e, WATCH_DEV, "11.1"))
            t = e
            if t >= base + timedelta(hours=6, minutes=50):
                break
    # types MEDIKA ignores
    out.append(_rec(Q + "DietaryWater", PHONE, "mL", "500", base + timedelta(hours=10), base + timedelta(hours=10)))
    out.append(_rec(Q + "EnvironmentalAudioExposure", WATCH, "dBASPL", "62.1", base + timedelta(hours=11), base + timedelta(hours=11, minutes=30), WATCH_DEV, "11.1"))
    return out


def _bp(d: date, rnd: random.Random) -> str:
    t = datetime(d.year, d.month, d.day, 7, 45)
    s, dia = 124 + rnd.randint(-8, 10), 79 + rnd.randint(-6, 7)
    src = "Omron Connect"
    meta = '  <MetadataEntry key="HKWasUserEntered" value="0"/>\n'
    sys_r = _rec("HKQuantityTypeIdentifierBloodPressureSystolic", src, "mmHg", str(s), t, t, ver="9.2")
    dia_r = _rec("HKQuantityTypeIdentifierBloodPressureDiastolic", src, "mmHg", str(dia), t, t, ver="9.2")
    corr = (f' <Correlation type="HKCorrelationTypeIdentifierBloodPressure" sourceName="{src}" sourceVersion="9.2" '
            f'creationDate="{_ts(t)}" startDate="{_ts(t)}" endDate="{_ts(t)}">\n{meta}{dia_r}{sys_r} </Correlation>\n')
    # the same two readings also appear at the top level (by design, per the DTD)
    return corr + dia_r + sys_r


def _workout(d: date, rnd: random.Random) -> str:
    s = datetime(d.year, d.month, d.day, 7, 0)
    mins = 30 + rnd.randint(0, 12)
    e = s + timedelta(minutes=mins)
    dist = mins * 0.105
    return (
        f' <Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="{mins:.4f}" durationUnit="min" '
        f'sourceName="{WATCH}" sourceVersion="11.1" device="{WATCH_DEV}" creationDate="{_ts(e)}" startDate="{_ts(s)}" endDate="{_ts(e)}">\n'
        f'  <MetadataEntry key="HKIndoorWorkout" value="0"/>\n'
        f'  <WorkoutEvent type="HKWorkoutEventTypeSegment" date="{_ts(s)}" duration="{mins / 2:.4f}" durationUnit="min"/>\n'
        f'  <WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="{_ts(s)}" endDate="{_ts(e)}" sum="{mins * 10.2:.3f}" unit="Cal"/>\n'
        f'  <WorkoutStatistics type="HKQuantityTypeIdentifierDistanceWalkingRunning" startDate="{_ts(s)}" endDate="{_ts(e)}" sum="{dist:.4f}" unit="mi"/>\n'
        f'  <WorkoutRoute sourceName="{WATCH}" sourceVersion="11.1" creationDate="{_ts(e)}" startDate="{_ts(s)}" endDate="{_ts(e)}">\n'
        f'   <FileReference path="/workout-routes/route_{d.isoformat()}_7.00am.gpx"/>\n'
        f'  </WorkoutRoute>\n'
        f' </Workout>\n'
    )


def _activity(d: date, rnd: random.Random) -> str:
    return (f' <ActivitySummary dateComponents="{d.isoformat()}" activeEnergyBurned="{410 + rnd.randint(-80, 120)}.512" '
            f'activeEnergyBurnedGoal="450" activeEnergyBurnedUnit="Cal" appleMoveTime="0" appleMoveTimeGoal="0" '
            f'appleExerciseTime="{rnd.randint(15, 60)}" appleExerciseTimeGoal="30" appleStandHours="{rnd.randint(8, 14)}" appleStandHoursGoal="12"/>\n')


CLINICAL = [
    ("AllergyIntolerance", "1.0.2", {
        "resourceType": "AllergyIntolerance", "id": "ai-1", "status": "confirmed", "criticality": "CRITH",
        "substance": {"coding": [{"system": "http://snomed.info/sct", "code": "91935009", "display": "Allergy to peanuts"}], "text": "Peanuts"},
        "recordedDate": "2019-04-02", "category": "food",
        "reaction": [{"manifestation": [{"text": "Hives"}, {"text": "Throat swelling"}], "severity": "severe"}],
    }),
    ("Condition", "1.0.2", {
        "resourceType": "Condition", "id": "cond-1", "clinicalStatus": "active", "verificationStatus": "confirmed",
        "code": {"coding": [{"system": "http://snomed.info/sct", "code": "195967001", "display": "Asthma"}], "text": "Mild intermittent asthma"},
        "onsetDateTime": "2009-06-15", "dateRecorded": "2019-04-02",
    }),
    ("MedicationOrder", "1.0.2", {
        "resourceType": "MedicationOrder", "id": "mo-1", "status": "active", "dateWritten": "2025-02-11",
        "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "314076", "display": "lisinopril 10 MG Oral Tablet"}]},
        "dosageInstruction": [{"text": "Take 1 tablet by mouth once daily", "doseQuantity": {"value": 1, "unit": "tablet"}}],
        "prescriber": {"display": "Dr. Sample Physician"},
    }),
    ("Observation", "4.0.1", {
        "resourceType": "Observation", "id": "obs-ldl", "status": "final",
        "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory"}]}],
        "code": {"coding": [{"system": "http://loinc.org", "code": "13457-7", "display": "Cholesterol in LDL [Mass/volume] in Serum or Plasma by calculation"}], "text": "LDL Cholesterol"},
        "effectiveDateTime": "2026-05-12T08:20:00-07:00", "issued": "2026-05-13T06:00:00-07:00",
        "valueQuantity": {"value": 141, "unit": "mg/dL", "system": "http://unitsofmeasure.org", "code": "mg/dL"},
        "interpretation": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", "code": "H"}]}],
        "referenceRange": [{"high": {"value": 99, "unit": "mg/dL"}, "text": "0-99"}],
    }),
    ("MedicationRequest", "4.0.1", {
        "resourceType": "MedicationRequest", "id": "mr-1", "status": "active", "intent": "order",
        "authoredOn": "2026-05-20",
        "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "617312", "display": "atorvastatin 10 MG Oral Tablet"}], "text": "Atorvastatin 10 mg tablet"},
        "dosageInstruction": [{"text": "Take 1 tablet by mouth at bedtime", "timing": {"repeat": {"frequency": 1, "period": 1, "periodUnit": "d"}}}],
    }),
    ("Immunization", "4.0.1", {
        "resourceType": "Immunization", "id": "imm-1", "status": "completed",
        "vaccineCode": {"coding": [{"system": "http://hl7.org/fhir/sid/cvx", "code": "150", "display": "Influenza, injectable, quadrivalent, preservative free"}]},
        "occurrenceDateTime": "2026-10-04", "lotNumber": "FLU2026A",
    }),
]
CLINICAL_UUIDS = [
    "E2ADBBE1-41CE-43D5-9219-E8576CCDF3A0", "7B1E9C3A-55D2-4F0B-8E77-0C2B4F8D1A11",
    "0D4C3B2A-1F9E-4A8B-9C7D-6E5F4A3B2C1D", "9A8B7C6D-5E4F-4A3B-8C2D-1E0F9A8B7C6D",
    "3C2B1A0F-9E8D-4C7B-A6F5-E4D3C2B1A0F9", "5F4E3D2C-1B0A-4F9E-8D7C-6B5A4F3E2D1C",
]


def _ecg_csv() -> bytes:
    rnd = random.Random(7)
    lines = [
        "Name,Jane Doe", 'Date of Birth,"Mar 9, 1984"', "Recorded Date,2026-11-10 09:12:30 -0800",
        "Classification,Sinus Rhythm", "Symptoms,", "Software Version,2", 'Device,"Watch7,4"',
        "Sample Rate,512 hertz", ",", "Lead,Lead I", "Unit,µV", ",", ",",
    ]
    rate = 512
    for i in range(30 * rate):
        t = i / rate
        phase = (t * 1.15) % 1.0  # ~69 bpm
        v = 40 * math.exp(-((phase - 0.2) ** 2) / 0.002)  # P
        v += 900 * math.exp(-((phase - 0.35) ** 2) / 0.00008)  # R
        v -= 150 * math.exp(-((phase - 0.38) ** 2) / 0.0002)  # S
        v += 180 * math.exp(-((phase - 0.6) ** 2) / 0.004)  # T
        v += rnd.gauss(0, 6)
        lines.append(f"{v:.3f}")
    return ("\n".join(lines) + "\n").encode("utf-8")


EXPORT_CDA = """<?xml version="1.0" encoding="UTF-8"?>
<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
 <realmCode code="US"/>
 <typeId root="2.16.840.1.113883.1.3" extension="POCD_HD000040"/>
 <templateId root="2.16.840.1.113883.10.20.22.1.2"/>
 <title>Health Data Export</title>
 <recordTarget><patientRole><patient><name><given>Jane</given><family>Doe</family></name>
 <birthTime value="19840309"/></patient></patientRole></recordTarget>
 <component><structuredBody><component><section>
  <code code="8716-3" codeSystem="2.16.840.1.113883.6.1" displayName="Vital signs"/>
  <title>Vital Signs</title><text>HealthKit data</text>
 </section></component></structuredBody></component>
</ClinicalDocument>
"""

GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="Apple Health Export" xmlns="http://www.topografix.com/GPX/1/1">
 <trk><name>Route 2026-11-03 7:00am</name><trkseg>
  <trkpt lon="-122.000000" lat="37.000000"><ele>10.0</ele><time>2026-11-03T15:00:00Z</time></trkpt>
  <trkpt lon="-122.000500" lat="37.000400"><ele>10.5</ele><time>2026-11-03T15:00:10Z</time></trkpt>
 </trkseg></trk>
</gpx>
"""


def write_apple_health(dest: Path, *, start: date = date(2026, 10, 1), days: int = 46,
                       hr_every_min: int = 10, rich: bool = True, seed: int = 11,
                       target_bytes: int | None = None, folder: str = "apple_health_export",
                       xml_name: str = "export.xml", ios16_bug: bool = False,
                       compresslevel: int = 6) -> dict:
    """Stream a realistic Apple Health export.zip to ``dest``. With ``target_bytes`` it keeps
    adding days until export.xml reaches that size (for the big streaming test). Returns a
    few facts tests can assert against."""
    rnd = random.Random(seed)
    dtd = HEALTH_DOCTYPE_BROKEN if ios16_bug else HEALTH_DOCTYPE
    facts = {"days": 0, "records": 0, "bp": 0, "weights": 0, "first_day": start.isoformat(),
             "xml_bytes": 0, "steps": {}}
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=compresslevel, allowZip64=True) as zf:
        with zf.open(_zinfo(f"{folder}/{xml_name}", compresslevel), "w", force_zip64=True) as raw:
            w = io.BufferedWriter(raw, 1024 * 1024)
            size = 0

            def put(s: str) -> None:
                nonlocal size
                b = s.encode("utf-8")
                size += len(b)
                w.write(b)

            put('<?xml version="1.0" encoding="UTF-8"?>\n' + dtd + "\n")
            put('<HealthData locale="en_US">\n')
            put(f' <ExportDate value="{_ts(datetime.combine(start + timedelta(days=days), datetime.min.time()) + timedelta(hours=9))}"/>\n')
            put(' <Me HKCharacteristicTypeIdentifierDateOfBirth="1984-03-09" HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexFemale" '
                'HKCharacteristicTypeIdentifierBloodType="HKBloodTypeAPositive" HKCharacteristicTypeIdentifierFitzpatrickSkinType="HKFitzpatrickSkinTypeNotSet" '
                'HKCharacteristicTypeIdentifierCardioFitnessMedicationsUse="None"/>\n')
            d = start
            i = 0
            while True:
                if target_bytes is None and i >= days:
                    break
                if target_bytes is not None and size >= target_bytes:
                    break
                recs = _day_records(d, rnd, hr_every_min=hr_every_min, rich=rich)
                for r in recs:
                    put(r)
                facts["records"] += len(recs)
                if rich and i % 2 == 0:
                    put(_bp(d, rnd))
                    facts["bp"] += 1
                    facts["records"] += 2
                if rich and i % 3 == 0:
                    t = datetime(d.year, d.month, d.day, 6, 55)
                    put(_rec("HKQuantityTypeIdentifierBodyMass", "Withings", "lb", f"{152.4 - i * 0.05:.1f}", t, t, ver="7.1"))
                    facts["weights"] += 1
                    facts["records"] += 1
                if rich and i % 2 == 1:
                    put(_workout(d, rnd))
                if rich:
                    put(_activity(d, rnd))
                if rich and i == 0:
                    t = datetime(d.year, d.month, d.day, 9, 0)
                    put(_rec("HKQuantityTypeIdentifierHeight", "Health", "cm", "165", t, t, ver="27.1"))
                    put(_rec("HKQuantityTypeIdentifierBodyMassIndex", "Health", "count", "25.4", t, t, ver="27.1"))
                    put(_rec("HKQuantityTypeIdentifierBodyTemperature", "Health", "degF", "98.4", t, t, ver="27.1"))
                    # an exact duplicate sample (commonly seen in real exports)
                    dup = _rec("HKQuantityTypeIdentifierStepCount", PHONE, "count", "100",
                               datetime(d.year, d.month, d.day, 21, 10), datetime(d.year, d.month, d.day, 21, 20), PHONE_DEV)
                    put(dup + dup)
                    facts["records"] += 5
                if rich and i in (3, 4, 5):
                    for h in (7, 12, 18):
                        t = datetime(d.year, d.month, d.day, h, 5)
                        put(_rec("HKQuantityTypeIdentifierBloodGlucose", "Contour", "mg/dL", str(92 + h + i), t, t, ver="3.0"))
                        facts["records"] += 1
                if rich and i % 7 == 0:
                    t = datetime(d.year, d.month, d.day, 7, 40)
                    put(_rec("HKQuantityTypeIdentifierVO2Max", WATCH, "mL/min·kg", f"{36.5 + rnd.gauss(0, 0.6):.2f}", t, t, WATCH_DEV, "11.1"))
                    facts["records"] += 1
                if ios16_bug and i == 1:
                    t = datetime(d.year, d.month, d.day, 18, 0)
                    put(f' <Workout workoutActivityType="HKWorkoutActivityTypeYoga" duration="20" durationUnit="min" sourceName="{WATCH}" '
                        f'startDate="{_ts(t)}" endDate="{_ts(t + timedelta(minutes=20))}">\n'
                        f'  <WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="{_ts(t)}" startDate="{_ts(t + timedelta(minutes=20))}" sum="61" unit="Cal"/>\n'
                        f' </Workout>\n\x0b')
                d += timedelta(days=1)
                i += 1
            facts["days"] = i
            if rich:
                for (rt, ver, _res), uid in zip(CLINICAL, CLINICAL_UUIDS, strict=True):
                    put(f' <ClinicalRecord type="{rt}" identifier="{_res["id"]}" sourceName="Riverbend Health" '
                        f'sourceURL="https://fhir.riverbend.example/api/{rt}/{_res["id"]}" fhirVersion="{ver}" '
                        f'receivedDate="{_ts(datetime(2026, 11, 14, 12, 0))}" resourceFilePath="/clinical-records/{rt}-{uid}.json"/>\n')
            put("</HealthData>\n")
            w.flush()
            facts["xml_bytes"] = size
        if rich:
            for (rt, _ver, res), uid in zip(CLINICAL, CLINICAL_UUIDS, strict=True):
                _put(zf, f"{folder}/clinical-records/{rt}-{uid}.json", json.dumps(res, indent=2))
            _put(zf, f"{folder}/electrocardiograms/ecg_2026-11-10.csv", _ecg_csv())
            _put(zf, f"{folder}/export_cda.xml", EXPORT_CDA)
            _put(zf, f"{folder}/workout-routes/route_2026-10-02_7.00am.gpx", GPX)
    return facts


# ================================================================ PDFs (reportlab)


def _rl():
    from reportlab import rl_config

    rl_config.invariant = 1
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    return canvas, letter


def _footer(c, w):
    c.setFont("Helvetica", 7)
    c.setFillGray(0.35)
    c.drawString(36, 22, SYNTHETIC)
    c.drawRightString(w - 36, 22, "Page 1 of 1")
    c.setFillGray(0)


def quest_like(path: Path) -> None:
    canvas, letter = _rl()
    c = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter
    c.setTitle("Lab Report")
    c.setFont("Helvetica-Bold", 16)
    c.drawString(36, h - 50, "Quest Diagnostics")
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 36, h - 50, "Patient Report")
    y = h - 80
    cols = (36, 230, 420)
    c.setFont("Helvetica-Bold", 8.5)
    for x, t in zip(cols, ("Patient Information", "Specimen Information", "Client Information"), strict=True):
        c.drawString(x, y, t)
    c.setFont("Helvetica", 8.5)
    left = [f"{PERSON['last']}, {PERSON['first']}", "DOB: 03/09/1984      AGE: 42", "Gender: F",
            "Patient ID: 000111222"]
    mid = ["Specimen: NY000123A", "Requisition: 0001234", "Collected: 11/02/2026 / 08:15 EST",
           "Received: 11/02/2026 / 10:02 EST", "Reported: 11/03/2026 / 06:30 EST"]
    right = ["Client #: 99999999", "SAMPLE, PHYSICIAN", "100 MAIN STREET", "ANYTOWN, CA 90000"]
    for i in range(5):
        y -= 12
        for x, col in zip(cols, (left, mid, right), strict=True):
            if i < len(col):
                c.drawString(x, y, col[i])
    y -= 22
    c.drawString(36, y, "COMMENTS: FASTING: YES")
    y -= 24
    X = (36, 250, 330, 420, 560)
    c.setFont("Helvetica-Bold", 8.5)
    for x, t in zip(X, ("Test Name", "In Range", "Out Of Range", "Reference Range", "Lab"), strict=True):
        c.drawString(x, y, t)
    c.line(36, y - 3, w - 36, y - 3)
    rows = [
        ("LIPID PANEL, STANDARD", None),
        ("CHOLESTEROL, TOTAL", ("", "214 H", "<200 mg/dL")),
        ("HDL CHOLESTEROL", ("52", "", "> OR = 50 mg/dL")),
        ("TRIGLYCERIDES", ("145", "", "<150 mg/dL")),
        ("LDL-CHOLESTEROL", ("", "131 H", "mg/dL (calc)")),
        ("@Reference range: <100", None),
        ("CHOL/HDLC RATIO", ("4.1", "", "<5.0 (calc)")),
        ("NON HDL CHOLESTEROL", ("", "162 H", "<130 mg/dL (calc)")),
        ("HEMOGLOBIN A1c", ("", "5.9 H", "<5.7 % of total Hgb")),
        ("COMPREHENSIVE METABOLIC PANEL", None),
        ("GLUCOSE", ("92", "", "65-99 mg/dL")),
        ("UREA NITROGEN (BUN)", ("14", "", "7-25 mg/dL")),
        ("CREATININE", ("0.82", "", "0.50-1.03 mg/dL")),
        ("EGFR", ("91", "", "> OR = 60 mL/min/1.73m2")),
        ("SODIUM", ("139", "", "135-146 mmol/L")),
        ("POTASSIUM", ("4.2", "", "3.5-5.3 mmol/L")),
        ("CHLORIDE", ("103", "", "98-110 mmol/L")),
        ("CARBON DIOXIDE", ("25", "", "20-32 mmol/L")),
        ("CALCIUM", ("9.6", "", "8.6-10.4 mg/dL")),
        ("PROTEIN, TOTAL", ("7.1", "", "6.1-8.1 g/dL")),
        ("ALBUMIN", ("4.5", "", "3.6-5.1 g/dL")),
        ("ALT", ("19", "", "6-29 U/L")),
        ("AST", ("21", "", "10-30 U/L")),
        ("TSH", ("2.10", "", "0.40-4.50 mIU/L")),
        ("VITAMIN D,25-OH,TOTAL,IA", ("", "24 L", "30-100 ng/mL")),
    ]
    c.setFont("Helvetica", 8.5)
    for name, vals in rows:
        y -= 13
        if vals is None and name.startswith("@"):
            c.drawString(X[3], y, name[1:])
            continue
        if vals is None:
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(36, y, name)
            c.setFont("Helvetica", 8.5)
            continue
        c.drawString(46, y, name)
        for x, v in zip(X[1:4], vals, strict=True):
            if v:
                c.drawString(x, y, v)
        c.drawString(X[4], y, "01")
    y -= 30
    c.setFont("Helvetica", 7.5)
    c.drawString(36, y, "01  Sample Laboratory, 100 Main Street, Anytown, CA 90000  Laboratory Director: A. Sample, MD")
    _footer(c, w)
    c.showPage()
    c.save()


def labcorp_like(path: Path) -> None:
    canvas, letter = _rl()
    c = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 18)
    c.drawString(36, h - 50, "labcorp")
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(w - 36, h - 50, "Patient Report")
    c.setFont("Helvetica", 8.5)
    y = h - 80
    blocks = [
        (36, ["Patient Details", f"{PERSON['last']}, {PERSON['first']} Q", "DOB: 03/09/1984", "Age(y/m/d): 042/07/24", "Gender: F", "Patient ID: 00001234"]),
        (230, ["Physician Details", "SAMPLE, P", "100 Main Street", "Anytown, CA 90000"]),
        (400, ["Specimen Details", "Date Collected: 11/02/2026 0815 Local", "Date Received: 11/02/2026",
               "Date Entered: 11/02/2026", "Date Reported: 11/04/2026 0512 ET", "Specimen ID: 306-000-1234-0"]),
    ]
    for x, lines in blocks:
        yy = y
        for i, t in enumerate(lines):
            c.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 8.5)
            c.drawString(x, yy, t)
            yy -= 12
    y -= 90
    c.setFont("Helvetica", 8.5)
    c.drawString(36, y, "Ordered Items: CBC With Differential/Platelet; Lipid Panel; Hemoglobin A1c; TSH; Basic Metabolic Panel")
    y -= 24
    X = (36, 230, 300, 360, 470, 560)
    c.setFont("Helvetica-Bold", 8.5)
    for x, t in zip(X, ("TESTS", "RESULT", "FLAG", "UNITS", "REFERENCE INTERVAL", "LAB"), strict=True):
        c.drawString(x, y, t)
    c.line(36, y - 3, w - 36, y - 3)
    rows = [
        ("CBC With Differential/Platelet", None),
        ("WBC", "6.8", "", "x10E3/uL", "3.4-10.8"),
        ("RBC", "4.52", "", "x10E6/uL", "3.77-5.28"),
        ("Hemoglobin", "13.1", "", "g/dL", "11.1-15.9"),
        ("Hematocrit", "39.8", "", "%", "34.0-46.6"),
        ("MCV", "88", "", "fL", "79-97"),
        ("Platelets", "462", "High", "x10E3/uL", "150-450"),
        ("Lipid Panel", None),
        ("Cholesterol, Total", "221", "High", "mg/dL", "100-199"),
        ("Triglycerides", "160", "High", "mg/dL", "0-149"),
        ("HDL Cholesterol", "48", "", "mg/dL", ">39"),
        ("VLDL Cholesterol Cal", "29", "", "mg/dL", "5-40"),
        ("LDL Chol Calc (NIH)", "144", "High", "mg/dL", "0-99"),
        ("Hemoglobin A1c", "6.1", "High", "%", "4.8-5.6"),
        ("TSH", "1.950", "", "uIU/mL", "0.450-4.500"),
    ]
    c.setFont("Helvetica", 8.5)
    for r in rows:
        y -= 13
        if r[1] is None:
            c.setFont("Helvetica-Bold", 8.5)
            c.drawString(36, y, r[0])
            c.setFont("Helvetica", 8.5)
            continue
        name, val, flag, unit, ref = r
        c.drawString(46, y, name)
        c.drawString(X[1], y, val)
        if flag:
            c.drawString(X[2], y, flag)
        c.drawString(X[3], y, unit)
        c.drawString(X[4], y, ref)
        c.drawString(X[5], y, "01")
    # the newer layout: current and previous result side by side
    y -= 30
    Y2 = (36, 200, 300, 400, 470)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(36, y, "Basic Metabolic Panel (8)")
    y -= 14
    for x, t in zip(Y2, ("Test", "Current Result and Flag", "Previous Result and Date", "Units", "Reference Interval"), strict=True):
        c.drawString(x, y, t)
    c.line(36, y - 3, w - 36, y - 3)
    c.setFont("Helvetica", 8.5)
    for name, cur, prev, pdate, unit, ref in (
        ("Glucose 01", "102  High", "95", "05/12/2026", "mg/dL", "70-99"),
        ("BUN 01", "16", "14", "05/12/2026", "mg/dL", "6-24"),
        ("Creatinine 01", "0.91", "0.88", "05/12/2026", "mg/dL", "0.57-1.00"),
        ("eGFR", "82", "86", "05/12/2026", "mL/min/1.73", ">59"),
        ("Sodium 01", "140", "139", "05/12/2026", "mmol/L", "134-144"),
        ("Potassium 01", "4.4", "4.1", "05/12/2026", "mmol/L", "3.5-5.2"),
    ):
        y -= 13
        c.drawString(46, y, name)
        c.drawString(Y2[1], y, cur)
        c.drawString(Y2[2], y, prev)
        c.drawString(Y2[2] + 40, y, pdate)
        c.drawString(Y2[3], y, unit)
        c.drawString(Y2[4], y, ref)
    y -= 30
    c.setFont("Helvetica", 7.5)
    c.drawString(36, y, "01  Sample Lab Location, 100 Main Street, Anytown, CA 90000   Dir: A. Sample, MD   For inquiries, call 800-555-0100")
    _footer(c, w)
    c.showPage()
    c.save()


DISCHARGE = """Riverbend Community Hospital
Discharge Summary

Patient: Jane Q Doe          MRN: 00445566          DOB: 03/09/1984
Admission Date: 10/27/2026          Discharge Date: 10/30/2026
Attending: A. Sample, MD          Service: Internal Medicine

Discharge Diagnoses:
Principal: Community-acquired pneumonia, right lower lobe
Secondary: Type 2 diabetes mellitus
Secondary: Mild intermittent asthma

Allergies: Sulfa drugs (hives)

Hospital Course:
Ms. Doe came in with three days of fever, cough and shortness of breath. A chest X-ray showed
a right lower lobe infiltrate. She was treated with intravenous antibiotics, improved quickly,
and was switched to tablets on day two. Her blood sugar ran a little high during the stay and
her metformin was continued. She was walking comfortably on room air at discharge.

Labs at discharge:
WBC          9.8      x10E3/uL     3.4-10.8
Hemoglobin   12.9     g/dL         11.1-15.9
Glucose      148  H   mg/dL        70-99
Creatinine   0.90     mg/dL        0.57-1.00

Discharge Medications:
1. Amoxicillin-clavulanate 875-125 mg tablet, take 1 tablet by mouth twice daily for 5 days
2. Metformin 500 mg tablet, take 1 tablet by mouth twice daily with meals
3. Albuterol HFA 90 mcg inhaler, 2 puffs every 4 hours as needed for wheezing
4. Acetaminophen 500 mg tablet, 1 to 2 tablets every 6 hours as needed for fever

Follow-up:
See your primary care doctor within 1 week. Repeat chest X-ray in 6 weeks.
Return to the emergency department for trouble breathing, chest pain or fever over 102 F.
"""


def discharge_like(path: Path) -> None:
    canvas, letter = _rl()
    c = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter
    y = h - 50
    for i, line in enumerate(DISCHARGE.splitlines()):
        if i == 0:
            c.setFont("Helvetica-Bold", 14)
        elif i == 1:
            c.setFont("Helvetica-Bold", 12)
        elif line.endswith(":") and len(line) < 40:
            c.setFont("Helvetica-Bold", 9.5)
        else:
            c.setFont("Helvetica", 9.5)
        c.drawString(40, y, line.replace("          ", "     "))
        y -= 14 if line else 8
    _footer(c, w)
    c.showPage()
    c.save()


def encrypt_pdf(src: Path, dest: Path, password: str) -> None:
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(str(src)))
    writer.encrypt(user_password=password, owner_password=password + "-owner", algorithm="AES-256")
    with open(dest, "wb") as f:
        writer.write(f)


def _render(src: Path, dpi: int):
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(src))
    img = doc[0].render(scale=dpi / 72).to_pil().convert("RGB")
    doc.close()
    return img


def scanned_pdf(src: Path, dest: Path) -> None:
    """Print, then scan: an image-only PDF, slightly rotated, grey and speckled."""
    from PIL import Image, ImageFilter

    rnd = random.Random(3)
    img = _render(src, 150).convert("L")
    img = img.rotate(0.7, resample=Image.BICUBIC, expand=False, fillcolor=255)
    px = img.load()
    for _ in range(4000):
        x, y = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, y] = rnd.choice((0, 90, 180))
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    img = img.point(lambda v: int(v * 0.92 + 8))
    import time

    fixed = time.gmtime(1793880000)  # 2026-11-05, so rebuilds are byte-identical
    img.save(dest, "PDF", resolution=150.0, creationDate=fixed, modDate=fixed)


def phone_photo(src: Path, dest_jpg: Path) -> None:
    """A phone photo of a printed report on a table: perspective, shading, a little blur,
    stored sideways with EXIF orientation 6 (as iPhones do), so it must be rotated first."""
    from PIL import Image, ImageDraw, ImageFilter

    page = _render(src, 170)
    W, H = int(page.width * 1.25), int(page.height * 1.18)
    bg = Image.new("RGB", (W, H), (120, 92, 66))
    d = ImageDraw.Draw(bg)
    rnd = random.Random(5)
    for i in range(0, H, 6):  # wood grain
        d.line([(0, i), (W, i + rnd.randint(-3, 3))], fill=(112 + rnd.randint(-8, 8), 86, 60), width=3)
    ox, oy = (W - page.width) // 2, (H - page.height) // 2
    bg.paste(page, (ox, oy))
    # perspective: the top edge further away than the bottom
    w, h = bg.size
    shrink = 0.06 * w
    coeffs = _perspective_coeffs(
        [(shrink, 0), (w - shrink, 0), (w, h), (0, h)], [(0, 0), (w, 0), (w, h), (0, h)])
    warped = bg.transform((w, h), Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=(110, 85, 60))
    # light falling off to one side
    shade = Image.linear_gradient("L").rotate(90).resize((w, h))
    shade = shade.point(lambda v: 255 - int(v * 0.25))
    warped = Image.composite(warped, Image.new("RGB", (w, h), (40, 32, 24)), shade)
    warped = warped.filter(ImageFilter.GaussianBlur(0.8)).rotate(-1.2, resample=Image.BICUBIC, fillcolor=(100, 80, 58))
    warped.thumbnail((2400, 2400))
    sideways = warped.transpose(Image.Transpose.ROTATE_90)  # sensor orientation
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 CW to display
    exif[0x010F] = "Apple"
    exif[0x0110] = "iPhone 17"
    exif[0x0132] = "2026:11:05 18:22:10"
    sideways.save(dest_jpg, "JPEG", quality=86, exif=exif)


def _perspective_coeffs(src, dst):
    import numpy as np

    m = []
    for (x, y), (X, Y) in zip(dst, src, strict=True):
        m.append([x, y, 1, 0, 0, 0, -X * x, -X * y])
        m.append([0, 0, 0, x, y, 1, -Y * x, -Y * y])
    a = np.array(m, dtype=float)
    b = np.array([v for p in src for v in p], dtype=float)
    return np.linalg.solve(a, b).tolist()


def heic_from(jpg: Path, dest: Path) -> bool:
    sips = shutil.which("sips") or "/usr/bin/sips"
    if not Path(sips).exists():
        return False
    try:
        subprocess.run([sips, "-s", "format", "heic", str(jpg), "--out", str(dest)], check=True, capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return False
    return dest.exists()


# ================================================================ DICOM


def ct_series(folder: Path, slices: int = 24, seed: int = 9) -> list[Path]:
    """A synthetic head-ish CT series: a skull ring, brain, a bright dot moving through."""
    import numpy as np
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

    rnd = np.random.default_rng(seed)
    folder.mkdir(parents=True, exist_ok=True)
    study, series, frame = (generate_uid(entropy_srcs=[f"medika-ct-{k}"]) for k in ("study", "series", "frame"))
    out = []
    n = 128
    yy, xx = np.mgrid[0:n, 0:n]
    r = np.hypot(xx - n / 2, yy - n / 2)
    for i in range(slices):
        z = i * 5.0
        img = np.full((n, n), -1000, dtype=np.int16)
        scale = 1 - abs(i - slices / 2) / slices
        img[r < 52 * scale + 6] = 1200  # bone
        img[r < 46 * scale + 5] = 35  # brain
        cx = n / 2 + 18 * math.cos(i / 4)
        img[np.hypot(xx - cx, yy - n / 2 + 10) < 5] = 70
        img = (img + rnd.normal(0, 6, img.shape)).astype(np.int16)
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        sop = generate_uid(entropy_srcs=[f"medika-ct-slice-{i}"])
        meta.MediaStorageSOPInstanceUID = sop
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = Dataset()
        ds.file_meta = meta
        ds.SOPClassUID, ds.SOPInstanceUID = CTImageStorage, sop
        ds.PatientName, ds.PatientID, ds.PatientBirthDate, ds.PatientSex = "DOE^JANE^Q", "SYN0001", "19840309", "F"
        ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID = study, series, frame
        ds.StudyDate, ds.StudyTime, ds.Modality = "20261028", "141500", "CT"
        ds.StudyDescription, ds.SeriesDescription, ds.BodyPartExamined = "CT HEAD WO CONTRAST", "Axial 5mm", "HEAD"
        ds.InstitutionName, ds.Manufacturer = "Riverbend Community Hospital", "SYNTHETIC"
        ds.SeriesNumber, ds.InstanceNumber, ds.StudyID = 2, i + 1, "1"
        ds.ImagePositionPatient, ds.ImageOrientationPatient = [0.0, 0.0, z], [1, 0, 0, 0, 1, 0]
        ds.SliceThickness, ds.SliceLocation, ds.PixelSpacing = 5.0, z, [1.8, 1.8]
        ds.Rows = ds.Columns = n
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 1
        ds.RescaleIntercept, ds.RescaleSlope = 0, 1
        ds.WindowCenter, ds.WindowWidth = 40, 80
        ds.PixelData = img.tobytes()
        p = folder / f"IM{i + 1:04d}.dcm"
        ds.save_as(p, enforce_file_format=True)
        out.append(p)
    return out


# ================================================================ other documents


BLUE_BUTTON = """----------------------------------------------------------------------------------------------------
                                 MY HEALTHEVET PERSONAL INFORMATION REPORT
                                     ** SYNTHETIC TEST DATA **
                                  VA Blue Button  Version 12.10
----------------------------------------------------------------------------------------------------
Name: DOE, JANE Q
Date of Birth: 09 Mar 1984
Report Date: 06 Nov 2026 @ 1015

----------------------------- VA MEDICATION HISTORY ------------------------------
Medication: LISINOPRIL 10MG TAB
Instructions: TAKE ONE TABLET BY MOUTH EVERY DAY
Status: Active
Last Filled On: 15 Oct 2026

----------------------------- VA CHEMISTRY/HEMATOLOGY ---------------------------
Lab Test: HEMOGLOBIN A1C
Date/Time Collected: 14 Oct 2026 @ 0810
Result: 6.0 %   Reference Range: 4.0-5.6   Flag: H
"""

NOTE_MD = """# Mom's knee, notes for the visit

- Started hurting after the walk on Sunday, 2 November.
- Worse going down stairs; ice helps.
- She takes ibuprofen 200 mg about twice a day.

Questions for Dr. Sample:
1. Is an X-ray needed?
2. Is it safe to keep taking ibuprofen with her blood pressure tablets?
"""


def mixed_zip(dest: Path, parts: dict[str, Path | bytes]) -> None:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            if isinstance(data, Path):
                _put(zf, name, data)
            else:
                _put(zf, name, data)


def fhir_ndjson(dest: Path, bundle: Path) -> int:
    keep = {"Patient", "Observation", "Condition", "MedicationRequest", "Immunization",
            "AllergyIntolerance", "Procedure", "Encounter"}
    data = json.loads(bundle.read_text(encoding="utf-8"))
    n = 0
    with open(dest, "w", encoding="utf-8") as f:
        for e in data.get("entry", []):
            r = e.get("resource", {})
            if r.get("resourceType") in keep:
                f.write(json.dumps(r, separators=(",", ":")) + "\n")
                n += 1
    return n


def fhir_bulk_zip(dest: Path, bundle: Path) -> None:
    data = json.loads(bundle.read_text(encoding="utf-8"))
    by_type: dict[str, list[str]] = {}
    for e in data.get("entry", []):
        r = e.get("resource", {})
        if r.get("resourceType") in ("Patient", "Observation", "Condition", "Immunization", "MedicationRequest"):
            by_type.setdefault(r["resourceType"], []).append(json.dumps(r, separators=(",", ":")))
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for t, lines in sorted(by_type.items()):
            _put(zf, f"{t}.ndjson", "\n".join(lines) + "\n")


EPIC_QUIRKS_CDA = """<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <realmCode code="US" />
  <typeId extension="POCD_HD000040" root="2.16.840.1.113883.1.3" />
  <templateId root="1.2.840.114350.1.72.1.51693" />
  <templateId root="2.16.840.1.113883.10.20.22.1.2" />
  <id root="1.2.840.114350.1.13.0.0.0" extension="SYNTHETIC-0001" />
  <code code="34133-9" codeSystem="2.16.840.1.113883.6.1" displayName="Summarization of Episode Note" />
  <title>Patient Health Summary</title>
  <effectiveTime value="20261103101500-0500" />
  <recordTarget><patientRole><id root="1.2.840.114350" extension="SYN123" />
    <patient><name><given>JANE</given><given>Q</given><family>DOE</family></name>
    <administrativeGenderCode code="F" codeSystem="2.16.840.1.113883.5.1" />
    <birthTime value="19840309" /></patient></patientRole></recordTarget>
  <custodian><assignedCustodian><representedCustodianOrganization>
    <name>RIVERBEND HEALTH (SYNTHETIC TEST DATA)</name></representedCustodianOrganization></assignedCustodian></custodian>
  <component><structuredBody>
    <component><section>
      <templateId root="1.2.840.114350.1.72.1.10.1" />
      <code code="11450-4" codeSystem="2.16.840.1.113883.6.1" displayName="PROBLEM LIST" />
      <title>Problems</title>
      <text><content ID="nof1">Not on file</content></text>
      <entry><act classCode="ACT" moodCode="EVN" nullFlavor="ASKU">
        <templateId root="2.16.840.1.113883.10.20.22.4.3" /><code code="CONC" codeSystem="2.16.840.1.113883.5.6" />
        <statusCode code="active" /><effectiveTime><low nullFlavor="UNK" /></effectiveTime>
        <entryRelationship typeCode="SUBJ"><observation classCode="OBS" moodCode="EVN" nullFlavor="ASKU">
          <code code="55607006" codeSystem="2.16.840.1.113883.6.96" displayName="Problem" />
          <text><reference value="#nof1" /></text>
          <value xsi:type="CD" code="64572001" codeSystem="2.16.840.1.113883.6.96" displayName="Disease">
            <originalText><reference value="#nof1" /></originalText></value>
        </observation></entryRelationship></act></entry>
    </section></component>
    <component><section>
      <code code="10160-0" codeSystem="2.16.840.1.113883.6.1" displayName="History of Medication Usage" />
      <title>Medications</title>
      <text><table><tbody><tr><td ID="med1">ATORVASTATIN 10 MG TABLET</td><td ID="sig1">Take 1 tablet by mouth every night</td></tr></tbody></table></text>
      <entry><substanceAdministration classCode="SBADM" moodCode="INT">
        <text><reference value="#sig1" /></text>
        <statusCode code="active" />
        <effectiveTime xsi:type="IVL_TS"><low value="20260520" /><high nullFlavor="UNK" /></effectiveTime>
        <consumable><manufacturedProduct><manufacturedMaterial>
          <code code="617312" codeSystem="2.16.840.1.113883.6.88"><originalText><reference value="#med1" /></originalText></code>
        </manufacturedMaterial></manufacturedProduct></consumable>
      </substanceAdministration></entry>
    </section></component>
    <component><section>
      <code code="48765-2" codeSystem="2.16.840.1.113883.6.1" displayName="Allergies, Adverse Reactions, Alerts" />
      <title>Allergies</title>
      <text><content ID="alg1">Peanuts</content><content ID="rx1">Hives</content></text>
      <entry><act classCode="ACT" moodCode="EVN"><statusCode code="active" />
        <entryRelationship typeCode="SUBJ"><observation classCode="OBS" moodCode="EVN">
          <value xsi:type="CD" code="419199007" codeSystem="2.16.840.1.113883.6.96" displayName="Allergy to substance" />
          <participant typeCode="CSM"><participantRole classCode="MANU"><playingEntity classCode="MMAT">
            <code nullFlavor="UNK"><originalText><reference value="#alg1" /></originalText></code>
          </playingEntity></participantRole></participant>
          <entryRelationship typeCode="MFST" inversionInd="true"><observation classCode="OBS" moodCode="EVN">
            <value xsi:type="CD" nullFlavor="OTH"><originalText><reference value="#rx1" /></originalText></value>
          </observation></entryRelationship>
        </observation></entryRelationship></act></entry>
    </section></component>
    <component><section>
      <code code="30954-2" codeSystem="2.16.840.1.113883.6.1" displayName="STUDIES SUMMARY" />
      <title>Results</title>
      <text>Results</text>
      <entry><organizer classCode="BATTERY" moodCode="EVN">
        <code code="X12345" codeSystem="1.2.840.114350.1.13.0" displayName="LIPID PANEL" />
        <effectiveTime value="20261102081500-0500" />
        <component><observation classCode="OBS" moodCode="EVN">
          <code code="13457-7" codeSystem="2.16.840.1.113883.6.1" displayName="LDL CHOLESTEROL CALC" />
          <effectiveTime value="20261102081500-0500" />
          <value xsi:type="PQ" value="131" unit="mg/dL" />
          <interpretationCode code="H" codeSystem="2.16.840.1.113883.5.83" />
          <referenceRange><observationRange><text>0 - 99 mg/dL</text></observationRange></referenceRange>
        </observation></component>
        <component><observation classCode="OBS" moodCode="EVN">
          <code code="X99" codeSystem="1.2.840.114350.1.13.0" displayName="CYTOPATHOLOGY" />
          <effectiveTime value="20261014" />
          <value xsi:type="ST">Riverbend Hospital Department of Laboratories. Cytopathology Report. Date Collected: 10/14/2026. Specimen: cervical ThinPrep. Specimen adequacy: satisfactory for evaluation. Primary diagnosis: no intraepithelial lesion or malignancy identified. Screening with a Pap test detects precancerous and cancerous changes of the cervix; regular screening is important. Electronically signed out by a pathologist. SYNTHETIC TEST DATA.</value>
        </observation></component>
      </organizer></entry>
    </section></component>
    <component><section>
      <code code="11506-3" codeSystem="2.16.840.1.113883.6.1" displayName="Progress note" />
      <title>Progress Notes</title>
      <text>Seen for follow-up of high cholesterol. She has asthma, well controlled with albuterol as needed. No chest pain. Her mother had type 2 diabetes. Continue atorvastatin.</text>
    </section></component>
  </structuredBody></component>
</ClinicalDocument>
"""


def dicom_cd(folder: Path, series: list[Path]) -> Path:
    """An imaging CD: a DICOMDIR (written by pydicom's FileSet) over two studies for two
    people: the CT series and a synthetic two-view chest X-ray (MONOCHROME1)."""
    import numpy as np
    from pydicom import dcmread
    from pydicom.dataset import Dataset, FileMetaDataset
    from pydicom.fileset import FileSet
    from pydicom.uid import ComputedRadiographyImageStorage, ExplicitVRLittleEndian, generate_uid

    folder.mkdir(parents=True, exist_ok=True)
    fs = FileSet()
    for p in series:
        fs.add(dcmread(p))
    study, ser = generate_uid(entropy_srcs=["medika-cr-study"]), generate_uid(entropy_srcs=["medika-cr-series"])
    yy, xx = np.mgrid[0:256, 0:200]
    for i, view in enumerate(("PA", "LATERAL")):
        img = (3000 - 1500 * np.exp(-(((xx - 60) / 30) ** 2 + ((yy - 130) / 70) ** 2))
               - 1500 * np.exp(-(((xx - 140) / 30) ** 2 + ((yy - 130) / 70) ** 2))).astype(np.uint16)
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = ComputedRadiographyImageStorage
        sop = generate_uid(entropy_srcs=[f"medika-cr-{i}"])
        meta.MediaStorageSOPInstanceUID = sop
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = Dataset()
        ds.file_meta = meta
        ds.SOPClassUID, ds.SOPInstanceUID = ComputedRadiographyImageStorage, sop
        ds.PatientName, ds.PatientID, ds.PatientBirthDate, ds.PatientSex = "DOE^SAM", "SYN0002", "20150601", "M"
        ds.StudyInstanceUID, ds.SeriesInstanceUID = study, ser
        ds.StudyDate, ds.StudyTime, ds.Modality = "20260312", "101500", "CR"
        ds.StudyDescription, ds.SeriesDescription, ds.BodyPartExamined = "XR CHEST 2 VIEWS", view, "CHEST"
        ds.SeriesNumber, ds.InstanceNumber, ds.StudyID = 1, i + 1, "1"
        ds.Rows, ds.Columns = img.shape
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME1"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 12, 11, 0
        ds.PixelData = img.tobytes()
        fs.add(ds)
    fs.write(folder)
    return folder


def summary_pdf(path: Path, title: str = "My Health Summary") -> None:
    canvas, letter = _rl()
    c = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, h - 50, title)
    c.setFont("Helvetica", 9.5)
    y = h - 80
    for line in ("Patient: Jane Q Doe    Date of birth: 03/09/1984",
                 "This summary is a printable copy of the health record in this download.",
                 "Allergies: Peanuts (hives)", "Medications: Atorvastatin 10 mg tablet, nightly"):
        c.drawString(40, y, line)
        y -= 14
    _footer(c, w)
    c.showPage()
    c.save()


def xdm_files(cda: Path | str, pdf: Path) -> dict[str, bytes | str | Path]:
    """The files of a MyChart / kp.org style IHE XDM download."""
    return {
        "README.TXT": "This archive contains your health record. " + SYNTHETIC + "\n",
        "INDEX.HTM": "<html><body><a href='IHE_XDM/SUBSET01/DOC0001.XML'>Health summary</a></body></html>",
        "! My Health Summary.PDF": pdf,
        "IHE_XDM/SUBSET01/METADATA.XML": "<SubmitObjectsRequest xmlns='urn:oasis:names:tc:ebxml-regrep:xsd:lcm:3.0'/>",
        "IHE_XDM/SUBSET01/DOC0001.XML": cda,
        "IHE_XDM/SUBSET01/CDA.XSL": "<xsl:stylesheet version='1.0' xmlns:xsl='http://www.w3.org/1999/XSL/Transform'/>",
    }


def encrypted_zip(dest: Path, files: dict, password: str) -> None:
    """AES-256 encrypted zip (what MyChart and kp.org make when you ask for a password)."""
    import pyzipper

    with pyzipper.AESZipFile(dest, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zf:
        zf.setpassword(password.encode())
        for name, data in files.items():
            if isinstance(data, Path):
                data = data.read_bytes()
            zi = zf.zipinfo_cls(name, date_time=ZIP_TIME)
            zi.compress_type = pyzipper.ZIP_DEFLATED
            zf.writestr(zi, data)


def docx(dest: Path, paragraphs: list[str], table: list[list[str]]) -> None:
    """A minimal but valid Word document (standard library only): paragraphs and a table."""
    from xml.sax.saxutils import escape

    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(t)}</w:t></w:r></w:p>" for t in paragraphs)
    rows = "".join("<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{escape(c)}</w:t></w:r></w:p></w:tc>" for c in r) + "</w:tr>"
                   for r in table)
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{W}"><w:body>'
           f"{body}<w:tbl>{rows}</w:tbl><w:p><w:r><w:t>{escape(SYNTHETIC)}</w:t></w:r></w:p></w:body></w:document>")
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _put(zf, "[Content_Types].xml", ct)
        _put(zf, "_rels/.rels", rels)
        _put(zf, "word/document.xml", doc)


CLINIC_LETTER = [
    "Northside Family Clinic",
    "Patient: Jane Q Doe    DOB: 03/09/1984",
    "Date of visit: 11/05/2026",
    "Dear Ms. Doe, here are your results from your recent visit.",
    "You have mild intermittent asthma. Keep using albuterol as needed. Continue atorvastatin 10 mg nightly.",
    "Your mother's history of type 2 diabetes was noted.",
]
CLINIC_TABLE = [["Test", "Result", "Units", "Reference range"],
                ["Ferritin", "18", "ng/mL", "30-400"], ["Vitamin B12", "412", "pg/mL", "232-1245"]]


# ================================================================ main


def build_all(out: Path = OUT) -> dict[str, str]:
    from PIL import Image

    out.mkdir(parents=True, exist_ok=True)
    made: dict[str, str] = {}

    def note(p: Path, what: str) -> None:
        made[p.relative_to(out).as_posix()] = what

    ah = out / "apple_health" / "export.zip"
    ah.parent.mkdir(exist_ok=True)
    facts = write_apple_health(ah)
    (out / "apple_health" / "export.facts.json").write_text(json.dumps(facts, indent=2) + "\n")
    note(ah, f"Apple Health export, {facts['days']} days, {facts['records']} records")
    bug = out / "apple_health" / "export_ios16_bug.zip"
    write_apple_health(bug, days=3, ios16_bug=True, xml_name="Export.xml", seed=12)
    note(bug, "Apple Health export with the iOS 16 duplicate-attribute bug, a control character and a localised file name")

    pdfdir = out / "pdf"
    pdfdir.mkdir(exist_ok=True)
    q, lc, dc = pdfdir / "quest_like_lab_report.pdf", pdfdir / "labcorp_like_lab_report.pdf", pdfdir / "discharge_summary.pdf"
    quest_like(q)
    labcorp_like(lc)
    discharge_like(dc)
    for p, what in ((q, "Quest-style lab report (text layer)"), (lc, "Labcorp-style lab report, both table styles"),
                    (dc, "Hospital discharge summary")):
        note(p, what)
    enc = pdfdir / "protected_lab_report.pdf"
    encrypt_pdf(q, enc, "MEDIKA123")
    note(enc, "Password-protected (AES-256) copy of the Quest-style report; password MEDIKA123")
    sc = pdfdir / "scanned_lab_report.pdf"
    scanned_pdf(lc, sc)
    note(sc, "Image-only scan of the Labcorp-style report (no text layer)")

    imgdir = out / "images"
    imgdir.mkdir(exist_ok=True)
    photo = imgdir / "phone_photo_lab_report.jpg"
    phone_photo(q, photo)
    note(photo, "Phone photo of the Quest-style report, EXIF orientation 6")
    heic = imgdir / "phone_photo_lab_report.heic"
    if heic_from(photo, heic):
        note(heic, "Same photo as HEIC (made with macOS sips)")
    xr_src = PUBLIC / "xray" / "normal_pa_chest_radiograph.jpg"
    if xr_src.exists():
        xr = imgdir / "chest_xray.png"
        im = Image.open(xr_src).convert("L")
        im.thumbnail((1024, 1024))
        im.save(xr, "PNG", optimize=True)
        note(xr, "Chest X-ray PNG from the CC0 public sample (public/xray)")
    rash = imgdir / "skin_photo.jpg"
    rnd = random.Random(4)
    im = Image.new("RGB", (900, 700), (226, 184, 160))
    from PIL import ImageDraw, ImageFilter

    d = ImageDraw.Draw(im)
    for _ in range(60):
        x, y, r = rnd.randint(250, 650), rnd.randint(200, 500), rnd.randint(4, 14)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(200 + rnd.randint(-10, 10), 110, 100))
    im.filter(ImageFilter.GaussianBlur(2)).save(rash, "JPEG", quality=88)
    note(rash, "A drawn skin-photo stand-in (no text): should become an imaging record")

    dcm = out / "dicom"
    if dcm.exists():
        shutil.rmtree(dcm)
    series = ct_series(dcm / "ct_head_series")
    note(dcm / "ct_head_series", f"Synthetic CT series, {len(series)} slices, folder")
    ctzip = dcm / "ct_head_series.zip"
    with zipfile.ZipFile(ctzip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in series:
            _put(zf, f"DICOM/{p.name}", p)
    note(ctzip, "The same CT series as a zip")
    cd = dicom_cd(dcm / "_cd", series)
    cdzip = dcm / "imaging_cd_dicomdir.zip"
    with zipfile.ZipFile(cdzip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(cd.rglob("*")):
            if p.is_file():
                _put(zf, p.relative_to(cd).as_posix(), p)
        _put(zf, "VIEWER/README.TXT", "Viewer software would be here.")
        _put(zf, "VIEWER/LICENSE.TXT", "Viewer licence text. " * 20)
        _put(zf, "AUTORUN.INF", "[autorun]\nopen=VIEWER\\viewer.exe\n")
    shutil.rmtree(cd)
    note(cdzip, "An imaging CD: a DICOMDIR made with pydicom over the CT series and a synthetic two-view chest X-ray of another person, plus viewer files")

    fh = out / "fhir"
    fh.mkdir(exist_ok=True)
    lau = PUBLIC / "fhir_r4" / "Lauretta754_Grant908_bee78750-70e4-61ba-af57-9a5f0f3586eb.json"
    n = fhir_ndjson(fh / "lauretta.ndjson", lau)
    note(fh / "lauretta.ndjson", f"FHIR R4 NDJSON, {n} resources, from the public Synthea sample")
    fhir_bulk_zip(fh / "bulk_export.zip", lau)
    note(fh / "bulk_export.zip", "FHIR bulk-export style zip: one NDJSON per resource type")

    ccdadir = out / "ccda"
    ccdadir.mkdir(exist_ok=True)
    epic = ccdadir / "epic_style_quirks.xml"
    epic.write_text(EPIC_QUIRKS_CDA)
    note(epic, "A synthetic C-CDA with the structural quirks of Epic output: no XML declaration, Epic template ids, a nullFlavor 'Not on file' problem, names only in the narrative, a pathology report as a text value, a free-text progress note")
    summary = ccdadir / "summary.pdf"
    summary_pdf(summary)
    files = xdm_files(epic, summary)
    with zipfile.ZipFile(ccdadir / "mychart_style_xdm.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            _put(zf, name, data)
    note(ccdadir / "mychart_style_xdm.zip", "A MyChart / kp.org style IHE XDM download: INDEX.HTM, README.TXT, METADATA.XML, a summary PDF and the C-CDA")
    encrypted_zip(ccdadir / "mychart_xdm_password.zip", files, "MEDIKA123")
    note(ccdadir / "mychart_xdm_password.zip", "The same download encrypted with AES-256 (password MEDIKA123)")
    with zipfile.ZipFile(ccdadir / "athena_style_ccd.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
        _put(zf, "HealthRecord/CCD.xml", PUBLIC / "ccda" / "hl7_CCD_2.xml")
        _put(zf, "HealthRecord/CDA.xsl", "<xsl:stylesheet version='1.0' xmlns:xsl='http://www.w3.org/1999/XSL/Transform'/>")
        _put(zf, "HealthRecord/index.html", "<html><body>Open CCD.xml in a viewer.</body></html>")
    note(ccdadir / "athena_style_ccd.zip", "An athenahealth style download: a zip holding a CCD, a stylesheet and a page")
    oracle = ccdadir / "oracle_visit"
    oracle.mkdir(exist_ok=True)
    # The same synthetic person as the PDF beside it: the CC0 HL7 CCD with its patient
    # renamed to Jane Q Doe, born 1984-03-09.
    ccd = (PUBLIC / "ccda" / "hl7_CCD_2.xml").read_text(encoding="utf-8")
    ccd = (ccd.replace("<given>Isabella</given>", "<given>Jane</given><given>Q</given>")
              .replace('<family qualifier="SP">Jones</family>', "<family>Doe</family>")
              .replace('<birthTime value="19501219"/>', '<birthTime value="19840309"/>'))
    (oracle / "Visit_Summary.xml").write_text(ccd, encoding="utf-8")
    summary_pdf(oracle / "Visit_Summary.pdf", "Visit Summary")
    summary.unlink()
    note(oracle, "An Oracle Health style pair: the same visit as a PDF and as a C-CDA XML")

    txt = out / "text"
    txt.mkdir(exist_ok=True)
    (txt / "va_blue_button.txt").write_text(BLUE_BUTTON)
    note(txt / "va_blue_button.txt", "VA Blue Button style text report (synthetic)")
    (txt / "knee_notes.md").write_text(NOTE_MD)
    note(txt / "knee_notes.md", "A Markdown note")
    letter = txt / "clinic_letter.docx"
    docx(letter, CLINIC_LETTER, CLINIC_TABLE)
    note(letter, "A Word letter from a clinic: paragraphs and a results table (standard-library .docx)")

    mixed = out / "mixed" / "family_records.zip"
    mixed.parent.mkdir(exist_ok=True)
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        _put(zf, "hospital/discharge_summary.pdf", dc)
    mixed_zip(mixed, {
        "Labs/quest_like_lab_report.pdf": q,
        "Photos/phone_photo_lab_report.jpg": photo,
        "Notes/knee_notes.md": NOTE_MD.encode(),
        "Records/CCD.xml": PUBLIC / "ccda" / "hl7_CCD_2.xml",
        "Records/clinic_letter.docx": letter,
        "Records/old_report.doc": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512,
        "nested/hospital.zip": inner.getvalue(),
        "__MACOSX/Labs/._quest_like_lab_report.pdf": b"\x00\x05\x16\x07",
        ".DS_Store": b"\x00\x00\x00\x01Bud1",
    })
    note(mixed, "A mixed zip: PDF, photo, note, CCD, a nested zip, junk files")

    (out / "MANIFEST.json").write_text(json.dumps(made, indent=2, sort_keys=True) + "\n")
    return made


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--big", type=Path, help="write a large Apple Health export.zip here instead")
    ap.add_argument("--mb", type=int, default=520, help="size of export.xml for --big, in MB")
    args = ap.parse_args(argv)
    if args.big:
        facts = write_apple_health(args.big, target_bytes=args.mb * 1024 * 1024, hr_every_min=1,
                                   rich=False, compresslevel=1)
        print(json.dumps(facts))
        return 0
    made = build_all()
    for k, v in sorted(made.items()):
        print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
