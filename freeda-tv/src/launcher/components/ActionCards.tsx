import React, { useEffect, useMemo, useState } from 'react';
import { Animated, Pressable, StyleSheet, Text, View } from 'react-native';

import { Icon, type IconName } from './Icon';
import { COLORS, type Metrics } from '../theme';

export type ActionId = 'chat' | 'files' | 'apps';

type Card = { id: ActionId; icon: IconName; name: string; desc: string };

const CARDS: Card[] = [
  { id: 'chat', icon: 'chat', name: 'Chat', desc: 'Ask anything' },
  { id: 'files', icon: 'files', name: 'Files', desc: 'Find & open files' },
  { id: 'apps', icon: 'apps', name: 'Apps', desc: 'Launch tools' },
];

// The row used to hold six cards edge to edge. Keep that same per-card width
// (the row spans 100vw minus the 3.2vw gutters, minus the five 1.2vw gaps,
// divided six ways) so the three remaining cards are the size they always
// were, just centred instead of stretched.
const CARD_WIDTH_VW = (100 - 2 * 3.2 - 5 * 1.2) / 6;
const ROW_WIDTH_VW = CARDS.length * CARD_WIDTH_VW + (CARDS.length - 1) * 1.2;
const ROW_LEFT_VW = (100 - ROW_WIDTH_VW) / 2;

type CardProps = {
  card: Card;
  metrics: Metrics;
  preferredFocus: boolean;
  onAction: (id: ActionId) => void;
};

function ActionCard({ card, metrics, preferredFocus, onAction }: CardProps) {
  const { vh } = metrics;
  const [focused, setFocused] = useState(false);
  const lift = useMemo(() => new Animated.Value(0), []);

  useEffect(() => {
    Animated.timing(lift, {
      toValue: focused ? -vh(0.45) : 0,
      duration: 140,
      useNativeDriver: true,
    }).start();
  }, [focused, lift, vh]);

  return (
    <Animated.View style={[styles.cell, { transform: [{ translateY: lift }] }]}>
      <Pressable
        focusable
        hasTVPreferredFocus={preferredFocus}
        accessibilityRole="button"
        accessibilityLabel={`${card.name}. ${card.desc}`}
        onPress={() => onAction(card.id)}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        style={[
          styles.card,
          {
            borderRadius: vh(1.6),
            paddingVertical: vh(1.2),
            paddingHorizontal: vh(1),
          },
          focused && {
            backgroundColor: COLORS.cardBackgroundFocused,
            borderColor: COLORS.accent,
            boxShadow: [
              {
                offsetX: 0,
                offsetY: vh(1.4),
                blurRadius: vh(3.4),
                spreadDistance: -vh(1),
                color: 'rgba(0,150,255,0.5)',
              },
              {
                offsetX: 0,
                offsetY: 0,
                blurRadius: vh(1.8),
                spreadDistance: -vh(0.2),
                color: 'rgba(0,176,255,0.18)',
                inset: true,
              },
            ],
          },
        ]}
      >
        <View
          style={[
            styles.iconTile,
            {
              width: vh(4.4),
              height: vh(4.4),
              borderRadius: vh(1.2),
            },
            focused && {
              backgroundColor: COLORS.cardIconBackgroundFocused,
              boxShadow: [
                {
                  offsetX: 0,
                  offsetY: 0,
                  blurRadius: vh(1.4),
                  spreadDistance: -vh(0.2),
                  color: 'rgba(0,176,255,0.25)',
                  inset: true,
                },
              ],
            },
          ]}
        >
          <Icon
            name={card.icon}
            size={vh(2.2)}
            color={focused ? COLORS.accentSoft : COLORS.cardIcon}
            strokeWidth={1.7}
          />
        </View>

        <Text
          style={[
            styles.name,
            { fontSize: vh(1.85), marginTop: vh(1) },
            focused && styles.nameFocused,
          ]}
        >
          {card.name}
        </Text>
        <Text style={[styles.desc, { fontSize: vh(1.35), marginTop: vh(0.3) }]}>
          {card.desc}
        </Text>
      </Pressable>
    </Animated.View>
  );
}

type Props = {
  metrics: Metrics;
  onAction: (id: ActionId) => void;
};

/**
 * The action row. Focus is native: each card is a real focusable Pressable, so
 * the TV moves between them with its own focus engine — no JavaScript index to
 * desync, and no browser focus ring involved.
 */
export function ActionCards({ metrics, onAction }: Props) {
  const { vh, vw } = metrics;

  return (
    <View
      style={[
        styles.row,
        {
          left: vw(ROW_LEFT_VW),
          width: vw(ROW_WIDTH_VW),
          bottom: vh(9),
          height: vh(12.5),
          gap: vw(1.2),
        },
      ]}
    >
      {CARDS.map((card, index) => (
        <ActionCard
          key={card.id}
          card={card}
          metrics={metrics}
          preferredFocus={index === 0}
          onAction={onAction}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    position: 'absolute',
    flexDirection: 'row',
  },
  cell: { flex: 1 },
  card: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.cardBackground,
    borderWidth: 1,
    borderColor: COLORS.cardBorder,
  },
  iconTile: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.cardIconBackground,
  },
  name: { color: COLORS.cardName, fontWeight: '600' },
  nameFocused: { color: COLORS.heading },
  desc: { color: COLORS.cardDesc },
});