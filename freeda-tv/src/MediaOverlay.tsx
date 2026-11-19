import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, Pressable, StyleSheet, Text, TouchableOpacity, useTVEventHandler, View } from 'react-native';
import { useEvent } from 'expo';
import { setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useVideoPlayer, VideoView, type VideoPlayer, type VideoSource } from 'expo-video';
import { PlayGlyph } from './PlayGlyph';
import { addMusicPlaylist, addMusicQueue, addVideoPlaylist, addVideoQueue, musicLibrary, musicPlaylist, musicQueue, setMusicQueue, setVideoQueue, songInfo, toggleMusicLike, toggleVideoLike, videoLibrary, videoPlaylist, videoQueue, type ResolvedMedia, type SharedVideoItem } from './mediaGateway';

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
  /** Optional position (milliseconds) to resume after opening a deep link. */
  positionMs?: number;
  loading?: boolean;
  loadingError?: string;
  target?: string;
  qualities?: ResolvedMedia['qualities'];
  onPlayTarget?: (target: string, title: string, subtitle?: string, thumb?: string) => void;
  onClose: () => void;
};

// Same reason as RadioWidget: some CDNs reject media3's default OkHttp agent.
const USER_AGENT = 'FreedaTV/1.0 (Android TV; ExoPlayer)';

function describeError(error: unknown): string {
  return String((error as Error)?.message ?? error);
}

function replaceVideo(player: VideoPlayer, source: VideoSource) {
  return player.replaceAsync(source);
}

function seekVideo(player: VideoPlayer, seconds: number) {
  player.currentTime = seconds;
}

function setVideoRate(player: VideoPlayer, rate: number) {
  player.playbackRate = rate;
}

