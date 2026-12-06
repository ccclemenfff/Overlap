import { useState } from 'react';
import { router } from 'expo-router';
import { Switch, Text, View } from 'react-native';
import { demo, importReport, contact } from '../src/model';
import { useSession } from '../src/session';
import { Button, Heading, Page, s } from '../src/ui';

export default function Import() {
  const { state, save } = useSession();
  const [allow, setAllow] = useState(false);
  const p = demo.profiles[state.active];
  return <Page sheet><Heading title="导入演示上下文" detail="虚构人物 · 预设报告与描述 · 保存在本机"/>
    <View style={s.panel}><Text style={s.label}>{p.name}的报告</Text><Text selectable style={s.prose}>{p.report}</Text></View>
    <View style={s.block}><Text style={s.heading}>这次演示的授权</Text>
      <Text style={s.body}>允许读取以上报告，用周末安排、声音采集兴趣与社交意愿发现连接。</Text>
      <Text style={s.body}>对方可先看到匿名摘要「{p.excerpt}」。双方接受后，可看到演示称呼「{p.name}」和示例邮箱 {contact(state.active)}。</Text>
      <Text style={s.note}>可以在「数据与授权」里随时关闭单项许可。</Text></View>
    <View style={s.bar}><Text style={s.body}>同意以上演示授权</Text><Switch accessibilityLabel="同意以上演示授权" value={allow} onValueChange={setAllow}/></View>
    <Button title={state.people[state.active].version ? '替换演示画像' : '导入并查看画像'} disabled={!allow} onPress={() => {
      if (save(st => importReport(st, 'sample', p.report, { match: true, preview: true, alias: true, address: true }))) router.dismissTo('/agent');
    }}/>
  </Page>;
}
