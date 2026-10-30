import React, { useCallback, useEffect, useState } from 'react';
import {
  BackHandler,
  Linking,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';

import RadioWidget from './src/RadioWidget';

type Station = { url: string; label: string };

/**
 * Parse a `freedaradio://` deep link into the stream it should play, e.g.
 *   freedaradio://play?url=https%3A%2F%2F...&label=Kiss%20100
 *
 * We parse the query by hand rather than with the global URL/URLSearchParams,
 * which React Native only polyfills incompletely.
 */
function parseStation(raw: string | null): Station | null {
  if (!raw) {
    return null;
  }

  const query = raw.indexOf('?');
  if (query < 0) {
    return null;
  }

  const params: Record<string, string> = {};
  for (const pair of raw.slice(query + 1).split('&')) {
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

  const url = params.url;
  if (!url) {
    return null;
  }
  return { url, label: params.label || params.station || 'Live Radio' };
}

export default function App() {
  const [station, setStation] = useState<Station | null>(null);

  useEffect(() => {
    let alive = true;
    const apply = (raw: string | null) => {
      const next = parseStation(raw);
      if (alive && next) {
        setStation(next);
      }
    };

    // Cold start: the app was launched by the deep link.
    Linking.getInitialURL()
      .then(apply)
      .catch(() => {});
    // Warm start: a new station arrived while the widget was already open.
    const subscription = Linking.addEventListener('url', (event) => apply(event.url));

    return () => {
      alive = false;
      subscription.remove();
    };
  }, []);

  const handleClose = useCallback(() => {
    setStation(null);
    BackHandler.exitApp();
  }, []);

  return (
    <View style={styles.root}>
      {station ? (
        <RadioWidget
          streamUrl={station.url}
          stationName={station.label}
          onClose={handleClose}
        />
      ) : (
        <View style={styles.stage}>
          <TouchableOpacity style={styles.idle} onPress={handleClose} hasTVPreferredFocus>
            <Text style={styles.idleText}>Freeda Radio · waiting for a station</Text>
          </TouchableOpacity>
        </View>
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
