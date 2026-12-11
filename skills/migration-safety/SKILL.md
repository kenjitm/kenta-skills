---
name: migration-safety
description: Writes and reviews database migrations so they work on every database they will run on, not only the developer's - clean databases, other branches, forks that share the schema, production, and a fresh checkout months later. Six checks with their fixes - literal row ids, NOT NULL before a backfill, foreign-key order, re-runs after a partial failure, schema mixed with seed data, and version collisions between branches - plus how to prove a migration on a clean database. Use when writing or reviewing a migration or schema change (Flyway, Liquibase, Alembic, Prisma Migrate, Rails, Django, plain SQL), a backfill or seed, ALTER TABLE, a new table or column, DROP COLUMN or NOT NULL, or when the user asks «¿esta migración es segura?», «revisa esta migración», «is this migration safe?».
---

# Migration safety

A migration that ran on your machine has passed one test out of many. It will also run on a clean database,
on other branches, on forks that share the schema, on production, and on a fresh checkout months from now.
Each check below comes from a migration that passed locally and failed somewhere else.

**The question for every migration:** would it give the same result on a database that holds only what the
earlier migrations created, with no rows added by hand and no production data?

## How to use it

- **Writing a migration:** go through the six checks before saving the file. Say in your report which ones
  applied and how each was handled.
- **Reviewing a migration:** run the one-line checks of the quick reference on the diff and cite each finding
  by its ID (MS-1 to MS-6).
- **Proving it:** run it on a clean database (see *Prove it on a clean database*). A migration that only ran
  on a populated database proves nothing about a clean one.
- **A finding is a risk to weigh, not an automatic block.** A literal id whose row is created two migrations
  earlier in the same sequence is safe.

## The six checks

### MS-1 Assumed row

A migration that names a row by id (`WHERE id = 45`, `INSERT ... VALUES (45, ...)`, a foreign-key value of
45) assumes that row exists and has that id. On a clean database, another branch or a fork, it may be
missing, or id 45 may be a different row.

- **Check:** find every literal id in the file. For each one, find the migration in this same sequence that
  creates that row. None means unsafe.
- **Why it hurts:** an `UPDATE` or `DELETE` whose `WHERE` matches nothing is not an error. The migration
  succeeds and changes nothing. An `INSERT` with a missing parent fails, or leaves an orphan when
  foreign-key checks are off.
- **Fix:** find rows by a stable natural key (`WHERE code = 'X'`, a subquery) instead of an id. When an id is
  unavoidable, guard the statement so it does nothing when the row is missing, and name in a comment the
  migration that creates the row. If the row may legitimately be missing, the migration must be correct both
  with it and without it.

### MS-2 Constraint before backfill

Making a column `NOT NULL` while rows still hold `NULL`, or adding a `NOT NULL` column with no default to a
table that has rows.

- **Check:** for each `NOT NULL` you add, ask whether the table has rows on every database. "It depends on the
  environment" means it needs a backfill first.
- **The engine decides how it fails:**
  - PostgreSQL, SQL Server and Oracle refuse the statement, so the deploy fails.
  - MySQL accepts `ADD COLUMN ... NOT NULL` with no default and fills the existing rows with the type's
    implicit default (`0`, `''`) for most types: no error, wrong data. Changing an existing column to
    `NOT NULL` fails in strict mode and silently converts the `NULL`s otherwise.
- **Fix:** add the column as nullable (or with a real default), backfill it, then add `NOT NULL`. Two
  migrations are better than one, so each step can be retried on its own. Backfill large tables in batches.

### MS-3 Foreign-key order

An `INSERT` whose foreign key points at a row that does not exist yet, or a `DROP TABLE` while another table
still references it.

- **Check:** every foreign-key target of an `INSERT` is created earlier in this migration or in an earlier
  one. Tables are dropped child first, parent last.
- **Fix:** write the statements in dependency order and note the chain in a comment. Do not turn foreign-key
  checks off to get past an ordering error: that hides orphan rows instead of fixing the order.

### MS-4 Fails on re-run

After a failed or partial run, running the migration again errors: `Table already exists`,
`Duplicate column`, `Duplicate entry`.

- **Why it happens:** MySQL, MariaDB and Oracle commit each DDL statement on its own. A migration that fails
  on its third statement keeps the first two, the tool records it as failed, and the retry hits what was
  already created. PostgreSQL runs DDL inside the migration's transaction and rolls the whole file back, so
  a retry starts clean, except for statements that cannot run in a transaction, such as
  `CREATE INDEX CONCURRENTLY`.
- **Check:** could this file run again, from any point where it might have stopped, without error?
- **Fix:** use the guarded forms the engine has: `CREATE TABLE IF NOT EXISTS`, `DROP TABLE IF EXISTS`,
  `INSERT ... ON CONFLICT DO NOTHING` (PostgreSQL), `INSERT ... ON DUPLICATE KEY UPDATE` (MySQL;
  `INSERT IGNORE` also hides unrelated errors). MySQL has no `ADD COLUMN IF NOT EXISTS` or
  `CREATE INDEX IF NOT EXISTS`: check `information_schema` first, or keep one DDL statement per migration so a
  failure leaves nothing half done.

