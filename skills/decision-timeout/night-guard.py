#!/usr/bin/env python3
"""PreToolUse guard for unattended decision-timeout sessions (Bash and Monitor tools).

Loaded only by the night settings files that `claude-noche` passes with --settings, so it never
runs in an ordinary session. Exit 2 blocks the command and shows stderr to the agent; exit 0
lets it through. A deny rule only sees how a command starts; this guard parses the command, so
`git -C x push`, `cd x && git push`, `bash -c "..."`, `$(...)`, variables (`G=git; $G push`),
loops and conditionals, `xargs`/`find -exec`, heredocs, here-strings and pipes into a shell,
shell scripts, git aliases, git hooks and command-valued git configuration are caught too. It
is a guard against mistakes, not a sandbox: code run by other interpreters (python, node, ...)
and programs the agent writes itself are out of its reach.

The rule it applies: block only what cannot be undone or what leaves the machine. Everything
else runs. Blocks:
  * git operations that lose work, rewrite history or move a branch (push, pull, merge, rebase,
    reset, restore of the working tree, checkout/switch, stash, clean, bisect, forced rm or
    checkout-index, reverse apply, branch deletion/renaming/forcing, worktree add -B, fetch into a
    local branch, tags, remotes, config writes, reflog expiry, ...), and `git commit` unless run
    with --commits; even then, never on staging, dev, main or master, and never amending;
  * MySQL / MariaDB connections and ssh tunnels to any host that is not local, unless the host is
    listed in ~/.claude/decision-timeout/mysql-allowed-hosts (written only after the user
    approves);
  * gh writes, curl/wget writes to non-local hosts, command-line email, osascript driving a
    messaging app, package or Maven publishing and deployment, Flyway and SCM goals, sudo;
  * any command that writes to the guard, the night settings, the project extensions, the
    launcher, the status line wrapper, ~/.claude/settings.json, a project's .claude/settings.json
    or settings.local.json, or the decision-timeout skill.

Project extensions add checks for one project, such as starting its application only with a
safe configuration. Each is a Python file in ~/.claude/decision-timeout/projects/ (a name that
starts with _ or . is skipped) that may define:
  * RISKY_WORDS: regular expressions; a command that names one and that the guard cannot fully
    read is blocked, as one naming git or curl is;
  * check_command(guard, argv, name, state): called for every simple command after the write,
    sudo, email and osascript checks; it raises guard.Blocked(reason) to block;
  * finish(guard): called once the whole command line was checked. guard.RUN["command"] is the
    command line, guard.RUN["written"] the files it writes, guard.RUN["named"] the files named
    by programs that may write them, guard.RUN["unknown_writes"] the writes whose files it does
    not name (patch, git apply, ...). An extension keeps its own state in guard.RUN.
An extension that fails to load blocks every command until it is fixed.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import glob
import importlib.util

HOME = os.path.expanduser("~")
DT_DIR = os.path.join(HOME, ".claude", "decision-timeout")
ALLOWED_HOSTS_FILE = os.path.join(DT_DIR, "mysql-allowed-hosts")
PROJECTS_DIR = os.path.join(DT_DIR, "projects")
COMMITS_AUTHORIZED = "--commits" in sys.argv[1:]
PROTECTED_BRANCHES = {"staging", "dev", "main", "master"}
SUBPROCESS_TIMEOUT = 3
GIT = shutil.which("git") or "/usr/bin/git"

PROTECTED_FILES = {os.path.join(HOME, p) for p in (
    ".claude/settings.json", ".claude/decision-timeout/statusline-wrapper.sh",
    ".claude/decision-timeout/statusline-original.sh", ".local/bin/claude-noche")}
PROTECTED_PREFIXES = (os.path.join(DT_DIR, "night-"), PROJECTS_DIR + os.sep,
                      os.path.join(HOME, ".claude", "skills", "decision-timeout") + os.sep)
PROTECTED_DIRS = {os.path.join(HOME, ".claude", "skills", "decision-timeout"), PROJECTS_DIR}
PROTECTED_MARKERS = ("decision-timeout/night-", ".claude/settings.json", ".claude/settings.local.json",
                     "bin/claude-noche",
                     "skills/decision-timeout", "decision-timeout/statusline-wrapper",
                     "decision-timeout/statusline-original", "decision-timeout/projects")
READ_ONLY_TOOLS = {"cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "ls",
                   "stat", "wc", "diff", "file", "shasum", "md5", "jq", "bat", "test", "[", "echo",
                   "printf", "nl", "cut", "cmp", "comm", "strings", "realpath", "readlink",
                   "basename", "dirname", "tac", "rev", "fold", "column", "cksum", "sha1sum",
                   "sha256sum", "md5sum", "od", "du", "df", "pwd", "which", "type"}
# Commands that write the files they name. A file such a command names, or a redirection
# targets, counts as written by the command line (see RUN["written"]).
WRITERS = {"rm", "rmdir", "mv", "chmod", "chown", "chflags", "ln", "rsync", "trash", "srm",
           "unlink", "cp", "ditto", "install", "truncate", "shred", "tee", "dd", "patch", "ed",
           "ex", "vi", "vim", "nvim", "nano", "emacs", "sort", "uniq", "touch", "sed", "gsed",
           "awk", "gawk", "perl", "ruby", "php", "node"}
SED_NAMES = {"sed", "gsed"}
# Writers that change a file's metadata, not what it says.
METADATA_WRITERS = {"chmod", "chown", "chgrp", "chflags", "touch"}
# Pipeline stages that only pass on (part of) what they read or the files they name.
SELECTING_FILTERS = {"cat", "grep", "egrep", "fgrep", "rg", "head", "tail", "sort", "uniq", "cut",
                     "tac", "column", "nl", "fold", "tee"}

SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "|&", ";;"}
PIPES = {"|", "|&"}
WRAPPERS = {"command", "nohup", "time", "exec", "nice", "builtin", "caffeinate", "timeout",
            "gtimeout", "stdbuf", "unbuffer", "chronic", "ionice", "flock", "doas", "coproc",
            "arch", "noglob", "nocorrect"}
DESTRUCTIVE = {"rm", "rmdir", "mv", "chmod", "chown", "chflags", "ln", "rsync", "trash", "srm",
               "unlink", "cp", "ditto", "install", "truncate", "shred"}
SHELL_KEYWORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "}"}
LAUNCHERS = {"xargs", "find", "watch", "parallel", "ssh", "docker", "podman", "kubectl", "script",
             "su", "fd", "entr"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
MYSQL_CLIENTS = {"mysql", "mariadb", "mysqldump", "mariadb-dump", "mysqladmin", "mariadb-admin",
                 "mysqlimport", "mysqlshow", "mysqlcheck", "mysqlsh", "mysqlpump", "mysqlslap",
                 "mysqlbinlog"}
MAIL_CLIENTS = {"sendmail", "mail", "mailx", "msmtp", "ssmtp", "mutt", "neomutt", "s-nail"}
WATCHED = ({"git", "gh", "sudo", "mvn", "mvnw", "curl", "wget", "npm", "yarn", "pnpm",
            "osascript"} | MYSQL_CLIENTS | SHELLS | MAIL_CLIENTS)
LOCAL_HOSTS = {"", "localhost", "::1", "0:0:0:0:0:0:0:1"}
LOOPBACK_V4 = re.compile(r"^127(\.\d{1,3}){3}$")

GIT_GLOBAL_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
                         "--super-prefix", "--attr-source"}
# Global options that change which repository or configuration git reads.
GIT_CONTEXT_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
                       "--bare"}
GIT_ALWAYS_BLOCKED = {"push", "pull", "merge", "rebase", "reset", "revert", "cherry-pick", "clean",
                      "checkout", "switch", "am", "filter-branch", "filter-repo", "update-ref",
                      "replace", "notes", "send-email", "request-pull", "read-tree", "prune",
                      "send-pack", "http-push"}
# Hooks git can run for a subcommand. Git runs no other hook names, so only these are read.
GIT_HOOKS_ALWAYS = {"post-index-change", "reference-transaction", "fsmonitor-watchman"}
GIT_HOOKS_BY_SUB = {
    "commit": {"pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "pre-merge-commit",
               "post-rewrite", "pre-auto-gc"},
    "worktree": {"post-checkout"},
    "fetch": {"pre-auto-gc"},
    "gc": {"pre-auto-gc"},
}
# git subcommands that change working tree files without naming them all on the command line.
GIT_TREE_WRITERS = {"apply", "restore", "checkout-index", "merge-file", "mv"}
GIT_READ_SUBS = {"diff", "log", "show", "status", "blame", "annotate", "grep", "ls-files",
                 "ls-tree", "cat-file", "rev-parse", "rev-list", "shortlog", "describe",
                 "whatchanged", "name-rev", "merge-base", "for-each-ref", "show-ref",
                 "check-ignore", "check-attr", "diff-tree", "diff-files", "diff-index",
                 "range-diff", "count-objects", "var", "help", "version"}
XARGS_SAFE_GIT = GIT_READ_SUBS | {"add"}
GIT_BRANCH_SHORTS = "dDmMcCfu"
GIT_BRANCH_LONGS = ("--delete", "--move", "--copy", "--force", "--set-upstream-to",
                    "--unset-upstream", "--edit-description")
GIT_COMMAND_CONFIG = re.compile(
    r"^(core\.(pager|editor|sshcommand|fsmonitor|askpass|gitproxy)|diff\.external|"
    r"sequence\.editor|pager\..+|"
    r"diff\..+\.(command|textconv)|difftool\..+\.cmd|mergetool\..+\.cmd|merge\..+\.driver|"
    r"filter\..+\.(clean|smudge|process)|credential\.(.+\.)?helper|gpg\.(.+\.)?program|"
    r"interactive\.difffilter|uploadpack\.packobjectshook|remote\..+\.(uploadpack|receivepack))$")
GIT_COMMAND_ENV = {"GIT_PAGER", "GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_SSH_COMMAND", "GIT_SSH",
                   "GIT_EXTERNAL_DIFF", "GIT_ASKPASS", "GIT_PROXY_COMMAND", "PAGER", "EDITOR",
                   "VISUAL"}
GIT_FETCH_VALUE_OPTS = {"--depth", "--deepen", "--shallow-since", "--shallow-exclude", "-j",
                        "--jobs", "--negotiation-tip", "-o", "--server-option", "--upload-pack",
                        "--refmap"}
GH_READ_ONLY = {("auth", "status"), ("auth", "git-credential"), ("auth", "token"),
                ("search", None), ("browse", None), ("status", None)}
GH_READ_VERBS = {"list", "view", "status", "diff", "checks", "download", "clone"}
MVN_VALUE_OPTS = {"-pl", "--projects", "-f", "--file", "-P", "--activate-profiles", "-s",
                  "--settings", "-gs", "--global-settings", "-t", "--toolchains", "-gt",
                  "--global-toolchains", "-T", "--threads", "-rf", "--resume-from", "-l",
                  "--log-file", "-b", "--builder", "-D", "--define"}
MVN_PUBLISHING_PLUGIN = re.compile(r"(flyway|liquibase|^release$|maven-release|^scm$|maven-scm|"
                                   r"^wagon$|wagon-maven|^jib$|jib-maven|^deploy$|maven-deploy|"
                                   r"nexus-staging|^gpg$|maven-gpg)", re.I)
MVN_PUBLISHING_GOAL = re.compile(r"^(deploy|redeploy|undeploy|deploy-\S+|deployer-\S+|site-deploy|"
                                 r"publish\S*|push|release|perform|upload\S*)$", re.I)
MESSAGING_APPS = re.compile(
    r"(tell\s+application\s+(id\s+)?[\"']?|Application\(\s*[\"'])"
    r"(Mail|Messages|Microsoft Outlook|Outlook|Slack|Microsoft Teams|Teams|WhatsApp|Telegram|"
    r"com\.apple\.mail|com\.apple\.MobileSMS)\b", re.I)
CURL_VALUE_OPTS = {"-H", "--header", "-o", "--output", "-u", "--user", "-A", "--user-agent", "-e",
                   "--referer", "-b", "--cookie", "-c", "--cookie-jar", "-w", "--write-out", "-K",
                   "--config", "-x", "--proxy", "-E", "--cert", "--key", "--cacert", "-m",
                   "--max-time", "--connect-timeout", "-r", "--range", "-z", "--time-cond", "-C",
                   "--continue-at", "-Y", "-y", "--retry", "--resolve", "--connect-to",
                   "--limit-rate", "-P", "--ftp-port", "--interface", "--dns-servers", "-Q",
                   "--quote", "--max-filesize", "--output-dir", "--unix-socket",
                   "--abstract-unix-socket", "-D", "--dump-header", "-U", "--proxy-user", "-t",
                   "--telnet-option"}
CURL_WRITE_OPTS = {"-d", "--data", "--data-raw", "--data-binary", "--data-urlencode", "--json",
                   "-F", "--form", "--form-string", "-T", "--upload-file"}
CURL_SHORT_VALUE = set("HouAebcwKxEmrzCYyPQDUtX")
CURL_SHORT_WRITE = set("dFT")
WGET_VALUE_OPTS = {"-O", "--output-document", "-o", "--output-file", "-a", "--append-output", "-P",
                   "--directory-prefix", "-U", "--user-agent", "--header", "-t", "--tries", "-T",
                   "--timeout", "-w", "--wait", "--user", "--password", "-e", "--execute", "-i",
                   "--input-file", "-B", "--base", "--referer", "--load-cookies",
                   "--save-cookies"}
WGET_WRITE_OPTS = {"--post-data", "--post-file", "--method", "--body-data", "--body-file"}
WGET_SHORT_VALUE = set("OoaPUtTweiB")
HOSTLIKE = re.compile(r"^(localhost|[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}|"
                      r"\d{1,3}(\.\d{1,3}){3}|\[[0-9a-fA-F:]+\])(:\d+)?([/?#].*)?$")
VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
PLACEHOLDER = re.compile(r"__SUBST_(\d+)__")
RISKY = re.compile(r"\b(git|gh|sudo|mysql\w*|mariadb\w*|curl|wget|mvn|publish|sendmail|mailx?|"
                   r"osascript|push|merge|rebase|reset|deploy)\b|"
                   r"decision-timeout|settings\.json|claude-noche", re.I)

# Bodies of the $(...), `...`, <(...) and >(...) substitutions seen in this command, by number,
# and what the whole command does that matters after every part was checked.
SUBST_BODIES = []
RUN = {}
EXTENSIONS = []
GUARD = sys.modules[__name__]


def reset_run():
    del SUBST_BODIES[:]
    RUN.clear()
    # The hook times out after 10 s and a timed-out hook lets the command run: stop well before.
    RUN.update({"command": "", "written": set(), "named": set(), "unknown_writes": [],
                "deadline": time.time() + 6})


reset_run()


class Blocked(Exception):
    pass


class State(object):
    """Per-command-line state: working directory, variables set so far, and the earlier commands
    of the pipeline the current command reads from (None when it is not piped)."""

    def __init__(self, cwd, depth=0):
        self.cwd, self.env, self.depth, self.upstream = cwd, {}, depth, None
        self.cwd_known = True
        self.in_git_context = False  # checking git's own configuration or hooks

    def child(self):
        if self.depth >= 8:
            raise Blocked("command nesting too deep to verify")
        state = State(self.cwd, self.depth + 1)
        state.env = dict(self.env)
        state.cwd_known = self.cwd_known
        state.in_git_context = self.in_git_context
        return state


# ---------- parsing ----------

SCRIPT_RECEIVER = re.compile(r"\b(python[0-9.]*|node|perl|ruby|php|osascript|swift|java)\b")
SHELL_RECEIVER = re.compile(r"(^|[\s;&|(/])(sh|bash|zsh|dash|ksh|fish|eval|source|\.|ssh)"
                            r"(?=[\s<>;|&)]|$)")
# A redirection word: `<x`, `2>x`, `>>`, `<<<x` (`2>&1` was already rewritten to `2>1`).
REDIRECT_WORD = re.compile(r"^\d*(<<<|<<-?|<>|<|>>|>\||>)(.*)$")
# The word after `<<` or `<<-`: the heredoc delimiter, quoted in part or not at all.
HEREDOC_WORD = re.compile(r"(-?)[ \t]*((?:\\.|'[^']*'|\"(?:[^\"\\]|\\.)*\"|[^\s;&|()<>'\"\\])+)",
                          re.S)
ANSI_SIMPLE = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r",
               "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
ANSI_NUMERIC = ((re.compile(r"([0-7]{1,3})"), 8), (re.compile(r"x([0-9A-Fa-f]{1,2})"), 16),
                (re.compile(r"u([0-9A-Fa-f]{1,4})"), 16), (re.compile(r"U([0-9A-Fa-f]{1,8})"), 16))
WORD_BREAK = " \t;&|()<>"


def unquote_word(word):
    """A heredoc delimiter as the shell reads it: (delimiter, whether any part was quoted)."""
    word = word.replace("\\\n", "")
    quoted = any(ch in word for ch in "'\"\\")
    out, i = [], 0
    while i < len(word):
        ch = word[i]
        if ch == "\\" and i + 1 < len(word):
            out.append(word[i + 1])
            i += 2
        elif ch == "'":
            end = word.find("'", i + 1)
            end = len(word) if end < 0 else end
            out.append(word[i + 1:end])
            i = end + 1
        elif ch == '"':
            i += 1
            while i < len(word) and word[i] != '"':
                if word[i] == "\\" and i + 1 < len(word):
                    i += 1
                out.append(word[i])
                i += 1
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out), quoted


def ansi_escape(text, j):
    """One escape of a $'...' string, j just after its backslash: (value, index after it)."""
    letter = text[j]
    if letter in ANSI_SIMPLE:
        return ANSI_SIMPLE[letter], j + 1
    for pattern, base in ANSI_NUMERIC:
        m = pattern.match(text, j)
        if m:
            try:
                return chr(int(m.group(1), base)), m.end()
            except (ValueError, OverflowError):
                return "", m.end()
    if letter == "c" and j + 1 < len(text):
        return chr(ord(text[j + 1]) & 0x1F), j + 2
    return "\\" + letter, j + 1


def single_quote(value):
    return "'" + value.replace("'", "'\\''") + "'"


class ShellText(object):
    """Reads shell text the way bash and zsh split it, before it is cut into commands:

      * a backslash-newline outside single quotes and comments disappears, joining the words
        around it (`git pu\\<newline>sh` is git push);
      * a comment (a `#` that starts a word, outside quotes and ${...}) runs to the end of its line
        and is taken out of the text; it is kept apart for check_comment, and a backslash at its
        end does not continue it;
      * $(...), <(...), >(...) and `...` become __SUBST_n__ placeholders; their bodies, as written,
        go to SUBST_BODIES and are checked as commands of their own. Their end is found with the
        same rules (quotes, comments, heredocs inside them), so a quote inside "$(...)" is read
        as the shell reads it;
      * an unquoted newline separates commands (` ; `), unless the line ends in | || && or |&,
        which go on on the next line; a newline inside quotes stays where it is;
      * a heredoc opener (only outside quotes and comments) takes the lines after its command line
        up to its delimiter as its body; the bodies are kept apart with the whole command line
        that opened them. A heredoc never closed was not one: its lines are read as commands;
      * $'...' is rewritten as the single-quoted string it stands for.

    An unterminated quote or substitution is closed at the end and flagged (unbalanced)."""

    def __init__(self, text, record=True, depth=0):
        if depth > 40:
            raise Blocked("substitutions nested too deep to verify")
        self.text, self.n, self.record, self.depth = text, len(text), record, depth
        self.out = []            # the text with comments and heredoc bodies out, placeholders in
        self.heredocs = []       # (whole opening command line, body, quoted)
        self.open_heredocs = []  # heredocs whose command line has not ended yet
        self.bodies = []         # the substitution bodies found at this level, as written
        self.comments = []       # the text of each comment, without its #
        self.quoted = []         # what single-quoted and $'...' strings hold, as written
        self.unbalanced = False
        self.closed = False      # run() with closer: the closing ) was found
        self.cont = False        # the text so far ends in | || && or |&
        self.line_mark = 0       # where the current command line starts in out

    def emit(self, piece, cont=False):
        self.out.append(piece)
        if piece.strip():
            self.cont = cont

    def placeholder(self, body):
        if self.record:
            SUBST_BODIES.append(body)
            self.bodies.append(body)
            self.emit("__SUBST_%d__" % (len(SUBST_BODIES) - 1))
        else:
            self.emit("__SUBST__")

    def end_line(self):
        """The command line ended: the heredocs it opened (and found the body of) are complete."""
        line = "".join(self.out[self.line_mark:])
        for entry in self.open_heredocs:
            if entry["body"] is not None:
                self.heredocs.append((line, entry["body"], entry["quoted"]))
        self.open_heredocs = []

    def command_position(self):
        tail = ""
        for piece in reversed(self.out):  # only the end of the output matters
            tail = piece + tail
            if len(tail.strip()) >= 6:
                break
        prev = tail.rstrip()
        return (not prev or prev[-1] in ";&|({" or
                bool(re.search(r"(^|\s)(then|do|else|elif|!)$", prev)))

    def run(self, i=0, closer=None):
        """Read from i outside any quote, to the end of the text, or with closer=")" up to the ) that
        ends a $( (returns the index after it)."""
        text, n = self.text, self.n
        word_start, brace, paren, case_open, pending, steps = True, 0, 0, 0, [], 0
        while i < n:
            steps += 1
            if not steps % 4096:
                check_deadline()
            c, two = text[i], text[i:i + 2]
            if two == "\\\n":
                i += 2
                continue
            if c == "\\":
                self.emit(two if i + 1 < n else "\\\\")
                i, word_start = i + 2, False
                continue
            if c == "\n":
                i += 1
                if pending:
                    end = self.take_heredocs(i, pending)
                    if end is not None:
                        i = end
                    pending = []
                if self.cont:
                    self.emit(" ")
                else:
                    self.end_line()
                    self.emit(" ; ")
                    self.line_mark = len(self.out)
                word_start = True
                continue
            if c == "#" and word_start and not brace:
                end = text.find("\n", i)
                end = n if end < 0 else end
                self.comments.append(text[i + 1:end])
                i = end
                continue
            if c == "'":
                end = text.find("'", i + 1)
                if end < 0:
                    self.unbalanced, end = True, n
                self.quoted.append(text[i + 1:end])
                self.emit("'" + text[i + 1:end] + "'")
                i, word_start = end + 1, False
                continue
            if two == "$'":
                i, word_start = self.ansi_c(i + 2), False
                continue
            if c == '"':
                i, word_start = self.double_quoted(i + 1), False
                continue
            if c == "`":
                i, word_start = self.backtick(i + 1, in_double=False), False
                continue
            if c in "$<>" and text[i + 1:i + 2] == "(":
                i, word_start = self.substitution(i + 2), False
                continue
            if two == "${":
                brace += 1
                self.emit(two)
                i, word_start = i + 2, False
                continue
            if c == "}" and brace:
                brace -= 1
            elif c == "(":
                paren += 1
            elif c == ")":
                if paren:
                    paren -= 1
                elif closer and not case_open:
                    self.closed = True
                    return i + 1
            elif two == "<<" and not brace:
                if text.startswith("<<<", i):
                    self.emit("<<<")
                    i, word_start = i + 3, True
                    continue
                m = HEREDOC_WORD.match(text, i + 2)
                if m:
                    delimiter, quoted = unquote_word(m.group(2))
                    entry = {"body": None, "quoted": quoted}
                    pending.append((delimiter, bool(m.group(1)), quoted, entry))
                    self.open_heredocs.append(entry)
                    self.emit(text[i:m.end()].replace("\\\n", ""))
                    i, word_start = m.end(), False
                    continue
            elif closer and word_start and re.match(r"(case|esac)(?=[\s;&|()]|$)", text[i:i + 5]):
                # Inside $( ), a `case` pattern ends with a ) that does not end the substitution.
                if text.startswith("case", i) and self.command_position():
                    case_open += 1
                elif text.startswith("esac", i) and case_open:
                    case_open -= 1
                self.emit(text[i:i + 4])
                i, word_start = i + 4, False
                continue
            self.emit(c, cont=(c == "|" or (c == "&" and self.out and self.out[-1] in ("&", "|"))))
            word_start = c in WORD_BREAK
            i += 1
        if closer or brace:
            self.unbalanced = True
        self.end_line()
        return n

    def read_line(self, i, join):
        """The physical line at i (lines ending in an odd number of backslashes joined to the next
        when join), and the index after it."""
        parts = []
        while True:
            j = self.text.find("\n", i)
            line = self.text[i:] if j < 0 else self.text[i:j]
            i = self.n if j < 0 else j + 1
            if join and j >= 0 and (len(line) - len(line.rstrip("\\"))) % 2:
                parts.append(line[:-1])
                continue
            parts.append(line)
            return "".join(parts), i

    def take_heredocs(self, i, pending):
        """Read the bodies of the heredocs of the line that ended before i. Returns the index after
        the last delimiter line, or None when one is never closed (they were not heredocs)."""
        for delimiter, strip_tabs, quoted, entry in pending:
            lines = []
            while True:
                if i >= self.n:
                    return None
                # Without quotes in its delimiter, a heredoc joins a line ending in a backslash
                # with the next before it looks for the delimiter, as the shell does.
                line, i = self.read_line(i, join=not quoted)
                if strip_tabs:
                    line = line.lstrip("\t")
                if line == delimiter:
                    break
                lines.append(line)
            entry["body"] = "\n".join(lines)
        return i

    def double_quoted(self, i):
        text, n = self.text, self.n
        self.emit('"')
        while i < n:
            c, two = text[i], text[i:i + 2]
            if two == "\\\n":
                i += 2
            elif c == "\\":
                self.emit(two if i + 1 < n else "\\\\")
                i += 2
            elif c == '"':
                self.emit('"')
                return i + 1
            elif c == "`":
                i = self.backtick(i + 1, in_double=True)
            elif two == "$(":
                i = self.substitution(i + 2)
            else:
                self.emit(c)
                i += 1
        self.unbalanced = True
        self.emit('"')
        return n

    def ansi_c(self, i):
        text, n, start, value = self.text, self.n, i, []
        while i < n:
            c = text[i]
            if c == "'":
                break
            if c == "\\" and i + 1 < n:
                piece, i = ansi_escape(text, i + 1)
                value.append(piece)
            else:
                value.append(c)
                i += 1
        else:
            self.unbalanced = True
        self.quoted.append(text[start:i])
        self.emit(single_quote("".join(value)))
        return i + 1

    def backtick(self, i, in_double):
        """`...`: up to the next backtick that is not escaped, whatever quotes it holds; inside it a
        backslash escapes $ ` \\ (and " within double quotes)."""
        text, n, body = self.text, self.n, []
        while i < n:
            c = text[i]
            if c == "\\" and i + 1 < n:
                nxt = text[i + 1]
                body.append(nxt if nxt in "$`\\" or (in_double and nxt == '"') else c + nxt)
                i += 2
                continue
            if c == "`":
                self.placeholder("".join(body))
                return i + 1
            body.append(c)
            i += 1
        self.unbalanced = True
        self.placeholder("".join(body))
        return n

    def substitution(self, i):
        inner = ShellText(self.text, record=False, depth=self.depth + 1)
        end = inner.run(i, closer=")")
        if inner.unbalanced:
            self.unbalanced = True
        self.placeholder(self.text[i:end - 1] if inner.closed else self.text[i:])
        return end


def scan_shell(text):
    scan = ShellText(text)
    scan.run()
    return scan


def heredoc_substitutions(body):
    """The $(...) and `...` bodies an unquoted heredoc runs before its receiver reads it (quotes
    and comments mean nothing in a heredoc body, except inside those substitutions)."""
    scan, i = ShellText(body), 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
        elif body[i] == "`":
            i = scan.backtick(i + 1, in_double=True)
        elif body.startswith("$(", i):
            i = scan.substitution(i + 2)
        else:
            i += 1
    return scan.bodies


def split_commands(text):
    """Split text that scan_shell has read into simple commands, best effort. Returns
    [(words, upstream)], where upstream lists the commands earlier in the same pipeline (None when
    the command is not piped)."""
    # `2>&1`, `>&2` and `&>file` are redirections, not the `&` separator.
    text = re.sub(r"([<>])&(?=[\d-])", r"\1", text)
    text = re.sub(r"(?<![&|])&(>>?)", r"\1", text)
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    commands, current, segment, piped = [], [], [], False
    for token in lexer:
        # (An empty word, "", is a word: set("") is a subset of anything.)
        if token in SEPARATORS or (token and set(token) <= set(";&|()")):
            if current:
                commands.append((current, list(segment) if piped else None))
                segment.append(current)
                piped = False
            current = []
            if token.strip("()") in PIPES:
                piped = True
            elif token not in ("(", ")"):
                segment, piped = [], False
        else:
            current.append(token)
    if current:
        commands.append((current, list(segment) if piped else None))
    return commands


def commands_of(text):
    """The simple commands of a piece of shell text, as words."""
    return [argv for argv, _ in split_commands("".join(scan_shell(text).out))]


def replace_substitutions(text):
    """Every $(...), <(...), >(...) and `...` in text, found without regard to quotes or comments:
    a wider net than the shell's, for text the shell should not run (single-quoted strings, comments)
    in case the guard read a quote or a comment the shell does not. Returns (new text, bodies)."""
    out, bodies, i = [], [], 0

    def placeholder(body):
        bodies.append(body)
        SUBST_BODIES.append(body)
        return "__SUBST_%d__" % (len(SUBST_BODIES) - 1)

    while i < len(text):
        if text[i] == "`":
            end = text.find("`", i + 1)
            if end < 0:
                break
            out.append(placeholder(text[i + 1:end]))
            i = end + 1
            continue
        if text[i] in "$<>" and text[i + 1:i + 2] == "(":
            depth, j = 1, i + 2
            while j < len(text) and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            out.append(placeholder(text[i + 2:j - 1]))
            i = j
            continue
        out.append(text[i])
        i += 1
    out.append(text[i:])
    return "".join(out), bodies


def expand(word):
    for key in ("${HOME}", "$HOME"):
        word = word.replace(key, HOME)
    if word == "~" or word.startswith("~/"):
        word = HOME + word[1:]
    return word


def expand_vars(word, state):
    """Replace $NAME and ${NAME} with values set earlier in the command or in the environment;
    unknown ones stay as they are, so they still look dynamic."""
    def value(match):
        key = match.group(1) or match.group(2)
        if key in state.env:
            return state.env[key]
        return os.environ.get(key, match.group(0))
    return VAR.sub(value, word)


def is_dynamic(word):
    return ("$" in word or "`" in word or bool(PLACEHOLDER.search(word))
            or bool(re.search(r"\{\d*\}", word)))


def dynamic_text(words):
    """The words plus the bodies of any substitution they contain, for the RISKY test."""
    text = " ".join(words)
    for m in PLACEHOLDER.finditer(" ".join(words)):
        k = int(m.group(1))
        if k < len(SUBST_BODIES):
            text += " " + SUBST_BODIES[k]
    return text


def resolve(word, cwd):
    return os.path.normpath(os.path.join(cwd, expand(word)))


def read_small(path):
    """The text of a regular file up to 512 KB; None if it is missing, larger or unreadable."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) > 512 * 1024:
            return None
        with open(path, errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def is_protected(path, ancestors=False):
    """A protected file or directory; with ancestors, also any directory that contains one (so
    `rm -rf ~/.claude` or `mv ~/.claude/decision-timeout x` count)."""
    if (path in PROTECTED_FILES or path in PROTECTED_DIRS
            or any(path.startswith(p) for p in PROTECTED_PREFIXES)):
        return True
    if ancestors:
        prefix = path.rstrip(os.sep) + os.sep
        return any(p.startswith(prefix) for p in PROTECTED_FILES | PROTECTED_DIRS) or \
            DT_DIR.startswith(prefix) or path == DT_DIR
    return False


def names_protected(word, state, ancestors=False):
    """The word names a protected path: resolved, through symlinks, or by a marker in text the
    guard cannot resolve as a path (code passed to an interpreter, for example)."""
    path = resolve(word, state.cwd)
    return (is_protected(path, ancestors) or is_protected(os.path.realpath(path), ancestors)
            or any(marker in word for marker in PROTECTED_MARKERS))


# ---------- checks ----------

def check_deadline():
    if time.time() > RUN["deadline"]:
        raise Blocked("a command too long to verify in time: split it into smaller commands")


def check_text(text, state):
    check_deadline()
    scan = scan_shell(text)
    if scan.unbalanced and RISKY.search(text):
        raise Blocked("an unterminated quote, backtick or $( in a command that names git, Maven, "
                      "MySQL, curl or a protected file: the guard cannot tell what would run")
    for opener, body, quoted in scan.heredocs:
        if SHELL_RECEIVER.search(opener):
            # `bash <<EOF`, `cat <<EOF | sh`: the body runs as commands.
            check_text(body, state.child())
        elif not quoted:
            # An unquoted heredoc still runs its $(...) and `...` before the receiver reads it.
            for inner in heredoc_substitutions(body):
                check_text(inner, state.child())
        if SCRIPT_RECEIVER.search(opener) and any(m in body for m in PROTECTED_MARKERS):
            raise Blocked("a script that names a protected decision-timeout file")
    for comment in scan.comments:
        check_comment(comment, state)
    for content in scan.quoted:
        # The shell runs nothing inside single quotes; checked in case the guard misread a quote.
        for inner in replace_substitutions(content)[1]:
            check_text(inner, state.child())
    for body in scan.bodies:
        check_text(body, state.child())
    for argv, upstream in split_commands("".join(scan.out)):
        state.upstream = upstream
        check_argv(argv, state)
    state.upstream = None


def check_comment(comment, state):
    """The shell ignores a comment. Should the guard take for a comment what the shell reads as code
    (`(( 1 #x ))` is arithmetic, not a comment), that code would sit in a substitution or after a
    separator: check those parts, not the words right after the #."""
    text = re.sub(r"['\"\\]", " ", comment).replace("`", " ; ")
    for inner in replace_substitutions(text)[1]:
        check_text(inner, state.child())
    m = re.search(r"[;&|()]", text)
    if m:
        check_text(text[m.start():], state.child())


def expand_words(argv, state):
    """Expand variables with the values known before this command (as the shell does), and split
    a word whose expanded value holds spaces, so `S="push origin"; git $S` reads as `git push`."""
    out = []
    for word in argv:
        value = expand_vars(word, state)
        if value != word and re.search(r"\s", value.strip()):
            out.extend(value.split())
        else:
            out.append(value)
    return out


def move_redirects(argv):
    """Move redirections written before the command name (`<x sh`, `>f echo`) after it, and split
    one glued to the name (`bash<<<'git push'`), so the name is the command's own."""
    moved = []
    while argv:
        m = REDIRECT_WORD.match(argv[0])
        if not m:
            break
        take = 1 if m.group(2) else 2
        moved.extend(argv[:take])
        argv = argv[take:]
    if argv:
        m = re.match(r"^([^<>]+)([<>].*)$", argv[0])
        if m:
            argv = [m.group(1), m.group(2)] + argv[1:]
    return argv + moved


def check_argv(argv, state):
    check_deadline()
    argv = move_redirects(unwrap(expand_words(list(argv), state), state))
    if not argv or argv[0].startswith("#"):
        return  # nothing left, or a comment
    if is_dynamic(argv[0]):
        if RISKY.search(dynamic_text(argv)):
            raise Blocked("a command whose name is only known at run time (%s)" % argv[0])
        return
    name = os.path.basename(argv[0])
    if name in ("cd", "pushd"):
        args = [w for w in argv[1:] if w not in ("-P", "-L", "-e", "--")]
        target = args[0] if args else HOME
        if target == "-" or is_dynamic(target):
            state.cwd_known = False  # keep the last known directory, but say it may be wrong
        else:
            state.cwd = resolve(target, state.cwd)
        return
    if name == "popd":
        state.cwd_known = False
        return
    if name == "export":
        for word in argv[1:]:
            if "=" in word:
                key, _, value = word.partition("=")
                state.env[key] = value
        return
    check_writes(argv, name, state)
    if name == "sudo":
        raise Blocked("sudo")
    if name in MAIL_CLIENTS:
        raise Blocked("sending email from the command line (%s)" % name)
    if name == "osascript":
        check_osascript(argv[1:], state)
    for extension in EXTENSIONS:
        if hasattr(extension, "check_command"):
            extension.check_command(GUARD, argv, name, state)

    if name in SHELLS:
        check_shell(argv, state)
    elif name == "eval":
        check_text(" ".join(argv[1:]), state.child())
    elif name in ("source", "."):
        if len(argv) > 1:
            check_source(argv[1], argv, state)
    elif name == "ssh":
        check_ssh(argv[1:], state)
    elif name in LAUNCHERS:
        check_launcher(argv, name, state)
    elif "/" in argv[0]:
        check_script(argv[0], state, via_shell=False)

    if name == "git":
        check_git(argv[1:], state)
    elif name.startswith("git-") and len(name) > 4:
        check_git([name[4:]] + argv[1:], state)  # git-upload-pack, git-lfs, ...
    elif name in MYSQL_CLIENTS:
        check_mysql(name, argv[1:], state)
    elif name == "gh":
        check_gh(argv[1:])
    elif name in ("mvn", "mvnw"):
        check_mvn(argv, state)
    elif name in ("npm", "yarn", "pnpm") and "publish" in argv[1:]:
        raise Blocked("%s publish" % name)
    elif name in ("curl", "wget"):
        check_http(name, argv[1:])


def unwrap(argv, state):
    """Strip variable assignments, shell keywords and wrapper commands, recording the variables.
    The words are already expanded."""
    while argv:
        word = argv[0]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", word):
            key, _, value = word.partition("=")
            state.env[key] = value
            argv = argv[1:]
        elif word in SHELL_KEYWORDS:
            argv = argv[1:]
        elif word == "function":
            argv = argv[2:]
        elif os.path.basename(word) == "env":
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or "=" in argv[0]):
                if "=" in argv[0] and not argv[0].startswith("-"):
                    key, _, value = argv[0].partition("=")
                    state.env[key] = value
                elif argv[0] in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string"):
                    if argv[0] in ("-S", "--split-string") and len(argv) > 1:
                        argv = argv[:1] + argv[1].split() + argv[2:]
                    else:
                        argv = argv[1:]
                argv = argv[1:]
        elif os.path.basename(word) in WRAPPERS:
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or re.match(r"^\d+(\.\d+)?[smhd]?$", argv[0])):
                argv = argv[1:]
        else:
            break
    return argv


