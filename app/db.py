"""SQLite schema and connection helpers. One file, JSON1 for structured blobs."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  project TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
  doc_id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL REFERENCES cases(case_id),
  filename TEXT NOT NULL,
  path TEXT NOT NULL,
  kind TEXT NOT NULL,             -- 'xlsx' | 'pdf' | 'pptx' | ...
  sha256 TEXT,
  status TEXT DEFAULT 'uploaded', -- uploaded | profiled | loaded | failed
  error TEXT,
  uploaded_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sheets (
  doc_id TEXT NOT NULL REFERENCES documents(doc_id),
  sheet TEXT NOT NULL,
  sheet_index INTEGER,
  max_row INTEGER, max_col INTEGER,
  n_cells INTEGER, n_numeric INTEGER, n_text INTEGER, n_error INTEGER,
  error_cells TEXT,               -- JSON list of {cell, value}
  pair_kind TEXT,                 -- 'Abs' | 'Mes' | NULL
  pair_with TEXT,                 -- the partner sheet name
  n_tables INTEGER, n_quarantined INTEGER,
  loaded INTEGER DEFAULT 0,       -- 1 if an adapter turned it into assertions
  PRIMARY KEY (doc_id, sheet)
);

CREATE TABLE IF NOT EXISTS sheet_tables (
  table_id TEXT PRIMARY KEY,      -- doc:sheet:T<n>
  doc_id TEXT NOT NULL, sheet TEXT NOT NULL,
  header_rows TEXT,               -- JSON list of row numbers
  first_data_row INTEGER, last_data_row INTEGER,
  n_data_rows INTEGER,
  headers TEXT,                   -- JSON {col: header path}
  status TEXT NOT NULL,           -- 'ok' | 'quarantined'
  reasons TEXT,                   -- JSON list of strings
  notes TEXT                      -- JSON list of strings
);

CREATE TABLE IF NOT EXISTS assertions (
  assertion_id TEXT PRIMARY KEY, case_id TEXT,
  entity_key TEXT,            -- project/alignment/section/type/CH-xxxxx
  entity_type TEXT, alignment TEXT DEFAULT 'MAIN', section TEXT,
  datum TEXT,                 -- 'DESIGN' | 'EXISTING'   <-- required on this project
  ch_from_m INTEGER, ch_to_m INTEGER,
  attribute TEXT, value_raw TEXT, value_norm TEXT, unit TEXT,
  doc_id TEXT, page_no INTEGER, sheet TEXT, cell TEXT,
  table_id TEXT, row_no INTEGER, bbox TEXT,
  extractor TEXT, confidence REAL,
  record_id TEXT              -- the source record (one table row) this came from
);
CREATE INDEX IF NOT EXISTS ix_assert_case_entity ON assertions(case_id, entity_key);
CREATE INDEX IF NOT EXISTS ix_assert_record ON assertions(record_id);
-- evidence lookups by the cited cell or page box (ribbon, evidence viewer): a full scan per citation otherwise
CREATE INDEX IF NOT EXISTS ix_assert_doc_cell ON assertions(doc_id, sheet, cell);
CREATE INDEX IF NOT EXISTS ix_assert_doc_page ON assertions(doc_id, page_no);

CREATE TABLE IF NOT EXISTS entities (
  entity_key TEXT NOT NULL, case_id TEXT NOT NULL,
  entity_type TEXT, family TEXT, alignment TEXT, section TEXT,
  datum TEXT, ch_from_m INTEGER, ch_to_m INTEGER,
  local_id TEXT, label TEXT,
  in_extent INTEGER,          -- 1 inside project design extent, 0 outside, NULL n/a
  n_records INTEGER, n_assertions INTEGER,
  PRIMARY KEY (case_id, entity_key)
);
CREATE INDEX IF NOT EXISTS ix_entities_ch ON entities(case_id, ch_from_m);

CREATE TABLE IF NOT EXISTS resolutions (
  case_id TEXT, record_id TEXT, entity_key TEXT,
  tier TEXT,                  -- 'T1'..'T4' | 'NEW'
  score REAL, reason TEXT,
  PRIMARY KEY (case_id, record_id)
);

CREATE TABLE IF NOT EXISTS datum_map (
  case_id TEXT, kind TEXT DEFAULT 'anchor',
  from_datum TEXT, to_datum TEXT,
  anchor_from INTEGER, anchor_to INTEGER, source TEXT
);

-- The record headers entity resolution needs. Persisted so re-resolving a case never
-- re-reads its source files.
CREATE TABLE IF NOT EXISTS records (
  record_id TEXT NOT NULL, case_id TEXT NOT NULL, doc_id TEXT NOT NULL,
  kind TEXT, table_id TEXT, sheet TEXT, row_no INTEGER,
  entity_type TEXT, section TEXT, datum TEXT, ch_from_m INTEGER, ch_to_m INTEGER,
  local_id TEXT, label TEXT, converted INTEGER DEFAULT 0,
  extractor TEXT, confidence REAL,
  PRIMARY KEY (case_id, record_id)
);

-- Page (PDF) or slide (pptx) text and class. Feeds the template check and evidence.
CREATE TABLE IF NOT EXISTS pages (
  doc_id TEXT NOT NULL, page_no INTEGER NOT NULL,
  kind TEXT, n_chars INTEGER, n_images INTEGER, image_frac REAL, text TEXT,
  PRIMARY KEY (doc_id, page_no)
);

-- Check results: findings, passes and unevaluable checks. Priority and confidence are two
-- independent axes and are stored separately; nothing multiplies them.
CREATE TABLE IF NOT EXISTS observations (
  obs_id TEXT NOT NULL, case_id TEXT NOT NULL,
  check_id TEXT NOT NULL, family TEXT,
  status TEXT NOT NULL,       -- 'finding' | 'pass' | 'unevaluable' | 'note'
  title TEXT, summary TEXT,
  impact TEXT,                -- SAFETY_CRITICAL | CONTRACTUAL | QUANTITY | FINANCIAL | DOCUMENTATION
  priority TEXT,              -- CRITICAL | MAJOR | MINOR | INFO
  confidence REAL, confidence_band TEXT,
  datum TEXT,                 -- required whenever the observation cites chainage
  detail TEXT,                -- JSON: tables and figures for the page
  evidence TEXT,              -- JSON list of {doc_id, doc, sheet, cell, page_no, bbox, value, note}
  severity TEXT,              -- findings only: CRITICAL | MAJOR | MINOR | ADVISORY (NHAI's named field)
  code_clause TEXT,           -- the IRC / MoRTH / contract clause the check rests on, where there is one
  suggested_action TEXT,      -- what the appraising officer does next, one line
  PRIMARY KEY (case_id, obs_id)
);

-- The appraising officer's decision on a finding. Kept apart from observations, which a re-run rewrites.
CREATE TABLE IF NOT EXISTS reviews (
  case_id TEXT NOT NULL, obs_id TEXT NOT NULL,
  decision TEXT NOT NULL,     -- accept | reject | ask
  note TEXT, decided_at TEXT,
  PRIMARY KEY (case_id, obs_id)
);
"""

