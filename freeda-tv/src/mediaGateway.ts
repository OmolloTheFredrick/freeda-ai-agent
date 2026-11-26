/** Small authenticated client for the bridge's shared media search/resolver. */
import { getResolved, getSnapshot, putResolved, putSnapshot } from './mediaCache';

// The bridge and its token are supplied at build time, the same way the phone
// app does it (`freeda-mobile/.../src/lib/config.ts`). The bridge no longer
// accepts the old dev literal, so a build without a token cannot connect.
const BRIDGE_URL = process.env.EXPO_PUBLIC_GATEWAY_URL ?? 'ws://192.168.1.3:18789';
const BRIDGE_TOKEN = process.env.EXPO_PUBLIC_GATEWAY_TOKEN ?? '';

export type PlayerKind = 'video' | 'movie' | 'music';
export type ResolveKind = PlayerKind | 'radio';
export type RadioStation = { id: string; label: string };
export type MediaResult = {
  title: string;
  subtitle?: string;
  thumb?: string;
  target: string;
};
export type ResolvedMedia = {
  kind: ResolveKind;
  url: string;
  audio?: string;
  hls?: boolean;
  title?: string;
  subtitle?: string;
  thumb?: string;
  target?: string;
  shareUrl?: string;
  qualities?: { id: string; label: string; url: string; audio?: string; muxed?: boolean }[];
  /** True when the bridge was unreachable and this came from the on-disk cache. */
  fromCache?: boolean;
};
export type SharedVideoItem = { title: string; subtitle?: string; thumb?: string; target: string; url?: string };

type BridgeFrame = {
  type?: string;
  id?: string;
  ok?: boolean;
  result?: Record<string, any>;
  error?: string;
};

