import unittest,sqlite3,json,csv
from pathlib import Path
R=Path(__file__).resolve().parents[1]
class TestERP(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.c=sqlite3.connect(R/'data'/'erp_demo.sqlite');cls.d=json.loads((R/'outputs'/'dashboard_data.json').read_text())
 def zero(self,q):self.assertEqual(self.c.execute(q).fetchone()[0],0)
 def test_order_id_unique(self):self.zero('select count(*)-count(distinct order_id) from sales_orders')
 def test_shipment_not_over_order(self):self.zero('select count(*) from order_status where delivered_qty>qty or open_qty<0')
 def test_shipment_has_order_and_lot(self):self.zero('select count(*) from shipments s left join sales_orders o using(order_id) left join production p on p.batch_id=s.lot where o.order_id is null or p.sku!=o.sku or p.batch_id is null or s.ship_date<p.complete_date')
 def test_ship_invoice_1to1(self):self.zero('select count(*) from (select s.shipment_id,count(a.invoice_id) n from shipments s left join ar_invoices a using(shipment_id) group by s.shipment_id having n!=1)')
 def test_revenue(self):self.zero('select count(*) from sales_fact where abs(revenue-qty*unit_price)>.011')
 def test_batch_yield(self):self.zero('select count(*) from production where starts!=good_qty+scrap_qty or starts>capacity_qty or starts>planned_qty')
 def test_batch_material_qty(self):self.zero("""select count(*) from production p join bom b using(sku) left join stock_moves m on m.ref=p.batch_id and m.item=b.material and m.kind='RM_ISSUE' where m.move_id is null or -m.qty!=p.starts*b.qty""")
 def test_batch_cost(self):self.zero("""select count(*) from production p where abs(total_cost-material_cost-conversion_cost)>.011 or abs(material_cost+coalesce((select sum(value) from stock_moves where ref=p.batch_id and kind='RM_ISSUE'),0))>.011""")
 def test_inventory_nonnegative_over_time(self):self.zero("""select count(*) from (select sum(qty) over(partition by item order by event_date,move_id) q,sum(value) over(partition by item order by event_date,move_id) v from stock_moves) where q<0 or v<-.011""")
 def test_fg_lot_not_overshipped(self):self.zero("""select count(*) from production p where good_qty<coalesce((select sum(qty) from shipments s where s.lot=p.batch_id),0)""")
 def test_three_way_hold(self):self.assertEqual(self.c.execute("select count(*) from purchase_match where rule_result='HOLD' and status='HOLD_QTY_MISMATCH'").fetchone()[0],1);self.zero("select count(*) from purchase_match where (rule_result='MATCH')!=(status='POSTED')")
 def test_hold_not_paid(self):self.zero("select count(*) from cash_events c join ap_requests a using(invoice_id) where a.status!='POSTED'")
 def test_ar_ap_nonnegative(self):
  for v in ['open_ar','open_ap']:self.zero(f'select count(*) from {v} where balance<-.011')
 def test_bridge(self):
  for x in self.d['sku']:self.assertAlmostEqual(x['bridge_residual'],0,places=4)
  for m in self.d['months']:self.assertAlmostEqual(m['gross_profit']-m['budget_gp'],m['volume_effect']+m['price_effect']+m['cost_effect'],places=2)
 def test_inventory_accounting(self):
  for m in self.d['months']:
   month=m['month'];q=lambda sql:self.c.execute(sql,(month,)).fetchone()[0]
   receipts=q("select coalesce(sum(value),0) from receipts where substr(receipt_date,1,7)<=?")
   conversion=q("select coalesce(sum(conversion_cost),0) from production where substr(complete_date,1,7)<=?")
   cogs=q("select coalesce(sum(cogs),0) from shipments where substr(ship_date,1,7)<=?")
   self.assertAlmostEqual(receipts+conversion-cogs,m['inventory'],places=2)
 def test_asof_balances(self):
  for m in self.d['months']:
   month=m['month'];q=lambda sql,args:self.c.execute(sql,args).fetchone()[0]
   ar=q("select sum(amount) from ar_invoices where substr(invoice_date,1,7)<=?",(month,))-q("select coalesce(sum(amount),0) from cash_events where side='AR' and substr(event_date,1,7)<=?",(month,))
   ap=q("select sum(amount) from ap_requests where status='POSTED' and substr(invoice_date,1,7)<=?",(month,))-q("select coalesce(sum(amount),0) from cash_events where side='AP' and substr(event_date,1,7)<=?",(month,))
   self.assertAlmostEqual(ar,m['ar'],places=2);self.assertAlmostEqual(ap,m['ap'],places=2)
 def test_due_cohort(self):
  for m in self.d['months']:self.assertTrue(0<=m['otif']<=1);self.assertTrue(m['ontime_qty']<=m['due_qty'])
 def test_cash_cut_off(self):self.zero("select count(*) from cash_events where event_date>'2026-12-31'")
if __name__=='__main__':unittest.main()
