import json,glob
H={}
for f in glob.glob('v7/heights*.json'): H.update(json.load(open(f)))
B=json.load(open('v7/boards.json'))
for r in B:
    for b in r['b']:
        if b[2]==1600: b[3]=980
        elif b[0] in H: b[3]=max(620,-(-H[b[0]]//10)*10)
json.dump(B,open('v7/boards.json','w'),indent=0)
