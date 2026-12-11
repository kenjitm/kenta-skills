#!/usr/bin/env bash
# Tests for check-private.sh, run in a throwaway repo with a dummy pattern: scripts/test-check-private.sh
# The guard is the repo's only barrier against private names, so every way it could fail open is covered.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
cd "$tmp" && git init -q && mkdir scripts && cp "$here/check-private.sh" scripts/
git config user.email test@example.invalid && git config user.name test
fails=0
expect() { # $1 = expected exit code, $2 = label, rest = arguments for check-private.sh
  local want=$1 label=$2; shift 2
  local got=0; scripts/check-private.sh "$@" >/dev/null 2>&1 || got=$?
  if [ "$got" = "$want" ]; then echo "ok   $label"; else echo "FAIL $label (exit $got, expected $want)"; fails=1; fi
}
reset() { git rm -rq --cached . >/dev/null 2>&1 || true; rm -f -- *.txt m; }

rm -f .private-patterns; echo hola > a.txt; git add a.txt
expect 1 "missing patterns file blocks"
printf '# only a comment\n\n   \n' > .private-patterns
expect 1 "comments and blank lines only block"
printf 'zorroazul \r\n' > .private-patterns
expect 0 "clean staged content passes"
reset; echo "el ZorroAzul" > b.txt; git add b.txt
expect 1 "pattern in staged content blocks (case-insensitive, CR and spaces trimmed)"
reset; printf 'zorroazulñ\n' > .private-patterns; echo x > "zorroazulñ.txt"; git add "zorroazulñ.txt"
expect 1 "non-ASCII pattern in a file name blocks"
reset; echo "msg zorroazulñ" > m
expect 1 "pattern in the commit message blocks" --msg m
echo "msg limpio" > m
expect 0 "clean commit message passes" --msg m
exit $fails
