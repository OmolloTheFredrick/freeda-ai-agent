import React, { useCallback, useEffect, useState } from 'react';
import { Image, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useEvent } from 'expo';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useVideoPlayer, VideoView } from 'expo-video';

export type MediaOverlayProps = {
  kind: 'audio' | 'video';
  url?: string;
  /** Separate audio track when the video rendition carries no sound. */
  audioUrl?: string;
  title: string;
  subtitle?: string;
  thumb?: string;
  /** True when `url` is an HLS manifest (media3 needs the hint). */
  hls?: boolean;
  onClose: () => void;
};

// Same reason as RadioWidget: some CDNs reject media3's default OkHttp agent.
const USER_AGENT = 'FreedaTV/1.0 (Android TV; ExoPlayer)';

function describeError(error: unknown): string {
  return String((error as Error)?.message ?? error);
}

function configureAudio() {
  setAudioModeAsync({
    playsInSilentMode: true,
    shouldPlayInBackground: true,
    interruptionMode: 'doNotMix',
  }).catch((error: unknown) => {
    console.error('[MediaOverlay] setAudioModeAsync failed:', describeError(error));
  });
}

/** The compact player used for music (audio-only) pushed from the CLI. */
function AudioOverlay({
  url,
  title,
  subtitle,
  thumb,
  onClose,
}: Omit<MediaOverlayProps, 'kind' | 'audioUrl' | 'hls'>) {
  const [focused, setFocused] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const player = useAudioPlayer(null, { updateInterval: 500 });
  const playback = useAudioPlayerStatus(player);
  const isPlaying = playback.playing === true;

  useEffect(() => {
    configureAudio();
  }, []);

  useEffect(() => {
    const start = async () => {
      if (!url) return;
      try {
        player.replace({ uri: url, headers: { 'User-Agent': USER_AGENT } });
        player.play();
      } catch (error) {
        const message = describeError(error);
        console.error('[AudioOverlay] playback failed:', message);
        setActionError(message);
      }
    };
    void start();
  }, [player, url]);

  const toggle = useCallback(() => {
    if (!url) return;
    try {
      if (isPlaying) {
        player.pause();
      } else {
        player.play();
      }
    } catch (error) {
      const message = describeError(error);
      console.error('[AudioOverlay] toggle failed:', message);
      setActionError(message);
    }
  }, [isPlaying, player, url]);

  const close = useCallback(() => {
    try {
      player.pause();
    } catch {
      // closing anyway
    }
    onClose();
  }, [onClose, player]);

  const nativeError = playback.error ? String(playback.error) : null;
  const status = actionError
    ? `Error: ${actionError}`
    : nativeError
      ? `Error: ${nativeError}`
      : !url
        ? 'Ready · ask Freeda to play music'
        : isPlaying
        ? 'Playing'
        : playback.isBuffering
          ? 'Buffering...'
          : 'Connecting...';

  return (
    <View style={styles.stage}>
      <View style={styles.widget}>
        {thumb ? (
          <Image source={{ uri: thumb }} style={styles.art} resizeMode="cover" />
        ) : (
          <View style={styles.art} />
        )}
        <View style={styles.meta}>
          <Text style={styles.title} numberOfLines={1}>
            {title}
          </Text>
          <Text style={styles.subtitle} numberOfLines={1}>
            {subtitle ? `${subtitle} · ${status}` : status}
          </Text>
        </View>
        <View style={styles.controls}>
          <TouchableOpacity
            style={[styles.play, focused && styles.playFocused, isPlaying && styles.playActive, !url && { opacity: 0.55 }]}
            onPress={toggle}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            hasTVPreferredFocus
            accessibilityLabel={isPlaying ? 'Pause' : 'Play'}
            disabled={!url}
          >
            <Text style={styles.playIcon}>{isPlaying ? '❚❚' : '▶'}</Text>
          </TouchableOpacity>
          <TouchableOpacity style={styles.close} onPress={close} accessibilityLabel="Close player">
            <Text style={styles.closeIcon}>✕</Text>
          </TouchableOpacity>
        </View>
      </View>
    </View>
  );
}

/** Full-screen video player, with a paired audio track when YouTube served a
 *  video-only rendition (the CLI prefers a muxed one, so this is a fallback). */
