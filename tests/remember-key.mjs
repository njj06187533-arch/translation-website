import {chromium} from 'playwright';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';

const root=fileURLToPath(new URL('../',import.meta.url));
const testsRoot=path.join(root,'tests');
const data=await fs.mkdtemp(path.join(testsRoot,'key-test-'));
const runtime=JSON.parse(await fs.readFile(path.join(root,'runtime.json'),'utf8'));
const python=runtime.python_candidates[0];
const fixtureKey='fixture-browser-remember-private-key-7193';
let seen=0,child,browser;
const modelServer=createServer(async(req,res)=>{
  assert.equal(req.url,'/v1/chat/completions');
  assert.equal(req.headers.authorization,'Bearer '+fixtureKey);
  for await(const chunk of req){}
  seen++;
  const result=JSON.stringify({choices:[{message:{content:'本文介绍了一项实验研究。'}}]});
  res.writeHead(200,{'Content-Type':'application/json'});res.end(result);
});
await new Promise(resolve=>modelServer.listen(0,'127.0.0.1',resolve));
const modelBase=`http://127.0.0.1:${modelServer.address().port}/v1`;

async function start(){
  child=spawn(python,['-u',path.join(root,'app.py'),'--no-browser','--port','0','--data',data],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe']});
  const url=await new Promise((resolve,reject)=>{
    let output='';
    const timeout=setTimeout(()=>reject(new Error('Test app startup timed out')),15000);
    child.stdout.on('data',chunk=>{
      output+=chunk.toString();const match=output.match(/http:\/\/127\.0\.0\.1:\d+/);
      if(match){clearTimeout(timeout);resolve(match[0]);}
    });
    child.once('error',reject);child.once('exit',code=>{if(!output)reject(new Error('Test app exited '+code));});
  });
  return url;
}
async function stop(base){
  const html=await(await fetch(base)).text();
  const token=html.match(/name="app-token" content="([^"]+)"/)[1];
  const exit=new Promise(resolve=>child.once('exit',resolve));
  await fetch(base+'/api/shutdown',{method:'POST',headers:{'X-App-Token':token},body:'{}'});
  await exit;
}

try{
  browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1300,height:920}});
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  let base=await start();
  await page.goto(base);
  await page.waitForFunction(()=>document.getElementById('engine-status').textContent==='排版引擎就绪');
  await page.getByRole('button',{name:'切换模型'}).click();
  await page.getByRole('button',{name:'兼容接口',exact:true}).click();
  assert.equal(await page.locator('#remember-key').isChecked(),true);
  await page.locator('#model-name').fill('fixture-model');
  await page.locator('#base-url').fill(modelBase);
  await page.locator('#api-key').fill(fixtureKey);
  await page.locator('#remember-key').check();
  await page.getByRole('button',{name:'使用此模型'}).click();
  await page.waitForFunction(()=>!document.getElementById('model-dialog').open);
  assert.match(await page.locator('#current-model-detail').textContent(),/已记住/);
  assert.equal((await fs.readFile(path.join(data,'key-store.json'),'utf8')).includes(fixtureKey),false);
  assert.equal((await fs.readFile(path.join(data,'settings.json'),'utf8')).includes(fixtureKey),false);
  await page.reload();
  await page.waitForFunction(()=>document.getElementById('current-model-detail').textContent.includes('已记住'));
  await page.getByRole('button',{name:'切换模型'}).click();
  assert.equal(await page.locator('#api-key').inputValue(),'');
  assert.equal(await page.locator('#remember-key').isChecked(),true);
  assert.equal(await page.locator('#api-key').getAttribute('required'),null);
  await page.locator('#base-url').fill('http://127.0.0.1:9/v1');
  assert.notEqual(await page.locator('#api-key').getAttribute('required'),null);
  await page.locator('#base-url').fill(modelBase);
  await page.locator('#test-model').click();
  await page.waitForFunction(()=>document.getElementById('test-result').textContent.includes('模型返回：'));
  assert.equal(seen,1);
  await page.locator('#model-dialog .close-dialog').click();
  await stop(base);
  base=await start();
  await page.goto(base);
  await page.waitForFunction(()=>document.getElementById('current-model-detail').textContent.includes('已记住'));
  const publicSettings=await(await fetch(base+'/api/settings')).text();
  assert.equal(publicSettings.includes(fixtureKey),false);
  assert.equal(publicSettings.includes('"api_key"'),false);
  await page.getByRole('button',{name:'切换模型'}).click();
  await page.locator('#test-model').click();
  await page.waitForFunction(()=>document.getElementById('test-result').textContent.includes('模型返回：'));
  assert.equal(seen,2);
  await page.screenshot({path:path.join(testsRoot,'remember-key.png'),fullPage:true});
  await page.locator('#remember-key').uncheck();
  await page.getByRole('button',{name:'使用此模型'}).click();
  await page.waitForFunction(()=>!document.getElementById('model-dialog').open);
  assert.equal(JSON.parse(await(await fetch(base+'/api/settings')).text()).has_saved_key,false);
  await page.reload();
  await page.waitForFunction(()=>document.getElementById('engine-status').textContent==='排版引擎就绪');
  await page.getByRole('button',{name:'切换模型'}).click();
  assert.equal(await page.locator('#remember-key').isChecked(),false);
  await assert.rejects(fs.access(path.join(data,'key-store.json')));
  assert.deepEqual(errors,[]);
  await stop(base);
  child=null;
  console.log('PASS: optional remembered key, encrypted file only, no plaintext settings response, page reload, process restart, authenticated model test using stored key, endpoint isolation and forgetting key.');
}finally{
  if(browser)await browser.close();
  if(child&&child.exitCode===null)child.kill();
  await new Promise(resolve=>modelServer.close(resolve));
  const target=path.resolve(data);
  if(target.startsWith(path.resolve(testsRoot)+path.sep))await fs.rm(target,{recursive:true,force:true});
}
