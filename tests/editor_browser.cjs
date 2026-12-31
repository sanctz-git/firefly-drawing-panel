'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base='http://127.0.0.1:'+process.argv[2];
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--disable-gpu','--disable-background-networking']});
  try{
    const page=await browser.newPage({viewport:{width:1350,height:940},locale:'zh-CN',deviceScaleFactor:2});
    page.setDefaultTimeout(9000);
    const errors=[],posts=[];
    let done=false, example;
    page.on('pageerror',e=>{console.error(e);errors.push(e.message);});
    page.on('console',m=>{if(m.type()==='error') console.error(m.text());});
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.protocol.startsWith('http') && url.origin!==base) return route.abort();
      if(url.pathname==='/edit/models')return route.fulfill({json:{models:[{name:'SDXL.safetensors',kind:'base'}]}});
      if(url.pathname==='/edit/enqueue'){
        const raw=req.postDataBuffer(),n=raw.readUInt32BE();
        const m=JSON.parse(raw.subarray(4,4+n));
        posts.push({m,mask:raw.subarray(4+n+m.size)});
        if(done)return route.fulfill({json:{rows:[{batch:m.request_id,ticket:'b'.repeat(32),p:m.p,state:'done',index:1}]}});
      }
      if(done && url.pathname==='/image/'+'b'.repeat(32))return route.fulfill({body:example,contentType:'image/png'});
      return route.continue();
    });
    await page.goto(base+'/editor.html');
    await page.waitForSelector('#studio iframe');
    const editor=await (await page.locator('#studio iframe').elementHandle()).contentFrame();
    const click=id=>editor.locator('#'+id).click();
    await editor.waitForSelector('#model option',{state:'attached'});
    await click('gallery');
    await editor.locator('#cards button').first().click();
    await editor.waitForSelector('#run:enabled');
    await editor.setInputFiles('#file',process.argv[3]);
    await editor.waitForFunction(()=>document.querySelector('#size').textContent.startsWith('768 × 640'));
    const canvas=editor.locator('#canvas');
    const shot=async width=>{
      await page.setViewportSize({width,height:940});
      await editor.waitForTimeout(160);
      assert.deepEqual(await editor.evaluate(()=>[document.documentElement,...document.querySelectorAll('main,aside,fieldset,.options,.film,header')]
        .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>[e.tagName,e.scrollWidth,e.clientWidth])),[]);
      if(process.env.FIREFLY_SCREENSHOTS)await page.screenshot({path:'outputs/ai-'+width+'.png',scale:'css',fullPage:true});
    };
    await click('zoom');await click('plus');
    const rect=await canvas.boundingBox(),cx=rect.x+rect.width/2,cy=rect.y+rect.height/2;
    const path=async points=>{
      await page.mouse.move(...points[0]);await page.mouse.down();
      for(const point of points.slice(1))await page.mouse.move(...point,{steps:4});
      await page.mouse.up();
    };
    await page.keyboard.down('Space');await path([[cx,cy],[cx+50,cy-25]]);await page.keyboard.up('Space');
    await editor.locator('[data-tool=rect]').click();
    await path([[cx-50,cy-125],[cx+150,cy+75]]);
    await click('undo');await click('redo');await click('invert');await click('invert');
    await editor.selectOption('#count','2');
    await click('run');
    await editor.waitForSelector('#cancel:visible');
    assert.equal(posts.length,1);
    assert.equal(posts[0].m.count,2);
    assert.deepEqual(await editor.evaluate(async raw=>{
      const image=await createImageBitmap(new Blob([Uint8Array.from(atob(raw),c=>c.charCodeAt(0))]));
      const c=document.createElement('canvas');c.width=image.width;c.height=image.height;
      const ctx=c.getContext('2d');ctx.drawImage(image,0,0);
      return [[302,320],[306,320],[384,320],[462,320],[466,320],[384,238],[384,242],[384,402]].map(([x,y])=>ctx.getImageData(x,y,1,1).data[0]);
    },posts[0].mask.toString('base64')),[0,255,255,255,0,0,255,0]);
    await click('cancel');
    await editor.waitForSelector('#run:enabled');
    await click('clear');
    await editor.locator('[data-tool=brush]').click();
    await path([[cx,cy],[cx+60,cy+10]]);
    await editor.locator('[data-tool=erase]').click();
    await path([[cx,cy],[cx+25,cy+5]]);
    example=posts[0].mask;
    done=true;
    await click('run');
    await editor.waitForSelector('#accept:enabled');
    async function maskPixels(post,points){
      return editor.evaluate(async ([raw,points])=>{
        const img=await createImageBitmap(new Blob([Uint8Array.from(atob(raw),c=>c.charCodeAt(0))]));
        const c=document.createElement('canvas');c.width=img.width;c.height=img.height;
        const ctx=c.getContext('2d');ctx.drawImage(img,0,0);
        return points.map(([x,y])=>ctx.getImageData(x,y,1,1).data[0]);
      },[post.mask.toString('base64'),points]);
    }
    assert.deepEqual(await maskPixels(posts.at(-1),[[344,340],[393,348],[440,348]]),[0,255,0]);
    await click('base');
    await click('undo');await click('clear');
    await editor.locator('[data-tool=lasso]').click();
    await path([[cx-165,cy-240],[cx-48,cy-188],[cx+8,cy-68],[cx-115,cy-12],[cx-216,cy-94]]);
    await editor.fill('#positive','a red hot air balloon in the sky');
    await click('optimize');await click('restore');
    assert.equal(await editor.locator('#count').inputValue(),'1');
    await click('run');
    await editor.waitForSelector('#accept:enabled');
    const lasso=posts.at(-1);
    assert.deepEqual(await maskPixels(lasso,[[264,260],[400,320]]),[255,0]);
    assert.match(await editor.innerText('#lockReason'),/对比候选图.*锁定/);
    assert.equal(await editor.locator('[data-tool]:disabled').count(),4);
    await editor.locator('a[href="/#taskQueue"]').click();
    await page.waitForSelector('#taskQueue:visible');
    await page.fill('#pos','preserve this draft');
    await page.selectOption('#batchCount','3');
    await page.click('#editTab');
    await editor.waitForSelector('#accept:enabled');
    assert.equal(await editor.inputValue('#positive'),'a red hot air balloon in the sky');
    await editor.locator('.brand').click();
    assert.equal(await page.inputValue('#pos'),'preserve this draft');
    assert.equal(await page.inputValue('#batchCount'),'3');
    await page.click('#editTab');
    assert.equal(page.context().pages().length,1);
    await page.keyboard.press('b');
    await click('base');
    assert.equal(await editor.locator('[data-tool=lasso]').getAttribute('aria-pressed'),'true');
    assert.equal(await editor.locator('[data-tool]:disabled').count(),0);
    await click('undo');await click('redo');
    await click('run');
    await editor.waitForSelector('#accept:enabled');
    assert.ok(lasso.mask.equals(posts.at(-1).mask));
    await click('accept');
    await click('run');
    await editor.waitForSelector('#accept:enabled');
    assert.ok(lasso.mask.equals(posts.at(-1).mask));
    await click('base');
    await click('fit');
    for(const width of [1350,768,375,320])await shot(width);
    await editor.locator('[data-mode=expand]').click();
    await shot(320);
    await editor.locator('[data-mode=style]').click();
    example=posts[0].mask;
    done=true;
    await click('run');
    await editor.waitForSelector('#accept:enabled');
    await editor.locator('#compare').press('End');
    await click('accept');await click('reset');
    assert.deepEqual(errors,[]);
    console.log('AI Chrome OK: gallery, import, 2× DPR, pan, zoom, exact mask, undo, redo, cancel, comparison, accept, restore, narrow screens');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
