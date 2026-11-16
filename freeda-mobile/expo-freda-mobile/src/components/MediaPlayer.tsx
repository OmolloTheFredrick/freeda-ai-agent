import { useEffect, useState } from 'react';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { useEvent } from 'expo';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useVideoPlayer, VideoView } from 'expo-video';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import type { MediaItem } from '../lib/gateway';
import { GlassSurface } from './GlassSurface';

// Some radio/video CDNs reject the platform's default player agent.
const HEADERS = { 'User-Agent': 'FreedaMobile/1.0' };

/** Plays whatever the Mac resolved. Lives at the top level so sound survives screen changes. */
export function MediaPlayer({ item, onClose }: { item: MediaItem | null; onClose: () => void }) {
  const audio = useAudioPlayer(null, { updateInterval: 500 });
  const audioStatus = useAudioPlayerStatus(audio);
  const video = useVideoPlayer(null);
  const { isPlaying: videoPlaying } = useEvent(video, 'playingChange', { isPlaying: video.playing });
  const [error, setError] = useState('');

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

  if (!item) return null;

  const failed = audioStatus.error ? String(audioStatus.error) : error;
  const playing = isVideo ? videoPlaying : audioStatus.playing;
  const toggle = () => {
    if (isVideo) { if (videoPlaying) video.pause(); else video.play(); }
    else if (audioStatus.playing) audio.pause();
    else audio.play();
  };
  const close = () => { setError(''); onClose(); };
  const subtitle = failed ? `Couldn't play: ${failed}`
    : (audioStatus.isBuffering && !playing ? 'Buffering…' : item.subtitle);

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
            {!!item.thumb && <Image source={{ uri: item.thumb }} style={styles.thumb} />}
            <View style={styles.barText}>
              <Text style={styles.title} numberOfLines={1}>{item.title}</Text>
              {!!subtitle && <Text style={[styles.sub, !!failed && styles.subError]} numberOfLines={1}>{subtitle}</Text>}
            </View>
            <Pressable style={styles.barBtn} onPress={toggle} accessibilityRole="button" accessibilityLabel={playing ? 'Pause' : 'Play'}>
              <MaterialCommunityIcons name={playing ? 'pause' : 'play'} size={24} color="#dbeafe" />
            </Pressable>
            <Pressable style={styles.barBtn} onPress={close} accessibilityRole="button" accessibilityLabel="Stop">
              <MaterialCommunityIcons name="close" size={20} color="#94a3b8" />
            </Pressable>
          </GlassSurface>
        </SafeAreaView>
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
  barText: { flex: 1 },
  barBtn: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  title: {
    color: '#f8fafc', fontSize: 13, fontWeight: '500',
    textShadowColor: 'rgba(96, 165, 250, 0.6)', textShadowRadius: 8,
  },
  sub: { color: '#8f9be8', fontSize: 10.5, marginTop: 1 },
  subError: { color: '#f87171' },
});
