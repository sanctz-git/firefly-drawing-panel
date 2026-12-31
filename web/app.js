'use strict';
const $ = id => document.getElementById(id);
const samples = {
  portrait:['portrait','anime illustration, 1girl, solo, adult woman, silver hair, teal eyes, white dress, holding a lantern, fireflies, forest at night','银发成年女性手提灯笼，站在萤火虫飞舞的夜林中'],
  wide:['wide','masterpiece, best quality, anime scenery, no humans, mountain lake, pine forest, full moon, aurora, fireflies, reflections, panoramic view','极光下的山湖、松林和月亮倒影'],
  chibi:['square','masterpiece, best quality, chibi, cute white kitten, green scarf, sitting, full body, centered, simple background, white background','系着绿围巾的白猫，全身居中，纯色背景便于抠图']
};
let sizes, sizeLimits;
const presets = [...document.querySelectorAll('[data-p]')];
const tags = [];

const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const labels={portrait:'竖版插画',wide:'桌面壁纸',chibi:'Q 版透明',edit:'AI 编辑'};
let preset='portrait', health=null, checking=false, checkTimer, reconnects=0;
let enabled=false, revision=null, stale=false, savingPrivacy=false;
let active=null, busy=false, resumeAction=null;
let queued=false, artVersion=null, recentSeq=0;
let selected=null, activeUrl='', activeBlob=null, records=[];
const modelHint=$('modelHint').textContent;

function message(txt){
  $('reason').textContent=txt;
  if(!$('message').open) $('message').showModal();
}

async function request(path,body,timeout=10000,keepalive=false,controller=new AbortController()){
  const timer=setTimeout(()=>controller.abort(),timeout);
  try{
    const options={signal:controller.signal,redirect:'error',cache:'no-store',keepalive};
    if(body) Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Firefly':'1'},
      body:JSON.stringify(body)});
    const response=await fetch('/'+path,options);
    if(!body && response.ok) return await response.blob();
    const result=await response.json();
    if(!response.ok) throw Object.assign(Error(result.error||'本机请求失败。'),{status:response.status,result});
    if(!body) throw Error('未收到图片。');
    return result;
  }catch(err){
    if(err.status) throw err;
    throw Error(controller.signal.aborted?'本机请求超时。':'无法读取工作台响应，请检查面板启动窗口。');
  }finally{clearTimeout(timer);}
}

function issue(){
  if(stale) return '其他页面已更改隐私设置，请刷新后继续。';
  if(!health) return '请双击 Start_Firefly.cmd 启动或重连本机 ComfyUI，点击右上角连接状态可查看诊断。';
  if(health.base) return health.base;
  if(!health.checkpoints.includes($('checkpoint').value)) return '绘图模型不可用，请重新选择。';
  if(preset==='chibi'){
    if(health.cut) return health.cut;
    if(!health.backgrounds.includes($('background').value)) return '抠图模型不可用，请重新选择。';
  }
  return '';
}

function available(){
  const blocked=revision===null || stale || savingPrivacy;
  $('controls').disabled=blocked;
  $('clear').disabled=$('privacy').disabled=blocked || busy;
  $('reuse').disabled=blocked || !selected || selected.p.preset==='edit';
  const note=issue();
  window.tasks?.available();
  $('modelHint').textContent=health && !stale && note?note:modelHint;
  $('modelHint').classList.toggle('attention',!!health && !stale && !!note);
  $('cutRow').hidden=preset!=='chibi';
  window.assistant?.refresh();
}

function fillModels(p={}){
  for(const id of ['checkpoint','background']){
    const select=$(id);
    const choices=health?.[id+'s']||[];
    const name=p[id]||health?.[id]||'';
    select.replaceChildren(...choices.map(value=>new Option(value,value)));
    if(!choices.includes(name)){
      const label=name?(health?'未找到 · ':'待确认 · ')+name:(health?'未找到可用模型':'等待读取模型…');
      select.prepend(new Option(label,name));
    }
    select.value=name;
    select.title=name;
    select.disabled=!choices.length;
  }
  update();
  available();
}

function diagnostics(data){
  $('address').textContent='127.0.0.1:'+(data.port||8188);
  for(const key of ['root','python','output']) $(key).textContent=data[key]||'未检测到';
  $('notes').textContent=(data.notes||[]).join(' ');
}

