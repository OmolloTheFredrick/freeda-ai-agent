import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { Icon, type IconName } from './Icon';
import { WeatherIcon } from './WeatherIcon';
import { COLORS, type Metrics } from '../theme';

type Props = { metrics: Metrics; time: string; date: string };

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
          <Icon name={icon} size={vh(2.1)} color={COLORS.rowIcon} />
        </View>
        <View style={styles.rowText}>
          {labelBelow ? (
            <>
              <Text style={[styles.value, { fontSize: vh(1.55) }]}>{value}</Text>
              <Text style={[styles.label, { fontSize: vh(1.3), marginTop: vh(0.15) }]}>
                {label}
              </Text>
            </>
          ) : (
            <>
              <Text style={[styles.label, { fontSize: vh(1.3) }]}>{label}</Text>
              <Text style={[styles.value, { fontSize: vh(1.55), marginTop: vh(0.15) }]}>
                {value}
              </Text>
            </>
          )}
        </View>
      </View>
      <Text style={[styles.rowTime, { fontSize: vh(1.3) }]}>{time}</Text>
    </View>
  );
}

/**
 * The weather-and-time panel: the time takes the left column, and the date sits
 * above the weather in the right column. The weather block mirrors Freeda's
 * desktop widget (`freeda.py` BAR_PAGE) — same icon, palette and typography.
 * Static content for now, so the panel stays out of the focus ring.
 */
export function StatusPanel({ metrics, time, date }: Props) {
  const { vh, vw } = metrics;

  return (
    <View style={[styles.column, { right: vw(3.2), width: vw(28) }]}>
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
        <View style={[styles.top, { paddingBottom: vh(1.8), gap: vw(2) }]}>
          <View style={styles.timeCol}>
            <Text
              style={[
                styles.time,
                { fontSize: vh(4.4), lineHeight: vh(4.4) * 1.05 },
              ]}
            >
              {time}
            </Text>
          </View>

          <View style={[styles.rightCol, { gap: vh(0.8) }]}>
            <Text style={[styles.date, { fontSize: vh(1.65) }]}>{date}</Text>

            <View style={[styles.weather, { gap: vw(1) }]}>
              <WeatherIcon size={vh(5)} />
              <View style={[styles.weatherText, { gap: vh(0.2) }]}>
                <View style={[styles.tempRow, { gap: vw(0.8) }]}>
                  <Text style={[styles.temperature, { fontSize: vh(3.1) }]}>26°</Text>
                  <Text style={[styles.range, { fontSize: vh(1.35) }]}>
                    H 26°  L 16°
                  </Text>
                </View>
                <Text style={[styles.note, { fontSize: vh(1.45) }]}>Mostly cloudy</Text>
                <Text style={[styles.city, { fontSize: vh(1.35) }]}>Nairobi</Text>
              </View>
            </View>
          </View>
        </View>

        <View style={[styles.rows, { marginTop: vh(1.6), gap: vh(1.4) }]}>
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
    alignItems: 'center',
    justifyContent: 'space-between',
    borderBottomWidth: 1,
    borderBottomColor: COLORS.panelDivider,
  },
  timeCol: { justifyContent: 'center' },
  time: {
    color: COLORS.weatherTime,
    fontWeight: '600',
    letterSpacing: 0.5,
    fontVariant: ['tabular-nums'],
  },
  rightCol: { alignItems: 'flex-start' },
  date: { color: COLORS.weatherDate, letterSpacing: 0.6 },
  weather: { flexDirection: 'row', alignItems: 'center' },
  weatherText: { flexDirection: 'column' },
  tempRow: { flexDirection: 'row', alignItems: 'baseline' },
  temperature: { color: COLORS.weatherTemp, fontWeight: '500' },
  range: { color: COLORS.weatherRange, fontVariant: ['tabular-nums'] },
  note: { color: COLORS.weatherCond },
  city: { color: COLORS.weatherLoc, letterSpacing: 0.4 },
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
  rowTime: { color: COLORS.rowLabel },
});
