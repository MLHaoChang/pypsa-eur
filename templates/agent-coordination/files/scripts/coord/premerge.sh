#!/usr/bin/env bash
# Pre-merge check for one pull request against the base branch. It also reads
# the PR's GK/UX verdict comments (see "reviewer verdicts"). See
# .claude/skills/steward/SKILL.md for when to run it.
#
#   scripts/coord/premerge.sh <pr-number>
#   scripts/coord/premerge.sh --verdicts <pr-number>   # its reviews only
#
# With batches_only=1 (project settings) only a batch PR (branch claude/batch-*, see
# batch_check.py) can be merged: exit 0, "ok to merge". Any other PR gets at most
# exit 3, "ready for batch". It runs the scripts/coord of the current base branch,
# whatever this checkout holds.
#
# This is the whole merge gate: one command, nothing checked by hand. It exits
# non-zero on a conflict, a code-file overlap with the base branch, a failing
# semantic check on the trial merge, or any check run on the head that is not
# success or skipped (or that it could not read). Docs-only overlap and files
# identical on both sides are reported, not fatal. With overlap_tests_script set,
# a code overlap is waived when the tests that exercise each file pass too. Reading check runs needs
# the gh CLI.
#
# Environment:
#   PREMERGE_REMOTE  remote to fetch from (default: origin)
#   PREMERGE_BASE    base branch (default: {{BASE_BRANCH}})
#   PREMERGE_MAIN_WORKFLOW  workflow that must have a run on the head
#                    (default: none)
#   PREMERGE_EXPECT_HEAD  block unless this is the PR's head
#   PREMERGE_WAIVE   with batches_only: "GK: <reason>", "UX: ..." or
#                    "SECOND PASS: ..." (";"-separated) to waive a required review; the waiver is
#                    printed. On a batch each one names its member: "#<pr> GK:
#                    <reason>". On a PR that changes a gate file only UX can be waived
#   PREMERGE_ALLOW_FORK  member PRs from a fork that a batch may hold
#   PREMERGE_REPO    GitHub repo whose check runs are read (default: {{REPO}})
#   PREMERGE_REVIEWER_LOGINS  required: GitHub logins whose verdict comments
#                    count, separated by spaces; without it no verdict is read
#                    and the PR is blocked

set -euo pipefail

