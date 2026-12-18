# EH review reads stale after a solve

Status: needs-triage
Severity: medium
Area: dc (walkthrough e2e-2026-12-09), step: Grid study → Energy Hub review (chat `review_eh_study`, `GET /api/results/eh_review`)

## What happened

Noted by the coordinator on #2483: after a solve, `eh_review` still returns `stale: true`, and the chat tool reads that flag, so the assistant tells the user the Energy Hub review is out of date.

## Cause (as far as known)

`services/adequacy/eh_review.py` ~l.581: `stale` is true whenever the EH reference-design store is empty (`eh_reference_design_http_payload` answers 204) and the review falls back to the study record's copy. A solve clears that store, so every review after a solve reads stale until the EH study runs again, whatever the inputs did.

No input fingerprint is involved: this is not dc/17 (a save seeding `user_ts` moves the solve fingerprint) and not FP-OLD-1, so neither fixes it.

## Suggested fix

Decide what a solve clearing the store should mean for the review: either the record copy is still current when the EH study's own inputs did not change (key it on what the study reads), or the review says why it is stale ("the optimisation was re-run since this study") instead of a bare flag. Pin it with a solve followed by `eh_review` on unchanged EH inputs.
