import { router } from 'expo-router';
import { Alert, Text, View } from 'react-native';
import { demo, disclosure, other, phase, respond } from '../../src/model';
import { useSession } from '../../src/session';
import { Participant } from '../../src/participant';
import { Button, Heading, Page, Row, s } from '../../src/ui';

const labels = { pending: '待确认', accepted: '已接受', later: '已暂缓', declined: '已结束' };
export default function Encounter() {
  const { state, save, account } = useSession();
  if (account) return <Participant key={account}/>;
  const id = state.active, peer = other(id), stage = phase(state);
  const mine = state.replies[id];
  const { alias, address } = state.people[id].grants;
  const sharedFields = [alias && '称呼', address && '示例邮箱'].filter(Boolean).join('、');
  if (stage === 'quiet') return <Page><Heading title="相遇" detail="虚构演示 · 当前身份的连接机会"/>
    <Text style={s.heading}>还没有合适的邀请</Text><Text style={s.body}>双方的意愿、近期计划和授权都合适时，邀请才会出现。</Text>
    <Row title="查看我的社交意愿" onPress={() => router.navigate('/agent')}/></Page>;
  if (stage === 'later') return <Page><Heading title="这次邀请已暂缓" detail="双方的介绍信息仍然保密。"/>
    {mine === 'later' && <Button title="重新查看邀请" onPress={() => save(st => respond(st, 'pending'))}/>}</Page>;
  return <Page><Heading title={stage === 'connected' ? '你们已经连接' : '一起听听这条街'} detail="街区声音散步 · 本周末"/>
    {stage === 'connected' ? <View style={s.panel}><Text style={s.label}>双方确认后的介绍</Text>
      <Text style={s.heading}>{disclosure(state, peer).join(' · ') || '对方暂未分享名片字段'}</Text>
      <Text selectable style={s.note}>你已分享：{disclosure(state, id).join(' · ') || '暂无名片字段'}</Text></View> :
      <View style={s.panel}><Text style={s.label}>匿名邀请</Text><Text style={s.heading}>{demo.preview[id][0]}</Text>
        <Text style={s.body}>一个人想学习采集环境声，另一个人愿意带新手听一段街区。可以从交换一段录音开始。</Text></View>}
    <View style={s.block}><Text style={s.heading}>为什么是现在</Text><Text style={s.body}>演示中的这个周末，双方都计划做声音散步，也都确认愿意结伴。</Text></View>
    <View style={s.rule}><Text style={s.heading}>对方现在可以看到</Text>
      <Text selectable style={s.prose}>「{demo.profiles[id].excerpt}」</Text>
      <Text style={s.note}>这句匿名摘要与你本周末的结伴意愿是本次推荐的依据。报告原文和逐句评论仅自己可见。</Text></View>
    <View style={s.block}><Text style={s.label}>确认状态</Text><Text style={s.body}>你 · {labels[mine]}　　对方 · {labels[state.replies[peer]]}</Text>
      {stage === 'offered' && <Text style={s.note}>双方接受后，你允许分享：{sharedFields || '无介绍字段'}。</Text>}</View>
    {stage === 'offered' && <>{mine !== 'accepted' && <Button title="愿意认识" onPress={() => save(st => respond(st, 'accepted'))}/>}
      <Button kind="soft" title="暂缓这次邀请" onPress={() => save(st => respond(st, 'later'))}/>
      <Button kind="text" title="拒绝这次邀请" onPress={() => Alert.alert('结束这次邀请？','这次机会将从双方的页面中移除。', [
        { text: '返回' }, { text: '拒绝', style: 'destructive', onPress: () => save(st => respond(st, 'declined')) }])}/></>}
  </Page>;
}
