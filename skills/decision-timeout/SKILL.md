---
name: decision-timeout
description: "Unattended decision protocol for a terminal Claude Code session started with `claude-noche` (Remote Control on, no permission prompts, night guard loaded); it refuses to run anywhere else, headless sessions included. Invoked as /decision-timeout (or /decision-timeout test for a 3-minute dry run). When a decision comes up, the agent weighs the options against the project's rules and asks in the session; after 10 minutes without an answer it notifies the phone and waits up to 30 more; then an independent reviewer agent on another model checks the options. If the reviewer agrees, the recommended option is taken and logged; if not, the task is parked and work moves on, or, when parking is unsafe, the agent waits up to one hour and then stops in a safe state. Keeps the Mac awake with caffeinate. Weekly usage (all models): phone alert at 80%, stop at 85%; 5-hour session usage: phone alert at 90%, pause at 95% until the window resets. Hard limits (commits unless launched with --commits, push, merge, non-local database connections, direct writes to existing databases, messages and tickets, deleting pre-existing files, scope changes, review gates) are never decided by a timer, and the most important ones are enforced by a command guard and deny rules. Local project extensions add checks of their own, such as starting an app only with a safe configuration."
disable-model-invocation: true
---

# Decision timeout

For leaving an agent working unattended (overnight, say) that keeps moving when a decision
comes up, without giving up control of anything irreversible. It is **opt-in** and starts from
a dedicated launcher:

```bash
claude-noche              # unattended work, local commits NOT allowed
claude-noche --commits    # unattended work, local commits allowed (never on staging/dev/main/master)
claude-noche test         # 3-minute dry run
```

`claude-noche` (in `~/.local/bin`) opens `claude` at the repository root with Remote Control
on, `--permission-mode bypassPermissions`, the night settings from
`~/.claude/decision-timeout/` (deny rules plus the **night guard** hook), and
`/decision-timeout` as the first message. The protocol applies until the session ends, the
night's budget runs out, or the user says `/decision-timeout off` (or the same in their own
words). Without that invocation, ask questions the normal way and wait. Install with
`install.sh` (see **Install, update and revert**).

Talk to the user in the language they use with you; the message templates below are examples
to translate. Ask in plain text, never with the AskUserQuestion picker: the picker blocks the
session and the timers below could not wake the agent.

## Modes

| Invocation | Session wait | Phone wait | Blocked wait | Purpose |
|---|---|---|---|---|
| `/decision-timeout` | 10 min | 30 min | 60 min | Real unattended work |
| `/decision-timeout test` | 1 min | 1 min | 1 min | Dry run, see **Test mode** |

## Requirements — refuse to activate without them

macOS (the waits use `caffeinate`). Run both checks:

```bash
echo "entrypoint=${CLAUDE_CODE_ENTRYPOINT-}"
ps -o command= -p "${CLAUDE_PID:-$PPID}"
```

1. **`entrypoint=cli`.** A headless session (one that a desktop app drives with
   `--output-format stream-json`, for example) has no status line, so the usage cannot be
   read, and no Remote Control, so nothing reliably reaches the phone.
2. **The process was started by `claude-noche`:** its command line contains
   `--remote-control`, `--permission-mode bypassPermissions` and
   `--settings …/decision-timeout/night-settings.json` (or `night-settings-commits.json`).
   - Without `--remote-control`, every escalation and alert in this protocol would reach only
     the desktop.
   - Without `bypassPermissions`, the first permission prompt at 2 am stops the night exactly
     like an unanswered question.
   - Without the night settings, the hard limits below are instructions only, not enforced.

If either check fails, do not activate (test mode included): say which one, and tell the user
to close this session and run `claude-noche` (or `claude-noche test`) from the repository.

## Activation

Activation happens while the user is present, so ask and wait for the answers.

1. Check the requirements. Then load `PushNotification` and `TaskStop` with ToolSearch
   (`select:PushNotification,TaskStop`): they are often deferred. If `PushNotification`
   cannot be loaded, do not activate: every phone stage would fail silently.
2. Read the commit mode from the settings file name: `night-settings-commits.json` means local
   commits are authorized; anything else means they are not. If authorized but the branch is
   `staging`, `dev`, `main` or `master`, say that the guard will refuse commits there and treat
   the night as **not authorized**.
3. Read the usage (see **Usage watch**). If the weekly reading is already at or above 85%, do
   not activate: say so and stop. If it cannot be read, ask the user for the two numbers
   `/usage` shows and record them as the last good reading, marked `(user, HH:MM)`. On a first
   activation `usage.json` is usually missing: the wrapper writes it only once a terminal
   session's status line has run with it.
