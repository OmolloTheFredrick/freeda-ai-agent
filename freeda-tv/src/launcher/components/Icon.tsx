import React, { type ReactNode } from 'react';
import Svg, { Circle, G, Path, Rect } from 'react-native-svg';

/**
 * The launcher's icons, drawn from the same 24x24 path data the HTML design
 * used. Keeping them as SVG paths (rather than an icon font) means no font
 * load on start-up, no glyph-name guessing, and no flash of missing icons.
 */
export type IconName =
  | 'chat'
  | 'tasks'
  | 'files'
  | 'apps'
  | 'calendar'
  | 'settings'
  | 'wifi'
  | 'bluetooth'
  | 'cloud'
  | 'clock'
  | 'message'
  | 'mic'
  | 'sparkles'
  | 'home'
  | 'search';

const shapes: Record<IconName, (color: string) => ReactNode> = {
  chat: () => (
    <Path d="M20.5 11.6a7.9 7.9 0 0 1-8 7.9 8.6 8.6 0 0 1-3.5-.7L4 20.5l1.8-4.8a7.9 7.9 0 0 1-1.3-4.4 8 8 0 0 1 8-7.7 8 8 0 0 1 8 8z" />
  ),
  tasks: () => (
    <>
      <Rect x={3.5} y={3.5} width={17} height={17} rx={3} />
      <Path d="m8.2 12.2 2.5 2.5 5.2-5.4" />
    </>
  ),
  files: () => (
    <Path d="M3.5 7.2a2 2 0 0 1 2-2h3.8l1.9 2h7.3a2 2 0 0 1 2 2v7.6a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" />
  ),
  apps: () => (
    <>
      <Rect x={3.5} y={3.5} width={7} height={7} rx={1.6} />
      <Rect x={13.5} y={3.5} width={7} height={7} rx={1.6} />
      <Rect x={3.5} y={13.5} width={7} height={7} rx={1.6} />
      <Rect x={13.5} y={13.5} width={7} height={7} rx={1.6} />
    </>
  ),
  calendar: () => (
    <>
      <Rect x={3.5} y={5} width={17} height={15.5} rx={2.4} />
      <Path d="M3.5 10h17M8.3 3v4M15.7 3v4" />
    </>
  ),
  settings: () => (
    <>
      <Circle cx={12} cy={12} r={3.1} />
      <Path d="M19.2 14.6a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5v.2a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1z" />
    </>
  ),
  wifi: (color) => (
    <>
      <Path d="M2.5 8.6a15 15 0 0 1 19 0" />
      <Path d="M5.6 12a10.4 10.4 0 0 1 12.8 0" />
      <Path d="M8.9 15.4a5.6 5.6 0 0 1 6.2 0" />
      <Circle cx={12} cy={18.6} r={0.7} fill={color} stroke="none" />
    </>
  ),
  bluetooth: () => <Path d="m7 7 10 10-5 4V3l5 4L7 17" />,
  cloud: () => (
    <>
      <Path d="M6.4 17.5a4 4 0 0 1 .4-8 5.4 5.4 0 0 1 10.3 1.3 3.4 3.4 0 0 1-.6 6.7z" />
      <Path d="M17 15.4a3.2 3.2 0 0 0 .3-6.4" />
    </>
  ),
  clock: () => (
    <>
      <Circle cx={12} cy={12} r={8.6} />
      <Path d="M12 7.4V12l3.2 2" />
    </>
  ),
  message: () => (
    <Path d="M20.4 11.5a7.6 7.6 0 0 1-7.7 7.6 8.3 8.3 0 0 1-3.4-.7L5 20.5l1.7-4.6a7.6 7.6 0 0 1-1.2-4.2 7.7 7.7 0 0 1 7.7-7.4 7.6 7.6 0 0 1 7.2 7.2z" />
  ),
  mic: () => (
    <>
      <Rect x={9.2} y={3.2} width={5.6} height={10.4} rx={2.8} />
      <Path d="M5.4 11.2a6.6 6.6 0 0 0 13.2 0M12 17.8v3M8.6 20.8h6.8" />
    </>
  ),
  sparkles: () => (
    <>
      <Path d="m12 3 1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6z" />
      <Path d="m18.5 15 .8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z" />
    </>
  ),
  home: () => (
    <>
      <Path d="M4 10.6 12 4l8 6.6" />
      <Path d="M6 9.6V19a1 1 0 0 0 1 1h3.4v-4.6h3.2V20H17a1 1 0 0 0 1-1V9.6" />
    </>
  ),
  search: () => (
    <>
      <Circle cx={11} cy={11} r={6.4} />
      <Path d="m16 16 4 4" />
    </>
  ),
};

type Props = {
  name: IconName;
  size: number;
  color: string;
  strokeWidth?: number;
};

export function Icon({ name, size, color, strokeWidth = 1.8 }: Props) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24">
      <G
        fill="none"
        stroke={color}
        strokeWidth={strokeWidth}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {shapes[name](color)}
      </G>
    </Svg>
  );
}