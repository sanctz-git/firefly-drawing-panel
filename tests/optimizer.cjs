'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const o=require('../web/optimizer');
const ill='folder\\Illustrious-XL-v1.0.safetensors', xl='sd_xl_base_1.0.safetensors';
const form=(positive,negative='')=>({positive,negative});
const edit=(s,m=ill,n='',target='')=>o.render(o.parse(form(s,n),m,target).fields);
const warnings=(s,n='',preview='')=>o.warnings(form(s,n),ill,9,'',form(preview)).join(' ');

test('年龄不变成人数，按模型表达成年主体',()=>{
  const input=o.examples[0];
  assert.match(edit(input).positive,/^1girl, solo, adult woman aged 18, short black hair/);
  assert.match(edit(input,xl).positive,/^one adult woman aged 18, .*waist-up portrait.*realistic photograph/);
  assert.match(edit('一位２８岁成年男性').positive,/1boy, solo, adult man aged 28/);
  assert.equal(edit('16岁女孩').positive,'girl aged 16');
  assert.equal(edit('18岁').positive,'aged 18');
});
test('不把镜头、种子或不明数字解释为人数',()=>{
  assert.equal(edit('35mm, 18, 20261231, 2 cats').positive,'35mm, 18, 20261231, 2 cats');
  assert.doesNotMatch(edit('两个人，18岁女性').positive,/solo|1girl/);
  assert.doesNotMatch(edit('无人，山湖').positive,/woman|girl|solo/);
});
test('单人误译提供年龄草稿，真实数量和已有标签不重写',()=>{
  assert.match(edit("There's only one person, 18 Girls of age").positive,/^1girl, solo, adult woman aged 18$/);
  assert.equal(edit('18 girls').positive,'18 girls');
  assert.equal(edit('18 Girls of age').positive,'18 Girls of age');
  assert.equal(edit('1girl, solo, adult woman').positive.match(/1girl/g).length,1);
  assert.match(warnings('单人','不要多人'),/双重否定/);
});
test('保留资源、权重、换行、未知专名和分段顺序',()=>{
  const text='<lora:星火,18岁少女:0.6>, __随机_猫__, embedding:湖.pt, ((a,b):1.2), [光:水:0.5], 未知蓝莲';
  assert.equal(edit(text).positive,text);
  assert.equal(edit('湖边 BREAK 单人').positive,'湖边 BREAK 单人');
  assert.equal(edit('湖边\n单人').positive,'湖边\n单人');
  assert.doesNotMatch(warnings('__双人__，单人，<lora:写实:0.5>'),/模型倾向|矛盾/);
});
test('否定词移至反向草稿，含糊否定原样保留',()=>{
  assert.deepEqual(edit('湖边，不要多人，避免水印，without glasses',xl,'blur'),
    form('by a lake','blur, crowd, watermark, glasses'));
  assert.equal(edit('不要人物').positive,'no humans');
  assert.match(edit('不要随便换掉花瓶').positive,/不要随便/);
  assert.match(warnings('单人，不要多人'),/否定/);
  assert.doesNotMatch(warnings('单人，不要多人'),/矛盾/);
});
test('旧翻译、模型倾向、风格、构图、数量和高 CFG 分别提醒',()=>{
  const notes=warnings('单人，双人，写实，18岁少女，特写，全身','动漫风格','18 Girls of age, The truth');
  for(const fragment of ['年龄','The truth','倾向','景别','矛盾','CFG']) assert.ok(notes.includes(fragment));
  assert.match(warnings('动漫','anime'),/正反向/);
  assert.doesNotMatch(warnings('半写实'),/倾向/);
});
test('推荐只引用在用列表，未知和加速模型不冒充底模',()=>{
  assert.equal(o.family('SDXL-Lightning.safetensors'),'unknown');
  assert.equal(o.family('illustrious/custom.safetensors'),'unknown');
  assert.equal(o.recommend(ill,[ill],'photo',1024,1536).alternative,undefined);
  assert.equal(o.recommend(ill,[ill,xl],'photo',1024,1536).alternative,xl);
  assert.equal(o.recommend(xl,[ill,xl],'anime',1024,1024).alternative,ill);
  assert.equal(o.intent('不要动漫，写实'),'photo');
  assert.equal(o.intent('半写实'),'semi');
});
test('参数为常规 XL 起点，预览不超过 50 万像素',()=>{
  for(const [model,cfg,steps] of [[ill,5,26],[xl,6,28],['custom',5.5,28]]){
    for(const [w,h] of [[384,2048],[2048,384],[1024,1024]]){
      const r=o.recommend(model,[],'',w,h);
      assert.equal(r.cfg,cfg);
      assert.equal(r.steps,steps);
      assert.ok(r.preview[0]*r.preview[1]<=500000);
      assert.ok(r.size[0]*r.size[1]<=1048576);
      for(const n of [...r.preview,...r.size]) assert.equal(n%64,0);
    }
  }
});
test('基础反向保留自定义词，不排斥多人或拼贴意图',()=>{
  assert.match(o.baseNegative('单人'),/duplicate person/);
  assert.doesNotMatch(o.baseNegative('双人，拼贴'),/extra people|collage/);
  assert.doesNotMatch(o.baseNegative('无人'),/limbs/);
  assert.equal(o.append('私人标签, Blurry','blurry, extra fingers'),'私人标签, Blurry, extra fingers');
});
