import React from 'react';
import Svg, { Path, Rect } from 'react-native-svg';

/** Geometrically centered play/pause glyph for the circular TV controls. */
export function PlayGlyph({ size = 18, color = '#fff', playing = false }: {
  size?: number;
  color?: string;
  playing?: boolean;
}) {
  return (
    <Svg width={size} height={size} viewBox="0 0 24 24" accessibilityElementsHidden>
      {playing ? (
        <>
          <Rect x="5" y="4" width="5" height="16" rx="1" fill={color} />
          <Rect x="14" y="4" width="5" height="16" rx="1" fill={color} />
        </>
      ) : (
        <Path d="M8 4.5a1 1 0 0 1 1.5-.86l12 7.5a1 1 0 0 1 0 1.72l-12 7.5A1 1 0 0 1 8 19.5z" fill={color} />
      )}
    </Svg>
  );
}
