import {chromium} from 'playwright';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const browser = await chromium.launch({channel:'msedge',headless:true});
const page = await browser.newPage({viewport:{width:1380,height:960}});
const state = JSON.parse(await fs.readFile(new URL('../data/running.json',import.meta.url),'utf8'));
const errors=[];
const fileApiRequests=[];
page.on('pageerror',error=>errors.push(error.message));
page.on('request',request=>{if(request.url().startsWith('file:')&&request.url().includes('/api/')) fileApiRequests.push(request.url());});
for(const [name,url] of [['server',state.url],['source',new URL('../public/index.html',import.meta.url).href]]) {
  await page.goto(url);
  await page.waitForTimeout(500);
  const result=await page.evaluate(()=>({sidebar:getComputedStyle(document.querySelector('.sidebar')).position,icon:document.querySelector('.brand img').naturalWidth,engine:document.getElementById('engine-status').textContent,notice:!document.getElementById('startup-notice').hidden,inputDisabled:document.getElementById('file-input').disabled}));
  assert.equal(result.sidebar,'fixed');
  assert.ok(result.icon>0);
  assert.equal(result.notice,name==='source');
  assert.equal(result.engine,name==='server'?'排版引擎就绪':'请启动译页.exe');
  if(name==='source') assert.equal(result.inputDisabled,true);
  if(name==='server') {
    await page.getByRole('button',{name:'切换模型'}).click();
    assert.equal(await page.locator('#model-dialog').isVisible(),true);
    await page.locator('#model-dialog .close-dialog').click();
    await page.screenshot({path:'界面预览.png',fullPage:true});
  }
  console.log(name,JSON.stringify(result));
}
assert.deepEqual(errors,[]);
assert.deepEqual(fileApiRequests,[]);
console.log('PASS: proper server entry and direct HTML entry, styling/icons, model dialog, clear startup notice, no file API requests or page errors.');
await browser.close();
