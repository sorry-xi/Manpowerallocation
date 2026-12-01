import openpyxl, sys
base = 'C:/Users/ADMIUN/Desktop/10月(1)/'
f, sheet, nrow, ncol = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
wb = openpyxl.load_workbook(base+f, data_only=True)
ws = wb[sheet]
for r in range(1, min(ws.max_row, nrow)+1):
    vals=[]
    for c in range(1, min(ws.max_column, ncol)+1):
        v = ws.cell(r,c).value
        if v is not None and str(v).strip()!='':
            vals.append('%s%d=%s' % (openpyxl.utils.get_column_letter(c), r, str(v)[:40]))
    if vals: print(' | '.join(vals))
