"""SQLite helpers: connect (WAL, foreign keys) and migrate from schema.sql."""
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import ROOT

IST = ZoneInfo("Asia/Kolkata")
SCHEMA = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_DB = ROOT / "data" / "somaari.db"


def now_iso():
    return datetime.now(IST).isoformat(timespec="seconds")


def connect(path=None):
    path = Path(path or DEFAULT_DB)
    if not path.parent.is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def migrate(conn):
    conn.executescript(SCHEMA.read_text())
    cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
    if "effort_days" not in cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN effort_days REAL")
    src_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='sources'").fetchone()
    if src_sql and "'auto'" not in src_sql[0]:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript(
            "CREATE TABLE sources_new ("
            "  id INTEGER PRIMARY KEY,"
            "  kind TEXT NOT NULL CHECK (kind IN ('file','text','quick')),"
            "  name TEXT,"
            "  content_sha TEXT NOT NULL,"
            "  schedule TEXT CHECK (schedule IN ('week','day','in_text','auto')),"
            "  anchor_date TEXT,"
            "  per_day INTEGER DEFAULT 4,"
            "  created_at TEXT NOT NULL"
            ");"
            "INSERT INTO sources_new (id, kind, name, content_sha, schedule, anchor_date, per_day, created_at)"
            " SELECT id, kind, name, content_sha, schedule, anchor_date, per_day, created_at FROM sources;"
            "DROP TABLE sources;"
            "ALTER TABLE sources_new RENAME TO sources;"
        )
        conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()


def init_db(path=None):
    conn = connect(path)
    migrate(conn)
    conn.close()
