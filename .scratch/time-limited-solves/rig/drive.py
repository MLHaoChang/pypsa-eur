# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""mutation driver: drive.py <list|worker i n> ; same mutants as scripts/coord/mutants.py + call-site ones."""
import sys, os, re, time, signal, importlib.util, ast
from pathlib import Path
S = Path('/tmp/claude-0/s/985384511701/scratchpad')
i = int(sys.argv[2]) if sys.argv[1] == 'worker' else 0
W = S/'mut'/f'w{i}'
spec = importlib.util.spec_from_file_location('mm', W/'scripts/coord/mutants.py'); mm = importlib.util.module_from_spec(spec); spec.loader.exec_module(mm)
B = 'pypsa-gui/backend/services/'
FIRST = {
 'solver/stopped.py': 'survives_a_stop|readable_model|compared_with_another|finished_solve_is_kept|each_path|really_stopped|words|counts_the_windows',
 'solver/operational_gap.py': 'gap|reference|operational', 'solver/process_uc.py': 'binary_check', 'solver/myopic.py': 'myopic',
 'solver/objective.py': 'single_solve|failed_run_with|main_run|really', 'solver/operational.py': 'operational', 'solver/island.py': 'islanding',
 'adequacy/coupling.py': 'unsolved|words_when|first_value|budget|loop_round', 'adequacy/levers.py': 'lever', 'adequacy/redundancy.py': 'redundancy',
 'adequacy/eh_study.py': 'energy_hub', 'adequacy/dtc.py': 'island_', 'adequacy/sweep.py': 'kept_by|refused|passes_through|outage|frontier',
 'adequacy/sizing_loop_runner.py': 'sizing', 'adequacy/coupling_loop_runner.py': 'loop_round.*coupling', 'adequacy/margin_loop_runner.py': 'loop_round.*margin',
 'solver_service.py': 'rolling|operational|publishes|power_flow|counts_the', }
def sites():
    out = []
    for f in FIRST:
        p = W/(B+f); src = p.read_text(); lines = mm.changed_lines(p.relative_to(W), 'origin/master')
        ms = [(ln, o, m, t) for ln, o, m, t in mm.mutants(src, lines)]
        L = src.splitlines(keepends=True)
        for node in ast.walk(ast.parse(src)):   # unwrap each judge/optimum_only/refuse_stopped call
            if isinstance(node, ast.Call) and node.lineno in lines:
                name = getattr(node.func, 'attr', getattr(node.func, 'id', ''))
                if name in ('judge', 'optimum_only', 'refuse_stopped', '_no_solution_is_a_failure', 'ensure_link_port_frames') and node.args:
                    a = node.args
                    if name == 'ensure_link_port_frames': rep = 'None'
                    else:
                        star = [x for x in a if isinstance(x, ast.Starred)]
                        rep = ast.unparse(star[0].value) if star else '(status, condition)' if 'op_status' not in ast.unparse(node) else '(op_status, op_condition)'
                    raw = src.encode(); st = [0]
                    for l in raw.splitlines(keepends=True): st.append(st[-1]+len(l))
                    lo, hi = mm._span(raw, st, node)
                    t = (raw[:lo]+f'({rep})'.encode()+raw[hi:]).decode(); ast.parse(t)
                    ms.append((node.lineno, f'{name}(…)', f'call removed', t))
                    if name == 'judge' and f.endswith('stopped.py'): pass
        out += [(f, *m) for m in ms]
    return out
todo = sites()
if sys.argv[1] == 'list':
    from collections import Counter
    print(len(todo), Counter(t[0] for t in todo)); [print(t[0], t[1], t[2][:60], '→', t[3][:60]) for t in todo if t[3]=='call removed']; sys.exit()
os.chdir(W/'pypsa-gui/backend'); sys.path[:0] = [str(W/'pypsa-gui/backend'), str(W)]
os.environ['PYTHONPATH'] = f"{W}/pypsa-gui/backend:{W}"
ids = [x for x in (S/'ids.txt').read_text().split('\n') if x]
import pytest, pypsa, linopy, highspy, fastapi, sqlalchemy, fastapi.testclient, scipy.stats, matplotlib  # third party only, app modules load in the child
assert not any(m == 'services' or m.startswith('services.') for m in sys.modules)
def run(order, limit):
    log = S/'mut'/f'log{i}.txt'; pid = os.fork()
    if pid == 0:
        os.setsid(); sys.dont_write_bytecode = True
        fd = os.open(log, os.O_CREAT|os.O_TRUNC|os.O_WRONLY); os.dup2(fd, 1); os.dup2(fd, 2)
        rc = 99
        try: rc = int(pytest.main(['-x', '-p', 'no:cacheprovider', *order]))
        finally: sys.stdout.flush(); os._exit(rc)
    t = time.time()
    while time.time()-t < limit:
        p, st = os.waitpid(pid, os.WNOHANG)
        if p: rc = os.waitstatus_to_exitcode(st); m = re.search(r'^(?:FAILED|ERROR) (\S+)', log.read_text(errors='replace'), re.M); return rc, m and m.group(1).split('::')[-1]
        time.sleep(.1)
    os.killpg(pid, signal.SIGKILL); os.waitpid(pid, 0); return 'TIMEOUT', None
res = S/'mut'/f'res{i}.txt'
def say(s):
    with res.open('a') as h: h.write(s+'\n')
if i < 4 and '--base' in sys.argv:
    say(f'BASE {run(ids, 600)}'); sys.exit()
claim = S/'mut/claim'; claim.mkdir(exist_ok=True)
for k, (f, ln, o, m, text) in enumerate(todo):
    try: (claim/str(k)).mkdir()
    except FileExistsError: continue
    p = W/(B+f); orig = p.read_bytes()
    for c in (p.parent/'__pycache__').glob(p.stem+'.*'): c.unlink()
    order = sorted(ids, key=lambda x: not re.search(FIRST[f], x))
    t = time.time()
    try: p.write_text(text); rc, first = run(order, 600)
    finally: p.write_bytes(orig)
    v = {0: 'SURVIVED', 1: 'KILLED'}.get(rc, f'OTHER{rc}')
    say(f'{v} {f}:{ln} {o[:90]} → {m[:90]} [{first}] {time.time()-t:.0f}s')
say('DONE')
