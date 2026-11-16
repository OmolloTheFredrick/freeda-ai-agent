import { useEffect, useState } from 'react';
import {
  ActivityIndicator, Image, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { GatewayClient, MediaHit, MediaItem, MediaKind, MediaStation } from '../lib/gateway';
import { GlassSurface } from './GlassSurface';

const TABS: { id: MediaKind; label: string; hint: string }[] = [
  { id: 'radio', label: 'Radio', hint: '' },
  { id: 'music', label: 'Music', hint: 'Song, artist or link' },
  { id: 'video', label: 'Video', hint: 'Search videos or paste a link' },
  { id: 'movie', label: 'Movies', hint: 'Movie or series title' },
];

type Props = {
  gateway: GatewayClient | null;
  visible: boolean;
  onClose: () => void;
  onPlay: (item: MediaItem) => void;
  /** Music hits start a queue: the rest of the results play after the tapped one. */
  onPlayQueue: (hits: MediaHit[], start: number) => void;
};

export function MediaPanel({ gateway, visible, onClose, onPlay, onPlayQueue }: Props) {
  const [tab, setTab] = useState<MediaKind>('radio');
  const [stations, setStations] = useState<MediaStation[]>([]);
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<MediaHit[]>([]);
  const [lists, setLists] = useState<{ name: string; count: number }[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!visible || !gateway || stations.length) return;
    gateway.mediaRadio().then((r) => setStations(r.stations)).catch((e) => setError(e?.message || String(e)));
  }, [visible, gateway, stations.length]);

  useEffect(() => {
    if (!visible || !gateway || tab !== 'music' || hits.length) return;
    gateway.mediaLibrary().then((r) => setLists(r.playlists)).catch(() => {});
  }, [visible, gateway, tab, hits.length]);

  const openList = async (name: string) => {
    if (!gateway || busy) return;
    setBusy(`list:${name}`); setError('');
    try {
      const items = await gateway.mediaPlaylist(name);
      if (!items.length) setError(`${name} is empty. Tap the heart in Now Playing to add songs.`);
      else { onPlayQueue(items, 0); onClose(); }
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const pick = (kind: MediaKind) => { setTab(kind); setHits([]); setError(''); };

  const search = async () => {
    if (!gateway || !query.trim() || busy) return;
    setBusy('search'); setError('');
    try {
      setHits(await gateway.mediaSearch(tab, query.trim()));
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const play = async (key: string, target: string) => {
    if (!gateway || busy) return;
    setBusy(key); setError('');
    try {
      const item = await gateway.mediaPlay(tab, target);
      onPlay(item);
      onClose();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const playHit = (index: number) => {
    if (tab === 'music') { onPlayQueue(hits, index); onClose(); return; }
    void play(hits[index].target, hits[index].target);
  };

  const hint = TABS.find((t) => t.id === tab)!.hint;

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.scrim}>
        <Pressable style={styles.dismiss} onPress={onClose} accessibilityLabel="Close media" />
        <GlassSurface style={styles.sheet}>
          <SafeAreaView edges={['bottom']} style={styles.inner}>
            <View style={styles.head}>
              <Text style={styles.title}>Media</Text>
              <Pressable onPress={onClose} hitSlop={10}><Text style={styles.close}>Close</Text></Pressable>
            </View>

            <View style={styles.tabs}>
              {TABS.map((t, i) => (
                <View key={t.id} style={styles.tabWrap}>
                  {i > 0 && <Text style={styles.dot}>·</Text>}
                  <Pressable onPress={() => pick(t.id)} hitSlop={8}>
                    <Text style={[styles.tab, tab === t.id && styles.tabActive]}>{t.label}</Text>
                  </Pressable>
                </View>
              ))}
            </View>

            {tab !== 'radio' && (
              <TextInput
                style={styles.input} value={query} onChangeText={setQuery} onSubmitEditing={() => void search()}
                placeholder={hint} placeholderTextColor="#64748b" returnKeyType="search"
                autoCapitalize="none" autoCorrect={false}
              />
            )}

            {!!error && <Text style={styles.error} numberOfLines={3}>{error}</Text>}

            <ScrollView style={styles.list} keyboardShouldPersistTaps="handled">
              {tab === 'radio' && stations.map((s, i) => (
                <Row key={s.id} first={i === 0} title={s.label} busy={busy === s.id} onPress={() => void play(s.id, s.id)} />
              ))}
              {tab === 'music' && !hits.length && lists.map((l, i) => (
                <Row key={`list:${l.name}`} first={i === 0} title={l.name} sub={`${l.count} ${l.count === 1 ? 'song' : 'songs'}`}
                  busy={busy === `list:${l.name}`} onPress={() => void openList(l.name)} />
              ))}
              {tab !== 'radio' && busy === 'search' && <ActivityIndicator color="#8f9be8" style={styles.spin} />}
              {tab !== 'radio' && hits.map((h, i) => (
                <Row key={`${h.target}:${i}`} first={i === 0} title={h.title} sub={h.subtitle} thumb={h.thumb}
                  busy={busy === h.target} onPress={() => playHit(i)} />
              ))}
            </ScrollView>
          </SafeAreaView>
        </GlassSurface>
      </View>
    </Modal>
  );
}

function Row({ title, sub, thumb, first, busy, onPress }: {
  title: string; sub?: string; thumb?: string; first: boolean; busy: boolean; onPress: () => void;
}) {
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [styles.row, !first && styles.rowRule, pressed && styles.pressed]}>
      {!!thumb && <Image source={{ uri: thumb }} style={styles.thumb} />}
      <View style={styles.rowText}>
        <Text style={styles.rowTitle} numberOfLines={2}>{title}</Text>
        {!!sub && <Text style={styles.rowSub} numberOfLines={1}>{sub}</Text>}
      </View>
      {busy && <ActivityIndicator color="#8f9be8" />}
    </Pressable>
  );
}

const HAIRLINE = 'rgba(143, 155, 232, 0.22)';
const glow = { textShadowColor: 'rgba(96, 165, 250, 0.75)', textShadowRadius: 10 };

const styles = StyleSheet.create({
  scrim: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(2, 6, 23, 0.45)' },
  dismiss: { flex: 1 },
  sheet: { borderTopLeftRadius: 28, borderTopRightRadius: 28, overflow: 'hidden', maxHeight: '78%' },
  inner: { paddingHorizontal: 22, paddingTop: 18, paddingBottom: 8 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' },
  title: { color: '#f8fafc', fontSize: 22, fontWeight: '700', letterSpacing: 0.5, ...glow },
  close: { color: '#8f9be8', fontSize: 12, fontWeight: '500' },
  tabs: { flexDirection: 'row', alignItems: 'center', marginTop: 14, marginBottom: 12 },
  tabWrap: { flexDirection: 'row', alignItems: 'center' },
  tab: { color: '#64748b', fontSize: 10, fontWeight: '600', letterSpacing: 1, textTransform: 'uppercase' },
  tabActive: { color: '#8f9be8', ...glow },
  dot: { color: '#475569', fontSize: 11, marginHorizontal: 9 },
  input: {
    color: '#e2e8f0', fontSize: 14, fontWeight: '300', paddingVertical: 8,
    borderBottomWidth: StyleSheet.hairlineWidth, borderColor: HAIRLINE, marginBottom: 6,
  },
  error: { color: '#f87171', fontSize: 12, marginVertical: 6 },
  list: { flexGrow: 0 },
  spin: { marginVertical: 16 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 11 },
  rowRule: { borderTopWidth: StyleSheet.hairlineWidth, borderColor: HAIRLINE },
  rowText: { flex: 1 },
  rowTitle: { color: '#e2e8f0', fontSize: 13.5, fontWeight: '300' },
  rowSub: { color: '#64748b', fontSize: 10.5, marginTop: 2 },
  thumb: { width: 48, height: 48, borderRadius: 10, backgroundColor: 'rgba(15,23,42,0.6)' },
  pressed: { opacity: 0.55 },
});