MIGRATIONS = [
    "ALTER TABLE documents ADD COLUMN role TEXT",
    "ALTER TABLE documents ADD COLUMN role_label TEXT",
    "ALTER TABLE sheet_tables ADD COLUMN pages TEXT",
    "ALTER TABLE observations ADD COLUMN severity TEXT",
    "ALTER TABLE observations ADD COLUMN code_clause TEXT",
    "ALTER TABLE observations ADD COLUMN suggested_action TEXT",
]


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    p = Path(path or config.DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def init_db(path: Path | str | None = None) -> Path:
    p = Path(path or config.DB_PATH)
    con = connect(p)
    con.executescript(SCHEMA)
    for stmt in MIGRATIONS:
        try:
            con.execute(stmt)
        except sqlite3.OperationalError as exc:  # column already present
            if "duplicate column" not in str(exc):
                raise
    con.commit()
    con.close()
    return p


def seed_datum_map(con: sqlite3.Connection, case_id: str) -> int:
    con.execute("DELETE FROM datum_map WHERE case_id = ?", (case_id,))
    for a in config.DATUM_SEED:
        con.execute(
            "INSERT INTO datum_map(case_id, kind, from_datum, to_datum, anchor_from, anchor_to, source)"
            " VALUES (?,?,?,?,?,?,?)",
            (case_id, a["kind"], a["from_datum"], a["to_datum"], a["anchor_from"], a["anchor_to"], a["source"]),
        )
    con.commit()
    return len(config.DATUM_SEED)
