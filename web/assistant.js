'use strict';
(() => {
  const rules=Optimizer;
  const model=()=>$('checkpoint').value;
  const target=()=>$('targetStyle').value;
  const comparing=()=>$('compare').checked;
  const quick=()=>$('quick').checked;
  const draft=()=>({positive:$('afterPos').value,negative:$('afterNeg').value});
  const fields={}, controls=$('controls');
  let previous=null, redo=false, autoBefore=false, source=null, compiled=null, tagsChanged=false;
  function advice(){
    const [w,h]=dims();
    return rules.recommend(model(),health?.checkpoints||[],target()||rules.intent(prompts().positive),w,h);
  }
  function refresh(){
    if(!sizes) return;
    const r=advice(), cfg=+$('cfg').value;
    $('recommendation').textContent=r.name+' · '+r.size.join(' × ')+' · CFG '+r.cfg+' · '+r.steps+' 步';
    $('rationale').textContent=r.hint+' 参数建议按当前画幅方向取约百万像素。';
    $('useModel').hidden=!r.alternative;
    $('useModel').textContent=r.alternative?'切换到 '+r.alternative:'';
    const english=translated();
    const notes=rules.warnings(prompts(),model(),cfg,target(),english);
    if(english) notes.push(...rules.warnings(english,model(),cfg,target()));
    const text=[...new Set(notes)].join('\n');
    if($('promptIssues').innerText!==text){
      $('promptIssues').replaceChildren(...[...new Set(notes)].map(note=>{
        const li=document.createElement('li');
        li.textContent=note;
        return li;
      }));
    }
    $('seed').disabled=comparing()||$('auto').checked;
    $('auto').disabled=$('random').disabled=comparing();
    const hints=[];
    if(comparing()) hints.push('锁定种子 '+$('seed').value+'。先画原版，再应用优化。每次只画一张。');
    if(quick() && !sizeProblem()) hints.push('本次 '+r.preview.join(' × ')+'，最多 16 步。保留正式尺寸和步数，放大后构图可能变化。');
    $('modeNote').textContent=hints.join(' ');
    if(!busy) $('run').querySelector('span').textContent=quick()?'预览 1 张':comparing()?'对比绘图 · 1 张':'开始绘图';
  }

  // Only change the single request snapshot. Never edit the draft or enqueue a second run.
  function prepare(p){
    if(quick()){
      [p.width,p.height]=advice().preview;
      p.steps=Math.min(16,p.steps);
      p.custom=true;
    }
  }
  function forget(){
    previous=null;
    redo=false;
    $('undoPrompt').hidden=true;
    $('assistStatus').textContent='';
  }
  function clear(){
    forget();
    if(comparing()) $('auto').checked=autoBefore;
    $('compare').checked=$('quick').checked=false;
    $('batchCount').value='1';
    $('targetStyle').value='';
    $('editor').close();
    clearEditor();
  }
  $('useSettings').onclick=()=>{
    const r=advice();
    $('cfg').value=r.cfg;
    $('steps').value=r.steps;
    restoreSize({width:r.size[0],height:r.size[1]});
    changed();
  };
  $('useModel').onclick=()=>{
    const name=advice().alternative;
    if(!name) return;
    $('checkpoint').value=name;
    $('checkpoint').onchange();
    changed();
  };
  $('targetStyle').onchange=refresh;
  $('compare').onchange=()=>{
    if(comparing()){
      if(!$('seed').value || !$('seed').checkValidity()){
        $('compare').checked=false;
        return message('请先填写有效的种子。');
      }
      autoBefore=$('auto').checked;
      $('auto').checked=false;
    }else $('auto').checked=autoBefore;
    update();
    available();
    changed();
  };
  $('quick').onchange=available;
  for(const [key,label] of Object.entries(rules.labels)){
    const box=document.createElement('label');
    box.textContent=label;
    const input=document.createElement('textarea');
    input.id='tag-'+key;
    input.maxLength=3000;
    input.rows=2;
    input.spellcheck=false;
    fields[key]=input;
    box.append(input);
    $('tagFields').append(box);
    input.oninput=()=>{
      tagsChanged=true;
      if(!edited()) compile();
      $('parseNotes').textContent=edited()?'已保留手写草稿。要采用标签变更，请按标签重新生成。':'草稿已随标签更新。';
    };
  }
  function sample(){return rules.examples[+$('safeSample').value];}
  $('safeSample').onchange=()=>{$('sampleText').textContent=sample();};
  $('copySample').onclick=async()=>{
    try{
      await navigator.clipboard.writeText(sample());
      $('sampleText').textContent='已复制 · '+sample();
    }catch{
      $('sampleText').textContent=sample();
      const range=document.createRange();
      range.selectNodeContents($('sampleText'));
      getSelection().removeAllRanges();
      getSelection().addRange(range);
    }
  };
  function validateDraft(){
    const p=draft();
    const error=!p.positive.trim()?'请填写正向草稿。':
      p.positive.length>3000||p.negative.length>3000?'每栏限 3000 字符，请精简草稿。':'';
    $('draftIssues').textContent=[error,...rules.warnings(p,model(),+$('cfg').value,target())].filter(Boolean).join(' ');
    $('applyPrompt').disabled=!!error;
  }
  function compile(){
    const data=Object.fromEntries(Object.entries(fields).map(([k,input])=>[k,input.value]));
    compiled=rules.render(data);
    $('afterPos').value=compiled.positive;
    $('afterNeg').value=compiled.negative;
    validateDraft();
  }
  function parse(p){
    const result=rules.parse(p,model(),target());
    for(const [key,value] of Object.entries(result.fields)) fields[key].value=value;
    $('parseNotes').textContent=result.notes.join(' ')||'可改上方标签后重新生成，也可直接编辑下方草稿。';
    tagsChanged=false;
    compile();
  }
  function edited(){
    return compiled && (compiled.positive!==draft().positive || compiled.negative!==draft().negative);
  }
  $('compile').onclick=()=>{
    if(edited() && !confirm('按上方标签生成会替换下方手写草稿，继续吗？')) return;
    compile();
    $('parseNotes').textContent='草稿已更新，请核对正反向。';
  };
  $('loadSample').onclick=()=>{
    if((edited() || tagsChanged) && !confirm('试用示例会替换本窗口的草稿，继续吗？')) return;
    parse({positive:sample(),negative:source.negative});
  };
  $('afterPos').oninput=$('afterNeg').oninput=validateDraft;
  $('addNegative').onclick=()=>{
    const p=draft();
    const addition=rules.baseNegative(p.positive);
    const manual=edited();
    $('afterNeg').value=rules.append(p.negative,addition);
    fields.negative.value=rules.append(fields.negative.value,addition);
    if(!manual) compiled=draft();
    tagsChanged=true;
    validateDraft();
  };
  function capture(){
    return {...prompts(),translate:$('translate').checked,translated:translated()};
  }
  function clearEditor(){
    source=compiled=null;
    for(const el of Object.values(fields)) el.value='';
    $('afterPos').value=$('afterNeg').value='';
    for(const id of ['beforeText','draftIssues','parseNotes','editorModel']) $(id).textContent='';
  }
  $('editor').onclose=clearEditor;
  $('optimize').onclick=()=>{
    source=capture();
    $('editorModel').textContent=advice().name+' · 按逗号分词，保留未知词。应用前不会修改画面描述。';
    $('safeSample').onchange();
    $('beforeText').textContent='正向\n'+source.positive+'\n\n反向\n'+(source.negative||'无')+
      (source.translated?'\n\n当前英文\n'+source.translated.positive+'\n'+source.translated.negative:'');
    $('applyHint').textContent=containsChinese(source)?'应用到英文预览，保留中文原文':'应用到正反向输入框';
    parse(source);
    $('editor').showModal();
    $('editor').scrollTop=0;
  };
  function setPrompts(next){
    previous=capture();
    $('pos').value=next.positive;
    $('neg').value=next.negative;
    $('translate').checked=next.translate;
    sync(next);
    $('undoPrompt').hidden=false;
    $('undoPrompt').textContent=redo?'重新应用':'撤销优化';
    $('assistStatus').textContent=redo?'已恢复优化前内容。':next.translated?'已应用到英文预览，绘图使用预览。':'已应用到提示词。';
    available();
    changed();
  }
  $('applyPrompt').onclick=()=>{
    if(stale || savingPrivacy || !source) return;
    redo=false;
    const p=draft();
    setPrompts(containsChinese(source)?{...source,translate:true,translated:p}:
      {...p,translate:source.translate && !containsChinese(p)});
    $('editor').close();
  };
  $('undoPrompt').onclick=()=>{
    if(!previous) return;
    redo=!redo;
    setPrompts(previous);
  };
  controls.addEventListener('input',e=>{
    if(['pos','neg','translate','positiveEn','negativeEn'].includes(e.target.id)) forget();
    refresh();
  });
  controls.addEventListener('click',e=>{
    if(e.target.closest('#example,#styles button,#composition button,[data-p],#retranslate,#cancelTranslation')) forget();
    refresh();
  });
  window.assistant={refresh,prepare,clear};
})();
