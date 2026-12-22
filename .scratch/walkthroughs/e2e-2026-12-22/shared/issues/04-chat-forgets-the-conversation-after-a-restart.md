# Shared walk 04: After a backend restart an open tab's next message silently loses the conversation

Status: ready-for-agent
Severity: major
Area: shared layer (e2e-2026-12-22)

## What happens

Chat, restart the API, send from the same tab without reloading. The panel shows the whole conversation; the model gets only the new message.

## Where

`routers/chat.py` `/stream` creates an empty session; only `GET /history` calls `eventlog.resume`. The harness README says a chat not in memory is rebuilt from its log. Resume off the event loop.

## Evidence

Reproduced over HTTP in-process by the code review (3 messages before, 1 after).
