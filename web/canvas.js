'use strict';
// Camera coordinates are CSS pixels. Device scale only enters the final draw.
const Camera = {
  point(view, x, y) {
    return [(x-view.x)/view.k, (y-view.y)/view.k];
  },
  zoom(view, x, y, k) {
    const [u,v]=Camera.point(view,x,y);
    k=Math.min(32,Math.max(.02,k));
    return {x:x-u*k,y:y-v*k,k};
  }
};
if(typeof module!=='undefined') module.exports=Camera;

function createDesk($, changed) {
  const canvas=$('canvas'), ctx=canvas.getContext('2d');
  const mask=document.createElement('canvas'), ink=mask.getContext('2d');
  const tools=[...document.querySelectorAll('[data-tool]')];
  const tile=document.createElement('canvas');
  tile.width=tile.height=24;
  const brush=tile.getContext('2d');
  brush.fillStyle='#354551';brush.fillRect(0,0,24,24);
  brush.fillStyle='#293844';brush.fillRect(0,0,12,12);brush.fillRect(12,12,12,12);
  const pattern=ctx.createPattern(tile,'repeat');
  let source, result, edges=[0,0,0,0], local=true, show=true;
  let view={x:0,y:0,k:1}, w=0,h=0, tool='brush', drag, cursor, space=false, frame;
  let history=[],future=[],locked=false;
  const canPaint=()=>source && local && !locked && !result;
  const dims=()=>[source.width+edges[0]+edges[2], source.height+edges[1]+edges[3]];
  const relative=e=>{
    const rect=canvas.getBoundingClientRect();
    return [e.clientX-rect.left,e.clientY-rect.top];
  };
  function fit(){
    if(!source) return;
    const [width,height]=dims();
    const k=Math.max(.02,Math.min((w-36)/width,(h-36)/height,4));
    view={k,x:(w-width*k)/2,y:(h-height*k)/2};
    refresh();
  }
  function zoom(k,x=w/2,y=h/2){
    if(drag) return;
    view=Camera.zoom(view,x,y,k);
    refresh();
  }
  function refresh(){
    if(!frame) frame=requestAnimationFrame(draw);
  }
  function draw(){
    frame=null;
    ctx.setTransform(canvas.width/w,0,0,canvas.height/h,0,0);
    ctx.clearRect(0,0,w,h);
    if(!source) return;
    const [width,height]=dims(), {x,y,k}=view, [l,t]=edges;
    $('zoom').textContent=Math.round(k*100)+'%';
    $('size').textContent=width+' × '+height+' px';
    ctx.save();
    ctx.translate(x,y);
    ctx.fillStyle=pattern;
    ctx.fillRect(0,0,width*k,height*k);
    ctx.scale(k,k);
    ctx.imageSmoothingEnabled=k<3;
    ctx.drawImage(source,l,t);
    if(result){
      const cut=width*(+$('compare').value/100);
      ctx.save();
      ctx.beginPath();ctx.rect(cut,0,width-cut,height);ctx.clip();
      ctx.clearRect(0,0,width,height);
      ctx.save();ctx.scale(1/k,1/k);ctx.fillRect(0,0,width*k,height*k);ctx.restore();
      ctx.drawImage(result,0,0);
      ctx.restore();
      if(cut>0 && cut<width){
        ctx.fillStyle='#88ffe0';ctx.fillRect(cut,0,2/k,height);
      }
    }else if(show){
      ctx.globalAlpha=.46;
      if(local) ctx.drawImage(mask,0,0);
      if(edges.some(Boolean)){
        ctx.beginPath();ctx.rect(0,0,width,height);ctx.rect(l,t,source.width,source.height);
        ctx.fillStyle='#ff6192';ctx.fill('evenodd');
      }
      ctx.globalAlpha=1;
    }
    if(cursor && canPaint() && !space && ['brush','erase'].includes(tool)){
      ctx.beginPath();ctx.arc(...Camera.point(view,...cursor), +$('brush').value/2,0,2*Math.PI);
      ctx.lineWidth=2/k;ctx.strokeStyle='#0009';ctx.stroke();
      ctx.lineWidth=1/k;ctx.strokeStyle='white';ctx.stroke();
    }
    ctx.restore();
  }
  function replay(command){
    const {kind,points,size}=command;
    if(kind==='bitmap') return ink.putImageData(baseline,0,0);
    if(kind==='clear') return ink.clearRect(0,0,mask.width,mask.height);
    ink.save();
    ink.fillStyle=ink.strokeStyle='#ff548b';
    if(kind==='invert'){
      ink.globalCompositeOperation='xor';ink.fillRect(0,0,mask.width,mask.height);
    }else{
      const [x,y]=points[0], [a,b]=points[points.length-1];
      if(kind==='rect') ink.fillRect(x,y,a-x,b-y);
      else{
        if(kind==='erase') ink.globalCompositeOperation='destination-out';
        ink.lineWidth=size;ink.lineJoin=ink.lineCap='round';
        ink.beginPath();ink.moveTo(x,y);
        for(let i=1;i<points.length;i++) ink.lineTo(...points[i]);
        if(kind==='lasso') ink.fill();
        else if(points.length>1) ink.stroke();
        else{ink.arc(x,y,size/2,0,Math.PI*2);ink.fill();}
      }
    }
    ink.restore();
  }
  function rebuild(){
    ink.clearRect(0,0,mask.width,mask.height);
    history.forEach(replay);
    if(drag?.command) replay(drag.command);
    refresh();
  }
  function controls(){
    tools.forEach(b=>{
      b.disabled=b.dataset.tool!=='pan' && !canPaint();
      b.setAttribute('aria-pressed',b.dataset.tool===(space||!canPaint()?'pan':tool));
    });
    canvas.style.cursor=space||!canPaint()?'grab':'crosshair';
    $('undo').disabled=!canPaint()||!history.length||history.at(-1).kind==='bitmap';
    $('redo').disabled=!canPaint()||!future.length;
    $('clear').disabled=$('invert').disabled=$('brush').disabled=!canPaint();
    $('visibility').disabled=!!result;
    $('visibility').setAttribute('aria-pressed',show);
    refresh();
  }
  // Flatten the oldest strokes into one bitmap to cap undo memory without losing the selection.
  let baseline;
  function commit(command){
    if(!canPaint()) return;
    if(history.length>=64){
      const old=history.splice(0,16);
      ink.clearRect(0,0,mask.width,mask.height);
      old.forEach(replay);
      baseline=ink.getImageData(0,0,mask.width,mask.height);
      history.unshift({kind:'bitmap'});
    }
    history.push(command);future=[];show=true;rebuild();controls();changed();
  }
  function select(next){tool=next;controls();}
  tools.forEach(b=>b.onclick=()=>select(b.dataset.tool));
  $('undo').onclick=()=>{if(canPaint() && history.length && history.at(-1).kind!=='bitmap'){
    future.push(history.pop());rebuild();controls();changed();
  }};
  $('redo').onclick=()=>{if(canPaint() && future.length){history.push(future.pop());rebuild();controls();changed();}};
  for(const kind of ['clear','invert']) $(kind).onclick=()=>commit({kind});
  $('visibility').onclick=()=>{show=!show;controls();};
  $('brush').oninput=()=>{$('diameter').textContent=$('brush').value;refresh();};
  $('fit').onclick=fit;$('zoom').onclick=()=>zoom(1);
  $('minus').onclick=()=>zoom(view.k/1.25);$('plus').onclick=()=>zoom(view.k*1.25);
  $('compare').oninput=refresh;
  canvas.addEventListener('wheel',e=>{
    if(source){e.preventDefault();zoom(view.k*Math.exp(-e.deltaY*.0015),...relative(e));}
  },{passive:false});
  canvas.onpointerdown=e=>{
    if(!source||drag||e.button>1) return;
    canvas.setPointerCapture(e.pointerId);
    cursor=relative(e);
    drag={id:e.pointerId,start:cursor,view};
    if(canPaint() && tool!=='pan' && !space && e.button===0){
      show=true;
      drag.command={kind:tool,size:+$('brush').value,points:[Camera.point(view,...cursor)]};
      replay(drag.command);refresh();
    }
  };
  function move(e){
    cursor=relative(e);
    if(drag && drag.id===e.pointerId){
      if(drag.command){
        const c=drag.command, point=Camera.point(view,...cursor);
        if(c.kind==='rect'){c.points[1]=point;rebuild();}
        else if(c.points.length<8192){
          const last=c.points.at(-1);
          if(last[0]!==point[0] || last[1]!==point[1]){
            c.points.push(point);
            if(c.kind==='lasso') rebuild();
            else replay({...c,points:[last,point]});
          }
        }
      }else view={...view,x:drag.view.x+cursor[0]-drag.start[0],y:drag.view.y+cursor[1]-drag.start[1]};
    }
    refresh();
  }
  canvas.onpointermove=move;
  canvas.onpointerleave=()=>{cursor=null;refresh();};
  canvas.onpointerup=e=>{
    if(drag?.id!==e.pointerId) return;
    move(e);
    const command=drag.command;drag=null;
    if(command) commit(command);
  };
  canvas.onlostpointercapture=canvas.onpointercancel=e=>{
    if(drag?.id===e.pointerId){drag=null;rebuild();}
  };
  window.addEventListener('keydown',e=>{
    if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||$('library').open||$('resumeEdit').open) return;
    const key=e.key.toLowerCase();
    if(e.ctrlKey||e.metaKey){
      if(key==='z'||key==='y'){
        e.preventDefault();$(key==='y'||e.shiftKey?'redo':'undo').click();
      }
    }else if(key===' ' && !e.repeat){e.preventDefault();space=true;controls();}
    else if(canPaint() && 'bemlh'.includes(key) && key.length===1) select(({b:'brush',e:'erase',m:'rect',l:'lasso',h:'pan'})[key]);
  });
  window.addEventListener('keyup',e=>{if(e.key===' '){space=false;controls();}});
  window.addEventListener('blur',()=>{space=false;controls();});
  new ResizeObserver(()=>{
    const nextW=canvas.clientWidth,nextH=canvas.clientHeight;
    if(!nextW||!nextH) return;
    const refit=!w||nextW!==w;
    view.y+=(nextH-h)/2;
    w=nextW;h=nextH;
    const scale=Math.min(devicePixelRatio,2,4096/Math.max(w,h));
    canvas.width=Math.round(w*scale);canvas.height=Math.round(h*scale);
    // Showing the comparison controls changes stage height. Keep the same focal point.
    if(refit) fit();
    else refresh();
  }).observe(canvas);
  controls();
  return {
    load(image){
      source=image;result=null;drag=null;history=[];future=[];baseline=null;show=true;
      mask.width=image.width;mask.height=image.height;
      $('empty').hidden=true;select('brush');fit();
    },
    tool:()=>tool,
    restoreMask(image,next){
      if(image.width!==mask.width||image.height!==mask.height) throw Error('草稿选区尺寸不符。');
      ink.drawImage(image,0,0);
      baseline=ink.getImageData(0,0,mask.width,mask.height);
      const pixels=baseline.data;
      for(let i=0;i<pixels.length;i+=4){
        pixels[i+3]=pixels[i];pixels[i]=255;pixels[i+1]=84;pixels[i+2]=139;
      }
      history=[{kind:'bitmap'}];future=[];show=true;
      rebuild();select(next);
    },
    replaceSource(image){
      // Same pixel grid. Keep the mask, history, tool and camera intact.
      source=image;refresh();
    },
    layout(isLocal,padding){
      const resized=edges.some((v,i)=>v!==padding[i]);
      local=isLocal;edges=padding;controls();
      if(resized) fit();
    },
    preview(image){result=image;$('compare').value=0;$('compareLine').hidden=!image;controls();},
    lock(value){locked=value;controls();},
    exportMask(){
      if(drag) throw Error('请先结束当前笔画。');
      const out=document.createElement('canvas');
      out.width=mask.width;out.height=mask.height;
      const c=out.getContext('2d');
      c.drawImage(mask,0,0);
      c.globalCompositeOperation='source-in';c.fillStyle='white';c.fillRect(0,0,out.width,out.height);
      c.globalCompositeOperation='destination-over';c.fillStyle='black';c.fillRect(0,0,out.width,out.height);
      return new Promise((resolve,reject)=>out.toBlob(blob=>blob?resolve(blob):reject(Error('蒙版编码失败。'))));
    }
  };
}
