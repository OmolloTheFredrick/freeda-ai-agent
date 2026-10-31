import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import * as IntentLauncher from 'expo-intent-launcher';

import { ActionCards, type ActionId } from './components/ActionCards';
import { Backdrop } from './components/Backdrop';
import { Footer } from './components/Footer';
import { Greeting } from './components/Greeting';
import { Header } from './components/Header';
import { StatusPanel } from './components/StatusPanel';
import { OrbLayer } from './orb/OrbLayer';
import { COLORS, useMetrics } from './theme';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
];

type Clock = { clock: string; greeting: string };

// Formatted by hand rather than with Intl: no locale data to ship, and the
// launcher only needs one fixed format.
function readClock(now: Date): Clock {
  const hours = now.getHours();
  const hour12 = hours % 12 || 12;
  const minutes = String(now.getMinutes()).padStart(2, '0');
  const meridiem = hours >= 12 ? 'PM' : 'AM';

  return {
    clock: `${WEEKDAYS[now.getDay()]}, ${MONTHS[now.getMonth()]} ${now.getDate()}   ${hour12}:${minutes} ${meridiem}`,
    greeting: hours < 12 ? 'Good morning' : hours < 18 ? 'Good afternoon' : 'Good evening',
  };
}

function useClock(): Clock {
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    // The header shows minutes, so a half-minute tick is plenty.
    const timer = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(timer);
  }, []);

  return readClock(now);
}

type LauncherAction = ActionId | 'mic';

/**
 * Android TV home screen.
 *
 * The chrome is native React Native; only the orb lives in a WebView (see
 * `OrbLayer`). D-pad focus is the platform's own focus engine over real
 * focusable Pressables, which is both faster and more predictable than
 * synthesising an index in JavaScript.
 */
export default function Launcher() {
  const metrics = useMetrics();
  const { clock, greeting } = useClock();

  const runAction = useCallback((id: LauncherAction) => {
    console.log('[Launcher] action:', id);
    // Settings is the only action wired to a real intent so far; the rest are
    // the place to hang the corresponding screen once it exists.
    if (id === 'settings') {
      IntentLauncher.startActivityAsync('android.settings.SETTINGS').catch((error: unknown) => {
        console.error('[Launcher] could not open settings:', String(error ?? ''));
      });
    }
  }, []);

  const openSettings = useCallback(() => runAction('settings'), [runAction]);
  const pressMic = useCallback(() => runAction('mic'), [runAction]);

  return (
    <View style={styles.root}>
      <Backdrop />
      <OrbLayer metrics={metrics} />
      <Header metrics={metrics} clock={clock} onSettings={openSettings} />
      <Greeting metrics={metrics} greeting={greeting} />
      <StatusPanel metrics={metrics} />
      <ActionCards metrics={metrics} onAction={runAction} />
      <Footer metrics={metrics} onMic={pressMic} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: COLORS.background },
});