'use strict';
// Run only from browser_check.py with the isolated, reject-once backend.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base='http://127.0.0.1:'+process.argv[2];
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-gpu','--disable-background-networking']});
  try{
    const page=await browser.newPage({viewport:{width:1280,height:920}});
    page.setDefaultTimeout(20000);
    const writes=[],errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.protocol.startsWith('http') && url.origin!==base) return route.abort();
      if(['/generate','/enqueue','/task'].includes(url.pathname)){
        writes.push([url.pathname,req.postDataJSON()]);
      }
      return route.continue();
    });
    await page.goto(base);
    await page.waitForSelector('#run:enabled');
    assert.equal(await page.locator('.taskRow').count(),0);
    await page.click('#pauseTasks');
    await page.waitForSelector('#pauseTasks[data-paused=true]');
    await page.click('#run');
    const row=page.locator('.taskRow');
    await page.waitForSelector('.taskRow[data-state=queued]');
    const ticket=await row.getAttribute('data-ticket');
    await page.reload();
    await page.waitForSelector('#pauseTasks[data-paused=true]');
    assert.equal(await row.getAttribute('data-ticket'),ticket);
    await page.click('#pauseTasks');
    await page.click('[data-action=retry]');
    await page.locator('#taskDialog').getByText('取消').click();
    assert.equal(writes.length,3);
    await page.click('[data-action=retry]');
    await page.click('#taskConfirm');
    await page.waitForSelector('.taskRow[data-state=done]');
    assert.notEqual(await row.getAttribute('data-ticket'),ticket);
    await page.waitForSelector('#run:enabled');
    await page.click('#run');
    await page.locator('.taskRow[data-state=done]').nth(1).waitFor();
    assert.deepEqual(writes.map(([path,data])=>data.action||path),['pause','/enqueue','resume','retry','/generate']);
    assert.equal(writes[1][1].count,1);
    assert.equal(writes[3][1].confirm,true);
    assert.equal(writes[4][1].quick,false);
    assert.deepEqual(errors,[]);
    console.log('Queue Chrome OK: pause, reload, resume, failure, cancel retry, confirm retry, ordinary single');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
