"""Shared contracts: every JSON shape in design §7 and §9, and the seams between builders.

Owner: foundation. Change only through the lead; every builder and ``web/src/api/types.ts``
mirror this file. Pydantic models are the wire format (field names are the JSON names).
Protocols are the seams: each is implemented by exactly one owner (docs/architecture.md).

Conventions
- ids are ULID strings (``new_id()``); times are ISO 8601 UTC strings (``now_iso()``);
  dates are ``YYYY-MM-DD``.
- ``*_json`` database columns appear here parsed, without the suffix (``detail``, ``counts``,
  ``summary``...).
- Errors are raised as ``medika.errors.MEDIKAError`` subclasses, never returned.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from ulid import ULID


def new_id() -> str:
    return str(ULID())


def now_iso() -> str:
    """Current UTC time, ISO 8601 with seconds and a ``Z`` suffix."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- vocabularies

Sex = Literal["female", "male", "other", "unknown"]
RecordKind = Literal[
    "lab", "vital", "medication", "condition", "allergy", "immunization",
    "procedure", "encounter", "document", "imaging", "note", "symptom",
]
Source = Literal["apple_health", "fhir", "ccda", "pdf", "image", "dicom", "text", "manual"]
FileKind = Literal["pdf", "image", "dicom", "fhir", "ccda", "apple_health", "text", "other"]
ImportStatus = Literal["queued", "reading", "needs_review", "done", "failed"]
RecordStatus = Literal["active", "resolved", "completed", "stopped", "unknown"]
Flag = Literal["low", "high", "critical_low", "critical_high", "normal", "abnormal"]
ModelRole = Literal["doctor", "clerk", "specialist"]
ModelState = Literal["missing", "downloading", "ready", "loading", "loaded", "error"]
Care = Literal["now", "today", "this_week", "routine", "self_care"]
AnswerKind = Literal["symptom", "result", "general", "medicine_check"]
Appearance = Literal["system", "light", "dark"]
Units = Literal["us", "metric"]
ImportNeeds = Literal["member", "password", "review"]

# The model writes the answer card (§9) as a fenced block with this info string, after the
# prose: ```medika-card\n{...json...}\n```. The brain strips it from the token stream,
# validates it as AnswerCard and sends it as the `summary` event.
ANSWER_CARD_FENCE = "medika-card"

# Ask answers come in two parts (design §10.3). The brain makes the prose use exactly these
# two level-2 markdown headings, in this order, in the token stream; the interface splits on
# them. Either may be absent (e.g. nothing in the records is relevant).
ANSWER_SECTIONS = ("What your records show", "What it could mean")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Patch(BaseModel):
    """PATCH bodies: only fields present in the JSON are applied (use ``model_dump(exclude_unset=True)``)."""

    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- errors


class ErrorDetail(_Model):
    code: str
    message: str
    # 429 ``too_many_tries`` (passcode): seconds until another try is allowed.
    retry_after_seconds: int | None = None


class ErrorBody(_Model):
    error: ErrorDetail


# ---------------------------------------------------------------- app: status, consent, settings


class VaultInfo(_Model):
    encrypted: bool  # SQLCipher in use
    key_store: str | None = None  # keychain, file or temporary
    filevault: bool | None  # None = could not tell
    path: str | None = None


class ModelStatus(_Model):
    role: ModelRole
    id: str
    name: str
    size_gb: float
    state: ModelState
    progress: float = 0.0  # 0..1 while downloading or loading
    message: str | None = None  # plain words: "About 6 minutes left", "Not enough memory"
    # What the first run installs: the tier's doctor, or the doctor the user chose in
    # Settings → Advanced (Settings.doctor_model), plus the specialist add-ons.
    recommended: bool = False
    # Fetched in the background after first run (the tier's lighter fallback, and the clerk
    # where the tier installs it); skippable in Settings → Advanced; never with --lite.
    optional_followup: bool = False
    # The person said "Not now" to this optional download (DELETE /api/models/{id} on an
    # optional_followup). Hidden by the interface; downloading it by hand clears it. (L9)
    skipped: bool = False
    # Plain words for Settings → Advanced and the extras card (set by runtime, never a model
    # name): a short title ("Standard", "Largest version", "Document reader") and one line
    # about it. The interface falls back to `name` and no line when these are None.
    label: str | None = None
    note: str | None = None
    # ModelStatus is shown only under Settings → Advanced and in the first-run download.


class Status(_Model):
    app: str
    version: str
    consent_accepted: bool
    onboarding_done: bool
    sample: bool = False  # true only in a dedicated, temporary tour process
    vault: VaultInfo
    ready: bool  # MEDIKA can answer: a main model is downloaded (details: GET /api/models)
    memory_gb: float


class ConsentRequest(_Model):
    accepted: bool


class ConsentResponse(_Model):
    consent_accepted: bool
    accepted_at: str | None


class OnboardingRequest(_Model):
    done: bool


class Settings(_Model):
    emergency_number: str = "120"
    # ISO 3166-1 alpha-2, or None for "somewhere else": no country-specific numbers (no 988)
    # anywhere; the person's own emergency_number is used for every card.
    country: str | None = "CN"
    appearance: Appearance = "system"
    second_look: bool = True
    keep_loaded_minutes: int = Field(default=30, ge=0, le=24 * 60)
    profile_lock_minutes: int = Field(default=5, ge=1, le=30, strict=True)
    doctor_model: str | None = None  # catalogue id; None = automatic by memory tier
    units: Units = "metric"  # how values are shown; stored values keep their original unit
    # L11: use the separate document reader (clerk) for imports when it is installed;
    # default off; the main helper reads documents otherwise. Meta key use_document_reader.
    use_document_reader: bool = False


class SettingsPatch(_Patch):
    emergency_number: str | None = None
    country: str | None = None  # null or "other" = somewhere else (Settings.country None)
    appearance: Appearance | None = None
    second_look: bool | None = None
    keep_loaded_minutes: int | None = Field(default=None, ge=0, le=24 * 60)
    profile_lock_minutes: int | None = Field(default=None, ge=1, le=30, strict=True)
    doctor_model: str | None = None  # send null to go back to automatic
    units: Units | None = None
    use_document_reader: bool | None = None


class MemberPurge(_Model):
    """Body of ``POST /api/members/{id}/purge``: delete a person and everything of theirs
    for good (records, documents, previews, conversations, visits, imports). A profile with
    a passcode must be unlocked first (423 otherwise)."""

    confirm: Literal["delete"]


class ImportMove(_Model):
    """Body of ``POST /api/imports/{id}/move``: give every record of an import to someone else."""

    member_id: str


