import React, { useCallback, useState } from 'react';
import {
  ActivityIndicator,
  FlatList,
  Image,
  Keyboard,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { searchMedia, type MediaResult, type PlayerKind } from './mediaGateway';
import { PlayGlyph } from './PlayGlyph';

type Props = {
  kind: PlayerKind;
  onPlay: (item: MediaResult) => void;
  onQueueAdd: (item: MediaResult) => void;
  onClose: () => void;
};

const BRAND = '#55bdff';

export function MediaBrowser({ kind, onPlay, onQueueAdd, onClose }: Props) {
  const movieMode = kind === 'movie';
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<MediaResult[]>([]);
  const [busy, setBusy] = useState<'search' | 'play' | ''>('');
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  const search = useCallback(async () => {
    const text = query.trim();
    if (!text) { setError('Enter a title or paste a video link.'); return; }
    Keyboard.dismiss();
    setBusy('search'); setError(''); setStatus('Searching Freeda…');
    try {
      const items = !movieMode && /^https?:\/\//i.test(text)
        ? [{ title: text.replace(/^https?:\/\//i, '').slice(0, 48), subtitle: 'Video link', target: text }]
        : await searchMedia(kind, text);
      setResults(items);
      setStatus(items.length ? `${items.length} results · choose one to play` : `No ${movieMode ? 'movies or shows' : 'videos'} found for “${text}”.`);
    } catch (e) {
      setResults([]);
      setError(e instanceof Error ? e.message : String(e));
      setStatus('');
    } finally { setBusy(''); }
  }, [kind, movieMode, query]);

  const play = (item: MediaResult) => {
    Keyboard.dismiss();
    setBusy('play'); setError(''); setStatus(`Opening player for ${item.title}…`);
    onPlay(item);
  };

  const renderItem = ({ item, index }: { item: MediaResult; index: number }) => (
    <View style={styles.card}>
      <Pressable
        focusable
        hasTVPreferredFocus={index === 0 && results.length > 0}
        accessibilityRole="button"
        accessibilityLabel={`Play ${item.title}${item.subtitle ? `, ${item.subtitle}` : ''}`}
        disabled={busy !== ''}
        onPress={() => play(item)}
        style={({ focused }) => [styles.cardMain, focused && styles.cardFocused]}
      >
      <View style={styles.poster}>
        {item.thumb ? <Image source={{ uri: item.thumb }} style={styles.posterImage} resizeMode="cover" /> : (
          <View style={styles.posterFallback}><Ionicons name={movieMode ? 'film-outline' : 'play-circle-outline'} size={44} color="#8fb6df" /></View>
        )}
        <View style={styles.posterPlay}><PlayGlyph size={18} color="#fff" /></View>
      </View>
      <Text numberOfLines={1} style={styles.cardTitle}>{item.title}</Text>
      {!!item.subtitle && <Text numberOfLines={1} style={styles.cardSubtitle}>{item.subtitle}</Text>}
      </Pressable>
      <Pressable focusable accessibilityRole="button" accessibilityLabel={`Add ${item.title} to video queue`}
        onPress={() => onQueueAdd(item)} style={({ focused }) => [styles.queueAdd, focused && styles.queueAddFocused]}>
        <Ionicons name="add" size={16} color="#eaf4ff" /><Text style={styles.queueLabel}>QUEUE</Text>
      </Pressable>
    </View>
  );

  return (
    <View style={styles.root}>
      <View style={styles.header}>
        <View style={styles.brandMark}><Ionicons name={movieMode ? 'film' : 'play'} size={20} color={BRAND} /></View>
        <View style={styles.heading}>
          <Text style={styles.kicker}>FREEDA PLAYER</Text>
          <Text style={styles.title}>{movieMode ? 'Movies & Shows' : 'Video Player'}</Text>
        </View>
        <Pressable focusable onPress={onClose} accessibilityRole="button" accessibilityLabel="Close player" style={({ focused }) => [styles.close, focused && styles.closeFocused]}>
          <Ionicons name="close" size={22} color="#e2ecfb" />
        </Pressable>
      </View>

      <View style={styles.searchRow}>
        <View style={styles.searchInputWrap}>
          <Ionicons name="search" size={20} color="#8ea6c9" />
          <TextInput
            value={query}
            onChangeText={setQuery}
            onSubmitEditing={() => void search()}
            placeholder={movieMode ? 'Search movies or shows…' : 'Search videos or paste a link…'}
            placeholderTextColor="#7186a8"
            returnKeyType="search"
            autoFocus
            autoCapitalize="none"
            autoCorrect={false}
            style={styles.input}
            accessibilityLabel={movieMode ? 'Search movies and shows' : 'Search videos'}
          />
        </View>
        <Pressable
          focusable
          onPress={() => void search()}
          disabled={busy !== ''}
          accessibilityRole="button"
          style={({ focused }) => [styles.searchButton, focused && styles.searchFocused, busy !== '' && styles.dimmed]}
        >
          {busy === 'search' ? <ActivityIndicator color="#06101f" /> : <Text style={styles.searchLabel}>Search</Text>}
        </Pressable>
      </View>

      <View style={styles.resultsHeader}>
        <Text style={styles.resultsTitle}>{results.length ? 'Results' : movieMode ? 'Find something to watch' : 'Play any video'}</Text>
        {!!status && <Text style={styles.status} numberOfLines={1}>{status}</Text>}
      </View>

      {error ? (
        <View style={styles.messageBox}>
          <Ionicons name="alert-circle-outline" size={21} color="#fca5a5" />
          <Text style={styles.error}>{error}</Text>
        </View>
      ) : results.length ? (
        <FlatList
          key={kind}
          data={results}
          renderItem={renderItem}
          keyExtractor={(item, index) => `${item.target}-${index}`}
          numColumns={5}
          columnWrapperStyle={styles.row}
          contentContainerStyle={styles.grid}
          showsVerticalScrollIndicator={false}
        />
      ) : (
        <View style={styles.empty}>
          {busy ? <ActivityIndicator size="large" color={BRAND} /> : <Ionicons name={movieMode ? 'film-outline' : 'albums-outline'} size={45} color="#456083" />}
          <Text style={styles.emptyTitle}>{busy === 'play' ? 'Preparing playback' : busy === 'search' ? 'Searching' : movieMode ? 'Search films and series' : 'Search or paste a video URL'}</Text>
          <Text style={styles.emptyHint}>{movieMode ? 'Browse the movie catalogue, then choose a result to start watching.' : 'Freeda will find the video, resolve a stream and open the TV player.'}</Text>
        </View>
      )}

      <View style={styles.footer}>
        <View style={styles.footerDot} />
        <Text style={styles.footerText}>Freeda search and playback · use the remote to browse and select</Text>
        <Pressable focusable onPress={onClose} accessibilityRole="button" style={({ focused }) => [styles.back, focused && styles.backFocused]}>
          <Text style={styles.backLabel}>BACK</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#030916', paddingHorizontal: 42, paddingTop: 24, paddingBottom: 18 },
  header: { flexDirection: 'row', alignItems: 'center', marginBottom: 19 },
  brandMark: { width: 44, height: 44, borderRadius: 15, backgroundColor: 'rgba(56,189,248,.12)', borderWidth: 1, borderColor: 'rgba(56,189,248,.28)', alignItems: 'center', justifyContent: 'center' },
  heading: { flex: 1, marginLeft: 13 },
  kicker: { color: '#6d89b0', fontSize: 10, fontWeight: '700', letterSpacing: 2 },
  title: { color: '#f2f7ff', fontSize: 23, fontWeight: '700', marginTop: 2 },
  close: { width: 42, height: 42, borderRadius: 21, borderWidth: 1, borderColor: 'rgba(160,190,240,.35)', alignItems: 'center', justifyContent: 'center' },
  closeFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  searchRow: { flexDirection: 'row', gap: 10, height: 54 },
  searchInputWrap: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 11, paddingHorizontal: 16, borderRadius: 12, borderWidth: 1, borderColor: 'rgba(91,130,184,.36)', backgroundColor: 'rgba(14,27,49,.9)' },
  input: { flex: 1, color: '#f2f7ff', fontSize: 16, paddingVertical: 0 },
  searchButton: { minWidth: 104, paddingHorizontal: 20, borderRadius: 12, backgroundColor: '#55bdff', alignItems: 'center', justifyContent: 'center' },
  searchFocused: { backgroundColor: '#fff', transform: [{ scale: 1.04 }] },
  searchLabel: { color: '#06101f', fontWeight: '700', fontSize: 14 },
  dimmed: { opacity: 0.65 },
  resultsHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 21, marginBottom: 10, minHeight: 20 },
  resultsTitle: { color: '#e6efff', fontSize: 15, fontWeight: '600' },
  status: { color: '#8ea6c9', fontSize: 12, flex: 1, textAlign: 'right', marginLeft: 16 },
  grid: { paddingBottom: 14 },
  row: { gap: 14, marginBottom: 14 },
  card: { flex: 1, maxWidth: '20%', minWidth: 100, borderRadius: 11, backgroundColor: 'rgba(14,27,49,.68)', overflow: 'hidden' },
  cardMain: { padding: 7, borderWidth: 1, borderColor: 'transparent', borderRadius: 11 },
  cardFocused: { borderColor: '#8acfff', backgroundColor: 'rgba(37,74,113,.8)', transform: [{ scale: 1.035 }] },
  queueAdd: { marginHorizontal: 7, marginBottom: 7, minHeight: 28, borderRadius: 6, flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 4, backgroundColor: 'rgba(56,189,248,.16)' },
  queueAddFocused: { backgroundColor: 'rgba(56,189,248,.45)', borderColor: '#8acfff', borderWidth: 1 },
  queueLabel: { color: '#d4e9ff', fontSize: 9, fontWeight: '700', letterSpacing: 0.8 },
  poster: { width: '100%', aspectRatio: 1.58, borderRadius: 7, overflow: 'hidden', backgroundColor: '#101e32', alignItems: 'center', justifyContent: 'center' },
  posterImage: { width: '100%', height: '100%' },
  posterFallback: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  posterPlay: { position: 'absolute', alignSelf: 'center', width: 42, height: 42, borderRadius: 21, backgroundColor: 'rgba(3,9,22,.78)', alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'rgba(255,255,255,.32)' },
  cardTitle: { color: '#edf4ff', fontSize: 13, fontWeight: '600', marginTop: 8 },
  cardSubtitle: { color: '#8198b9', fontSize: 11, marginTop: 3 },
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 32 },
  emptyTitle: { color: '#e2ecfb', fontSize: 19, fontWeight: '600', marginTop: 17 },
  emptyHint: { maxWidth: 430, color: '#8299ba', fontSize: 13, textAlign: 'center', lineHeight: 19, marginTop: 7 },
  messageBox: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 14, padding: 16, borderWidth: 1, borderColor: 'rgba(252,165,165,.25)', backgroundColor: 'rgba(127,29,29,.15)', borderRadius: 12 },
  error: { color: '#fecaca', fontSize: 13, flex: 1 },
  footer: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingTop: 12, borderTopWidth: 1, borderColor: 'rgba(90,130,200,.17)' },
  footerDot: { width: 7, height: 7, borderRadius: 4, backgroundColor: BRAND },
  footerText: { color: '#7186a8', fontSize: 11, flex: 1 },
  back: { paddingHorizontal: 13, paddingVertical: 7, borderRadius: 7, borderWidth: 1, borderColor: 'rgba(100,140,190,.3)' },
  backFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  backLabel: { color: '#bdcce2', fontSize: 10, fontWeight: '700', letterSpacing: 1 },
});
