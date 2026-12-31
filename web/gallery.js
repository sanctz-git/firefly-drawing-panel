'use strict';
(() => {
  const dialog=$('artDialog');
  const scopes=[...$('artScope').querySelectorAll('button')];
  let scope='all', page=1, listRequest, searchTimer, session;
  const valid=ticket=>/^[0-9a-f]{32}$/.test(ticket);
  const date=item=>new Date(item.time*1000);
  const current=rev=>rev!==null && rev===revision && !stale && !savingPrivacy;
  const live=view=>view===session && current(view.rev) && dialog.open;
  const pending=new Set();

  function task(item){
    const number='任务 '+item.ticket.slice(0,6);
    return item.batch!==item.ticket ? '批次 '+item.batch.slice(0,6)+' · 第 '+item.index+' / '+item.count+' 张 · '+number : number;
  }

  function bookmark(button,item){
    const label=item.favorite?'取消收藏':'收藏';
    button.title=label;
    button.setAttribute('aria-label',label+' '+item.file);
    button.setAttribute('aria-pressed',!!item.favorite);
    button.disabled=pending.has(item.ticket);
    if(button===$('artFavorite')) button.querySelector('span').textContent=label;
    button.onclick=()=>update(item,'favorite',!item.favorite,button);
  }

  function card(item){
    const tile=$('artCard').content.firstElementChild.cloneNode(true);
    tile.dataset.ticket=item.ticket;
    const show=tile.querySelector('.artShow');
    const img=show.querySelector('img');
    const time=show.querySelector('time');
    const p=item.p;
    show.title=description(item)+' · '+task(item)+' · 种子 '+p.seed;
    show.setAttribute('aria-label','查看 '+item.file+' · '+show.title);
    show.onclick=()=>open(item.ticket);
    show.querySelector('strong').textContent=labels[p.preset]+' · '+p.width+' × '+p.height;
    time.dateTime=date(item).toISOString();
    time.textContent=date(item).toLocaleDateString('zh-CN')+' · '+item.ticket.slice(0,6);
    img.onerror=()=>{img.hidden=true;img.nextElementSibling.hidden=false;};
    img.parentElement.classList.toggle('checker',p.preset==='chibi');
    img.src='/thumb/'+item.ticket;
    bookmark(tile.querySelector('.artBookmark'),item);
    return tile;
  }

  function showEmpty(){
    const searching=$('artQuery').value.trim() || $('artPreset').value;
    const [title,hint]=searching?['没有匹配的作品','换个关键词，或切换到全部预设。']:
      scope==='favorite'?['还没有收藏','点击作品右上角的星标，即可在这里找到它。']:
      scope==='hidden'?['没有隐藏的作品','隐藏作品不会删除原图。']:
      ['等待你的第一幅作品','绘图完成后，在这里查看原图、收藏或复用参数。'];
    $('artEmptyTitle').textContent=title;
    $('artEmptyHint').textContent=hint;
  }

  async function refresh(reload=false){
    clearTimeout(searchTimer);
    const rev=revision;
    if(!current(rev)) return;
    listRequest?.abort();
    const controller=listRequest=new AbortController();
    $('artCards').setAttribute('aria-busy','true');
    try{
      const data=await request('gallery',{revision:rev,page,query:$('artQuery').value.trim(),
        filter:scope,preset:$('artPreset').value},10000,false,controller);
      if(controller!==listRequest || !current(rev)) return;
      page=data.page;
      const list=data.items.filter(item=>valid(item.ticket));
      // Keep thumbnail elements for unchanged works as a batch progresses.
      // A manual refresh still retries every image after a file or service change.
      const container=$('artCards');
      const tiles=new Map([...container.children].map(tile=>[tile.dataset.ticket,tile]));
      const next=list.map(item=>{
        const tile=tiles.get(item.ticket);
        if(reload || !tile || tile.querySelector('img').hidden) return card(item);
        bookmark(tile.querySelector('.artBookmark'),item);
        return tile;
      });
      for(const old of tiles.values()) if(!next.includes(old)) old.remove();
      next.forEach((tile,index)=>{
        if(container.children[index]!==tile) container.insertBefore(tile,container.children[index]||null);
      });
      $('artNotice').textContent='';
      $('artTotal').textContent=data.total+' 幅';
      $('artEmpty').hidden=!!list.length;
      if(!list.length) showEmpty();
      $('artPager').hidden=data.pages<=1;
      $('artPrev').disabled=page<=1;
      $('artNext').disabled=page>=data.pages;
      $('artPage').textContent='第 '+page+' / '+data.pages+' 页';
    }catch(err){
      if(controller!==listRequest || !current(rev)) return;
      if(err.status===409) return conflict(err);
      $('artNotice').textContent='画廊读取失败，点击「刷新」重试。'+err.message;
    }finally{
      if(controller===listRequest) $('artCards').removeAttribute('aria-busy');
    }
  }

  function switchScope(next){
    scope=next;
    scopes.forEach(btn=>btn.setAttribute('aria-pressed',btn.dataset.scope===scope));
    page=1;
  }

  function release(){
    if(!session) return;
    session.controller.abort();
    if(session.url) URL.revokeObjectURL(session.url);
    session=null;
    $('artImage').removeAttribute('src');
    $('artImage').hidden=$('artBody').hidden=true;
    $('artProcess').disabled=$('artBatch').disabled=$('artSave').disabled=true;
    $('artFile').textContent=$('artTask').textContent=$('artFeedback').textContent='';
    $('artFacts').replaceChildren();
    $('artHide').onclick=$('artReuse').onclick=$('artFavorite').onclick=null;
    $('artFavorite').removeAttribute('aria-label');
  }

  function clear(){
    clearTimeout(searchTimer);
    listRequest?.abort();
    listRequest=null;
    pending.clear();
    dialog.close();
    release();
    switchScope('all');
    $('artQuery').value=$('artPreset').value='';
    $('artCards').replaceChildren();
    $('artCards').removeAttribute('aria-busy');
    $('artTotal').textContent=$('artNotice').textContent=$('artPage').textContent='';
    $('artEmpty').hidden=$('artPager').hidden=true;
  }

  async function update(item,action,value,button){
    const rev=revision;
    if(!current(rev) || savingPrivacy || pending.has(item.ticket)) return;
    pending.add(item.ticket);
    button.disabled=true;
    try{
      await request('art',{revision:rev,ticket:item.ticket,action,value});
      if(!current(rev)) return;
      if(session?.item?.ticket===item.ticket){
        if(action==='hide') dialog.close();
        else session.item.favorite=value;
      }
      if(action==='hide') refreshRecent();
      refresh();
    }catch(err){
      if(!current(rev)) return;
      if(err.status===409) return conflict(err);
      message(err.message);
    }finally{
      pending.delete(item.ticket);
      button.disabled=false;
      if(session?.item?.ticket===item.ticket) bookmark($('artFavorite'),session.item);
    }
  }

  function facts(item){
    const p=item.p;
    $('artEdit').onclick=e=>{
      e.preventDefault();
      if(!live(session) || session.item!==item) return;
      dialog.close();
      openStudio(item.ticket);
    };
    $('artReuse').hidden=p.preset==='edit';
    const fields=[
      ['生成时间',date(item).toLocaleString('zh-CN',{hour12:false})],
      ['预设',labels[p.preset]+' · '+p.width+' × '+p.height],
      ['绘图模型',p.checkpoint],
      ['编辑参数',p.preset==='edit'?p.mode+' · 强度 '+p.denoise+' · 羽化 '+p.feather+' px':null],
      ['抠图模型',p.preset==='chibi'?p.background:null],
      ['种子',p.seed],['采样参数',p.steps+' 步 · CFG '+p.cfg],
      ['正向提示词',p.positive],['反向提示词',p.negative],
      ['正向译文',p.translated?.positive],['反向译文',p.translated?.negative]
    ];
    $('artFacts').replaceChildren();
    for(const [name,value] of fields){
      if(value==null) continue;
      const label=document.createElement('dt'), field=document.createElement('dd');
      label.textContent=name;
      field.textContent=value===''?'无':value;
      $('artFacts').append(label,field);
    }
    $('artFile').textContent=item.file;
    $('artTask').textContent=task(item);
    bookmark($('artFavorite'),item);
    $('artHide').textContent=item.hidden?'恢复显示':'隐藏作品';
    $('artHide').onclick=()=>update(item,'hide',!item.hidden,$('artHide'));
    $('artReuse').onclick=()=>{
      if(stale || savingPrivacy || !current(session?.rev)) return;
      dialog.close();
      restore(p,true);
      changed();
      $('controls').scrollIntoView({block:'start'});
    };
  }

  async function open(ticket){
    if(!valid(ticket) || !current(revision) || savingPrivacy) return;
    release();
    const view=session={rev:revision,controller:new AbortController()};
    $('artFeedback').textContent='正在读取作品…';
    if(!dialog.open) dialog.showModal();
    dialog.scrollTop=0;
    try{
      const item=await request('art',{revision:view.rev,ticket,action:'detail'},10000,false,view.controller);
      if(!live(view)) return;
      view.item=item;
      facts(item);
      $('artFeedback').textContent='';
      $('artBody').hidden=false;
      $('artImageHint').hidden=false;
      $('artImageHint').textContent='正在读取原图…';
      $('artCanvas').classList.toggle('checker',item.p.preset==='chibi');
      const blob=await request('image/'+ticket,null,35000,false,view.controller);
      if(!live(view)) return;
      view.url=URL.createObjectURL(blob);
      $('artImage').src=view.url;
      await $('artImage').decode();
      if(!live(view)) return;
      view.blob=blob;
      $('artImageHint').hidden=true;
      $('artProcess').disabled=$('artBatch').disabled=$('artImage').hidden=$('artSave').disabled=false;
    }catch(err){
      if(!live(view)) return;
      if(err.status===409) return conflict(err);
      if(!view.item) $('artFeedback').textContent=err.message;
      else $('artImageHint').textContent='暂时无法读取原图，请检查连接及输出目录。参数仍可复用。';
    }
  }

  for(const id of ['artProcess','artBatch']){
    $(id).onclick=()=>{
      const view=session;
      if(!view?.blob || !live(view)) return;
      const file=new File([view.blob],view.item.file,{type:'image/png'});
      dialog.close();
      window.images.open(file,id==='artBatch');
    };
  }
  $('artSave').onclick=async()=>{
    const view=session;
    if(!view?.blob || !live(view)) return;
    try{
      if(window.showSaveFilePicker){
        const handle=await window.showSaveFilePicker({suggestedName:view.item.file,
          types:[{description:'PNG 图片',accept:{'image/png':['.png']}}]});
        if(!live(view)) return;
        const stream=await handle.createWritable();
        if(!live(view)) return stream.abort();
        await stream.write(view.blob);
        await stream.close();
        if(live(view)) $('artFeedback').textContent='已另存副本。';
      }else if(confirm('原图已保存在 ComfyUI 输出目录。确定按浏览器下载设置再保存一份吗？')){
        const link=document.createElement('a');
        link.href=view.url;
        link.download=view.item.file;
        link.click();
      }
    }catch(err){
      if(live(view) && err.name!=='AbortError') $('artFeedback').textContent='无法另存副本，请打开输出目录查看原图。';
    }
  };
  $('artClose').onclick=()=>dialog.close();
  dialog.onclose=()=>{if(!dialog.open) release();};
  $('artFolder').onclick=()=>$('open').click();
  $('artRefresh').onclick=()=>refresh(true);
  scopes.forEach(btn=>btn.onclick=()=>{switchScope(btn.dataset.scope);refresh();});
  $('artQuery').oninput=()=>{
    clearTimeout(searchTimer);
    listRequest?.abort();
    page=1;
    searchTimer=setTimeout(refresh,250);
  };
  $('artPreset').onchange=()=>{page=1;refresh();};
  for(const [id,step] of [['artPrev',-1],['artNext',1]]){
    $(id).onclick=()=>{
      if($('artCards').hasAttribute('aria-busy')) return;
      page+=step;
      refresh();
      $('artGallery').scrollIntoView({block:'start'});
    };
  }
  window.gallery={refresh,clear,open};
})();
