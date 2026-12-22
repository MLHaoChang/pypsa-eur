import sys,openpyxl,warnings; warnings.simplefilter('ignore')
f=sys.argv[1]; mx=int(sys.argv[2]) if len(sys.argv)>2 else 12; only=sys.argv[3:] 
wb=openpyxl.load_workbook(f)
for ws in wb:
    if only and ws.title not in only: continue
    print(f'### {ws.title} {ws.max_row}x{ws.max_column}')
    for i,r in enumerate(ws.iter_rows(values_only=True)):
        if i>=mx: break
        print(' | '.join('' if v is None else (f'{v:.5g}' if isinstance(v,float) else str(v)[:110]) for v in r)[:900])
