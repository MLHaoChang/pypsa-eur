# Load a project's network off the event loop

Status: needs-triage
Type: task

The first request after a restart loads the project inside async code (`main.py:1001`, `deps.py:39,78`), and no other request is served meanwhile.

## Measured

With an 8,760-hour project the request took 1,075 ms, and the health check stalled for 1,071 ms. Opening the same project through `/activate`, which works in a thread, stalled it for only 290 ms.

## What to do

Load in a worker thread, and bind the context to the request afterwards. The binding is async on purpose, so keep that part where it is.

## Done when

- The health check answers within 300 ms during a cold load of an 8,760-hour project.
- Two first requests for one project load it once.

Size: M. The fix was not tried. Reviewer: GK B.

Source: `.scratch/performance-2026-12-22/README.md`.
