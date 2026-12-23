# ruff: noqa: UP031, F811, E402
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

root = Path("/home/user/wt-rr-tests")
S = Path(os.environ["S"])
sys.path.insert(0, str(root / "scripts/coord"))
import importlib.util

sp = importlib.util.spec_from_file_location(
    "af", root / "scripts/coord/affected-tests.py"
)
af = importlib.util.module_from_spec(sp)
sp.loader.exec_module(af)
os.chdir(root)
tests = af.affected(root, af.changed_files(root, "origin/master"))
done = {
    l.split()[0]
    for l in open(root / ".scratch/claude-real-rate-1/affected-tests.txt")
    if l.startswith("tests/")
}
order = [t for t in tests if t not in done] + [t for t in tests if t in done]
out = S / "affected.txt"
out.write_text(
    f"# affected-tests on 6590ef4e {time.strftime('%F %T')} {len(order)} files\n"
)
os.environ["PYTHONPATH"] = ""


def one(t):
    env = dict(
        os.environ,
        PYTHONPATH=f"{root}:{root}/pypsa-gui/backend:{S}/plug",
        PYTEST_ADDOPTS="-p copyspy",
        COPYSPY_LOG=str(S / "copyspy.log"),
    )
    t0 = time.time()
    log = S / "tlogs" / (Path(t).name + ".log")
    log.parent.mkdir(exist_ok=True)
    with open(log, "w") as fh:
        r = subprocess.run(
            [
                "/root/.venv-pypsa-gui/bin/python",
                "-m",
                "pytest",
                "-q",
                "-p",
                "no:cacheprovider",
                "--tb=short",
                "-rfE",
                t,
            ],
            cwd=root / "pypsa-gui/backend",
            env=env,
            stdout=fh,
            stderr=subprocess.STDOUT,
        )
    return f"{t}  {'PASS' if r.returncode == 0 else 'FAIL'}  {time.time() - t0:.0f}s"


with ThreadPoolExecutor(3) as ex:
    for f in as_completed([ex.submit(one, t) for t in order]):
        with out.open("a") as fh:
            fh.write(f.result() + "\n")
with out.open("a") as fh:
    fh.write("DONE\n")
