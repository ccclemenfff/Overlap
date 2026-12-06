import { router } from 'expo-router';
import { Pressable, Text, View } from 'react-native';
import { demo } from '../../src/model';
import { demoOnly } from '../../src/agentApi';
import { useSession } from '../../src/session';
import { Button, Heading, Page, Row, s } from '../../src/ui';

export default function Agent() {
  const { state, account } = useSession();
  if (account) return <Page><Heading title="个人 Agent" detail="服务账号 · 私人上下文"/>
    <Row title="我的真实报告" detail="阅读已保存的画像、导入报告或留下修正" onPress={() => router.push('/personal')}/></Page>;
  const p = state.people[state.active];
  return <Page><Heading title="关于你的理解" detail={'虚构演示 · ' + demo.profiles[state.active].name}/>
    {p.lines.length ? <>
      <View style={s.rule}><Text style={s.label}>个人描述　/　第 {p.version} 版</Text>
        <Text style={s.note}>轻点或长按一句话，留下你的修正。</Text>
        {p.lines.map((line, i) => <Pressable key={i} accessibilityRole="button" accessibilityLabel={line + '，评论此句'}
          onPress={() => router.push({ pathname: '/edit', params: { i: String(i) } })}
          onLongPress={() => router.push({ pathname: '/edit', params: { i: String(i) } })}
          style={({ pressed }) => ({ minHeight: 48, paddingVertical: 8, borderRadius: 6, backgroundColor: pressed ? '#F2F2F7' : 'transparent' })}><Text style={s.prose}>{line}</Text></Pressable>)}</View>
      <Button title="修改整篇描述" kind="soft" onPress={() => router.push('/edit')}/>
      {p.lastEdit && <View style={s.panel}><Text style={s.label}>最近一次修正</Text>
        <Text style={s.note}>之前</Text><Text selectable style={s.body}>{p.lastEdit.before}</Text>
        <Text style={s.note}>现在</Text><Text selectable style={s.body}>{p.lastEdit.after}</Text></View>}
    </> : <View style={s.panel}><Text style={s.heading}>从一份报告开始</Text>
      <Text style={s.body}>导入这位虚构人物的上下文，读一读 Agent 对其生活与社交意愿的描述。</Text>
      <Button title="导入演示上下文" onPress={() => router.push('/import')}/></View>}
    <Row title="数据与授权" detail="读取范围、匿名摘要和介绍名片" onPress={() => router.push('/permissions')}/>
    {!demoOnly && <Row title="我的真实报告" detail="导入文件或粘贴报告，连接个人 Agent 服务" onPress={() => router.push('/personal')}/>}
    {!!p.version && <Row title="重新导入演示报告" onPress={() => router.push('/import')}/>}
  </Page>;
}
