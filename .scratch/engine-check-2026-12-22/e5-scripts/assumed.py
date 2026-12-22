import pickle,json,io,re,openpyxl
from models.finance import InvestmentCaseReport
from services.finance.export_xlsx import build_workbook
from services.reports import chapters as K
o=pickle.load(open("/tmp/e5/out/eh_ipp_hybrid.pkl","rb")); b=o["report"].get("report",o["report"]); s=json.dumps(b)
print("report JSON mentions of 'assumed':",len(re.findall("assumed",s)),[s[max(0,m.start()-80):m.end()+60] for m in re.finditer("assumed",s)][:4])
M=InvestmentCaseReport.model_validate({k:v for k,v in b.items() if k in InvestmentCaseReport.model_fields}); wb=openpyxl.load_workbook(io.BytesIO(build_workbook(M))); hit=[(w.title,c.coordinate,str(c.value)[:120]) for w in wb for r in w.iter_rows() for c in r if isinstance(c.value,str) and re.search("assum",c.value,re.I)]; print("workbook",len(hit),hit[:6])
wacc=[(w.title,c.coordinate,str(r[0].value)) for w in wb for r in w.iter_rows() for c in r if c.value in(0.07,)]; print("0.07 shown in the workbook at",wacc[:8])
p=K.investment_payload(b); print("chapter",[x for x in K.investment_disclosures(p)],"assum" in json.dumps(p).lower())
