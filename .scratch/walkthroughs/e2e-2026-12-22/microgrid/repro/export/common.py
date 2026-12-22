# ruff: noqa  (audit repro script, run by hand)
import io
import pathlib
import time

OUT = pathlib.Path(__file__).parent / "out"
OUT.mkdir(exist_ok=True)


def make(client, tid, params=None):
    r = client.post(
        f"/api/projects/from_template/{tid}", params={"name": "P_" + tid}, json=params
    )
    print("create", r.status_code, r.text[:300])
    return "P_" + tid


def solve(client, limit=300):
    cfg = client.get("/api/simulation/solver_config").json()
    r = client.post("/api/simulation/run", json=cfg)
    print("run", r.status_code, r.text[:600])
    t = time.time()
    while time.time() - t < limit:
        s = client.get("/api/simulation/status").json()
        if s.get("status") not in ("running", "queued", "starting"):
            break
        time.sleep(1)
    print(
        "status",
        s.get("status"),
        s.get("condition"),
        s.get("objective"),
        round(time.time() - t),
    )
    return s


def dump(blob, sheets=None, rows=60):
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(blob))
    for ws in wb:
        if sheets and ws.title not in sheets:
            continue
        print("=====", ws.title, ws.max_row, ws.max_column)
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= rows:
                break
            if any(c is not None for c in row):
                print(
                    [
                        (
                            round(c, 3)
                            if isinstance(c, float)
                            else (c[:160] if isinstance(c, str) else c)
                        )
                        for c in row
                        if c is not None
                    ]
                )
