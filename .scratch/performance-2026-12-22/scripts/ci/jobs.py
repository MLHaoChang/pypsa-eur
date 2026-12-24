# ruff: noqa
import json, subprocess, sys, os
from concurrent.futures import ThreadPoolExecutor

S = sys.argv[1]
r = [
    x for p in (1, 2, 3) for x in json.load(open(f"{S}/runs{p}.json"))["workflow_runs"]
]
r = [x for x in r if x["conclusion"] in ("success", "failure")]


def f(x):
    o = subprocess.run(
        [
            "gh",
            "api",
            f"repos/MLHaoChang/pypsa-eur/actions/runs/{x['id']}/jobs?per_page=100",
        ],
        capture_output=True,
        text=True,
    )
    try:
        d = json.loads(o.stdout)
    except Exception:
        return None
    return dict(
        run=x["id"],
        event=x["event"],
        conc=x["conclusion"],
        created=x["created_at"],
        updated=x["updated_at"],
        sha=x["head_sha"],
        jobs=[
            dict(
                id=j["id"],
                name=j["name"],
                conc=j["conclusion"],
                created=j["created_at"],
                start=j["started_at"],
                end=j["completed_at"],
                steps=[
                    (s["name"], s["started_at"], s["completed_at"])
                    for s in j.get("steps", [])
                ],
            )
            for j in d["jobs"]
        ],
    )


with ThreadPoolExecutor(6) as p:
    out = [y for y in p.map(f, r) if y]
json.dump(out, open(f"{S}/jobs.json", "w"))
print(len(r), len(out))