class ImportMoveResult(_Model):
    """Answer to ``POST /api/imports/{id}/move``: what really moved, in numbers and words.
    ``moved == 0`` means nothing changed (for example the file only repeated what MEDIKA
    already had); the import then stays with whoever it was with."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    import_: Import = Field(alias="import")
    moved: int  # records now with the new person
    already_had: int = 0  # records that person already had (kept once, not duplicated)
    message: str  # plain words for the toast


class EraseRequest(_Model):
    """Body of ``POST /api/vault/erase``; add ``?models=true`` to delete the models too."""

    confirm: Literal["erase"]


class ExportRequest(_Model):
    """Body of ``POST /api/vault/export``. The answer is one passphrase-sealed
    ``.medikabackup`` file (not a zip) with every record, document and setting. The
    passphrase is needed to restore it and MEDIKA does not keep it.

    Restore: ``POST /api/vault/restore``, multipart fields ``file`` and ``passphrase``.
    A wrong passphrase answers 400 ``wrong_passphrase``."""

    passphrase: str = Field(min_length=8, max_length=256)


# ---------------------------------------------------------------- family


class Member(_Model):
    id: str
    name: str
    relation: str | None = None
    birth_date: str | None = None
    sex: Sex | None = None
    pronouns: str | None = None
    color: str  # one of config.AVATAR_COLORS
    photo_file_id: str | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    blood_type: str | None = None
    notes: str | None = None
    created_at: str
    updated_at: str
    archived_at: str | None = None
    # Profile passcode (L5): ``locked`` = the profile has a passcode; ``unlocked`` = it was
    # opened in this launch. While locked and not unlocked, the API refuses the member's
    # records (HTTP 423, code "locked") and whole-family answers leave them out.
    locked: bool = False
    unlocked: bool = False

    def for_display(self) -> Member:
        """While locked, return just what the profile picker and unlock card need."""
        if not self.locked or self.unlocked:
            return self
        return Member(id=self.id, name=self.name, color=self.color,
                      created_at=self.created_at, updated_at=self.updated_at, archived_at=self.archived_at,
                      locked=True)


class MemberCreate(_Model):
    name: str = Field(min_length=1)
    relation: str | None = None
    birth_date: str | None = None
    sex: Sex | None = None
    pronouns: str | None = None
    color: str | None = None  # vault assigns the least-used avatar colour when omitted
    photo_file_id: str | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    blood_type: str | None = None
    notes: str | None = None


class MemberPatch(_Patch):
    name: str | None = Field(default=None, min_length=1)
    relation: str | None = None
    birth_date: str | None = None
    sex: Sex | None = None
    pronouns: str | None = None
    color: str | None = None
    photo_file_id: str | None = None
    height_cm: float | None = None
    weight_kg: float | None = None
    blood_type: str | None = None
    notes: str | None = None


# ---------------------------------------------------------------- files


class FileRef(_Model):
    """A stored original. Its text and bytes are fetched separately (they can be large)."""

    id: str
    sha256: str
    original_name: str | None = None
    mime: str | None = None
    bytes: int | None = None
    kind: FileKind
    has_preview: bool = False
    has_text: bool = False
    created_at: str


class UploadResult(_Model):
    file_id: str


# ---------------------------------------------------------------- records


class Record(_Model):
    id: str
    member_id: str
    kind: RecordKind
    title: str
    summary: str | None = None
    occurred_at: str | None = None
    ended_at: str | None = None
    status: RecordStatus | None = None
    code_system: str | None = None  # "LOINC" | "RxNorm" | "SNOMED" | "ICD-10" | "CVX" | ...
    code: str | None = None
    value_num: float | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    flag: Flag | None = None
    detail: dict[str, Any] = Field(default_factory=dict)  # detail_json
    provider: str | None = None
    source: Source
    import_id: str | None = None
    file_id: str | None = None
    dedupe_key: str | None = None
    confidence: float | None = None
    reviewed: bool = False
    created_at: str
    updated_at: str
    # Labs and measurements only, computed on read from medika.knowledge.labs.display(): the
    # one plain name and unit to show everywhere ("Kidney waste (BUN)", "thousand/µL").
    # Unknown tests keep their printed title. Read-only (never sent back in a PATCH).
    display_name: str | None = None
    display_unit: str | None = None
    # Read from a document and waiting for the person to confirm it (the import needs a
    # review). Held records appear only in that import's review list (GET /api/records?
    # import_id=...), never in Health, Today, search, answers or briefs, until accepted.
    held: bool = False


class RecordIn(_Model):
    """What importers (and manual entry) hand to ``Vault.upsert_record``.

    ``dedupe_key`` is required for importers: a stable hash of what makes this item the
    same item on re-import (e.g. source system id, or kind+code+time+value). The vault
    generates one for manual entries when it is ``None``. ``search_text`` is extra text for
    the full-text index (``records_fts.body``), e.g. the linked file's text when short.
    """

    member_id: str
    kind: RecordKind
    title: str = Field(min_length=1)
    summary: str | None = None
    occurred_at: str | None = None
    ended_at: str | None = None
    status: RecordStatus | None = None
    code_system: str | None = None
    code: str | None = None
    value_num: float | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    flag: Flag | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    provider: str | None = None
    source: Source
    import_id: str | None = None
    file_id: str | None = None
    dedupe_key: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    reviewed: bool = False
    search_text: str | None = None
    held: bool = False  # hold until the person confirms it (see Record.held)


class RecordCreate(_Model):
    """Body of ``POST /api/records`` (manual entry; source is always "manual")."""

    member_id: str
    kind: RecordKind
    title: str = Field(min_length=1)
    summary: str | None = None
    occurred_at: str | None = None
    ended_at: str | None = None
    status: RecordStatus | None = None
    value_num: float | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    provider: str | None = None
    file_id: str | None = None


class RecordPatch(_Patch):
    member_id: str | None = None  # move to another family member
    kind: RecordKind | None = None
    title: str | None = Field(default=None, min_length=1)
    summary: str | None = None
    occurred_at: str | None = None
    ended_at: str | None = None
    status: RecordStatus | None = None
    code_system: str | None = None
    code: str | None = None
    value_num: float | None = None
    value_text: str | None = None
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    flag: Flag | None = None
    detail: dict[str, Any] | None = None
    provider: str | None = None
    reviewed: bool | None = None


class UpsertResult(_Model):
    record: Record
    created: bool  # False = an existing (member_id, dedupe_key) row was updated


class UpsertSummary(_Model):
    created: int
    updated: int
    ids: list[str]  # in input order
    created_ids: list[str] = Field(default_factory=list)  # the ids that were new, input order


class RecordQuery(_Model):
    """Filters for ``Vault.list_records`` (mirrors ``GET /api/records`` query params)."""

    member_id: str | None = None
    kinds: list[RecordKind] | None = None
    q: str | None = None  # full-text
    from_: str | None = Field(default=None, alias="from")  # occurred_at >= (date or time)
    to: str | None = None  # occurred_at <= (date or time)
    status: RecordStatus | None = None
    import_id: str | None = None
    reviewed: bool | None = None
    # Held records (waiting for review): None = left out, unless import_id is given (the
    # review list shows them); True = only held ones; False = never.
    held: bool | None = None
    limit: int = Field(default=50, ge=1, le=500)
    cursor: str | None = None  # opaque; from RecordPage.next_cursor

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class RecordPage(_Model):
    items: list[Record]  # newest occurred_at first
    next_cursor: str | None = None


class LabEntry(_Model):
    """A hand-entered panel or a table copied by the person. No raw paste is stored."""

    table: str = Field(min_length=1, max_length=65_536)
    date: str | None = Field(None, max_length=10)
    provider: str | None = Field(None, max_length=150)
    keep: list[StrictInt] | None = Field(None, min_length=1, max_length=100)


class EnteredLab(_Model):
    title: str
    display_name: str
    date: str | None
    value: str
    unit: str | None
    reference: str | None
    provider: str | None
    loinc: str | None
    flag: Flag | None
    note: str | None
    duplicate: bool


class LabReportRequest(_Model):
    record_ids: list[str] = Field(min_length=1, max_length=8)
    include_name: bool = Field(False, strict=True)
    include_provider: bool = Field(False, strict=True)


ResultRevision = Literal["corrected", "amended", "unknown"]


def result_revision(detail: dict[str, Any]) -> ResultRevision | None:
    """Only known status codes may flow from a source record into a report."""
    value = detail.get("fhir_status")
    return value if value in ("corrected", "amended", "unknown") else None


class ReportReading(_Model):
    """Only fields eligible to leave the app in a selective report."""

    title: str
    date: str | None
    value: str
    unit: str | None
    reference: str | None
    flag: Flag | None
    provider: str | None
    loinc: str | None
    revision: ResultRevision | None = None


class LabReport(_Model):
    name: str | None
    readings: list[ReportReading]
    csv: str
    fhir: str  # Download unchanged to preserve number formatting.


class LabLocation(_Model):
    """Only present when opening one specific report. Never guess a PDF page."""

    page: int | None = None
    line: str | None = None
    box: tuple[float, float, float, float] | None = None


class LabPoint(_Model):
    date: str  # YYYY-MM-DD, empty for undated tests (never the upload date)
    # A reference interval belongs to a reading, not an entire history. Numeric
    # bounds are in the series unit. Words and original units stay as printed.
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    range_source: Literal["record", "guide"] | None = None
    original_unit: str | None = None
    original_value: float | None = None
    provider: str | None = None
    source: Source | None = None
    test_code: str | None = None
    revision: ResultRevision | None = None
    value: float | None
    value2: float | None = None  # second value of a pair: diastolic for blood pressure
    flag: Flag | None = None
    record_id: str | None = None  # so every point is clickable (design §5 safety 5)
    file_id: str | None = None  # for opening the original PDF or photo, if available
    location: LabLocation | None = None
    # A plain-words note shown instead of a flag when the source supports one, e.g. a
    # resting pulse of 50 to 59 in an adult: "A little below the usual range, common in
    # active people." (medika.knowledge.labs.range_note; the flag is then "normal").
    note: str | None = None
    # A result in words ("Positive", "Small", "Not detected"): value is then None and the
    # flag is the report's ("abnormal" counts as something to discuss).
    text: str | None = None


class LabGuide(_Model):
    reference_id: str
    title: str
    insight: str
    question: str
    related: list[str]


class LabTopic(_Model):
    """A general test description. No patient data or assumed reference intervals."""

    key: str
    title: str
    what: str
    codes: list[str]
    aliases: list[str]
    guide: LabGuide | None = None


class LabSeries(_Model):
    guide: LabGuide | None = None
    what: str | None = None  # offline explanation from the lab catalogue
    search_terms: list[str] = Field(default_factory=list)
    key: str  # code when known, else normalised title; stable, URL-safe
    title: str  # the display name (medika.knowledge.labs.display)
    code: str | None = None
    unit: str | None = None  # the unit the points are in, as stored
    display_unit: str | None = None  # the same unit as people read it ("thousand/µL")
    latest: LabPoint
    ref_low: float | None = None
    ref_high: float | None = None
    points: list[LabPoint]  # oldest first
    count: int
    note: str | None = None  # the latest point's note, if any


class TimelineMonth(_Model):
    month: str  # YYYY-MM
    items: list[Record]  # newest first


class Visit(_Model):
    id: str
    member_id: str
    title: str
    clinician: str | None = None
    visit_date: str | None = None
    reason: str | None = None
    brief_md: str | None = None
    after_notes: str | None = None
    questions: list[str] = Field(default_factory=list)  # saved from answers ("Add to visit")
    created_at: str
    updated_at: str


class BriefStatus(_Model):
    """``GET /api/visits/{id}/brief-status``: warn before "Prepare again" overwrites hand
    edits, and show "Out of date" when the visit changed. Kept in vault meta under
    ``brief:<visit id>`` (no schema change)."""

    has_brief: bool
    stale: bool  # title, date, doctor, reason or questions changed since MEDIKA wrote it
    edited: bool  # the saved brief_md is not the text MEDIKA wrote (hand edits)
    generated_at: str | None = None
    previous_md: str | None = None  # hand-edited text a later "Prepare again" replaced


class VisitCreate(_Model):
    member_id: str
    questions: list[str] = Field(default_factory=list)
    title: str = Field(min_length=1)
    clinician: str | None = None
    visit_date: str | None = None
    reason: str | None = None


class VisitPatch(_Patch):
    add_questions: list[str] | None = None  # atomic, idempotent append
    title: str | None = Field(default=None, min_length=1)
    clinician: str | None = None
    visit_date: str | None = None
    reason: str | None = None
    brief_md: str | None = None
    after_notes: str | None = None
    questions: list[str] | None = None  # replaces the whole list


class Overview(_Model):
    member: Member
    age: int | None = None  # whole years
    age_months: int | None = None  # whole months; always set when birth_date is known
    conditions: list[Record] = Field(default_factory=list)  # status active
    medications: list[Record] = Field(default_factory=list)  # currently taking
    allergies: list[Record] = Field(default_factory=list)
    recent_labs: list[Record] = Field(default_factory=list)  # newest first, at most 10
    vitals: dict[str, Record] = Field(default_factory=dict)  # latest per vital, keyed by title
    immunizations: list[Record] = Field(default_factory=list)
    upcoming_visit: Visit | None = None
    counts: dict[str, int] = Field(default_factory=dict)  # per RecordKind


# ---------------------------------------------------------------- profile passcode (L5)
# A soft lock that keeps casual eyes out; it is not separate encryption (say so plainly).
#   PUT    /api/members/{id}/lock              LockSet       -> LockStatus  (set or change)
#   POST   /api/members/{id}/unlock            UnlockRequest -> LockStatus  (expires on inactivity)
#   DELETE /api/members/{id}/lock              LockRemove    -> LockStatus  (passcode or nonce)
#   POST   /api/members/{id}/lock/reset-nonce  (no body)     -> ResetNonce  (shell only:
#          header X-MEDIKA-Shell; the shell calls it after Touch ID / Mac password succeeds)
# Wrong passcode: 403 ``wrong_passcode``. Locked member's data: 423 ``locked``.


class LockSet(_Model):
    passcode: str = Field(min_length=4, max_length=64)
    current: str | None = None  # required when changing an existing passcode


class UnlockRequest(_Model):
    passcode: str = Field(min_length=1, max_length=64)


class LockRemove(_Model):
    """Exactly one of the two: the current passcode, or a reset nonce from the shell."""

    passcode: str | None = None
    reset_nonce: str | None = None


class ResetNonce(_Model):
    nonce: str  # one-time; valid for this member only
    expires_at: str  # short-lived (the vault decides; a few minutes)


class ProfileSessionStatus(_Model):
    """No identifiers or profile counts. A close invalidates every cached view."""

    generation: int
    remaining_ms: int


class ProfileSessionRequest(_Model):
    action: Literal["activity", "lock"]


class LockStatus(_Model):
    member_id: str
    locked: bool  # has a passcode
    unlocked: bool  # opened in this launch


# ---------------------------------------------------------------- suggestions


SuggestionKind = Literal["result", "medicine", "visit", "general"]


class Suggestion(_Model):
    """A suggested question for Today, drawn from the family's real records.
    ``GET /api/suggestions?member_id=`` -> ``list[Suggestion]`` (member_id optional: whole
    family). ``text`` is what the button says and what gets asked."""

    text: str
    member_id: str | None = None
    record_id: str | None = None  # the record it came from, when there is one
    kind: SuggestionKind = "general"


# ---------------------------------------------------------------- medicine labels (D111)
# For the Medicines screen. Computed in code from the specialists' FDA-label reference; no
# model call. Always "what the label says", never "safe together".
#   GET /api/members/{id}/medicine-check  -> MedicineCheck (423 locked, 404 unknown member)
#   GET /api/medicines/lookup?name=       -> MedicineLookup (400 for an empty name)

MEDICINE_NOTE = (
    "This is what the medicine labels say. It is not a full interaction check. "
    "Ask your pharmacist."
)


class CheckedMedicine(_Model):
    record_id: str | None = None
    name: str
    normalized: str | None = None  # RxNorm ingredient
    found: bool  # a label was found for it


class LabelPassage(_Model):
    between: list[str]  # the two medicines, as the family's records name them
    says_no_change: bool = False  # the label says no change or no effect is needed
    section: str
    heading: str | None = None
    text: str  # verbatim from the label
    source: str  # "FDA label for warfarin (2025-03-01)"
    url: str | None = None  # DailyMed page, shown and opened only on request


class MedicineCheck(_Model):
    available: bool  # False: the label reference is not installed; note says so, lists empty
    medicines: list[CheckedMedicine] = Field(default_factory=list)
    passages: list[LabelPassage] = Field(default_factory=list)
    note: str  # always MEDICINE_NOTE when available


class LabelSectionOut(_Model):
    title: str
    text: str


class MedicineLookup(_Model):
    available: bool
    name: str
    normalized: str | None = None
    found: bool = False
    label_title: str | None = None
    sections: list[LabelSectionOut] = Field(default_factory=list)
    source: str | None = None  # "FDA label (2025-03-01)"
    url: str | None = None  # DailyMed, shown and opened only on request
    note: str


# ---------------------------------------------------------------- references


class Reference(_Model):
    """A bundled plain-language reference text (``GET /api/references/{id}``), shown behind
    a source chip. Ships in the repo; never fetched at runtime."""

    id: str  # e.g. "medlineplus:anemia"
    title: str
    source: str  # "MedlinePlus"
    summary_md: str
    url: str | None = None  # the original page, opened only on request via the shell
    updated: str | None = None  # date the bundled text was taken


# ---------------------------------------------------------------- vault usage


class VaultUsage(_Model):
    """``GET /api/vault/usage``: what is on disk, and the offline proof for Settings."""

    records: int
    files: int
    db_bytes: int
    files_bytes: int
    models_bytes: int
    listening: list[str]  # addresses MEDIKA listens on, e.g. "127.0.0.1:52811"
    outbound_since_launch: int  # outbound connections this launch (model downloads only)


# ---------------------------------------------------------------- imports


class PatientHint(_Model):
    """The patient a file names (from FHIR, C-CDA, DICOM or a PDF header)."""

    name: str | None = None
    birth_date: str | None = None
    sex: Sex | None = None
    # The person said this file is the chosen member's (answered "who is it for", or kept a
    # page that names someone else): stored with the hint, read as Import.member_confirmed.
    confirmed: bool = False


class Import(_Model):
    id: str
    member_id: str | None = None
    source: Source
    label: str | None = None
    status: ImportStatus
    progress: float = 0.0
    message: str | None = None
    counts: dict[str, int] = Field(default_factory=dict)  # counts_json
    file_id: str | None = None
    # What the import is waiting for from the person, if anything: "member" (who is this
    # about?), "password" (a protected file: POST /api/imports/{id}/password), "review".
    needs: ImportNeeds | None = None
    patient: PatientHint | None = None  # who the file names, when it names someone
    suggested_member_id: str | None = None  # Vault.match_member(patient...) result
    # Where the file came from, in words ("family_records.zip", "Family records folder");
    # None when it was dropped in by itself.
    origin: str | None = None
    # Items MEDIKA already had (same keys as ``counts``): shown honestly, e.g. "42 results,
    # 40 already in MEDIKA".
    already_had: dict[str, int] = Field(default_factory=dict)  # already_had_json
    # One drop, one answer: every import made from the same drop (a zip, a folder, several
    # files at once) shares a batch id; the interface groups them.
    batch_id: str | None = None
    # Existing records this import matched (a file that repeated what MEDIKA had): moving the
    # import moves these too. Filled by importers (matched_json).
    matched_ids: list[str] = Field(default_factory=list)
    created_at: str
    finished_at: str | None = None

    # The person explicitly said whose this file is (answered "who is it for", or kept a page
    # naming someone else); kept through the careful read. Stored with the hint
    # (``patient.confirmed``), so no new column. Brain: "The page names Jane Q Doe; you said
    # it is Elena's".
    member_confirmed: bool = False

    @model_validator(mode="after")
    def _confirmed_from_hint(self) -> Import:
        if self.patient is not None and self.patient.confirmed and not self.member_confirmed:
            object.__setattr__(self, "member_confirmed", True)
        return self


class ImportCreate(_Model):
    member_id: str | None = None
    source: Source
    label: str | None = None
    file_id: str | None = None
    origin: str | None = None  # see Import.origin
    batch_id: str | None = None  # see Import.batch_id


class ImportUpdate(_Patch):
    # Internal only. Refuse a mixed-patient input before indexing it and
    # detach the staged file from its failed job in the same transaction.
    discard_file: bool = False
    status: ImportStatus | None = None
    progress: float | None = Field(default=None, ge=0, le=1)
    message: str | None = None
    counts: dict[str, int] | None = None  # replaces the whole dict
    member_id: str | None = None
    finished_at: str | None = None
    needs: ImportNeeds | None = None  # set None explicitly to clear
    patient: PatientHint | None = None
    suggested_member_id: str | None = None
    label: str | None = None  # a human title once the file is read, replacing the file name
    already_had: dict[str, int] | None = None  # replaces the whole dict
    matched_ids: list[str] | None = None  # replaces the whole list (Import.matched_ids)


class ImportPasswordRequest(_Model):
    password: str = Field(min_length=1)  # used once to open the file; never stored


class ImportPathRequest(_Model):
    path: str
    member_id: str | None = None


class ReviewRequest(_Model):
    accept: list[str] = Field(default_factory=list)
    reject: list[str] = Field(default_factory=list)
    # Items the person ticked one by one. "Keep all" never fills this. A held record with
    # detail.review_reason is kept only when its id is in both accept and checked.
    checked: list[str] = Field(default_factory=list)
    member_id: str | None = None  # move accepted records to this member
    treat_as: Literal["document", "imaging"] | None = None  # keep the file as this instead


# ---------------------------------------------------------------- ask


class LabEvidence(_Model):
    """Values as displayed when the answer was written. The parent citation owns the ID and date."""

    key: str
    title: str
    unit: str | None = None
    value: float | None
    text: str | None = None
    flag: Flag | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    range_source: Literal["record", "guide"] | None = None
    revision: ResultRevision | None = None
    comparable: bool = False
    calculated: bool = False
    original_unit: str | None = None
    original_value: float | None = None


class SourceRef(_Model):
    """A thing an answer was based on: one of the family's records, or a reference text."""

    record_id: str | None = None
    reference_id: str | None = None  # e.g. "medlineplus:anemia" (knowledge/ owns the ids)
    label: str
    kind: str | None = None  # RecordKind for records; "reference" otherwise
    date: str | None = None
    reading: LabEvidence | None = None
    visit_question: str | None = None  # authored question for an offline reference


