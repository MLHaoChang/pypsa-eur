import json,sys,subprocess
sys.path.insert(0,'.')
from services.reports import assemble, docx_writer, evidence as E, integrated_design_chapter as D
d=json.load(open('../frontend/src/pages/results/__fixtures__/integratedDesign.json')); out=sys.argv[1]
for name in sys.argv[2:] or d:
    ev=E.collect_evidence(study_report=None,eh_report=None,worksheet=None,no_reliability=True,integrated_design=d[name])
    png=D.png(ev); pngs={D.FIGURE_ID:png} if png else {}
    doc=assemble.evidence_only_document(ev,title=name,report_id='r1',figure_pngs=pngs)
    open(f'{out}/{name}.docx','wb').write(docx_writer.render_document_docx(doc,figure_bytes=pngs))
    print(name,[s.section_id for s in doc.sections][:3],len(doc.tables),bool(png))