def sed_texts(argv, state):
    """Every text that may hold a sed script, with its kind: "script" (each -e value, the content of
    each -f file, each word that is not an option and not an existing file), "input" (an existing
    file: only the protected-file check, so reading web/config/dev.properties is not a write) and "joined" (all those words joined, as a value such as "w $HOME/x" is split in two when
    expanded). Which operand is the script depends on the sed flavour, so all of them count.
    Returns (texts, in_place), in place when sed edits its files (-i, -I, --in-place). A -f script
    the guard cannot read blocks."""
    def script_file(path):
        full = resolve(path, state.cwd)
        content = None if full in RUN["written"] else read_small(full)
        if content is None:
            raise Blocked("sed reading a script the guard cannot read (%s): a file this command "
                          "writes, a substitution or a missing file. Write the script in one "
                          "command and run sed in another" % path)
        return content

    texts, plain, k, options, in_place = [], [], 1, True, False
    while k < len(argv):
        word, nxt = argv[k], (argv[k + 1] if k + 1 < len(argv) else "")
        if not options or not word.startswith("-") or word == "-":
            texts.append((word, "input" if os.path.isfile(resolve(word, state.cwd)) else "script"))
            plain.append(word)
        elif word == "--":
            options = False
        elif word.startswith("--"):
            key, eq, value = word.partition("=")
            if len(key) >= 3 and "--in-place".startswith(key):
                in_place = True
            elif len(key) >= 4 and "--file".startswith(key):
                texts.append((script_file(value if eq else nxt), "script"))
                k += 0 if eq else 1
            elif len(key) >= 4 and "--expression".startswith(key):
                texts.append((value if eq else nxt, "script"))
                k += 0 if eq else 1
            elif eq:
                texts.append((value, "script"))
        else:
            for j, letter in enumerate(word[1:], 1):
                if letter in "iI":
                    in_place = True
                    break  # the rest of the word is the backup suffix
                if letter in "ef":
                    value = word[j + 1:]
                    if not value:
                        value, k = nxt, k + 1
                    texts.append((script_file(value) if letter == "f" else value, "script"))
                    break
        k += 1
    if len(plain) > 1:
        texts.append((" ".join(plain), "joined"))
    return texts, in_place


