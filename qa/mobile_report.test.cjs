// Run via python -m qa.run_mobile (fresh SQLite). Only native UI and device I/O
// are substituted. Render the actual screen, run its handlers and use real HTTP.
const { after, before, describe, test } = require('node:test');
const assert = require('node:assert/strict');
const { mkdtempSync, copyFileSync, readFileSync, writeFileSync, rmSync, existsSync, unlinkSync } = require('node:fs');
const { tmpdir } = require('node:os');
const path = require('node:path');
const Module = require('node:module');
const React = require('react');
const renderer = require('react-test-renderer');
const ts = require('../mobile/node_modules/typescript');
const { act } = React;
global.IS_REACT_ACT_ENVIRONMENT = true;

function compile(relativePath, imports = {}) {
  const filename = path.resolve(__dirname, relativePath);
  const compiled = new Module(filename, module);
  compiled.require = name => imports[name] ?? require(name);
  const { outputText } = ts.transpileModule(readFileSync(filename, 'utf8'), {
    compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2022, esModuleInterop: true },
  });
  compiled._compile(outputText, filename);
  return compiled.exports;
}

async function runJourney(onCleanup) {
  const source = path.join(__dirname, 'fixtures', 'lin-report.md');
  const body = readFileSync(source, 'utf8');
  const cache = mkdtempSync(path.join(tmpdir(), 'overlap-qa-picker-'));
  onCleanup(() => rmSync(cache, { recursive: true, force: true }));
  const copy = path.join(cache, 'lin-report.md');
  copyFileSync(source, copy);
  let shot = path.join(cache, 'synthetic.png'), mime = 'image/png';
  let pixels = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+pa8sAAAAASUVORK5CYII=', 'base64');
  let ocrText = '账号占位符\n你总会先画草图。你喜欢写长信。';
  let pickerCancelled = true;
  const connection = compile('../mobile/src/agentApi.ts');
  connection.setAccountCredential('screen-qa');
  assert.match(connection.server, /^http:\/\/127\.0\.0\.1:\d+$/);
  const requests = [];
  const realFetch = global.fetch;
  let simulateEmptyOCR = true;
  global.fetch = (...args) => {
    requests.push({ url: String(args[0]), method: args[1]?.method });
    if (String(args[0]).endsWith('/reports/screenshot-text?read_allowed=true')) {
      assert.deepEqual(Buffer.from(args[1].body), pixels);
      assert.equal(args[1].headers['Content-Type'], mime);
      assert.equal(args[1].headers.Authorization, 'Bearer screen-qa');
      return Promise.resolve(Response.json({ text: simulateEmptyOCR ? '' : ocrText }));
    }
    return realFetch(...args);
  };
  onCleanup(() => { global.fetch = realFetch; });
  const native = Object.fromEntries(['ActivityIndicator', 'Image', 'Pressable', 'Switch', 'Text', 'TextInput', 'View']
    .map(name => [name, name]));
  native.Alert = { alert(_title, _body, actions) { actions.find(a => a.style === 'destructive').onPress(); } };
  class CacheFile {
    constructor(uri) { assert.ok(uri === copy || uri === shot); this.uri = uri; }
    get exists() { return existsSync(this.uri); }
    async text() { return readFileSync(this.uri, 'utf8'); }
    async arrayBuffer() { return Uint8Array.from(readFileSync(this.uri)).buffer; }
    delete() { unlinkSync(this.uri); }
  }
  const Personal = compile('../mobile/app/personal.tsx', {
    'react-native': native, '../src/agentApi': connection,
    '../src/ui': { Page: 'Page', Heading: 'Heading', Button: 'Button', s: {} },
    'expo-file-system': { File: CacheFile },
    'expo-document-picker': { getDocumentAsync: async options => {
      if (pickerCancelled) return { canceled: true };
      if (Array.isArray(options.type)) {
        assert.ok(options.type.includes(mime));
        writeFileSync(shot, pixels);
        return { canceled: false, assets: [{ uri: shot, name: path.basename(shot), mimeType: mime, size: pixels.length }] };
      }
      return { canceled: false, assets: [{ uri: copy, name: 'lin-report.md', size: Buffer.byteLength(body) }] };
    } },
  }).default;
  let screen;
  async function mount() { await act(async () => { screen = renderer.create(React.createElement(Personal)); }); }
  const nodes = type => screen.root.findAllByType(type);
  const button = title => nodes('Button').find(x => x.props.title === title);
  const heading = () => nodes('Heading')[0].props.title;
  async function until(check) {
    for (let attempt = 0; attempt < 120; attempt++) {
      if (check()) return;
      await act(async () => { await new Promise(r => setTimeout(r, 25)); });
    }
    assert.fail('Timed out at ' + heading() + ': ' + nodes('Text').map(x => x.children.join('')).join(' | '));
  }
  async function press(title) {
    const b = button(title);
    assert.ok(b && !b.props.disabled, title);
    await act(async () => { b.props.onPress(); });
  }
  async function enter(label, text) {
    const input = nodes('TextInput').find(x => x.props.accessibilityLabel === label);
    await act(async () => { input.props.onChangeText(text); });
  }
  async function parse() {
    assert.equal(button('生成画像草稿').props.disabled, true);
    await act(async () => { nodes('Switch').find(x => x.props.accessibilityLabel.includes('同意服务')).props.onValueChange(true); });
    await press('生成画像草稿');
    await until(() => heading() === '核对新的理解');
    assert.equal((await connection.api('/profile')).version, 0);
  }
  await mount();
  onCleanup(async () => { await act(async () => screen.unmount()); });
  await until(() => button('导入个人报告'));
  await press('导入个人报告');
  await enter('粘贴报告', body);
  await press('检查原文');
  assert.equal(heading(), '检查报告原文');
  assert.ok(requests.every(r => r.method === 'GET'));
  await parse();
  await press('放弃草稿');
  await until(() => button('导入个人报告'));
  assert.equal((await connection.api('/profile')).reports.length, 0);
  assert.ok(requests.some(r => r.method === 'DELETE'));
  await press('导入个人报告');
  await press('从文件选择');
  assert.equal(heading(), '导入个人报告');
  pickerCancelled = false;
  const count = requests.length;
  await press('从文件选择');
  assert.equal(heading(), '检查报告原文');
  assert.equal(requests.length, count);
  assert.ok(existsSync(source));
  await parse();
  const birdClaim = () => nodes('Pressable').find(p => p.findAllByType('Text')
    .some(x => x.children.join('').includes('带新人观鸟')));
  const saveBirdClaim = () => birdClaim().parent.findByType('Switch');
  await act(async () => { saveBirdClaim().props.onValueChange(false); });
  assert.equal(saveBirdClaim().props.value, false);
  const target = nodes('Pressable').find(p => p.findAllByType('Text').some(x => x.children.join('').includes('印刷品校对')));
  await act(async () => { target.props.onPress(); });
  await enter('修正意见', '更正为：我能把展签改成边走边听的易读短句。');
  await press('生成修改预览');
  await until(() => heading() === '核对新的理解');
  assert.equal(saveBirdClaim().props.value, false, '逐句修正后应保留未选状态');
  assert.equal((await connection.api('/profile')).version, 0);
  await press('整体修正草稿');
  await enter('修正意见', '我希望认识一起校对导览的伙伴');
  await press('生成修改预览');
  await until(() => heading() === '核对新的理解');
  assert.equal(saveBirdClaim().props.value, false, '整体修正后应保留未选状态');
  assert.equal((await connection.api('/profile')).version, 0);
  await press(nodes('Button').find(b => b.props.title.startsWith('确认保存')).props.title);
  await until(() => button('导入个人报告'));
  await act(async () => screen.unmount());
  await mount();
  await until(() => button('导入个人报告'));
  const restored = await connection.api('/profile');
  assert.equal(restored.reports[0].filename, 'lin-report.md');
  assert.ok(restored.description.includes('易读短句') && restored.description.includes('一起校对导览'));
  assert.ok(restored.items.every(i => !i.match_allowed));
  assert.ok(nodes('Text').some(x => x.children.join('').includes('lin-report.md')));
  await press('导入 AI 对我的描述');
  await enter('粘贴我的 AI 描述', '你喜欢自己给旧书做批注。');
  await press('检查原文');
  assert.equal(heading(), '检查描述原文');
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('生成画像草稿');
  await until(() => heading() === '核对新的理解');
  assert.equal(button('确认保存（0 项）').props.disabled, true);
  await press('放弃草稿');
  await until(() => !!button('导入 AI 对我的描述'));
  assert.equal((await connection.api('/profile')).version, restored.version);
  await press('导入 AI 对我的描述');
  pickerCancelled = true;
  const beforeImage = requests.length;
  await press('从文件选择截图');
  assert.equal(heading(), '导入 AI 对我的描述');
  pickerCancelled = false;
  await press('从文件选择截图');
  assert.equal(heading(), '检查截图');
  assert.equal(nodes('Image')[0].props.source.uri, shot);
  assert.equal(button('识别截图文字').props.disabled, true);
  await press('返回选择或粘贴文字');
  assert.equal(existsSync(shot), false);
  await press('从文件选择截图');
  assert.equal(requests.length, beforeImage);
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('识别截图文字');
  await until(() => nodes('Text').some(t => t.children.join('').includes('没有识别到文字')));
  assert.equal(heading(), '检查截图');
  simulateEmptyOCR = false;
  await press('识别截图文字');
  await until(() => heading() === '检查描述原文');
  assert.equal(existsSync(shot), false);
  assert.equal(button('生成画像草稿').props.disabled, true);
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await enter('核对描述原文', '你总会先画草图。你喜欢写长信。');
  assert.equal(button('生成画像草稿').props.disabled, true);
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('生成画像草稿');
  await until(() => heading() === '核对新的理解');
  assert.equal(nodes('Switch').length, 2);
  assert.ok(nodes('Switch').every(s => !s.props.value));
  const sketch = nodes('Pressable').find(p => p.findAllByType('Text').some(t => t.children.join('').includes('画草图')));
  await act(async () => { sketch.props.onPress(); });
  await enter('修正意见', '更正为：我画建筑时会先画一张草图。');
  await press('生成修改预览');
  await until(() => heading() === '核对新的理解');
  assert.ok(nodes('Switch').every(s => !s.props.value));
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('确认保存（1 项）');
  await until(() => !!button('导入 AI 对我的描述'));
  const next = await connection.api('/profile');
  shot = path.join(cache, 'mixed.WeBp');
  mime = 'image/webp';
  pixels = Buffer.from('UklGRh4AAABXRUJQVlA4TBEAAAAvD8ABAAfQ//73v/+BiOh/AAA=', 'base64');
  ocrText = '作者反驳：我把草图夹在书里。\n朋友说：我练习折纸。\n已关注/分享/收藏/复制链接';
  await press('导入 AI 对我的描述');
  await press('从文件选择截图');
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('识别截图文字');
  await until(() => heading() === '检查描述原文');
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('生成画像草稿');
  await until(() => heading() === '核对新的理解');
  assert.equal(nodes('Switch').length, 1);
  assert.equal(nodes('Switch')[0].props.value, false);
  assert.ok(nodes('Text').some(t => t.children.join('').includes('作者或用户自述 · 作者反驳：')));
  assert.ok(nodes('Text').some(t => t.children.join('').includes('引用他人 · 朋友说：')));
  await act(async () => { nodes('Switch')[0].props.onValueChange(true); });
  await press('确认保存（1 项）');
  await until(() => !!button('导入个人报告'));
  const mixed = await connection.api('/profile');
  const authorLine = nodes('Pressable').find(p => p.findAllByType('Text').some(t => t.children.join('').includes('草图夹在书里')));
  await act(async () => { authorLine.props.onPress(); });
  assert.ok(nodes('Text').some(t => t.children.join('').includes('原文摘录（作者或用户自述 · 作者反驳：）')));
  return { restored, next, mixed };
}

