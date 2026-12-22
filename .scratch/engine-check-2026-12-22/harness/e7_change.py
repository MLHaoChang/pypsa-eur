# ruff: noqa
"""E7 (c): change one input, then list what every reader says about its own age.
    E7_DATA=$D python e7_change.py <project> <class/name> <field> <value> <out dir>"""
import sys
from e7_lib import *
import e7_chain

WORDS = ("stale", "fresh", "edited", "out_of_date", "changed", "current", "dispatch", "since")


def ages(d):
    got = []
    def walk(o, path, depth):
        if depth > 5: return
        if isinstance(o, dict):
            for k, v in o.items():
                if any(w in k.lower() for w in WORDS) and (v is None or isinstance(v, (bool, str))) and len(str(v)) < 90 and "currency" not in k and "hash" not in k:
                    got.append(f"{path}{k}={v}")
                walk(v, f"{path}{k}.", depth + 1)
        elif isinstance(o, list) and len(o) < 12:
            for i, v in enumerate(o): walk(v, f"{path}{i}.", depth + 1)
    walk(d, "", 0)
    return got


if __name__ == "__main__":
    a, (n, elem, field, value, out) = App(), sys.argv[1:6]
    a.post(f"/api/projects/{a.pid(n)}/activate")
    cls, name = elem.split("/")
    row = next(x for x in a.get(f"/api/network/{cls}") if x["name"] == name)
    print(n, elem, field, row[field], "->", value)
    a.put(f"/api/network/{cls}/{name}", {**row, field: float(value)})
    e7_chain.dump(a, n, out)
    for f in sorted(pathlib.Path(out).glob("*.json")):
        d = json.loads(f.read_text())
        if f.stem in ("generators", "links", "loads", "storage_units", "solver_config", "finance", "value_flows_cfg"): continue
        g = ages(d["body"])
        print(f"{f.stem:22}{d['http']} {'; '.join(g[:7]) if g else ('-- SAYS NOTHING' if d['http'] == 200 else short(d['body'], 160))}"[:330])
    code, r = a.get("/api/results/workbook.xlsx", ok=False)
    print("workbook", code, r if code != 200 else "exported")
