// ===== every input once: id, step, group, name, unit, default, source, choices =====
const TERM={'Hours without supply':'LOLE','Without supply':'LOLE','Loss of one unit':'N-1','Cost of energy not supplied':'VoLL','Energy not supplied':'EENS','Investment':'CAPEX','Upkeep':'OPEX','Repair time':'MTTR','Failures a year':'failure rate','Power contract':'PPA','What must never fail':'critical load','Short-circuit power':'Sk″','Highest load':'peak load','Carbon-free share':'CFE'};
const plain=n=>n.replace(/ \((?:PPA|UPS|LOLE|EENS|VoLL|MTTR|N-1|CAPEX|OPEX|DC|AC|THD|SCR)\)/g,'').replace(' of cold','').replace('10,000 years','many years');
const MOVE={'Running without a grid':'out','Running without the grid, more':'out'},DROP=new Set(['Space for new equipment','Time without the grid','Loss of one unit']);
const NOTASS=/^(Repair time varies|More failures in|Fails together|Maintenance|First date|Random changes|Peak price|Peak above|Difference|Ups and downs|Direction|Tilt|Vehicles a day|Leave at)/;
const REGM={};
const REG=k=>{if(REGM[k])return REGM[k];const L=[],F=LG.FM,add=(st,g,a,rare,id)=>{L.push({id:id||st+'.'+(g?g+'.':'')+a[0],st,g,n:a[0],u:a[1]||'',v:String(a[2]),s:a[3]||'',o:a[4],rare:!!rare})};
 F.place.forEach(a=>add('place','',a[0]==='Project name'?[a[0],'',k==='port'?'Harbour fuel':TB[k].name,'Yours']:a[0].startsWith('Place')?[a[0],'',k==='port'?'53.5400, 9.9300':TB[k].place,'Template']:a));
 add('years','',['Look ahead until','','2060','Template']);
 add('exist','',['Site area','ha',AREA0.site,'Yours']);
 F.grid.forEach(a=>add('equip','Connection to the grid',a));
 add('equip','Space',['Area for new equipment','ha',AREA0.neu,'Yours']);add('equip','Space',['Margin','%',AREA0.margin,'Assumed']);add('equip','Space',['Space of retired units','','may be used again','Template',['may be used again','stays free']]);
 F.rel.forEach(a=>add('rel','',a));add('rel','',['Must last without the grid','h','72','Assumed']);add('rel','',['Loss of one unit','','must be survived','Template',['must be survived','may stop part of the site']]);
 F.tech.filter(a=>!DROP.has(a[0])).forEach(a=>add('tech','',a));F.co2s.forEach(a=>add('co2','',a));F.bud.forEach(a=>add('bud','',a));F.tar.forEach(a=>add('price','Tariffs and contracts',a));
 add('check','',['Assume nothing','','','Template']);L.pop();
 const seen=new Set(L.map(x=>x.n));
 for(const st in LG.SX){const rr=new Set((LG.SXR[st]||[]).map(g=>g[0]));LG.SX[st].forEach(g=>{const to=MOVE[g[0]]||st,r=rr.has(g[0])||g[0]==='Running without the grid, more';g[1].forEach(a=>{if(DROP.has(a[0])||seen.has(a[0])||/^(Space for|Area for)/.test(a[0]))return;seen.add(a[0]);const b=[...a];if(b[3]==='Assumed'&&(r||!/^(Part that must never fail|Cables in the same trench|Fault cleared within)$/.test(b[0])))b[3]='Library';add(to,g[0],b,r)})})}
 units0(k).forEach(u=>UF(k,u).forEach(f=>{if(!f.calc)L.push({...f,id:'u.'+u.id+'.'+f.n,st:u.t==='load'?'needs':u.add?'equip':'exist',g:'@'+u.n,unit:u.id})}));
 return REGM[k]=L};
