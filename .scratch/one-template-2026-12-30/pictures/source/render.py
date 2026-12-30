import bpy,sys,math,random
from mathutils import Vector,noise
import warnings;warnings.simplefilter('ignore')
k,out,w,spp=sys.argv[1],sys.argv[2],int(sys.argv[3]),int(sys.argv[4])
D='./'
k0=k;k={'port':'nh3','plant':'dc','depot':'dc'}.get(k,k)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=D+f'glb/{k0}.glb')
sc=bpy.context.scene;random.seed(4)
def nodes(name):
    m=bpy.data.materials.new(name);m.use_nodes=True;return m,m.node_tree.nodes,m.node_tree.links,m.node_tree.nodes['Principled BSDF']
def tex(name,img,scale,tint=(1,1,1),rough=.9,bump=.15,mix=.0,mixc=(0,0,0),big=True):
    m,n,l,b=nodes(name);g=n.new('ShaderNodeNewGeometry');mp=n.new('ShaderNodeMapping');mp.inputs['Scale'].default_value=(1/scale,)*3
    t=n.new('ShaderNodeTexImage');t.image=bpy.data.images.load(D+'tex/'+img,check_existing=True);t.projection='BOX';t.projection_blend=.3
    l.new(g.outputs['Position'],mp.inputs['Vector']);l.new(mp.outputs['Vector'],t.inputs['Vector'])
    mu=n.new('ShaderNodeMix');mu.data_type='RGBA';mu.blend_type='MULTIPLY';mu.inputs[0].default_value=1;l.new(t.outputs['Color'],mu.inputs[6]);mu.inputs[7].default_value=(*tint,1);c=mu.outputs[2]
    if big:
        nz=n.new('ShaderNodeTexNoise');nz.inputs['Scale'].default_value=.035;nz.inputs['Detail'].default_value=6;l.new(g.outputs['Position'],nz.inputs['Vector'])
        r=n.new('ShaderNodeMapRange');r.inputs[1].default_value=.3;r.inputs[2].default_value=.7;r.inputs[3].default_value=.65;r.inputs[4].default_value=1.2;l.new(nz.outputs[0],r.inputs[0])
        h=n.new('ShaderNodeHueSaturation');l.new(r.outputs[0],h.inputs['Value']);l.new(c,h.inputs['Color']);c=h.outputs[0]
    l.new(c,b.inputs['Base Color']);b.inputs['Roughness'].default_value=rough
    bp=n.new('ShaderNodeBump');bp.inputs['Strength'].default_value=bump;l.new(t.outputs['Color'],bp.inputs['Height']);l.new(bp.outputs[0],b.inputs['Normal']);return m
def lin(h):
    f=lambda v:(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4);return tuple(f(int(h[i:i+2],16)/255) for i in(0,2,4))
def plain(name,c,rough=.55,metal=0,dirt=.18):
    m,n,l,b=nodes(name);g=n.new('ShaderNodeNewGeometry');nz=n.new('ShaderNodeTexNoise');nz.inputs['Scale'].default_value=.6;nz.inputs['Detail'].default_value=8;l.new(g.outputs['Position'],nz.inputs['Vector'])
    r=n.new('ShaderNodeMapRange');r.inputs[3].default_value=1-dirt*1.6;r.inputs[4].default_value=1+dirt*.4;l.new(nz.outputs[0],r.inputs[0]);h=n.new('ShaderNodeHueSaturation');h.inputs['Color'].default_value=(*c,1);l.new(r.outputs[0],h.inputs['Value']);l.new(h.outputs[0],b.inputs['Base Color'])
    b.inputs['Roughness'].default_value=rough;b.inputs['Metallic'].default_value=metal;return m
def clad(name,c,p=.55):
    m=plain(name,c,.45,.0,.14);n=m.node_tree.nodes;l=m.node_tree.links;b=n['Principled BSDF'];g=n.new('ShaderNodeNewGeometry');sx=n.new('ShaderNodeSeparateXYZ');l.new(g.outputs['Position'],sx.inputs[0]);a=n.new('ShaderNodeMath');a.operation='ADD';l.new(sx.outputs[0],a.inputs[0]);l.new(sx.outputs[1],a.inputs[1]);mu=n.new('ShaderNodeMath');mu.operation='MULTIPLY';mu.inputs[1].default_value=2*math.pi/p;l.new(a.outputs[0],mu.inputs[0]);s=n.new('ShaderNodeMath');s.operation='SINE';l.new(mu.outputs[0],s.inputs[0]);bp=n.new('ShaderNodeBump');bp.inputs['Strength'].default_value=.35;bp.inputs['Distance'].default_value=.1;l.new(s.outputs[0],bp.inputs['Height']);l.new(bp.outputs[0],b.inputs['Normal']);return m
