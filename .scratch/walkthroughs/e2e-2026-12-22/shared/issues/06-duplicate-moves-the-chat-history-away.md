# Shared walk 06: Duplicating a project moves its chat history to the copy, even when a viewer does it

Status: done (#3058); merged 2026-12-22, checked against master 2026-12-30
Severity: high
Area: shared layer (e2e-2026-12-22)

## What happens

Open a shared project as a viewer, then save it under a new name with `rebind`. The source's `chat.jsonl` is gone and the copy has it. A viewer so changes a project they may only read, while someone else holds its lock.

## Where

`routers/projects.py` `_carry_sidecars_on_move`. Owner decision CHAT-COPY-1: Duplicate always copies the chat history, so the source keeps it. Being built in a separate pull request.

## Evidence

Reproduced in-process by the code review. On the live app the project had no chat file at that point, so it showed nothing there.

Seen in the browser too: after Duplicate the source's chat is empty and the copy holds the conversation.
