"""业务单据自动生成会计分录，并逐月核对总账与业务明细。不含增值税、期间费用和工资支付。"""
from collections import defaultdict
from pathlib import Path
import csv
import json
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
RM, FG, WIP, CONV = "1403 原材料", "1405 库存商品", "5001 生产成本", "5101 制造费用（转换成本分配）"
AR, AP, GRNI, BANK = "1122 应收账款", "2202-01 应付账款", "2202-02 暂估应付款", "1002 银行存款"
REV, COGS = "6001 主营业务收入", "6401 主营业务成本"


def entries(con):
    q = lambda s: con.execute(s).fetchall()
    out = []

    def post(day, event, ref, debit, credit, amount):
        out.append((day, event, ref, debit, credit, round(amount, 2)))

    for i, day, v in q("SELECT receipt_id,receipt_date,value FROM receipts"):
        post(day, "采购收货", i, RM, GRNI, v)
    for i, day, v in q("""SELECT a.invoice_id,a.invoice_date,r.value FROM ap_requests a
                          JOIN receipts r USING(receipt_id) WHERE a.status='POSTED'"""):
        post(day, "采购发票过账", i, GRNI, AP, v)
    for ref, day, v in q("SELECT ref,event_date,-sum(value) FROM stock_moves WHERE kind='RM_ISSUE' GROUP BY ref,event_date"):
        post(day, "生产领料", ref, WIP, RM, v)
    for ref, day, conv, total in q("SELECT batch_id,complete_date,conversion_cost,total_cost FROM production"):
        post(day, "转换成本分配", ref, WIP, CONV, conv)
        post(day, "完工入库", ref, FG, WIP, total)
    for ref, day, cogs, amt, inv in q("""SELECT s.shipment_id,s.ship_date,s.cogs,a.amount,a.invoice_id
                                         FROM shipments s JOIN ar_invoices a USING(shipment_id)"""):
        post(day, "发货结转成本", ref, COGS, FG, cogs)
        post(day, "确认收入", inv, AR, REV, amt)
    for ref, day, side, amt in q("SELECT cash_id,event_date,side,amount FROM cash_events"):
        post(day, "客户回款" if side == "AR" else "支付供应商", ref,
             BANK if side == "AR" else AP, AR if side == "AR" else BANK, amt)
    return sorted(out)


def tie_out(rows, months):
    """总账余额（或发生额）与 monthly_kpi 逐月核对。"""
    out = []
    for k in months:
        end = k["month"] + "-31"
        bal, flow = defaultdict(float), defaultdict(float)
        for day, _, _, dr, cr, v in rows:
            if day <= end:
                bal[dr] += v; bal[cr] -= v
            if day[:7] == k["month"]:
                flow[dr] += v; flow[cr] -= v
        for name, gl, sub in (("存货", bal[RM] + bal[FG], k["inventory"]), ("生产成本", bal[WIP], 0),
                              ("应收账款", bal[AR], k["ar"]), ("应付账款", -bal[AP], k["ap"]),
                              ("暂估应付款", -bal[GRNI], k["grni"]), ("收入", -flow[REV], k["revenue"]),
                              ("销售成本", flow[COGS], k["cogs"])):
            out.append({"month": k["month"], "item": name, "ledger": round(gl, 2), "business_detail": round(sub, 2),
                        "difference": round(gl - sub, 2), "result": "一致" if abs(gl - sub) < .05 else "不一致"})
    return out


def main():
    con = sqlite3.connect(ROOT / "data" / "erp_demo.sqlite")
    rows = entries(con)
    con.close()
    months = json.loads((OUT / "dashboard_data.json").read_text(encoding="utf-8"))["months"]
    ties = tie_out(rows, months)
    with (OUT / "journal_entries.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["entry_id", "date", "event", "source_doc", "debit", "credit", "amount"])
        for n, r in enumerate(rows, 1):
            w.writerow([f"JE{n:05}", *r])
    with (OUT / "ledger_tie_out.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(ties[0])); w.writeheader(); w.writerows(ties)
    return {"entries": len(rows), "checks": len(ties), "mismatch": sum(t["result"] != "一致" for t in ties)}


if __name__ == "__main__":
    print(main())
