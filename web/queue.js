'use strict';
(() => {
  const names = {queued:'待提交', submitting:'提交中', checking:'核对中', waiting:'排队中',
    running:'生成中', uncertain:'待核对', done:'已完成', failed:'失败'};
  const label = row => (row.batch || row.ticket).slice(0,6);
  const count = () => Number($('batchCount').value);
  const valid = n => Number.isInteger(n) && n >= 1 && n <= 8;
  const risky = (p,n) => p.width*p.height>1572864 || p.width*p.height*n>12582912;
  const waiting = row => row.state==='queued';
  const blocked = () => revision===null || stale || savingPrivacy;
  let snapshot=null, pending=0, sequence=0, reading=false, writing=false, offline=false;
  let unanswered=null, lastRows='', confirmAction=null;

  function available(){
    const disabled=blocked() || writing || !snapshot || offline;
    $('pauseTasks').disabled=disabled;
    $('taskConfirm').disabled=disabled;
    const singleOnly=$('compare').checked || $('quick').checked;
    if(singleOnly) $('batchCount').value='1';
    $('batchCount').disabled=singleOnly;
    const n=count(), full=pending+n>32;
    const reason=issue() || sizeProblem() || translationProblem();
    const unavailable=disabled || checking || full || !valid(n) || !!reason;
    const paused=snapshot?.paused;
    $('run').disabled=unavailable || busy || queued || (singleOnly && paused);
    $('run').classList.toggle('busy',busy);
    $('run').querySelector('span').textContent=busy?$('state').textContent:
      $('quick').checked?'预览 1 张':$('compare').checked?'对比绘图 · 1 张':
      (paused?'加入暂停队列':'开始绘图')+' · '+n+' 张';
    $('enqueue').querySelector('span').textContent='加入队列 · '+n+' 张';
    $('enqueue').disabled=unavailable || singleOnly || (busy && !active);
    $('notice').textContent=checking || busy?'':reason || (singleOnly && (paused || queued)?
      '预览和对比需先继续并完成队列。':queued?'已有任务，请使用「加入队列」继续添加。':'');
    $('taskList').querySelectorAll('button').forEach(btn=>{
      btn.disabled=disabled || btn.dataset.edge==='true';
    });
    const hint=$('batchHint');
    hint.classList.toggle('caution',full || !valid(n));
    if(singleOnly) hint.textContent='预览和对比仅支持单张。退出这两种模式后可加入队列。';
    else if(!valid(n)) hint.textContent='每批可添加 1 至 8 张。';
    else if(full) hint.textContent='队列最多容纳 32 张，当前还可添加 '+(32-pending)+' 张。';
    else hint.textContent=($('auto').checked?'每张随机种子。':n===1?'使用当前种子。':'从当前种子逐张加 1。')+
      (snapshot?.paused?'队列已暂停，可继续添加。':'逐张生成，换提示词后可再加一批。');
  }

  function notice(text,caution=false){
    $('batchResult').textContent=text;
    $('batchResult').classList.toggle('caution',caution);
  }

  function dialog(title,text,entries=[],button='',action=null){
    $('taskDialogTitle').textContent=title;
    $('taskDialogText').textContent=text;
    $('taskDetails').replaceChildren(...entries.flatMap(([key,value])=>{
      const dt=document.createElement('dt'), dd=document.createElement('dd');
      dt.textContent=key;
      dd.textContent=value;
      return [dt,dd];
    }));
    confirmAction=action;
    $('taskActions').hidden=!action;
    $('taskConfirm').textContent=button;
    $('taskDialog').showModal();
  }

  function details(row){
    const p=row.p;
    const entries=[['任务',row.ticket.slice(0,6)+' · '+(names[row.state] || row.state)],
      ['模型',p.checkpoint],['画布',p.width+' × '+p.height+' · '+p.steps+' 步 · CFG '+p.cfg],
      ['种子',p.seed],['正向',p.positive],['反向',p.negative || '无']];
    if(p.translated) entries.push(['正向预览',p.translated.positive],['反向预览',p.translated.negative || '无']);
    if(row.error) entries.push(['提示',row.error]);
    dialog('批次 '+label(row),'第 '+row.index+' 张，共 '+row.count+' 张',entries);
  }

  function taskRow(row,first,last){
    const item=document.createElement('li'), status=document.createElement('span');
    const description=document.createElement('button'), controls=document.createElement('div');
    item.className='taskRow';
    item.dataset.ticket=row.ticket;
    item.dataset.state=row.state;
    status.className='taskStatus';
    status.textContent=names[row.state] || '核对中';
    if(row.state==='waiting' && row.position) status.textContent+=' · '+row.position;
    description.className='taskDescription';
    description.dataset.action='details';
    description.title='查看任务参数';
    const p=row.p;
    for(const text of [p.positive||'AI 编辑 · 智能填补', '批次 '+label(row)+' · '+row.index+'/'+row.count+' · 种子 '+p.seed]){
      const span=document.createElement('span');
      span.textContent=text;
      description.append(span);
    }
    controls.className='taskButtons';
    function add(action,text,title=text,edge=false){
      const btn=document.createElement('button');
      btn.dataset.action=action;
      btn.dataset.edge=String(edge);
      btn.textContent=text;
      btn.title=title;
      btn.setAttribute('aria-label',title+' · '+label(row)+' 第 '+row.index+' 张');
      controls.append(btn);
    }
    if(waiting(row)){
      add('up','↑','上移',row===first);
      add('down','↓','下移',row===last);
      add('remove','移除');
    }else if(row.state==='done') add('art','看作品');
    else if(row.state==='failed' && p.preset!=='edit') add('retry','重试');
    else if(row.state==='uncertain') add('verify','核对任务');
    item.append(status,description,controls);
    if(row.error){
      const error=document.createElement('span');
      error.className='taskError';
      error.textContent=row.error;
      item.append(error);
    }
    return item;
  }

  function render(data){
    snapshot=data;
    offline=false;
    const rows=data.rows, queue=rows.filter(waiting), activeJob=rows.find(row=>row.ticket===data.active);
    const failed=rows.filter(row=>row.state==='failed').length;
    pending=queue.length+(data.active?1:0);
    $('queueCount').textContent=pending+' / 32';
    $('pauseTasks').textContent=data.paused?'继续队列':'暂停后续';
    $('pauseTasks').dataset.paused=String(data.paused);
    $('queueError').textContent=data.warning || '';
    const summary=[];
    if(data.paused) summary.push(activeJob?'已暂停后续，当前任务继续':'已暂停，核对待提交项后点「继续队列」');
    if(activeJob) summary.push(names[activeJob.state]);
    if(queue.length) summary.push('待提交 '+queue.length+' 张');
    if(failed) summary.push('失败 '+failed+' 张');
    if(!summary.length) summary.push(rows.length?'本轮已结束，点击任务可查看参数':'队列为空，可先暂停，再分批添加不同提示词。');
    const summaryText=summary.join(' · ');
    if($('queueSummary').textContent!==summaryText) $('queueSummary').textContent=summaryText;
    const focus=activeJob || queue[0];
    $('queueProgress').hidden=!focus;
    if(focus){
      const completed=focus.completed ?? rows.filter(row=>row.batch===focus.batch && row.state==='done').length;
      $('queueProgressText').textContent='批次 '+label(focus)+' · 已完成 '+completed+' / '+focus.count;
      $('queueProgressBar').max=focus.count;
      $('queueProgressBar').value=completed;
    }
    // Avoid destroying focus or scroll position on unchanged polling responses.
    const signature=JSON.stringify(rows.map(row=>[row.ticket,row.state,row.position,row.error]));
    if(signature!==lastRows){
      const list=$('taskList'), previous=list.scrollTop;
      const selected=document.activeElement?.closest('#taskList button');
      const ticket=selected?.closest('li').dataset.ticket;
      list.replaceChildren(...rows.map(row=>taskRow(row,queue[0],queue[queue.length-1])));
      const match=[...list.children].find(item=>item.dataset.ticket===ticket);
      if(match) [...match.querySelectorAll('button')].find(btn=>btn.dataset.action===selected.dataset.action)?.focus({preventScroll:true});
      list.scrollTop=previous;
      lastRows=signature;
    }
    if(unanswered && rows.some(row=>row.batch===unanswered.request_id)){
      notice('已核对批次 '+unanswered.request_id.slice(0,6)+'，无需重复添加。');
      unanswered=null;
    }
    available();
    taskUpdated(data);
  }

  async function refresh(){
    if(blocked() || writing || reading) return;
    reading=true;
    const seq=++sequence, rev=revision;
    try{
      const data=await request('tasks',{revision:rev});
      if(seq===sequence && rev===revision && !blocked()) render(data);
    }catch(err){
      if(seq!==sequence || rev!==revision || blocked()) return;
      if(err.status===409) return conflict(err);
      offline=true;
      $('queueError').textContent='队列状态暂时不可用，正在重新连接。';
      available();
    }finally{
      if(seq===sequence) reading=false;
    }
  }

  async function send(path,payload){
    if(blocked() || writing || offline || !snapshot) return;
    const seq=++sequence, rev=revision;
    writing=true;
    reading=false;
    available();
    let failed=false;
    try{
      const data=await request(path,{...payload,revision:rev},20000);
      if(seq!==sequence || rev!==revision || blocked()) return;
      if(path==='enqueue'){
        unanswered=null;
        notice('已加入 '+payload.count+' 张 · 批次 '+payload.request_id.slice(0,6));
        $('queueBody').hidden=false;
        $('taskToggle').setAttribute('aria-expanded','true');
      }
      render(data);
      if(path==='enqueue' && matchMedia('(max-width: 850px)').matches){
        $('taskQueue').scrollIntoView({block:'center'});
      }
    }catch(err){
      if(seq!==sequence || rev!==revision || blocked()) return;
      failed=true;
      if(!err.status && path==='enqueue') unanswered=payload;
      offline=true;
      message(err.message+(!err.status?' 操作结果未确认，请先核对队列，避免重复提交。':''));
    }finally{
      if(seq===sequence){
        writing=false;
        available();
        if(failed) refresh();
      }
    }
  }

  function submitDrawing(event){
    const primary=event.currentTarget===$('run');
    if(event.detail>1 || event.currentTarget.disabled || $('taskDialog').open || !validateForm()) return;
    const n=count();
    // Only immediate single shots use the original status/recovery monitor.
    if(primary && n===1 && !snapshot.paused) return generateSingle();
    const p=values();
    if(!valid(n) || pending+n>32) return message('每批 1 至 8 张，队列最多容纳 32 张。');
    const same=unanswered && unanswered.count===n && JSON.stringify(unanswered.p)===JSON.stringify(p);
    const request_id=same?unanswered.request_id:
      Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join('');
    const confirm=n>1 || risky(p,n);
    const submit=()=>{
      flush();
      return send('enqueue',{request_id,p,count:n,confirm});
    };
    if(confirm) dialog('确认加入队列？',n+' 张 · '+p.width+' × '+p.height+' · 每张 '+p.steps+' 步。'+
      (snapshot.paused?'队列已暂停，继续后逐张生成。':'将逐张生成。')+
      (risky(p,n)?'分辨率较高，显存紧张时建议先选择省显存档。':''),[],'确认加入',submit);
    else submit();
  }

  function operate(action,ticket='',confirm=false){
    return send('task',{action,ticket,confirm});
  }
  $('run').onclick=$('enqueue').onclick=submitDrawing;
  $('batchCount').onchange=available;
  $('auto').addEventListener('input',available);
  $('pauseTasks').onclick=()=>operate(snapshot.paused?'resume':'pause');
  $('taskToggle').onclick=()=>{
    $('queueBody').hidden=!$('queueBody').hidden;
    $('taskToggle').setAttribute('aria-expanded',String(!$('queueBody').hidden));
  };
  $('taskDialog').onclose=()=>{if(!$('taskDialog').open) confirmAction=null;};
  $('taskConfirm').onclick=()=>{
    const action=confirmAction;
    confirmAction=null;
    $('taskDialog').close();
    if(action) action();
  };
  $('taskList').onclick=e=>{
    const btn=e.target.closest('button');
    if(!btn || btn.disabled || !snapshot) return;
    const ticket=btn.closest('li').dataset.ticket;
    const row=snapshot.rows.find(item=>item.ticket===ticket);
    if(!row) return;
    const action=btn.dataset.action;
    if(action==='details') return details(row);
    if(action==='art') return window.gallery.open(ticket);
    if(action==='verify') return recover();
    if(action==='retry'){
      const p=row.p;
      return dialog('重试这张失败的任务？','将原参数和种子重新加入队尾。请先核对 ComfyUI 历史和输出目录，避免重复生成。'+
        (risky(p,1)?' 该尺寸可能占用较多显存。':''),
        [['批次',label(row)+' · 第 '+row.index+' 张'],['种子',p.seed],['画布',p.width+' × '+p.height]],
        '确认重试',()=>operate(action,ticket,true));
    }
    if(action==='remove') return dialog('移除未提交任务？','仅从本机队列移除此项，不会删除图片或中止已提交的任务。',
      [['批次',label(row)+' · 第 '+row.index+' 张'],['种子',row.p.seed]],'确认移除',()=>operate(action,ticket));
    operate(action,ticket);
  };

  function clear(){
    ++sequence;
    unanswered=snapshot=confirmAction=null;
    writing=reading=offline=false;
    pending=0;
    lastRows='';
    $('taskDialog').close();
    $('taskDetails').replaceChildren();
    $('taskDialogTitle').textContent=$('taskDialogText').textContent='';
    $('taskList').replaceChildren();
    $('queueCount').textContent='0 / 32';
    $('pauseTasks').textContent='暂停后续';
    $('pauseTasks').dataset.paused='false';
    $('queueProgress').hidden=true;
    $('queueProgressText').textContent=$('queueSummary').textContent=$('queueError').textContent='';
    notice('');
    available();
  }
  window.tasks={refresh,clear,available};
})();
