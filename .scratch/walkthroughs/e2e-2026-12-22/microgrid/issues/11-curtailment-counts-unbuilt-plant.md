# Curtailment counts plant that is not built yet

Status: done (#3137); merged 2026-12-23, checked against master 2026-12-30
Severity: major
Area: microgrid (e2e walkthrough 2026-12-22)

`services/results/curtailment.py:30-79`, same fallback in `services/compare/curtailment.py` (read only). Staged microgrid: 885,552 MWh shown, built plant 619,159; `pv_new_2030` curtails 72,653 MWh in 2027. Feeds Load shape 'Excess'. `repro/export/facts.py`. ~10 lines each.
