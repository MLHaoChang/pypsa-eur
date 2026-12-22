# ruff: noqa
"""Second process booting on the same store while the first solves. usage: reboot.py (starts 8771, 8772 on data4)"""

import subprocess, time
from lib import *

pid = None
subprocess.run([str(S / "serve.sh"), "8771", "data4", "1"], check=True)
a = int((S / "data4/pid").read_text())
b = None
try:
    c = login(8771, "data4")
    ids = {
        p: c.post("/api/simulation/queue", json={"project_id": p}).json()["id"]
        for p in ("p_eh_microgrid_staged", "p_eh_h2_hub_staged")
    }
    time.sleep(3)
    v = lambda c: {
        p: next(
            (
                j["status"]
                for j in c.get("/api/simulation/queue").json()["jobs"]
                if j["id"] == i
            ),
            None,
        )
        for p, i in ids.items()
    }
    print("A before B boots", v(c))
    subprocess.run([str(S / "serve.sh"), "8772", "data4", "1"], check=True)
    b = int((S / "data4/pid").read_text())
    d = login(8772, "data4")
    t = time.time()
    while time.time() - t < 60:
        print(round(time.time() - t), "A", v(c), "B", v(d), flush=True)
        time.sleep(5)
    print(
        (S / "data4/server.log").read_text().count("boot reconciliation"),
        [
            l
            for l in (S / "data4/server.log").read_text().splitlines()
            if "reconciliation" in l
        ],
    )
finally:
    import os, signal

    for x in (a, b):
        if x:
            os.kill(x, signal.SIGTERM)
