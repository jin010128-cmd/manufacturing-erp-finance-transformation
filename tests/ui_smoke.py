"""Optional headless UI test. Install playwright and a Chromium browser first."""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright
R=Path(__file__).resolve().parents[1]
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path=os.getenv('CHROMIUM_PATH','/usr/bin/chromium'),headless=True,args=['--no-sandbox'])
 page=browser.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto((R/'docs/index.html').as_uri())
 page.get_by_text('167.78 万',exact=True).wait_for()
 page.get_by_text('50.0%',exact=True).wait_for()
 page.screenshot(path=str(R/'outputs'/'dashboard_preview.png'),full_page=True)
 page.get_by_role('button',name='订单与制造').click()
 assert page.locator('#traceout').inner_text().find('WO')>=0
 first=page.locator('#trace').input_value()
 page.locator('#trace').select_option(index=1)
 assert page.locator('#trace').input_value()!=first
 assert page.locator('#traceout').inner_text().find(page.locator('#trace').input_value())>=0
 page.get_by_role('button',name='业财与内控').click()
 page.get_by_text('AP00056',exact=True).wait_for()
 page.get_by_text('阻止过账',exact=True).wait_for()
 page.get_by_role('button',name='根因与异常').click()
 page.get_by_text('2,470 套',exact=True).wait_for();page.get_by_text('只恢复BMS良率',exact=True).wait_for()
 page.screenshot(path=str(R/'outputs'/'root_cause_preview.png'),full_page=True)
 page.get_by_role('button',name='验收与效果').click()
 page.get_by_text('24/24 通过',exact=True).wait_for()
 page.screenshot(path=str(R/'outputs'/'uat_preview.png'),full_page=True)
 page.get_by_role('button',name='经营查询助手').click()
 page.get_by_role('button',name='这个月毛利为什么低于预算？').click()
 assert 'sku_variance.csv' in page.locator('#ans').inner_text()
 page.locator('#ask').fill('谁获世界杯冠军？');page.locator('#run').click()
 assert '不在已验证' in page.locator('#ans').inner_text()
 page.locator('#month').select_option('2026-09')
 page.get_by_role('button',name='经营总览').click();page.get_by_text('217.56 万',exact=True).wait_for()
 page.set_viewport_size({'width':390,'height':844})
 assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
 assert not errors,errors
 browser.close()
 print('PASS: overview values, month filter, shipment trace, AP hold, root-cause tab, UAT tab, assistant source/refusal, mobile width, no JS page errors')
