#!/bin/bash
# checkpoint.sh [branch]: saves the worktree as it is (committed, staged, changed and new files) to <branch>-wip on origin.
# It changes nothing here: no commit on your branch, no index, no stash. The pull request's head stays where it is.
# Each snapshot has the last snapshot and HEAD as parents, so the push is always a fast-forward.
# Take it back:  git fetch origin <branch>-wip && git checkout FETCH_HEAD -- .   (a file deleted since HEAD stays; see git diff)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
b=${1:-$(git symbolic-ref --short HEAD)}
case $b in codex/*) ;; *) echo "NOT SAVED: only codex/ branches, not '$b'"; exit 2;; esac
case $b in *-wip) w=$b;; *) w=$b-wip;; esac
i=$(mktemp); trap 'rm -f "$i"' EXIT
cp "$(git rev-parse --git-path index)" "$i"
GIT_INDEX_FILE=$i git add -A .
bad=$(GIT_INDEX_FILE=$i git diff --cached --name-only --diff-filter=AM HEAD | grep -E '(^|/)(\.env[^/]*|[^/]*\.(pem|key|p12)|id_rsa|credentials[^/]*|[^/]*-private\.[^/]*)$' || true)
if [ -n "$bad" ]; then echo "NOT SAVED: may be secret or private, move it out first:"; echo "$bad"; exit 3; fi
if GIT_INDEX_FILE=$i git diff --cached HEAD | grep -E '^\+' | grep -qE 'sk-ant-[A-Za-z0-9]|gh[pousr]_[A-Za-z0-9]{20}|github_pat_|-----BEGIN [A-Z ]*PRIVATE KEY'; then
  echo "NOT SAVED: a new line looks like a key"; exit 3; fi
big=$(GIT_INDEX_FILE=$i git diff --cached --name-only --diff-filter=AM HEAD | while read -r f; do [ -f "$f" ] && [ "$(wc -c <"$f")" -gt 5000000 ] && echo "$f"; done || true)
if [ -n "$big" ]; then echo "NOT SAVED: over 5 MB, move it out or ignore it:"; echo "$big"; exit 3; fi
t=$(GIT_INDEX_FILE=$i git write-tree); h=$(git rev-parse HEAD)
last=$(git ls-remote origin "refs/heads/$w" | cut -f1)
p=(-p "$h")
if [ -n "$last" ]; then
  git fetch -q origin "refs/heads/$w"
  if [ "$(git rev-parse "$last^{tree}")" = "$t" ] && git merge-base --is-ancestor "$h" "$last"; then echo "UNCHANGED $w $last"; exit 0; fi
  p=(-p "$last" -p "$h"); [ "$last" = "$h" ] && p=(-p "$h")
fi
c=$(git commit-tree "$t" "${p[@]}" -m "Checkpoint of $b (work in progress, not for review)")
for n in 1 2 3; do git push -q origin "$c:refs/heads/$w" && break; sleep $((n*5)); done
r=$(git ls-remote origin "refs/heads/$w" | cut -f1)
[ "$r" = "$c" ] && echo "SAVED $w $c" || { echo "FAILED: remote $w is ${r:-missing}, wanted $c"; exit 1; }