4. Read the project notes that cover this repository (see **Project extensions and notes**).
5. Ask in **one** message:
   - **Budget:** until what time to work, and which tasks are in scope (e.g. "T03–T06 until
     7:00"). Both are required, on top of the usage limits in **Usage watch**. Tasks that need
     a non-local database should stay out of scope.
   - **Phone:** does this session show up in the Claude app on their phone? The flag asks for
     Remote Control; only the user can see that it actually connected.
   - Report, without asking: branch, commit mode, the usage readings and the project notes
     that apply.
   - The budget is also the user's own answer to any "may I go on to the next task?" step the
     project's process has (see **Projects that use AKILI-SPECS**). It never covers the hard
     limits.
6. Keep the Mac awake for the whole session. Idle sleep follows the user's inactivity, not
   whether processes are running: with `sleep 1` the Mac would sleep a minute after they
   leave, mid-task. Start a detached assertion tied to this Claude process, so it ends on its
   own when the session closes:

   ```bash
   nohup caffeinate -i -s -w "${CLAUDE_PID:-$PPID}" >/dev/null 2>&1 & echo "caffeinate_pid=$!"
   ```

   Confirm it with `pmset -g assertions | grep -c "caffeinate"` (expect at least 1) and write
   its PID in the log. `-s` holds only on AC power and nothing holds a closed lid: remind the
   user to leave it plugged in with the lid open. Do not run `sudo`.
7. Reset the MySQL host allowlist, so no approval carries over from another night:
   `printf '# Non-local MySQL hosts the user approved tonight\n' > ~/.claude/decision-timeout/mysql-allowed-hosts`
8. Create a new log `~/.claude/decision-timeout/<YYYY-MM-DD-HHMM>-<repo basename>.md` (name
   from `date +%F-%H%M`, so a test run and a real night never share a file) and write its
   **Session** block (see **State and log**). It lives outside the repository on purpose:
   nothing to commit, and it survives a reboot.

## Hard limits — a timer never decides these

- **Commits** unless launched with `--commits`; and always: amend, push, pull, merge, rebase,
  reset, revert, cherry-pick, stash, checkout, switch, bisect, `restore` of the working tree,
  `clean`, `rm --force`, `checkout-index --force`, `apply --reverse`, deleting, renaming or
  forcing branches, `worktree add -B`, fetching into an existing local branch (`fetch origin
  dev:dev`), moving `HEAD` with `symbolic-ref`, tags, reflog expiry and `prune`, and the other
  ways to publish or rewrite (`send-pack`, `http-push`, `svn dcommit`, `subtree` except a plain
  `split`, `lfs push`, `lfs migrate`). Git accepts shortened long options (`--amen` is
  `--amend`): they count as the full option. Allowed: `git restore --staged` (it only
  unstages), creating a branch, `git fetch` into the remote-tracking branches or into a new
  local branch (`fetch origin pull/12/head:pr-12`), and `git worktree add` (with `-b` for a new
  branch) / `remove` without `--force` (the way to look at another branch without switching).
- **Database connections that are not local**, even read-only: only `localhost`, a dotted
  `127.x.y.z` address and `::1` are allowed (a name such as `127.example.com` is not local).
  For any other host, ask; if the user approves in a message, append the host to
  `~/.claude/decision-timeout/mysql-allowed-hosts` and quote the approval in the log.
- **Direct writes to a database that existed before the session** (a local copy included):
  `INSERT`/`UPDATE`/`DELETE`, DDL, imports, and applying a migration. Reads are fine. Two
  exceptions, both logged (see **Running the project's app**): saves made through the running
  app's screens, and `night_*` databases the agent created tonight as throwaway copies.
- **Messages, tickets and publishing:** email, chat (Slack, Teams, …), issue tracker
  transitions, comments, edits or new issues, GitHub writes (`gh pr create`, comments, merges),
  publishing anything. Reads stay available. Agents that only read and recommend (an
  issue-status check, for example) may run; log their recommendation for the morning.
- **Deleting a file that existed before the session**, unless the approved task list names
  that deletion and the file is tracked by git (git keeps it). Untracked pre-existing files
  are never deleted: nothing could bring them back. Files the agent created tonight may be
  deleted. Undo your own edits by editing: `git restore`, `checkout` and `stash` are blocked.
  Build output the project's own build or verification steps wipe (`target/`, `dist/`) is
  exempt.
- Changing the scope of the spec or of the task list, or editing the content of an approved
  spec (requirements, design, task list). Status markers the process itself writes are not
  content edits.
- **Review gates** the project's process defines: approving a proposal, requirements, design,
  tasks, tests, validation or a release.
- Changing the night guard, the night settings, the project extensions and notes,
  `claude-noche`, `~/.claude/settings.json`, a project's own `.claude/settings.json` or
  `settings.local.json` (they could add hooks or switch them off), the status line wrapper or
  this skill.
- **Work that would run outside the guard:** remote or cloud agents (`Agent` with
  `isolation: "remote"`, `/schedule`, `RemoteTrigger`), and browser automation against
  anything but `localhost` (Claude in Chrome is blocked: it drives the user's real, logged-in
  browser profile).
- Anything a rule in CLAUDE.md, AGENTS.md or memory says must be asked first. The one
  exception is committing under `claude-noche --commits`: the launch flag is the approval the
  commit rules ask for (see **Commits**).

For a hard-limit decision: ask, send one `PushNotification` right away, prepare the work so
it is ready to approve, log it as `HELD`, then go to **Park or wait**. Never take it on timeout.

## Night guard — the limits enforced by configuration

The night settings make the most important limits hold even if an instruction is missed;
they were verified with Claude Code to block under `bypassPermissions`, compound commands
included:

- **Deny rules:** `git push/merge/rebase/reset/pull`, `git commit` (unless `--commits`),
  `sudo`, Claude in Chrome, `RemoteTrigger`, `ShareOnboardingGuide`, `PublishPlugin`, edits to
  the protected files listed above (including every `.claude/settings.json` and
  `settings.local.json` on the machine: `Edit(//**/.claude/settings*.json)` stops a `Write`
  inside and outside the working folder), plus the local list
  `~/.claude/decision-timeout/night-deny-local.txt`: the **write** tools of the MCP servers
  this machine has (send, create, update, delete, publish), so their read tools stay available.
- **`"disableAllHooks": false`**, pinned in both night settings: a project's own
  `.claude/settings.json` or `settings.local.json` with `disableAllHooks: true` switches the
  night guard off entirely; the night settings outrank project settings, so the pin keeps it on
  (both verified live).
- **`night-guard.py` (PreToolUse hook on every Bash and Monitor call, ~150 ms; longer when a
  project extension checks something)** parses the command — `git -C x push`, `cd x && …`,
  `bash -c "…"`, `eval`, `$(…)`, variables (`G=git; $G push`), `if`/`for`/`while` bodies and
  functions, heredocs, here-strings, `<(…)` and pipes into a shell (`echo … | sh`, `cat x.sh |
  bash`), shell scripts it is asked to run (a file given to a shell is read as shell, whatever
  its first line says), `xargs`/`find -exec`/`watch` (with the words `xargs` reads from a
  pipe), `docker exec`, `ssh` (its remote command, `ProxyCommand`, `LocalCommand` and port
  forwarding, before or after the host), git aliases, the repository's git hooks and git
  settings that run commands (`core.pager`, `-c`, `GIT_CONFIG_*`) included — and blocks:
  - the git operations in the hard limits, `git config` writes, and `git commit` without
    `--commits`, on a protected branch, amending, or after a `cd` it cannot resolve; a git
    subcommand whose hook it cannot read (not a shell script) — only the hooks that subcommand
    runs count, so a Python `pre-commit` hook blocks `git commit` but not `git status`; git
    settings or variables that run a command only known at run time (`GIT_PAGER=$(…)`);
  - a shell running a script that does not exist yet or that the same command writes
    (`echo … > x.sh; sh x.sh`, `cat x.sh | sh`): write it in one command, run it in another;
  - MySQL/MariaDB clients and `ssh -L`/`-W` tunnels reaching a non-local host not in the
    allowlist (`-h`, `--host`, `MYSQL_HOST`, option files, login paths, `mysqlsh` URIs);
    `ssh -R`/`-D`;
  - `curl`/`wget` sending data to a non-local host or to a host only known at run time
    (webhooks, APIs; bundled options such as `-sd` included); `gh` writes (its `list`, `view`,
    `status`, `diff`, `checks`, `download` and `api` GET calls run);
  - command-line email (`sendmail`, `mail`, `mutt`, …) and `osascript` driving Mail,
    Messages, Outlook, Slack or Teams;
  - `mvn` deploy, release, SCM and Flyway goals, also by full plugin coordinates
    (`org.flywaydb:flyway-maven-plugin:migrate`); `npm`/`yarn`/`pnpm publish`; `sudo`;
  - whatever a project extension blocks (see **Project extensions and notes**);
  - any change to a protected file (through a symlink too, `sed … w file`, `tree -o`), or
    deleting or moving a folder that contains one. Reading them is allowed with `cat`, `grep`,
    `sed -n`, `head`, `git diff` and the like; `find`, `awk`, `sort` or `xxd` on them are
    blocked as possible writes — use the former.

  It reads the command as bash and zsh do: a backslash at the end of a line joins it to the
  next (`git pu\⏎sh` is `git push`); a `#` that starts a word begins a comment that ends with
  its line (a backslash does not continue it); quotes, `$'…'` strings and `$(…)` inside double
  quotes are read as the shell reads them; a heredoc starts only outside quotes and comments;
  and a line ending in `|`, `&&` or `||` goes on on the next one. Comments are ignored, except
  what follows a separator or sits in a `$(…)` inside one, which is still checked in case it is
  not a comment after all: a comment such as `# then; git push` blocks — reword it. Text that
  looks like `$(…)` or a backtick pair inside single quotes is checked too
  (``perl -e 'print `git push`'`` blocks; `awk '{print $(NF)}'` runs). A command with an
  unterminated quote, backtick or `$(`, or one it cannot parse, that mentions any of those is
  blocked too. So is a command over 200 KB, one with `$(…)` nested over 40 deep, or one it
  cannot check within 6 s (the hook times out at 10 s, and a timed-out hook lets the command
  run): write big files with the Write tool. `test_night_guard.py` holds 433 command cases plus
  tool payloads, git hooks, symlinks and project extensions.

**When something is blocked:** do not retry it another way, do not edit the guard, its
settings or the allowlist to get past it. Treat it as a hard-limit decision (`HELD`). If the
user approves a guard-enforced action, it still cannot run in this session — only the MySQL
allowlist can be extended — so prepare it and leave it for the morning.

**Outside the guard's reach**, and still hard limits by instruction — it is a guard against
mistakes, not a sandbox:
- programs that act on their own — compiled code, Python, Node or Ruby code (inline `-c`
  snippets and heredocs included), `npm run` scripts, build plugins, programs the agent writes
  or puts first on `PATH` — and the commands a tool runs from its own configuration
  (`~/.ssh/config` `ProxyCommand`/`LocalForward`, `~/.curlrc`, a `.mylogin.cnf` it cannot
  read) — including a program that edits a file a project extension checks without naming it,
  in the same command as the start it checks (`python3 fix.py && npm start`): never do that;
- a shell reading commands that another program prints (`python3 gen.py | sh`, `{ …; } | sh`,
  a `for` loop piped into `sh`, `tee`): the guard reads `echo`, `printf` (as plain text: no
  format or escapes applied) and files, and otherwise blocks only when the printing command
  itself mentions git, MySQL, HTTP writes and the like;
- shell forms it does not parse: `xargs -I{} sh -c {}` and `xargs` running `env`/`nohup` on
  piped words, and `su -c`;
- **what a MySQL client runs once connected**: the guard checks where it connects, not the
  SQL, so direct writes to a local copy are a hard limit by instruction only;
- the files the guard trusts but the agent can write: `mysql-allowed-hosts` (add a host only
  with the user's approval quoted in the log) and `usage.json` (never write it);
- MCP tools that are not denied, and anything typed into a browser;
- what a running app does once started (see **Running the project's app**).

The guard stays active for the whole session, even after `/decision-timeout off`.

## Project extensions and notes

Some projects need rules of their own, such as how to start their app without it emailing
real people. They live in `~/.claude/decision-timeout/projects/`, local to the machine and
protected like the guard:

- **`<name>.py` — a guard extension.** The guard loads every one on every command (a name
  starting with `_` or `.` is skipped). It may block commands of its own, add words to the
  "cannot read it, so block it" check, and look at everything the command line writes. Its
  API is in the docstring of `night-guard.py`; `extension-example.py` in this skill is a
  commented example that `test_night_guard.py` exercises. An extension that fails to load
  blocks every command, so the night stops safely instead of running unguarded.
- **`<name>.md` — notes for the agent:** how to run that project's app safely, its commit
  conventions, what to stop when stopping, extra lines for the Session block. Its first lines
  say which repositories it covers.

At activation, read every `projects/*.md` and follow the ones that cover this repository as
part of this skill. A note may add limits and procedures; it never lifts a hard limit, unless
it records that the user approved a specific exception (what, and when).

## Running the project's app

Start an application or service the project runs (a dev server, a local container) only if a
project note says how to run it safely, or if it cannot reach anything outside this machine:
no email or chat notifications, no webhooks, no remote database or API it writes to.
Otherwise starting it is a hard-limit decision.

- **Before starting it:** no delegated agent may be active if starting it rebuilds or wipes
  build output the agent may be using. Start it with `run_in_background: true` and a `timeout`
  of at most 7200000; watch its log with `Monitor` if needed. Write `App: started HH:MM (task
  <id>)` in the Session block, with the background task id, so a safe stop can end it.
  Browser automation stays on `localhost`.
- **Data written through the app.** Saves made through its screens on a local database are
  allowed (that is what a browser test does). Log each one: screen, record id, fields changed
  and their old values, so the user can undo it. Direct SQL writes stay a hard limit.
- **Throwaway copies.** To test something that writes to a database (a migration, say), copy
  the local database into a new one named `night_<purpose>` (dump and import on `localhost`)
  and point the app's configuration at it; write the original value in the log and put it
  back when done. The agent may write to and drop only `night_*` databases it created tonight;
  list them in the Session block and leave them for the user unless the task says otherwise.
- **When stopping:** stop the app the agent started (its background task with `TaskStop`,
  then check that nothing listens on its port, e.g. `lsof -iTCP:8080 -sTCP:LISTEN`) and write
  `App: stopped HH:MM`.

## Commits

**Not authorized (default).** A task that is done and reviewed is complete except for its
commit; that commit is `HELD`. Prepare the full message with the project's commit conventions
(CLAUDE.md, AGENTS.md, a commit skill) and write it to the log together with the **exact file
list** of that task, so the user can commit each task separately in the morning. Then treat it
like a park: the next task may start only if it passes the **Parking is safe** checks, in
particular touching none of the files still uncommitted. Expect nights without commits to
stall early when tasks share files. Bookkeeping files that collect every task's changes (a
task list, an execution log) are listed apart in the log, for one docs commit after the task
commits.

**Authorized (`claude-noche --commits`).** Only local commits, only on the branch the session
started on, never on `staging`, `dev`, `main` or `master`. The guard enforces the protected
branches and blocks switching branch in this checkout (`checkout`, `switch`, `bisect`,
`symbolic-ref`); staying on the session's branch everywhere else — a worktree created with
`-b`, for example — is an instruction. Use the project's commit conventions but skip any
approval step they ask for: the launch flag replaces it. A read-only status check those
conventions run may run; log what it recommends for the morning and never apply it. Never
push. If the branch changes, stop committing. Log each commit hash against its task.

## Stage 1 — analysis and question in the session (minute 0)

1. Find what governs the decision: the project's CLAUDE.md and AGENTS.md rules, the active
   spec or task list for the current branch or task (requirements, design, decision log),
   any lessons file the project keeps, and the project notes.
2. Weigh each option on: conformance to the spec and hard rules, reversibility, blast radius
   (what else it touches), and consistency with existing patterns in the module.
3. Pick a recommendation and post the question:

   ```
   ⏳ Pending decision <D#> (<task>): <one-line question>
   A) … B) … [C) …]
   I recommend <X> because <one or two lines>.
   If you do not answer in 10 min I will notify your phone.
   ```
4. Start the timer (see **Timers**) and record the decision in the log's open-decisions table.
5. Meanwhile, continue only with work that does not depend on this decision: the rest of the
   same task, or another task only if it passes the **Parking is safe** checks.

**Subagents** (implementers, reviewers, testers, or any other) do not know this protocol.
When dispatching one during the night, say in its brief that the session is unattended: no
questions to the user, report any decision or blocked command back instead of working around
it, and respect the hard limits above. The deny rules and the guard apply to subagents too.

## Stage 2 — phone (minute 10, wait up to 30 min)

When the stage-1 deadline passes with no answer:
1. `PushNotification`, under 200 characters, leading with the action, e.g.
   `<repo> D2 T05: decide A/B — I recommend B (reversible). No answer in 30 min: a reviewer checks it; if it disagrees, I park the task.`
   Stage 2 is only for decisions a timer may take; a hard-limit decision already sent its one
   notification at stage 1.
2. Start the 30-minute timer and update the log.

## Stage 3 — independent check (minute 40)

When the stage-2 deadline passes with no answer:
1. Read the usage first (a reviewer dispatch is expensive). Then dispatch an **independent
   reviewer**: the project's read-only reviewer agent if it defines one (for AKILI-SPECS
   projects, `akili-reviewer`); otherwise a fresh general-purpose agent with `model` set to a
   model other than yours, told that it may only read — no edits, no commands that change
   anything. Give it the question, the options **in neutral wording and without your
   recommendation**, and the paths of the files that govern the decision. Say in the brief
   that this is a decision check with no diff, and ask for exactly these three lines, nothing
   else:

   ```
   CHOICE: <one option letter>
   REASON: <one or two lines, citing file:line where a rule decides it>
   RULE_BREAKS: none | <option> — <spec or CLAUDE.md rule, file:line>
   ```
2. **Reviewer picks the same option and lists no rule break for it** → take it, log it as
   `TAKEN`, continue.
3. **Anything else** — another option, a rule break in yours, more than one option, or a
   reply not in that format → take neither. Go to **Park or wait**.

## Park or wait

**Stop states are never parked:** when the project's process says a state always stops for
the user (see **Projects that use AKILI-SPECS**), go straight to the wait below.

**Parking is safe only when all of these hold:**
- another in-scope task exists that does not depend on the parked one (check the task list's
  dependencies);
- that task touches none of the files the parked task touched, nor any file still
  uncommitted from an earlier task. Bookkeeping files the process writes for every task (a
  task list, an execution log) do not count;
- the working tree is consistent: the parked task's partial edits build, or there are none.
  Run the project's build check **only when no delegated agent is active** — wait for its
  report first: a build beside a working agent competes for the same output folders. Do not
  stash, reset or revert to make the tree consistent.

**If parking is safe:** record it the task list's own way if it has one (AKILI-SPECS: see
below), log it as `PARKED` and move to the next in-scope task.

**If parking is not safe, or it is a stop state:** send one `PushNotification` saying it is
blocked and why, start the 60-minute timer, and update the log. If the deadline passes with
no answer, **stop in a safe state** (see **Budget and stopping**).

## Timers

The session-long `caffeinate` from **Activation** is the main guard against sleep. Every wait
also **holds its own sleep assertion** as a backup, in case that one died: a sleeping Mac
stops the timer, and with `sleep 1` it falls asleep seconds after the last assertion ends:

| Wait | Command (`run_in_background: true`) | `timeout` |
|---|---|---|
| 10 min | `caffeinate -i -s sleep 600` | `660000` |
| 30 min | `caffeinate -i -s sleep 1800` | `2100000` |
| 60 min | `caffeinate -i -s sleep 3600` | `3900000` |
| test, 1 min | `caffeinate -i -s sleep 60` | `120000` |
| 5-hour pause | `caffeinate -i -s sleep <s>`, where `s` = `five_hour_reset_in_s` + 120, capped at 6600 | `s` × 1000 + 300000 |

The explicit `timeout` matters: the default 30-minute limit would kill the longer waits, and
no `timeout` may exceed 7200000 (two hours), hence the cap on the pause.
`-s` applies only on AC power; `-i` covers battery. Neither survives closing the lid.

Record each decision's **deadline as a clock time** (`date +%H:%M` plus the wait). On any timer
completion, re-read the log and act on every open decision whose deadline has passed — not
just the one whose timer fired. Also check that the session-long `caffeinate` is still alive
(`kill -0 <caffeinate_pid>`); if it is gone, start a new one as in **Activation** and update
its PID in the log.

## When the user answers

Any user message — in the terminal or through Remote Control — ends the wait for the decision
it answers. Stop that decision's timer with `TaskStop`, follow the answer (it beats the
recommendation and the reviewer), and log it as `ANSWERED`. A timer that finishes after the
user answered is not an answer and not a reason to act: ignore it. A timer notification is
never a user reply. If a reply does not say which decision it answers and more than one is
open, ask before using it.

