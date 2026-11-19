import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator, Alert, FlatList, Image, Modal, Pressable, ScrollView, StyleSheet, Text, TextInput, View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { AskBar, SongInfoSheet } from './SongInfo';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { groupMatches, smallThumb, type GatewayClient, type GroupKind, type MediaAnswer, type MediaHit, type MediaItem, type MediaKind, type MediaStation, type MediaTags, type SharedQueue } from '../lib/gateway';

const TABS: { id: MediaKind; label: string; hint: string }[] = [
  { id: 'music', label: 'Music', hint: 'Search songs, artists or paste a link' },
  { id: 'radio', label: 'Radio', hint: '' },
  { id: 'video', label: 'Video', hint: 'Search videos or paste a link' },
  { id: 'movie', label: 'Movies', hint: 'Movie or series title' },
];

type Props = {
  gateway: GatewayClient | null;
  visible: boolean;
  onClose: () => void;
  /** Open directly on Music or Video from the app shortcuts. */
  initialTab?: MediaKind;
  onPlay: (item: MediaItem) => void;
  /** Play a list (the shared queue, a playlist) from a song. */
  onPlayQueue: (hits: MediaHit[], start: number, from?: string | null) => void;
  onPlayVideoQueue: (hits: MediaHit[], start: number, from?: string | null) => void;
  /** A picked search result joins the shared queue and plays, as on the desktop player. */
  onPlayAdding: (hit: MediaHit) => void;
  /** The queue every Freeda device shares; null until it has loaded. */
  shared: SharedQueue | null;
  /** Re-reads the shared queue; called on open and every few seconds while Music is showing. */
  onOpen: () => void;
  /** The song the phone is playing, so the list can mark it and scroll to it. */
  playing: string | null;
  /** Shared-queue edits; every Freeda device sees them. */
  onQueueAdd: (hits: MediaHit[]) => Promise<void>;
  onQueueRemove: (target: string) => Promise<void>;
  onQueueClear: () => Promise<void>;
  /** Carries out what Freeda did after an "ask" (play a song, switch station, re-sync). */
  onAsk: (r: MediaAnswer) => void;
  /** The radio station playing on this phone, for radio questions. */
  station?: string;
};

/** A song's menu: where it was opened from decides what it offers. */
type Menu = { hit: MediaHit; from: 'shared' | 'video-queue' | 'search' | { playlist: string } };

const PAGE = 40;
const ROW = 64;
const REFRESH_MS = 5000;
const ACCENT = '#8f9be8';

