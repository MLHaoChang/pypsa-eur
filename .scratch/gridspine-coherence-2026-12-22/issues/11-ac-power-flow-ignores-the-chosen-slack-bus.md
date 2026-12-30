<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 11 AC power flow ignores the chosen slack bus and uses the unexpanded transformer

Status: done (#3346, #3367, #3501); merged 2026-12-29, checked against master 2026-12-30
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED, re-run by the review: `repro/A/a1_acpf.py`
Related: Two separate defects; two commits

## What

The slack choice is written to `buses.control`; PyPSA takes the slack from `generators.control`. Choosing A, C or B gives identical results from A, reported as A, C and B. The automatic pick ranks on `p_nom`, not the solved size.

A transformer grown by the solve keeps its per-unit impedance on the old `s_nom`: 60 to 95 MVA gives 0.905 pu, against 0.948 pu when stated as built. From 30 MVA the flow does not converge and the cause is not named.

## Fix and acceptance

Set the slack on a generator at the chosen bus, refuse a bus without one, and report the bus PyPSA used. Run the flow with the solved transformer rating and restore it.

- [ ] Three choices give three slacks, and the reported bus is the one used
- [ ] The grown transformer equals the same size stated as built; stored inputs are untouched after success and failure

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/ac_pf_service.py:191-237`

## Comments

### Plan GO with conditions, GK A2 (3), 2026-12-22 (verbatim)

Q1: No, fix it in this PR, as its own commit. Your 11a gives wrong voltages without it. After a normal solve the LP has marked the first generator Slack. If the user picks another bus, your plan turns that generator into PV, so it holds a voltage nobody asked for. On the repro's 3-bus network with C chosen and gA left PQ as entered, V(A) = 0.984 and gA gives 0 MVAr. With gA turned into PV, V(A) = 1.000 and gA gives 24 MVAr. See D1.

ISSUE 11a
D1. A solve leaves `generators.control` as the user entered it, on success, failure and abort, and before Stage 2 starts. Take the values once, before the first optimize (rolling and myopic call it several times). Keep the SubNetwork rows: diagnostics reads them, so `preserve_bus_topology` as it stands is not a drop-in. The input fingerprints already canonicalise controls; show that both forms are unchanged against master. Tests: after a default solve every control is PQ; with C chosen, V, P and Q equal a plain PyPSA flow with gC Slack and gA PQ.
D2. A generator the user marked Slack themselves, and whose island gets another chosen slack, becomes PV for the flow. The log names it. For networks saved before D1 a Slack mark may be the LP's: keep it when no bus is chosen, and name it in the log.
D3. "In service" means active and built. A chosen bus whose only generators were sized to 0 is refused in the stage, after the LP, with the LP result kept. A Slack mark on an inactive generator is not kept: PyPSA does not check `active` here and gives an inactive first generator the slack.
D4. The auto-pick looks only at electrical (AC) buses, so a large fuel or hydrogen supply generator never wins.
D5. PyPSA has one slack per sub-network, and Links split sub-networks. Report the slack of the sub-network that holds the chosen or picked bus, read before anything is restored. If there are other sub-networks, a log line says so and names their slacks.
D6. The preflight refusal blocks the whole solve, so it applies only when the load flow after the solve is on. It names some buses that would work. State in the body whether any shipped template, preset or importer sets `ac_pf_slack_bus`.
D7. With D1 the default slack moves from the first generator to the largest. That is what the UI already says, but figures change: put it in the release note.

ISSUE 11b
E1. Setting a declined transformer inactive is not enough. PyPSA's flow raises KeyError 'Transformer' when it is the only transformer of its island, and `determine_network_topology()` ignores `active`, so both sides stay one island with one slack. Property: a declined transformer is open in the flow, each side is its own island with its own slack, and a side with no generator is refused by name, never with a KeyError. Work out the islands for 11a after this step. Tests: the only transformer declined with generation on both sides; one of two declined; a side with no generator. This is the same problem as a user's inactive transformer, so share one helper with Switched-off parts.
E2. Same rule for solver noise: about 1e-9 MVA counts as declined.
E3. After the flow, on success and on a raise, the whole network equals what it was before: all static tables, SubNetwork rows and `buses.sub_network` included. Use a whole-network comparison with a named list of exceptions, not only the transformers table.
E4. Your `num_parallel = s_nom_opt / type s_nom` is right. The test compares with the same type stated as built at that `num_parallel`, and includes a case entered with `num_parallel` = 2.
E5. Lines keep their entered ohms when the solve grows them. State that limit in the docstring and the body.

BOTH PARTS OF 11
F1. Old records (GK A (67) 4): a load flow stored before this change (`ac_pf_results`, judged today by the edit counter alone) must not read as current where its slack or its transformer rating would now differ. Check every reader of `ac_pf_network_revision`: run_grid_pf, network_chapters, the provenance graph. Reading every record without the new marker as out of date is fine. Test with a state written by master.

NOT AN ASK
On master a single-bus island with no generator raises an unnamed KeyError in PyPSA's flow (power_flow.py:401). That may hit any network whose load bus is fed only by a Link. File it if there is no issue for it yet, unless E1's refusal already covers it.
