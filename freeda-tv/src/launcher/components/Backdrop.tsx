import React from 'react';
import { StyleSheet, View } from 'react-native';
import Svg, { Defs, LinearGradient, Path, RadialGradient, Rect, Stop } from 'react-native-svg';

/**
 * The room the launcher sits in: a deep blue wash, a warm glow behind the orb,
 * and the layered ridges along the bottom. All vector, so it costs nothing to
 * resize and there is no image to decode at start-up.
 */
export function Backdrop() {
  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none">
      <Svg style={StyleSheet.absoluteFill} viewBox="0 0 1440 810" preserveAspectRatio="none">
        <Defs>
          <LinearGradient id="base" x1="0" y1="0" x2="0" y2="1">
            <Stop offset="0" stopColor="#030a1c" />
            <Stop offset="0.4" stopColor="#06183b" />
            <Stop offset="0.62" stopColor="#0c2b5e" />
            <Stop offset="1" stopColor="#030d22" />
          </LinearGradient>
          <RadialGradient
            id="glow"
            gradientUnits="userSpaceOnUse"
            cx={720}
            cy={291.6}
            r={890}
          >
            <Stop offset="0" stopColor="#1450be" stopOpacity={0.34} />
            <Stop offset="0.46" stopColor="#051432" stopOpacity={0.82} />
            <Stop offset="0.8" stopColor="#020714" stopOpacity={1} />
          </RadialGradient>
        </Defs>
        <Rect x={0} y={0} width={1440} height={810} fill="url(#base)" />
        <Rect x={0} y={0} width={1440} height={810} fill="url(#glow)" />
      </Svg>

      <Svg
        width="100%"
        height="30%"
        viewBox="0 0 1440 320"
        preserveAspectRatio="none"
        style={styles.ridges}
      >
        <Path
          d="M0,220 L120,180 L280,240 L450,150 L600,210 L780,130 L950,220 L1120,160 L1280,210 L1440,170 L1440,320 L0,320 Z"
          fill="#061533"
          opacity={0.6}
        />
        <Path
          d="M0,250 L180,200 L350,260 L520,180 L700,240 L880,170 L1050,230 L1220,190 L1440,240 L1440,320 L0,320 Z"
          fill="#040e24"
          opacity={0.85}
        />
        <Path
          d="M0,280 L220,240 L410,290 L620,220 L810,270 L990,210 L1180,270 L1360,230 L1440,260 L1440,320 L0,320 Z"
          fill="#020817"
        />
      </Svg>

      <Svg width="100%" height="15%" viewBox="0 0 1 1" preserveAspectRatio="none" style={styles.water}>
        <Defs>
          <LinearGradient id="waterfall" x1="0" y1="0" x2="0" y2="1">
            <Stop offset="0" stopColor="#051430" stopOpacity={0.55} />
            <Stop offset="1" stopColor="#020714" stopOpacity={0.96} />
          </LinearGradient>
        </Defs>
        <Rect x={0} y={0} width={1} height={1} fill="url(#waterfall)" />
      </Svg>
    </View>
  );
}

const styles = StyleSheet.create({
  ridges: { position: 'absolute', left: 0, bottom: '12%' },
  water: { position: 'absolute', left: 0, bottom: 0 },
});