def water():
    m,n,l,b=nodes('water');b.inputs['Base Color'].default_value=(.012,.045,.06,1);b.inputs['Roughness'].default_value=.08;b.inputs['IOR'].default_value=1.33;g=n.new('ShaderNodeNewGeometry');z=n.new('ShaderNodeTexNoise');z.inputs['Scale'].default_value=.55;z.inputs['Detail'].default_value=7;l.new(g.outputs['Position'],z.inputs['Vector']);bp=n.new('ShaderNodeBump');bp.inputs['Strength'].default_value=.28;bp.inputs['Distance'].default_value=.5;l.new(z.outputs[0],bp.inputs['Height']);l.new(bp.outputs[0],b.inputs['Normal']);return m
dry=k in('mg','cc')
grass=tex('grass','aerial_grass_rock.jpg',26,(.52,.82,.36) if not dry else (.85,.95,.55),bump=.4)
sand=tex('sand','aerial_beach_01.jpg',22,(1.15,1.05,.92),bump=.2);desert=tex('desert','rock_ground.jpg',24,(1.5,1.05,.72),bump=.5)
pave=tex('pave','concrete_floor_02.jpg',14,(.95,.95,.93) if k!='cc' else (1.3,1,.8),bump=.05);road=tex('road','asphalt_02.jpg',7,(.75,.75,.78),bump=.08)
ore=lambda t:tex('ore%s'%(t,),'rock_ground.jpg',7,t,bump=1)
W=water();pv=plain('pv',(.006,.014,.04),.12,.0,.05)
pv.node_tree.nodes['Principled BSDF'].inputs['Coat Weight'].default_value=.6
glass=plain('glass',(.03,.06,.09),.06,.2,.05);steel=plain('steel',(.42,.45,.47),.38,.75,.2)
MP={'8fbdd0':W,'c9d8bf':grass,'d9d9b0':tex('field','forest_ground_04.jpg',20,(1.8,1.5,.75),bump=.3),'d3dcae':tex('field2','aerial_grass_rock.jpg',18,(.75,1.15,.4),bump=.3),'c9b7dc':plain('nh3',(.72,.73,.74),.4,0,.12),'e3cfae':sand,'d9b48c':desert,'d5d8da':pave,'9aa1a6':road,'c9cdd0':tex('gravel','concrete_floor_02.jpg',9,(.7,.7,.7),bump=.3),'27466b':pv,'8fa9c4':steel,'9cc3d6':glass,'b8c0c6':steel,'7b858c':steel,'6d767d':plain('wire',(.08,.08,.08),.6),'f4f5f6':clad('wall',(.72,.73,.74)),'e1e4e7':clad('wall2',(.5,.53,.56)),'c96f5a':tex('roof','corrugated_iron_02.jpg',5,(1.2,.55,.4),bump=.3) if k=='own' else plain('tiles',(.36,.11,.055),.8,0,.35),'b8604c':plain('tiles2',(.30,.10,.05),.8,0,.35),'ffffff':plain('white',(.8,.81,.82),.4,0,.08),'9fc3a8':plain('grille',(.12,.15,.15),.5),'4b545b':plain('dark',(.05,.055,.06),.6),'a06a45':ore((.95,.55,.35)),'9a7a5c':plain('rf',(.22,.16,.12),.7),'7fb4c9':plain('blue',(.12,.28,.38),.5),'d0021b':plain('red',(.5,.01,.015),.45)}
for i,c in enumerate(('c79a6e','b58559','a27248','8d5f3a')): MP[c]=ore([(1.5,1.02,.7),(1.25,.85,.58),(1.0,.68,.46),(.8,.54,.37)][i])
bpy.context.view_layer.update()
trees=[]
for o in list(bpy.data.objects):
    if o.name.startswith('TREE'): trees.append((o.matrix_world.translation.copy(),o.matrix_world.to_scale().x));continue
    if o.type!='MESH': continue
    key=o.name.split('.')[0].split('_')[0]
    if not(key.startswith('c') and len(key)==7): key='cf4f5f6'
    h=key[1:]
    if h=='8fbdd0' and k in('mg','nh3'): bpy.data.objects.remove(o);continue
    if h in('e1e4e7','7fb4c9','9a7a5c','d0021b') and max(o.dimensions[:])>8: o.location.z+=.06
    if h not in MP: MP[h]=plain('p'+h,lin(h),.5)
    o.data.materials.clear();o.data.materials.append(MP[h])
