"""一次运行全部新增模块：根因重放 → 总账核对 → UAT → 效果评估 → 更新演示页。"""
import benefits
import ledger
import replay
import uat

if __name__ == "__main__":
    r, l, u, b = replay.main(), ledger.main(), uat.main(), benefits.main()
    import build_dashboard  # noqa: F401  导入即生成 docs/index.html
    print(f"根因场景 {len(r['scenarios'])} 个；分录 {l['entries']} 笔，核对 {l['checks']} 项，不一致 {l['mismatch']} 项；"
          f"UAT {u['passed']}/{u['cases']} 通过，预埋缺陷发现 {sum(s['detected'] == '是' for s in u['seeded'])}/{len(u['seeded'])}；"
          f"基准回本 {b['payback'][1]['payback_months']} 个月")
