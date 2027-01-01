#!/usr/bin/env bash
# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
#
# Pre-merge check for one pull request against master. See
# .claude/skills/steward/SKILL.md for when to run it.
#
#   scripts/coord/premerge.sh <pr-number>
#   scripts/coord/premerge.sh --verdicts <pr-number>   # its reviews only
#
# Only a batch PR (branch claude/batch-*, see batch_check.py) can be merged: exit 0,
# "ok to merge". Any other PR gets at most exit 3, "ready for batch": only its affected
# backend tests ran, so it is not mergeable alone (owner decision CI-FULL-1).
# It runs the scripts/coord of current master, whatever this checkout holds.
#
# This is the whole merge gate: one command, nothing checked by hand. It exits
# non-zero on a conflict, a code-file overlap with master, a failing semantic
# test, frontend tool-list test or catalogue inventory check on the trial merge,
# or any check run on the head that is not success or skipped (or that it could
# not read), a workflow run on the head that has not completed (or no Test run
# yet), a "NOT OK" PR comment newer than that reviewer's last OK, an
# OK missing or stale where the PR's files need it (see "Required reviews"), a batch
# that batch_check.py refuses, or a live coordination-file change with no matching
# template change. Docs-only
# overlap and files identical on both sides are reported, not fatal. A code
# overlap is waived when the trial merge is clean, the semantic tests pass and
# the tests that exercise each overlapping file pass (see "code overlap tests").
#
# Environment:
#   PREMERGE_REMOTE  remote to fetch from (default: origin)
#   PREMERGE_BASE    base branch (default: master)
#   PREMERGE_MAIN_WORKFLOW  workflow that must have a run on the head
#                    (default: Test; empty skips that check)
#   PREMERGE_WAIVE   "GK: <reason>", "UX: ...", "SECOND PASS: ..." or "SECURITY: ..."
#                    (";"-separated) to waive a required review; the waiver is
#                    printed. On a batch each one names its member: "#<pr> GK:
#                    <reason>". On a PR that changes a gate file only UX can be
#                    waived
#   PREMERGE_ALLOW_FORK  member PRs from a fork that a batch may hold
#   PREMERGE_EXPECT_HEAD  block unless this is the PR's head
#   PREMERGE_REPO    GitHub repo whose check runs are read
#                    (default: MLHaoChang/pypsa-eur)
#   PREMERGE_REVIEWER_LOGINS  GitHub logins whose verdict comments count,
#                    separated by spaces (default: the owner in PREMERGE_REPO;
#                    set but blank is an error, never "any login")
#   PREMERGE_TEMPLATE_SYNC  "skip" to pass a live coordination-file change
#                    that is project-specific and needs no template change
#   PREMERGE_VITEST  command that runs frontend tests, given test files
#                    (default: npx vitest run)
#   PREMERGE_PYTHON  Python that runs the semantic tests (default: the repo's
#                    pixi `test` env, then `default`, then ~/.venv-pypsa-gui
#                    from .claude/hooks/session-start.sh, then python3)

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
base_branch=${PREMERGE_BASE:-master}
gh_repo=${PREMERGE_REPO:-MLHaoChang/pypsa-eur}

# The scripts of this check run with `python3 -I`: only their own code and the standard
# library, whatever PYTHONPATH says.
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(git rev-parse --show-toplevel)
cd "$root"

export GIT_NO_REPLACE_OBJECTS=1 # commits as they were pushed
base_ref="refs/remotes/$remote/$base_branch"
# This checkout may have changed since, by a test run or by hand: the scripts that decide
# come from master as it is now, in a folder of their own.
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

