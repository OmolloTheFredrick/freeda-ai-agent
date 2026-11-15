import { useEffect, useState } from 'react';
import { ActivityIndicator, Animated, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { ChatRow, ChatView, GatewayClient, ModesInfo, Project } from '../lib/gateway';

type Tab = 'chats' | 'projects';

type Props = {
  gateway: GatewayClient | null;
  status: 'connecting' | 'ready' | 'error';
  errMsg: string;
  modes: ModesInfo | null;
  onEnter: (view: ChatView) => void;
  onBrowse: () => void;
};

const RECENT = 3;

export function LaunchScreen({ gateway, status, errMsg, modes, onEnter, onBrowse }: Props) {
  const [fade] = useState(() => new Animated.Value(0));
  const [tab, setTab] = useState<Tab>('chats');
  const [chats, setChats] = useState<ChatRow[] | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [opening, setOpening] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    Animated.timing(fade, { toValue: 1, duration: 500, delay: 200, useNativeDriver: true }).start();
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
    if (opening || !gateway) return;
    setOpening(key); setError('');
    try {
      onEnter(await action());
    } catch (e: any) {
      setError(e?.message || String(e));
      setOpening('');
    }
  };

  const ready = status === 'ready' && !!gateway;
  const lastPlace = modes?.mode === 'code' && modes.folder
    ? modes.folder.split('/').filter(Boolean).pop()
    : modes?.label;
  const items = tab === 'chats'
    ? (chats ?? []).map((c) => ({
      key: `chat:${c.name}`, title: c.title || c.preview || 'Untitled chat', meta: c.age,
      run: () => gateway!.openChat(c.name),
    }))
    : (projects ?? []).map((p) => ({
      key: `project:${p.path}`, title: p.name, meta: p.current ? 'current' : '',
      run: () => gateway!.openProjectSession(p, ''),
    }));
  const loaded = tab === 'chats' ? chats !== null : projects !== null;

  return (
    <SafeAreaView style={styles.root} pointerEvents="box-none">
      <View style={styles.hero}>
        <Text style={styles.title}>Freeda</Text>
        <Text style={[styles.status, status === 'error' && styles.statusError]} numberOfLines={2}>
          {status === 'ready' ? '● Connected' : status === 'error' ? `● ${errMsg}` : '○ Connecting…'}
        </Text>
      </View>

      <Animated.View style={[styles.bottom, { opacity: fade }]} pointerEvents={ready ? 'auto' : 'none'}>
        <View style={styles.actions}>
          <Pressable onPress={() => void open('new', () => gateway!.newChat())} hitSlop={10}>
            <Text style={styles.action}>{opening === 'new' ? 'Starting…' : 'New session'}</Text>
          </Pressable>
          <Text style={styles.dot}>·</Text>
          <Pressable onPress={() => void open('continue', () => gateway!.followDesktop())} hitSlop={10}>
            <Text style={styles.action}>{opening === 'continue' ? 'Opening…' : 'Continue'}</Text>
          </Pressable>
        </View>
        {!!lastPlace && <Text style={styles.hint} numberOfLines={1}>Continue picks up {lastPlace}</Text>}

        <View style={styles.tabs}>
          {(['chats', 'projects'] as Tab[]).map((t, i) => (
            <View key={t} style={styles.tabWrap}>
              {i > 0 && <Text style={styles.dotSmall}>·</Text>}
              <Pressable onPress={() => setTab(t)} hitSlop={8}>
                <Text style={[styles.tab, tab === t && styles.tabActive]}>{t === 'chats' ? 'Recent' : 'Projects'}</Text>
              </Pressable>
            </View>
          ))}
        </View>

        <View style={styles.list}>
          {ready && !loaded && <ActivityIndicator color="#8f9be8" />}
          {items.map((it) => (
            <Pressable key={it.key} onPress={() => void open(it.key, it.run)} hitSlop={4}
              style={({ pressed }) => pressed && styles.pressed}>
              <Text style={styles.item} numberOfLines={1}>
                {opening === it.key ? 'Opening…' : it.title}
                {!!it.meta && opening !== it.key && <Text style={styles.meta}>{`  ${it.meta}`}</Text>}
              </Text>
            </Pressable>
          ))}
          {loaded && !items.length && (
            <Text style={styles.meta}>{tab === 'chats' ? 'No saved chats yet' : 'No projects yet'}</Text>
          )}
        </View>

        {!!error && <Text style={styles.error} numberOfLines={2}>{error}</Text>}

        <Pressable onPress={onBrowse} hitSlop={8}>
          <Text style={styles.browse}>Browse all</Text>
        </Pressable>
      </Animated.View>
    </SafeAreaView>
  );
}

const glow = { textShadowColor: 'rgba(96, 165, 250, 0.75)', textShadowRadius: 10 };

const styles = StyleSheet.create({
  root: { ...StyleSheet.absoluteFill, paddingHorizontal: 24, justifyContent: 'space-between', zIndex: 20 },
  hero: { paddingTop: 16 },
  title: {
    fontSize: 32, fontWeight: '800', color: '#f8fafc', letterSpacing: 1,
    textShadowColor: 'rgba(0,0,0,0.5)', textShadowRadius: 10,
  },
  status: { fontSize: 13, color: '#8f9be8', marginTop: 4, fontWeight: '600' },
  statusError: { color: '#f87171' },
  bottom: { alignItems: 'center', paddingBottom: 18 },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  action: { color: '#f8fafc', fontSize: 17, fontWeight: '700', letterSpacing: 0.3, ...glow },
  dot: { color: '#8f9be8', fontSize: 17 },
  hint: { color: '#64748b', fontSize: 12, marginTop: 4 },
  tabs: { flexDirection: 'row', marginTop: 22, marginBottom: 8 },
  tabWrap: { flexDirection: 'row', alignItems: 'center' },
  tab: {
    color: '#64748b', fontSize: 11, fontWeight: '700', letterSpacing: 1.2, textTransform: 'uppercase',
  },
  tabActive: { color: '#8f9be8', ...glow },
  dotSmall: { color: '#475569', fontSize: 11, marginHorizontal: 8 },
  list: { alignItems: 'center', gap: 8, maxWidth: '100%' },
  item: { color: '#cbd5e1', fontSize: 14, fontWeight: '500', textAlign: 'center' },
  meta: { color: '#64748b', fontSize: 12 },
  pressed: { opacity: 0.6 },
  error: { color: '#f87171', fontSize: 12, marginTop: 8, textAlign: 'center' },
  browse: { color: '#8f9be8', fontSize: 12, fontWeight: '600', marginTop: 14 },
});
