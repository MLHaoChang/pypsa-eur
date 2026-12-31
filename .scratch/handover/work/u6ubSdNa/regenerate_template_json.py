import json,sys
sys.path.insert(0,"project_templates")
from project_templates import eh_templates as T
from services.library.defaults_pack.loader import load_defaults_pack
for d in sorted(T.BUILDERS):
    p=f"project_templates/{d}/eh_template.json"; t=open(p).read(); old=json.loads(t)
    fmt=lambda m:[json.dumps(m,indent=2,ensure_ascii=e,sort_keys=s)+n for e in(0,1) for s in(0,1) for n in("","\n")]
    k=[i for i,x in enumerate(fmt(old)) if x==t]; print(d,"format",k)
    if k: open(p,"w").write(fmt(json.loads(json.dumps(T.template_meta(d))))[k[-1]])
