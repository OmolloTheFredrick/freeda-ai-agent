import React, { useCallback, useEffect, useState } from 'react';
import {
  BackHandler,
  Linking,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';

import MediaOverlay from './src/MediaOverlay';
import { MediaLibrary } from './src/MediaLibrary';
import { RadioBrowser } from './src/RadioBrowser';
import { addMusicQueue, addVideoQueue, resolveMedia, type MediaResult, type ResolveKind, type ResolvedMedia } from './src/mediaGateway';
import RadioWidget from './src/RadioWidget';

/**
 * How long to keep re-reading the launch intent while the player activity is
 * still coming to the front. 20 attempts at 150ms is ~3s, comfortably longer
 * than the activity transition.
 */
const INITIAL_URL_ATTEMPTS = 20;
const INITIAL_URL_RETRY_MS = 150;

/** Shown when a stream came from the TV's cache because the bridge was unreachable. */
const OFFLINE_NOTE = 'Playing a saved link · Freeda is offline';

type MediaRequest =
  | { kind: 'radio'; url?: string; label: string; positionMs?: number; loading?: boolean; error?: string }
  | {
      kind: 'audio' | 'video' | 'movie';
      url?: string;
      label: string;
      subtitle?: string;
      thumb?: string;
      audioUrl?: string;
      hls?: boolean;
      positionMs?: number;
      target?: string;
      loading?: boolean;
      error?: string;
      offlineNote?: string;
      qualities?: ResolvedMedia['qualities'];
      shareUrl?: string;
    };

/** Decode one `a=b&c=d` string. React Native's URLSearchParams is incomplete. */
function parseQuery(raw: string): Record<string, string> {
  const params: Record<string, string> = {};
  for (const pair of raw.split('&')) {
    if (!pair) continue;
    const eq = pair.indexOf('=');
    const key = eq < 0 ? pair : pair.slice(0, eq);
    const value = eq < 0 ? '' : pair.slice(eq + 1);
    try {
      params[decodeURIComponent(key)] = decodeURIComponent(value.replace(/\+/g, ' '));
    } catch {
      params[key] = value;
    }
  }
  return params;
}

/**
 * Parse a media deep link. Each player has its own scheme so the app knows which
 * surface to raise:
 *
 *   freedaradio://play?url=...&label=Kiss%20100
 *   freedamusic://play?url=...&label=...&artist=...&thumb=...
 *   freedavideo://play?url=...&audio=...&title=...&hls=1
 *   freeda{radio|music|video|movie}://open
 *   freedaradio|music|video://stop
 */
function parseMedia(raw: string | null): MediaRequest | 'stop' | null {
  if (!raw) {
    return null;
  }
  const match = /^(freedaradio|freedamusic|freedavideo|freedamovie):\/\/([^?]*)(?:\?(.*))?$/i.exec(
    raw.trim(),
  );
  if (!match) {
    return null;
  }
  const [, scheme, action, query = ''] = match;
  const params = parseQuery(query);

  if (action.toLowerCase() === 'stop' || (params.action || '').toLowerCase() === 'stop') {
    return 'stop';
  }

  const url = params.url || undefined;
  const parsedPosition = Number(params.positionMs || params.position || 0);
  const positionMs = Number.isFinite(parsedPosition) && parsedPosition > 0 ? parsedPosition : undefined;
  const openPlayer = action.toLowerCase() === 'open';
  if (!url && !openPlayer) {
    return null;
  }

  if (scheme.toLowerCase() === 'freedaradio') {
    return { kind: 'radio', url, label: params.label || params.station || 'Freeda Radio' };
  }

  if (scheme.toLowerCase() === 'freedamusic') {
    return {
      kind: 'audio',
      url,
      label: params.label || params.title || 'Freeda Music',
      subtitle: params.artist || params.subtitle || '',
      thumb: params.thumb || '',
      target: params.target || params.page || url,
    };
  }

  return {
    kind: scheme.toLowerCase() === 'freedamovie' ? 'movie' : 'video',
    url,
    label: params.label || params.title || (scheme.toLowerCase() === 'freedamovie' ? 'Freeda Movie' : 'Freeda Video'),
    subtitle: params.channel || params.subtitle || '',
    thumb: params.thumb || '',
    audioUrl: params.audio || undefined,
    hls: params.hls === '1' || params.hls === 'true',
    positionMs,
    target: params.target || params.page || url,
  };
}

export default function App() {
  const [media, setMedia] = useState<MediaRequest | null>(null);
  // The launch intent is re-read for a moment (see below); keep the idle screen
  // off during that window so a launcher launch never flashes "waiting for
  // media" before the player opens.
  const [idleReady, setIdleReady] = useState(false);

  const handleClose = useCallback(() => {
    setMedia(null);
    BackHandler.exitApp();
  }, []);

  const playTarget = useCallback(async (kind: ResolveKind, item: MediaResult) => {
    const playerKind = kind === 'music' ? 'audio' : kind;
    setMedia({
      kind: playerKind,
      label: item.title,
      subtitle: item.subtitle || '',
      thumb: item.thumb || '',
      target: item.target,
      loading: true,
    });
    try {
      const resolved = await resolveMedia(kind, item.target);
      if (kind === 'music') await addMusicQueue([{ ...item, url: resolved.url }]);
      else await addVideoQueue([{ ...item, url: resolved.url }]);
      setMedia((current) => !current || !('target' in current) || current.target !== item.target ? current : {
        ...current,
        kind: playerKind,
        url: resolved.url,
        label: resolved.title || item.title,
        subtitle: resolved.subtitle || item.subtitle || '',
        thumb: resolved.thumb || item.thumb || '',
        audioUrl: resolved.audio,
        hls: resolved.hls,
        target: item.target,
        shareUrl: resolved.shareUrl,
        qualities: resolved.qualities,
        offlineNote: resolved.fromCache ? OFFLINE_NOTE : undefined,
        loading: false,
        error: undefined,
      });
    } catch (error) {
      setMedia((current) => !current || !('target' in current) || current.target !== item.target ? current : {
        ...current,
        loading: false,
        error: error instanceof Error ? error.message : String(error),
      });
    }
  }, []);

  const playRadio = useCallback(async (station: string, label: string) => {
    setMedia({ kind: 'radio', label, loading: true });
    try {
      const resolved = await resolveMedia('radio', station);
      setMedia({
        kind: 'radio',
        url: resolved.url,
        label: resolved.title || label,
        loading: false,
      });
    } catch (error) {
      setMedia({
        kind: 'radio',
        label,
        loading: false,
        error: error instanceof Error ? error.message : String(error),
      });
    }
  }, []);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempts = 0;

    /** Returns true once a link was applied, so the reader can stop. */
    const apply = (raw: string | null) => {
      const next = parseMedia(raw);
      if (!alive || !next) {
        return false;
      }
      if (next === 'stop') {
        handleClose();
        return true;
      }
      setMedia(next);
      return true;
    };

    // The launcher and the player live in one process and share one React host,
    // so `Linking.getInitialURL()` reports whichever activity is current when it
    // is read. On a warm process the player's JS mounts before its own activity
    // is resumed (measured: JS at 216ms, activity displayed at 368ms), so the
    // first read returns the launcher's intent — no URL — and the player would
    // sit on "waiting for media" forever. Keep asking briefly: the link shows up
    // as soon as the player activity becomes current.
    const readInitial = () => {
      Linking.getInitialURL()
        .then((raw) => {
          if (!alive || apply(raw)) {
            return;
          }
          if (attempts >= INITIAL_URL_ATTEMPTS) {
            return;
          }
          attempts += 1;
          timer = setTimeout(readInitial, INITIAL_URL_RETRY_MS);
        })
        .catch(() => {});
    };
    readInitial();

    // Warm start: new media arrived while an overlay was already open.
    const subscription = Linking.addEventListener('url', (event) => apply(event.url));
    // A player launched with no deep link (the TV's own app row, say) still gets
    // the idle screen, just not before the launch intent has had a chance.
    const settleTimer = setTimeout(() => {
      if (alive) {
        setIdleReady(true);
      }
    }, 600);

    return () => {
      alive = false;
      if (timer) {
        clearTimeout(timer);
      }
      clearTimeout(settleTimer);
      subscription.remove();
    };
  }, [handleClose]);

  return (
    <View style={styles.root}>
      {media == null ? (
        <View style={styles.stage}>
          {idleReady ? (
            <TouchableOpacity style={styles.idle} onPress={handleClose} hasTVPreferredFocus>
              <Text style={styles.idleText}>Freeda TV · waiting for media</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      ) : media.kind === 'radio' ? (
        !media.url && !media.loading && !media.error ? (
          <RadioBrowser
            onPlay={(id, label) => void playRadio(id, label)}
            onClose={handleClose}
          />
        ) : (
          <RadioWidget
            key={`radio:${media.url}`}
            streamUrl={media.url}
            stationName={media.label}
            loading={media.loading}
            error={media.error}
            onBrowse={() => setMedia({ kind: 'radio', label: 'Freeda Radio' })}
            onClose={handleClose}
          />
        )
      ) : !media.url && !media.loading && !media.error ? (
        <MediaLibrary
          kind={media.kind === 'audio' ? 'music' : media.kind}
          onPlay={(item) => void playTarget(media.kind === 'audio' ? 'music' : media.kind, item)}
          onClose={handleClose}
        />
      ) : (
        <MediaOverlay
          key={`${media.kind}:${media.target ?? media.url}`}
          kind={media.kind === 'movie' ? 'video' : media.kind}
          url={media.url}
          audioUrl={media.audioUrl}
          title={media.label}
          subtitle={media.subtitle}
          thumb={media.thumb}
          hls={media.hls}
          positionMs={media.positionMs}
          loading={media.loading}
          loadingError={media.error}
          target={media.target}
          qualities={media.qualities}
          offlineNote={media.offlineNote}
          onPlayTarget={(target, title, subtitle, thumb) => void playTarget(
            media.kind === 'audio' ? 'music' : media.kind === 'movie' ? 'movie' : 'video',
            { target, title, subtitle, thumb: thumb || '' })}
          onClose={handleClose}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: 'transparent' },
  stage: {
    flex: 1,
    justifyContent: 'flex-end',
    alignItems: 'flex-end',
    padding: 48,
  },
  idle: {
    paddingVertical: 12,
    paddingHorizontal: 18,
    borderRadius: 22,
    borderWidth: 1,
    borderColor: 'rgba(100, 170, 255, 0.4)',
    backgroundColor: 'rgba(9, 20, 46, 0.9)',
  },
  idleText: { color: '#8ea0c4', fontSize: 13 },
});
