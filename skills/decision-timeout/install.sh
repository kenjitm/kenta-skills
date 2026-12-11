#!/usr/bin/env bash
# Install or update the runtime pieces of the decision-timeout skill.
#   ./install.sh               install or update (a changed file is backed up first)
#   ./install.sh --dry-run     say what would change and change nothing
#   ./install.sh --statusline  also route the Claude Code status line through the usage wrapper
# Run it in a normal session, never in a night one: the night guard protects every file it writes.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
dt="$HOME/.claude/decision-timeout"
bin="$HOME/.local/bin"
skill="$HOME/.claude/skills/decision-timeout"
python=/usr/bin/python3
dry=""
statusline=""

for arg in "$@"; do
  case "$arg" in
    --dry-run) dry=yes ;;
    --statusline) statusline=yes ;;
    -h|--help) sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install.sh: unknown argument '$arg' (see install.sh --help)" >&2; exit 2 ;;
  esac
done

[ -x "$python" ] || { echo "install.sh: $python is missing (the night hook runs it)" >&2; exit 2; }
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || {
  echo "install.sh: the night guard needs Python 3.9 or newer at $python" >&2; exit 2; }
command -v git >/dev/null || { echo "install.sh: git is missing" >&2; exit 2; }

backup="$dt/backup-$(date +%Y%m%d-%H%M%S)"
changed=0

save() {  # back up an existing file before it changes
  [ -e "$1" ] || return 0
  mkdir -p "$backup"
  cp -p "$1" "$backup/$(basename "$1")"
}

put() {  # put <source> <destination> <mode>
  if [ -e "$2" ] && cmp -s "$1" "$2"; then
    echo "unchanged  $2"
    return 0
  fi
  if [ -e "$2" ]; then echo "update     $2"; else echo "create     $2"; fi
  changed=$((changed + 1))
  [ -n "$dry" ] && return 0
  save "$2"
  mkdir -p "$(dirname "$2")"
  cp "$1" "$2.tmp.$$"
  chmod "$3" "$2.tmp.$$"
  mv "$2.tmp.$$" "$2"
}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# 1. The guard, the status line wrapper, the launcher.
put "$here/night-guard.py" "$dt/night-guard.py" 755
put "$here/statusline-wrapper.sh" "$dt/statusline-wrapper.sh" 755
put "$here/claude-noche" "$bin/claude-noche" 755

# 2. The skill itself, when installing from a clone.
if [ "$here" != "$skill" ]; then
  for f in "$here"/*; do
    [ -f "$f" ] || continue
    mode=644; [ -x "$f" ] && mode=755
    put "$f" "$skill/$(basename "$f")" "$mode"
  done
fi

# 3. The local deny list (kept), the extensions folder, and the two settings files built from both.
local_list="$dt/night-deny-local.txt"
if [ ! -e "$local_list" ]; then
  cat > "$work/night-deny-local.txt" <<'LIST'
# Extra deny rules for night sessions, one per line: the WRITE tools of the MCP servers this
# machine has (send, create, update, delete, publish), so their read tools stay available.
# Examples:
#   mcp__gmail__send_message
#   mcp__slack                  (a whole server)
# After editing, run install.sh again (or make-settings.py) to rebuild the night settings.
LIST
  put "$work/night-deny-local.txt" "$local_list" 644
fi
if [ ! -d "$dt/projects" ]; then
  echo "create     $dt/projects/"
  [ -n "$dry" ] || mkdir -p "$dt/projects"
fi
list_for_build="$local_list"
[ -e "$local_list" ] || list_for_build="$work/night-deny-local.txt"
"$python" -I "$here/make-settings.py" --local "$list_for_build" --out-dir "$work" >/dev/null
put "$work/night-settings.json" "$dt/night-settings.json" 644
put "$work/night-settings-commits.json" "$dt/night-settings-commits.json" 644

# 4. The status line, only when asked: it changes ~/.claude/settings.json.
if [ -n "$statusline" ]; then
  settings="$HOME/.claude/settings.json"
  result=$("$python" -I - "$settings" "$work" <<'PY'
import json, os, sys
settings, work = sys.argv[1], sys.argv[2]
wrapper = '/bin/sh "$HOME/.claude/decision-timeout/statusline-wrapper.sh"'
try:
    with open(settings) as handle:
        data = json.load(handle)
except FileNotFoundError:
    data = {}
line = data.get("statusLine") or {}
if "decision-timeout/statusline-wrapper.sh" in (line.get("command") or ""):
    print("wired")  # never save the wrapper as its own original: it would call itself
    sys.exit(0)
if line.get("command"):
    with open(os.path.join(work, "statusline-original.sh"), "w") as handle:
        handle.write("#!/bin/sh\n# The statusLine command set before decision-timeout (saved by install.sh).\n")
        handle.write(line["command"] + "\n")
new = dict(line, type="command", command=wrapper)
data["statusLine"] = new
with open(os.path.join(work, "settings.json"), "w") as handle:
    json.dump(data, handle, indent=2, ensure_ascii=False)
    handle.write("\n")
print("rewire")
PY
)
  if [ "$result" = wired ]; then
    echo "unchanged  status line (already routed through the wrapper)"
  else
    [ -e "$work/statusline-original.sh" ] && put "$work/statusline-original.sh" "$dt/statusline-original.sh" 755
    put "$work/settings.json" "$settings" 644
  fi
fi

if [ -n "$dry" ]; then
  echo "dry run: $changed change(s), nothing written"
  exit 0
fi
[ -d "$backup" ] && echo "backup     $backup"
case ":$PATH:" in *":$bin:"*) ;; *) echo "note: $bin is not on PATH; add it to run claude-noche" ;; esac
echo "done: $changed change(s). Next: list your MCP write tools in $local_list (then run this"
echo "again), add project extensions to $dt/projects/ if you want them, and run"
echo "'claude-noche test' from a repository."