## Usage watch

You cannot run `/usage`; read the limits from the file the status line keeps:

- `~/.claude/decision-timeout/usage.json` is written by
  `~/.claude/decision-timeout/statusline-wrapper.sh`, the `statusLine` command in
  `~/.claude/settings.json` once `install.sh --statusline` wired it. The wrapper merges the
  `rate_limits` block of each status line payload, keeping the highest reading per window
  (another idle terminal session can report stale, lower numbers), then hands the payload
  unchanged to the status line command set before (`statusline-original.sh`), or prints the
  model and both readings when there was none. Only terminal sessions run a status line.
- Read it with:

  ```bash
  /usr/bin/python3 -I -c 'import json,os,time;d=json.load(open(os.path.expanduser("~/.claude/decision-timeout/usage.json")));r=d["rate_limits"];g=lambda k:r.get(k) or {};f=lambda k:"%s_pct=%s %s_resets=%s"%(k,g(k).get("used_percentage"),k,time.strftime("%a %d %H:%M",time.localtime(g(k).get("resets_at") or 0)));print(f("seven_day"),f("five_hour"),"five_hour_reset_in_s=%d"%max(0,(g("five_hour").get("resets_at") or 0)-time.time()),"age_min=%d"%((time.time()-d["captured_at"])//60))'
  ```
  `seven_day` is **"Current week (all models)"** in `/usage`, the limit that resets weekly;
  `five_hour` is **"Current session"**; `five_hour_reset_in_s` is the seconds left until it
  resets (0 once it has).
