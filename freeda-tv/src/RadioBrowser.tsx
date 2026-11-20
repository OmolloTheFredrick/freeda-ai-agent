import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { Ionicons } from '@expo/vector-icons';

import { radioStations, type RadioStation } from './mediaGateway';
import { PlayGlyph } from './PlayGlyph';

type Props = {
  onPlay: (id: string, label: string) => void;
  onClose: () => void;
};

const BRAND = '#34D399';

/**
 * The standalone Freeda Radio app: the live station list from the shared bridge
 * table (`freeda-tv/radio_local.py`). Choosing a station resolves the stream and
 * hands it to `RadioWidget`.
 */
export function RadioBrowser({ onPlay, onClose }: Props) {
  const [stations, setStations] = useState<RadioStation[]>([]);
  const [defaultStation, setDefaultStation] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const result = await radioStations();
      setStations(result.stations || []);
      setDefaultStation(result.default || '');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
  let live = true;
  radioStations()
    .then((result) => {
      if (!live) return;
      setStations(result.stations || []);
      setDefaultStation(result.default || '');
    })
    .catch((e) => {
      if (live) setError(e instanceof Error ? e.message : String(e));
    })
    .finally(() => {
      if (live) setLoading(false);
    });
  return () => { live = false; };
}, []);

  const play = useCallback((station: RadioStation) => {
    setBusy(station.id);
    setError('');
    onPlay(station.id, station.label);
  }, [onPlay]);

  return (
    <View style={styles.root}>
      <View style={styles.header}>
        <View style={[styles.brandMark, { backgroundColor: 'rgba(52,211,153,.12)', borderColor: 'rgba(52,211,153,.3)' }]}>
          <Ionicons name="radio" size={20} color={BRAND} />
        </View>
        <View style={styles.heading}>
          <Text style={styles.kicker}>FREEDA PLAYER</Text>
          <Text style={styles.title}>Radio</Text>
        </View>
        <Pressable focusable onPress={onClose} accessibilityRole="button" accessibilityLabel="Close radio" style={({ focused }) => [styles.close, focused && styles.closeFocused]}>
          <Ionicons name="close" size={22} color="#e2ecfb" />
        </Pressable>
      </View>

      <View style={styles.sectionHeader}>
        <View>
          <Text style={styles.sectionTitle}>Live stations</Text>
          <Text style={styles.sectionHint}>
            {stations.length ? `${stations.length} station${stations.length === 1 ? '' : 's'} · tap one to listen` : 'Loading the station list...'}
          </Text>
        </View>
        <Pressable focusable accessibilityRole="button" accessibilityLabel="Reload stations"
          onPress={() => void load()} style={({ focused }) => [styles.ghost, focused && styles.ghostFocused]}>
          <Ionicons name="refresh" size={15} color="#c9d9f0" /><Text style={styles.ghostLabel}>REFRESH</Text>
        </Pressable>
      </View>

      {error ? (
        <View style={styles.messageBox}>
          <Ionicons name="alert-circle-outline" size={21} color="#fca5a5" />
          <Text style={styles.error}>{error}</Text>
        </View>
      ) : loading ? (
        <View style={styles.empty}><ActivityIndicator size="large" color={BRAND} /></View>
      ) : stations.length ? (
        <ScrollView contentContainerStyle={styles.grid} showsVerticalScrollIndicator={false}>
          {stations.map((station, index) => (
            <Pressable
              key={station.id}
              focusable
              hasTVPreferredFocus={index === 0}
              accessibilityRole="button"
              accessibilityLabel={`Play ${station.label}`}
              onPress={() => play(station)}
              style={({ focused }) => [styles.card, focused && styles.cardFocused]}
            >
              <View style={styles.cardIcon}>
                {busy === station.id
                  ? <ActivityIndicator color={BRAND} />
                  : <PlayGlyph size={20} color="#c9f7e4" />}
              </View>
              <View style={styles.cardMeta}>
                <Text numberOfLines={1} style={styles.cardTitle}>{station.label}</Text>
                <Text style={styles.cardSubtitle}>
                  {station.id === defaultStation ? 'Default station · live' : 'Live radio'}
                </Text>
              </View>
            </Pressable>
          ))}
        </ScrollView>
      ) : (
        <View style={styles.empty}>
          <Ionicons name="radio-outline" size={45} color="#456083" />
          <Text style={styles.emptyTitle}>No stations found</Text>
          <Text style={styles.emptyHint}>Check that the Freeda bridge is running, then refresh.</Text>
        </View>
      )}

      <View style={styles.footer}>
        <View style={[styles.footerDot, { backgroundColor: BRAND }]} />
        <Text style={styles.footerText}>Freeda live radio · stations come from the shared radio table</Text>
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
  brandMark: { width: 44, height: 44, borderRadius: 15, borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  heading: { flex: 1, marginLeft: 13 },
  kicker: { color: '#6d89b0', fontSize: 10, fontWeight: '700', letterSpacing: 2 },
  title: { color: '#f2f7ff', fontSize: 23, fontWeight: '700', marginTop: 2 },
  close: { width: 42, height: 42, borderRadius: 21, borderWidth: 1, borderColor: 'rgba(160,190,240,.35)', alignItems: 'center', justifyContent: 'center' },
  closeFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  sectionHeader: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 14 },
  sectionTitle: { color: '#eef5ff', fontSize: 17, fontWeight: '700' },
  sectionHint: { color: '#8299ba', fontSize: 12, marginTop: 3 },
  ghost: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 13, paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(100,140,190,.3)' },
  ghostFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  ghostLabel: { color: '#bdcce2', fontSize: 10, fontWeight: '700', letterSpacing: 1 },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: 12, paddingBottom: 14 },
  card: { width: '31.5%', minWidth: 200, flexDirection: 'row', alignItems: 'center', gap: 13, padding: 16, borderRadius: 12, backgroundColor: 'rgba(14,27,49,.68)', borderWidth: 1, borderColor: 'transparent' },
  cardFocused: { borderColor: '#7df0c0', backgroundColor: 'rgba(23,64,55,.8)', transform: [{ scale: 1.03 }] },
  cardIcon: { width: 46, height: 46, borderRadius: 23, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(52,211,153,.14)', borderWidth: 1, borderColor: 'rgba(52,211,153,.35)' },
  cardMeta: { flex: 1 },
  cardTitle: { color: '#edf4ff', fontSize: 15, fontWeight: '700' },
  cardSubtitle: { color: '#7fc9ad', fontSize: 11, marginTop: 4 },
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 32 },
  emptyTitle: { color: '#e2ecfb', fontSize: 19, fontWeight: '600', marginTop: 17 },
  emptyHint: { maxWidth: 430, color: '#8299ba', fontSize: 13, textAlign: 'center', lineHeight: 19, marginTop: 7 },
  messageBox: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 14, padding: 16, borderWidth: 1, borderColor: 'rgba(252,165,165,.25)', backgroundColor: 'rgba(127,29,29,.15)', borderRadius: 12 },
  error: { color: '#fecaca', fontSize: 13, flex: 1 },
  footer: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingTop: 12, borderTopWidth: 1, borderColor: 'rgba(90,130,200,.17)' },
  footerDot: { width: 7, height: 7, borderRadius: 4 },
  footerText: { color: '#7186a8', fontSize: 11, flex: 1 },
  back: { paddingHorizontal: 13, paddingVertical: 7, borderRadius: 7, borderWidth: 1, borderColor: 'rgba(100,140,190,.3)' },
  backFocused: { borderColor: '#fff', backgroundColor: 'rgba(80,130,210,.35)' },
  backLabel: { color: '#bdcce2', fontSize: 10, fontWeight: '700', letterSpacing: 1 },
});