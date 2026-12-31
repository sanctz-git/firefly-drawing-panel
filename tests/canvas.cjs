'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const camera=require('../web/canvas.js');
test('画布缩放始终锚定鼠标下的源像素',()=>{
  for(const k of [.1,.7,1,2,16,100]){
    const v={x:-82,y:73.5,k:.75};
    const next=camera.zoom(v,150,179,k);
    const a=camera.point(v,150,179),b=camera.point(next,150,179);
    assert.ok(Math.hypot(a[0]-b[0],a[1]-b[1])<1e-9);
  }
});
test('平移后的画布边缘与负坐标',()=>{
  const v={x:300,y:-22,k:1.5};
  assert.deepEqual(camera.point(v,300,-22),[0,0]);
  assert.deepEqual(camera.point(v,600,8),[200,20]);
  assert.deepEqual(camera.point(v,150,8),[-100,20]);
});
