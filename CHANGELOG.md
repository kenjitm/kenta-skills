# Changelog

## 0.5.0 (2026-12-14)

- New skill `reference-accounts`: finds ~5 viral Instagram accounts on the user's topic, reads ~36 reels of each
  in Chrome (`recoger.js`, the web's media endpoint: plays, length, full caption, paid, owner; one request every
  ~0.7 s) and pools hook and caption patterns into a Markdown draft (`resume.py`: rel = views ÷ the account's
  median, viral ≥ 3×; paid, collaboration, recent and no-view reels listed apart). The agent then looks at the
  first seconds of the top reels and writes the report with strategies and topic ideas.
  - CSVs from `posting-times` work too (the account comes from the file name).
  - Tests: 17 Python (`unittest`) and 6 for the collector's pure helpers (`node --test`); synthetic
    `ejemplo.csv`.
- `posting-times`: the note about Instagram's internal APIs now says the collector does not need them, instead of
  forbidding them.

## 0.4.1 (2026-12-12)

- `posting-times`, after a second review:
  - Counts below 1 no longer print as ratios: a median of 0.5 saves shows «0.5», not «0.500». Ratio metrics
    (`a/b`) keep 3 decimals at any size, so `comments/likes` = 1.5 now prints «1.500» instead of «2».
  - The «viral → next reel» line names its threshold from `VIRAL` («más de 3× lo normal (rel > 3)»), and the
    comment above it now says what the filter does.
  - `recoger.js` exports its pure helpers (`posted`, `num`, `safe`, `fila`, `toCsv`) when loaded outside a
    browser; pasting it into the tab works as before. New `test_recoger.js` (5 tests, `node --test`) covers
    them, including the formula guard and CSV quoting that the in-tab autotest never checked.
  - New tests for the ±window (growth is not read as an hour effect), the viral → next line (and its young
    follower rule), `--hoy` as the end of that day and `fmt`; the weekly-table test can no longer pass on an
    empty table. 21 Python tests in all.

## 0.4.0 (2026-12-11)

- New skill `decision-timeout`: an unattended decision protocol for Claude Code. The agent asks in the session,
  notifies the phone after 10 minutes, and after 30 more has an independent reviewer on another model check the
  option; it takes it only if the reviewer agrees, otherwise it parks the task or waits and stops safely. Usage limits
  (weekly 80% alert / 85% stop, 5-hour 90% alert / 95% pause) are read from a status line wrapper.
  - `night-guard.py`, a PreToolUse hook for Bash and Monitor, parses each command the way bash and zsh do (line
    continuations, comments, heredocs, `$'…'`, substitutions, pipes into a shell, scripts, git aliases, hooks and
    command-valued git settings) and blocks what cannot be undone or leaves the machine: history-changing git
    operations and commits outside `--commits` or on protected branches, non-local MySQL and ssh tunnels, gh writes,
    HTTP writes to non-local hosts, command-line email, messaging through osascript, publishing and deploy goals,
    sudo, and writes to its own files and to any `.claude/settings*.json`.
  - Project extensions: Python files in `~/.claude/decision-timeout/projects/` add checks for one project (API in
    the guard's docstring, `extension-example.py` as a tested example). They stay local; one that fails to load
    blocks every command.
  - `install.sh` (with `--dry-run` and `--statusline`, backups before every change), `make-settings.py` (night
    settings built from a base plus a local list of MCP write tools), `claude-noche` (the launcher) and
    `statusline-wrapper.sh`.
  - 26 tests (`test_night_guard.py`: 433 command cases, tool payloads, git hooks, symlinks and extensions;
    `test_install.py`), hermetic: a temporary HOME and temporary repositories. Run on Python 3.9, 3.12 and 3.13.

## 0.3.2 (2026-12-11)

- `migration-safety`, after a review:
  - Removed «In a spec workflow»: it contradicted «How to use it» (it limited review to MS-1–MS-4). Its one new
    idea is now a **Planning** bullet in «How to use it».
  - Each check has one wording, its **Check:** line; the quick reference is now an index (ID, trap, worst
    outcome). MS-2's check now asks for the backfill, not only whether the table has rows.
  - Corrected: editing an applied migration fails loudly in Liquibase too, and Prisma Migrate reports it; only
    Rails, Django and Alembic skip it silently. A failed data step leaves the schema change only where DDL is
    not transactional (MySQL, Oracle). Flyway on MySQL or Oracle needs `flyway repair` before a re-run.

## 0.3.1 (2026-12-11)

- `posting-times`: two biases fixed in `analiza.py` (the code change shipped inside the 0.2.0 rename commit; this
  entry records it). Reels without the chosen metric (e.g. `saves` filled in for only some reels) now still count
  for order in the day, reels that day and hours since the previous reel, and the report says how many lack it.
  Reels younger than `--min-edad` no longer serve as neighbours, so they no longer drag the reference median down.
  Reports on partly filled columns or recent data can differ from 0.2.0. Four new regression tests (16 in all).
- `posting-times`: SKILL.md commands now use `<skill-dir>`, so they work after the install in the README.
- `scripts/check-private.sh` no longer passes silently: a `.private-patterns` with only comments or blank lines
  blocks the commit, a grep error blocks, patterns are trimmed (spaces, Windows line ends) and non-ASCII file
  names are matched. New `scripts/test-check-private.sh` covers every way it could fail open.

## 0.3.0 (2026-12-11)

- `migration-safety`: six checks that make a database migration safe on every database it runs on (assumed row,
  constraint before backfill, foreign-key order, re-runs, schema mixed with seed data, version collisions), with
  engine notes for MySQL, PostgreSQL, SQL Server and Oracle, and a procedure to prove a migration on a clean
  database. Instructions only, no scripts.

## 0.2.0 (2026-12-11)

- Renamed the skill `frecuencia-horas` → `posting-times` (folder and `name:`). Reinstall it under the new folder name.

## 0.1.1 (2026-12-11)

- README: responsible-use notes (Instagram Terms of Use), license scope and a non-affiliation line.

## 0.1.0 (2026-12-11)

- `frecuencia-horas`: first skill. Collector for the Instagram web reels grid (`recoger.js`, with a decoding
  self-test), analysis against each reel's neighbours in time (`analiza.py`: order in the day, gap, hour band,
  weekday, content type, ratios such as `comments/views`), 12 tests and synthetic sample data.
