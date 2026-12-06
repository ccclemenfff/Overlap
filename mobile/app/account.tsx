import { router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { Alert, Text, TextInput, View } from 'react-native';
import { demoOnly, request, server } from '../src/agentApi';
import { demo, initial } from '../src/model';
import { useSession } from '../src/session';
import { Button, Heading, Page, s } from '../src/ui';

export default function Account() {
  const { state, save, account, selectAccount } = useSession();
  const [token, setToken] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [login, setLogin] = useState(false);
  const live = useRef(true);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  async function connect() {
    setBusy(true); setError('');
    try {
      const key = token.trim();
      const me = await request<{ id: string }>('/me', undefined, 'GET', key);
      if (!me.id) throw new Error('服务没有返回有效身份。');
      if (live.current) { selectAccount(me.id, key); setToken(''); router.dismissTo('/'); }
    } catch (e) { if (live.current) setError(e instanceof Error ? e.message : '连接失败，请检查服务。'); }
    finally { if (live.current) setBusy(false); }
  }
  return <Page sheet><Heading title="切换身份" detail="同机双人演示 · 各自的画像、授权和答复分别保存。"/>
    {(['A', 'B'] as const).map(id => <Button key={id} kind={!account && id === state.active ? 'primary' : 'soft'} title={id + '　' + demo.profiles[id].name + (!account && id === state.active ? '　· 当前' : '')}
      onPress={() => { if (save(st => ({ ...st, active: id }))) { selectAccount(null); router.back(); } }}/>)}
    {!demoOnly && <Button title={account ? '切换服务账号' : '连接服务账号'} kind="soft" onPress={() => setLogin(v => !v)}/>}
    {login && <View style={s.panel}><Text style={s.label}>参与者服务 · {server}</Text>
      <Text style={s.note}>使用服务端签发的个人令牌读取自己的画像与邀请。令牌仅在这次打开 App 期间使用。</Text>
      <TextInput secureTextEntry autoCapitalize="none" autoCorrect={false} accessibilityLabel="个人令牌" placeholder="个人令牌" style={[s.input, { minHeight: 48 }]} value={token} onChangeText={setToken}/>
      {!!error && <Text style={s.note}>{error}</Text>}<Button title={busy ? '连接中…' : '使用这个账号'} disabled={!token.trim() || busy} onPress={() => void connect()}/></View>}
    <View style={s.panel}><Text style={s.label}>演示反例 · 不参与介绍</Text><Text style={s.heading}>同样喜欢录音的苏遥</Text>
      <Text style={s.body}>「{demo.counterexample.intent}」</Text><Text style={s.note}>虽然也喜欢{demo.counterexample.interest}，苏遥明确排除了新连接。规则引擎跳过了涉及此人的机会。</Text></View>
    <Text style={s.note}>A、B、苏遥和联系方式均为虚构。演示画像和邀请使用预先计算的样例。</Text>
    <Button title="从头演示" kind="text" onPress={() => Alert.alert('重置双人演示？','两个演示身份将恢复到导入前。', [
      { text: '取消' }, { text: '重置', style: 'destructive', onPress: () => { if (save(initial)) router.dismissTo('/'); } }])}/>
  </Page>;
}
