import { useMemo } from 'react';
import { Pressable, StyleSheet, Text, View, useWindowDimensions } from 'react-native';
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

const TOKEN = 76;

/**
 * The mobile launcher: the design's fan-out of apps around the orb face.
 *
 * The face itself is the `OrbView` WebView drawn behind this overlay; this
 * component only lays the tokens and status row over it, leaving the centre
 * clear. Geometry is keyed off the same lifted centre the `'launch'` pose uses
 * (`OrbView` translates the stage by -18vh), so the tokens sit around the face.
 */
export function LauncherHome({ status, errMsg, orbState, onApp }: Props) {
  const { width, height } = useWindowDimensions();
  const cx = width / 2;
  const cy = height * 0.5 - height * 0.18;   // the 'launch' pose centre
  const radius = Math.min(width * 0.4, height * 0.22);

  const positions = useMemo(() => {
    const start = 150;                        // degrees, screen coords (y down)
    const step = 240 / (APPS.length - 1);     // fan across the lower half
    return APPS.map((_, i) => {
      const a = ((start + step * i) * Math.PI) / 180;
      return { x: cx + Math.cos(a) * radius - TOKEN / 2, y: cy + Math.sin(a) * radius - TOKEN / 2 };
    });
  }, [cx, cy, radius]);

  const connected = status === 'ready';

  return (
    <View style={styles.root} pointerEvents="box-none">
      <View style={styles.hero} pointerEvents="none">
        <Text style={styles.title}>Freeda</Text>
        <View style={styles.statusRow}>
          <View style={[styles.dot, connected ? styles.dotOn : status === 'error' ? styles.dotErr : styles.dotOff]} />
          <Text style={[styles.status, status === 'error' && styles.statusError]} numberOfLines={1}>
            {status === 'ready' ? 'Connected' : status === 'error' ? errMsg : 'Connecting…'}
          </Text>
        </View>
      </View>

      {APPS.map((app, i) => (
        <Pressable
          key={app.id}
          onPress={() => onApp(app.id)}
          disabled={!connected && app.id !== 'chat'}
          accessibilityRole="button"
          accessibilityLabel={app.label}
          style={({ pressed }) => [
            styles.token,
            { left: positions[i].x, top: positions[i].y },
            !connected && app.id !== 'chat' && styles.tokenDisabled,
            pressed && styles.tokenPressed,
          ]}
        >
          <Ionicons name={app.icon} size={26} color="#cfe0ff" />
          <Text style={styles.tokenLabel}>{app.label}</Text>
        </Pressable>
      ))}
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
  token: {
    position: 'absolute',
    width: TOKEN,
    height: TOKEN,
    borderRadius: TOKEN / 2,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 2,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: 'rgba(124, 140, 224, 0.45)',
    backgroundColor: 'rgba(12, 17, 30, 0.42)',
  },
  tokenDisabled: { opacity: 0.4 },
  tokenPressed: { opacity: 0.6 },
  tokenLabel: { color: '#cfe0ff', fontSize: 11, fontWeight: '600', letterSpacing: 0.3 },
});