function call<T>(method: string, params: Record<string, unknown>, timeoutMs: number): Promise<T> {
  if (!BRIDGE_TOKEN) {
    return Promise.reject(new Error(
      'No Freeda bridge token in this build. Rebuild with EXPO_PUBLIC_GATEWAY_TOKEN set.',
    ));
  }
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(BRIDGE_URL);
    const handshakeId = `tv-hs-${Date.now()}`;
    const requestId = `tv-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    let authenticated = false;
    let settled = false;
    const timeout = setTimeout(() => finish(new Error(`${method} timed out`)), timeoutMs);

    const finish = (error?: Error, result?: T) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      socket.close();
      if (error) reject(error);
      else resolve(result as T);
    };

    socket.onopen = () => socket.send(JSON.stringify({
      type: 'req', method: 'connect', id: handshakeId,
      params: { token: BRIDGE_TOKEN, role: 'operator' },
    }));
    socket.onerror = () => finish(new Error('Could not connect to Freeda. Check that the bridge is running on the same network.'));
    socket.onclose = () => {
      if (!settled) finish(new Error('Connection to Freeda closed.'));
    };
    socket.onmessage = (event) => {
      let frame: BridgeFrame;
      try { frame = JSON.parse(String(event.data)) as BridgeFrame; }
      catch { return; }
      if (frame.type !== 'res') return;
      if (!authenticated && frame.id === handshakeId) {
        if (!frame.ok) return finish(new Error(frame.error || 'Could not authenticate with Freeda.'));
        authenticated = true;
        socket.send(JSON.stringify({ type: 'req', id: requestId, method, params }));
        return;
      }
      if (authenticated && frame.id === requestId) {
        if (!frame.ok) return finish(new Error(frame.error || `${method} failed`));
        finish(undefined, frame.result as T);
      }
    };
  });
}

/**
 * A read that keeps working when the bridge is down: the bridge answers first
 * and its answer is remembered, and a failed call falls back to the last one.
 * Only reads go through here — a write that fails must still fail loudly.
 */
async function cachedRead<T>(name: string, request: () => Promise<T>): Promise<T> {
  try {
    const result = await request();
    putSnapshot(name, result);
    return result;
  } catch (error) {
    const cached = getSnapshot<T>(name);
    if (cached) {
      return cached;
    }
    throw error;
  }
}

export async function searchMedia(kind: PlayerKind, query: string): Promise<MediaResult[]> {
  const result = await call<{ items?: MediaResult[] }>(
    'media.search', { kind, query }, 45_000,
  );
  return result.items || [];
}

/**
 * Resolve a page URL to a stream. The bridge is the only thing that can extract
 * one, so a failure falls back to a link this TV already resolved — that is what
 * lets playback survive the bridge being off.
 */
export async function resolveMedia(kind: ResolveKind, target: string): Promise<ResolvedMedia> {
  try {
    const resolved = await call<ResolvedMedia>('media.play', { kind, target }, 180_000);
    putResolved(kind, target, resolved);
    return resolved;
  } catch (error) {
    const cached = getResolved(kind, target);
    if (cached) {
      return { ...cached, fromCache: true };
    }
    throw error;
  }
}

/** The station table is static, so it is always available once seen. */
export function radioStations(): Promise<{ default?: string; stations: RadioStation[] }> {
  return cachedRead('radio', () => call<{ default?: string; stations: RadioStation[] }>('media.radio', {}, 20_000));
}

export type QueueResponse = { items: SharedVideoItem[]; index: number };
export type LibraryResponse = { playlists: { name: string; count: number }[] };
/** Video and movie keep separate queues, playlists and Likes in the shared store. */
export type MediaQueueKind = 'video' | 'movie';

export function videoQueue(kind: MediaQueueKind = 'video'): Promise<QueueResponse> {
  return cachedRead(`${kind}.queue`, () => call('media.video.queue', { kind }, 15_000));
}
export function addVideoQueue(items: SharedVideoItem[], kind: MediaQueueKind = 'video'): Promise<QueueResponse> {
  return call('media.video.queue.add', { items, kind }, 15_000);
}
export function setVideoQueue(items: SharedVideoItem[], index: number, kind: MediaQueueKind = 'video'): Promise<QueueResponse> {
  return call('media.video.queue.set', { items, index, kind }, 15_000);
}
export function removeVideoQueue(target: string, kind: MediaQueueKind = 'video'): Promise<QueueResponse> {
  return call('media.video.queue.remove', { target, kind }, 15_000);
}
export function clearVideoQueue(kind: MediaQueueKind = 'video'): Promise<QueueResponse> {
  return call('media.video.queue.clear', { kind }, 15_000);
}
export function videoLibrary(kind: MediaQueueKind = 'video'): Promise<LibraryResponse> {
  return cachedRead(`${kind}.library`, () => call('media.video.library', { kind }, 15_000));
}
export function videoPlaylist(name: string, kind: MediaQueueKind = 'video'): Promise<{ items: SharedVideoItem[] }> {
  return cachedRead(`${kind}.playlist:${name}`, () => call('media.video.playlist', { name, kind }, 15_000));
}
export function addVideoPlaylist(name: string, item: SharedVideoItem, kind: MediaQueueKind = 'video'): Promise<{ items: SharedVideoItem[] }> {
  return call('media.video.playlist.add', { name, item, kind }, 15_000);
}
export function removeVideoPlaylist(name: string, target: string, kind: MediaQueueKind = 'video'): Promise<{ items: SharedVideoItem[] }> {
  return call('media.video.playlist.remove', { name, target, kind }, 15_000);
}
export function createVideoPlaylist(name: string, kind: MediaQueueKind = 'video'): Promise<LibraryResponse> {
  return call('media.video.playlist.create', { name, kind }, 15_000);
}
export function deleteVideoPlaylist(name: string, kind: MediaQueueKind = 'video'): Promise<LibraryResponse> {
  return call('media.video.playlist.delete', { name, kind }, 15_000);
}
export function toggleVideoLike(item: SharedVideoItem, kind: MediaQueueKind = 'video'): Promise<{ liked: boolean }> {
  return call('media.video.like', { item, kind }, 15_000);
}
export function musicQueue(): Promise<QueueResponse> {
  return cachedRead('music.queue', () => call('media.queue', {}, 15_000));
}
export function addMusicQueue(items: SharedVideoItem[]): Promise<QueueResponse> {
  return call('media.queue.add', { items }, 15_000);
}
export function setMusicQueue(items: SharedVideoItem[], index: number): Promise<QueueResponse> {
  return call('media.queue.set', { items, index }, 15_000);
}
export function removeMusicQueue(target: string): Promise<QueueResponse> {
  return call('media.queue.remove', { target }, 15_000);
}
export function clearMusicQueue(): Promise<QueueResponse> {
  return call('media.queue.clear', {}, 15_000);
}
export function musicLibrary(): Promise<LibraryResponse> {
  return cachedRead('music.library', () => call('media.library', {}, 15_000));
}
export function musicPlaylist(name: string): Promise<{ items: SharedVideoItem[] }> {
  return cachedRead(`music.playlist:${name}`, () => call('media.playlist', { name }, 15_000));
}
export function addMusicPlaylist(name: string, item: SharedVideoItem): Promise<{ items: SharedVideoItem[] }> {
  return call('media.playlist.add', { name, item }, 15_000);
}
export function removeMusicPlaylist(name: string, target: string): Promise<{ items: SharedVideoItem[] }> {
  return call('media.playlist.remove', { name, target }, 15_000);
}
export function createMusicPlaylist(name: string): Promise<LibraryResponse> {
  return call('media.playlist.create', { name }, 15_000);
}
export function deleteMusicPlaylist(name: string): Promise<LibraryResponse> {
  return call('media.playlist.delete', { name }, 15_000);
}
export function toggleMusicLike(item: SharedVideoItem): Promise<{ liked: boolean }> {
  return call('media.like', { item }, 15_000);
}
export function songInfo(item: SharedVideoItem): Promise<{ info?: Record<string, any> }> {
  return call('media.info', { item }, 180_000);
}

/** Where the TV has reached in an item, so any device can resume it later. */
export function reportProgress(
  item: SharedVideoItem,
  sec: number,
  duration: number,
  kind: ResolveKind,
  playing: boolean,
  completed = false,
): Promise<Record<string, unknown>> {
  return call('media.progress', { item, sec, duration, kind, playing, completed, device: 'tv' }, 15_000);
}

/** The saved position for an item, for resume on open. */
export function resumeMedia(target: string): Promise<{ sec?: number; duration?: number; completed?: boolean }> {
  return call('media.resume', { target }, 15_000);
}

/** Record what the TV is playing now, so Freeda's device view lists it. */
export function reportNow(item: SharedVideoItem, playing = true): Promise<{ ok: boolean }> {
  return call('media.now', { item, playing, device: 'tv' }, 15_000);
}
