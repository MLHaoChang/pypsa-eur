"""Second pass: survivors of the first pass, on the final code, with the new tests or the files that cover them."""
import sys, os, json, re
from pathlib import Path
R=Path('/home/user/pypsa-eur'); S=Path(__file__).parent; sys.path.insert(0,str(R/'scripts/coord')); os.chdir(R)
import mutants as m
B='pypsa-gui/backend/'; N='tests/test_gridspine_network_source.py'; D=str(S)+'/{wt}/tests/gridspine/'
want=[ # file, fragment of "orig → mutant", tests
 ('gridspine/drivers/year_study.py',"(element 1 dropped)",['../../tests/gridspine/test_network_source.py','../../tests/gridspine/test_freshness_record.py','../../tests/gridspine/test_run_freshness.py']),
 ('gridspine/drivers/year_study.py',"→ read_sha256 != network_sha256",['../../tests/gridspine/test_network_source.py']),
 (B+'services/gridspine_service.py',"if found is not None and found[0].state == 'none': → if False:",[N]),
 (B+'services/gridspine_service.py',"if not nc.is_file(): → if False:",[N]),
 (B+'services/gridspine_service.py',"has no saved network yet",[N]),
 (B+'services/saved_solve.py',"isinstance(detail, dict) and detail.get('message') → isinstance(detail, dict)",['tests/test_saved_run_state.py::test_a_job_error_is_a_sentence']),
 (B+'services/solver/partial_dispatch.py',"→ not _watched[id(n)].wrote",['tests/test_saved_run_state.py::test_a_copy_made_during_a_watched_solve_solves_for_itself']),
 (B+'services/solver/partial_dispatch.py',"sizes = sizes[sizes.index.isin(table.index)] → pass",['tests/test_saved_run_state.py::test_what_the_failed_solve_added_is_dropped']),
]
hand=[(B+'services/solver/partial_dispatch.py','        n.meta.clear()\n','',['tests/test_saved_run_state.py::test_what_the_failed_solve_added_is_dropped']),
 (B+'services/dispatch_status.py','        n.meta.pop(partial_dispatch.KEY, None)\n','',['tests/test_saved_run_state.py::test_clearing_the_dispatch_clears_the_mark']),
 (B+'services/campus_electrical_service.py','project.name, _sha256_file(nc), *read)','project.name, _sha256_file(nc))',['tests/test_saved_solve_gates.py::test_a_save_between_the_campus_check_and_its_load_is_refused'])]
jobs=[]
for f,frag,ts in want:
    hit=[(f"{f}:{ln}  {o} → {mu}",f,t,ts) for ln,o,mu,t in m.mutants((R/f).read_text(),m.changed_lines(f,'origin/master')) if frag in f"{o} → {mu}"]
    print(len(hit),frag[:60]); assert hit; jobs+=hit
for f,o,n,ts in hand:
    s=(R/f).read_text(); assert s.count(o)==1; jobs.append((f"HAND {f}: {o.strip()!r} → {n.strip()!r}",f,s.replace(o,n),ts))
json.dump(jobs,open(S/'jobs2.json','w')); print(len(jobs))
