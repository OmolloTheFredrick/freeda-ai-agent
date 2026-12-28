import React, { useState } from 'react';
import { Ionicons } from '@expo/vector-icons';
import { ActivityIndicator, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import type { SharedVideoItem } from './mediaGateway';

const BRAND = '#55bdff';

/**
 * Shared list panel used by the music and video overlays for the queue and for
 * an open playlist. The contents always come from the shared media store, so a
 * change made on the TV is visible on the desktop and phone as well.
 */
export function QueuePanel({
  items,
  index,
  playing,
  title,
  kicker = 'SHARED QUEUE',
  emptyTitle = 'Nothing queued yet',
  emptyHint = 'Add songs or videos from any Freeda device and they appear here.',
  onPlay,
  onRemove,
  onClear,
  onClose,
}: {
  items: SharedVideoItem[];
  index: number;
  playing?: boolean;
  title?: string;
  kicker?: string;
  emptyTitle?: string;
  emptyHint?: string;
  onPlay: (index: number) => void;
  onRemove: (item: SharedVideoItem) => void;
  onClear?: () => void;
  onClose: () => void;
}) {
  return (
    <View style={styles.backdrop}>
      <View style={styles.panel}>
        <View style={styles.panelHead}>
          <View style={styles.panelHeading}>
            <Text style={styles.kicker}>{kicker}</Text>
            <Text style={styles.panelTitle} numberOfLines={1}>
              {title || (items.length ? `${items.length} ${items.length === 1 ? 'item' : 'items'}` : 'Queue is empty')}
            </Text>
          </View>
          {onClear && items.length ? (
            <Pressable focusable accessibilityRole="button" accessibilityLabel="Clear queue" onPress={onClear}
              style={({ focused }) => [styles.smallButton, focused && styles.smallButtonFocused]}>
              <Text style={styles.smallLabel}>CLEAR</Text>
            </Pressable>
          ) : null}
          <Pressable focusable hasTVPreferredFocus={!items.length} accessibilityRole="button" accessibilityLabel="Close list"
            onPress={onClose} style={({ focused }) => [styles.smallButton, focused && styles.smallButtonFocused]}>
            <Text style={styles.smallLabel}>CLOSE</Text>
          </Pressable>
        </View>

        {items.length ? (
          <ScrollView style={styles.scroll} contentContainerStyle={styles.scrollBody} showsVerticalScrollIndicator={false}>
            {items.map((item, at) => {
              const active = at === index;
              return (
                <View key={`${item.target}-${at}`} style={[styles.row, active && styles.rowActive]}>
                  <Pressable
                    focusable
                    hasTVPreferredFocus={at === 0}
                    accessibilityRole="button"
                    accessibilityLabel={`Play ${item.title}${active ? ', current item' : ''}`}
                    onPress={() => onPlay(at)}
                    style={({ focused }) => [styles.rowMain, focused && styles.rowFocused]}
                  >
                    <Text style={[styles.rowIndex, active && styles.rowIndexActive]}>
                      {active ? <Ionicons name={playing ? 'pause' : 'play'} size={12} color="#eaf4ff" /> : at + 1}
                    </Text>
                    <View style={styles.rowText}>
                      <Text style={styles.rowTitle} numberOfLines={1}>{item.title}</Text>
                      {!!item.subtitle && <Text style={styles.rowSubtitle} numberOfLines={1}>{item.subtitle}</Text>}
                    </View>
                  </Pressable>
                  <Pressable focusable accessibilityRole="button" accessibilityLabel={`Remove ${item.title}`}
                    onPress={() => onRemove(item)} style={({ focused }) => [styles.removeButton, focused && styles.removeFocused]}>
                    <Ionicons name="close" size={14} color="#f0b9b9" />
                  </Pressable>
                </View>
              );
            })}
          </ScrollView>
        ) : (
          <View style={styles.empty}>
            <Text style={styles.emptyTitle}>{emptyTitle}</Text>
            <Text style={styles.emptyHint}>{emptyHint}</Text>
          </View>
        )}
      </View>
    </View>
  );
}

/** Playlist chooser used by the "save" and "browse" actions in the players. */
export function PlaylistPicker({
  playlists,
  busy,
  onOpen,
  onCreate,
  onPick,
  onClose,
}: {
  playlists: { name: string; count: number }[];
  busy?: string;
  onOpen?: (name: string) => void;
  onCreate: (name: string) => void;
  onPick: (name: string) => void;
  onClose: () => void;
}) {
  const [name, setName] = useState('');

  return (
    <View style={styles.backdrop}>
      <View style={styles.panel}>
        <View style={styles.panelHead}>
          <View style={styles.panelHeading}>
            <Text style={styles.kicker}>PLAYLISTS</Text>
            <Text style={styles.panelTitle}>Save or browse a playlist</Text>
          </View>
          <Pressable focusable hasTVPreferredFocus accessibilityRole="button" accessibilityLabel="Close playlists"
            onPress={onClose} style={({ focused }) => [styles.smallButton, focused && styles.smallButtonFocused]}>
            <Text style={styles.smallLabel}>CLOSE</Text>
          </Pressable>
        </View>

        <ScrollView style={styles.scroll} contentContainerStyle={styles.scrollBody} showsVerticalScrollIndicator={false}>
          {playlists.map((list) => (
            <View key={list.name} style={styles.row}>
              <Pressable focusable accessibilityRole="button"
                accessibilityLabel={`Save to ${list.name}, ${list.count} items`}
                disabled={!!busy}
                onPress={() => onPick(list.name)}
                style={({ focused }) => [styles.rowMain, focused && styles.rowFocused]}>
                <View style={styles.rowText}>
                  <Text style={styles.rowTitle} numberOfLines={1}>{list.name}</Text>
                  <Text style={styles.rowSubtitle}>{list.count} {list.count === 1 ? 'item' : 'items'}</Text>
                </View>
                {busy === list.name ? <ActivityIndicator color={BRAND} /> : <Text style={styles.saveHint}>SAVE</Text>}
              </Pressable>
              {onOpen ? (
                <Pressable focusable accessibilityRole="button" accessibilityLabel={`Open ${list.name}`}
                  onPress={() => onOpen(list.name)}
                  style={({ focused }) => [styles.openButton, focused && styles.smallButtonFocused]}>
                  <Text style={styles.smallLabel}>OPEN</Text>
                </Pressable>
              ) : null}
            </View>
          ))}
          {!playlists.length && (
            <Text style={styles.emptyHint}>No playlists yet. Create one below, then pick it next time.</Text>
          )}
        </ScrollView>

        <View style={styles.createRow}>
          <TextInput
            value={name}
            onChangeText={setName}
            placeholder="New playlist name"
            placeholderTextColor="#7186a8"
            autoCapitalize="none"
            autoCorrect={false}
            style={styles.input}
            accessibilityLabel="New playlist name"
          />
          <Pressable focusable accessibilityRole="button" accessibilityLabel="Create playlist"
            disabled={!name.trim() || !!busy}
            onPress={() => { onCreate(name.trim()); setName(''); }}
            style={({ focused }) => [styles.createButton, focused && styles.createButtonFocused, (!name.trim() || !!busy) && styles.dimmed]}>
            <Text style={styles.createLabel}>CREATE</Text>
          </Pressable>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  backdrop: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: 'rgba(2, 7, 16, 0.72)',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 40,
  },
  panel: {
    width: '76%',
    maxWidth: 860,
    maxHeight: '82%',
    borderRadius: 18,
    borderWidth: 1,
    borderColor: 'rgba(86, 160, 255, 0.42)',
    backgroundColor: 'rgba(7, 16, 33, 0.98)',
    padding: 20,
  },
  panelHead: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 12 },
  panelHeading: { flex: 1 },
  kicker: { color: '#6d89b0', fontSize: 10, fontWeight: '700', letterSpacing: 2 },
  panelTitle: { color: '#f2f7ff', fontSize: 20, fontWeight: '700', marginTop: 3 },
  smallButton: { paddingHorizontal: 13, paddingVertical: 8, borderRadius: 8, borderWidth: 1, borderColor: 'rgba(100, 140, 190, 0.35)' },
  smallButtonFocused: { borderColor: '#fff', backgroundColor: 'rgba(80, 130, 210, 0.35)' },
  smallLabel: { color: '#cbd9ee', fontSize: 10, fontWeight: '700', letterSpacing: 1 },
  scroll: { flexGrow: 0 },
  scrollBody: { paddingBottom: 6 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    minHeight: 48,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'transparent',
    backgroundColor: 'rgba(14, 27, 49, 0.72)',
    marginBottom: 7,
    paddingHorizontal: 8,
    paddingVertical: 6,
  },
  rowActive: { borderColor: 'rgba(85, 189, 255, 0.5)', backgroundColor: 'rgba(23, 48, 82, 0.9)' },
  rowMain: { flex: 1, flexDirection: 'row', alignItems: 'center', minHeight: 36, paddingHorizontal: 7, borderRadius: 8, borderWidth: 1, borderColor: 'transparent' },
  rowFocused: { borderColor: '#8acfff', backgroundColor: 'rgba(37, 74, 113, 0.94)' },
  rowIndex: { width: 26, color: '#7f97b8', fontSize: 12, fontWeight: '700' },
  rowIndexActive: { color: '#8acfff' },
  rowText: { flex: 1 },
  rowTitle: { color: '#edf4ff', fontSize: 14, fontWeight: '600' },
  rowSubtitle: { color: '#8198b9', fontSize: 11.5, marginTop: 2 },
  removeButton: { width: 38, height: 34, borderRadius: 8, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'transparent' },
  removeFocused: { borderColor: '#fca5a5', backgroundColor: 'rgba(127, 29, 29, 0.4)' },
  removeLabel: { color: '#efb4b4', fontSize: 13, fontWeight: '700' },
  openButton: { paddingHorizontal: 10, height: 34, borderRadius: 8, alignItems: 'center', justifyContent: 'center', borderWidth: 1, borderColor: 'rgba(100, 140, 190, 0.3)' },
  saveHint: { color: '#8acfff', fontSize: 9.5, fontWeight: '700', letterSpacing: 1, paddingHorizontal: 8 },
  empty: { flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 22 },
  emptyTitle: { color: '#e2ecfb', fontSize: 18, fontWeight: '600', marginTop: 14 },
  emptyHint: { maxWidth: 420, color: '#8299ba', fontSize: 13, textAlign: 'center', lineHeight: 19, marginVertical: 14, alignSelf: 'center' },
  createRow: { flexDirection: 'row', gap: 10, marginTop: 12 },
  input: {
    flex: 1,
    height: 46,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(91, 130, 184, 0.4)',
    backgroundColor: 'rgba(14, 27, 49, 0.9)',
    color: '#f2f7ff',
    fontSize: 14,
    paddingHorizontal: 14,
  },
  createButton: { minWidth: 104, height: 46, borderRadius: 10, backgroundColor: BRAND, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 16 },
  createButtonFocused: { backgroundColor: '#fff', transform: [{ scale: 1.03 }] },
  createLabel: { color: '#06101f', fontSize: 12, fontWeight: '700', letterSpacing: 0.8 },
  dimmed: { opacity: 0.55 },
});