async function check(manual=false){
  if(checking) return;
  clearTimeout(checkTimer);
  if(manual) reconnects=0;
  checking=true;
  $('retry').disabled=true;
  $('connected').textContent='检查中…';
  available();
  try{
    health=await request('check',{},40000);
    diagnostics(health);
    $('version').textContent='已连接 ComfyUI '+health.version;
    $('base').textContent='绘图模型　'+(health.base||'✓ 已发现 '+health.checkpoints.length+' 个');
    $('cut').textContent='抠图模型　'+(health.cut||'✓ 已发现 '+health.backgrounds.length+' 个');
    reconnects=0;
    loadThumbnails();
  }catch(err){
    health=null;
    diagnostics(err.result||{});
    $('version').textContent=err.message;
    $('base').textContent=$('cut').textContent='';
    if(reconnects<4) checkTimer=setTimeout(()=>check(),[3000,6000,12000,20000][reconnects++]);
  }finally{
    checking=false;
    $('connected').textContent=health?(health.base||health.cut?'模型待检查':'ComfyUI 已连接'):'未连接';
    $('connect').classList.toggle('ok',!!health&&!health.base&&!health.cut);
    $('retry').disabled=false;
    fillModels({checkpoint:$('checkpoint').value,background:$('background').value});
  }
}

function random(){return crypto.getRandomValues(new Uint32Array(1))[0];}
function update(){
  $('seed').disabled=$('auto').checked;
  $('info').textContent=$('steps').value+' 步 · CFG '+$('cfg').value+' · '+($('auto').checked?'随机种子':'固定种子');
  window.assistant?.refresh();
  if(!selected){
    $('dimensions').textContent=sizeProblem()?'':dims().join(' × ');
    $('filename').textContent=$('checkpoint').value||'等待选择模型';
  }
}
function isCustom(){return $('ratio').value==='custom';}
function dims(){
  if(isCustom()) return [$('width').valueAsNumber,$('height').valueAsNumber];
  return sizes[$('ratio').value][+$('size').value];
}
function sizeProblem(){
  if(!sizeLimits) return '正在读取画布设置…';
  const {min,max,step,pixels}=sizeLimits;
  const [w,h]=dims();
  if(isCustom() && [w,h].some(n=>!Number.isInteger(n) || n<min || n>max || n%step!==0)){
    return '请填写 '+min+'–'+max+' 之间的 '+step+' 倍数，如 768、1024 或 1536。';
  }
  return w*h>pixels?'总像素超过 '+pixels.toLocaleString('en-US')+'，请减小宽度或高度。':'';
}
function updateSize(){
  const [w,h]=dims();
  const error=sizeProblem();
  $('sizeNote').textContent=error || (w*h>sizeLimits.warn?'高分辨率会占用更多显存，显存不足时请调小尺寸。':'');
  for(const key of ['width','height']) $(key).setAttribute('aria-invalid',!!error);
  update();
  available();
}
function reloadSizes(index=0){
  const custom=isCustom();
  $('sizeChoices').hidden=custom;
  $('swap').hidden=$('customSize').hidden=!custom;
  if(!custom){
    const levels=['标准','省显存','高精细'];
    const options=sizes[$('ratio').value].map((pair,i)=>new Option(pair.join(' × ')+' '+levels[i],i));
    $('size').replaceChildren(...options);
    $('size').value=index;
  }
  updateSize();
}
function restoreSize(p){
  if(!p.custom){
    for(const [ratio,choices] of Object.entries(sizes)){
      const index=choices.findIndex(([w,h])=>w===p.width && h===p.height);
      if(index<0) continue;
      $('ratio').value=ratio;
      reloadSizes(index);
      return;
    }
  }
  $('ratio').value='custom';
  $('width').value=p.width;
  $('height').value=p.height;
  reloadSizes();
}

