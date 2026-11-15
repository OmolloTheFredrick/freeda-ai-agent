import type { ReactNode } from 'react';
import { StyleSheet, View, type StyleProp, type ViewStyle } from 'react-native';
import { GlassView, isLiquidGlassAvailable } from 'expo-glass-effect';

const LIQUID_GLASS = isLiquidGlassAvailable();

/** Blue-tinted glass with the orb's glow; translucent navy where liquid glass is missing. */
export function GlassSurface({ style, children }: { style: StyleProp<ViewStyle>; children: ReactNode }) {
  return (
    <View style={styles.glow}>
      {LIQUID_GLASS ? (
        <GlassView glassEffectStyle="regular" colorScheme="dark" tintColor="rgba(37, 99, 235, 0.22)"
          style={[style, styles.glassEdge]}>
          {children}
        </GlassView>
      ) : (
        <View style={[style, styles.glassEdge, styles.glassFallback]}>{children}</View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  glow: {
    shadowColor: '#3b82f6', shadowOpacity: 0.55, shadowRadius: 14, shadowOffset: { width: 0, height: 0 },
  },
  glassEdge: { borderWidth: 1, borderColor: 'rgba(96, 165, 250, 0.35)' },
  glassFallback: { backgroundColor: 'rgba(15, 23, 42, 0.72)' },
});