def sed_targets(argv, state):
    """The files a sed command writes, over-approximated: what follows any w or W up to the end of
    the line (`w file`, `w/path`, `s/a/b/w file`), whole and up to its first space, each with a flag
    telling whether it counts as written (not in an input file name; in joined words, only a w where
    a sed command or s flag can stand, not the one in web/). Returns (targets, in_place)."""
    texts, in_place = sed_texts(argv, state)
    targets = []
    for text, kind in texts:
        for m in re.finditer(r"[wW]", text):
            tail = text[m.end():].split("\n", 1)[0].strip()
            if not tail:
                continue
            recorded = kind == "script" or (kind == "joined" and bool(
                re.match(r"^$|[\s;{}/0-9$gpiIeEmM]$", text[max(0, m.start() - 1):m.start()])))
            first = tail.split()[0]
            if kind != "joined":
                targets.append((tail, recorded))
            if first != tail or kind == "joined":
                # In joined words, what comes after the first one is another operand (an input).
                targets.append((first, recorded))
    return targets, in_place


def is_writer(name):
    return name in WRITERS or bool(re.match(r"^python[0-9.]*$", name))


def note_write(word, state):
    """Record a file the command line writes (RUN["written"])."""
    RUN["written"].add(resolve(word, state.cwd))


def check_target(word, state):
    note_write(word, state)
    if names_protected(word, state):
        raise Blocked("writing to a protected decision-timeout file")


