"""Every harness module can be the first one imported.

A circular import only fails for the module that starts the circle, so a suite
that imports the harness through its usual entry points never sees it.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys

BACKEND = pathlib.Path(__file__).resolve().parents[1]

# One process: before each import it drops every module loaded from the backend
# and gridspine, so the third-party packages load once.
_IMPORT_EACH_ALONE = """
import importlib, pathlib, sys, traceback

backend = pathlib.Path(sys.argv[1])
names = [
    ".".join(p.relative_to(backend).with_suffix("").parts).removesuffix(".__init__")
    for p in sorted((backend / "harness").rglob("*.py"))
]
assert "harness.edit_card" in names
# gridspine goes too: it holds the netCDF lock its first importer set
ours = (str(backend), str(backend.parents[1] / "gridspine"))
failed = 0
for name in names:
    for key, mod in list(sys.modules.items()):
        if str(getattr(mod, "__file__", None) or "").startswith(ours):
            del sys.modules[key]
    try:
        importlib.import_module(name)
    except Exception:
        failed += 1
        print(name, traceback.format_exc(limit=-3), sep="\\n")
print(f"{len(names)} modules, {failed} failed")
sys.exit(bool(failed))
"""


def test_every_harness_module_imports_on_its_own():
    done = subprocess.run(
        [sys.executable, "-c", _IMPORT_EACH_ALONE, str(BACKEND)],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr[-2000:]
