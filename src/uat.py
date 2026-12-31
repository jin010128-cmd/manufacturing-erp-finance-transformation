"""执行 UAT 用例并留下记录。执行人是开发者本人；没有业务用户参与，也没有签字。"""
from pathlib import Path
import csv
import json
import random
import sqlite3

from exception_rules import CATALOG, EventInbox, InvoiceDesk, Tolerance

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"
DEFECTS = {
    "allow_duplicate": "重复发票没有拦截",
    "match_po_only": "只比对订单，不看实际收货",
    "ignore_returns": "可开票数量没有扣退货",
    "ignore_uom": "箱和件没有换算",
    "self_release": "任何人都能解除冻结",
    "no_idempotency": "接口重复消息会重复入账",
}


def outcome(f):
    try:
        return f()
    except (PermissionError, ValueError) as e:
        return f"拒绝：{e}"


def cases(defects=frozenset()):
    """每条：编号, 需求, 类型, 场景, 预期, 实际执行函数。"""
    def desk(received=100, tol=None):
        d = InvoiceDesk({"PO1": {"qty": 100, "price": 10.0, "currency": "CNY", "buyer": "采购甲"}},
                        tol or Tolerance(), defects)
        if received:
            d.receive("PO1", received)
        return d

    def inv(no="F1", qty=100, price=10.0, **k):
        return {"no": no, "supplier": "S1", "po": "PO1", "qty": qty, "price": price, "clerk": "会计乙", **k}

    def st(r):
        return (r["status"] + " " + r["code"]).strip()

    def seq(d, *invs):
        return " / ".join(st(d.submit(i)) for i in invs)

    def partial():
        d = desk(60)
        a = st(d.submit(inv(qty=60)))
        d.receive("PO1", 40)
        return a + " / " + st(d.submit(inv("F2", 40)))

    def late_receipt():
        d = desk(0)
        a = st(d.submit(inv()))
        d.receive("PO1", 100)
        return a + " / " + st(d.submit(inv()))

    def returned():
        d = desk()
        d.return_goods("PO1", 10)
        r = d.submit(inv())
        return f"{st(r)}，可付{r['payable']:.0f}元"

    def release(user, role, evidence="复点单"):
        d = desk(90)
        d.submit(inv())
        def go():
            paid = d.release("S1", "F1", user, role, "已核对", evidence)
            return f"已解除，过账{paid:.0f}元，留痕{len(d.log)}条"
        return outcome(go)

    def history():
        con = sqlite3.connect(ROOT / "data" / "erp_demo.sqlite")
        rows = con.execute("""SELECT p.po_id,p.qty,p.unit_price,p.supplier,r.qty,a.invoice_id,a.qty,a.unit_price
                              FROM ap_requests a JOIN receipts r USING(receipt_id)
                              JOIN purchase_orders p USING(po_id)""").fetchall()
        con.close()
        d = InvoiceDesk({r[0]: {"qty": r[1], "price": r[2], "currency": "CNY", "buyer": "采购甲"} for r in rows},
                        defects=defects)
        res = []
        for po, _, _, sup, rec, no, q, p in rows:
            d.receive(po, rec)
            res.append(d.submit({"no": no, "supplier": sup, "po": po, "qty": q, "price": p}))
        h = [r for r in res if r["status"] != "过账"]
        return f"过账{len(res) - len(h)}，冻结{len(h)}：" + "、".join(
            f"{r['invoice']} {r['code']} 争议{r['disputed']:.2f}元" for r in h)

    def ev(i, typ, qty, wo="W1", date="2026-10-17"):
        return {"id": i, "type": typ, "wo": wo, "qty": qty, "date": date}

    def inbox(*es, closed=()):
        b = EventInbox(set(closed), defects)
        s = " / ".join(b.receive(e) for e in es)
        return f"{s}；完工{sum(b.done.values())}"

    def shuffled():
        """200张工单、每张5次完工，再加10%重复消息，打乱20次，结果都应相同。"""
        es = [ev(f"R{w}", "工单下达", 50, f"W{w}") for w in range(200)]
        es += [ev(f"C{w}-{k}", "完工", 10, f"W{w}") for w in range(200) for k in range(5)]
        rng, totals = random.Random(1), set()
        for _ in range(20):
            x = es + rng.sample(es, len(es) // 10)
            rng.shuffle(x)
            b = EventInbox(defects=defects)
            for e in x:
                b.receive(e)
            totals.add((sum(b.done.values()), len(b.waiting), len(b.review)))
        return "；".join(f"完工{a}，等待{b}，待核对{c}" for a, b, c in sorted(totals))

    def rollback():
        b = EventInbox(defects=defects)
        b.apply_batch([ev("A", "工单下达", 50), ev("B", "完工", 20)])
        bad = b.apply_batch([ev("C", "完工", 10), ev("D", "完工", 999)])
        return f"问题消息{'、'.join(bad)}；完工仍为{sum(b.done.values())}"

    small = Tolerance(.005, 500)
    return [
        ("X01", "FR04", "正常", "订单、收货、发票都是100件", "过账", lambda: seq(desk(), inv())),
        ("X02", "FR09", "正常", "分两次收货60+40，分两次开票", "过账 / 过账", partial),
        ("X03", "FR09", "异常", "只收60件，却开票100件", "冻结 E05", lambda: seq(desk(60), inv())),
        ("X04", "FR09", "异常", "收100退10，仍按100件开票", "冻结 E05，可付900元", returned),
        ("X05", "FR10", "异常", "同一供应商同一发票号提交两次", "过账 / 拒收 E01", lambda: seq(desk(), inv(qty=50), inv(qty=50))),
        ("X06", "FR04", "异常", "单价10.2元，订单10元", "冻结 E06", lambda: seq(desk(), inv(price=10.2))),
        ("X07", "FR04", "异常", "发票先到，货还没到", "冻结 E04", lambda: seq(desk(0), inv())),
        ("X08", "FR04", "异常", "发票引用不存在的订单", "冻结 E03", lambda: seq(desk(), inv(po="PO9"))),
        ("X09", "FR10", "异常", "发票币种是美元，订单是人民币", "冻结 E02", lambda: seq(desk(), inv(currency="USD"))),
        ("X10", "FR10", "边界", "发票写2箱，每箱500元", "过账", lambda: seq(desk(), inv(qty=2, price=500, uom="箱"))),
        ("X11", "FR09", "异常", "累计收货110件，超过订单100件", "冻结 E07", lambda: seq(desk(110), inv())),
        ("X12", "FR11", "边界", "容差0.5%且500元内：单价高0.04元（共4元）", "过账", lambda: seq(desk(tol=small), inv(price=10.04))),
        ("X13", "FR11", "边界", "同一容差：单价高0.06元（0.6%）", "冻结 E06", lambda: seq(desk(tol=small), inv(price=10.06))),
        ("X14", "FR12", "权限", "采购员解除冻结", "拒绝：角色无权解除冻结", lambda: release("采购甲", "采购员")),
        ("X15", "FR12", "权限", "录票人自己解除冻结", "拒绝：录票人和下单人不能解除冻结", lambda: release("会计乙", "应付主管")),
        ("X16", "FR12", "权限", "应付主管解除，但没有附证据", "拒绝：缺少原因或证据", lambda: release("主管丙", "应付主管", "")),
        ("X17", "FR12", "正常", "收90开100，应付主管核对后解除", "已解除，过账900元，留痕2条", lambda: release("主管丙", "应付主管")),
        ("X18", "FR13", "异常", "同一条完工消息发送两次", "入账 / 入账 / 重复忽略；完工20",
         lambda: inbox(ev("A", "工单下达", 50), ev("B", "完工", 20), ev("B", "完工", 20))),
        ("X19", "FR13", "异常", "完工消息比工单先到", "等待上游 / 入账；完工20",
         lambda: inbox(ev("B", "完工", 20), ev("A", "工单下达", 50))),
        ("X20", "FR13", "异常", "10月关账后才收到10月完工", "人工核对；完工0",
         lambda: inbox(ev("B", "完工", 20), closed=["2026-10"])),
        ("X21", "FR13", "回滚", "一批消息中有一条超量", "问题消息D；完工仍为20", rollback),
        ("X22", "FR13", "压力", "1,200条消息加10%重复，打乱20次", "完工10000，等待0，待核对0", shuffled),
        ("X23", "FR04", "回归", "用新规则重跑全部72张历史发票", "过账71，冻结1：AP00056 E05 争议896.55元", history),
        ("X24", "FR09", "正常", "先票后货：到货后用同一发票重新校验", "冻结 E04 / 过账", late_receipt),
    ]


def run(defects=frozenset()):
    rows = []
    for no, fr, kind, scene, expected, f in cases(defects):
        actual = outcome(f)
        rows.append({"case": no, "requirement": fr, "type": kind, "scenario": scene, "expected": expected,
                     "actual": actual, "result": "通过" if actual == expected else "不通过",
                     "executed_by": "开发者自测", "business_signoff": "无"})
    return rows


def main():
    rows = run()
    seeded = []
    for k, name in DEFECTS.items():
        hit = [r["case"] for r in run(frozenset([k])) if r["result"] == "不通过"]
        seeded.append({"seeded_defect": name, "detected": "是" if hit else "否", "cases": "、".join(hit)})
    catalog = [{"code": c, "exception": a, "owner": o, "sla_workdays": s, "closing_evidence": e}
               for c, (a, o, s, e) in CATALOG.items()]
    for name, data in (("uat_execution", rows), ("uat_defect_detection", seeded), ("exception_catalog", catalog)):
        with (OUT / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0])); w.writeheader(); w.writerows(data)
    return {"cases": len(rows), "passed": sum(r["result"] == "通过" for r in rows), "seeded": seeded}


if __name__ == "__main__":
    print(json.dumps(main(), ensure_ascii=False, indent=1))
