import re
R="pypsa-gui/backend/services/finance/investment_case_runner.py"
hunk=re.compile(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n",re.S)
s=open(R).read()
def f(m):
    a,b=m[1],m[2]
    if a.startswith("def case_rules"): return "def case_rules(commercial: dict | None, finance: dict | None = None, *, investment_moved: bool = False,\n               degradation: str | None = None) -> dict[str, int]:\n"
    if a.startswith("    `case_rules` is"): return "    `case_rules` is `case_rules(commercial, finance, …)`, present only when one of the app's rules\n"
    if "if rules :=" in a: return "    if rules := case_rules(commercial, finance, investment_moved=investment_moved, degradation=degradation):\n"
    if a.rstrip().endswith('"""'): a=a.rstrip()[:-3]+"\n"
    return a+b
s=hunk.sub(f,s); open(R,"w").write(s)
L="pypsa-gui/backend/services/study_chain/lifecycle_cost.py"; s=open(L).read(); s=hunk.sub(lambda m:m[2]+m[1],s); open(L,"w").write(s)
for p in ("pypsa-gui/backend/tests/qa_investment_case.py","pypsa-gui/backend/tests/test_finance_case_adapter.py"):
    s=open(p).read(); s=hunk.sub(lambda m:m[2],s); open(p,"w").write(s)
