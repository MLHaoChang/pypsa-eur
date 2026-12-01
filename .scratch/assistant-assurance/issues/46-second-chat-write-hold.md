<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A timed-out write is not held for a second chat on the same project

Status: ready-for-agent
Model: Opus
Review: GK B
Blocked by: none
Size: M
Type: task
Source: issue 11 S3 (write holds, 2026-12-01)

## What is left

Issue 11 S3 holds a timed-out write (`harness/job_holds.py`, `open_on_write_timeout`) until its orphaned worker ends: the same chat is denied the same or other args, and the late result is served once. The hold lives in that chat's session only (`session.job_holds`). Job tools also write a shared record keyed by project (`job_hold_store`), so another chat sees them; a write hold has no such record. A second chat on the same project can therefore write the same rows while the first chat's write may still land, and neither chat's read-back names the other writer.

## Acceptance

- While a write hold is open in one chat, a write by another chat on the same project is denied, or runs with a plain-words note that a write from another chat may still land (the coordinator or GK B picks which in the plan).
- The hold ends for every chat when the worker's done-callback runs; time alone never clears it (as for job holds).
- A restart that loses the in-memory worker never leaves a shared write hold that blocks forever.
