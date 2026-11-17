import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, Linking, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, View, type ScrollViewInstance } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { groupPhrase, type GatewayClient, type GenreHit, type GroupKind, type MediaAnswer, type MediaHit, type SongInfoResult } from '../lib/gateway';

const ACCENT = '#8f9be8';
const SPARK = '#b8a6ff';

type Loaded = SongInfoResult;

/** AI notes on a song: who made it, when, for which label, its story. Cached for every device. */
export function SongInfoSheet({ gateway, hit, onClose, onPlay, onPlayAll }: {
  gateway: GatewayClient | null; hit: MediaHit | null; onClose: () => void;
  /** Play a library song picked from a genre list. */
  onPlay?: (hit: MediaHit) => void;
  /** Play every library song in a group (genre, artist, decade...). */
  onPlayAll?: (hits: MediaHit[], tag: string, kind: GroupKind) => void;
}) {
  const [data, setData] = useState<Loaded | null>(null);
  const [error, setError] = useState('');
  const [queued, setQueued] = useState<Set<number>>(new Set());
  const [working, setWorking] = useState<Set<number>>(new Set());
  const [toast, setToast] = useState('');
  /** The group that is open (a genre, label, decade...), and the user's other songs in it. */
  const [genre, setGenre] = useState<{ kind: GroupKind; tag: string; items: GenreHit[] | null } | null>(null);
  const scroller = useRef<ScrollViewInstance>(null);

  const load = (refresh: boolean) => {
    if (!gateway || !hit) return;
    setData(null); setError('');
    gateway.mediaInfo(hit, refresh).then(setData).catch((e) => setError(e?.message || String(e)));
  };
  // Load on open; the state reset happens in the same async chain, not synchronously in the effect.
  useEffect(() => {
    if (!gateway || !hit) return;
    let alive = true;
    Promise.resolve().then(() => { if (alive) { setData(null); setError(''); setQueued(new Set()); setWorking(new Set()); setGenre(null); } })
      .then(() => gateway.mediaInfo(hit))
      .then((r) => { if (alive) setData(r); })
      .catch((e) => { if (alive) setError(e?.message || String(e)); });
    return () => { alive = false; };
  }, [gateway, hit]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(''), 2200);
    return () => clearTimeout(t);
  }, [toast]);

  const queueSimilar = async (k: number, title: string, artist: string) => {
    if (!gateway || queued.has(k) || working.has(k)) return;
    setWorking((s) => new Set(s).add(k));
    try {
      const found = await gateway.mediaSearch('music', `${title} ${artist}`);
      if (!found.length) throw new Error(`Couldn't find ${title}`);
      await gateway.mediaQueueAdd([found[0]]);
      setQueued((s) => new Set(s).add(k));
      setToast(`Queued ${found[0].title}`);
    } catch (e: any) {
      setToast(e?.message || String(e));
    } finally {
      setWorking((s) => { const n = new Set(s); n.delete(k); return n; });
    }
  };

  const playSimilar = async (k: number, title: string, artist: string) => {
    if (!gateway || !onPlay || working.has(k)) return;
    setWorking((s) => new Set(s).add(k));
    try {
      const found = await gateway.mediaSearch('music', `${title} ${artist}`);
      if (!found.length) throw new Error(`Couldn't find ${title}`);
      onPlay(found[0]);
      setToast(`Playing ${found[0].title}`);
    } catch (e: any) {
      setToast(e?.message || String(e));
    } finally {
      setWorking((s) => { const n = new Set(s); n.delete(k); return n; });
    }
  };

  const isOpen = (kind: GroupKind, tag: string) => genre?.kind === kind && genre.tag === tag;
  const openGenre = async (kind: GroupKind, tag: string) => {
    if (!gateway || !hit) return;
    if (isOpen(kind, tag)) { setGenre(null); return; }
    setGenre({ kind, tag, items: null });
    scroller.current?.scrollTo({ y: 0, animated: true });
    try {
      const r = await gateway.mediaGenre(tag, hit.target, kind);
      setGenre((g) => (g?.kind === kind && g.tag === tag ? { kind, tag: r.tag, items: r.items } : g));
    } catch (e: any) {
      setGenre(null);
      setToast(e?.message || String(e));
    }
  };

  const queueOne = async (h: GenreHit) => {
    if (!gateway) return;
    try {
      await gateway.mediaQueueAdd([h]);
      setToast(`Queued ${h.title}`);
    } catch (e: any) {
      setToast(e?.message || String(e));
    }
  };

  const i = data?.info;
  const f = data?.facets ?? {};
  /** Other saved songs sharing a value; values with none aren't links. Without counts (older desktop), allow. */
  const rel = (kind: GroupKind, v: string): number => {
    if (!data?.related) return -1;
    const m = data.related[kind] ?? {};
    const key = Object.keys(m).find((x) => x.toLowerCase() === v.toLowerCase());
    return key === undefined ? 0 : m[key];
  };
  const [main, ...feat] = f.artist ?? [];
  /** People, album and year bubbles under the title. */
  const who: { kind: GroupKind; tag: string }[] = [
    ...(main ? [{ kind: 'artist' as const, tag: main }] : []),
    ...feat.map((tag) => ({ kind: 'artist' as const, tag })),
    ...(f.producer ?? []).map((tag) => ({ kind: 'producer' as const, tag })),
    ...(f.album ?? []).map((tag) => ({ kind: 'album' as const, tag })),
    ...(f.year ?? []).map((tag) => ({ kind: 'year' as const, tag })),
  ];
  const a = i?.album_info;
  const albumName = i?.album || f.album?.[0] || '';
  const albumMeta = a ? [a.type, a.year, a.tracks ? `${a.tracks} ${a.tracks === 1 ? 'track' : 'tracks'}` : ''].filter(Boolean).join(' · ') : '';
  /** Credit rows; values with a group kind open "more of this in your library". */
  const credits = (i ? [
    ['Album', 'album', f.album ?? []], ['Released', null, i.released ? [i.released] : []],
    ['Label', 'label', f.label ?? []], ['Producers', 'producer', f.producer ?? []],
    ['Writers', null, i.writers], ['Featuring', 'artist', i.featuring], ['Origin', 'country', f.country ?? []],
  ] : []).filter(([, , v]) => (v as string[]).length) as [string, GroupKind | null, string[]][];
  const chips: { kind: GroupKind; tag: string; icon?: string }[] = [
    ...(f.decade ?? []).map((tag) => ({ kind: 'decade' as const, tag })),
    ...(f.genre ?? i?.genres ?? []).map((tag) => ({ kind: 'genre' as const, tag, icon: 'tag-outline' })),
    ...(f.mood ?? []).map((tag) => ({ kind: 'mood' as const, tag, icon: 'weather-night' })),
    ...(f.country ?? []).map((tag) => ({ kind: 'country' as const, tag, icon: 'map-marker-outline' })),
    ...(f.language ?? []).map((tag) => ({ kind: 'language' as const, tag, icon: 'translate' })),
  ];
  const links = data?.links ?? [];
  const lyricsLink = links.find((link) => /lyrics/i.test(link.label));
  const openLink = (url: string) => { Linking.openURL(url).catch(() => setToast('Couldn’t open that link')); };

  return (
    <Modal visible={!!hit} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <View style={styles.root}>
        {!!hit?.thumb && <Image source={{ uri: hit.thumb }} style={styles.backdrop} blurRadius={50} />}
        <View style={styles.shade} />
        <SafeAreaView edges={['bottom']} style={styles.flex}>
          <View style={styles.head}>
            <MaterialCommunityIcons name="creation" size={18} color={SPARK} />
            <Text style={styles.headText}>Song info</Text>
            <Pressable onPress={onClose} hitSlop={12} style={styles.close} accessibilityLabel="Close song info">
              <MaterialCommunityIcons name="close" size={18} color="#cbd5e1" />
            </Pressable>
          </View>
          <ScrollView ref={scroller} contentContainerStyle={styles.body} showsVerticalScrollIndicator={false}>
            <View style={styles.top}>
              {hit?.thumb ? <Image source={{ uri: hit.thumb }} style={styles.art} />
                : <View style={[styles.art, styles.artEmpty]}><MaterialCommunityIcons name="music-note" size={30} color={ACCENT} /></View>}
              <View style={styles.flex}>
                <Text style={styles.title} numberOfLines={3}>{i?.title || hit?.title}</Text>
                <Text style={styles.artist} numberOfLines={2}
                  onPress={main && rel('artist', main) ? () => void openGenre('artist', main) : undefined}
                  accessibilityHint={main && rel('artist', main) ? groupPhrase('artist', main) : undefined}>
                  {i?.artist || hit?.subtitle}
                </Text>
              </View>
            </View>
            {who.length > 0 && (
              <View style={styles.chips}>
                {who.map((c) => {
                  const n = rel(c.kind, c.tag);
                  const on = isOpen(c.kind, c.tag);
                  if (!n) {
                    return (
                      <View key={`${c.kind}:${c.tag}`} style={[styles.wchip, styles.wchipOff]}
                        accessibilityLabel={`${c.tag}, no other saved songs yet`}>
                        <Text style={[styles.gchipText, styles.offText]}>{c.tag}</Text>
                      </View>
                    );
                  }
                  return (
                    <Pressable key={`${c.kind}:${c.tag}`} onPress={() => void openGenre(c.kind, c.tag)}
                      accessibilityLabel={`${groupPhrase(c.kind, c.tag)} in your library`}
                      style={({ pressed }) => [styles.wchip, on && styles.gchipOn, pressed && styles.pressed]}>
                      <Text style={[styles.gchipText, on && styles.gchipTextOn]}>{c.tag}</Text>
                      {n > 0 && <Text style={[styles.count, on && styles.gchipTextOn]}>{n}</Text>}
                    </Pressable>
                  );
                })}
              </View>
            )}
            {chips.length > 0 && (
              <View style={[styles.chips, who.length > 0 && styles.chipsNext]}>
                {chips.map((c) => {
                  const on = isOpen(c.kind, c.tag);
                  return (
                    <Pressable key={`${c.kind}:${c.tag}`} onPress={() => void openGenre(c.kind, c.tag)}
                      accessibilityLabel={`${groupPhrase(c.kind, c.tag)} in your library`}
                      style={({ pressed }) => [c.icon ? styles.gchip : styles.ychip, on && styles.gchipOn, pressed && styles.pressed]}>
                      {!!c.icon && <MaterialCommunityIcons name={c.icon as any} size={12} color={on ? '#0f172a' : '#c7d2fe'} />}
                      <Text style={[styles.gchipText, on && styles.gchipTextOn]}>{c.tag}</Text>
                    </Pressable>
                  );
                })}
              </View>
            )}
            {!!genre && (
              <View style={styles.gbox}>
                <View style={styles.ghead}>
                  <Text style={[styles.sh, styles.flex]} numberOfLines={1}>{groupPhrase(genre.kind, genre.tag).toUpperCase()} IN YOUR LIBRARY</Text>
                  {!!genre.items?.length && !!onPlayAll && (
                    <Pressable onPress={() => onPlayAll(genre.items!, genre.tag, genre.kind)} hitSlop={8}
                      style={({ pressed }) => [styles.gplay, pressed && styles.pressed]}>
                      <MaterialCommunityIcons name="play" size={14} color="#0f172a" />
                      <Text style={styles.gplayText}>Play all</Text>
                    </Pressable>
                  )}
                </View>
                {genre.items === null ? <ActivityIndicator color={SPARK} style={styles.gspin} />
                  : !genre.items.length ? <Text style={styles.loadHint}>Nothing else {groupPhrase(genre.kind, genre.tag).replace(/^more /, '')} in your queue or playlists yet. Groups fill in as Freeda writes notes for each song.</Text>
                  : genre.items.slice(0, 40).map((h) => (
                    <Pressable key={h.target} onPress={() => onPlay?.(h)} disabled={!onPlay}
                      style={({ pressed }) => [styles.sim, pressed && styles.pressed]} accessibilityLabel={`Play ${h.title}`}>
                      {h.thumb ? <Image source={{ uri: h.thumb }} style={styles.gthumb} />
                        : <View style={[styles.gthumb, styles.artEmpty]}><MaterialCommunityIcons name="music-note" size={16} color={ACCENT} /></View>}
                      <View style={styles.flex}>
                        <Text style={styles.simTitle} numberOfLines={1}>{h.title}</Text>
                        <Text style={styles.simArtist} numberOfLines={1}>{[h.subtitle, h.in.join(', ')].filter(Boolean).join(' · ')}</Text>
                      </View>
                      <Pressable onPress={() => void queueOne(h)} hitSlop={10} accessibilityLabel={`Queue ${h.title}`}>
                        <MaterialCommunityIcons name="playlist-plus" size={22} color={ACCENT} />
                      </Pressable>
                    </Pressable>
                  ))}
                {(genre.items?.length ?? 0) > 40 && <Text style={styles.loadHint}>+{genre.items!.length - 40} more</Text>}
              </View>
            )}
            {i?.confidence === 'low' && <Text style={styles.warn}>Freeda isn’t sure she identified this track correctly.</Text>}

            {!data && !error && (
              <View style={styles.loading}>
                <ActivityIndicator color={SPARK} />
                <Text style={styles.loadText}>Looking this song up…</Text>
                <Text style={styles.loadHint}>The first lookup takes a few seconds. After that it’s saved and opens instantly on every device.</Text>
              </View>
            )}
            {!!error && (
              <View style={styles.loading}>
                <Text style={styles.err}>{error}</Text>
                <Pressable onPress={() => load(false)} style={styles.retry}><Text style={styles.retryText}>Try again</Text></Pressable>
              </View>
            )}

            {i && (
              <>
                <Section title="Overview" text={i.summary} />
                {!!albumName && (
                  <Section title="Album">
                    {f.album?.[0] && rel('album', f.album[0]) ? (
                      <Text style={[styles.albumName, styles.flink, isOpen('album', f.album[0]) && styles.flinkOn]}
                        suppressHighlighting onPress={() => void openGenre('album', f.album![0])}>{albumName}</Text>
                    ) : <Text style={styles.albumName}>{albumName}</Text>}
                    {!!albumMeta && <Text style={styles.albumMeta}>{albumMeta}</Text>}
                    {!!a?.about && <Text style={styles.p}>{a.about}</Text>}
                  </Section>
                )}
                {credits.length > 0 && (
                  <Section title="Credits">
                    {credits.map(([k, kind, vals]) => (
                      <View key={k} style={styles.kv}>
                        <Text style={styles.k}>{k}</Text>
                        <Text style={styles.v}>
                          {vals.map((v, n) => (
                            <Text key={v}>
                              {n > 0 && ', '}
                              {kind && rel(kind, v) ? (
                                <Text style={[styles.flink, isOpen(kind, v) && styles.flinkOn]} suppressHighlighting
                                  onPress={() => void openGenre(kind, v)}>{v}</Text>
                              ) : v}
                            </Text>
                          ))}
                        </Text>
                      </View>
                    ))}
                  </Section>
                )}
                <Section title="About the song" text={i.story} />
                <Section title="The artist" text={i.artist_bio} />
                <Section title="Charts & awards" text={i.charts} />
                {i.facts.length > 0 && (
                  <Section title="Facts">
                    {i.facts.map((f, k) => (
                      <View key={k} style={styles.fact}><Text style={styles.bullet}>•</Text><Text style={[styles.p, styles.flex]}>{f}</Text></View>
                    ))}
                  </Section>
                )}
                {i.similar.length > 0 && (
                  <Section title="If you like this">
                    {i.similar.map((s, k) => (
                      <View key={k} style={styles.simRow}>
                        <View style={[styles.flex, styles.simInfo]}>
                          <Text style={styles.simTitle} numberOfLines={1}>{s.title}</Text>
                          <Text style={styles.simArtist} numberOfLines={1}>{s.artist}</Text>
                        </View>
                        {!!onPlay && (
                          <Pressable onPress={() => void playSimilar(k, s.title, s.artist)} disabled={working.has(k)}
                            style={({ pressed }) => [styles.simAction, pressed && styles.pressed]}
                            accessibilityRole="button" accessibilityLabel={`Play ${s.title} now`}>
                            <MaterialCommunityIcons name="play" size={20} color={ACCENT} />
                          </Pressable>
                        )}
                        <Pressable onPress={() => void queueSimilar(k, s.title, s.artist)} disabled={queued.has(k) || working.has(k)}
                          style={({ pressed }) => [styles.simAction, pressed && styles.pressed]}
                          accessibilityRole="button" accessibilityLabel={`Add ${s.title} to queue`}>
                          <MaterialCommunityIcons name={queued.has(k) ? 'check-circle' : 'playlist-plus'} size={20}
                            color={queued.has(k) ? '#34d399' : ACCENT} />
                        </Pressable>
                      </View>
                    ))}
                  </Section>
                )}
                {(!!i.lyrics || !!lyricsLink) && (
                  <Section title="Lyrics">
                    {!!i.lyrics && <Text style={styles.p}>{i.lyrics}</Text>}
                    {!!lyricsLink && (
                      <Pressable onPress={() => openLink(lyricsLink.url)} accessibilityRole="link"
                        style={({ pressed }) => [styles.link, { marginTop: 14 }, pressed && styles.pressed]}>
                        <Text style={styles.linkText}>{lyricsLink.label}</Text>
                        <MaterialCommunityIcons name="open-in-new" size={12} color="#94a3b8" />
                      </Pressable>
                    )}
                  </Section>
                )}
                {links.length > 0 && (
                  <Section title="Listen & read more">
                    {(['listen', 'read'] as const).map((g) => (
                      <View key={g} style={styles.links}>
                        {links.filter((l) => l.group === g && !/lyrics/i.test(l.label)).map((l) => (
                          <Pressable key={l.label} onPress={() => openLink(l.url)} accessibilityRole="link"
                            style={({ pressed }) => [styles.link, pressed && styles.pressed]}>
                            <Text style={styles.linkText}>{l.label}</Text>
                            <MaterialCommunityIcons name="open-in-new" size={12} color="#94a3b8" />
                          </Pressable>
                        ))}
                      </View>
                    ))}
                  </Section>
                )}
                {!!data?.sources?.length && (
                  <Section title="Research sources">
                    <View style={styles.links}>
                      {data.sources.map((source) => (
                        <Pressable key={source.url} onPress={() => openLink(source.url)} accessibilityRole="link"
                          style={({ pressed }) => [styles.link, pressed && styles.pressed]}>
                          <Text style={styles.linkText}>{source.title}</Text>
                          <MaterialCommunityIcons name="open-in-new" size={12} color="#94a3b8" />
                        </Pressable>
                      ))}
                    </View>
                  </Section>
                )}
                <View style={styles.foot}>
                  <Pressable onPress={() => load(true)} hitSlop={8} accessibilityLabel="Refresh song info"
                    style={({ pressed }) => [styles.refresh, pressed && styles.pressed]}>
                    <MaterialCommunityIcons name="refresh" size={15} color={ACCENT} />
                    <Text style={styles.footAct}>Refresh</Text>
                  </Pressable>
                </View>
              </>
            )}
          </ScrollView>
        </SafeAreaView>
        {!!toast && <View style={styles.toast} pointerEvents="none"><Text style={styles.toastText}>{toast}</Text></View>}
      </View>
    </Modal>
  );
}

