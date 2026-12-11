#!/usr/bin/env bash
# Blocks private strings (names, handles, emails) from entering the repo.
# Patterns live in .private-patterns at the repo root: one case-insensitive fixed string per line,
# «#» starts a comment. The file is git-ignored on purpose: a committed list would reveal what it hides.
#   scripts/check-private.sh            staged changes (used by the pre-commit hook)
#   scripts/check-private.sh --all      every tracked file
#   scripts/check-private.sh --msg F    a commit message file (used by the commit-msg hook)
set -euo pipefail
root=$(git rev-parse --show-toplevel)
pat="$root/.private-patterns"
if [ ! -s "$pat" ]; then
  echo "check-private: falta $pat (o está vacío). Créalo con los nombres a bloquear; sin él no se hace commit." >&2
  exit 1
fi
list=$(mktemp); trap 'rm -f "$list"' EXIT
grep -v '^[[:space:]]*#' "$pat" | sed '/^[[:space:]]*$/d' > "$list"
found=0
check() { # $1 = label, stdin = content
  local hits
  if hits=$(grep -n -i -F -f "$list" 2>/dev/null); then
    echo "check-private: texto privado en $1:" >&2
    echo "$hits" | sed 's/^/  /' | cut -c1-160 >&2
    found=1
  fi
}
case "${1:-}" in
  --all)
    while IFS= read -r -d '' f; do check "$f" < "$root/$f"; done < <(git ls-files -z)
    ;;
  --msg)
    check "el mensaje del commit" < "$2"
    ;;
  *)
    # process substitution, not a pipe: a pipe would run check in a subshell and lose found=1
    while IFS= read -r -d '' f; do check "$f" < <(git show ":$f"); done < <(git diff --cached --name-only -z --diff-filter=ACMR)
    check "los nombres de archivo" < <(git diff --cached --name-only)
    ;;
esac
if [ "$found" = 1 ]; then echo "check-private: commit bloqueado." >&2; exit 1; fi
