"""Synthetic discrete monthly MRP/ERP case; run from any directory."""
from pathlib import Path
import sqlite3, csv, random, calendar, json
from datetime import date, timedelta
from collections import defaultdict, deque
ROOT=Path(__file__).resolve().parents[1]
ASOF=date(2026,12,31)
rng=random.Random(20261231)
DB=ROOT/'data'/'erp_demo.sqlite'
D=defaultdict(list)
def add(t,**kw): D[t].append(kw); return kw
def key(t,p): return f'{p}{len(D[t])+1:05d}'
def dt(m,d): return date(2026,m,d)
def money(x): return round(x,2)
products=[
 ('P01','BMS 控制器',560,135,38,32,920),
 ('P02','车身控制器 BCM',380,105,25,24,1250),
 ('P03','热管理控制器',300,85,20,21,780),
 ('P04','座舱控制器',720,175,48,42,640)]
materials=[('M01','PCB组件',62),('M02','MCU',49),('M03','功率器件',32),('M04','外壳',21),('M05','连接器',9),('M06','存储芯片',45)]
boms={'P01':[2,2,3,1,3,0],'P02':[1,1,2,1,4,0],'P03':[1,1,1,1,2,0],'P04':[2,3,1,1,4,2]}
customers=[('C01','整车客户 A',45),('C02','整车客户 B',60),('C03','整车客户 C',30)]
matprice={i:p for i,n,p in materials}; ps={i:(n,s,lab,oh,unused,base) for i,n,s,lab,oh,unused,base in products}
for i,n,p,lab,oh,unused,base in products: add('products',sku=i,name=n,list_price=p,std_conversion=lab,monthly_base=base)
for i,n,p in materials: add('materials',material=i,name=n,std_price=p,supplier='S01' if i in ['M01','M02','M06'] else 'S02')
for i,n,terms in customers:add('customers',customer=i,name=n,terms_days=terms)
for sku,qs in boms.items():
 for (mid,_,_),q in zip(materials,qs):
  if q: add('bom',sku=sku,material=mid,qty=q)
rm=defaultdict(lambda:[0,0.0]); fg=defaultdict(deque); orders=[]; shipped=defaultdict(int)
def stock(m,d,kind,item,q,val,ref,lot=''):
 add('stock_moves',move_id=key('stock_moves','MV'),event_date=dt(m,d).isoformat(),kind=kind,item=item,qty=q,value=money(val),ref=ref,lot=lot)
def pay(invoice,typ,amount,issue,terms,delay,frac):
 due=issue+timedelta(days=terms); first=due+timedelta(days=delay)
 if first<=ASOF:
  a=money(amount*frac);add('cash_events',cash_id=key('cash_events','CA'),event_date=first.isoformat(),side=typ,invoice_id=invoice,amount=a)
  if frac<1 and first+timedelta(days=24)<=ASOF:add('cash_events',cash_id=key('cash_events','CA'),event_date=(first+timedelta(days=24)).isoformat(),side=typ,invoice_id=invoice,amount=money(amount-a))
 return due.isoformat()
