import runpy,re
runpy.run_path('up5.py')
js=open('ext.js').read();py=open('ext.py').read()
def R(a,b,n=1):
    global js
    assert js.count(a)>=1,('js',a[:90]);assert n==0 or js.count(a)==n,('js n',js.count(a),a[:90]);js=js.replace(a,b)
# --- one result model
i=js.index('// ---- every result view, the same list');js=js[:i]+open('res.js').read()+js[i:]
R("e.ty==='pv'?N(e.sz)>6:e.ty==='wind'&&N(e.sz)>12","e.ty==='pv'?MXS(e)>6:e.ty==='wind'&&MXS(e)>12")
R("sz:N(e.sz),a:e.ty==='load'","sz:MXS(e),a:e.ty==='load'")
R("Math.min(2600,700+N(e.sz)*3)","Math.min(2600,700+MXS(e)*3)")
R(":2000,N(e.sz)||1)",":2000,MXS(e)||1)")
R("I.forEach(q=>{if(q.o.xy){q.x=q.o.xy[0];q.y=q.o.xy[1]}});return {I,A,W,H}","I.forEach(q=>{if(q.o.xy){q.x=q.o.xy[0];q.y=q.o.xy[1]}});const F=(NM.map||{}).fence||[[0,0],[1,0],[1,1],[0,1]],ok=q=>q.x>=8&&q.y>=8&&!I.some(z=>z!==q&&q.x<z.x+z.w+4&&z.x<q.x+q.w+4&&q.y<z.y+z.d+4&&z.y<q.y+q.d+4)&&[[0,0],[q.w,0],[q.w,q.d],[0,q.d]].every(z=>INP([(q.x+z[0])/W,(q.y+z[1])/H],F));I.filter(q=>q.o.add&&!q.o.xy).forEach(q=>{if(ok(q))return;const x0=q.x,y0=q.y;for(let y=10;y+q.d<H*1.5;y+=Math.max(6,H/40))for(let x=10;x+q.w<W*1.5;x+=Math.max(6,W/60)){q.x=x;q.y=y;if(ok(q))return}q.x=x0;q.y=y0});return {I,A,W,H}")
R("const PLACE=NM=>","const INP=(p,P)=>{let c=false;for(let i=0,j=P.length-1;i<P.length;j=i++){if((P[i][1]>p[1])!==(P[j][1]>p[1])&&p[0]<(P[j][0]-P[i][0])*(p[1]-P[i][1])/(P[j][1]-P[i][1])+P[i][0])c=!c}return c};\nconst PLACE=NM=>")
# the site section and all four views read the same net
R("const NM=s.net||site0(s.k,s.uc||0),vy=","const fin=s.run>=5,NM=fin?c.RR.net:c.RR.raw,vy=")
R("exist:(s.net||site0(s.k,s.uc||0)).E.filter(q=>q.ty!=='load'&&!q.pl)","exist:c.RR.raw.E.filter(q=>q.ty!=='load'&&!q.pl)")
R("E:NM.E.map(q=>q.id===xs.id?{...q,...o}:q)","E:NM.E.map(q=>q.id===xs.id?ADO({...q,...o}):q)")
R("PL=PLACE(NM),W=PL.W","PL=c.RR.pl||(c.RR.pl=PLACE(c.RR.net)),W=PL.W")
R("doneR=s.run>=5,r1=","doneR=fin,YS=ys,r1=")
R("const put=o=>S({net:{...NM,...o}}),keep=","const put=o=>S({net:{...NM,...o},...(doneR?{stale:true}:{})}),keep=")
R("AWI=PL.A;","AW0=PL.A;")
R("let ly=-H/2,ry=-H/2;AWI.forEach(","let ly=-H/2,ry=-H/2;AW0.forEach(")
R(" const all=[...PL.I.map(q=>"," const seeIt=q=>!q.o.add||doneR,AWI=AW0.filter(seeIt),PLI=PL.I.filter(seeIt);\n const all=[...PLI.map(q=>")
R("return {...q,t,col:CO[t.ty]||CO[q.ty]||'#ccc',gone:t.g,on:q.id===sId}})","const z=q.ty==='sw'?0:SZ(q.o,yv,YS,doneR),fz=q.ty==='sw'||t.g?1:Math.max(q.away?.12:.4,Math.min(1,Math.sqrt(z/(q.sz||1))||1));const g=fz>.995?q.g:q.g.map(p=>[q.c[0]+(p[0]-q.c[0])*fz,q.c[1]+(p[1]-q.c[1])*fz]);return {...q,g,fz,z,t,col:CO[t.ty]||CO[q.ty]||'#ccc',gone:t.g,on:q.id===sId,add:!!(q.o||{}).add}})")
R("+wd(AWI)+900","+wd(AW0)+900");R("...AWI.map(q=>q.d)),mpu","...AW0.map(q=>q.d)),mpu")
R("const inP=(p,P)=>","const inP0=(p,P)=>",0) if "const inP=(p,P)=>" in js else None
R(" PL.I.forEach((q,i)=>{if([[1,1]"," PLI.forEach((q,i)=>{if([[1,1]");R("PL.I.slice(0,i).forEach(z=>","PLI.slice(0,i).forEach(z=>")
R("ldp=q=>60+((q.id.charCodeAt(q.id.length-1)*7)%28)","ldp=q=>LD(q.o,yv,YS)")
R("s:q.on?'#d0021b':'#3b4650',w:((q.on?2.4:.9)*k)","s:q.on?'#d0021b':q.add?'#166534':'#3b4650',w:((q.on?2.4:q.add?2:.9)*k)")
R("(q.away&&q.a>2e4?', '+(q.a/1e4).toFixed(0)+' ha':'')","(q.away&&!q.gone&&q.a>2e4?', '+(area(q.g)/1e4).toFixed(0)+' ha':'')")
R("const [X,Y]=px(q.g[0]),w=q.w*sc,h=q.d*sc","const [X,Y]=px(q.g[0]),w=q.w*sc*q.fz,h=q.d*sc*q.fz")
R("s:q.on?'#d0021b':'#3b4650',sw:q.on?'3':'1.2'","s:q.on?'#d0021b':q.add?'#166534':'#3b4650',sw:q.on?'3':q.add?'2.4':'1.2'")
R("s:q.on?'#d0021b':'#59636d',sw:q.on?'2.6':'.8'","s:q.on?'#d0021b':q.add?'#166534':'#59636d',sw:q.on?'2.6':q.add?'2':'.8'")
R("Math.min(24,r1(q.sz/6))","Math.min(24,r1(q.z/6))")
# GONE6: no name on what has retired
R("n:big&&(q.ty!=='sw'||q.on)?","n:big&&!old_(q)&&(q.ty!=='sw'||q.on)?")
R("n:lon('Names')&&(q.ty!=='sw'||q.on)&&(big||","n:lon('Names')&&!old_(q)&&(q.ty!=='sw'||q.on)&&(big||")
R("n:lon('Names')&&(q.ty!=='sw'||q.on)&&(q.away||","n:lon('Names')&&!old_(q)&&(q.ty!=='sw'||q.on)&&(q.away||")
R("+' %':''),110):''","+' %':''),165):''")
R(" const at=id=>all.find("," const old_=q=>q.gone&&(s.w||{}).sel!==q.id&&!/^from/.test(q.t.v||'');\n const at=id=>all.find(")
R("['Built in','year',e.pl?'':'2012','Assumed']","...(e.pl?[]:[['Built in','year','2012','Assumed']])")
R("{n:'Size today',u:xs.u,v:String(xs.sz)","{n:xs.add?'Size by '+ys[c.last]:'Size today',u:xs.u,v:xs.add?f(N(xs.sz)):String(xs.sz)")
# old and new over the years: the real sizes
R("return {t:z.c||f(N(q.sz))+' '+q.u,","const v=SZ(q,y,ys,fin),n0=y!=='now'&&fin&&!z.g&&(q.add||q.pl||v>N(q.sz)+1e-6);return {t:fin&&!z.g&&!/hydrogen|overh/.test(z.c)?SZT(q,v):z.c||SZT(q,v),")
R("/new|larger|hydrogen|renew|overh/.test(z.c)?","n0||/new|larger|hydrogen|renew|overh/.test(z.c)?")
R("if(!own.some(e=>e.ty==='grid'))I.push","if(!own.some(e=>e.ty==='grid'&&!e.add))I.push")
R(" return {v:gv,is:{d:gv==='Diagram'"," return {v:gv,pos:Object.fromEntries(all.map(q=>[q.id,q.c.map(r1)])),is:{d:gv==='Diagram'")
# --- cards, template page, results, assistant
R("LK.push({id,n,aw,main,","LK.push({id,n,an:a.n,bn:b.n,aw,main,")
R("pos:Object.fromEntries(all.map(q=>[q.id,q.c.map(r1)])),","pos:Object.fromEntries(all.map(q=>[q.id,q.c.map(r1)])),ll:id=>{const q=at(id);return q?(+la(q.c)).toFixed(4)+', '+(+lo(q.c)).toFixed(4):''},lk:id=>{const q=LK.find(z=>z.id===id);return q?{id:q.id,n:q.n,a:q.an,b:q.bn,l:q.l}:null},ar:id=>{const q=at(id);return q&&!q.gone?area(q.g):0},")
R("if(k==='it'){const q=at(id);DR={k,id,fr,","if(k==='it'){const q=at(id);DR={k,id,fr,sd:sideOf(ev),kn:q.ty==='sw'&&!NM.E.some(z=>z.id===q.id)?'b':'u',m0:[ev.clientX,ev.clientY],")
R("S({hist:h,...vw,w:{...(s.w||{}),sel:id},","S({hist:h,...vw,ic:null,w:{...(s.w||{}),sel:id},")
R("if(DR.k==='it'){const q=at(DR.id);if(q)put(","if(DR.k==='it'){const q=at(DR.id);if(Math.hypot(ev.clientX-DR.m0[0],ev.clientY-DR.m0[1])>3)DR.mvd=true;if(q&&DR.mvd)put(")
R("const up=()=>{if(DR){const f=DR.fr;DR=null;if(f)S({gr:s.gr||0})}}","const up=()=>{if(DR){const d=DR,f=d.fr;DR=null;if(d.k==='it'&&!d.mvd)S({ic:{k:d.kn,id:d.id,side:d.sd}});else if(f)S({gr:s.gr||0})}}")
R("if(ev&&ev.stopPropagation)ev.stopPropagation();S({rl:q.id})","if(ev&&ev.stopPropagation)ev.stopPropagation();S({rl:q.id,ic:{k:'l',id:q.id,side:sideOf(ev)}})",2)
R("c:q.id===sL.id?'#d0021b':'#27466b'})),FL=","c:q.id===sL.id?'#d0021b':'#27466b',go:ev=>{if(ev&&ev.stopPropagation)ev.stopPropagation();S({rl:q.id,ic:{k:'l',id:q.id,side:sideOf(ev)}})}})),FL=")
R("sel:()=>S({w:{...(s.w||{}),sel:q.id}}),st:'border:0","sel:()=>S({w:{...(s.w||{}),sel:q.id},ic:{k:'u',id:q.id,side:'r'}}),st:'border:0")
R("go:()=>S({gv:n,dl:null})","go:()=>S({gv:n,dl:null,ic:null})")
i=js.index(" // series\n");_h1,_h2=js[:i],js[i:]
_ch="chip:'display:'+(y||a[3]?'inline-block':'none')+';'+chip(y?'Yours':a[3]).replace('display:inline-block;',''),"
assert _h1.count(_ch)==1 and _h2.count(_ch)==1
_n=lambda go,kk:"srcGo:()=>S("+go+"),chip:'display:'+(y||a[3]?'inline-block':'none')+';'+chip(y?((s.lb||{})["+kk+"]?'Library':'Yours'):a[3]).replace('display:inline-block;',''),"
js=_h1.replace(_ch,_n("{pg:'t',tq:{k,n:a[0],u:a[1],v:a[2],s:a[3]||'Template',o:a[4],sec:SECO(id)},to:SECO(id)}","k")).replace("s:y?'Yours':a[3]||''","s:y?((s.lb||{})[k]?'Library':'Yours'):a[3]||''")+_h2.replace(_ch,_n("{pg:'t',tq:{z:cu.id,f:a[0],n:cu.n+', '+LC(a[0]),u:a[1],v:a[2],s:a[3]||'Template',o:a[4],sec:'prof'},to:'prof'}","cu.id+a[0]")).replace("s:y?'Yours':a[3]||''","s:y?((s.lb||{})[cu.id+a[0]]?'Library':'Yours'):a[3]||''")
R("chip:chip(xs.p[a[0]]===undefined?a[3]:'Yours'),","srcGo:()=>S({pg:'t',tq:{e:xs.id,f:a[0],n:xs.n+', '+LC(a[0]),u:a[1],v:a[2],s:a[3]||'Template',o:a[4],sec:'exist'},to:'exist'}),chip:chip(xs.p[a[0]]===undefined?a[3]:((s.lb||{})[xs.id+a[0]]?'Library':'Yours')),")
R("s:n?n+' changed':'as in the template'","s:n?n+' changed':'nothing changed'")
R("+' profiles from the template'","+' typical profiles'")
R("'changed by you':'from the template'","'changed by you':'typical profile'")
R(",chip:'display:none',",",srcGo:()=>{},chip:'display:none',",0)
i=js.index(" // projects\n");js=js[:i]+open('ui6.js').read()+js[i:]
i=js.index(" const res=s.step==='res'||(ex");j=js.index("\n",i)
js=js[:i]+" const res=s.step==='res'||(ex&&(s.w||{}).cen==='res'),ho=s.step==='choose';\n"+open('as6.js').read()+" const QS=HELP[stepNow]||HELP.exist;"+js[j:]
R("const o=doIt[m.card.a]();","const o=Array.isArray(m.card.a)?ACT(m.card.a):doIt[m.card.a]();")
R("send:()=>{if((s.tx||'').trim())say(s.tx,'In the finished app I answer from your project. This design only knows the suggested questions.')}","send:()=>{if((s.tx||'').trim())ask(s.tx)},key:ev=>{if(ev.key==='Enter'&&(s.tx||'').trim())ask(s.tx)},mood:s.talk?'listen':'idle',at:String(s.thk||0),tip:QS.slice(0,2).map(q=>({q:q[0],go:()=>S({ask:true,thk:Date.now(),ms:[...ms,{me:true,t:q[0]},{me:false,t:q[1],card:q[2]?{t:q[2][0],a:q[2][1]}:undefined}],tx:''})})),off:!s.ask,open:()=>S({ask:true}),step:NMG[stepNow]")
R("say=(q,a,card)=>S({ms:","say=(q,a,card)=>S({thk:Date.now(),ms:")
i=js.index("see:'Sees: '+(pg?");j=js.index(",close:",i);js=js[:i]+"see:'Helps with: '+(pg?({p:'Project, '+tab,i:'Bring in data',l:'Library',s:'Settings',m:'Site plan',t:'Template'})[pg]:NMG[stepNow])"+js[j:]
R("return {IX,FX:fixG,","return {IC,TP,RS,IX,FX:fixG,")
i=js.index('// ---- what the calculation adds')
# CAP6: a drag goes on when the pointer leaves the picture
_a='if(ev.buttons===0){DR=null;return}'
assert js.count(_a)==1;js=js.replace(_a,_a+'if(ev.currentTarget&&ev.currentTarget.setPointerCapture&&ev.pointerId!=null)try{ev.currentTarget.setPointerCapture(ev.pointerId)}catch(_){}')
i=js.index('// ---- what the calculation adds')
js=js[:i]+open('orb.js').read()+js[i:]
open('ext.js','w').write(js)
# --- the class: cost and list come from the same model
py+=r'''
def RJ(a,b,n=1):
    global JS
    assert JS.count(a)==n,(JS.count(a),a[:100]);JS=JS.replace(a,b)
RJ("const cost=tpl.eq.map(e=>eqAt(e,last)*e[4]),inv=cost.reduce((a,b)=>a+b,0),addAt=i=>tpl.eq.reduce((a,e)=>a+(eqAt(e,i)-(i?eqAt(e,i-1):0))*e[4],0);","const RR=RESM([s.net,s.k,s.uc||0,s.ty,s.goals,s.years,s.no,s.edits,kf],()=>RES(s.net||site0(s.k,s.uc||0),{eq:tpl.eq,kind:tpl.kind,ty,ys,eqAt,no:s.no||{}})),EQL=[...tpl.eq.map((e,i)=>({n:e[0],u:e[1],w:e[5],c:e[4],rz:RR.neu[i],tot:RR.tot[i]})),...RR.extra.map(q=>({...q,w:q.w}))],cost=EQL.map(e=>e.rz[last]*e.c),inv=cost.reduce((a,b)=>a+b,0)||.001,addAt=i=>EQL.reduce((a,e)=>a+(e.rz[i]-(i?e.rz[i-1]:0))*e.c,0);")
RJ("const eq=tpl.eq.map(e=>({n:e[0],u:e[1],w:e[5],c:ex?[...ys.map((y,i)=>{const d=eqAt(e,i)-(i?eqAt(e,i-1):0);return {t:(i&&d>0?'+':'')+f(d)}}),{t:f(eqAt(e,last))}]:[{t:f(eqAt(e,0))},{t:f(eqAt(e,last))}]}));","const eq=EQL.map(e=>({n:e.n,u:e.u,w:e.w,c:ex?[...ys.map((y,i)=>{const d=e.rz[i]-(i?e.rz[i-1]:0);return {t:(i&&d>0?'+':'')+f(d)}}),{t:f(e.rz[last])}]:[{t:f(e.rz[0])},{t:f(e.rz[last])}]}));")
RJ("const bars=tpl.eq.map((e,i)=>({n:e[0],v:f(eqAt(e,last))+' '+e[1],","const bars=EQL.map((e,i)=>({n:e.n,v:f(e.rz[last])+' '+e.u,")
RJ("eachSame:same,inv}","eachSame:same,inv,RR,EQL,cost,addAt,after,before,allow,bus_:busW}")
RJ("s.net||site0(s.k,s.uc||0),el=m.E","s.run>=5?RR.net:RR.raw,el=m.E")
RJ("const upE=(id,o)=>put(el.map(e=>e.id===id?{...e,...o}:e),bu)","const upE=(id,o)=>put(el.map(e=>e.id===id?ADO({...e,...o}):e),bu)")
RJ("a=/^\\d/.test(String(e.sz))?f(N(e.sz)):e.sz,ld=60+((e.id.charCodeAt(e.id.length-1)*7)%28)","a=SZT(e,SZ(e,VY,ys,doneR)),ld=LD(e,VY,ys)")
RJ("a+' '+e.u.replace(' of heat','').replace(' of cold','')","a.replace(' of heat','').replace(' of cold','')+(doneR&&!ex&&e.ty!=='load'&&e.ty!=='grid'?', '+ld+' %':'')")
RJ("c=sa.g?'#8c8c8c':e.made?","c=sa.g?'#8c8c8c':e.add||e.made?")
RJ("'OK, '+(60+((e.id.charCodeAt(e.id.length-1)*7)%28))+' % loaded'","'OK, '+LD(e,w.vy||'all',ys)+' % loaded'")
RJ("const start=()=>{clearInterval(this.tm);S({run:0,busy:true});","const start=()=>{clearInterval(this.tm);S({run:0,busy:true,stale:false,ic:null});")
RJ("this.setState({run:r,busy:r<5});","this.setState({run:r,busy:r<5,...(r>=5?{vy:String(ys[last]),gv:'3D',w:{...(this.state.w||{}),vy:String(ys[last])}}:{})});")
'''
py+='''
RJ("    return {...X_,oprT:","    return {...X_,RR_:RR,oprT:")
'''
py+=open('mark6.py').read()
open('ext.py','w').write(py)
