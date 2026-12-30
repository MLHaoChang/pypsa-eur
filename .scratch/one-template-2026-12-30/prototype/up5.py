import re
import runpy,json
runpy.run_path('up4.py')
x=open('ext.js').read();e=open('ext.py').read()
def r(a,b,n=1):
    global x
    assert a in x,a[:90]; x=x.replace(a,b,n)
def p(a,b,n=1):
    global e
    assert a in e,a[:90]; e=e.replace(a,b,n)
SRC=dict(T='Template',S='Source',A='Assumed',Y='Yours',C='Calculated',G='Grid code')
def rows(t):
    o=[]
    for l in t.strip().split('\n'):
        a=[z.strip() for z in l.split('|')]
        q=[a[0],a[1],a[2],SRC[a[3]]]
        if len(a)>4: q.append([z.strip() for z in a[4].split(' / ')]); assert a[2] in q[4],l
        o.append(q)
    return o
def grp(t):
    G=[];cur=None
    for b in t.strip().split('\n# '):
        h,_,body=b.lstrip('# ').partition('\n')
        n,_,c=h.partition(' @')
        G.append([n.strip(),rows(body),c.strip() or 0,1])
    return G
R={}
R['place']=grp('''# Weather, more
Weather year of the record||2023|T|2010 / 2015 / 2019 / 2023 / from your own file
Kind of site||strong grid|C|strong grid / weak grid / without a grid
Region for market rules||Germany|T|Germany / Netherlands / Great Britain / United States, Texas / China''')
R['years']=grp('''# Time steps, more
Longer or shorter steps||as chosen above|T|as chosen above / 30 minutes / 6 hours / 1 day / 1 week / 1 month
Own period for each stage||no|T|no / yes, from and until
Weather year of each stage||the same|T|the same / one for each stage
Random number for the sample weeks||1|T
Test if sample weeks are fair||yes|T|yes / no
Weight of each hour||calculated|C|calculated / from a file
# Weight of the stages, more
Weight in the cost||discounted years|C|discounted years / own value
Weight in the years||years until the next stage|C|years until the next stage / own value''')
R['needs']=grp('''# Data centre, more @dc
Computing power per stage|MW|as in step Growth|T
Average use|%|80|A
Energy used beyond the computers|PUE|1.25|A
Share for training|%|60|A
Racks for each kind of computing||calculated|C
Layout of the halls||rows of 20 racks|T
# Making products, more @made
Water, steam and gases per tonne||from the library|S|from the library / own list
Unit the plant is counted in||t an hour|T|t an hour / MW / m³ an hour
Plant runs in batches||no|T|no / yes
# Reactive power and distortion of the loads
Reactive power||from the power factor|C|from the power factor / own value
Distortion from the loads||from the library|S|from the library / from a file / none
Critical, because the outage result showed it||as set above|C|as set above / take from the result
# Fuels and energy carriers
CO2 of natural gas|kg per MWh|201|S
CO2 of diesel|kg per MWh|266|S
CO2 of hydrogen|kg per MWh|0|A
Own energy carrier||none|T''')
R['prof']=grp('''# Shape of a generated load
Shifts a day||3|A
Saturday|% of weekdays|60|A
Weeks shut down||none|T
Cooling in the load|%|20|A
Heating in homes||heat pumps|A|heat pumps / gas / district heating
Heating starts below|°C|15|A
Electric cars at home|%|30|A
# Correct a series
Multiply in some hours||no|T|no / by hour / by weekday / by month
Lowest value||none|T
Highest value||none|T
Shift by|h|0|T
Smooth over|h|0|T
Scale to energy in a year|MWh|no|T
# Wind and solar plants
Position of each plant||as on the map|C|as on the map / own coordinates
Turbine||6 MW, hub 119 m|S|6 MW, hub 119 m / 4.5 MW, hub 100 m / own power curve
Panels||fixed, silicon|S|fixed, silicon / following the sun / own values
Losses not in the weather data|%|8|A
Match to known hours at full load||no|T|no / own value
How it is matched||scale evenly|T|scale evenly / by distribution / shift the peak
# Series for equipment
Lowest output, by hour||none|T|none / from a file
Running cost, by hour||one value|T|one value / from a file
Any other value, by hour||none|T|none / from a file
# Meter data
Read every||15 minutes|T|1 minute / 15 minutes / 30 minutes / 1 hour
Time stamp is||start of the step|A|start of the step / end of the step
Scale to energy in a year||no|T|no / own value''')
R['equip']=grp('''# Backup, more
Kind of backup||calculated|C|calculated / engines / batteries / engines and batteries / fuel cells
Fuel cell||solid oxide|S|solid oxide / proton exchange
Spare engines||1|T
Fuel delivery takes|h|24|A
Gas pipeline keeps working in a grid outage||yes, assumed|A|yes, assumed / no
Battery after an outage||is charged again|T|is charged again / stays low until night
Losses while on its own|%|2|A
Power system||AC with UPS|C|AC with UPS / medium-voltage UPS / 800 V DC / solid-state transformers / compare all
# Must run and heat
Must always run at|% of size|0|T
In winter at least|%|0|T
Less output when hot|% per °C|0.5|S
From|°C|25|S
But never below|%|80|A
# Storage, more
Price for power|M€ per MW|0.12|S
Price for energy|M€ per MWh|0.16|S
Hours at full power|h|2|T
Full again at the end of the year||yes|T|yes / no
Full at the start|%|50|T
Kind of large store||battery|T|battery / pumped water / compressed air / flywheel / hydrogen
Counts as a reserve||yes|T|yes / no
# Smooth fast load changes
Measured power trace||none|T|none / from a file
Changes faster than|Hz|0.1|A
Battery answers within|ms|50|S
Cooling follows after|s|120|A
Control of the smoothing||calculated|C|calculated / own values
# Electrical equipment, more
Choose cables and transformers||together with everything else|C|together with everything else / afterwards
Price list||library 2025|S|library 2025 / own list
Line lengths||from the site plan|C|from the site plan / own values
Least and most of each kind, by stage||not set|T|not set / own table
Prices of the library for||year of building|S|year of building / today''')
R['price']=grp('''# Connection agreement, more
Kind||firm|T|firm / may be cut / firm in some hours
Highest power over the year||one value|T|one value / from a file
Available from||2027|Y
Shared with others||no|T|no / yes, group limit
Limit of the group|MW|none|T
Members of the group||only this site|T
One-time price of the connection|million €|as in the library|S
# Prices by period, more
Price for each unit||one for the site|T|one for the site / by period for each unit
Months, days and hours of each period||as above|T|as above / own table
Price depends on the amount||no|T|no / in steps
Valid from||1 January 2025|S
# Reserve products
Product||fast reserve|T|fast reserve / slow reserve / capacity market / none
Direction||up and down|T|up and down / up / down
Kept for|h|1|S
Offered at most|MW|calculated|C
Which batteries||all|T|all / chosen ones
Market rules||Germany 2025|S|Germany 2025 / Great Britain 2025 / own
Buyer of the reserve||grid operator|A
Price for being available, by hour||one value|T|one value / from a file
Market and price zone||Germany and Luxembourg|S
Version of the prices||newest|S|newest / keep this one
# How the site earns
Revenue model||lower energy bill|T|lower energy bill / selling power / selling products / all together
CO2-free share of the grid, by hour||yearly value|S|yearly value / from a file
Compare with buying from||the grid|T|the grid / a reference contract
Outages a year used for the value of backup|h|from step Outages|C''')
R['rel']=grp('''# Goal, other ways to say it
Hours without supply, at most|h a year|from the goal|C
Energy not supplied, at most|MWh a year|not set|T
Longest single outage|h|not set|T
Hours below the contract|h a year|not set|T
Highest cost of energy not supplied, by busbar|times normal|1|A
# Reserves, more
For errors in the load|%|3|A
For errors in solar|%|10|A
For errors in wind|%|15|A
Fast reserve ready within|s|10|A
Survives the loss of|units|1|T
Battery counts if it lasts|h|1|A
Loss is covered by||all units|T|all units / chosen units''')
R['out']=grp('''# Failure data, more
Failure rate is per||year in service|S|year in service / 1,000 running hours
Weather data already has outages||no|A|no / yes
Range||expected|S|expected / good case and bad case too
Output during service|%|0|A
Ready-made test cases||from the library|S|from the library / none
Chance that one event stops all in a group|%|5|A''')
R['tech']=grp('''# Lines and units that may fail
Each line may fail||yes|T|yes / no
From voltage|kV|10|T
Units that may fail||largest|T|largest / all / chosen ones
Others must take over within|s|10|A
Upload the cases of the grid operator||none|T|none / from a file
# Connection, more
Tap changer is set by||grid operator|A|grid operator / you
Oscillation, at most|MW|not set|G
Background distortion measured on||not measured|A
Part of the grid in the study||site only|T|site only / site and next grid station
Reason for this choice||none|T
# Running without the grid, more
Cases||four critical hours|T|four critical hours / every hour / own list
Kinds of case||all|T|all / switch to island / frequency / faults / voltage dips
Limits shape the least-cost design||yes|T|yes / only checked after
Results change the operation||yes|T|yes / no
Least stored motion energy|MWs|calculated|C
# Control, more
Ready-made settings||holds the grid, 4 %|T|holds the grid, 4 % / follows the grid / own values
Suggested settings||use them|C|use them / keep mine
Way of control with the grid||calculated|C|calculated / follow the grid / hold the voltage / share both
Largest current in a fault|% of normal|120|S
Units in detailed simulation||model from the library|S|model from the library / own model
# Own limits
Limits fuel in each stage||none|T|none / own table
Other limit||none|T|none / own table''')
R['co2']=grp('''# CO2, more
CO2-free share is counted||by year|T|by year / by hour
Limit for each energy carrier||none|T|none / own table''')
R['bud']=grp('''# Loans, more
Paid back||same amount each year|T|same amount each year / same share each year / at the end
Income must cover the payment by|times|1.3|A
Loan at most|%|75|A
Share is counted on||investment|T|investment / investment and interest
Fee|%|1.5|A
Money kept aside|months|6|A
Years before paying back||1|A
# Tax, more
Tax rules||Germany 2025|S|Germany 2025 / United States 2025 / own
Local tax rate|%|410|S
Losses are carried forward||yes|S|yes / no
Wage and training rules met, United States||not needed|T|not needed / yes / no
Limit on interest that lowers tax||from the tax rules|S|from the tax rules / none
Written off by kind of equipment||from the tax rules|S|from the tax rules / own table
# Dates, more
Money is agreed on||1 March 2026|Y
Site is bought on||not set|T
Years in the calculation||33|C
First year is part of a year||counted by months|T|counted by months / counted in full
Investment is paid||evenly while building|A|evenly while building / own years
# Rates, more
Interest on money kept aside|%|2|A
Value at the end||calculated from the remaining life|C|calculated from the remaining life / own value / none
Prices||with inflation|T|with inflation / without inflation
Take inflation out of yearly costs||no|T|no / yes
Life if none is given|years|20|A
Upkeep, energy and service rise differently||no|T|no / own rates
Output falls each year by|%|from the library|S
Parts replaced earlier||from the library|S|from the library / own years
Less sold than calculated|%|0|A
Contract price that just pays off||calculated|C|calculated / not needed''')
R['check']=grp('''# What is calculated
Least-cost design||yes|T|yes / no
Outages||yes|T|yes / no
Load flow and short circuit||yes|T|yes / no
Grid code||yes|T|yes / no
Money||yes|T|yes / no
Report||yes|T|yes / no
Compare designs for||one goal|T|one goal / lowest cost, cleanest and most reliable
Compare ways of supply||no|T|no / grid, own generation and both
Compare ways to connect||no|T|no / firm, may be cut and with battery
Start of the comparison||site as it is|T|site as it is / empty site
Units of one kind at most||8|T
Size of one unit||from the library|S|from the library / own value
Random number||1|T
Rank scenarios by||lifetime cost|T|lifetime cost / investment / CO2
# If the goal is missed
Make it larger by||more reserve|T|more reserve / less energy not supplied
Rounds at most||10|T
Time for all rounds|h|24|Y
Keep||the last design|T|the last design / the first design
Grid results change the sizes||yes|T|yes / no
# How it calculates, more
Hours in each window|h|168|T
Windows overlap by|h|24|T
Stages looked ahead||all|T
Join small busbars||no|T|no / yes, down to a number
Critical hours tested||4 for each limit|T
Two failures: leave out if rarer than|a year|0.000001|A
Load flow accuracy|MW|0.001|T
Simplify first||yes|T|yes / no
Other solver options||none|T
Own rules as program text||none|T
Operation comes from||this calculation|T|this calculation / another project / a file
Results of a detailed simulation||none|T|none / from a file''')
TL={
'price':[['Contracts','Add a contract',['Name','Kind','Price, €/MWh','Amount, MW','From','Until','With','Follows','Rises by, % a year','Lowest price','Highest price','Most MWh a year','Share of the output, %','From which units','Most calls a year','Longest call, h','Notice, h'],[0,['power contract','supply contract','contract for difference','lease','energy as a service','paid for using less','sales contract'],0,0,0,0,0,['fixed price','market price','average price'],0,0,0,0,0,0,0,0,0],['New contract','power contract','58','20','2027','2037','','fixed price','2','none','none','no limit','100','all','no limit','no limit','0']],
 ['Parts of the tariff','Add a part',['Name','Measured on','Price','Unit','When'],[0,['energy bought','energy sold','highest power in a month','highest power in a year','fixed'],0,['€/MWh','€ per kW','€ a month'],0],['New part','energy bought','10','€/MWh','always']]],
'out':[['Groups that fail together','Add a group',['Name','Units','Times a year','Repair, h'],[0,0,0,0],['New group','','0.01','24']]],
'tech':[['Own limits','Add a limit',['Name','Applies to','Must be','Value','Unit'],[0,0,['at most','at least','exactly'],0,0],['New limit','all units','at most','100','MWh a year']]],
'bud':[['Loans','Add a loan',['Name','Share, %','Interest, %','Years'],[0,0,0,0],['New loan','20','6','10']],
 ['Grants and tax credits','Add one',['Name','Kind','Amount, %','For','From','Rules on foreign suppliers met'],[0,['grant','credit on the investment','credit on each MWh'],0,0,0,['yes','no','not checked']],['New grant','grant','10','batteries','2027','not checked']],
 ['Partners','Add a partner',['Name','Owns','Share, %','Gets income from','Pays the tariff','Shares the connection'],[0,0,0,0,['no','yes'],['no','yes']],['New partner','','50','','no','no']],
 ['Other income and costs','Add a line',['Name','Kind','Million € a year','Rises by, %','From','Until'],[0,['income','cost'],0,0,0,0],['New line','cost','1','2','2027','2050']]],
'equip':[['Least and most by stage','Add a line',['Equipment','Stage','At least','At most'],[0,0,0,0],['Batteries','2030','0','100']]]}
r("const SXN=","const SXR="+json.dumps(R,ensure_ascii=False)+";Object.keys(SXR).forEach(k=>{SX[k]=[...(SX[k]||[]),...SXR[k]]});\nconst TL="+json.dumps(TL,ensure_ascii=False)+";\nconst SXN=")
r("map(([q,i])=>{const id=k+'_'+i,","map(([q,i])=>{const rare=!!q[3],id=k+'_'+i,")
r("return {n:q[0],o,on:o?'true':'false'","return {rare,n:q[0],o,on:o?'true':'false'")
r("const G={more:grpOf(gid),","""const tlOf=k=>(TL[k]||[]).map((q,i)=>{const id=k+'_'+i,L=(s.tl||{})[id]||[],set=n=>S({tl:{...(s.tl||{}),[id]:n},run:0}),w=q[2].map((h,j)=>j===0?'1.5fr':'1fr').join(' ')+' 74px';return {n:q[0],a:q[1],e:!L.length,has:L.length>0,h:q[2].map(t=>({t})),gs:'display:grid;gap:8px;min-width:'+(q[2].length*112+90)+'px;align-items:center;grid-template-columns:'+w,add:()=>set([...L,[...q[4]]]),r:L.map((z,j)=>({c:q[3].map((t,m)=>({l:q[2][m]+', line '+(j+1),v:z[m],isSel:!!t,txt:!t,o:(t||[]).map(y=>({t:y})),set:ev=>set(L.map((y,u)=>u===j?y.map((b,d)=>d===m?ev.target.value:b):y))})),l:'Remove '+z[0],del:()=>set(L.filter((_,u)=>u!==j))}))}});
 XP.tl=tlOf(MK);const allM=grpOf(gid),rareN=allM.filter(q=>q.rare).length;
 const G={tl:s.rr===gid?tlOf(gid):[],rare:rareN>0,rOn:s.rr===gid?'true':'false',rT:s.rr===gid?'Hide the rare values':'Show all values, '+(rareN+(TL[gid]||[]).length)+(rareN+(TL[gid]||[]).length===1?' more group':' more groups'),rTg:()=>S({rr:s.rr===gid?'':gid}),more:allM.filter(q=>!q.rare||s.rr===gid),""")
