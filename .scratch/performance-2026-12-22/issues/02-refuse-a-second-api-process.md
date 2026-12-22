# Refuse a second API process on the same project store

Status: needs-triage
Type: task

The app keeps networks, results and the solve queue in process memory, but it starts and serves with two processes.

## Measured

- With `uvicorn --workers 2`, an edit from 110 to 123 still read 110 in the other process.
- The other process did not see the running job, and a second request queued a duplicate.
- Starting a second process on the same store marked the first one's running job "interrupted". Its queued job then ran in both.

I found no start command in the repo that uses more than one process. Postgres would not fix this (read in code).

`services/app_workers.py` already has what is needed: `detected()` reads the worker count, and `hold_store_lock` takes a lock on a store that the OS releases when the process dies. Today they protect only durable conversations and live voice.

## Options (decided, see below)

1. **Refuse to start (recommended).** Take the lock on the project store before the queue recovers its jobs. A second process stops with a message that says why.
2. Start read-only: the second process serves pages but refuses edits and solves. More work, and its pages can be out of date.
3. Only log a warning. The wrong data stays possible.

## Done when

- A second process on the same store stops before it touches the queue, however it was started.
- A restart after a crash works at once.
- The deployment notes say to stop the old process before starting the new one.

Size: S. Risk: a rolling restart that overlaps two processes would now fail.

Source: `.scratch/performance-2026-12-22/README.md`.

## Comments

2026-12-22, owner decision ONE-PROCESS-1: a second process on the same store refuses to start, with a clear message (option 1, a small PR now). After that comes a design, with costs and steps, for several processes sharing the same projects. It goes to the owner before anything is built.
