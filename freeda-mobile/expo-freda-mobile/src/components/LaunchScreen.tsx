import { useEffect, useState } from 'react';
import {
  ActivityIndicator, Animated, Pressable, ScrollView, StyleSheet, Text, View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { GlassSurface } from './GlassSurface';
import type { ChatRow, ChatView, GatewayClient, ModesInfo, Project } from '../lib/gateway';

type Tab = 'chats' | 'projects';

type Props = {
  gateway: GatewayClient | null;
  status: 'connecting' | 'ready' | 'error';
  errMsg: string;
  modes: ModesInfo | null;
  /** Called with the opened session; ``null`` means carry on with what's loaded. */
  onEnter: (view: ChatView | null) => void;
  onBrowse: () => void;
};

const RECENT = 6;

export function LaunchScreen({ gateway, status, errMsg, modes, onEnter, onBrowse }: Props) {
  const [fade] = useState(() => new Animated.Value(0));
  const [tab, setTab] = useState<Tab>('chats');
  const [chats, setChats] = useState<ChatRow[] | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [opening, setOpening] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    Animated.timing(fade, { toValue: 1, duration: 450, delay: 150, useNativeDriver: true }).start();
  }, [fade]);

  useEffect(() => {
    if (!gateway) return;
    let alive = true;
    gateway.listChats()
      .then((r) => { if (alive) setChats(r.chats.slice(0, RECENT)); })
      .catch((e) => { if (alive) { setChats([]); setError(e?.message || String(e)); } });
    gateway.listProjects()
      .then((rows) => { if (alive) setProjects(rows.slice(0, RECENT)); })
      .catch((e) => { if (alive) { setProjects([]); setError(e?.message || String(e)); } });
    return () => { alive = false; };
  }, [gateway]);

  const open = async (key: string, action: () => Promise<ChatView>) => {
    if (opening) return;
    setOpening(key); setError('');
    try {
      onEnter(await action());
    } catch (e: any) {
      setError(e?.message || String(e));
      setOpening('');
    }
  };

  const ready = status === 'ready' && !!gateway;
  const rows = tab === 'chats' ? chats : projects;
  const lastPlace = modes?.mode === 'code' && modes.folder
    ? `Code · ${modes.folder.split('/').filter(Boolean).pop()}`
    : modes?.label || 'Desktop chat';

  return (
    <SafeAreaView style={styles.root} pointerEvents="box-none">
      <Animated.View style={[styles.hero, { opacity: fade }]}>
        <Text style={styles.title}>Freeda</Text>
        <Text style={[styles.status, status === 'error' && styles.statusError]} numberOfLines={2}>
          {status === 'ready' ? '● Connected' : status === 'error' ? `● ${errMsg}` : '○ Connecting…'}
        </Text>
      </Animated.View>

      <View style={styles.faceSpace} pointerEvents="none" />

      <Animated.View style={[styles.sheetWrap, {
        opacity: fade,
        transform: [{ translateY: fade.interpolate({ inputRange: [0, 1], outputRange: [40, 0] }) }],
      }]}>
        <GlassSurface style={styles.sheet}>
          <View style={styles.actions}>
            <Pressable
              style={({ pressed }) => [styles.primary, !ready && styles.disabled, pressed && styles.pressed]}
              disabled={!ready || !!opening}
              onPress={() => gateway && void open('new', () => gateway.newChat())}
              accessibilityRole="button"
            >
              {opening === 'new'
                ? <ActivityIndicator color="#0f172a" />
                : <MaterialCommunityIcons name="chat-plus-outline" size={20} color="#0f172a" />}
              <Text style={styles.primaryText}>New session</Text>
            </Pressable>
            <Pressable
              style={({ pressed }) => [styles.secondary, !ready && styles.disabled, pressed && styles.pressed]}
              disabled={!ready || !!opening}
              onPress={() => gateway && void open('continue', () => gateway.followDesktop())}
              accessibilityRole="button"
            >
              {opening === 'continue'
                ? <ActivityIndicator color="#dbeafe" />
                : <Ionicons name="play-forward-outline" size={19} color="#dbeafe" style={styles.iconGlow} />}
              <View style={{ flexShrink: 1 }}>
                <Text style={styles.secondaryText}>Continue</Text>
                <Text style={styles.secondarySub} numberOfLines={1}>{lastPlace}</Text>
              </View>
            </Pressable>
          </View>

          <View style={styles.tabs}>
            {(['chats', 'projects'] as Tab[]).map((t) => (
              <Pressable key={t} onPress={() => setTab(t)} style={[styles.tab, tab === t && styles.tabActive]}>
                <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>
                  {t === 'chats' ? 'Recent chats' : 'Projects'}
                </Text>
              </Pressable>
            ))}
          </View>

          {!!error && <Text style={styles.error} numberOfLines={2}>{error}</Text>}

          <ScrollView style={styles.list} contentContainerStyle={{ paddingBottom: 4 }}>
            {ready && rows === null && <ActivityIndicator color="#8f9be8" style={{ marginVertical: 16 }} />}
            {tab === 'chats' && chats?.map((c) => (
              <Row
                key={c.name}
                icon="chatbubble-ellipses-outline"
                title={c.title || c.preview || 'Untitled chat'}
                subtitle={[c.age, c.subtitle].filter(Boolean).join(' · ')}
                loading={opening === `chat:${c.name}`}
                onPress={() => gateway && void open(`chat:${c.name}`, () => gateway.openChat(c.name))}
              />
            ))}
            {tab === 'projects' && projects?.map((p) => (
              <Row
                key={p.path}
                icon={p.current ? 'folder-open-outline' : 'folder-outline'}
                title={p.name}
                subtitle={p.current ? `Current · ${p.path}` : p.path}
                loading={opening === `project:${p.path}`}
                onPress={() => gateway && void open(`project:${p.path}`, () => gateway.openProjectSession(p, ''))}
              />
            ))}
            {rows && !rows.length && (
              <Text style={styles.empty}>{tab === 'chats' ? 'No saved chats yet.' : 'No projects found.'}</Text>
            )}
          </ScrollView>

          <View style={styles.footer}>
            <Pressable onPress={onBrowse} disabled={!ready} hitSlop={8} style={({ pressed }) => pressed && styles.pressed}>
              <Text style={[styles.link, !ready && styles.disabled]}>Browse all sessions</Text>
            </Pressable>
            <Pressable onPress={() => onEnter(null)} hitSlop={8} style={({ pressed }) => pressed && styles.pressed}>
              <Text style={styles.link}>Skip ›</Text>
            </Pressable>
          </View>
        </GlassSurface>
      </Animated.View>
    </SafeAreaView>
  );
}

