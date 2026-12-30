import json,datetime
B={'cc':'944a13e935446f15f75133cb8d91c863','dc':'1b8ba3703512485001a77f88e885f843','dcs':'cb10808fa486214d67ebea198d404380','h2':'32db483398c41569de1a93d1148e27a0','h2s':'1a46206aa3febc6240302808d1b487b1','ipp':'86b838966c62adb4c3be27d2d382a73a','mg':'c90d629dac0438f4a1003201f781f958','mgs':'4f84a23cad8dde33be10117836e793e5','nh3':'520c3b96475f10eb0c74eacec8511215','own':'02269df3cfe613d5e64dfeb555b3a728'}
import sys
if len(sys.argv)<2: B.update({'dcs': '65dd6fcd396f1eab6a1fb5e2a52b6004', 'dc': '65dd6fcd396f1eab6a1fb5e2a52b6004', 'nh3': '8431efcc93038fe480c32bbe3847fcc5', 'h2': '8431efcc93038fe480c32bbe3847fcc5', 'mg': 'e04d6e32e25f30c922455a1b219eda66', 'mgs': 'e04d6e32e25f30c922455a1b219eda66', 'cc': 'e5b0b346983f73537b40919cad8c9ab0', 'ipp': '1a3a0ff31984f4707742cff1296b6dd4', 'own': '1283e69a38fa7a6ffdd8ea78b8437e46'})
B.update({'port':'9dae38767f6dcea12deed694af2e0e33','plant':'db1fe43bb7b58d99ac97e8d876e240be','depot':'7e5bf938413c0600d4ebbf5d090f5c87'})
u=lambda k:'/_blob/'+B[k]
head=lambda t:f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{t}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
<style>
body{{margin:0;background:#fff}}
a{{color:#222}}a:hover{{color:#a8000f}}
button{{font-family:inherit}}
button:focus-visible,a:focus-visible{{outline:3px solid #2f6db0;outline-offset:2px}}
</style>
</helmet>
'''
F="font-family:Inter,system-ui,sans-serif;color:#222"
top=lambda right:f'''<header style="display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between;padding:16px 40px;border-bottom:1px solid #e3e5e7">
<div style="display:flex;gap:12px;align-items:center"><div aria-hidden="true" style="width:32px;height:32px;border-radius:8px;background:#d0021b;color:#fff;font-weight:700;display:flex;align-items:center;justify-content:center">G</div><span style="font-size:16px;font-weight:600">GridSpine</span></div>
{right}</header>
'''
card='''<sc-for list="{{items}}" as="t" hint-placeholder-count="6">
<article style="border:1px solid #dfe3e6;border-radius:12px;overflow:hidden;display:flex;flex-direction:column;background:#fff">
<img src="{{t.img}}" alt="{{t.alt}}" style="width:100%;aspect-ratio:16/10;object-fit:cover;display:block;background:#eef2f4">
<div style="padding:16px 18px 18px;display:flex;flex-direction:column;gap:10px;flex:1">
<h2 style="margin:0;font-size:17px;line-height:1.3;font-weight:600">{{t.name}}</h2>
<p style="margin:0;font-size:14px;line-height:1.5;color:#4d555b;flex:1">{{t.text}}</p>
<p style="margin:0;font-size:13px;color:#5c646a">Example site: {{t.site}}</p>
<a href="Setup.dc.html" aria-label="{{t.use}}" style="align-self:flex-start;display:inline-flex;align-items:center;min-height:44px;padding:0 18px;border-radius:8px;border:1px solid #9aa3a9;color:#222;font-size:14px;font-weight:600;text-decoration:none">{{t.btn}}</a>
</div></article></sc-for>'''
T=[('dc','Data centre','Grows over many years behind a limited grid connection, and must keep running through outages at every step.','Frankfurt-Griesheim, cleared industrial land',None,'dcs','Data centre with three halls, roof solar, gensets, batteries and a substation','Use this example'),
('port','Port','Runs cranes, buildings and trucks, supplies ships at the quay with power, and makes e-methanol as ship fuel.','not chosen yet',None,'port','Container terminal with cranes and a ship, fuel tanks, a small fuel plant and a tanker','Use this example'),
('plant','Industrial plant','Needs power and process heat around the clock: which boilers, heat pumps or combined units keep it running?','not chosen yet',None,'plant','Factory with boiler house, chimneys, pipe bridge, tanks and cooling units','Use this example'),
('h2','Hydrogen and ammonia hub','Makes hydrogen from wind and solar power. Choose what you deliver: hydrogen, ammonia, or both.','Brunsbüttel, industrial port',None,'nh3','Port plant with electrolyser hall, ammonia tanks, wind turbines and a ship','Use this example'),
('mg','Island microgrid','An island with growing demand that must keep its hospital running without the cable to the mainland.','Tilos, Greece',None,'mgs','Island with houses, a hospital, wind turbines, solar and planned additions','Use this example'),
('cc','Mining concentrator','Grinds more ore every few years on a weak grid connection.','Near Calama, Chile',None,'cc','Open pit, ore pile, mill building and thickeners in a desert','Use this example'),
('ipp','Wind and solar with battery','Sells power through one grid connection: how large should the battery be?','Brandenburg, open land',None,'ipp','Wind farm, solar field, battery and substation in open fields','Use this example'),
('depot','Truck charging depot','Charges electric trucks behind a limited grid connection, with batteries and solar.','not chosen yet',None,'depot','Charging yard with solar roofs, trucks, batteries and a substation','Use this example'),
('own','Your own site','A hospital, office, campus or anything else: enter what it needs and its grid connection, or upload a filled workbook.','you choose the location',None,'own','Site with a factory, a hospital, an office building and a warehouse','Set up my site')]
js='[\n'+',\n'.join('{id:%s,name:%s,text:%s,site:%s,a:%s,b:%s,alt:%s,btn:%s}'%tuple(json.dumps(x,ensure_ascii=False) for x in(i,n,t,s,u(a) if a else None,u(b) if b else None,alt,bt)) for i,n,t,s,a,b,alt,bt in T)+'\n]'
main=head('Choose an example'+(', drawn pictures' if len(sys.argv)>1 else ''))+f'<div style="{F};background:#fff">'+top('<a href="Home.dc.html" style="font-size:14px;padding:12px 0">Back to projects</a>')+'''<main style="max-width:1240px;margin:0 auto;padding:40px 40px 56px;display:flex;flex-direction:column;gap:28px">
<div style="display:flex;flex-direction:column;gap:8px"><h1 style="margin:0;font-size:30px;line-height:1.2;font-weight:650;letter-spacing:-.01em">What do you want to plan?</h1>
<p style="margin:0;font-size:16px;line-height:1.5;color:#4d555b;max-width:62ch">One example per kind of site. Load, grid and the years you plan for are set in the next step.</p></div>
<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr));gap:24px">'''+card+f'''</div>
</main></div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":1320,"height":1720}}}}'>
const T='''+js+''';
class Component extends DCLogic { renderVals(){ return {items:T.map(t=>({...t,img:t.b,use:t.btn+': '+t.name}))}; } }
</script>
</body>
</html>
'''
open(sys.argv[1] if len(sys.argv)>1 else 'Main.dc.html','w').write(main)
P=[('Campus North','dcs','Goal reached','#1f6b3a','#e7f3ea','The recommended design is ready to compare.','Open result'),
('Island supply','mg','Goal missed','#a14c00','#fdf0e2','The battery is empty before the longest outage ends.','See what is missing'),
('Port hydrogen','h2','Not run yet','#4d555b','#eef0f1','2 values are still assumed: fuel price, grid price.','Continue')]
pc=''.join(f'''<article style="border:1px solid #dfe3e6;border-radius:12px;overflow:hidden;display:flex;flex-direction:column;background:#fff"><img src="{u(k)}" alt="" style="width:100%;aspect-ratio:16/10;object-fit:cover;display:block"><div style="padding:16px 18px 18px;display:flex;flex-direction:column;gap:10px;flex:1"><div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between"><h3 style="margin:0;font-size:17px;font-weight:600">{n}</h3><span style="font-size:13px;font-weight:600;color:{c};background:{bg};padding:4px 10px;border-radius:6px">{s}</span></div><p style="margin:0;font-size:14px;line-height:1.5;color:#4d555b;flex:1">{t}</p><button style="align-self:flex-start;min-height:44px;padding:0 16px;border-radius:8px;border:1px solid #9aa3a9;background:#fff;color:#222;font-size:14px;font-weight:600;cursor:pointer">{b}</button></div></article>''' for n,k,s,c,bg,t,b in P)
ways=''.join(f'<a href="{h}" style="text-decoration:none;display:flex;flex-direction:column;gap:6px;border-top:2px solid #222;padding:14px 0"><span style="font-size:16px;font-weight:600">{a}</span><span style="font-size:14px;line-height:1.5;color:#4d555b">{b}</span></a>' for a,b,h in[('Example or own site','Pictures of ready-made sites, or your own with a few questions.','Main.dc.html'),('Import a file','From another grid or planning program.','#'),('Copy a project','Try a variant without touching the original.','#')])
home=head('Projects')+f'<div style="{F};background:#fff;min-height:100%">'+top('<button style="min-height:44px;padding:0 16px;border-radius:8px;border:1px solid #9aa3a9;background:#fff;color:#222;font-size:14px;font-weight:600;cursor:pointer">Ask the assistant</button>')+f'''<main style="max-width:1240px;margin:0 auto;padding:40px 40px 56px;display:flex;flex-direction:column;gap:28px">
<div style="display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between"><h1 style="margin:0;font-size:30px;font-weight:650;letter-spacing:-.01em">Your projects</h1><a href="Main.dc.html" style="display:inline-flex;align-items:center;min-height:44px;padding:0 20px;border-radius:8px;background:#d0021b;color:#fff;font-size:15px;font-weight:600;text-decoration:none">New project</a></div>
<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr));gap:24px">{pc}</div>
<section style="display:flex;flex-direction:column;gap:16px;padding-top:12px"><h2 style="margin:0;font-size:20px;font-weight:600">Ways to start</h2><div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,260px),1fr));gap:24px">{ways}</div></section>
<p style="margin:0;font-size:13px;color:#5c646a">The three projects are made up to show the layout.</p>
</main></div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":1320,"height":860}}}}'>
class Component extends DCLogic {{ renderVals() {{ return {{}}; }} }}
</script>
</body>
</html>
'''
open('Home.dc.html','w').write(home)
inp='''min-height:44px;box-sizing:border-box;width:100%;padding:0 12px;border:1px solid #9aa3a9;border-radius:8px;font:inherit;font-size:15px;background:#fff;color:#222'''

fld=lambda i,l,v,h,un:f'<div style="display:flex;flex-direction:column;gap:6px"><label for="{i}" style="font-size:14px;font-weight:600">{l}</label><div style="display:flex;align-items:center;gap:8px"><input id="{i}" type="number" inputmode="numeric" value="{{{{{v}}}}}" onChange="{{{{{h}}}}}" style="{inp}"><span style="font-size:14px;color:#4d555b;min-width:32px">{un}</span></div></div>'
setup=head('Plan a data centre')+f'<div style="{F};background:#fff">'+top('<a href="Main.dc.html" style="font-size:14px;padding:12px 0">Back to the examples</a>')+f"""<main style="max-width:1240px;margin:0 auto;padding:40px 40px 56px;display:flex;flex-direction:column;gap:28px">
<h1 style="margin:0;font-size:30px;line-height:1.2;font-weight:650;letter-spacing:-.01em">Plan a data centre</h1>
<div style="display:flex;flex-wrap:wrap;gap:40px">
<form style="flex:1 1 300px;max-width:380px;min-width:0;display:flex;flex-direction:column;gap:18px">
<h2 style="margin:0;font-size:18px;font-weight:600">How it grows</h2>
<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px">{fld('a','Load at the start','start','setStart','MW')}{fld('b','Load at the end','end','setEnd','MW')}{fld('c','First year','year','setYear','')}{fld('d','Years to plan','span','setSpan','')}</div>
<div style="display:flex;flex-direction:column;gap:6px"><label for="n" style="font-size:14px;font-weight:600">Building stages: {{{{n}}}}</label><input id="n" type="range" min="1" max="6" value="{{{{n}}}}" onChange="{{{{setN}}}}" style="width:100%;min-height:44px;accent-color:#222"><span style="font-size:13px;line-height:1.5;color:#5c646a">One stage means everything is built at once.</span></div>
<h2 style="margin:12px 0 0;font-size:18px;font-weight:600">Reliability goal</h2>
<div style="display:flex;flex-direction:column;gap:6px"><label for="g" style="font-size:14px;font-weight:600">Supply available</label><select id="g" value="{{{{goal}}}}" onChange="{{{{setGoal}}}}" style="{inp}"><option>99.99 %</option><option>99.995 %</option><option>99.999 %</option></select><span style="font-size:13px;line-height:1.5;color:#5c646a">The goal must hold in every stage, also while the site is still growing.</span></div>
<button type="button" style="align-self:flex-start;margin-top:8px;min-height:44px;padding:0 20px;border-radius:8px;border:0;background:#d0021b;color:#fff;font-size:15px;font-weight:600;cursor:pointer">Create project</button>
</form>
<section style="flex:2 1 480px;min-width:0;display:flex;flex-direction:column;gap:18px">
<img src="{u('dcs')}" alt="Data centre with three halls, batteries and a substation" style="width:100%;height:270px;object-fit:cover;border-radius:12px;background:#eef2f4">
<h2 style="margin:0;font-size:18px;font-weight:600">{{{{headline}}}}</h2>
<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums"><thead><tr style="text-align:left;color:#4d555b;border-bottom:1px solid #9aa3a9"><th scope="col" style="padding:10px 12px 10px 0;font-weight:600">Stage</th><th scope="col" style="padding:10px 12px;font-weight:600">From</th><th scope="col" style="padding:10px 12px;font-weight:600;width:46%">Load</th><th scope="col" style="padding:10px 0 10px 12px;font-weight:600">Goal</th></tr></thead><tbody>
<sc-for list="{{{{rows}}}}" as="r" hint-placeholder-count="5"><tr style="border-bottom:1px solid #e3e5e7"><td style="padding:12px 12px 12px 0">{{{{r.k}}}}</td><td style="padding:12px">{{{{r.y}}}}</td><td style="padding:12px"><div style="display:flex;align-items:center;gap:12px"><div aria-hidden="true" style="flex:1;height:14px;background:#eef2f4;border-radius:3px"><div style="{{{{r.bar}}}}"></div></div><span style="min-width:76px;text-align:right">{{{{r.mw}}}} MW</span></div></td><td style="padding:12px 0 12px 12px;white-space:nowrap">{{{{goal}}}}</td></tr></sc-for>
</tbody></table></div>
<p style="margin:0;font-size:14px;line-height:1.5;color:#4d555b;max-width:66ch">The app then decides per stage what to add: grid connection, transformers, gensets, batteries and renewables, at the lowest cost over all years.</p>
</section></div></main></div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":1320,"height":860}}}}'>
class Component extends DCLogic {{
  constructor(p){{super(p);this.state={{start:100,end:1000,year:2028,span:20,n:5,goal:'99.999 %'}};}}
  renderVals(){{
    const s=this.state,num=k=>e=>this.setState({{[k]:e.target.value}}),v=k=>Math.max(0,Number(s[k])||0);
    const n=Math.max(1,Math.min(6,Number(s.n)||1)),a=v('start'),b=v('end'),m=Math.max(a,b,1);
    const rows=Array.from({{length:n}},(_,i)=>{{const mw=n===1?b:Math.round(a+(b-a)*i/(n-1));
      return {{k:i+1,y:Math.round(v('year')+v('span')*i/n),mw:mw.toLocaleString('en-US'),bar:'height:14px;border-radius:3px;background:#27466b;width:'+Math.min(100,100*mw/m)+'%'}};}});
    return {{...s,n,rows,headline:n===1?'Built at once, planned for '+v('span')+' years':n+' stages over '+v('span')+' years',
      setStart:num('start'),setEnd:num('end'),setYear:num('year'),setSpan:num('span'),setN:num('n'),setGoal:num('goal')}};
  }}
}}
</script>
</body>
</html>
"""
open('Setup.dc.html','w').write(setup)
json.dump({"v":3,"createdOnFiles":{"v":1,"at":datetime.datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ')},"title":"GridSpine start pages","launch":{"view":"canvas"},"pages":[],"boards":{"Main.dc.html":{"x":0,"y":0,"w":1320,"h":1720,"title":"Choose an example","expand":"fill","is_interactive":True},"Setup.dc.html":{"x":1400,"y":0,"w":1320,"h":860,"title":"Plan a data centre","expand":"fill","is_interactive":True},"Home.dc.html":{"x":2800,"y":0,"w":1320,"h":860,"title":"Projects","expand":"fill","is_interactive":True}},"order":["Main.dc.html","Setup.dc.html","Home.dc.html"],"notes":{},"designSystems":[]},open('canvas.json','w'))