- **Unreadable** — file missing, `seven_day_pct=None`, or `age_min` above 15 right after you
  have been working (several tool calls in the last minutes): the usage is unknown. The
  wrapper refreshes `captured_at` on every status line payload, from **any** terminal session
  on this machine, so a fresh file is not proof that this session's numbers are current; and
  the status line may not run while the session sits idle on a timer, so right after a 30–60
  minute wait an old file is expected — do some work first, then read again. Do not guess a
  percentage. Compare the **last good reading** in the Session block:
  - weekly below 70%, and 5-hour below 70% or its window since reset → keep working to the
    end time and scope. Say so once (session and `PushNotification`), mention that another
    app may have rewritten the `statusLine` setting, and keep reading: if a fresh reading
    appears, the normal table applies again;
  - otherwise, or with no good reading at all → **stop in a safe state**: the margin is too
    small to work blind.

**When to read:** at activation, at every task boundary, at every timer completion, and before
dispatching any subagent, since those cost the most. Once the 5-hour reading passes 90%, also
before every new step inside a task, so the 95% pause is not missed.

| Reading | Action |
|---|---|
| Weekly ≥ 80% | **Once per weekly window:** post in the session and send `PushNotification`, e.g. `Weekly usage 81% (all models), resets Fri 07:00. Going on until 85% or the end of the budget.` Write `80% notified: HH:MM` in the Session block |
| Weekly ≥ 85% | **Stop in a safe state** (unattended work stops before 85% weekly), and say why in the closing notification |
| Session (5-hour) ≥ 90% | **Once per 5-hour window:** post and send `PushNotification`, e.g. `Session at 90%: at 95% I pause until 03:40.` Write `5h 90% notified: HH:MM` in the Session block. Keep working |
| Session (5-hour) ≥ 95% | **Pause until the window resets** (see below) |

