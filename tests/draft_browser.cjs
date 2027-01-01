'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base='http://127.0.0.1:'+process.argv[2];
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-gpu','--disable-background-networking']});
  try{
    const page=await browser.newPage({viewport:{width:375,height:860}});
    page.setDefaultTimeout(12000);
    const errors=[],posts=[];
    let saved=0;
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.protocol.startsWith('http') && url.origin!==base)return route.abort();
      if(url.pathname==='/edit/models')return route.fulfill({json:{models:[{name:'SDXL.safetensors',kind:'base'}]}});
      if(url.pathname==='/edit/draft')saved++;
      if(url.pathname==='/edit/enqueue')posts.push(req.postDataBuffer());
      return route.continue();
    });
    await page.goto(base+'/#edit');
    const f=page.frameLocator('#studio iframe'),el=id=>f.locator('#'+id);
    const click=id=>el(id).click();
    const waitSaved=()=>el('draftStatus').getByText(/草稿已保存/).waitFor();
    const load=async()=>{
      await f.locator('#model option').first().waitFor({state:'attached'});
      await el('file').setInputFiles(process.argv[3]);
      await f.locator('#run:enabled').waitFor();
    };
    await load();
    await f.locator('[data-mode=paint]').click();
    await el('positive').fill('private draft 🌙');
    await el('seed').fill('12345');
    await el('count').selectOption('2');
    await f.locator('[data-tool=rect]').click();
    await el('canvas').scrollIntoViewIfNeeded();
    const r=await el('canvas').boundingBox(),x=r.x+r.width/2,y=r.y+r.height/2;
    await page.mouse.move(x-40,y-35);await page.mouse.down();
    await page.mouse.move(x+40,y+35);await page.mouse.up();
    await click('saveEdit');await waitSaved();
    await page.reload();
    await click('recoverEdit');
    await f.locator('#run:enabled').waitFor().catch(async err=>{
      console.error(await el('resumeInfo').textContent(),await el('message').textContent(),
                    await el('model').inputValue(),errors);throw err;
    });
    assert.equal(await el('positive').inputValue(),'private draft 🌙');
    assert.equal(await el('seed').inputValue(),'12345');
    assert.equal(await el('count').inputValue(),'2');
    for(const selector of ['[data-mode=paint]','[data-tool=rect]'])
      assert.equal(await f.locator(selector).getAttribute('aria-pressed'),'true');
    assert.equal(posts.length,0);
    await click('run');
    await el('cancel').waitFor();
    assert.equal(posts.length,1);
    const body=posts[0],n=body.readUInt32BE(),meta=JSON.parse(body.subarray(4,n+4));
    assert.equal(meta.p.mode,'paint');
    assert.equal(meta.count,2);
    assert.equal(meta.p.seed,12345);
    assert.ok(body.length>n+4+meta.size);
    await page.reload();await click('recoverEdit');
    await el('cancel').waitFor();
    await click('cancel');
    await f.locator('#run:enabled').waitFor();
    await waitSaved();
    assert.equal(posts.length,1);
    await page.reload();await click('discardEdit');
    await el('empty').waitFor();await page.reload();
    await load();await waitSaved();
    await f.locator('.brand').click();
    await page.click('#privacy');await page.click('#apply');
    await page.waitForSelector('#studio iframe',{state:'detached'});
    const before=saved;
    await page.click('#editTab');await load();
    await el('positive').fill('private mode');
    await el('draftStatus').getByText(/隐私模式/).waitFor();
    await page.reload();
    await el('draftStatus').getByText(/隐私模式/).waitFor();
    assert.equal(await el('positive').inputValue(),'');
    assert.equal(saved,before);
    assert.equal(posts.length,1);
    assert.deepEqual(errors,[]);
    console.log('Chrome draft OK: refresh, mask, mode, parameters, pending batch, no replay, discard and privacy');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
