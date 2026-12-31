"""新增模块的校验：重放、总账核对、异常规则、UAT 有效性和效果评估。"""
import csv
import json
import sys
import unittest
from pathlib import Path

R = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(R / "src"))
import benefits, ledger, replay, uat  # noqa: E402
from exception_rules import InvoiceDesk, Tolerance  # noqa: E402

DASH = json.loads((R / "outputs/dashboard_data.json").read_text(encoding="utf-8"))
DATA = replay.load()


class TestReplay(unittest.TestCase):
    def test_reproduces_original_every_month(self):
        """重放必须和原始数据逐月一致，否则情景对比没有意义。"""
        r = replay.replay(DATA)
        prod = {(int(p["complete_date"][5:7]), p["sku"]): p for p in DATA["production"]}
        for x in r["rows"]:
            p = prod[x["month"], x["sku"]]
            self.assertEqual((x["plan"], x["starts"], x["good"]), (p["planned_qty"], p["starts"], p["good_qty"]))
        for k in DASH["months"]:
            m = int(k["month"][5:])
            s = replay.summary(r, m)
            rm = sum(i["value"] for i in DASH["inventory"] if i["month"] == k["month"] and i["item"].startswith("M"))
            self.assertEqual(s["backlog"], k["backlog"])
            self.assertAlmostEqual(s["rm_value"], rm, delta=.02)
            self.assertAlmostEqual(s["otif"], k["otif"], places=3)

    def test_purchase_rule_does_not_change_output(self):
        a, b = replay.replay(DATA), replay.replay(DATA, plan_cap_from=10)
        self.assertEqual([x["good"] for x in a["rows"]], [x["good"] for x in b["rows"]])
        self.assertLess(replay.summary(b)["rm_value"], replay.summary(a)["rm_value"])

    def test_year_end_stock_is_all_raw_material(self):
        fg = sum(i["qty"] for i in DASH["inventory"] if i["month"] == "2026-12" and i["item"].startswith("P"))
        self.assertEqual(fg, 0)


class TestLedger(unittest.TestCase):
    def test_all_months_tie(self):
        self.assertEqual(ledger.main()["mismatch"], 0)

    def test_tie_out_can_fail(self):
        """漏掉一笔分录时，核对必须报错。"""
        import sqlite3
        con = sqlite3.connect(R / "data/erp_demo.sqlite")
        rows = ledger.entries(con)
        con.close()
        rows.remove(next(r for r in rows if r[1] == "采购收货"))
        self.assertTrue(any(t["result"] != "一致" for t in ledger.tie_out(rows, DASH["months"])))


class TestRules(unittest.TestCase):
    def test_uat_all_pass(self):
        self.assertEqual([r["case"] for r in uat.run() if r["result"] != "通过"], [])

    def test_every_seeded_defect_is_caught(self):
        for k in uat.DEFECTS:
            self.assertTrue(any(r["result"] == "不通过" for r in uat.run(frozenset([k]))), k)

    def test_never_pays_more_than_received(self):
        d = InvoiceDesk({"P": {"qty": 100, "price": 10, "currency": "CNY", "buyer": "a"}})
        d.receive("P", 70)
        inv = {"supplier": "S", "po": "P", "price": 10, "clerk": "b"}
        d.submit({**inv, "no": "1", "qty": 100})
        self.assertEqual(d.release("S", "1", "c", "应付主管", "复点", "记录"), 700)
        self.assertEqual(d.submit({**inv, "no": "2", "qty": 30})["status"], "冻结")

    def test_tolerance_needs_both_limits(self):
        t = Tolerance(.005, 500)
        self.assertTrue(t.ok(4, 1000))
        self.assertFalse(t.ok(6, 1000))
        self.assertFalse(t.ok(896.55, 464891.06))   # 比例只有0.19%，但金额超过500元

    def test_no_signoff_is_claimed(self):
        self.assertEqual({r["business_signoff"] for r in uat.run()}, {"无"})


class TestBenefits(unittest.TestCase):
    def test_controlled_change_equals_difference(self):
        e = benefits.main()["evaluation"]
        self.assertAlmostEqual(e["controlled_change"], e["after_dec"] - e["no_change_dec"], places=2)

    def test_cash_release_not_counted_as_profit(self):
        for r in benefits.main()["payback"]:
            self.assertAlmostEqual(r["net_per_month"], r["labour_value_per_month"] + r["interest_saved_per_month"]
                                   - r["run_cost_per_month"], places=2)

    def test_every_evidence_row_has_source_and_caveat(self):
        with (R / "data/external_evidence.csv").open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                self.assertTrue(r["url"].startswith("https://") and r["caveat"], r["evidence_id"])


if __name__ == "__main__":
    unittest.main()
