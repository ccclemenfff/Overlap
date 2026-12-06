import type { ReactNode } from 'react';
import { Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { router, usePathname } from 'expo-router';
import { useSession } from './session';

export const c = { paper: '#FFFFFF', ink: '#1C1C1E', muted: '#64666D', accent: '#3658A6', line: '#DFE0E4', wash: '#F2F2F7', white: '#FFFFFF' };
export const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.paper },
  content: { gap: 24, paddingHorizontal: 20, paddingTop: 8, paddingBottom: 48, width: '100%', maxWidth: 650, alignSelf: 'center' },
  bar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  brand: { fontSize: 20, fontWeight: '600', color: c.ink, letterSpacing: -0.6 },
  title: { fontSize: 32, fontWeight: '700', color: c.ink, lineHeight: 42 },
  heading: { fontSize: 20, fontWeight: '600', color: c.ink, lineHeight: 29 },
  prose: { fontSize: 17, lineHeight: 31, color: c.ink },
  body: { fontSize: 17, lineHeight: 26, color: c.ink },
  note: { fontSize: 13, lineHeight: 21, color: c.muted },
  label: { fontSize: 13, color: c.muted, lineHeight: 20 },
  panel: { padding: 16, borderRadius: 14, backgroundColor: c.wash, gap: 12 },
  block: { gap: 8 }, rule: { borderTopWidth: StyleSheet.hairlineWidth, borderColor: c.line, paddingTop: 16, gap: 8 },
  input: { color: c.ink, backgroundColor: c.white, borderColor: c.line, borderWidth: 1, borderRadius: 12, padding: 16, minHeight: 120, textAlignVertical: 'top', fontSize: 17, lineHeight: 26 },
});
export function Button({ title, onPress, kind = 'primary', disabled }: { title: string; onPress: () => void; kind?: 'primary' | 'soft' | 'text'; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={({ pressed }) => ({ minHeight: 48, paddingHorizontal: 14, paddingVertical: 10, justifyContent: 'center', alignItems: 'center', borderRadius: 12,
      opacity: disabled ? 0.45 : pressed ? 0.72 : 1, backgroundColor: kind === 'primary' ? c.accent : kind === 'soft' ? c.wash : 'transparent' })}>
    <Text style={{ fontWeight: '500', fontSize: 17, color: kind === 'primary' ? c.white : c.ink }}>{title}</Text>
  </Pressable>;
}
export function Page({ children, sheet = false }: { children: ReactNode; sheet?: boolean }) {
  const { state, account } = useSession();
  const insets = useSafeAreaInsets();
  const path = usePathname();
  const raised = sheet && Platform.OS === 'android' && path !== '/personal';
  const content = <SafeAreaView style={[s.page, raised && { borderTopLeftRadius: 20, borderTopRightRadius: 20, overflow: 'hidden' }]} edges={raised ? ['right', 'left'] : ['top', 'right', 'left']}>
    <KeyboardAvoidingView style={s.page} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentInsetAdjustmentBehavior="never" keyboardShouldPersistTaps="handled" contentContainerStyle={[s.content, { paddingBottom: sheet ? 24 + insets.bottom : 88 + insets.bottom }]}>
        {sheet ? <View style={s.bar}><Button title="关闭" kind="text" onPress={() => router.back()}/></View> :
          <View style={s.bar}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}><View accessible={false} style={{ width: 32, height: 24, justifyContent: 'center' }}>
              {[0, 10].map(offset => <View key={offset} style={{ position: 'absolute', left: offset, width: 19, height: 19, borderRadius: 10, borderWidth: 2, borderColor: c.accent }}/>)}
            </View><Text style={s.brand}>Overlap</Text></View>
            <Pressable accessibilityRole="button" onPress={() => router.push('/account')}
              style={{ minHeight: 48, minWidth: 48, flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <Text style={s.note}>{account ? '服务账号' : '虚构演示 · ' + state.active}</Text>
              <Text style={s.note}>⌄</Text>
            </Pressable>
          </View>}
        {children}
      </ScrollView>
    </KeyboardAvoidingView>
  </SafeAreaView>;
  return raised ? <View style={{ flex: 1, backgroundColor: 'rgba(24,39,31,0.34)' }}>
    <Pressable accessibilityRole="button" accessibilityLabel="收起弹层" style={{ height: Math.max(44, insets.top + 20) }} onPress={() => router.back()}/>
    {content}</View> : content;
}
export function Landscape() {
  return <View style={{ width: '100%', aspectRatio: 2.38, borderRadius: 16, overflow: 'hidden', backgroundColor: c.wash }}>
    <Image accessible={false} source={require('../assets/soundwalk.jpg')} resizeMode="cover" style={{ width: '100%', height: '100%' }}/>
  </View>;
}
export function Heading({ title, detail }: { title: string; detail?: string }) {
  return <View style={s.block}><Text accessibilityRole="header" style={s.title}>{title}</Text>{detail && <Text style={s.note}>{detail}</Text>}</View>;
}
export function Row({ title, detail, onPress }: { title: string; detail?: string; onPress: () => void }) {
  return <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => [s.rule, s.bar, { minHeight: 56, paddingBottom: 9, opacity: pressed ? .65 : 1 }]}>
    <View style={{ flex: 1, gap: 3 }}><Text style={s.body}>{title}</Text>{detail && <Text style={s.note}>{detail}</Text>}</View><Text style={s.body}>›</Text>
  </Pressable>;
}
