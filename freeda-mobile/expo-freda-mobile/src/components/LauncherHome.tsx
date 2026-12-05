import { useEffect, useMemo, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
import { Ionicons } from '@expo/vector-icons';

/** The orb's four visual states, as reported by `OrbView`. */
export type OrbState = 'idle' | 'thinking' | 'speaking' | 'listening';

/** The apps the launcher fans out. Chat is the chat screen; the rest are media. */
export type LauncherApp = 'chat' | 'radio' | 'video' | 'movie' | 'music';

type Props = {
  status: 'connecting' | 'ready' | 'error';
  errMsg: string;
  orbState: OrbState;
  onApp: (app: LauncherApp) => void;
};

type AppDef = { id: LauncherApp; label: string; icon: keyof typeof Ionicons.glyphMap };

// Order matters: they fan out across the lower half, Chat first on the left.
const APPS: AppDef[] = [
  { id: 'chat', label: 'Chat', icon: 'chatbubbles-outline' },
  { id: 'radio', label: 'Radio', icon: 'radio-outline' },
  { id: 'video', label: 'Video', icon: 'videocam-outline' },
  { id: 'movie', label: 'Movie', icon: 'film-outline' },
  { id: 'music', label: 'Music', icon: 'musical-notes-outline' },
];

const TOKEN = 74;

/**
 * The mobile launcher: the design's fan-out of apps around the orb face.
 *
 * The face, rings and orbits are the `OrbView` WebView drawn behind this
 * overlay, centred on the screen by its `'launch'` pose; this component only
 * lays a status row, a tap target over the face, and the app tokens over it.
 * Tapping the face fans the tokens out radially; tapping again (or the
 * background) folds them back.
 */
export function LauncherHome({ status, errMsg, orbState, onApp }: Props) {
  const { width, height } = useWindowDimensions();
  const [open, setOpen] = useState(false);
  const [progress] = useState(() => new Animated.Value(0));

  const cx = width / 2;
  const cy = height / 2;
  const radius = Math.min(width * 0.4, height * 0.22);
  const hit = Math.min(width, height) * 0.56;   // the orb's tap target

  useEffect(() => {
    Animated.spring(progress, {
      toValue: open ? 1 : 0, useNativeDriver: true, friction: 7, tension: 70,
    }).start();
  }, [open, progress]);

  // Where each token lands when open: a fan across the lower half.
  const targets = useMemo(() => {
    const start = 150;                         // degrees, screen coords (y down)
    const step = 240 / (APPS.length - 1);
    return APPS.map((_, i) => {
      const a = ((start + step * i) * Math.PI) / 180;
      return { dx: Math.cos(a) * radius, dy: Math.sin(a) * radius };
    });
  }, [radius]);

  const connected = status === 'ready';
  const stateText = connected
    ? (orbState === 'idle' ? 'Connected'
      : orbState === 'thinking' ? 'Thinking…'
      : orbState === 'speaking' ? 'Speaking…'
      : 'Listening…')
    : status === 'error' ? errMsg : 'Connecting…';

  return (
    <View style={styles.root} pointerEvents="box-none">
      {/* Tap the empty area to fold the fan back. */}
      {open && <Pressable style={StyleSheet.absoluteFill} onPress={() => setOpen(false)} />}

      <View style={styles.hero} pointerEvents="none">
        <Text style={styles.title}>Freeda</Text>
        <View style={styles.statusRow}>
          <View style={[styles.dot, connected ? styles.dotOn : status === 'error' ? styles.dotErr : styles.dotOff]} />
          <Text style={[styles.status, status === 'error' && styles.statusError]} numberOfLines={1}>
            {stateText}
          </Text>
        </View>
      </View>

      {/* The tap target over the face: toggles the radial fan. */}
      <Pressable
        onPress={() => setOpen((v) => !v)}
        accessibilityRole="button"
        accessibilityLabel={open ? 'Hide apps' : 'Show apps'}
        style={({ pressed }) => [
          styles.orbHit,
          { width: hit, height: hit, left: cx - hit / 2, top: cy - hit / 2 },
          pressed && styles.orbPressed,
        ]}
      />

      <View style={StyleSheet.absoluteFill} pointerEvents={open ? 'box-none' : 'none'}>
        {APPS.map((app, i) => (
          <Animated.View
            key={app.id}
            style={[
              styles.tokenWrap,
              {
                left: cx - TOKEN / 2,
                top: cy - TOKEN / 2,
                opacity: progress,
                transform: [
                  { translateX: progress.interpolate({ inputRange: [0, 1], outputRange: [0, targets[i].dx] }) },
                  { translateY: progress.interpolate({ inputRange: [0, 1], outputRange: [0, targets[i].dy] }) },
                  { scale: progress.interpolate({ inputRange: [0, 1], outputRange: [0.4, 1] }) },
                ],
              },
            ]}
          >
            <Pressable
              onPress={() => { setOpen(false); onApp(app.id); }}
              disabled={!connected && app.id !== 'chat'}
              accessibilityRole="button"
              accessibilityLabel={app.label}
              style={({ pressed }) => [
                styles.token,
                !connected && app.id !== 'chat' && styles.tokenDisabled,
                pressed && styles.tokenPressed,
              ]}
            >
              <Ionicons name={app.icon} size={26} color="#cfe0ff" />
              <Text style={styles.tokenLabel}>{app.label}</Text>
            </Pressable>
          </Animated.View>
        ))}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { ...StyleSheet.absoluteFill, zIndex: 20 },
  hero: { position: 'absolute', top: 64, left: 28, right: 28 },
  title: { fontSize: 30, fontWeight: '800', color: '#f8fafc', letterSpacing: 1 },
  statusRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 6 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  dotOn: { backgroundColor: '#5da9ff' },
  dotOff: { backgroundColor: '#64748b' },
  dotErr: { backgroundColor: '#f87171' },
  status: { fontSize: 12.5, color: '#8f9be8', fontWeight: '600' },
  statusError: { color: '#f87171' },
  orbHit: { position: 'absolute', borderRadius: 9999 },
  orbPressed: { opacity: 1 },
  tokenWrap: { position: 'absolute' },
  token: {
    width: TOKEN,
    height: TOKEN,
    borderRadius: TOKEN / 2,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 2,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: 'rgba(124, 140, 224, 0.45)',
    backgroundColor: 'rgba(12, 17, 30, 0.52)',
  },
  tokenDisabled: { opacity: 0.4 },
  tokenPressed: { opacity: 0.6 },
  tokenLabel: { color: '#cfe0ff', fontSize: 11, fontWeight: '600', letterSpacing: 0.3 },
});
