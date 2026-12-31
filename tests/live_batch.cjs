'use strict';
// Opt-in only. Use a fresh, empty panel on a loopback ComfyUI with no pending tasks.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const crypto=require('node:crypto');
const path=require('node:path');
const [port,output,flag]=process.argv.slice(2);
assert.match(port,/^\d{1,5}$/);
assert.equal(flag,'--submit-three');
const base='http://127.0.0.1:'+port;
async function read(url){
  const r=await fetch(url,{redirect:'error',signal:AbortSignal.timeout(10000)});
  assert.ok(r.ok);
  return r.json();
}
(async()=>{
  const instance=await read(base+'/instance');
  assert.equal(instance.version,'1.3.1');
  const service='http://127.0.0.1:'+instance.comfy;
  fs.mkdirSync(output);
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-gpu','--disable-background-networking']});
  try{
    const page=await browser.newPage({viewport:{width:1380,height:970},locale:'zh-CN'});
    const posts=[],errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.protocol.startsWith('http') && url.origin!==base) return route.abort();
      if(['/generate','/enqueue','/edit/enqueue'].includes(url.pathname)){
        if(url.pathname!=='/enqueue' || posts.length) {errors.push('unexpected submission');return route.abort();}
        const body=req.postDataJSON();
        if(body.count!==3 || !body.confirm) {errors.push('invalid batch');return route.abort();}
        posts.push(body);
      }
      return route.continue();
    });
    await page.goto(base);
    await page.waitForSelector('#run:enabled');
    assert.equal(await page.locator('.taskRow').count(),0);
    assert.equal(await page.getAttribute('#pauseTasks','data-paused'),'false');
    await page.selectOption('#checkpoint','Illustrious-XL-v1.0.safetensors');
    await page.fill('#pos','masterpiece, best quality, illustration, landscape, a small cabin by an alpine lake, pine trees, fireflies, glowing windows, blue twilight, distant snowy mountains, no humans');
    await page.selectOption('#ratio','square');
    await page.selectOption('#size','1');
    await page.click('#params summary');
    await page.fill('#steps','18');
    await page.uncheck('#auto');
    await page.fill('#seed','131010');
    await page.selectOption('#batchCount','3');
    assert.match(await page.innerText('#run'),/3 张/);
    await page.click('#run');
    await page.waitForSelector('#taskDialog[open]');
    assert.equal(posts.length,0);
    const queue=await read(service+'/queue');
    assert.deepEqual([queue.queue_running.length,queue.queue_pending.length],[0,0]);
    const result=page.waitForResponse(base+'/enqueue');
    await page.click('#taskConfirm');
    const initial=await (await result).json();
    const rows=initial.rows.filter(r=>r.batch===posts[0].request_id);
    assert.equal(rows.length,3);
    console.log('queued',rows.map(r=>r.p.seed));
    await page.click('#editTab');
    await page.frameLocator('#studio iframe').locator('a[href="/#taskQueue"]').click();
    assert.equal(await page.inputValue('#batchCount'),'3');
    assert.equal(await page.inputValue('#seed'),'131010');
    assert.equal(page.context().pages().length,1);
    await page.waitForFunction(()=>document.querySelectorAll('.taskRow:is([data-state=done],[data-state=failed],[data-state=uncertain])').length===3,null,{timeout:420000});
    assert.equal(await page.locator('.taskRow[data-state=done]').count(),3);
    await page.locator('#artCards .artTile').nth(2).waitFor();
    const works=[];
    for(const row of rows){
      const tile=page.locator('#artCards [data-ticket="'+row.ticket+'"]');
      const ready=page.waitForResponse(base+'/image/'+row.ticket);
      await tile.locator('.artShow').click();
      const bytes=await (await ready).body();
      await page.waitForSelector('#artImage:visible');
      assert.equal(bytes.subarray(1,4).toString(),'PNG');
      assert.deepEqual([bytes.readUInt32BE(16),bytes.readUInt32BE(20)],[768,768]);
      const file=await page.innerText('#artFile');
      const sha256=crypto.createHash('sha256').update(bytes).digest('hex');
      const seed=row.p.seed;
      fs.writeFileSync(path.join(output,seed+'.png'),bytes,{flag:'wx'});
      works.push({file,ticket:row.ticket,seed,sha256});
      await page.click('#artClose');
    }
    assert.equal(new Set(works.map(w=>w.file)).size,3);
    assert.equal(new Set(works.map(w=>w.sha256)).size,3);
    assert.deepEqual(works.map(w=>w.seed),[131010,131011,131012]);
    assert.equal(posts.length,1);
    assert.deepEqual(errors,[]);
    fs.writeFileSync(path.join(output,'batch.json'),JSON.stringify({posts,works},null,2),{flag:'wx'});
    console.log(works);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