# trees out of leaf cards
def mktree(seed,conifer=False):
    rn=random.Random(seed);v=[];f=[];blobs=[(Vector((rn.gauss(0,.75),rn.gauss(0,.75),rn.uniform(2.0,4.0))),rn.uniform(.8,1.35)) for _ in range(9)]
    for _ in range(5200):
        c,r=rn.choice(blobs);d=Vector((rn.gauss(0,1),rn.gauss(0,1),rn.gauss(0,1))).normalized();p=c+d*r*rn.uniform(.72,1.05);a=Vector((rn.gauss(0,1),rn.gauss(0,1),rn.gauss(0,1))).normalized()*.085;b=a.cross(d).normalized()*.06;i=len(v);v+=[p-a,p+b,p+a,p-b];f.append((i,i+1,i+2,i+3))
    m=bpy.data.meshes.new('leaf');m.from_pydata(v,[],f);return m
def leafm(c):
    m,n,l,b=nodes('leaf');b.inputs['Base Color'].default_value=(*c,1);b.inputs['Roughness'].default_value=.6;b.inputs['Subsurface Weight'].default_value=0
    t=n.new('ShaderNodeBsdfTranslucent');t.inputs[0].default_value=(c[0]*1.4,c[1]*1.5,c[2],1);x=n.new('ShaderNodeMixShader');x.inputs[0].default_value=.3;l.new(b.outputs[0],x.inputs[1]);l.new(t.outputs[0],x.inputs[2]);l.new(x.outputs[0],n['Material Output'].inputs[0]);return m
cs=[(.035,.075,.018),(.05,.09,.02),(.028,.06,.02)] if not dry else [(.07,.09,.035),(.06,.08,.03),(.08,.09,.04)]
TM=[]
for i in range(5):
    m=mktree(i);m.materials.append(leafm(cs[i%3]));TM.append(m)
bpy.ops.mesh.primitive_cylinder_add(radius=.13,depth=3,vertices=7,location=(0,0,-500));trunk=bpy.context.object.data;trunk.materials.append(plain('bark',(.06,.04,.025),.9))
def tree(p,s):
    for m in(random.choice(TM),trunk):
        o=bpy.data.objects.new('t',m);sc.collection.objects.link(o);o.location=p if m is not trunk else p+Vector((0,0,1.4*s));o.scale=(s,s,s*random.uniform(.9,1.2)) if m is not trunk else (s,s,s);o.rotation_euler[2]=random.uniform(0,6.3)
for p,s in trees: tree(p,s*1.15)
def cube(loc):
    v=[(x,y,z) for x in(-.5,.5) for y in(-.5,.5) for z in(-.5,.5)];m=bpy.data.meshes.new('q');m.from_pydata(v,[],[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]);o=bpy.data.objects.new('q',m);sc.collection.objects.link(o);o.location=loc;return o
# surroundings
def plane(name,mat,z,x0,x1,y0,y1,n=1,amp=0,sc_=.004,keep=None):
    v=[];f=[]
    for j in range(n+1):
        for i in range(n+1):
            x=x0+(x1-x0)*i/n;y=y0+(y1-y0)*j/n;d=max(abs(x)-80,abs(y)-62,0);a=min(1,d/260)*amp;v.append((x,y,z+a*max(-.1,noise.fractal(Vector((x*sc_,y*sc_,3)),1,2,5)+.35)))
    for j in range(n):
        for i in range(n): q=j*(n+1)+i;f.append((q,q+1,q+n+2,q+n+1))
    m=bpy.data.meshes.new(name);m.from_pydata(v,[],f);m.materials.append(mat)
    for p in m.polygons:p.use_smooth=True
    o=bpy.data.objects.new(name,m);sc.collection.objects.link(o);return o
if k=='mg':
    plane('sea',W,.1,-4000,4000,-4000,6000)
    plane('coast',desert,-14,-3500,3500,1300,3800,90,330,.0011)
elif k=='nh3':
    plane('land',grass,0,-3000,3000,-24,4500,120,55,.002);plane('sea',W,.12,-3000,3000,-420,-24);plane('far',grass,1,-3000,3000,-2500,-420)
