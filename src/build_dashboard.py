from pathlib import Path
R=Path(__file__).resolve().parents[1]
p=(R/'outputs/dashboard_data.json').read_text(encoding='utf-8').replace('</','<\\/')
(R/'docs/index.html').write_text((R/'src/dashboard_template.html').read_text(encoding='utf-8').replace('__PAYLOAD__',p),encoding='utf-8')
