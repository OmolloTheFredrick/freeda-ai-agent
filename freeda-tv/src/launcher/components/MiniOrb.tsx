import React, { useEffect, useMemo } from 'react';
import { Animated, Image, StyleSheet, View } from 'react-native';

import { ORB_FACE_URI } from '../orb/orbPage.generated';

type Props = { size: number };

/**
 * The small Freeda face shown on the Apps screen.
 *
 * It is the same `freeda-face.png` artwork the desktop workspace and the orb
 * page use, not a redrawn stand-in. It is deliberately borderless and static
 * apart from a slow halo pulse: on this TV a second animated WebView (or a
 * per-frame canvas) would cost a chunk of the frame budget for something that
 * only needs to look alive. The pulse is timer-driven rather than an
 * `Animated.loop`, for the same reason the footer dot is.
 */
export function MiniOrb({ size }: Props) {
  const halo = useMemo(() => new Animated.Value(0.55), []);

  useEffect(() => {
    let high = false;
    const timer = setInterval(() => {
      high = !high;
      Animated.timing(halo, {
        toValue: high ? 1 : 0.5,
        duration: 1400,
        useNativeDriver: true,
      }).start();
    }, 2800);
    return () => {
      clearInterval(timer);
      halo.stopAnimation();
    };
  }, [halo]);

  return (
    <View style={[styles.root, { width: size, height: size }]}>
      <View
        style={[
          styles.haloWrap,
          {
            width: size * 0.92,
            height: size * 0.92,
            borderRadius: size * 0.46,
            boxShadow: `0 0 ${size * 0.28}px rgba(0,150,255,0.55)`,
          },
        ]}
      >
        <Animated.View style={[styles.halo, { borderRadius: size * 0.46, opacity: halo }]} />
      </View>
      <Image
        source={{ uri: ORB_FACE_URI }}
        style={{ width: size, height: size }}
        resizeMode="contain"
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { alignItems: 'center', justifyContent: 'center' },
  haloWrap: { position: 'absolute', overflow: 'hidden' },
  halo: { flex: 1, backgroundColor: 'rgba(0,150,255,0.20)' },
});
