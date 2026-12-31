'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base='http://127.0.0.1:'+process.argv[2];

(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-gpu','--disable-background-networking']});
  try{
    const page=await browser.newPage({viewport:{width:1350,height:960},locale:'zh-CN'});
    page.setDefaultTimeout(13000);
    const errors=[], sent=[];
    page.on('pageerror',e=>{console.error(e.message); errors.push(e.message);});
    await page.route('**/*',route=>{
      const url=new URL(route.request().url());
      if(url.protocol.startsWith('http') && url.origin!==base) return route.abort();
      if(['/generate','/enqueue'].includes(url.pathname)) sent.push(route.request().postDataJSON());
      return route.continue();
    });
    const el=id=>page.locator('#'+id);
    const click=id=>el(id).click(), fill=(id,v)=>el(id).fill(v), value=id=>el(id).inputValue();
    const fit=async()=>{
      const overflow=await page.evaluate(()=>[document.documentElement,document.querySelector('#editor')]
        .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.id,e.scrollWidth,e.clientWidth]));
      assert.deepEqual(overflow,[]);
    };
    await page.goto(base);
    await page.waitForSelector('#enqueue:enabled');
    assert.equal(await value('batchCount'),'1');
    await el('batchCount').selectOption('8');
    await click('enqueue');
    await el('taskDialog').getByText('取消').click();
    assert.equal(sent.length,0);
    await click('translate');
    await fill('pos','solo, 18 Girls of age');
    await page.locator('#negative summary').click();
    await fill('neg','Animation style');
    await page.locator('#params summary').click();
    await click('auto');
    await fill('seed','20261231');
    await fill('cfg','9');
    for(const item of ['年龄','CFG']) assert.ok((await el('promptIssues').innerText()).includes(item));
    await click('compare');
    await click('quick');
    assert.ok(await el('enqueue').isDisabled());
    assert.ok(await el('seed').isDisabled());
    async function draw(n){
      await click('run');
      await page.waitForFunction(k=>document.querySelector('#count').textContent.startsWith(k+' /'),n);
      await page.waitForSelector('#run:enabled');
      assert.equal(sent.length,n);
      assert.equal(sent[n-1].quick,true);
    }
    await draw(1);
    const original='只有一个人，18岁少女，蓝色外套，湖边，半身，柔光，写实';
    await fill('pos',original);
    await click('optimize');
    await click('loadSample');
    assert.equal(await value('pos'),original);
    assert.equal(await value('cfg'),'9');
    await fill('tag-look','short black hair, blue jacket, glasses');
    await click('compile');
    await click('addNegative');
    assert.match(await value('afterPos'),/glasses/);
    for(const width of [320,375,768,1350]){
      await page.setViewportSize({width,height:960});
      await fit();
      if(process.env.FIREFLY_SCREENSHOTS) await page.screenshot({path:'outputs/editor-'+width+'.png'});
    }
    await click('applyPrompt');
    assert.equal(await value('pos'),original);
    assert.match(await value('positiveEn'),/glasses/);
    await click('undoPrompt');
    assert.equal(await el('translate').isChecked(),false);
    await click('undoPrompt');
    await draw(2);
    assert.equal(await value('cfg'),'9');
    await page.reload();
    await page.waitForSelector('#enqueue:enabled');
    assert.equal(await value('steps'),'28');
    assert.equal(await value('size'),'0');
    assert.equal(await value('seed'),'20261231');
    assert.match(await value('positiveEn'),/glasses/);
    await click('useSettings');
    assert.equal(await value('cfg'),'5');
    assert.equal(await value('steps'),'26');
    assert.equal(await value('width'),'832');
    await page.setViewportSize({width:320,height:800});
    await fit();
    await page.locator('#history button').first().click(); await click('reuse');
    assert.equal(await value('steps'),'16');
    assert.equal(await value('seed'),'20261231');
    // A lost enqueue acknowledgement must reconcile against /tasks without a second write.
    await page.setViewportSize({width:1350,height:960});
    await click('pauseTasks');
    await page.waitForSelector('#pauseTasks[data-paused=true]');
    await el('batchCount').selectOption('3');
    for(const id of ['run','enqueue']) assert.match(await el(id).innerText(),/3 张/);
    await click('run');
    await el('taskDialog').getByText('取消').click();
    assert.equal(sent.length,2);
    await page.route('**/enqueue',async route=>{
      sent.push(route.request().postDataJSON());
      assert.equal((await route.fetch()).status(),200);
      await route.abort();
    },{times:1});
    await el('run').dblclick();
    await click('taskConfirm');
    await page.waitForSelector('#message[open]');
    await el('message').locator('.close').first().click();
    await page.waitForSelector('#taskList [data-state=queued]:nth-of-type(3)');
    assert.match(await el('batchResult').innerText(),/已核对/);
    assert.equal(sent.length,3);
    assert.equal(sent[2].count,3);
    assert.equal(sent[2].confirm,true);
    assert.equal(await page.locator('[data-state=queued]').count(),3);
    for(let i=0;i<3;i++){
      await page.locator('[data-action=remove]').first().click();
      await click('taskConfirm');
      await page.waitForFunction(n=>document.querySelectorAll('[data-state=queued]').length===n,2-i);
    }
    await click('pauseTasks');
    await page.waitForSelector('#pauseTasks[data-paused=false]');
    const previewRequests=[];
    page.on('request',req=>{
      if(req.url()===base+'/workshop/preview') previewRequests.push(req);
    });
    await click('imageTab');
    await el('processing').waitFor({state:'visible'});
    await page.locator('[data-mode=crop]').click();
    await click('go');
    await page.locator('a#download').waitFor({state:'visible'});
    assert.match(await page.locator('a#download').getAttribute('href'),/workshop\/download/);
    assert.ok(await page.locator('a#download').evaluate(e=>getComputedStyle(e).backgroundImage.includes('gradient')));
    await page.locator('a#download').focus();
    assert.ok(await page.locator('a#download').evaluate(e=>e.matches(':focus')));
    assert.equal(previewRequests.length,0); // The built-in sample must not take the processing lock.
    const workshop=el('processing');
    const importWork=async mode=>{
      await workshop.locator('[data-mode='+mode+']').click();
      await click('fromGallery');
      const card=workshop.locator('#works button').first();
      await card.click();
      assert.equal(await card.getAttribute('aria-pressed'),'true');
      await click('importWorks');
      await workshop.locator('#go:enabled').waitFor();
      if(mode!=='batch') assert.match(await workshop.locator('#name').innerText(),/png$/);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    };
    const exportWork=async name=>{
      await click('go');
      const ready=page.waitForEvent('download');
      await workshop.locator('a#download').click();
      await (await ready).saveAs(require('node:path').join(process.env.TEMP,name));
    };
    await importWork('grid');
    await exportWork('grid.zip');
    await importWork('crop');
    await exportWork('crop.png');
    await importWork('batch');
    await workshop.locator('#resize').selectOption('width');
    await workshop.locator('#size').fill('144');
    await exportWork('small.zip');
    await importWork('batch');
    assert.equal(await workshop.locator('#queue .item').count(),2);
    await workshop.locator('#resize').selectOption('keep');
    await workshop.locator('#format').selectOption('WEBP');
    await exportWork('batch.zip');
    await click('drawTab');
    assert.deepEqual(errors,[]);
    console.log('Chrome OK: 320/375/768/1350, edit, undo, redo, two manual previews, reload, reuse, tabs');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
