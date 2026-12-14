# Changelog

## v0.1.0 — unreleased

First public release.

- Pages: Today, Calendar (day / week / month), Dashboard (7-day board by priority, drag or tap to move), Done (search, reopen), New plan, Settings.
- New plan: upload a `.md` plan or paste text, review an editable preview, then commit dated tasks. Dates are read by rules first; undated lines take the date above them. **Auto** schedule ranks multiple undated plans by urgency/deadline/size, estimates step effort (`tasks.effort_days`), asks only low-confidence questions, and packs tasks around already-booked days using `[plan]` capacity and weekend settings.
- Quick add: one line in chat becomes a task card (rules first, Jev only for a date the rules miss).
- Steps (tags) on tasks, inline edit and delete, created/closed timestamps (Asia/Kolkata).
- AI: TypeSafe Jev for typed decisions; optional LLM (OpenRouter, Gemini or any OpenAI-compatible server; model is configurable) only to rewrite loose prose, or for full extraction with `mode = "llm"`. `mode = "off"` works with no AI at all. Answers are cached, so re-uploading a plan makes no AI calls.
- About page: version, build, developer info and **Copy debug info** (shared somaari About spec).
- Backup: JSON export and add-only import from Settings.
- Themes shared with somaari.in: Rangoli, Monsoon, Graphite (default), Liquid Glass; Auto picks one by the date in India. theme.js, the shared tokens and the fonts come from somaari-common (served at `/theme/`). Keyboard and 380 px phone width supported; date format setting.
- Runs on a Raspberry Pi 5 with Flask, Waitress and SQLite; no frontend build step.
- Plugins (optional, installed separately): the core finds packages in the `somaari_plan.plugins` entry-point group and shows their settings and buttons in Settings. First plugin, **Telegram** (`plugins/telegram`, `uv sync --extra telegram`): today's open tasks sent to Telegram once a day at a time set in Settings, or one-shot via `--run-plugin telegram` (`--dry-run` / `--force`) for cron.
- Standalone desktop mode (`--extra desktop`, `./run.sh`, `--desktop`, `--web`) using `pywebview` on `127.0.0.1` alongside optional systemd user service deployment. The desktop launcher appears once under Utility; the GTK window uses locale-independent date handling and opens wide enough to show the app beside its navigation.
- Can run as a systemd user service that starts at boot; the guide lists the steps.
