import subprocess,os,re
B=os.getcwd()+'/'  # run in pypsa-gui/backend
M=[('services/reports/chapters.py','"project_post_tax_npv_without_end_value"),','"project_pre_tax_npv_without_end_value"),'),
('services/reports/evidence.py','if _finite_number(inv.get("npv_without_end_value_eur")):','if False:'),
('services/chat_tools.py','pick("project_post_tax_npv_without_end_value", nd=2)','pick("project_post_tax_npv", nd=2)'),
('services/ic_counterfactual.py','if isinstance(bare, float) else {}','if False else {}'),
('services/results_workbook/overview.py','p.get(key) if none else None','None'),
('services/finance/replacements.py','in_money_of(base, tl.base_year, horizon - 1','in_money_of(base, tl.cod_year, horizon - 1'),
('services/finance/replacements.py','                    base = alive[-1].amount\n',''),
('services/business_case/verdict.py','    "project_npv_without_end_value",  # never the NPV alone (END-VALUE-1)\n',''),
('harness/run_handoff.py','if bare is not None:','if False:')]
env={**os.environ,'PYTHONPATH':B+':'+os.path.abspath('../..'),'SECRET_KEY':'m'*64}
for f,a,b in M:
    s=open(B+f).read(); assert s.count(a)==1,(f,a,s.count(a))
    try:
        open(B+f,'w').write(s.replace(a,b))
        r=subprocess.run(['/root/.venv-pypsa-gui/bin/python','-m','pytest','tests/test_finance_terminal_remaining_life.py','tests/test_campus_ic_replacements.py','tests/test_business_case_guided.py','tests/test_harness_run_eh_site_v4.py','-q','-x','--tb=no','-k','end_value or terminal or own_price or handed_over or second_figure or own_name'],cwd=B,env=env,capture_output=True,text=True)
        print('caught' if r.returncode==1 else 'SURVIVED/%d'%r.returncode,f,(re.findall(r'^FAILED (.*)',r.stdout,re.M) or ['-'])[0][:110],flush=True)
    finally: open(B+f,'w').write(s)
