# ruff: noqa
"""E7, SOURCE-FLAG-1: every value of the drafted campus file by its own source tag.   python e7_sources.py <dump dir>…"""
import collections, json, pathlib, sys, yaml
seen = collections.defaultdict(lambda: collections.defaultdict(list)); bare = collections.defaultdict(list)
def walk(o, path, p):
    if isinstance(o, dict):
        if "value" in o and "source" in o:
            seen[(path, str(o["source"]))][p].append(o["value"]); return
        for k, v in o.items():
            walk(v, f"{path}.{k}" if path.count(".") != 1 or path.split(".")[-1] in ("pcc", "settings") else f"{path}.*.{k}" if False else f"{path}.{k}", p)
    elif isinstance(o, list):
        for v in o: walk(v, path + "[]", p)
    elif isinstance(o, (int, float)) and not isinstance(o, bool): bare[path].append((p, o))
for d in map(pathlib.Path, sys.argv[1:]):
    c = yaml.safe_load(json.loads((d / "campus.json").read_text())["body"]["campus_yaml"])["campus"]
    for sec, body in c.items():
        if isinstance(body, dict) and sec not in ("pcc",) and all(isinstance(v, dict) for v in body.values()):
            for name, item in body.items(): walk(item, f"{sec}[{item.get('kind', '') if not isinstance(item.get('kind'), dict) else item['kind'].get('value')}]", d.name)
        else: walk(body, sec, d.name)
for (path, src), by in sorted(seen.items(), key=lambda x: (x[0][1], x[0][0])):
    print(f"{src:14}{path:44}", {p: sorted({str(v)[:12] for v in vs})[:4] for p, vs in by.items()})
print("NO SOURCE TAG"); [print("  ", k, sorted({str(v) for v in vs})[:4]) for k, vs in sorted(bare.items())]
