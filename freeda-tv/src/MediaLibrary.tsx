import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Image,
  Keyboard,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import {
  addMusicPlaylist,
  addMusicQueue,
  addVideoPlaylist,
  addVideoQueue,
  clearMusicQueue,
  clearVideoQueue,
  createMusicPlaylist,
  createVideoPlaylist,
  deleteMusicPlaylist,
  deleteVideoPlaylist,
  musicLibrary,
  musicPlaylist,
  musicQueue,
  removeMusicPlaylist,
  removeMusicQueue,
  removeVideoPlaylist,
  removeVideoQueue,
  searchMedia,
  setMusicQueue,
  setVideoQueue,
  videoLibrary,
  videoPlaylist,
  videoQueue,
  type MediaResult,
  type MediaQueueKind,
  type PlayerKind,
  type SharedVideoItem,
} from './mediaGateway';
import { PlayGlyph } from './PlayGlyph';

type Tab = 'search' | 'queue' | 'playlists';

type Props = {
  kind: PlayerKind;
  onPlay: (item: MediaResult) => void;
  onClose: () => void;
};

const BRAND = '#55bdff';

/** One browser for music, video and movies: search, the shared queue and
 *  playlists. Every list reads and writes the same store as the desktop app,
 *  the phone and Freeda's own tools. */
