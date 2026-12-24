# Merge the polls of an open project

Status: needs-triage
Type: task

An open project left alone sends 54 requests a minute: 20 for undo state, 15 for the solver settings and 12 for network metadata make up 47 of them. A hidden tab sends 2.

This matters most on a shared server: during a solve the server handles only about 20 light requests a second, which is about 22 idle projects.

## Options (decided, see below)

1. **One small "what changed" request every 3 s (recommended).** It returns the revision numbers, and the page fetches a part only when its number moved. Indicators stay as fresh as now with about 20 requests a minute.
2. Slow the three polls to 10 s. A smaller change, but edits made elsewhere, such as in another tab or by the assistant, show up later.
3. Leave it as it is.

## Done when

- An idle open project sends at most 25 requests a minute.
- Undo state and solver settings appear no later than now after an edit in another tab.

Size: M. Reviewers: GK B and UX.

Source: `.scratch/performance-2026-12-22/README.md`.

## Comments

2026-12-22, owner decision POLL-1: option 1. One "what changed" request every 3 s.
