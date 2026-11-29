import json
import sqlite3
import time

from .config import DATA, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS issues (
  key TEXT PRIMARY KEY,          -- "<project>:<issue id>", e.g. "drupal:3412345"
  source TEXT, grp TEXT, project TEXT, id INTEGER,
  title TEXT, status TEXT, category TEXT, priority TEXT,
  component TEXT, version TEXT,
  tags TEXT, assignees TEXT,     -- JSON lists
  comment_count INTEGER, mr_count INTEGER,
  created INTEGER, changed INTEGER,
  url TEXT, body TEXT
);
CREATE INDEX IF NOT EXISTS issues_project ON issues(project, changed);
CREATE TABLE IF NOT EXISTS terms (tid INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS sync_state (project TEXT PRIMARY KEY, last_changed INTEGER, last_run INTEGER);
CREATE TABLE IF NOT EXISTS tracking (
  key TEXT PRIMARY KEY,
  effort TEXT, fit INTEGER, decision TEXT, summary TEXT,  -- Claude's assessment
  state TEXT,                                            -- your progress
  updated INTEGER,
  verdict TEXT                                           -- full Claude API verdict (JSON)
);
"""

ISSUE_COLUMNS = ("key", "source", "grp", "project", "id", "title", "status", "category",
                 "priority", "component", "version", "tags", "assignees", "comment_count",
                 "mr_count", "created", "changed", "url", "body")


def connect() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    # A long `dh sync` and a `dh show` can run at once: WAL + a generous timeout.
    conn = sqlite3.connect(DB_PATH, timeout=60)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass  # another process holds the DB; it will switch on a later run
    conn.executescript(SCHEMA)
    # DBs created before the verdict column existed.
    if "verdict" not in {r[1] for r in conn.execute("PRAGMA table_info(tracking)")}:
        conn.execute("ALTER TABLE tracking ADD COLUMN verdict TEXT")
    return conn


def upsert_issue(conn: sqlite3.Connection, issue: dict) -> None:
    row = {**issue, "tags": json.dumps(issue["tags"]), "assignees": json.dumps(issue["assignees"])}
    cols = ", ".join(ISSUE_COLUMNS)
    marks = ", ".join(f":{c}" for c in ISSUE_COLUMNS)
    conn.execute(f"INSERT OR REPLACE INTO issues ({cols}) VALUES ({marks})", row)


def update_tracking(conn, key: str, **fields) -> None:
    fields = {k: v for k, v in fields.items() if v is not None}
    conn.execute("INSERT OR IGNORE INTO tracking (key) VALUES (?)", (key,))
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    conn.execute(f"UPDATE tracking SET {sets}, updated = :now WHERE key = :key",
                 {**fields, "key": key, "now": int(time.time())})
    conn.commit()