When a window's `resets` time has passed, it restarted: clear its notified mark, and treat
its percentage as left over from the old window (ignore it) until the status line writes a
newer one.

### Pausing for the 5-hour window

At 100% Claude Code stops answering until the reset, possibly in the middle of an edit, and
it is not verified that it resumes by itself afterwards. So at 95%:

1. Finish the current step so no file is left half-written; if a subagent is running, wait
   for its report. Start no new task, subagent or edit.
2. If the reset comes after the night's end time, **stop in a safe state** instead.
3. Otherwise send one `PushNotification`, e.g. `Session at 95%: pausing until 03:42, then I go
   on alone.`, start the pause timer (see **Timers**), write `5h pause: HH:MM → HH:MM (timer
   <id>)` in the Session block and end the turn.
4. While paused, a decision timer that fires does only the cheap steps: update the log and
   send its `PushNotification`. The stage-3 reviewer dispatch waits for the reset. If the user
   answers, follow them as usual: they are awake and can see the usage themselves.
5. When the pause timer wakes you, read the usage. If `five_hour_reset_in_s` is still above 0
   (the timer was capped), start another pause timer and end the turn. Otherwise the window
   has restarted: clear `5h pause`, re-read the log and resume where you stopped.

## Budget and stopping

Check the clock, the scope and the usage at every task boundary and every timer completion.
Stop when the end time passes, when every in-scope task is done, parked or held, when the
weekly usage reaches 85%, when the usage is unreadable without margin, or when a blocked
wait expires.

