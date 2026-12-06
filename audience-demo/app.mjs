import { demo, disclosure, other, phase, respond, setGrant } from './model.mjs';
import { changeIntent, startScene } from './scenario.mjs';

const key = 'overlap.audience.soundwalk.v1';
const el = document.querySelector('#story');
const grantNames = { match:'允许用演示线索发现连接', preview:'允许对方看到匿名摘要', alias:'双方同意后分享称呼', address:'双方同意后分享示例邮箱' };
const replies = { pending:'待确认', accepted:'已接受', declined:'已拒绝', later:'已暂缓' };
let state = restore();
let editing = false;
let permissionOpen = false;
let resetOpen = false;

function restore() {
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (!saved || !['A','B'].includes(saved.active)) return startScene();
    let next = startScene();
    if (saved.open === true) next = changeIntent(next);
    for (const id of ['A','B']) {
      for (const grant of Object.keys(grantNames)) {
        if (typeof saved.grants?.[id]?.[grant] !== 'boolean') return startScene();
        next = setGrant({ ...next, active:id }, grant, saved.grants[id][grant]);
      }
      if (!Object.hasOwn(replies,saved.replies?.[id])) return startScene();
    }
    return { ...next, active:saved.active, replies:{ A:saved.replies.A, B:saved.replies.B } };
  } catch { return startScene(); }
}
function persist() {
  try {
    localStorage.setItem(key, JSON.stringify({ active:state.active, open:state.people.A.lines[2] === demo.opened,
      grants:{ A:state.people.A.grants, B:state.people.B.grants }, replies:state.replies }));
  } catch { /* In private browsers without storage the current tab still works. */ }
}
const button = (action, label, style='action') => `<button type="button" class="${style}" data-action="${action}">${label}</button>`;
function picture() { return '<img class="photo" src="./assets/soundwalk.jpg" alt="声音散步的街区风景">'; }
function details(title, content) { return `<details><summary>${title}</summary>${content}</details>`; }
function panel(label, quote) { return `<section class="card"><span class="label">${label}</span><blockquote>${quote}</blockquote></section>`; }
function render() {
  const id = state.active, peer = other(id), stage = phase(state);
  const mine = state.people[id], answer = state.replies[id];
  let body;
  if (resetOpen) {
    body = '<h1>重新体验？</h1><p class="lead">这会清除本浏览器里的两份演示答复和授权修改。</p><div class="actions">' +
      button('reset-confirm','清除并重新开始') + button('cancel','保留当前进度','action secondary') + '</div>';
  } else if (editing) {
    body = '<h1>更新我的意愿</h1>' + panel('原先的理解',mine.lines[2]) + panel('准备确认的新意愿',demo.comment) +
      '<p class="data">只更新这个周末的结伴意愿。之前的经历和授权保持原样。</p><div class="actions">' +
      button('confirm-edit','确认并查看相遇') + button('cancel','返回','action secondary') + '</div>';
  } else if (stage === 'quiet') {
    const declined = Object.values(state.replies).includes('declined');
    const restricted = ['A','B'].some(person => !state.people[person].grants.match || !state.people[person].grants.preview);
    body = picture() + '<h1>还没有合适的邀请</h1>' +
      `<p class="lead">${declined ? '这次邀请已结束，双方的介绍信息仍保密。' : restricted ? '这次声音散步缺少有效的匹配或摘要授权。' : '本周末的街区声音散步，只有在两个人都想结伴时才会出现。'}</p>` +
      panel('我的个人 Agent',mine.lines[2]) + '<div class="actions">';
    if (declined) body += button('reset','重新体验');
    else if (restricted) body += button('permissions','检查演示授权');
    else body += id === 'A' ? button('edit','修改我的周末意愿') : button('switch','切换到 A 视角');
    body += '</div>';
  } else if (stage === 'connected') {
    const card = disclosure(state,peer);
    body = picture() + '<h1>你们已经连接</h1><p class="lead">两个人都愿意开始这次街区声音散步。现在可以看到对方授权的介绍。</p>' +
      panel('对方的演示名片',card.join(' · ') || '对方暂未分享名片字段') +
      '<p class="data">你已分享：' + (disclosure(state,id).join(' · ') || '暂无名片字段') + '。</p><div class="actions">' +
      button('switch',`切换到 ${peer} 查看另一份名片`,'action secondary') + '</div>';
  } else if (stage === 'later') {
    body = '<h1>邀请已暂缓</h1><p class="lead">暂缓的一方可以重新查看邀请。双方的名片仍然保密。</p><div class="actions">' +
      (answer === 'later' ? button('resume','重新查看邀请') : button('switch','切换到暂缓方视角')) + '</div>';
  } else {
    body = picture() + '<h1>一起听听这条街</h1><p class="lead">一个人正在为街区小志采集声音，另一个人愿意带初学者辨认街上的声部。</p>' +
      panel('对方允许你看到的匿名摘要',demo.preview[id][0]) +
      '<section class="card"><h2>为什么是现在</h2><p>你们都确认愿意在这个周末结伴，可以从交换一段街边录音开始。</p></section>' +
      `<p class="data">你 · ${replies[answer]}　对方 · ${replies[state.replies[peer]]}</p><div class="actions">` +
      (answer === 'accepted' ? '<p>你的意愿已记下，等对方独立确认后才会打开名片。</p>' +
        button('switch',`切换到 ${peer} 独立回应`) : button('accept','愿意认识')) +
      '<div class="minor">' + button('later','暂缓','text') + button('decline','拒绝邀请','text') + '</div></div>' +
      details('查看推荐依据与可见范围',`<p>我的依据：${demo.profiles[id].excerpt}。双方面向本周末的结伴意愿参与了评估。原报告、评论和精确位置不会向对方展示。</p>`);
  }
  let controls = '';
  if (!editing && !resetOpen) {
    controls = details('我的样例报告',mine.lines.map(line=>`<p>${line}</p>`).join('')) +
      `<details id="grants"${permissionOpen?' open':''}><summary>我的演示授权</summary><div class="permissions">` +
      Object.entries(grantNames).map(([name,label])=>`<label><input type="checkbox" data-grant="${name}" ${mine.grants[name]?'checked':''}>${label}</label>`).join('') +
      '</div></details>' + details('关于本次体验','<p>在同一台手机切换两位虚构人物的视角。样例已导入，演示前两位角色都批准了匹配与匿名摘要。结果来自预设规则，操作只保存在当前浏览器。</p>');
  }
  el.innerHTML = `<div class="row viewbar"><span class="eyebrow">${id} 视角 · ${demo.profiles[id].name}</span>${button('switch','切换视角','switch')}</div>${body}${controls}`;
}
function handle(action) {
  permissionOpen = false;
  if (action === 'switch') { state = { ...state, active:other(state.active) }; editing = resetOpen = false; }
  else if (action === 'edit') editing = true;
  else if (action === 'confirm-edit' && editing) { state = changeIntent(state); editing = false; }
  else if (action === 'reset') resetOpen = true;
  else if (action === 'reset-confirm' && resetOpen) { state = startScene(); editing = resetOpen = false; }
  else if (action === 'cancel') editing = resetOpen = false;
  else if (action === 'permissions') permissionOpen = true;
  else if (action === 'decline' && window.confirm('结束这次邀请？双方都将无法继续接受。')) state = respond(state,'declined');
  else if (action === 'later') state = respond(state,'later');
  else if (action === 'resume') state = respond(state,'pending');
  else if (action === 'accept') state = respond(state,'accepted');
  persist(); render();
  if (permissionOpen) document.querySelector('#grants')?.scrollIntoView({ block:'center' });
  else { el.focus({ preventScroll:true }); window.scrollTo(0,0); }
}
el.addEventListener('click', e => {
  const action = e.target.closest('button[data-action]')?.dataset.action;
  if (action) handle(action);
});
el.addEventListener('change', e => {
  const name = e.target.dataset.grant;
  if (!Object.hasOwn(grantNames,name)) return;
  state = setGrant(state,name,e.target.checked); permissionOpen = true; persist(); render();
  el.querySelector(`input[data-grant="${name}"]`).focus({ preventScroll:true });
});
document.querySelector('#reset').addEventListener('click',()=>handle('reset'));
render();