def check_writes(argv, name, state):
    """Block writes to protected files: redirections always, other commands unless they only read.
    Also record what the command line writes (see note_write)."""
    for k, word in enumerate(argv):
        m = re.match(r"^\d*(>>?|>\||<>)(.*)$", word)
        if m:
            target = m.group(2) or (argv[k + 1] if k + 1 < len(argv) else "")
            if target:
                check_target(target, state)
    if name == "tree":
        for value in option_values(argv[1:], ("-o",)):
            check_target(value, state)
        return
    if name in SED_NAMES:
        targets, in_place = sed_targets(argv, state)
        for target, recorded in targets:
            if recorded:
                check_target(target, state)
            elif names_protected(target, state):
                raise Blocked("writing to a protected decision-timeout file")
        if not in_place:
            return
        # In place, sed writes every file it names: the generic check below.
    if name == "dd":
        for word in argv[1:]:
            if word.startswith("of="):
                check_target(word[3:], state)
    if name == "patch":
        RUN["unknown_writes"].append("the files a patch changes")
    if name in READ_ONLY_TOOLS:
        return
    if name == "git":
        index = git_sub_index(argv[1:])
        if index < len(argv) - 1 and argv[1 + index] in GIT_READ_SUBS:
            # Reading subcommands write only where --output says.
            for k, word in enumerate(argv):
                if word.startswith("--output"):
                    target = word.split("=", 1)[1] if "=" in word else \
                        (argv[k + 1] if k + 1 < len(argv) else "")
                    if target:
                        check_target(target, state)
            return
    destructive = name in DESTRUCTIVE or (name == "find" and any(
        w in ("-delete", "-exec", "-execdir", "-ok", "-okdir") for w in argv))
    writer = is_writer(name)
    # Any other program may write the files it names (curl -o, find -exec, a build tool, ...):
    # RUN["named"] keeps them for the project extensions, unless the program only reads them (find
    # without -exec, an input redirection) or the guard checks it apart (git, Maven).
    may_write = not writer and name not in ("git", "mvn", "mvnw") and \
        (name != "find" or destructive) and ("/" in argv[0] or shutil.which(name) is not None)
    for k, word in enumerate(argv[1:], 1):
        candidate = word.split("=", 1)[1] if word.startswith("-") and "=" in word else word
        if candidate.startswith("-") or not candidate:
            continue
        if writer:
            if name not in METADATA_WRITERS:  # chmod +x x.sh leaves what x.sh says unchanged
                note_write(candidate, state)
        elif may_write and not re.match(r"^\d*<", candidate) \
                and not re.match(r"^\d*<$", argv[k - 1]):
            RUN["named"].add(resolve(candidate, state.cwd))  # (an input redirection only reads)
        if names_protected(candidate, state, ancestors=destructive):
            raise Blocked("changing the night guard, its settings, a project extension, a Claude "
                          "settings file, the launcher, the status line or the decision-timeout "
                          "skill")