const chinese=/[\u3400-\u9fff\uf900-\ufaff]/;
// Match firefly_translation.PROTECTED so Chinese resource names never require a model.
const directives=/<[^<>\r\n]+>|__[^_\r\n]+(?:_[^_\r\n]+)*__|embedding:[^\s,，、。！？；:()\[\]{}<>]+/gi;
let translation={ready:false,message:''}, translationTimer, translationRequest;
let currentSource=null, previewReady=false;
function prompts(){return {positive:$('pos').value,negative:$('neg').value};}
function containsChinese(p){return [p.positive,p.negative].some(s=>chinese.test(s.replace(directives,'')));}
function translateNeeded(){return $('translate').checked && containsChinese(prompts());}
function translated(){
  return previewReady && translateNeeded()?{positive:$('positiveEn').value,negative:$('negativeEn').value}:null;
}
function translationProblem(){
  if(!translateNeeded()) return '';
  if(!previewReady) return '英文预览未就绪，可关闭中文自动翻译以使用原文。';
  return $('positiveEn').value.trim()?'':'请填写正向英文预览。';
}
function previewChanged(){
  const p=translated();
  const note=translationProblem() || (p && containsChinese(p)?'预览仍含中文，请核对专有名词。':'');
  $('englishNote').textContent=note||'绘图使用上面的英文。修改原文或重新翻译会替换预览。';
  $('englishNote').classList.toggle('attention',!!note);
  available();
}
function translationStatus(text,attention=false){
  $('translationStatus').textContent=text;
  $('translationStatus').classList.toggle('attention',attention);
  available();
}
function showEnglish(p){
  $('positiveEn').value=p.positive;
  $('negativeEn').value=p.negative;
  previewReady=true;
  $('english').hidden=false;
  translationStatus('');
  previewChanged();
}

// A different source object invalidates both scheduled and in-flight translations,
// including an A → B → A edit or restoration of a different record with identical text.
function syncTranslation({restore,force=false}={}){
  const source={...prompts(),enabled:$('translate').checked};
  if(!restore && !force && currentSource && currentSource.positive===source.positive &&
     currentSource.negative===source.negative && currentSource.enabled===source.enabled) return;
  currentSource=source;
  clearTimeout(translationTimer);
  translationRequest?.abort();
  translationRequest=null;
  previewReady=false;
  $('positiveEn').value=$('negativeEn').value='';
  $('english').hidden=true;
  const needed=translateNeeded();
  $('translationMode').hidden=needed;
  $('translationMode').textContent=source.enabled?'仅在本机处理':'按原文绘图';
  $('cancelTranslation').hidden=$('retranslate').hidden=!needed;
  $('retranslate').disabled=false;
  if(!needed) return translationStatus('');
  if(restore?.translated){
    $('retranslate').disabled=!translation.ready;
    return showEnglish(restore.translated);
  }
  if(!translation.ready && !force){
    return translationStatus(translation.message||'请运行 Install_Translation.cmd 后刷新页面。',true);
  }
  translationStatus('等待本机翻译…');
  translationTimer=setTimeout(()=>translateSource(source),force?0:550);
}
async function translateSource(source){
  if(source!==currentSource || !translateNeeded()) return;
  translationRequest=new AbortController();
  $('retranslate').disabled=true;
  translationStatus('正在本机翻译，首次加载可能较慢…');
  try{
    const {positive,negative}=source;
    const result=await request('translate',{positive,negative},70000,false,translationRequest);
    if(source!==currentSource) return;
    if(typeof result.positive!=='string' || typeof result.negative!=='string'){
      throw Error('翻译结果格式异常。');
    }
    translation.ready=true;
    $('translationDiag').textContent='本机翻译　已就绪';
    showEnglish(result);
    changed();
  }catch(err){
    if(source===currentSource) translationStatus(err.message,true);
  }finally{
    if(source===currentSource) $('retranslate').disabled=false;
  }
}

function words(){return Optimizer.split($('pos').value);}
function sync(restore){
  for(const [button,tag] of tags) button.setAttribute('aria-pressed',words().includes(tag));
  $('explain').textContent=($('pos').value===samples[preset][1]?'示例 · '+samples[preset][2]+'。':'')+'可用中文或英文描述，英文逗号分隔关键词。';
  syncTranslation({restore});
}
function select(p,force=false){
  const replace=force||!$('pos').value.trim()||$('pos').value===samples[preset][1];
  preset=p;
  presets.forEach(btn=>btn.setAttribute('aria-pressed',btn.dataset.p===p));
  $('ratio').value=samples[p][0];
  reloadSizes();
  if(replace) $('pos').value=samples[p][1];
  $('format').textContent=p==='chibi'?'透明 PNG · 逐张输出':'PNG · 逐张输出';
  sync(); available();
}
function reset(){
  window.assistant?.clear();
  $('translate').checked=true;
  $('width').value=$('height').value=1024;
  $('neg').value='worst quality, low quality, blurry, bad anatomy, extra fingers, watermark, signature, text';
  $('steps').value=28; $('cfg').value=5.5; $('auto').checked=true; $('seed').value=random();
  select('portrait',true);
  fillModels();
}
function addTags(id,map){
  for(const [label,tag] of Object.entries(map)){
    const btn=document.createElement('button');
    btn.textContent=label;btn.title=tag;
    btn.onclick=()=>{
      const list=words();
      const next=list.includes(tag)?list.filter(s=>s!==tag):list.concat(tag);
      if(next.join(', ').length>3000) return message('提示词最多 3000 字符。');
      $('pos').value=next.join(', ');sync();changed();
    };
    tags.push([btn,tag]);$(id).append(btn);
  }
}