export function MediaLibrary({ kind, onPlay, onClose }: Props) {
  const musicMode = kind === 'music';
  const movieMode = kind === 'movie';
  const mediaKind: MediaQueueKind = movieMode ? 'movie' : 'video';
  const columns = musicMode ? 4 : 5;
  const title = musicMode ? 'Freeda Music' : movieMode ? 'Movies & Shows' : 'Freeda Video';

  const [tab, setTab] = useState<Tab>('search');
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<MediaResult[]>([]);
  const [resultsFor, setResultsFor] = useState('');
  const [queue, setQueue] = useState<SharedVideoItem[]>([]);
  const [queueIndex, setQueueIndex] = useState(-1);
  const [playlists, setPlaylists] = useState<{ name: string; count: number }[]>([]);
  const [openList, setOpenList] = useState<string | null>(null);
  const [listItems, setListItems] = useState<SharedVideoItem[]>([]);
  const [newList, setNewList] = useState('');
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [confirmDelete, setConfirmDelete] = useState('');
  const [confirmPlayAll, setConfirmPlayAll] = useState('');
  const noticeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const api = useMemo(() => musicMode ? {
    queue: () => musicQueue(),
    addQueue: (items: SharedVideoItem[]) => addMusicQueue(items),
    setQueue: (items: SharedVideoItem[], index: number) => setMusicQueue(items, index),
    removeQueue: (target: string) => removeMusicQueue(target),
    clearQueue: () => clearMusicQueue(),
    library: () => musicLibrary(),
    playlist: (name: string) => musicPlaylist(name),
    addPlaylist: (name: string, item: SharedVideoItem) => addMusicPlaylist(name, item),
    removePlaylist: (name: string, target: string) => removeMusicPlaylist(name, target),
    createPlaylist: (name: string) => createMusicPlaylist(name),
    deletePlaylist: (name: string) => deleteMusicPlaylist(name),
  } : {
    queue: () => videoQueue(mediaKind),
    addQueue: (items: SharedVideoItem[]) => addVideoQueue(items, mediaKind),
    setQueue: (items: SharedVideoItem[], index: number) => setVideoQueue(items, index, mediaKind),
    removeQueue: (target: string) => removeVideoQueue(target, mediaKind),
    clearQueue: () => clearVideoQueue(mediaKind),
    library: () => videoLibrary(mediaKind),
    playlist: (name: string) => videoPlaylist(name, mediaKind),
    addPlaylist: (name: string, item: SharedVideoItem) => addVideoPlaylist(name, item, mediaKind),
    removePlaylist: (name: string, target: string) => removeVideoPlaylist(name, target, mediaKind),
    createPlaylist: (name: string) => createVideoPlaylist(name, mediaKind),
    deletePlaylist: (name: string) => deleteVideoPlaylist(name, mediaKind),
  }, [musicMode, mediaKind]);

  const toast = useCallback((message: string) => {
    setNotice(message);
    if (noticeTimer.current) clearTimeout(noticeTimer.current);
    noticeTimer.current = setTimeout(() => setNotice(''), 2600);
  }, []);

  const applyQueue = useCallback((items: SharedVideoItem[], index: number) => {
    setQueue(items || []);
    setQueueIndex(typeof index === 'number' ? index : -1);
  }, []);

  const refreshQueue = useCallback(async () => {
    try {
      const q = await api.queue();
      applyQueue(q.items || [], q.index);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, applyQueue]);

  const refreshLibrary = useCallback(async () => {
    try {
      const library = await api.library();
      setPlaylists(library.playlists || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api]);

  useEffect(() => {
    let live = true;
    const pull = () => {
      void api.queue()
        .then((q) => { if (live) applyQueue(q.items || [], q.index); })
        .catch(() => {});
      void api.library()
        .then((library) => { if (live) setPlaylists(library.playlists || []); })
        .catch(() => {});
    };
    const first = setTimeout(pull, 0);
    const timer = setInterval(pull, 8000);
    return () => {
      live = false;
      clearTimeout(first);
      clearInterval(timer);
      if (noticeTimer.current) clearTimeout(noticeTimer.current);
    };
  }, [api, applyQueue]);

  const search = useCallback(async () => {
    const text = query.trim();
    if (!text) {
      setError(musicMode ? 'Enter a song, artist or link.' : 'Enter a title or paste a video link.');
      return;
    }
    Keyboard.dismiss();
    setBusy('search');
    setError('');
    try {
      const items = /^https?:\/\//i.test(text)
        ? [{ title: text.replace(/^https?:\/\//i, '').slice(0, 48), subtitle: 'Link', target: text }]
        : await searchMedia(kind, text);
      setResults(items);
      setResultsFor(text);
    } catch (e) {
      setResults([]);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('');
    }
  }, [kind, musicMode, query]);

  const play = useCallback((item: MediaResult) => {
    setError('');
    onPlay(item);
  }, [onPlay]);

  const playAll = useCallback((items: SharedVideoItem[], label: string) => {
    if (!items.length) return;
    toast(`Playing ${label} · ${items.length} ${items.length === 1 ? 'item' : 'items'}`);
    onPlay(items[0]);
  }, [onPlay, toast]);

  /**
   * Replacing the shared queue with a playlist is a lot to lose to a stray
   * press, so ask once first; re-pressing PLAY ALL (now reading CONFIRM) goes
   * ahead. Playing a single row never touches the queue — only this and the
   * explicit QUEUE/QUEUE ALL actions edit it.
   */
  const playList = useCallback((label: string) => {
    if (!listItems.length) return;
    if (queue.length && confirmPlayAll !== label) {
      setConfirmPlayAll(label);
      toast(`${queue.length} tracks are queued · press PLAY ALL again to replace them with “${label}”`);
      return;
    }
    setConfirmPlayAll('');
    void api.setQueue(listItems, 0)
      .then((q) => applyQueue(q.items || [], q.index))
      .catch(() => {});
    toast(`Playing ${label} · ${listItems.length} ${listItems.length === 1 ? 'item' : 'items'}`);
    onPlay(listItems[0]);
  }, [api, applyQueue, confirmPlayAll, listItems, onPlay, queue.length, toast]);

  const addToQueue = useCallback(async (item: MediaResult) => {
    setError('');
    try {
      const before = queue.length;
      const q = await api.addQueue([{
        title: item.title,
        subtitle: item.subtitle,
        thumb: item.thumb,
        target: item.target,
      }]);
      applyQueue(q.items || [], q.index);
      toast(q.items.length > before
        ? `Added “${item.title}” to the shared queue`
        : `“${item.title}” is already in the shared queue`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, applyQueue, queue.length, toast]);

  const removeFromQueue = useCallback(async (item: SharedVideoItem) => {
    try {
      const q = await api.removeQueue(item.target);
      applyQueue(q.items || [], q.index);
      toast(`Removed “${item.title}” from the queue`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, applyQueue, toast]);

  const clearQueue = useCallback(async () => {
    try {
      const q = await api.clearQueue();
      applyQueue(q.items || [], q.index);
      toast('Queue cleared on every device');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, applyQueue, toast]);

  const openPlaylist = useCallback(async (name: string) => {
    setBusy(`open:${name}`);
    setError('');
    try {
      const result = await api.playlist(name);
      setListItems(result.items || []);
      setOpenList(name);
      setConfirmPlayAll('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('');
    }
  }, [api]);

  const removeFromPlaylist = useCallback(async (item: SharedVideoItem) => {
    if (!openList) return;
    try {
      await api.removePlaylist(openList, item.target);
      const result = await api.playlist(openList);
      setListItems(result.items || []);
      await refreshLibrary();
      toast(`Removed “${item.title}” from ${openList}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, openList, refreshLibrary, toast]);

  const createList = useCallback(async () => {
    const name = newList.trim();
    if (!name) return;
    setError('');
    try {
      const library = await api.createPlaylist(name);
      setPlaylists(library.playlists || []);
      setNewList('');
      await openPlaylist(name);
      toast(`Created playlist “${name}”`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, newList, openPlaylist, toast]);

  const queueAll = useCallback(async () => {
    if (!listItems.length) return;
    setError('');
    try {
      const q = await api.addQueue(listItems);
      applyQueue(q.items || [], q.index);
      toast(`Added ${listItems.length} ${listItems.length === 1 ? 'item' : 'items'} to the shared queue`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, applyQueue, listItems, toast]);

  const deleteList = useCallback(async (name: string) => {
    if (name === 'Liked') {
      setError('The Liked playlist cannot be deleted.');
      return;
    }
    if (confirmDelete !== name) {
      setConfirmDelete(name);
      toast(`Press DELETE again to remove “${name}”`);
      return;
    }
    setError('');
    try {
      const library = await api.deletePlaylist(name);
      setPlaylists(library.playlists || []);
      if (openList === name) setOpenList(null);
      setConfirmDelete('');
      setConfirmPlayAll('');
      toast(`Deleted playlist “${name}”`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [api, confirmDelete, openList, toast]);

  const renderResult = ({ item, index }: { item: MediaResult; index: number }) => (
    <View style={styles.card}>
      <Pressable
        focusable
        hasTVPreferredFocus={index === 0}
        accessibilityRole="button"
        accessibilityLabel={`Play ${item.title}${item.subtitle ? `, ${item.subtitle}` : ''}`}
        disabled={busy !== ''}
        onPress={() => play(item)}
        style={({ focused }) => [styles.cardMain, focused && styles.cardFocused]}
      >
        <View style={[styles.poster, musicMode && styles.albumArt]}>
          {item.thumb ? <Image source={{ uri: item.thumb }} style={styles.posterImage} resizeMode="cover" /> : (
            <View style={styles.posterFallback}>
              <Ionicons name={musicMode ? 'musical-notes-outline' : movieMode ? 'film-outline' : 'play-circle-outline'} size={40} color="#8fb6df" />
            </View>
          )}
          <View style={styles.posterPlay}><PlayGlyph size={18} color="#fff" /></View>
        </View>
        <Text numberOfLines={1} style={styles.cardTitle}>{item.title}</Text>
        {!!item.subtitle && <Text numberOfLines={1} style={styles.cardSubtitle}>{item.subtitle}</Text>}
      </Pressable>
      <Pressable focusable accessibilityRole="button" accessibilityLabel={`Add ${item.title} to the shared queue`}
        onPress={() => void addToQueue(item)} style={({ focused }) => [styles.queueAdd, focused && styles.queueAddFocused]}>
        <Ionicons name="add" size={16} color="#eaf4ff" /><Text style={styles.queueLabel}>QUEUE</Text>
      </Pressable>
    </View>
  );

  const listRow = (item: SharedVideoItem, at: number, active: boolean, onRemove: () => void) => (
    <View key={`${item.target}-${at}`} style={[styles.row, active && styles.rowActive]}>
      <Pressable focusable accessibilityRole="button" accessibilityLabel={`Play ${item.title}`}
        onPress={() => play(item)}
        style={({ focused }) => [styles.rowMain, focused && styles.rowFocused]}>
        <Text style={[styles.rowIndex, active && styles.rowIndexActive]}>{active ? <Ionicons name="play" size={12} color="#eaf4ff" /> : at + 1}</Text>
        {item.thumb ? <Image source={{ uri: item.thumb }} style={styles.rowThumb} /> : (
          <View style={[styles.rowThumb, styles.rowThumbEmpty]}>
            <Ionicons name={musicMode ? 'musical-note' : 'videocam'} size={14} color="#7d94b5" />
          </View>
        )}
        <View style={styles.rowText}>
          <Text style={styles.rowTitle} numberOfLines={1}>{item.title}</Text>
          {!!item.subtitle && <Text style={styles.rowSubtitle} numberOfLines={1}>{item.subtitle}</Text>}
        </View>
      </Pressable>
      <Pressable focusable accessibilityRole="button" accessibilityLabel={`Remove ${item.title}`}
        onPress={onRemove} style={({ focused }) => [styles.removeButton, focused && styles.removeFocused]}>
        <Ionicons name="close" size={14} color="#f0b9b9" />
      </Pressable>
    </View>
  );

  const tabButton = (key: Tab, label: string, count: number) => (
    <Pressable key={key} focusable hasTVPreferredFocus={tab === key} accessibilityRole="tab"
      accessibilityState={{ selected: tab === key }} accessibilityLabel={`${label}, ${count} items`}
      onPress={() => { setTab(key); setError(''); setConfirmDelete(''); setConfirmPlayAll(''); if (key !== 'playlists') setOpenList(null); }}
      style={({ focused }) => [styles.tab, tab === key && styles.tabActive, focused && styles.tabFocused]}>
      <Text style={[styles.tabLabel, tab === key && styles.tabLabelActive]}>{label}</Text>
      <View style={[styles.tabBadge, tab === key && styles.tabBadgeActive]}><Text style={styles.tabBadgeText}>{count}</Text></View>
    </Pressable>
  );

  const headerTitle = openList && tab === 'playlists' ? openList : tab === 'queue' ? 'Shared queue' : tab === 'playlists' ? 'Playlists' : 'Search';
  const headerHint = openList && tab === 'playlists'
    ? `${listItems.length} ${listItems.length === 1 ? 'item' : 'items'} · choose a track to play`
    : tab === 'queue'
      ? 'Shared with every Freeda device'
      : tab === 'playlists'
        ? 'Saved on every Freeda device'
        : musicMode ? 'Songs, artists or a link' : movieMode ? 'Films and series' : 'Videos or a link';

  return (
    <View style={styles.root}>
      <View style={styles.header}>
        <View style={styles.brandMark}><Ionicons name={musicMode ? 'musical-notes' : movieMode ? 'film' : 'play'} size={20} color={BRAND} /></View>
        <View style={styles.heading}>
          <Text style={styles.kicker}>FREEDA PLAYER</Text>
          <Text style={styles.title}>{title}</Text>
        </View>
        <Pressable focusable onPress={onClose} accessibilityRole="button" accessibilityLabel="Close player" style={({ focused }) => [styles.close, focused && styles.closeFocused]}>
          <Ionicons name="close" size={22} color="#e2ecfb" />
        </Pressable>
      </View>

      <View style={styles.tabs}>
        {tabButton('search', 'Search', results.length)}
        {tabButton('queue', 'Queue', queue.length)}
        {tabButton('playlists', 'Playlists', playlists.length)}
      </View>

      {tab === 'search' && (
        <View style={styles.searchRow}>
          <View style={styles.searchInputWrap}>
            <Ionicons name="search" size={20} color="#8ea6c9" />
            <TextInput
              value={query}
              onChangeText={setQuery}
              onSubmitEditing={() => void search()}
              placeholder={musicMode ? 'Search songs or paste a link...' : movieMode ? 'Search movies or shows...' : 'Search videos or paste a link...'}
              placeholderTextColor="#7186a8"
              returnKeyType="search"
              autoCapitalize="none"
              autoCorrect={false}
              style={styles.input}
              accessibilityLabel={musicMode ? 'Search songs' : movieMode ? 'Search movies and shows' : 'Search videos'}
            />
          </View>
          <Pressable focusable onPress={() => void search()} disabled={busy !== ''} accessibilityRole="button"
            accessibilityLabel="Search" style={({ focused }) => [styles.searchButton, focused && styles.searchFocused, busy !== '' && styles.dimmed]}>
            {busy === 'search' ? <ActivityIndicator color="#06101f" /> : <Text style={styles.searchLabel}>Search</Text>}
          </Pressable>
        </View>
      )}

      <View style={styles.contentHead}>
        <Text style={styles.contentTitle}>{headerTitle}</Text>
        <Text style={styles.contentHint} numberOfLines={1}>{headerHint}</Text>
      </View>

      {error ? (
        <View style={styles.messageBox}>
          <Ionicons name="alert-circle-outline" size={21} color="#fca5a5" />
          <Text style={styles.error}>{error}</Text>
        </View>
      ) : null}

      {tab === 'search' ? (
        results.length ? (
          <FlatList
            key={`${kind}-results-${resultsFor}`}
            data={results}
            renderItem={renderResult}
            keyExtractor={(item, index) => `${item.target}-${index}`}
            numColumns={columns}
            columnWrapperStyle={styles.gridRow}
            contentContainerStyle={styles.grid}
            showsVerticalScrollIndicator={false}
          />
        ) : (
          <View style={styles.empty}>
            {busy === 'search' ? <ActivityIndicator size="large" color={BRAND} /> : (
              <Ionicons name={musicMode ? 'musical-notes-outline' : movieMode ? 'film-outline' : 'albums-outline'} size={45} color="#456083" />
            )}
            <Text style={styles.emptyTitle}>{busy === 'search' ? 'Searching' : resultsFor ? 'No matches' : musicMode ? 'Find something to play' : movieMode ? 'Search films and series' : 'Play any video'}</Text>
            <Text style={styles.emptyHint}>
              {resultsFor ? `Nothing matched “${resultsFor}”. Try another title or paste a direct link.` : musicMode
                ? 'Search by song or artist, or paste a YouTube link. Results can play now or be added to the shared queue.'
                : 'Freeda finds the video, resolves a stream and opens the TV player. Results can also go to the shared queue.'}
            </Text>
          </View>
        )
      ) : tab === 'queue' ? (
        <View style={styles.fill}>
          <View style={styles.listActions}>
            <Pressable focusable accessibilityRole="button" accessibilityLabel="Play the shared queue"
              disabled={!queue.length} onPress={() => playAll(queue, 'the queue')}
              style={({ focused }) => [styles.actionButton, focused && styles.actionFocused, !queue.length && styles.dimmed]}>
              <Ionicons name="play" size={15} color="#eaf4ff" /><Text style={styles.actionLabel}>PLAY ALL</Text>
            </Pressable>
            <Pressable focusable accessibilityRole="button" accessibilityLabel="Refresh queue" onPress={() => void refreshQueue()}
              style={({ focused }) => [styles.actionButton, focused && styles.actionFocused]}>
              <Ionicons name="refresh" size={15} color="#eaf4ff" /><Text style={styles.actionLabel}>REFRESH</Text>
            </Pressable>
            <Pressable focusable accessibilityRole="button" accessibilityLabel="Clear queue" disabled={!queue.length} onPress={() => void clearQueue()}
              style={({ focused }) => [styles.actionButton, focused && styles.actionFocused, !queue.length && styles.dimmed]}>
              <Ionicons name="trash-outline" size={15} color="#f3c4cc" /><Text style={styles.actionLabel}>CLEAR</Text>
            </Pressable>
          </View>
          {queue.length ? (
            <FlatList
              key={`${kind}-queue`}
              data={queue}
              renderItem={({ item, index }) => listRow(item, index, index === queueIndex, () => void removeFromQueue(item))}
              keyExtractor={(item, index) => `${item.target}-${index}`}
              contentContainerStyle={styles.rows}
              showsVerticalScrollIndicator={false}
            />
          ) : (
            <View style={styles.empty}>
              <Ionicons name="list-outline" size={45} color="#456083" />
              <Text style={styles.emptyTitle}>The shared queue is empty</Text>
              <Text style={styles.emptyHint}>Add tracks from any device or search here, then choose QUEUE on a result.</Text>
            </View>
          )}
        </View>
      ) : openList ? (
        <View style={styles.fill}>
          <View style={styles.listActions}>
            <Pressable focusable accessibilityRole="button" accessibilityLabel="Back to playlists"
              onPress={() => { setOpenList(null); setConfirmPlayAll(''); }}
              style={({ focused }) => [styles.actionButton, focused && styles.actionFocused]}>
              <Ionicons name="arrow-back" size={15} color="#eaf4ff" /><Text style={styles.actionLabel}>PLAYLISTS</Text>
            </Pressable>
            <Pressable focusable accessibilityRole="button" accessibilityLabel={`Play ${openList}`}
              disabled={!listItems.length} onPress={() => playList(openList)}
              style={({ focused }) => [styles.actionButton, confirmPlayAll === openList && styles.confirmButton, focused && styles.actionFocused, !listItems.length && styles.dimmed]}>
              <Ionicons name="play" size={15} color="#eaf4ff" /><Text style={styles.actionLabel}>{confirmPlayAll === openList ? 'CONFIRM' : 'PLAY ALL'}</Text>
            </Pressable>
            <Pressable focusable accessibilityRole="button" accessibilityLabel={`Add ${openList} to the shared queue`}
              disabled={!listItems.length} onPress={() => void queueAll()}
              style={({ focused }) => [styles.actionButton, focused && styles.actionFocused, !listItems.length && styles.dimmed]}>
              <Ionicons name="add" size={15} color="#eaf4ff" /><Text style={styles.actionLabel}>QUEUE ALL</Text>
            </Pressable>
            {openList !== 'Liked' ? (
              <Pressable focusable accessibilityRole="button" accessibilityLabel={`Delete ${openList}`}
                onPress={() => void deleteList(openList)}
                style={({ focused }) => [styles.actionButton, styles.deleteButton, focused && styles.deleteFocused]}>
                <Ionicons name="trash-outline" size={15} color="#f3c4cc" />
                <Text style={[styles.actionLabel, styles.deleteLabel]}>{confirmDelete === openList ? 'CONFIRM' : 'DELETE'}</Text>
              </Pressable>
            ) : null}
          </View>
          {busy === `open:${openList}` ? <ActivityIndicator color={BRAND} style={styles.loader} /> : listItems.length ? (
            <FlatList
              key={`${kind}-${openList}`}
              data={listItems}
              renderItem={({ item, index }) => listRow(item, index, false, () => void removeFromPlaylist(item))}
              keyExtractor={(item, index) => `${item.target}-${index}`}
              contentContainerStyle={styles.rows}
              showsVerticalScrollIndicator={false}
            />
          ) : (
            <View style={styles.empty}>
              <Ionicons name="bookmark-outline" size={45} color="#456083" />
              <Text style={styles.emptyTitle}>This playlist is empty</Text>
              <Text style={styles.emptyHint}>Save tracks from a player, or from the shared library on another Freeda device.</Text>
            </View>
          )}
        </View>
      ) : (
        <View style={styles.fill}>
          <View style={styles.createRow}>
            <TextInput
              value={newList}
              onChangeText={setNewList}
              onSubmitEditing={() => void createList()}
              placeholder="New playlist name"
              placeholderTextColor="#7186a8"
              autoCapitalize="none"
              autoCorrect={false}
              style={styles.createInput}
              accessibilityLabel="New playlist name"
            />
            <Pressable focusable accessibilityRole="button" accessibilityLabel="Create playlist"
              onPress={() => void createList()} disabled={!newList.trim()}
              style={({ focused }) => [styles.searchButton, styles.createButton, focused && styles.searchFocused, !newList.trim() && styles.dimmed]}>
              <Text style={styles.searchLabel}>Create</Text>
            </Pressable>
          </View>
          {playlists.length ? (
            <ScrollView contentContainerStyle={styles.playlistGrid} showsVerticalScrollIndicator={false}>
              {playlists.map((list, index) => (
                <Pressable key={list.name} focusable hasTVPreferredFocus={index === 0} accessibilityRole="button"
                  accessibilityLabel={`${list.name}, ${list.count} items`}
                  onPress={() => void openPlaylist(list.name)}
                  style={({ focused }) => [styles.playlistCard, focused && styles.playlistCardFocused]}>
                  <View style={styles.playlistIcon}>
                    <Ionicons name={list.name === 'Liked' ? 'heart' : 'musical-notes'} size={22} color={list.name === 'Liked' ? '#ff7d9a' : BRAND} />
                  </View>
                  <Text style={styles.playlistName} numberOfLines={1}>{list.name}</Text>
                  <Text style={styles.playlistCount}>{list.count} {list.count === 1 ? 'item' : 'items'}</Text>
                </Pressable>
              ))}
            </ScrollView>
          ) : (
            <View style={styles.empty}>
              <Ionicons name="albums-outline" size={45} color="#456083" />
              <Text style={styles.emptyTitle}>No playlists yet</Text>
              <Text style={styles.emptyHint}>Create one above, then save songs or videos to it from this TV or any other Freeda device.</Text>
            </View>
          )}
        </View>
      )}

      {!!notice && <View style={styles.notice}><Ionicons name="checkmark-circle" size={16} color="#7ef0b2" /><Text style={styles.noticeText}>{notice}</Text></View>}

      <View style={styles.footer}>
        <View style={styles.footerDot} />
        <Text style={styles.footerText}>Freeda shared library · browse with the remote</Text>
        <Pressable focusable onPress={onClose} accessibilityRole="button" style={({ focused }) => [styles.back, focused && styles.backFocused]}>
          <Text style={styles.backLabel}>BACK</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#030916', paddingHorizontal: 42, paddingTop: 24, paddingBottom: 18 },
  header: { flexDirection: 'row', alignItems: 'center', marginBottom: 15 },
  brandMark: { width: 44, height: 44, borderRadius: 15, backgroundColor: 'rgba(56,189,248,.12)', borderWidth: 1, borderColor: 'rgba(56,189,248,.28)', alignItems: 'center', justifyContent: 'center' },
  heading: { flex: 1, marginLeft: 13 },
  kicker: { color: '#6d89b0', fontSize: 10, fontWeight: '700', letterSpacing: 2 },
  title: { color: '#f2f7ff', fontSize: 23, fontWeight: '700', marginTop: 2 },
  close: { width: 42, height: 42, borderRadius: 21, borderWidth: 1, borderColor: 'rgba(160,190,240,.35)', alignItems: 'center', justifyContent: 'center' },
  closeFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  tabs: { flexDirection: 'row', gap: 10, marginBottom: 12 },
  tab: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 16, height: 40, borderRadius: 10, borderWidth: 1, borderColor: 'rgba(91,130,184,.3)', backgroundColor: 'rgba(14,27,49,.66)' },
  tabActive: { borderColor: 'rgba(85,189,255,.8)', backgroundColor: 'rgba(31,72,112,.8)' },
  tabFocused: { borderColor: '#fff', transform: [{ scale: 1.03 }] },
  tabLabel: { color: '#9db3d2', fontSize: 13, fontWeight: '600' },
  tabLabelActive: { color: '#f2f7ff' },
  tabBadge: { minWidth: 20, height: 20, borderRadius: 10, backgroundColor: 'rgba(120,150,190,.24)', alignItems: 'center', justifyContent: 'center', paddingHorizontal: 5 },
  tabBadgeActive: { backgroundColor: 'rgba(85,189,255,.32)' },
  tabBadgeText: { color: '#d7e6fb', fontSize: 10, fontWeight: '700' },
  searchRow: { flexDirection: 'row', gap: 10, height: 50, marginBottom: 4 },
  searchInputWrap: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 11, paddingHorizontal: 16, borderRadius: 12, borderWidth: 1, borderColor: 'rgba(91,130,184,.36)', backgroundColor: 'rgba(14,27,49,.9)' },
  input: { flex: 1, color: '#f2f7ff', fontSize: 16, paddingVertical: 0 },
  searchButton: { minWidth: 104, paddingHorizontal: 20, borderRadius: 12, backgroundColor: '#55bdff', alignItems: 'center', justifyContent: 'center' },
  searchFocused: { backgroundColor: '#fff', transform: [{ scale: 1.04 }] },
  searchLabel: { color: '#06101f', fontWeight: '700', fontSize: 14 },
  dimmed: { opacity: 0.55 },
  contentHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 15, marginBottom: 9, minHeight: 20 },
  contentTitle: { color: '#e6efff', fontSize: 15, fontWeight: '600' },
  contentHint: { color: '#8ea6c9', fontSize: 12, flex: 1, textAlign: 'right', marginLeft: 16 },
  fill: { flex: 1 },
  grid: { paddingBottom: 12 },
  gridRow: { gap: 14, marginBottom: 14 },
  card: { flex: 1, borderRadius: 11, backgroundColor: 'rgba(14,27,49,.68)', overflow: 'hidden' },
  cardMain: { padding: 7, borderWidth: 1, borderColor: 'transparent', borderRadius: 11 },
  cardFocused: { borderColor: '#8acfff', backgroundColor: 'rgba(37,74,113,.8)', transform: [{ scale: 1.035 }] },
  queueAdd: { marginHorizontal: 7, marginBottom: 7, minHeight: 28, borderRadius: 6, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: 'rgba(56,189,248,.16)' },
  queueAddFocused: { backgroundColor: 'rgba(56,189,248,.45)', borderColor: '#8acfff', borderWidth: 1 },
  queueLabel: { color: '#d4e9ff', fontSize: 9, fontWeight: '700', letterSpacing: 0.8 },
  poster: { width: '100%', aspectRatio: 1.58, borderRadius: 7, overflow: 'hidden', backgroundColor: '#101e32', alignItems: 'center', justifyContent: 'center' },
  albumArt: { aspectRatio: 1 },
  posterImage: { width: '100%', height: '100%' },
  posterFallback: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  posterPlay: { position: 'absolute', alignSelf: 'center', width: 42, height: 42, borderRadius: 21, backgroundColor: 'rgba(3,9,22,.78)', alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'rgba(255,255,255,.32)' },
  cardTitle: { color: '#edf4ff', fontSize: 13, fontWeight: '600', marginTop: 8 },
  cardSubtitle: { color: '#8198b9', fontSize: 11, marginTop: 3 },
  listActions: { flexDirection: 'row', gap: 9, marginBottom: 10 },
  actionButton: { flexDirection: 'row', alignItems: 'center', gap: 6, height: 36, paddingHorizontal: 13, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(100,140,190,.32)', backgroundColor: 'rgba(14,27,49,.7)' },
  actionFocused: { borderColor: '#fff', backgroundColor: 'rgba(40,110,170,.85)' },
  confirmButton: { borderColor: 'rgba(240,190,90,.55)', backgroundColor: 'rgba(90,70,20,.5)' },
  deleteButton: { borderColor: 'rgba(190,100,120,.35)' },
  deleteFocused: { borderColor: '#fff', backgroundColor: 'rgba(130,45,60,.75)' },
  deleteLabel: { color: '#f3c4cc' },
  actionLabel: { color: '#dbe9fb', fontSize: 10, fontWeight: '700', letterSpacing: 0.8 },
  rows: { paddingBottom: 12 },
  row: { flexDirection: 'row', alignItems: 'center', minHeight: 52, borderRadius: 10, borderWidth: 1, borderColor: 'transparent', backgroundColor: 'rgba(14,27,49,.66)', marginBottom: 7, paddingRight: 8 },
  rowActive: { backgroundColor: 'rgba(37,74,113,.72)' },
  rowFocused: { borderColor: '#8acfff', backgroundColor: 'rgba(37,74,113,.94)' },
  rowMain: { flex: 1, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 12, paddingVertical: 7, borderRadius: 10 },
  rowIndex: { width: 28, color: '#7d94b5', fontSize: 12, fontWeight: '700' },
  rowIndexActive: { color: BRAND },
  rowThumb: { width: 38, height: 38, borderRadius: 6, marginRight: 11, backgroundColor: '#101e32' },
  rowThumbEmpty: { alignItems: 'center', justifyContent: 'center' },
  rowText: { flex: 1 },
  rowTitle: { color: '#edf4ff', fontSize: 14, fontWeight: '600' },
  rowSubtitle: { color: '#8198b9', fontSize: 11.5, marginTop: 2 },
  removeButton: { width: 36, height: 36, borderRadius: 18, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'transparent' },
  removeFocused: { borderColor: '#fff', backgroundColor: 'rgba(130,45,60,.65)' },
  removeLabel: { color: '#f3c4cc', fontSize: 14, fontWeight: '700' },
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 26 },
  emptyTitle: { color: '#e2ecfb', fontSize: 19, fontWeight: '600', marginTop: 15 },
  emptyHint: { maxWidth: 460, color: '#8299ba', fontSize: 13, textAlign: 'center', lineHeight: 19, marginTop: 7 },
  loader: { marginTop: 26 },
  messageBox: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 8, marginBottom: 4, padding: 13, borderWidth: 1, borderColor: 'rgba(252,165,165,.25)', backgroundColor: 'rgba(127,29,29,.15)', borderRadius: 12 },
  error: { color: '#fecaca', fontSize: 13, flex: 1 },
  createRow: { flexDirection: 'row', gap: 10, marginBottom: 12 },
  createInput: { flex: 1, height: 44, borderRadius: 11, borderWidth: 1, borderColor: 'rgba(91,130,184,.36)', backgroundColor: 'rgba(14,27,49,.9)', color: '#f2f7ff', fontSize: 14, paddingHorizontal: 14 },
  createButton: { height: 44, minWidth: 96 },
  playlistGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: 12, paddingBottom: 12 },
  playlistCard: { width: '23.6%', minWidth: 150, borderRadius: 12, padding: 14, borderWidth: 1, borderColor: 'rgba(91,130,184,.26)', backgroundColor: 'rgba(14,27,49,.68)' },
  playlistCardFocused: { borderColor: '#8acfff', backgroundColor: 'rgba(37,74,113,.9)', transform: [{ scale: 1.03 }] },
  playlistIcon: { width: 42, height: 42, borderRadius: 12, backgroundColor: 'rgba(56,189,248,.12)', alignItems: 'center', justifyContent: 'center', marginBottom: 10 },
  playlistName: { color: '#edf4ff', fontSize: 15, fontWeight: '600' },
  playlistCount: { color: '#8198b9', fontSize: 11.5, marginTop: 4 },
  notice: { position: 'absolute', left: 42, bottom: 64, flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 14, paddingVertical: 10, borderRadius: 10, borderWidth: 1, borderColor: 'rgba(126,240,178,.35)', backgroundColor: 'rgba(8,32,24,.95)' },
  noticeText: { color: '#c6f7dd', fontSize: 12.5, fontWeight: '600' },
  footer: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingTop: 12, borderTopWidth: 1, borderColor: 'rgba(90,130,200,.17)' },
  footerDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: BRAND },
  footerText: { color: '#7186a8', fontSize: 11, flex: 1 },
  back: { paddingHorizontal: 13, paddingVertical: 7, borderRadius: 7, borderWidth: 1, borderColor: 'rgba(100,140,190,.3)' },
  backFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  backLabel: { color: '#bdcce2', fontSize: 10, fontWeight: '700', letterSpacing: 1 },
});