function VideoOverlay({
  url,
  audioUrl,
  title,
  subtitle,
  hls,
  onClose,
}: Omit<MediaOverlayProps, 'kind' | 'thumb'>) {
  const [focused, setFocused] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const player = useVideoPlayer(null, (p) => {
    p.loop = false;
  });
  const companion = useAudioPlayer(null, { updateInterval: 500 });
  const companionStatus = useAudioPlayerStatus(companion);
  const { isPlaying } = useEvent(player, 'playingChange', { isPlaying: player.playing });
  const { status } = useEvent(player, 'statusChange', { status: player.status });

  useEffect(() => {
    configureAudio();
  }, []);

  useEffect(() => {
    const start = async () => {
      if (!url) return;
      try {
        player.replace({
          uri: url,
          contentType: hls ? 'hls' : 'auto',
          headers: { 'User-Agent': USER_AGENT },
        });
        player.play();
        if (audioUrl) {
          companion.replace({ uri: audioUrl, headers: { 'User-Agent': USER_AGENT } });
          companion.play();
        }
      } catch (error) {
        const message = describeError(error);
        console.error('[VideoOverlay] playback failed:', message);
        setActionError(message);
      }
    };
    void start();
  }, [audioUrl, companion, hls, player, url]);

  const toggle = useCallback(() => {
    try {
      if (isPlaying) {
        player.pause();
        companion.pause();
      } else {
        player.play();
        if (audioUrl) {
          companion.play();
        }
      }
    } catch (error) {
      const message = describeError(error);
      console.error('[VideoOverlay] toggle failed:', message);
      setActionError(message);
    }
  }, [audioUrl, companion, isPlaying, player]);

  const close = useCallback(() => {
    try {
      player.pause();
      companion.pause();
    } catch {
      // closing anyway
    }
    onClose();
  }, [companion, onClose, player]);

  const companionError = companionStatus.error ? String(companionStatus.error) : null;
  const line = actionError
    ? `Error: ${actionError}`
    : companionError
      ? `Audio error: ${companionError}`
      : status === 'error'
        ? 'Playback error'
      : subtitle || (!url ? 'Ready · ask Freeda to play a video' : status === 'loading' ? 'Loading...' : '');

  return (
    <View style={styles.videoRoot}>
      <VideoView
        style={styles.video}
        player={player}
        contentFit="contain"
        nativeControls={false}
      />

      <View style={styles.videoTop}>
        <View style={styles.videoMeta}>
          <Text style={styles.videoTitle} numberOfLines={1}>
            {title}
          </Text>
          {line ? (
            <Text style={styles.videoSubtitle} numberOfLines={1}>
              {line}
            </Text>
          ) : null}
        </View>
        <TouchableOpacity style={styles.videoClose} onPress={close} accessibilityLabel="Close video">
          <Text style={styles.closeIcon}>✕</Text>
        </TouchableOpacity>
      </View>

      <View style={styles.videoControls}>
        <TouchableOpacity
          style={[styles.play, focused && styles.playFocused, isPlaying && styles.playActive, !url && { opacity: 0.55 }]}
          onPress={toggle}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          hasTVPreferredFocus
          accessibilityLabel={isPlaying ? 'Pause' : 'Play'}
          disabled={!url}
        >
          <Text style={styles.playIcon}>{isPlaying ? '❚❚' : '▶'}</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

export default function MediaOverlay(props: MediaOverlayProps) {
  if (props.kind === 'audio') {
    return (
      <AudioOverlay
        url={props.url}
        title={props.title}
        subtitle={props.subtitle}
        thumb={props.thumb}
        onClose={props.onClose}
      />
    );
  }
  return (
    <VideoOverlay
      url={props.url}
      audioUrl={props.audioUrl}
      title={props.title}
      subtitle={props.subtitle}
      hls={props.hls}
      onClose={props.onClose}
    />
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
  meta: { width: 240 },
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

  videoRoot: { flex: 1, backgroundColor: '#000000' },
  video: { flex: 1 },
  videoTop: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    paddingHorizontal: 40,
    paddingTop: 28,
    paddingBottom: 56,
    backgroundColor: 'rgba(0, 0, 0, 0.45)',
  },
  videoMeta: { flex: 1, paddingRight: 24 },
  videoTitle: { color: '#eaf1ff', fontSize: 20, fontWeight: '600' },
  videoSubtitle: { color: '#9fb2d4', fontSize: 13, marginTop: 3 },
  videoClose: {
    width: 44,
    height: 44,
    borderRadius: 22,
    borderWidth: 1,
    borderColor: 'rgba(160, 190, 240, 0.6)',
    backgroundColor: 'rgba(8, 16, 36, 0.7)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  videoControls: {
    position: 'absolute',
    bottom: 36,
    left: 0,
    right: 0,
    flexDirection: 'row',
    justifyContent: 'center',
  },
});