function values(){
  const [width,height]=dims();
  return {preset,...prompts(),width,height,custom:isCustom(),
    translate:$('translate').checked,translated:translated(),
    steps:+$('steps').value,cfg:+$('cfg').value,seed:+$('seed').value,auto:$('auto').checked,
    checkpoint:$('checkpoint').value,background:$('background').value};
}

function restore(p,reuse=false){
  window.assistant?.clear();
  select(p.preset);
  $('pos').value=p.positive;
  $('neg').value=p.negative;
  for(const key of ['steps','cfg','seed']) $(key).value=p[key];
  $('auto').checked=!reuse && p.auto;
  $('translate').checked=p.translate??!containsChinese(p);
  restoreSize(p);
  sync(p);
  fillModels(p);
}

function storageStatus(info){
  $('saved').textContent=info||(enabled?'本地记录已开启':'历史仅在本次会话保留');
}
function warning(data){
  $('warning').textContent=data.warning||'';
}
function conflict(err){
  if(err.status!==409 || stale) return;
  finish('请刷新页面');
  stale=true;
  clearWorkspace();
  dirty=false;
  clearTimeout(saveTimer);
  renderHistory([]);
  reset();
  storageStatus('本地记录已变更，请刷新页面');
  available();
}

// Drafts are stored by the local panel, independent of its randomly assigned port.
// Serialize writes and bind them to the current privacy revision.
let saveTimer, dirty=false, saveChain=Promise.resolve();
function changed(){
  if(!enabled || stale || savingPrivacy) return;
  dirty=true;
  storageStatus('草稿待保存…');
  clearTimeout(saveTimer);
  saveTimer=setTimeout(()=>flush(),350);
}
function flush(){
  clearTimeout(saveTimer);
  if(!dirty || stale || !enabled) return saveChain;
  if(sizeProblem() || ['steps','cfg','seed'].some(key=>!$(key).value || !$(key).checkValidity())){
    storageStatus('请检查参数，草稿尚未保存');
    return saveChain;
  }
  dirty=false;
  const data={revision,p:values()};
  saveChain=saveChain.then(async()=>{
    if(stale || revision!==data.revision) return;
    try{
      const result=await request('draft',data,10000,true);
      warning(result);
      if(!dirty) storageStatus('草稿已保存到本机');
    }catch(err){
      dirty=true;
      storageStatus('草稿保存失败 · '+err.message);
      conflict(err);
    }
  });
  return saveChain;
}

// Keep both documents alive in this tab. Discard editor data on a privacy reset.
const studio=$('studio');
function openStudio(ticket=''){
  if(stale || savingPrivacy) return;
  flush();
  if(location.hash!=='#edit') history.pushState(null,'','#edit');
  if(!studio.open) studio.showModal();
  let frame=studio.firstElementChild;
  if(!frame){
    frame=document.createElement('iframe');
    frame.title='AI 图像编辑';
    frame.src='/editor.html';
    studio.append(frame);
  }
  if(ticket){
    if(frame.contentWindow.importWork) frame.contentWindow.importWork(ticket);
    else frame.dataset.ticket=ticket;
  }
  frame.focus();
}
function leaveStudio(hash=''){
  if(!studio.open) return;
  studio.close();
  history.pushState(null,'',location.pathname+hash);
  if(hash==='#images') window.images.open();
  else{
    window.images.draw();
    if(hash==='#taskQueue'){
      $('queueBody').hidden=false;
      $('taskToggle').setAttribute('aria-expanded','true');
      $('taskQueue').scrollIntoView({block:'center'});
    }
  }
  window.tasks.refresh();
}
studio.oncancel=e=>{e.preventDefault();leaveStudio();};
$('editTab').onclick=e=>{e.preventDefault();openStudio();};
window.addEventListener('hashchange',()=>{
  if(location.hash==='#edit') openStudio();
  else if(studio.open) studio.close();
});

