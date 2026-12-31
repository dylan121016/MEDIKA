// Mirrors server/medika/contracts.py (the source of truth). Keep in step by hand:
// same names, same fields, same optionality. Times are ISO 8601 UTC; dates YYYY-MM-DD.

// ---------------------------------------------------------------- vocabularies

export type Sex = "female" | "male" | "other" | "unknown";
export type RecordKind =
  | "lab" | "vital" | "medication" | "condition" | "allergy" | "immunization"
  | "procedure" | "encounter" | "document" | "imaging" | "note" | "symptom";
export type Source =
  | "apple_health" | "fhir" | "ccda" | "pdf" | "image" | "dicom" | "text" | "manual";
export type FileKind =
  | "pdf" | "image" | "dicom" | "fhir" | "ccda" | "apple_health" | "text" | "other";
export type ImportStatus = "queued" | "reading" | "needs_review" | "done" | "failed";
export type RecordStatus = "active" | "resolved" | "completed" | "stopped" | "unknown";
export type Flag = "low" | "high" | "critical_low" | "critical_high" | "normal" | "abnormal";
export type ModelRole = "doctor" | "clerk" | "specialist";
export type ModelState = "missing" | "downloading" | "ready" | "loading" | "loaded" | "error";
export type Care = "now" | "today" | "this_week" | "routine" | "self_care";
export type AnswerKind = "symptom" | "result" | "general" | "medicine_check";
export type Appearance = "system" | "light" | "dark";
export type Units = "us" | "metric";
export type ImportNeeds = "member" | "password" | "review";
export const AVATAR_COLORS = [
  "sage", "clay", "oat", "forest", "sage-deep", "clay-deep", "oat-deep", "forest-deep",
] as const;
export type AvatarColor = (typeof AVATAR_COLORS)[number];

// ---------------------------------------------------------------- errors

export interface ErrorBody {
  /** retry_after_seconds: on 429 "too_many_tries" (passcode), seconds until another try. */
  error: { code: string; message: string; retry_after_seconds?: number | null };
}

// ---------------------------------------------------------------- app

export interface VaultInfo {
  encrypted: boolean;
  key_store?: string | null;
  filevault: boolean | null;
  path?: string | null;
}

export interface ModelStatus {
  role: ModelRole;
  id: string;
  name: string;
  size_gb: number;
  state: ModelState;
  progress: number;
  message?: string | null;
  /** What the first run installs: the tier's doctor (or Settings.doctor_model) plus the add-ons. */
  recommended: boolean;
  /** Fetched in the background after first run (the tier's lighter fallback, and the clerk
   *  where the tier installs it); skippable in Settings → Advanced; never with --lite. */
  optional_followup: boolean;
  /** The person said "Not now" (DELETE on an optional download); hide it. Downloading it by
   *  hand clears it. (L9) The server always sends it; optional here only so older mock data
   *  still type-checks. */
  skipped?: boolean;
  /** Plain title for the chooser and extras card ("Standard", "Largest version"); fall back to `name`. */
  label?: string | null;
  /** One line about it ("For Macs with less than 24 GB."); no line when null. */
  note?: string | null;
}

export interface Status {
  sample?: boolean;
  app: string;
  version: string;
  consent_accepted: boolean;
  onboarding_done: boolean;
  vault: VaultInfo;
  /** MEDIKA can answer: a main model is downloaded. Model details: GET /api/models only. */
  ready: boolean;
  memory_gb: number;
}

export interface ConsentRequest {
  accepted: boolean;
}

export interface OnboardingRequest {
  done: boolean;
}

export interface ConsentResponse {
  consent_accepted: boolean;
  accepted_at: string | null;
}

export interface Settings {
  emergency_number: string;
  /** ISO code, or null for "somewhere else" (send null or "other"): no country-specific
   *  numbers such as 988 anywhere; the person's own emergency_number is used. */
  country: string | null;
  appearance: Appearance;
  second_look: boolean;
  keep_loaded_minutes: number;
  profile_lock_minutes: number;
  /** Main-model quality level (catalogue id); null = automatic by memory. */
  doctor_model: string | null;
  /** How values are shown; stored values keep their original unit. */
  units: Units;
  /** L11: use the separate document reader for imports when it is installed; default off. */
  use_document_reader: boolean;
}
export type SettingsPatch = Partial<Settings>;

/** POST /api/vault/erase[?models=true] */
export interface EraseRequest {
  confirm: "erase";
}

/** POST /api/members/{id}/purge: delete a person and everything of theirs for good. */
export interface MemberPurge {
  confirm: "delete";
}

