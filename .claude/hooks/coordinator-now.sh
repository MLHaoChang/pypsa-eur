#!/bin/bash
# Keeps the coordinator's memory across a compaction (COORD-PERM-1). Only the
# coordinator has ~/.claude-coordinator, so every other session gets silence.
#   SessionStart (compact, resume): prints ~/.claude-coordinator-now.md, which
#     Claude Code adds to the context.
#   PreCompact: prints what the summary must keep.
# Claude Code drops hook output above 10,000 characters from the context, so an
# oversized file is cut and says so. Fails open.
cat >/dev/null
[[ -e $HOME/.claude-coordinator ]] || exit 0
now=$HOME/.claude-coordinator-now.md
if [[ ${1:-} == precompact ]]; then
  echo "Keep word for word: every owner message since the last edit of $now, any owner question still open, and any work the owner stopped. Keep PR numbers with head SHAs and session ids exact. Drop tool output, finished work and anything already in that file."
  exit 0
fi
if [[ ! -s $now ]]; then
  echo "No $now. Restore the coordinator state from the board before any other work (coordinator skill, Compaction)."
  exit 0
fi
# iconv drops a character the cut left in half.
head -c 9000 "$now" | iconv -c -f utf-8 -t utf-8 2>/dev/null
(($(wc -c <"$now") <= 9000)) || printf '\n[CUT at 9,000 characters: read %s and shorten it.]\n' "$now"
echo "Then re-read .claude/skills/coordinator/SKILL.md, call ReadNotifications, and check this file against GitHub and the session list."
exit 0
