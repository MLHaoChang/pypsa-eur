import sys,docx
from docx.table import Table; from docx.text.paragraph import Paragraph
d=docx.Document(sys.argv[1])
for el in d.element.body:
    if el.tag.endswith('}p'):
        p=Paragraph(el,d); t=p.text.strip()
        if t: print(('#### ' if p.style.name.startswith('Head') else '')+t[:700])
        if 'graphic' in el.xml if hasattr(el,'xml') else False: print('[IMG]')
    elif el.tag.endswith('}tbl'):
        for r in Table(el,d).rows: print('  | '+' | '.join(c.text.strip()[:90] for c in r.cells))