function clearWorkspace(){
  studio.close();
  studio.replaceChildren();
  if(location.hash==='#edit') history.replaceState(null,'',location.pathname);
  window.assistant?.clear();
  ++recentSeq;
  queued=false;
  artVersion=null;
  window.tasks?.clear();
  window.gallery?.clear();
  window.images?.clear();
  $('zoom').close();
  $('downloadNote').close();
  $('message').close();
  $('problem').textContent=$('reason').textContent='';
}

function privacy(clear){
  if(queued) return message('请先完成当前任务，或移除尚未提交的队列项。');
  if(busy || savingPrivacy || stale) return;
  $('policy').textContent=clear?'将清除本面板的草稿、失败记录和全部画廊记录（含收藏与隐藏），并恢复默认参数。当前保存偏好保持不变。':
    enabled?'当前已开启本地保存。关闭后会清除已有记录并恢复默认参数，新任务和历史仅保留到本次面板进程结束。':
    '当前已关闭本地保存。开启后会清除本次会话历史，并从当前草稿开始保存。';
  $('apply').textContent=clear?'清除记录':enabled?'关闭并清除':'开启保存';
  $('apply').onclick=async()=>{
    if(savingPrivacy || busy) return;
    savingPrivacy=true;
    available();
    $('local').close();
    clearTimeout(saveTimer);
    dirty=false;
    try{
      await saveChain;
      const data=await request('privacy',{enabled:clear?enabled:!enabled,clear,revision});
      clearWorkspace();
      enabled=data.enabled;
      revision=data.revision;
      dirty=false;
      warning(data);
      renderHistory(data.history);
      if(clear || !enabled) reset();
      storageStatus();
      progress(clear?'已清除记录':'已更新隐私设置');
    }catch(err){
      if(err.status===409) recover(err.message);
      else message(err.message);
      return;
    }finally{
      savingPrivacy=false;
      available();
    }
    window.tasks.refresh();
    window.gallery.refresh();
    if(enabled && !clear && !stale) changed();
  };
  $('local').showModal();
}

const recordHint='选中作品后可复用提示词、模型、参数和种子。';

function hidePreview(){
  if(activeUrl) URL.revokeObjectURL(activeUrl);
  activeUrl='';
  activeBlob=null;
  $('result').removeAttribute('src');
  $('full').removeAttribute('src');
  $('save').disabled=true;
  $('cover').hidden=false;
  $('result').hidden=true;
  $('frame').classList.remove('checker');
  update();
}

// Keep small thumbnails in memory. Only the selected PNG retains a blob URL.
function preview(item){
  const key=selected===item?'original':'thumb';
  if(!item[key]) item[key]=loadImage(item,key==='original').finally(()=>{item[key]=null;});
  return item[key];
}

async function loadImage(item,original){
  const blob=await request((original?'image/':'thumb/')+item.ticket,null,35000);
  const url=URL.createObjectURL(blob);
  const img=new Image();
  img.src=url;
  try{
    await img.decode();
    if(!item.btn.isConnected) return;
    if(!item.btn.firstElementChild){
      const canvas=document.createElement('canvas');
      const scale=Math.min(1,240/Math.max(img.width,img.height));
      canvas.width=Math.round(img.width*scale);
      canvas.height=Math.round(img.height*scale);
      canvas.getContext('2d').drawImage(img,0,0,canvas.width,canvas.height);
      item.btn.replaceChildren(canvas);
    }
    if(!original || selected!==item || activeUrl) return;
    activeUrl=url;
    activeBlob=blob;
    $('cover').hidden=true;
    $('result').src=url;
    $('result').hidden=false;
    $('frame').classList.toggle('checker',item.p.preset==='chibi');
    $('save').disabled=false;
    $('recordInfo').textContent=description(item);
  }finally{
    if(url!==activeUrl) URL.revokeObjectURL(url);
  }
}

function description(item){
  const p=item.p;
  const time=new Date(item.time*1000).toLocaleString('zh-CN',{hour12:false});
  return [time,labels[p.preset],p.width+' × '+p.height,p.steps+' 步','CFG '+p.cfg,p.checkpoint,
    p.preset==='chibi'?p.background:''].filter(Boolean).join(' · ');
}

async function choose(item){
  if(!item.btn.isConnected) return;
  selected=item;
  hidePreview();
  available();
  $('filename').textContent=item.file+' · 种子 '+item.p.seed;
  $('dimensions').textContent=item.p.width+' × '+item.p.height;
  $('recordInfo').textContent=description(item)+' · 正在读取原图…';
  for(const row of records) row.btn.setAttribute('aria-pressed',row===item);
  try{
    await preview(item);
  }catch{
    if(selected===item && !activeUrl) $('recordInfo').textContent='暂时无法读取 '+item.file+'，请检查连接或输出目录。参数仍可复用。';
  }
}

