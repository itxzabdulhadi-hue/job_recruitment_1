"""Database layer: SQLite, migrations, helpers. Stdlib only."""
import os, sqlite3, uuid, json, time
from datetime import datetime, timezone

DB_PATH = os.environ.get("DATABASE_URL", "data/app.db")
if DB_PATH.startswith("sqlite:///"):
    DB_PATH = DB_PATH[len("sqlite:///"):]

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def new_uuid():
    return str(uuid.uuid4())

def get_conn():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  full_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','candidate')),
  candidate_id TEXT, is_active INTEGER DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS candidates (
  id TEXT PRIMARY KEY, readable_id TEXT UNIQUE NOT NULL,
  full_name TEXT NOT NULL, professional_title TEXT, phone TEXT, email TEXT,
  city TEXT, country TEXT, linkedin TEXT, github TEXT, portfolio TEXT,
  dob TEXT, nationality TEXT, summary TEXT, years_experience TEXT,
  main_expertise TEXT, career_objective TEXT, strengths TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS education (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  degree TEXT, institution TEXT, field TEXT, start_date TEXT, grad_date TEXT,
  expected_grad TEXT, grade TEXT, achievements TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS work_experience (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  job_title TEXT, company TEXT, employment_type TEXT, start_date TEXT, end_date TEXT,
  currently_working INTEGER DEFAULT 0, responsibilities TEXT, achievements TEXT,
  technologies TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS additional_experience (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  kind TEXT, title TEXT, organization TEXT, start_date TEXT, end_date TEXT,
  description TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS skills (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  category TEXT, name TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  name TEXT, description TEXT, role TEXT, technologies TEXT, outcomes TEXT, url TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS certifications (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  name TEXT, issuer TEXT, issue_date TEXT, credential_id TEXT, credential_url TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS languages (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  name TEXT, proficiency TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS additional_info (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  kind TEXT, title TEXT, description TEXT, sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS preferences (
  id TEXT PRIMARY KEY, candidate_id TEXT UNIQUE NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  job_titles TEXT, industries TEXT, locations TEXT, work_arrangement TEXT,
  employment_type TEXT, experience_level TEXT, expected_salary TEXT,
  availability_date TEXT, notice_period TEXT, work_authorization TEXT
);
CREATE TABLE IF NOT EXISTS cv_records (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  version INTEGER NOT NULL, template TEXT DEFAULT 'classic', sections TEXT DEFAULT '[]',
  content_snapshot TEXT DEFAULT '{}', file_path TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_configs (
  id TEXT PRIMARY KEY, provider TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
  auth_type TEXT NOT NULL, enabled INTEGER DEFAULT 0,
  credentials_enc TEXT DEFAULT '', config_json TEXT DEFAULT '{}',
  status TEXT DEFAULT 'disconnected', last_success_at TEXT, last_error TEXT,
  last_error_at TEXT, usage_json TEXT DEFAULT '{}', updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, readable_id TEXT UNIQUE NOT NULL,
  external_id TEXT, title TEXT, company TEXT, company_website TEXT,
  description TEXT, responsibilities TEXT, qualifications TEXT, skills TEXT,
  experience_req TEXT, location TEXT, country TEXT, employment_type TEXT,
  work_arrangement TEXT, salary TEXT, posting_date TEXT, closing_date TEXT,
  source_provider TEXT, sources_json TEXT DEFAULT '[]',
  listing_url TEXT, application_url TEXT,
  last_retrieved TEXT, last_verified TEXT, verification_status TEXT DEFAULT 'UNCERTAIN',
  verification_evidence TEXT DEFAULT '', multi_source INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS job_searches (
  id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
  search_date TEXT NOT NULL, criteria_json TEXT DEFAULT '{}', providers_json TEXT DEFAULT '[]',
  retrieved INTEGER DEFAULT 0, verified INTEGER DEFAULT 0, uncertain INTEGER DEFAULT 0,
  expired INTEGER DEFAULT 0, status TEXT DEFAULT 'completed', cached INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS search_results (
  id TEXT PRIMARY KEY, search_id TEXT NOT NULL REFERENCES job_searches(id) ON DELETE CASCADE,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  UNIQUE(search_id, job_id)
);
CREATE TABLE IF NOT EXISTS verification_records (
  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  checked_at TEXT NOT NULL, status TEXT NOT NULL, evidence TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audit_log (
  id TEXT PRIMARY KEY, user_id TEXT, action TEXT, detail TEXT, created_at TEXT NOT NULL
);
"""

# Columns added after the first release. init_db() adds them to pre-existing
# databases so upgrades do not require deleting data.
_MIGRATIONS = [
    ("jobs", "multi_source", "ALTER TABLE jobs ADD COLUMN multi_source INTEGER DEFAULT 0"),
]

def init_db():
    conn = get_conn()
    try:
        conn.executescript(SCHEMA)
        for table, column, ddl in _MIGRATIONS:
            cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if cols and column not in cols:
                conn.execute(ddl)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_verification ON jobs(verification_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_external ON jobs(external_id)")
        conn.commit()
    finally:
        conn.close()

def next_readable_id(conn, prefix, counter_name):
    conn.execute("INSERT OR IGNORE INTO counters(name,value) VALUES(?,0)", (counter_name,))
    conn.execute("UPDATE counters SET value=value+1 WHERE name=?", (counter_name,))
    row = conn.execute("SELECT value FROM counters WHERE name=?", (counter_name,)).fetchone()
    return f"{prefix}-{row['value']:06d}"

def audit(conn, user_id, action, detail=""):
    conn.execute("INSERT INTO audit_log(id,user_id,action,detail,created_at) VALUES(?,?,?,?,?)",
                 (new_uuid(), user_id, action, str(detail)[:2000], now_iso()))

def row_to_dict(r):
    if r is None: return None
    return dict(r)
