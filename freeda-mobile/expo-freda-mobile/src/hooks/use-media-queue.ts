import { useCallback, useEffect, useRef, useState } from 'react';
import type { GatewayClient, MediaHit, MediaItem } from '../lib/gateway';

export type RepeatMode = 'off' | 'all' | 'one';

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
 * The phone's play queue. The Mac only resolves one stream at a time, so tracks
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

  const turn = useRef(0);
  const cache = useRef(new Map<string, { item: MediaItem; at: number }>());
  const live = useRef({ queue, order, pos, repeat, shuffle });
  live.current = { queue, order, pos, repeat, shuffle };

  const resolve = useCallback(async (target: string): Promise<MediaItem> => {
    const hit = cache.current.get(target);
    if (hit && Date.now() - hit.at < PREFETCH_TTL_MS) return hit.item;
    if (!gateway) throw new Error('not connected');
    const fresh = await gateway.mediaPlay('music', target);
    cache.current.set(target, { item: fresh, at: Date.now() });
    return fresh;
  }, [gateway]);

  const prefetch = useCallback((q: MediaHit[], o: number[], p: number) => {
    const next = q[o[p + 1] ?? -1];
    if (next) resolve(next.target).catch(() => {});
  }, [resolve]);

  const load = useCallback(async (q: MediaHit[], o: number[], p: number, auto = false) => {
    const hit = q[o[p]];
    if (!hit) return;
    const mine = ++turn.current;
    setPos(p); setLoading(true); setError('');
    try {
      const resolved = await resolve(hit.target);
      if (mine !== turn.current) return;
      setItem({ ...resolved, thumb: resolved.thumb || hit.thumb });
      prefetch(q, o, p);
    } catch (e: any) {
      if (mine !== turn.current) return;
      setError(e?.message || String(e));
      // A dead track should not end a listening session: move on to the next one.
      if (auto && p + 1 < o.length) void load(q, o, p + 1, true);
    } finally {
      if (mine === turn.current) setLoading(false);
    }
  }, [resolve, prefetch]);

  /** Start a list (search results, a playlist) at ``start``. */
  const playQueue = useCallback((hits: MediaHit[], start: number) => {
    const o = live.current.shuffle ? shuffled(hits.length, start)
      : hits.map((_, i) => i);
    const p = live.current.shuffle ? 0 : start;
    setQueue(hits); setOrder(o);
    void load(hits, o, p);
  }, [load]);

  /** Play one thing that is not part of a queue (radio, video, movie). */
  const playSingle = useCallback((single: MediaItem) => {
    turn.current++;
    setQueue([]); setOrder([]); setPos(-1); setError(''); setLoading(false);
    setItem(single);
  }, []);

  const next = useCallback((auto = false) => {
    const { queue: q, order: o, pos: p, repeat: r } = live.current;
    if (!o.length) return;
    let np = p + 1;
    if (np >= o.length) {
      if (r !== 'all') return;
      np = 0;
    }
    void load(q, o, np, auto);
  }, [load]);

  const previous = useCallback(() => {
    const { queue: q, order: o, pos: p, repeat: r } = live.current;
    if (!o.length) return;
    const np = p - 1 >= 0 ? p - 1 : (r === 'all' ? o.length - 1 : 0);
    void load(q, o, np);
  }, [load]);

  const jump = useCallback((p: number) => {
    const { queue: q, order: o } = live.current;
    if (p >= 0 && p < o.length) void load(q, o, p);
  }, [load]);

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
    setQueue([]); setOrder([]); setPos(-1); setItem(null); setError(''); setLoading(false);
  }, []);

  useEffect(() => {
    if (!gateway) { cache.current.clear(); setLiked(new Set()); return; }
    gateway.mediaPlaylist('Liked').then((l) => setLiked(new Set(l.map((h) => h.target)))).catch(() => {});
  }, [gateway]);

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
    item, current, upNext, liked, toggleLike, loading, error, shuffle, repeat,
    hasQueue: order.length > 0, position: pos,
    hasNext: pos + 1 < order.length || (repeat === 'all' && order.length > 0),
    hasPrevious: pos > 0 || (repeat === 'all' && order.length > 1),
    playQueue, playSingle, next, previous, jump, toggleShuffle, cycleRepeat, stop,
  };
}
