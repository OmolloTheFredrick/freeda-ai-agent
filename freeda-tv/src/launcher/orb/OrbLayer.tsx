import React, { useState } from 'react';
import { StyleSheet, View } from 'react-native';
import { WebView } from 'react-native-webview';

import { ORB_HTML } from './orbPage.generated';
import type { Metrics } from '../theme';

type Props = { metrics: Metrics };

/**
 * Freeda herself.
 *
 * This is the only WebView in the launcher and it contains nothing but the orb
 * page generated from `orb_widget.py` — face, particle cloud, rings, orbit
 * belts. The page is transparent and the React Native backdrop shows through,
 * so there is no visible frame around it.
 *
 * The WebView is deliberately inert: no pointer input, and `LauncherActivity`
 * makes the native widget unfocusable, because D-pad focus belongs to the
 * React Native cards.
 */
export function OrbLayer({ metrics }: Props) {
  const { vh, vw } = metrics;
  // Small TVs are tight on RAM; if the renderer dies, remount with a fresh one
  // rather than leaving a blank hole in the middle of the screen.
  const [rendererKey, setRendererKey] = useState(0);

  return (
    <View
      pointerEvents="none"
      style={{
        position: 'absolute',
        left: vw(30),
        top: vh(10),
        width: vw(40),
        height: vh(58),
      }}
    >
      <WebView
        key={rendererKey}
        source={{ html: ORB_HTML }}
        originWhitelist={['*']}
        style={styles.web}
        containerStyle={styles.web}
        javaScriptEnabled
        domStorageEnabled
        scrollEnabled={false}
        overScrollMode="never"
        androidLayerType="hardware"
        setSupportMultipleWindows={false}
        onRenderProcessGone={() => setRendererKey((key) => key + 1)}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  web: { flex: 1, backgroundColor: 'transparent' },
});