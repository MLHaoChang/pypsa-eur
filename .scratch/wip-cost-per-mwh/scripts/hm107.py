import subprocess,sys,os
R="/tmp/claude-0/s/349824521385/scratchpad/wt-chk"; B=R+"/pypsa-gui/backend"
env={**os.environ,"PYTHONPATH":B+":"+R,"OMP_NUM_THREADS":"1"}
L="services/commercial/lp_bindings.py"; G="services/commercial/gap.py"; BI="services/commercial/billing.py"; F="services/results/finance_case.py"
M=[(L,"if len(labels) == 12 and all_months(labels):","if len(labels) == 12:"),
(L,"if len(labels) == 12 and all_months(labels):","if all_months(labels):"),
(L,".days_in_month * 24.0)\n               for m in labels}",".days_in_month * 0 + 720.0)\n               for m in labels}"),
(L,"weights[months == m].sum() /","float((months == m).sum()) /"),
(L,"float(12.0 * (c / total))","float(12.0 / len(labels))"),
(L,"if _whole_year(w[sel]) and (shares","if (shares"),
(L,"if _year_estimated(factors) else []","if factors else []"),
(L,"not _year_estimated(demand_month_factors(n, cfg))","not demand_month_factors(n, cfg)"),
(L,'"less than 0.01" if f < 0.005 else ',''),
(L,'out.append(said if p == "_" else f"{p}: {said}")','out.append(said)'),
(G,"and factors and item.id not in seasonal","and factors"),
(BI,"v * by_month.get(m, 1.0)","v"),
(BI,"~mine, lines","mine, lines"),
(F,"if shares and (fin.annualise or _lp.all_months(shares)):","if shares and fin.annualise:"),
(F,"if shares and (fin.annualise or _lp.all_months(shares)):","if shares:"),
(F,"before = 1.0 if full else 12.0 / len(by_month)","before = 12.0 / len(by_month)"),
(F,"(full or not all(monthly.values())) and any(","any("),
(F,"            _month_shares(n, parsed, fin), _monthly_items(parsed.import_tariff))","            {}, _monthly_items(parsed.import_tariff))"),
(F,"monthly[item] = 1.0","monthly[item] = 2.0"),
]
sel=[int(x) for x in sys.argv[1:]] or range(len(M))
for i in sel:
    f,a,b=M[i]; p=B+"/"+f; s=open(p).read(); assert s.count(a)==1,(i,a,s.count(a))
    open(p,"w").write(s.replace(a,b))
    try:
        t=["tests/test_demand_charge_full_year.py","tests/test_billing_gap.py"] if f in(L,G) else ["tests/test_finance_case_monthly_items.py"]
        if f==L: t.append("tests/test_finance_case_monthly_items.py")
        r=subprocess.run([sys.executable,"-m","pytest","-q","-x","-p","no:cacheprovider","-W","ignore",*t],cwd=B,env=env,capture_output=True,text=True)
        k=[l for l in r.stdout.splitlines() if l.startswith("FAILED")]
        print(i,"KILLED" if r.returncode else "SURVIVED",a[:60],"->",b[:50],k[:1],flush=True)
    finally: open(p,"w").write(s)
print("END")