class Possibility(_Model):
    name: str
    why_it_fits: str = ""
    why_it_may_not: str = ""
    common: bool | None = None  # True common, False less common, None = show no likelihood tag


class AnswerCard(_Model):
    kind: AnswerKind
    care: Care
    care_reason: str
    possibilities: list[Possibility] = Field(default_factory=list)
    at_home: list[str] = Field(default_factory=list)
    watch_for: list[str] = Field(default_factory=list)
    ask_the_doctor: list[str] = Field(default_factory=list)
    call: str | None = None  # emergency number; the brain always sets it when care == "now"


class Emergency(_Model):
    level: Literal["emergency", "urgent"]
    headline: str
    steps: list[str]
    call: str  # number to dial, e.g. "911" or "988"
    # What raised it: a red-flag rule id from brain/redflags.py, or "model:<id>" when the
    # model's own check caught it (D172, L12).
    rule: str | None = None


class LookupQuestion(_Model):
    content: str = Field(min_length=1, max_length=4000, repr=False)


class ReadingTopic(_Model):
    title: str
    summary: str
    sections: dict[str, str] = Field(default_factory=dict)
    source: str
    reference_id: str | None = None
    question: str | None = None


class QuickLookup(_Model):
    emergency: Emergency | None = None
    topics: list[ReadingTopic] = Field(default_factory=list)


