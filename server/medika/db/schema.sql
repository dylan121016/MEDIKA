-- MEDIKA vault schema, version 1. Source of truth: docs/architecture.md §6.
-- All ids are text ULIDs. Times are ISO 8601 UTC strings; dates are YYYY-MM-DD.
-- Applied by medika.db.migrate(); never edit a shipped version, add a migration instead.
-- This file is the version 1 baseline; versions 2 to 7 are MIGRATION_2..MIGRATION_7 in
-- medika/db/__init__.py (current version: medika.db.SCHEMA_VERSION). v4 adds
-- messages.imports_json (imports started with a chat question); v5 records.held (waiting
-- for review); v6 imports.already_had_json and imports.batch_id; v7 imports.matched_json.

CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- keys: schema_version, consent_accepted_at, emergency_number, country, onboarding_done,
--       appearance, second_look, keep_loaded_minutes  (booleans stored as '1' / '0')

CREATE TABLE members (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  relation TEXT,              -- free text: "me", "daughter", "mother"
  birth_date TEXT,
  sex TEXT,                   -- female | male | other | unknown
  pronouns TEXT,
  color TEXT NOT NULL,        -- one of eight avatar colours (config.AVATAR_COLORS)
  photo_file_id TEXT,
  height_cm REAL, weight_kg REAL, blood_type TEXT,
  notes TEXT,                 -- anything the family wants MEDIKA to keep in mind
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, archived_at TEXT
);

CREATE TABLE files (            -- originals, stored content-addressed under vault/files/
  id TEXT PRIMARY KEY,
  sha256 TEXT NOT NULL UNIQUE,
  original_name TEXT, mime TEXT, bytes INTEGER,
  kind TEXT NOT NULL,          -- pdf | image | dicom | fhir | ccda | apple_health | text | other
  preview_path TEXT,           -- rendered PNG for viewer, when applicable
  text TEXT,                   -- extracted or OCR text
  created_at TEXT NOT NULL
);

CREATE TABLE imports (          -- one row per thing the user dropped in
  id TEXT PRIMARY KEY,
  member_id TEXT REFERENCES members(id),
  source TEXT NOT NULL,        -- apple_health | fhir | ccda | pdf | image | dicom | text | manual
  label TEXT,                  -- shown to the user
  status TEXT NOT NULL,        -- queued | reading | needs_review | done | failed
  progress REAL DEFAULT 0, message TEXT,
  counts_json TEXT,            -- {"labs": 42, "medications": 3, ...}
  file_id TEXT REFERENCES files(id),
  created_at TEXT NOT NULL, finished_at TEXT
);

-- Later columns come from migrations in medika/db/__init__.py (never edit a shipped
-- version): v2 adds needs, patient_json, suggested_member_id; v3 adds origin TEXT (where
-- the file came from, e.g. "family_records.zip"; null when dropped by itself).

CREATE TABLE records (          -- every dated thing on the timeline
  id TEXT PRIMARY KEY,
  member_id TEXT NOT NULL REFERENCES members(id),
  kind TEXT NOT NULL,          -- lab | vital | medication | condition | allergy | immunization
                               -- | procedure | encounter | document | imaging | note | symptom
  title TEXT NOT NULL,         -- human title: "LDL cholesterol", "Chest X-ray", "Amoxicillin"
  summary TEXT,                -- one or two plain sentences
  occurred_at TEXT,            -- when it happened (start)
  ended_at TEXT,
  status TEXT,                 -- active | resolved | completed | stopped | unknown
  code_system TEXT, code TEXT, -- LOINC, RxNorm, SNOMED, ICD-10, CVX when known
  value_num REAL, value_text TEXT, unit TEXT,
  ref_low REAL, ref_high REAL, ref_text TEXT,
  flag TEXT,                   -- low | high | critical_low | critical_high | normal | abnormal | null
  detail_json TEXT,            -- kind-specific extras (dose, route, frequency, performer, ...)
  provider TEXT,               -- clinician or organisation
  source TEXT NOT NULL,        -- same vocabulary as imports.source
  import_id TEXT REFERENCES imports(id),
  file_id TEXT REFERENCES files(id),
  dedupe_key TEXT,             -- stable hash for idempotent re-import
  confidence REAL,             -- 1.0 structured source; lower when a model read it
  reviewed INTEGER DEFAULT 0,  -- user confirmed a model-read item
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  UNIQUE(member_id, dedupe_key)
);
CREATE INDEX records_member_kind_time ON records(member_id, kind, occurred_at);
CREATE INDEX records_code ON records(member_id, code_system, code);

-- Full-text index over records. Contentless, so it stores no copy of the text; the fts rowid
-- equals records.rowid. contentless_delete=1 (SQLite >= 3.43) lets the vault delete and
-- replace rows by rowid. Decisions log D3: records has no INTEGER PRIMARY KEY, so VACUUM may
-- renumber rowids; the vault must rebuild this index after any VACUUM.
CREATE VIRTUAL TABLE records_fts USING fts5(
  title, summary, value_text, body, content='', contentless_delete=1
);
-- kept in step by vault code; body is the linked file text when short, or detail text

CREATE TABLE conversations (
  id TEXT PRIMARY KEY,
  member_id TEXT REFERENCES members(id),   -- who it is about; null = whole family
  title TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE messages (
  id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  role TEXT NOT NULL,          -- user | assistant
  content TEXT NOT NULL,       -- markdown
  attachments_json TEXT,       -- [file_id]
  emergency_json TEXT,         -- red-flag result, if any
  summary_json TEXT,           -- structured answer card (section 9)
  sources_json TEXT,           -- [{record_id | reference_id, label}]
  second_look_json TEXT,
  model TEXT, created_at TEXT NOT NULL
);

CREATE TABLE visits (           -- visit preparation and notes
  id TEXT PRIMARY KEY,
  member_id TEXT NOT NULL REFERENCES members(id),
  title TEXT NOT NULL, clinician TEXT, visit_date TEXT, reason TEXT,
  brief_md TEXT,               -- the one-page brief
  after_notes TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