# technical values of each kind of equipment, both modes
EL2={
'grid':'''Kind of site||strong grid|C|strong grid / weak grid
Tap changer set by||grid operator|A|grid operator / you''',
'tr':'''Turns the angle by|°|0|S
Tap now||0|S
Losses to earth|per unit|0|S''',
'gen':'''Fuel||diesel|Y|diesel / gas / hydrogen / biogas
Units in the set||1|Y
Highest output|% of size|100|S
Fuel use at half load|MWh per MWh|2.7|S
Cost of a start|€|1200|A
Cost of a stop|€|0|A
Energy a year, at most|MWh|no limit|T
Reactive power, lowest and highest|Mvar|from the power factor|C
Heat made|MWh per MWh|0|S
Less output when hot|% per °C|0.5|S
Distortion||from the library|S|from the library / from a file''',
'pv':'''Stands on||ground|T|ground / roof / follows the sun
Losses|%|8|A
Reactive power, lowest and highest|Mvar|from the power factor|C
Distortion||from the library|S|from the library / from a file''',
'wind':'''Turbine||6 MW|S|6 MW / 4.5 MW / own power curve
Losses|%|10|A
Reactive power, lowest and highest|Mvar|from the power factor|C
Distortion||from the library|S|from the library / from a file''',
'bat':'''Hours at full power|h|2|T
Full at the start|%|50|T
Full again at the end of the year||yes|T|yes / no
Price for power|M€ per MW|0.12|S
Price for energy|M€ per MWh|0.16|S
Smooths fast load changes||no|T|no / yes''',
'store':'''Kind||heat|T|heat / hydrogen / pumped water / compressed air
Full again at the end of the year||yes|T|yes / no
Inflow|MWh a year|0|T''',
'conv':'''Output||product|T|product / heat / cooling / hydrogen
Heat source temperature|°C|10|S
Share of the ideal efficiency|%|45|S
Counted in||MW put in|T|MW put in / amount made
Must never fail||no|T|no / yes
Largest motor|MW|0.5|A
Stays on in a dip|ms|150|A
Starts again after|min|20|A
Hottest outside temperature|°C|40|S
Distortion||from the library|S|from the library / from a file''',
'comp':'''Smallest step|Mvar|0.5|S''',
'load':'''Reactive power|Mvar|from the power factor|C
Counts as||use|T|use / feed-in
Distortion||from the library|S|from the library / from a file''',
'cable':'''Current||AC|T|AC / DC
Resistance|ohm per km|0.05|S
Reactance|ohm per km|0.11|S
Capacitance|nF per km|280|S
Cables side by side||1|T
Highest load|%|100|T
Length from||site plan|C|site plan / own value / route on the map''',
'bus':'''Energy||electricity|T|electricity / direct current / heat / hydrogen / gas
Role in the load flow||calculated|C|calculated / holds the voltage / fixed power / reference
Position||from the site plan|C
Earth element, active and reactive||0 and 0|T'''}
E2={k:rows(v)+[['Any other model value','','none','Template']] for k,v in EL2.items()}
r("const LIFE=","const EL2="+json.dumps(E2,ensure_ascii=False)+";Object.keys(EL2).forEach(k=>{const h=EL[k].map(q=>q[0]);EL[k]=[...EL[k],...EL2[k].filter(q=>!h.includes(q[0]))]});\nconst LIFE=")
r("const EX={n:xs.n,","const seenF=[...EXF(xs),...(xs.ty==='grid'?GRX:[])].map(q=>q[0]);const EX={tv:!!s.tv&&!!xs.id,tvO:s.tv?'true':'false',tvS:s.tv?'−':'+',tvG:()=>S({tv:!s.tv}),tF:(EL[xs.ty]||[]).filter(q=>!seenF.includes(q[0])).map(pf),n:xs.n,")
p("flds('EX.f',_f5)+'</section></sc-if>'","flds('EX.f',_f5)+q('<div style=\"border-top:1px solid #e0e0e0;margin-top:8px\"><button type=\"button\" aria-expanded=\"{{EX.tvO}}\" onClick=\"{{EX.tvG}}\" style=\"display:flex;width:100%;min-height:54px;align-items:center;border:0;background:none;padding:0;font:inherit;font-size:16px;font-weight:600;color:#222;cursor:pointer;text-align:left\"><span style=\"flex:1\">Technical values</span><span aria-hidden=\"true\" style=\"font-size:20px\">{{EX.tvS}}</span></button><sc-if value=\"{{EX.tv}}\">')+flds('EX.tF',_f5)+'</sc-if></div></section></sc-if>'")
p("\n_bar=q(","""
_tl=lambda L:q('<sc-for list="{{'+L+'}}" as="z"><section style="display:flex;flex-direction:column;gap:8px"><div style="display:flex;gap:12px;align-items:center;justify-content:space-between"><h3 style="margin:0;font-size:16px;font-weight:600">{{z.n}}</h3><button type="button" onClick="{{z.add}}" style="«B2»">{{z.a}}</button></div><sc-if value="{{z.has}}"><div style="overflow-x:auto"><div style="{{z.gs}};font-size:13px;font-weight:600;color:#4d4d4d;padding-bottom:6px"><sc-for list="{{z.h}}" as="g"><span>{{g.t}}</span></sc-for></div><sc-for list="{{z.r}}" as="t"><div style="{{z.gs}};padding-bottom:8px"><sc-for list="{{t.c}}" as="g"><span style="min-width:0"><sc-if value="{{g.txt}}"><input aria-label="{{g.l}}" value="{{g.v}}" onChange="{{g.set}}" style="«INP»;width:100%;box-sizing:border-box"></sc-if><sc-if value="{{g.isSel}}"><select aria-label="{{g.l}}" value="{{g.v}}" onChange="{{g.set}}" style="«INP»;width:100%;box-sizing:border-box"><sc-for list="{{g.o}}" as="q"><option value="{{q.t}}">{{q.t}}</option></sc-for></select></sc-if></span></sc-for><button type="button" aria-label="{{t.l}}" onClick="{{t.del}}" style="«RM»">Remove</button></div></sc-for></div></sc-if></section></sc-for>')
_more+=_tl('G.tl')+q('<sc-if value="{{G.rare}}"><div><button type="button" aria-expanded="{{G.rOn}}" onClick="{{G.rTg}}" style="«B2»">{{G.rT}}</button></div></sc-if>')
_bar=q(""")
p("small(flds('m.f',_f5)))+'</sc-for></div>","small(flds('m.f',_f5)))+'</sc-for><div style=\"grid-column:1 / 3;display:flex;flex-direction:column;gap:14px\">'+small(_tl('XP.tl'))+'</div></div>")
p("sw:INIT.sw||'tpl',","sw:INIT.sw||'tpl',rr:INIT.rr||'',tl:INIT.tl||{},tv:false,")
# results and hand-over
i=x.index("const RVS=[");k=x.index("];\n",i)
RV2={
'Energy':[['Each unit, hour by hour',['Unit','Hour','Power','State'],[['Grid connection','14 January, 18:00','24 MW','running'],['Batteries','14 January, 18:00','8 MW','giving'],['Backup engines','14 January, 18:00','0 MW','ready']]],['Plan against operation',['Figure','Planned','In hourly operation'],[['Energy cost','68 €/MWh','71 €/MWh'],['Starts of large units','not counted','212']]]],
'Money':[['Cost of each product',['Product','Cost'],[['Electricity','84 €/MWh'],['Hydrogen','5.10 €/kg'],['Ammonia','920 €/t']]],['Yearly cash flow',['Year','Income','Costs','Loan','Left'],[['2027','18','9','6','3'],['2030','24','11','6','7'],['2035','31','14','6','11']]],['Price that just pays off',['Contract','Price'],[['Power contract','61 €/MWh'],['Product','780 €/t']]]],
'Grid':[['Transformers and taps',['Transformer','Load','Tap'],[['Transformer 1','62 %','+2'],['Transformer 2','58 %','0']]],['Reactive power',['Unit','Now','Can give'],[['Batteries','6 Mvar','12 Mvar'],['Solar','2 Mvar','9 Mvar']]],['Room for more at each busbar',['Busbar','More load','More generation'],[['Main busbar','18 MW','24 MW'],['Site intake','35 MW','40 MW']]],['A larger grid connection',['Choice','Price','Pays off if closer than'],[['Second line','6.2 million €','4.1 km'],['Batteries instead','5.4 million €','always']]]],
'Reliability':[['Quick estimate',['Figure','Value'],[['Hours without supply','3.1 a year'],['Largest gap','6 MW']]],['Reserves held',['Reserve','Needed','Held at the worst hour'],[['Running reserve','6 MW','7.2 MW'],['Extra capacity','15 %','18 %'],['After the loss of a unit','6 MW','6.4 MW']]],['How parts depend on each other',['Path','Parts in a row','Works'],[['Grid','line, transformer, busbar','99.93 %'],['Backup','engine, switch, busbar','98.9 %']]],['Special test cases',['Case','Without supply','Means'],[['A week without wind and sun','0 h','held'],['Heat wave','0.4 h','held'],['Grid off for 72 hours','0 h','held']]]],
'Decision':[['Other designs',['Design','Investment','Without supply','CO2-free'],[['This design','100 %','2.7 h','80 %'],['Cheapest','91 %','6.8 h','62 %'],['Cleanest','122 %','2.9 h','97 %']]],['Best design if prices change',['Grid price','Cheap equipment','Expensive equipment'],[['Low','grid and batteries','grid only'],['High','solar and batteries','engines and batteries']]],['Ways to improve',['Step','Saves','Costs'],[['Second line to the site','0.8 h a year','6.2 million €'],['One more battery','0.4 h a year','1.4 million €']]],['Are the results plausible?',['Test','State'],[['Energy in equals energy out','Passed'],['No value outside its range','Passed'],['Same as before the last change','No, inputs changed since then']]]],
'Hand over':[['Files',['File','For'],[['Excel with all inputs and results','you'],['Equipment and switchgear list','purchase'],['PSS/E and PowerFactory cases of each critical hour','grid operator'],['Control settings','supplier'],['Evidence of this run','auditor'],['3D model','architect'],['List of values still missing','your team']]],['For the grid operator',['Document','State','Still needed'],[['Load flow study','ready',''],['Short circuit study','ready',''],['Power quality study','open','distortion measured in the grid']]],['Comments of the grid operator',['Comment','Answer','State'],[['Which fault level was used?','1,800 MVA, lowest value','answered']]]]}
d=x[i:k]
for g,L in RV2.items():
    n=json.dumps([q[0] for q in L],ensure_ascii=False)[1:-1]
    a="['"+g+"',["
    d=d.replace(a,a+'%%'+g+'%%') if a in d else d+",['"+g+"',["+n+"]]"
    j=d.find('%%'+g+'%%')
    if j>=0:
        m=d.index(']]',j); d=d[:m]+','+n+d[m:]; d=d.replace('%%'+g+'%%','')
