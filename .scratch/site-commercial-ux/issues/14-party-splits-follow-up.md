<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 14 Party splits: name normalisation, item checks and the missing oracles (K4 follow-up)

Status: ready-for-agent
Blocked by: 04 (K4 backend, #2746, merged e91b9482)
Source: GK B review of #2746 (non-blocking notes) and the K4 mutant run.
Model: sonnet. Review: GK B (finance).

## What to do

- **Party names in ledger legs.** Scope and party NPV match party names trimmed and case-folded, but ledger lines, line keys and `operating_cash_by_counterparty` keep the raw spelling, so `"LANDLORD "` and `landlord` can show as two counterparties. Normalise to the participant id when the split legs are built (`services/commercial/participants.py`, the split recharges in `services/results/finance_case.py`).
- **`bill:<id>` without an import tariff.** A `bill:<id>` split is not checked against the tariff items when the project has no import tariff (`participants.value_flows_problems`). Refuse it the same way as an unknown item.
- **Oracle tests still missing:**
  - the site-today counterfactual with splits;
  - an owner that is not the site party (pin `party_lines_outside_owner_case`, NPV None);
  - a connection split through the counterfactual (`finance_case.py`, the connection-split branch, ~:1463; mutants survived there);
  - a None degradation value or share through a split (`finance_case.py` ~:1032; mutants survived there).
- **7e payee rows read ids (UX 50, #2757).** "Who is paid each tariff item" in `ParticipantsDesigner.tsx` still shows `network_energy (energy)`. Label each row with `streamLabel('bill:<id>', ctx)`, the same words as the split board.

## Acceptance criteria

- [ ] `"LANDLORD "` and `landlord` give one counterparty and one set of legs.
- [ ] A `bill:<id>` split with no import tariff is refused 422 `value_flows_invalid`.
- [ ] The four oracle tests exist, and each fails when its guard is broken (`scripts/coord/mutants.py` on the touched lines).
- [ ] The 7e payee rows read bill-item words (`Energy bill: network energy charge`), not ids.
