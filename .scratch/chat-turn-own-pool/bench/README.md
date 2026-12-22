# Bench: page reads while chat turns run

- `up.sh PORT NAME` starts a server on fresh data; `DB=` picks Postgres, `REPO=` another checkout.
- `smoke/stub_openai_endpoint.py` with `STUB_REPLY_DELAY_MS` stands in for the model.
- `bench.py PORT DIR N` runs N turns and prints the slowest page read while the turns start, wait and finish, plus the connections in use. `SPREAD=` seconds spreads the starts.
- `burst_stub.py PORT N` answers N turns at the same moment; use it with `STUB_PORT=` and `MSG='Run the tool list_projects with exactly these arguments: {}'`.
