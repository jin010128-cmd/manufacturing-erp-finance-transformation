from pathlib import Path
import csv
import json
R=Path(__file__).resolve().parents[1]
data=json.loads((R/'outputs/dashboard_data.json').read_text(encoding='utf-8'))
def table(name):
 with (R/'outputs'/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
# 新增模块的结果；先运行 src/run_upgrade.py
data['upgrade']={'root':json.loads((R/'outputs/root_cause.json').read_text(encoding='utf-8')),
 'benefit':json.loads((R/'outputs/benefits.json').read_text(encoding='utf-8')),
 'uat':table('uat_execution.csv'),'seeded':table('uat_defect_detection.csv'),'catalog':table('exception_catalog.csv')}
p=json.dumps(data,ensure_ascii=False).replace('</','<\\/')
(R/'docs/index.html').write_text((R/'src/dashboard_template.html').read_text(encoding='utf-8').replace('__PAYLOAD__',p),encoding='utf-8')
