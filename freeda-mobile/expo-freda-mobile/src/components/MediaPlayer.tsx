import { useEffect, useRef, useState, type ComponentRef } from 'react';
import { Image, Modal, Pressable, ScrollView, Share, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView, useSafeAreaInsets } from 'react-native-safe-area-context';
import { useEvent } from 'expo';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useVideoPlayer, VideoView, type SubtitleTrack } from 'expo-video';
import * as ScreenOrientation from 'expo-screen-orientation';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { smallThumb, type GatewayClient, type GroupKind, type MediaAnswer, type MediaHit, type MediaItem } from '../lib/gateway';
import type { RepeatMode } from '../hooks/use-media-queue';
import { GlassSurface } from './GlassSurface';
import { AskBar, SongInfoSheet } from './SongInfo';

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
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = String(t % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
};

/** Plays whatever Freeda Desktop resolved. Lives at the top level so sound survives screen changes. */
export function MediaPlayer({ item, onClose, queue, remote, barTop, gateway, current, onAsk, onPlayHit, onPlayHits }: {
  item: MediaItem | null; onClose: () => void; queue: QueueControls;
  /** For AI song info and "ask Freeda"; ``current`` is the queue's song (its page URL keys the info cache). */
  gateway?: GatewayClient | null; current?: MediaHit | null; onAsk?: (r: MediaAnswer) => void;
  /** Play songs picked from a genre in song info. */
  onPlayHit?: (hit: MediaHit) => void; onPlayHits?: (hits: MediaHit[], tag: string, kind: GroupKind) => void;
  remote: { seq: number; action: 'pause' | 'resume' };
  /** Window y where the mini bar sits (just under the app header). */
  barTop?: number;
}) {
  const audio = useAudioPlayer(null, { updateInterval: 100 });
  const audioStatus = useAudioPlayerStatus(audio);
  const video = useVideoPlayer(null);
  const { isPlaying: videoPlaying } = useEvent(video, 'playingChange', { isPlaying: video.playing });
  const { currentTime: videoTime } = useEvent(video, 'timeUpdate', { currentTime: video.currentTime, currentLiveTimestamp: null, currentOffsetFromLive: null, bufferedPosition: 0 });
  const [error, setError] = useState('');
  const [videoOptions, setVideoOptions] = useState(false);
  const [videoRate, setVideoRate] = useState(1);
  const [videoQuality, setVideoQuality] = useState('auto');
  const [videoLoop, setVideoLoop] = useState(false);
  const [videoLiked, setVideoLiked] = useState(false);
  const [videoDisliked, setVideoDisliked] = useState(false);
  const [videoDuration, setVideoDuration] = useState(0);
  const [videoSubtitles, setVideoSubtitles] = useState<SubtitleTrack[]>([]);
  const [videoFullscreen, setVideoFullscreen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [trackW, setTrackW] = useState(0);
  const [scrub, setScrub] = useState<number | null>(null);
  const seekRef = useRef<ComponentRef<typeof View>>(null);
  const seekLeft = useRef(0);
  const scrubRef = useRef<number | null>(null);
  const seekSequence = useRef(0);
  const [infoFor, setInfoFor] = useState<MediaHit | null>(null);
  const { width: screenW, height: screenH } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const finished = useRef(false);
  const loadedVideoSource = useRef<string | null>(null);

  const isVideo = item?.kind === 'video' || item?.kind === 'movie';
  const videoSourceKey = current?.target || item?.shareUrl || item?.url || null;
  const selectedQuality = item?.qualities?.find((quality) => quality.id === videoQuality);
  const pairedAudioUrl = videoQuality === 'auto' || !selectedQuality
    ? item?.audio
    : selectedQuality.audio;

  useEffect(() => {
    if (!isVideo || !videoFullscreen) {
      void ScreenOrientation.unlockAsync().catch(() => {});
      return;
    }
    void ScreenOrientation.lockAsync(ScreenOrientation.OrientationLock.LANDSCAPE).catch(() => {});
    return () => { void ScreenOrientation.unlockAsync().catch(() => {}); };
  }, [isVideo, videoFullscreen]);

  useEffect(() => {
    setAudioModeAsync({ playsInSilentMode: true, shouldPlayInBackground: true, interruptionMode: 'doNotMix' })
      .catch(() => {});
    // Background video needs both the native config-plugin capability and
    // this per-player opt-in. Keep media controls available on the lock screen.
    video.staysActiveInBackground = true; // eslint-disable-line react-hooks/immutability
    video.showNowPlayingNotification = true;
  }, [video]);

  useEffect(() => {
    try {
      if (!item) {
        audio.pause();
        video.pause();
        return;
      }
      if (isVideo) {
        audio.pause();
        video.timeUpdateEventInterval = 0.5; // eslint-disable-line react-hooks/immutability
        video.replace({ uri: item.url, headers: HEADERS, contentType: item.hls ? 'hls' : 'auto' });
        video.play();
        if (item.audio) {
          // The resolver leaves this empty for muxed video formats, so we only
          // start a second player when the selected video is video-only.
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

  useEffect(() => {
    if (isVideo) {
      // expo-video exposes playbackRate and loop as mutable native player settings.
      video.playbackRate = videoRate; // eslint-disable-line react-hooks/immutability
      video.loop = videoLoop;
    }
  }, [isVideo, video, videoRate, videoLoop]);

  useEffect(() => {
    if (!isVideo) return;
    const sub = video.addListener('sourceLoad', (e) => {
      setVideoDuration(e.duration || 0);
      setVideoSubtitles(e.availableSubtitleTracks || []);
      // A manual quality change also loads a new source. Reset per-video
      // settings only when the queue moves to a different video.
      if (loadedVideoSource.current !== videoSourceKey) {
        loadedVideoSource.current = videoSourceKey;
        setVideoRate(1); setVideoQuality('auto');
        setVideoDisliked(false); setVideoOptions(false);
      }
    });
    return () => sub.remove();
  }, [isVideo, video, videoSourceKey]);

  useEffect(() => {
    if (!isVideo || !gateway || !item) return;
    const target = current?.target || item.shareUrl || item.url;
    gateway.videoPlaylist('Liked').then((items) => setVideoLiked(items.some((h) => h.target === target))).catch(() => {});
  }, [gateway, isVideo, item, current?.target]);

  // Some resolutions are video-only and need a paired audio stream. Muxed
  // resolutions must not restart the previous paired audio track.
  useEffect(() => {
    if (!isVideo || !pairedAudioUrl) {
      if (isVideo) audio.pause();
      return;
    }
    if (videoPlaying) audio.play(); else audio.pause();
  }, [isVideo, videoPlaying, pairedAudioUrl, audio]);

  // Freeda's voice commands: pause/resume the current player.
  useEffect(() => {
    if (!remote.seq) return;
    const go = remote.action === 'resume';
    try {
      if (isVideo) { if (go) video.play(); else video.pause(); }
      else if (go) audio.play(); else audio.pause();
    } catch {}
  }, [remote.seq]); // eslint-disable-line react-hooks/exhaustive-deps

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

  useEffect(() => {
    if (!isVideo) return;
    const sub = video.addListener('playToEnd', () => {
      if (!queue.active) return;
      if (queue.repeat === 'one') {
        // expo-video exposes currentTime as the seek control for its player.
        video.currentTime = 0; // eslint-disable-line react-hooks/immutability
        video.play();
      } else queue.onNext(true);
    });
    return () => sub.remove();
  }, [isVideo, video, queue.active, queue.repeat, queue.onNext]);

  if (!item) return null;

  const live = item.kind === 'radio';
  const songHit: MediaHit = current ?? { title: item.title, subtitle: item.subtitle, thumb: item.thumb, target: item.shareUrl || item.url, duration: 0 };
  const toggleVideoLike = async () => {
    if (!gateway) { setVideoLiked((v) => !v); return; }
    try {
      if (videoLiked) { await gateway.videoPlaylistRemove('Liked', songHit.target); setVideoLiked(false); }
      else { await gateway.videoPlaylistAdd('Liked', songHit); setVideoLiked(true); }
    } catch (e: any) { setError(e?.message || 'Could not update Liked videos'); }
  };
  const duration = audioStatus.duration || 0;
  const elapsed = audioStatus.currentTime || 0;
  const seekable = !isVideo && !live && duration > 0;
  const fracAt = (pageX: number) => (trackW > 0 ? Math.max(0, Math.min(1, (pageX - seekLeft.current) / trackW)) : 0);
  const updateScrub = (pageX: number) => {
    seekSequence.current++;
    const next = fracAt(pageX);
    scrubRef.current = next;
    setScrub(next);
  };
  const finishScrub = () => {
    const at = scrubRef.current;
    if (at === null || !seekable) return;
    const sequence = ++seekSequence.current;
    void audio.seekTo(at * duration).then(() => {
      // Keep the finger position visible until native playback catches up.
      setTimeout(() => {
        if (seekSequence.current !== sequence) return;
        scrubRef.current = null;
        setScrub(null);
      }, 250);
    }).catch((e: any) => {
      if (seekSequence.current !== sequence) return;
      scrubRef.current = null; setScrub(null);
      setError(e?.message || 'Could not seek in this track');
    });
  };
  const progress = scrub ?? (seekable ? Math.min(1, elapsed / duration) : 0);
  const shownTime = scrub !== null ? scrub * duration : elapsed;
  const art = Math.min(screenW - 64, screenH * 0.38, 340);

  const failed = audioStatus.error ? String(audioStatus.error) : (queue.error || error);
  const playing = isVideo ? videoPlaying : audioStatus.playing;
  const toggle = () => {
    if (isVideo) { if (videoPlaying) video.pause(); else video.play(); }
    else if (audioStatus.playing) audio.pause();
    else audio.play();
  };
  const seekVideo = (to: number) => { video.currentTime = to; }; // eslint-disable-line react-hooks/immutability
  const selectQuality = (quality?: NonNullable<MediaItem['qualities']>[number]) => {
    const at = video.currentTime;
    const wasPlaying = video.playing;
    setVideoQuality(quality?.id || 'auto');
    video.replace({ uri: quality?.url || item.url, headers: HEADERS,
      contentType: quality ? 'auto' : (item.hls ? 'hls' : 'auto') });
    const audioUrl = quality ? quality.audio : item.audio;
    if (audioUrl) {
      audio.replace({ uri: audioUrl, headers: HEADERS });
      audio.seekTo(at);
      if (wasPlaying) audio.play(); else audio.pause();
    } else {
      audio.pause();
    }
    seekVideo(at);
    if (wasPlaying) video.play();
  };
  const selectSubtitle = (track: SubtitleTrack | null) => { video.subtitleTrack = track; }; // eslint-disable-line react-hooks/immutability
  const close = () => { setError(''); setVideoFullscreen(false); onClose(); };
  const subtitle = failed ? `Couldn't play: ${failed}`
    : (queue.loading || (audioStatus.isBuffering && !playing) ? 'Buffering…' : item.subtitle);
  const icon = (name: any, size: number, on = true) => (
    <MaterialCommunityIcons name={name} size={size} color={on ? '#dbeafe' : '#475569'} />
  );

  return (
    <>
      {isVideo && (
        <>
        {!videoFullscreen && <Pressable style={styles.videoScrim} onPress={close} accessibilityLabel="Close video player" />}
        <View style={[styles.videoRoot, videoFullscreen ? styles.videoFull : styles.videoMedium]}>
          <VideoView player={video} style={styles.video} contentFit="contain" nativeControls
            fullscreenOptions={{ enable: true, orientation: 'landscape' }} allowsPictureInPicture
            onFullscreenEnter={() => { setVideoFullscreen(true); setError(''); }}
            onFullscreenExit={() => setVideoFullscreen(false)} />
          <SafeAreaView style={styles.videoTop} pointerEvents="box-none">
            <View style={styles.videoMeta} pointerEvents="none">
              <Text style={styles.title} numberOfLines={1}>{item.title}</Text>
              {!!subtitle && <Text style={styles.sub} numberOfLines={1}>{subtitle}</Text>}
            </View>
            <GlassSurface style={styles.closeBtn}>
              <Pressable style={styles.closeHit} onPress={() => setVideoFullscreen((v) => !v)} accessibilityRole="button" accessibilityLabel={videoFullscreen ? 'Exit fullscreen' : 'Enter fullscreen'}>
                <MaterialCommunityIcons name={videoFullscreen ? 'fullscreen-exit' : 'fullscreen'} size={20} color="#dbeafe" />
              </Pressable>
            </GlassSurface>
            <GlassSurface style={styles.closeBtn}>
              <Pressable style={styles.closeHit} onPress={close} accessibilityRole="button" accessibilityLabel="Close video">
                <MaterialCommunityIcons name="close" size={20} color="#dbeafe" />
              </Pressable>
            </GlassSurface>
          </SafeAreaView>
          <View style={styles.videoControls}>
            <View style={styles.videoSeekRow}>
              <Text style={styles.videoTime}>{clock(videoTime || 0)}</Text>
              <View style={styles.videoProgress}>
                <View style={[styles.videoProgressFill, { width: `${videoDuration ? Math.min(100, (videoTime || 0) / videoDuration * 100) : 0}%` }]} />
              </View>
              <Text style={styles.videoTime}>{clock(videoDuration)}</Text>
            </View>
            <View style={styles.videoActionRow}>
              <Pressable onPress={() => seekVideo(Math.max(0, video.currentTime - 10))} style={styles.videoAction} accessibilityLabel="Back 10 seconds">
                <MaterialCommunityIcons name="rewind-10" size={25} color="#f8fafc" />
              </Pressable>
              <Pressable onPress={toggle} style={styles.videoPlay} accessibilityLabel={playing ? 'Pause video' : 'Play video'}>
                <MaterialCommunityIcons name={playing ? 'pause' : 'play'} size={29} color="#0f172a" />
              </Pressable>
              <Pressable onPress={() => seekVideo(Math.min(video.duration || Infinity, video.currentTime + 10))} style={styles.videoAction} accessibilityLabel="Forward 10 seconds">
                <MaterialCommunityIcons name="fast-forward-10" size={25} color="#f8fafc" />
              </Pressable>
              <View style={styles.videoActionSpacer} />
              <Pressable onPress={() => { void toggleVideoLike(); setVideoDisliked(false); }} style={styles.videoAction} accessibilityLabel={videoLiked ? 'Unlike video' : 'Like video'}>
                <MaterialCommunityIcons name={videoLiked ? 'thumb-up' : 'thumb-up-outline'} size={21} color={videoLiked ? '#a5b4fc' : '#f8fafc'} />
              </Pressable>
              <Pressable onPress={() => { setVideoDisliked((v) => !v); setVideoLiked(false); }} style={styles.videoAction} accessibilityLabel="Dislike video">
                <MaterialCommunityIcons name={videoDisliked ? 'thumb-down' : 'thumb-down-outline'} size={21} color={videoDisliked ? '#a5b4fc' : '#f8fafc'} />
              </Pressable>
              <Pressable onPress={() => void Share.share({ message: `${item.title}\n${item.shareUrl || item.url}`, url: item.shareUrl || item.url })} style={styles.videoAction} accessibilityLabel="Share video">
                <MaterialCommunityIcons name="share-variant" size={21} color="#f8fafc" />
              </Pressable>
              <Pressable onPress={() => setVideoOptions((v) => !v)} style={styles.videoAction} accessibilityLabel="Video settings">
                <MaterialCommunityIcons name="cog-outline" size={22} color="#f8fafc" />
              </Pressable>
            </View>
          </View>
          {videoOptions && (
            <View style={styles.videoOptions}>
              <View style={styles.optionHead}>
                <Text style={styles.optionTitle}>Playback speed</Text>
                <Pressable onPress={() => setVideoLoop((v) => !v)} style={styles.optionToggle}>
                  <MaterialCommunityIcons name={videoLoop ? 'repeat-once' : 'repeat'} size={17} color={videoLoop ? '#a5b4fc' : '#94a3b8'} />
                  <Text style={styles.optionText}>{videoLoop ? 'Loop on' : 'Loop off'}</Text>
                </Pressable>
              </View>
              <View style={styles.optionChoices}>
                {[0.5, 0.75, 1, 1.25, 1.5, 2].map((rate) => (
                  <Pressable key={rate} onPress={() => setVideoRate(rate)} style={[styles.optionChip, videoRate === rate && styles.optionChipOn]}>
                    <Text style={[styles.optionText, videoRate === rate && styles.optionTextOn]}>{rate}×</Text>
                  </Pressable>
                ))}
              </View>
              <>
                <Text style={styles.optionTitle}>Quality</Text>
                {item.qualities?.length ? (
                  <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.optionChoices}>
                    <Pressable onPress={() => selectQuality()} style={[styles.optionChip, videoQuality === 'auto' && styles.optionChipOn]}>
                      <Text style={[styles.optionText, videoQuality === 'auto' && styles.optionTextOn]}>Auto</Text>
                    </Pressable>
                    {item.qualities.map((q) => <Pressable key={q.id} onPress={() => selectQuality(q)} style={[styles.optionChip, videoQuality === q.id && styles.optionChipOn]}>
                      <Text style={[styles.optionText, videoQuality === q.id && styles.optionTextOn]}>{q.label}</Text>
                    </Pressable>)}
                  </ScrollView>
                ) : (
                  <Text style={styles.optionText}>No alternate qualities are available for this video.</Text>
                )}
              </>
              {videoSubtitles.length > 0 && <>
                <Text style={styles.optionTitle}>Captions</Text>
                <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.optionChoices}>
                  <Pressable onPress={() => selectSubtitle(null)} style={[styles.optionChip, !video.subtitleTrack && styles.optionChipOn]}>
                    <Text style={[styles.optionText, !video.subtitleTrack && styles.optionTextOn]}>Off</Text>
                  </Pressable>
                  {videoSubtitles.map((track, i) => <Pressable key={`${track.id}:${i}`} onPress={() => selectSubtitle(track)} style={[styles.optionChip, video.subtitleTrack?.id === track.id && styles.optionChipOn]}>
                    <Text style={[styles.optionText, video.subtitleTrack?.id === track.id && styles.optionTextOn]}>{track.label || track.language || `Caption ${i + 1}`}</Text>
                  </Pressable>)}
                </ScrollView>
              </>}
            </View>
          )}
        </View>
        </>
      )}
      {!isVideo && (
        <View style={[styles.barWrap, { top: barTop ?? insets.top + 64 }]} pointerEvents="box-none">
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
            {!live && (
              <View style={styles.barLine} pointerEvents="none">
                <View style={[styles.barFill, { width: `${progress * 100}%` }]} />
              </View>
            )}
          </GlassSurface>
        </View>
      )}
      {!isVideo && (
        <Modal visible={expanded} animationType="slide" presentationStyle="pageSheet"
          onRequestClose={() => setExpanded(false)}>
          <View style={styles.np}>
            {!!item.thumb && <Image source={{ uri: item.thumb }} style={styles.backdrop} blurRadius={60} />}
            <View style={styles.backdropShade} />
            <ScrollView contentContainerStyle={styles.npContent} showsVerticalScrollIndicator={false}>
              <Pressable style={styles.npGrab} onPress={() => setExpanded(false)} hitSlop={16} accessibilityLabel="Collapse">
                <View style={styles.grabber} />
              </Pressable>
              <Text style={styles.npFrom}>{queue.active ? 'PLAYING FROM YOUR QUEUE' : live ? 'LIVE RADIO' : 'NOW PLAYING'}</Text>
              {item.thumb
                ? <Image source={{ uri: item.thumb }} style={[styles.art, { width: art, height: art }]} />
                : <View style={[styles.art, styles.artEmpty, { width: art, height: art }]}>{icon('music-note', 72, false)}</View>}

              <View style={styles.npMeta}>
                <View style={styles.flex}>
                  <Text style={styles.npTitle} numberOfLines={2}>{item.title}</Text>
                  {!!subtitle && <Text style={[styles.npSub, !!failed && styles.subError]} numberOfLines={1}>{subtitle}</Text>}
                </View>
                {!live && !!gateway && (
                  <Pressable onPress={() => setInfoFor(songHit)} hitSlop={12} style={styles.infoBtn} accessibilityLabel="Song info">
                    <MaterialCommunityIcons name="information-outline" size={27} color="#e2e8f0" />
                  </Pressable>
                )}
                {queue.active && (
                  <Pressable onPress={queue.onLike} hitSlop={12} accessibilityLabel={queue.liked ? 'Unlike' : 'Like'}>
                    <MaterialCommunityIcons name={queue.liked ? 'heart' : 'heart-outline'} size={28}
                      color={queue.liked ? '#f472b6' : '#e2e8f0'} />
                  </Pressable>
                )}
              </View>

              {live ? <Text style={styles.liveTag}>● LIVE</Text> : (
                <View style={styles.seekWrap}>
                  <View ref={seekRef} style={styles.seekHit} onLayout={(e) => {
                    setTrackW(e.nativeEvent.layout.width);
                    seekRef.current?.measureInWindow((x, _y, width) => { seekLeft.current = x; setTrackW(width); });
                  }}
                    onStartShouldSetResponder={() => seekable} onMoveShouldSetResponder={() => seekable}
                    onResponderTerminationRequest={() => false}
                    onResponderGrant={(e) => updateScrub(e.nativeEvent.pageX)}
                    onResponderMove={(e) => updateScrub(e.nativeEvent.pageX)}
                    onResponderRelease={finishScrub}
                    onResponderTerminate={() => { seekSequence.current++; scrubRef.current = null; setScrub(null); }}>
                    <View style={styles.track} pointerEvents="none">
                      <View style={[styles.fill, { width: `${progress * 100}%` }]} />
                    </View>
                    {seekable && (
                      <View pointerEvents="none"
                        style={[styles.knob, scrub !== null && styles.knobOn, { left: Math.max(0, progress * trackW - (scrub !== null ? 8 : 6)) }]} />
                    )}
                  </View>
                  <View style={styles.times}>
                    <Text style={styles.time}>{clock(shownTime)}</Text>
                    <Text style={styles.time}>{seekable ? `-${clock(Math.max(0, duration - shownTime))}` : '--:--'}</Text>
                  </View>
                </View>
              )}

              <View style={styles.controls}>
                {queue.active ? (
                  <Pressable style={styles.ctl} onPress={queue.onShuffle} accessibilityLabel="Shuffle">
                    {icon('shuffle-variant', 24, queue.shuffle)}
                    {queue.shuffle && <View style={styles.dot} />}
                  </Pressable>
                ) : <View style={styles.ctl} />}
                <Pressable style={styles.ctl} onPress={queue.onPrevious} disabled={!queue.active || !queue.hasPrevious} accessibilityLabel="Previous track">
                  {icon('skip-previous', 40, queue.active && queue.hasPrevious)}
                </Pressable>
                <Pressable style={({ pressed }) => [styles.play, pressed && { transform: [{ scale: 0.94 }] }]}
                  onPress={toggle} accessibilityLabel={playing ? 'Pause' : 'Play'}>
                  <MaterialCommunityIcons name={playing ? 'pause' : 'play'} size={40} color="#0f172a" />
                </Pressable>
                <Pressable style={styles.ctl} onPress={() => queue.onNext()} disabled={!queue.active || !queue.hasNext} accessibilityLabel="Next track">
                  {icon('skip-next', 40, queue.active && queue.hasNext)}
                </Pressable>
                {queue.active ? (
                  <Pressable style={styles.ctl} onPress={queue.onRepeat} accessibilityLabel={`Repeat ${queue.repeat}`}>
                    {icon(queue.repeat === 'one' ? 'repeat-once' : 'repeat', 24, queue.repeat !== 'off')}
                    {queue.repeat !== 'off' && <View style={styles.dot} />}
                  </Pressable>
                ) : <View style={styles.ctl} />}
              </View>

              {!!gateway && (
                <AskBar gateway={gateway} kind={live ? 'radio' : 'music'} item={live ? null : songHit}
                  station={live ? item.title : ''} onResult={(r) => onAsk?.(r)}
                  placeholder={live ? 'Ask about this station, or switch…' : 'Ask about this song, or queue more…'} />
              )}

              {queue.active && (
                <View style={styles.upNext}>
                  <Text style={styles.upLabel}>Up next</Text>
                  {queue.upNext.length === 0 && (
                    <Text style={styles.upEmpty}>
                      {queue.repeat === 'all' ? 'The queue starts again after this song.' : 'This is the last song in the queue. Turn on repeat to loop it.'}
                    </Text>
                  )}
                  {queue.upNext.slice(0, 50).map((h, i) => (
                    <Pressable key={`${h.target}:${i}`} onPress={() => queue.onJump(i + 1)}
                      style={({ pressed }) => [styles.upRow, pressed && { opacity: 0.55 }]}>
                      {h.thumb ? <Image source={{ uri: smallThumb(h.thumb) }} style={styles.upThumb} />
                        : <View style={[styles.upThumb, styles.artEmpty]}>{icon('music-note', 16, false)}</View>}
                      <View style={styles.flex}>
                        <Text style={styles.upTitle} numberOfLines={1}>{h.title}</Text>
                        {!!h.subtitle && <Text style={styles.upSub} numberOfLines={1}>{h.subtitle}</Text>}
                      </View>
                      {!!h.duration && <Text style={styles.time}>{clock(h.duration)}</Text>}
                    </Pressable>
                  ))}
                  {queue.upNext.length > 50 && <Text style={styles.upEmpty}>+ {queue.upNext.length - 50} more</Text>}
                </View>
              )}
            </ScrollView>
            <SongInfoSheet gateway={gateway ?? null} hit={infoFor} onClose={() => setInfoFor(null)}
              onPlay={onPlayHit && ((h) => { setInfoFor(null); onPlayHit(h); })}
              onPlayAll={onPlayHits && ((hs, tag, k) => { setInfoFor(null); onPlayHits(hs, tag, k); })} />
          </View>
        </Modal>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  infoBtn: { marginRight: 18 },
  videoScrim: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(2,6,23,0.72)', zIndex: 59 },
  videoRoot: { position: 'absolute', backgroundColor: '#000', zIndex: 60, overflow: 'hidden' },
  videoMedium: { left: '4%', right: '4%', top: '14%', height: '68%', borderRadius: 22, borderWidth: 1, borderColor: 'rgba(199,210,254,0.28)' },
  videoFull: { ...StyleSheet.absoluteFill, borderRadius: 0 },
  video: { flex: 1 },
  videoTop: {
    position: 'absolute', top: 0, left: 0, right: 0, flexDirection: 'row',
    alignItems: 'center', paddingHorizontal: 16, paddingTop: 8, gap: 12,
  },
  videoMeta: { flex: 1 },
  videoControls: { position: 'absolute', left: 0, right: 0, bottom: 0, paddingHorizontal: 16, paddingTop: 30, paddingBottom: 28, backgroundColor: 'rgba(3,7,18,0.56)' },
  videoSeekRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginBottom: 12 },
  videoProgress: { flex: 1, height: 4, borderRadius: 2, backgroundColor: 'rgba(226,232,240,0.35)', overflow: 'hidden' },
  videoProgressFill: { height: '100%', backgroundColor: '#c7d2fe' },
  videoTime: { color: '#e2e8f0', fontSize: 11, fontVariant: ['tabular-nums'] },
  videoActionRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  videoAction: { minWidth: 34, height: 38, alignItems: 'center', justifyContent: 'center' },
  videoActionSpacer: { flex: 1 },
  videoPlay: { width: 40, height: 40, borderRadius: 20, backgroundColor: '#e2e8f0', alignItems: 'center', justifyContent: 'center' },
  videoOptions: { position: 'absolute', right: 16, bottom: 110, width: '86%', maxWidth: 360, backgroundColor: 'rgba(12,18,36,0.97)', borderRadius: 16, padding: 14, gap: 12, borderWidth: 1, borderColor: 'rgba(143,155,232,0.35)' },
  optionHead: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  optionTitle: { color: '#cbd5e1', fontSize: 12, fontWeight: '600' },
  optionChoices: { flexDirection: 'row', alignItems: 'center', gap: 7 },
  optionChip: { paddingHorizontal: 10, paddingVertical: 7, borderRadius: 14, backgroundColor: 'rgba(148,163,184,0.13)' },
  optionChipOn: { backgroundColor: '#a5b4fc' },
  optionToggle: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  optionText: { color: '#cbd5e1', fontSize: 12 },
  optionTextOn: { color: '#0f172a', fontWeight: '700' },
  closeBtn: { width: 40, height: 40, borderRadius: 20, overflow: 'hidden' },
  closeHit: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  barWrap: { position: 'absolute', left: 0, right: 0, paddingHorizontal: 16, zIndex: 40 },
  bar: {
    flexDirection: 'row', alignItems: 'center', gap: 10, borderRadius: 22,
    paddingVertical: 8, paddingHorizontal: 10, overflow: 'hidden', backgroundColor: 'rgba(15, 23, 42, 0.88)',
  },
  thumb: { width: 40, height: 40, borderRadius: 12, backgroundColor: 'rgba(15,23,42,0.6)' },
  barMain: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 10 },
  barText: { flex: 1 },
  barLine: { position: 'absolute', left: 14, right: 14, bottom: 0, height: 2, borderRadius: 1, backgroundColor: 'rgba(148,163,184,0.18)' },
  barFill: { height: 2, borderRadius: 1, backgroundColor: '#8f9be8' },
  np: { flex: 1, backgroundColor: '#0b1020' },
  backdrop: { ...StyleSheet.absoluteFill, opacity: 0.55 },
  backdropShade: { ...StyleSheet.absoluteFill, backgroundColor: 'rgba(8, 12, 28, 0.62)' },
  npContent: { paddingHorizontal: 28, paddingBottom: 48, alignItems: 'center' },
  npGrab: { paddingTop: 10, paddingBottom: 6, alignSelf: 'stretch', alignItems: 'center' },
  grabber: { width: 40, height: 5, borderRadius: 3, backgroundColor: 'rgba(226,232,240,0.35)' },
  npFrom: { color: '#94a3b8', fontSize: 10.5, fontWeight: '600', letterSpacing: 1.4, marginTop: 8 },
  art: {
    borderRadius: 18, marginTop: 22, backgroundColor: 'rgba(15,23,42,0.6)',
    shadowColor: '#000', shadowOpacity: 0.5, shadowRadius: 24, shadowOffset: { width: 0, height: 12 },
  },
  artEmpty: { alignItems: 'center', justifyContent: 'center' },
  npMeta: { flexDirection: 'row', alignItems: 'center', gap: 14, alignSelf: 'stretch', marginTop: 28 },
  flex: { flex: 1 },
  npTitle: { color: '#f8fafc', fontSize: 21, fontWeight: '700' },
  npSub: { color: '#a5b4fc', fontSize: 15, marginTop: 4 },
  liveTag: { color: '#f87171', fontSize: 12, fontWeight: '700', letterSpacing: 2, marginTop: 28, alignSelf: 'flex-start' },
  seekWrap: { alignSelf: 'stretch', marginTop: 22 },
  seekHit: { height: 24, justifyContent: 'center' },
  track: { height: 4, borderRadius: 2, backgroundColor: 'rgba(148,163,184,0.28)', overflow: 'hidden' },
  fill: { height: 4, backgroundColor: '#e2e8f0' },
  knob: { position: 'absolute', width: 12, height: 12, borderRadius: 6, backgroundColor: '#f8fafc' },
  knobOn: { width: 16, height: 16, borderRadius: 8 },
  times: { flexDirection: 'row', justifyContent: 'space-between', marginTop: 4 },
  time: { color: '#94a3b8', fontSize: 11.5, fontVariant: ['tabular-nums'] },
  controls: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', alignSelf: 'stretch', marginTop: 18 },
  ctl: { width: 52, height: 52, alignItems: 'center', justifyContent: 'center' },
  dot: { position: 'absolute', bottom: 6, width: 4, height: 4, borderRadius: 2, backgroundColor: '#8f9be8' },
  play: {
    width: 76, height: 76, borderRadius: 38, backgroundColor: '#f1f5f9', alignItems: 'center', justifyContent: 'center',
    shadowColor: '#8f9be8', shadowOpacity: 0.5, shadowRadius: 18, shadowOffset: { width: 0, height: 0 },
  },
  upNext: { alignSelf: 'stretch', marginTop: 34 },
  upLabel: { color: '#f8fafc', fontSize: 17, fontWeight: '700', marginBottom: 8 },
  upEmpty: { color: '#64748b', fontSize: 13, paddingVertical: 8, lineHeight: 18 },
  upRow: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 7 },
  upThumb: { width: 44, height: 44, borderRadius: 7, backgroundColor: 'rgba(30,41,59,0.8)' },
  upTitle: { color: '#e2e8f0', fontSize: 14.5 },
  upSub: { color: '#64748b', fontSize: 12.5, marginTop: 2 },
  barBtn: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  title: {
    color: '#f8fafc', fontSize: 13, fontWeight: '500',
    textShadowColor: 'rgba(96, 165, 250, 0.6)', textShadowRadius: 8,
  },
  sub: { color: '#8f9be8', fontSize: 10.5, marginTop: 1 },
  subError: { color: '#f87171' },
});
