import { useCallback, useEffect, useRef, useState } from 'react';
import type { GatewayClient, MediaHit, MediaItem, MediaQueueKind, SharedQueue } from '../lib/gateway';

export type RepeatMode = 'off' | 'all' | 'one';

/** The phone plays music, videos or movies, each with its own shared queue. */
type QueueKind = 'music' | MediaQueueKind;

/** Resolved stream URLs expire, so a prefetched track is only trusted this long. */
const PREFETCH_TTL_MS = 10 * 60_000;

const shuffled = (n: number, first: number): number[] => {
  const rest = Array.from({ length: n }, (_, i) => i).filter((i) => i !== first);
  for (let i = rest.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [rest[i], rest[j]] = [rest[j], rest[i]];
  }
  return first >= 0 ? [first, ...rest] : rest;
};

/**
 * The phone's play queue. Freeda Desktop only resolves one stream at a time, so tracks
 * are resolved lazily: the current one on demand and the next one in advance.
 */
export function useMediaQueue(gateway: GatewayClient | null) {
  const [queue, setQueue] = useState<MediaHit[]>([]);
  const [order, setOrder] = useState<number[]>([]);
  const [pos, setPos] = useState(-1);
  const [shuffle, setShuffleOn] = useState(false);
  const [repeat, setRepeat] = useState<RepeatMode>('off');
  const [item, setItem] = useState<MediaItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [liked, setLiked] = useState<Set<string>>(new Set());
  const [shared, setShared] = useState<SharedQueue | null>(null);
  /** What the phone is playing through: "shared" (follows edits from every device), a playlist, or nothing. */
  const [source, setSource] = useState<string | null>(null);
  const [queueKind, setQueueKind] = useState<QueueKind>('music');

  const turn = useRef(0);
  const cache = useRef(new Map<string, { item: MediaItem; at: number }>());
  const live = useRef({ queue, order, pos, repeat, shuffle, source, queueKind });
  // Keep the latest values for the callbacks below. Written in an effect so the
  // ref is never updated during render.
  useEffect(() => {
    live.current = { queue, order, pos, repeat, shuffle, source, queueKind };
  });

  const resolve = useCallback(async (target: string, kind: QueueKind = 'music'): Promise<MediaItem> => {
    const key = `${kind}:${target}`;
    const hit = cache.current.get(key);
    if (hit && Date.now() - hit.at < PREFETCH_TTL_MS) return hit.item;
    if (!gateway) throw new Error('not connected');
    const fresh = await gateway.mediaPlay(kind, target);
    cache.current.set(key, { item: fresh, at: Date.now() });
    return fresh;
  }, [gateway]);

  const prefetch = useCallback((q: MediaHit[], o: number[], p: number, kind: QueueKind) => {
    const next = q[o[p + 1] ?? -1];
    if (next) resolve(next.target, kind).catch(() => {});
  }, [resolve]);

  const saveVideoPosition = useCallback((q: MediaHit[], p: number, kind: QueueKind) => {
    if (kind !== 'music' && gateway) gateway.videoQueueSet(q, p, kind).catch(() => {});
  }, [gateway]);

  type LoadQueue = (q: MediaHit[], o: number[], p: number, auto?: boolean, kind?: QueueKind) => void;
  // `load` skips a dead track by calling itself, so it goes through a ref to
  // avoid referencing the callback before it is declared.
  const loadRef = useRef<LoadQueue>(() => {});
  const load = useCallback(async (q: MediaHit[], o: number[], p: number, auto = false, kind: QueueKind = 'music') => {
    const hit = q[o[p]];
    if (!hit) return;
    const mine = ++turn.current;
    setPos(p); setLoading(true); setError('');
    try {
      const resolved = await resolve(hit.target, kind);
      if (mine !== turn.current) return;
      setItem({ ...resolved, thumb: resolved.thumb || hit.thumb });
      prefetch(q, o, p, kind);
    } catch (e: any) {
      if (mine !== turn.current) return;
      setError(e?.message || String(e));
      // A dead track should not end a listening session: move on to the next one.
      if (auto && p + 1 < o.length) loadRef.current(q, o, p + 1, true, kind);
    } finally {
      if (mine === turn.current) setLoading(false);
    }
  }, [resolve, prefetch]);
  useEffect(() => { loadRef.current = load; }, [load]);

  /** Play a list (the shared queue, a playlist) from ``start``. */
  const playQueue = useCallback((hits: MediaHit[], start: number, from: string | null = null, kind: QueueKind = 'music') => {
    const o = live.current.shuffle ? shuffled(hits.length, start)
      : hits.map((_, i) => i);
    const p = live.current.shuffle ? 0 : start;
    setQueue(hits); setOrder(o); setSource(from); setQueueKind(kind);
    void load(hits, o, p, false, kind);
  }, [load]);

  /** Like the desktop player: a picked song joins the shared queue and plays from there. */
  const playAdding = useCallback(async (hit: MediaHit) => {
    if (!gateway) { playQueue([hit], 0); return; }
    try {
      const q = await gateway.mediaQueueAdd([hit]);
      setShared(q);
      playQueue(q.items, Math.max(0, q.items.findIndex((h) => h.target === hit.target)), 'shared');
    } catch {
      playQueue([hit], 0);
    }
  }, [gateway, playQueue]);

  /** Play one thing that is not part of a queue (radio, video, movie). */
  const playSingle = useCallback((single: MediaItem) => {
    turn.current++;
    setQueue([]); setOrder([]); setPos(-1); setError(''); setLoading(false); setSource(null);
    setQueueKind(single.kind === 'video' || single.kind === 'movie' ? single.kind : 'music');
    setItem(single);
  }, []);

  const next = useCallback((auto = false) => {
    const { queue: q, order: o, pos: p, repeat: r, queueKind: k } = live.current;
    if (!o.length) return;
    let np = p + 1;
    if (np >= o.length) {
      if (r !== 'all') return;
      np = 0;
    }
    saveVideoPosition(q, o[np], k);
    void load(q, o, np, auto, k);
  }, [load, saveVideoPosition]);

  const previous = useCallback(() => {
    const { queue: q, order: o, pos: p, repeat: r, queueKind: k } = live.current;
    if (!o.length) return;
    const np = p - 1 >= 0 ? p - 1 : (r === 'all' ? o.length - 1 : 0);
    saveVideoPosition(q, o[np], k);
    void load(q, o, np, false, k);
  }, [load, saveVideoPosition]);

  const jump = useCallback((p: number) => {
    const { queue: q, order: o, queueKind: k } = live.current;
    if (p >= 0 && p < o.length) { saveVideoPosition(q, o[p], k); void load(q, o, p, false, k); }
  }, [load, saveVideoPosition]);

  const toggleShuffle = useCallback(() => {
    const { queue: q, order: o, pos: p, shuffle: on } = live.current;
    const current = o[p] ?? -1;
    const nextOrder = on ? q.map((_, i) => i) : shuffled(q.length, current);
    setShuffleOn(!on);
    setOrder(nextOrder);
    setPos(Math.max(0, nextOrder.indexOf(current)));
  }, []);

  const cycleRepeat = useCallback(
    () => setRepeat((r) => (r === 'off' ? 'all' : r === 'all' ? 'one' : 'off')), []);

  const stop = useCallback(() => {
    turn.current++;
    setQueue([]); setOrder([]); setPos(-1); setItem(null); setError(''); setLoading(false); setSource(null); setQueueKind('music');
  }, []);

  /**
   * Bring the phone's play list in line with the shared queue after any device edits it,
   * without interrupting the song playing (if that song was removed, it finishes first).
   */
  const follow = useCallback((items: MediaHit[], kind: QueueKind = 'music') => {
    const { queue: q, order: o, pos: p, source: src, shuffle: on, queueKind: qk } = live.current;
    if (src !== 'shared' || qk !== kind || !o.length) return;
    if (q.map((h) => h.target).join('|') === items.map((h) => h.target).join('|')) return;
    const playing = q[o[p]];
    const nq = [...items];
    if (playing && !nq.some((h) => h.target === playing.target)) nq.splice(Math.min(o[p], nq.length), 0, playing);
    const at = new Map(nq.map((h, i) => [h.target, i]));
    let no: number[];
    if (on) {
      const kept = o.map((i) => at.get(q[i]?.target)).filter((i): i is number => i !== undefined);
      const seen = new Set(kept);
      no = [...kept, ...nq.map((_, i) => i).filter((i) => !seen.has(i))];
    } else {
      no = nq.map((_, i) => i);
    }
    const np = playing ? no.indexOf(at.get(playing.target) ?? -1) : Math.min(p, no.length - 1);
    setQueue(nq); setOrder(no); setPos(np);
  }, []);

  /** Re-read what Freeda Desktop's player and Freeda share: the queue and the Liked list. */
  const refresh = useCallback(() => {
    if (!gateway) return;
    gateway.mediaQueue().then((q) => { setShared(q); follow(q.items); }).catch(() => {});
    gateway.mediaPlaylist('Liked').then((l) => setLiked(new Set(l.map((h) => h.target)))).catch(() => {});
  }, [gateway, follow]);

  const refreshVideo = useCallback(() => {
    if (!gateway) return;
    const kind = live.current.queueKind;
    if (kind !== 'video' && kind !== 'movie') return;
    gateway.videoQueue(kind).then((q) => {
      if (live.current.source === 'shared' && live.current.queueKind === kind) follow(q.items, kind);
    }).catch(() => {});
  }, [gateway, follow]);

  /** Queue edits from the phone; every device picks them up. */
  const removeFromQueue = useCallback(async (target: string) => {
    if (!gateway) return;
    const q = await gateway.mediaQueueRemove(target);
    setShared(q); follow(q.items);
  }, [gateway, follow]);

  const clearQueue = useCallback(async () => {
    if (!gateway) return;
    const q = await gateway.mediaQueueClear();
    setShared(q); follow(q.items);
  }, [gateway, follow]);

  const addToQueue = useCallback(async (hits: MediaHit[]) => {
    if (!gateway) return;
    const q = await gateway.mediaQueueAdd(hits);
    setShared(q); follow(q.items);
  }, [gateway, follow]);

  // While playing the shared queue, keep up with edits made elsewhere (desktop, Freeda, TV).
  useEffect(() => {
    if (!gateway || source !== 'shared' || queueKind !== 'music') return;
    const t = setInterval(refresh, 10_000);
    return () => clearInterval(t);
  }, [gateway, source, queueKind, refresh]);

  useEffect(() => {
    if (!gateway || source !== 'shared' || (queueKind !== 'video' && queueKind !== 'movie')) return;
    const t = setInterval(refreshVideo, 10_000);
    return () => clearInterval(t);
  }, [gateway, source, queueKind, refreshVideo]);

  // Drop the local view when the gateway goes away. Adjusting state while
  // rendering, guarded by a change check, is React's recommended pattern for
  // deriving state from a changing input; the ref cache is cleared in the
  // effect below so it is not touched during render.
  const [lastGateway, setLastGateway] = useState(gateway);
  if (lastGateway !== gateway) {
    setLastGateway(gateway);
    if (!gateway) { setLiked(new Set()); setShared(null); }
  }

  useEffect(() => {
    if (!gateway) cache.current.clear();
    else refresh();
  }, [gateway, refresh]);

  // Tell Freeda Desktop which song the phone is on, so Freeda and the desktop music player can see it.
  const currentTarget = queue[order[pos] ?? -1]?.target;
  useEffect(() => {
    if (!gateway) return;
    const hit = live.current.queue[live.current.order[live.current.pos] ?? -1];
    if (hit) gateway.mediaNow(hit, true).catch(() => {});
    else if (!live.current.queue.length) gateway.mediaNow(null).catch(() => {});
  }, [gateway, currentTarget]);

  const toggleLike = useCallback(async () => {
    const { queue: q, order: o, pos: p } = live.current;
    const hit = q[o[p] ?? -1];
    if (!gateway || !hit) return;
    const on = liked.has(hit.target);
    const flip = (set: Set<string>) => {
      const n = new Set(set);
      if (on) n.delete(hit.target); else n.add(hit.target);
      return n;
    };
    setLiked(flip);
    try {
      if (on) await gateway.mediaPlaylistRemove('Liked', hit.target);
      else await gateway.mediaPlaylistAdd('Liked', hit);
    } catch {
      setLiked((s) => { const n = new Set(s); if (on) n.add(hit.target); else n.delete(hit.target); return n; });
    }
  }, [gateway, liked]);

  const current = queue[order[pos] ?? -1] ?? null;
  const upNext = order.slice(pos + 1).map((i) => queue[i]).filter(Boolean);
  return {
    item, current, upNext, liked, toggleLike, shared, refresh, loading, error, shuffle, repeat,
    hasQueue: order.length > 0, position: pos,
    hasNext: pos + 1 < order.length || (repeat === 'all' && order.length > 0),
    hasPrevious: pos > 0 || (repeat === 'all' && order.length > 1),
    source, queueKind, queueItems: queue, removeFromQueue, clearQueue, addToQueue,
    playQueue, playAdding, playSingle, next, previous, jump, toggleShuffle, cycleRepeat, stop,
  };
}
