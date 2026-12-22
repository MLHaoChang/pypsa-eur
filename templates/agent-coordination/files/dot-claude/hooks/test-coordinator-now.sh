#!/bin/bash
# Tests for coordinator-now.sh. Run: .claude/hooks/test-coordinator-now.sh
hook="$(cd "$(dirname "$0")" && pwd)/coordinator-now.sh"
HOME=$(mktemp -d); export HOME
trap 'rm -rf "$HOME"' EXIT
fail=0
want() { [[ $2 == *"$3"* ]] || { echo "FAIL: $1: $2"; fail=1; }; }
out=$(echo '{}' | "$hook"); [[ -z $out ]] || { echo "FAIL: another session is not silent"; fail=1; }
: >"$HOME/.claude-coordinator"
want "missing file" "$(echo '{}' | "$hook")" "Restore the coordinator state"
echo "PR #1 waits" >"$HOME/.claude-coordinator-now.md"
want "prints the file" "$(echo '{}' | "$hook")" "PR #1 waits"
want "summary instructions" "$(echo '{}' | "$hook" precompact)" "Keep word for word"
head -c 20000 /dev/zero | tr '\0' x >"$HOME/.claude-coordinator-now.md"
out=$(echo '{}' | "$hook"); want "says it was cut" "$out" "CUT at 9,000"
((${#out} < 10000)) || { echo "FAIL: ${#out} characters is over the cap"; fail=1; }
{ printf x; for _ in {1..6000}; do printf '·'; done; } >"$HOME/.claude-coordinator-now.md"
echo '{}' | "$hook" | iconv -f utf-8 -t utf-8 >/dev/null 2>&1 || { echo "FAIL: the cut left half a character"; fail=1; }
((fail)) && exit 1
echo "all passed"
