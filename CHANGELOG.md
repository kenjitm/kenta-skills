# Changelog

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