export const clock = (s?: number) => {
  if (!s || s <= 0) return '';
  const t = Math.round(s);
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = String(t % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
};

export function MediaPanel({
  gateway, visible, onClose, initialTab = 'music', onPlay, onPlayQueue, onPlayVideoQueue, onPlayAdding, shared, onOpen, playing, onQueueAdd, onQueueRemove, onQueueClear, onAsk, station,
}: Props) {
  const [tab, setTab] = useState<MediaKind>(initialTab);
  const [stations, setStations] = useState<MediaStation[]>([]);
  const [query, setQuery] = useState('');
  const [hits, setHits] = useState<MediaHit[]>([]);
  const [lists, setLists] = useState<{ name: string; count: number }[]>([]);
  const [videoQueue, setVideoQueue] = useState<{ items: MediaHit[]; index: number }>({ items: [], index: -1 });
  const [saved, setSaved] = useState<{ title: string; items: MediaHit[] } | null>(null);
  const [added, setAdded] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [menu, setMenu] = useState<Menu | null>(null);
  /** Choosing a playlist for ``menu.hit``; ``naming`` is the new-playlist name being typed. */
  const [picking, setPicking] = useState(false);
  const [naming, setNaming] = useState<string | null>(null);
  const [toast, setToast] = useState('');
  const [infoFor, setInfoFor] = useState<MediaHit | null>(null);
  const [tagData, setTagData] = useState<MediaTags | null>(null);
  /** Genre the list is narrowed to; '' shows everything. */
  const [tagOn, setTagOn] = useState('');
  /** Which group ``tagOn`` belongs to, and which group kind the chip row lists. */
  const [onKind, setOnKind] = useState<GroupKind>('genre');
  const [kind, setKind] = useState<GroupKind>('genre');
  const pickTag = (k: GroupKind, t: string) => {
    if (t === tagOn && k === onKind) { setTagOn(''); return; }
    setTagOn(t); setOnKind(k);
  };

  useEffect(() => {
    if (!visible || !gateway || tab !== 'radio' || stations.length) return;
    gateway.mediaRadio().then((r) => setStations(r.stations)).catch((e) => setError(e?.message || String(e)));
  }, [visible, gateway, tab, stations.length]);

  useEffect(() => { if (visible) onOpen(); }, [visible]); // eslint-disable-line react-hooks/exhaustive-deps

  // Songs added on any device show up here without reopening.
  useEffect(() => {
    if (!visible || tab !== 'music') return;
    const t = setInterval(onOpen, REFRESH_MS);
    return () => clearInterval(t);
  }, [visible, tab]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!visible || !gateway || tab !== 'video') return;
    const refresh = () => gateway.videoQueue().then(setVideoQueue).catch(() => {});
    const t = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(t);
  }, [visible, gateway, tab]);

  // Genre tags come from song notes the backend keeps writing, so re-read them with the queue.
  const loadTags = () => { gateway?.mediaTags().then(setTagData).catch(() => {}); };
  useEffect(() => {
    if (!visible || !gateway || tab !== 'music') return;
    gateway.mediaTags().then(setTagData).catch(() => {});
    const t = setInterval(() => gateway.mediaTags().then(setTagData).catch(() => {}), REFRESH_MS * 3);
    return () => clearInterval(t);
  }, [visible, gateway, tab]);

  const loadLists = () => {
    if (!gateway) return;
    (tab === 'video' ? gateway.videoLibrary() : gateway.mediaLibrary()).then((r) => setLists(r.playlists)).catch(() => {});
  };
  useEffect(() => {
    if (!visible || !gateway || tab !== 'music') return;
    gateway.mediaLibrary().then((r) => setLists(r.playlists)).catch(() => {});
  }, [visible, gateway, tab]);

  useEffect(() => {
    if (!visible || !gateway || tab !== 'video') return;
    gateway.videoQueue().then(setVideoQueue).catch((e) => setError(e?.message || String(e)));
    gateway.videoLibrary().then((r) => setLists(r.playlists)).catch(() => {});
  }, [visible, gateway, tab]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(''), 2200);
    return () => clearTimeout(t);
  }, [toast]);

  const closeMenu = () => { setMenu(null); setPicking(false); setNaming(null); };

  /** Run an edit, then re-read everything it could have changed. */
  const act = async (done: string, run: () => Promise<unknown>) => {
    closeMenu();
    try {
      await run();
      setToast(done);
      loadLists(); onOpen(); loadTags();
    } catch (e: any) {
      setError(e?.message || String(e));
    }
  };

  const saveTo = (name: string, hit: MediaHit) => act(`Added to ${name}`, () => tab === 'video'
    ? gateway!.videoPlaylistAdd(name, hit) : gateway!.mediaPlaylistAdd(name, hit));

  const removeFrom = (name: string, hit: MediaHit) => act(`Removed from ${name}`, async () => {
    const items = tab === 'video' ? await gateway!.videoPlaylistRemove(name, hit.target)
      : await gateway!.mediaPlaylistRemove(name, hit.target);
    setSaved((s) => (s && s.title === name ? { ...s, items } : s));
  });

  const createList = (raw: string, hit?: MediaHit) => {
    const name = raw.trim();
    if (!name || !gateway) return;
    void act(hit ? `Added to ${name}` : `Created ${name}`, async () => {
      setLists(tab === 'video' ? await gateway.videoPlaylistCreate(name) : await gateway.mediaPlaylistCreate(name));
      if (hit) {
        if (tab === 'video') await gateway.videoPlaylistAdd(name, hit);
        else await gateway.mediaPlaylistAdd(name, hit);
      }
    });
  };

  const confirmClear = () => Alert.alert('Clear the queue?', tab === 'video' ? 'This clears your saved video queue.' : 'It empties on every Freeda device.', [
    { text: 'Cancel', style: 'cancel' },
    { text: 'Clear', style: 'destructive', onPress: () => void act('Queue cleared', async () => {
      if (tab === 'video') setVideoQueue(await gateway!.videoQueueClear()); else await onQueueClear();
    }) },
  ]);

  const confirmDelete = (name: string) => Alert.alert(`Delete ${name}?`, `The ${tab === 'video' ? 'videos' : 'songs'} stay in your queue and other playlists.`, [
    { text: 'Cancel', style: 'cancel' },
    { text: 'Delete', style: 'destructive', onPress: () => void act(`Deleted ${name}`, async () => {
      setLists(tab === 'video' ? await gateway!.videoPlaylistDelete(name) : await gateway!.mediaPlaylistDelete(name));
      setSaved(null);
    }) },
  ]);

  const openList = async (name: string) => {
    if (!gateway || busy) return;
    setBusy(`list:${name}`); setError('');
    try {
      const items = tab === 'video' ? await gateway.videoPlaylist(name) : await gateway.mediaPlaylist(name);
      setSaved({ title: name, items }); setQuery(''); setHits([]);
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const pick = (kind: MediaKind) => { setTab(kind); setHits([]); setSaved(null); setQuery(''); setError(''); setTagOn(''); };

  const search = async () => {
    if (!gateway || !query.trim() || busy) return;
    setBusy('search'); setError(''); setSaved(null);
    try {
      const found = await gateway.mediaSearch(tab, query.trim());
      setHits(found);
      if (!found.length) setError(`Nothing found for “${query.trim()}”.`);
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const changeQuery = (q: string) => {
    setQuery(q);
    if (!q && !saved) { setHits([]); setError(''); }
  };

  const play = async (key: string, target: string) => {
    if (!gateway || busy) return;
    setBusy(key); setError('');
    try {
      onPlay(await gateway.mediaPlay(tab, target));
      onClose();
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const playHit = (index: number) => {
    if (tab === 'music') { onPlayAdding(hits[index]); setHits([]); setQuery(''); onClose(); return; }
    if (tab === 'video') {
      const hit = hits[index];
      const items = [...videoQueue.items];
      let at = items.findIndex((h) => h.target === hit.target);
      if (at < 0) { items.push(hit); at = items.length - 1; }
      void gateway?.videoQueueSet(items, at).then((q) => {
        setVideoQueue(q); onPlayVideoQueue(q.items, q.index, 'video'); onClose();
      }).catch((e) => setError(e?.message || String(e)));
      return;
    }
    void play(hits[index].target, hits[index].target);
  };

  const addHit = (hit: MediaHit) => {
    if (!gateway || added.has(hit.target)) return;
    setAdded((s) => new Set(s).add(hit.target));
    (tab === 'video' ? gateway.videoQueueAdd([hit]).then((q) => setVideoQueue(q)) : gateway.mediaQueueAdd([hit]).then(onOpen)).catch((e) => {
      setAdded((s) => { const n = new Set(s); n.delete(hit.target); return n; });
      setError(e?.message || String(e));
    });
  };

  const needle = saved ? query.trim().toLowerCase() : '';
  const showList = (tab === 'music' || tab === 'video') && !hits.length && busy !== 'search' && (!!saved || !!(tab === 'video' ? videoQueue.items.length : shared?.items.length));
  const sharedItems = shared?.items;
  const listItems = useMemo(() => (saved ? saved.items : tab === 'video' ? videoQueue.items : sharedItems ?? []), [saved, sharedItems, tab, videoQueue.items]);
  const songsBy = tagData?.songsBy;
  const groupsOf = (h: MediaHit, k: GroupKind) => songsBy?.[h.target]?.[k] ?? [];
  const tagsOf = (h: MediaHit) => groupsOf(h, 'genre');
  const kinds = tagData?.kinds ?? [];
  const listKind = kinds.some((k) => k.kind === kind) ? kind : 'genre';
  // Only groups with songs in the list being shown, counted in that list.
  const groupChips = useMemo(() => (tagData?.groups?.[listKind] ?? [])
    .map(({ tag }) => ({ tag, count: listItems.filter((h) => groupMatches(listKind, tag, songsBy?.[h.target]?.[listKind])).length }))
    .filter((g) => g.count > 0), [tagData, listItems, songsBy, listKind]);
  const tagShown = tagOn && (tagData?.groups?.[onKind] ?? []).some((g) => g.tag === tagOn) ? tagOn : '';
  const chipList = tagShown && (onKind !== listKind || !groupChips.some((g) => g.tag === tagShown))
    ? [{ tag: tagShown, count: 0, kind: onKind }, ...groupChips.map((g) => ({ ...g, kind: listKind }))]
    : groupChips.map((g) => ({ ...g, kind: listKind }));
  const rows = listItems.map((h, i) => ({ h, i }))
    .filter(({ h }) => !tagShown || groupMatches(onKind, tagShown, groupsOf(h, onKind)))
    .filter(({ h }) => !needle || `${h.title} ${h.subtitle} ${Object.values(songsBy?.[h.target] ?? {}).flat().join(' ')}`
      .toLowerCase().includes(needle));
  const filtering = !!needle || !!tagShown;
  const phoneAt = playing ? listItems.findIndex((h) => h.target === playing) : -1;
  const activeAt = phoneAt >= 0 ? phoneAt : (!saved && shared ? shared.index : -1);
  /** With a filter on, play just the matching songs, like the desktop "Play <genre>". */
  const playFrom = (start: number) => {
    if (tab === 'video') {
      onPlayVideoQueue(saved ? listItems : rows.map((r) => r.h), filtering ? Math.max(0, rows.findIndex((r) => r.i === start)) : start,
        saved ? `video-playlist:${saved.title}` : 'video');
    } else if (filtering) {
      onPlayQueue(rows.map((r) => r.h), Math.max(0, rows.findIndex((r) => r.i === start)), tagShown ? `${onKind}:${tagShown}` : null);
    } else {
      onPlayQueue(listItems, start);
    }
    onClose();
  };
  const playAllFrom = () => playFrom(filtering ? rows[0]?.i ?? 0 : 0);
  const total = listItems.reduce((n, h) => n + (h.duration || 0), 0);

  const hint = saved ? `Filter ${saved.title}` : TABS.find((t) => t.id === tab)!.hint;

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.scrim}>
        <Pressable style={styles.dismiss} onPress={onClose} accessibilityLabel="Close media" />
        <View style={styles.sheet}>
          <SafeAreaView edges={['bottom']} style={styles.inner}>
            <View style={styles.grabber} />
            <View style={styles.head}>
              <Text style={styles.title}>Media</Text>
              <Pressable onPress={onClose} hitSlop={12} style={styles.closeBtn} accessibilityLabel="Close">
                <MaterialCommunityIcons name="close" size={18} color="#cbd5e1" />
              </Pressable>
            </View>

            <View style={styles.segment}>
              {TABS.map((t) => (
                <Pressable key={t.id} onPress={() => pick(t.id)} style={[styles.segBtn, tab === t.id && styles.segOn]}>
                  <Text style={[styles.segText, tab === t.id && styles.segTextOn]}>{t.label}</Text>
                </Pressable>
              ))}
            </View>

            {tab !== 'radio' && (
              <View style={styles.searchBox}>
                <MaterialCommunityIcons name={saved ? 'filter-variant' : 'magnify'} size={18} color="#64748b" />
                <TextInput
                  style={styles.input} value={query} onChangeText={changeQuery}
                  onSubmitEditing={() => { if (!saved) void search(); }}
                  placeholder={hint} placeholderTextColor="#64748b" returnKeyType={saved ? 'done' : 'search'}
                  autoCapitalize="none" autoCorrect={false} clearButtonMode="never"
                />
                {busy === 'search' ? <ActivityIndicator color={ACCENT} size="small" />
                  : !!query && (
                    <Pressable onPress={() => changeQuery('')} hitSlop={10} accessibilityLabel="Clear">
                      <MaterialCommunityIcons name="close-circle" size={16} color="#64748b" />
                    </Pressable>
                  )}
              </View>
            )}

            {!!error && <Text style={styles.error} numberOfLines={3}>{error}</Text>}

            {(tab === 'music' || tab === 'video') && !saved && !hits.length && lists.length > 0 && (
              <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.chips}
                contentContainerStyle={styles.chipsRow}>
                {lists.map((l) => (
                  <Pressable key={l.name} onPress={() => void openList(l.name)}
                    style={({ pressed }) => [styles.chip, pressed && styles.pressed]}>
                    <MaterialCommunityIcons name={l.name === 'Liked' ? 'heart' : 'playlist-music'} size={14}
                      color={l.name === 'Liked' ? '#f472b6' : ACCENT} />
                    <Text style={styles.chipText}>{l.name}</Text>
                    {busy === `list:${l.name}` ? <ActivityIndicator size="small" color={ACCENT} />
                      : <Text style={styles.chipCount}>{l.count}</Text>}
                  </Pressable>
                ))}
                <Pressable onPress={() => setNaming('')} style={({ pressed }) => [styles.chip, styles.chipNew, pressed && styles.pressed]}
                  accessibilityLabel={tab === 'video' ? 'New video playlist' : 'New playlist'}>
                  <MaterialCommunityIcons name="plus" size={14} color={ACCENT} />
                  <Text style={styles.chipText}>New</Text>
                </Pressable>
              </ScrollView>
            )}

            {showList ? (
              <>
                <View style={styles.section}>
                  <Pressable style={styles.sectionLeft} disabled={!saved} hitSlop={8}
                    onPress={() => { setSaved(null); setQuery(''); }}>
                    {!!saved && <MaterialCommunityIcons name="chevron-left" size={22} color="#f8fafc" />}
                    <View>
                      <Text style={styles.sectionTitle}>{saved ? saved.title : 'Now Playing'}</Text>
                      <Text style={styles.sectionMeta}>
                        {filtering ? `${rows.length} of ${listItems.length} ${tab === 'video' ? 'videos' : 'songs'}${tagShown ? ` · ${tagShown}` : ''}`
                          : `${listItems.length} ${listItems.length === 1 ? (tab === 'video' ? 'video' : 'song') : (tab === 'video' ? 'videos' : 'songs')}${total ? ` · ${clock(total)}` : ''}`}
                      </Text>
                    </View>
                  </Pressable>
                  {(!saved || saved.title !== 'Liked') && (
                    <Pressable onPress={() => (saved ? confirmDelete(saved.title) : confirmClear())} hitSlop={8}
                      style={({ pressed }) => [styles.headBtn, pressed && styles.pressed]}
                      accessibilityLabel={saved ? `Delete ${saved.title}` : 'Clear queue'}>
                      <MaterialCommunityIcons name={saved ? 'trash-can-outline' : 'playlist-remove'} size={20} color="#94a3b8" />
                    </Pressable>
                  )}
                  <Pressable onPress={playAllFrom} disabled={!rows.length}
                    style={({ pressed }) => [styles.playAll, pressed && styles.pressed, !rows.length && styles.dim]}>
                    <MaterialCommunityIcons name="play" size={16} color="#0f172a" />
                    <Text style={styles.playAllText} numberOfLines={1}>{tagShown ? `Play ${tagShown}` : filtering ? 'Play these' : 'Play all'}</Text>
                  </Pressable>
                </View>
                {tab === 'music' && kinds.length > 1 && (
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.kinds}
                    contentContainerStyle={styles.kindsRow} keyboardShouldPersistTaps="handled">
                    <MaterialCommunityIcons name="shape-outline" size={14} color="#64748b" />
                    {kinds.map((k) => (
                      <Pressable key={k.kind} onPress={() => setKind(k.kind)} hitSlop={6}
                        accessibilityLabel={`Group by ${k.label}`}>
                        <Text style={[styles.kind, listKind === k.kind && styles.kindOn]}>{k.label}</Text>
                      </Pressable>
                    ))}
                  </ScrollView>
                )}
                {tab === 'music' && chipList.length > 0 && (
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.genres}
                    contentContainerStyle={styles.chipsRow} keyboardShouldPersistTaps="handled">
                    {chipList.map((g) => {
                      const on = g.tag === tagShown && g.kind === onKind;
                      return (
                        <Pressable key={`${g.kind}:${g.tag}`} onPress={() => pickTag(g.kind, g.tag)}
                          accessibilityLabel={on ? `Show all songs` : `Only ${g.tag}`}
                          style={({ pressed }) => [styles.genre, on && styles.genreOn, pressed && styles.pressed]}>
                          <Text style={[styles.genreText, on && styles.genreTextOn]}>{g.tag}</Text>
                          {on ? <MaterialCommunityIcons name="close" size={12} color="#0f172a" />
                            : <Text style={styles.chipCount}>{g.count}</Text>}
                        </Pressable>
                      );
                    })}
                  </ScrollView>
                )}
                <TrackList key={`${tab}:${saved ? `saved:${saved.title}` : 'queue'}`} rows={rows} active={tab === 'video' ? (!saved ? videoQueue.index : -1) : filtering ? -1 : activeAt}
                  playing={playing} onPlay={playFrom} tagsOf={tab === 'music' ? tagsOf : () => []}
                  onTag={(t) => pickTag('genre', t)}
                  empty={filtering ? 'No items match.' : `No ${tab === 'video' ? 'videos' : 'songs'} yet. Use ⋯ on any item to save it.`}
                  onMore={(hit) => setMenu({ hit, from: saved ? { playlist: saved.title } : tab === 'video' ? 'video-queue' : 'shared' })} />
              </>
            ) : (
              <ScrollView style={styles.list} keyboardShouldPersistTaps="handled" contentContainerStyle={styles.listPad}>
                {tab === 'radio' && (
                  <View style={styles.radioAsk}>
                    <AskBar gateway={gateway} kind="radio" station={station ?? ''} onResult={onAsk}
                      placeholder="Ask Freeda: “something mellow”, “what’s on?”" />
                  </View>
                )}
                {tab === 'radio' && stations.map((s) => (
                  <Pressable key={s.id} onPress={() => void play(s.id, s.id)}
                    style={({ pressed }) => [styles.track, pressed && styles.pressed]}>
                    <View style={[styles.trackThumb, styles.iconTile]}>
                      <MaterialCommunityIcons name="radio" size={20} color={ACCENT} />
                    </View>
                    <Text style={[styles.rowTitle, styles.flex]} numberOfLines={1}>{s.label}</Text>
                    {busy === s.id ? <ActivityIndicator color={ACCENT} />
                      : <MaterialCommunityIcons name="play-circle-outline" size={24} color="#64748b" />}
                  </Pressable>
                ))}
                {tab === 'radio' && !stations.length && !error && <ActivityIndicator color={ACCENT} style={styles.spin} />}
                {(tab === 'music' || tab === 'video') && !hits.length && !(tab === 'video' ? videoQueue.items.length : shared?.items.length) && busy !== 'search' && (
                  <Text style={styles.empty}>{tab === 'video' ? 'Search for videos to start your video queue.' : 'Search for a song to start the queue. It plays on every Freeda device.'}</Text>
                )}
                {tab !== 'radio' && hits.map((h, i) => (
                  <Pressable key={`${h.target}:${i}`} onPress={() => playHit(i)}
                    onLongPress={tab === 'music' || tab === 'video' ? () => setMenu({ hit: h, from: 'search' }) : undefined}
                    style={({ pressed }) => [styles.track, pressed && styles.pressed]}>
                    {h.thumb ? <Image source={{ uri: smallThumb(h.thumb) }} style={styles.trackThumb} />
                      : <View style={[styles.trackThumb, styles.iconTile]}><MaterialCommunityIcons name={tab === 'video' || tab === 'movie' ? 'video' : 'music-note'} size={18} color={ACCENT} /></View>}
                    <View style={styles.flex}>
                      <Text style={styles.rowTitle} numberOfLines={1}>{h.title}</Text>
                      {!!h.subtitle && <Text style={styles.rowSub} numberOfLines={1}>{h.subtitle}</Text>}
                    </View>
                    {busy === h.target ? <ActivityIndicator color={ACCENT} />
                      : tab === 'music' ? (
                        <View style={styles.rowActions}>
                          <Pressable onPress={() => addHit(h)} hitSlop={10} accessibilityLabel="Add to queue">
                            <MaterialCommunityIcons name={added.has(h.target) ? 'check-circle' : 'plus-circle-outline'}
                              size={24} color={added.has(h.target) ? '#34d399' : '#94a3b8'} />
                          </Pressable>
                          <Pressable onPress={() => setMenu({ hit: h, from: 'search' })} hitSlop={10} accessibilityLabel="More">
                            <MaterialCommunityIcons name="dots-horizontal" size={22} color="#64748b" />
                          </Pressable>
                        </View>
                      ) : tab === 'video' ? (
                        <View style={styles.rowActions}>
                          <Pressable onPress={() => addHit(h)} hitSlop={10} accessibilityLabel="Add to video queue">
                            <MaterialCommunityIcons name={added.has(h.target) ? 'check-circle' : 'plus-circle-outline'} size={24} color={added.has(h.target) ? '#34d399' : '#94a3b8'} />
                          </Pressable>
                          <Pressable onPress={() => setMenu({ hit: h, from: 'search' })} hitSlop={10} accessibilityLabel="Video actions">
                            <MaterialCommunityIcons name="dots-horizontal" size={22} color="#64748b" />
                          </Pressable>
                        </View>
                      ) : !!clock(h.duration) && <Text style={styles.dur}>{clock(h.duration)}</Text>}
                  </Pressable>
                ))}
              </ScrollView>
            )}
          </SafeAreaView>
          <SongInfoSheet gateway={gateway} hit={infoFor} onClose={() => setInfoFor(null)}
            onPlay={(hit) => { setInfoFor(null); onPlayAdding(hit); onClose(); }}
            onPlayAll={(hits, tag, k) => { setInfoFor(null); onPlayQueue(hits, 0, `${k}:${tag}`); onClose(); }} />
          {!!toast && <View style={styles.toast} pointerEvents="none"><Text style={styles.toastText}>{toast}</Text></View>}
          {(menu || naming !== null) && (
            <View style={styles.menuScrim}>
              <Pressable style={styles.dismiss} onPress={closeMenu} accessibilityLabel="Close menu" />
              <SafeAreaView edges={['bottom']} style={styles.menuCard}>
                {menu && (
                  <View style={styles.menuHead}>
                    {menu.hit.thumb ? <Image source={{ uri: smallThumb(menu.hit.thumb) }} style={styles.trackThumb} />
                      : <View style={[styles.trackThumb, styles.iconTile]}><MaterialCommunityIcons name={tab === 'video' ? 'video' : 'music-note'} size={18} color={ACCENT} /></View>}
                    <View style={styles.flex}>
                      <Text style={styles.rowTitle} numberOfLines={1}>{menu.hit.title}</Text>
                      {!!menu.hit.subtitle && <Text style={styles.rowSub} numberOfLines={1}>{menu.hit.subtitle}</Text>}
                    </View>
                  </View>
                )}
                {naming !== null ? (
                  <View style={styles.nameRow}>
                    <TextInput style={[styles.input, styles.nameInput]} value={naming} onChangeText={setNaming} autoFocus
                      placeholder="Playlist name" placeholderTextColor="#64748b" returnKeyType="done"
                      onSubmitEditing={() => createList(naming, menu?.hit)} />
                    <Pressable onPress={() => createList(naming, menu?.hit)} disabled={!naming.trim()}
                      style={[styles.playAll, !naming.trim() && styles.disabled]}>
                      <Text style={styles.playAllText}>{menu ? 'Create & add' : 'Create'}</Text>
                    </Pressable>
                  </View>
                ) : menu && picking ? (
                  <ScrollView style={styles.pickList} keyboardShouldPersistTaps="handled">
                    {lists.map((l) => (
                      <MenuItem key={l.name} icon={l.name === 'Liked' ? 'heart' : 'playlist-music'} tint={l.name === 'Liked' ? '#f472b6' : undefined}
                        label={l.name} onPress={() => void saveTo(l.name, menu.hit)} />
                    ))}
                    <MenuItem icon="playlist-plus" label="New playlist…" onPress={() => setNaming('')} />
                  </ScrollView>
                ) : menu && (
                  <>
                    {tab === 'music' && <MenuItem icon="information-outline" label="Song info" tint="#b8a6ff"
                      onPress={() => { setInfoFor(menu.hit); closeMenu(); }} />}
                    {menu.from !== 'shared' && menu.from !== 'video-queue' && (
                      <MenuItem icon="playlist-plus" label={tab === 'video' ? 'Add to video queue' : 'Add to queue'} onPress={() => void act(tab === 'video' ? 'Added to video queue' : 'Added to queue', async () => {
                        if (tab === 'video') setVideoQueue(await gateway!.videoQueueAdd([menu.hit])); else await onQueueAdd([menu.hit]);
                      })} />
                    )}
                    <MenuItem icon="playlist-music-outline" label={tab === 'video' ? 'Add to video playlist…' : 'Add to playlist…'} onPress={() => setPicking(true)} />
                    {(menu.from === 'shared' || menu.from === 'video-queue') && (
                      <MenuItem icon="playlist-remove" label={tab === 'video' ? 'Remove from video queue' : 'Remove from queue'} danger
                        onPress={() => void act('Removed from queue', async () => {
                          if (menu.from === 'video-queue') setVideoQueue(await gateway!.videoQueueRemove(menu.hit.target)); else await onQueueRemove(menu.hit.target);
                        })} />
                    )}
                    {typeof menu.from === 'object' && (
                      <MenuItem icon="minus-circle-outline" label={`Remove from ${menu.from.playlist}`} danger
                        onPress={() => void removeFrom((menu.from as { playlist: string }).playlist, menu.hit)} />
                    )}
                  </>
                )}
              </SafeAreaView>
            </View>
          )}
        </View>
      </View>
    </Modal>
  );
}

