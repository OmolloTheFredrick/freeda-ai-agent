import { useEffect, useState } from 'react';
import {
  ActivityIndicator, Animated, Pressable, ScrollView, StyleSheet, Text, View, useWindowDimensions,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import type {
  ChatRow, ChatState, ChatView, GatewayClient, Project, ProjectSession,
} from '../lib/gateway';

type Tab = 'chats' | 'projects';

type Props = {
  gateway: GatewayClient | null;
  visible: boolean;
  chatState: ChatState | null;
  onClose: () => void;
  onView: (view: ChatView) => void;
};

export function SessionDrawer({ gateway, visible, chatState, onClose, onView }: Props) {
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const panelWidth = Math.min(width * 0.86, 380);
  const [slide] = useState(() => new Animated.Value(0));
  const [mounted, setMounted] = useState(visible);
  const [tab, setTab] = useState<Tab>('chats');
  const [chats, setChats] = useState<ChatRow[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [openProject, setOpenProject] = useState<string>('');
  const [sessions, setSessions] = useState<Record<string, ProjectSession[]>>({});
  const [loading, setLoading] = useState(false);
  const [fetched, setFetched] = useState<Tab | null>(null);
  const [error, setError] = useState('');

  // Mount on open; unmount once the closing slide has finished.
  if (visible && !mounted) setMounted(true);

  useEffect(() => {
    Animated.timing(slide, { toValue: visible ? 1 : 0, duration: 220, useNativeDriver: true })
      .start(() => { if (!visible) setMounted(false); });
  }, [visible, slide]);

  // Refresh the open tab each time the drawer opens.
  useEffect(() => {
    if (!visible || !gateway) return;
    let alive = true;
    (async () => {
      try {
        if (tab === 'chats') {
          const r = await gateway.listChats();
          if (alive) setChats(r.chats);
        } else {
          const rows = await gateway.listProjects();
          if (alive) setProjects(rows);
        }
        if (alive) { setError(''); setFetched(tab); }
      } catch (e: any) {
        // Keep the last list; an empty state here would claim there are no chats.
        if (alive) setError(`Couldn't load: ${e?.message || e}`);
      }
    })();
    return () => { alive = false; };
  }, [visible, tab, gateway]);

  // Navigation is a read: opening or following a chat must never be gated on a
  // running turn, so you can always watch or stop it from here.
  const run = async (action: () => Promise<ChatView>) => {
    setLoading(true); setError('');
    try {
      onView(await action());
      onClose();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setLoading(false);
    }
  };

  const toggleProject = async (project: Project) => {
    const key = project.path;
    if (openProject === key) { setOpenProject(''); return; }
    setOpenProject(key);
    if (!gateway || sessions[key]) return;
    try {
      const rows = await gateway.projectSessions(project);
      setSessions((prev) => ({ ...prev, [key]: rows }));
    } catch (e: any) {
      setError(e?.message || String(e));
    }
  };

  if (!mounted) return null;
  const translateX = slide.interpolate({ inputRange: [0, 1], outputRange: [-panelWidth, 0] });
  const following = chatState?.following ?? true;

  return (
    <View style={styles.root} pointerEvents="box-none">
      <Animated.View style={[styles.backdrop, { opacity: slide }]}>
        <Pressable style={styles.fill} onPress={onClose} accessibilityLabel="Close menu" />
      </Animated.View>
      <Animated.View
        style={[styles.panel, {
          width: panelWidth, paddingTop: insets.top + 12, paddingBottom: insets.bottom + 12,
          transform: [{ translateX }],
        }]}
      >
        <View style={styles.panelHeader}>
          <Text style={styles.brand}>Freeda</Text>
          <Pressable onPress={onClose} hitSlop={10} accessibilityLabel="Close menu">
            <Ionicons name="close" size={22} color="#cbd5e1" />
          </Pressable>
        </View>

        <Pressable
          style={({ pressed }) => [styles.newChat, pressed && styles.pressed]}
          onPress={() => gateway && void run(() => gateway.newChat())}
          accessibilityRole="button"
        >
          <Ionicons name="create-outline" size={18} color="#0f172a" />
          <Text style={styles.newChatText}>New chat</Text>
        </Pressable>

        <View style={styles.tabs}>
          {(['chats', 'projects'] as Tab[]).map((t) => (
            <Pressable key={t} onPress={() => { if (t !== tab) { setTab(t); setFetched(null); } }} style={[styles.tab, tab === t && styles.tabActive]}>
              <Text style={[styles.tabText, tab === t && styles.tabTextActive]}>
                {t === 'chats' ? 'Chats' : 'Projects'}
              </Text>
            </Pressable>
          ))}
        </View>

        {!!error && <Text style={styles.error}>{error}</Text>}

        <ScrollView style={styles.list} contentContainerStyle={{ paddingBottom: 12 }}>
          {tab === 'chats' ? (
            <>
              <Row
                icon="desktop-outline"
                title="Desktop's chat"
                subtitle={following ? 'Following the desktop' : 'Continue whatever the desktop has open'}
                active={following}
                onPress={() => gateway && void run(() => gateway.followDesktop())}
              />
              <Text style={styles.section}>Recent</Text>
              {chats.map((c) => (
                <Row
                  key={c.name}
                  icon="chatbubble-ellipses-outline"
                  title={c.title || c.preview || 'Untitled chat'}
                  subtitle={[c.age, c.subtitle].filter(Boolean).join(' · ')}
                  active={!following && c.active}
                  onPress={() => gateway && void run(() => gateway.openChat(c.name))}
                />
              ))}
              {fetched === 'chats' && !chats.length && <Text style={styles.empty}>No saved chats yet.</Text>}
            </>
          ) : (
            <>
              {projects.map((p) => {
                const expanded = openProject === p.path;
                const rows = sessions[p.path];
                return (
                  <View key={`${p.path}#${p.id}`}>
                    <Row
                      icon={expanded ? 'folder-open-outline' : 'folder-outline'}
                      title={p.name}
                      subtitle={p.current ? `Current · ${p.path}` : p.path}
                      active={p.current}
                      trailing={expanded ? 'chevron-down' : 'chevron-forward'}
                      onPress={() => void toggleProject(p)}
                    />
                    {expanded && (
                      <View style={styles.nested}>
                        <Row
                          icon="add"
                          title="Work in this folder"
                          subtitle="Code mode continues this folder's last conversation"
                          onPress={() => gateway && void run(() => gateway.openProjectSession(p, ''))}
                        />
                        {rows === undefined && <ActivityIndicator color="#8f9be8" style={{ marginVertical: 8 }} />}
                        {rows?.map((s) => (
                          <Row
                            key={s.id}
                            icon="code-slash-outline"
                            title={s.title || 'Untitled session'}
                            subtitle={[s.age, s.subtitle].filter(Boolean).join(' · ')}
                            active={s.active}
                            onPress={() => gateway && void run(() => gateway.openProjectSession(p, s.id))}
                          />
                        ))}
                        {rows && !rows.length && <Text style={styles.empty}>No sessions in this folder yet.</Text>}
                      </View>
                    )}
                  </View>
                );
              })}
              {fetched === 'projects' && !projects.length && <Text style={styles.empty}>No projects found.</Text>}
              <Text style={styles.hint}>{"Opening a project session also switches the desktop's code project."}</Text>
            </>
          )}
          {(loading || (fetched !== tab && !error)) && <ActivityIndicator color="#8f9be8" style={{ marginTop: 12 }} />}
        </ScrollView>
      </Animated.View>
    </View>
  );
}

function Row({ icon, title, subtitle, active, trailing, onPress }: {
  icon: keyof typeof Ionicons.glyphMap;
  title: string;
  subtitle?: string;
  active?: boolean;
  trailing?: keyof typeof Ionicons.glyphMap;
  onPress: () => void;
}) {
  return (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => [styles.row, active && styles.rowActive, pressed && styles.pressed]}
      accessibilityRole="button"
      accessibilityState={{ selected: !!active }}
    >
      <Ionicons name={icon} size={18} color={active ? '#8f9be8' : '#94a3b8'} style={{ marginTop: 2 }} />
      <View style={{ flex: 1 }}>
        <Text style={[styles.rowTitle, active && { color: '#f8fafc' }]} numberOfLines={1}>{title}</Text>
        {!!subtitle && <Text style={styles.rowSubtitle} numberOfLines={1}>{subtitle}</Text>}
      </View>
      {trailing && <Ionicons name={trailing} size={16} color="#64748b" style={{ marginTop: 2 }} />}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, zIndex: 50 },
  fill: { flex: 1 },
  backdrop: { position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, backgroundColor: 'rgba(2, 6, 23, 0.55)' },
  panel: {
    position: 'absolute', top: 0, bottom: 0, left: 0, paddingHorizontal: 14,
    backgroundColor: 'rgba(15, 23, 42, 0.92)',
    borderRightWidth: 1, borderColor: 'rgba(143, 155, 232, 0.25)',
    borderTopRightRadius: 24, borderBottomRightRadius: 24,
    shadowColor: '#000', shadowOpacity: 0.5, shadowRadius: 24, shadowOffset: { width: 6, height: 0 },
  },
  panelHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 },
  brand: { fontSize: 24, fontWeight: '800', color: '#f8fafc', letterSpacing: 1 },
  newChat: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8,
    backgroundColor: '#8f9be8', borderRadius: 14, paddingVertical: 11, marginBottom: 12,
  },
  newChatText: { color: '#0f172a', fontWeight: '700', fontSize: 15 },
  tabs: {
    flexDirection: 'row', backgroundColor: 'rgba(30, 41, 59, 0.7)', borderRadius: 12, padding: 3,
    borderWidth: 1, borderColor: '#334155', marginBottom: 10,
  },
  tab: { flex: 1, paddingVertical: 7, borderRadius: 9, alignItems: 'center' },
  tabActive: { backgroundColor: 'rgba(143, 155, 232, 0.22)' },
  tabText: { color: '#94a3b8', fontWeight: '600', fontSize: 13 },
  tabTextActive: { color: '#f8fafc' },
  list: { flex: 1 },
  section: { color: '#64748b', fontSize: 11, fontWeight: '700', letterSpacing: 1, textTransform: 'uppercase', marginTop: 12, marginBottom: 4, marginLeft: 4 },
  row: { flexDirection: 'row', gap: 10, paddingVertical: 10, paddingHorizontal: 10, borderRadius: 12, marginVertical: 1 },
  rowActive: { backgroundColor: 'rgba(143, 155, 232, 0.16)', borderWidth: 1, borderColor: 'rgba(143, 155, 232, 0.35)' },
  rowTitle: { color: '#e2e8f0', fontSize: 14, fontWeight: '600' },
  rowSubtitle: { color: '#64748b', fontSize: 12, marginTop: 2 },
  nested: { marginLeft: 14, borderLeftWidth: 1, borderColor: '#334155', paddingLeft: 6 },
  pressed: { opacity: 0.7 },
  error: { color: '#f87171', fontSize: 12, marginBottom: 6 },
  empty: { color: '#64748b', fontSize: 13, textAlign: 'center', marginTop: 16 },
  hint: { color: '#64748b', fontSize: 11, textAlign: 'center', marginTop: 16, paddingHorizontal: 8 },
});
