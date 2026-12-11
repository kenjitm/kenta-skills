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
# Drop comments, CRs and surrounding spaces («nombre \r» would never match «nombre»), then blank lines.
{ grep -v '^[[:space:]]*#' "$pat" || true; } | tr -d '\r' \
  | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e '/^$/d' > "$list"
# Check the filtered list, not the raw file: comments and blank lines alone would let every commit through.
if [ ! -s "$list" ]; then
  echo "check-private: $pat no tiene ningún patrón activo (solo comentarios o líneas en blanco); sin él no se hace commit." >&2
  exit 1
fi
found=0
check() { # $1 = label, stdin = content
  local hits rc=0
  hits=$(grep -n -i -F -f "$list") || rc=$?
  if [ "$rc" = 0 ]; then
    echo "check-private: texto privado en $1:" >&2
    echo "$hits" | sed 's/^/  /' | cut -c1-160 >&2
    found=1
  elif [ "$rc" != 1 ]; then # 1 = no match; anything else is an error and must block, not pass
    echo "check-private: grep falló ($rc) al revisar $1" >&2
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
    # quotePath=false: otherwise «ñ» or accents come out as octal escapes and never match
    check "los nombres de archivo" < <(git -c core.quotePath=false diff --cached --name-only)
    ;;
esac
if [ "$found" = 1 ]; then echo "check-private: commit bloqueado." >&2; exit 1; fi
