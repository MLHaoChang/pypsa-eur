# ruff: noqa  (audit repro script, run by hand)
import json
import sys

d = json.load(open(sys.argv[1]))


def w(o, ind=0):
    if isinstance(o, dict):
        t = o.get("type") or o.get("kind")
        if "blocks" in o:
            print(
                "  " * ind,
                "##",
                o.get("title") or o.get("heading") or o.get("id"),
                o.get("status"),
                "",
            )
            [w(b, ind + 1) for b in o["blocks"]]
        else:
            print(
                "  " * ind,
                json.dumps(
                    {k: v for k, v in o.items() if k not in ("provenance",)},
                    default=str,
                )[:1200],
            )
        for k in ("sections", "children"):
            [w(x, ind + 1) for x in o.get(k, [])]


print(d.keys())
[w(s) for s in d["sections"]]
print("TABLES")
for k, t in (
    d["tables"].items() if isinstance(d["tables"], dict) else enumerate(d["tables"])
):
    print("--", k, json.dumps(t)[: int(sys.argv[2]) if len(sys.argv) > 2 else 1200])
