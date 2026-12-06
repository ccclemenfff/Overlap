import { router } from 'expo-router';
import { Text, View } from 'react-native';
import { disclosure, other, phase } from '../../src/model';
import { useSession } from '../../src/session';
import { Participant } from '../../src/participant';
import { Button, Heading, Landscape, Page, Row, s } from '../../src/ui';

export default function Home() {
  const { state, account } = useSession();
  if (account) return <Participant key={account} home/>;
  const person = state.people[state.active];
  const stage = phase(state);
  const offered = stage === 'offered';
  const waiting = offered && state.replies[state.active] === 'accepted';
  const connected = stage === 'connected';
  return <Page>
    <Heading title={offered ? '本周的相遇' : '首页'}/>
    {offered ? <View style={s.block}>
      <Landscape/>
      <Text style={s.label}>街区声音散步 · 本周末</Text>
      <Text style={s.heading}>{waiting ? '你已接受，等待对方确认' : '一起听听这条街'}</Text>
      <Text style={s.body}>一个人正在收集街区的声音，另一个人愿意带初学者出门听一听。</Text>
      <Button title="查看这次相遇" onPress={() => router.navigate('/encounter')}/>
    </View> : <View style={s.panel}>
      <Text style={s.label}>个人 Agent · {person.version ? '已读过你的描述' : '等待上下文'}</Text>
      <Text style={s.heading}>{!person.version ? '从一段关于你的描述开始' : connected ? '你们都愿意认识' : '暂时没有新的邀请'}</Text>
      <Text style={s.body}>{!person.version ? '导入演示报告，读一读 Agent 对这位虚构人物的理解。'
        : connected ? '这次介绍已保存在最近的连接里。' : '你的意愿已经记下，有合适的机会时会出现在这里。'}</Text>
      {!person.version && <Button title="导入演示上下文" onPress={() => router.push('/import')}/>}
    </View>}
    {!!person.version && <Row title="我的个人 Agent" detail={'阅读与修正画像 · 第 ' + person.version + ' 版'} onPress={() => router.navigate('/agent')}/>}
    {connected && <View style={s.block}><Text style={s.heading}>最近的连接</Text>
      <Row title={disclosure(state, other(state.active))[0] || '街区声音伙伴'} detail="街区声音散步 · 双方已确认" onPress={() => router.navigate('/encounter')}/></View>}
  </Page>;
}
