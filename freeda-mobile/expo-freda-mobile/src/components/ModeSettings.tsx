import { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator, Modal, Pressable, ScrollView, StyleSheet, Text, View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import type { CodeBackend, CodeConfig, CodeModel, GatewayClient } from '../lib/gateway';
import { GlassSurface } from './GlassSurface';

const BACKENDS: { id: CodeBackend; label: string; blurb: string }[] = [
  { id: 'opencode', label: 'OpenCode', blurb: 'Your brain chain, with tools' },
  { id: 'copilot', label: 'Copilot', blurb: 'GitHub Copilot agent' },
  { id: 'codex', label: 'Codex', blurb: 'OpenAI Codex CLI' },
];

type Props = {
  gateway: GatewayClient | null;
  visible: boolean;
  onClose: () => void;
  onChange?: (config: CodeConfig) => void;
};

export function ModeSettings({ gateway, visible, onClose, onChange }: Props) {
  const [config, setConfig] = useState<CodeConfig | null>(null);
  const [models, setModels] = useState<CodeModel[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  const apply = useCallback((next: CodeConfig) => {
    setConfig(next);
    onChange?.(next);
  }, [onChange]);

  useEffect(() => {
    if (!visible || !gateway) return;
    gateway.codeConfig().then(apply).catch((e) => setError(e?.message || String(e)));
  }, [visible, gateway, apply]);

  // Only Copilot and Codex have a model of their own; OpenCode follows the chain.
  const modelBackend = config && config.backend !== 'opencode' ? config.backend : null;

  useEffect(() => {
    if (!visible || !gateway || !modelBackend) return;
    let alive = true;
    // Deferred so the fetch never sets state while React is committing the effect.
    Promise.resolve()
      .then(() => { if (alive) setBusy('models'); return gateway.codeModels(modelBackend); })
      .then((r) => { if (!alive) return; setModels(r.models); if (r.error) setError(r.error); })
      .catch((e) => { if (alive) setError(e?.message || String(e)); })
      .finally(() => { if (alive) setBusy(''); });
    return () => { alive = false; };
  }, [visible, gateway, modelBackend]);

  const pickBackend = async (backend: CodeBackend) => {
    if (!gateway || busy || config?.backend === backend) return;
    setBusy(backend); setError('');
    try {
      apply(await gateway.setCodeBackend(backend));
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const pickModel = async (model: string) => {
    if (!gateway || !modelBackend || busy) return;
    setBusy(model || 'default'); setError('');
    try {
      apply(await gateway.setCodeModel(modelBackend, model));
    } catch (e: any) {
      setError(e?.message || String(e));
    } finally {
      setBusy('');
    }
  };

  const current = config
    ? (config.backend === 'copilot' ? config.copilotModel : config.backend === 'codex' ? config.codexModel : '')
    : '';
  const folder = config?.folder || config?.workdir || '';

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.scrim}>
        <Pressable style={styles.dismiss} onPress={onClose} accessibilityLabel="Close settings" />
        <GlassSurface style={styles.sheet}>
          <SafeAreaView edges={['bottom']} style={styles.inner}>
            <View style={styles.head}>
              <Text style={styles.title}>Mode settings</Text>
              <Pressable onPress={onClose} hitSlop={10}><Text style={styles.close}>Close</Text></Pressable>
            </View>

            <Text style={styles.section}>Code backend</Text>
            {BACKENDS.map((b) => {
              const active = config?.backend === b.id;
              const off = config ? config.available[b.id] === false : false;
              return (
                <Pressable
                  key={b.id}
                  onPress={() => void pickBackend(b.id)}
                  disabled={off || !!busy}
                  style={({ pressed }) => [styles.row, pressed && styles.pressed, off && { opacity: 0.4 }]}
                  accessibilityRole="button"
                  accessibilityState={{ selected: active }}
                  accessibilityLabel={`${b.label} backend`}
                >
                  <View style={styles.rowText}>
                    <Text style={[styles.rowTitle, active && styles.rowTitleActive]}>{b.label}</Text>
                    <Text style={styles.rowSub}>{off ? 'Not installed' : b.blurb}</Text>
                  </View>
                  {busy === b.id ? <ActivityIndicator size="small" color="#8f9be8" />
                    : active ? <Text style={styles.tick}>●</Text> : null}
                </Pressable>
              );
            })}

            {!!folder && <Text style={styles.folder} numberOfLines={1}>Folder · {folder}</Text>}

            {modelBackend && (
              <>
                <Text style={styles.section}>{modelBackend === 'copilot' ? 'Copilot' : 'Codex'} model</Text>
                {busy === 'models' && <ActivityIndicator size="small" color="#8f9be8" style={styles.spin} />}
                <ScrollView style={styles.list} keyboardShouldPersistTaps="handled">
                  <Pressable
                    onPress={() => void pickModel('')}
                    style={({ pressed }) => [styles.row, pressed && styles.pressed]}
                    accessibilityRole="button"
                    accessibilityLabel="Default model"
                  >
                    <View style={styles.rowText}>
                      <Text style={[styles.rowTitle, !current && styles.rowTitleActive]}>Automatic</Text>
                      <Text style={styles.rowSub}>Let {modelBackend === 'copilot' ? 'Copilot' : 'Codex'} choose</Text>
                    </View>
                    {!current && <Text style={styles.tick}>●</Text>}
                  </Pressable>
                  {models.map((m) => {
                    const active = m.id === current;
                    return (
                      <Pressable
                        key={m.id}
                        onPress={() => void pickModel(m.id)}
                        style={({ pressed }) => [styles.row, pressed && styles.pressed]}
                        accessibilityRole="button"
                        accessibilityState={{ selected: active }}
                        accessibilityLabel={m.name || m.id}
                      >
                        <View style={styles.rowText}>
                          <Text style={[styles.rowTitle, active && styles.rowTitleActive]} numberOfLines={1}>
                            {m.name || m.id}
                          </Text>
                          {!!m.context && <Text style={styles.rowSub}>{Math.round(m.context / 1000)}k context</Text>}
                        </View>
                        {busy === m.id ? <ActivityIndicator size="small" color="#8f9be8" />
                          : active ? <Text style={styles.tick}>●</Text> : null}
                      </Pressable>
                    );
                  })}
                </ScrollView>
              </>
            )}

            {!!error && <Text style={styles.error}>{error}</Text>}
          </SafeAreaView>
        </GlassSurface>
      </View>
    </Modal>
  );
}

const HAIRLINE = 'rgba(143, 155, 232, 0.22)';
const glow = { textShadowColor: 'rgba(96, 165, 250, 0.75)', textShadowRadius: 10 };

const styles = StyleSheet.create({
  scrim: { flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(2, 6, 23, 0.45)' },
  dismiss: { flex: 1 },
  sheet: { borderTopLeftRadius: 28, borderTopRightRadius: 28, overflow: 'hidden', maxHeight: '78%' },
  inner: { paddingHorizontal: 22, paddingTop: 18, paddingBottom: 8 },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' },
  title: { color: '#f8fafc', fontSize: 22, fontWeight: '700', letterSpacing: 0.5, ...glow },
  close: { color: '#8f9be8', fontSize: 12, fontWeight: '500' },
  section: {
    color: '#64748b', fontSize: 10, fontWeight: '600', letterSpacing: 1,
    textTransform: 'uppercase', marginTop: 16, marginBottom: 2,
  },
  folder: { color: '#64748b', fontSize: 10.5, marginTop: 10 },
  list: { flexGrow: 0, maxHeight: 260 },
  spin: { marginVertical: 12 },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 11,
    borderTopWidth: StyleSheet.hairlineWidth, borderColor: HAIRLINE,
  },
  rowText: { flex: 1 },
  rowTitle: { color: '#e2e8f0', fontSize: 13.5, fontWeight: '300' },
  rowTitleActive: { color: '#8f9be8', fontWeight: '500', ...glow },
  rowSub: { color: '#64748b', fontSize: 10.5, marginTop: 2 },
  tick: { color: '#35d6e8', fontSize: 11, ...glow },
  error: { color: '#f87171', fontSize: 12, marginVertical: 8 },
  pressed: { opacity: 0.55 },
});
