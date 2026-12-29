# use-less notes (live state)

- Branch claude/use-less-messages = #3086 head 0a7532f39 + merge of #3475 head 26d1b6d35 (cca08743e). PR 1 commits on top.
- PR 1 (COMPACT-ALL-1, QUIET-NEWS-1, SONNET-NEXT-1, RENEW-PART-1 row): written; needs GK merge rules (session_01G7qCuiPdRtbxXd9HdkofsM), second pass (session_01G7qCuizSwCypztvkY7Pa1W), Security (session_01G7qCujAQDSLirD9kF13t6G, gate files). Approved head -> merge lead session_01G7qCujeeqpxzhbrTjaevGt.
- PR 2 (RENEW-PART-1): plan to GK merge rules + second pass first, build after GO.
- Coordinator session_01G7qCume5QucSBEEycvVWxS: only for decision/blocker and when both approved.

## Where I am (29 Dec)
- PR 1 = #3492 (head 69a0844ce, merge base commit cca08743e): review requests sent to GK merge rules, second pass, Security. Waiting on verdicts + CI.
- PR 2: plan sent to GK merge rules and second pass (part rule in carries.py, limit 30 lines); build after GO, on a branch claude/use-less-renew stacked on PR 1.

## SECURITY-ASK-1 (branch claude/security-ask, on #3492's head bbdbd657)

- Coordinator's package, 29 December: a trust-boundary change can't land without a SECURITY
  verdict (premerge.sh, batch_check.py, gates.py, templates, LEARNINGS, decision row; tests first).
- Plan sent to GK merge rules, second pass and Security; build after their GO.
  Rule: `boundary()` in gate_files.py, by path (routers, models, import and file reading,
  passwords and keys, harness and prompts, stored records) and by changed line (process, file,
  password or key, markup or link, eval, network meta or stored stamp).
  "Not needed" is `SECURITY OK @<sha>: no review needed`.
- Count: names #3247 #3267 #3382 #3389 #3427 #3428 #3060; 36 of the last 100 merged code PRs
  would be named with no SECURITY comment (30 without the file-call lines).
- #3492 still waits for batch claude/batch-1222-93; then `ready for batch <sha>` to the merge
  lead and DONE to the coordinator (notes on claude/use-less-renew). Push nothing to it.
- Report DONE for this package to the coordinator; write otherwise only for a decision.
- Second pass: GO with changes (in my transcript): added AND removed lines, both names on rename;
  when in doubt it hits (binary, link, mode, patch missing or cut); printed as SECURITY, never GATE;
  wider paths (db, desktop, main.py, api/auth, one list) and words (permission, escape, resolve,
  network); batch hand commits judged too, waiver void on batch; gates.py = premerge.sh, one test
  on both; keep "settle whether it is needed"; listed tests; before build replay SECURITY NOT OK
  PRs; before landing list open PRs it names (to Security and merge lead, and in the PR text).
- Replay done (widened rule): 53 PRs with SECURITY NOT OK since 15 Dec, 51 named by the rule,
  #3044 and #3492 by the gate rule, none missed. Waiting: GK and Security.
- GK: GO with changes. Also paths: services project_acl, library_acl, tenancy_service,
  project_write_gate, _project_write_rules, project_registry, safe_names, *middleware*,
  *sandbox*, live_fetch*, llm_provider, llm_config; frontend index.html and vite config;
  Dockerfiles; package.json and lock files. Words case-insensitive, also Depends(, hmac, urllib,
  fetch(, extractall, iframe, markdown; "key" only as api_key, secret_key, private_key,
  access_key. Lines from git (--no-color --no-relative --no-ext-diff --no-textconv,
  :(top,literal)); unreadable = needed. Print file and reason in premerge and gates.py; drop
  "settle" where decided, else "not named by the rule; ask by hand if ...". Steward: "no review
  needed" is Security's alone, never the builder's; the rule finds places, not data flow.
  PR text: recount with final lists and top sole reasons, and the open PRs named. Gate-file PR:
  no push at all after asking for review. Still waiting: Security (its lists) before building.
