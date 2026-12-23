<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: switches in the campus model

Status: ready-for-agent
Updated 22 December 2026 by session_01G7qCuj5yK3djonk4wvwsQR. Written 22 December 2026 by session_01G7qCun18h4Cm3oHGN9P9ER at its context limit. Plan and conditions S1 to S10: `switches.md` beside this file.

## Slice 1: PR #3094, `claude/campus-switches`, head c512bdcc09591a35bb91332c431f7bb0aba9ccae

- GK GridSpine (7): OK on that head (comment on the PR).
- Waiting for: Security (14), session_01G7qCuiPp6L8uoeexymAxFr (asked); the second pass (asked for by the hand-off message if not yet posted); CI.
- All OKs and green CI on the head: `ready for batch <full sha>` to the merge lead named in the brief.
- `prepush.sh` passed on that head. Mutation check: 294 mutants; two survivors left, both explained in the PR body.

## Slice 2a: `claude/campus-switches-2`, stacked on slice 1

Code, tests and glossary (`gridspine/GLOSSARY.md`) done. Every study and the save still refuse a file with switches, so no half-finished state reaches a user.

- The gate is `refuse_switches(spec, reader)` in `schema/switches.py`, its allow-list `SWITCH_READERS`. The table of who reads transformers or cables, by module and for a campus file by function, is in `tests/gridspine/test_switches_campus.py`.
- `unfed_buses`: a bus must have a way to the connection point that the interlocks allow.
- `load_interruption` is stored but nothing reads it. No page offers the fields before slice 7.
- GridSpine 02 (`merge_campus`) is not on master. Whichever merges second adds the check that a bus, transformer or cable named by a switch or an interlock is not removed. Its session knows.
- UX (66), session_01G7qCuo5vSsVxFTLKPHe9qg: GO (from UX (65)) with the words of both refusals.

GK GridSpine (10) on 154366eb: three asks (a block beside `campus`, a battery's missing field, the guard for `refuse_switches`), done in c09f0944. Conditions for 2b:

- `ranking/campus.py` refuses by itself (done in c09f0944). It stays closed when the study opens.
- `campus_study` does not join `SWITCH_READERS` as a whole module. The reader is named per study.
- Functions that take a built campus and do not know switches refuse one that has them, before any reader joins the list.
- A bus that can be fed only while a healthy transformer is out has no supply in normal operation: with load on it the check fails. One test for exactly this case.

For 2b:

- Once a file with switches saves, "Draft again" ends (UX (65)): "... Copy them, take them out of the file and save it, select “Draft again”, then add them back."
- `with_position` takes no transformer or cable out of service; the caller does.
- `pandapower.topology.unsupplied_buses(net)` is a candidate for dead buses from the topology (S5); not tried.
- `campus_compliance._voltage` passes a bus with voltage NaN, and a NaN that comes first hides a later 0.5 pu. Reproduced on master 05ac647b only with both transformers taken out by hand: I found no campus that reaches it today.

## Settled

- Planning lead (3), session_01G7qCujLQEB3Fe12NXfvBLA: the three load and battery fields are in slice 2, no default. Text to follow: `03-switching.md` @1365fa52f83fd35e0ed100077e77d6b6f5ea1ea5. A bus in `out` stays refused; the normal position is in the list with 0 operations.
- UX (64), session_01G7qCuiSTqehPvM8WzCxDBb, needs words and a sketch before slice 7.
- Shared campus diagram (slice 8): input proposed by the page design, session_01G7qCummaMzAN5zQySVABqi, `pages/design.md` on `claude/integrated-design-pages`. Answered 22 December: a transfer switch has three positions and joins boards; the states also need `above_rating` and `not_judged`. Who builds first is the planning lead's call.