function Row({ icon, title, subtitle, loading, onPress }: {
  icon: keyof typeof Ionicons.glyphMap;
  title: string;
  subtitle?: string;
  loading?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, pressed && styles.rowPressed]}
      accessibilityRole="button"
    >
      <Ionicons name={icon} size={18} color="#8f9be8" style={{ marginTop: 2 }} />
      <View style={{ flex: 1 }}>
        <Text style={styles.rowTitle} numberOfLines={1}>{title}</Text>
        {!!subtitle && <Text style={styles.rowSubtitle} numberOfLines={1}>{subtitle}</Text>}
      </View>
      {loading
        ? <ActivityIndicator size="small" color="#8f9be8" />
        : <Ionicons name="chevron-forward" size={16} color="#64748b" style={{ marginTop: 2 }} />}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { ...StyleSheet.absoluteFill, paddingHorizontal: 16, paddingBottom: 10, zIndex: 20 },
  hero: { paddingTop: 16 },
  title: {
    fontSize: 32, fontWeight: '800', color: '#f8fafc', letterSpacing: 1,
    textShadowColor: 'rgba(0,0,0,0.5)', textShadowRadius: 10,
  },
  status: { fontSize: 13, color: '#8f9be8', marginTop: 4, fontWeight: '600' },
  statusError: { color: '#f87171' },
  // Leaves room for the lifted orb face.
  faceSpace: { flex: 1, minHeight: 180 },
  sheetWrap: { maxHeight: '58%' },
  sheet: { borderRadius: 28, padding: 14, overflow: 'hidden' },
  actions: { flexDirection: 'row', gap: 10, marginBottom: 12 },
  primary: {
    flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    backgroundColor: '#8f9be8', borderRadius: 18, paddingVertical: 14,
    shadowColor: '#8f9be8', shadowOpacity: 0.7, shadowRadius: 12, shadowOffset: { width: 0, height: 0 },
  },
  primaryText: { color: '#0f172a', fontWeight: '800', fontSize: 15 },
  secondary: {
    flex: 1, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    borderRadius: 18, paddingVertical: 8, paddingHorizontal: 10,
    backgroundColor: 'rgba(37, 99, 235, 0.16)', borderWidth: 1, borderColor: 'rgba(96, 165, 250, 0.4)',
  },
  secondaryText: { color: '#f8fafc', fontWeight: '700', fontSize: 15 },
  secondarySub: { color: '#94a3b8', fontSize: 11, marginTop: 1 },
  iconGlow: { textShadowColor: 'rgba(96, 165, 250, 0.8)', textShadowRadius: 6 },
  tabs: {
    flexDirection: 'row', backgroundColor: 'rgba(30, 41, 59, 0.6)', borderRadius: 12, padding: 3,
    borderWidth: 1, borderColor: 'rgba(148, 163, 184, 0.22)', marginBottom: 6,
  },
  tab: { flex: 1, paddingVertical: 7, borderRadius: 9, alignItems: 'center' },
  tabActive: { backgroundColor: 'rgba(143, 155, 232, 0.22)' },
  tabText: { color: '#94a3b8', fontWeight: '600', fontSize: 13 },
  tabTextActive: { color: '#f8fafc' },
  list: { flexGrow: 0 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 10, paddingHorizontal: 8, borderRadius: 12 },
  rowPressed: { backgroundColor: 'rgba(143, 155, 232, 0.16)' },
  rowTitle: { color: '#e2e8f0', fontSize: 14, fontWeight: '600' },
  rowSubtitle: { color: '#64748b', fontSize: 12, marginTop: 2 },
  error: { color: '#f87171', fontSize: 12, marginVertical: 4 },
  empty: { color: '#64748b', fontSize: 13, textAlign: 'center', marginVertical: 14 },
  footer: { flexDirection: 'row', justifyContent: 'space-between', paddingTop: 10, paddingHorizontal: 4 },
  link: { color: '#8f9be8', fontSize: 13, fontWeight: '600' },
  disabled: { opacity: 0.45 },
  pressed: { opacity: 0.7 },
});
