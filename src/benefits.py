"""实施效果评估：回本测算、评估方法对比，以及冻结发票的处理方案。全部为模拟或假设。"""
from datetime import date
from pathlib import Path
import csv
import json
import sqlite3

import replay

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"


def payback(a, excess):
    rows = []
    for name, c in a["cases"].items():
        labour = a["users"] * c["hours_saved_per_user"] * c["adoption"] * a["hourly_cost"]
        release = excess * c["inventory_release_share"]
        interest = release * a["capital_cost_rate"] / 12
        net = labour + interest - c["monthly_run_cost"]
        cash = interest - c["monthly_run_cost"]
        pay = lambda x: round(c["build_cost"] / x, 1) if x > 0 else "不回本"
        rows.append({"case": name, "labour_value_per_month": round(labour, 2), "one_off_cash_release": round(release, 2),
                     "interest_saved_per_month": round(interest, 2), "run_cost_per_month": c["monthly_run_cost"],
                     "net_per_month": round(net, 2), "payback_months": pay(net),
                     "net_excluding_labour": round(cash, 2), "payback_excluding_labour": pay(cash)})
    return rows


def evaluation_trap(d):
    """假设新采购规则从11月起执行：简单前后对比，与同期对照（重放）差多少。"""
    old, new = replay.replay(d), replay.replay(d, plan_cap_from=11)
    v = lambda r, m: replay.summary(r, m)["rm_value"]
    return {"go_live": "2026-11（假设）", "before_oct": v(old, 10), "after_dec": v(new, 12), "no_change_dec": v(old, 12),
            "naive_change": round(v(new, 12) - v(old, 10), 2), "controlled_change": round(v(new, 12) - v(old, 12), 2)}


def held_invoice(asof=date(2026, 12, 31)):
    con = sqlite3.connect(ROOT / "data" / "erp_demo.sqlite")
    no, idate, due, amt, val = con.execute(
        """SELECT a.invoice_id,a.invoice_date,a.due_date,a.amount,r.value FROM ap_requests a
           JOIN receipts r USING(receipt_id) WHERE a.status!='POSTED'""").fetchone()
    con.close()
    return {"invoice": no, "days_open": (asof - date.fromisoformat(idate)).days,
            "days_past_due": (asof - date.fromisoformat(due)).days, "invoice_amount": amt, "received_value": val,
            "disputed": round(amt - val, 2), "disputed_pct": round((amt - val) / val, 5)}


def main():
    root = json.loads((OUT / "root_cause.json").read_text(encoding="utf-8"))
    a = json.loads((ROOT / "data" / "benefit_assumptions.json").read_text(encoding="utf-8"))
    rows = payback(a, root["excess_material_dec"])
    res = {"payback": rows, "evaluation": evaluation_trap(replay.load()), "held_invoice": held_invoice()}
    with (OUT / "benefit_cases.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    (OUT / "benefits.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return res


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=1))