# ---------- shells, scripts and pipes ----------

def redirected_input(argv):
    """The standard input a command's own redirection gives it: ('here', text), ('file', path),
    ('heredoc', None) or None."""
    for k, word in enumerate(argv[1:], 1):
        nxt = argv[k + 1] if k + 1 < len(argv) else ""
        if word.startswith("<<<"):
            return ("here", word[3:] or nxt)
        if word.startswith("<<"):
            return ("heredoc", None)
        m = re.match(r"^0?<(.*)$", word)
        if m and (m.group(1) or nxt):
            return ("file", m.group(1) or nxt)
    return None


def producer_text(cmds, state):
    """What the earlier commands of a pipeline print, when the guard can know it: the text of
    echo/printf, the files cat (or a filter that only selects lines) reads. None otherwise."""
    parts = []
    for argv in cmds:
        argv = unwrap(expand_words(list(argv), state), state.child())
        if not argv:
            continue
        name = os.path.basename(argv[0])
        if name in ("echo", "printf"):
            words = [w for w in argv[1:] if not re.match(r"^-[neE]+$", w)]
            parts.append(" ".join(words).replace("\\n", "\n"))
        elif name in SELECTING_FILTERS:
            files = [w for w in argv[1:] if not w.startswith("-")]
            if name in ("grep", "egrep", "fgrep", "rg") and not any(
                    w.startswith(("-e", "-f", "--regexp", "--file")) for w in argv[1:]):
                files = files[1:]  # the first word is the pattern
            for word in files:
                # A file that does not exist yet (or a value the guard took for one) may hold
                # anything by the time the command runs.
                content = read_small(resolve(word, state.cwd))
                if content is None:
                    return None
                parts.append(content)
        else:
            return None
    return "\n".join(parts)


def unread_inputs(cmds, state):
    """A file these commands pass on that this command line writes, or that cat reads and that does
    not exist yet: the guard cannot know what it will hold. (Other filters take values such as
    `head -n 5`, so only cat's missing operands are surely files; tee writes its files.)"""
    for argv in cmds:
        argv = unwrap(expand_words(list(argv), state), state.child())
        name = os.path.basename(argv[0]) if argv else ""
        if name not in SELECTING_FILTERS or name == "tee":
            continue
        for word in argv[1:]:
            if word.startswith("-") or is_dynamic(word):
                continue
            path = resolve(word, state.cwd)
            if path in RUN["written"] or (name == "cat" and not os.path.exists(path)):
                return word
    return None


def unreadable_script(word, state):
    """Why the guard cannot read the script a shell would run, or None. A script the same command
    line writes, or one that does not exist yet, is only known when it runs."""
    if is_dynamic(word):
        return None  # only known at run time: the RISKY test of the caller applies
    path = resolve(word, state.cwd)
    if path in RUN["written"]:
        return "a script this same command writes (%s)" % word
    if not os.path.exists(path):
        return "a script that does not exist yet (%s)" % word
    return None


def check_produced(cmds, state, what):
    """A shell will run, as commands, what these commands print."""
    missing = unread_inputs(cmds, state)
    if missing:
        raise Blocked("%s reading %s, which does not exist yet or this command writes: write it in "
                      "one command and run it in another, so the guard can read it" % (what, missing))
    text = producer_text(cmds, state)
    if text is not None:
        check_text(text, state.child())
        return
    shown = dynamic_text([" ".join(argv) for argv in cmds])
    if RISKY.search(shown):
        raise Blocked("%s running commands printed by `%s`, which the guard cannot read"
                      % (what, " ".join(" ".join(argv) for argv in cmds)[:80]))


def check_stdin(argv, state, what):
    """A shell (or `source /dev/stdin`) reading its commands from standard input."""
    redirect = redirected_input(argv)
    if redirect:
        kind, value = redirect
        if kind == "here":
            check_text(value, state.child())
        elif kind == "file":
            check_source(value, argv, state)
        return  # a heredoc body was checked with the text
    if state.upstream:
        check_produced(state.upstream, state, what)


def check_source(word, argv, state):
    """A script given to a shell or to `source`: a file, a process substitution <(...), or
    standard input."""
    m = PLACEHOLDER.fullmatch(word)
    if m:
        body = SUBST_BODIES[int(m.group(1))] if int(m.group(1)) < len(SUBST_BODIES) else ""
        check_produced(commands_of(body), state, "a shell")
    elif word in ("/dev/stdin", "-", "/dev/fd/0"):
        check_stdin(argv, state, "a shell")
    else:
        check_script(word, state, via_shell=True)


