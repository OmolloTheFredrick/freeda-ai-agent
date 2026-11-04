import { useMemo } from 'react';
import { useWindowDimensions } from 'react-native';

/**
 * Launcher metrics.
 *
 * On the TV one CSS pixel is one dp (density 320, 1920x1080 physical, so the
 * window is 960x540 dp). The design is written in vh/vw, so keeping those units
 * lets the native layout match it directly instead of translating numbers.
 */
export function useMetrics() {
  const { width, height } = useWindowDimensions();
  return useMemo(
    () => ({
      width,
      height,
      vh: (value: number) => (height * value) / 100,
      vw: (value: number) => (width * value) / 100,
    }),
    [width, height]
  );
}

export type Metrics = ReturnType<typeof useMetrics>;

export const COLORS = {
  background: '#020714',

  brandTitle: '#dce9ff',
  brandSub: '#6f86ad',

  iconIdle: '#93a9cc',
  iconBoxBackground: 'rgba(10,24,52,0.55)',
  iconBoxBorder: 'rgba(70,130,230,0.18)',
  clock: '#cfe0ff',
  clockRule: 'rgba(90,130,200,0.25)',

  // Straight from the desktop weather widget (`freeda.py` BAR_PAGE) so the TV
  // panel and the desktop bar read as the same design.
  weatherTime: '#f2f7ff',
  weatherTemp: '#f2f7ff',
  weatherDate: '#dbe8ff',
  weatherRange: '#8fa6cc',
  weatherCond: '#cfe0ff',
  weatherLoc: '#9db4d9',

  accent: '#00b0ff',
  accentSoft: '#5cc8ff',
  accentFill: 'rgba(0,120,220,0.22)',

  heading: '#ffffff',
  body: 'rgba(210,226,250,0.6)',

  panelBackground: 'rgba(8,22,48,0.62)',
  panelBorder: 'rgba(64,130,240,0.22)',
  panelDivider: 'rgba(90,130,200,0.18)',

  rowIcon: '#59a8ff',
  rowLabel: '#7d90b3',
  rowValue: '#e2ecfb',

  cardBackground: 'rgba(10,26,56,0.55)',
  cardBorder: 'rgba(60,120,220,0.2)',
  cardBackgroundFocused: 'rgba(14,38,80,0.82)',
  cardIcon: '#9fb4d8',
  cardIconBackground: 'rgba(30,52,96,0.7)',
  cardIconBackgroundFocused: 'rgba(0,150,255,0.18)',
  cardName: '#d8e6fb',
  cardDesc: '#7186a8',

  footerText: '#7186a8',
  footerStrong: '#a9bede',
  online: '#3ddc84',

  micBackground: 'rgba(12,30,64,0.8)',
  micBorder: 'rgba(80,140,230,0.35)',
  micColor: '#8fb6e8',
} as const;