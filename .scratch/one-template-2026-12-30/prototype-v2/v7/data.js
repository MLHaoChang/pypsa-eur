// ===== ONE SOURCE for units, sizes, years, cost, space, area and results (port); the other templates come from TB (flow.py) =====
const YR0=[2027,2030,2035,2040,2045,2050];
const nice=x=>x>=1000?Math.round(x/50)*50:x>=100?Math.round(x/10)*10:x>=10?Math.round(x):Math.round(x*2)/2;
const BUSES={port:[{id:'go',n:'Grid operator',kv:110},{id:'si',n:'Site intake',kv:110,from:'go'},{id:'mb',n:'Main busbar',kv:33,from:'si'},{id:'ct',n:'Container terminal',kv:11,from:'mb'},{id:'qu',n:'Quay',kv:11,from:'mb'}]};
// z: size today and in each stage. t: kind. sp: width, length, height of one unit, free space around, capacity of one unit
const UPORT=[
{id:'station',n:'Grid connection',t:'grid',k:'Grid operator, 110 kV',bus:'go',u:'MW',z:SZ7.gridc,c:.15,f:.12,r:6,built:2012,eol:2072,away:1,w:'Carries cranes, ships and electrolyser'},
{id:'grid',n:'Transformers',t:'tr',k:'110 kV to 33 kV',bus:'mb',from:'si',u:'MVA',z:SZ7.grid,c:.03,f:.006,r:340,built:2012,eol:2052,sp:[4,6,4.2,3,125],w:'One can fail without an outage'},
{id:'terminal',n:'Cranes and terminal',t:'load',k:'Need',bus:'ct',u:'MW',z:SZ7.terminal},
{id:'ships',n:'Power for ships',t:'load',k:'Need',bus:'qu',u:'MW',z:SZ7.ships},
{id:'trucks',n:'Truck charging',t:'load',k:'Need',bus:'qu',u:'MW',z:SZ7.trucks},
{id:'gen',n:'Diesel engines',t:'gen',k:'Backup engine',bus:'ct',u:'MW',z:SZ7.gen,c:.7,f:.9,r:48,built:2009,eol:2034,sp:[3,8,3.2,1.5,3.25],fuel:'diesel'},
{id:'bat',n:'Battery',t:'bat',k:'Battery',bus:'qu',u:'MWh',z:SZ7.bat,c:.28,f:.3,r:36,built:2021,eol:2036,sp:[2.4,6.1,2.9,1.2,2.75]},
{id:'bat2',n:'New batteries',t:'bat',k:'Battery',add:1,bus:'mb',u:'MWh',z:SZ7.bat2,c:.28,f:.3,r:36,life:15,sp:[2.4,6.1,2.9,1.2,5],w:'Cover crane peaks and short outages'},
{id:'gen2',n:'New backup engines',t:'gen',k:'Backup engine',add:1,bus:'mb',u:'MW',z:SZ7.gen2,c:.7,f:.9,r:48,life:25,sp:[3,12,3.4,2,4],fuel:'e-methanol',w:'Keep refrigerated containers cold'},
{id:'pv',n:'New solar field',t:'pv',k:'Solar, beside the site',add:1,bus:'mb',u:'MW',z:SZ7.pv,c:.55,f:.2,r:24,life:30,away:1,sp:[86,86,2.4,0,1],w:'Lowers energy cost and CO2'},
{id:'ely',n:'New electrolyser',t:'conv',k:'Makes hydrogen',add:1,bus:'mb',u:'MW',z:SZ7.ely,c:1.3,f:1.2,r:24,life:20,sp:[4.5,13,7,2.3,9.6],w:'Makes the hydrogen for e-methanol'},
{id:'meoh',n:'New methanol plant',t:'conv',k:'Makes e-methanol',add:1,bus:'mb',u:'t a day',z:SZ7.meoh,c:.6,f:1.5,r:48,life:25,sp:[16,9,22,2.6,100],w:'Turns hydrogen and CO2 into ship fuel'},
{id:'tank',n:'New e-methanol tanks',t:'store',k:'Stores e-methanol',add:1,bus:'',u:'t',z:SZ7.tank,c:.002,f:.01,r:72,life:30,sp:[9.2,9.2,8,1.6,500],w:'Holds two weeks of ship fuel'}];
const LINES={n:'Lines and cables',u:'MVA',z:[62,72,102,136,171,205,240],c:.02,w:'Carry the power to every part'};
const LINK={port:[['ely','meoh','hydrogen','#a86a00'],['meoh','tank','e-methanol','#7a4fa3']]};
// highest loading in 2050 of each unit, share of its size
const LOADP={station:98,grid:48,bat2:81,gen2:67,pv:96,ely:86,meoh:88,tank:70,gen:62,bat:78};
const KM={'Grid connection':['grid','Grid operator','station'],Transformers:['tr','Transformer','grid'],'Gas engines':['gen','Backup engine','gen'],'Backup engines':['gen','Backup engine','gen'],'Backup engine':['gen','Backup engine','gen'],'Diesel engines':['gen','Backup engine','gen'],'Combined heat and power':['gen','Power and heat','gen'],Batteries:['bat','Battery','bat'],Solar:['pv','Solar','pv'],Wind:['wind','Wind',''],'Voltage support':['comp','Voltage support','grid'],'Heat store':['store','Storage','tank'],'Hydrogen storage':['store','Storage','tank'],'Ore store':['store','Storage',''],Electrolyser:['conv','Makes hydrogen','ely'],'Methanol plant':['conv','Makes e-methanol','meoh'],'Ammonia plant':['conv','Makes ammonia','meoh']};
const RP7={grid:[.12,6],tr:[.006,340],gen:[.9,48],pv:[.2,24],wind:[1.4,60],bat:[.3,36],store:[.05,48],conv:[.8,40],comp:[.4,24]},SP7={gen:[3,12,3.4,2,4],bat:[2.4,6.1,2.9,1.2,5],conv:[4.5,13,7,2.3,10],store:[9.2,9.2,8,1.6,500],tr:[4,6,4.2,3,125],comp:[6,10,4,2,30],pv:[86,86,2.4,0,1],wind:[30,30,119,0,6]};
const units0=k=>{if(k==='port')return UPORT.map(u=>({...u,z:[...u.z]}));const t=TB[k],L=[],bus='mb';
 t.eq.forEach((e,i)=>{const m=KM[e[0]]||['conv',e[0],'ely'],z=[0,...YR0.map((y,j)=>nice(e[2]+(e[3]-e[2])*j/5))],old=m[0]==='grid'||m[0]==='tr';if(old)z[0]=nice(e[2]*.8);
  L.push({id:'q'+i,n:old?e[0]:'New '+e[0].charAt(0).toLowerCase()+e[0].slice(1),t:m[0],k:m[1],th:m[2],bus:m[0]==='grid'?'go':bus,from:m[0]==='tr'?'go':undefined,u:e[1],z,c:e[4],f:RP7[m[0]][0],r:RP7[m[0]][1],add:old?0:1,life:m[0]==='bat'?15:25,built:old?2012:undefined,eol:old?2052:undefined,away:m[0]==='grid'||m[0]==='pv'||m[0]==='wind'?1:0,sp:SP7[m[0]],w:e[5]})});
 if(!L.some(u=>u.t==='tr'))L.splice(1,0,{id:'qt',n:'Transformers',t:'tr',k:'110 kV to 33 kV',th:'grid',bus,from:'go',u:'MVA',z:[L[0].z[0],...YR0.map((y,j)=>nice(L[0].z[j+1]*1.8))],c:.03,f:.006,r:340,built:2012,eol:2052,sp:SP7.tr,w:'One can fail without an outage'});
 t.ty.forEach((y,i)=>{if(y[1]==='made'&&!/lectric/.test(y[0]))return;L.push({id:'n'+i,n:y[0],t:'load',k:y[1]==='made'?'Sold':'Need',bus,u:y[2],z:[y[3],...YR0.map((q,j)=>nice(y[3]+(y[4]-y[3])*j/5))]})});return L};