def check_shell(argv, state):
    k = 1
    while k < len(argv):
        word = argv[k]
        if word.startswith("<"):
            break  # a redirection: the shell reads its commands from standard input
        m = re.match(r"^\d*(>>?|>\|)(.*)$", word)
        if m:
            k += 1 if m.group(2) else 2  # an output redirection, not a script
            continue
        if re.match(r"^-[a-zA-Z]+$", word) and "n" in word:
            return  # -n (noexec): the shell only reads the commands, it runs none
        if word == "-c" or (re.match(r"^-[a-zA-Z]+$", word) and "c" in word):
            # Every remaining word: `bash -c $C` with C="git push" runs git push.
            rest = [w for w in argv[k + 1:] if not re.match(r"^\d*(>>?|>\||<)", w)]
            if rest:
                check_text(" ".join(rest), state.child())
            return
        if word in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            k += 2
            continue
        if re.match(r"^-[a-zA-Z]*s[a-zA-Z]*$", word):
            break  # -s: commands from standard input, the remaining words are arguments
        if not word.startswith("-") and not word.startswith("+"):
            check_source(word, argv, state)
            return
        k += 1
    check_stdin(argv, state, "a shell")


def check_script(path, state, via_shell):
    """Check a shell script's content as commands (small text files only). Run by a shell
    (`sh x`, `source x`, `sh < x`) the file is read as shell whatever its first line says."""
    reason = unreadable_script(path, state)
    if reason:
        raise Blocked("running %s: write it in one command and run it in another, so the guard can "
                      "read it first" % reason)
    full = resolve(path, state.cwd)
    content = read_small(full)
    if content is None:
        return
    first = content.split("\n", 1)[0]
    if "\0" in content or (not via_shell and first.startswith("#!")
                           and not re.search(r"\b(sh|bash|zsh|dash|ksh)\b", first)):
        return  # binary, or not a shell script (python, node, ...): out of the guard's reach
    inner = state.child()
    inner.cwd = os.path.dirname(full)
    check_text(content, inner)


def check_launcher(argv, name, state):
    """xargs, find -exec, watch, docker exec, ...: check the command they launch. For xargs and
    parallel, the words they read from standard input become arguments of that command."""
    for k, word in enumerate(argv[1:], 1):
        if os.path.basename(word) in WATCHED:
            launched = argv[k:]
            if name in ("xargs", "parallel"):
                launched = [w for w in launched if not re.match(r"^:{3,4}\+?$", w)]
                words = launched_input(argv, state)
                if words is None:
                    check_unknown_input(launched)
                else:
                    launched = launched + words
            check_argv(launched, state.child())
            break
    if name == "watch":
        k = 1
        while k < len(argv) and argv[k].startswith("-"):
            k += 2 if argv[k] in ("-n", "--interval", "-q", "--equexit") else 1
        check_text(" ".join(argv[k:]), state.child())


def launched_input(argv, state):
    redirect = redirected_input(argv)
    if redirect and redirect[0] == "here":
        return redirect[1].split()
    if redirect and redirect[0] == "file":
        content = read_small(resolve(redirect[1], state.cwd))
        return content.split() if content is not None else None
    if state.upstream:
        text = producer_text(state.upstream, state)
        return text.split() if text is not None else None
    return []


def check_unknown_input(launched):
    name = os.path.basename(launched[0])
    if name == "git":
        index = git_sub_index(launched[1:])
        if index < len(launched) - 1 and launched[1 + index] in XARGS_SAFE_GIT:
            return
    if name in SHELLS and any(w == "-c" or (re.match(r"^-[a-zA-Z]+$", w) and "c" in w)
                              for w in launched[1:]):
        return  # the code is given; the input only becomes its arguments
    raise Blocked("%s with arguments read from a pipe the guard cannot read" % name)


# ---------- ssh ----------

SSH_FLAGS_WITH_VALUE = {"-b", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L", "-l", "-m",
                        "-O", "-o", "-p", "-Q", "-R", "-S", "-W", "-w", "-B", "-P"}


def check_ssh(args, state):
    """ssh itself is allowed. Checked: the remote command (like a local one), commands ssh runs
    locally (ProxyCommand, LocalCommand), and port forwarding. OpenSSH reads options both before
    and after the destination, up to the first word of the remote command."""
    forwards, target, i = [], None, 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            if target is None and i < len(args):
                target, i = args[i], i + 1
            break
        if a.startswith("-") and len(a) > 1:
            consumed_next = False
            for j, letter in enumerate(a[1:], 1):
                if "-" + letter in SSH_FLAGS_WITH_VALUE:
                    value = a[j + 1:] or (args[i + 1] if i + 1 < len(args) else "")
                    consumed_next = not a[j + 1:]
                    if letter == "o":
                        forwards.extend(ssh_option(value, state))
                    elif letter in "LRDW":
                        forwards.append((letter, value))
                    break
            i += 2 if consumed_next else 1
            continue
        if target is None:
            target, i = a, i + 1
            continue
        break
    target_host = re.sub(r":\d+$", "", (target or "").split("@")[-1]).strip("[]").lower()
    for kind, spec in forwards:
        check_forward(kind, spec, target_host)
    remote = args[i:]
    if remote:
        check_text(" ".join(remote), state.child())


def ssh_option(option, state):
    """An -o option: returns the forwards it asks for; checks the local commands it runs."""
    key, _, value = option.replace("=", " ", 1).partition(" ")
    key, value = key.strip().lower(), value.strip().strip("\"'")
    if key in ("proxycommand", "localcommand"):
        check_text(value, state.child())
    if key == "localforward":
        return [("L", value)]
    if key == "remoteforward":
        return [("R", value)]
    if key == "dynamicforward":
        return [("D", value)]
    return []


def is_loopback(host):
    """localhost, ::1 or a dotted 127.x.y.z address; a DNS name starting with 127. is not."""
    host = (host or "").strip().strip("[]").lower()
    if host.startswith("::ffff:"):
        host = host[len("::ffff:"):]
    return host in LOCAL_HOSTS or bool(LOOPBACK_V4.match(host))


def is_local_or_allowed(host):
    host = (host or "").strip().strip("[]").lower()
    return is_loopback(host) or host in allowed_hosts()


def check_forward(kind, spec, target_host):
    if kind in ("R", "D"):
        raise Blocked("ssh -%s port forwarding (it opens this Mac to another host or routes traffic "
                      "through one). Ask the user first" % kind)
    parts = spec.replace(" ", ":").split(":")
    host = parts[-2].strip("[]").lower() if len(parts) >= 2 else ""
    # The forwarded host is resolved on the ssh server: "localhost" there is the server itself.
    reached = target_host if is_loopback(host) else host
    if not is_local_or_allowed(reached):
        raise Blocked("ssh tunnel reaching '%s', a host that is not local. Ask the user first; if "
                      "they approve, add the host to %s and log the approval"
                      % (reached, ALLOWED_HOSTS_FILE))


def check_osascript(args, state):
    text = " ".join(args)
    for word in args:
        full = resolve(word, state.cwd)
        if not word.startswith("-") and os.path.isfile(full) and os.path.getsize(full) < 512 * 1024:
            with open(full, "rb") as handle:
                text += " " + handle.read().decode("utf-8", "ignore")
    if MESSAGING_APPS.search(text):
        raise Blocked("osascript driving a messaging app (Mail, Messages, Outlook, Slack, Teams)")


# ---------- git ----------

def opt_in(rest, shorts="", longs=()):
    """An option among `rest`: one of the short letters, alone or bundled (-rf), or one of the long
    options, whole or abbreviated (git accepts any unambiguous prefix: --amen is --amend)."""
    for r in rest:
        if r == "--":
            return False
        if r.startswith("--"):
            name = r.split("=", 1)[0]
            if any(name == l or (len(name) >= 3 and l.startswith(name)) for l in longs):
                return True
        elif shorts and re.match(r"^-[A-Za-z0-9]+$", r) and set(r[1:]) & set(shorts):
            return True
    return False


def option_values(rest, shorts=(), longs=()):
    """Values of options that take one: -xVALUE, -x VALUE, --long=VALUE, --long VALUE."""
    values, k = [], 0
    while k < len(rest):
        r = rest[k]
        key = r.split("=", 1)[0]
        if r in shorts or r in longs:
            if k + 1 < len(rest):
                values.append(rest[k + 1])
            k += 2
            continue
        if key in longs and "=" in r:
            values.append(r.split("=", 1)[1])
        elif any(r.startswith(s) and len(r) > len(s) for s in shorts):
            values.append(r[2:])
        k += 1
    return values


def git_positionals(rest, value_opts=()):
    out, k = [], 0
    while k < len(rest):
        r = rest[k]
        if r == "--":
            return out + rest[k + 1:]
        if r in value_opts:
            k += 2
            continue
        if not r.startswith("-"):
            out.append(r)
        k += 1
    return out


def git_sub_index(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_GLOBAL_WITH_VALUE else 1
    return i


def check_git(args, state):
    cwd, aliases, context, i = state.cwd, {}, [], 0
    while i < len(args) and args[i].startswith("-"):
        flag = args[i]
        key = flag.split("=", 1)[0]
        takes_next = flag in GIT_GLOBAL_WITH_VALUE
        value = args[i + 1] if takes_next and i + 1 < len(args) else flag.partition("=")[2]
        if key == "--exec-path" and value:
            raise Blocked("git --exec-path=<dir> (git would run its commands from another place)")
        if key in ("-c", "--config-env") and is_dynamic(value):
            raise Blocked("git configuration only known at run time")
        if flag == "-C" and takes_next:
            cwd = resolve(value, cwd)
        if flag == "-c" and value.startswith("alias."):
            name, _, body = value.partition("=")
            aliases[name[len("alias."):].lower()] = body
        if key in GIT_CONTEXT_OPTIONS:
            context.extend(args[i:i + 2] if takes_next else [flag])
        i += 2 if takes_next else 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1:]
    if is_dynamic(sub):
        raise Blocked("git with a subcommand only known at run time (%s)" % sub)
    if state.env.get("GIT_EXEC_PATH"):
        raise Blocked("git with GIT_EXEC_PATH (git would run its commands from another place)")
    env = dict(os.environ)
    env.update({k: v for k, v in state.env.items() if k != "PATH"})
    base = [GIT, "-C", state.cwd] + context
    for name in GIT_COMMAND_ENV:
        if name in state.env:
            if PLACEHOLDER.search(state.env[name]):
                raise Blocked("git with %s only known at run time" % name)
            check_text(state.env[name].lstrip("!"), state.child())
    config = git_config(base, env)
    if not state.in_git_context:
        # A git call inside a hook or a configured command does not scan them again.
        context_state = state.child()
        context_state.in_git_context = True
        for key, value in config:
            if value and GIT_COMMAND_CONFIG.match(key):
                if PLACEHOLDER.search(value):
                    raise Blocked("git configured (%s) to run a command only known at run time"
                                  % key)
                check_text(value.lstrip("!"), context_state.child())
        check_git_hooks(base, cwd, dict(config), env, context_state, sub)

    alias = aliases.get(sub.lower()) or dict(config).get("alias." + sub.lower())
    if alias:
        inner = state.child()
        inner.cwd = cwd
        if alias.startswith("!"):
            check_text(alias[1:] + " " + " ".join(rest), inner)
        else:
            expanded = shlex.split(alias)
            if expanded and expanded[0] != sub:
                check_git(expanded + rest, inner)
        return
    if sub in GIT_ALWAYS_BLOCKED:
        raise Blocked("git %s" % sub)
    check_git_sub(sub, rest, state, base, env, cwd)


