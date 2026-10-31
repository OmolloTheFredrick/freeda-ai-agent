import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Icon, type IconName } from './Icon';
import { COLORS, type Metrics } from '../theme';

type Props = { metrics: Metrics };

type RowProps = {
  icon: IconName;
  label: string;
  value: string;
  time: string;
  metrics: Metrics;
  labelBelow?: boolean;
};

function Row({ icon, label, value, time, metrics, labelBelow }: RowProps) {
  const { vh, vw } = metrics;
  return (
    <View style={[styles.row, { gap: vw(1) }]}>
      <View style={[styles.rowLeft, { gap: vw(0.8) }]}>
        <View style={{ marginTop: vh(0.15) }}>
          <Icon name={icon} size={vh(1.8)} color={COLORS.rowIcon} />
        </View>
        <View style={styles.rowText}>
          {labelBelow ? (
            <>
              <Text style={[styles.value, { fontSize: vh(1.3) }]}>{value}</Text>
              <Text style={[styles.label, { fontSize: vh(1.05), marginTop: vh(0.15) }]}>
                {label}
              </Text>
            </>
          ) : (
            <>
              <Text style={[styles.label, { fontSize: vh(1.05) }]}>{label}</Text>
              <Text style={[styles.value, { fontSize: vh(1.3), marginTop: vh(0.15) }]}>
                {value}
              </Text>
            </>
          )}
        </View>
      </View>
      <Text style={[styles.time, { fontSize: vh(1.05) }]}>{time}</Text>
    </View>
  );
}

/**
 * Weather and the next few things on the calendar. Static content for now — the
 * panel is presentation only, so it stays out of the focus ring.
 */
export function StatusPanel({ metrics }: Props) {
  const { vh, vw } = metrics;

  return (
    <View style={[styles.column, { right: vw(3.2), width: vw(26) }]}>
      <View
        style={[
          styles.panel,
          {
            paddingVertical: vh(2),
            paddingHorizontal: vh(1.8),
            borderRadius: vh(1.8),
            transform: [{ translateY: -vh(4) }],
          },
        ]}
      >
        <View style={[styles.top, { paddingBottom: vh(1.6) }]}>
          <View>
            <Text style={[styles.city, { fontSize: vh(1.2) }]}>Nairobi</Text>
            <View style={[styles.temp, { gap: vw(0.8), marginTop: vh(0.5) }]}>
              <Text style={[styles.temperature, { fontSize: vh(3.4) }]}>26°</Text>
              <Text style={[styles.range, { fontSize: vh(1.15) }]}>H 26° · L 16°</Text>
            </View>
            <Text style={[styles.note, { fontSize: vh(1.15), marginTop: vh(0.4) }]}>
              Mostly cloudy
            </Text>
          </View>

          <View
            style={[
              styles.weatherIcon,
              { width: vh(5.2), height: vh(5.2), borderRadius: vh(1.3) },
            ]}
          >
            <Icon name="cloud" size={vh(2.8)} color={COLORS.weatherIcon} strokeWidth={1.5} />
          </View>
        </View>

        <View style={[styles.rows, { marginTop: vh(1.4), gap: vh(1.2) }]}>
          <Row
            metrics={metrics}
            icon="calendar"
            label="Next event"
            value="Team sync (Zoom)"
            time="4:00 PM"
          />
          <Row
            metrics={metrics}
            icon="clock"
            label="Upcoming"
            value="ACC support tickets review"
            time="6:00 PM"
          />
          <Row
            metrics={metrics}
            icon="message"
            label="From team"
            value="3 new messages"
            time="›"
            labelBelow
          />
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  column: {
    position: 'absolute',
    top: 0,
    bottom: 0,
    justifyContent: 'center',
  },
  panel: {
    backgroundColor: COLORS.panelBackground,
    borderWidth: 1,
    borderColor: COLORS.panelBorder,
    boxShadow: '0 12px 26px rgba(0,0,0,0.55)',
  },
  top: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    borderBottomWidth: 1,
    borderBottomColor: COLORS.panelDivider,
  },
  city: { color: COLORS.rowLabel, letterSpacing: 1 },
  temp: { flexDirection: 'row', alignItems: 'baseline' },
  temperature: { color: COLORS.heading, fontWeight: '700' },
  range: { color: COLORS.rowLabel },
  note: { color: COLORS.rowLabel },
  weatherIcon: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: COLORS.weatherIconBackground,
    borderWidth: 1,
    borderColor: COLORS.weatherIconBorder,
  },
  rows: { flexDirection: 'column' },
  row: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
  },
  rowLeft: { flexDirection: 'row', alignItems: 'flex-start', flexShrink: 1 },
  rowText: { flexShrink: 1 },
  label: { color: COLORS.rowLabel },
  value: { color: COLORS.rowValue, fontWeight: '500' },
  time: { color: COLORS.rowLabel },
});