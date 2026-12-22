# ruff: noqa
import subprocess, time, urllib.request, sys
from pathlib import Path

S = Path("/tmp/perf")
PY = "/home/user/pypsa-eur/.pixi/envs/test/bin/python"
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for i in range(int(sys.argv[1])):
    t = time.monotonic()
    p = subprocess.Popen(
        [PY, str(S / "run/serve.py"), str(S / "run/store"), "8911", str(S / "fe/dist")],
        stdout=subprocess.DEVNULL,
        stderr=open(S / "out/cold.log", "a"),
    )
    while True:
        if p.poll() is not None:
            sys.exit("server died")
        try:
            if op.open("http://127.0.0.1:8911/api/health", timeout=1).status == 200:
                break
        except Exception:
            time.sleep(0.05)
    print(f"cold start {i + 1}: {time.monotonic() - t:.2f}s", flush=True)
    p.terminate()
    p.wait(30)
