/**
 * The apps shown on the Apps screen.
 *
 * `package` is the Android package to launch. When it is missing, or when it
 * is not installed on the TV, the tile is rendered as "(please install)" and
 * cannot be launched — see `AppsScreen`.
 *
 * The installed/not-installed state is resolved at runtime, not baked in:
 * `IntentLauncher.getApplicationIconAsync` returns the real launcher icon for
 * an installed package and an empty string otherwise.
 */

export type AppCategory = 'productivity' | 'development' | 'media' | 'tools' | 'system';

export type AppEntry = {
  id: string;
  name: string;
  desc: string;
  categories: AppCategory[];
  /** Android package name, when the app exists on the TV. */
  package?: string;
  /** Deep link used by built-in Freeda player apps. */
  launchUrl?: string;
  /** Short badge used when the real icon is not available. */
  badge: string;
  /** Badge tint. */
  accent: string;
};

export const FREEDA_PLAYER_PACKAGE = 'com.fredomollo.radiowidget';
export const FREEDA_PLAYER_ACTIVITY = `${FREEDA_PLAYER_PACKAGE}.MainActivity`;

export const APPS: AppEntry[] = [
  {
    id: 'freeda-movie',
    name: 'Freeda Movie',
    desc: 'Movie player',
    categories: ['media'],
    launchUrl: 'freedamovie://open',
    badge: 'M',
    accent: '#C084FC',
  },
  {
    id: 'freeda-video',
    name: 'Freeda Video',
    desc: 'Video player',
    categories: ['media'],
    launchUrl: 'freedavideo://open',
    badge: 'V',
    accent: '#38BDF8',
  },
  {
    id: 'freeda-radio',
    name: 'Freeda Radio',
    desc: 'Radio player',
    categories: ['media'],
    launchUrl: 'freedaradio://open',
    badge: 'R',
    accent: '#34D399',
  },
  {
    id: 'freeda-music',
    name: 'Freeda Music',
    desc: 'Music player',
    categories: ['media'],
    launchUrl: 'freedamusic://open',
    badge: 'MU',
    accent: '#F472B6',
  },
  {
    id: 'chrome',
    name: 'Chrome',
    desc: 'Browse the web',
    categories: ['tools', 'productivity'],
    package: 'com.android.chrome',
    badge: 'C',
    accent: '#4285F4',
  },
  {
    id: 'youtube',
    name: 'YouTube',
    desc: 'Watch videos',
    categories: ['media'],
    package: 'com.google.android.youtube.tv',
    badge: 'Y',
    accent: '#FF0033',
  },
  {
    id: 'netflix',
    name: 'Netflix',
    desc: 'Movies & shows',
    categories: ['media'],
    package: 'com.netflix.ninja',
    badge: 'N',
    accent: '#E50914',
  },
  {
    id: 'plex',
    name: 'Plex',
    desc: 'Your media library',
    categories: ['media'],
    package: 'com.plexapp.android',
    badge: 'P',
    accent: '#E5A00D',
  },
  {
    id: 'vlc',
    name: 'VLC',
    desc: 'Play anything',
    categories: ['media', 'tools'],
    package: 'org.videolan.vlc',
    badge: 'VLC',
    accent: '#FF8800',
  },
  {
    id: 'movieark',
    name: 'MovieArk',
    desc: 'TCL movies',
    categories: ['media'],
    package: 'com.tcl.movieark',
    badge: 'MA',
    accent: '#8B5CF6',
  },
  {
    id: 'watchit',
    name: 'WatchIt',
    desc: 'Stream & catch up',
    categories: ['media'],
    package: 'com.watchit.vod',
    badge: 'WI',
    accent: '#22D3EE',
  },
  {
    id: 'nba',
    name: 'NBA',
    desc: 'Game Time',
    categories: ['media'],
    package: 'com.nbaimd.gametime.nba2011',
    badge: 'NBA',
    accent: '#F97316',
  },
  {
    id: 'browser',
    name: 'TCL Browser',
    desc: 'Browse the web',
    categories: ['tools', 'productivity'],
    package: 'com.tcl.browser',
    badge: 'TB',
    accent: '#2FA8FF',
  },
  {
    id: 'vscode',
    name: 'VS Code',
    desc: 'Code editor',
    categories: ['development'],
    package: 'com.microsoft.vscode',
    badge: 'VS',
    accent: '#3BA7F0',
  },
  {
    id: 'github',
    name: 'GitHub',
    desc: 'Repositories',
    categories: ['development'],
    package: 'com.github.android',
    badge: 'GH',
    accent: '#E6EDF7',
  },
  {
    id: 'freeda',
    name: 'Freeda Chat',
    desc: 'AI assistant',
    categories: ['productivity', 'system'],
    // No package yet: the chat screen is not part of the TV build.
    badge: 'F',
    accent: '#38BDF8',
  },
];

export type CategoryKey = 'all' | AppCategory;

export const CATEGORIES: { key: CategoryKey; label: string }[] = [
  { key: 'all', label: 'All Apps' },
  { key: 'productivity', label: 'Productivity' },
  { key: 'development', label: 'Development' },
  { key: 'media', label: 'Media' },
  { key: 'tools', label: 'Tools' },
  { key: 'system', label: 'System' },
];

export function countFor(category: CategoryKey): number {
  return category === 'all'
    ? APPS.length
    : APPS.filter((app) => app.categories.includes(category)).length;
}

/** Key used to key the installed/not-installed map. */
export type InstallState = { installed: boolean; icon: string };
