import json,os,re,shutil,subprocess,sys,glob
H=os.path.dirname(os.path.abspath(__file__));os.chdir(H);sys.path.insert(0,H)
import page4 as P
rd=lambda f:open(f).read()
OUT=sys.argv[1]
j=json.loads(rd('legacy.json'))
for k in ('YT','DIF','UO_','YRO_'): j.pop(k,None)
keep={k:j[k] for k in ('GS','ADD','UO','FM','SC0','RDY','V0','STR','SETT','SX','SXR','TL','AT','RD0','RVS','RV2','MON')}
def r3(o): return {k:r3(v) for k,v in o.items()} if isinstance(o,dict) else [r3(v) for v in o] if isinstance(o,list) else o
blob=json.load(open('../blob-map.json')) if os.path.exists('../blob-map.json') else {}
js='const N=x=>Number(String(x).replace(",","."))||0;const LG='+json.dumps(keep,ensure_ascii=False,separators=(',',':'))+',TB='+rd('tb.json')+',SZ7='+json.dumps(json.load(open('sizes.json')),separators=(',',':'))+',GEO='+rd('geo.json')+',BLOBS='+json.dumps(blob)+';\n'
fn=rd('legacyfn.js')
js+=fn+'\n'+'\n'.join(rd(f) for f in ['data.js','reg.js','logic.js','proj.js','lib.js','boards.js','app1.js','app2.js','app3.js','app4.js','app5a.js','app5.js','app6.js'])
open('app.full.js','w').write(js)
subprocess.run(['node','--check','app.full.js'],check=False) if False else None
def doc(body,js,w,h,title,css=True,helm=True):
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
{(P.CSS+P.CSS2) if css else 'body{margin:0}'}
</style>
</helmet>
{body}
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":{w},"height":{h}}}{',"board":{"editor":null}' if css else ''}}}'>
{js}
</script>
</body>
</html>
'''
B=json.load(open('boards.json')) # rows of [name,title,w,h]
shutil.rmtree(OUT,ignore_errors=True);os.makedirs(OUT+'/img')
boards={};order=[];y=0
for row in B:
    x=0;mh=0
    for n,t,w,h in row['b']:
        f=n+'.dc.html'
        open(f'{OUT}/{f}','w').write(doc(P.BODY,js,w,h,t) if n=='Main' else doc(f'<dc-import name="Main" board="{n}" hint-size="{w}px,{h}px"></dc-import>','class Component extends DCLogic{renderVals(){return {}}}',w,h,t,False))
        boards[f]=dict(x=x,y=y,w=w,h=h,title=t,expand='fill',is_interactive=True);order.append(f);x+=w+80;mh=max(mh,h)
    y+=mh+260
notes={};y=0
for i,row in enumerate(B):
    notes[f'n{i}']=dict(x=0,y=y-130,text=row['g'],kind='title1',maxW=2400);y+=max(b[3] for b in row['b'])+260
json.dump({"v":3,"title":"GridSpine start pages","launch":{"view":"canvas"},"pages":[],"boards":boards,"order":order,"notes":notes,"designSystems":[]},open(OUT+'/canvas.json','w'),ensure_ascii=False,indent=1)
for f in glob.glob('web/*.webp'):
    n=os.path.basename(f)
    if n[:-5] not in blob: shutil.copy(f,OUT+'/img/'+n)
tot=sum(os.path.getsize(os.path.join(d,f)) for d,_,fs in os.walk(OUT) for f in fs);print(len(boards),'pages',round(tot/1e6,2),'MB, app',round(os.path.getsize(OUT+'/Main.dc.html')/1e3),'KB')