/** The music player's track list: grows a page at a time as you scroll, opens on the current song. */
function MenuItem({ icon, label, onPress, danger, tint }: {
  icon: any; label: string; onPress: () => void; danger?: boolean; tint?: string;
}) {
  return (
    <Pressable onPress={onPress} style={({ pressed }) => [styles.menuItem, pressed && styles.pressed]}>
      <MaterialCommunityIcons name={icon} size={22} color={danger ? '#f87171' : tint ?? '#cbd5e1'} />
      <Text style={[styles.menuText, danger && styles.menuDanger]}>{label}</Text>
    </Pressable>
  );
}

function TrackList({ rows, active, playing, onPlay, onMore, empty, tagsOf, onTag }: {
  rows: { h: MediaHit; i: number }[]; active: number; playing: string | null; onPlay: (i: number) => void;
  onMore: (hit: MediaHit) => void; empty: string; tagsOf: (h: MediaHit) => string[]; onTag: (tag: string) => void;
}) {
  const ref = useRef<FlatList<{ h: MediaHit; i: number }>>(null);
  const [limit, setLimit] = useState(PAGE);
  const scrolled = useRef(false);
  const at = active >= 0 ? rows.findIndex((r) => r.i === active) : -1;
  const shown = Math.max(limit, at + PAGE);

  useEffect(() => {
    if (scrolled.current || at < 0) return;
    scrolled.current = true;
    const t = setTimeout(() => ref.current?.scrollToIndex({ index: at, viewPosition: 0.35, animated: false }), 60);
    return () => clearTimeout(t);
  }, [at]);

  return (
    <FlatList
      ref={ref} style={styles.list} contentContainerStyle={styles.listPad} data={rows.slice(0, shown)}
      keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      keyExtractor={(r) => `${r.h.target}:${r.i}`}
      getItemLayout={(_, index) => ({ length: ROW, offset: ROW * index, index })}
      onEndReached={() => { if (shown < rows.length) setLimit(shown + PAGE); }} onEndReachedThreshold={0.6}
      initialNumToRender={14} windowSize={9}
      onScrollToIndexFailed={({ index }) => ref.current?.scrollToOffset({ offset: ROW * index, animated: false })}
      ListEmptyComponent={<Text style={styles.empty}>{empty}</Text>}
      ListFooterComponent={shown < rows.length ? <ActivityIndicator color={ACCENT} style={styles.spin} /> : undefined}
      renderItem={({ item: { h, i } }) => {
        const on = i === active || (!!playing && h.target === playing);
        return (
          <Pressable onPress={() => onPlay(i)} onLongPress={() => onMore(h)}
            style={({ pressed }) => [styles.track, on && styles.trackOn, pressed && styles.pressed]}>
            <Text style={[styles.num, on && styles.numOn]}>{i + 1}</Text>
            <View>
              {h.thumb ? <Image source={{ uri: smallThumb(h.thumb) }} style={styles.trackThumb} />
                : <View style={[styles.trackThumb, styles.iconTile]}><MaterialCommunityIcons name="music-note" size={18} color={ACCENT} /></View>}
              {on && (
                <View style={styles.nowBadge}>
                  <MaterialCommunityIcons name={playing === h.target ? 'equalizer' : 'play'} size={18} color="#fff" />
                </View>
              )}
            </View>
            <View style={styles.flex}>
              <Text style={[styles.rowTitle, on && styles.titleOn]} numberOfLines={1}>{h.title}</Text>
              <View style={styles.subRow}>
                {!!h.subtitle && <Text style={[styles.rowSub, styles.shrink]} numberOfLines={1}>{h.subtitle}</Text>}
                {tagsOf(h).slice(0, 1).map((t) => (
                  <Text key={t} style={styles.rowTag} numberOfLines={1} onPress={() => onTag(t)} suppressHighlighting>{t}</Text>
                ))}
              </View>
            </View>
            {!!clock(h.duration) && <Text style={styles.dur}>{clock(h.duration)}</Text>}
            <Pressable onPress={() => onMore(h)} hitSlop={10} accessibilityLabel={`More for ${h.title}`}>
              <MaterialCommunityIcons name="dots-horizontal" size={22} color="#64748b" />
            </Pressable>
          </Pressable>
        );
      }}
    />
  );
}

