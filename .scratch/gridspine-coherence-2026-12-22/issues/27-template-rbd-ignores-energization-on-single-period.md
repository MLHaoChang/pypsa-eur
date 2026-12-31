# 27: The reliability template ignores a connection's energization schedule on single-period projects

Status: ready-for-agent; partly done (#3099), checked 2026-12-30; left: The fix is in, but the asked check that every shipped template without a schedule gives the same result as before is pinned for only the data-centre template.
Blocked by: 04

Found by GK A (67) on 2026-12-22. `template_rbd` takes a connection's full rating even where its energization schedule gives less. Issue 04 (condition S1) fixes the staged case only; a single-period project has the same fault.

Wanted: the capacity comes from the schedule in the period studied, with the same helper as 04. A project with no schedule gives the same result as before, checked on every shipped template.
Reviews: engine gatekeeper, second pass.
