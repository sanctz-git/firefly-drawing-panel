'use strict';
(() => {
  if(window===top){
    const ticket=location.hash.slice(1);
    location.replace('/#edit'+(/^[a-f0-9]{32}$/.test(ticket)?'-'+ticket:''));
    return;
  }
  for(const link of document.querySelectorAll('a[href]')){
    link.onclick=e=>{e.preventDefault();parent.leaveStudio(link.hash);};
  }
  const $=id=>document.getElementById(id);
  const all=selector=>[...document.querySelectorAll(selector)];
  const integer=id=>$(id).valueAsNumber;
  const modes=all('[data-mode]'), intents=all('[data-intent]');
  const edgeIds=['left','top','right','bottom'];
  const notice=(text,error=false)=>{$('message').textContent=text;$('message').classList.toggle('error',error);};
  const desk=createDesk($,()=>{notice('选区已更新，粉色区域将被重绘。');scheduleDraft(true);});
  let revision, original, base, result, batch, busy=false, previous, page=1, loading=0;
  let mode='fill',intent='add',choices=[], translates=false;
  const local=()=>mode==='fill'||mode==='paint';
  const padding=()=>mode==='expand'?edgeIds.map(id=>integer(id)):[0,0,0,0];
  const selected=()=>choices.find(c=>c.name===$('model').value);
  const random=()=>{$('seed').value=crypto.getRandomValues(new Uint32Array(1))[0];};
  async function request(path,body={},timeout=40000){
    const binary=body instanceof Blob;
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),timeout);
    try{
      const res=await fetch('/'+path,{signal:controller.signal,redirect:'error',
        ...(body===null?{}:{method:'POST',headers:{'X-Firefly':'1','Content-Type':binary?'application/octet-stream':'application/json'},
          body:binary?body:JSON.stringify(body)})});
      if(!res.ok){
        const err=Error((await res.json()).error||'请求被拒绝。');
        err.status=res.status;
        if(res.status===409) invalidate();
        throw err;
      }
      return await (res.headers.get('Content-Type').startsWith('application/json')?res.json():res.blob());
    }finally{clearTimeout(timer);}
  }
  function invalidate(){
    revision=null;
    parent.conflict({status:409});
  }
  function controls(){
    const model=selected(), blocked=busy||!!batch||!revision||$('resumeEdit').open;
    $('saveEdit').hidden=$('dropEdit').hidden=!draftEnabled||!base;
    $('saveEdit').disabled=$('dropEdit').disabled=blocked;
    desk.lock(blocked);
    $('settings').disabled=blocked||!!result;
    $('file').disabled=$('gallery').disabled=$('pick').disabled=blocked;
    $('reset').disabled=!original||blocked;
    $('save').disabled=!base;
    $('accept').disabled=!result||blocked;
    $('base').disabled=!base;
    $('lockReason').hidden=!result && !(base && blocked);
    $('lockReason').textContent=result?
      '正在对比候选图，蒙版工具已锁定。'+(blocked?'请等本批结束后继续编辑。':
        '点「当前底图」保留原选区，或「接受并继续编辑」换用候选图。'):
      batch?'本批尚未结束，蒙版工具暂时锁定。':'正在处理，请稍候。';
    $('run').disabled=!base||blocked||!!result||!model?.kind||(mode==='style'&&model.kind==='inpaint');
    $('run').textContent=batch?'生成中…':'生成 '+$('count').value+' 张';
    $('cancel').hidden=!batch;
    $('restore').disabled=!previous;
    $('translate').disabled=!translates;
    $('capability').textContent=model?.error||(!model?'未检测到可用模型，请检查 ComfyUI。':
      model.kind==='inpaint'?(mode==='style'?'图生图需选择普通底模。':'9 通道 · 专用 Inpaint 条件编码'):
      '4 通道 · 普通底模。小物体可能偏移，补背景和扩图可能有接缝。');
  }
  function layout(){
    const edges=padding();
    if(edges.some(n=>!Number.isInteger(n)||n<0||n>1024)) return notice('每边请输入 0–1024 的整数。',true);
    desk.layout(local(),edges);
    if(base && mode==='expand'){
      const w=base.image.width+edges[0]+edges[2], h=base.image.height+edges[1]+edges[3];
      if(w>2048||h>2048||w*h>3145728) return notice('扩图后超出画布限制。',true);
      notice('将只填充新增的 '+w+' × '+h+' 画布外缘。');
    }
  }
  function modeUI(){
    modes.forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===mode));
    intents.forEach(b=>b.setAttribute('aria-pressed',b.dataset.intent===intent));
    $('styleLine').hidden=mode!=='style';
    $('featherLine').hidden=mode==='style';
    $('intent').hidden=mode!=='fill';$('edges').hidden=mode!=='expand';
    const remove=mode==='fill'&&intent==='remove';
    $('promptLabel').textContent=remove?'要移除的物体（可留空）':'画面描述';
    $('guide').textContent=({
      style:'保持原始比例和输出尺寸。强度越高，构图变化越大。',
      paint:'用画笔或选区标出要重绘的部分。羽化范围外逐像素保留。',
      expand:'粉色区域由四边距离自动选中。羽化仅作用于新增边缘。',
      fill:remove?'圈住要移除的物体。名称会加入反向词，模型尝试补齐背景。':
        intent==='add'?'圈出位置，描述新增物体。留空时尝试延续周围背景。':'圈住原物体，描述替代内容。留空时尝试补齐背景。'
    })[mode];
    $('hint').textContent=local()?'滚轮缩放 · 空格平移 · 粉色为选区，羽化在输出时生效':'滚轮缩放 · 拖动画布平移 · 左右对比可在生成后使用';
    $('strength').textContent=(integer('denoise')/100).toFixed(2);
    $('radius').textContent=integer('feather')+' px';
    layout();controls();
  }
  modes.forEach(b=>b.onclick=()=>{
    mode=b.dataset.mode;$('denoise').value=({style:48,paint:65,fill:90,expand:82})[mode];modeUI();
  });
  intents.forEach(b=>b.onclick=()=>{intent=b.dataset.intent;modeUI();});
  edgeIds.forEach(id=>$(id).oninput=layout);
  $('denoise').oninput=()=>$('strength').textContent=(integer('denoise')/100).toFixed(2);
  $('feather').oninput=()=>$('radius').textContent=integer('feather')+' px';
  $('model').onchange=$('count').onchange=controls;$('dice').onclick=random;

  async function detect(){
    $('detect').disabled=true;
    try{
      const current=$('model').value;
      choices=(await request('edit/models')).models;
      $('model').replaceChildren(...choices.map(c=>{
        const option=new Option(c.name,c.name);option.disabled=!c.kind;return option;
      }));
      $('model').value=desiredModel||choices.find(c=>c.kind && c.name===current)?.name||choices.find(c=>c.kind)?.name||'';
      desiredModel='';
      notice(choices.some(c=>c.kind)?'本机模型已就绪。':'没有可核实的 SDXL 模型。');
    }catch(err){choices=[];notice(err.message,true);}
    finally{$('detect').disabled=false;controls();}
  }
  $('detect').onclick=detect;
  function prompts(){return {positive:$('positive').value,negative:$('negative').value};}
  function setPrompts(p){$('positive').value=p.positive;$('negative').value=p.negative;}
  $('restore').onclick=()=>{setPrompts(previous);previous=null;controls();};
  async function improve(translate){
    const p=prompts();
    busy=true;controls();
    try{
      const draft=translate?await request('translate',p,60000):Optimizer.render(Optimizer.parse(p,$('model').value).fields);
      previous=p;setPrompts(draft);scheduleDraft();
      if(draft.negative!==p.negative) $('negative').parentElement.open=true;
      notice('已更新草稿，请核对正反向提示词，可点「还原」。');
    }catch(err){notice(err.message,true);}
    finally{busy=false;controls();}
  }
  $('optimize').onclick=()=>improve(false);$('translate').onclick=()=>improve(true);
  async function decode(blob){
    const image=await createImageBitmap(blob);
    return {blob,image};
  }
  function preview(item){
    result=item;desk.preview(item?.image);
    $('base').setAttribute('aria-pressed',!item);
    [...$('candidates').children].forEach(b=>b.setAttribute('aria-pressed',b.entry===item));
    controls();
    if(item) $('hint').textContent='拖动滑杆对比底图和候选图，平移和缩放仍可使用。';
    else modeUI();
  }
  function load(item){
    base=item;
    $('candidates').replaceChildren();
    desk.load(item.image);preview(null);scheduleDraft(true);
  }
  async function openFile(file){
    if(!file||busy||batch||!revision||$('resumeEdit').open) return;
    if(file.size>16*1024*1024) return notice('文件超过 16 MiB。',true);
    busy=true;controls();notice('正在读取图片…');
    try{
      const blob=await request('edit/source',file);
      original=await decode(blob);
      load(original);notice('原图已保留，编辑只生成新文件。');
    }catch(err){notice(err.message,true);}
    finally{busy=false;controls();}
  }
  $('file').onchange=e=>{openFile(e.target.files[0]);e.target.value='';};
  $('choose').onclick=$('pick').onclick=()=>$('file').click();
  document.ondragover=e=>{e.preventDefault();$('stage').classList.add('over');};
  document.ondragleave=()=>$('stage').classList.remove('over');
  document.ondrop=e=>{e.preventDefault();$('stage').classList.remove('over');openFile(e.dataTransfer.files[0]);};
  $('reset').onclick=()=>{load(original);notice('已恢复导入时的原始图。');};
  $('base').onclick=()=>{
    preview(null);
    if(!batch) notice(local()?'已返回当前底图，原选区和撤销记录已保留。':'已返回当前底图。');
  };
  $('accept').onclick=()=>{
    if(!result||busy||batch) return;
    if(result.image.width===base.image.width && result.image.height===base.image.height){
      base=result;
      $('candidates').replaceChildren();
      desk.replaceSource(base.image);preview(null);scheduleDraft(true);
      notice('已更换底图，沿用原选区。需要新选区时点「清空」。');
    }else{
      load(result);
      notice('已接受新尺寸底图，切换到局部重绘或生成填充可绘制蒙版。');
    }
  };
  $('save').onclick=()=>{
    const link=document.createElement('a');
    link.href=URL.createObjectURL((result||base).blob);link.download='Firefly-edit-'+Date.now()+'.png';
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000);
  };
  async function importTicket(ticket){
    if(!/^[a-f0-9]{32}$/.test(ticket) || busy || batch) return;
    busy=true;controls();
    try{
      const image=await request('image/'+ticket,null);
      busy=false;
      await openFile(image);
    }
    catch(err){notice(err.message,true);}
    finally{busy=false;controls();}
  }
  async function gallery(n){
    const seq=++loading;
    try{
      const data=await request('gallery',{revision,page:n,query:'',filter:'all',preset:''});
      if(seq!==loading) return;
      page=data.page;
      $('page').textContent=data.total?page+' / '+data.pages:'还没有作品';
      $('prev').disabled=page<=1;$('next').disabled=page>=data.pages;
      $('cards').replaceChildren(...data.items.map(row=>{
        const b=document.createElement('button'),img=new Image();
        img.src='/thumb/'+row.ticket;img.alt=row.file;
        b.append(img,row.p.width+' × '+row.p.height);
        b.onclick=()=>{$('library').close();importTicket(row.ticket);};
        return b;
      }));
      if(!$('library').open) $('library').showModal();
    }catch(err){notice(err.message,true);}
  }
  $('gallery').onclick=()=>gallery(1);$('prev').onclick=()=>gallery(page-1);$('next').onclick=()=>gallery(page+1);
  $('close').onclick=()=>$('library').close();

  async function candidate(row){
    const item=await decode(await request('image/'+row.ticket,null));
    const b=document.createElement('button');
    b.entry=item;b.textContent='候选 '+row.index;b.title='种子 '+row.p.seed;
    b.onclick=()=>preview(item);
    $('candidates').append(b);
    if($('candidates').children.length===1) preview(item);
  }
  function finish(text,error=false){batch=null;controls();notice(text,error);scheduleDraft();}
  async function follow(current,initial){
    let data=initial, seen=new Set(), missed=false;
    while(batch===current){
      try{
        data??=await request('tasks',{revision});
        const rows=data.rows.filter(row=>row.batch===current);
        for(const row of rows){
          if(row.state==='done'&&!seen.has(row.ticket)){
            try{await candidate(row);}catch{missed=true;}
            seen.add(row.ticket);
          }
        }
        const active=rows.find(row=>!['done','failed'].includes(row.state));
        const failure=rows.find(row=>row.state==='failed');
        if(!active && missed) return finish('有作品已完成但预览读取失败，请从画廊打开。',true);
        if(!active) return finish(failure?.error||(seen.size?'生成完成，点击候选比较或接受。':'本批已移除。'),!!failure);
        const stage=active.discard?'等待采样结束后丢弃':active.state==='queued'?
          (data.paused?'已暂停，请在任务队列中继续':'等待提交'):active.state==='uncertain'?'请在任务队列核对状态':'正在本机生成';
        notice((data.warning||stage)+' · '+active.index+' / '+active.count);
      }catch(err){notice('正在重新查询本批，未重复提交。'+err.message,true);}
      data=null;
      await new Promise(resolve=>setTimeout(resolve,1400));
    }
  }
  $('cancel').onclick=async()=>{
    $('cancel').disabled=true;
    try{
      const r=await request('edit/cancel',{revision,batch});
      notice(r.draining?'已取消后续候选，当前采样结束后丢弃。':'已移除等待中的候选。');
    }catch(err){notice(err.message,true);}
    finally{$('cancel').disabled=false;}
  };
  $('run').onclick=async()=>{
    if(batch||busy||!base||result||!revision) return;
    for(const el of $('settings').querySelectorAll('input[type=number]')){
      if(el.closest('[hidden]')) continue;
      if(!el.value||!el.reportValidity()) return notice('请输入有效的数值。',true);
    }
    busy=true;controls();
    let submitted=false;
    try{
      const p={...prompts(),mode:mode==='fill'?intent:mode,edges:padding(),checkpoint:$('model').value,
        cfg:integer('cfg'),steps:integer('steps'),denoise:integer('denoise')/100,seed:integer('seed'),
        feather:mode==='style'?0:integer('feather')};
      if(mode==='style'&&$('style').value) p.positive=[p.positive,$('style').value].filter(Boolean).join(', ');
      const mask=local()?await desk.exportMask():null;
      const request_id=crypto.randomUUID().replaceAll('-','');
      const meta=new TextEncoder().encode(JSON.stringify({revision,request_id,count:+$('count').value,p,size:base.blob.size}));
      const header=new DataView(new ArrayBuffer(4));header.setUint32(0,meta.length);
      const body=new Blob([header,meta,base.blob,...(mask?[mask]:[])]);
      batch=request_id;
      if(draftEnabled){
        scheduleDraft();
        if(!await flushDraft()) throw Error('草稿尚未同步，未提交。请保存草稿，或丢弃后再试。');
      }
      submitted=true;notice('正在提交…');
      const data=await request('edit/enqueue',body);
      $('candidates').replaceChildren();
      $('count').value='1';
      follow(batch,data);
    }catch(err){
      if(submitted && !err.status){
        notice('未确认提交结果，请先核对任务队列。正在查询，未重发。',true);
        follow(batch);
      }else finish(err.message,true);
    }finally{busy=false;controls();}
  };
  // Serialize changes. Only send the full source when the base changes.
  const draftFields=['model','style','positive','negative','seed','steps','cfg','count',
    'denoise','feather','brush',...edgeIds];
  let draftEnabled=false, draftVersion, draftTimer, dirty=false, maskDirty=false;
  let savedBase=null, saving=null, pendingImport=null, desiredModel='';
  function draftNote(text,error=false){
    $('draftStatus').textContent=text;
    $('draftStatus').classList.toggle('error',error);
  }
  function scheduleDraft(mask=false){
    if(!draftEnabled||!base||!revision||$('resumeEdit').open)return;
    dirty=true;maskDirty||=mask;
    draftNote('草稿待保存…');
    clearTimeout(draftTimer);
    draftTimer=setTimeout(flushDraft,mask?40:160);
  }
  async function saveChanges(){
    while(dirty && revision && draftEnabled){
      const item=base, includeSource=savedBase!==item, includeMask=maskDirty||includeSource;
      dirty=maskDirty=false;
      try{
        const settings=Object.fromEntries(draftFields.map(id=>[id,$(id).value]));
        Object.assign(settings,{mode,intent,tool:desk.tool()});
        const meta=new TextEncoder().encode(JSON.stringify({revision,version:draftVersion,settings,
          batch:batch||null,size:includeSource?item.blob.size:0}));
        const head=new DataView(new ArrayBuffer(4));head.setUint32(0,meta.length);
        const mask=includeMask?await desk.exportMask():null;
        const body=new Blob([head,meta,...(includeSource?[item.blob]:[]),...(mask?[mask]:[])]);
        const response=await request('edit/draft',body);
        draftVersion=response.version;savedBase=item;
      }catch(err){
        dirty=true;maskDirty||=includeMask;
        draftNote('保存失败 · '+err.message,true);
        return false;
      }
    }
    draftNote('草稿已保存 · 仅本次面板');
    return true;
  }
  function flushDraft(){
    clearTimeout(draftTimer);
    if(!saving && dirty) saving=saveChanges().finally(()=>{saving=null;});
    return saving||Promise.resolve(true);
  }
  $('settings').addEventListener('input',()=>scheduleDraft());
  $('settings').addEventListener('click',e=>{
    if(e.target.closest('[data-mode],[data-intent],#dice,#restore')) scheduleDraft();
  });
  $('brush').addEventListener('input',()=>scheduleDraft());
  $('tools').addEventListener('click',()=>scheduleDraft());
  $('saveEdit').onclick=()=>{scheduleDraft();flushDraft();};
  window.addEventListener('blur',flushDraft);
  window.addEventListener('beforeunload',e=>{
    if(draftEnabled&&(dirty||saving)){flushDraft();e.preventDefault();e.returnValue=true;}
  });
  $('resumeEdit').oncancel=e=>e.preventDefault();
  function resumeError(err){
    if($('resumeEdit').open)$('resumeInfo').textContent=err.message;
    else draftNote(err.message,true);
  }
  async function discard(){
    if(busy||batch||!revision)return;
    busy=true;controls();clearTimeout(draftTimer);
    try{
      if(saving)await saving;
      const data=await request('edit/discard',{revision,version:draftVersion});
      draftVersion=data.version;dirty=maskDirty=false;savedBase=null;
      $('resumeEdit').close();
      draftNote('草稿已丢弃');
      // An explicit discard removes all local image references, including undo history.
      if(base){location.reload();return;}
    }catch(err){resumeError(err);return;}
    finally{busy=false;controls();}
    if(pendingImport) await importTicket(pendingImport);
  }
  $('discardEdit').onclick=discard;
  $('dropEdit').onclick=()=>{if(confirm('丢弃本次底图、蒙版和编辑参数？已生成的作品保留。'))discard();};
  $('recoverEdit').onclick=async()=>{
    if(busy||!revision)return;
    busy=true;controls();
    try{
      const packet=await request('edit/restore',{revision,version:draftVersion});
      const start=4+new DataView(await packet.slice(0,4).arrayBuffer()).getUint32(0);
      const {size,settings,batch:prior}=JSON.parse(await packet.slice(4,start).text());
      const item=await decode(packet.slice(start,start+size,'image/png'));
      const mask=await createImageBitmap(packet.slice(start+size,packet.size,'image/png'));
      desiredModel=choices.length?'':settings.model;
      for(const id of draftFields)$(id).value=settings[id];
      $('diameter').textContent=$('brush').value;
      mode=settings.mode;intent=settings.intent;
      original=savedBase=item;load(item);
      desk.restoreMask(mask,settings.tool);mask.close();
      $('resumeEdit').close();pendingImport=null;
      draftNote('已恢复 · 仅本次面板');
      notice('已恢复底图、蒙版和参数。撤销从此次恢复后开始。');
      if(prior){batch=prior;$('count').value='1';follow(prior);}
    }catch(err){resumeError(err);}
    finally{busy=false;controls();}
  };

  async function init(){
    random();modeUI();
    try{
      const state=await request('state');
      revision=state.revision;
      draftEnabled=state.enabled;
      draftVersion=state.editorVersion;
      draftNote(draftEnabled?'刷新可恢复 · 退出面板后释放':'隐私模式 · 不保存编辑草稿');
      if(draftEnabled&&state.editorDraft) $('resumeEdit').showModal();
      controls();
      translates=state.translation.ready;
      $('translate').title=state.translation.message;
      await detect();
      window.importWork=async ticket=>{
        if($('resumeEdit').open){pendingImport=ticket;return;}
        if(busy||batch) return notice('编辑任务尚未结束，请稍后再从画廊导入。',true);
        if(base && !confirm('用画廊作品替换当前底图？这会清空当前蒙版和撤销记录。')) return;
        await importTicket(ticket);
      };
      const ticket=window.frameElement?.dataset.ticket;
      if(ticket){
        delete window.frameElement.dataset.ticket;
        await window.importWork(ticket);
      }
    }catch(err){notice(err.message,true);}
  }
  window.addEventListener('focus',async()=>{
    if(!revision) return;
    try{if((await request('state')).revision!==revision) invalidate();}catch{}
  });
  init();
})();
