import openpyxl,sys
wb=openpyxl.load_workbook('staged.xlsx')
def show(t,mx=60,w=30):
    ws=wb[t]; print('=====',t,ws.max_row,ws.max_column)
    for i,r in enumerate(ws.iter_rows(values_only=True)):
        if i>=mx: break
        r=[ (f'{x:.5g}' if isinstance(x,float) else str(x)[:w]) for x in r if x is not None]
        if r: print(' | '.join(r))
for t in wb.sheetnames:
    show(t, {'About':90,'Overview':60}.get(t,45))
