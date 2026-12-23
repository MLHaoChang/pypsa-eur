# Shared walk 10: An admin can promote a memory item to the organisation in a version they never saw

Status: needs-triage
Severity: medium
Area: shared layer (e2e-2026-12-22)

## What happens

A member nominates version 1, the admin opens the queue, the member edits the item, the admin clicks Promote: version 2 becomes the organisation default.

## Where

`services/memory_store.py` promote: send the expected version, 409 on a mismatch.

## Evidence

Reproduced in-process by the code review.