for m in range(1,13):
 # AS-IS planning assumptions, with explicit shock in October
 demand_factor=1+0.018*(m-1)+(0.16 if m>=9 else 0)
 for sku,n,p,lab,oh,unused,base in products:
  for cid,cn,terms in customers:
   q=max(1,round(base*demand_factor*{'C01':.46,'C02':.34,'C03':.20}[cid]*rng.uniform(.91,1.09)))
   price=money(p*(.965 if m>=10 else 1)*(0.985 if cid=='C01' else 1))
   o=add('sales_orders',order_id=key('sales_orders','SO'),order_date=dt(m,2).isoformat(),due_date=dt(m,23).isoformat(),customer=cid,sku=sku,qty=q,unit_price=price)
   orders.append(o)
 plan={}
 for sku,*_ in products:
  need=sum(o['qty']-shipped[o['order_id']] for o in orders if o['sku']==sku)
  avail=sum(l['qty'] for l in fg[sku])
  plan[sku]=max(0,need-avail+round(ps[sku][-1]*.08))
 # Material purchase: gross requirements less on-hand plus safety target, based on planned starts
 for mid,n,std in materials:
  gross=sum(plan[sku]*boms[sku][[x[0] for x in materials].index(mid)] for sku in plan)
  q=max(0,round(gross*1.09)-rm[mid][0])
  if not q:continue
  price=money(std*rng.uniform(.98,1.025)*(1.22 if mid=='M02' and m>=10 else 1))
  po=key('purchase_orders','PO'); rec=key('receipts','GR')
  add('purchase_orders',po_id=po,order_date=dt(m,4).isoformat(),material=mid,supplier='S01' if mid in ['M01','M02','M06'] else 'S02',qty=q,unit_price=price,planned_receipt=dt(m,8).isoformat())
  rec_day=10 if m==10 and mid=='M02' else 8
  v=money(q*price)
  add('receipts',receipt_id=rec,po_id=po,receipt_date=dt(m,rec_day).isoformat(),qty=q,unit_price=price,value=v)
  rm[mid][0]+=q;rm[mid][1]=money(rm[mid][1]+v);stock(m,rec_day,'RM_RECEIPT',mid,q,v,rec)
  inv=key('ap_requests','AP'); mismatch=(m==10 and mid=='M02'); request_qty=q+15 if mismatch else q
  posted=not mismatch
  amount=money(request_qty*price)
  due=(dt(m,12)+timedelta(days=45)).isoformat()
  add('ap_requests',invoice_id=inv,receipt_id=rec,invoice_date=dt(m,12).isoformat(),due_date=due,qty=request_qty,unit_price=price,amount=amount,status='HOLD_QTY_MISMATCH' if mismatch else 'POSTED')
  if posted:pay(inv,'AP',amount,dt(m,12),45,0,1.0)
 for sku,n,p,lab,oh,unused,base in products:
  desired=plan[sku]; cap=round(base*(1.28 if m not in [10,11] else .91 if sku=='P01' else 1.13))
  feasible=min([desired,cap]+[rm[mid][0]//q for (mid,_,_),q in zip(materials,boms[sku]) if q])
  starts=max(0,feasible)
  if not starts:continue
  bad_rate=.085 if m==10 and sku=='P01' else .049 if m==11 and sku=='P01' else .018
  good=max(1,starts-round(starts*bad_rate)); scrap=starts-good
  batch=key('production','WO'); matcost=0
  for (mid,_,_),q in zip(materials,boms[sku]):
   if not q:continue
   use=starts*q; value=money(rm[mid][1]*use/rm[mid][0]);rm[mid][0]-=use;rm[mid][1]=money(rm[mid][1]-value)
   matcost+=value;stock(m,14,'RM_ISSUE',mid,-use,-value,batch)
  conversion=money(starts*lab*(1.10 if m==10 else 1))
  total=money(matcost+conversion)
  add('production',batch_id=batch,sku=sku,complete_date=dt(m,17).isoformat(),planned_qty=desired,capacity_qty=cap,starts=starts,good_qty=good,scrap_qty=scrap,material_cost=money(matcost),conversion_cost=conversion,total_cost=total)
  fg[sku].append({'lot':batch,'qty':good,'value':total});stock(m,17,'FG_COMPLETE',sku,good,total,batch,batch)
  for o in orders:
   if o['sku']!=sku:continue
   need=o['qty']-shipped[o['order_id']]
   while need>0 and fg[sku]:
    lot=fg[sku][0]; q=min(need,lot['qty']); val=money(lot['value']*q/lot['qty'])
    lot['qty']-=q;lot['value']=money(lot['value']-val)
    if lot['qty']==0:fg[sku].popleft()
    day=26 if m==10 and sku=='P01' else 20
    sid=key('shipments','SH'); iid=key('ar_invoices','AR'); rev=money(q*o['unit_price'])
    add('shipments',shipment_id=sid,order_id=o['order_id'],ship_date=dt(m,day).isoformat(),lot=lot['lot'],qty=q,cogs=val)
    stock(m,day,'FG_SHIP',sku,-q,-val,sid,lot['lot'])
    terms=dict((a,c) for a,b,c in customers)[o['customer']]
    delay=35 if o['customer']=='C02' and m>=8 else rng.choice([0,0,5,10])
    frac=.7 if o['customer']=='C02' and m>=8 else 1.0
    due=pay(iid,'AR',rev,dt(m,day),terms,delay,frac)
    add('ar_invoices',invoice_id=iid,shipment_id=sid,invoice_date=dt(m,day).isoformat(),due_date=due,amount=rev)
    shipped[o['order_id']]+=q;need-=q
# monthly budgets pre-set, independently from actual demand/shocks
for m in range(1,13):
 for sku,n,p,lab,oh,unused,base in products:
  q=round(base*(1+.018*(m-1)))
  cost=money(sum(q1*matprice[mid] for (mid,_,_),q1 in zip(materials,boms[sku]))+lab)
  add('budget',month=f'2026-{m:02}',sku=sku,qty=q,price=p,unit_cost=cost)
# Cost inputs include only conversion (labor+OH), not period SG&A/tax. 
DB.parent.mkdir(exist_ok=True)
if DB.exists(): DB.unlink()
con=sqlite3.connect(DB)
for t,rows in D.items():
 fields=list(rows[0])
 def typ(k):return 'INTEGER' if type(rows[0][k])==int else 'REAL' if isinstance(rows[0][k],float) else 'TEXT'
 con.execute('CREATE TABLE '+t+' ('+', '.join(f'{k} {typ(k)}' for k in fields)+')')
 con.executemany(f'INSERT INTO {t} VALUES ('+','.join('?' for _ in fields)+')',[tuple(r[k] for k in fields) for r in rows])
 with (DB.parent/(t+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
con.executescript((ROOT/'sql'/'views.sql').read_text())
con.commit()
print({t:len(rows) for t,rows in D.items()})
con.close()
