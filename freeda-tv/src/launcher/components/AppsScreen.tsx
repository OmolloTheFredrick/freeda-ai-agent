import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import * as IntentLauncher from 'expo-intent-launcher';

import { APPS, CATEGORIES, FREEDA_PLAYER_PACKAGE, countFor, type AppEntry, type CategoryKey, type InstallState } from '../apps';
import { Backdrop } from './Backdrop';
import { Footer } from './Footer';
import { Icon, type IconName } from './Icon';
import { MiniOrb } from './MiniOrb';
import { COLORS, type Metrics } from '../theme';

type Props = {
  metrics: Metrics;
  clock: string;
  onHome: () => void;
  onSettings: () => void;
  onMic: () => void;
};

const COLS = 4;

/**
 * The Apps screen.
 *
 * Layout follows the launcher's approach: native view tree and D-pad focus
 * straight out of the platform focus engine, no WebView, no per-frame canvas.
 * The decorative Freeda face is a static image (`MiniOrb`), so this screen
 * costs nothing while it is open beyond layout.
 */
export function AppsScreen({ metrics, clock, onHome, onSettings, onMic }: Props) {
  const { vh, vw, width } = metrics;
  const [category, setCategory] = useState<CategoryKey>('all');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState<Record<string, InstallState>>({});
  const [recent, setRecent] = useState<string[]>([]);
  const [notice, setNotice] = useState('');

  // Resolve what is actually installed. `getApplicationIconAsync` throws
  // `PackageNotFoundException` for a package that is not on the TV, but it
  // resolves with an empty string when the package exists and its icon just is
  // not a bitmap/adaptive drawable (some TCL and Plex apps). So the throw — not
  // the icon — is the install signal; an empty icon simply falls back to the
  // badge.
  useEffect(() => {
    let alive = true;
    (async () => {
      const entries = await Promise.all(
        APPS.map(async (app) => {
          if (app.launchUrl) {
            return [app.id, { installed: true, icon: '' }] as const;
          }
          if (!app.package) {
            return [app.id, { installed: false, icon: '' }] as const;
          }
          try {
            const icon = await IntentLauncher.getApplicationIconAsync(app.package);
            return [app.id, { installed: true, icon }] as const;
          } catch (error) {
            // `PackageNotFoundException` ("Package not found: …") means the app
            // is genuinely absent. Any other failure means the package is there
            // but its icon drawable could not be rasterised (some adaptive
            // icons), so it is installed, just without a bitmap icon.
            const message = String(
              (error as { message?: string } | undefined)?.message ?? error
            );
            if (message.includes('Package not found')) {
              return [app.id, { installed: false, icon: '' }] as const;
            }
            console.warn(`[apps] ${app.package} installed, icon unavailable: ${message}`);
            return [app.id, { installed: true, icon: '' }] as const;
          }
        })
      );
      if (alive) {
        setStatus(Object.fromEntries(entries));
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  const launch = useCallback(
    (app: AppEntry) => {
      const state = status[app.id];
      if (app.launchUrl) {
        IntentLauncher.startActivityAsync('android.intent.action.VIEW', {
          data: app.launchUrl,
          packageName: FREEDA_PLAYER_PACKAGE,
        })
          .then(() => setNotice(''))
          .catch((error: unknown) => {
            setNotice(`Could not open ${app.name}.`);
            console.warn(`[apps] built-in player launch failed (${app.id}):`, String(error ?? ''));
          });
        setRecent((prev) => [app.id, ...prev.filter((id) => id !== app.id)].slice(0, 5));
        return;
      }
      if (!app.package || !state?.installed) {
        setNotice(`${app.name} is not installed on this TV yet.`);
        return;
      }
      try {
        IntentLauncher.openApplication(app.package);
        setNotice('');
      } catch (error) {
        setNotice(`Could not open ${app.name}.`);
        console.warn('[apps] launch failed:', String(error ?? ''));
      }
      setRecent((prev) => [app.id, ...prev.filter((id) => id !== app.id)].slice(0, 5));
    },
    [status]
  );

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return APPS.filter((app) => {
      if (category !== 'all' && !app.categories.includes(category)) return false;
      if (!needle) return true;
      return (
        app.name.toLowerCase().includes(needle) || app.desc.toLowerCase().includes(needle)
      );
    });
  }, [category, query]);

  const recentApps = useMemo(() => {
    const ids = recent.length
      ? recent
      : APPS.filter((app) => status[app.id]?.installed)
          .slice(0, 5)
          .map((app) => app.id);
    return ids
      .map((id) => APPS.find((app) => app.id === id))
      .filter((app): app is AppEntry => Boolean(app));
  }, [recent, status]);

  const title =
    CATEGORIES.find((entry) => entry.key === category)?.label ?? 'Apps';
  const gapX = vw(1.2);
  // Floor so four tiles plus gaps cannot round to one pixel wider than the
  // content box (which pushed the last column onto its own row).
  const tileWidth =
    Math.floor((width - vw(24) - vw(3.2) - gapX * (COLS - 1)) / COLS) - 1;

  return (
    <View style={styles.root}>
      <Backdrop />

      {/* Header */}
      <View
        style={[
          styles.header,
          { height: vh(9), paddingHorizontal: vw(3.2) },
        ]}
      >
        <View style={[styles.headerLeft, { gap: vw(2) }]}>
          <Pressable
            focusable
            accessibilityRole="button"
            accessibilityLabel="Freeda home"
            onPress={onHome}
            style={styles.brand}
          >
            <View
              style={[
                styles.brandDot,
                { width: vh(3.4), height: vh(3.4), borderRadius: vh(1.7) },
              ]}
            >
              <Icon name="sparkles" size={vh(1.8)} color={COLORS.accentSoft} />
            </View>
            <Text style={[styles.brandName, { fontSize: vh(2.05) }]}>Freeda</Text>
          </Pressable>

          <View style={[styles.nav, { gap: vw(0.8) }]}>
            <NavPill label="Home" icon="home" vh={vh} vw={vw} onPress={onHome} />
            <NavPill label="Apps" icon="apps" active vh={vh} vw={vw} onPress={() => setNotice('Apps is already open.')} />
            <NavPill label="Files" icon="files" vh={vh} vw={vw} onPress={() => setNotice('Files is not available on this TV yet.')} />
            <NavPill label="Tasks" icon="tasks" vh={vh} vw={vw} onPress={() => setNotice('Tasks is not available on this TV yet.')} />
            <NavPill label="Calendar" icon="calendar" vh={vh} vw={vw} onPress={() => setNotice('Calendar is not available on this TV yet.')} />
          </View>
        </View>

        <View style={[styles.status, { gap: vw(1.1) }]}>
          <StatusGlyph name="wifi" size={vh(1.7)} color={COLORS.iconIdle} />
          <StatusGlyph name="bluetooth" size={vh(1.7)} color={COLORS.iconIdle} />
          <Pressable
            focusable
            accessibilityRole="button"
            accessibilityLabel="Settings"
            onPress={onSettings}
            style={({ pressed }) => [
              styles.settings,
              { width: vh(3.2), height: vh(3.2), borderRadius: vh(1) },
              pressed && styles.settingsPressed,
            ]}
          >
            <Icon name="settings" size={vh(1.7)} color={COLORS.iconIdle} />
          </Pressable>
          <Text
            style={[
              styles.clock,
              { fontSize: vh(1.55), paddingLeft: vw(1.2) },
            ]}
          >
            {clock}
          </Text>
        </View>
      </View>

      {/* Sidebar: search + categories */}
      <View style={[styles.sidebar, { left: vw(3.2), top: vh(10.5), width: vw(19) }]}>
        <View
          style={[
            styles.search,
            { height: vh(4), borderRadius: vh(1.1), paddingHorizontal: vw(1.1) },
          ]}
        >
          <Icon name="search" size={vh(1.4)} color={COLORS.brandSub} />
          <TextInput
            value={query}
            onChangeText={setQuery}
            placeholder="Search apps…"
            placeholderTextColor={COLORS.cardDesc}
            style={[styles.searchInput, { fontSize: vh(1.5) }]}
          />
        </View>

        <View style={{ marginTop: vh(1.6), gap: vh(0.7) }}>
          {CATEGORIES.map((entry) => (
            <CategoryButton
              key={entry.key}
              label={entry.label}
              count={countFor(entry.key)}
              active={category === entry.key}
              vh={vh}
              onPress={() => {
                setCategory(entry.key);
                setNotice('');
              }}
            />
          ))}
        </View>
      </View>

      {/* App grid */}
      <View
        style={[
          styles.content,
          { left: vw(24), top: vh(10.5), right: vw(3.2) },
        ]}
      >
        <Text style={[styles.title, { fontSize: vh(2.7) }]}>{title}</Text>
        <Text style={[styles.subtitle, { fontSize: vh(1.45), marginTop: vh(0.2) }]}>
          Your apps, tools and services
        </Text>

        <ScrollView
          style={{ marginTop: vh(1.6) }}
          contentContainerStyle={{ flexDirection: 'row', flexWrap: 'wrap', gap: gapX }}
          showsVerticalScrollIndicator={false}
        >
          {visible.map((app, index) => (
            <AppTile
              key={app.id}
              app={app}
              state={status[app.id]}
              width={tileWidth}
              height={vh(16)}
              vh={vh}
              preferredFocus={index === 0}
              onLaunch={launch}
            />
          ))}
        </ScrollView>
      </View>

      {/* Bottom: recently used + mini orb */}
      <View
        style={[
          styles.bottom,
          { left: vw(3.2), right: vw(3.2), bottom: vh(8.5) },
        ]}
      >
        <View style={[styles.recentWrap, { gap: vh(0.9) }]}>
          <Text style={[styles.sectionLabel, { fontSize: vh(1.35) }]}>Recently used</Text>
          <View style={[styles.recentRow, { gap: vw(0.9) }]}>
            {recentApps.map((app) => (
              <RecentPill
                key={app.id}
                app={app}
                state={status[app.id]}
                vh={vh}
                onPress={() => launch(app)}
              />
            ))}
          </View>
        </View>

        <View style={[styles.quoteWrap, { gap: vw(1.4) }]}>
          <View style={styles.quote}>
            <Text style={[styles.quoteText, { fontSize: vh(1.45) }]}>“Better tools.</Text>
            <Text style={[styles.quoteText, { fontSize: vh(1.45) }]}>Bigger dreams.”</Text>
            <Text style={[styles.quoteBy, { fontSize: vh(1.25) }]}>— Freeda</Text>
          </View>
          <MiniOrb size={vh(15)} />
        </View>
      </View>

      {notice ? (
        <View style={[styles.notice, { left: vw(24), bottom: vh(5.4) }]}>
          <Text style={[styles.noticeText, { fontSize: vh(1.35) }]}>{notice}</Text>
        </View>
      ) : null}

      <Footer metrics={metrics} onMic={onMic} />
    </View>
  );
}

type Vh = (value: number) => number;

function NavPill({
  label,
  icon,
  active = false,
  vh,
  vw,
  onPress,
}: {
  label: string;
  icon: IconName;
  active?: boolean;
  vh: Vh;
  vw: Vh;
  onPress: () => void;
}) {
  const [focused, setFocused] = useState(false);
  return (
    <Pressable
      focusable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={[
        styles.navPill,
        { paddingHorizontal: vw(1.6), paddingVertical: vh(0.7) },
        active && styles.navActive,
        focused && styles.navFocused,
      ]}
    >
      <Icon name={icon} size={vh(1.3)} color={focused || active ? COLORS.accentSoft : COLORS.brandSub} />
      <Text style={[styles.navText, { fontSize: vh(1.5) }, (focused || active) && styles.navTextActive]}>
        {label}
      </Text>
    </Pressable>
  );
}

function StatusGlyph({
  name,
  size,
  color,
}: {
  name: 'wifi' | 'bluetooth';
  size: number;
  color: string;
}) {
  return (
    <View style={{ width: size * 1.9, height: size * 1.9, alignItems: 'center', justifyContent: 'center' }}>
      <Icon name={name} size={size} color={color} />
    </View>
  );
}

function CategoryButton({
  label,
  count,
  active,
  vh,
  onPress,
}: {
  label: string;
  count: number;
  active: boolean;
  vh: Vh;
  onPress: () => void;
}) {
  const [focused, setFocused] = useState(false);
  return (
    <Pressable
      focusable
      accessibilityRole="button"
      accessibilityLabel={`${label}, ${count} apps`}
      onPress={onPress}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={[
        styles.category,
        { height: vh(4.2), borderRadius: vh(1.1), paddingHorizontal: vh(1.1) },
        active && styles.categoryActive,
        focused && styles.categoryFocused,
      ]}
    >
      <Text
        style={[
          styles.categoryLabel,
          { fontSize: vh(1.5) },
          active && styles.categoryLabelActive,
          focused && styles.categoryLabelFocused,
        ]}
      >
        {label}
      </Text>
      <Text style={[styles.categoryCount, { fontSize: vh(1.35) }]}>{count}</Text>
    </Pressable>
  );
}

function AppTile({
  app,
  state,
  width,
  height,
  vh,
  preferredFocus,
  onLaunch,
}: {
  app: AppEntry;
  state?: InstallState;
  width: number;
  height: number;
  vh: Vh;
  preferredFocus: boolean;
  onLaunch: (app: AppEntry) => void;
}) {
  const [focused, setFocused] = useState(false);
  const installed = Boolean(state?.installed);

  return (
    <Pressable
      focusable
      hasTVPreferredFocus={preferredFocus}
      accessibilityRole="button"
      accessibilityLabel={`${app.name}. ${installed ? app.desc : 'Please install'}`}
      onPress={() => onLaunch(app)}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={[
        styles.tile,
        {
          width,
          height,
          borderRadius: vh(1.6),
          paddingVertical: vh(1.2),
        },
        focused && styles.tileFocused,
        !installed && styles.tileMissing,
      ]}
    >
      <View
        style={[
          styles.tileIcon,
          {
            width: vh(6),
            height: vh(6),
            borderRadius: vh(1.5),
            backgroundColor: `${app.accent}22`,
          },
        ]}
      >
        {state?.icon ? (
          <Image
            source={{ uri: state.icon }}
            style={{ width: vh(4.2), height: vh(4.2) }}
            resizeMode="contain"
          />
        ) : (
          <Text
            style={[
              styles.badge,
              { fontSize: app.badge.length > 2 ? vh(1.5) : vh(2.05), color: app.accent },
            ]}
          >
            {app.badge}
          </Text>
        )}
      </View>

      <Text
        style={[
          styles.tileName,
          { fontSize: vh(1.6), marginTop: vh(0.8) },
          focused && styles.tileNameFocused,
        ]}
        numberOfLines={1}
      >
        {app.name}
      </Text>
      <Text
        style={[
          styles.tileDesc,
          { fontSize: vh(1.35), marginTop: vh(0.2) },
          !installed && styles.tileInstall,
        ]}
        numberOfLines={1}
      >
        {installed ? app.desc : 'please install'}
      </Text>
    </Pressable>
  );
}

function RecentPill({
  app,
  state,
  vh,
  onPress,
}: {
  app: AppEntry;
  state?: InstallState;
  vh: Vh;
  onPress: () => void;
}) {
  const [focused, setFocused] = useState(false);
  return (
    <Pressable
      focusable
      accessibilityRole="button"
      accessibilityLabel={app.name}
      onPress={onPress}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
      style={[
        styles.recentPill,
        { height: vh(4.2), borderRadius: vh(1.1), paddingHorizontal: vh(1.1), gap: vh(0.8) },
        focused && styles.recentFocused,
      ]}
    >
      {state?.icon ? (
        <Image source={{ uri: state.icon }} style={{ width: vh(2.2), height: vh(2.2) }} />
      ) : (
        <Text style={[styles.recentBadge, { fontSize: vh(1.3), color: app.accent }]}>
          {app.badge}
        </Text>
      )}
      <Text
        style={[styles.recentName, { fontSize: vh(1.35) }, focused && styles.recentNameFocused]}
      >
        {app.name}
      </Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: COLORS.background },

  header: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  headerLeft: { flexDirection: 'row', alignItems: 'center' },
  brand: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  brandDot: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(0,120,220,0.22)',
    boxShadow: '0 0 12px rgba(0,160,255,0.45)',
  },
  brandName: { color: COLORS.brandTitle, fontWeight: '600', letterSpacing: 0.5 },
  nav: { flexDirection: 'row', alignItems: 'center' },
  navPill: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    borderRadius: 999,
  },
  navActive: {
    backgroundColor: 'rgba(0,120,245,0.55)',
    boxShadow: '0 0 14px rgba(0,140,255,0.45)',
  },
  navFocused: {
    backgroundColor: 'rgba(0,140,255,0.28)',
    boxShadow: '0 0 12px rgba(0,160,255,0.5)',
  },
  navText: { color: COLORS.brandSub },
  navTextActive: { color: COLORS.heading, fontWeight: '600' },

  status: { flexDirection: 'row', alignItems: 'center' },
  settings: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.iconBoxBackground,
  },
  settingsPressed: { backgroundColor: COLORS.accentFill },
  clock: { color: COLORS.clock, letterSpacing: 0.6, borderLeftWidth: 1, borderLeftColor: COLORS.clockRule },

  sidebar: { position: 'absolute' },
  search: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
    backgroundColor: 'rgba(6,18,42,0.6)',
  },
  searchInput: { flex: 1, color: COLORS.heading, padding: 0 },

  category: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: 'rgba(6,18,42,0.42)',
  },
  categoryActive: { backgroundColor: 'rgba(0,110,230,0.55)' },
  categoryFocused: {
    backgroundColor: 'rgba(0,140,255,0.3)',
    boxShadow: '0 0 14px rgba(0,140,255,0.4)',
  },
  categoryLabel: { color: COLORS.brandSub },
  categoryLabelActive: { color: COLORS.heading, fontWeight: '600' },
  categoryLabelFocused: { color: COLORS.heading },
  categoryCount: { color: COLORS.cardDesc },

  content: { position: 'absolute' },
  title: { color: COLORS.heading, fontWeight: '700', letterSpacing: 0.2 },
  subtitle: { color: COLORS.cardDesc },

  tile: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(6,18,42,0.46)',
  },
  tileFocused: {
    backgroundColor: 'rgba(12,34,72,0.8)',
    boxShadow: '0 0 20px rgba(0,140,255,0.45)',
  },
  tileMissing: { opacity: 0.6 },
  tileIcon: { alignItems: 'center', justifyContent: 'center' },
  badge: { fontWeight: '800', letterSpacing: 0.5 },
  tileName: { color: COLORS.cardName, fontWeight: '600' },
  tileNameFocused: { color: COLORS.heading },
  tileDesc: { color: COLORS.cardDesc },
  tileInstall: { color: '#f0a95a' },

  bottom: {
    position: 'absolute',
    flexDirection: 'row',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
  },
  recentWrap: { flex: 1 },
  sectionLabel: { color: COLORS.cardDesc },
  recentRow: { flexDirection: 'row', alignItems: 'center' },
  recentPill: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(6,18,42,0.5)',
  },
  recentFocused: {
    backgroundColor: 'rgba(12,34,72,0.8)',
    boxShadow: '0 0 14px rgba(0,140,255,0.45)',
  },
  recentBadge: { fontWeight: '800' },
  recentName: { color: COLORS.cardName },
  recentNameFocused: { color: COLORS.heading },

  quoteWrap: { flexDirection: 'row', alignItems: 'center' },
  quote: { alignItems: 'flex-end' },
  quoteText: { color: COLORS.body },
  quoteBy: { color: COLORS.accentSoft, marginTop: 2 },

  notice: { position: 'absolute' },
  noticeText: { color: '#f0a95a' },
});