# Run from a worktree (e.g. wt-pm), $root has no node_modules; the main
# checkout, which owns the shared .git, does.
common_dir=$(git rev-parse --path-format=absolute --git-common-dir)
main_root=${common_dir%/*}

# Link the main checkout's frontend node_modules into the trial merge.
link_node_modules() {
  local dst=$wt/pypsa-gui/frontend/node_modules
  local src=$main_root/pypsa-gui/frontend/node_modules
  [[ -e $dst ]] && return 0
  if [[ ! -d $src ]]; then
    echo "  no $src: install the frontend dependencies in the main checkout first"
    return 1
  fi
  ln -s "$src" "$dst"
}

# docs_only_re, catalogue_re, inventory_overlap_re and register_overlap_re come
# from waivers.conf, which frontier.py and brief.py read too (one list of what
# overlap is soft).
docs_only_re='' catalogue_re='' inventory_overlap_re='' register_overlap_re=''
while IFS= read -r _l; do
  [[ $_l =~ ^(docs_only_re|catalogue_re|inventory_overlap_re|register_overlap_re)=(.*)$ ]] \
    && printf -v "${BASH_REMATCH[1]}" %s "${BASH_REMATCH[2]}"
done <"$script_dir/waivers.conf"
# A PR touching these must pass the semantic tests on the trial merge: backend
# routes (project routes and routers/mcp among them), chat tools, the project
# ACL services, the harness MCP server, and every module the frozen assurance
# contracts (harness/assurance_contracts.v1.json) are built from.
semantic_re='^pypsa-gui/backend/routers/|(^|/)harness/(calculations|[^/]*_calculations|assurance_scope|assurance|assurance_contracts|effects)\.py$|(^|/)harness/assurance_contracts\.v1\.json$|(^|/)harness/catalogue|(^|/)harness/toolsets|(^|/)harness/mcp_server|(^|/)services/chat_tools|(^|/)chat_tools|(^|/)services/chat_dispatchers/|(^|/)harness/tool_fragments\.py$|(^|/)services/project_(acl|registry)\.py$'
# The one list of semantic tests; .claude/skills/steward/SKILL.md points here.
semantic_tests=(
  tests/test_write_surface_lock_policy.py
  tests/test_chat_tools_handler_dependencies.py
  tests/test_chat_tools_argshape.py
  tests/test_project_acl.py
  tests/test_project_route_acl_policy.py
  tests/test_harness_mcp_server.py
  tests/test_assurance_contracts.py
)
# New error kinds arrive as fragments in tool-error-kinds.d/, which never
# overlap; a PR touching the manifest or a fragment also runs these.
kinds_re='^pypsa-gui/tool-error-kinds(\.json$|\.d/)'
kinds_tests=(tests/test_tool_error_kind_manifest.py tests/test_json_fragments.py)
# Route-parity declarations arrive as fragments too; a PR touching them runs these.
decl_re='^pypsa-gui/backend/smoke/assistant_route_parity_declarations(\.json$|\.d/)'
decl_tests=(tests/test_assistant_route_parity.py tests/test_route_chat_disposition.py tests/test_json_fragments.py)
# Frontend tests that read the tool list or the kind manifest (#766 turned
# master red through ChatPanel.sendRequest); run when either changes.
tool_list_re='(^|/)harness/(catalogue|toolsets|tool_fragments)|(^|/)services/chat_tools|(^|/)chat_tools|(^|/)services/chat_dispatchers/'
tool_list_vitests=(
  src/components/ChatPanel.test.tsx
  src/components/ChatPanel.sendRequest.test.tsx
  src/components/ChatPanel.rebound.test.tsx
  src/components/ChatPanel.manifest.test.tsx
)
# A PR touching these live coordination files must also update
# templates/agent-coordination/ (or run with PREMERGE_TEMPLATE_SYNC=skip).
template_live_re='^(\.claude/skills/(steward|coordinator|retro)/|scripts/coord/|docs/agents/session-brief\.md$)'

pr_ref="refs/premerge/pr-$pr"
# The git proxy can serve a stale refs/pull/N/head; pass PREMERGE_HEAD_REF=refs/heads/<branch>.
git fetch -q "$remote" \
  "+refs/heads/$base_branch:$base_ref" \
  "+${PREMERGE_HEAD_REF:-refs/pull/$pr/head}:$pr_ref"

# The additive-contract test compares with BASE, which a shallow clone lacks: fetch it,
# and make the test fail rather than skip if it is still missing.
export PREMERGE=1
git fetch -q --no-tags --depth=1 "$remote" e4195e828ed50c4c1bd1b814f2eddbf6a2e4377c 2>/dev/null || true

head=$(git rev-parse "$pr_ref")
master=$(git rev-parse "$base_ref")
# Merge rules from $base_branch's .gitattributes, not from this checkout's. The clone's own
# .git/info/attributes and merge settings still count: they are the caller's.
export GIT_ATTR_SOURCE=$master
mbase=$(git merge-base "$master" "$head")
behind=$(git rev-list --count --first-parent "$mbase..$master")

echo "PR #$pr"
echo "head:       $head"
echo "$base_branch:     $master"
echo "merge-base: $mbase"
echo "behind:     $behind merge(s) on $base_branch since merge-base"
# When the merge adds nothing to the head, what lands is the head's difference from
# $base_branch itself. A merge base can be older, and then shows $base_branch's own work.
# With several merge bases git picks one, so there the reviews are for what the merge
# changes on $base_branch. batch_check.py (own_comparison) follows the same rule.
fail=0
reasons=()  # why the PR is blocked; appended to the RESULT line
merged=$(git merge-tree --write-tree "$master" "$head" 2>/dev/null) || merged=
merged=${merged%%$'\n'*}
if [[ $merged == "$(git rev-parse "$head^{tree}")" && $mbase != "$master" ]]; then
  mbase=$master
  echo "compared:   with $base_branch itself, which the head holds in full"
fi
own=("$mbase" "$head") # the two sides that the PR's own changes are read from
obase=$mbase # what both sides are compared with for the overlap
mapfile -t bases < <(git merge-base --all "$master" "$head")
if [[ $mbase != "$master" ]] && ((${#bases[@]} > 1)); then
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
    own=("$master" "$merged")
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
echo
echo "== kind"
if kind=$(python3 -I "$script_dir/batch_check.py" --kind "$pr" 2>/dev/null); then
  echo "$kind"
else
  echo "not read"
  fail=1
  reasons+=("batch or member: not read")
fi

echo
echo "== conflicts"
if tree=$(git merge-tree --write-tree --name-only "$master" "$head"); then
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
inv_overlap=()  # overlap files that pass if the trial merge, tests and inventory do
reg_overlap=()  # register files that pass if the trial merge and register check do
overlap=$(comm -12 \
  <(git -c core.quotePath=false diff --name-only --no-renames --ignore-submodules=none "$obase" "$master" | sort) \
  <(git -c core.quotePath=false diff --name-only --no-renames --ignore-submodules=none "$obase" "$head" | sort))
if [[ -z $overlap ]]; then
  echo "none"
else
  while IFS= read -r f; do
    # Same blob on both sides (e.g. a cherry-pick master already has), or
    # deleted on both: nothing to reconcile.
    if [[ $(git rev-parse -q --verify "$master:$f" || true) == \
      "$(git rev-parse -q --verify "$head:$f" || true)" ]]; then
      echo "  identical  $f"
    elif [[ $f =~ $docs_only_re ]]; then
      echo "  docs-only  $f"
    elif [[ $f =~ $inventory_overlap_re ]]; then
      echo "  inventory  $f (decided on the trial merge, below)"
      inv_overlap+=("$f")
    elif [[ -n $register_overlap_re && $f =~ $register_overlap_re ]]; then
      echo "  register   $f (decided on the trial merge, below)"
      reg_overlap+=("$f")
    else
      echo "  code       $f"
      code_files+=("$f")
    fi
  done <<<"$overlap"
fi

echo
echo "== template sync"
# The live coordination files and templates/agent-coordination/ change
# together; see that folder's README.md, "Keeping it current".
live=$(grep -E "$template_live_re" <<<"$changed" || true)
if [[ -z $live ]]; then
  echo "not needed (no live coordination file changed)"
elif grep -q '^templates/agent-coordination/' <<<"$changed"; then
  echo "template changed alongside:"
  sed 's/^/  /' <<<"$live"
elif [[ ${PREMERGE_TEMPLATE_SYNC:-} == skip ]]; then
  echo "skipped (PREMERGE_TEMPLATE_SYNC=skip: project-specific change):"
  sed 's/^/  /' <<<"$live"
else
  echo "TEMPLATE NOT UPDATED. Port these to templates/agent-coordination/, or rerun"
  echo "with PREMERGE_TEMPLATE_SYNC=skip if the change is project-specific:"
  sed 's/^/  /' <<<"$live"
  fail=1
  reasons+=("template not updated")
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
# Required reviews (owner decision STRUCTURE-1; gate_files.py holds the rules, and
# gates.py shows the same): a missing or stale OK blocks when the PR's own files need
# that reviewer. Every file needs GK and SECOND PASS, a screen UX as well, except that a
# test file or pixi.lock needs only GK (owner decision TEST-REVIEW-1) and a note none,
# and a change that only adds parts nothing uses needs no SECOND PASS (ONE-READER-1).
# A reviewer of any of the first four kinds that has posted a verdict must have a current or
# carried OK, whatever the files. FINANCE is never required, and any later OK of it
# clears its NOT OK, whatever head it names.
# PREMERGE_WAIVE="GK: <reason>" (or another kind, or "GK: ...; UX: ...") waives one,
# and the waiver is printed.
#
# Gate files (owner decision GATE-FILES-1; the list is in gate_files.py) need a GK
# and a SECURITY OK on the exact head: test files among them too, no carrying over.
# On a PR that changes one, only the UX OK can be waived.
#
# A batch PR needs no OK of its own: batch_check.py checks that all its files come
# from fully reviewed member PRs. A NOT OK on the batch PR still blocks.
need_rows=
# ONE-READER-1: the merged tree and base are searched for a user of a new part, and
# PREMERGE_TREE, the batch a member is checked for. More trees can only ask for more.
trees=("${merged:-$head}" "$master" ${PREMERGE_TREE:-})
if [[ $kind != batch ]] && ! need_rows=$(python3 -I "$script_dir/gate_files.py" "${own[@]}" "${trees[@]}"); then
  echo "required reviews: not read"
  fail=1
  reasons+=("required reviews: not read")
fi
declare -A need=() # the reviewers this PR must have -> a file that asks for them
while IFS=$'\t' read -r who file; do [[ -z $who ]] || need[$who]=$file; done <<<"$need_rows"
gate=${need[GATE]:-}
if [[ -n ${need[UNREAD]:-} ]]; then
  echo "SECOND PASS: not needed, new part that nothing uses (ONE-READER-1)"
  while IFS=$'\t' read -r who file; do
    [[ $who != UNREAD ]] || echo "    read by one reader: $file"
  done <<<"$need_rows"
fi
waive=${PREMERGE_WAIVE:-}
[[ $kind != batch ]] || waive=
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
  carry_why=$(python3 -I "$script_dir/carries.py" "$1" "$head" "$master" "$base_branch" "$batches" "$gh_repo")
}

# The wait for a merged batch depends on the head, not on any OK. A batch PR (its
# own branch is claude/batch-*, as GitHub names it) brings batches in by design; any
# session can push such a name, so there a batch merge carries no OK.
branch=$(command -v gh >/dev/null && gh api "repos/$gh_repo/pulls/$pr" --jq .head.ref 2>/dev/null) || branch=
if ((only_verdicts)) || [[ $branch != claude/batch-* ]]; then # a batch's member always waits
  if ((batches_read)) && waits=$(python3 -I "$script_dir/carries.py" --waits "$head" "$master" "$base_branch" "$batches" "$gh_repo"); then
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
  gh_pages "repos/$gh_repo/issues/$pr/comments" '.[] | {login: .user.login, body: .body}' \
    | PREMERGE_REVIEWER_LOGINS="${PREMERGE_REVIEWER_LOGINS-${gh_repo%%/*}}" python3 -I "$script_dir/verdicts.py"); then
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
    fi
    ((last_ok)) || continue
    x=$(sed -n "${last_ok}p" <<<"$mine" | cut -f3)
    full=$(git rev-parse -q --verify "$x^{commit}" 2>/dev/null || true)
    if [[ $who == FINANCE && $full != "$head" ]]; then
      echo "$who OK @${full:-$x}: not the current head (does not block): see whether money code changed since"
    elif [[ -z $full ]]; then
      echo "$who OK @$x: unknown commit (not fetched), cannot compare to the head"
    elif [[ $full == "$head" ]]; then
      echo "$who OK @$full: current"
      ((last_no > last_ok)) || ok_held[$who]=1
    elif [[ -n $gate && ( $who == GK || $who == SECURITY ) ]]; then
      echo "$who OK @$full: stale: $gate needs the OK on the exact head"
    elif verdict_carries "$full"; then
      echo "$who OK @$full: carries ($carry_why)"
      ((last_no > last_ok)) || ok_held[$who]=1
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
if ((!only_verdicts)) && [[ -n ${need[GK]:-} ]]; then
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
  [[ $kind != batch ]] || quick_context=landing
  if ! quick=$(python3 -I "$script_dir/ci_required.py" --quick-checks "$quick_context" --head "$head" <<<"$runs"); then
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
# main Test workflow left "all success" on the quick checks (coord-tooling
# issue 01). Every workflow run on the head must be completed, and a run of
# $PREMERGE_MAIN_WORKFLOW (when set) must exist.
main_wf=${PREMERGE_MAIN_WORKFLOW-Test}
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
sem_ok=0 inv_ok=0 reg_ok=0
tests_to_run=("${semantic_tests[@]}")
need_sem=0 need_vt=0
grep -Eq "$tool_list_re" <<<"$changed" && need_vt=1
grep -Eq "$kinds_re" <<<"$changed" && { tests_to_run+=("${kinds_tests[@]}"); need_vt=1; }
grep -Eq "$decl_re" <<<"$changed" && { tests_to_run+=("${decl_tests[@]}"); need_sem=1; }
{ grep -Eq "$semantic_re" <<<"$changed" || ((need_vt || ${#inv_overlap[@]})); } && need_sem=1
unmapped=() pytest_files=() vitest_files=() tested=()
if ((!need_sem && ${#code_files[@]} == 0 && ${#reg_overlap[@]} == 0)); then
  echo "not needed (no route, chat-tool, project-ACL or MCP-server change)"
elif ((conflict)); then
  echo "skipped: no trial merge while the PR conflicts"
elif ((!reviewed)); then
  echo "not run: the reviews are not complete, so nothing of the PR runs"
else
  py=${PREMERGE_PYTHON:-}
  if [[ -z $py ]]; then
    for cand in "$root/.pixi/envs/test/bin/python" "$root/.pixi/envs/default/bin/python" \
      "$HOME/.venv-pypsa-gui/bin/python"; do
      [[ -x $cand ]] && { py=$cand; break; }
    done
  fi
  py=${py:-python3}

  trial=$(GIT_AUTHOR_NAME=premerge GIT_AUTHOR_EMAIL=premerge@localhost \
    GIT_COMMITTER_NAME=premerge GIT_COMMITTER_EMAIL=premerge@localhost \
    git commit-tree "$tree" -p "$master" -p "$head" -m "premerge trial #$pr")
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
      GH_CONFIG_DIR="$test_home" PREMERGE=1 PYTHONPATH="$wt/pypsa-gui/backend:$wt" "$@"
  }
  echo "trial merge $trial, python $py"

  # The tests that exercise each code-overlap file; a file with none still blocks.
  if ((${#code_files[@]})); then
    while IFS=$'\t' read -r runner f t; do
      case $runner in
        none) unmapped+=("$f") ;;
        pytest) pytest_files+=("$t"); tested+=("$t") ;;
        vitest) vitest_files+=("$t"); tested+=("$t") ;;
      esac
    done < <(python3 -I "$script_dir/overlap_tests.py" "$wt" "${code_files[@]}")
  fi
  ((${#code_files[@]} && ${#unmapped[@]} == 0)) && need_sem=1

  if ((!need_sem)); then
    echo "not needed (no route, chat-tool, project-ACL or MCP-server change)"
  elif (cd "$wt/pypsa-gui/backend" && in_trial "$py" -m pytest -q -p no:cacheprovider --disable-warnings "${tests_to_run[@]}"); then
    echo "semantic tests: pass"
    sem_ok=1
  else
    echo "semantic tests: FAIL"
    fail=1
    reasons+=("semantic tests failed")
  fi

  if ((need_vt)); then
    echo
    echo "== frontend tool-list tests"
    link_node_modules || true
    read -r -a vt_cmd <<<"${PREMERGE_VITEST:-npx vitest run}"
    if (cd "$wt/pypsa-gui/frontend" && in_trial "${vt_cmd[@]}" "${tool_list_vitests[@]}"); then
      echo "frontend tool-list tests: pass"
    else
      echo "frontend tool-list tests: FAIL"
      sem_ok=0
      fail=1
      reasons+=("frontend tool-list tests failed")
    fi
  fi

  if grep -Eq "$catalogue_re" <<<"$changed" || ((${#inv_overlap[@]})); then
    echo
    echo "== assistant inventory (harness/catalogue changed)"
    if in_trial "$py" "$wt/pypsa-gui/backend/smoke/assistant_inventory.py" --check; then
      echo "inventory: pass"
      inv_ok=1
    else
      echo "inventory: FAIL"
      fail=1
      reasons+=("inventory check failed")
    fi
  fi

  if ((${#reg_overlap[@]})); then
    echo
    echo "== library-gap register (register files changed on both sides)"
    lg=.scratch/library-gap-implementation
    reg_master=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["audited_master"])' \
      "$wt/$lg/register/source-consumer-register.json" 2>/dev/null || true)
    if [[ -n $reg_master ]] && (cd "$wt" && in_trial "$py" "$lg/register/build_register.py" --root . \
      --master "$reg_master" --out "$lg/register" --inventory "$lg/baseline/native-inventory.json" --check) \
      && (cd "$wt/pypsa-gui/backend" && in_trial "$py" -m pytest -q -p no:cacheprovider --disable-warnings \
        tests/test_library_source_register.py); then
      echo "register: pass (build_register.py --check, test_library_source_register.py)"
      reg_ok=1
    else
      echo "register: FAIL"
    fi
  fi
fi

if ((${#code_files[@]})); then
  echo
  echo "== code overlap tests"
  ok=0
  if ((conflict)); then
    echo "  no trial merge while the PR conflicts"
  elif ((!reviewed)); then
    echo "  not run: the reviews are not complete, so the overlap blocks"
  elif ((${#unmapped[@]})); then
    printf '  no test     %s\n' "${unmapped[@]}"
    echo "  these files have no test file (backend: tests/test_<mod>*.py; frontend: <Name>*.test.*), so the overlap blocks"
  elif ((!sem_ok)); then
    echo "  the semantic tests did not pass on the trial merge, so the overlap blocks"
  else
    ok=1
    unique_py=$(printf '%s\n' "${pytest_files[@]}" | sort -u)
    unique_vt=$(printf '%s\n' "${vitest_files[@]}" | sort -u)
    if [[ -n $unique_py ]]; then
      mapfile -t pyfiles <<<"$unique_py"
      (cd "$wt/pypsa-gui/backend" && in_trial "$py" -m pytest -q -p no:cacheprovider --disable-warnings "${pyfiles[@]}") || ok=0
    fi
    if [[ -n $unique_vt ]]; then
      mapfile -t vtfiles <<<"$unique_vt"
      link_node_modules || true
      read -r -a vt_cmd <<<"${PREMERGE_VITEST:-npx vitest run}"
      (cd "$wt/pypsa-gui/frontend" && in_trial "${vt_cmd[@]}" "${vtfiles[@]}") || ok=0
    fi
  fi
  if ((ok)); then
    echo "  waived      code overlap (${#code_files[@]} file(s)): clean trial merge, semantic tests pass, ran: $(printf '%s\n' "${tested[@]}" | sort -u | paste -sd' ')"
  else
    ((conflict || ${#unmapped[@]} || !sem_ok)) || echo "  the overlap tests failed on the trial merge, so the overlap blocks"
    fail=1
    reasons+=("overlap: ${#code_files[@]} code file$([[ ${#code_files[@]} -eq 1 ]] || echo s)")
  fi
fi

if ((${#inv_overlap[@]})); then
  echo
  echo "== catalogue/inventory overlap"
  if ((!conflict && sem_ok && inv_ok)); then
    echo "  waived      catalogue/inventory overlap: clean trial merge, inventory + semantic pass"
  else
    printf '  code        %s\n' "${inv_overlap[@]}"
    fail=1
    reasons+=("overlap: ${#inv_overlap[@]} code file$([[ ${#inv_overlap[@]} -eq 1 ]] || echo s)")
  fi
fi

if ((${#reg_overlap[@]})); then
  echo
  echo "== library-gap register overlap"
  if ((!conflict && reg_ok)); then
    echo "  waived      register overlap (${#reg_overlap[@]} file(s)): clean trial merge, build_register.py --check + register tests pass"
  else
    printf '  code        %s\n' "${reg_overlap[@]}"
    fail=1
    reasons+=("overlap: ${#reg_overlap[@]} register file$([[ ${#reg_overlap[@]} -eq 1 ]] || echo s)")
  fi
fi

echo
if ((fail)); then
  echo "RESULT: blocked ($(IFS=';'; echo "${reasons[*]}" | sed 's/;/; /g'))"
elif [[ $kind != batch ]]; then
  echo "RESULT: ready for batch $head (not mergeable alone)"
  exit 3
else
  echo "RESULT: ok to merge $head"
  echo "merge with: gh api -X PUT repos/$gh_repo/pulls/$pr/merge -f merge_method=merge -f sha=$head"
fi
exit "$fail"
}
main "$@"; exit
