# UI spec — Somaari themes

Layout (panel, pages, sizes) still follows the Kinetic Swiss canvas exports `design/light.dc.html`, `design/dark.dc.html` (reference for layout only; open one section with `grep -n 'id="p-dash"'` etc.). Colours, fonts and shapes come from the themes below (D-17, 2026-10-19), the same four as somaari-site, shared through somaari-common (D-18): its `docs/THEME_SPEC.md` is the standard.

## Themes
`/theme/theme.js` (from somaari-common, served by the `/theme/<path>` route from `somaari_theme.static_dir()`; classic blocking script in `<head>`) sets `html[data-theme]` before first paint and fills `<meta name="theme-color">`. Order: `?theme=<id>` (preview, never saved) → saved choice (`localStorage` `somaari-theme`) → seasonal schedule by the date in India (Asia/Kolkata). `:root` holds rangoli, so the page keeps it without JS.

| id | Picker label | Look | Fonts (body / display) |
|---|---|---|---|
| `rangoli` (no-JS look) | Rangoli | plain marigold page, cream panel and cards with an indigo underline, indigo accent, vermilion accent text | Hanken Grotesk / Marcellus 400 |
| `monsoon` | Monsoon | plain grey-blue page, white-ish panel and cards with a soft shadow, teal accent | Hanken Grotesk / Literata 600 |
| `graphite` (default) | Graphite | plain cool-grey near-black page, graphite panel and cards, marigold-orange accent | Inter / Inter Tight 700 |
| `liquid-glass` | Liquid Glass | dark navy with blue/teal/pink glows, frosted panel, pill buttons | Onest / Onest 600 |

Schedule (in somaari-common `theme/theme.js`, tested there): empty for now, so Auto always shows the default, `graphite`. (Warm Tactile, Dasara – Jamboo Savari, Deepavali – Deepa and Kannada Rajyotsava were removed on 2026-11-13, D-22; Pi Console was replaced by Graphite on 2026-11-17.)
Picker: Theme button (44px, half-filled circle icon) in the panel footer opens a popover of radios: Auto (seasonal), then the four themes. `theme.js` adds the radios to the empty `<fieldset>`. Esc / click outside / tab out closes it. Opens upward; downward below 900px.

## Tokens (CSS custom properties)
The standard tokens come from `/theme/themes.css`; every theme sets all of them (somaari-common THEME_SPEC §4): `color-scheme`, `--page-bg`, `--card-bg`, `--field-bg`, `--line`, `--shadow`, `--fg`, `--subtle`, `--accent`, `--accent-text`, `--on-accent`, `--focus`, `--btn-radius`, `--radius`, `--field-radius`, `--font`, `--font-display`, `--display-weight`, `--display-tracking` and more. `css/app.css` derives this app's tokens from them in one block for every theme (`--bg: var(--page-bg)`, `--muted-fg: var(--subtle)`, calendar shades by `color-mix`), so a theme added in somaari-common works here with no change. The per-theme blocks after it are optional fine-tuning (the exact calendar shades; liquid-glass's glows and frosted panel). The tokens the app uses:
`--page-bg` (body, may hold grain/glows) · `--bg` (solid surface) · `--fg` · `--card-bg` / `--card-edge` (Dashboard cards, summary band) · `--panel` / `--panel-bg` / `--panel-fg` / `--panel-line` · `--field` (inputs, board cells) · `--line` · `--track` · `--muted-fg` (done text) · `--accent` · `--on-accent` (text on accent) · `--accent-text` (accent as text) · `--focus` · `--drop-hover` · `--today-cell` · `--weekend` (Sat/Sun in Calendar; Dashboard day headers) · `--weekend-cell` (Sat/Sun Dashboard board cells) · `--radius` / `--btn-radius` / `--field-radius` · `--shadow` · `--font` / `--font-display` / `--display-weight` / `--display-tracking`.

Fonts: self-hosted woff2 from somaari-common, at `/theme/fonts/` (Latin subsets; Onest also its arrows, ✓ and ↻), `OFL-<Family>.txt` beside them. No Google Fonts call; a browser downloads only the faces its theme uses.
Outside Liquid Glass, ✓ ↗ ↵ ← → may render from the fallback font; that's expected.
Type: page titles 72px in the display font and weight; big numerals 84–120px display font; body 16–20px.
Rules: 2px fg rule under page titles; 1px `--line` between rows. Radius and shadows come from the theme tokens.

