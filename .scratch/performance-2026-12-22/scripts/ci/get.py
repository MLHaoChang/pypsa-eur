# ruff: noqa
import json, subprocess, os, zipfile, io
from concurrent.futures import ThreadPoolExecutor

runs = [
    50943344604,
    50938098581,
    50931822499,
    50929396844,
    50925002742,
    50921880573,
    50917198487,
    50908434709,
]


def g(a):
    p = f"art/{a[0]}-{a[1]}"
    os.makedirs(p, exist_ok=True)
    b = subprocess.run(
        ["gh", "api", f"repos/MLHaoChang/pypsa-eur/actions/artifacts/{a[2]}/zip"],
        capture_output=True,
    ).stdout
    try:
        zipfile.ZipFile(io.BytesIO(b)).extractall(p)
    except Exception as e:
        return (a, str(e), b[:200])


L = []
for r in runs:
    d = json.loads(
        subprocess.run(
            [
                "gh",
                "api",
                f"repos/MLHaoChang/pypsa-eur/actions/runs/{r}/artifacts?per_page=50",
            ],
            capture_output=True,
            text=True,
        ).stdout
    )
    L += [
        (r, a["name"].split("-")[3], a["id"])
        for a in d["artifacts"]
        if "shard" in a["name"]
    ]
print(len(L))
with ThreadPoolExecutor(6) as p:
    print([x for x in p.map(g, L) if x][:3])
