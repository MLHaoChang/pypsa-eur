# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Investment step of one studied template with two asset libraries, both methods.

usage: invest_nine.py <folder> <template>. The folder holds lib_old.yaml, lib_new.yaml and
studied/<template>_run, the run folder `nine_sites.py` keeps. It writes to inv/.
"""

import pathlib
import shutil
import sys

from gridspine.drivers import campus_study as cs
from gridspine.schema.contracts import ContractError

folder, template = pathlib.Path(sys.argv[1]), sys.argv[2]
for method in cs.METHODS:
    out = {}
    for tag in ("old", "new"):
        run = folder / "inv" / f"{template}_{tag}_{method}"
        shutil.rmtree(run, ignore_errors=True)
        shutil.copytree(folder / "studied" / f"{template}_run", run)
        print("##", template, method, tag)
        try:
            out[tag] = cs.invest_campus(run, folder / f"lib_{tag}.yaml", method=method)
        except ContractError as exc:
            out[tag] = str(exc)
            print(exc)
            continue
        print(out[tag]["investment"].to_csv(index=False))
        print(out[tag]["cost"].to_csv(index=False))
    old, new = out["old"], out["new"]
    if isinstance(old, str) or isinstance(new, str):
        same = isinstance(old, str) and old == new
    else:
        same = all(old[k].equals(new[k]) for k in ("investment", "cost", "compliance"))
    print("==>", template, method, "identical" if same else "different")
