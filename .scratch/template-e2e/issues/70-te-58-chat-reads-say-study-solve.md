<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Chat results reads say when they come from the study's solve (te 58 follow-up, GK A R8)

Status: needs-triage
Review: GK B
Blocked by: te 58 PR 1 (the results routes read the study solve)
Size: S
Type: task
Source: GK A (41) plan condition R8 on te 58, 2026-12-01

## What

Since te 58, a results route served from a finished Guided study's held solve says so in the
`X-Results-Source: study` response header (`services/study_solve.py` `note_study_read`,
`services/results_source_middleware.py`). The chat tools reach these routes through
`services/chat_tools._route`, which calls the handler directly and returns its payload. No response
exists there, so the header never reaches the model. A chat answer read from the study's solve
cannot say that it is the study's solve.

## Suggested fix

In `_route` (or `_with_freshness`), open a served record (`study_solve.open_served()`) around
the handler call. When it reads `{"source": "study"}`, add `results_source: "study"` to a dict
payload. Check against the displayed-view `_payload_ref` hash, which drops only the freshness
keys today, so the new key must be dropped there too.

## Acceptance

After a Guided study, with no live solve, `get_results` (cost breakdown) carries
`results_source: "study"`. A live read carries no such key. The displayed "showing" words still
match.
