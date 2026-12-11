#!/bin/sh
# Status line wrapper for the decision-timeout skill (install.sh --statusline wires it).
# 1. Merges the rate_limits block of the Claude Code status line payload into
#    ~/.claude/decision-timeout/usage.json, keeping the highest reading per window: usage only
#    grows inside a window, so a lower value with the same resets_at comes from an idle session
#    with stale data.
# 2. Hands the untouched payload to the status line command that was set before, kept in
#    statusline-original.sh next to this file; without one, prints the model and both readings.
# To revert: put the command from statusline-original.sh back into ~/.claude/settings.json
# (install.sh keeps a backup of settings.json under ~/.claude/decision-timeout/backup-*).
dt="$HOME/.claude/decision-timeout"
original="$dt/statusline-original.sh"
payload=$(cat)
if [ -s "$original" ]; then mode=quiet; else mode=print; fi
printf '%s' "$payload" | /usr/bin/python3 -I -c '
import json, os, sys, time
try:
    data = json.load(sys.stdin)
except Exception:
    data = {}
new = data.get("rate_limits") or {}
merged = {}
try:
    if new:
        p = os.path.expanduser("~/.claude/decision-timeout/usage.json")
        try:
            with open(p) as f:
                old = json.load(f)
        except Exception:
            old = {"rate_limits": {}}
        merged = dict(old.get("rate_limits") or {})
        for name, win in new.items():
            if not isinstance(win, dict):
                continue
            prev = merged.get(name)
            if (not isinstance(prev, dict)
                    or (win.get("resets_at") or 0) > (prev.get("resets_at") or 0)
                    or (win.get("resets_at") == prev.get("resets_at")
                        and (win.get("used_percentage") or 0) >= (prev.get("used_percentage") or 0))):
                merged[name] = win
        # captured_at means "the status line is alive", so it is refreshed on every payload,
        # even when the stored (higher) reading is kept.
        with open(p + ".tmp", "w") as f:
            json.dump({"captured_at": int(time.time()), "rate_limits": merged}, f)
        os.replace(p + ".tmp", p)
except Exception:
    pass
if sys.argv[1] == "print":
    def pct(name):
        value = (merged.get(name) or new.get(name) or {}).get("used_percentage")
        return "?" if value is None else "%d%%" % value
    model = (data.get("model") or {}).get("display_name") or "Claude"
    print("%s | 5h %s | week %s" % (model, pct("five_hour"), pct("seven_day")))
' "$mode" 2>/dev/null
if [ "$mode" = quiet ]; then
  printf '%s' "$payload" | /bin/sh "$original"
fi
