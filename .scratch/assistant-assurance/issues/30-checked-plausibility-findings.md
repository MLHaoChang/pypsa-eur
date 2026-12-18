<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Checked plausibility findings: a bounded plausibility evidence/profile adapter

Status: done
Model: claude-opus-5-5
Review: GK B
Blocked by: K #851 (native plausibility rules)
Size: L
Type: task

Moved out of [issue 10](10-metric-calculation-and-validity.md) on 2026-11-26 (owner Q3: "New issue blocked by #851"), so issue 10 can close.

Named by GK B's amendment on #851 (2026-10-28): Codex K ships the plausibility rules native and read-only, and checked publication of its findings is deferred here. Owned by the Assurance track, gated by GK B.

**Checked plausibility findings: a bounded plausibility evidence/profile adapter.** Acceptance:
- only `get_results(result_kind="plausibility")` is admitted; no blanket `get_results` whitelist, and the general guard on ordinary results reads stays closed;
- a valid finding is published as a positive control;
- LC-T19 injected extra claims are withheld;
- the stored record is MAC'd like #850;
- lookup re-derives the findings from the recorded result.

Study-harness issue 05's LC-T19 line depends on this item.

**2026-12-18 audit (still open).** Not started: only a keyword hint exists (`harness/providers/wiring.py:311`). Missing: the `get_results(result_kind="plausibility")` adapter, positive control, LC-T19 withholding test, MAC'd record and re-derived lookup. Blocker K #851 (native plausibility rules) has no merged PR.

**2026-12-18: built on `claude/aa-30-checked-plausibility`** (done when that PR merges). Each acceptance line is covered in `pypsa-gui/backend/tests/assurance_acceptance/test_p1_plausibility_checked.py`:
- Admission is `harness/assurance.py` `Turn.tool_guard`, `CHECKED_RESULTS_ARGS`. Only `{"result_kind": "plausibility"}` is admitted, with `source="lopf"` optional. Every other kind, argument and request scope is refused before the handler.
- Capture is `services/assurance_records.py` `capture_plausibility`. The facts are the numbers with units in the flagged findings. The recorded result (`raw`) is kept beside the facts.
- Lookup is the `scope.kind == "plausibility"` branch of `evidence()`. It checks the digest of `raw`, then re-derives the facts from `raw` and compares them with the stored facts, under the #850 MAC.
- Follow-up LC-20c (route reads via `_results_run()`) is a separate ticket. `plausibility_source` reads the same context and solver state as the handler, so the digest moves with the handler.

