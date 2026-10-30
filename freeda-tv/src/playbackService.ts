import TrackPlayer, { Event } from 'react-native-track-player';

/**
 * Runs inside TrackPlayer's playback service (a headless JS context). It keeps
 * the stream controllable from the Android TV remote and the media notification.
 */
export async function playbackService(): Promise<void> {
  TrackPlayer.addEventListener(Event.RemotePlay, () => TrackPlayer.play());
  TrackPlayer.addEventListener(Event.RemotePause, () => TrackPlayer.pause());
  TrackPlayer.addEventListener(Event.RemoteStop, () => TrackPlayer.stop());
}
