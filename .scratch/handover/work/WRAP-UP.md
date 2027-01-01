# Wrap-up to 15 Claude sessions (owner, 31 December 2026, about 10:55Z)

Owner's words: "Let's wrap up the implementation so that we have in total 15 sessions that are running. So that everything is finished, we archive and close."

## What a closing session does
1. Starts nothing new. Finishes only the step it is in (at most about one hour).
2. In every checkout: `git status --short; git stash list; git log --branches --not --remotes --oneline`. Pushes what is worth keeping, as a `-wip` branch where it is not ready.
3. PR text current: exact head, which verdicts stand on which head, what is missing.
4. State note `.scratch/handover/work/<last 8 of the id>.md`: open PRs, next steps, plans, known limits.
5. Tells its reviewers who takes over. Sends the coordinator three lines: DONE, what was unpushed, what is open. Confidential points go to the coordinator only.

## Who takes the open PRs
| Area | Session |
| --- | --- |
| Engines: reliability, sizing, failure data, outages, sections, periods, grid protection | session_01G7qCuivkC63sLKhvoffYqe |
| Money, library, prices, sites, values of templates | session_01G7qCummeaVkKLjxZdT9vfc |
| Data centre, grid connection sizing (task 25), grid studies (#3269, #3296, #3408, #3455, unit trip) | session_01G7qCumsBwwr3v9eR6JHCau |
| New design, its shared parts | session_01G7qCumSMiqpaxtQz9F9YXk |
| Everything else (app, imports, checks, shared project data, planned stops) | session_01G7qCunEoU4EQ21Nzw9RPkd |

New building goes to Codex through the coordinator.

**Changed 31 Dec 11:20Z:** session_01G7qCummeaVkKLjxZdT9vfc closes too (its model is no longer used). Everything this file and the notes hand to it (library, money, prices, template values, claude/wip-first-purchase) waits for a fresh session; the coordinator names it. SP19 has closed: its open second passes are with SP17.

- 31 December 12:01Z: #3336 and #3392 (from ...uPvJ9Jvz, closed) go to session_01G7qCumsBwwr3v9eR6JHCau.

- 31 December 12:08Z, from ...zD1vRTvW (closed; note `zD1vRTvW.md`): E8-10 and #3170 go to session_01G7qCunEoU4EQ21Nzw9RPkd; #3304 (newest work claude/elcc-small-assets-wip-1231 @ea206188) and #3273 (claude/readiness-reactive-row-wip-1231 @d87de651) to session_01G7qCuivkC63sLKhvoffYqe; #3324 with task 82, and #3279: not placed yet, planned for CODEX-A.
- 31 December 12:04Z, from ...EKrcsCAq3 (closed; note `KrcsCAq3.md`): #3269, #3296, #3408 and #3680 (fault 5) go to session_01G7qCumsBwwr3v9eR6JHCau.

- 31 December 12:19Z, from ...xZdT9vfc (closed; note `xZdT9vfc.md`): #3604, #3605, #3627 and #3649 go to session_01G7qCunEoU4EQ21Nzw9RPkd; #3663 and everything not started in the library wait for the new library and money session. CO2 for 2030 is the Danish value, 103.3; the average applies from then on.

- 31 December 12:25Z: ...jcyBPvaQ closed (idle, all pushed; note `jcyBPvaQ.md`). #3628 @85417b32717dbf5ac2965e54b14199a59cb8822e waits for #3327, then joins it; it goes to the new library and money session.

- 31 December 12:38Z: ...Kis2Nu95 closed (note `Kis2Nu95.md`). #3385 (newest work claude/gensets-fail-to-start-wip2 @9c5c111f541d9830b6005d1303d791d3cf8ebbe4) goes to session_01G7qCuivkC63sLKhvoffYqe; the two campus branches, E4-59 and E4-53 are planned for CODEX-A.

- 31 December 21:15Z: ...UVN6b8zK closed (note `UVN6b8zK.md`; the last session on Fable). #3416 @d6bbdcc4e5f27b1e27a0a6d4cef405a1ee347cde: its long run was lost with the machine; CODEX-A repeats it (measurement only); then the coordinator gives the figures to session_01G7qCuivkC63sLKhvoffYqe for the PR text, Finance and second pass follow. #3317, #3390, #3335, #3437, #3343 wait for master and go to the same session.

## SESSIONS-6 (owner, 1 January 2027): six Claude sessions

Stay: coordinator; merge lead; three reviewers; one builder (session_01G7qCuivkC63sLKhvoffYqe).

| Reviewer | Covers from now on |
| --- | --- |
| session_01G7qCukHXsgV2UEkGxhWdJd | engines, GridSpine (grid), finance |
| session_01G7qCunYJvhGRMABTaQyFGh | app, UX |
| session_01G7qCujAQDSLirD9kF13t6G | Security, second pass |

Verdicts already given stay valid on their head. Closing (steps 1 to 5 above): GridSpine ...b6KvCYQb, finance ...BFeoGDB, UX ...oJiBoJm, second readers ...j3X8o9ft and ...ndJ6jns, builders ...z9F9YXk, ...6JHCau, ...zw9RPkd. Their open PRs: engine work goes to session_01G7qCuivkC63sLKhvoffYqe; for the rest the coordinator writes packages for Codex.