describe('真实报告屏幕与个人 Agent', () => {
  const cleanups = [];
  let restored, next, mixed;
  before(async () => { ({ restored, next, mixed } = await runJourney(fn => cleanups.push(fn))); });
  after(async () => { for (const fn of cleanups.reverse()) await fn(); });
  test('粘贴取消、选文件、逐句与整体修正后，重开可读回同一版', () => {
    assert.equal(restored.version, 1);
  });
  test('两次修正后，未勾选的无关推测不会被保存', () => {
    assert.equal(restored.items.length, 6);
    assert.ok(!restored.items.some(i => i.text.includes('带新人观鸟')), '已取消保存的推测出现在重开的画像中');
  });
  test('截图须显式识别、核对文字和主动逐句勾选，未选句及删去的账号不入档', () => {
    const report = next.reports.find(r => r.input_kind === 'external_profile');
    assert.equal(report.source_medium, 'screenshot');
    assert.equal(report.filename, 'synthetic.png');
    const approved = next.items.filter(i => i.report_id === report.id);
    assert.equal(approved.length, 1);
    assert.equal(approved[0].confirmed, true);
    assert.equal(approved[0].match_allowed, false);
    assert.match(approved[0].external_quote, /画草图/);
    assert.match(approved[0].text, /画建筑/);
    assert.doesNotMatch(JSON.stringify(next), /写长信|账号占位符/);
  });
  test('静态 WebP 混合摘录在核对和读回时展示来源，他人引文无法直接勾选', () => {
    const report = mixed.reports.find(r => r.filename === 'mixed.WeBp');
    const saved = mixed.items.filter(i => i.report_id === report.id);
    assert.deepEqual(saved.map(i => [i.external_speaker, i.external_marker, i.match_allowed]), [['author', '作者反驳：', false]]);
    assert.doesNotMatch(JSON.stringify(mixed), /练习折纸|复制链接/);
  });
});
