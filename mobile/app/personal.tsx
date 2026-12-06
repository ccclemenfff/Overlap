import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, Image, Pressable, Switch, Text, TextInput, View } from 'react-native';
import * as Picker from 'expo-document-picker';
import { File } from 'expo-file-system';
import { openReportSession, server, type Draft, type Item, type Profile, type Report, type Result, type ScreenshotMime } from '../src/agentApi';
import { Button, Heading, Page, s } from '../src/ui';

const cap = 256 * 1024;
const imageCap = 8 * 1024 * 1024;
type Mode = 'read' | 'input' | 'image' | 'inspect' | 'draft' | 'comment';
type Screenshot = { file: File; uri: string; mime: ScreenshotMime; copied: boolean };
const sourceNames: Record<string, string> = { report: '个人报告', conversation: '会话记录', supplement: '个人补充', sentence_comment: '逐句修正', overall_comment: '整体修正' };
const evidenceNames: Record<string, string> = { fact: '本人陈述', tendency: '记录中的倾向', inference: '待核实的推测' };
function excerptSource(item: Item) {
  const names = { author: '作者或用户自述', model: '模型回答', quoted: '引用他人', unknown: '说话人未注明' };
  return [names[item.external_speaker ?? 'unknown'], item.external_marker].filter(Boolean).join(' · ');
}
function Toggle({ title, value, set }: { title: string; value: boolean; set: (v: boolean) => void }) {
  return <View style={s.bar}><Text style={[s.body, { flex: 1, paddingRight: 8 }]}>{title}</Text><Switch accessibilityLabel={title} value={value} onValueChange={set}/></View>;
}
function ReportDetails({ report }: { report: Report }) {
  const external = report.input_kind === 'external_profile';
  return <View style={s.panel}><Text style={s.label}>{external ? '外部材料 · ' + (report.source_medium === 'screenshot' ? '截图摘录' : '文字摘录') : '报告来源 · ' + (report.method === 'model' ? '模型解析' : '服务端本地规则解析')}</Text>
    <Text selectable style={s.body}>{report.source_label}{report.filename && report.filename !== report.source_label ? ' · ' + report.filename : ''}</Text>
    <Text selectable style={s.note}>导入时间　{report.created_at}</Text>
    <Text selectable style={s.note}>资料范围　{report.scope || '报告未说明'}</Text>
    <Text selectable style={s.note}>报告声明的边界　{report.boundaries || '报告未说明'}</Text>
    <Text style={s.note}>本次读取　{report.read_allowed ? '已授权' : '未授权'}。匹配权限按条目单独记录。</Text></View>;
}

