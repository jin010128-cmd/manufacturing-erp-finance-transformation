// Node smoke test for inline dashboard JS; uses a minimal DOM shim, not a browser.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(path.join(__dirname,'../docs/index.html'),'utf8');
const json=html.match(/<script id="payload" type="application\/json">([\s\S]*?)<\/script>/)[1];
const js=html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
const nodes=new Map();
function el(s){if(!nodes.has(s))nodes.set(s,{textContent:'',innerHTML:'',value:'',add(){},classList:{toggle(){}},dataset:{}});return nodes.get(s)}
el('#payload').textContent=json;
const document={getElementById:s=>el('#'+s),querySelector:el,querySelectorAll:()=>[]};
const ctx=vm.createContext({document,Option:function(){},console});
vm.runInContext(js,ctx);
assert.match(el('#content').innerHTML,/167\.78 万/);
assert.match(el('#content').innerHTML,/50\.0%/);
vm.runInContext("tab='finance';render()",ctx);
assert.match(el('#content').innerHTML,/AP00056/);
assert.match(el('#content').innerHTML,/阻止过账/);
vm.runInContext("tab='assistant';render();ask('这个月毛利为什么低于预算？')",ctx);
assert.match(el('#ans').textContent,/sku_variance.csv/);
vm.runInContext("ask('谁获世界杯冠军？')",ctx);
assert.match(el('#ans').textContent,/不在已验证/);
vm.runInContext("tab='order';render();document.querySelector('#trace').value=d.trace.find(a=>a.ship_date.startsWith(month)).shipment_id;setTrace()",ctx);
assert.match(el('#traceout').innerHTML,/WO\d+/);
assert.match(el('#traceout').innerHTML,/AR\d+/);
vm.runInContext("month='2026-09';tab='overview';render()",ctx);
assert.match(el('#content').innerHTML,/217\.56 万/);
console.log('PASS: dashboard JS renders overview, month switch, trace, finance hold, assistant source/refusal in a DOM shim. Real browser not tested.');
