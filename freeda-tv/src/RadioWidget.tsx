import React, { useCallback, useEffect, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import TrackPlayer, { useIsPlaying } from 'react-native-track-player';

interface RadioWidgetProps {
  streamUrl: string;
  stationName: string;
  onClose: () => void;
}

// setupPlayer() may only be called once per app process, and only while the app
// is in the foreground. Cache the promise so every mount reuses the same player.
let playerPromise: Promise<void> | null = null;

function ensurePlayer(): Promise<void> {
  if (!playerPromise) {
    playerPromise = TrackPlayer.setupPlayer({ autoHandleInterruptions: true }).catch(
      (error: unknown) => {
        const message = String((error as Error)?.message ?? error);
        // Resuming / reopening the widget reuses the already-running player.
        if (message.includes('already been initialized')) {
          return;
        }
        playerPromise = null; // allow a later retry
        throw error;
      },
    );
  }
  return playerPromise;
}

export default function RadioWidget({ streamUrl, stationName, onClose }: RadioWidgetProps) {
  const [status, setStatus] = useState('Connecting…');
  const [focused, setFocused] = useState(false);
  const { playing } = useIsPlaying();
  const isPlaying = playing === true;

  // Load and start the live stream whenever the widget is given a new station.
  useEffect(() => {
    let cancelled = false;

    (async () => {
      try {
        setStatus('Connecting…');
        await ensurePlayer();
        await TrackPlayer.reset();
        await TrackPlayer.add({
          id: 'radio-stream',
          url: streamUrl,
          title: stationName,
          artist: 'Live Radio',
          isLiveStream: true,
        });
        await TrackPlayer.setVolume(1);
        await TrackPlayer.play();
        if (!cancelled) {
          setStatus('Live');
        }
      } catch (error) {
        // Never fail silently: surface the reason both here and in the UI.
        const message = String((error as Error)?.message ?? error);
        console.error('[RadioWidget] playback failed:', message);
        if (!cancelled) {
          setStatus(`Error: ${message}`);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [streamUrl, stationName]);

  // Release the player when the widget goes away.
  useEffect(
    () => () => {
      TrackPlayer.reset().catch(() => {});
    },
    [],
  );

  const toggle = useCallback(async () => {
    try {
      if (isPlaying) {
        await TrackPlayer.pause();
      } else {
        await TrackPlayer.play();
      }
    } catch (error) {
      const message = String((error as Error)?.message ?? error);
      console.error('[RadioWidget] toggle failed:', message);
      setStatus(`Error: ${message}`);
    }
  }, [isPlaying]);

  const close = useCallback(async () => {
    try {
      await TrackPlayer.reset();
    } catch {
      // ignore — we are tearing down anyway
    }
    onClose();
  }, [onClose]);

  return (
    <View style={styles.stage}>
      <View style={styles.widget}>
        <View style={styles.art} />
        <View style={styles.meta}>
          <Text style={styles.title} numberOfLines={1}>
            {stationName}
          </Text>
          <Text style={styles.subtitle} numberOfLines={1}>
            {isPlaying ? 'Live stream' : status}
          </Text>
        </View>
        <View style={styles.controls}>
          <TouchableOpacity
            style={[styles.play, focused && styles.playFocused, isPlaying && styles.playActive]}
            onPress={toggle}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            hasTVPreferredFocus
            accessibilityLabel={isPlaying ? 'Pause' : 'Play'}
          >
            <Text style={styles.playIcon}>{isPlaying ? '❚❚' : '▶'}</Text>
          </TouchableOpacity>
          <TouchableOpacity
            style={styles.close}
            onPress={close}
            accessibilityLabel="Close player"
          >
            <Text style={styles.closeIcon}>✕</Text>
          </TouchableOpacity>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  stage: {
    flex: 1,
    backgroundColor: 'transparent',
    justifyContent: 'flex-end',
    alignItems: 'flex-end',
    padding: 48,
  },
  widget: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    paddingVertical: 12,
    paddingHorizontal: 16,
    borderRadius: 30,
    borderWidth: 1,
    borderColor: 'rgba(100, 170, 255, 0.55)',
    backgroundColor: 'rgba(9, 20, 46, 0.95)',
  },
  art: {
    width: 64,
    height: 64,
    borderRadius: 14,
    borderWidth: 1,
    borderColor: 'rgba(120, 180, 255, 0.5)',
    backgroundColor: '#143a7a',
  },
  meta: { width: 200 },
  title: { color: '#eaf1ff', fontSize: 16, fontWeight: '600' },
  subtitle: { color: '#8ea0c4', fontSize: 12.5, marginTop: 2 },
  controls: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  play: {
    width: 50,
    height: 50,
    borderRadius: 25,
    borderWidth: 2,
    borderColor: '#7d6bff',
    backgroundColor: 'rgba(40, 36, 110, 0.38)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  playFocused: { borderColor: '#ffffff', transform: [{ scale: 1.1 }] },
  playActive: { backgroundColor: 'rgba(125, 107, 255, 0.55)' },
  playIcon: { color: '#eaf1ff', fontSize: 18 },
  close: {
    width: 36,
    height: 36,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: 'rgba(120, 180, 255, 0.5)',
    backgroundColor: 'rgba(8, 16, 36, 0.6)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  closeIcon: { color: '#eaf1ff', fontSize: 15 },
});
