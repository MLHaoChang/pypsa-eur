cd /tmp/claude-0/s/731654885884/scratchpad/tplpics/canvas/project; python3 -W ignore ../../flow.py || exit 1; python3 - <<'E'
import re,json
s=open('Main.dc.html').read();m=re.search(r'"height":\d+\}\}\'>',s);js=s[m.end():s.index('</script>\n</body>')]
h=s.split('<script type="text/x-dc"')[0]
refs=sorted(set(re.findall(r'\{\{([a-zA-Z0-9_.]+)\}\}',h)))
loops=set(re.findall(r'as="(\w+)"',h))
open('../../t.js','w').write("class DCLogic{constructor(){} setState(o){Object.assign(this.state,o)}}\n"+js+"\nconst refs="+json.dumps(refs)+",loops=new Set("+json.dumps(sorted(loops))+""");let n=0;
const chk=(v,w)=>{for(const r of refs){const p=r.split('.');if(loops.has(p[0]))continue;let x=v;for(const q of p){if(x===undefined||x===null||!(q in Object(x)))throw Error(w+' missing '+r);x=x[q]}if(x===undefined)throw Error(w+' undefined '+r)}const j=JSON.stringify(v);if(/NaN|undefined|Infinity/.test(j))throw Error(w+' bad '+j.match(/.{60}(NaN|undefined|Infinity).{20}/)[0]);n++};
for(const k of Object.keys(T).filter(q=>!process.argv[2]||q===process.argv[2])){for(const step of ['choose','site','goal','run','res'])for(const mode of ['g','e']){const c=new Component();c.renderVals().cards.find(x=>x.name===T[k].name).pick();c.state.step=step;c.state.mode=mode;let v=c.renderVals();v.addType();v.addYear();c.renderVals().rows[0].del();chk(c.renderVals(),k+step+mode)}
 const c=new Component();c.renderVals().cards.find(x=>x.name===T[k].name).pick();c.state.mode='e';const n0=c.renderVals().W.rows.length;
 for(let i=0;i<c.renderVals().W.add.length;i++){c.renderVals().W.add[i].go();chk(c.renderVals(),k+'add'+i);for(const tb of c.renderVals().W.pTabs.map((_,j)=>j)){const w=c.renderVals().W;if(w.pTabs[tb]){w.pTabs[tb].go();chk(c.renderVals(),k+'tab')}}}
 if(c.renderVals().W.rows.length!==n0+10)throw Error('add');c.renderVals().W.del();c.renderVals().W.undo();if(c.renderVals().W.rows.length!==n0+10)throw Error('undo');c.state.run=5;
 for(let i=0;i<c.renderVals().W.tree.length;i++){c.renderVals().W.tree[i].go();chk(c.renderVals(),k+'tree'+i)}}
for(const k of Object.keys(T).filter(q=>!process.argv[2]||q===process.argv[2])){const c=new Component(),V=()=>c.renderVals();V().cards.find(x=>x.name===T[k].name).pick();
 for(let i=0;i<13;i++){if(!V().G.show)throw Error('wizard hidden');for(const A of V().G.add.slice(0,2))0;const Z=V().Z;if(V().G.is.ser)for(let g=0;g<Z.groups.length;g++)for(let q=0;q<Z.groups[g].items.length;q++){V().Z.groups[g].items[q].sel();for(let w=0;w<4;w++){V().Z.views[w].go();chk(V(),k+' series '+V().Z.n+w)}for(let w=V().Z.srcs.length-1;w>=0;w--)V().Z.srcs[w].go();const F=V().Z.fields.find(f=>f.txt);F.set({target:{value:'50'}});V().Z.setY({target:{value:String(c.state.years[1])}});chk(V(),k+' year');V().Z.setY({target:{value:'all'}})}
  if(V().G.is.needs){V().G.add[0].go();V().G.add[1].go();chk(V(),k+'add');V().G.need[1].del()}if(V().G.is.years){V().G.pre[1].go();chk(V(),k+'yrs');V().G.pre[2].go()}
  if(i<12&&V().canCalc)throw Error('too early');chk(V(),k+'step'+i);if(i<12)V().G.next()}
 if(!V().G.is.check||!V().canCalc)throw Error(k+' check '+V().G.leftT);
 c.state.pg='p';for(let i=0;i<8;i++){V().PR.tabs[i].go();chk(V(),k+'tab'+i)}V().PR.sc[1].add();V().PR.sc[1].del();if(V().PR.sc.length!==3)throw Error('tree '+V().PR.sc.length);V().PR.save();V().PR.calcAll();chk(V(),k+'proj');
 c.state.pg='';for(const st of ['choose','site','res']){c.state.step=st;c.state.ask=true;c.state.ms=[];for(let i=0;i<V().AS.qs.length;i++){V().AS.qs[i].go();const m=V().AS.ms[V().AS.ms.length-1];if(m.open)m.yes();chk(V(),k+'ask')}}}
console.log(n,'views ok')""")
E
for k in dc port plant h2 mg cc ipp depot own; do echo $k; done | xargs -P 4 -I{} sh -c 'timeout 80 node ../../t.js {} 2>&1 | grep -E "Error|views|at " | head -4 | sed "s/^/{}: /"'