class QuestionScreen(_Model):
    """Before attachment upload, screen symptoms and check who was selected."""

    emergency: Emergency | None = None
    confirm_profile: bool = False


class SecondLook(_Model):
    verdict: Literal["ok", "recheck"]
    note: str | None = None
    # Only set when the local review returned a readable verdict. Older
    # messages cannot tell us whether the model ran.
    reviewer: str | None = Field(default=None, exclude_if=lambda v: v is None)


class Conversation(_Model):
    id: str
    member_id: str | None = None  # None = whole family
    title: str | None = None
    created_at: str
    updated_at: str


class ConversationCreate(_Model):
    member_id: str | None = None
    title: str | None = None


class Message(_Model):
    id: str
    conversation_id: str
    role: Literal["user", "assistant"]
    content: str  # markdown, answer-card fence already stripped
    attachments: list[str] = Field(default_factory=list)  # file ids
    # Private vault metadata, never part of the HTTP reply. None means pre-v9.
    scope_member_ids: list[str] | None = Field(None, exclude=True)
    # Offer a visit only for a single unambiguous person, never assume the
    # currently selected profile is who an earlier reply was about.
    answered_for: str | None = None
    emergency: Emergency | None = None
    summary: AnswerCard | None = None
    sources: list[SourceRef] = Field(default_factory=list)
    second_look: SecondLook | None = None
    model: str | None = None
    # Imports started with this question ("Added lab_report.pdf to Elena's records"), so the
    # chip survives reopening the conversation. Imports deleted since are left out.
    import_ids: list[str] = Field(default_factory=list)
    created_at: str


