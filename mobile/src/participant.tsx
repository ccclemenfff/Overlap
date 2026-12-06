import { useCallback, useRef, useState } from 'react';
import { ActivityIndicator, Alert, AppState, Text, View } from 'react-native';
import { router, useFocusEffect } from 'expo-router';
import { api, request, type Profile } from './agentApi';
import { Button, Heading, Page, Row, s } from './ui';

type Opportunity = { id: string; state: string; your_side: 'A' | 'B'; summary?: string;
  explanation?: { action: string; why_now: string; disclosure: string; own_window: { start: string; end: string };
    own_evidence: { id: string; topic: string }[] };
  introduction?: { display_name?: string; email?: string; phone?: string } };
const active = (op: Opportunity) => ['Pending', 'Accepted by A', 'Accepted by B'].includes(op.state);
const mutual = (op: Opportunity) => op.state === 'Mutual Accepted';
function status(op: Opportunity) {
  if (op.state.startsWith('Accepted by ')) return op.state === 'Accepted by ' + op.your_side ? '你已接受 · 对方待确认' : '对方已接受 · 你待确认';
  return ({ Pending: '双方待确认', Deferred: '已暂缓', 'Mutual Accepted': '双方已接受' })[op.state] ?? '已结束';
}
export function Participant({ home = false }: { home?: boolean }) {
  const [list, setList] = useState<Opportunity[] | null>(null), [error, setError] = useState('');
  const [version, setVersion] = useState<number | null>(null);
  const generation = useRef(0), focused = useRef(false), acting = useRef(false);
  const reload = useCallback(async () => {
    const ticket = ++generation.current;
    setList(null); setError(''); setVersion(null);
    try {
      const [items, profile] = await Promise.all([request<Opportunity[]>('/me/opportunities'),
        home ? api<Profile>('/profile').catch(() => null) : null]);
      if (generation.current === ticket && focused.current) { setList(items); setVersion(profile?.version ?? null); }
    } catch (e) { if (generation.current === ticket && focused.current) setError(e instanceof Error ? e.message : '读取邀请失败。'); }
  }, [home]);
  useFocusEffect(useCallback(() => {
    focused.current = true; void reload();
    const sub = AppState.addEventListener('change', next => {
      if (next === 'active') void reload();
      else { ++generation.current; setList(null); }
    });
    return () => { focused.current = false; ++generation.current; setList(null); sub.remove(); };
  }, [reload]));
  async function decide(id: string, action: string) {
    if (acting.current) return;
    acting.current = true;
    const ticket = ++generation.current; setList(null);
    try { await request('/me/opportunities/' + encodeURIComponent(id) + '/decision', { action }); }
    catch (e) { if (ticket === generation.current && focused.current) Alert.alert('未完成操作', e instanceof Error ? e.message : '请重新读取状态。'); }
    finally { acting.current = false; if (focused.current) void reload(); }
  }
  const open = list?.filter(active) ?? [], connected = list?.filter(mutual) ?? [];
  return <Page><Heading title={home ? '首页' : '相遇'} detail="服务账号 · 仅显示当前授权的内容"/>
    {error ? <Text style={s.body}>{error}</Text> : !list ? <ActivityIndicator accessibilityLabel="正在读取连接"/> : home ? <>
      <View style={s.panel}>
        <Text style={s.heading}>{open.length ? '有一份邀请等你查看' : version === 0 ? '从一段关于你的描述开始' : '暂无新的邀请'}</Text>
        {open.length > 0 ? <Button title="阅读邀请" onPress={() => router.navigate('/encounter')}/> :
          version === 0 && <Button title="导入我的描述" onPress={() => router.push('/personal')}/>}
      </View>
      <Row title="我的个人 Agent" detail={version ? '已保存画像 · 第 ' + version + ' 版' : '查看我的个人报告'} onPress={() => router.push('/personal')}/>
      {connected.length > 0 && <View style={s.block}><Text style={s.heading}>最近的连接</Text>{connected.slice(-3).reverse().map(op =>
        <Row key={op.id} title={op.introduction?.display_name || '已建立的连接'} detail={op.summary} onPress={() => router.navigate('/encounter')}/>)}</View>}
    </> : <>
      {!list.some(op => active(op) || mutual(op) || op.state === 'Deferred') && <Text style={s.body}>暂时没有需要查看的邀请。</Text>}
      {list.filter(op => active(op) || mutual(op) || op.state === 'Deferred').map(op => <View key={op.id} style={s.panel}>
        <Text style={s.label}>{status(op)}</Text>
        {op.state !== 'Deferred' && <Text selectable style={s.heading}>{op.explanation?.action || op.summary}</Text>}
        {op.state !== 'Deferred' && op.explanation && <View style={s.block}>
          {!!op.summary && <Text selectable style={s.body}>{op.summary}</Text>}
          <Text style={s.label}>为什么是现在</Text><Text style={s.body}>{op.explanation.why_now}</Text>
          <Text style={s.note}>你的时间范围　{op.explanation.own_window.start} — {op.explanation.own_window.end}</Text>
          <Text style={s.label}>你的依据与披露范围</Text><Text style={s.note}>{op.explanation.own_evidence.map(e => e.topic).join('、')}</Text>
          <Text style={s.note}>{op.explanation.disclosure}</Text>
        </View>}
        {mutual(op) && <><Text style={s.note}>对方允许披露的名片</Text><Text selectable style={s.body}>
          {[op.introduction?.display_name, op.introduction?.email, op.introduction?.phone].filter(Boolean).join('\n') || '暂无对外分享的字段'}
        </Text></>}
        {active(op) && <>{op.state !== 'Accepted by ' + op.your_side && <Button title="愿意认识" onPress={() => void decide(op.id, 'accept')}/>}
          <Button title="暂缓" kind="soft" onPress={() => void decide(op.id, 'defer')}/>
          <Button title="拒绝" kind="text" onPress={() => Alert.alert('结束这次邀请？', '服务端将关闭这次机会。', [
            { text: '取消' }, { text: '拒绝', style: 'destructive', onPress: () => void decide(op.id, 'reject') }])}/></>}
        {op.state === 'Deferred' && <Button title="恢复我的暂缓" kind="soft" onPress={() => void decide(op.id, 'resume')}/>}
      </View>)}
    </>}
    <Button title="刷新状态" kind="text" onPress={() => void reload()}/>
  </Page>;
}