const buses0=k=>(BUSES[k]||[{id:'go',n:'Grid operator',kv:110},{id:'mb',n:'Main busbar',kv:33,from:'go'}]).map(b=>({...b}));
// area of the campus and for new equipment, hectares
const AREA0={site:.82,neu:.32,margin:10};
const RNAME={dc:'the data centre',port:'the port',plant:'the plant',h2:'deliveries',mg:'the island',cc:'the mill',ipp:'the power sales',depot:'the chargers',own:'your site'};
const HARD=[2029,2034,2039,2044,2049,2055],HF=[.78,1,.86,.82,.89,.93];
const CAUSE=[['Grid line repair',46],['Two transformers at once',18],['Engine does not start',15],['Battery empty after 2 hours',12],['Several failures at once',9]];
const CHECKS=[['Voltage at every point','0.97 to 1.03 per unit','allowed 0.95 to 1.05'],['Loading of cables and transformers','highest 84 %','allowed 100 %, also with one part failed'],['Behaviour during a grid fault','stays connected','reactive current as required'],['Frequency without the grid','lowest 49.4 Hz','allowed 49.0 Hz'],['Power quality','voltage distortion 2.1 %','allowed 3 %']];
const RUNQ=[['How reliable is the site today?','Outages and load flow of the site without upgrades'],['Which equipment costs least?','All stages and hours together, limits included'],['Does it hold when parts fail?','Outages with load flow, every stage in its hardest year'],['Does it meet the grid rules?','Voltage, fault, frequency and power quality with the chosen control'],['Do all parts use the same design?','Cost, reliability and grid results are compared']];
const TIPS={choose:['Which template fits me?','What can I plan here?'],place:['What does the place change?','Which grid rules apply here?'],years:['How many stages make sense?','What happens between the years?'],exist:['What retires before 2050?','What is missing on my site?'],needs:['What do sites like this need?','Do I need cooling or heat?'],grow:['What if cranes grow 20 % more?','Can I keep both cases?'],prof:['Is this profile realistic?','I only have monthly values'],equip:['Does it fit on my site?','Which one costs the most?'],price:['What if electricity costs 20 % more?','Which price matters most?'],rel:['Which goal fits this site?','What does a higher goal cost?'],out:['Which outage hurts most?','Where do the failure values come from?'],tech:['Explain these limits','What if a cable is too small?'],co2:['How do I reach 100 % carbon-free?','What counts as CO2 here?'],bud:['Is 7 % interest right?','What if my money is limited?'],check:['Is anything still open?','Which values are still assumed?'],run:['How long does it take?','Can I close the window?'],res:['Why 2034?','Why these batteries?']};
