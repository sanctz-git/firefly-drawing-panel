'use strict';
const $ = id => document.getElementById(id);
const samples = {
  portrait:['portrait','masterpiece, best quality, anime illustration, 1girl, solo, silver hair, teal eyes, white dress, holding a lantern, fireflies, forest at night','银发少女手提灯笼，站在萤火虫飞舞的夜林中'],
  wide:['wide','masterpiece, best quality, anime scenery, no humans, mountain lake, pine forest, full moon, aurora, fireflies, reflections, panoramic view','极光下的山湖、松林和月亮倒影'],
  chibi:['square','masterpiece, best quality, chibi, cute white kitten, green scarf, sitting, full body, centered, simple background, white background','系着绿围巾的白猫，全身居中，纯色背景便于抠图']
};
const sizes = {portrait:[[1024,1536],[768,1152]],wide:[[1536,960],[1280,800]],
  square:[[1024,1024],[768,768]],tall:[[960,1536],[800,1280]],landscape:[[1536,1024],[1152,768]]};
const presets = [...document.querySelectorAll('[data-p]')];
const tags = [];
let preset='portrait', busy=false, checking=false, health=null, count=0, stamp=0, activeUrl='';
function message(txt){ $('reason').textContent=txt; $('message').showModal(); }
async function post(path,body={}){
  let response;
  try {
    response=await fetch('/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Firefly':'1'},body:JSON.stringify(body)});
  } catch { throw Error('绘图台连接中断，请检查绘图台启动窗口。若已提交，请先查看 ComfyUI 队列。'); }
  const result=await response.json();
  if(!response.ok) throw Error(result.error||'请求失败');
  return result;
}
function issue(){
  if(!health) return '请先启动 ComfyUI，然后点击右上角的连接状态重新检查。';
  return health.base || (preset==='chibi'?health.cut:'');
}
function available(){
  $('run').disabled=busy || checking || !!issue();
  if(!busy) $('notice').textContent=checking?'':issue();
}
async function check(){
  if(checking) return;
  checking=true;
  $('retry').disabled=true;
  $('connected').textContent='检查中…';
  available();
  try{
    health=await post('check');
    $('version').textContent='已连接 ComfyUI '+health.version;
    $('base').textContent='绘图模型　'+(health.base||'✓ Illustrious-XL-v1.0.safetensors');
    $('cut').textContent='抠图模型　'+(health.cut||'✓ birefnet.safetensors');
  }catch(err){
    health=null;
    $('version').textContent=err.message;
    $('base').textContent=$('cut').textContent='';
  }finally{
    checking=false;
    $('connected').textContent=health?(health.base||health.cut?'模型待检查':'ComfyUI 已连接'):'未连接';
    $('connect').classList.toggle('ok',!!health&&!health.base&&!health.cut);
    $('retry').disabled=false;
    available();
  }
}
function random(){return crypto.getRandomValues(new Uint32Array(1))[0];}
function update(){
  $('seed').disabled=$('auto').checked;
  $('info').textContent=$('steps').value+' 步 · CFG '+$('cfg').value+' · '+($('auto').checked?'随机种子':'固定种子');
  if(!activeUrl) $('dimensions').textContent=dims().join(' × ');
}
function dims(){return sizes[$('ratio').value][+$('size').value];}
function reloadSizes(){
  $('size').replaceChildren(...sizes[$('ratio').value].map((d,i)=>new Option(d.join(' × ')+(i?' 省显存':''),i)));
  update();
}
function words(){return $('pos').value.split(',').map(x=>x.trim()).filter(Boolean);}
function sync(){
  for(const [button,tag] of tags) button.setAttribute('aria-pressed',words().includes(tag));
  $('explain').textContent=($('pos').value===samples[preset][1]?'示例 · '+samples[preset][2]+'。':'')+'英文提示词，中文不自动翻译。';
}
function select(p,force=false){
  const replace=force||!$('pos').value.trim()||$('pos').value===samples[preset][1];
  preset=p;
  presets.forEach(btn=>btn.setAttribute('aria-pressed',btn.dataset.p===p));
  $('ratio').value=samples[p][0];
  reloadSizes();
  if(replace) $('pos').value=samples[p][1];
  $('format').textContent=p==='chibi'?'透明 PNG · 单张':'PNG · 单张';
  sync(); available();
}
function reset(){
  $('neg').value='worst quality, low quality, blurry, bad anatomy, extra fingers, watermark, signature, text';
  $('steps').value=28; $('cfg').value=5.5; $('auto').checked=true; $('seed').value=random();
  select('portrait',true);
}
function addTags(id,map){
  for(const [label,tag] of Object.entries(map)){
    const btn=document.createElement('button');
    btn.textContent=label;btn.title=tag;
    btn.onclick=()=>{
      const list=words();
      const next=list.includes(tag)?list.filter(s=>s!==tag):list.concat(tag);
      if(next.join(', ').length>3000) return message('提示词最多 3000 字符。');
      $('pos').value=next.join(', ');sync();
    };
    tags.push([btn,tag]);$(id).append(btn);
  }
}
function show(item){
  const {url,p,file}=item;
  activeUrl=url;
  $('cover').hidden=true;
  $('result').hidden=false;$('result').src=url;
  $('frame').classList.toggle('checker',p.preset==='chibi');
  $('save').href=url;$('save').download=file;$('save').setAttribute('aria-disabled','false');
  $('filename').textContent=file+' · 种子 '+p.seed;
  $('dimensions').textContent=p.width+' × '+p.height;
  for(const el of $('history').children) el.setAttribute('aria-pressed',el===item.btn);
}
async function collect(ticket,p,file){
  const response=await fetch('/image/'+ticket);
  if(!response.ok) throw Error('已完成，但预览读取失败。请打开输出目录查看 '+file);
  const url=URL.createObjectURL(await response.blob());
  const img=new Image(); img.src=url;img.alt=file;
  try{await img.decode();}catch{URL.revokeObjectURL(url);throw Error('无法预览 PNG，请打开输出目录。');}
  const btn=document.createElement('button');
  btn.title=file+' · 种子 '+p.seed;
  if(p.preset==='chibi')btn.className='checker';
  const item={url,p,file,btn};
  btn.onclick=()=>show(item);btn.append(img);$('history').prepend(btn);
  if($('history').lastChild.tagName==='SPAN'||$('history').children.length>12){
    const old=$('history').lastChild;
    if(old.firstChild) URL.revokeObjectURL(old.firstChild.src);
    old.remove();
  }
  count=Math.min(count+1,12);
  $('count').textContent=count+' / 12';
  show(item);$('history').scrollLeft=0;
}
function progress(s){
  $('state').textContent=s;
  $('run').querySelector('span').textContent=busy?s:'开始绘图';
}
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function generate(){
  if(busy||checking||issue()) return;
  if(!$('pos').value.trim())return message('先填入画面描述，或点击「填入示例」。');
  for(const k of ['steps','cfg','seed']){
    const e=$(k);
    if(!e.disabled&&(!e.value||!e.checkValidity())){
      $('params').open=true;e.focus();return message('请检查步数（1–50）、CFG（1–12，最多一位小数）和种子（0–4294967295 的整数）。');
    }
  }
  if($('auto').checked)$('seed').value=random();
  const [width,height]=dims();
  const p={preset,positive:$('pos').value.trim(),negative:$('neg').value.trim(),width,height,
    steps:+$('steps').value,cfg:+$('cfg').value,seed:+$('seed').value};
  busy=true;available();$('notice').textContent='';$('run').classList.add('busy');
  stamp=Date.now();
  progress('正在提交…');
  let ticket;
  try{
    ({ticket}=await post('generate',p));
    let errors=0;
    while(Date.now()-stamp<3600000){
      await sleep(1500);
      let result;
      try{result=await post('status',{ticket});errors=0;}
      catch(err){
        if(++errors>=4)throw Error(err.message+' 已停止查询，任务可能仍在执行，请查看 ComfyUI。');
        progress('正在重新连接…'); continue;
      }
      if(result.state==='failed')throw Error(result.error);
      if(result.state==='done'){
        progress('正在读取原图…');
        await collect(ticket,p,result.file);
        progress('绘图完成');
        if(matchMedia('(max-width: 850px)').matches)$('frame').scrollIntoView({block:'center'});
        return;
      }
      const time=Math.floor((Date.now()-stamp)/1000);
      progress(result.state==='waiting'?'排队中 · 第 '+result.position+' 位':(result.state==='running'?'绘制中':'等待状态')+' · '+time+' 秒');
    }
    throw Error('等待已超过一小时，任务可能仍在运行。请查看 ComfyUI 队列。');
  }catch(err){
    progress('请检查任务');message(err.message);
  }finally{
    busy=false;$('run').classList.remove('busy');$('run').querySelector('span').textContent='开始绘图';available();
  }
}
for(const el of document.querySelectorAll('.close')) el.onclick=()=>el.closest('dialog').close();
$('connect').onclick=()=>{$('diag').showModal();check();};
$('retry').onclick=check;
$('guide').onclick=()=>$('manual').showModal();
$('open').onclick=async()=>{try{await post('folder');}catch(e){message(e.message+' '+(health?.output||''));}};
$('result').onclick=()=>{$('full').src=activeUrl;$('full').classList.toggle('checker',$('frame').classList.contains('checker'));$('zoom').showModal();};
$('result').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('result').click();}};
$('full').onclick=()=>$('zoom').close();
$('defaults').onclick=reset;
$('example').onclick=()=>{$('pos').value=samples[preset][1];sync();};
$('pos').oninput=sync;
$('ratio').onchange=reloadSizes;
for(const k of ['steps','cfg','auto','size'])$(k).oninput=update;
$('random').onclick=()=>{$('auto').checked=false;$('seed').value=random();update();};
presets.forEach(b=>b.onclick=()=>select(b.dataset.p));
$('run').onclick=generate;
addTags('styles',{'水彩':'watercolor','赛璐璐':'cel shading','柔光':'soft lighting','梦幻':'dreamy atmosphere'});
addTags('composition',{'特写':'close-up','半身':'upper body','全身':'full body','居中':'centered'});
for(let i=0;i<6;i++)$('history').append(document.createElement('span'));
reset();check();
