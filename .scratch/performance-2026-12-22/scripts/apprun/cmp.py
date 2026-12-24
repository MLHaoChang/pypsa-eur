# ruff: noqa
import json

G = lambda t, g: json.load(open(f"out/{t}.{g}.json"))
runs = {
    "eh_microgrid_staged": [
        "base",
        "b2",
        "digest",
        "yaml",
        "island",
        "memo",
        "ship",
        "all",
        "all2",
    ],
    "eh_datacenter_staged": ["base", "b2", "all", "all2"],
    "eh_h2_hub_staged": ["base", "b2", "all"],
}
for t, gs in runs.items():
    print("##", t)
    ds = {}
    for g in gs:
        try:
            ds[g] = G(t, g)
        except Exception as e:
            print(g, repr(e))
    print("stage".ljust(18), *(g.rjust(8) for g in ds))
    first = next(iter(ds.values()))
    if t == "eh_microgrid_staged":
        print({k: type(v).__name__ for k, v in first.items()})
    for k in [
        "solve",
        "mc",
        "study",
        "campus",
        "reads",
        "reads_again",
        "report_build",
        "report_docx",
        "workbook_results",
        "workbook_network",
        "reopen_solved",
    ]:

        def w(d):
            for c in (d.get("stages", {}), d):
                if (
                    isinstance(c, dict)
                    and isinstance(c.get(k), dict)
                    and "wall" in c[k]
                ):
                    return c[k]["wall"]
            if isinstance(d.get("stages"), list):
                for x in d["stages"]:
                    if x.get("stage") == k or x.get("name") == k:
                        return x["wall"]

        print(k.ljust(18), *(str(w(d)).rjust(8) for d in ds.values()))
    for g, d in ds.items():
        print(
            g,
            d.get("objective"),
            d.get("solve_hash"),
            d.get("study", {}).get("report_hash"),
            (d.get("campus_hash") or [0])[0],
            d.get("calls"),
        )
