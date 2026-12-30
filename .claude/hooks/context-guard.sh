#!/bin/bash
# PostToolUse hook: tells the agent to bring its notes file up to date once its
# context passes 130k tokens, because the context compacts by itself below 200k
# (owner decision STAY-OPEN-1: a session never hands off for its size). The
# coordinator, which creates ~/.claude-coordinator at start, is told to upload
# its state file. Repeats at every further +20k.
# Reads the latest assistant `usage` from the transcript. Silent and fast
# below the limit; fails open (no output, exit 0) on any error.
# Test overrides: CONTEXT_GUARD_LIMIT (tokens), CONTEXT_GUARD_STATE_DIR.
trap 'exit 0' ERR
exec 2>/dev/null
command -v jq >/dev/null || exit 0

input=$(cat)
transcript=$(jq -r '.transcript_path // empty' <<<"$input") || exit 0
[[ -r $transcript ]] || exit 0
session=$(jq -r '.session_id // "x"' <<<"$input" | tr -c 'A-Za-z0-9_-' '_')

limit=${CONTEXT_GUARD_LIMIT:-130000}

# Only the tail: the newest assistant line is near the end. The first line of
# the window may be cut, so it is dropped.
tokens=$(tail -c 400000 "$transcript" | tail -n +2 | jq -Rr '
  fromjson? | select(.type == "assistant" and .isSidechain != true and .message.usage != null)
  | .message.usage
  | (.input_tokens // 0) + (.cache_read_input_tokens // 0) + (.cache_creation_input_tokens // 0)' |
  tail -n 1)
[[ $tokens =~ ^[0-9]+$ ]] || exit 0
state_dir=${CONTEXT_GUARD_STATE_DIR:-${TMPDIR:-/tmp}}
state="$state_dir/context-guard-$session"
((tokens >= limit)) || { rm -f "$state"; exit 0; } # after a compaction the count starts again

last=$(cat "$state" 2>/dev/null || true)
[[ $last =~ ^[0-9]+$ ]] || last=0
((last == 0 || tokens >= last + 20000)) || exit 0
echo "$tokens" >"$state" 2>/dev/null || true

msg="Context at $((tokens / 1000))k: you stay in this session and your context compacts by itself. Bring the notes file in your scratchpad up to date now (steward skill, Compaction). Send no hand-off."
if [[ -e $HOME/.claude-coordinator ]]; then
  msg="Context at $((tokens / 1000))k: this session stays and will compact by itself. Bring the state file up to date and upload it now (coordinator skill, Compaction)."
fi
jq -n --arg m "$msg" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext: $m}}'
exit 0