/** POST /api/imports/{id}/move: give every record of an import to someone else. */
export interface ImportMove {
  member_id: string;
}

/** Answer to POST /api/imports/{id}/move. moved 0 = nothing changed (show `message`). */
export interface ImportMoveResult {
  import: Import;
  moved: number;
  already_had: number;
  message: string;
}

/**
 * POST /api/vault/export -> one passphrase-sealed `.medikabackup` file (not a zip).
 * Restore: POST /api/vault/restore, multipart `file` + `passphrase`.
 * A wrong passphrase answers 400 "wrong_passphrase".
 */
export interface ExportRequest {
  passphrase: string; // 8 to 256 characters
}

// ---------------------------------------------------------------- family

export interface Member {
  id: string;
  name: string;
  relation?: string | null;
  birth_date?: string | null;
  sex?: Sex | null;
  pronouns?: string | null;
  color: string;
  photo_file_id?: string | null;
  height_cm?: number | null;
  weight_kg?: number | null;
  blood_type?: string | null;
  notes?: string | null;
  created_at: string;
  updated_at: string;
  archived_at?: string | null;
  /** Profile passcode (L5): `locked` = has a passcode; `unlocked` = opened in this launch. */
  locked: boolean;
  unlocked: boolean;
}

type MemberServerFields = "id" | "created_at" | "updated_at" | "archived_at" | "locked" | "unlocked";
export type MemberCreate = Partial<Omit<Member, MemberServerFields>> & { name: string };
export type MemberPatch = Partial<Omit<Member, MemberServerFields>>;

// ---------------------------------------------------------------- files

/** GET /api/files/{id}/text: the text MEDIKA read from a document (404 when none, 423 locked). */
export interface FileText {
  text: string;
}

export interface FileRef {
  id: string;
  sha256: string;
  original_name?: string | null;
  mime?: string | null;
  bytes?: number | null;
  kind: FileKind;
  has_preview: boolean;
  has_text: boolean;
  created_at: string;
}

export interface UploadResult {
  file_id: string;
}

// ---------------------------------------------------------------- records

// Named HealthRecord (contracts.Record) so it does not shadow TypeScript's Record<K, V>.
export interface HealthRecord {
  id: string;
  member_id: string;
  kind: RecordKind;
  title: string;
  summary?: string | null;
  occurred_at?: string | null;
  ended_at?: string | null;
  status?: RecordStatus | null;
  code_system?: string | null;
  code?: string | null;
  value_num?: number | null;
  value_text?: string | null;
  unit?: string | null;
  ref_low?: number | null;
  ref_high?: number | null;
  ref_text?: string | null;
  flag?: Flag | null;
  detail: { [key: string]: unknown };
  provider?: string | null;
  source: Source;
  import_id?: string | null;
  file_id?: string | null;
  dedupe_key?: string | null;
  confidence?: number | null;
  reviewed: boolean;
  created_at: string;
  updated_at: string;
  /** Labs and measurements: the one plain name to show everywhere (unknown tests keep their title). Read-only. */
  display_name?: string | null;
  /** Labs and measurements: the unit as people read it ("thousand/µL"). Read-only. */
  display_unit?: string | null;
  /** Read from a document and waiting to be confirmed: only in that import's review list. */
  held?: boolean;
}

export interface RecordCreate {
  member_id: string;
  kind: RecordKind;
  title: string;
  summary?: string | null;
  occurred_at?: string | null;
  ended_at?: string | null;
  status?: RecordStatus | null;
  value_num?: number | null;
  value_text?: string | null;
  unit?: string | null;
  ref_low?: number | null;
  ref_high?: number | null;
  ref_text?: string | null;
  detail?: { [key: string]: unknown };
  provider?: string | null;
  file_id?: string | null;
}

export type RecordPatch = Partial<
  Omit<HealthRecord, "id" | "source" | "import_id" | "file_id" | "dedupe_key" | "confidence" | "created_at" | "updated_at" | "display_name" | "display_unit" | "held">
>;

export interface RecordPage {
  items: HealthRecord[];
  next_cursor: string | null;
}

