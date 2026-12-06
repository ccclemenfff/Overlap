import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { SessionProvider } from '../src/session';
import { c } from '../src/ui';

export default function Layout() {
  return <SessionProvider><StatusBar style="dark"/><Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: c.paper } }}>
    <Stack.Screen name="(tabs)"/>
    {['account', 'import', 'edit', 'permissions'].map(name => <Stack.Screen key={name} name={name} options={{ presentation: 'formSheet', sheetGrabberVisible: true, sheetAllowedDetents: [1], gestureEnabled: true }}/>)}
  </Stack></SessionProvider>;
}
