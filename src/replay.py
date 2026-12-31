"""产销存重放：先逐月复现原始模拟数据，再每次只改一个条件，找出积压和库存的来源。

全部为模拟数据。重放沿用 build_data.py 的计划、采购、排产和发货规则，
所以结论只说明“在这套规则下哪一个条件影响最大”，不代表真实工厂。
"""
from collections import defaultdict
from pathlib import Path
import csv
import json
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
MONTHS = list(range(1, 13))
NORMAL_CAPACITY = 1.28   # 1—9月和12月的产能系数，见 build_data.py
NORMAL_SCRAP = 0.018     # 正常报废率


def load():
    con = sqlite3.connect(ROOT / "data" / "erp_demo.sqlite")
    con.row_factory = sqlite3.Row
    q = lambda s: [dict(r) for r in con.execute(s)]
    d = {t: q(f"SELECT * FROM {t}") for t in
         ("products", "materials", "bom", "sales_orders", "production",
          "purchase_orders", "ap_requests", "receipts", "stock_moves")}
    con.close()
    return d


def replay(d, capacity=None, scrap=None, ship_day=None, plan_cap_from=None):
    """capacity / scrap / ship_day: 函数 (月, SKU, 原值) -> 新值。
    plan_cap_from: 从该月起，采购按 min(计划, 产能) 计算；None 为原规则。"""
    skus = [p["sku"] for p in d["products"]]
    base = {p["sku"]: p["monthly_base"] for p in d["products"]}
    mats = [m["material"] for m in d["materials"]]
    bom = defaultdict(dict)
    for b in d["bom"]:
        bom[b["sku"]][b["material"]] = b["qty"]
    month = lambda s: int(s[5:7])
    prod = {(month(p["complete_date"]), p["sku"]): p for p in d["production"]}
    price = {(month(p["order_date"]), p["material"]): p["unit_price"] for p in d["purchase_orders"]}
    orders = [dict(o, left=o["qty"], ontime=0) for o in d["sales_orders"]]
    rm = {m: [0, 0.0] for m in mats}
    fg = defaultdict(int)
    rows, buys = [], []
    for m in MONTHS:
        live = [o for o in orders if month(o["order_date"]) <= m]
        plan, cap = {}, {}
        for s in skus:
            need = sum(o["left"] for o in live if o["sku"] == s)
            plan[s] = max(0, need - fg[s] + round(base[s] * .08))
            c = prod[m, s]["capacity_qty"]
            cap[s] = capacity(m, s, c) if capacity else c
        limited = plan_cap_from is not None and m >= plan_cap_from
        to_buy = {s: min(plan[s], cap[s]) if limited else plan[s] for s in skus}
        for i in mats:
            gross = sum(to_buy[s] * bom[s].get(i, 0) for s in skus)
            q = max(0, round(gross * 1.09) - rm[i][0])
            v = round(q * price[m, i], 2)
            rm[i][0] += q
            rm[i][1] = round(rm[i][1] + v, 2)
            buys.append({"month": m, "material": i, "qty": q, "value": v})
        for s in skus:
            starts = min([plan[s], cap[s]] + [rm[i][0] // u for i, u in bom[s].items()])
            p = prod[m, s]
            rate = round(p["scrap_qty"] / p["starts"], 3)
            rate = scrap(m, s, rate) if scrap else rate
            good = max(1, starts - round(starts * rate)) if starts else 0
            for i, u in bom[s].items():
                use = starts * u
                val = round(rm[i][1] * use / rm[i][0], 2) if rm[i][0] else 0
                rm[i][0] -= use
                rm[i][1] = round(rm[i][1] - val, 2)
            fg[s] += good
            day = 26 if m == 10 and s == "P01" else 20
            day = ship_day(m, s, day) if ship_day else day
            for o in live:
                if o["sku"] != s or not o["left"] or not fg[s]:
                    continue
                q = min(o["left"], fg[s])
                o["left"] -= q
                fg[s] -= q
                if f"2026-{m:02}-{day:02}" <= o["due_date"]:
                    o["ontime"] += q
            rows.append({"month": m, "sku": s, "plan": plan[s], "capacity": cap[s], "starts": starts,
                         "good": good, "backlog": sum(o["left"] for o in live if o["sku"] == s)})
        for r in rows[-len(skus):]:
            r["rm_value"] = round(sum(v for _, v in rm.values()), 2)
    due = defaultdict(lambda: [0, 0])
    for o in orders:
        k = month(o["due_date"])
        due[k][0] += o["ontime"] == o["qty"]
        due[k][1] += 1
    return {"rows": rows, "buys": buys, "otif": {k: v[0] / v[1] for k, v in due.items()}}


def summary(r, m=12):
    x = [a for a in r["rows"] if a["month"] == m]
    return {"backlog": sum(a["backlog"] for a in x), "rm_value": x[0]["rm_value"], "otif": r["otif"][m]}


def scenarios(d):
    base = {p["sku"]: p["monthly_base"] for p in d["products"]}
    normal_cap = lambda m, s, c: max(c, round(base[s] * NORMAL_CAPACITY))
    normal_scrap = lambda m, s, r: NORMAL_SCRAP
    return {
        "原始情况": {},
        "只恢复BMS良率": {"scrap": normal_scrap},
        "只恢复10—11月产能": {"capacity": normal_cap},
        "良率和产能都恢复": {"scrap": normal_scrap, "capacity": normal_cap},
        "只改采购规则（10月起按产能买料）": {"plan_cap_from": 10},
    }


def main():
    OUT.mkdir(exist_ok=True)
    d = load()
    table, runs = [], {}
    for name, kw in scenarios(d).items():
        runs[name] = r = replay(d, **kw)
        o, z = summary(r, 10), summary(r, 12)
        table.append({"scenario": name, "oct_backlog": o["backlog"], "dec_backlog": z["backlog"],
                      "dec_otif": round(z["otif"], 4), "dec_raw_material": z["rm_value"],
                      "q4_purchases": round(sum(b["value"] for b in r["buys"] if b["month"] >= 10), 2)})
    # 需求是否超过正常产能：新增订单 / 正常产能下的良品量
    base = {p["sku"]: p["monthly_base"] for p in d["products"]}
    load_rows = []
    for m in range(8, 13):
        dem = sum(o["qty"] for o in d["sales_orders"] if int(o["order_date"][5:7]) == m)
        normal = sum(round(b * NORMAL_CAPACITY) * (1 - NORMAL_SCRAP) for b in base.values())
        act = sum(p["capacity_qty"] for p in d["production"] if int(p["complete_date"][5:7]) == m)
        load_rows.append({"month": f"2026-{m:02}", "new_orders": dem, "normal_good_capacity": round(normal),
                          "actual_capacity": act, "new_orders_vs_normal": round(dem / normal, 4)})
    # 从10月起，在恢复正常产能和良率的基础上，还要多少额外产能才能在12月清空积压
    sc = scenarios(d)["良率和产能都恢复"]
    uplift = next(u / 1000 for u in range(0, 500) if summary(replay(
        d, scrap=sc["scrap"],
        capacity=lambda m, s, c, u=u: round(max(c, round(base[s] * NORMAL_CAPACITY)) * (1 + u / 1000)) if m >= 10 else c
    ))["backlog"] == 0)
    b0, b1 = runs["原始情况"], runs["只改采购规则（10月起按产能买料）"]
    held = {(int(r["receipt_date"][5:7]), p["material"]) for a in d["ap_requests"] if a["status"] != "POSTED"
            for r in d["receipts"] if r["receipt_id"] == a["receipt_id"]
            for p in d["purchase_orders"] if p["po_id"] == r["po_id"]}
    # 10、11月采购的发票在12月31日前到期付款；被冻结的发票没有付款
    paid = lambda r: sum(b["value"] for b in r["buys"] if b["month"] in (10, 11) and (b["month"], b["material"]) not in held)
    result = {
        "scenarios": table, "load": load_rows, "extra_capacity_needed": uplift,
        "excess_material_dec": round(summary(b0)["rm_value"] - summary(b1)["rm_value"], 2),
        "purchase_reduction_q4": round(table[0]["q4_purchases"] - table[-1]["q4_purchases"], 2),
        "cash_paid_reduction_by_dec31": round(paid(b0) - paid(b1), 2),
    }
    with (OUT / "root_cause_scenarios.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0])); w.writeheader(); w.writerows(table)
    with (OUT / "capacity_load.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(load_rows[0])); w.writeheader(); w.writerows(load_rows)
    (OUT / "root_cause.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=1))