export interface LabPoint {
  date: string;
  ref_low?: number | null;
  ref_high?: number | null;
  ref_text?: string | null;
  range_source?: "record" | "guide" | null;
  original_unit?: string | null;
  original_value?: number | null;
  provider?: string | null;
  source?: HealthRecord["source"] | null;
  test_code?: string | null;
  revision?: "amended" | "corrected" | "unknown" | null;
  value: number | null;
  /** Second value of a pair: diastolic for blood pressure. */
  value2?: number | null;
  flag?: Flag | null;
  record_id?: string | null;
  file_id?: string | null;
  /** Read only for the requested PDF or photo. History points have no page text. */
  location?: { page: number | null; line: string | null; box: number[] | null } | null;
  /** Plain-words note shown instead of a flag, e.g. a resting pulse of 55 in an adult. */
  note?: string | null;
  /** A result in words ("Positive", "Small"): value is null; flag "abnormal" = to discuss. */
  text?: string | null;
}

export interface LabReportRequest {
  record_ids: string[];
  include_name: boolean;
  include_provider: boolean;
}

export interface ReportReading {
  title: string;
  date: string | null;
  value: string;
  unit: string | null;
  reference: string | null;
  flag: Flag | null;
  provider: string | null;
  loinc: string | null;
  revision?: LabPoint["revision"];
}

export interface LabReport {
  name: string | null;
  readings: ReportReading[];
  csv: string;
  fhir: string;
}

export interface LabGuide {
  reference_id: string;
  title: string;
  insight: string;
  question: string;
  related: string[];
}

export interface LabEntryRequest {
  table: string;
  date?: string | null;
  provider?: string | null;
  keep?: number[];
}

export interface EnteredLab {
  title: string;
  display_name: string;
  date: string | null;
  value: string;
  unit: string | null;
  reference: string | null;
  provider: string | null;
  loinc: string | null;
  flag: Flag | null;
  note: string | null;
  duplicate: boolean;
}

export interface LabTopic {
  key: string;
  title: string;
  what: string;
  codes: string[];
  aliases: string[];
  guide: LabGuide | null;
}

export interface LabSeries {
  guide?: LabGuide | null;
  what?: string | null;
  search_terms?: string[];
  key: string;
  /** The display name. */
  title: string;
  code?: string | null;
  /** The unit the points are in, as stored. */
  unit?: string | null;
  /** The same unit as people read it ("thousand/µL"). */
  display_unit?: string | null;
  latest: LabPoint;
  ref_low?: number | null;
  ref_high?: number | null;
  points: LabPoint[];
  count: number;
  /** The latest point's note, if any. */
  note?: string | null;
}

export interface TimelineMonth {
  month: string; // YYYY-MM
  items: HealthRecord[];
}

export interface Visit {
  id: string;
  member_id: string;
  title: string;
  clinician?: string | null;
  visit_date?: string | null;
  reason?: string | null;
  brief_md?: string | null;
  after_notes?: string | null;
  /** Questions saved from answers ("Add to visit"). */
  questions: string[];
  created_at: string;
  updated_at: string;
}

/** GET /api/visits/{id}/brief-status: warn before "Prepare again" overwrites hand edits. */
export interface BriefStatus {
  has_brief: boolean;
  /** Title, date, doctor, reason or questions changed since MEDIKA wrote the brief. */
  stale: boolean;
  /** The saved brief_md is not the text MEDIKA wrote. */
  edited: boolean;
  generated_at: string | null;
  /** Hand-edited text that a later "Prepare again" replaced, so nothing is lost. */
  previous_md: string | null;
}

export interface VisitCreate {
  member_id: string;
  questions?: string[];
  title: string;
  clinician?: string | null;
  visit_date?: string | null;
  reason?: string | null;
}

export type VisitPatch = { add_questions?: string[] } & Partial<
  Pick<Visit, "title" | "clinician" | "visit_date" | "reason" | "brief_md" | "after_notes" | "questions">
>;

export interface Overview {
  member: Member;
  age: number | null;
  age_months: number | null;
  conditions: HealthRecord[];
  medications: HealthRecord[];
  allergies: HealthRecord[];
  recent_labs: HealthRecord[];
  vitals: { [title: string]: HealthRecord };
  immunizations: HealthRecord[];
  upcoming_visit: Visit | null;
  counts: { [kind: string]: number };
}

// ---------------------------------------------------------------- profile passcode (L5)
// A soft lock that keeps casual eyes out; not separate encryption (say so plainly).
//   PUT    /api/members/{id}/lock              LockSet       -> LockStatus
//   POST   /api/members/{id}/unlock            UnlockRequest -> LockStatus (this launch)
//   DELETE /api/members/{id}/lock              LockRemove    -> LockStatus
//   POST   /api/members/{id}/lock/reset-nonce  (shell only)  -> ResetNonce
// Wrong passcode: 403 "wrong_passcode". A locked member's data: 423 "locked".

