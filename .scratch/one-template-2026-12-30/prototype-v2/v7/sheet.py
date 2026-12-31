import sys
from PIL import Image
out,w,*n=sys.argv[1:];w=int(w);M=[]
for q in n:
    m=Image.open(f'shots7/{q}.png').convert('RGB');M.append(m.resize((w,round(m.height*w/m.width)),Image.LANCZOS))
s=Image.new('RGB',(w*len(M)+12*(len(M)-1),max(m.height for m in M)),'#888');x=0
for m in M: s.paste(m,(x,0));x+=w+12
s.save(out)
