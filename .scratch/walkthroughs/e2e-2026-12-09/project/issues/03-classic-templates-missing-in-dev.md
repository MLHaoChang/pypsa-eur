# 03 The four classic templates list as available but are not built in a dev checkout

Status: needs-triage (rechecked 2026-12-22: still present); partly done (#3292), checked 2026-12-30; left: Three classic examples are now built on demand, but Belgium is still listed as available in a developer checkout where it is not built.

Step 4, shots/15-tpl-click. `*.nc` is gitignored, so `project_templates/{3bus,ieee14,belgium,ieee39}/network.nc` exist only after `_build.py`. The New project dialog lists them (`TEMPLATES[].available` is a static list) and a click ends in a 404 toast "example network has not been built in this installation". Belgium also needs a workflow output, so `_build.py` skips it here. After running `_build.py` the other three work.

Why it matters: a fresh dev or CI checkout shows broken tiles. Suggested fix: the template list endpoint reports which `network.nc` exist and the dialog marks the rest "soon" (the dialog text already promises that), or the boot script runs `_build.py`. Touches `routers/projects.py`, so GK B.

