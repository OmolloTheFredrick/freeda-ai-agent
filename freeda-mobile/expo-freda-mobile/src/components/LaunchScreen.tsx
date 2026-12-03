import { useEffect, useState } from 'react';
import { ActivityIndicator, Animated, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { ChatRow, ChatView, GatewayClient, Project } from '../lib/gateway';

type Tab = 'chats' | 'projects';

type Props = {
  gateway: GatewayClient | null;
  status: 'connecting' | 'ready' | 'error';
  errMsg: string;
  onEnter: (view: ChatView) => void;
  onBrowse: () => void;
  onMedia: () => void;
  onVideo: () => void;
};

const RECENT = 5;

export function LaunchScreen({ gateway, status, errMsg, onEnter, onBrowse, onMedia, onVideo }: Props) {
  const [fade] = useState(() => new Animated.Value(0));
  const [tab, setTab] = useState<Tab>('chats');
  const [chats, setChats] = useState<ChatRow[] | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [opening, setOpening] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    Animated.timing(fade, { toValue: 1, duration: 500, delay: 200, useNativeDriver: true }).start();
  }, [fade]);

  // Refetch on every new connection. A failed fetch keeps the last rows and
  // shows the error, so a dropped socket never reads as "No saved chats yet".
  useEffect(() => {
    if (!gateway) return;
    let alive = true;
    const fail = (e: any) => { if (alive) setError(`Couldn't load: ${e?.message || e}`); };
    gateway.listChats()
      .then((r) => { if (alive) { setChats(r.chats.slice(0, RECENT)); setError(''); } })
      .catch(fail);
    gateway.listProjects()
      .then((rows) => { if (alive) setProjects(rows.slice(0, RECENT)); })
      .catch(fail);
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
          {status === 'ready' ? '● Connected' : status === 'error' ? `● ${errMsg}` : `○ ${errMsg || 'Connecting…'}`}
        </Text>
      </View>

      <Animated.View style={[styles.bottom, {
        opacity: fade,
        transform: [{ translateY: fade.interpolate({ inputRange: [0, 1], outputRange: [16, 0] }) }],
      }]} pointerEvents={ready ? 'auto' : 'none'}>
        <View style={styles.actions}>
          <Pressable style={styles.actionCell} onPress={() => void open('new', () => gateway!.newChat())}>
            <Text style={styles.action}>{opening === 'new' ? 'Starting…' : 'New session'}</Text>
          </Pressable>
          <View style={styles.vRule} />
          <Pressable style={styles.actionCell} onPress={() => void open('continue', () => gateway!.followDesktop())}>
            <Text style={styles.action}>{opening === 'continue' ? 'Opening…' : 'Continue'}</Text>
          </Pressable>
        </View>

        <View style={styles.tabs}>
          <View style={styles.rule} />
          {(['chats', 'projects'] as Tab[]).map((t, i) => (
            <View key={t} style={styles.tabWrap}>
              {i > 0 && <Text style={styles.dotSmall}>·</Text>}
              <Pressable onPress={() => setTab(t)} hitSlop={8}>
                <Text style={[styles.tab, tab === t && styles.tabActive]}>{t === 'chats' ? 'Recent' : 'Projects'}</Text>
              </Pressable>
            </View>
          ))}
          <View style={styles.rule} />
        </View>

        <View style={styles.list}>
          {ready && !loaded && !error && <ActivityIndicator color="#8f9be8" style={{ marginVertical: 12 }} />}
          {items.map((it, i) => (
            <Pressable key={it.key} onPress={() => void open(it.key, it.run)}
              style={({ pressed }) => [styles.item, i > 0 && styles.itemRule, pressed && styles.pressed]}>
              <Text style={styles.itemTitle} numberOfLines={1}>
                {opening === it.key ? 'Opening…' : it.title}
                {!!it.meta && opening !== it.key && <Text style={styles.meta}>{`   ${it.meta}`}</Text>}
              </Text>
            </Pressable>
          ))}
          {loaded && !items.length && (
            <Text style={[styles.meta, styles.empty]}>{tab === 'chats' ? 'No saved chats yet' : 'No projects yet'}</Text>
          )}
        </View>

        {!!error && <Text style={styles.error} numberOfLines={2}>{error}</Text>}

        <View style={[styles.tabs, styles.browseRow]}>
          <View style={styles.rule} />
          <Pressable onPress={onBrowse} hitSlop={8}>
            <Text style={styles.browse}>Browse all</Text>
          </Pressable>
          <Text style={styles.dotSmall}>·</Text>
          <Pressable onPress={onMedia} hitSlop={8}>
            <Text style={styles.browse}>Music</Text>
          </Pressable>
          <Text style={styles.dotSmall}>·</Text>
          <Pressable onPress={onVideo} hitSlop={8}>
            <Text style={styles.browse}>Video</Text>
          </Pressable>
          <View style={styles.rule} />
        </View>
      </Animated.View>
    </SafeAreaView>
  );
}

const glow = { textShadowColor: 'rgba(96, 165, 250, 0.75)', textShadowRadius: 10 };
const HAIRLINE = 'rgba(143, 155, 232, 0.22)';

const styles = StyleSheet.create({
  root: { ...StyleSheet.absoluteFill, paddingHorizontal: 28, justifyContent: 'space-between', zIndex: 20 },
  hero: { paddingTop: 16 },
  title: {
    fontSize: 32, fontWeight: '800', color: '#f8fafc', letterSpacing: 1,
    textShadowColor: 'rgba(0,0,0,0.5)', textShadowRadius: 10,
  },
  status: { fontSize: 13, color: '#8f9be8', marginTop: 4, fontWeight: '600' },
  statusError: { color: '#f87171' },
  bottom: { alignSelf: 'center', width: '100%', maxWidth: 240, alignItems: 'stretch', paddingBottom: 56 },
  actions: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 14 },
  actionCell: { paddingVertical: 4 },
  action: { color: '#f8fafc', fontSize: 13.5, fontWeight: '300', letterSpacing: 0.2, ...glow },
  vRule: { width: StyleSheet.hairlineWidth, height: 16, backgroundColor: 'rgba(143, 155, 232, 0.45)' },
  tabs: { flexDirection: 'row', alignItems: 'center', marginTop: 16, marginBottom: 2, gap: 10 },
  rule: { flex: 1, height: StyleSheet.hairlineWidth, backgroundColor: HAIRLINE },
  tabWrap: { flexDirection: 'row', alignItems: 'center' },
  tab: { color: '#64748b', fontSize: 8.5, fontWeight: '600', letterSpacing: 1, textTransform: 'uppercase' },
  tabActive: { color: '#8f9be8', ...glow },
  dotSmall: { color: '#475569', fontSize: 10, marginHorizontal: 8 },
  list: { alignSelf: 'stretch' },
  item: { paddingVertical: 8, paddingHorizontal: 2 },
  itemRule: { borderTopWidth: StyleSheet.hairlineWidth, borderColor: HAIRLINE },
  itemTitle: { color: '#e2e8f0', fontSize: 11.5, fontWeight: '300', letterSpacing: 0 },
  meta: { color: '#64748b', fontSize: 9, fontWeight: '400', letterSpacing: 0 },
  empty: { paddingVertical: 12 },
  browseRow: { marginTop: 10, marginBottom: 0 },
  pressed: { opacity: 0.55 },
  error: { color: '#f87171', fontSize: 12, marginTop: 8, textAlign: 'center' },
  browse: {
    color: '#8f9be8', fontSize: 8.5, fontWeight: '600', letterSpacing: 1, textTransform: 'uppercase',
    ...glow,
  },
});