// the seven groups of a unit: the same in the card and in the Expert properties
const GRP=['General','Technical','Failures','Cost','Years','Space','Time series'];
const TECH={grid:[['Voltage','kV','110','Yours'],['Short-circuit power, highest','MVA','3500','Source'],['Short-circuit power, lowest','MVA','1800','Source'],['Resistance to reactance (X/R)','','10','Template'],['Owner','','grid operator','Yours']],
tr:[['Capacity of one unit','MVA','125','Source'],['Upper voltage','kV','110','Yours'],['Lower voltage','kV','33','Yours'],['Short-circuit voltage','%','12.5','Source'],['Load losses','kW','180','Source'],['Tap changer','','±8 × 1.25 %','Source']],
gen:[['Capacity of one unit','MW','4','Source'],['Fuel','','diesel','Template',['diesel','e-methanol','gas','hydrogen']],['Efficiency','%','42','Source'],['Lowest load','%','30','Source'],['Start-up time','s','15','Source'],['Control','','droop, 4 %','Template',['droop, 4 %','isochronous','fixed power']]],
bat:[['Capacity of one unit','MWh','5','Source'],['Power','MW per MWh','0.5','Template'],['Efficiency','%','88','Source'],['Lowest charge','%','10','Source'],['Control','','grid-forming','Template',['grid-forming','grid-following']]],
pv:[['Capacity of one unit','MW','1','Source'],['Tilt','°','25','Source'],['Direction','','south','Template',['south','east and west']],['Loss a year','%','0.5','Source']],
wind:[['Capacity of one unit','MW','6','Source'],['Hub height','m','119','Source'],['Control','','grid-following','Template',['grid-following','grid-forming']]],
conv:[['Capacity of one unit','','10','Source'],['Use per unit made','kWh','52','Source'],['Lowest load','%','20','Source'],['Power factor','','0.95','Source']],
store:[['Capacity of one unit','','500','Source'],['Always keep','%','10','Template'],['Losses','% a day','0','Source']],
comp:[['Capacity of one unit','Mvar','30','Source'],['Type','','STATCOM','Template',['STATCOM','capacitor','synchronous condenser']]],
load:[['Power factor','','0.95','Template'],['May be reduced','% of the load','0','Template'],['Voltage dependence','','constant power','Template',['constant power','constant impedance']]]};
const UF=(k,u)=>{const L=[],a=(g,n,un,v,s,o,x)=>L.push({g,n,u:un,v:String(v),s:s||'',o,...x});
 a('General','Name','',u.n,'');a('General',u.t==='load'?'Load today':'Size today',u.u,u.z[0],'Yours',null,u.add?{calc:1}:{});if(u.t!=='load'){a('General','Later size','','calculated','Template',['calculated','fixed']);a('General','At most',u.u,'no limit','Template')}
 (TECH[u.t]||[]).forEach(f=>a('Technical',f[0],f[0]==='Capacity of one unit'?u.u:f[1],f[0]==='Capacity of one unit'&&u.sp?u.sp[4]:f[0]==='Fuel'&&u.fuel?u.fuel:f[2],f[3],f[4]));
 if(u.f!==undefined){a('Failures','Failures a year','',u.f,'Source');a('Failures','Repair time','h',u.r,'Source');a('Failures','Planned maintenance','h a year',u.t==='tr'?12:40,u.id==='gen2'?'Assumed':'Source');a('Failures','Fails together with','','none','Template',['none','same busbar','same kind'])}
 if(u.c!==undefined){a('Cost','Investment','million € per '+u.u,u.c,['ely','meoh'].includes(u.id)?'Assumed':'Source');a('Cost','Upkeep','% of it a year',2,'Source');a('Cost','Life','years',u.life||40,'Source')}
 if(u.built){a('Years','Built in','',u.built,'Yours');a('Years','End of life in','',u.eol,'Source');a('Years','Later','','retires at its end of life','Template',['retires at its end of life','is replaced','is made larger','runs on hydrogen','is overhauled','is switched off'])}else if(u.add){a('Years','In service from','',2027,'Template')}
 if(u.sp){a('Space','Width of one unit','m',u.sp[0],'Source');a('Space','Length of one unit','m',u.sp[1],'Source');a('Space','Height','m',u.sp[2],'Source');a('Space','Free space around','m',u.sp[3],['bat2','tank'].includes(u.id)?'Assumed':'Source');a('Space','Space set aside','','as needed','Template',['as needed','own figure','drawn area'])}
 return L};
const spOne=(u,g)=>{const w=N(g('Width of one unit')),l=N(g('Length of one unit')),f=N(g('Free space around'));return (w+f)*(l+f)};