function Section({ title, text, children }: { title: string; text?: string; children?: React.ReactNode }) {
  if (!text && !children) return null;
  return (
    <View style={styles.section}>
      <Text style={styles.sh}>{title.toUpperCase()}</Text>
      {!!text && <Text style={styles.p}>{text}</Text>}
      {children}
    </View>
  );
}

/** Ask Freeda about what's playing; she can queue songs or switch stations. */
export function AskBar({ gateway, kind, item, station, placeholder, onResult }: {
  gateway: GatewayClient | null; kind: 'music' | 'radio'; item?: MediaHit | null; station?: string;
  placeholder: string; onResult: (r: MediaAnswer) => void;
}) {
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<{ text: string; done: string[]; error?: boolean } | null>(null);

  const ask = async () => {
    const question = q.trim();
    if (!gateway || !question || busy) return;
    setBusy(true); setOut(null);
    try {
      const r = await gateway.mediaAsk(question, kind, item, station);
      setOut({ text: r.answer || 'Done.', done: r.done || [] });
      setQ('');
      onResult(r);
    } catch (e: any) {
      setOut({ text: e?.message || String(e), done: [], error: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={styles.ask}>
      <View style={styles.askBox}>
        <MaterialCommunityIcons name="creation" size={17} color={SPARK} />
        <TextInput style={styles.askInput} value={q} onChangeText={setQ} placeholder={placeholder}
          placeholderTextColor="#64748b" returnKeyType="send" onSubmitEditing={() => void ask()} editable={!busy} />
        {busy ? <ActivityIndicator size="small" color={SPARK} /> : !!q.trim() && (
          <Pressable onPress={() => void ask()} hitSlop={10} accessibilityLabel="Ask Freeda">
            <MaterialCommunityIcons name="arrow-up-circle" size={24} color={SPARK} />
          </Pressable>
        )}
      </View>
      {out && (
        <View style={styles.answer}>
          <Text style={[styles.answerText, out.error && styles.err]}>{out.text}</Text>
          {out.done.map((d, k) => <Text key={k} style={styles.done}>{d}</Text>)}
          <Pressable onPress={() => setOut(null)} hitSlop={10} style={styles.answerX} accessibilityLabel="Dismiss answer">
            <MaterialCommunityIcons name="close" size={14} color="#94a3b8" />
          </Pressable>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#0b1020' },
  backdrop: { ...StyleSheet.absoluteFill, opacity: 0.45 },
  shade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(8, 12, 28, 0.72)' },
  flex: { flex: 1 },
  head: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 20, paddingTop: 18, paddingBottom: 8 },
  headText: { flex: 1, color: '#e2e8f0', fontSize: 15, fontWeight: '600' },
  close: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(148,163,184,0.16)' },
  body: { paddingHorizontal: 22, paddingBottom: 48 },
  top: { flexDirection: 'row', gap: 16, alignItems: 'center', marginTop: 10 },
  art: { width: 92, height: 92, borderRadius: 14, backgroundColor: 'rgba(30,41,59,0.8)' },
  artEmpty: { alignItems: 'center', justifyContent: 'center' },
  title: { color: '#f8fafc', fontSize: 21, fontWeight: '700', lineHeight: 26 },
  artist: { color: '#a5b4fc', fontSize: 15, marginTop: 4 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 7, marginTop: 16 },
  chip: {
    color: '#dbeafe', fontSize: 12, paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, overflow: 'hidden',
    borderWidth: 1, borderColor: 'rgba(143,155,232,0.45)', backgroundColor: 'rgba(143,155,232,0.12)',
  },
  warn: { color: '#fcd34d', fontSize: 12.5, marginTop: 12 },
  loading: { alignItems: 'center', paddingVertical: 48, gap: 10 },
  loadText: { color: '#e2e8f0', fontSize: 15 },
  loadHint: { color: '#64748b', fontSize: 12.5, textAlign: 'center', lineHeight: 18, paddingHorizontal: 12 },
  err: { color: '#fca5a5', fontSize: 13.5, textAlign: 'center' },
  retry: { paddingHorizontal: 16, paddingVertical: 8, borderRadius: 10, backgroundColor: 'rgba(143,155,232,0.2)' },
  retryText: { color: '#e2e8f0', fontWeight: '600' },
  section: { marginTop: 22 },
  sh: { color: '#64748b', fontSize: 11, fontWeight: '700', letterSpacing: 1.2, marginBottom: 7 },
  p: { color: '#e2e8f0', fontSize: 15, lineHeight: 22 },
  kv: { flexDirection: 'row', gap: 14, paddingVertical: 4 },
  k: { color: '#94a3b8', fontSize: 14, width: 84 },
  v: { color: '#f1f5f9', fontSize: 14, flex: 1, lineHeight: 20 },
  fact: { flexDirection: 'row', gap: 8, marginVertical: 3 },
  bullet: { color: ACCENT, fontSize: 15, lineHeight: 22 },
  sim: {
    flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10, paddingHorizontal: 12, marginVertical: 4,
    borderRadius: 12, borderWidth: 1, borderColor: 'rgba(148,163,184,0.2)', backgroundColor: 'rgba(15,23,42,0.5)',
  },
  simRow: {
    flexDirection: 'row', alignItems: 'center', gap: 8, padding: 8, borderRadius: 10,
    borderWidth: 1, borderColor: 'rgba(148,163,184,0.16)', marginBottom: 6,
  },
  simInfo: { flex: 1, minWidth: 0 },
  simAction: {
    width: 34, height: 34, borderRadius: 9, alignItems: 'center', justifyContent: 'center',
    backgroundColor: 'rgba(143,155,232,0.1)',
  },
  pressed: { opacity: 0.6 },
  gchip: {
    flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, paddingVertical: 5, borderRadius: 14,
    backgroundColor: 'rgba(129,140,248,0.16)', borderWidth: StyleSheet.hairlineWidth, borderColor: 'rgba(165,180,252,0.45)',
  },
  gchipOn: { backgroundColor: '#a5b4fc', borderColor: '#a5b4fc' },
  gchipText: { color: '#c7d2fe', fontSize: 12.5, fontWeight: '600' },
  gchipTextOn: { color: '#0f172a' },
  gbox: {
    marginTop: 14, padding: 12, borderRadius: 16, backgroundColor: 'rgba(15,23,42,0.55)',
    borderWidth: StyleSheet.hairlineWidth, borderColor: 'rgba(165,180,252,0.3)',
  },
  ghead: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 4 },
  gplay: { flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 10, height: 26, borderRadius: 13, backgroundColor: '#a5b4fc' },
  gplayText: { color: '#0f172a', fontSize: 12, fontWeight: '700' },
  gthumb: { width: 38, height: 38, borderRadius: 8 },
  gspin: { marginVertical: 12 },
  simTitle: { color: '#f1f5f9', fontSize: 14.5 },
  simArtist: { color: '#94a3b8', fontSize: 12.5, marginTop: 2 },
  foot: { alignItems: 'center', marginTop: 28 },
  refresh: {
    flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 18, height: 36, borderRadius: 18,
    borderWidth: 1, borderColor: 'rgba(143,155,232,0.55)', backgroundColor: 'rgba(143,155,232,0.08)',
  },
  footAct: { color: ACCENT, fontSize: 13.5, fontWeight: '600' },
  flink: { color: '#c7d2fe', textDecorationLine: 'underline', textDecorationColor: 'rgba(165,180,252,0.5)' },
  flinkOn: { color: '#fff', textDecorationColor: '#fff' },
  chipsNext: { marginTop: 8 },
  wchip: {
    flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 10, paddingVertical: 5, borderRadius: 14,
    borderWidth: 1, borderColor: 'rgba(165,180,252,0.5)', backgroundColor: 'rgba(99,102,241,0.16)',
  },
  wchipOff: { borderStyle: 'dashed', borderColor: 'rgba(148,163,184,0.35)', backgroundColor: 'transparent' },
  role: { color: '#94a3b8', fontSize: 10.5, fontWeight: '600' },
  count: { color: '#a5b4fc', fontSize: 10.5, fontWeight: '700' },
  offText: { color: '#94a3b8' },
  albumName: { color: '#f1f5f9', fontSize: 15, fontWeight: '700' },
  albumMeta: { color: '#94a3b8', fontSize: 12.5, marginTop: 3, marginBottom: 6 },
  ychip: {
    flexDirection: 'row', alignItems: 'center', paddingHorizontal: 10, paddingVertical: 5, borderRadius: 14,
    borderWidth: 1, borderColor: 'rgba(143,155,232,0.45)', backgroundColor: 'rgba(143,155,232,0.12)',
  },
  links: { flexDirection: 'row', flexWrap: 'wrap', gap: 7, marginBottom: 7 },
  link: {
    flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 11, height: 32, borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth, borderColor: 'rgba(148,163,184,0.4)', backgroundColor: 'rgba(15,23,42,0.5)',
  },
  linkText: { color: '#e2e8f0', fontSize: 12.5 },
  toast: {
    position: 'absolute', bottom: 40, alignSelf: 'center', paddingHorizontal: 16, paddingVertical: 9, borderRadius: 999,
    backgroundColor: 'rgba(15,23,42,0.96)', borderWidth: 1, borderColor: 'rgba(143,155,232,0.4)',
  },
  toastText: { color: '#e2e8f0', fontSize: 13 },
  ask: { alignSelf: 'stretch', marginTop: 22 },
  askBox: {
    flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14, height: 46, borderRadius: 23,
    borderWidth: 1, borderColor: 'rgba(184,166,255,0.45)', backgroundColor: 'rgba(15,23,42,0.6)',
  },
  askInput: { flex: 1, color: '#f1f5f9', fontSize: 15, paddingVertical: 0 },
  answer: {
    marginTop: 10, padding: 14, paddingRight: 30, borderRadius: 16,
    backgroundColor: 'rgba(139,107,255,0.14)', borderWidth: 1, borderColor: 'rgba(184,166,255,0.35)',
  },
  answerText: { color: '#f1f5f9', fontSize: 14.5, lineHeight: 21 },
  done: { color: ACCENT, fontSize: 13, marginTop: 6 },
  answerX: { position: 'absolute', top: 10, right: 10 },
});
