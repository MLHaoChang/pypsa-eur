# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""Digest of per-draw arrays at 1 h steps, whole-MW fleets."""
import hashlib, numpy as np
from services.adequacy import mc as M, mc_zonal as Z
from services.adequacy.copt import CoptUnit as U
H=400
def h(d):
    s=hashlib.sha256()
    for k in d: s.update(np.asarray(d[k][0],float).tobytes()); s.update(np.asarray(d[k][1],float).tobytes())
    return s.hexdigest()[:16]
rng=np.arange(H)
prof=(rng%4)/4
units=(U("a",100.,.1,mttr_hours=10.),U("b",50.,.2,mttr_hours=20.),U("c",25.,.05,mttr_hours=5.),U("p",40.,.1,mttr_hours=30.,profile=prof),U("z",10.,0.,mttr_hours=5.))
res=150+40*np.sin(rng/24*2*np.pi)+.37
st=(M.StorageSpec("s1",20.,80.,.95,.9),M.StorageSpec("s2",10.,20.,.9,.95))
per=((2030,0,200),(2040,200,400))
class E: pass
import types
cc=(types.SimpleNamespace(name="ev",q=.02,mttr_hours=12.,members=(0,1)),)
def inp(**k): return M.MCInputs(units=units,residual=res,weights=np.full(H,2.),periods=per,storage=st,nyears=1.,**k)
print("plain",h(M._simulate_blocks(inp(),draws=64,seed=7)))
print("cc",h(M._simulate_blocks(inp(common_cause=cc,planned_out=((2,(rng>50)&(rng<90)),)),draws=64,seed=7)))
pk=(M.PocketSpec("P",(("f1",.1,8.),("f2",.1,8.)),np.full(H,30.),units=("b",),stores=("s2",)),)
print("pocket",h(M._simulate_blocks(inp(pockets=pk),draws=64,seed=7)))
grid=M.MCInputs(units=(U("g1",80.,.1,mttr_hours=15.),U("g2",60.,.1,mttr_hours=15.)),residual=np.full(H,70.),weights=np.full(H,2.),periods=per,storage=(M.StorageSpec("gs",15.,60.,.9,.9),),nyears=1.)
area=Z.GridArea(import_idx=(1,),firm_import_mw=np.zeros(H),delivery_ratio=np.ones(H),grid=grid,stream=0,common_mode=(Z.CommonMode(link="b",q=.03,mttr_hours=9.,stream=0),)) 
print("zonal",h(Z.simulate_zonal_blocks(Z.ZonalInputs(hub=inp(),areas=(area,)),draws=64,seed=7)))