async function loadThumbnails(){
  const list=records;
  for(const item of list){
    if(!health || list!==records) return;
    if(item===selected || item.btn.firstElementChild) continue;
    try{await preview(item);}catch{ /* Keep the offline seed label. */ }
  }
}

function renderHistory(items,showLatest=false){
  selected=null;
  hidePreview();
  records=items.map(item=>{
    const cached=records.find(row=>row.ticket===item.ticket);
    if(cached){
      cached.btn.setAttribute('aria-pressed','false');
      return cached;
    }
    const btn=document.createElement('button');
    btn.title=description(item)+' · 种子 '+item.p.seed;
    btn.setAttribute('aria-label',btn.title);
    btn.setAttribute('aria-pressed','false');
    btn.textContent=labels[item.p.preset]+'\n'+item.p.seed;
    if(item.p.preset==='chibi') btn.className='checker';
    item.btn=btn;
    btn.onclick=()=>choose(item);
    return item;
  });
  $('history').replaceChildren(...records.map(item=>item.btn));
  for(let i=records.length;i<6;i++) $('history').append(document.createElement('span'));
  $('history').scrollLeft=0;
  $('count').textContent=records.length+' / 12';
  $('recordInfo').textContent=recordHint;
  available();
  if(showLatest && records.length) choose(records[0]);
  loadThumbnails();
}

async function refreshRecent(showLatest=false){
  const seq=++recentSeq;
  try{
    const data=await request('state',{});
    if(seq!==recentSeq || stale || savingPrivacy) return;
    if(data.revision!==revision) return conflict({status:409});
    if(data.history.map(r=>r.ticket).join()!==records.map(r=>r.ticket).join()){
      renderHistory(data.history,showLatest);
    }
  }catch{ /* The next task snapshot checks the strip again. */ }
}

function taskUpdated(data){
  const pending=data.rows.some(r=>r.state==='queued');
  queued=!!data.active || pending;
  const changedArt=artVersion!==null && artVersion!==data.artVersion;
  if(changedArt) window.gallery.refresh();
  artVersion=data.artVersion;
  if(data.recent.join()!==records.map(r=>r.ticket).join()){
    refreshRecent(!!data.recent.length && !records.some(r=>r.ticket===data.recent[0]));
  }
  if(!busy){
    const row=data.rows.find(r=>r.ticket===data.active);
    if(row) $('state').textContent=({running:'正在生成',waiting:'已提交 · 排队中',uncertain:'等待核对任务'}[row.state]||'正在核对任务')+' · '+row.index+' / '+row.count;
    else if(pending) $('state').textContent=data.paused?'后续任务已暂停':'等待提交';
    else if(changedArt || /正在生成|已暂停|等待提交|等待核对|正在核对|排队中/.test($('state').textContent)){
      $('state').textContent=data.rows[0]?.state==='failed'?'绘图失败':data.rows.length?'绘图完成':'等待绘图';
    }
  }else if(active && resumeAction && data.active!==active.ticket){
    finish('任务已结束');
  }
  available();
}

function progress(label){
  $('state').textContent=label;
  available();
}

function finish(label){
  active=null;
  busy=false;
  resumeAction=null;
  $('recovery').hidden=true;
  progress(label);
}

function pause(reason,resume,canForget=false){
  busy=true;
  resumeAction=resume;
  progress(active?'等待核对任务':'等待重新连接');
  $('problem').textContent=reason;
  $('recovery').hidden=false;
  $('forget').hidden=!canForget;
  $('resume').textContent=active?'继续查询':'重新连接';
  if(active && matchMedia('(max-width: 850px)').matches) $('recovery').scrollIntoView({block:'center'});
}

// Retry read-only requests only. Missing acknowledgements never trigger another POST /generate.
async function query(path,body,timeout){
  const delays=[1500,3000,6000,12000,15000];
  for(let i=0;;i++){
    try{return await request(path,body,timeout);}
    catch(err){
      if(i===delays.length || err.status===409) throw err;
      progress('正在重连 · '+(i+1)+' / '+delays.length);
      await sleep(delays[i]);
    }
  }
}