def check_git_sub(sub, rest, state, base, env, cwd):
    if sub == "restore":
        if not (opt_in(rest, "S", ("--staged",)) and not opt_in(rest, "W", ("--worktree",))):
            raise Blocked("git restore of the working tree (it discards uncommitted work; "
                          "`git restore --staged <file>` only unstages and is allowed)")
    if sub == "reflog" and rest and rest[0] in ("expire", "delete"):
        raise Blocked("git reflog %s (it destroys the recovery history)" % rest[0])
    if sub == "gc" and opt_in(rest, "", ("--prune",)):
        raise Blocked("git gc --prune (it deletes unreachable commits that could still be recovered)")
    if sub in ("commit", "commit-tree"):
        if opt_in(rest, "", ("--amend",)):
            raise Blocked("git commit --amend")
        if not COMMITS_AUTHORIZED:
            raise Blocked("git commit (local commits are not authorized tonight; prepare the "
                          "message in the log instead)")
        if not state.cwd_known and cwd == state.cwd:
            raise Blocked("git commit after changing to a directory only known at run time")
        code, out = run_quiet(base + ["rev-parse", "--abbrev-ref", "HEAD"], env=env)
        branch = out.strip() if code == 0 else None
        if branch is None or branch in PROTECTED_BRANCHES:
            raise Blocked("git commit on %s" % (branch or "an unknown branch"))
    if sub == "branch" and opt_in(rest, GIT_BRANCH_SHORTS, GIT_BRANCH_LONGS):
        raise Blocked("git branch %s (deleting, renaming, copying or forcing branches; creating "
                      "one is allowed)" % " ".join(r for r in rest if r.startswith("-")))
    if sub == "tag" and rest:
        listing = opt_in(rest, "lv", ("--list", "--verify", "--contains", "--no-contains",
                                      "--merged", "--no-merged", "--points-at", "--sort",
                                      "--format", "--column")) or \
            any(re.match(r"^-n\d*$", r) for r in rest)
        changing = opt_in(rest, "dfasmFue", ("--delete", "--force", "--annotate", "--sign",
                                             "--message", "--file", "--local-user", "--edit",
                                             "--create-reflog", "--trailer", "--cleanup"))
        if not listing or changing:
            raise Blocked("git tag (creating or deleting tags; listing them is allowed)")
    if sub == "stash" and not (rest and rest[0] in {"list", "show"}):
        raise Blocked("git stash (use `git worktree add` to compare against a clean checkout)")
    if sub == "remote" and rest and rest[0] not in {"-v", "--verbose", "show", "get-url"}:
        raise Blocked("git remote %s" % rest[0])
    if sub == "worktree" and rest:
        if rest[0] == "remove" and opt_in(rest[1:], "f", ("--force",)):
            raise Blocked("git worktree remove --force (it discards the worktree's uncommitted "
                          "work)")
        if rest[0] == "add" and opt_in(rest[1:], "B", ()):
            raise Blocked("git worktree add -B (it resets an existing branch; -b creates a new one)")
    if sub == "config":
        check_git_config_write(rest)
    if sub in ("fetch", "ls-remote", "clone", "archive"):
        for value in option_values(rest, ("-u",) if sub == "clone" else (),
                                   ("--upload-pack", "--exec")):
            check_text(value, state.child())
    if sub == "fetch":
        for spec in git_positionals(rest, GIT_FETCH_VALUE_OPTS)[1:]:
            destination = spec.rsplit(":", 1)[1] if ":" in spec else ""
            if not destination or destination.startswith(("refs/remotes/", "refs/tags/")):
                continue
            # Fetching into a new local branch creates it; into an existing one moves it.
            ref = destination if destination.startswith("refs/") else "refs/heads/" + destination
            code, _ = (2, "") if is_dynamic(ref) else \
                run_quiet(base + ["show-ref", "--verify", "--quiet", ref], env=env)
            if code != 1:
                raise Blocked("git fetch into the existing local branch '%s' (it moves or overwrites "
                              "it; fetching into a new branch is allowed)" % destination)
    if sub in GIT_TREE_WRITERS and not opt_in(rest, "", ("--check", "--stat", "--numstat",
                                                         "--summary", "--cached", "--staged")):
        RUN["unknown_writes"].append("the files git %s changes" % sub)
    if sub == "svn" and rest and rest[0] in ("dcommit", "set-tree", "commit-diff", "branch", "tag"):
        raise Blocked("git svn %s (it writes to the Subversion server)" % rest[0])
    if sub == "subtree" and not (rest and rest[0] == "split" and not opt_in(
            rest, "b", ("--branch", "--rejoin"))):
        raise Blocked("git subtree %s (it pushes, or creates commits on the current branch)"
                      % (rest[0] if rest else ""))
    if sub == "lfs" and rest and (rest[0] in ("push", "pre-push") or (
            rest[0] == "migrate" and not (len(rest) > 1 and rest[1] == "info"))):
        raise Blocked("git lfs %s (it uploads, or rewrites history)" % rest[0])
    if sub == "checkout-index" and opt_in(rest, "f", ("--force",)):
        raise Blocked("git checkout-index --force (it overwrites working tree files)")
    if sub == "rm" and opt_in(rest, "f", ("--force",)) and not opt_in(rest, "", ("--cached",)):
        raise Blocked("git rm --force (it deletes files with uncommitted changes)")
    if sub == "apply" and opt_in(rest, "R", ("--reverse",)) and not opt_in(
            rest, "", ("--check", "--stat", "--numstat", "--summary", "--cached")):
        raise Blocked("git apply --reverse (it can discard uncommitted work)")
    if sub == "symbolic-ref" and (len(git_positionals(rest, ("-m",))) >= 2
                                  or opt_in(rest, "d", ("--delete",))):
        raise Blocked("git symbolic-ref (it changes which branch HEAD is on)")
    if sub == "bisect" and not (rest and rest[0] in ("log", "view", "visualize", "terms", "help")):
        raise Blocked("git bisect (it checks out other commits)")
    if sub == "submodule":
        words = git_positionals(rest)
        if "deinit" in words or opt_in(rest, "f", ("--force",)):
            raise Blocked("git submodule deinit / --force (it discards submodule work)")
        if words and words[0] == "foreach":
            inner = [w for w in rest[rest.index("foreach") + 1:] if w not in ("--recursive", "-q",
                                                                              "--quiet")]
            check_text(" ".join(inner), state.child())
    if sub == "grep":
        for value in option_values(rest, ("-O",), ("--open-files-in-pager",)):
            check_text(value, state.child())
    if sub in ("difftool", "mergetool"):
        for value in option_values(rest, ("-x",), ("--extcmd",)):
            check_text(value, state.child())


def check_git_config_write(rest):
    reads = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "-l", "--list",
             "--show-origin", "--show-scope", "--name-only", "--null", "-z"}
    words = [r for r in rest if not r.startswith("-")]
    if words and words[0] in ("get", "list"):
        return
    if (words and words[0] in ("set", "unset", "rename-section", "remove-section", "edit")) or \
            opt_in(rest, "e", ("--unset", "--unset-all", "--add", "--replace-all",
                               "--rename-section", "--remove-section", "--edit")) or \
            (len(words) >= 2 and not any(r in reads for r in rest)):
        raise Blocked("git config (changing configuration)")


def git_config(base, env):
    """Every configuration entry git would use for this command, aliases and `-c` included."""
    code, out = run_quiet(base + ["config", "--list", "-z"], env=env)
    pairs = []
    if code == 0:
        for entry in out.split("\0"):
            if entry:
                key, _, value = entry.partition("\n")
                pairs.append((key.lower(), value))
    return pairs


def check_git_hooks(base, cwd, config, env, state, sub):
    """Git runs the repository's hooks on commit, on ref updates and on index writes: the hooks
    this subcommand can run are checked like any other commands. One of them the guard cannot
    read (not a shell script) blocks the subcommand."""
    code, out = run_quiet(base + ["rev-parse", "--path-format=absolute", "--git-common-dir",
                                  "--show-toplevel"], env=env)
    lines = [l.strip() for l in out.split("\n") if l.strip()]
    if not lines:
        return  # not a repository: git itself will fail
    top = lines[1] if len(lines) > 1 else cwd
    hooks = config.get("core.hookspath")
    hooks = os.path.join(top, os.path.expanduser(hooks)) if hooks else os.path.join(lines[0], "hooks")
    for name in sorted(GIT_HOOKS_ALWAYS | GIT_HOOKS_BY_SUB.get(sub, set())):
        path = os.path.join(hooks, name)
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            continue
        content = read_small(path)
        first = (content or "").split("\n", 1)[0]
        if content is None or "\0" in content or (
                first.startswith("#!") and not re.search(r"\b(sh|bash|zsh|dash|ksh)\b", first)):
            raise Blocked("git %s would run the hook %s, which the guard cannot read (not a shell "
                          "script)" % (sub, name))
        inner = state.child()
        inner.cwd = top
        check_text(content, inner)


def run_quiet(cmd, env=None):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=SUBPROCESS_TIMEOUT,
                             env=env)
        return out.returncode, out.stdout
    except Exception:
        return -1, ""


# ---------- MySQL ----------

