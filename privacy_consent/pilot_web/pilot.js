import { renderCampus } from './campus.js';

const el = id => document.getElementById(id);
const agent = '/api/personal-agent';
let fictionalLAN = false;
const config = fetch('/pilot-config', {cache:'no-store'}).then(r => r.json()).then(settings => {
  fictionalLAN = settings.fictional_lan === true;
  el('lan').hidden = !fictionalLAN;
  if (fictionalLAN) el('notice').textContent = '本场仅收虚构内容。真实材料请使用个人 HTTPS 入口。';
}).catch(() => {});
let token = '', version = 0, draft = null, file = null, photoURL = '', busy = false;
let medium = 'text', filename = '';
let currentProfile = null;

function node(tag, text) {
  const out = document.createElement(tag);
  if (text !== undefined) out.textContent = text;
  return out;
}
async function work(fn) {
  if (busy) return;
  busy = true;
  el('notice').textContent = '';
  document.querySelector('main').setAttribute('inert', '');
  try { await fn(); }
  catch (e) { el('notice').textContent = e.message; }
  finally { busy = false; document.querySelector('main').removeAttribute('inert'); }
}
function action(label, fn) {
  const button = node('button', label);
  button.type = 'button';
  button.onclick = () => work(fn);
  return button;
}
async function api(path, method = 'GET', value, mime) {
  const headers = { Authorization: 'Bearer ' + token };
  if (value !== undefined) headers['Content-Type'] = mime || 'application/json';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const resp = await fetch(path, { method, headers, signal: controller.signal, redirect: 'error',
      cache: 'no-store', body: value === undefined ? undefined : mime ? value : JSON.stringify(value) });
    if (resp.status === 204) return;
    const data = await resp.json();
    if (!resp.ok) throw new Error(resp.status === 401 ? '凭证无效，请重新输入。' :
      typeof data.detail === 'string' ? data.detail : '服务未完成请求，请检查输入后重试。');
    return data;
  } finally { clearTimeout(timer); }
}

