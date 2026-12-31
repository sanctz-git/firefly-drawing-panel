'use strict';
// Pure, offline rules shared by the editor, live diagnostics and Node tests.
const Optimizer = (() => {
  const labels={count:'主体数量',person:'人物与年龄',look:'外观与动作',scene:'场景',frame:'构图',
    light:'光照',style:'风格',other:'保留原词 / 标签',negative:'反向'};
  const styles={anime:'anime illustration',photo:'photorealistic',semi:'semi-realistic illustration'};
  const examples=[
    '只有一个人，18岁少女，黑色短发，蓝色外套，湖边，半身，柔光，写实',
    '单人，28岁成年女性，银发，蓝眼睛，白色连衣裙，森林，半身，逆光，二次元',
    '无人，山间湖泊，松林，倒影，远景，日落，半写实'
  ];
  const terms=new Map();
  function define(group,rows){
    for(const [original,value] of rows){
      for(const name of [...original.split('|'),value]) terms.set(name.toLowerCase(),[group,value]);
    }
  }
  define('count',[
    ["只有一个人|只有一人|一个人|一人|单人|单人照|solo|only one person|one person|there's only one person",'solo'],
    ['两个人|两人|双人|2人','two people'],['三人|三个人|3人','three people'],
    ['无人|没有人|没有人物|无人物|不要人物|no people','no humans'],['多人|人群','crowd']
  ]);
  define('person',[['成年女性|成年女人|成年女子|成年女士|成年女孩','adult woman'],
    ['成年男性|成年男人|成年男子|成年男士','adult man'],['女人|女性|女子|女士','woman'],
    ['男性|男子|男人|男士','man'],['少女|女孩','girl'],['少年|男孩','boy']]);
  define('look',[['黑色短发|黑短发','short black hair'],['黑色长发|黑长发','long black hair'],
    ['黑发|黑色头发','black hair'],['银发','silver hair'],['银色长发','long silver hair'],['长发','long hair'],['短发','short hair'],
    ['棕发','brown hair'],['金发','blonde hair'],['蓝眼睛|蓝眼|蓝瞳','blue eyes'],['眼镜','glasses'],
    ['蓝色外套|蓝色夹克','blue jacket'],['白衬衫|白色衬衫','white shirt'],['白裙|白色连衣裙','white dress'],
    ['微笑|面带微笑','smiling'],['站立','standing'],['坐着','sitting'],['看向镜头','looking at viewer']]);
  define('scene',[['湖畔|湖边','by a lake'],['山间湖泊|山湖','mountain lake'],['森林|树林','forest'],
    ['松林','pine forest'],['倒影','reflections'],['雪山','snowy mountains'],['海边','seaside'],
    ['城市街道|街道','city street'],['咖啡馆','cafe'],['室内','indoors'],['白色背景','white background'],
    ['简单背景|纯色背景','simple background'],['夜晚','night'],['天空','sky'],['花园','garden']]);
  define('frame',[['特写|面部特写','close-up'],['半身|半身像|半身照','upper body'],['全身|全身照','full body'],
    ['居中|居中构图','centered composition'],['远景','wide shot'],['人像|肖像','portrait'],['正面','front view'],
    ['侧面','side view'],['全景','panoramic view'],['拼贴|拼贴图','collage'],['分屏','split screen']]);
  define('light',[['柔光|柔和光线','soft lighting'],['自然光','natural light'],['逆光','backlighting'],
    ['日落|夕阳','sunset'],['清晨','early morning'],['黄昏','dusk'],['月光','moonlight'],['暖光','warm light']]);
  define('style',[['写实|写实风格|真实照片|照片级写实|摄影|写实摄影',styles.photo],
    ['二次元|动漫|动漫风格|动画风格|日系动漫|动漫风|anime',styles.anime],
    ['半写实|半写实风格|半写实插画',styles.semi],['水彩','watercolor'],['油画','oil painting'],['赛璐璐','cel shading']]);
  define('other',[['重复人物|重复的人物','duplicate person'],['多余的人|其他人','extra people'],
    ['重复人脸|多张脸','duplicate face'],['多余肢体|多余的肢体','extra limbs'],
    ['多余手指','extra fingers'],['模糊','blurry'],['文字','text'],['水印','watermark']]);

  function family(name=''){
    const file=name.split(/[\\/]/).pop().toLowerCase();
    if(/refiner|lightning|turbo|hyper|inpaint|lcm/.test(file)) return 'unknown';
    if(/illustrious/.test(file)) return 'ill';
    if(/sd[_ -]?xl[_ -]?base|^sdxl\./.test(file)) return 'xl';
    return 'unknown';
  }
  const profiles={
    ill:{name:'Illustrious XL',hint:'偏动漫插画，优先用简短标签。写实人像可先试 SDXL Base。',cfg:5,steps:26},
    xl:{name:'SDXL Base',hint:'通用底模，适合尝试照片或半写实描述。明确主体和场景，写实细节仍需试图。',cfg:6,steps:28},
    unknown:{name:'未识别模型',hint:'文件名不足以判断能力。请核对架构和模型说明，以下仅供常规 XL 参考。',cfg:5.5,steps:28}
  };
  function recommend(name,installed,target,w,h){
    const key=family(name), profile=profiles[key];
    const prefer=target==='anime'?'ill':target==='photo'?'xl':null;
    const alternative=prefer && prefer!==key ? installed.find(n=>family(n)===prefer) : null;
    const ratio=w/h;
    const wide=ratio>1.15, tall=ratio<.87;
    const size=wide?[1216,832]:tall?[832,1216]:[1024,1024];
    const bounds=wide?[832,576]:tall?[576,832]:[704,704];
    const preview=bounds.map((limit,i)=>Math.min(limit,Math.floor((i?h:w)/64)*64));
    return {...profile,key,alternative,size,preview,cfg:target==='semi' && key!=='unknown'?5.5:profile.cfg};
  }

  // Keep nested weights and resource names opaque, including commas inside them.
  const opaque=/<[^<>\r\n]+>|__[^_\r\n]+(?:_[^_\r\n]+)*__|embedding:[^\s,，、。！？；:()\[\]{}<>]+/gi;
  function split(text){
    const parts=[], stack=[];
    let buf='';
    const push=()=>{if(buf.trim()) parts.push(buf.trim());buf='';};
    for(const token of text.match(new RegExp(opaque.source+'|[\\s\\S]','gi'))||[]){
      if(['(','[','{'].includes(token)) stack.push({'(':')','[':']','{':'}'}[token]);
      else if(token===stack.at(-1)) stack.pop();
      if(!stack.length && /^[,，、;；。\n]$/.test(token) && !buf.endsWith('\\')) push();
      else buf+=token;
    }
    push();
    return parts;
  }
  const clean=s=>s.replace(opaque,'').replace(/_/g,' ');
  const typo=/\b\d+\s*(?:girls?|boys?|women|men)\s+of\s+age\b/i;
  const deny=/^(?:不要出现|不要有|不要|避免|排除|不想要|不需要|没有|禁止|不画|别画|不含|无|(?:no|not|without|avoid)\s+)\s*(.+)$/i;
  const absent=/无人|没有人物?|无人物|不要人物|\bno (?:humans?|people)\b/i;
  const single=/单人|一个人|一人|\b(?:solo|one (?:person|adult woman|adult man)|1girl|1boy)\b/i;
  const many=/双人|[两二三四五六七八九]人|多人|人群|\b(?:[2-9]|\d{2,}|two|three)\s*(?:girls?|boys?|women|men|people)\b|\bcrowd\b/i;
  function styleOf(s){
    if(/半写实|semi[- ]?realistic/i.test(s)) return 'semi';
    if(/写实|摄影|照片|photo(?:graph\w*|real\w*)?|\brealistic\b/i.test(s)) return 'photo';
    if(/动漫|二次元|赛璐璐|\banime\b|cel shading|animation style/i.test(s)) return 'anime';
    return '';
  }
  function intent(text){
    return split(clean(text)).filter(s=>!deny.test(s)).map(styleOf).find(Boolean)||'';
  }
  function warnings({positive,negative},model,cfg,target='',preview=null){
    const notes=[], raw=clean(positive), parts=split(raw);
    const pos=parts.filter(s=>!deny.test(s)||absent.test(s)).join(', ');
    const neg=clean(negative);
    const desired=new Set([...split(pos).map(styleOf),target].filter(Boolean));
    const excluded=split(neg).map(styleOf).filter(Boolean);
    if(typo.test(raw+' '+neg) || typo.test(clean(preview?.positive||'')+' '+clean(preview?.negative||'')) ||
       (/\d+\s*岁/.test(raw) && /\b\d{2,}\s*(?:girls|boys|women|men)\b/i.test(clean(preview?.positive||''))))
      notes.push('疑似年龄误译成人数。请核对英文，成年人物可写 adult woman aged 18。');
    if(preview && /写实/.test(raw) && /\bthe truth\b/i.test(clean(preview.positive)))
      notes.push('「写实」疑似误译为 The truth，建议改用 photorealistic。');
    if(parts.some(s=>deny.test(s)&&!absent.test(s))) notes.push('正向含否定句，建议把要排除的对象放到反向栏。');
    if(split(neg).some(s=>deny.test(s))) notes.push('反向中含否定句，可能造成双重否定，建议直接写要排除的内容。');
    if((single.test(pos)&&many.test(pos)) || (absent.test(pos)&&/单人|一个人|人物肖像|成年[男女]|solo|1girl|1boy|\b(?:woman|man)\b/i.test(pos)))
      notes.push('主体数量互相矛盾，请统一单人、多人或无人。');
    if(/全身|full body/i.test(pos)&&/特写|半身|close-up|upper body/i.test(pos)) notes.push('全身与半身或特写冲突，请选一种景别。');
    if(desired.size>1) notes.push('正向包含不同风格，请确认是否需要混合。');
    const denied=new Set(split(neg).map(s=>s.toLowerCase()));
    if(excluded.some(s=>desired.has(s))||split(pos).some(s=>denied.has(s.toLowerCase())))
      notes.push('正反向同时要求和排除相同内容，请核对反向词。');
    if(family(model)==='ill' && (desired.has('photo')||excluded.includes('anime')))
      notes.push('Illustrious 偏二次元。写实或反向排除动漫可能与模型倾向冲突，可试 SDXL Base。');
    if(family(model)==='xl' && desired.has('anime')) notes.push('SDXL Base 是通用底模，二次元可优先试 Illustrious。');
    if(cfg>=8) notes.push('CFG 偏高，可能出现过饱和或硬边。常规 XL 可先试 5–6。');
    return notes;
  }
  function append(text,addition){
    const seen=new Set(split(text).map(x=>x.toLowerCase()));
    return [text,...split(addition).filter(s=>!seen.has(s.toLowerCase()))].filter(Boolean).join(', ');
  }
  function baseNegative(positive){
    const s=clean(positive);
    const items=['blurry','watermark'];
    if(!/拼贴|分屏|collage|split screen|comic|多格/i.test(s)) items.push('collage','split screen');
    if(!absent.test(s)){
      items.push('bad anatomy','extra limbs','extra fingers','duplicate face');
      if(single.test(s)&&!many.test(s)) items.push('duplicate person','extra people');
    }
    return items.join(', ');
  }

  function parse({positive,negative},model,target=''){
    const ill=family(model)==='ill';
    const groups=Object.fromEntries(Object.keys(labels).map(k=>[k,[]]));
    const notes=[];
    function add(key,value){groups[key].push(value);}
    function classify(s){
      const known=terms.get(s.toLowerCase());
      if(known) return known;
      const age=s.match(/^([0-9０-９]{1,3})\s*周?[岁歲](?:的)?\s*(成年女性|成年男性|少女|女孩|女生|女性|女人|女士|女子|少年|男孩|男生|男性|男人|男子|男士)?$/);
      if(age){
        const n=Number(age[1].normalize('NFKC'));
        if(!age[2]) return ['person','aged '+n];
        const female=age[2].includes('女');
        const subject=n>=18?(female?'adult woman':'adult man'):(female?'girl':'boy');
        return ['person',subject+' aged '+n];
      }
      return ['other',s];
    }
    const barrier=/\b(?:BREAK|AND)\b|[\r\n]/;
    if(barrier.test(positive)){
      add('other',positive);
      notes.push('检测到分段或换行，保留原顺序，请手动核对。');
    }else for(const part of split(positive)){
      const prefix=part.match(/^(只有一个人|一个人|一位|单人)\s*(?=(?:[0-9０-９]{1,3}\s*岁|成年[男女]))/);
      const s=prefix?part.slice(prefix[0].length):part;
      if(prefix) add('count','solo');
      const mistake=s.match(/^(\d{2})\s+(girls|boys|women|men) of age$/i);
      if(mistake && +mistake[1]>=18 && single.test(clean(positive))){
        add('person',(/girls|women/i.test(mistake[2])?'adult woman':'adult man')+' aged '+mistake[1]);
        notes.push('根据单人限定，将「'+s+'」暂按年龄理解，请核对。');
        continue;
      }
      const excluded=s.match(deny);
      if(excluded && !terms.has(s.toLowerCase())){
        const [key,value]=classify(excluded[1]);
        if(terms.has(excluded[1].toLowerCase()) || /^[\w -]+$/.test(value)){
          add('negative',value==='solo'?'single person':value);
          notes.push('已将「'+s+'」移到反向草稿，请核对。');
        }else add('other',s);
      }else add(...classify(s));
    }
    const originalNeg=barrier.test(negative)?negative:split(negative).map(s=>classify(s)[1]).join(', ');
    const moved=groups.negative.join(', ');
    groups.negative=[append(originalNeg,moved)];
    if(target && !groups.style.includes(styles[target]) && !barrier.test(positive)) add('style',styles[target]);
    const solo=groups.count.length===1 && groups.count[0]==='solo';
    const person=groups.person[0]||'';
    if(solo && groups.person.length===1 && /^(adult )?(woman|man|girl|boy)\b/.test(person)){
      if(ill){
        if(!/\b1(?:girl|boy)\b/i.test(clean(positive))) groups.count.unshift(/woman|girl/.test(person)?'1girl':'1boy');
      }else{
        groups.count=[];
        groups.person[0]='one '+person;
      }
    }else if(!ill && solo) groups.count=['one person'];
    if(!ill){
      groups.style=groups.style.map(s=>s===styles.photo?'realistic photograph':s);
      groups.frame=groups.frame.map(s=>s==='upper body'?'waist-up portrait':s);
    }
    if(groups.other.some(s=>/[\u3400-\u9fff]/.test(clean(s))) || /[\u3400-\u9fff]/.test(clean(originalNeg)))
      notes.push('未识别的中文已保留，可手动修改或参考本机翻译。');
    const fields=Object.fromEntries(Object.entries(groups).map(([k,v])=>[k,v.join(', ')]));
    return {fields,notes};
  }
  function render(fields){
    const positive=Object.keys(labels).filter(k=>k!=='negative').map(k=>fields[k].trim()).filter(Boolean).join(', ');
    return {positive,negative:fields.negative};
  }
  return {labels,examples,family,recommend,parse,render,warnings,append,baseNegative,intent,split};
})();
if(typeof module!=='undefined') module.exports=Optimizer;