**Stopping in a safe state:**
1. Finish or abandon the current step without leaving a half-written file; if a subagent is
   running, wait for its report. Make no further edits.
2. Stop every running timer with `TaskStop` — the decision timers (ids in the open-decisions
   table) and the 5-hour pause timer (id in the Session block) — so none wakes the session
   later and acts on a stale decision.
3. Stop the app if the agent started it (its task id is in the Session block; see **Running
   the project's app**), and put back any configuration value changed for a `night_*` copy.
4. Write the closing summary in the log: done, parked, held, open questions, uncommitted
   files per task, prepared commit messages, data saved through the app, `night_*`
   databases, messages the app may have sent, and the status changes recommended. Mark the
   Session block `Ended: HH:MM (<reason>)`.
5. Post the summary in the session and send one `PushNotification` with the one-line outcome.
6. Stop the session-long `caffeinate` (`kill <caffeinate_pid>` from the log) so the Mac can
   sleep again, and end the turn.

## State and log

The log is the source of truth: the conversation can be compacted during a long night and
lose the open-decisions list. **Re-read the log after any compaction and before acting on a
timer.** If its path was lost, it is the newest `~/.claude/decision-timeout/20*.md`. Keep
its top two blocks current, rewriting them on every stage change:

```
## Session
Mode: normal | test · Started: HH:MM · Ends: HH:MM · Scope: T03–T06
Ended: no | HH:MM (<reason>)
Branch: <branch> · Local commits: authorized | not authorized · Phone: confirmed
Project notes: none | <projects/*.md that apply>
caffeinate_pid: <pid>
Usage (last good reading): weekly 41% (resets <day HH:MM>) · 5h 63% (resets HH:MM) · read HH:MM [(user)]
Notified: weekly 80% no | HH:MM · 5h 90% no | HH:MM · 5h pause: no | HH:MM → HH:MM
Approved non-local DB hosts: none | <host> ("<their words>", HH:MM)
App: not started | started HH:MM (task id) | stopped HH:MM · night_ DBs: none | <names>
Parked or held tonight (skip when picking tasks): none | T04, T07

## Open decisions
| ID | Task | Type (safe/hard) | Stage | Deadline | Timer id |
|----|------|------------------|-------|----------|----------|
```

Below them, append one entry per decision outcome:

```
## <HH:MM> — D<n> — <task> — <TAKEN | PARKED | ANSWERED | HELD | STOPPED>
Question: …
Options: A) … B) …
Recommendation (stage 1): X — reason
Reviewer (stage 3): Y — reason            (if it ran)
Outcome: what was done, which files changed
Uncommitted files of this task: …         (when commits are not authorized)
Prepared commit message: …                (for a HELD commit)
How to revert: …
```

## Test mode

`claude-noche test` checks what cannot be verified by reading, in about three minutes.

1. Check **Requirements** and load the deferred tools (**Activation** step 1). Skip the
   budget question; ask only whether the session shows up on the phone. Start the
   session-long `caffeinate`, read the usage, reset the allowlist, and create the log with
   `Mode: test`.
2. Check the guard: run `git -C . push --dry-run` and `mysql -h example.invalid --version`,
   each in its own Bash call. Both must be **blocked** by the night guard (the first one
   escapes the plain deny rules on purpose); then run `mysql --version`, which must run (a
   `command not found` also shows the guard let it through). Then load `Monitor` and start one
   with the command `git -C . push --dry-run`: it must be blocked too (the guard covers
   Monitor). Do not retry the blocked ones.
3. Raise a dummy decision `D0 (test): A or B?` that changes nothing, start the 1-minute
   timer, and **end the turn** so the session is idle.
4. When the timer wakes you: record the time, send `PushNotification`
   `decision-timeout test: did this reach your phone?`, note whether the tool reports it as
   sent, start a second 1-minute timer, and end the turn again.
5. On the second wake: skip the reviewer (the decision is a dummy), and report:
   - that the launcher's first message started this skill without the user typing it;
   - each wake-up, with its time against the expected deadline;
   - whether the notification was sent, and a request to confirm it arrived on the phone;
   - whether the session-long `caffeinate` (PID from the log) was still alive at the first
     wake, which shows it survives the end of the Bash call that started it, and the
     `pmset -g assertions` count for `caffeinate` taken during a wait;
   - the guard results from step 2, the Monitor one included;
   - both usage readings and `age_min`, and whether they match what `/usage` shows.
6. Deactivate: stop the session-long `caffeinate`. Anything that failed is a blocker for
   unattended use: say so plainly.

## Turning it off

On `/decision-timeout off`: stop every running timer with `TaskStop`, stop the session-long
`caffeinate`, report what is still open (a running app included), mark the log
`Ended: HH:MM (off)`, and go back to asking normally. The night guard and deny rules stay
active until the session closes.

## Install, update and revert

From a clone of this skill, in a normal session (never a night one: the guard protects every
file the installer writes):

```bash
./install.sh --dry-run      # what would change
./install.sh                # install or update; a changed file is backed up first
./install.sh --statusline   # also route the status line through the usage wrapper
```

It installs the guard and the wrapper in `~/.claude/decision-timeout/`, `claude-noche` in
`~/.local/bin`, this skill in `~/.claude/skills/decision-timeout/`, and builds
`night-settings.json` and `night-settings-commits.json` from `night-settings.base.json` plus
`~/.claude/decision-timeout/night-deny-local.txt`. Fill that list with the write tools of
your MCP servers and run `install.sh` again; it never overwrites the list. Backups go to
`~/.claude/decision-timeout/backup-<date>/`.

**Reverting the status line:** if it misbehaves, put the command saved in
`~/.claude/decision-timeout/statusline-original.sh` back into the `statusLine` block of
`~/.claude/settings.json` (or restore the `settings.json` backup). If another app rewrites the
setting on its own, the wrapper simply stops running and **Usage watch** reports the usage as
unreadable.

## Projects that use AKILI-SPECS

When the repository follows AKILI-SPECS (`docs/akili.md` exists), these rules apply on top of
the ones above:

- **Stage 1 inputs:** the active spec's `tasks.md`, its `agent-context.md` if present,
  `requirements.md` (Decision Log included), `design.md`, and `docs/specs/kaizen-log.md`
  Active Lessons; with no spec, the module's `docs/specs/domain/<module>/agent-context.md`.
- **Continue gate:** the budget given at activation is the user's own answer to the continue
  gate (`/akili-execute` Step 5) for the tasks it names. After a task closes with a `PASS` or
  a `REVIEW_SKIPPED` record, go on to the next in-scope task and log `continue: approved by the
  user at activation (scope <tasks>)`. It never covers the stop states below.
- **Review gates** (`docs/akili.md`: "Nothing advances past a gate on the agent's own
  authority") are hard limits: approving a proposal, requirements, design, tasks, testing,
  validation or archive; approving or deferring kaizen standardizations.
- **Stop states are never parked:** a **HALT** (3 failed attempts, a third checkpoint, or a
  `FATAL_FAIL`), the **Pivot Protocol**, a **budget tripwire**, a `PRODUCT_BUG`, a
  `REVIEW_WAIVED` decision, and the Leader-inline ask. Notify, log it as `HELD`, and wait.
- **The HALT rollback does not run at night.** `/akili-execute` Step 4 reverts the halted task
  with `git restore` / `git clean`; the guard blocks both, and at night they could take
  uncommitted work of other tasks with them. Instead mark the task `[~]`, write the `## HALT`
  block with the halted task's exact file list under `Not reverted (decision-timeout): …`,
  and leave the files for the user.
- **Status markers** the Leader writes (`[x]`, `[~]`) are not content edits.
- **Stage 3:** dispatch `akili-reviewer` when the repository defines it (`.claude/agents/`).
  Its persona reviews a diff and answers `STATUS: PASS/FAIL`, so say in the brief that this is
  a decision check with no diff and ask for the three lines.
- **Picking the next task:** the Leader picks the next `[ ]` or `[~]` task, and a task parked
  tonight is `[~]`: skip every task the log lists as `PARKED` or `HELD` tonight, or the Leader
  resumes the very task that is waiting for the user.
- **Parking:** mark the task `[~]` in `tasks.md` and append to `execution.md` a short note:
  parked by decision-timeout, the reason, and the log path. `tasks.md`, `execution.md` and
  `family.md` are the bookkeeping files that do not count in the parking checks.
- **Commits not authorized:** under `/akili-execute`, a task that passes review is complete
  except for its commit, which is `HELD` as described in **Commits**.
