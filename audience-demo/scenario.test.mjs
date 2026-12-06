import test from 'node:test';
import assert from 'node:assert/strict';
import { changeIntent, startScene } from './scenario.mjs';
import { disclosure, phase, respond, setGrant } from './model.mjs';

test('独立同意后才开放各自获准字段；撤销使旧同意失效', () => {
  let scene = startScene();
  assert.equal(phase(scene),'quiet');
  scene = changeIntent(scene);
  assert.equal(phase(scene),'offered');
  scene = respond(scene,'accepted');
  assert.deepEqual(disclosure(scene,'B'),[]);
  scene = setGrant({ ...scene, active:'B' },'address',false);
  scene = respond(scene,'accepted');
  assert.equal(phase(scene),'connected');
  assert.deepEqual(disclosure(scene,'B'),['周野']);
  scene = setGrant(scene,'preview',false);
  assert.equal(phase(scene),'quiet');
  assert.deepEqual(disclosure(scene,'A'),[]);
  assert.equal(phase(setGrant(scene,'preview',true)),'offered');
});
test('拒绝结束此次机会，另一位仍无法接受；新浏览器从空状态开始', () => {
  const declined = respond(changeIntent(startScene()),'declined');
  assert.equal(phase(respond({ ...declined, active:'B' },'accepted')),'quiet');
  assert.deepEqual(disclosure(declined,'B'),[]);
  assert.equal(phase(startScene()),'quiet');
});