class MessageIn(_Model):
    """What the brain hands to ``Vault.add_message`` (id and created_at are assigned)."""

    conversation_id: str
    role: Literal["user", "assistant"]
    content: str
    attachments: list[str] = Field(default_factory=list)
    emergency: Emergency | None = None
    summary: AnswerCard | None = None
    sources: list[SourceRef] = Field(default_factory=list)
    second_look: SecondLook | None = None
    model: str | None = None
    # Internal only. A question or answer may use a different person than the
    # conversation's owner, or several family members.
    scope_member_ids: list[str] | None = None
    # Optional: the vault also attaches the ids the API received with the question to the
    # next user message of that conversation (Vault.stage_message_imports).
    import_ids: list[str] = Field(default_factory=list)


class ConversationDetail(_Model):
    conversation: Conversation
    messages: list[Message]  # oldest first


class MessageCreate(_Model):
    """Body of ``POST /api/conversations/{id}/messages``."""

    content: str = Field(min_length=1)
    attachments: list[str] = Field(default_factory=list)
    member_id: str | None = None
    # Exact readings picked in Health, scoped to this conversation's owner.
    lab_ids: list[str] = Field(default_factory=list, max_length=8)
    # Imports started with this question; stored on the user message. Unknown or locked
    # ids are dropped quietly rather than failing the question.
    import_ids: list[str] = Field(default_factory=list)
    # MEDIKA answers about a family member named in the question even when another is
    # selected. True keeps ``member_id`` as sent (the "Ask about <name> instead" button).
    keep_member: bool = False


class ExplainRequest(_Model):
    record_id: str


# ---------------------------------------------------------------- SSE payloads (design §7)

SSEEventName = Literal[
    # ask / explain / brief streams (order: see Brain, L12; emergency comes first, or
    # after the records section and before any model text):
    "emergency", "context", "status", "token", "summary", "second_look", "done", "error",
    # long-lived GET streams:
    "import",  # GET /api/imports/events, data = Import
    "model",  # GET /api/models/events, data = ModelStatus
]


class ContextEvent(_Model):
    member: Member | None
    sources: list[SourceRef]


class StatusEvent(_Model):
    text: str


class TokenEvent(_Model):
    text: str  # markdown fragment


class DoneEvent(_Model):
    message_id: str | None = None  # None for streams that save no message (brief, explain)
    model: str | None = Field(default=None, exclude_if=lambda v: v is None)


class ErrorEvent(_Model):
    message: str  # plain words for the user
    code: str | None = None  # machine-readable when it helps, e.g. "locked"


SSEPayload = (
    Emergency | ContextEvent | StatusEvent | TokenEvent | AnswerCard | SecondLook
    | DoneEvent | ErrorEvent | Import | ModelStatus
)


class SSEEvent(BaseModel):
    """One server-sent event. Encoded by ``medika.sse`` as ``event: <event>`` + JSON ``data``."""

    event: SSEEventName
    data: SSEPayload

    @classmethod
    def emergency(cls, e: Emergency) -> SSEEvent:
        return cls(event="emergency", data=e)

    @classmethod
    def context(cls, member: Member | None, sources: list[SourceRef]) -> SSEEvent:
        return cls(event="context", data=ContextEvent(member=member.for_display() if member else None, sources=sources))

    @classmethod
    def status(cls, text: str) -> SSEEvent:
        return cls(event="status", data=StatusEvent(text=text))

    @classmethod
    def token(cls, text: str) -> SSEEvent:
        return cls(event="token", data=TokenEvent(text=text))

    @classmethod
    def summary(cls, card: AnswerCard) -> SSEEvent:
        return cls(event="summary", data=card)

    @classmethod
    def second_look(cls, look: SecondLook) -> SSEEvent:
        return cls(event="second_look", data=look)

    @classmethod
    def done(cls, message_id: str | None = None, *, model: str | None = None) -> SSEEvent:
        return cls(event="done", data=DoneEvent(message_id=message_id, model=model))

    @classmethod
    def error(cls, message: str, code: str | None = None) -> SSEEvent:
        return cls(event="error", data=ErrorEvent(message=message, code=code))


