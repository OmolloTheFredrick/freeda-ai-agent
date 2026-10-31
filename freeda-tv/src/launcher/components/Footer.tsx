import React, { useEffect, useMemo, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon } from './Icon';
import { COLORS, type Metrics } from '../theme';

type Props = {
  metrics: Metrics;
  onMic: () => void;
};

export function Footer({ metrics, onMic }: Props) {
  const { vh, vw } = metrics;
  const [micFocused, setMicFocused] = useState(false);
  const pulse = useMemo(() => new Animated.Value(1), []);

  useEffect(() => {
    // A continuous `Animated.loop` keeps a Choreographer callback running on
    // every vsync for the whole life of the screen. On this TV's SoC that costs
    // about 0.45 of a core, which it steals from the orb WebView. A short fade
    // every 1.5 s reads the same and idles in between.
    let high = false;
    const timer = setInterval(() => {
      high = !high;
      Animated.timing(pulse, {
        toValue: high ? 1 : 0.45,
        duration: 500,
        useNativeDriver: true,
      }).start();
    }, 1500);
    return () => {
      clearInterval(timer);
      pulse.stopAnimation();
    };
  }, [pulse]);

  const iconBox = vh(3.2);
  const mic = vh(3.4);

  return (
    <View
      style={[
        styles.footer,
        { left: vw(3.2), right: vw(3.2), bottom: vh(3.2) },
      ]}
    >
      <View style={[styles.left, { gap: vw(0.8) }]}>
        <View
          style={[
            styles.iconBox,
            { width: iconBox, height: iconBox, borderRadius: vh(1) },
          ]}
        >
          <Icon name="sparkles" size={vh(1.7)} color={COLORS.iconIdle} />
        </View>

        <Text style={[styles.label, { fontSize: vh(1.2) }]}>Press</Text>

        <Pressable
          focusable
          accessibilityRole="button"
          accessibilityLabel="Talk to Freeda"
          onPress={onMic}
          onFocus={() => setMicFocused(true)}
          onBlur={() => setMicFocused(false)}
          style={[
            styles.mic,
            { width: mic, height: mic, borderRadius: mic / 2 },
            micFocused && {
              borderColor: COLORS.accent,
              backgroundColor: 'rgba(0,120,220,0.25)',
              boxShadow: `0 0 ${vh(1.8)} rgba(0,176,255,0.55)`,
            },
          ]}
        >
          <Icon
            name="mic"
            size={vh(1.7)}
            color={micFocused ? COLORS.accentSoft : COLORS.micColor}
          />
        </Pressable>

        <Text style={[styles.label, { fontSize: vh(1.2) }]}>to talk to Freeda</Text>
      </View>

      <View style={[styles.right, { gap: vw(1) }]}>
        <View
          style={[
            styles.onlineGlow,
            {
              width: vh(0.8),
              height: vh(0.8),
              borderRadius: vh(0.4),
              boxShadow: `0 0 ${vh(1)} ${COLORS.online}`,
            },
          ]}
        >
          <Animated.View style={[styles.online, { borderRadius: vh(0.4), opacity: pulse }]} />
        </View>
        <Text style={[styles.label, { fontSize: vh(1.2) }]}>Freeda Online</Text>
        <Text style={[styles.separator, { fontSize: vh(1.2) }]}>|</Text>
        <Text style={[styles.label, { fontSize: vh(1.2) }]}>
          Think · Build · Create · Together
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  footer: {
    position: 'absolute',
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  left: { flexDirection: 'row', alignItems: 'center' },
  right: { flexDirection: 'row', alignItems: 'center' },
  iconBox: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.iconBoxBackground,
    borderWidth: 1,
    borderColor: COLORS.iconBoxBorder,
  },
  label: { color: COLORS.footerText },
  mic: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.micBackground,
    borderWidth: 1,
    borderColor: COLORS.micBorder,
  },
  onlineGlow: { overflow: 'hidden' },
  online: { flex: 1, backgroundColor: COLORS.online },
  separator: { color: COLORS.footerRule },
});