const HAIRLINE = 'rgba(143, 155, 232, 0.16)';

const styles = StyleSheet.create({
  radioAsk: { marginTop: -12, marginBottom: 8 },
  scrim: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(2, 6, 23, 0.6)' },
  dismiss: { flex: 1 },
  sheet: {
    height: '88%', borderTopLeftRadius: 28, borderTopRightRadius: 28, overflow: 'hidden',
    backgroundColor: '#0b1124', borderWidth: 1, borderBottomWidth: 0, borderColor: 'rgba(96, 165, 250, 0.28)',
  },
  inner: { flex: 1, paddingHorizontal: 18, paddingTop: 8 },
  grabber: { alignSelf: 'center', width: 38, height: 5, borderRadius: 3, backgroundColor: 'rgba(148,163,184,0.35)', marginBottom: 10 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  title: { color: '#f8fafc', fontSize: 24, fontWeight: '700', letterSpacing: 0.3 },
  closeBtn: { width: 32, height: 32, borderRadius: 16, backgroundColor: 'rgba(148,163,184,0.14)', alignItems: 'center', justifyContent: 'center' },
  segment: {
    flexDirection: 'row', marginTop: 14, padding: 3, borderRadius: 12, backgroundColor: 'rgba(148,163,184,0.1)',
  },
  segBtn: { flex: 1, paddingVertical: 7, borderRadius: 9, alignItems: 'center' },
  segOn: { backgroundColor: 'rgba(143,155,232,0.28)' },
  segText: { color: '#94a3b8', fontSize: 13, fontWeight: '500' },
  segTextOn: { color: '#f8fafc', fontWeight: '600' },
  searchBox: {
    flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 12, paddingHorizontal: 12, height: 42,
    borderRadius: 12, backgroundColor: 'rgba(148,163,184,0.1)',
  },
  input: { flex: 1, color: '#e2e8f0', fontSize: 15, paddingVertical: 0 },
  error: { color: '#f87171', fontSize: 12, marginTop: 8 },
  chips: { flexGrow: 0, marginTop: 12 },
  chipsRow: { gap: 8 },
  chip: {
    flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 12, height: 32, borderRadius: 16,
    backgroundColor: 'rgba(148,163,184,0.1)', borderWidth: StyleSheet.hairlineWidth, borderColor: HAIRLINE,
  },
  chipText: { color: '#e2e8f0', fontSize: 13, fontWeight: '500' },
  chipCount: { color: '#64748b', fontSize: 12 },
  section: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginTop: 16, marginBottom: 6 },
  sectionLeft: { flexDirection: 'row', alignItems: 'center', gap: 2, flex: 1 },
  sectionTitle: { color: '#f8fafc', fontSize: 18, fontWeight: '700' },
  sectionMeta: { color: '#64748b', fontSize: 12, marginTop: 1 },
  playAll: {
    flexDirection: 'row', alignItems: 'center', gap: 4, paddingHorizontal: 14, height: 34, borderRadius: 17,
    backgroundColor: '#dbeafe',
  },
  playAllText: { color: '#0f172a', fontSize: 13, fontWeight: '700' },
  list: { flex: 1 },
  listPad: { paddingBottom: 24 },
  spin: { marginVertical: 16 },
  empty: { color: '#64748b', fontSize: 13, textAlign: 'center', marginTop: 32, paddingHorizontal: 24, lineHeight: 19 },
  track: { height: ROW, flexDirection: 'row', alignItems: 'center', gap: 12, paddingHorizontal: 6, borderRadius: 12 },
  trackOn: { backgroundColor: 'rgba(143, 155, 232, 0.14)' },
  num: { color: '#475569', fontSize: 11, width: 26, textAlign: 'right', fontVariant: ['tabular-nums'] },
  numOn: { color: ACCENT },
  trackThumb: { width: 46, height: 46, borderRadius: 8, backgroundColor: 'rgba(30,41,59,0.8)' },
  iconTile: { alignItems: 'center', justifyContent: 'center' },
  nowBadge: {
    ...StyleSheet.absoluteFill, borderRadius: 8, backgroundColor: 'rgba(15,23,42,0.55)',
    alignItems: 'center', justifyContent: 'center',
  },
  flex: { flex: 1 },
  rowTitle: { color: '#e2e8f0', fontSize: 15, fontWeight: '400' },
  rowSub: { color: '#64748b', fontSize: 12.5 },
  subRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: 2 },
  shrink: { flexShrink: 1 },
  rowTag: {
    color: '#a5b4fc', fontSize: 10.5, fontWeight: '600', paddingHorizontal: 6, paddingVertical: 1, borderRadius: 6,
    backgroundColor: 'rgba(129,140,248,0.14)', overflow: 'hidden', maxWidth: 110,
  },
  genres: { flexGrow: 0, marginBottom: 6 },
  kinds: { flexGrow: 0, marginBottom: 6 },
  kindsRow: { gap: 14, alignItems: 'center', paddingRight: 8 },
  kind: { color: '#64748b', fontSize: 12.5, fontWeight: '600', paddingVertical: 2 },
  kindOn: { color: '#c7d2fe', textDecorationLine: 'underline' },
  genre: {
    flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 10, height: 26, borderRadius: 13,
    backgroundColor: 'rgba(129,140,248,0.1)', borderWidth: StyleSheet.hairlineWidth, borderColor: 'rgba(129,140,248,0.3)',
  },
  genreOn: { backgroundColor: '#a5b4fc', borderColor: '#a5b4fc' },
  genreText: { color: '#c7d2fe', fontSize: 12, fontWeight: '600' },
  genreTextOn: { color: '#0f172a' },
  dim: { opacity: 0.5 },
  titleOn: { color: '#c7d2fe', fontWeight: '600' },
  dur: { color: '#64748b', fontSize: 12, fontVariant: ['tabular-nums'] },
  pressed: { opacity: 0.55 },
  disabled: { opacity: 0.4 },
  rowActions: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  headBtn: { width: 34, height: 34, borderRadius: 17, alignItems: 'center', justifyContent: 'center', marginRight: 8 },
  chipNew: { borderStyle: 'dashed', borderColor: 'rgba(143,155,232,0.45)', borderWidth: 1 },
  menuScrim: { ...StyleSheet.absoluteFill, justifyContent: 'flex-end', backgroundColor: 'rgba(2, 6, 23, 0.55)' },
  menuCard: {
    backgroundColor: '#131b34', borderTopLeftRadius: 22, borderTopRightRadius: 22, paddingHorizontal: 18, paddingTop: 14,
    paddingBottom: 8, borderWidth: StyleSheet.hairlineWidth, borderColor: HAIRLINE,
  },
  menuHead: {
    flexDirection: 'row', alignItems: 'center', gap: 12, paddingBottom: 12, marginBottom: 4,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: HAIRLINE,
  },
  menuItem: { flexDirection: 'row', alignItems: 'center', gap: 14, height: 52, paddingHorizontal: 4 },
  menuText: { color: '#e2e8f0', fontSize: 16 },
  menuDanger: { color: '#f87171' },
  pickList: { maxHeight: 320 },
  nameRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 12 },
  nameInput: {
    height: 42, paddingHorizontal: 12, borderRadius: 12, backgroundColor: 'rgba(148,163,184,0.1)',
  },
  toast: {
    position: 'absolute', bottom: 40, alignSelf: 'center', paddingHorizontal: 16, paddingVertical: 10, borderRadius: 20,
    backgroundColor: 'rgba(219, 234, 254, 0.95)',
  },
  toastText: { color: '#0f172a', fontSize: 13, fontWeight: '600' },
});
