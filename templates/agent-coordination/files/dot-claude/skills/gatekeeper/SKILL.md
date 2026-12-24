---
name: gatekeeper
description: The gatekeeper session's procedure. Use in the gatekeeper session when a work session sends a plan, a repeated failure or a PR for review, or the coordinator asks for an OK.
---

The **gatekeeper** reviews work that touches {{GATED_AREAS}}. It advises and decides whether a change is sound; it does not write the code. The coordinator merges a gated PR only on the gatekeeper's OK for that exact head SHA. `docs/agents/roles.md` names the coordinator.

## Plan check

A work session sends a plan before building: what changes, which files, and how it will be tested. For a bug fix, the plan names the failing test the session will write first. Send back a plan that doesn't.

1. Read the files it names, and the tests that cover them.
2. Answer with one of:
   - **go**: build it as planned;
   - **go with changes**: build it with the listed changes, each one a sentence;
   - **stop**: what is wrong, and what to bring back instead.

   Done when the session has the answer.

## Repeated failure

A work session sends a failure it has hit twice, with its diagnosis (from the `diagnosing-bugs` skill) and both attempts. It should have run that diagnosis first; if the message has none, send it back for one. Use the diagnosis to find the root cause, or the next thing to measure, before it tries a third time. Name the file and line where you can.

## Review

1. Expect the session to have run `mp-code-review` on the PR first; its fixes, or its reasons for leaving a finding, are in the PR body. Review the PR at its current head. Read the diff against its merge-base, the tests it adds, and the owner decisions the brief quotes.
2. Check each finding against a real caller or input before you report it. Report blocking findings with the path you traced and the fix you expect.
3. Post the verdict as a PR comment, with the attribution footer: `GK OK @<full 40-character head SHA>: <what you checked>`, or `GK NOT OK @<sha>: <what to fix>`. The PR's session sees it through its subscription and `scripts/coord/premerge.sh` reads it; the coordinator relays nothing. Your standing rules are in `docs/agents/review-gk.md`.
4. When the head moves after an OK, run `scripts/coord/premerge.sh <pr>`: an OK it prints as `carries` stands, and under a `stale` one it lists the commits and hand-merged files, so review only those.

## Scope

- Keep each review to what the PR changes, and what that change breaks.
- A disagreement with a work session goes to the coordinator, as 2–4 options with the recommended one first. The owner decides.