### MS-5 Schema and seed in one file

One migration that both changes structure (`CREATE`, `ALTER`, `DROP`) and changes data (`INSERT`, `UPDATE`,
`DELETE`).

- **Why it hurts:** two ways to fail and one history entry. If the data step fails, the schema change stays
  (on MySQL it is already committed). Reverting the file reverts both, and a backfill can be lost together
  with its column.
- **Check:** does the file do both?
- **Fix:** put schema and data in separate migrations. When the data step must run with the schema step (the
  backfill needs the new column and nothing may read it in between), keep them together and say why in a
  comment.

### MS-6 Version collision

Two branches each add a migration. When they merge, the versions clash or arrive in an order the tool rejects.

- **Check:** the version comes from the real clock or the tool's generator, never typed by hand or copied from
  a neighbouring file. After a merge, the migrations folder has no duplicate version.
- **What the tools do when an older version arrives after a newer one already ran:**
  - Flyway: `validate` fails with «Detected resolved migration not applied to database» unless `outOfOrder`
    is on.
  - Alembic and Django: two heads (Django: two leaf nodes), solved with a merge migration.
  - Rails: runs both, because each version is tracked on its own.
- **Fix:** take the timestamp at creation time (`date +%Y%m%d_%H%M`, or the tool's own command). When a branch
  merges after a newer migration landed, give its migration a fresh timestamp before it reaches any shared
  database. Once a migration has run anywhere shared, never rename or edit it: add a new one.

## Quick reference

| ID | Trap | One-line check | Worst outcome |
|---|---|---|---|
| MS-1 | Assumed row | Is every literal id created earlier in this sequence? | Silent no-op: the `UPDATE` matched 0 rows |
| MS-2 | Constraint before backfill | Does every new `NOT NULL` have its backfill first? | Deploy fails, or (MySQL) rows filled with `0` or `''` |
| MS-3 | Foreign-key order | Parents inserted first, children dropped first? | Migration stops halfway |
| MS-4 | Fails on re-run | Can it run again from wherever it stopped? | Environment stuck until fixed by hand |
| MS-5 | Schema and seed in one file | DDL and DML in the same file? | Reverting takes the data with the column |
| MS-6 | Version collision | Version from the clock, no duplicate after the merge? | The tool refuses to run |

## Prove it on a clean database

The test for every check above is the same database: empty, with only the earlier migrations applied.

1. Start a throwaway database with the same engine and major version as production (a container is enough).
   Never use a shared or production database for this.
2. Apply every migration from zero, the new one included. It passes when nothing errors **and** a query shows
   that the intended rows changed. An `UPDATE` that reports 0 rows is an MS-1 finding, not a pass.
3. If a sanitized copy with realistic data exists (rows with `NULL`s, rows without a parent), repeat on it:
   MS-2 and MS-3 often show up only there.
4. For MS-4, stop the migration after its first statement (or run its first half by hand), then run the tool
   again.
5. Report which checks applied, what you ran, and what each run printed. «It ran on my database» is not a
   result.

## Not covered here

These also break migrations, but they are outside the six checks. Look for them separately:

- Locks and long-running DDL on large tables (online schema-change tools, `ALGORITHM=INPLACE`,
  `CONCURRENTLY`).
- Editing a migration that already ran somewhere: Flyway's checksum validation fails, and other tools skip
  the change without a word. Add a new migration instead.
- Rollback (down) migrations, and application code deployed before or after the schema change
  (expand, migrate, contract).
- Personal or secret data in seed files.

## In a spec workflow

When the work follows a spec (AKILI-SPECS or similar):

- **Design:** settle the migration's shape against MS-1, MS-2, MS-3 and MS-5 before any file exists. A task
  that mixes schema and seed is usually two tasks (MS-5).
- **Implementation:** the completion report lists which checks applied and how each was handled.
- **Review:** MS-1 to MS-4 can be checked on the diff alone; cite them by ID.
- **Tests:** the falsifier is the clean database of *Prove it on a clean database*.

## Where the checks come from

They were recorded in the retrospectives of 8+ specs over six months (2026-06 to 2026-12) on a large Java
monolith that uses Flyway and MySQL. Each trap caused a failed deploy, a stopped task, or wrong data at least
once. The table counts the specs in which each trap was recorded.

| Check | Specs |
|---|---|
| MS-1 Assumed row | 4 |
| MS-2 Constraint before backfill | 3 |
| MS-3 Foreign-key order | 2 |
| MS-4 Fails on re-run | 3 |
| MS-5 Schema and seed in one file | 2 |
| MS-6 Version collision | 1 failure, then a standing check in every later spec |

The checks are not specific to Flyway or MySQL: each has an equivalent in Liquibase, Alembic, Prisma Migrate,
Rails and Django. The engine and tool notes in MS-2, MS-4 and MS-6 describe documented behaviour of those
engines and tools; they are not counted in the table.
