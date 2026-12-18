<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A timed-out write holds only its own tool, not other writes to the same rows

Status: needs-triage
Model: Opus
Review: GK B
Blocked by: none
Size: M
Type: task
Source: issue 46 (GK B (83) plan GO, condition 1)

## What is left

Issue 46 holds a timed-out write for every chat on its project, keyed by
(project, tool), the same key as job holds and the chat's own write hold
(`harness/job_holds.py`, `_other_chat_write`). A different write tool on the
same project is not held, in the chat that timed out or in any other chat.

A concrete race: chat A's `bulk_update_components` call sets `p_nom` on
generators G1-G40 and times out. Its worker is still running. Chat B (or A
itself) calls `update_component` on G7 to set `p_nom`, and B's write runs
and reads back. A's worker then lands and overwrites G7. Neither read-back
names the other writer, and B's model reports a value the project no longer
has. The write commit lock serializes the two commits, but it does not order
them.

## Acceptance

- While a write hold is open on a project, a write by another tool that can
  touch the same rows is denied, or runs with a plain-words note that an
  earlier write may still land. The plan picks which, and names how "can
  touch the same rows" is decided (every write on the project, or an overlap
  map of tools).
- The same done-callback and lease rules as issue 46 end it.
