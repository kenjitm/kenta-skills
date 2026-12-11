# Changelog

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