def check_mysql(name, args, state):
    host, sources = None, []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-h", "--host") and i + 1 < len(args):
            host = args[i + 1]
            i += 1
        elif a.startswith("--host="):
            host = a.split("=", 1)[1]
        elif re.match(r"^-h.", a):
            host = a[2:]
        elif a.startswith("--login-path="):
            sources.append(("login-path", a.split("=", 1)[1]))
        elif a.startswith("--defaults-file=") or a.startswith("--defaults-extra-file="):
            sources.append(("file", resolve(a.split("=", 1)[1], state.cwd)))
        elif a.startswith("--uri=") or a.startswith("mysql://") or a.startswith("mysqlx://") or \
                (name == "mysqlsh" and "@" in a and not a.startswith("-")):
            m = re.search(r"@\[?([^\]:/\s?]+)", a.split("=", 1)[-1])
            if m:
                host = m.group(1)
        i += 1
    if host is None:
        host = state.env.get("MYSQL_HOST", os.environ.get("MYSQL_HOST"))
    if host is None:
        for kind, value in sources:
            found = host_from_login_path(value) if kind == "login-path" else host_from_file(value)
            if found is False:
                raise Blocked("MySQL %s %s (its host cannot be verified)" % (kind, value))
            if found:
                host = found
    if host is None:
        for path in ("~/.my.cnf", "/etc/my.cnf", "/etc/mysql/my.cnf", "/usr/local/etc/my.cnf",
                     "/usr/local/mysql/etc/my.cnf", "/opt/homebrew/etc/my.cnf"):
            found = host_from_file(os.path.expanduser(path))
            if found:
                host = found
                break
    if host is None and os.path.exists(os.path.join(HOME, ".mylogin.cnf")):
        for group in ("client", "mysql"):
            found = host_from_login_path(group)
            if found:
                host = found
                break
    if host is not None and is_dynamic(host):
        raise Blocked("MySQL host only known at run time (%s)" % host)
    host = (host or "").strip().strip("'\"[]").lower()
    if is_local_or_allowed(host):
        return
    raise Blocked("non-local MySQL connection to '%s'. Ask the user first; if they approve, add "
                  "the host to %s and log the approval" % (host, ALLOWED_HOSTS_FILE))


def host_from_file(path):
    """Host from the [client]/[mysql]/[mysqldump] groups of an option file; None if absent."""
    if not os.path.isfile(path):
        return None
    try:
        group, host = None, None
        for line in open(path, errors="replace"):
            line = line.strip()
            if line.startswith("["):
                group = line.strip("[]").strip().lower()
            elif group in {"client", "mysql", "mysqldump", "mysqladmin"}:
                m = re.match(r"host\s*=\s*(.+)$", line)
                if m:
                    host = m.group(1).strip()
        return host
    except Exception:
        return False


def host_from_login_path(name):
    code, out = run_quiet(["mysql_config_editor", "print", "--login-path=" + name])
    if code < 0:
        return False
    m = re.search(r"^host\s*=\s*\"?([^\"\n]+)\"?", out, re.M)
    return m.group(1).strip() if m else ("" if code == 0 and out else False)


def allowed_hosts():
    try:
        return {l.strip().lower() for l in open(ALLOWED_HOSTS_FILE)
                if l.strip() and not l.lstrip().startswith("#")}
    except OSError:
        return set()


# ---------- Maven, gh, HTTP ----------

def mvn_goals(args):
    goals, k = [], 0
    while k < len(args):
        a = args[k]
        if a in MVN_VALUE_OPTS:
            k += 2
            continue
        if not a.startswith("-"):
            goals.append(a)
        k += 1
    return goals


def mvn_goal_blocked(goal):
    parts = goal.split(":")
    if len(parts) == 1:
        return goal in ("deploy", "site-deploy")
    plugin = parts[0] if len(parts) == 2 else parts[1]
    action = parts[-1].split("@", 1)[0]  # goal@execution-id
    if MVN_PUBLISHING_PLUGIN.search(plugin) or MVN_PUBLISHING_GOAL.match(action):
        return True
    return "cargo" in plugin.lower() and bool(re.match(r"^(deploy|redeploy|undeploy|deployer-)",
                                                        action))


def check_mvn(argv, state):
    for goal in mvn_goals(argv[1:]):
        if mvn_goal_blocked(goal):
            raise Blocked("mvn %s (deploying, publishing, releasing, SCM or Flyway)" % goal)


def check_gh(args):
    words, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in ("-R", "--repo", "--hostname"):
            skip = True
        elif not a.startswith("-"):
            words.append(a)
    if not words:
        return
    if words[0] == "api":
        method = None
        for k, a in enumerate(args):
            if a in ("-X", "--method") and k + 1 < len(args):
                method = args[k + 1].upper()
            elif a.startswith("--method="):
                method = a.split("=", 1)[1].upper()
            elif re.match(r"^-X\w+$", a):
                method = a[2:].upper()
            elif a in ("-f", "-F", "--field", "--raw-field", "--input"):
                method = method or "POST"
        if method and method != "GET":
            raise Blocked("gh api %s" % method)
        return
    pair = (words[0], words[1] if len(words) > 1 else None)
    if pair in GH_READ_ONLY or (words[0], None) in GH_READ_ONLY or pair[1] in GH_READ_VERBS:
        return
    raise Blocked("gh %s" % " ".join(w for w in pair if w))


def check_http(name, args):
    """Block writes (POST/PUT/PATCH/DELETE, uploads, form data) to hosts that are not local, or to
    hosts only known at run time. Short options may be bundled (`-sd x`, `-sXPOST`)."""
    value_opts = CURL_VALUE_OPTS if name == "curl" else WGET_VALUE_OPTS
    write_opts = CURL_WRITE_OPTS if name == "curl" else WGET_WRITE_OPTS
    short_value = CURL_SHORT_VALUE if name == "curl" else WGET_SHORT_VALUE
    short_write = CURL_SHORT_WRITE if name == "curl" else set()
    data, method, get_mode, urls, unknown, upload_short, k = False, None, False, [], False, False, 0
    while k < len(args):
        a = args[k]
        key = a.split("=", 1)[0]
        if a.startswith("--"):
            if key in ("--request", "--method"):
                value = a.split("=", 1)[1] if "=" in a else (args[k + 1] if k + 1 < len(args) else "")
                method = value.upper()
                k += 0 if "=" in a else 1
            elif key == "--get":
                get_mode = True
            elif key in write_opts:
                data = True
                k += 0 if "=" in a else 1
            elif key == "--url":
                value = a.split("=", 1)[1] if "=" in a else (args[k + 1] if k + 1 < len(args) else "")
                urls.append(value)
                k += 0 if "=" in a else 1
            elif a in value_opts:
                k += 1
        elif a.startswith("-") and len(a) > 1:
            for j, letter in enumerate(a[1:], 1):
                if letter == "G" and name == "curl":
                    get_mode = True
                if letter in short_write:
                    data = True
                    upload_short = upload_short or letter == "T"
                if letter in short_value or letter in short_write:
                    value = a[j + 1:]
                    if not value and k + 1 < len(args):
                        k += 1
                        value = args[k]
                    if letter == "X":
                        method = value.upper()
                    break
        elif is_dynamic(a):
            unknown = True
        elif re.match(r"^[a-z]+://", a) or HOSTLIKE.match(a):
            urls.append(a)
        k += 1
    upload = name == "curl" and any(a.startswith("--upload-file") for a in args)
    writes = (data and not get_mode) or upload or upload_short or (
        method is not None and method not in ("GET", "HEAD", "OPTIONS"))
    if not writes:
        return
    if unknown or not urls:
        raise Blocked("%s sending data to a host only known at run time" % name)
    for url in urls:
        if is_dynamic(url):
            raise Blocked("%s sending data to a host only known at run time" % name)
        host = re.sub(r"^[a-z]+://", "", url).split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        host = host.split("@")[-1]
        host = re.sub(r":\d+$", "", host).strip("[]").lower()
        if not is_loopback(host):
            raise Blocked("%s sending data to %s (outgoing write)" % (name, host))


# ---------- project extensions ----------

def load_extensions():
    """Load every project extension (see the module docstring) and add its RISKY_WORDS."""
    global RISKY
    sys.dont_write_bytecode = True  # leave no __pycache__ in the protected folder
    words = []
    for path in sorted(glob.glob(os.path.join(PROJECTS_DIR, "*.py"))):
        name = os.path.basename(path)
        if name.startswith(("_", ".")):
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                "night_project_" + re.sub(r"\W", "_", name[:-3]), path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            words.extend(getattr(module, "RISKY_WORDS", ()))
        except Exception as error:
            raise RuntimeError("%s: %s: %s" % (name, type(error).__name__, error))
        EXTENSIONS.append(module)
    if words:
        RISKY = re.compile("%s|%s" % (RISKY.pattern, "|".join("(?:%s)" % w for w in words)), re.I)


def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if payload.get("tool_name") not in ("Bash", "Monitor"):
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not command:
        return 0  # a Monitor on a WebSocket only receives
    cwd = payload.get("cwd") or os.getcwd()
    try:
        load_extensions()
    except Exception as error:
        sys.stderr.write("night-guard blocked: a project extension in %s failed to load (%s), so "
                         "every command is blocked. This is a decision-timeout hard limit: ask the "
                         "user to fix it and log it as HELD.\n" % (PROJECTS_DIR, error))
        return 2
    reset_run()
    RUN["command"] = command
    try:
        if len(command) > 200000:
            raise Blocked("a command too long to verify in time: split it into smaller commands")
        check_text(command, State(cwd))
        for extension in EXTENSIONS:
            if hasattr(extension, "finish"):
                extension.finish(GUARD)
    except Blocked as reason:
        sys.stderr.write("night-guard blocked: %s. This is a decision-timeout hard limit: do not "
                         "retry it another way; ask the user and log it as HELD.\n" % reason)
        return 2
    except Exception as error:
        if RISKY.search(command):
            sys.stderr.write("night-guard could not verify this command (%s) and it touches git, "
                             "gh, MySQL, email, HTTP writes, Maven, sudo or protected files, so it "
                             "is blocked. Simplify it, or ask the user and log it as HELD.\n"
                             % type(error).__name__)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