## Dates
- Dates are shown and typed in the format chosen in Settings → Display (dd/mm/yyyy default; mm/dd/yyyy; yyyy-mm-dd). Stored and sent as ISO `YYYY-MM-DD`.
- Every date input is a text box in that format plus a 📅 button (44px) that opens the browser's calendar. Native `<input type=date>` isn't shown, because it uses the browser's locale format. Typed dates accept / - . or spaces and 2-digit years; an invalid date or one before `min` shows "Use dd/mm/yyyy" / "Pick … or later".
- Short labels ("Thu 17 Oct", "17 Oct 06:00") stay as they are; ISO dates printed in status lines use the chosen format.

## Shell
- Left panel (flex 1 1 240px, `--panel`): logo "somaari—plan", big date "06" + weekday/month, nav, footer "Week NN / YYYY".
- Nav buttons (min-height 52px): Today (shows "N open"), Calendar, Dashboard (shows done/planned), Done, New plan ↗, plus Settings and About (small, at the bottom; About last).
- Active item: `--accent` background, `--on-accent` text, `aria-current="page"`.
- Main: flex 999 1 640px, padding 28px 36px. Content uses the full width (no max-width; changed 2026-10-08 for large monitors). Forms stay narrow: Settings ≤640px, About ≤760px, Done search ≤480px. Above 900px the panel is sticky and 100vh tall, so its footer (week, Theme) stays in view on long pages. Below 900px the panel stacks on top.
- Exactly one page visible at a time.

