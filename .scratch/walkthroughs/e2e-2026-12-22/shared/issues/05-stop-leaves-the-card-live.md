# Shared walk 05: After Stop, a confirmation card stays up and its Approve is accepted, but nothing runs

Status: ready-for-agent
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

Card open, press Stop, press Approve. The approval answers 200 and the card closes as approved; nothing runs. Also: Stop before `session_init` arrives leaves the composer disabled.

## Where

`ChatPanel.tsx` `onAbort` (withdraw every card; clean up without a session id) and `harness/session.py` (drop the token on abort). Not fixed here: #3043 changes `ChatPanel.tsx`.

## Evidence

Reproduced by the code review (vitest and pytest).

Also seen in the browser, both modes: Approve removes the card and leaves "Working…" with no error; the value is unchanged.