# ================================================================ seams (Protocols)


# ---------------------------------------------------------------- Vault  [owner: vault]


@runtime_checkable
class Vault(Protocol):
    """Everything stored on disk. The only way anyone reads or writes family data.

    Implemented by the vault builder as ``medika.db.vault.open_vault(home) -> Vault``.

    Threading and async: methods are **synchronous** and **thread-safe** (the
    implementation uses a connection per thread or a lock). A single-row call is fast enough
    to make directly from async code. Anything that loops over many rows or bytes (bulk
    upserts, add_file of a large file, export) must be called via ``asyncio.to_thread`` so
    the event loop, and with it the ask stream, never stalls.

    Errors: unknown ids raise ``medika.errors.NotFound``; bad input raises ``BadRequest``.
    Lists exclude archived members unless asked.
    """

    home: Path

    # -- meta and settings
    def get_meta(self, key: str) -> str | None: ...
    def set_meta(self, key: str, value: str | None) -> None:  # None deletes
        ...
    def get_settings(self) -> Settings: ...
    def update_settings(self, patch: SettingsPatch) -> Settings: ...
    def info(self) -> VaultInfo: ...

    # -- members
    def list_members(self, *, include_archived: bool = False) -> list[Member]: ...
    def get_member(self, member_id: str) -> Member: ...
    def create_member(self, data: MemberCreate) -> Member: ...
    def update_member(self, member_id: str, patch: MemberPatch) -> Member: ...
    def delete_member(self, member_id: str, *, purge: bool = False) -> None:
        """Archive (default: records kept, hidden from lists) or purge member + their data."""
        ...
    def profile_session(self, action: str = "check") -> ProfileSessionStatus: ...
    def is_locked(self, member_id: str) -> bool:
        """True while a passcode-protected profile is closed.
        Callers leave such members out of whole-family answers and suggestions."""
        ...
    def check_access(self, member_id: str) -> None:
        """Raise ``MemberLocked`` (423 ``locked``) if the member's data is locked."""
        ...
    def usage(self) -> VaultUsage:
        """Counts and bytes on disk; ``listening`` and ``outbound_since_launch`` come from
        ``medika.events.network``."""
        ...
    def match_member(self, name: str | None, birth_date: str | None = None) -> Member | None:
        """Best existing member for a patient named in a file, or None (importers' suggestion)."""
        ...

    # -- files (originals, content-addressed by sha256; same bytes -> same FileRef)
    def add_file(
        self,
        src: Path | bytes,
        *,
        original_name: str | None = None,
        mime: str | None = None,
        kind: FileKind | None = None,  # sniffed from name/mime/bytes when None
    ) -> FileRef: ...
    def check_file_access(self, file_id: str) -> None: ...

    def get_file(self, file_id: str) -> FileRef: ...
    def file_path(self, file_id: str) -> Path:
        """A readable path to the original (read-only). When files are encrypted at rest
        this is a temporary decrypted copy; prefer ``read_file``/``iter_file``."""
        ...
    def read_file(self, file_id: str) -> bytes:
        """The original's bytes (decrypted)."""
        ...
    def iter_file(self, file_id: str) -> Iterator[bytes]:
        """The original's bytes in chunks, decrypted on the fly (for streaming responses)."""
        ...
    def file_text(self, file_id: str) -> str | None: ...
    def set_file_text(self, file_id: str, text: str) -> None: ...
    def set_file_preview(self, file_id: str, png: bytes) -> None: ...
    def preview_path(self, file_id: str) -> Path | None: ...

    # -- records
    def upsert_record(self, rec: RecordIn) -> UpsertResult:
        """Insert, or update the row with the same (member_id, dedupe_key).

        On update, keeps id, created_at and reviewed; replaces the other fields; refreshes
        the full-text index. Safe to call twice with the same input.
        """
        ...
    def upsert_records(self, recs: Sequence[RecordIn]) -> UpsertSummary:
        """Same as upsert_record for many rows in one transaction. Use for bulk imports."""
        ...
    def get_record(self, record_id: str) -> Record: ...
    def update_record(self, record_id: str, patch: RecordPatch) -> Record: ...
    def delete_record(self, record_id: str) -> None: ...
    def list_records(self, query: RecordQuery) -> RecordPage: ...
    def search_records(
        self,
        text: str,
        *,
        member_id: str | None = None,
        kinds: Sequence[RecordKind] | None = None,
        limit: int = 20,
    ) -> list[Record]:
        """Full-text search (FTS5, best match first). The brain's retrieval entry point."""
        ...
    def lab_series(
        self,
        member_id: str,
        *,
        key: str | None = None,
        kinds: Sequence[RecordKind] = ("lab",),
        file_id: str | None = None,
    ) -> list[LabSeries]:
        """Series of numeric values (design §6): same member + same code, else normalised title.

        ``kinds=("lab",)`` gives Results; ``kinds=("vital",)`` gives Health trends (weight,
        blood pressure, heart rate, sleep, steps: Apple Health daily roll-ups are ``vital``).

        With file_id, only include series on this document. Keep the history for
        comparison, but include location data only for points in this file.

        Only groups and orders stored values; flags come from the records (computed in code
        by importers/knowledge), never from a model.
        """
        ...
    def timeline(
        self,
        member_id: str,
        *,
        from_: str | None = None,
        to: str | None = None,
        kinds: Sequence[RecordKind] | None = None,
    ) -> list[TimelineMonth]: ...
    def overview(self, member_id: str) -> Overview: ...

    # -- imports (rows only; events are published by the ImportQueue)
    def manual_labs(self, member_id: str, readings: Sequence[RecordIn], *, confirm: bool) -> list[bool]:
        """True for each existing or repeated result. Only confirmed new results are written."""
        ...

    def import_iphone(self, member_id: str, readings: Sequence[RecordIn]) -> Import:
        """Save the explicitly confirmed snapshot in one transaction, checking access again."""
        ...

    def create_import(self, data: ImportCreate) -> Import: ...
    def get_import(self, import_id: str) -> Import: ...
    def get_import_checked(self, import_id: str) -> Import: ...
    def visible_imports(
        self, *, limit: int = 50, statuses: Sequence[ImportStatus] | None = None
    ) -> list[Import]: ...
    def list_imports(
        self, *, limit: int = 50, statuses: Sequence[ImportStatus] | None = None
    ) -> list[Import]: ...
    def update_import(self, import_id: str, update: ImportUpdate) -> Import: ...
    def review_import(self, import_id: str, review: ReviewRequest) -> Import:
        """Mark accepted records reviewed (and move them if member_id), delete rejected ones."""
        ...

    # -- conversations (the brain writes messages; the API lists and deletes)
    def create_conversation(self, data: ConversationCreate) -> Conversation: ...
    def check_conversation_access(self, conversation_id: str) -> None: ...

    def include_message_members(self, message_id: str, member_ids: Sequence[str]) -> None: ...

    def get_conversation(self, conversation_id: str) -> ConversationDetail: ...
    def list_conversations(self, *, member_id: str | None = None) -> list[Conversation]: ...
    def update_conversation(
        self, conversation_id: str, *, title: str | None = None
    ) -> Conversation: ...
    def delete_conversation(self, conversation_id: str) -> None: ...
    def stage_message_imports(
        self, conversation_id: str, import_ids: Sequence[str]
    ) -> list[str]:
        """Remember import ids for the next user message added to this conversation (the
        API stages them; the brain then saves the question, and ``Message.import_ids``
        carries them). Unknown or locked ids are dropped. Returns the ids kept."""
        ...
    def clear_staged_imports(self, conversation_id: str) -> None: ...
    def add_message(self, msg: MessageIn) -> Message: ...

    # -- visits
    def create_visit(self, data: VisitCreate) -> Visit: ...
    def get_visit(self, visit_id: str) -> Visit: ...
    def list_visits(self, *, member_id: str | None = None) -> list[Visit]: ...
    def update_visit(self, visit_id: str, patch: VisitPatch) -> Visit: ...
    def delete_visit(self, visit_id: str) -> None: ...

    # -- whole vault
    def export_zip(self, dest: Path, *, passphrase: str | None = None) -> Path:
        """Write the passphrase-sealed ``.medikabackup`` file (records, originals, settings)
        to ``dest``. (The name is historical; the file is not a plain zip.)"""
        ...
    def restore_zip(self, src: Path, *, passphrase: str | None = None) -> None:
        """Replace the vault's contents with a backup made by ``export_zip``. Raises a
        ``BadRequest`` with code ``wrong_passphrase`` when the passphrase does not open it."""
        ...
    def fhir_bundle(self, member_id: str) -> dict[str, Any]:
        """One member's records as a FHIR R4 Bundle (``GET /api/members/{id}/fhir``)."""
        ...
    def erase(self) -> None:
        """Delete everything: database, files, keys. Models are erased by the ModelManager."""
        ...
    async def aclose(self) -> None:
        """Close connections and flush; called on app shutdown."""
        ...