function clearPhoto() {
  if (photoURL) URL.revokeObjectURL(photoURL);
  file = null; photoURL = '';
  el('photo').hidden = true; el('localImage').removeAttribute('src');
}
function clearEditor() {
  clearPhoto();
  el('file').value = ''; el('material').value = ''; el('kind').value = 'external_profile';
  filename = ''; medium = 'text'; draft = null;
  el('editor').hidden = true; el('review').hidden = true; el('start').hidden = false;
  el('lines').replaceChildren();
}
function logout() {
  token = ''; version = 0; currentProfile = null; clearEditor();
  el('campusForms').replaceChildren(); el('campusSetup').open = false;
  el('profile').replaceChildren(); el('choices').replaceChildren(); el('cards').replaceChildren(); el('key').value = '';
  el('account').hidden = true; el('exit').hidden = true; el('login').hidden = false;
}
function showProfile(profile) {
  version = profile.version; currentProfile = profile;
  el('profile').replaceChildren(node('p', profile.items.length ? '已保存 · 第 ' + version + ' 版' : '还没有保存个人描述。'));
  for (const item of profile.items) {
    const detail = node('details');
    detail.append(node('summary', item.text), node('p', (item.source_hint || '来源摘录') + '：' + (item.external_quote || item.evidence)),
      node('p', '适用时间：' + (item.time_hint || '未说明') + '。' + (item.match_allowed ? '已授权匹配。' : '未授权匹配。')));
    campusPermission(detail,item);
    if (item.intent === 'none') itemPermissions(detail,item);
    el('profile').append(detail);
  }
}
async function loadCampus() {
  if (!token || !currentProfile || !el('campusSetup').open) return;
  const caller = token;
  const saved = await api('/me/campus-routine');
  if (caller !== token) return;
  renderCampus(el('campusForms'),currentProfile,saved,{node,work,
    async save(kind,body) {
      await api('/me/campus-routine/' + kind,'PUT',body);
      await loadCampus(); await loadCards();
      el('notice').textContent = '已保存你的校园安排和用途选择。';
    },
    async withdraw(kind) {
      await api('/me/campus-routine/' + kind,'DELETE');
      await loadCampus(); await loadCards();
      el('notice').textContent = kind === 'meal' ? '晚饭交集已撤回。' : '训练安排已撤回。';
    }});
}
el('campusSetup').ontoggle = () => {
  if (el('campusSetup').open) void work(loadCampus);
};
function campusPermission(detail, item) {
  if (!item.report_id || (item.external_speaker === 'quoted' && item.source === 'external_profile')) return;
  const path = agent + '/items/' + encodeURIComponent(item.id) + '/review';
  async function review(allow,binding) {
    showProfile(await api(path,'PUT',{version,confirmed:true,match_allowed:allow,binding}));
    await loadCampus(); await loadCards();
  }
  if (item.match_allowed) {
    if (item.intent !== 'none') detail.append(action('停止将此句用于匹配', () => review(false,null)));
    return;
  }
  if (['exclude','only','avoid'].includes(item.intent)) {
    const rule = field('我希望这条边界怎样执行', [['','请选择'],['joint_workout','只排除约好一起训练或等人'],
      ['pause','暂停所有新人介绍']], '');
    detail.append(rule.label,action('确认并应用这项边界',async () => {
      if (!rule.select.value) throw new Error('请选择符合本人原意的范围。');
      await review(true,rule.select.value === 'pause' ? {pause_new_until_resume:true} : {excluded_topics:['joint_workout']});
    }));
    return;
  }
  detail.append(action('确认此句并允许用于校园匹配',() => review(true,item.binding ?? null)));
}
const activities = [['reading','阅读'],['walking','散步'],['language_exchange','语言交流']];
function itemPermissions(detail, item) {
  const path = agent + '/items/' + encodeURIComponent(item.id) + '/review';
  if (!item.match_allowed) {
    const topic = field('如果这句确实描述本人已有的活动，可选择其用途：', [['','仅自己保留'], ...activities], '');
    detail.append(topic.label, action('确认此句并允许作为活动依据参与匹配',async () => {
      if (!topic.select.value) throw new Error('请先选择与原句相符的活动。');
      showProfile(await api(path, 'PUT', {version, confirmed:true, match_allowed:true,
        binding:{role:'activity',key:topic.select.value}}));
      await loadCampus();
    }));
    return;
  }
  detail.append(action('停止将此句用于匹配',async () => {
    showProfile(await api(path,'PUT',{version,confirmed:item.confirmed,match_allowed:false,binding:null}));
    await loadCampus(); await loadCards();
  }));
  if (!item.binding) return;
  const box = node('div'), previewPath = '/me/items/' + encodeURIComponent(item.id) + '/preview';
  detail.append(action('查看此句可向对方展示的措辞',async () => {
    const grants = await api('/me/grants');
    const grant = grants.find(g => g.field === item.id && g.source === 'agent_item' && g.permission === 'disclosure' && g.status === 'active');
    const proposal = await api(previewPath);
    box.replaceChildren(node('p', '仅在向对方推荐时显示：' + proposal.text), grant ? action('撤回此句展示许可', async () => {
      await api('/me/grants/' + grant.id,'DELETE'); box.replaceChildren(node('p','展示许可已撤回。')); await loadCards();
    }) : action('批准展示这句话', async () => {
      await api(previewPath,'PUT',proposal); box.replaceChildren(node('p','已批准上述措辞。'));
    }));
  }),box);
}
async function loadChoices() {
  const mine = await api('/me/pilot-fields');
  const summaries = [['exchange','愿意和同伴交流实践经验。'],['practice','希望找同伴一起练习。'],['learn','希望听听同伴的入门经验。']];
  const rows = [
    ['activity','我原本就有的活动', activities, '允许保存，并用这条活动寻找机会'],
    ['invitation','我愿意在接下来七天结伴的活动',activities,'允许保存，并用这项本人意愿寻找机会'],
    ['summary','可以向收到提议的人展示的原句',summaries,'允许保存，并向收到推荐的对方展示此句'],
    ['email','可选 · 双方同意后可展示的本人邮箱',null,'允许保存，并在双方同意后展示此邮箱'],
  ];
  const choices = el('choices'); choices.replaceChildren();
  for (const [key,title,options,approve] of rows) {
    const box = node('article');
    let control;
    if (options) {
      const f = field(title,[['','暂不填写'],...options],mine[key]?.value);
      control = f.select; box.append(f.label);
    } else {
      control = node('input'); control.type = 'email'; control.value = mine[key]?.value || '';
      const label = node('label',title); label.append(control); box.append(label);
    }
    const path = '/me/pilot-fields/' + key;
    box.append(action(approve, async () => {
      if (!control.value.trim()) throw new Error('请填写本项，或继续跳过。');
      await api(path,'PUT',{value:control.value.trim(),allow_read:true,allow_use:true});
      await loadChoices(); await loadCards();
      el('notice').textContent = '已保存这项选择。';
    }));
    if (mine[key]) box.append(node('p','已授权 · ' + mine[key].confirmed_at.slice(0,10)),
      action('撤回并清除此项',async () => {
        await api(path,'DELETE'); await loadChoices(); await loadCards();
      }));
    choices.append(box);
  }
}
function renderDraft(next, checked = new Set()) {
  draft = next;
  el('editor').hidden = true; el('review').hidden = false;
  el('lines').replaceChildren();
  function updateCount() { el('save').disabled = !el('lines').querySelector('input:checked'); }
  for (const change of draft.changes) {
    if (!change.after) continue;
    const line = node('div'), label = node('label'), box = node('input');
    box.type = 'checkbox'; box.value = change.item_id; box.checked = checked.has(change.item_id);
    box.onchange = updateCount;
    label.append(box, document.createTextNode(change.after.text)); line.append(label);
    const details = node('details'), correction = node('textarea'), editLabel = node('label', '希望如何表述');
    correction.value = change.after.text; editLabel.append(correction);
    details.append(node('summary', '核对来源或修改'), node('p', (change.after.source_hint || '来源摘录') + '：' + (change.after.external_quote || change.after.evidence)), editLabel,
      action('应用修改到草稿', async () => {
        const result = await api(agent + '/reports/' + draft.draft_id + '/feedback', 'POST',
          {target_id: change.item_id, text: '改为：' + correction.value.trim(), use_model: false});
        if (result.question) throw new Error(result.question);
        renderDraft(result, new Set(Array.from(el('lines').querySelectorAll('input:checked'), i => i.value)));
      }));
    line.append(details); el('lines').append(line);
  }
  updateCount();
}
function field(title, options, value) {
  const label = node('label', title), select = node('select');
  for (const [id, text] of options) select.add(new Option(text, id));
  select.value = value || ''; label.append(select);
  return {label, select};
}
function feedback(card, path) {
  const details = node('details'), body = node('div');
  details.append(node('summary', '给这次提议留反馈（可跳过）'), body);
  let loaded = false;
  details.ontoggle = async () => {
    if (!details.open || loaded) return;
    loaded = true;
    try {
      const answer = await api(path + '/feedback');
      const willing = field('你愿意收到这次提议吗？', [['','跳过'],['yes','愿意'],['no','不愿意'],['unsure','不确定']], answer.willing);
      const burden = field('参与会给原有安排增加多少负担？', [['','跳过'],['none','几乎没有'],['some','有一些'],['too_much','太多了'],['unsure','不确定']], answer.burden);
      body.replaceChildren(willing.label, burden.label, action('保存本人反馈', async () => {
        await api(path + '/feedback', 'PUT', {willing: willing.select.value || null, burden: burden.select.value || null});
        el('notice').textContent = '反馈已保存，介绍决定单独记录。';
      }), action('撤回本人反馈', async () => {
        await api(path + '/feedback', 'DELETE');
        willing.select.value = ''; burden.select.value = ''; el('notice').textContent = '反馈已撤回。';
      }));
    } catch (e) { loaded = false; body.textContent = e.message; }
  };
  card.append(details);
}
const states = {Pending:'待决定','Accepted by A':'一方已接受','Accepted by B':'一方已接受','Mutual Accepted':'双方已接受',
  Deferred:'已暂缓',Rejected:'已拒绝',Revoked:'已撤回',Expired:'已过期'};
