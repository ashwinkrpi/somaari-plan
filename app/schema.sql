PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
  id          INTEGER PRIMARY KEY,
  kind        TEXT NOT NULL CHECK (kind IN ('file','text','quick')),
  name        TEXT,
  content_sha TEXT NOT NULL,
  schedule    TEXT CHECK (schedule IN ('week','day','in_text','auto')),
  anchor_date TEXT,
  per_day     INTEGER DEFAULT 4,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
  id          INTEGER PRIMARY KEY,
  source_id   INTEGER REFERENCES sources(id) ON DELETE SET NULL,
  title       TEXT NOT NULL,
  step        TEXT,
  type        TEXT NOT NULL DEFAULT 'task' CHECK (type IN ('task','meeting')),
  priority    TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('High','Medium','Low')),
  due_date    TEXT NOT NULL,
  due_time    TEXT,
  sort_order  INTEGER DEFAULT 0,
  ai_conf     REAL,
  effort_days REAL,
  reviewed    INTEGER DEFAULT 1,
  created_at  TEXT NOT NULL,
  closed_at   TEXT
);
CREATE INDEX IF NOT EXISTS tasks_due ON tasks(due_date);
CREATE INDEX IF NOT EXISTS tasks_closed ON tasks(closed_at DESC, id DESC) WHERE closed_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS tasks_open_due ON tasks(due_date) WHERE closed_at IS NULL;
CREATE INDEX IF NOT EXISTS tasks_step ON tasks(step, created_at) WHERE step IS NOT NULL AND step <> '';

CREATE TABLE IF NOT EXISTS task_moves (
  id          INTEGER PRIMARY KEY,
  task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  from_date   TEXT NOT NULL,
  to_date     TEXT NOT NULL,
  moved_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS task_moves_from ON task_moves(from_date);
CREATE INDEX IF NOT EXISTS task_moves_task ON task_moves(task_id);

CREATE TABLE IF NOT EXISTS ai_cache (
  key         TEXT PRIMARY KEY,
  provider    TEXT, model TEXT,
  response    TEXT NOT NULL,
  created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat (
  id INTEGER PRIMARY KEY, text TEXT NOT NULL, parsed TEXT NOT NULL,
  task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_pending ON chat(id DESC) WHERE task_id IS NULL;
