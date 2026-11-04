import React, { useEffect, useMemo } from 'react';
import { Animated, Easing, Image, StyleSheet, View } from 'react-native';
import Svg, { Circle, Line } from 'react-native-svg';

import { ORB_FACE_URI } from '../orb/orbPage.generated';

type Props = { size: number };

/**
 * The small Freeda face shown on the Apps screen.
 *
 * It is the same `freeda-face.png` artwork the desktop workspace and the orb
 * page use, not a redrawn stand-in. Behind it we draw the particle
 * constellation from the desktop face (mini_orb.py): a shell of glowing points
 * joined by a proximity web, spun in two counter-rotating bands so it reads as
 * a turning cloud rather than a flat sticker. The face image is transparent, so
 * the particles show through around her silhouette.
 *
 * Everything here is React Native views and one static SVG per band — no
 * WebView, no per-frame canvas. The rotation is a native-driver transform, so
 * the SVG is rasterised once and the compositor just spins the layer. That
 * matters less here than on the home screen anyway: the orb WebView is unmounted
 * while the Apps screen is open, so there is nothing for this to steal from. The
 * halo keeps the file's timer-driven pulse for the same reason it always did.
 */
export function MiniOrb({ size }: Props) {
  const halo = useMemo(() => new Animated.Value(0.55), []);
  const outerSpin = useMemo(() => new Animated.Value(0), []);
  const innerSpin = useMemo(() => new Animated.Value(0), []);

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

  useEffect(() => {
    const outer = Animated.loop(
      Animated.timing(outerSpin, {
        toValue: 1,
        duration: 64000,
        easing: Easing.linear,
        useNativeDriver: true,
      })
    );
    const inner = Animated.loop(
      Animated.timing(innerSpin, {
        toValue: 1,
        duration: 44000,
        easing: Easing.linear,
        useNativeDriver: true,
      })
    );
    outer.start();
    inner.start();
    return () => {
      outer.stop();
      inner.stop();
    };
  }, [innerSpin, outerSpin]);

  const outerRotate = outerSpin.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '360deg'] });
  const innerRotate = innerSpin.interpolate({ inputRange: [0, 1], outputRange: ['360deg', '0deg'] });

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

      <Animated.View
        style={[styles.particles, { width: size, height: size, transform: [{ rotate: outerRotate }] }]}
      >
        <ParticleLayer dots={OUTER_DOTS} links={OUTER_LINKS} size={size} />
      </Animated.View>
      <Animated.View
        style={[styles.particles, { width: size, height: size, transform: [{ rotate: innerRotate }] }]}
      >
        <ParticleLayer dots={INNER_DOTS} links={INNER_LINKS} size={size} />
      </Animated.View>

      <Image
        source={{ uri: ORB_FACE_URI }}
        style={{ width: size, height: size }}
        resizeMode="contain"
      />
    </View>
  );
}

type Dot = { x: number; y: number; r: number; o: number };
type Link = { a: number; b: number; o: number };

/** Deterministic RNG, so the constellation is identical on every launch. */
function mulberry32(seed: number) {
  let a = seed;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Points scattered across an annulus, in the same 100x100 space the bands are
 * drawn in. `sqrt` keeps the scatter even across the ring instead of clumping
 * toward the centre.
 */
function makeShell(seed: number, count: number, rMin: number, rMax: number): Dot[] {
  const rnd = mulberry32(seed);
  const dots: Dot[] = [];
  for (let i = 0; i < count; i++) {
    const angle = rnd() * Math.PI * 2;
    const radius = rMin + (rMax - rMin) * Math.sqrt(rnd());
    dots.push({
      x: 50 + Math.cos(angle) * radius,
      y: 50 + Math.sin(angle) * radius,
      r: 0.35 + rnd() * 1.05,
      o: 0.3 + rnd() * 0.6,
    });
  }
  return dots;
}

/** Join points closer than `maxDist`, fading the line with distance. */
function makeLinks(dots: Dot[], maxDist: number): Link[] {
  const links: Link[] = [];
  const max2 = maxDist * maxDist;
  for (let i = 0; i < dots.length; i++) {
    for (let j = i + 1; j < dots.length; j++) {
      const dx = dots[i].x - dots[j].x;
      const dy = dots[i].y - dots[j].y;
      const d2 = dx * dx + dy * dy;
      if (d2 < max2) {
        links.push({ a: i, b: j, o: (1 - Math.sqrt(d2) / maxDist) * 0.34 });
      }
    }
  }
  return links;
}

const OUTER_DOTS = makeShell(0x0bb1e5, 48, 26, 45);
const OUTER_LINKS = makeLinks(OUTER_DOTS, 13);
const INNER_DOTS = makeShell(0x1a92c7, 24, 7, 26);
const INNER_LINKS = makeLinks(INNER_DOTS, 11);

function ParticleLayer({ dots, links, size }: { dots: Dot[]; links: Link[]; size: number }) {
  return (
    <Svg width={size} height={size} viewBox="0 0 100 100">
      {links.map((link, index) => (
        <Line
          key={`l${index}`}
          x1={dots[link.a].x}
          y1={dots[link.a].y}
          x2={dots[link.b].x}
          y2={dots[link.b].y}
          stroke="#4fa9ff"
          strokeWidth={0.16}
          strokeOpacity={link.o}
        />
      ))}
      {dots.map((dot, index) => (
        <Circle
          key={`d${index}`}
          cx={dot.x}
          cy={dot.y}
          r={dot.r}
          fill="#bfe6ff"
          fillOpacity={dot.o}
        />
      ))}
    </Svg>
  );
}

const styles = StyleSheet.create({
  root: { alignItems: 'center', justifyContent: 'center' },
  haloWrap: { position: 'absolute', overflow: 'hidden' },
  halo: { flex: 1, backgroundColor: 'rgba(0,150,255,0.20)' },
  particles: { position: 'absolute', top: 0, left: 0 },
});
