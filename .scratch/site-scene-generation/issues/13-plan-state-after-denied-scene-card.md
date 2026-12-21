<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A brief plan is stuck after its site_scene_apply card is denied

Status: done (PR pending; option a: the denied apply card reopens the plan's prepare step)
Type: task
Found by: GK B (109) after #2990 (issue 11)

## What happens

Since #2990, a Deny on a `site_scene_apply` card cancels that card's preview (issue 11, GK B
option A). Inside a brief plan, the plan's prepare step is already complete, so the plan is left
at its apply step with nothing to apply and no way to prepare again. Before #2990, Deny then
Approve on the same card still completed the plan
(`tests/test_sc07_task_step.py::test_under_a_brief_continue_at_the_boundary_is_no_card`, at
dbc719e4). Option A decided to cancel the preview; it did not decide what the plan does next.

## What should happen

Define and test the plan's state after a denied apply card. Either:

- (a) the plan re-offers the prepare step: a fresh preview, then a new card; or
- (b) the plan ends with a typed reason and a clear next step.

GK B recommends (a) if the plan engine can re-run a step, else (b). In both cases the plan never
sits paused with an unusable card, and Resume offers nothing stale.

## Acceptance

- A test drives a brief plan to its apply card, denies it, and asserts the chosen (a) or (b)
  state.
- Resume after the Deny offers no stale card or preview.
- The issue 11 guarantees still hold: the denied card's preview is cancelled.

Related, not in scope: in a chat with a `read_only` rule the cancel fails (logged), so that
preview ends at its TTL.

Reviewer: GK B.
