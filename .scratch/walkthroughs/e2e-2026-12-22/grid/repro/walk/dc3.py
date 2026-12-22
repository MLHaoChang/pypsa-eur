# ruff: noqa: E402, E731, F403, F405, F811, F841
from api import *

print("save", str(call("POST", "/projects/gdc", {}))[:250])
s, d = call("POST", "/campus-electrical/gdc/draft", {"overwrite": True})
print("draft", s, str(d)[:300])
s, st = call("GET", "/campus-electrical/gdc")
print(st["profiles"], st["skipped"])
open("campus.yaml", "w").write(st["campus_yaml"] or "")
print("run", str(call("POST", "/campus-electrical/gdc/run", {}))[:400])
