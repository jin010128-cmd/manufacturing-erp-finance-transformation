-- One row per shipment: order price and actual batch FIFO COGS, not order intake.
CREATE VIEW sales_fact AS
SELECT s.shipment_id,s.order_id,o.customer,o.sku,s.ship_date,o.due_date,s.qty,o.unit_price,
       a.amount AS revenue,s.cogs,a.amount-s.cogs AS gross_profit
FROM shipments s JOIN sales_orders o USING(order_id) JOIN ar_invoices a USING(shipment_id);
CREATE VIEW purchase_match AS
SELECT a.invoice_id,r.receipt_id,p.po_id,p.material,p.supplier,a.invoice_date,
 p.qty AS po_qty,r.qty AS receipt_qty,a.qty AS invoice_qty,p.unit_price AS po_price,
 a.unit_price AS invoice_price,a.amount,a.status,
 CASE WHEN a.qty=r.qty AND r.qty<=p.qty AND abs(a.unit_price-p.unit_price)<0.005 THEN 'MATCH' ELSE 'HOLD' END AS rule_result
FROM ap_requests a JOIN receipts r USING(receipt_id) JOIN purchase_orders p USING(po_id);
CREATE VIEW order_status AS
SELECT o.*,coalesce(sum(s.qty),0) AS delivered_qty,
 coalesce(sum(CASE WHEN s.ship_date<=o.due_date THEN s.qty ELSE 0 END),0) AS ontime_qty,
 o.qty-coalesce(sum(s.qty),0) AS open_qty
FROM sales_orders o LEFT JOIN shipments s USING(order_id) GROUP BY o.order_id;
-- Due-date cohort denominator includes orders due in period, not shipments that happen to occur in period.
CREATE VIEW monthly_delivery AS
SELECT substr(due_date,1,7) AS month,sum(qty) AS due_qty,sum(ontime_qty) AS ontime_qty,
 sum(CASE WHEN ontime_qty=qty THEN 1 ELSE 0 END) AS otif_orders,count(*) AS due_orders
FROM order_status GROUP BY 1;
CREATE VIEW monthly_sku AS
WITH a AS (
 SELECT substr(ship_date,1,7) AS month,sku,sum(qty) AS qty,sum(revenue) AS revenue,sum(cogs) AS cogs FROM sales_fact GROUP BY 1,2
)
SELECT b.month,b.sku,p.name,coalesce(a.qty,0) AS qty,coalesce(a.revenue,0) AS revenue,coalesce(a.cogs,0) AS cogs,
 b.qty AS budget_qty,b.price AS budget_price,b.unit_cost AS budget_unit_cost,
 b.qty*b.price AS budget_revenue,b.qty*(b.price-b.unit_cost) AS budget_gp
FROM budget b JOIN products p USING(sku) LEFT JOIN a ON a.month=b.month AND a.sku=b.sku;
CREATE VIEW open_ar AS
SELECT a.invoice_id,a.invoice_date,a.due_date,o.customer,a.amount,coalesce(sum(c.amount),0) AS paid,
 a.amount-coalesce(sum(c.amount),0) AS balance
FROM ar_invoices a JOIN shipments s USING(shipment_id) JOIN sales_orders o USING(order_id)
LEFT JOIN cash_events c ON c.invoice_id=a.invoice_id AND c.side='AR' GROUP BY a.invoice_id;
CREATE VIEW open_ap AS
SELECT a.invoice_id,a.invoice_date,a.due_date,p.supplier,a.amount,coalesce(sum(c.amount),0) AS paid,
 a.amount-coalesce(sum(c.amount),0) AS balance
FROM ap_requests a JOIN receipts r USING(receipt_id) JOIN purchase_orders p USING(po_id)
LEFT JOIN cash_events c ON c.invoice_id=a.invoice_id AND c.side='AP' WHERE a.status='POSTED' GROUP BY a.invoice_id;