export interface LockSet {
  passcode: string; // 4 to 64 characters
  current?: string | null; // required when changing an existing passcode
}

export interface UnlockRequest {
  passcode: string;
}

/** Exactly one of the two. */
export interface LockRemove {
  passcode?: string | null;
  reset_nonce?: string | null;
}

export interface ResetNonce {
  nonce: string;
  expires_at: string;
}

export interface LockStatus {
  member_id: string;
  locked: boolean; // has a passcode
  unlocked: boolean; // opened in this launch
}

// ---------------------------------------------------------------- suggestions

export type SuggestionKind = "result" | "medicine" | "visit" | "general";

/** GET /api/suggestions?member_id= -> Suggestion[] (member_id optional: whole family). */
export interface Suggestion {
  text: string;
  member_id?: string | null;
  record_id?: string | null;
  kind: SuggestionKind;
}

// ---------------------------------------------------------------- specialists

/** A span a specialist add-on found in text (tagger or privacy filter). */
export interface Entity {
  text: string;
  /** tagger: condition | medication | test; privacy filter: name | birth_date | address |
   *  phone | email | url | id_number | organization | age */
  label: string;
  start: number;
  end: number;
  score?: number | null;
  normalized?: string | null; // "sertraline" for "Zoloft"
  code_system?: string | null; // "RxNorm" | "CVX"
  code?: string | null;
  assertion?: "present" | "negated" | "family" | "historical" | "possible" | null;
}

// ---------------------------------------------------------------- medicine labels (D111)
// GET /api/members/{id}/medicine-check -> MedicineCheck (423 locked, 404 unknown member)
// GET /api/medicines/lookup?name=      -> MedicineLookup (400 for an empty name)
// What the label says, never "safe together". No model call.

export interface CheckedMedicine {
  record_id?: string | null;
  name: string;
  normalized?: string | null; // RxNorm ingredient
  found: boolean;
}

export interface LabelPassage {
  between: string[]; // the two medicines, as the records name them
  says_no_change: boolean;
  section: string;
  heading?: string | null;
  text: string; // verbatim from the label
  source: string; // "FDA label for warfarin (2025-03-01)"
  url?: string | null; // DailyMed, opened only on request
}

export interface MedicineCheck {
  /** False: the label reference is not installed; `note` says so and the lists are empty. */
  available: boolean;
  medicines: CheckedMedicine[];
  passages: LabelPassage[];
  note: string;
}

export interface LabelSectionOut {
  title: string;
  text: string;
}

export interface MedicineLookup {
  available: boolean;
  name: string;
  normalized?: string | null;
  found: boolean;
  label_title?: string | null;
  sections: LabelSectionOut[];
  source?: string | null; // "FDA label (2025-03-01)"
  url?: string | null;
  note: string;
}

// ---------------------------------------------------------------- references and usage

/** GET /api/references/{id}: a bundled reference text behind a [[ref:ID]] chip. */
export interface Reference {
  id: string;
  title: string;
  source: string; // "MedlinePlus"
  summary_md: string;
  url?: string | null;
  updated?: string | null;
}

/** GET /api/vault/usage: what is on disk, and the offline proof. */
export interface VaultUsage {
  records: number;
  files: number;
  db_bytes: number;
  files_bytes: number;
  models_bytes: number;
  listening: string[]; // e.g. "127.0.0.1:52811"
  outbound_since_launch: number;
}

// ---------------------------------------------------------------- imports

export interface PatientHint {
  name?: string | null;
  birth_date?: string | null;
  sex?: Sex | null;
  confirmed?: boolean; // the person said this file is the chosen member's
}

export interface Import {
  id: string;
  member_id?: string | null;
  source: Source;
  label?: string | null;
  status: ImportStatus;
  progress: number;
  message?: string | null;
  counts: { [kind: string]: number };
  /** The person explicitly said whose this file is (answered "who is it for", or kept a page naming someone else). */
  member_confirmed?: boolean;
  file_id?: string | null;
  /** Waiting for the person: who it is about, a file password (POST /api/imports/{id}/password), or review. */
  needs?: ImportNeeds | null;
  /** Who the file names, when it names someone. */
  patient?: PatientHint | null;
  suggested_member_id?: string | null;
  /** Where the file came from, in words ("family_records.zip", "Family records folder"); null when dropped by itself. */
  origin?: string | null;
  /** Items MEDIKA already had, same keys as counts ("40 already in MEDIKA"). */
  already_had: { [kind: string]: number };
  /** Imports from one drop (zip, folder, several files) share this; group by it. */
  batch_id?: string | null;
  /** Existing records this import matched; moving the import moves them too. */
  matched_ids?: string[];
  created_at: string;
  finished_at?: string | null;
}

