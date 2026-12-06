import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { ActivityIndicator, Alert, Button, Text, View } from 'react-native';
import Storage from 'expo-sqlite/kv-store';
import * as Haptics from 'expo-haptics';
import { initial, type State } from './model';
import { setAccountCredential } from './agentApi';

const key = 'overlap.device.v1';
type Session = { state: State; save: (change: (state: State) => State) => boolean;
  account: string | null; selectAccount: (id: string | null, token?: string) => void };
const Context = createContext<Session | null>(null);
export function useSession() {
  const session = useContext(Context);
  if (!session) throw new Error('Missing session');
  return session;
}
export function SessionProvider({ children }: { children: ReactNode }) {
  const current = useRef<State>(initial());
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState(false);
  const [account, setAccount] = useState<string | null>(null);
  const [attempt, reload] = useState(0);
  useEffect(() => {
    let live = true;
    async function load() {
      try {
        const raw = await Storage.getItemAsync(key);
        const saved = raw === null ? initial() : JSON.parse(raw);
        if (saved.format !== 1 || !['A', 'B'].includes(saved.active) ||
            !['A', 'B'].every(id => Array.isArray(saved.people?.[id]?.lines) &&
            saved.people[id].grants && ['pending','accepted','later','declined'].includes(saved.replies?.[id]))) {
          throw new Error('Invalid saved session');
        }
        if (live) { current.current = saved; setState(saved); }
      } catch { if (live) setError(true); }
    }
    void load();
    return () => { live = false; };
  }, [attempt]);
  function save(change: (state: State) => State) {
    try {
      const next = change(current.current);
      Storage.setItemSync(key, JSON.stringify(next));
      current.current = next;
      setState(next);
      void Haptics.selectionAsync().catch(() => {});
      return true;
    } catch (e) {
      Alert.alert('未能保存', e instanceof Error ? e.message : '请稍后重试。');
      return false;
    }
  }
  if (!state) return <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center', gap: 20, backgroundColor: '#FAF7F0' }}>
    {error ? <><Text>无法读取本机记录。</Text><Button title="重新读取" onPress={() => { setError(false); reload(n => n + 1); }}/>
      <Button title="清除损坏的记录" onPress={() => Alert.alert('清除本机记录？', '两个演示身份的资料都会清除。', [
        { text: '取消' }, { text: '清除', style: 'destructive', onPress: () => save(initial) },
      ])}/></> : <ActivityIndicator accessibilityLabel="正在读取本机记录" color="#92573E"/>}
  </View>;
  function selectAccount(id: string | null, token = '') {
    setAccountCredential(token); setAccount(id);
  }
  return <Context.Provider value={{ state, save, account, selectAccount }}>{children}</Context.Provider>;
}