export default function Personal() {
  const [{ api, recognizeScreenshot }] = useState(openReportSession);
  const [profile, setProfile] = useState<Profile>();
  const [draft, setDraft] = useState<Draft>();
  const [mode, setMode] = useState<Mode>('read');
  const [raw, setRaw] = useState(''), [filename, setFilename] = useState('');
  const [external, setExternal] = useState(false);
  const [medium, setMedium] = useState<'text' | 'screenshot'>('text');
  const picture = useRef<Screenshot | null>(null);
  const [allowed, allow] = useState(false), [allowAI, setAllowAI] = useState(true);
  const [target, select] = useState<string | null>(null), [comment, write] = useState('');
  const externalDraft = draft?.report?.input_kind === 'external_profile';
  const savedExternalInScope = !draft && profile?.items.some(i => (!target || i.id === target) &&
    (i.external_quote || profile.reports.some(report => report.id === i.report_id && report.input_kind === 'external_profile')));
  const canUseModel = !!profile?.model_available && !(mode === 'comment'
    ? externalDraft || savedExternalInScope : external);
  const useModel = canUseModel && allowAI;
  const [selected, check] = useState<string[]>([]);
  const [priorDraft, setPriorDraft] = useState<Record<string, string>>({});
  const [error, fail] = useState(''), [notice, note] = useState('');
  const [busy, setBusy] = useState(false);
  const lock = useRef(false), live = useRef(true), activeDraft = useRef<Draft | undefined>(undefined);

  async function run(work: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true; setBusy(true); fail(''); note('');
    try { await work(); } catch (e) { if (live.current) fail(e instanceof Error ? e.message : '未完成，请重试。'); }
    finally { lock.current = false; if (live.current) setBusy(false); }
  }
  async function refresh() {
    const p = await api<Profile>('/profile');
    if (live.current) setProfile(p);
  }
  // A native back gesture can close the screen while a preview is in flight.
  // Drop the returned server draft in that case as well.
  function abandon(d?: Draft) {
    if (d?.report) void api('/reports/' + d.draft_id, undefined, 'DELETE').catch(() => {});
  }
  function releasePicture() {
    const previous = picture.current;
    picture.current = null;
    if (previous?.copied && previous.file.exists) previous.file.delete();
  }
  useEffect(() => {
    live.current = true;
    void run(refresh);
    return () => { live.current = false; releasePicture(); abandon(activeDraft.current); };
  }, []);
  function receive(result: Result) {
    if ('question' in result) { if (live.current) note(result.question); return; }
    if (!live.current) { abandon(result); return; }
    const previousIds = new Set(draft?.changes.map(change => change.item_id));
    setPriorDraft(Object.fromEntries((draft?.changes ?? []).flatMap(change => change.after ? [[change.item_id, change.after.text]] : [])));
    const nextIds = result.changes.map(change => change.item_id);
    activeDraft.current = result; setDraft(result);
    check(checked => nextIds.filter(id => previousIds.has(id) ? checked.includes(id) : result.report?.input_kind !== 'external_profile'));
    setMode('draft'); select(null); write('');
  }
  function startInput(isExternal: boolean) {
    releasePicture(); setExternal(isExternal); setMedium('text'); setRaw(''); setFilename('');
    allow(false); fail(''); note(''); setMode('input');
  }
  async function pick(image = false) {
    // Android's picker grants access to the selected content URI. In Expo Go
    // the picker's general cache and the experience's file sandbox differ.
    const copyToCacheDirectory = process.env.EXPO_OS !== 'android';
    const result = await Picker.getDocumentAsync({ type: image ? ['image/png', 'image/jpeg', 'image/webp'] : '*/*', multiple: false, copyToCacheDirectory });
    if (result.canceled) return;
    const asset = result.assets[0], file = new File(asset.uri);
    let retained = false;
    try {
      if (!live.current) return;
      if (image) {
        const mime = /\.png$/i.test(asset.name) ? 'image/png' : /\.jpe?g$/i.test(asset.name) ? 'image/jpeg'
          : /\.webp$/i.test(asset.name) ? 'image/webp' : null;
        if (!mime) throw new Error('请选择静态 PNG、JPEG 或 WebP 截图。');
        const declared = asset.mimeType?.split(';')[0].trim().toLowerCase();
        if (declared && declared !== 'application/octet-stream' && declared !== mime) throw new Error('截图扩展名与文件类型不一致。');
        if ((asset.size ?? file.size) > imageCap) throw new Error('截图超过 8 MiB，请裁剪后再选择。');
        releasePicture();
        picture.current = { file, uri: asset.uri, mime, copied: copyToCacheDirectory };
        retained = true;
        setMedium('screenshot'); setRaw(''); setFilename(asset.name); allow(false); setMode('image');
        return;
      }
      if (!/\.(md|markdown|txt)$/i.test(asset.name)) throw new Error('请选择 Markdown 或 TXT 文件。');
      if ((asset.size ?? file.size) > cap) throw new Error('报告超过 256 KiB，请分段导入。');
      const text = await file.text();
      if (!text.trim() || text.includes('\uFFFD')) throw new Error('请检查文件内容，并另存为 UTF-8 文本。');
      if (!live.current) return;
      releasePicture(); setMedium('text'); setRaw(text); setFilename(asset.name); allow(false); setMode('inspect');
    } finally { if (!retained && copyToCacheDirectory && file.exists) file.delete(); }
  }
  async function readPicture() {
    const current = picture.current;
    if (!current || !allowed) return;
    const bytes = await current.file.arrayBuffer();
    if (!live.current || picture.current !== current) return;
    if (bytes.byteLength > imageCap) throw new Error('截图超过 8 MiB，请裁剪后再选择。');
    const text = await recognizeScreenshot(bytes, current.mime);
    if (!live.current || picture.current !== current) return;
    if (!text?.trim()) throw new Error('没有识别到文字。可返回粘贴文本，或裁剪后重新选择。');
    releasePicture(); setRaw(text); allow(false); setMode('inspect');
  }
  function inspectText() {
    if (new TextEncoder().encode(raw).length > cap) { fail('报告超过 256 KiB，请分段导入。'); return; }
    fail(''); allow(false); setMode('inspect');
  }
  function openComment(id: string | null) {
    select(id); write(''); note(''); fail(''); setMode('comment');
  }
  const sentences = draft?.sentences ?? (draft ? draft.changes.flatMap(c => c.after ? [{ item_id: c.item_id, text: c.after.text }] : []) : profile?.sentences ?? []);
  const selectedSentence = sentences.find(line => line.item_id === target);
  const item = draft?.changes.find(c => c.item_id === target)?.after ?? profile?.items.find(i => i.id === target);
  const sourceReport = item && (draft?.report ?? profile?.reports.find(r => r.id === item.report_id));
  const permission = canUseModel && <Toggle title="使用 Overlap AI（提交时将相关内容发给平台的模型服务商处理）" value={useModel} set={value => { setAllowAI(value); allow(false); }}/>;
  async function discard() {
    if (draft?.report) await api('/reports/' + draft.draft_id, undefined, 'DELETE');
    activeDraft.current = undefined;
    try { await refresh(); } finally { setDraft(undefined); select(null); setRaw(''); setMode('read'); }
  }
  return <Page sheet key={mode}><Heading title={{ read: '我的真实报告', input: external ? '导入 AI 对我的描述' : '导入个人报告', image: '检查截图', inspect: external ? '检查描述原文' : '检查报告原文', draft: '核对新的理解', comment: target ? '评论这句话' : '整体修正' }[mode]}
    detail={mode === 'read' ? '个人 Agent 服务 · 与 A / B 演示分开保存' : undefined}/>
    {!!error && <View style={s.panel}><Text accessibilityLiveRegion="polite" style={s.body}>{error}</Text>
      {mode !== 'read' && <Button kind="text" disabled={busy} title="重新读取已保存版本" onPress={() => void run(async () => {
        await refresh(); releasePicture(); abandon(activeDraft.current); activeDraft.current = undefined; setDraft(undefined); setRaw(''); setMode('read');
      })}/>}</View>}
    {!!notice && <Text accessibilityLiveRegion="polite" style={s.label}>{notice}</Text>}
    {busy && <ActivityIndicator accessibilityLabel="正在处理"/>}
    <View pointerEvents={busy ? 'none' : 'auto'} style={{ gap: 16 }}>
    {mode === 'read' && <>
      <Text style={s.note}>当前服务　{server}</Text>
      {profile ? <>
        <Text style={s.label}>已保存 · 第 {profile.version} 版</Text>
        {profile.sentences.length ? <><Text style={s.note}>轻点一句话，可以查看证据并修正。</Text>
          {sentences.map(line => <Pressable key={line.item_id} accessibilityRole="button" onPress={() => openComment(line.item_id)} style={{ paddingVertical: 7, minHeight: 46 }}><Text style={s.prose}>{line.text}</Text></Pressable>)}
          <Button title="整体修正" kind="soft" onPress={() => openComment(null)}/></> : <Text style={s.body}>还没有保存的画像。可以从你已经检查过的个人上下文报告开始。</Text>}
        <Button title="导入个人报告" onPress={() => startInput(false)}/>
        <Button title="导入 AI 对我的描述" kind="soft" onPress={() => startInput(true)}/></> : null}
      <Button title="重新读取" kind="text" onPress={() => void run(refresh)}/>
      {profile?.reports?.map(report => <ReportDetails key={report.id} report={report}/>)}
    </>}
    {mode === 'input' && <>
      <Text style={s.body}>{external ? '粘贴你自己的 AI 总结，或选择文字文件、静态 PNG / JPEG / WebP 截图。iPhone 照片可用「分享 → 存储到‘文件’」，也可用「实况文本」复制文字。' : '选择 .md、.markdown 或 .txt 文件，也可以直接粘贴。下一步在手机上检查原文。'}</Text>
      <Button title="从文件选择" kind="soft" onPress={() => void run(() => pick())}/>
      {external && <Button title="从文件选择截图" kind="soft" onPress={() => void run(() => pick(true))}/>}
      <TextInput multiline accessibilityLabel={external ? '粘贴我的 AI 描述' : '粘贴报告'} placeholder={external ? '粘贴 AI 对你的描述…' : '粘贴个人上下文报告…'} style={s.input} value={raw} onChangeText={v => { setRaw(v); setFilename(''); }}/>
      <Button title="检查原文" disabled={!raw.trim()} onPress={inspectText}/>
    </>}
    {mode === 'image' && picture.current && <>
      <Text style={s.label}>{filename} · 手机本地预览</Text>
      <Image accessibilityLabel="已选择的截图" source={{ uri: picture.current.uri }} resizeMode="contain" style={{ width: '100%', height: 320 }}/>
      <Toggle title="同意将这张截图发送至当前服务，仅识别文字" value={allowed} set={allow}/>
      <Button title="识别截图文字" disabled={!allowed} onPress={() => void run(readPicture)}/>
      <Button title="返回选择或粘贴文字" kind="text" onPress={() => startInput(true)}/>
    </>}
    {mode === 'inspect' && <>
      <Text style={s.label}>{filename || (external ? '粘贴的 AI 描述' : '粘贴的报告')} · {medium === 'screenshot' ? '识别完成，尚未生成草稿' : '尚未发送'}</Text>
      {external ? <>
        <Text style={s.note}>保留你想核对的描述，可修正错字、删去账号名和第三方信息。</Text>
        <TextInput multiline accessibilityLabel="核对描述原文" style={s.input} value={raw} onChangeText={text => { setRaw(text); allow(false); }}/>
        <Button title="重新选择材料" kind="text" onPress={() => startInput(true)}/>
      </> : <><Text selectable style={s.body}>{raw}</Text>
        <Button title="返回编辑原文" kind="soft" onPress={() => { allow(false); setMode('input'); }}/></>}
      <Text style={s.note}>{external ? '确认后，当前服务将把选定文字整理成待核对的描述。逐句认可和匹配授权各自独立。' :
        '确认后将原文发送至 Overlap。' + (useModel ? '平台 AI 将根据报告中的线索生成草稿。' : '本次使用服务端本地规则生成草稿。')}</Text>
      {permission}<Toggle title={external ? '同意服务读取以上文字并生成草稿' : '同意服务读取这份报告并生成草稿'} value={allowed} set={allow}/>
      <Button title="生成画像草稿" disabled={!allowed || !raw.trim()} onPress={() => void run(async () => {
        if (new TextEncoder().encode(raw).length > cap) throw new Error('文字超过 256 KiB，请分段导入。');
        receive(await api<Result>('/reports/preview', {
          version: profile!.version, text: raw, filename: filename || undefined,
          source_label: filename || (external ? '本人提供的外部材料' : '手机粘贴的报告'),
          ...(external ? { input_kind: 'external_profile', source_medium: medium } : {}), use_model: useModel, read_allowed: true,
        }));
      })}/>
    </>}
    {mode === 'draft' && draft && <>
      <Text style={s.note}>{externalDraft ? '核对每句摘录及其说话人。点句子可以修正，勾选你认可的自我描述。' : '逐项勾选要保存的内容。' + (draft.report ? '轻点句子，可以继续修正草稿。' : '请确认本次修改。')}</Text>
      {draft.changes.map(change => {
        const sentence = sentences.find(line => line.item_id === change.item_id)?.text || '删除此条资料';
        const previous = priorDraft[change.item_id] ?? profile?.items.find(i => i.id === change.item_id)?.text;
        return <View key={change.item_id} style={s.panel}>
          {previous && previous !== change.after?.text && <Text selectable style={s.note}>之前　{previous}</Text>}
          <Pressable disabled={!draft.report || !change.after} accessibilityRole="button" style={{ minHeight: 46 }} onPress={() => openComment(change.item_id)}><Text style={s.prose}>{sentence}</Text></Pressable>
          {change.after?.external_quote && <Text selectable style={s.note}>原文来源　{excerptSource(change.after)}</Text>}
          {change.after && <Text selectable style={s.note}>依据　{change.after.evidence}</Text>}
          {change.after?.external_speaker === 'quoted' && change.after.source === 'external_profile'
            ? <Text style={s.note}>他人引文仅供核对。若要描述自己，点这句并输入「改为……」。</Text>
            : <Toggle title={externalDraft ? '认可并保存这句描述' : '保存此项'} value={selected.includes(change.item_id)} set={v => check(ids => v ? [...ids, change.item_id] : ids.filter(id => id !== change.item_id))}/>}
        </View>;
      })}
      {draft.report && <Button kind="soft" title="整体修正草稿" onPress={() => openComment(null)}/>}
      <Button title={'确认保存（' + selected.length + ' 项）'} disabled={!selected.length} onPress={() => void run(async () => {
        const saved = await api<Profile>('/commit', { draft_id: draft.draft_id, selected });
        activeDraft.current = undefined; setDraft(undefined); setProfile({ ...saved, model_available: profile?.model_available });
        setRaw(''); setMode('read'); note('已确认保存到个人 Agent。');
      })}/>
      <Button title="放弃草稿" kind="text" onPress={() => Alert.alert('放弃本次草稿？', '已保存的画像会保留。', [
        { text: '继续检查' }, { text: '放弃', style: 'destructive', onPress: () => void run(discard) }])}/>
    </>}
    {mode === 'comment' && <>
      {selectedSentence && <View style={s.panel}><Text selectable style={s.prose}>{selectedSentence.text}</Text>
        {item && <>{item.external_quote && <Text selectable style={s.note}>原文摘录（{excerptSource(item)}）　{item.external_quote}</Text>}
          {item.evidence !== item.external_quote && <Text selectable style={s.note}>{item.external_quote ? '修正依据' : evidenceNames[item.kind] || '依据'}　{item.evidence}</Text>}
          <Text selectable style={s.note}>来源　{[sourceReport?.source_label, item.source === 'external_profile' ? undefined : item.source_hint || sourceNames[item.source] || item.source].filter(Boolean).join(' · ')}　·　适用时间　{item.time_hint || ({ recent: '近期', long_term: '长期', past: '过去' }[item.horizon] || '未说明')}</Text>
          <Text style={s.note}>{item.confirmed ? (item.external_quote ? '本人认可的自我描述' : '已确认') : '待确认'}　·　{item.match_allowed ? '允许匹配' : '未授权匹配'}</Text></>}</View>}
      <TextInput accessibilityLabel="修正意见" multiline style={s.input} maxLength={8000} placeholder="哪些理解需要调整？" value={comment} onChangeText={write}/>
      {(externalDraft || savedExternalInScope) && <Text style={s.note}>涉及外部描述的修正由当前服务本地处理。</Text>}
      {permission}<Button title="生成修改预览" disabled={!comment.trim()} onPress={() => void run(async () => {
        const payload = { text: comment, target_id: target || undefined, use_model: useModel };
        const result = draft?.report ? await api<Result>('/reports/' + draft.draft_id + '/feedback', payload)
          : await api<Result>('/feedback/preview', { ...payload, version: profile!.version });
        receive(result);
      })}/>
      <Button title="返回阅读" kind="text" onPress={() => { setMode(draft ? 'draft' : 'read'); fail(''); note(''); }}/>
    </>}
    </View>
  </Page>;
}