async function monitor(job){
  busy=true;
  active=job;
  progress('正在查询任务…');
  for(;;){
    let result;
    try{
      result=await query('status',{ticket:job.ticket},30000);
    }catch(err){
      if(stale || active!==job) return;
      return pause(err.message+' 任务可能仍在运行，恢复后只会查询原任务。',()=>recover());
    }
    if(stale || active!==job) return;
    if(result.warning) warning(result);
    if(result.state==='uncertain'){
      return pause(result.error||'提交结果尚未确认。请先核对 ComfyUI 队列和输出目录。',()=>monitor(job),true);
    }
    if(result.state==='failed'){
      finish('绘图失败');
      message(result.error||'请查看 ComfyUI 启动窗口。');
      return;
    }
    if(result.state==='done'){
      await refreshRecent(true);
      window.tasks.refresh();
      finish('绘图完成');
      if(!health) check();
      if(matchMedia('(max-width: 850px)').matches) $('frame').scrollIntoView({block:'center'});
      return;
    }
    const seconds=Math.max(0,Math.floor(Date.now()/1000-job.start));
    const label={waiting:'排队中 · 第 '+result.position+' 位',running:'绘制中',submitting:'正在提交…'};
    progress((label[result.state]||'等待状态')+' · '+seconds+' 秒');
    await sleep(1600);
  }
}

async function recover(reason=''){
  busy=true;
  progress('正在恢复记录…');
  let data;
  try{data=await query('state',{},10000);}
  catch(err){
    return pause(err.message+' 尚未确认任务状态，请检查工作台窗口。',()=>recover(reason));
  }
  if(revision!==null && revision!==data.revision){
    conflict({status:409});
    finish('请刷新页面');
    return;
  }
  const first=revision===null;
  revision=data.revision;
  enabled=data.enabled;
  warning(data);
  if(first){
    window.images.ready(data.pillow);
    sizes=data.sizes;
    sizeLimits=data.sizeLimits;
    const {min,max,step,pixels}=sizeLimits;
    for(const key of ['width','height']) Object.assign($(key),{min,max,step});
    $('sizeRules').textContent='每边 '+min+'–'+max+'，须为 '+step+' 的倍数，总计不超过 '+pixels.toLocaleString('en-US')+' 像素。';
    translation=data.translation||translation;
    $('translationDiag').textContent='本机翻译　'+(translation.message||(translation.ready?'已就绪':'未安装'));
    reset();
    storageStatus();
    const p=data.draft||data.active?.p;
    if(p && p.preset!=='edit') restore(p);
  }
  const completed=!!active && data.history[0]?.ticket===active.ticket;
  renderHistory(data.history,completed);
  if(first) window.gallery.refresh();
  window.tasks.refresh();
  if(data.active && (data.active.batch===data.active.ticket || data.active.state==='uncertain')) return monitor(data.active);
  finish(completed?'绘图完成':first?'等待绘图':'未发现待查询任务');
  if(reason && !completed) message(reason);
}

function validateForm(){
  if(checking || issue() || sizeProblem() || translationProblem()) return false;
  if(!$('pos').value.trim()) return message('先填入画面描述，或点击「填入示例」。');
  for(const key of ['steps','cfg','seed']){
    const input=$(key);
    if(!input.disabled && (!input.value || !input.checkValidity())){
      $('params').open=true;
      input.focus();
      return message('请检查步数（1–50）、CFG（1–12，最多一位小数）和种子（0–4294967295 的整数）。');
    }
  }
  return true;
}

async function generateSingle(){
  if($('auto').checked) $('seed').value=random();
  const p=values();
  const quick=$('quick').checked;
  window.assistant.prepare(p);
  const request_id=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
  const start=Date.now()/1000;
  busy=true;
  progress('正在提交…');
  changed();
  await flush();
  if(stale) return finish('请刷新页面');
  try{
    const result=await request('generate',{p,request_id,revision,quick},40000);
    if(stale) return;
    if(result.warning) warning(result);
    return monitor({p,ticket:result.ticket,start});
  }catch(err){
    const note=err.status?'':' 提交结果未确认，请先核对 ComfyUI 队列、历史及输出目录，避免重复提交。';
    return recover(err.message+note);
  }
}