# All in one function, called on the last line: bash has read the whole script before
# any of it runs.
main() {

usage() { echo "usage: $0 [--verdicts] <pr-number>" >&2; exit 2; }
only_verdicts=0
args=("$@")
if [[ ${1:-} == --verdicts ]]; then only_verdicts=1; shift; fi
[[ $# -eq 1 && $1 =~ ^[0-9]+$ ]] || usage
pr=$1
remote=${PREMERGE_REMOTE:-origin}
base_branch=${PREMERGE_BASE:-{{BASE_BRANCH}}}
gh_repo=${PREMERGE_REPO:-{{REPO}}}

# The scripts of this check run with `python3 -I`: only their own code and the standard
# library, whatever PYTHONPATH says.
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git rev-parse --show-toplevel)
cd "$root"

export GIT_NO_REPLACE_OBJECTS=1 # commits as they were pushed
base_ref="refs/remotes/$remote/$base_branch"
# This checkout may have changed since, by a test run or by hand: the scripts that decide
# come from the base branch as it is now, in a folder of their own.
if [[ ${PREMERGE_SCRIPTS:-} != "$script_dir" ]]; then
  git fetch -q "$remote" "+refs/heads/$base_branch:$base_ref"
  fresh=$(cd "$(mktemp -d "${TMPDIR:-/tmp}/premerge-scripts.XXXXXX")" && pwd)
  trap 'rm -rf "$fresh"' EXIT
  if ! git archive "$base_ref" scripts/coord | tar -x -C "$fresh" ||
    [[ ! -f $fresh/scripts/coord/premerge.sh ]]; then
    echo "RESULT: blocked ($base_branch has no scripts/coord/premerge.sh to run)"
    exit 1
  fi
  status=0
  PREMERGE_SCRIPTS=$fresh/scripts/coord bash "$fresh/scripts/coord/premerge.sh" "${args[@]}" || status=$?
  exit "$status"
fi
common_dir=$(git rev-parse --path-format=absolute --git-common-dir)

# --- Project settings ----------------------------------------------------
# Overlap in these paths is harmless when the merge itself is clean.
docs_only_re=''
while IFS= read -r _l; do # shared with frontier.py and brief.py
  [[ $_l =~ ^docs_only_re=(.*)$ ]] && docs_only_re=${BASH_REMATCH[1]}
done <"$script_dir/waivers.conf"
# A PR touching a path matching semantic_re must pass semantic_cmd on a trial
# merge with the base branch. Leave semantic_re empty to skip this check.
# semantic_cmd runs from the trial-merge worktree root. A test that pins a
# committed snapshot (a frozen contract or schema) belongs in semantic_cmd, and
# semantic_re must cover every module the snapshot is built from: otherwise a
# PR that changes one passes alone and leaves the base branch's snapshot stale.
semantic_re=''
semantic_cmd=(python3 -m pytest -q -p no:cacheprovider)
# Overlap only in paths matching waive_overlap_re does not block when the trial
# merge is clean and semantic_cmd passes on it. Leave empty to treat every
# non-docs overlap as code. Better than both waivers below: commit no generated
# file (build it in the check) and give each shared append-only file a `.d/`
# fragment directory, one new file per PR (see LEARNINGS.md, 27 Oct 2026).
waive_overlap_re=''
# Overlap only in a manifest matching append_only_overlap_re does not block when
# both sides only add lines to it, the trial merge is clean and
# append_only_test_cmd (run from the trial-merge worktree root) passes on it.
# Leave empty to treat such a manifest as code.
append_only_overlap_re=''
append_only_test_cmd=()
# A code overlap does not block when the trial merge is clean, semantic_cmd
# passes and the tests that exercise each overlapping file pass. Set
# overlap_tests_script to a script (path relative to this one) that is called as
# `<script> <trial-worktree> <file>...` and prints, per file, `test<TAB>file<TAB>
# test-id` for each test or `none<TAB>file`. overlap_test_cmd (run from the
# worktree root, test ids appended) runs them. A file with no test still blocks.
# Leave empty to treat every non-docs overlap as code.
overlap_tests_script=''
overlap_test_cmd=(python3 -m pytest -q -p no:cacheprovider)
# Variables the tests above need, as NAME=value: they run without the caller's
# environment, with a home folder of their own.
trial_env=()
# 1: PRs are merged only in batches that ran the full test suite, and each member
# needs its reviews (see "reviewer verdicts"). Your CI must then run everything on
# branches named claude/batch-*; set the names of its checks and its workflow in
# ci_required.py and batch_check.py, and your own test setup files in gate_files.py.
batches_only=0
# -------------------------------------------------------------------------

pr_ref="refs/premerge/pr-$pr"
# The git proxy can serve a stale refs/pull/N/head; pass PREMERGE_HEAD_REF=refs/heads/<branch>.
git fetch -q "$remote" \
  "+refs/heads/$base_branch:$base_ref" \
  "+${PREMERGE_HEAD_REF:-refs/pull/$pr/head}:$pr_ref"

# Tests that compare with a frozen base commit skip in a shallow clone. Tell them they are
# running under the gate so they fail instead (fetch the base commit here if you have one).
export PREMERGE=1

head=$(git rev-parse "$pr_ref")
base_sha=$(git rev-parse "$base_ref")
# Merge rules from $base_branch's .gitattributes, not from this checkout's. The clone's own
# .git/info/attributes and merge settings still count: they are the caller's.
export GIT_ATTR_SOURCE=$base_sha
mbase=$(git merge-base "$base_sha" "$head")
behind=$(git rev-list --count --first-parent "$mbase..$base_sha")

echo "PR #$pr"
echo "head:       $head"
echo "$base_branch:     $base_sha"
echo "merge-base: $mbase"
echo "behind:     $behind merge(s) on $base_branch since merge-base"
# When the merge adds nothing to the head, what lands is the head's difference from
# $base_branch itself. A merge base can be older, and then shows $base_branch's own work.
# With several merge bases git picks one, so there the reviews are for what the merge
# changes on $base_branch. batch_check.py (own_comparison) follows the same rule.
fail=0
reasons=()  # why the PR is blocked; appended to the RESULT line
merged=$(git merge-tree --write-tree "$base_sha" "$head" 2>/dev/null) || merged=
merged=${merged%%$'\n'*}
if [[ $merged == "$(git rev-parse "$head^{tree}")" && $mbase != "$base_sha" ]]; then
  mbase=$base_sha
  echo "compared:   with $base_branch itself, which the head holds in full"
fi
own=("$mbase" "$head") # the two sides that the PR's own changes are read from
obase=$mbase # what both sides are compared with for the overlap
mapfile -t bases < <(git merge-base --all "$base_sha" "$head")
if [[ $mbase != "$base_sha" ]] && ((${#bases[@]} > 1)); then
  # One base alone shows what came in through another as changed on both sides. So, like
  # git's own merge, take all bases merged; a conflict in there counts as a change.
  obase=${bases[0]}
  for b in "${bases[@]:1}"; do
    t=$(git merge-tree --write-tree "$obase" "$b") || (($? == 1))
    obase=$(GIT_AUTHOR_NAME=premerge GIT_AUTHOR_EMAIL=premerge@localhost \
      GIT_COMMITTER_NAME=premerge GIT_COMMITTER_EMAIL=premerge@localhost \
      git commit-tree "${t%%$'\n'*}" -p "$obase" -p "$b" -m "premerge bases #$pr")
  done
  if [[ -n $merged ]]; then
    own=("$base_sha" "$merged")
    echo "compared:   several merge bases: read git diff ${own[*]}"
  else
    echo "compared:   several merge bases and no clean merge: blocks until $base_branch is merged in"
    fail=1
    reasons+=("several merge bases and no clean merge")
  fi
fi

if [[ -n ${PREMERGE_EXPECT_HEAD:-} && $PREMERGE_EXPECT_HEAD != "$head" ]]; then
  echo "expected head $PREMERGE_EXPECT_HEAD"
  fail=1
  reasons+=("the head is not the expected one")
fi
# --no-renames: a file moved out of a reviewed folder must count as changed there.
changed=$(git -c core.quotePath=false diff --name-only --no-renames --ignore-submodules=none "${own[@]}")

kind=member
if ((!only_verdicts)); then # everything up to the reviewer verdicts
if ((batches_only)); then
echo
echo "== kind"
if kind=$(python3 -I "$script_dir/batch_check.py" --kind "$pr" 2>/dev/null); then
  echo "$kind"
else
  echo "not read"
  fail=1
  reasons+=("batch or member: not read")
fi
fi

echo
echo "== conflicts"
if tree=$(git merge-tree --write-tree --name-only "$base_sha" "$head"); then
  tree=${tree%%$'\n'*}
  echo "clean"
  conflict=0
else
  echo "CONFLICT:"
  # First line is the tree OID; the conflicted paths follow up to a blank line.
  sed -n '2,/^$/p' <<<"$tree" | sed '/^$/d; s/^/  /'
  conflict=1
  fail=1
  reasons+=("conflict")
fi

echo
echo "== files changed on both sides since merge-base"
code_files=()  # code overlap, waived if its tests pass on the trial merge (below)
waive_overlap=()  # overlap files that pass if the trial merge and semantic_cmd do
append_overlap=()  # append-only manifest overlap, waived if only lines were added (below)
overlap=$(comm -12 \
  <(git -c core.quotePath=false diff --name-only --no-renames --ignore-submodules=none "$obase" "$base_sha" | sort) \
  <(git -c core.quotePath=false diff --name-only --no-renames --ignore-submodules=none "$obase" "$head" | sort))
if [[ -z $overlap ]]; then
  echo "none"
else
  while IFS= read -r f; do
    # Same blob on both sides (e.g. a cherry-pick the base already has), or
    # deleted on both: nothing to reconcile.
    if [[ $(git rev-parse -q --verify "$base_sha:$f" || true) == \
      "$(git rev-parse -q --verify "$head:$f" || true)" ]]; then
      echo "  identical  $f"
    elif [[ $f =~ $docs_only_re ]]; then
      echo "  docs-only  $f"
    elif [[ -n $waive_overlap_re && $f =~ $waive_overlap_re ]]; then
      echo "  waivable   $f (decided on the trial merge, below)"
      waive_overlap+=("$f")
    elif [[ -n $append_only_overlap_re && $f =~ $append_only_overlap_re ]]; then
      echo "  append     $f (decided on the trial merge, below)"
      append_overlap+=("$f")
    else
      echo "  code       $f"
      code_files+=("$f")
    fi
  done <<<"$overlap"
fi

echo
echo "== builder session"
# Reviewers send NOT OK details straight to the builder named on the PR body's
# "Session: <id>" line. Missing it is reported, not blocking.
if sid=$(command -v gh >/dev/null && gh api "repos/$gh_repo/pulls/$pr" --jq .body \
  | grep -oE 'Session: session_[A-Za-z0-9]+' | tail -1) && [[ -n $sid ]]; then
  echo "$sid"
else
  echo "no 'Session: <id>' line in the PR body: ask the PR's session to add it"
fi
fi # only_verdicts

open_before=${#reasons[@]}
echo
echo "== reviewer verdicts"
# The gatekeeper (GK), UX, second-pass (SECOND PASS), security (SECURITY) and finance
# (FINANCE) reviewers post "GK OK @<sha>: ..." / "GK NOT OK @<sha>: ..." (and so on) as
# PR comments. A NOT OK newer than that reviewer's last OK blocks, for all five. Which later commits an
# OK carries over is decided by carries.py.
#
# Once a reviewer has posted a verdict, the PR is blocked until that reviewer's OK is
# newer than their last NOT OK and holds for the head (FINANCE: whatever head it names).
# No verdict at all is reported,
# not blocking: premerge cannot know whether this PR needs that review. With
# batches_only=1 it blocks when the PR's files need it, unless PREMERGE_WAIVE waives it;
# gate_files.py holds the rules, and a PR that changes only tests or pixi.lock needs a
# GK OK too, and a change that only adds parts
# nothing uses needs no SECOND PASS (ONE-READER-1). Gate files then need a GK and a
# SECURITY OK on the exact head, with no carrying over, and only the UX OK can be waived
# on a PR that changes one. A batch PR needs no OK of its own: batch_check.py checks that
# all its files come from fully reviewed member PRs.
#
# PREMERGE_GK_RE: extended regex over changed file names; the PRs whose body must list
# mutant survivors (below). Empty means every PR.
gk_gated() { if [[ -n ${PREMERGE_GK_RE:-} ]]; then grep -E "$PREMERGE_GK_RE" || true; else cat; fi; }
need_rows=
# ONE-READER-1: the merged tree and base are searched for a user of a new part, and
# PREMERGE_TREE, the batch a member is checked for. More trees can only ask for more.
trees=("${merged:-$head}" "$base_sha" ${PREMERGE_TREE:-})
if ((batches_only)) && [[ $kind != batch ]] && ! need_rows=$(python3 -I "$script_dir/gate_files.py" "${own[@]}" "${trees[@]}"); then
  echo "required reviews: not read"
  fail=1
  reasons+=("required reviews: not read")
fi
declare -A need=() # the reviewers this PR must have -> a file that asks for them
while IFS=$'\t' read -r who file; do [[ -z $who ]] || need[$who]=$file; done <<<"$need_rows"
gate=${need[GATE]:-}
waive=
if ((batches_only)) && [[ $kind != batch ]]; then waive=${PREMERGE_WAIVE:-}; fi
if [[ -n ${need[UNREAD]:-} ]]; then
  echo "SECOND PASS: not needed, new part that nothing uses (ONE-READER-1)"
  while IFS=$'\t' read -r who file; do
    [[ $who != UNREAD ]] || echo "    read by one reader: $file"
  done <<<"$need_rows"
fi
declare -A posted=() ok_held=([GK]=0 [UX]=0 ["SECOND PASS"]=0 [SECURITY]=0 [FINANCE]=0)
carry_why=
# Every page of a list: `gh api --paginate` can stop silently after the first one.
gh_pages() { # gh_pages <path> <jq that prints one line per item>
  local p=1 out n
  while :; do
    out=$(gh api "$1?per_page=100&page=$p" --jq "$2") || return 1
    n=$(grep -c . <<<"$out" || true)
    ((n)) && printf '%s\n' "$out"
    ((n < 100)) && return 0
    p=$((p + 1))
  done
}

# Batches the merge lead prepared; without a fresh list no batch merge carries.
batches= batches_read=0
if git fetch -q --prune "$remote" "+refs/heads/claude/batch-*:refs/remotes/$remote/claude/batch-*"; then
  batches="refs/remotes/$remote/claude/batch-*" batches_read=1
fi
verdict_carries() { # verdict_carries <full-sha>: the rule is carries.py
  carry_why=$(python3 -I "$script_dir/carries.py" "$1" "$head" "$base_sha" "$base_branch" "$batches" "$gh_repo")
}

# The wait for a merged batch depends on the head, not on any OK. A batch PR (its
# own branch is claude/batch-*, as GitHub names it) brings batches in by design; any
# session can push such a name, so there a batch merge carries no OK.
branch=$(command -v gh >/dev/null && gh api "repos/$gh_repo/pulls/$pr" --jq .head.ref 2>/dev/null) || branch=
if ((only_verdicts)) || [[ $branch != claude/batch-* ]]; then # a batch's member always waits
  if ((batches_read)) && waits=$(python3 -I "$script_dir/carries.py" --waits "$head" "$base_sha" "$base_branch" "$batches" "$gh_repo"); then
    while IFS= read -r line; do
      [[ -n $line ]] || continue
      echo "$line: blocks"
      fail=1
      reasons+=("$line")
    done <<<"$waits"
  else
    echo "batch wait: not checked: blocks"
    fail=1
    reasons+=("batch wait: not checked")
  fi
else
  batches=
fi

if verdicts=$(command -v gh >/dev/null &&
  gh_pages "repos/$gh_repo/issues/$pr/comments" '.[] | {login: .user.login, body: .body}' | python3 -I "$script_dir/verdicts.py"); then
  for who in GK UX "SECOND PASS" SECURITY FINANCE; do
    mine=$(awk -F'\t' -v w="$who" '$1 == w' <<<"$verdicts")
    if [[ -z $mine ]]; then
      echo "$who: no verdict posted (blocks only when required below)"
      continue
    fi
    posted[$who]=1
    last_ok=$(awk -F'\t' '$2 == "OK" { n = NR } END { print n + 0 }' <<<"$mine")
    last_no=$(awk -F'\t' '$2 == "NOT OK" { n = NR } END { print n + 0 }' <<<"$mine")
    if ((last_no > last_ok)); then
      sha=$(sed -n "${last_no}p" <<<"$mine" | cut -f3)
      echo "$who NOT OK @$sha is newer than the last $who OK: blocks"
      fail=1
      reasons+=("$who NOT OK")
      continue
    fi
    x=$(sed -n "${last_ok}p" <<<"$mine" | cut -f3)
    full=$(git rev-parse -q --verify "$x^{commit}" 2>/dev/null || true)
    if [[ $who == FINANCE && $full != "$head" ]]; then
      echo "$who OK @${full:-$x}: not the current head (does not block): see whether money code changed since"
    elif [[ -z $full ]]; then
      echo "$who OK @$x: unknown commit (not fetched), cannot compare to the head"
    elif [[ $full == "$head" ]]; then
      echo "$who OK @$full: current"
      ok_held[$who]=1
    elif [[ -n $gate && ( $who == GK || $who == SECURITY ) ]]; then
      echo "$who OK @$full: stale: $gate needs the OK on the exact head"
    elif verdict_carries "$full"; then
      echo "$who OK @$full: carries ($carry_why)"
      ok_held[$who]=1
    else
      echo "$who OK @$full: stale: review only:"
      sed 's/^/    /' <<<"$carry_why"
    fi
  done
  if grep -q '^?' <<<"$verdicts"; then
    echo "a NOT OK that cannot be read names no single reviewer: blocks until its comment is edited"
    fail=1
    reasons+=("unreadable NOT OK")
  fi
  # Not FINANCE: its NOT OK blocks until a later FINANCE OK, on whatever head.
  for who in GK UX "SECOND PASS" SECURITY; do
    why=${need[$who]:-}
    # A review that has begun must end in an OK on this head (owner decision OK-FRESH-1).
    if [[ -n $why ]]; then why="e.g. $why"
    elif [[ $kind != batch && -n ${posted[$who]:-} ]]; then why="it posted a verdict"; fi
    [[ -n $why ]] || continue
    if ((ok_held[$who])); then
      echo "$who required ($why): held"
    elif [[ ( -z $gate || $who == UX ) && $waive =~ (^|;)[[:space:]]*$who:[[:space:]]*([^;]+) ]]; then
      echo "$who required ($why): WAIVED: ${BASH_REMATCH[2]}"
    else
      echo "$who required ($why): no current or carried $who OK: blocks"
      fail=1
      reasons+=("$who OK missing")
    fi
  done
else
  echo "verdicts: not read"
  fail=1
  reasons+=("verdicts: not read")
fi

# A GK-gated PR lists its mutant survivors (scripts/coord/mutants.py) in the body.
# Missing is reported, not blocking.
if ((!only_verdicts)) && [[ -n $(gk_gated <<<"$changed" | sed -n 1p) ]]; then
  if ! command -v gh >/dev/null ||
    ! gh api "repos/$gh_repo/pulls/$pr" --jq .body 2>/dev/null | tr -d '\r' | grep -qiE '^[#* >-]*survivors?\b'; then
    echo "mutants: none reported"
  fi
fi

if ((only_verdicts)); then
  if ((fail)); then echo "reviews: blocked"; else echo "reviews: complete"; fi
  exit "$fail"
fi

if [[ $kind == batch ]]; then
  echo
  if ! PREMERGE_EXPECT_HEAD=$head python3 -I "$script_dir/batch_check.py" "$pr"; then
    fail=1
    reasons+=("batch check")
  fi
fi
# Whether the reviews, a batch's own check included, are complete on this head.
reviewed=0
[[ -z $kind ]] || ((${#reasons[@]} > open_before)) || reviewed=1

echo
echo "== checks"
# Every check run on the head must be success or skipped. Anything else,
# including a run still in progress, blocks; so does failing to read them.
if runs=$(command -v gh >/dev/null &&
  gh_pages "repos/$gh_repo/commits/$head/check-runs" \
    '.check_runs[] | [.status, (.conclusion // "-"), .name, .id] | @tsv'); then
  total=$(grep -c . <<<"$runs" || true)
  bad=$(awk -F'\t' 'NF && !($1 == "completed" && ($2 == "success" || $2 == "skipped"))' <<<"$runs")
  # An Integration (macos) job cancelled without ever getting a runner (no
  # runner_id, no steps) does not block when Integration (ubuntu) passed on
  # this head. A macOS job that ran, failed or was cancelled mid-run still blocks.
  waived=
  if grep -qP '^completed\tsuccess\tIntegration \(ubuntu\)\t' <<<"$runs"; then
    while IFS=$'\t' read -r st con name id; do
      [[ $st == completed && $con == cancelled && $name == "Integration (macos)" ]] || continue
      [[ $(gh api "repos/$gh_repo/actions/jobs/$id" \
        --jq '((.runner_id // 0) == 0) and ((.steps // []) | length == 0)' 2>/dev/null) == true ]] || continue
      waived+="  waived      cancelled       Integration (macos): no runner assigned; ubuntu twin passed"$'\n'
      bad=$(awk -F'\t' -v id="$id" '$4 != id' <<<"$bad")
    done <<<"$bad"
  fi
  # A PR labelled `lands-in-batch` skips the Test workflow. Skipped is not passed
  # (OWN-RUNS-1): the head reads as untested, and what ran keeps its result.
  label=$(python3 -I "$script_dir/ci_required.py" --label-skip <<<"$runs")
  bad=$(awk -F'\t' -v drop="$label" 'BEGIN { n = split(drop, l, "\n")
    for (i = 1; i <= n; i++) if (split(l[i], f, " ") == 2) gone[f[2]] = 1 } !($4 in gone)' <<<"$bad")
  echo "$total check run(s) on $head"
  quick_context=own
  if ((!batches_only)) || [[ $kind == batch ]]; then
    quick_context=landing
  fi
  if ! quick=$(python3 -I "$script_dir/ci_required.py" --quick-checks "$quick_context" --head "$head" --adopted-base "$base_sha" <<<"$runs"); then
    quick=unavailable
    fail=1
    reasons+=("checks: Quick checks requirements unavailable")
  elif [[ -n $quick ]]; then
    printf '  required on this head and not green: %s\n' "$(paste -sd, - <<<"$quick" | sed 's/,/, /g')"
    fail=1
    reasons+=("checks: Quick checks requirements not met")
  fi
  [[ -n $waived ]] && printf '%s' "$waived"
  if grep -qx untested <<<"$label"; then
    echo "  own tests skipped, needs the batch's full test"
    fail=1
    reasons+=("own tests skipped, needs the batch's full test")
  fi
  if ((total == 0)); then
    echo "  none yet"
    if (($(date +%s) - $(git log -1 --format=%ct "$head") > 600)); then
      echo "  no CI ran on this head (e.g. base retargeted after the push): merge $base_branch in, as a real merge commit, to trigger it"
    fi
    fail=1
    reasons+=("checks: none yet")
  elif ! grep -qx untested <<<"$label" && [[ -z $bad && -n $(python3 -I "$script_dir/ci_required.py" <<<"$runs") ]]; then
    # Quick checks green, but the main Test workflow has not created its check runs.
    echo "  not created yet: $(python3 -I "$script_dir/ci_required.py" <<<"$runs" | paste -sd, - | sed 's/,/, /g')"
    fail=1
    reasons+=("checks: Test workflow checks not created yet")
  elif [[ -n $bad ]]; then
    awk -F'\t' '{ printf "  %-11s %-15s %s\n", $1, $2, $3 }' <<<"$bad"
    fail=1
    running=$(awk -F'\t' 'NF && $1 != "completed"' <<<"$bad" | grep -c . || true)
    failed=$(awk -F'\t' 'NF && $1 == "completed"' <<<"$bad" | grep -c . || true)
    msg=()
    ((running)) && msg+=("$running running")
    ((failed)) && msg+=("$failed failed")
    reasons+=("checks: $(IFS=,; echo "${msg[*]}" | sed 's/,/, /g')")
  elif ! grep -qx untested <<<"$label" && [[ -z $quick ]]; then
    echo "all success or skipped"
  fi
else
  echo "checks: not read"
  fail=1
  reasons+=("checks: not read")
fi


echo
echo "== workflows"
# The check runs above only exist once a workflow's jobs start, so a queued
# main test workflow left "all success" on the quick checks. Every workflow
# run on the head must be completed, and a run of $PREMERGE_MAIN_WORKFLOW
# (when set) must exist.
main_wf=${PREMERGE_MAIN_WORKFLOW-}
if wruns=$(command -v gh >/dev/null &&
  gh api "repos/$gh_repo/actions/runs?head_sha=$head&per_page=100" \
    --jq '.workflow_runs[] | [.name, .status, (.conclusion // "-")] | @tsv'); then
  if [[ -n $main_wf ]] && ! awk -F'\t' -v w="$main_wf" '$1 == w' <<<"$wruns" | grep -q .; then
    echo "  $main_wf workflow: not started on this head"
    fail=1
    reasons+=("$main_wf workflow not started")
  fi
  pending=$(awk -F'\t' 'NF && $2 != "completed" { print $1 " (" $2 ")" }' <<<"$wruns" | sort -u)
  if [[ -n $pending ]]; then
    sed 's/^/  /' <<<"$pending"
    fail=1
    reasons+=("workflows: $(grep -c . <<<"$pending") not completed")
  fi
  if [[ -z $pending ]] && { [[ -z $main_wf ]] || awk -F'\t' -v w="$main_wf" '$1 == w' <<<"$wruns" | grep -q .; }; then
    echo "all completed"
  fi
else
  echo "workflows: not read"
  fail=1
  reasons+=("workflows: not read")
fi

# From here on, code of the PR runs: the tests, on the trial merge. Everything above is
# decided by now and only this shell's variables carry it on. Below, call no script of
# this folder once a test has run.
echo
echo "== semantic tests"
sem_ok=0
unmapped=() overlap_tests=()
removed=0 # lines taken out of an append-only file, on either side
for f in "${append_overlap[@]}"; do
  removed=$(( removed + $(git diff -U0 "$obase" "$base_sha" -- "$f" | grep -c '^-[^-]' || true) \
    + $(git diff -U0 "$obase" "$head" -- "$f" | grep -c '^-[^-]' || true) ))
done
need_sem=0
{ { [[ -n $semantic_re ]] && grep -Eq "$semantic_re" <<<"$changed"; } \
  || ((${#waive_overlap[@]} || ${#append_overlap[@]})); } && need_sem=1
if ((!need_sem)) && { [[ -z $overlap_tests_script ]] || ((${#code_files[@]} == 0)); }; then
  echo "not needed (no path matches semantic_re)"
elif ((conflict)); then
  echo "skipped: no trial merge while the PR conflicts"
elif ((!reviewed)); then
  echo "not run: the reviews are not complete, so nothing of the PR runs"
else
  trial=$(GIT_AUTHOR_NAME=premerge GIT_AUTHOR_EMAIL=premerge@localhost \
    GIT_COMMITTER_NAME=premerge GIT_COMMITTER_EMAIL=premerge@localhost \
    git commit-tree "$tree" -p "$base_sha" -p "$head" -m "premerge trial #$pr")
  # A repository of its own: it reads this one's objects and has no remote, no settings and
  # no branch of it.
  wt=$(mktemp -d "${TMPDIR:-/tmp}/premerge-$pr.XXXXXX")
  test_home=$(mktemp -d "${TMPDIR:-/tmp}/premerge-home.XXXXXX")
  trap 'rm -rf "$wt" "$test_home"' EXIT
  git init -q "$wt"
  echo "$common_dir/objects" >"$wt/.git/objects/info/alternates"
  [[ ! -f $common_dir/shallow ]] || cp "$common_dir/shallow" "$wt/.git/shallow"
  env -u GIT_ATTR_SOURCE git -C "$wt" checkout -q --detach "$trial"

  # Nothing of the caller's environment reaches the tests: no GitHub token, no proxy, and a
  # home folder of their own. This protects against mistakes, not against code that wants
  # to get out: the tests run as the same user. That is what the reviews before them are for.
  in_trial() {
    env -i PATH="$PATH" LANG="${LANG:-C.UTF-8}" TMPDIR="${TMPDIR:-/tmp}" HOME="$test_home" \
      GH_CONFIG_DIR="$test_home" PREMERGE=1 "${trial_env[@]}" "$@"
  }
  echo "trial merge $trial"

  # The tests that exercise each code-overlap file; a file with none still blocks.
  if [[ -n $overlap_tests_script ]] && ((${#code_files[@]})); then
    while IFS=$'\t' read -r runner f t; do
      if [[ $runner == none ]]; then unmapped+=("$f"); else overlap_tests+=("$t"); fi
    done < <(env -u PYTHONPATH "$script_dir/$overlap_tests_script" "$wt" "${code_files[@]}")
    ((${#unmapped[@]} == 0)) && need_sem=1
  fi

  if ((!need_sem)); then
    echo "not needed (no path matches semantic_re)"
  elif (cd "$wt" && in_trial "${semantic_cmd[@]}"); then
    echo "semantic tests: pass"
    sem_ok=1
  else
    echo "semantic tests: FAIL"
    fail=1
    reasons+=("semantic tests failed")
  fi
  if ((${#append_overlap[@]})) && ((${#append_only_test_cmd[@]})); then
    if (cd "$wt" && in_trial "${append_only_test_cmd[@]}"); then
      echo "append-only manifest test: pass"
    else
      echo "append-only manifest test: FAIL"
      sem_ok=0
      fail=1
      reasons+=("append-only manifest test failed")
    fi
  fi
fi

if ((${#code_files[@]})); then
  if [[ -z $overlap_tests_script ]]; then
    ok=0
  else
    echo
    echo "== code overlap tests"
    ok=0
    if ((conflict)); then
      echo "  no trial merge while the PR conflicts"
    elif ((!reviewed)); then
      echo "  not run: the reviews are not complete, so the overlap blocks"
    elif ((${#unmapped[@]})); then
      printf '  no test     %s\n' "${unmapped[@]}"
      echo "  these files have no test, so the overlap blocks"
    elif ((!sem_ok)); then
      echo "  semantic tests did not pass on the trial merge, so the overlap blocks"
    else
      ok=1
      mapfile -t uniq_tests < <(printf '%s\n' "${overlap_tests[@]}" | sort -u)
      (cd "$wt" && in_trial "${overlap_test_cmd[@]}" "${uniq_tests[@]}") || ok=0
      ((ok)) || echo "  the overlap tests failed on the trial merge, so the overlap blocks"
    fi
    ((ok)) && echo "  waived      code overlap (${#code_files[@]} file(s)): clean trial merge, semantic pass, ran: ${uniq_tests[*]}"
  fi
  if ((!ok)); then
    fail=1
    reasons+=("overlap: ${#code_files[@]} code file$([[ ${#code_files[@]} -eq 1 ]] || echo s)")
  fi
fi

if ((${#waive_overlap[@]})); then
  echo
  echo "== waivable overlap"
  if ((!conflict && sem_ok)); then
    echo "  waived      overlap in waive_overlap_re: clean trial merge, semantic pass"
  else
    printf '  code        %s\n' "${waive_overlap[@]}"
    fail=1
    reasons+=("overlap: ${#waive_overlap[@]} code file$([[ ${#waive_overlap[@]} -eq 1 ]] || echo s)")
  fi
fi

if ((${#append_overlap[@]})); then
  echo
  echo "== append-only overlap"
  if ((!conflict && sem_ok && removed == 0)); then
    echo "  waived      append-only overlap: append-only, clean trial merge, manifest test pass"
  else
    printf '  code        %s\n' "${append_overlap[@]}"
    fail=1
    reasons+=("overlap: ${#append_overlap[@]} manifest file$([[ ${#append_overlap[@]} -eq 1 ]] || echo s) not append-only or not verified")
  fi
fi

echo
if ((fail)); then
  echo "RESULT: blocked ($(IFS=';'; echo "${reasons[*]}" | sed 's/;/; /g'))"
elif ((batches_only)) && [[ $kind != batch ]]; then
  echo "RESULT: ready for batch $head (not mergeable alone)"
  exit 3
else
  echo "RESULT: ok to merge $head"
  echo "merge with: gh api -X PUT repos/$gh_repo/pulls/$pr/merge -f merge_method=merge -f sha=$head"
fi
exit "$fail"
}
main "$@"; exit