## Today
Title "Today (N open)". Ordered list sorted by priority. Row: task ID ("SP-12", 16px/800 muted, the task's database id, not a running number), title (24px/600), meta line: priority badge · step · "Created …" · "Closed …" or orange "Open" tag. Right: "Edit" (1px `--line` border) then "Mark done" / "Done ✓" button (2px border, ≥48px tall). Done = strikethrough + muted text.

## Editing a task (D-09)
"Edit" on Today rows, Calendar Day rows and Dashboard cards swaps that row/card for an inline form (2px accent border): Title · Step (tag, suggestions) · Priority · Date · Time, then Save (accent) · Cancel · "Delete…".
- Done tasks: "Edit" is visible but disabled (like "Move"), with a "Reopen the task to edit it" tooltip. Reopen (Today's "Done ✓" toggle or the Done page) enables Edit and Move again.
- One task edited at a time. Opening focuses Title; Esc or Cancel closes and returns focus to its Edit button; Save does the same.
- "Delete…" asks first: "Delete this task? This can't be undone." with Delete (accent border) · Keep (focused). Delete is for mistakes; finished work is marked done, not deleted.
- Errors show inline (`role=alert`); typed values are kept.

## Calendar
Title = range label. Segmented Day / Week / Month (active = 800 weight + 2px underline, `aria-pressed`).
- Week: 7 columns, big day numerals, items with a 3px left rule (accent = High, fg = others, muted = done). An item is a button: it opens the Day view for its date, and focus moves to the Day button.
- Month: Mon-first grid, out-of-month muted, today cell filled accent, "N tasks" label. The label is a button that opens the Day view for that date.
- Weekend: Sat/Sun columns (week) and Sat/Sun headers + cells (month) use `--weekend`; today's highlight wins.
- Day: rows like Today (task ID first) with created/closed.
- Week items and Dashboard cards start the title with the task ID (muted, 0.9em). Task IDs show on every page that lists tasks: Today, Calendar Day/Week, Dashboard, Done.
Wide content scrolls horizontally inside its own container.

## Dashboard
1. Summary band (3 cells, 1px dividers): This week done/planned · progress by step (4px bars) · Last week done/planned + moved items (from `/api/moved`, D-07) + not done.
2. Board: header row of days; lanes High / Medium / Low; cells `--field`, today column `--today-cell`.
   Weekend: Sat/Sun headers `--weekend`, Sat/Sun cells `--weekend-cell`; today and drop-hover win.
   Cards: `--bg`, 1.5px fg border, task ID + title 13px/600, step, small "Move" and "Edit" buttons (inline editor as above, fields stacked).
   Open cards due today or earlier also get a small "Done" button (marks done; Today, Calendar and nav counts refresh).
   Done cards: struck-through title, "Move" visible but disabled, not draggable.
   Drag: `draggable`, dragover highlights the cell with `--drop-hover` + dashed accent outline.
   Tap fallback: "Move" selects (3px accent outline) → every cell shows "Move here" → banner with Cancel.
   Live status line (`role=status`) confirms each move.

## Done
Title "Done (N)". Search box (title or step, 250 ms debounce). Finished tasks newest first, grouped by the week they were closed (2px rule + "5 Oct – 11 Oct · N done"). Row: task ID (as Today), title, meta (priority badge · step · "Due …" · "Closed …"), "Reopen" (2px) and "Reopen on…" (1px) buttons. Reopen keeps a future due date, else moves it to today. "Reopen on…" swaps in a date picker (min today, default tomorrow or the future due date) · Reopen · Cancel; Esc cancels. Status line says where it went ("Reopened for today: …"). Archive = done; there is no separate archive (D-09). Shows the latest 500; search finds older ones.

## New plan ↗
Title "Plan in. Tasks out." Two columns:
- Left: 01 Upload plans (multi-file; per file: Schedule [Week starting | Dates inside the file | Auto] + Date, Remove) · 02 Paste text (Schedule [Use dates in the text | Week starting | A single day | Auto] + Date + Tasks per day) · "Generate plan →" accent button → preview list before commit.
- Auto schedule: choosing **Auto** applies across all files/text in the upload and opens a Questions panel before the preview: ranked plan list ("Is this order right?", draggable + ↑/↓ buttons, urgency badge, `est. X d`, date range, and per-plan "Include (tracked elsewhere)" checkbox when detected), capacity (`tasks/day`) + Include weekends (remembered in `[plan]`), Task granularity (`One task per item` / `One task per step`), and only low-confidence answers (`< confidence_review`). **Preview tasks →** / **Skip** opens the grouped preview: per-plan header (`#rank`, title, urgency badge, `est. X d`, date range, deadline warnings) and per-step subheaders (`est. X d`); editable rows and **← Questions** work across all 4 themes (`rangoli`, `monsoon`, `graphite`, `liquid-glass`), light/dark, and wrap cleanly at 380 px.
- Steps (tags): one-line muted hints (13px, `code` for headings) close 01 and 02. 01: "Tags: each `## heading` tags the tasks under it. `## Step 1: Domain (this week)` → Domain". 02: "Tags: same rule as files. Lines with no `## heading` get the Step above, or no tag." 02 has a "Step (tag)" field applied to pasted tasks without a heading step. The preview row has an editable Step box. All step inputs suggest steps already in use (`<datalist>`), max 30 chars.
- Right: 03 Quick add, a chat log (`role=log`). User bubble right (fg bg), result card left: TASK/MEETING badge, parsed date/time, title, optional "Step (tag)" field, "Add to plan" / "Added ✓", "Discard". The log shows pending cards only: an added card shows "Added ✓" until you leave New plan, then drops off (its task is on Today/Calendar). "Clear N" by the heading (when 2+ pending) discards all pending cards. Added entries stay in the DB as history (D-11). Input + "Add ↵" (Enter submits).

## Settings → plugins (D-21)
- Below Server, one fieldset per installed plugin, drawn from its declared fields (checkbox, time, text, number): description, read-only status lines (never secrets), fields, **Save <title>** (primary) and one button per action, then a `role=status` line for results.
- No plugin installed: a single "Plugins" fieldset with one hint line pointing to GUIDE → Plugins. Same field styles as the rest of Settings (44 px controls), all themes, 380 px.

## About
- Follows somaari-site/common/docs/ABOUT_SPEC.md. App name (48px/800) + "vX · build <commit> · <date>" (muted), then Developer and Debug info sections: 20px/800 heading on a 2px fg rule, label/value rows (label 14px `--muted-fg`, 1px `--line` between rows; stacked below 480px). Links in `--accent-text`.
- **Copy debug info** (primary button) copies the spec's text block; `role=status` says copied/failed (falls back to `execCommand` on plain-http LAN). "Show copied text" disclosure shows the exact block.

## Accessibility
Buttons for all actions (no clickable divs). Visible focus ring (2px `--focus`, 2px offset). Every input has a label. Contrast: text on accent always `--on-accent`.