function seekAudio(player: ReturnType<typeof useAudioPlayer>, seconds: number) {
  player.seekTo(seconds);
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
  target,
  onPlayTarget,
  onClose,
}: Omit<MediaOverlayProps, 'kind' | 'audioUrl' | 'hls'>) {
  const [focused, setFocused] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [queue, setQueue] = useState<SharedVideoItem[]>([]);
  const [queueIndex, setQueueIndex] = useState(-1);
  const [liked, setLiked] = useState(false);
  const [infoText, setInfoText] = useState('');
  const [infoLoading, setInfoLoading] = useState(false);

  const player = useAudioPlayer(null, { updateInterval: 500 });
  const playback = useAudioPlayerStatus(player);
  const isPlaying = playback.playing === true;

  useEffect(() => {
    let live = true;
    musicQueue().then((q) => {
      if (!live) return;
      setQueue(q.items || []);
      const index = (q.items || []).findIndex((entry) => entry.target === target);
      setQueueIndex(index >= 0 ? index : q.index ?? -1);
      if (index >= 0) void setMusicQueue(q.items, index).catch(() => {});
    }).catch(() => {});
    musicPlaylist('Liked').then((saved) => {
      if (live) setLiked((saved.items || []).some((entry) => entry.target === target));
    }).catch(() => {});
    return () => { live = false; };
  }, [target]);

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

  const playQueueItem = (index: number) => {
    const item = queue[index];
    if (!item?.target || !onPlayTarget) return;
    setQueueIndex(index);
    void setMusicQueue(queue, index).catch(() => {});
    onPlayTarget(item.target, item.title || 'Freeda Music', item.subtitle, item.thumb);
  };
  const like = async () => {
    if (!target) return;
    try { setLiked((await toggleMusicLike({ target, title, subtitle, thumb, url })).liked); }
    catch (error) { setActionError(describeError(error)); }
  };
  const addToQueue = async () => {
    if (!target) return;
    try { setQueue((await addMusicQueue([{ target, title, subtitle, thumb, url }])).items); }
    catch (error) { setActionError(describeError(error)); }
  };
  const addToPlaylist = async () => {
    if (!target) return;
    try {
      const library = await musicLibrary();
      const playlist = library.playlists.find((list) => list.name !== 'Liked');
      if (playlist) await addMusicPlaylist(playlist.name, { target, title, subtitle, thumb, url });
      else setActionError('Create a music playlist on another device first.');
    } catch (error) { setActionError(describeError(error)); }
  };
  const loadInfo = async () => {
    if (!target) return;
    setInfoLoading(true);
    try {
      const result = await songInfo({ target, title, subtitle, thumb, url });
      const info = result.info || {};
      setInfoText(String(info.summary || info.story || info.artist_bio || info.album_info || 'Song notes saved in the shared library.'));
    } catch (error) { setActionError(describeError(error)); }
    finally { setInfoLoading(false); }
  };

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
            {actionError || (infoText || (subtitle ? `${subtitle} · ${status}` : status))}
          </Text>
        </View>
        <View style={styles.controls}>
          <AudioAction label="Previous track" disabled={queueIndex <= 0} onPress={() => playQueueItem(queueIndex - 1)}>|◀</AudioAction>
          <TouchableOpacity
            style={[styles.play, focused && styles.playFocused, isPlaying && styles.playActive, !url && { opacity: 0.55 }]}
            onPress={toggle}
            onFocus={() => setFocused(true)}
            onBlur={() => setFocused(false)}
            hasTVPreferredFocus
            accessibilityLabel={isPlaying ? 'Pause' : 'Play'}
            disabled={!url}
          >
            <PlayGlyph playing={isPlaying} />
          </TouchableOpacity>
          <AudioAction label="Next track" disabled={queueIndex < 0 || queueIndex >= queue.length - 1} onPress={() => playQueueItem(queueIndex + 1)}>▶|</AudioAction>
          <AudioAction label={liked ? 'Unlike song' : 'Like song'} onPress={() => void like()}>{liked ? '♥' : '♡'}</AudioAction>
          <AudioAction label="Add song to shared queue" onPress={() => void addToQueue()}>+Q</AudioAction>
          <AudioAction label="Add song to playlist" onPress={() => void addToPlaylist()}>LIST</AudioAction>
          <AudioAction label="Show song information" onPress={() => void loadInfo()}>{infoLoading ? '…' : 'INFO'}</AudioAction>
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
  positionMs,
  loading,
  loadingError,
  target,
  qualities,
  onPlayTarget,
  onClose,
}: Omit<MediaOverlayProps, 'kind' | 'thumb'>) {
  const [focused, setFocused] = useState(false);
  const [controlsVisible, setControlsVisible] = useState(true);
  const controlsTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [queue, setQueue] = useState<SharedVideoItem[]>([]);
  const [queueIndex, setQueueIndex] = useState(-1);
  const [liked, setLiked] = useState(false);
  const [qualityIndex, setQualityIndex] = useState(-1);
  const [speedIndex, setSpeedIndex] = useState(2);
  const [fullscreen, setFullscreen] = useState(false);
  const [seekWidth, setSeekWidth] = useState(0);
  const player = useVideoPlayer(null, (p) => { p.loop = false; });
  const companion = useAudioPlayer(null, { updateInterval: 500 });
  const companionStatus = useAudioPlayerStatus(companion);
  const { isPlaying } = useEvent(player, 'playingChange', { isPlaying: player.playing });
  const { status } = useEvent(player, 'statusChange', { status: player.status });

  const scheduleHide = useCallback(() => {
    if (controlsTimer.current) clearTimeout(controlsTimer.current);
    controlsTimer.current = setTimeout(() => setControlsVisible(false), 4500);
  }, []);
  const revealControls = useCallback(() => {
    setControlsVisible(true);
    scheduleHide();
  }, [scheduleHide]);

  useEffect(() => {
    let live = true;
    videoQueue().then((q) => {
      if (!live) return;
      setQueue(q.items || []);
      const i = (q.items || []).findIndex((entry) => entry.target === target);
      setQueueIndex(i >= 0 ? i : q.index ?? -1);
      if (i >= 0) void setVideoQueue(q.items, i).catch(() => {});
    }).catch(() => {});
    videoPlaylist('Liked').then((saved) => {
      if (live) setLiked((saved.items || []).some((entry) => entry.target === target));
    }).catch(() => {});
    return () => { live = false; };
  }, [target]);

  useEffect(() => {
    const timer = setInterval(() => {
      setCurrentTime(player.currentTime || 0);
      setDuration(player.duration || 0);
    }, 500);
    return () => clearInterval(timer);
  }, [player]);

  const seekBy = useCallback((delta: number) => {
    if (!duration) return;
    seekVideo(player, Math.max(0, Math.min(duration, (player.currentTime || 0) + delta)));
    revealControls();
  }, [duration, player, revealControls]);

  const playQueueItem = useCallback((at: number) => {
    const item = queue[at];
    if (!item?.target || !onPlayTarget) return;
    setQueueIndex(at);
    void setVideoQueue(queue, at).catch(() => {});
    onPlayTarget(item.target, item.title || 'Freeda Video', item.subtitle, item.thumb);
  }, [onPlayTarget, queue]);

  const toggleLike = useCallback(async () => {
    if (!target) return;
    const item = { target, title, subtitle, thumb: '', url };
    try { setLiked((await toggleVideoLike(item)).liked); } catch (error) { setActionError(describeError(error)); }
    revealControls();
  }, [revealControls, subtitle, target, title, url]);

  const addToPlaylist = useCallback(async () => {
    if (!target) return;
    try {
      const library = await videoLibrary();
      const playlist = library.playlists.find((list) => list.name !== 'Liked');
      if (playlist) await addVideoPlaylist(playlist.name, { target, title, subtitle, thumb: '', url });
      else setActionError('Create a video playlist on another device first.');
    } catch (error) { setActionError(describeError(error)); }
    revealControls();
  }, [revealControls, subtitle, target, title, url]);

  const changeQuality = useCallback(() => {
    if (!qualities?.length) return;
    const nextIndex = qualityIndex >= qualities.length - 1 ? -1 : qualityIndex + 1;
    const quality = nextIndex < 0 ? undefined : qualities[nextIndex];
    const at = player.currentTime || 0;
    const playing = player.playing;
    const audio = quality?.audio || '';
    setQualityIndex(nextIndex);
    void replaceVideo(player, { uri: quality?.url || url || '', contentType: 'auto', headers: { 'User-Agent': USER_AGENT } })
      .then(() => {
        if (at > 0) seekVideo(player, at);
        if (audio) {
          companion.replace({ uri: audio, headers: { 'User-Agent': USER_AGENT } });
          seekAudio(companion, at);
          if (playing) companion.play(); else companion.pause();
        } else companion.pause();
        if (playing) player.play();
      })
      .catch((error) => setActionError(describeError(error)));
    revealControls();
  }, [companion, player, qualities, qualityIndex, revealControls, url]);

  const changeSpeed = useCallback(() => {
    const rates = [0.5, 0.75, 1, 1.25, 1.5, 2];
    const next = (speedIndex + 1) % rates.length;
    setSpeedIndex(next);
    setVideoRate(player, rates[next]);
    revealControls();
  }, [player, revealControls, speedIndex]);

  useTVEventHandler((event) => {
    if (event.eventType) revealControls();
  });

  useEffect(() => {
    controlsTimer.current = setTimeout(() => setControlsVisible(false), 4500);
    return () => {
      if (controlsTimer.current) clearTimeout(controlsTimer.current);
    };
  }, []);

  useEffect(() => {
    configureAudio();
  }, []);

  useEffect(() => {
    const start = async () => {
      if (!url) return;
      try {
        await replaceVideo(player, {
          uri: url,
          contentType: hls ? 'hls' : 'auto',
          headers: { 'User-Agent': USER_AGENT },
        });
        if (positionMs && Number.isFinite(positionMs) && positionMs > 0) {
          seekVideo(player, positionMs / 1000);
        }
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
  }, [audioUrl, companion, hls, player, positionMs, url]);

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
  const line = loadingError ? `Couldn't load video: ${loadingError}` : actionError
    ? `Error: ${actionError}`
    : companionError
      ? `Audio error: ${companionError}`
      : status === 'error'
        ? 'Playback error'
      : subtitle || (loading || !url ? 'Preparing your video…' : status === 'loading' ? 'Loading…' : '');

  return (
    <View style={styles.videoRoot}>
      <View style={[styles.videoFrame, fullscreen ? styles.videoFullscreen : styles.videoMedium]}>
        {url ? <VideoView style={styles.video} player={player} contentFit="contain" nativeControls={false} /> : null}
        {(loading || (url && status === 'loading')) && (
          <View style={styles.buffering} pointerEvents="none">
            <ActivityIndicator size="large" color="#8bd2ff" />
            <Text style={styles.bufferingText}>{loading ? 'Finding your stream…' : 'Buffering…'}</Text>
          </View>
        )}
      </View>

      <View
        pointerEvents={controlsVisible ? 'auto' : 'none'}
        style={[styles.videoTop, !controlsVisible && styles.videoChromeHidden]}
      >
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

      <View
        pointerEvents={controlsVisible ? 'auto' : 'none'}
        style={[styles.videoControls, !controlsVisible && styles.videoChromeHidden]}
      >
        <View style={styles.controlColumn}>
          <View style={styles.seekRow}>
            <Text style={styles.timeText}>{formatTime(currentTime)}</Text>
            <Pressable focusable accessibilityRole="adjustable" accessibilityLabel="Seek video" onLayout={(event) => setSeekWidth(event.nativeEvent.layout.width)} onPress={(event) => {
              const fraction = Math.max(0, Math.min(1, event.nativeEvent.locationX / Math.max(1, seekWidth)));
              if (duration) seekVideo(player, duration * fraction);
              revealControls();
            }} style={styles.seekTrack}><View style={[styles.seekFill, { width: `${duration ? Math.min(100, currentTime / duration * 100) : 0}%` }]} /></Pressable>
            <Text style={styles.timeText}>{formatTime(duration)}</Text>
          </View>
          <View style={styles.controlRow}>
            <Control label="Previous" onPress={() => queueIndex > 0 && playQueueItem(queueIndex - 1)} disabled={queueIndex <= 0}>|◀</Control>
            <Control label="Rewind 10 seconds" onPress={() => seekBy(-10)}>−10</Control>
            <TouchableOpacity
          style={[styles.play, focused && styles.playFocused, isPlaying && styles.playActive, !url && { opacity: 0.55 }]}
          onPress={() => {
            revealControls();
            toggle();
          }}
          onFocus={() => {
            setFocused(true);
            revealControls();
          }}
          onBlur={() => setFocused(false)}
          hasTVPreferredFocus
          accessibilityLabel={isPlaying ? 'Pause' : 'Play'}
          disabled={!url}
        >
          <PlayGlyph playing={isPlaying} />
            </TouchableOpacity>
            <Control label="Forward 10 seconds" onPress={() => seekBy(10)}>+10</Control>
            <Control label="Next" onPress={() => queueIndex >= 0 && queueIndex < queue.length - 1 && playQueueItem(queueIndex + 1)} disabled={queueIndex < 0 || queueIndex >= queue.length - 1}>▶|</Control>
            <Control label="Like video" onPress={() => void toggleLike()}>{liked ? '♥' : '♡'}</Control>
            <Control label="Add to shared queue" onPress={() => {
              if (target) void addVideoQueue([{ target, title, subtitle, url }]).then((q) => { setQueue(q.items); }).catch((error) => setActionError(describeError(error)));
              revealControls();
            }}>+Q</Control>
            <Control label="Save to playlist" onPress={() => void addToPlaylist()}>LIST</Control>
            {qualities?.length ? <Control label="Change quality" onPress={changeQuality}>{qualityIndex < 0 ? 'AUTO' : qualities[qualityIndex]?.label || 'QUALITY'}</Control> : null}
            <Control label="Change playback speed" onPress={changeSpeed}>{[0.5, 0.75, 1, 1.25, 1.5, 2][speedIndex]}×</Control>
            <Control label={fullscreen ? 'Medium player' : 'Full screen'} onPress={() => { setFullscreen((value) => !value); revealControls(); }}>{fullscreen ? 'MEDIUM' : 'FULL'}</Control>
          </View>
        </View>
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
        target={props.target}
        onPlayTarget={props.onPlayTarget}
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
      positionMs={props.positionMs}
      loading={props.loading}
      loadingError={props.loadingError}
      target={props.target}
      qualities={props.qualities}
      onPlayTarget={props.onPlayTarget}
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
  audioAction: { minWidth: 38, height: 36, paddingHorizontal: 7, borderRadius: 9, borderWidth: 1, borderColor: 'rgba(130,175,235,.45)', backgroundColor: 'rgba(15,30,50,.9)', alignItems: 'center', justifyContent: 'center' },
  audioActionFocused: { borderColor: '#fff', backgroundColor: 'rgba(40,110,170,.9)' },
  audioActionText: { color: '#eaf1ff', fontSize: 10, fontWeight: '700' },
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

  videoRoot: { flex: 1, backgroundColor: '#000000', alignItems: 'center', justifyContent: 'center' },
  video: { flex: 1, width: '100%', height: '100%' },
  videoFrame: { overflow: 'hidden', backgroundColor: '#000', alignSelf: 'center', justifyContent: 'center' },
  videoMedium: { width: '84%', height: '76%', borderRadius: 14, borderWidth: 1, borderColor: 'rgba(125,180,255,.25)' },
  videoFullscreen: { width: '100%', height: '100%' },
  buffering: { position: 'absolute', alignSelf: 'center', alignItems: 'center', gap: 10, padding: 18, borderRadius: 14, backgroundColor: 'rgba(0,0,0,.66)' },
  bufferingText: { color: '#eaf1ff', fontSize: 15, fontWeight: '600' },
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
  videoChromeHidden: { opacity: 0 },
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
    bottom: 20,
    left: 0,
    right: 0,
    flexDirection: 'row',
    justifyContent: 'center',
  },
  controlColumn: { width: '88%', alignItems: 'stretch', paddingHorizontal: 14, paddingVertical: 9, borderRadius: 14, backgroundColor: 'rgba(4,10,20,.82)' },
  seekRow: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  seekTrack: { flex: 1, height: 16, borderRadius: 8, backgroundColor: 'rgba(220,235,255,.35)', justifyContent: 'center', overflow: 'hidden' },
  seekFill: { height: 5, borderRadius: 3, backgroundColor: '#55bdff' },
  timeText: { minWidth: 42, color: '#eaf1ff', fontSize: 11, textAlign: 'center' },
  controlRow: { flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 8, marginTop: 5, flexWrap: 'wrap' },
  controlButton: { minWidth: 48, height: 38, paddingHorizontal: 8, borderRadius: 9, borderWidth: 1, borderColor: 'rgba(130,175,235,.45)', backgroundColor: 'rgba(15,30,50,.9)', alignItems: 'center', justifyContent: 'center' },
  controlButtonFocused: { borderColor: '#fff', backgroundColor: 'rgba(40,110,170,.9)' },
  controlLabel: { color: '#eaf1ff', fontSize: 11, fontWeight: '700' },
});

function formatTime(seconds: number) {
  const safe = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const secs = String(safe % 60).padStart(2, '0');
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${secs}` : `${minutes}:${secs}`;
}

function Control({ label, onPress, children, disabled = false }: { label: string; onPress: () => void; children: React.ReactNode; disabled?: boolean }) {
  const [focused, setFocused] = useState(false);
  return <Pressable focusable accessibilityRole="button" accessibilityLabel={label} disabled={disabled}
    onPress={onPress} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
    style={[styles.controlButton, focused && styles.controlButtonFocused, disabled && { opacity: 0.38 }]}>
    <Text style={styles.controlLabel}>{children}</Text>
  </Pressable>;
}

function AudioAction({ label, onPress, children, disabled = false }: { label: string; onPress: () => void; children: React.ReactNode; disabled?: boolean }) {
  const [focused, setFocused] = useState(false);
  return <Pressable focusable accessibilityRole="button" accessibilityLabel={label} disabled={disabled}
    onPress={onPress} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
    style={[styles.audioAction, focused && styles.audioActionFocused, disabled && { opacity: 0.38 }]}>
    <Text style={styles.audioActionText}>{children}</Text>
  </Pressable>;
}
