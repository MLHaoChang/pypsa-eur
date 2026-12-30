// ---- what the calculation adds: one list of units with sizes for every stage, read by every view, table and card ----
const LC=t=>t.charAt(0).toLowerCase()+t.slice(1),NMS=t=>t.toLowerCase().replace(/^new /,'').replace(/ \d+$/,'').replace(/s$/,''),MXS=e=>e.rz?Math.max(...e.rz):N(e.sz),SMALL=e=>['tr','cable'].includes(e.ty);
const RAW=net=>{const ax={...((net.map||{}).ax||{})};net.E.forEach(e=>{if(e.add&&(e.xy||e.rot))ax[e.id]={xy:e.xy,rot:e.rot}});return {...net,E:net.E.filter(e=>!e.add).map(({rz,ld,...e})=>e),map:{...(net.map||{}),ax}}};
const SZ=(e,vy,ys,done)=>{if(!e.rz||!done&&e.ty!=='load')return N(e.sz);if(vy==='now')return e.add?0:N(e.sz);if(vy==='all')return e.rz[e.rz.length-1];let i=0;ys.forEach((y,j)=>{if(N(y)<=N(vy))i=j});return e.rz[i]};
const SZT=(e,v)=>e.ty==='tr'&&v>40&&Math.abs(v/40-Math.round(v/40))<1e-6&&v>N(e.sz)?Math.round(v/40)+' × 40 MVA':f(v)+' '+e.u;
const LD=(e,vy,ys)=>{const h=60+((String(e.id).charCodeAt(String(e.id).length-1)*7)%28);if(!e.ld)return h;let i=e.ld.length-1;if(vy==='now')i=0;else if(vy!=='all')ys.forEach((y,j)=>{if(N(y)<=N(vy))i=j});return Math.round(e.ld[i]||0)};
const RES=(net,{eq,kind,ty,ys,eqAt,no})=>{const R=RAW(net),Y=ys.map(N),J=Y.map((_,j)=>j),E=R.E.map(e=>({...e})),ax=R.map.ax,tot=[],neu=[],extra=[];
 const st=(e,j)=>STA(e,String(Y[j])),al=(e,j)=>!st(e,j).g,rep=(e,j)=>!e.pl&&e.p.Later==='is replaced'&&Y[j]>=N(e.p['From year']||'2030'),fix=e=>e.p['Size later']==='fixed';
 E.forEach(e=>{if(e.ty==='load'){const t=ty.find(q=>q.n===e.n);e.rz=J.map(j=>t?N(t.v[j]):N(e.sz))}});
 eq.forEach((q,i)=>{const k=kind[i]||'conv',nm=NMS(q[0]),byN=['conv','store','comp'].includes(k),fits=(e,j)=>{const t=st(e,j);return (e.ty===k||t.ty===k)&&e.ty!=='load'&&(rep(e,j)?t.ty===k&&(!byN||NMS(t.n).startsWith(nm)):e.ty===k&&(!byN||NMS(e.n).startsWith(nm)||nm.startsWith(NMS(e.n))))},mine=E.filter(e=>J.some(j=>fits(e,j)));
  const cur={};let add=0;const rA=[],T=[],Q=[],first=[];
  J.forEach(j=>{const on=mine.filter(e=>fits(e,j)&&al(e,j));mine.forEach(e=>{if(!on.includes(e))delete cur[e.id]});on.forEach(e=>{if(cur[e.id]===undefined)cur[e.id]=e.pl&&!fix(e)?0:N(e.sz)});
   const grow=on.filter(e=>!fix(e)&&(e.pl||rep(e,j)||SMALL(e)||k==='grid'||e.p.Later==='is made larger'&&Y[j]>=N(e.p['From year']||'2030')));let left=no[q[0]]?0:eqAt(q,j)-on.reduce((a,e)=>a+cur[e.id],0)-add;
   if(left>1e-9){if(grow.length){const w=grow.reduce((a,e)=>a+(N(e.sz)||1),0);grow.forEach(e=>{cur[e.id]+=left*(N(e.sz)||1)/w})}else{add+=left;if(first[0]===undefined)first[0]=j}}
   rA.push(add);mine.forEach(e=>{if(!fits(e,j)&&!(e.rz&&e.rz.length>j)){e.rz=[...(e.rz||[])];e.rz[j]=al(e,j)?N(e.sz):0}else if(fits(e,j)){e.rz=[...(e.rz||[])];e.rz[j]=cur[e.id]||0}});
   T.push(on.reduce((a,e)=>a+cur[e.id],0)+add);Q.push(add+on.reduce((a,e)=>a+(e.pl||rep(e,j)?cur[e.id]:Math.max(0,cur[e.id]-N(e.sz))),0))});
  tot[i]=T;neu[i]=Q;
  if(add>0){let id='r'+i;while(E.some(e=>e.id===id))id+='b';const like=mine.find(e=>e.ty===k),bus=(like||R.B.find(b=>b.id==='b2')||R.B[R.B.length-1]||{}).bus||((like&&like.bus)||(R.B.find(b=>b.id==='b2')||R.B[R.B.length-1]||{id:''}).id);const y=String(Y[first[0]]);E.push({id,add:true,eqi:i,ty:k,n:'New '+LC(q[0]),bus,sz:add,u:q[1],cu:q[4],p:{'In service from':y},pl:N(y),rz:rA,...(ax[id]||{})})}});
 E.forEach(e=>{if(!e.rz&&!SMALL(e)){e.rz=J.map(j=>al(e,j)?N(e.sz):0);if(e.pl||J.some(j=>rep(e,j)))extra.push({n:e.n,u:e.u,rz:J.map(j=>e.pl||rep(e,j)?e.rz[j]:0),tot:e.rz,c:N(e.cu===undefined?CU[e.ty]:e.cu),w:'you planned it'})}});
 // lines and transformers carry what lies behind them, one transformer out of service included
 const mw=e=>e.ty==='load'?(/^MW$/.test(e.u)?1:/cold/.test(e.u)?.25:/heat/.test(e.u)?.35:0):e.ty==='conv'&&/^MW/.test(e.u)?(/heat/.test(e.u)?.33:1):0,grid=E.filter(e=>e.ty==='grid'),sub=b=>{const S=new Set([b]);for(let n=0;n<R.B.length;n++)E.forEach(e=>{if(e.from&&S.has(e.from))S.add(e.bus)});return S},allB=J.map(j=>E.reduce((a,e)=>a+mw(e)*(al(e,j)?e.rz?e.rz[j]:0:0),0));
 const grew={tr:J.map(()=>0),cable:J.map(()=>0)},whole={tr:J.map(()=>0),cable:J.map(()=>0)},prev={};
 J.forEach(j=>{E.filter(SMALL).forEach(e=>{const S=sub(e.bus),D=E.reduce((a,q)=>a+(S.has(q.bus)?mw(q)*(al(q,j)?(q.rz||[])[j]||0:0):0),0),F=grid.length&&D>=allB[j]-1e-6?grid.reduce((a,g)=>a+(g.rz?g.rz[j]:N(g.sz)),0):D,par=E.filter(q=>q.ty===e.ty&&q.from===e.from&&q.bus===e.bus&&al(q,j)),here=al(e,j),own=e.rz&&!e.rzS,cap=e.ty==='tr'?F/.95:F/.85;let v=0;
   if(here){const w=Math.max(1,par.length);if(own)v=e.rz[j];else if(e.ty==='cable')v=Math.max(prev[e.id]||0,N(e.sz),nice(cap/w));else{const c1=cap>40?40*Math.ceil((Math.ceil(cap/40)+1)/w):nice(cap);v=Math.max(prev[e.id]||0,N(e.sz),c1)}}
   prev[e.id]=v;if(!own){e.rzS=true;e.rz=[...(e.rz||[])];e.rz[j]=v;whole[e.ty][j]+=v;if(here)grew[e.ty][j]+=e.pl?v:Math.max(0,v-N(e.sz))}e.fl=[...(e.fl||[])];e.fl[j]=F/.95});
  E.filter(SMALL).forEach(e=>{const s=E.filter(q=>q.ty===e.ty&&q.from===e.from&&q.bus===e.bus&&al(q,j)).reduce((a,q)=>a+q.rz[j],0);e.ld=[...(e.ld||[])];e.ld[j]=s&&al(e,j)?100*e.fl[j]/s:0})});
 [['tr','Transformers',.03,'one can fail at any time'],['cable','Lines and cables',.02,'carry the power to every part']].forEach(q=>{if(grew[q[0]].some(v=>v>0))extra.push({n:q[1],u:'MVA',rz:grew[q[0]],tot:whole[q[0]],c:q[2],w:q[3]})});
 const full={...R,E,B:R.B};return {net:full,raw:{...full,E:E.filter(e=>!e.add)},tot,neu,extra}};
const ADO=q=>q.add?{...q,add:false,keep:true}:q;
let RCH=null;const RESM=(k,fn)=>{if(RCH&&RCH.k.every((v,i)=>v===k[i]))return RCH.v;RCH={k,v:fn()};return RCH.v};
