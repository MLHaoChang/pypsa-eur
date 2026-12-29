# Live views and downloads use fewer server resources: next part

Status: ready-for-agent, not before 4 January 2027 (the coordinator opens the session)

The first part is on master (#3456). The coordinator has the full plan and the
reviewers' conditions; ask for them before you start, and keep the details in messages.

## Steps

1. Get the conditions from the coordinator and send your plan to the gatekeeper.
2. Write the failing test first.
3. Make the change, route by route.
4. Measure before and after with the scripts in `measure/`.
5. Send the public text to the security reviewer before you open the PR.

## What is there

- `tests/test_request_connections.py` and `tests/test_streams_hold_no_connection.py`, with
  the helpers `tests/slow_reader.py` and `tests/stream_routes.py` (all in `pypsa-gui/backend`).
  A new route that answers with a stream or a file fails a test until it is covered.
- `measure/seed.py`, `measure/serve.py` and `measure/compare.py`: a test user, one server, and
  the answer times of two checkouts side by side. Use an empty Postgres database of your own.

## Watch out

- The desktop build pins an older FastAPI (`pypsa-gui/gui-requirements.txt`) than the
  development environment. Check that it supports what you use.
- Give test cases fixed names: a random id in a name breaks CI's parallel run.
- The affected backend tests take about 100 minutes with four processes. Split them over two
  background commands.
- Parallel test files must not measure times; run the measurements on a quiet machine.

## Likely files

- pypsa-gui/backend/db/session.py
- pypsa-gui/backend/deps.py
- pypsa-gui/backend/routers/deps.py
- the routers that answer with files or exports
