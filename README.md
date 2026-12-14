# kenta-skills

Skills for AI agents (Claude Code), each one a folder with a `SKILL.md` the agent reads when the task fits.
Built for real work, checked with data, and written to say «not enough signal» instead of inventing a rule.

> **Español:** skills para agentes de IA (Claude Code). Cada carpeta de `skills/` es una skill con su
> `SKILL.md`. Los informes que generan están en español.

## Skills

| Skill | What it does | Needs |
|---|---|---|
| [`posting-times`](skills/posting-times/SKILL.md) | How often and at what hours an Instagram account posts, and how each reel performs by hour, order in the day, gap since the previous reel, weekday and content type | Claude in Chrome, Python 3.8+ |
| [`reference-accounts`](skills/reference-accounts/SKILL.md) | Finds ~5 viral Instagram accounts on your topic, reads ~36 reels of each (plays, length, full caption, paid or not), pools hook and caption patterns, and guides a report with strategies and topic ideas | Claude in Chrome, Python 3.8+ |
| [`migration-safety`](skills/migration-safety/SKILL.md) | Six checks that make a database migration work on every database it will run on (clean databases, other branches, production), and how to prove it on a clean database | Any migration tool; instructions only |
| [`decision-timeout`](skills/decision-timeout/SKILL.md) | Lets an agent work unattended overnight: it asks in the session, notifies your phone after 10 minutes, then has an independent reviewer check the option; irreversible actions wait for you, enforced by a command guard (git, databases, email, HTTP writes, protected files) and deny rules. Local per-project extensions add checks of their own | Claude Code CLI with Remote Control, macOS, Python 3.9+ at `/usr/bin/python3`, git |

## Install

Copy a skill folder into one of the places Claude Code looks for skills:

```bash
# for every project
cp -r skills/posting-times ~/.claude/skills/
# or for one project
cp -r skills/posting-times <your-project>/.claude/skills/
```

Then ask in plain words («¿a qué hora publica @cuenta?», «does posting twice a day work?»): the skill's
description tells Claude when to use it.

`decision-timeout` has runtime pieces outside the skill folder (a hook, settings, a launcher), so it installs with its
own script instead, run from a normal session: `skills/decision-timeout/install.sh --dry-run`, then without
`--dry-run` (and `--statusline` to route the status line through its usage wrapper). See its `SKILL.md`, «Install,
update and revert».

## Layout

```
skills/<name>/
  SKILL.md        instructions and method (read by the agent)
  *.py *.js *.sh  helper scripts and config the skill uses
  test_*.py       tests (python3 -m unittest discover -s skills/<name> -b)
  test_*.js       tests for browser scripts (node --test skills/<name>/test_<script>.js)
  ejemplo.*       synthetic sample data
```

## Contributing / developing

- Every skill keeps its scripts tested and its examples synthetic: no real account data in this repo.
- A pre-commit hook blocks private names listed in a local, git-ignored `.private-patterns` file
  (one case-insensitive string per line). Enable it once per clone:

  ```bash
  git config core.hooksPath .githooks
  ```

  Without `.private-patterns`, or when it holds only comments or blank lines, the hook refuses to commit.
  Run `scripts/check-private.sh --all` to scan every tracked file, and `scripts/test-check-private.sh` after
  changing the guard.

## Responsible use

- `posting-times` reads only what the Instagram web already shows to the person using it, at a human pace
  (about one page per second), for their own analysis. It never likes, follows, comments or logs in.
- `reference-accounts` reads the same per-reel data the Instagram web loads when you open a reel (its internal
  media endpoint), one reel every ~0.7 s, with your own session, for your own analysis. It never likes, follows,
  comments or logs in. Instagram may change or close that endpoint; the skill then stops and points to
  `posting-times`.
- `decision-timeout`'s guard catches an agent's mistakes; it is not a sandbox. Code that other interpreters run and
  programs the agent writes are out of its reach: read «Outside the guard's reach» in its `SKILL.md` before leaving
  an agent alone with anything you cannot undo.
- You are responsible for following [Instagram's Terms of Use](https://help.instagram.com/581066165581870)
  and the privacy rules that apply to you. Do not use these skills to collect personal data at scale or to
  republish other people's content.

## License

MIT, see [LICENSE](LICENSE). The license covers the code and docs in this repository; it gives no rights over
the data of any platform the skills read.

Independent project: not affiliated with or endorsed by Instagram, Meta or Anthropic. Product names are used
only to say what the skills work with.