async function loadCards() {
  const rows = await api('/me/opportunities');
  el('cards').replaceChildren();
  if (!rows.length) el('cards').append(node('p','目前没有等待你决定的连接机会。'));
  for (const item of rows) {
    const card = node('article'), path = '/me/opportunities/' + encodeURIComponent(item.id);
    card.append(node('h3', states[item.state] || item.state));
    for (const line of [item.explanation?.own_reason,item.summary,item.explanation?.action,item.explanation?.why_now,
      item.explanation?.secondary_overlap,item.explanation?.disclosure]) {
      if (line) card.append(node('p',line));
    }
    for (const [key,val] of Object.entries(item.introduction || {})) {
      card.append(node('p', ({phone:'电话',email:'邮箱',display_name:'称呼'}[key] || key) + '：' + val));
    }
    const open = ['Pending','Accepted by A','Accepted by B'].includes(item.state);
    const choices = [];
    if (open && item.state !== 'Accepted by ' + item.your_side) choices.push(['accept','愿意认识']);
    if (open) choices.push(['defer','暂缓']);
    if (item.state === 'Deferred') choices.push(['resume','恢复我的暂缓']);
    if (open || item.state === 'Deferred') choices.push(['reject','拒绝']);
    if (item.state === 'Accepted by ' + item.your_side || item.state === 'Mutual Accepted') choices.push(['revoke','撤回']);
    for (const [decision,label] of choices) card.append(action(label, async () => {
      await api(path + '/decision', 'POST', {action: decision}); await loadCards();
    }));
    feedback(card,path); el('cards').append(card);
  }
}
el('login').onsubmit = event => {
  event.preventDefault();
  void work(async () => {
    await config;
    if (fictionalLAN && !el('fictional').checked) throw new Error('请确认本场只使用虚构资料。');
    if (!window.isSecureContext && !fictionalLAN) throw new Error('请使用组织者提供的 HTTPS 入口。');
    token = el('key').value.trim();
    try { showProfile(await api(agent + '/profile')); await loadChoices(); await loadCards(); }
    catch (e) { logout(); throw e; }
    el('key').value = ''; el('login').hidden = true; el('account').hidden = false; el('exit').hidden = false;
  });
};
el('exit').onclick = () => work(async () => {
  try { if (draft) await api(agent + '/reports/' + draft.draft_id, 'DELETE'); }
  finally { logout(); }
});
el('start').onclick = () => { clearEditor(); el('editor').hidden = false; el('start').hidden = true; };
el('cancel').onclick = clearEditor;
el('kind').onchange = () => {
  clearPhoto(); filename = ''; medium = 'text'; el('file').value = ''; el('material').value = '';
};
el('file').onchange = () => work(async () => {
  const picked = el('file').files[0]; if (!picked) return;
  clearPhoto(); filename = ''; medium = 'text'; el('material').value = '';
  const image = /\.(png|jpe?g|webp)$/i.test(picked.name);
  if (image) {
    if (el('kind').value === 'report') throw new Error('截图请选择「关于我的一段描述」。');
    if (picked.size > 8 * 1024 * 1024) throw new Error('请将图片裁剪到 8 MiB 以内。');
    file = picked; filename = picked.name; photoURL = URL.createObjectURL(file);
    el('localImage').src = photoURL; el('photo').hidden = false;
  } else {
    if (!/\.(txt|md|markdown)$/i.test(picked.name) || picked.size > 256 * 1024) throw new Error('请选择 256 KiB 内的 UTF-8 文本或支持的截图。');
    const text = new TextDecoder('utf-8', {fatal:true}).decode(await picked.arrayBuffer());
    filename = picked.name; el('material').value = text;
  }
});
el('ocr').onclick = () => work(async () => {
  if (!file) return;
  const type = /\.png$/i.test(filename) ? 'image/png' : /\.webp$/i.test(filename) ? 'image/webp' : 'image/jpeg';
  const result = await api(agent + '/reports/screenshot-text?read_allowed=true','POST',file,type);
  el('material').value = result.text; medium = 'screenshot'; clearPhoto();
});
el('preview').onclick = () => work(async () => {
  if (!el('material').value.trim()) throw new Error('请先检查要导入的文字。');
  if (file) throw new Error('请识别所选图片，或取消后直接粘贴文字。');
  renderDraft(await api(agent + '/reports/preview', 'POST', { version, text:el('material').value,
    input_kind:el('kind').value, filename:filename || null, source_medium:medium, read_allowed:true,use_model:false }));
});
el('discard').onclick = () => work(async () => {
  await api(agent + '/reports/' + draft.draft_id, 'DELETE'); clearEditor();
});
el('save').onclick = () => work(async () => {
  const selected = Array.from(el('lines').querySelectorAll('input:checked'), i => i.value);
  await api(agent + '/commit','POST',{draft_id:draft.draft_id,selected});
  clearEditor(); showProfile(await api(agent + '/profile')); await loadCampus(); el('notice').textContent = '所选句子已保存到自己的画像。';
});
el('refresh').onclick = () => work(loadCards);
