import React, { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import Svg, { Circle, Defs, RadialGradient, Stop } from 'react-native-svg';

import { Icon } from './Icon';
import { COLORS, type Metrics } from '../theme';

type Props = {
  metrics: Metrics;
  clock: string;
  onSettings: () => void;
};

/** Freeda's mark: a lit sphere, the same shape as the orb in miniature. */
function BrandMark({ size }: { size: number }) {
  return (
    <View
      style={{
        width: size,
        height: size,
        borderRadius: size / 2,
        boxShadow: `0 0 ${size * 0.5}px rgba(56,150,255,0.55)`,
      }}
    >
      <Svg width={size} height={size} viewBox="0 0 40 40">
        <Defs>
          <RadialGradient id="mark" cx="38%" cy="32%" r="72%">
            <Stop offset="0" stopColor="#7cc4ff" />
            <Stop offset="0.55" stopColor="#1b4fa8" />
            <Stop offset="1" stopColor="#0a1b3c" />
          </RadialGradient>
        </Defs>
        <Circle cx={20} cy={20} r={20} fill="url(#mark)" />
      </Svg>
    </View>
  );
}

/** Decorative status glyph — not focusable, so the D-pad skips it. */
function StatusIcon({ children, size, radius }: { children: React.ReactNode; size: number; radius: number }) {
  return (
    <View
      style={[
        styles.iconBox,
        {
          width: size,
          height: size,
          borderRadius: radius,
        },
      ]}
    >
      {children}
    </View>
  );
}

export function Header({ metrics, clock, onSettings }: Props) {
  const { vh, vw } = metrics;
  const [gearfocused, setGearFocused] = useState(false);

  const iconBox = vh(3.2);
  const glyph = vh(1.7);

  return (
    <View
      style={[
        styles.header,
        {
          height: vh(9),
          paddingHorizontal: vw(3.2),
        },
      ]}
    >
      <View style={[styles.brand, { gap: vw(1.1) }]}>
        <BrandMark size={vh(3.4)} />
        <View>
          <Text style={[styles.title, { fontSize: vh(1.55) }]}>Freeda</Text>
          <Text style={[styles.subtitle, { fontSize: vh(1.1), marginTop: vh(0.2) }]}>
            AI assistant
          </Text>
        </View>
      </View>

      <View style={[styles.status, { gap: vw(1.1) }]}>
        <StatusIcon size={iconBox} radius={vh(1)}>
          <Icon name="wifi" size={glyph} color={COLORS.iconIdle} />
        </StatusIcon>
        <StatusIcon size={iconBox} radius={vh(1)}>
          <Icon name="bluetooth" size={glyph} color={COLORS.iconIdle} />
        </StatusIcon>

        <Pressable
          focusable
          accessibilityRole="button"
          accessibilityLabel="Settings"
          onPress={onSettings}
          onFocus={() => setGearFocused(true)}
          onBlur={() => setGearFocused(false)}
          style={[
            styles.iconBox,
            { width: iconBox, height: iconBox, borderRadius: vh(1) },
            gearfocused && {
              borderColor: COLORS.accent,
              backgroundColor: COLORS.accentFill,
              boxShadow: `0 0 ${vh(1.6)} rgba(0,176,255,0.5)`,
            },
          ]}
        >
          <Icon
            name="settings"
            size={glyph}
            color={gearfocused ? COLORS.accentSoft : COLORS.iconIdle}
          />
        </Pressable>

        <Text
          style={[
            styles.clock,
            {
              fontSize: vh(1.35),
              paddingLeft: vw(1.2),
            },
          ]}
        >
          {clock}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  brand: { flexDirection: 'row', alignItems: 'center' },
  title: { color: COLORS.brandTitle, fontWeight: '600', letterSpacing: 0.5 },
  subtitle: { color: COLORS.brandSub },
  status: { flexDirection: 'row', alignItems: 'center' },
  iconBox: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.iconBoxBackground,
    borderWidth: 1,
    borderColor: COLORS.iconBoxBorder,
  },
  clock: {
    color: COLORS.clock,
    letterSpacing: 0.6,
    borderLeftWidth: 1,
    borderLeftColor: COLORS.clockRule,
  },
});