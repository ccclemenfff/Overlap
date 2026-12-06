import { NativeTabs } from 'expo-router/native-tabs';
import { c } from '../../src/ui';

export default function Tabs() {
  return <NativeTabs tintColor={c.accent} labelStyle={{ fontSize: 10 }} backgroundColor={c.paper} indicatorColor={c.wash}>
    <NativeTabs.Trigger name="index"><NativeTabs.Trigger.Icon sf="house" md="home"/><NativeTabs.Trigger.Label>首页</NativeTabs.Trigger.Label></NativeTabs.Trigger>
    <NativeTabs.Trigger name="agent"><NativeTabs.Trigger.Icon sf="book" md="menu_book"/><NativeTabs.Trigger.Label>个人 Agent</NativeTabs.Trigger.Label></NativeTabs.Trigger>
    <NativeTabs.Trigger name="encounter"><NativeTabs.Trigger.Icon sf="person.2" md="group"/><NativeTabs.Trigger.Label>相遇</NativeTabs.Trigger.Label></NativeTabs.Trigger>
  </NativeTabs>;
}
