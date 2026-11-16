import { useEffect, useRef, useState } from 'react';
import { Image, Modal, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useEvent } from 'expo';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useVideoPlayer, VideoView } from 'expo-video';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import type { MediaHit, MediaItem } from '../lib/gateway';
import type { RepeatMode } from '../hooks/use-media-queue';
import { GlassSurface } from './GlassSurface';

// Some radio/video CDNs reject the platform's default player agent.
const HEADERS = { 'User-Agent': 'FreedaMobile/1.0' };

export type QueueControls = {
  active: boolean;
  loading: boolean;
  error: string;
  shuffle: boolean;
  repeat: RepeatMode;
  hasNext: boolean;
  hasPrevious: boolean;
  liked: boolean;
  onLike: () => void;
  upNext: MediaHit[];
  onNext: (auto?: boolean) => void;
  onPrevious: () => void;
  onJump: (offset: number) => void;
  onShuffle: () => void;
  onRepeat: () => void;
};

const clock = (s: number) => {
  if (!Number.isFinite(s) || s < 0) return '0:00';
  const t = Math.floor(s);
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, '0')}`;
};

/** Plays whatever the Mac resolved. Lives at the top level so sound survives screen changes. */
export function MediaPlayer({ item, onClose, queue }: {
  item: MediaItem | null; onClose: () => void; queue: QueueControls;
}) {
  const audio = useAudioPlayer(null, { updateInterval: 500 });
  const audioStatus = useAudioPlayerStatus(audio);
  const video = useVideoPlayer(null);
  const { isPlaying: videoPlaying } = useEvent(video, 'playingChange', { isPlaying: video.playing });
  const [error, setError] = useState('');
  const [expanded, setExpanded] = useState(false);
  const [trackW, setTrackW] = useState(0);
  const finished = useRef(false);

  const isVideo = item?.kind === 'video' || item?.kind === 'movie';

  useEffect(() => {
    setAudioModeAsync({ playsInSilentMode: true, shouldPlayInBackground: true, interruptionMode: 'doNotMix' })
      .catch(() => {});
  }, []);

  useEffect(() => {
    try {
      if (!item) {
        audio.pause();
        video.pause();
        return;
      }
      if (isVideo) {
        audio.pause();
        video.replace({ uri: item.url, headers: HEADERS, contentType: item.hls ? 'hls' : 'auto' });
        video.play();
        if (item.audio) {
          audio.replace({ uri: item.audio, headers: HEADERS });
          audio.play();
        }
      } else {
        video.pause();
        audio.replace({ uri: item.url, headers: HEADERS });
        audio.play();
      }
    } catch (e: any) {
      console.warn('[media] playback failed', e);
    }
  }, [item, isVideo, audio, video]);

  // A video-only stream plays its sound from the paired audio track; keep them in step.
  useEffect(() => {
    if (!item?.audio) return;
    if (videoPlaying) audio.play(); else audio.pause();
  }, [videoPlaying, item, audio]);

  // Lock-screen / notification controls follow the current track.
  useEffect(() => {
    if (!item || isVideo) {
      try { audio.clearLockScreenControls(); } catch {}
      return;
    }
    try {
      audio.setActiveForLockScreen(true,
        { title: item.title, artist: item.subtitle || 'Freeda', artworkUrl: item.thumb },
        { isLiveStream: item.kind === 'radio', showSeekBackward: item.kind !== 'radio', showSeekForward: item.kind !== 'radio' });
    } catch (e) {
      console.warn('[media] lock screen unavailable', e);
    }
  }, [item, isVideo, audio]);

  // Advance when a queued track ends; a track that errored out is handled by the queue.
  useEffect(() => {
    if (!audioStatus.didJustFinish) { finished.current = false; return; }
    if (finished.current || isVideo) return;
    finished.current = true;
    if (!queue.active) return;
    if (queue.repeat === 'one') { audio.seekTo(0); audio.play(); }
    else queue.onNext(true);
  }, [audioStatus.didJustFinish, isVideo, queue, audio]);

  if (!item) return null;

  const live = item.kind === 'radio';
  const duration = audioStatus.duration || 0;
  const elapsed = audioStatus.currentTime || 0;
  const seekable = !isVideo && !live && duration > 0;
  const seekTo = (x: number) => {
    if (seekable && trackW > 0) audio.seekTo(Math.max(0, Math.min(1, x / trackW)) * duration);
  };

  const failed = audioStatus.error ? String(audioStatus.error) : (queue.error || error);
  const playing = isVideo ? videoPlaying : audioStatus.playing;
  const toggle = () => {
    if (isVideo) { if (videoPlaying) video.pause(); else video.play(); }
    else if (audioStatus.playing) audio.pause();
    else audio.play();
  };
  const close = () => { setError(''); onClose(); };
  const subtitle = failed ? `Couldn't play: ${failed}`
    : (queue.loading || (audioStatus.isBuffering && !playing) ? 'Buffering…' : item.subtitle);
  const icon = (name: any, size: number, on = true) => (
    <MaterialCommunityIcons name={name} size={size} color={on ? '#dbeafe' : '#475569'} />
  );

  return (
    <>
      {isVideo && (
        <View style={styles.videoRoot}>
          <VideoView player={video} style={styles.video} contentFit="contain" nativeControls
            allowsPictureInPicture onFullscreenEnter={() => setError('')} />
          <SafeAreaView style={styles.videoTop} pointerEvents="box-none">
            <View style={styles.videoMeta} pointerEvents="none">
              <Text style={styles.title} numberOfLines={1}>{item.title}</Text>
              {!!subtitle && <Text style={styles.sub} numberOfLines={1}>{subtitle}</Text>}
            </View>
            <GlassSurface style={styles.closeBtn}>
              <Pressable style={styles.closeHit} onPress={close} accessibilityRole="button" accessibilityLabel="Close video">
                <MaterialCommunityIcons name="close" size={20} color="#dbeafe" />
              </Pressable>
            </GlassSurface>
          </SafeAreaView>
        </View>
      )}
      {!isVideo && (
        <SafeAreaView style={styles.barWrap} pointerEvents="box-none" edges={['top']}>
          <GlassSurface style={styles.bar}>
            <Pressable style={styles.barMain} onPress={() => setExpanded(true)} accessibilityRole="button" accessibilityLabel="Open now playing">
              {!!item.thumb && <Image source={{ uri: item.thumb }} style={styles.thumb} />}
              <View style={styles.barText}>
                <Text style={styles.title} numberOfLines={1}>{item.title}</Text>
                {!!subtitle && <Text style={[styles.sub, !!failed && styles.subError]} numberOfLines={1}>{subtitle}</Text>}
              </View>
            </Pressable>
            {queue.active && (
              <Pressable style={styles.barBtn} onPress={queue.onPrevious} disabled={!queue.hasPrevious} accessibilityLabel="Previous track">
                {icon('skip-previous', 22, queue.hasPrevious)}
              </Pressable>
            )}
            <Pressable style={styles.barBtn} onPress={toggle} accessibilityRole="button" accessibilityLabel={playing ? 'Pause' : 'Play'}>
              <MaterialCommunityIcons name={playing ? 'pause' : 'play'} size={24} color="#dbeafe" />
            </Pressable>
            {queue.active && (
              <Pressable style={styles.barBtn} onPress={() => queue.onNext()} disabled={!queue.hasNext} accessibilityLabel="Next track">
                {icon('skip-next', 22, queue.hasNext)}
              </Pressable>
            )}
            <Pressable style={styles.barBtn} onPress={close} accessibilityRole="button" accessibilityLabel="Stop">
              <MaterialCommunityIcons name="close" size={20} color="#94a3b8" />
            </Pressable>
          </GlassSurface>
        </SafeAreaView>
      )}
      {!isVideo && (
        <Modal visible={expanded} animationType="slide" onRequestClose={() => setExpanded(false)}>
          <SafeAreaView style={styles.np}>
            <Pressable style={styles.npDown} onPress={() => setExpanded(false)} hitSlop={12} accessibilityLabel="Collapse">
              <MaterialCommunityIcons name="chevron-down" size={30} color="#dbeafe" />
            </Pressable>
            {item.thumb
              ? <Image source={{ uri: item.thumb }} style={styles.art} />
              : <View style={[styles.art, styles.artEmpty]}>{icon('music-note', 72, false)}</View>}
            <Text style={styles.npTitle} numberOfLines={2}>{item.title}</Text>
            {!!subtitle && <Text style={[styles.npSub, !!failed && styles.subError]} numberOfLines={2}>{subtitle}</Text>}

            {live ? <Text style={styles.liveTag}>LIVE</Text> : (
              <View style={styles.seekWrap}>
                <Pressable style={styles.track} onLayout={(e) => setTrackW(e.nativeEvent.layout.width)}
                  onPress={(e) => seekTo(e.nativeEvent.locationX)} disabled={!seekable} hitSlop={{ top: 14, bottom: 14 }}>
                  <View style={[styles.fill, { width: seekable ? `${Math.min(100, (elapsed / duration) * 100)}%` : '0%' }]} />
                </Pressable>
                <View style={styles.times}>
                  <Text style={styles.time}>{clock(elapsed)}</Text>
                  <Text style={styles.time}>{seekable ? clock(duration) : '--:--'}</Text>
                </View>
              </View>
            )}

            <View style={styles.controls}>
              {queue.active && (
                <Pressable style={styles.ctl} onPress={queue.onLike} accessibilityLabel={queue.liked ? 'Unlike' : 'Like'}>
                  <MaterialCommunityIcons name={queue.liked ? 'heart' : 'heart-outline'} size={24} color={queue.liked ? '#f472b6' : '#dbeafe'} />
                </Pressable>
              )}
              {queue.active && (
                <Pressable style={styles.ctl} onPress={queue.onShuffle} accessibilityLabel="Shuffle">
                  {icon('shuffle-variant', 24, queue.shuffle)}
                </Pressable>
              )}
              {queue.active && (
                <Pressable style={styles.ctl} onPress={queue.onPrevious} disabled={!queue.hasPrevious} accessibilityLabel="Previous track">
                  {icon('skip-previous', 34, queue.hasPrevious)}
                </Pressable>
              )}
              <Pressable style={styles.play} onPress={toggle} accessibilityLabel={playing ? 'Pause' : 'Play'}>
                <MaterialCommunityIcons name={playing ? 'pause' : 'play'} size={38} color="#0f172a" />
              </Pressable>
              {queue.active && (
                <Pressable style={styles.ctl} onPress={() => queue.onNext()} disabled={!queue.hasNext} accessibilityLabel="Next track">
                  {icon('skip-next', 34, queue.hasNext)}
                </Pressable>
              )}
              {queue.active && (
                <Pressable style={styles.ctl} onPress={queue.onRepeat} accessibilityLabel={`Repeat ${queue.repeat}`}>
                  {icon(queue.repeat === 'one' ? 'repeat-once' : 'repeat', 24, queue.repeat !== 'off')}
                </Pressable>
              )}
            </View>

            {queue.active && queue.upNext.length > 0 && (
              <View style={styles.upNext}>
                <Text style={styles.upLabel}>Up next</Text>
                <ScrollView>
                  {queue.upNext.slice(0, 30).map((h, i) => (
                    <Pressable key={`${h.target}:${i}`} style={styles.upRow} onPress={() => queue.onJump(i + 1)}>
                      <Text style={styles.upTitle} numberOfLines={1}>{h.title}</Text>
                      {!!h.subtitle && <Text style={styles.sub} numberOfLines={1}>{h.subtitle}</Text>}
                    </Pressable>
                  ))}
                </ScrollView>
              </View>
            )}
          </SafeAreaView>
        </Modal>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  videoRoot: { ...StyleSheet.absoluteFill, backgroundColor: '#000', zIndex: 60 },
  video: { flex: 1 },
  videoTop: {
    position: 'absolute', top: 0, left: 0, right: 0, flexDirection: 'row',
    alignItems: 'center', paddingHorizontal: 16, paddingTop: 8, gap: 12,
  },
  videoMeta: { flex: 1 },
  closeBtn: { width: 40, height: 40, borderRadius: 20, overflow: 'hidden' },
  closeHit: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  barWrap: { position: 'absolute', left: 0, right: 0, top: 0, paddingHorizontal: 16, paddingTop: 64, zIndex: 40 },
  bar: {
    flexDirection: 'row', alignItems: 'center', gap: 10, borderRadius: 22,
    paddingVertical: 8, paddingHorizontal: 10, overflow: 'hidden', backgroundColor: 'rgba(15, 23, 42, 0.88)',
  },
  thumb: { width: 40, height: 40, borderRadius: 12, backgroundColor: 'rgba(15,23,42,0.6)' },
  barMain: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 10 },
  barText: { flex: 1 },
  np: { flex: 1, backgroundColor: '#0b1020', paddingHorizontal: 28, alignItems: 'center' },
  npDown: { alignSelf: 'flex-start', paddingVertical: 6 },
  art: { width: 260, height: 260, borderRadius: 24, marginTop: 12, backgroundColor: 'rgba(15,23,42,0.6)' },
  artEmpty: { alignItems: 'center', justifyContent: 'center' },
  npTitle: { color: '#f8fafc', fontSize: 20, fontWeight: '600', marginTop: 22, textAlign: 'center' },
  npSub: { color: '#8f9be8', fontSize: 13, marginTop: 4, textAlign: 'center' },
  liveTag: { color: '#f87171', fontSize: 12, fontWeight: '700', letterSpacing: 2, marginTop: 28 },
  seekWrap: { alignSelf: 'stretch', marginTop: 24 },
  track: { height: 4, borderRadius: 2, backgroundColor: 'rgba(148,163,184,0.3)', overflow: 'hidden' },
  fill: { height: 4, backgroundColor: '#8f9be8' },
  times: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 8 },
  time: { color: '#94a3b8', fontSize: 11 },
  controls: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 12, marginTop: 22 },
  ctl: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  play: { width: 68, height: 68, borderRadius: 34, backgroundColor: '#dbeafe', alignItems: 'center', justifyContent: 'center' },
  upNext: { alignSelf: 'stretch', flex: 1, marginTop: 20 },
  upLabel: { color: '#94a3b8', fontSize: 11, letterSpacing: 1, textTransform: 'uppercase', marginBottom: 6 },
  upRow: { paddingVertical: 8 },
  upTitle: { color: '#e2e8f0', fontSize: 13 },
  barBtn: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  title: {
    color: '#f8fafc', fontSize: 13, fontWeight: '500',
    textShadowColor: 'rgba(96, 165, 250, 0.6)', textShadowRadius: 8,
  },
  sub: { color: '#8f9be8', fontSize: 10.5, marginTop: 1 },
  subError: { color: '#f87171' },
});
