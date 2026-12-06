import { router } from 'expo-router';
import { Alert, Switch, Text, View } from 'react-native';
import { contact, demo, forget, setGrant, type Grant } from '../src/model';
import { useSession } from '../src/session';
import { Button, Heading, Page, s } from '../src/ui';

export default function Permissions() {
  const { state, save } = useSession();
  const p = state.people[state.active];
  const rows: [Grant, string, string][] = [
    ['match', '用于匹配', '周末安排、声音采集兴趣和社交意愿'],
    ['preview', '匿名预览', demo.profiles[state.active].excerpt],
    ['alias', '介绍时分享称呼', demo.profiles[state.active].name],
    ['address', '介绍时分享示例邮箱', contact(state.active)],
  ];
  return <Page sheet><Heading title="数据与授权" detail="虚构演示 · 仅对当前身份生效"/>
    <View style={s.panel}><Text style={s.label}>读取范围</Text><Text style={s.body}>{p.version ? '本机导入的演示报告和你确认的修正。' : '尚未授权读取报告。'}</Text></View>
    {rows.map(([key, title, detail]) => <View key={key} style={[s.rule, s.bar]}><View style={{ flex: 1, paddingRight: 12 }}><Text style={s.heading}>{title}</Text><Text style={s.note}>{detail}</Text></View>
      <Switch accessibilityLabel={title} disabled={p.source !== 'sample'} value={p.grants[key]} onValueChange={v => { save(st => setGrant(st, key, v)); }}/></View>)}
    {!!p.version && <Button title="删除我的演示资料" kind="text" onPress={() => Alert.alert('删除这个身份的演示资料？', '画像和授权将一并清除。', [
      { text: '取消' }, { text: '删除', style: 'destructive', onPress: () => { if (save(forget)) router.back(); } }])}/>}
  </Page>;
}