x=x[:i]+d+x[k:]
r("const RVT=(n,c)=>{","const RV2="+json.dumps({q[0]:[q[1],q[2]] for L in RV2.values() for q in L},ensure_ascii=False)+";\nconst RVT=(n,c)=>{if(RV2[n])return RV2[n];")
# settings
r("['Voice','sel','on',['on','off']]","['Voice','sel','on',['on','off']],['Look things up on the web','sel','ask me first',['ask me first','never','always']],['Model for its memory','sel','as the chat',['as the chat','fast']],['Own skills','btn','Add'],['Connected tools','btn','Manage'],['Past chats','btn','Open'],['Uploaded files','btn','Manage']")
r("['Log of all changes','btn','Open']","['Log of all changes','btn','Open'],['Organisations','btn','Manage'],['Waiting calculations','btn','Manage'],['Older projects on this computer','btn','Bring in'],['Solvers','btn','Check'],['Log file of the program','btn','Show']")
r("['Market prices','btn','Connect']","['Market prices','btn','Connect'],['Fetch prices by itself','sel','on',['on','off']]")
r("['net','Network','Excel, CSV, NetCDF, MATPOWER']","['net','Network','PSS/E, PowerFactory, PLEXOS, MATPOWER, Excel, NetCDF, or a known test network'],['fold','Project or folder','A project file or a folder from this computer'],['emt','Results of another program','PowerFactory, PSS/E or a detailed simulation, to compare']")
r("net:['Prices','Failure data']}[im]","net:['Prices','Failure data'],fold:['Results, calculated again'],emt:['Settings of the inverters']}[im]")
r("const IR={work:[","const IR={fold:[['Project name','Harbour north','','Project file',now('place.Project name','New project'),ek('place.Project name','Harbour north')],['Interest rate','6.5','%','Project file',now('bud.Interest rate','7'),ek('bud.Interest rate','6.5')]],emt:[['Lowest frequency after the switch','49.3','Hz','Result file, line 12','49.4 here, 0.1 apart',a=>{}],['Highest current in a fault','118','% of normal','Result file, line 31','120 here, 2 apart',a=>{}]],work:[")
r("return {Z,GV,","const ro=(k,l)=>l.map(a=>{const id='im.'+k+'.'+a[0];return {n:a[0],v:e_[id]!==undefined?e_[id]:a[1],o:a[2].map(t=>({t})),set:ev=>S({edits:{...e_,[id]:ev.target.value}})}});const IX={how:ro(im,{work:[['Prices are from','2025',['2025','2024','2023','2020']],['Decimal sign','point',['point','comma']]],sheet:[['Column with the name','A',['A','B','C','D']],['Column with the size','C',['A','B','C','D','E']],['Unit of the size','MW',['kW','MW','MVA']],['Decimal sign','point',['point','comma']],['Money','€',['€','US$','CNY']],['Prices are from','2025',['2025','2024','2023','2020']]],deal:[['Decimal sign','point',['point','comma']],['Newest terms','from the file',['from the file','look up on the web, ask me first']]],hours:[['Values are for','start of the step',['start of the step','end of the step']],['Decimal sign','point',['point','comma']]],net:[['Repair 1: line without a length','use the distance on the map',['use the distance on the map','skip']],['Repair 2: two busbars with one name','rename the second',['rename the second','skip']]],code:[['Pages','all',['all','own range']],['State','to be checked',['to be checked','confirmed','not in use']]],fold:[['Take over results','no',['no','yes']]],emt:[['Counts as the same if within','2 %',['1 %','2 %','5 %']]]}[im]||[])};\n return {IX,Z,GV,")
p('Found in the file</h2>','Found in the file</h2><div style="display:flex;flex-wrap:wrap;gap:12px 20px"><sc-for list="{{IX.how}}" as="h"><label style="display:flex;flex-direction:column;gap:4px;font-size:14px">{{h.n}}<select value="{{h.v}}" onChange="{{h.set}}" style="«INP»;min-width:170px"><sc-for list="{{h.o}}" as="q"><option value="{{q.t}}">{{q.t}}</option></sc-for></select></label></sc-for></div>')
p('</tr></sc-for></tbody></table></div>','</tr></sc-for></tbody></table></div>') if False else None
r("const RG=RVS.find","const fixG={sh:s.rn==='All grid checks',t:s.fixd?'The fixes are in the inputs. Calculate again.':'',go:()=>S({fixd:true,run:0,edits:{...e_,'xtech_2.Processes start again after':'15'}})};const RG=RVS.find")
r("return {IX,Z,","return {IX,FX:fixG,Z,")
p("{{RV.n}}</h3>","{{RV.n}}</h3><sc-if value=\"{{FX.sh}}\"><div style=\"display:flex;gap:12px;align-items:center;margin-bottom:10px;font-size:14px\"><button type=\"button\" onClick=\"{{FX.go}}\" style=\"min-height:40px;padding:0 14px;border-radius:8px;border:1px solid #8c8c8c;background:#fff;color:#222;font:inherit;font-weight:600;cursor:pointer\">Use the suggested fixes</button><span>{{FX.t}}</span></div></sc-if>")
# drop the second Site plan button: the four views have their own switch
e,_n=re.subn(r'<button type="button" onClick="\{\{HD\.toM\}\}" style="\'\+BT\+\'">Site plan</button>','',e);assert _n==1,_n
open('ext.js','w').write(x);open('ext.py','w').write(e)