export interface ImportPathRequest {
  path: string;
  member_id?: string | null;
}

export interface ImportPasswordRequest {
  password: string;
}

export interface ReviewRequest {
  accept: string[];
  reject: string[];
  /** Items the person ticked one by one; "Keep all" never fills this. A flagged item
   *  (detail.review_reason) is kept only when it is in both accept and checked. */
  checked?: string[];
  member_id?: string | null;
  /** Keep the file as this instead of the rows read from it. */
  treat_as?: "document" | "imaging" | null;
}

// ---------------------------------------------------------------- ask

/** Info string of the fenced answer-card block (stripped by the server; never rendered). */
export const ANSWER_CARD_FENCE = "medika-card";
/** The two level-2 headings an answer's markdown uses, in order (design §10.3). */
export const ANSWER_SECTIONS = ["What your records show", "What it could mean"] as const;

/** A copy of the result at answer time. Its date and ID belong to the citation. */
export type LabEvidence = Pick<LabPoint, "ref_low" | "ref_high" | "ref_text" | "range_source" |
  "original_unit" | "original_value" | "value" | "text" | "flag" | "revision"> & {
  key: string;
  title: string;
  unit?: string | null;
  comparable: boolean;
  calculated: boolean;
};

export interface SourceRef {
  reading?: LabEvidence | null;
  visit_question?: string | null;
  record_id?: string | null;
  reference_id?: string | null;
  label: string;
  kind?: string | null;
  date?: string | null;
}

export interface Possibility {
  name: string;
  why_it_fits: string;
  why_it_may_not: string;
  /** true common, false less common, null = show no likelihood tag. */
  common?: boolean | null;
}

export interface AnswerCard {
  kind: AnswerKind;
  care: Care;
  care_reason: string;
  possibilities: Possibility[];
  at_home: string[];
  watch_for: string[];
  ask_the_doctor: string[];
  call?: string | null;
}

export interface Emergency {
  level: "emergency" | "urgent";
  headline: string;
  steps: string[];
  call: string;
  rule?: string | null;
}

export interface SecondLook {
  reviewer?: string | null;
  verdict: "ok" | "recheck";
  note?: string | null;
}

export interface Conversation {
  id: string;
  member_id?: string | null;
  title?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConversationCreate {
  member_id?: string | null;
  title?: string | null;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  attachments: string[];
  emergency?: Emergency | null;
  summary?: AnswerCard | null;
  sources: SourceRef[];
  second_look?: SecondLook | null;
  model?: string | null;
  answered_for?: string | null;
  /** Imports started with this question, for the "Added … to …'s records" chip. */
  import_ids: string[];
  created_at: string;
}

export interface ConversationDetail {
  conversation: Conversation;
  messages: Message[];
}

export interface MessageCreate {
  content: string;
  lab_ids?: string[];
  attachments?: string[];
  member_id?: string | null;
  /** Imports started with this question; unknown ids are ignored. */
  import_ids?: string[];
  /** Keep member_id as sent instead of switching to a member named in the question
   *  (the "Ask about <name> instead" button). */
  keep_member?: boolean;
}

export interface ExplainRequest {
  record_id: string;
}

// ---------------------------------------------------------------- SSE events (design §7)

export interface ContextEvent {
  member: Member | null;
  sources: SourceRef[];
}

/** Events of the ask / explain / brief streams, in order (some optional). */
export type AskEvent =
  | { event: "emergency"; data: Emergency }
  | { event: "context"; data: ContextEvent }
  | { event: "status"; data: { text: string } }
  | { event: "token"; data: { text: string } }
  | { event: "summary"; data: AnswerCard }
  | { event: "second_look"; data: SecondLook }
  | { event: "done"; data: { message_id: string | null; model?: string | null } }
  | { event: "error"; data: { message: string; code?: string | null } };

export type ImportEvent = { event: "import"; data: Import };
export type ModelEvent = { event: "model"; data: ModelStatus };

export type SSEEventName = AskEvent["event"] | ImportEvent["event"] | ModelEvent["event"];

/** GET /api/emergency-numbers (brain): only numbers checked on official pages; the last entry
 * is {country: "other", emergency: null}, where the person types their own number. */
export interface EmergencyNumbers {
  country: string;
  name: string;
  emergency: string | null;
  crisis: string | null;
  crisis_name?: string | null;
}
