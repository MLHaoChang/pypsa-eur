# Shapes, tasks 04, 07, 09, 11 (session_01G7qCukVNm96BpDdZnKQeaV)

**Role:** builds the shared shapes (plan `integrated-tool-2026-12-31`). 05, 08, 10, 12 belong to another session.

## PRs
- #3607 (task 04, unit shape), `claude/shape-unit`, head abb8749ae9569e7cd5b2135243246da8cbc0aa58. Pulled from batch 87 (new tool in no family), fragment added; reviews being renewed.
- #3613 (task 11, branch shape), `claude/shape-branch`, head 9af8bb10d6a71cb93dd0382e9525fdd90a628a4e. Holds #3608@624492bf and #3607@abb8749ae. Reviews being renewed; for batch 89.

## Unpublished
Nothing.

## Next
1. CI and reviews on both heads; `scripts/coord/premerge.sh`; "ready for batch" to the merge lead.
2. Task 09 (undo of a taken design): plan answered; conditions are in the session's notes (GO from planning lead, GK A2, Security, SP18).
3. Task 07 waits for #3437.
4. After #3607 merges: task file 04 `Status: done`, and the second pass's missing tests in a follow-up.

## Local test results (at 9af8bb10d, from pypsa-gui/backend)
`python -m pytest -n 4` over test_shape*.py, endpoint-map, fragment, family-manifest, control-matrix, release-evidence, investment-case-tripwire and template-name tests: pass.
