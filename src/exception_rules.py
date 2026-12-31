"""异常处理规则原型：采购发票匹配、冻结解除、接口事件去重与补偿。

补齐 V1 中写明“待设计”的部分收货、拆分发票、退货、容差、重复与乱序事件。
规则是设计方案，容差、角色和时限都是假设，需要业务负责人确认。
`defects` 只用于 UAT：故意放入已知缺陷，检查用例能不能发现。
"""
from dataclasses import dataclass, field

UOM = {"件": 1, "箱": 50}   # 假设：1箱=50件
RELEASE_ROLES = {"应付主管", "财务经理"}
CATALOG = {   # 编号: (异常, 责任人, 处理时限-工作日, 关闭时必须有的证据)
    "E01": ("重复发票", "应付会计", 1, "供应商确认作废的记录"),
    "E02": ("币种或单位不一致", "应付会计", 1, "更正后的发票"),
    "E03": ("找不到采购订单", "采购", 2, "补录的订单和审批"),
    "E04": ("尚未收货", "仓库", 3, "收货单或供应商发货证明"),
    "E05": ("开票数量超过可开票数量", "采购+仓库", 3, "复点记录，加红字发票或补收货单"),
    "E06": ("开票单价高于订单", "采购", 3, "调价审批或红字发票"),
    "E07": ("累计收货超过订单", "仓库+采购", 2, "超收审批或退货单"),
}


@dataclass
class Tolerance:
    """比例和金额两个条件都满足才算容差内。默认0，即V1的严格规则。"""
    pct: float = 0.0
    amount: float = 0.0

    def ok(self, diff_value, base_value):
        return diff_value <= 0.005 or (diff_value <= self.amount and diff_value <= self.pct * base_value)


@dataclass
class InvoiceDesk:
    """po: {qty, price, currency, buyer}；数量统一换算为“件”。"""
    pos: dict
    tolerance: Tolerance = field(default_factory=Tolerance)
    defects: frozenset = frozenset()

    def __post_init__(self):
        self.received, self.returned, self.invoiced = {}, {}, {}
        self.seen, self.held, self.log = set(), {}, []

    def receive(self, po, qty):
        self.received[po] = self.received.get(po, 0) + qty

    def return_goods(self, po, qty):
        if qty > self.received.get(po, 0) - self.returned.get(po, 0):
            raise ValueError("退货数量超过在库收货数量")
        self.returned[po] = self.returned.get(po, 0) + qty

    def open_qty(self, po):
        got = self.pos[po]["qty"] if "match_po_only" in self.defects else self.received.get(po, 0)
        back = 0 if "ignore_returns" in self.defects else self.returned.get(po, 0)
        return got - back - self.invoiced.get(po, 0)

    def submit(self, inv):
        """inv: no, supplier, po, qty, price, currency, uom, clerk。返回处理结果。"""
        key = (inv["supplier"], inv["no"])
        # 已冻结的发票更正后可以重新提交；其余同号发票按重复处理
        if key in self.seen and key not in self.held and "allow_duplicate" not in self.defects:
            return self._result(inv, "拒收", "E01", 0, 0)
        self.seen.add(key)
        self.held.pop(key, None)
        po = self.pos.get(inv["po"])
        if po is None:
            return self._hold(inv, "E03", 0, inv["qty"] * inv["price"])
        factor = 1 if "ignore_uom" in self.defects else UOM.get(inv.get("uom", "件"))
        if inv.get("currency", "CNY") != po["currency"] or factor is None:
            return self._hold(inv, "E02", 0, inv["qty"] * inv["price"])
        qty, price = inv["qty"] * factor, inv["price"] / factor
        if self.received.get(inv["po"], 0) == 0 and "match_po_only" not in self.defects:
            return self._hold(inv, "E04", 0, qty * price)
        if self.received.get(inv["po"], 0) > po["qty"]:
            return self._hold(inv, "E07", 0, qty * price)
        open_ = self.open_qty(inv["po"])
        over_q = max(0, qty - open_) * price
        over_p = max(0, price - po["price"]) * qty
        payable = round(min(qty, max(0, open_)) * min(price, po["price"]), 2)
        if not self.tolerance.ok(over_q, max(0, open_) * po["price"]):
            return self._hold(inv, "E05", payable, over_q)
        if not self.tolerance.ok(over_p, qty * po["price"]):
            return self._hold(inv, "E06", payable, over_p)
        self.invoiced[inv["po"]] = self.invoiced.get(inv["po"], 0) + qty
        return self._result(inv, "过账", "", round(qty * price, 2), 0)

    def _result(self, inv, status, code, payable, disputed):
        r = {"invoice": inv["no"], "status": status, "code": code, "payable": round(payable, 2),
             "disputed": round(disputed, 2), "owner": CATALOG[code][1] if code else ""}
        # 冻结和解除都要留痕：谁、什么原因
        self.log.append({"action": status, "invoice": inv["no"], "code": code, "user": inv.get("clerk", "系统")})
        return r

    def _hold(self, inv, code, payable, disputed):
        self.held[inv["supplier"], inv["no"]] = dict(inv, code=code)
        return self._result(inv, "冻结", code, payable, disputed)

    def release(self, supplier, no, user, role, reason, evidence):
        """解除冻结并按可开票数量、订单价过账；争议部分不付款，等红字发票或补单。"""
        inv = self.held.get((supplier, no))
        if inv is None:
            raise ValueError("发票不在冻结状态")
        if "self_release" not in self.defects:
            if role not in RELEASE_ROLES:
                raise PermissionError("角色无权解除冻结")
            if user in {inv.get("clerk"), self.pos.get(inv["po"], {}).get("buyer")}:
                raise PermissionError("录票人和下单人不能解除冻结")
        if not reason or not evidence:
            raise ValueError("缺少原因或证据")
        if inv["code"] not in {"E05", "E06"}:
            raise ValueError("需先更正单据并重新提交")
        factor = UOM[inv.get("uom", "件")]
        qty = min(inv["qty"] * factor, max(0, self.open_qty(inv["po"])))
        paid = round(qty * min(inv["price"] / factor, self.pos[inv["po"]]["price"]), 2)
        self.invoiced[inv["po"]] = self.invoiced.get(inv["po"], 0) + qty
        del self.held[supplier, no]
        self.log.append({"action": "解除冻结", "invoice": no, "code": inv["code"], "user": user,
                         "reason": reason, "evidence": evidence})
        return paid