for(const el of document.querySelectorAll('.close,.closeAction')) el.onclick=()=>el.closest('dialog').close();
$('connect').onclick=()=>{$('diag').showModal();check(true);};
$('retry').onclick=()=>check(true);
$('guide').onclick=()=>$('processing').hidden?$('manual').showModal():window.images.help();
$('open').onclick=async()=>{try{await request('folder',{});}catch(err){message(err.message+' '+(health?.output||''));}};
// ComfyUI has already saved the PNG. Never start a second download automatically.
$('save').onclick=async()=>{
  if(!selected || !activeUrl) return;
  if(!window.showSaveFilePicker){
    $('downloadCopy').dataset.ticket=selected.ticket;
    $('downloadNote').showModal();
    return;
  }
  const item=selected, png=activeBlob;
  try{
    const handle=await window.showSaveFilePicker({
      suggestedName:item.file,types:[{description:'PNG 图片',accept:{'image/png':['.png']}}]
    });
    if(selected!==item || activeBlob!==png) return;
    const file=await handle.createWritable();
    await file.write(png);
    await file.close();
    if(selected===item) $('recordInfo').textContent='已另存副本 · '+handle.name;
  }catch(err){
    if(err.name!=='AbortError') message('无法另存副本。请打开输出目录查看 ComfyUI 已保存的原图。');
  }
};
$('downloadCopy').onclick=()=>{
  $('downloadNote').close();
  if(!selected || !activeUrl || selected.ticket!==$('downloadCopy').dataset.ticket) return;
  const link=document.createElement('a');
  link.href=activeUrl;
  link.download=selected.file;
  link.click();
};
$('result').onclick=()=>{
  $('full').src=activeUrl;
  $('full').classList.toggle('checker',$('frame').classList.contains('checker'));
  $('zoom').showModal();
};
$('result').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('result').click();}};
$('full').onclick=()=>$('zoom').close();
$('defaults').onclick=()=>{reset();changed();};
$('example').onclick=()=>{$('pos').value=samples[preset][1];sync();changed();};
$('pos').oninput=()=>sync();
$('neg').oninput=()=>syncTranslation();
$('translate').onchange=()=>syncTranslation();
$('cancelTranslation').onclick=()=>{
  $('translate').checked=false;
  syncTranslation();
  translationStatus('已取消翻译，绘图将使用原文。');
  changed();
};
$('retranslate').onclick=()=>{syncTranslation({force:true});changed();};
$('positiveEn').oninput=$('negativeEn').oninput=previewChanged;
$('ratio').onchange=()=>reloadSizes();
$('size').oninput=$('width').oninput=$('height').oninput=updateSize;
$('swap').onclick=()=>{
  const w=$('width').value;
  $('width').value=$('height').value;
  $('height').value=w;
  updateSize();
  changed();
};
for(const key of ['steps','cfg','auto']) $(key).oninput=update;
for(const key of ['checkpoint','background']) $(key).onchange=()=>{
  $(key).title=$(key).value;
  update();
  available();
};
$('random').onclick=()=>{$('auto').checked=false;$('seed').value=random();update();changed();};
presets.forEach(btn=>btn.onclick=()=>{select(btn.dataset.p);changed();});
$('reuse').onclick=()=>{
  if(!selected) return;
  restore(selected.p,true);
  changed();
  $('recordInfo').textContent='已复用参数，固定种子 '+selected.p.seed+'。'+issue();
  if(matchMedia('(max-width: 850px)').matches) $('controls').scrollIntoView({block:'start'});
};
$('privacy').onclick=()=>privacy(false);
$('clear').onclick=()=>privacy(true);
$('resume').onclick=()=>{
  if(!resumeAction) return;
  const resume=resumeAction;
  resumeAction=null;
  $('recovery').hidden=true;
  resume();
};
$('forget').onclick=()=>$('stop').showModal();
$('confirmStop').onclick=async()=>{
  $('stop').close();
  $('recovery').hidden=true;
  try{
    const data=await request('forget',{ticket:active.ticket});
    warning(data);
    finish('已停止跟踪');
  }catch(err){recover(err.message);}
};
$('controls').addEventListener('input',changed);
document.addEventListener('visibilitychange',()=>{if(document.hidden) flush();});
window.addEventListener('pagehide',()=>flush());
addTags('styles',{'水彩':'watercolor','赛璐璐':'cel shading','柔光':'soft lighting','梦幻':'dreamy atmosphere'});
addTags('composition',{'特写':'close-up','半身':'upper body','全身':'full body','居中':'centered'});
document.addEventListener('DOMContentLoaded',()=>{
  recover();
  if(location.hash==='#edit' || /^#edit-[a-f0-9]{32}$/.test(location.hash)){
    const ticket=location.hash.slice(6);
    history.replaceState(null,'','#edit');
    openStudio(ticket);
  }
  if(location.hash!=='#images') check();
  setInterval(()=>window.tasks.refresh(),2000);
});
