import React, { useEffect, useMemo } from 'react';
import { Animated, StyleSheet, Text, View } from 'react-native';

import { COLORS, type Metrics } from '../theme';

type Props = {
  metrics: Metrics;
  greeting: string;
};

/**
 * The greeting, with a hand that actually waves. Freeda addresses the user by
 * time of day only — never by name.
 */
export function Greeting({ metrics, greeting }: Props) {
  const { vh, vw } = metrics;
  const wave = useMemo(() => new Animated.Value(0), []);

  useEffect(() => {
    const wobble = Animated.loop(
      Animated.sequence([
        Animated.delay(1600),
        Animated.timing(wave, { toValue: 1, duration: 180, useNativeDriver: true }),
        Animated.timing(wave, { toValue: -0.45, duration: 180, useNativeDriver: true }),
        Animated.timing(wave, { toValue: 0.6, duration: 180, useNativeDriver: true }),
        Animated.timing(wave, { toValue: 0, duration: 180, useNativeDriver: true }),
      ])
    );
    wobble.start();
    return () => wobble.stop();
  }, [wave]);

  const rotate = wave.interpolate({
    inputRange: [-1, 1],
    outputRange: ['-14deg', '22deg'],
  });

  return (
    <View style={[styles.column, { left: vw(3.2), width: vw(26) }]}>
      {/* The design shifts this up by 58% of its own height from the midline,
          which lands almost exactly on centre — a hair above it. */}
      <View style={{ transform: [{ translateY: -vh(1) }] }}>
        <View style={[styles.headline, { gap: vw(0.6) }]}>
          <Text style={[styles.greeting, { fontSize: vh(4.4), lineHeight: vh(4.4) * 1.12 }]}>
            {greeting}
          </Text>
          <Animated.Text
            style={[
              styles.wave,
              { fontSize: vh(4.4), lineHeight: vh(4.4) * 1.12, transform: [{ rotate }] },
            ]}
          >
            {'\u{1F44B}'}
          </Animated.Text>
        </View>
        <Text
          style={[
            styles.body,
            {
              fontSize: vh(1.45),
              lineHeight: vh(1.45) * 1.65,
              marginTop: vh(1.6),
              maxWidth: vw(24),
            },
          ]}
        >
          {'Your AI assistant, always here.\nWhat would you like to do today?'}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  column: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    justifyContent: 'center',
  },
  headline: { flexDirection: 'row', alignItems: 'center' },
  greeting: { color: COLORS.heading, fontWeight: '700', letterSpacing: -0.5 },
  wave: { color: COLORS.heading },
  body: { color: COLORS.body },
});