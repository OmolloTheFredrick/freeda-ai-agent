import React, { useCallback, useEffect, useState } from 'react';
import { Ionicons } from '@expo/vector-icons';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { PlayGlyph } from './PlayGlyph';

interface RadioWidgetProps {
  streamUrl?: string;
  stationName: string;
  loading?: boolean;
  error?: string;
  onClose: () => void;
  /** Return to the station list instead of leaving the app. */
  onBrowse?: () => void;
}

// `expo-audio` streams http(s) sources through media3's `OkHttpDataSource`, which
// sends a default `User-Agent: okhttp/4.x`. Some radio CDNs (e.g. the StreamGuys
// "AIS Streaming Server" behind Kiss 100) reject that with a bare `403 Forbidden`.
// Setting the header ourselves makes OkHttp keep it instead of its default.
const USER_AGENT = 'FreedaRadio/1.0 (Android TV; ExoPlayer)';

/** Messages produced by calls the widget makes (as opposed to a native error). */
function describeError(error: unknown): string {
  return String((error as Error)?.message ?? error);
}

export default function RadioWidget({ streamUrl, stationName, loading, error, onClose, onBrowse }: RadioWidgetProps) {
  const [focused, setFocused] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // One player for the widget's lifetime. Its source is `null` so the hook keeps
  // the same instance across renders; `replace()` swaps the station in place.
  // The hook releases the player automatically when the widget unmounts.
  const player = useAudioPlayer(null, { updateInterval: 500 });
  const playback = useAudioPlayerStatus(player);
  const isPlaying = playback.playing === true;

  // Configure the session once. `doNotMix` is required for the Android
  // media-session controls to be tied to this player.
  useEffect(() => {
    setAudioModeAsync({
      playsInSilentMode: true,
      shouldPlayInBackground: true,
      interruptionMode: 'doNotMix',
    }).catch((error: unknown) => {
      console.error('[RadioWidget] setAudioModeAsync failed:', describeError(error));
    });
  }, []);

  // Load and start the live stream whenever the widget is given a station.
  useEffect(() => {
    let cancelled = false;

    // The work is launched asynchronously so state is only updated from a
    // callback, never synchronously inside the effect body.
    const start = async () => {
      if (!streamUrl) return;
      try {
        player.replace({ uri: streamUrl, headers: { 'User-Agent': USER_AGENT } });
        // Android needs an active media session for sustained background
        // playback (otherwise the OS stops the stream after ~3 minutes in the
        // background).
        player.setActiveForLockScreen(
          true,
          { title: stationName, artist: 'Live Radio' },
          { isLiveStream: true, showSeekForward: false, showSeekBackward: false },
        );
        player.play();
        if (!cancelled) {
          setActionError(null);
        }
      } catch (error) {
        if (cancelled) {
          return;
        }
        // Never fail silently: surface the reason both here and in the UI.
        const message = describeError(error);
        console.error('[RadioWidget] playback failed:', message);
        setActionError(message);
      }
    };

    void start();
    return () => {
      cancelled = true;
    };
  }, [player, streamUrl, stationName]);

  // Log native playback errors (the UI reads them from `playback` directly).
  const nativeError = playback.error ? String(playback.error) : null;
  useEffect(() => {
    if (nativeError) {
      console.error('[RadioWidget] playback error:', nativeError);
    }
  }, [nativeError]);

  const toggle = useCallback(() => {
    if (!streamUrl) return;
    try {
      if (isPlaying) {
        player.pause();
      } else {
        player.play();
      }
    } catch (error) {
      const message = describeError(error);
      console.error('[RadioWidget] toggle failed:', message);
      setActionError(message);
    }
  }, [isPlaying, player, streamUrl]);

  const close = useCallback(() => {
    try {
      player.pause();
      // Drop the media notification / lock-screen controls before we tear down.
      player.setActiveForLockScreen(false);
    } catch {
      // ignore — we are closing anyway
    }
    onClose();
  }, [onClose, player]);

  const browse = useCallback(() => {
    try {
      player.pause();
      player.setActiveForLockScreen(false);
    } catch {
      // ignore — we are leaving the player
    }
    onBrowse?.();
  }, [onBrowse, player]);

  // The subtitle is derived from the native player, so it always reflects the
  // real state without extra renders.
  const subtitle = actionError
    ? `Error: ${actionError}`
    : error
      ? `Couldn't tune station: ${error}`
      : !streamUrl
        ? loading
          ? 'Tuning station...'
          : 'Ready · ask Freeda to play a station'
        : nativeError
      ? `Error: ${nativeError}`
      : isPlaying
        ? 'Live stream'
        : playback.isBuffering
          ? 'Buffering...'
          : 'Connecting...';

  return (
    <View style={styles.stage}>
      <View style={styles.widget}>
        <View style={styles.art} />
        <View style={styles.meta}>
          <Text style={styles.title} numberOfLines={1}>
            {stationName}
          </Text>
          <Text style={styles.subtitle} numberOfLines={1}>
            {subtitle}
          </Text>
        </View>
        <View style={styles.controls}>
          <TouchableOpacity
            style={[styles.play, focused && styles.playFocused, isPlaying && styles.playActive, !streamUrl && { opacity: 0.55 }]}
            onPress={toggle}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            hasTVPreferredFocus
            accessibilityLabel={isPlaying ? 'Pause' : 'Play'}
            disabled={!streamUrl}
          >
            <PlayGlyph playing={isPlaying} />
          </TouchableOpacity>
          {onBrowse ? (
            <TouchableOpacity style={styles.stations} onPress={browse} accessibilityLabel="Back to stations">
              <Text style={styles.stationsLabel}>STATIONS</Text>
            </TouchableOpacity>
          ) : null}
          <TouchableOpacity
            style={styles.close}
            onPress={close}
            accessibilityLabel="Close player"
          >
            <Ionicons name="close" size={16} color="#eaf1ff" />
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
  stations: {
    height: 36,
    paddingHorizontal: 12,
    borderRadius: 9,
    borderWidth: 1,
    borderColor: 'rgba(130, 175, 235, 0.45)',
    backgroundColor: 'rgba(15, 30, 50, 0.9)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  stationsLabel: { color: '#eaf1ff', fontSize: 10, fontWeight: '700', letterSpacing: 0.8 },
});
