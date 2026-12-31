import sys,json
old,new=sys.argv[1:]; f='pypsa-gui/backend/tests/fixtures/tariff_currency_pins.json'; raw=open(f,newline='').read(); d=json.loads(raw)
nl='\n' if raw.endswith('\n') else ''
dump=lambda x: json.dumps(x,indent=1)+nl
assert dump(d)==raw,'layout'
k='services/library/defaults_pack/versions/%s/tariffs.json:'
add={x.replace(k%old,k%new):v for x,v in d.items() if x.startswith(k%old)}; assert len(add)==2
last=[x for x in d if x.startswith(k%old)][-1]; out={}
for x,v in d.items():
    out[x]=v
    if x==last: out.update(add)
open(f,'w',newline='').write(dump(out))