@dataclass
class EventInbox:
    """MES/WMS 到 ERP 的接口收件箱：去重、等待上游单据、关账控制、整批回滚。"""
    closed_months: set = field(default_factory=set)
    defects: frozenset = frozenset()

    def __post_init__(self):
        self.seen, self.orders, self.done = {}, {}, {}
        self.waiting, self.review = [], []

    def receive(self, e):
        """e: id, type(工单下达/完工), wo, qty, date。返回处理状态。"""
        old = self.seen.get(e["id"])
        if old is not None and "no_idempotency" not in self.defects:
            if old == e:
                return "重复忽略"
            self.review.append((e, "同一编号内容不同"))
            return "人工核对"
        self.seen[e["id"]] = dict(e)
        if e["qty"] <= 0:
            self.review.append((e, "数量无效"))
            return "人工核对"
        if e["date"][:7] in self.closed_months:
            self.review.append((e, "业务日期所在月份已关账"))
            return "人工核对"
        if e["type"] == "工单下达":
            self.orders[e["wo"]] = e["qty"]
            for w in [w for w in self.waiting if w["wo"] == e["wo"]]:
                self.waiting.remove(w)
                self._complete(w)
            return "入账"
        if e["wo"] not in self.orders:
            self.waiting.append(e)
            return "等待上游"
        return self._complete(e)

    def _complete(self, e):
        if self.done.get(e["wo"], 0) + e["qty"] > self.orders[e["wo"]]:
            self.review.append((e, "累计完工超过工单"))
            return "人工核对"
        self.done[e["wo"]] = self.done.get(e["wo"], 0) + e["qty"]
        return "入账"

    def apply_batch(self, events):
        """整批处理：只要有一条要人工核对，就恢复到处理前的状态。"""
        keep = (dict(self.seen), dict(self.orders), dict(self.done), list(self.waiting))
        before = len(self.review)
        for e in events:
            self.receive(e)
        bad = [e["id"] for e, _ in self.review[before:]]
        if bad:
            self.seen, self.orders, self.done, self.waiting = keep
        return bad
