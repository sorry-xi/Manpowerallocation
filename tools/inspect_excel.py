import openpyxl, json, sys
base = 'C:/Users/ADMIUN/Desktop/10月(1)/'
for f in ['2026年10月云璟汇办公室分摊明细.xlsx','2026年10月百丝道与乾宇钉钉付款单+报销+备用金流水明细.xlsx']:
    wb = openpyxl.load_workbook(base+f, data_only=True)
    print('==',f)
    for ws in wb.worksheets:
        print('  sheet: %r rows=%d cols=%d' % (ws.title, ws.max_row, ws.max_column))
