import React from 'react';
import Svg, {
  Circle,
  Defs,
  G,
  Line,
  LinearGradient,
  RadialGradient,
  Rect,
  Stop,
} from 'react-native-svg';

export type WeatherKind = 'partly' | 'cloud';

type Props = {
  size: number;
  kind?: WeatherKind;
};

// The same eight rays the desktop widget draws, on the same 64x64 viewBox.
const RAYS = Array.from({ length: 8 }, (_, i) => (i * Math.PI) / 4);

/** The widget's cloud: three puffs and a rounded base. */
function Cloud() {
  return (
    <>
      <Circle cx={24} cy={40} r={10} />
      <Circle cx={36} cy={33} r={13} />
      <Circle cx={47} cy={41} r={9} />
      <Rect x={24} y={40} width={23} height={10} rx={5} />
    </>
  );
}

/**
 * Freeda's desktop weather glyph, ported from `freeda.py` (BAR_PAGE). A lit sun
 * behind a soft gradient cloud, drawn at the exact geometry the desktop bar
 * uses so the two read as one design.
 */
export function WeatherIcon({ size, kind = 'partly' }: Props) {
  return (
    <Svg width={size} height={size} viewBox="0 0 64 64">
      <Defs>
        <RadialGradient id="wxSun" cx="40%" cy="38%" r="70%">
          <Stop offset="0" stopColor="#ffe27a" />
          <Stop offset="1" stopColor="#ffa62b" />
        </RadialGradient>
        <LinearGradient id="wxCloud" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#ffffff" />
          <Stop offset="1" stopColor="#a9c7ee" />
        </LinearGradient>
        <LinearGradient id="wxDark" x1="0" y1="0" x2="0" y2="1">
          <Stop offset="0" stopColor="#a7b4cc" />
          <Stop offset="1" stopColor="#5f6d88" />
        </LinearGradient>
      </Defs>

      {kind === 'partly' && (
        <G>
          <G stroke="#ffc94d" strokeWidth={2.6} strokeLinecap="round">
            {RAYS.map((angle, index) => (
              <Line
                key={index}
                x1={24 + Math.cos(angle) * 14}
                y1={24 + Math.sin(angle) * 14}
                x2={24 + Math.cos(angle) * 19}
                y2={24 + Math.sin(angle) * 19}
              />
            ))}
          </G>
          <Circle cx={24} cy={24} r={10} fill="url(#wxSun)" />
        </G>
      )}

      {kind === 'cloud' ? (
        <>
          <G translate="-6,-8" scale={0.85} fill="url(#wxDark)">
            <Cloud />
          </G>
          <G translate="4,2" fill="url(#wxCloud)">
            <Cloud />
          </G>
        </>
      ) : (
        <G translate="4,4" fill="url(#wxCloud)">
          <Cloud />
        </G>
      )}
    </Svg>
  );
}
