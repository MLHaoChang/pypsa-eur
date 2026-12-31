# 01: one reader for new parts that nothing uses yet

Status: ready-for-agent

Owner's card, 31 December 2026: "Yes, one reader": a low-risk change lands with GK alone; the second reader looks when the part gets connected.

**Build:** in `scripts/coord/gate_files.py` (`required`, the one place that `premerge.sh`, `batch_check.py` and `gates.py` ask), SECOND PASS is not required when ALL of these hold for the pull request:

1. Every file that isn't a note or a test is **added**, none changed, renamed or deleted; it lies under `pypsa-gui/backend/services/`, `gridspine/` or `pypsa-gui/frontend/src/`.
2. No gate file, no file that `boundary.py` names (then Security and second pass stay).
3. Nothing in the merged tree outside the PR's own files and tests names the new modules: Python import (absolute, relative, `importlib` string), TypeScript import, or a list that loads by file name. If this can't be decided: second pass stays.
4. No `SECOND PASS NOT OK` stands on the PR.

The output says "SECOND PASS: not needed, new part that nothing uses (ONE-READER-1)" and lists such a PR's files, so that the reader of the connecting PR knows what is unread. The connecting PR must show that notice too: "contains parts read by one reader: ...".

**Tests:** each condition switched off one at a time turns the requirement on again; a dynamic import; an added file beside one changed line; a batch where another member connects the part (then second pass is required for the pair).

**Also:** the same words in steward, coordinator skill, `docs/agents/owner-decisions.md` (ONE-READER-1; BATCH-SIZE-3: unrelated PRs up to 10,000 lines), and the template with LEARNINGS.

**Reviews:** gate files: GK merge rules, Security, second pass, then the owner's yes to the exact version. Until it is live every code PR keeps two readers.
