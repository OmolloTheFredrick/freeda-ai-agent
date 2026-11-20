/**
 * An on-disk copy of what the bridge last told this TV.
 *
 * Only the bridge can extract a stream from a page URL (yt-dlp runs on the Mac),
 * so when it is unreachable a player can do one thing: replay a link it already
 * resolved. Every successful resolution and every queue/library read is written
 * here, and `mediaGateway` falls back to it when a bridge call fails, so music,
 * video and radio keep working while the bridge is down.
 */
import { File, Paths } from 'expo-file-system';

import type { ResolvedMedia } from './mediaGateway';

type Entry<T> = { at: number; data: T };

type CacheFile = {
  version: number;
  resolved: Record<string, Entry<ResolvedMedia>>;
  snapshots: Record<string, Entry<unknown>>;
};

const FILE = new File(Paths.document, 'media-cache.json');
const VERSION = 1;

/** A resolved link with no `expire=` stamp (HLS masters, radio streams) is kept this long. */
const STABLE_TTL_MS = 7 * 24 * 60 * 60_000;
/** Don't hand the player a stream that will die under it moments after it starts. */
const EXPIRY_MARGIN_MS = 3 * 60_000;
/** Keep the file bounded regardless of how much gets played. */
const MAX_RESOLVED = 400;
const PERSIST_DEBOUNCE_MS = 400;

let state: CacheFile = { version: VERSION, resolved: {}, snapshots: {} };
let loaded = false;
let persistTimer: ReturnType<typeof setTimeout> | null = null;

function read(): void {
  if (loaded) {
    return;
  }
  loaded = true;
  try {
    if (!FILE.exists) {
      return;
    }
    const parsed = JSON.parse(FILE.textSync()) as CacheFile;
    if (parsed && parsed.version === VERSION) {
      state = {
        version: VERSION,
        resolved: parsed.resolved || {},
        snapshots: parsed.snapshots || {},
      };
    }
  } catch {
    // A torn or unreadable cache just starts empty; nothing here is irreplaceable.
  }
}

function persist(): void {
  if (persistTimer) {
    clearTimeout(persistTimer);
  }
  persistTimer = setTimeout(() => {
    persistTimer = null;
    try {
      if (FILE.exists) {
        FILE.delete();
      }
      FILE.create();
      FILE.write(JSON.stringify(state));
    } catch {
      // Cache writes are best-effort: never let one break playback.
    }
  }, PERSIST_DEBOUNCE_MS);
}

/**
 * The soonest moment any URL in a record stops working. Extracted YouTube links
 * carry `expire=<unix seconds>`; HLS masters and radio streams have none.
 */
function expiryOf(record: ResolvedMedia): number {
  const urls = [record.url, record.audio];
  for (const quality of record.qualities || []) {
    urls.push(quality.url, quality.audio);
  }
  let soonest = Infinity;
  for (const url of urls) {
    if (!url) {
      continue;
    }
    const stamp = /[?&]expire=(\d+)/.exec(url);
    if (stamp) {
      soonest = Math.min(soonest, Number(stamp[1]) * 1000);
    }
  }
  return soonest;
}

function key(kind: string, target: string): string {
  return `${kind}:${target}`;
}

/** A still-usable resolution for `target`, or null when there is none or it has expired. */
export function getResolved(kind: string, target: string): ResolvedMedia | null {
  read();
  const entry = state.resolved[key(kind, target)];
  if (!entry) {
    return null;
  }
  const expires = expiryOf(entry.data);
  const now = Date.now();
  if (expires === Infinity) {
    return now - entry.at <= STABLE_TTL_MS ? entry.data : null;
  }
  return now <= expires - EXPIRY_MARGIN_MS ? entry.data : null;
}

export function putResolved(kind: string, target: string, data: ResolvedMedia): void {
  read();
  state.resolved[key(kind, target)] = { at: Date.now(), data };
  const keys = Object.keys(state.resolved);
  if (keys.length > MAX_RESOLVED) {
    keys
      .sort((a, b) => state.resolved[a].at - state.resolved[b].at)
      .slice(0, keys.length - MAX_RESOLVED)
      .forEach((stale) => delete state.resolved[stale]);
  }
  persist();
}

/** The last answer for a read (`music.queue`, `radio`, …), used when the bridge is away. */
export function getSnapshot<T>(name: string): T | null {
  read();
  const entry = state.snapshots[name];
  return entry ? (entry.data as T) : null;
}

export function putSnapshot(name: string, data: unknown): void {
  read();
  const previous = state.snapshots[name];
  // The queue is re-read every few seconds while a player is open; only touch
  // the disk when the answer actually changed.
  if (previous && JSON.stringify(previous.data) === JSON.stringify(data)) {
    return;
  }
  state.snapshots[name] = { at: Date.now(), data };
  persist();
}
