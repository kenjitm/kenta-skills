"""Example project extension for the decision-timeout night guard.

Copy it to ~/.claude/decision-timeout/projects/<project>.py and adapt it. Do that in a normal
session: the guard protects that folder during a night session. A file whose name starts with
_ or . is skipped, which is how to switch an extension off.

This one covers an imaginary web app whose repository holds scripts/start.sh. It lets the app
start (`npm start` or scripts/start.sh) only when the .env file at the repository root says
APP_ENV=development and MAIL_TO is the address in ~/.claude/decision-timeout/night-allowed-email
(so whatever the app mails reaches only the user), and never in the same command line that
writes .env: edit in one command, start in another, so the guard checks what the app will read.

A real extension should also check whatever can override the file it reads (environment
variables, command-line flags, other configuration files). The hooks are described in the
docstring of night-guard.py.
"""
import os
import re

# A command that names one of these and that the guard cannot fully read is blocked.
RISKY_WORDS = (r"start\.sh",)

MARKER = os.path.join("scripts", "start.sh")  # how this extension recognises its project
START_SCRIPT = re.compile(r"(^|/)scripts/start\.sh$")
ENV_FILE = re.compile(r"(^|/)\.env$")
ALLOWED_EMAIL_FILE = os.path.join(os.path.expanduser("~"), ".claude", "decision-timeout",
                                  "night-allowed-email")


def check_command(guard, argv, name, state):
    """Called for every simple command; raise guard.Blocked(reason) to block it."""
    starts = START_SCRIPT.search(argv[0]) or (name == "npm" and (
        argv[1:2] == ["start"] or argv[1:3] in (["run", "start"], ["run-script", "start"])))
    if not starts:
        return
    code, top = guard.run_quiet([guard.GIT, "-C", state.cwd, "rev-parse", "--show-toplevel"])
    root = top.strip() if code == 0 else ""
    if not root or not os.path.isfile(os.path.join(root, MARKER)):
        return  # another project: not this extension's business
    guard.RUN["example_start"] = True
    env = read_env(guard, os.path.join(root, ".env"))
    if env.get("APP_ENV") != "development":
        raise guard.Blocked("starting the app with APP_ENV=%s in .env: only development may run "
                            "unattended" % (env.get("APP_ENV") or "<unset>"))
    allowed = allowed_email(guard)
    if not allowed or env.get("MAIL_TO", "").strip().lower() != allowed:
        raise guard.Blocked("starting the app while MAIL_TO in .env is not the user's own address")


def finish(guard):
    """Called once the whole command line was checked."""
    if not guard.RUN.get("example_start"):
        return
    hits = sorted(p for p in guard.RUN["written"] | guard.RUN["named"] if ENV_FILE.search(p))
    hits += guard.RUN["unknown_writes"]
    if hits:
        raise guard.Blocked("starting the app in the same command that writes %s. Write it in one "
                            "command and start the app in another" % os.path.basename(hits[0]))


def read_env(guard, path):
    content = guard.read_small(path)
    if content is None:
        raise guard.Blocked("starting the app: %s cannot be read" % path)
    env = {}
    for line in content.splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*$", line)
        if m:
            env[m.group(1)] = m.group(2).strip("'\"")
    return env


def allowed_email(guard):
    lines = [line.strip().lower() for line in (guard.read_small(ALLOWED_EMAIL_FILE) or "").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    return lines[0] if lines else ""
