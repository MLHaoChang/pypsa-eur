from PIL import Image,ImageChops
import glob,os,json
os.makedirs('web',exist_ok=True)
for f in glob.glob('img/*.png'):
    n=os.path.basename(f)[:-4];m=Image.open(f).convert('RGB')
    if n.startswith('t-'):
        if n=='t-pv': m=Image.open('img/3d-N6.png').convert('RGB').crop((560,70,1000,340))
        else:
            bg=Image.new('RGB',m.size,m.getpixel((2,2)));b=ImageChops.difference(m,bg).convert('L').point(lambda v:255 if v>10 else 0).getbbox();w=b[2]-b[0];h=b[3]-b[1];W=max(w,h*1.5)*1.12;H=W/1.5;cx=(b[0]+b[2])/2;cy=(b[1]+b[3])/2
            c=Image.new('RGB',(int(W),int(H)),m.getpixel((2,2)));c.paste(m,(int(W/2-cx),int(H/2-cy)));m=c
        m=m.resize((240,160),Image.LANCZOS);m.save(f'web/{n}.webp',quality=80);continue
    m.save(f'web/{n}.webp',quality=66,method=6)
I={}
for f in glob.glob('inf-*.json'): I.update(json.load(open(f)))
# one camera per view, units per picture
V={v:I[v+'-N6']['M'] for v in('3d','plan','map')}
for k,q in I.items(): assert q['M']==V[k.split('-')[0]],k
json.dump({'M':V,'u':{k[5:]:q['u'] for k,q in I.items() if k.startswith('plan-')},'site':I['plan-0']['site'],'rt':I['plan-0']['rt'],'cab':{k[5:]:q['c'] for k,q in I.items() if k.startswith('plan-')},'line':I['plan-0']['l']},open('geo.json','w'),separators=(',',':'))
