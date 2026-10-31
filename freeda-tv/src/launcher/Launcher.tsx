import React, { useCallback, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { WebView } from 'react-native-webview';
import * as IntentLauncher from 'expo-intent-launcher';

import { LAUNCHER_HTML } from './launcherPage.generated';

/**
 * Android TV home screen.
 *
 * The page is generated from `orb_widget.py`'s ORB_PAGE (Freeda's real face,
 * particle cloud, rings and orbit belts) and wrapped in the launcher chrome —
 * see `scripts/build-launcher-page.mjs`. D-pad navigation runs inside the page
 * and reports the chosen action over `postMessage`; this component maps those
 * actions to Android intents.
 */
type LauncherMessage = { action: 'open'; id: string };

function parseMessage(raw: string): LauncherMessage | null {
  try {
    const data = JSON.parse(raw) as Partial<LauncherMessage>;
    if (data && data.action === 'open' && typeof data.id === 'string') {
      return { action: 'open', id: data.id };
    }
  } catch {
    // A page message we don't understand is not worth crashing the launcher.
  }
  return null;
}

export default function Launcher() {
  // If the WebView renderer is killed (small TVs are tight on RAM) remount it.
  const [rendererKey, setRendererKey] = useState(0);
  const mounted = useRef(true);
  const webViewRef = useRef<WebView>(null);

  // Android TV routes remote key events to whichever native view holds focus.
  // The page handles the D-pad itself, so the WebView has to own focus from the
  // start — otherwise the first few presses go nowhere.
  const onLoadEnd = useCallback(() => {
    webViewRef.current?.requestFocus();
  }, []);

  const openSettings = useCallback(() => {
    IntentLauncher.startActivityAsync('android.settings.SETTINGS').catch((error: unknown) => {
      console.error('[Launcher] could not open settings:', String(error ?? ''));
    });
  }, []);

  const onMessage = useCallback(
    (event: { nativeEvent: { data: string } }) => {
      const message = parseMessage(event.nativeEvent.data);
      if (!message) {
        return;
      }
      console.log('[Launcher] action:', message.id);
      // Settings is the only card wired to a real intent so far; the rest are
      // the place to hang the corresponding screen/app once it exists.
      if (message.id === 'settings') {
        openSettings();
      }
    },
    [openSettings]
  );

  return (
    <View style={styles.root}>
      <WebView
        key={rendererKey}
        ref={webViewRef}
        source={{ html: LAUNCHER_HTML }}
        originWhitelist={['*']}
        style={styles.webview}
        javaScriptEnabled
        domStorageEnabled
        scrollEnabled={false}
        overScrollMode="never"
        androidLayerType="hardware"
        setSupportMultipleWindows={false}
        onLoadEnd={onLoadEnd}
        onMessage={onMessage}
        onRenderProcessGone={() => {
          // Keep the launcher on screen: remount with a fresh renderer.
          if (mounted.current) {
            setRendererKey((key) => key + 1);
          }
        }}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#020714' },
  webview: { flex: 1, backgroundColor: '#020714' },
});