# ruff: noqa
"""Numbers and words that differ between two dumps, per reader.   python e7_diff.py <dump a> <dump b> [reader…]"""
import json, pathlib, sys
SKIP = ("_at", "hash", "digest", "duration", "elapsed", "seconds", "revision", "run_id", "job_id", "report_id", "fingerprint", "solve_time", "wall", "stamp", "sha")


def flat(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if not any(k.endswith(s) or s in k for s in SKIP): yield from flat(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o): yield from flat(v, f"{path}[{(v.get('name') or v.get('id') or v.get('carrier') or i) if isinstance(v, dict) else i}]")
    else: yield path, o


A, B = map(pathlib.Path, sys.argv[1:3])
for f in sorted(A.glob("*.json")):
    if sys.argv[3:] and f.stem not in sys.argv[3:]: continue
    x, y = (dict(flat(json.loads((d / f.name).read_text()))) for d in (A, B))
    diff = []
    for k in sorted(x.keys() | y.keys()):
        u, v = x.get(k, "absent"), y.get(k, "absent")
        if isinstance(u, (int, float)) and isinstance(v, (int, float)) and abs(u - v) <= 1e-6 * max(1, abs(u), abs(v)): continue
        if u != v: diff.append(f"{k}: {str(u)[:70]} -> {str(v)[:70]}")
    print(f"{f.stem:22}{'same' if not diff else f'{len(diff)} differ'}")
    for d in diff[: (60 if sys.argv[3:] else 4)]: print("      ", d)