# ---------------------------------------------------------------- models  [owner: runtime]


class ToolSpec(_Model):
    """A tool the model may call (OpenAI function format)."""

    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema of the arguments


class ToolCall(_Model):
    id: str
    name: str
    arguments: dict[str, Any]  # parsed; implementations repair or reject invalid JSON


class ChatMessage(_Model):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)  # role == "assistant"
    tool_call_id: str | None = None  # role == "tool"
    name: str | None = None  # tool name, role == "tool"


class Usage(_Model):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class ChatResult(_Model):
    content: str  # visible text ("" when the model only called tools)
    reasoning: str | None = None  # reasoning_content, when thinking was on
    tool_calls: list[ToolCall] = Field(default_factory=list)
    finish_reason: str | None = None  # "stop" | "length" | "tool_calls" | ...
    usage: Usage = Field(default_factory=Usage)
    model: str  # catalogue id that produced it


class StreamChunk(_Model):
    kind: Literal["reasoning", "text", "tool_call", "done"]
    text: str = ""  # for reasoning / text
    tool_call: ToolCall | None = None  # complete call, emitted once its arguments are whole
    finish_reason: str | None = None  # on "done"
    usage: Usage | None = None  # on "done", when known
    model: str | None = None  # actual process used, even if the preference changed mid-answer


ImageInput = bytes | Path  # PNG or JPEG bytes, or a path to one


@runtime_checkable
class ModelClient(Protocol):
    """A loaded model behind ``llama-server`` (OpenAI-compatible ``/v1/chat/completions``).

    Verified facts (docs/architecture.md, MedGemma 2 under llama-server):

    - It is a **thinking model**. Reasoning arrives separately (``reasoning_content``) and
      **counts against max_tokens**; with a small budget the visible content comes back
      empty. ``thinking=False`` must send ``chat_template_kwargs: {"enable_thinking": false}``
      (and ``reasoning_effort: "none"``). With thinking on, leave 1,500+ tokens of room.
    - ``json_schema`` (``response_format: {type: "json_schema"}``) returned empty content
      with thinking on. **Implementations force thinking off whenever json_schema is
      given**, whatever ``thinking`` says, and parse/validate the JSON before returning.
    - Tool calls work in OpenAI format; image input works as ``image_url`` data URLs.
    - It gets numbers wrong. Never let an answer depend on its arithmetic (design §5.4).

    ``images`` are attached to the last user message. ``chat`` returns when generation ends;
    ``stream`` yields reasoning and text chunks as they arrive, whole tool calls, then one
    ``done`` chunk. Both raise ``medika.errors.ModelUnavailable`` if the server is gone.
    Cancelling the consumer (closing the iterator) must stop generation on the server.
    """

    model_id: str  # catalogue id, e.g. "medgemma-2-26b-q4_k_m"
    role: ModelRole
    vision: bool  # True when the mmproj is loaded

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] | None = None,
        json_schema: dict[str, Any] | None = None,
        thinking: bool = True,
        max_tokens: int = 2048,
        temperature: float | None = None,
        images: Sequence[ImageInput] | None = None,
    ) -> ChatResult: ...

    def stream(
        self,
        messages: Sequence[ChatMessage],
        *,
        tools: Sequence[ToolSpec] | None = None,
        thinking: bool = True,
        max_tokens: int = 4096,
        temperature: float | None = None,
        images: Sequence[ImageInput] | None = None,
    ) -> AsyncIterator[StreamChunk]: ...


@runtime_checkable
class ModelManager(Protocol):
    """Downloads, starts and stops models (llama-server per model, 127.0.0.1, random port
    and api key). Implemented by runtime as ``medika.runtime.build_model_manager``.

    The clerk is only for reading documents during import (L3). ``ensure_loaded("clerk")``
    returns the doctor's client when no clerk is installed or the tier has none, so callers
    never branch on it. When the tier's ``clerk_policy`` is ``"swap"`` the clerk is never
    co-resident with the doctor: loading it unloads the doctor first, and the doctor is
    reloaded on next use. Under sustained memory pressure or swap growth, switch the doctor
    to the tier's ``fallback`` (all from ``config.MEMORY_TIERS``, never hard-coded). Loading may take a while; emit
    a ``loading`` status so the interface can say "Getting MEDIKA ready…" (design §2: ordinary
    screens never mention models). Raises
    ``ModelUnavailable`` with a plain message when it cannot load. User-facing messages
    never name models ("MEDIKA is still getting ready."); model names and sizes appear only
    through ``status()`` → ``/api/models`` (Settings → Advanced).
    """

    def status(self) -> list[ModelStatus]: ...
    async def ensure_loaded(self, role: ModelRole) -> ModelClient: ...
    async def unload(self, role: ModelRole) -> None: ...
    async def download(self, model_id: str) -> None:
        """Start (or resume) a download in the background and return at once."""
        ...
    async def cancel(self, model_id: str) -> None: ...
    async def delete(self, model_id: str) -> None: ...
    def events(self) -> AsyncIterator[ModelStatus]:
        """Every ModelStatus change, for GET /api/models/events. One iterator per listener."""
        ...
    async def aclose(self) -> None:
        """Stop every llama-server this manager started (called on app shutdown)."""
        ...


