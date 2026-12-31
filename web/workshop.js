'use strict';
(() => {
  let host=$('processing'), editor=null, loading=null, pillow, generation=0;
  const current=()=>location.hash==='#images';
  function select(on){
    host.hidden=!on;
    $('drawing').hidden=on;
    $('connect').hidden=on;
    $('cpu').hidden=!on;
    $('drawTab').setAttribute('aria-pressed',String(!on));
    $('imageTab').setAttribute('aria-pressed',String(on));
    window.scrollTo(0,0);
  }
  async function open(file,batch=false){
    if(!current()) history.pushState(null,'','#images');
    select(true);
    if(revision===null || stale || savingPrivacy){
      host.textContent=stale?'本地记录已变更，请刷新工作台。':'正在连接本机工作台…';
      return;
    }
    if(!pillow){
      host.innerHTML='<p>需要 Pillow 10+ 并支持 PNG、JPEG 和 WebP。请按 README 选择已有 Python 后重启。</p>';
      return;
    }
    const epoch=generation;
    try{
      if(!editor){
        loading??=fetch('/workshop.html',{redirect:'error'}).then(r=>{
          if(!r.ok) throw Error();
          return r.text();
        });
        const markup=await loading;
        if(epoch!==generation) return;
        if(!editor){
          host.textContent='';
          const root=host.attachShadow({mode:'open'});
          root.innerHTML=markup;
          editor=mount(root,revision);
        }
      }
      if(file) await editor.receive(file,batch);
      else editor.sample();
    }catch{
      if(epoch===generation){loading=null;message('无法载入图像处理工具，请刷新工作台。');}
    }
  }
  function draw(){
    if(current()) history.pushState(null,'',location.pathname);
    select(false);
    if(!health) check(true);
  }
  $('drawTab').onclick=draw;
  $('imageTab').onclick=()=>open();
  window.addEventListener('hashchange',()=>current()?open():draw());
  window.images={
    open,draw,
    ready(version){
      pillow=version;
      $('cpu').textContent=pillow?'本机处理 · CPU':'检查 Pillow';
      if(current()) open();
    },
    help(){editor?.help();},
    clear(){
      ++generation;
      loading=editor=null;
      const fresh=host.cloneNode(false);
      host.replaceWith(fresh);
      host=fresh;
      select(false);
      if(current()) history.replaceState(null,'',location.pathname);
    }
  };
  select(current());

function mount(root,rev){
const $=s=>root.querySelector(s), all=s=>[...root.querySelectorAll(s)];
const live=()=>root.host.isConnected && rev===revision && !stale && !savingPrivacy;
const icons={
 grid:"M3 3H21V21H3ZM9 3V21M15 3V21M3 9H21M3 15H21",
 crop:"M6 2V18H22M2 6H18V22",
 stack:"M2 7L12 2L22 7L12 12ZM2 12L12 17L22 12M2 17L12 22L22 17",
 help:"M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M9 9a3 3 0 1 1 4 3q-1 .5-1 2M12 17h.1",
 info:"M22 12A10 10 0 1 1 2 12A10 10 0 1 1 22 12M12 11v6M12 7h.1",
 upload:"M12 16V3M7 8l5-5 5 5M4 14v6h16v-6",
 undo:"M3 4V10H9M3 10A9 9 0 1 1 5 18",
 settings:"M3 6H7M11 6H21M7 4H11V8H7ZM3 17H14M18 17H21M14 15H18V19H14Z",
 spark:"M10 3Q11 12 19 13Q11 14 10 22Q9 14 1 13Q9 12 10 3ZM19 2V8M16 5H22",
 down:"M12 3V16M7 11l5 5 5-5M4 16v5h16v-5",
 shield:"M12 2L21 6V11Q21 18 12 22Q3 18 3 11V6ZM8 12l3 3 5-6"
};
all("[data-icon]").forEach(e=>e.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="'+icons[e.dataset.icon]+'"/></svg>');
const ratios=["自由","1:1","16:9","16:10","9:16","3:4","4:3","2:3"];
$("#ratios").innerHTML=ratios.map(r=>'<button>'+r+'</button>').join("");
$("#guides").innerHTML=Array.from({length:9},(_,i)=>'<div><span>'+(i+1)+'</span></div>').join("");
let mode="grid", target="native", ratio="自由", single=null, files=[], rect=[0,0,0,0], busy=false, drag=null;
const stage=$("#stage"), photo=$("#photo"), sel=$("#selection"), coords=all("#coordinates input");
const show=(s,on)=>$(s).hidden=!on, set=(s,text)=>$(s).textContent=text;
const clamp=(n,a,b)=>Math.max(a,Math.min(b,Math.round(n)));
const wh=(w,h)=>w+" × "+h;
const pixels=(w,h)=>w*h<10000?(w*h).toLocaleString("zh-CN")+" 像素":(w*h/10000).toFixed(2)+" 万";
const bytes=n=>n>=1048576?(n/1048576).toFixed(1)+" MB":Math.ceil(n/1024)+" KB";
function error(msg=""){set("#alert",msg);show("#alert",msg);if(msg)$("#alert").scrollIntoView({block:"nearest"})}
function resetResult(){
 show("#download",false);$("#download").removeAttribute("href");show("#progress",false);error();
 set("#go span",({grid:"生成九宫格",crop:"生成裁剪图",batch:"开始批量转换"})[mode]);
}
function lock(on){
 busy=on;
 all("main button,main input,main select").forEach(e=>e.disabled=on);
 if(!on)$("#go").disabled=mode==="batch"?!files.some(f=>f.meta):!single;
}
function progress(msg,n){
 show("#progress",true);set("#status",msg);
 if(n==null)$("progress").removeAttribute("value");else $("progress").value=n;
}
async function api(route,body="",options={}){
 if(!live())throw Error("本地设置已改变，请重新打开。");
 const res=await fetch("/workshop/"+route,{redirect:"error",method:"POST",body,headers:{"Content-Type":"application/octet-stream","X-Firefly":"1","X-Revision":String(rev),"X-Options":JSON.stringify(options)}});
 const data=await res.json();
 if(res.status===409 && live()) conflict({status:409});
 if(!res.ok)throw Error(data.error||"服务已关闭或请求失效，请重新启动。");
 return data;
}
function message(e){return e instanceof TypeError?"本机连接中断，请检查启动窗口。":e.message}
async function inspect(file){
 if(!file.size||file.size>80*1048576)throw Error("文件为空或超过 80 MiB。");
 return api("preview",file);
}
// Gallery selections are tickets from the current panel, never file paths.
async function sourceFile(item){
 if(item instanceof File)return item;
 if(!live()||!/^[a-f0-9]{32}$/.test(item.ticket))throw Error("作品已失效。");
 const blob=await request("image/"+item.ticket,null,35000);
 if(!live()||blob.type!=="image/png")throw Error("作品已失效。");
 return new File([blob],item.file,{type:"image/png"});
}
async function load(list){
 if(busy||!list.length)return;
 resetResult();
 const batch=mode==="batch";
 if(list.length+(batch?files.length:0)>(batch?30:1))return error(batch?"每批最多 30 张。":"此工具一次处理一张图片。");
 lock(true);
 try{
  if(batch){
   for(const item of list){
    progress("正在读取第 "+(files.length+1)+" 张…");
    const entry={file:{name:item instanceof File?item.name:item.file}};
    try{
     if(!live())return;
     entry.file=await sourceFile(item);
     entry.meta=await inspect(entry.file);
     const img=new Image();img.src=entry.meta.url;await img.decode();
     const cv=document.createElement("canvas");cv.width=cv.height=112;
     const scale=112/Math.max(img.width,img.height),w=img.width*scale,h=img.height*scale;
     cv.getContext("2d").drawImage(img,(112-w)/2,(112-h)/2,w,h);
     entry.thumb=cv.toDataURL();delete entry.meta.url;
    }catch(e){if(e.status===409)return conflict(e);entry.err=message(e);entry.meta=null}
    if(!live())return;
    files.push(entry);
   }
  }else{
   progress("正在读取原图…");
   const file=await sourceFile(list[0]), meta=await inspect(file);
   const img=new Image();img.src=meta.url;await img.decode();
   if(!live())return;
   single={file,meta,img};$("#image").src=meta.url;
  }
  resetResult();render();
 }catch(e){if(e.status===409)return conflict(e);show("#progress",false);error(message(e))}
 finally{lock(false)}
}
function render(){
 const batch=mode==="batch";
 if(!single&&!batch){set("#name","选择图片");set("#details","支持 PNG、JPEG、WebP");}
 show("#queue",batch);show("#coordinates",!batch&&single);show("#stage",!batch||!files.length);
 show("#photo",!batch&&single);show(".empty",batch||!single);
 $("#file").multiple=batch;
 set("#open span",batch?"添加图片":"导入图片");
 set("#reset span",batch?"清空队列":"重置选区");
 set("#hint",batch?"按队列顺序编号 · 可继续添加":"拖动移动选区 · 拉动四角缩放");
 all("[data-mode]").forEach(e=>{
  e.classList.toggle("on",e.dataset.mode===mode);
  show("#"+e.dataset.mode+"Settings",e.dataset.mode===mode);
 });
 if(batch){
  set("#name","转换队列 · "+files.length+" / 30");set("#details","PNG、JPEG、WebP · 单张 ≤ 80 MiB");
 }else if(single){
  const {file,meta:m,sample}=single;
  set("#name",(sample?"示例 · ":"")+file.name);
  set("#details",wh(m.w,m.h)+" px   ·   "+pixels(m.w,m.h)+"   ·   "+m.fmt+(m.alpha?" 透明":"")+(m.icc?"   ·   ICC":"")+(m.rotated?"   ·   已转正":""));
  center();
 }
 update();
}
function batchDims(m){
 let {w,h}=m;
 const type=$("#resize").value, n=+$("#size").value, h2=+$("#height").value;
 if(type==="keep")return [w,h];
 if(type==="box"&&!$("#lock").checked)return [n,h2];
 const s=type==="box"?Math.min(n/w,h2/h):n/({width:w,height:h,long:Math.max(w,h)})[type];
 return [Math.max(1,Math.round(w*s)),Math.max(1,Math.round(h*s))];
}
function renderQueue(){
 const root=$("#queue");root.replaceChildren();
 files.forEach((e,i)=>{
  const row=document.createElement("div");row.className="item"+(e.err||e.failed?" bad":"");
  if(e.thumb){const img=new Image();img.src=e.thumb;row.append(img)}
  const title=document.createElement("div"),desc=document.createElement("small");
  title.textContent=(i+1)+". "+e.file.name;
  const m=e.meta;
  desc.textContent=e.err||e.result||wh(m.w,m.h)+(m.alpha?" 透明":"")+(m.icc?" ICC":"")+" → "+wh(...batchDims(m))+" px";
  title.append(desc);
  const remove=document.createElement("button");remove.textContent="×";remove.title="移除图片";
  remove.disabled=busy;remove.onclick=()=>{files.splice(i,1);resetResult();render()};
  row.append(title,remove);root.append(row);
 });
}
function pair(){
 if(mode==="grid")return [1,1];
 if(ratio==="自由")return null;
 return ratio==="16:10"?[8,5]:ratio.split(":").map(Number);
}
function center(){
 if(!single)return;
 const {w,h}=single.meta,p=pair();
 let a=w,b=h;
 if(p){
  const k=Math.floor(Math.min(w/p[0],h/p[1]));
  if(k){a=k*p[0];b=k*p[1]}
 }
 rect=[Math.floor((w-a)/2),Math.floor((h-b)/2),a,b];
 paint();
}
function paint(){
 if(!single||mode==="batch")return;
 const {w,h}=single.meta,[x,y,a,b]=rect;
 if(!stage.clientWidth)return;
 const scale=Math.min((stage.clientWidth-4)/w,(stage.clientHeight-4)/h);
 photo.style.width=w*scale+"px";photo.style.height=h*scale+"px";
 Object.assign(sel.style,{left:x/w*100+"%",top:y/h*100+"%",width:a/w*100+"%",height:b/h*100+"%"});
 const grid=mode==="grid";
 const tracks=n=>target==="native"&&grid&&n>=3?[Math.floor(n/3),Math.floor(2*n/3)-Math.floor(n/3),n-Math.floor(2*n/3)].map(t=>t+"fr").join(" "):"repeat(3,1fr)";
 $("#guides").style.gridTemplateColumns=tracks(a);$("#guides").style.gridTemplateRows=tracks(b);
 all("#guides span").forEach(el=>el.hidden=!grid||a*scale<115);
 coords.forEach((e,i)=>e.value=rect[i]);
}
function changeRect(i,n){
 const {w,h}=single.meta, p=pair(), [x,y,a,b]=rect;
 if(i<2)rect[i]=clamp(n,0,i?h-b:w-a);
 else{
  if(p){
   const max=Math.floor(Math.min(w/p[0],h/p[1]));
   const k=clamp(n/p[i-2],mode==="grid"?3:1,max);
   if(max>0&&k<=max){rect[2]=k*p[0];rect[3]=k*p[1]}
  }else rect[i]=clamp(n,1,i===2?w:h);
  rect[0]=Math.min(x,w-rect[2]);rect[1]=Math.min(y,h-rect[3]);
 }
 resetResult();update();
}
coords.forEach((e,i)=>e.onchange=()=>changeRect(i,+e.value));
sel.onkeydown=e=>{
 if(busy||!e.key.startsWith("Arrow"))return;
 e.preventDefault();
 const i=+(e.key==="ArrowUp"||e.key==="ArrowDown");
 changeRect(i,rect[i]+(e.shiftKey?10:1)*(["ArrowUp","ArrowLeft"].includes(e.key)?-1:1));
};
sel.onpointerdown=e=>{
 if(busy||drag||e.button!==0)return;
 sel.setPointerCapture(e.pointerId);
 drag={id:e.pointerId,x:e.clientX,y:e.clientY,start:[...rect],dir:e.target.dataset.dir};
};
sel.onlostpointercapture=()=>drag=null;
sel.onpointermove=e=>{
 if(!drag||busy||drag.id!==e.pointerId)return;
 const {w,h}=single.meta,[x,y,a,b]=drag.start,dir=drag.dir;
 const dx=(e.clientX-drag.x)*w/photo.getBoundingClientRect().width,dy=(e.clientY-drag.y)*h/photo.getBoundingClientRect().height;
 if(!dir)rect=[clamp(x+dx,0,w-a),clamp(y+dy,0,h-b),a,b];
 else{
  const l=dir.includes("w"),t=dir.includes("n"),mx=l?x+a:w-x,my=t?y+b:h-y;
  let nw=clamp(a+(l?-dx:dx),1,mx),nh=clamp(b+(t?-dy:dy),1,my);
  const p=pair();
  if(p){
   const max=Math.floor(Math.min(mx/p[0],my/p[1])),min=mode==="grid"?3:1;
   if(max<min)return;
   const k=clamp(Math.abs(dx)>=Math.abs(dy)?nw/p[0]:nh/p[1],min,max);
   nw=k*p[0];nh=k*p[1];
  }
  rect=[l?x+a-nw:x,t?y+b-nh:y,nw,nh];
 }
 resetResult();update();
};
new ResizeObserver(paint).observe(stage);
function update(){
 const grid=mode==="grid", batch=mode==="batch", fmt=$("#format").value, resize=$("#resize").value;
 show("#custom",target==="custom");show("#loss",fmt==="WEBP");show("#qualityBox",fmt==="JPEG"||fmt==="WEBP"&&!$("#lossless").checked);
 show("#bgBox",fmt==="JPEG"&&files.some(f=>f.meta?.alpha));show("#color",$("#bg").value==="pick");
 show("#sizeBox",resize!=="keep");["#lockBox","#height","#cross"].forEach(s=>show(s,resize==="box"));
 set("output",$("#quality").value);
 all("[data-target]").forEach(e=>e.classList.toggle("on",e.dataset.target===target));
 all("#ratios button").forEach(e=>e.classList.toggle("on",e.textContent===ratio));
 show("#cropPreview",mode==="crop"&&single);
 if(mode==="crop"&&single){
  const [x,y,w,h]=rect, {img,meta}=single, cv=$("#cropPreview canvas");
  const factor=Math.min(560/w,360/h,1), sx=img.width/meta.w, sy=img.height/meta.h;
  cv.width=Math.max(1,Math.round(w*factor));cv.height=Math.max(1,Math.round(h*factor));
  cv.getContext("2d").drawImage(img,x*sx,y*sy,w*sx,h*sy,0,0,cv.width,cv.height);
 }
 const box=$("#summary");box.replaceChildren();
 function row(title,val,highlight=false){
  const d=document.createElement("div");d.className="row"+(highlight?" highlight":"");
  const v=document.createElement("strong");v.textContent=val;d.append(title,v);box.append(d);
 }
 if(batch){
  renderQueue();
  row("可转换",files.filter(e=>e.meta).length+" 张");row("输出格式",fmt+" / ZIP",true);
  set("#note",fmt==="JPEG"?"JPEG 为有损格式，透明区域将填入所选底色。":fmt==="WEBP"&&!$("#lossless").checked?"有损 WebP 可保留透明度。":"保留透明通道。调整尺寸时使用 Lanczos 插值。");
 }else if(single){
  paint();
  const [x,y,a,b]=rect;
  row("当前选区",wh(a,b)+" px");
  if(grid){
   const lo=Math.floor(a/3),hi=Math.ceil(a/3),mixed=lo!==hi;
   const n=({native:0,10:3163,12:3465,custom:+$("#side").value})[target];
   const range=mixed?lo+"–"+hi+" px / 边":wh(lo,lo)+" px";
   const mp=mixed?pixels(lo,lo)+" – "+pixels(hi,hi):pixels(lo,lo);
   row("原生单张",range);row("原始像素",mp);
   row("输出单张",n?wh(n,n)+" px":range,true);
   row("输出像素",n?pixels(n,n):mp);
   row("导出格式","9 × PNG / ZIP");
   set("#note",target==="native"?(mixed?"保留全部像素，行列边长相差 1 px。按 01–09 顺序可拼回选区。":"不缩放、不调色。按 01–09 顺序排列，能逐像素拼回原选区。"):n*3===a?"目标与原生尺寸一致，将按原像素裁切。":"Lanczos 逐片"+(n*3>a?"放大。插值增加像素数量，无法恢复原图没有的细节。":"缩小。输出像素将减少，细节可能损失。"));
  }else{
   row("原图像素",pixels(single.meta.w,single.meta.h));row("输出像素",pixels(a,b),true);row("输出格式","PNG");
   set("#note","原生像素裁剪，保留透明度。固定比例会对齐到最接近的整数倍尺寸。");
  }
 }
 if(!single&&!batch)set("#note","点击导入图片，或在绘图画廊的作品详情中选择导入。");
 if(!busy)lock(false);
}
function check(selector){
 const input=$(selector);
 if(!input.value||!input.checkValidity()){input.reportValidity();throw Error("请填写范围内的整数。")}
}
async function generate(){
 resetResult();
 const batch=mode==="batch", cfg=mode==="grid"?{rect,target,side:+$("#side").value}:mode==="crop"?{rect}:{};
 try{
  if(mode==="grid"&&target==="custom")check("#side");
  if(!batch&&pair()&&rect[2]*pair()[1]!==rect[3]*pair()[0])throw Error("原图太小，无法满足当前裁剪比例。");
  if(batch){
   Object.assign(cfg,{format:$("#format").value,quality:+$("#quality").value,lossless:$("#lossless").checked,
    resize:$("#resize").value,size:+$("#size").value,height:+$("#height").value,lock:$("#lock").checked,
    bg:$("#bg").value==="pick"?$("#color").value:$("#bg").value});
   if(!$("#bgBox").hidden&&!cfg.bg)throw Error("请为透明区域选择 JPEG 背景色。");
   if(cfg.resize!=="keep")check("#size");if(cfg.resize==="box")check("#height");
  }
  lock(true);
  let result,report="";
  if(batch){
   cfg.id=(await api("begin")).id;
   let ok=0;
   for(let i=0;i<files.length;i++){
    if(!live())return;
    const f=files[i];if(!f.meta)continue;
    progress("正在转换 "+(i+1)+" / "+files.length,i/files.length*100);
    try{
     const res=await api("add",f.file,{...cfg,index:i+1});
     f.result="已完成 · "+wh(...res.dims)+" px";f.failed=false;ok++;
    }catch(e){f.result=message(e);f.failed=true}
    renderQueue();
   }
   if(!ok)throw Error("没有成功的文件，请检查队列提示。");
   result=await api("finish","",{id:cfg.id});report=ok+" 张成功，"+(files.length-ok)+" 张跳过 · ";
  }else{
   progress(mode==="grid"?"正在逐片处理并打包…":"正在裁剪原图…");
   result=await api(mode,single.file,cfg);
  }
  progress(report+"已生成 "+bytes(result.bytes)+" · 请在 1 小时内下载",100);
  if(!live())return;
  $("#download").href=result.url;$("#download").download=result.name;
  set("#download span",mode==="crop"?"下载 PNG":"下载 ZIP");show("#download",true);
  set("#go span","重新生成");$("#download").scrollIntoView({block:"nearest"});
 }catch(e){show("#progress",false);error(message(e))}
 finally{lock(false);if(batch)renderQueue()}
}
const picker=$("#picker"), selectedWorks=new Map();
let workPage=1, pickerEpoch=0;
function selection(){
 const many=mode==="batch", limit=many?30-files.length:1;
 $("#importWorks").disabled=!selectedWorks.size;
 set("#importWorks","导入所选 · "+selectedWorks.size+" 张");
 for(const b of all("#works button")){
  const chosen=selectedWorks.has(b.dataset.ticket);
  b.setAttribute("aria-pressed",chosen);
  b.disabled=many&&!chosen&&selectedWorks.size>=limit;
 }
}
async function browse(n){
 const seq=++pickerEpoch;
 $("#works").replaceChildren();
 $("#prevWork").disabled=$("#nextWork").disabled=true;
 set("#workPage","");set("#pickerInfo","正在读取画廊…");
 try{
  const data=await request("gallery",{revision:rev,page:n,query:"",filter:"all",preset:""});
  if(seq!==pickerEpoch||!picker.open||!live())return;
  workPage=data.page;
  set("#workPage",workPage+" / "+data.pages);
  $("#prevWork").disabled=workPage<=1;$("#nextWork").disabled=workPage>=data.pages;
  set("#pickerInfo",!data.total?"暂无可选作品，请先绘图或直接导入本机图片。":
   mode==="batch"?"按选择顺序导入，可跨页多选。本次最多 "+(30-files.length)+" 张。":"选择一张作品，导入后替换当前图片。");
  for(const {ticket,file,p} of data.items){
   if(!/^[a-f0-9]{32}$/.test(ticket))continue;
   const b=document.createElement("button"),img=new Image();
   b.dataset.ticket=ticket;b.title=file;
   img.src="/thumb/"+ticket;img.alt=file;img.loading="lazy";
   b.append(img,wh(p.width,p.height)+" · "+ticket.slice(0,6));
   b.onclick=()=>{
    if(selectedWorks.has(ticket))selectedWorks.delete(ticket);
    else{
     if(mode!=="batch")selectedWorks.clear();
     selectedWorks.set(ticket,{ticket,file});
    }
    selection();
   };
   $("#works").append(b);
  }
  selection();
 }catch(e){
  if(seq!==pickerEpoch||!live())return;
  if(e.status===409)return conflict(e);
  set("#pickerInfo",message(e));
 }
}
$("#fromGallery").onclick=()=>{
 if(busy||!live())return;
 if(mode==="batch"&&files.length>=30)return error("每批最多 30 张，请先移除部分图片。");
 selectedWorks.clear();selection();picker.showModal();browse(1);
};
$("#prevWork").onclick=()=>browse(workPage-1);
$("#nextWork").onclick=()=>browse(workPage+1);
$("#pickerClose").onclick=()=>picker.close();
picker.onclose=()=>{
 if(picker.open)return;
 ++pickerEpoch;selectedWorks.clear();$("#works").replaceChildren();
};
$("#importWorks").onclick=()=>{
 if(!live()||busy||!picker.open)return;
 const items=[...selectedWorks.values()];
 picker.close();load(items);
};
$("#go").onclick=generate;
$("#open").onclick=$(".empty").onclick=()=>$("#file").click();
$("#file").onchange=e=>{load([...e.target.files]);e.target.value=""};
root.host.ondragover=e=>{e.preventDefault();$("#editor").classList.add("over")};
root.host.ondragleave=()=>$("#editor").classList.remove("over");
root.host.ondrop=e=>{e.preventDefault();root.host.ondragleave();load([...e.dataTransfer.files])};
all("[data-mode]").forEach(e=>e.onclick=()=>{if(mode!==e.dataset.mode){mode=e.dataset.mode;resetResult();render()}});
all("[data-target]").forEach(e=>e.onclick=()=>{target=e.dataset.target;resetResult();update()});
all("#ratios button").forEach(e=>e.onclick=()=>{ratio=e.textContent;resetResult();center();update()});
$("#settings").oninput=()=>{files.forEach(f=>{delete f.result;delete f.failed});resetResult();update()};
$("#reset").onclick=()=>{resetResult();if(mode==="batch"){files=[];render()}else{center();update()}};

$("#close").onclick=()=>$("dialog").close();
render();
let demoStarted=false;
return {
  help:()=>$("dialog").showModal(),
  async receive(file,batch){
    if(busy) return error("当前操作尚未结束，请稍后从画廊再次导入。");
    demoStarted=true;
    mode=batch?"batch":mode==="crop"?"crop":"grid";
    render();
    await load([file]);
  },
  async sample(){
    if(demoStarted)return;
    demoStarted=true;
    // Rasterize only the bundled illustration. No external or private samples.
    try{
      const img=new Image();img.src="/lake.svg";await img.decode();
      const cv=document.createElement("canvas");cv.width=1000;cv.height=840;
      cv.getContext("2d").drawImage(img,0,0,cv.width,cv.height);
      const data=await new Promise(resolve=>cv.toBlob(resolve,"image/png"));
      if(!live()||single||busy||mode==="batch"||!data)return;
      // The bundled canvas is already decoded. Do not lock the tool buttons for
      // a round trip through /preview while the user is choosing a mode.
      const file=new File([data],"月下流萤.png",{type:"image/png"});
      const meta={w:cv.width,h:cv.height,fmt:"PNG",alpha:true};
      single={file,meta,img:cv,sample:true};
      $("#image").src=cv.toDataURL();
      render();
    }catch{if(live())error("示例未载入，请直接导入图片。");}
  }
};
}
})();
