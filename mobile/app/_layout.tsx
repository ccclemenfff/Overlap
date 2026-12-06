import { Stack } from 'expo-router';
import { Platform } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { SessionProvider } from '../src/session';
import { c } from '../src/ui';

export default function Layout() {
  return <SessionProvider><StatusBar style="dark"/><Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: c.paper } }}>
    <Stack.Screen name="(tabs)"/>
    {['account', 'import', 'edit', 'permissions'].map(name => <Stack.Screen key={name} name={name} options={Platform.OS === 'ios'
      ? { presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: [1], gestureEnabled: true }
      : { presentation: 'transparentModal', animation: 'slide_from_bottom', contentStyle: { backgroundColor: 'transparent' } }}/>)}
  </Stack></SessionProvider>;
}
