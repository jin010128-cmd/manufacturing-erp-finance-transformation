"""Reproducible monthly/sku metrics, exact variance bridge, as-of aging."""
import sqlite3, json, csv, calendar
from datetime import date
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'outputs'; OUT.mkdir(exist_ok=True)
con=sqlite3.connect(ROOT/'data'/'erp_demo.sqlite');con.row_factory=sqlite3.Row
def rows(q,args=()):return [dict(r) for r in con.execute(q,args)]
def one(q,args=()):return con.execute(q,args).fetchone()[0]
def write(name,data):
 if not data:return
 with (OUT/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
def roundrow(r):return {k:round(v,4) if isinstance(v,float) else v for k,v in r.items()}
skus=rows('select * from monthly_sku order by month,sku')
for r in skus:
 q,bq,bp,bc=r['qty'],r['budget_qty'],r['budget_price'],r['budget_unit_cost']
 r.update(gross_profit=r['revenue']-r['cogs'],volume_effect=(q-bq)*(bp-bc),price_effect=r['revenue']-q*bp,cost_effect=q*bc-r['cogs'])
 r['bridge_residual']=r['gross_profit']-r['budget_gp']-r['volume_effect']-r['price_effect']-r['cost_effect']
months=[];aging=[];inv=[];delivery=rows('select * from monthly_delivery')
for m in range(1,13):
 mo=f'2026-{m:02}';end=f'{mo}-{calendar.monthrange(2026,m)[1]}'
 ss=[r for r in skus if r['month']==mo]; a={k:sum(r[k] for r in ss) for k in ['qty','revenue','cogs','gross_profit','budget_revenue','budget_gp','volume_effect','price_effect','cost_effect']}
 d=next(r for r in delivery if r['month']==mo);prod=rows("SELECT sum(starts) starts,sum(good_qty) good,sum(scrap_qty) scrap,sum(planned_qty) plan,sum(capacity_qty) capacity FROM production WHERE substr(complete_date,1,7)=?",(mo,))[0]
 stock=rows("SELECT item,sum(qty) qty,round(sum(value),2) value FROM stock_moves WHERE event_date<=? GROUP BY item",(end,))
 for r in stock:inv.append({'month':mo,**r})
 ar=rows("""SELECT a.invoice_id,a.due_date,o.customer,a.amount,
 a.amount-coalesce((SELECT sum(c.amount) FROM cash_events c WHERE c.invoice_id=a.invoice_id AND c.side='AR' AND c.event_date<=?),0) balance
 FROM ar_invoices a JOIN shipments s USING(shipment_id) JOIN sales_orders o USING(order_id) WHERE a.invoice_date<=?""",(end,end))
 ap=rows("""SELECT a.invoice_id,a.due_date,p.supplier,a.amount,
 a.amount-coalesce((SELECT sum(c.amount) FROM cash_events c WHERE c.invoice_id=a.invoice_id AND c.side='AP' AND c.event_date<=?),0) balance
 FROM ap_requests a JOIN receipts r USING(receipt_id) JOIN purchase_orders p USING(po_id) WHERE a.status='POSTED' AND a.invoice_date<=?""",(end,end))
 for side,rr,party in [('AR',ar,'customer'),('AP',ap,'supplier')]:
  for x in rr:
   if x['balance']<.005:continue
   late=(date.fromisoformat(end)-date.fromisoformat(x['due_date'])).days
   aging.append({'month':mo,'side':side,'invoice_id':x['invoice_id'],'party':x[party],'due_date':x['due_date'],'days_past_due':max(0,late),'bucket':'未逾期' if late<=0 else '1–30' if late<=30 else '31–60' if late<=60 else '61+','balance':x['balance']})
 cash=lambda side:one("SELECT coalesce(sum(amount),0) FROM cash_events WHERE side=? AND substr(event_date,1,7)=?",(side,mo))
 grni=one("""SELECT coalesce(sum(r.value),0) FROM receipts r LEFT JOIN ap_requests a ON a.receipt_id=r.receipt_id AND a.status='POSTED' AND a.invoice_date<=? WHERE r.receipt_date<=? AND a.invoice_id IS NULL""",(end,end))
 arbal=sum(x['balance'] for x in ar);apbal=sum(x['balance'] for x in ap)
 back=one("""SELECT coalesce(sum(o.qty-coalesce((select sum(s.qty) from shipments s where s.order_id=o.order_id and s.ship_date<=?),0)),0) FROM sales_orders o WHERE o.order_date<=?""",(end,end))
 a.update(month=mo,gross_margin=a['gross_profit']/a['revenue'] if a['revenue'] else None,otif=d['otif_orders']/d['due_orders'],ontime_qty_rate=d['ontime_qty']/d['due_qty'],due_orders=d['due_orders'],otif_orders=d['otif_orders'],due_qty=d['due_qty'],ontime_qty=d['ontime_qty'],yield_rate=prod['good']/prod['starts'],production_starts=prod['starts'],production_good=prod['good'],production_scrap=prod['scrap'],production_plan=prod['plan'],backlog=back,inventory=sum(x['value'] for x in stock),ar=arbal,ap=apbal,overdue_ar=sum(x['balance'] for x in ar if x['due_date']<end),grni=grni,collections=cash('AR'),supplier_payments=cash('AP'))
 a['trade_cash_net']=a['collections']-a['supplier_payments'];a['working_capital']=a['ar']+a['inventory']-a['ap']-a['grni']
 months.append(roundrow(a))
# explicit purchase control exception and linked shipments
exceptions=rows("select * from purchase_match where rule_result='HOLD'");trace=rows("""SELECT s.shipment_id,s.ship_date,o.order_id,o.customer,o.sku,o.qty order_qty,o.due_date,s.qty shipment_qty,s.lot,p.good_qty,p.scrap_qty,p.total_cost,a.invoice_id,a.amount,s.cogs FROM shipments s JOIN sales_orders o USING(order_id) JOIN production p ON p.batch_id=s.lot JOIN ar_invoices a USING(shipment_id) ORDER BY s.ship_date,s.shipment_id""")
prod=rows('select * from production order by complete_date,sku');delivery_rows=rows('select * from order_status order by due_date,order_id')
for name,obj in [('monthly_kpi',months),('sku_variance',[roundrow(r) for r in skus]),('aging',aging),('inventory_snapshot',inv),('three_way_exceptions',exceptions),('order_trace',trace),('production_detail',prod),('order_delivery',delivery_rows)]:write(name,obj)
data={'months':months,'sku':[roundrow(r) for r in skus],'aging':[roundrow(r) for r in aging],'inventory':inv,'exceptions':exceptions,'trace':trace,'production':prod,'orders':delivery_rows}
(OUT/'dashboard_data.json').write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
con.close()
print('Oct actual:',next(x for x in months if x['month']=='2026-10'))
