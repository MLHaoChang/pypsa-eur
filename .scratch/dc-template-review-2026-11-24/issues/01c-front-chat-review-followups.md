<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 01c The front in chat: review follow-ups

Status: needs-triage; partly done, checked 2026-12-30; left: Some review notes remain: an unsolved point can be refused with the wrong message, a point with no cost cannot be applied, and some tests are missing.
Review: GK A + GK B
Blocked by: 01a (PR #2462)
Size: S
Source: GK A (47) OK @19fdff37 and GK B (85) OK @34471eb5 on PR #2462 (non-blocking notes); the `scripts/coord/mutants.py` survivors in `services/adequacy/front_words.py`.
Severity: minor

## Problem

PR #2462 merged with non-blocking review notes and some mutant survivors still open.

### GK A (route and engine)

- An out-of-range `index` on `POST /api/results/front/apply` should be refused with a 422.
- Pin the panel words "EUE (", "h/yr" and "none" in the Guided/Expert parity tests.
- The front route reads `_state["front"]` outside the lock. Decide whether the read moves under the lock or the reason it stays outside is written down.

### GK B (harness)

- The `expect` compare in `front_runner._apply_rows` runs before the status check, so an unsolved point gets 409 (row changed) instead of 422 (did not solve).
- A solved row whose `cost` is None cannot be applied: `bound_row_changed` never treats a missing cost as equal.
- Two cases have no test: a partial `expect`, which should be a 422, and the campaign charge when the front fails.

### Mutant survivors in `front_words.py`

The run at 19fdff37 reached 153 of 163 mutants before a container restart; 130 were killed and 23 survived. Three of the survivors cannot change behaviour: `:62` and `:67` (exact boundaries) and `:69`.

The other 20 are untested paths:
- fallback defaults: `:84` (`or ''`), `:96` and `:97` (`or {}`), `:114` and `:150` (`or []`), `:120` and `:160` (`or 'EUR'`);
- conditions: `:105` (`not ok or on_front is None`), `:141` (`or None`), `:143` (`status == 'ok' and bool(v)`), `:146` (`level is not None and …`), `:186` (`isinstance(a, dict) and …`).

None of them changes which design is applied, only how a partial or malformed record reads. Rerun the mutants to completion on the touched module.

## Ask

Fix or rule on each GK note above. Add tests that kill the 20 untested survivors, or record why one stays.
