import type { ReactNode } from 'react';
import { Image, KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { useSession } from './session';

export const c = { paper: '#FAF7F0', ink: '#263B32', muted: '#596760', rust: '#994B34', line: '#DCDDD0', wash: '#E9EDE2', white: '#FFFCF6' };
export const s = StyleSheet.create({
  page: { flex: 1, backgroundColor: c.paper },
  content: { gap: 19, paddingHorizontal: 24, paddingTop: 12, paddingBottom: 48, width: '100%', maxWidth: 650, alignSelf: 'center' },
  bar: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  brand: { fontSize: 25, color: c.ink, fontFamily: Platform.select({ ios: 'Georgia', android: 'serif' }), letterSpacing: -1.3 },
  title: { fontSize: 32, fontWeight: '600', color: c.ink, lineHeight: 44 },
  heading: { fontSize: 20, fontWeight: '600', color: c.ink, lineHeight: 30 },
  prose: { fontSize: 19, lineHeight: 34, color: c.ink },
  body: { fontSize: 16, lineHeight: 26, color: c.ink },
  note: { fontSize: 14, lineHeight: 23, color: c.muted },
  label: { fontSize: 13, fontWeight: '600', color: c.rust, lineHeight: 21 },
  panel: { padding: 18, borderRadius: 16, borderWidth: 1, borderColor: c.line, backgroundColor: c.white, gap: 9 },
  block: { gap: 8 }, rule: { borderTopWidth: StyleSheet.hairlineWidth, borderColor: c.line, paddingTop: 16, gap: 8 },
  input: { color: c.ink, backgroundColor: c.white, borderColor: c.line, borderWidth: 1, borderRadius: 12, padding: 14, minHeight: 120, textAlignVertical: 'top', fontSize: 17, lineHeight: 26 },
});
export function Button({ title, onPress, kind = 'primary', disabled }: { title: string; onPress: () => void; kind?: 'primary' | 'soft' | 'text'; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={({ pressed }) => ({ minHeight: 46, paddingHorizontal: 14, paddingVertical: 10, justifyContent: 'center', alignItems: 'center', borderRadius: 12,
      opacity: disabled ? 0.45 : pressed ? 0.72 : 1, backgroundColor: kind === 'primary' ? c.ink : kind === 'soft' ? c.wash : 'transparent' })}>
    <Text style={{ fontWeight: '600', fontSize: 15, color: kind === 'primary' ? c.white : c.ink }}>{title}</Text>
  </Pressable>;
}
export function Page({ children, sheet = false }: { children: ReactNode; sheet?: boolean }) {
  const { state } = useSession();
  const insets = useSafeAreaInsets();
  return <SafeAreaView style={s.page} edges={['top', 'right', 'left']}>
    <KeyboardAvoidingView style={s.page} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentInsetAdjustmentBehavior="never" keyboardShouldPersistTaps="handled" contentContainerStyle={[s.content, { paddingBottom: sheet ? 24 + insets.bottom : 88 + insets.bottom }]}>
        {sheet ? <View style={[s.bar, { justifyContent: 'flex-end' }]}><Button title="关闭" kind="text" onPress={() => router.back()}/></View> :
          <View style={s.bar}>
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 5 }}><Image source={require('../assets/mark.png')} style={{ width: 35, height: 35 }}/><Text style={s.brand}>Overlap</Text></View>
            <Button title={'演示身份 ' + state.active + '  ⌄'} kind="soft" onPress={() => router.push('/account')}/>
          </View>}
        {children}
      </ScrollView>
    </KeyboardAvoidingView>
  </SafeAreaView>;
}
export function Landscape() {
  return <Image accessible={false} source={require('../assets/soundwalk.jpg')} resizeMode="cover" style={{ width: '100%', aspectRatio: 2.38, borderRadius: 16, backgroundColor: c.wash }}/>;
}
export function Heading({ title, detail }: { title: string; detail?: string }) {
  return <View style={s.block}><Text accessibilityRole="header" style={s.title}>{title}</Text>{detail && <Text style={s.note}>{detail}</Text>}</View>;
}
export function Row({ title, detail, onPress }: { title: string; detail?: string; onPress: () => void }) {
  return <Pressable accessibilityRole="button" onPress={onPress} style={({ pressed }) => [s.rule, s.bar, { minHeight: 56, paddingBottom: 9, opacity: pressed ? .65 : 1 }]}>
    <View style={{ flex: 1, gap: 3 }}><Text style={s.body}>{title}</Text>{detail && <Text style={s.note}>{detail}</Text>}</View><Text style={s.body}>›</Text>
  </Pressable>;
}