elif k=='cc': plane('land',desert,0,-4000,4000,-600,5000,220,620,.0013)
else: plane('land',grass,0,-3500,3500,-700,5000,160,80,.0016)
if k in('dc','own','ipp','nh3'):
    n=0
    while n<(1500 if k!='ipp' else 1100):
        x=random.uniform(-700,700);y=random.uniform(-70 if k!='nh3' else 60,1100)
        if abs(x)<(72 if k!='ipp' else 80) and y<62: continue
        if noise.noise(Vector((x*.009,y*.009,7)))<(.02 if k!='ipp' else .12): continue
        if k=='ipp' and y<75: continue
        tree(Vector((x,y,-.2)),random.uniform(1.6,3.0));n+=1
    if k in('dc','own'):
        gm=[MP['f4f5f6'],MP['e1e4e7'],plain('bld',(.35,.33,.3),.6)]
        for i in range(70):
            x=random.choice([-1,1])*random.uniform(110,520);y=random.uniform(40,620)
            o=cube((x,y,0));H=random.uniform(5,11);o.scale=(random.uniform(18,50),random.uniform(14,40),H);o.location.z=H/2;o.data.materials.append(random.choice(gm))
if k=='mg':
    for _ in range(420):
        a=random.uniform(0,6.28);q=random.uniform(.2,1)**.5;x=math.cos(a)*47*q;y=4+math.sin(a)*27*q
        if -50<x<-18 and 0<y<17 or -18<x<36 and -10<y<22 and random.random()<.93 or random.random()<.35: continue
        tree(Vector((x,y,.9)),random.uniform(.35,.7))
# roads run on
for o in list(bpy.data.objects):
    if o.name.startswith('c9aa1a6') and o.dimensions.x>60:
        yy=o.matrix_world.translation.y;wd_=min(o.dimensions[1:])if 0 else 5.5
        q=cube((0,yy,.07));q.scale=(900,wd_,.09);q.data.materials.append(road);bpy.data.objects.remove(o)
        for i in range(-60,60):
            q=cube((i*5+1,yy,.12));q.scale=(2,.22,.02);q.data.materials.append(MP['f4f5f6'])
        break
wd=bpy.data.worlds.new('w');sc.world=wd;wd.use_nodes=True;n=wd.node_tree.nodes;l=wd.node_tree.links;e=n.new('ShaderNodeTexEnvironment');e.image=bpy.data.images.load(D+'tex/sky.hdr');mp=n.new('ShaderNodeMapping');tc=n.new('ShaderNodeTexCoord');mp.inputs['Rotation'].default_value[2]=math.radians(200);l.new(tc.outputs['Generated'],mp.inputs[0]);l.new(mp.outputs[0],e.inputs[0]);l.new(e.outputs[0],n['Background'].inputs[0]);n['Background'].inputs[1].default_value=.55
sun=bpy.data.lights.new('s','SUN');sun.energy=4.2;sun.angle=.009;sun.color=(1,.93,.82);so=bpy.data.objects.new('s',sun);sc.collection.objects.link(so);so.rotation_euler=(math.radians(52),0,math.radians(-52))
C={'dc':((92,-104,52),(3,-3,0),36),'nh3':((78,-118,46),(0,-2,5),35),'mg':((80,-112,50),(0,2,3),36),'cc':((70,-104,50),(-6,3,1),34),'ipp':((86,-112,40),(-4,8,9),35),'x':((80,-100,50),(0,-2,2),36),'own':((80,-100,50),(0,-2,2),36)}[k]
if k0 in('plant','depot'): C=((84,-100,46),(3,0,3),42)
cam=bpy.data.cameras.new('c');co=bpy.data.objects.new('c',cam);sc.collection.objects.link(co);sc.camera=co;co.location=C[0];co.rotation_euler=(Vector(C[1])-Vector(C[0])).to_track_quat('-Z','Y').to_euler();cam.lens=C[2];cam.clip_end=9000
sc.render.engine='CYCLES';cy=sc.cycles;cy.device='CPU';cy.samples=spp;cy.use_adaptive_sampling=True;cy.adaptive_threshold=.03;cy.max_bounces=5;cy.use_denoising=True;cy.denoiser='OPENIMAGEDENOISE'
sc.render.resolution_x=w;sc.render.resolution_y=int(w*.625);sc.view_settings.view_transform='AgX';sc.view_settings.look='AgX - Medium High Contrast';sc.view_settings.exposure=.15
sc.render.image_settings.file_format='PNG';sc.render.filepath=out;bpy.ops.render.render(write_still=True)
