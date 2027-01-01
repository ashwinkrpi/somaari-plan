# Data model (SQLite, `app/schema.sql`)

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE sources (
  id          INTEGER PRIMARY KEY,
  kind        TEXT NOT NULL CHECK (kind IN ('file','text','quick')),
  name        TEXT,                 -- file name, or NULL for pasted text
  content_sha TEXT NOT NULL,        -- sha256 of normalised content (AI cache key)
  schedule    TEXT CHECK (schedule IN ('week','day','in_text','auto')), -- NULL for kind 'quick'
  anchor_date TEXT,                 -- week start or single day, YYYY-MM-DD
  per_day     INTEGER DEFAULT 4,
  created_at  TEXT NOT NULL
);

CREATE TABLE tasks (
  id          INTEGER PRIMARY KEY,
  source_id   INTEGER REFERENCES sources(id) ON DELETE SET NULL,
  title       TEXT NOT NULL,
  step        TEXT,                 -- heading/phase from the plan, or typed by the user; ≤30 chars, NULL = no tag
  type        TEXT NOT NULL DEFAULT 'task' CHECK (type IN ('task','meeting')),
  priority    TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('High','Medium','Low')),
  due_date    TEXT NOT NULL,        -- YYYY-MM-DD
  due_time    TEXT,                 -- HH:MM, meetings or explicit times only
  sort_order  INTEGER DEFAULT 0,    -- within day+priority cell
  ai_conf     REAL,                 -- lowest Jev confidence used for this task; NULL if manual
  effort_days REAL,                 -- planned effort in days from Auto schedule; NULL otherwise
  reviewed    INTEGER DEFAULT 1,    -- 0 = flagged in preview and not yet confirmed
  created_at  TEXT NOT NULL,        -- ISO 8601 with +05:30
  closed_at   TEXT                  -- NULL = open
);
CREATE INDEX tasks_due ON tasks(due_date);
CREATE INDEX tasks_closed ON tasks(closed_at DESC, id DESC) WHERE closed_at IS NOT NULL;
CREATE INDEX tasks_open_due ON tasks(due_date) WHERE closed_at IS NULL;
CREATE INDEX tasks_step ON tasks(step, created_at) WHERE step IS NOT NULL AND step <> '';

CREATE TABLE task_moves (          -- D-07: one row per due_date change (drag, Move, edit, reopen)
  id          INTEGER PRIMARY KEY,
  task_id     INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  from_date   TEXT NOT NULL,        -- YYYY-MM-DD before the change
  to_date     TEXT NOT NULL,        -- YYYY-MM-DD after
  moved_at    TEXT NOT NULL         -- ISO 8601 with +05:30
);
CREATE INDEX task_moves_from ON task_moves(from_date);
CREATE INDEX task_moves_task ON task_moves(task_id);

CREATE TABLE ai_cache (
  key         TEXT PRIMARY KEY,     -- sha256(provider + model + prompt/question-set version + state)
  provider    TEXT, model TEXT,     -- e.g. jev / jev-1.13.0
  response    TEXT NOT NULL,        -- validated JSON
  created_at  TEXT NOT NULL
);

CREATE TABLE chat (
  id INTEGER PRIMARY KEY, text TEXT NOT NULL, parsed TEXT NOT NULL, -- JSON card
  task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL, created_at TEXT NOT NULL
);
CREATE INDEX chat_pending ON chat(id DESC) WHERE task_id IS NULL;
```

## Rules
- "Done" means `closed_at IS NOT NULL`. There is no separate status column.
- Week = Monday–Sunday.
- Rescheduling changes `due_date`; it never touches `created_at`. Every actual `due_date` change adds a `task_moves` row; deleting a task deletes its moves.
- "Moved" for a week = tasks with a move whose `from_date` is in that week and whose current `due_date` is outside it.
- Backups carry `moves`; import adds them only for tasks it adds (backups without `moves` still import).
- Auto schedule stores `effort_days` per task (step effort split across its tasks, or full step effort in `per_step` mode); backups without `effort_days` import with `NULL`. Existing DBs migrate on startup via `app/db.py`.
- User-entered steps (preview, paste, quick add, PATCH) are whitespace-collapsed and cut to 30 chars; blank → NULL.
- Reopening (closed → open) never leaves a task in the past: a past `due_date` becomes today; an explicit past date is refused (400). Future due dates are kept.
- Archive = done: there is no archive flag. Done tasks stay where they are; the Done page lists them by `closed_at` (D-09).
- Sources can't be deleted yet (`/api/sources` isn't built). If one is deleted, its tasks stay (`ON DELETE SET NULL` sets `source_id` to NULL); a "remove tasks too" choice is planned, not built.