# ---------------------------------------------------------------- specialists  [owner: specialists]

SpecialistCapability = Literal["ner", "deid", "cxr", "medicines"]  # medicines: label lookup, answer in .text


class Entity(_Model):
    text: str
    # tagger: condition | medication | test
    # deid: name | birth_date | address | phone | email | url | id_number | organization | age
    label: str
    start: int
    end: int
    score: float | None = None
    normalized: str | None = None  # "sertraline" for "Zoloft"; lower-cased condition text
    code_system: str | None = None  # "RxNorm" | "CVX"
    code: str | None = None  # RxCUI or CVX code
    assertion: Literal["present", "negated", "family", "historical", "possible"] | None = None


class SpecialistInput(_Model):
    text: str | None = None
    image: bytes | None = None  # PNG/JPEG for "cxr"


class SpecialistResult(_Model):
    specialist: str
    entities: list[Entity] = Field(default_factory=list)  # ner, deid
    text: str | None = None  # deid: the redacted text
    findings: str | None = None  # cxr: a second reader's plain-words impression
    confidence: float | None = None


@runtime_checkable
class Specialist(Protocol):
    """Optional add-on model. Loaded by ``medika.specialists.load_specialists(home)``.

    ``available()`` is cheap and never downloads anything; it is False when weights or
    libraries are missing. ``run`` must not be called when it is False.
    """

    name: str
    capabilities: frozenset[SpecialistCapability]

    def available(self) -> bool: ...
    async def run(
        self, capability: SpecialistCapability, data: SpecialistInput
    ) -> SpecialistResult: ...


# ---------------------------------------------------------------- importers  [owner: importers]


@dataclass
class ImportContext:
    """Everything an Importer needs for one job. Built by the ImportQueue.

    Importers write only through ``vault``, always set ``RecordIn.dedupe_key``, and must be
    safe to run twice. Long CPU or IO work goes through ``asyncio.to_thread``.
    """

    import_id: str
    path: Path  # the dropped file or folder (a copy the importer may read freely)
    member_id: str | None  # who the user said it belongs to; None = ask/suggest
    source: Source
    vault: Vault
    file_id: str | None = None  # the stored original, when there is one
    clerk: Callable[[], Awaitable[ModelClient]] | None = None  # loads clerk (swap) or doctor
    specialists: Sequence[Specialist] = ()
    publish: Callable[[Import], None] | None = None  # set by the queue; feeds /imports/events
    counts: dict[str, int] = field(default_factory=dict)

    def progress(self, fraction: float, message: str | None = None) -> Import:
        """Report progress (0..1) with an optional plain-words message."""
        row = self.vault.update_import(
            self.import_id,
            ImportUpdate(status="reading", progress=max(0.0, min(1.0, fraction)),
                         message=message, counts=dict(self.counts)),
        )
        if self.publish:
            self.publish(row)
        return row

    def count(self, kind: str, n: int = 1) -> None:
        """Add to the per-kind tally shown on the import card ({"labs": 42, ...})."""
        self.counts[kind] = self.counts.get(kind, 0) + n


@runtime_checkable
class Importer(Protocol):
    """One source format (design §8). Registered in ``medika.importers``.

    ``sniff`` is cheap (reads at most a few KB) and returns confidence 0..1 that this
    importer handles ``path``; the queue picks the highest. ``run`` does the work, reports
    progress through ``ctx.progress`` and raises a ``MEDIKAError`` with a plain message on
    failure. The queue sets the final status (done / needs_review / failed).
    """

    name: str
    source: Source

    def sniff(self, path: Path) -> float: ...
    async def run(self, ctx: ImportContext) -> None: ...


@runtime_checkable
class ImportQueue(Protocol):
    """Background worker that runs importers so the interface never blocks.

    Implemented by importers as ``medika.importers.build_import_queue``.
    """

    async def submit(
        self,
        path: Path,
        *,
        member_id: str | None = None,
        source: Source | None = None,  # None = sniff
        label: str | None = None,
    ) -> Import:
        """Store the original, create the import row (queued) and return at once."""
        ...
    async def start(self) -> None:
        """Called once from the app's startup: start the worker and resume queued imports."""
        ...
    def events(self) -> AsyncIterator[Import]:
        """Every Import change, for GET /api/imports/events. One iterator per listener."""
        ...
    async def aclose(self) -> None: ...


# ---------------------------------------------------------------- brain  [owner: brain]


@runtime_checkable
class Brain(Protocol):
    """Answers, explanations and visit briefs. Implemented as ``medika.brain.build_brain``.

    Every stream runs the deterministic red-flag check **before** touching a model and
    yields ``emergency`` first when it hits. Event order (lead decision L12; the executable
    definition is ``medika.brain.eval_cli.event_order_ok``):

        emergency?   rule-based screen, before anything else
        context      the person only
        status*
        context      the sources
        token*       "What your records show", written by code (not emitted before the card
                     when the rule screen fired)
        status*
        emergency?   the model check (``Emergency.rule`` = "model:<id>"): after the records
                     section, before any model text, card or care level
        token*       model text; ``context`` may repeat before a token that cites a record
                     not yet listed
        status*
        summary?  second_look?
        done | error (exactly one, last)

    The rules: nothing but the screen's ``emergency`` comes before the first ``context``;
    ``context`` may repeat (the latest replaces); ``status`` may come between and after
    tokens; no ``emergency`` after the first model token; after the last token only
    ``status``, then ``summary``, ``second_look``, ``done``/``error`` in that order. A rules
    ``urgent`` card can be followed by a model ``emergency`` card; the latest wins. The brain persists
    the user message and the finished assistant message through ``Vault.add_message``.
    Streams end with ``error`` (plain words), never by raising, once the first event is out.

    Second look (L4): done by the **doctor** model itself, after the answer, in a fresh and
    separate context with thinking on: a verifier prompt that sees only the record facts and
    the draft answer. No model swap; the clerk is never involved.
    """

    def screen_before_wait(self, content: str, member_id: str | None = None, *,
                           keep_member: bool = False) -> QuestionScreen: ...

    def answer(
        self,
        conversation_id: str,
        content: str,
        attachments: Sequence[str] = (),
        member_id: str | None = None,
        *,
        keep_member: bool = False,  # don't switch to a member named in the question
        lab_ids: Sequence[str] = (),
    ) -> AsyncIterator[SSEEvent]: ...

    def explain(self, record_id: str) -> AsyncIterator[SSEEvent]: ...

    def visit_brief(self, visit_id: str) -> AsyncIterator[SSEEvent]:
        """status/token/done; saves ``brief_md`` on the visit when finished."""
        ...

    async def suggestions(self, member_id: str | None = None) -> list[Suggestion]:
        """For ``GET /api/suggestions``. Built from records in code (no model call needed)."""
        ...
