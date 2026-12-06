import { useState } from 'react';
import { router, useLocalSearchParams } from 'expo-router';
import { Text, TextInput, View } from 'react-native';
import { demo, revise } from '../src/model';
import { useSession } from '../src/session';
import { Button, Heading, Page, s } from '../src/ui';

export default function Edit() {
  const { state, save } = useSession();
  const { i } = useLocalSearchParams<{ i?: string }>();
  const index = i === undefined ? null : Number(i);
  const lines = state.people[state.active].lines;
  const [comment, setComment] = useState('');
  const [preview, setPreview] = useState(false);
  const [error, setError] = useState('');
  const before = index === null ? lines.join('\n') : lines[index];
  const after = comment.trim() === demo.comment ? demo.opened : comment.trim();
  return <Page sheet><Heading title={index === null ? '修改整篇描述' : '评论这句话'} detail="演示模式 · 示例评论有预设改写，其余文字按你的原话替换。"/>
    <View style={s.panel}><Text style={s.label}>原来的理解</Text><Text selectable style={s.prose}>{before}</Text></View>
    <TextInput accessibilityLabel="我的修正" placeholder="我希望这样描述……" multiline maxLength={16000} value={comment}
      onChangeText={v => { setComment(v); setPreview(false); setError(''); }} style={s.input}/>
    {state.active === 'A' && index === 2 && <Button kind="soft" title="使用示例：周末愿意结伴" onPress={() => { setComment(demo.comment); setPreview(false); }}/>}
    {preview && <View style={s.panel}><Text style={s.label}>新的理解</Text><Text selectable style={s.prose}>{after}</Text></View>}
    {!!error && <Text accessibilityLiveRegion="polite" style={s.note}>{error}</Text>}
    <Button disabled={!comment.trim()} title={preview ? '确认修正并重新评估' : '预览修改'} onPress={() => {
      if (preview) { if (save(st => revise(st, index, comment))) router.back(); }
      else { try { revise(state, index, comment); setPreview(true); } catch (e) { setError(String(e)); } }
    }}/>
  </Page>;
}
