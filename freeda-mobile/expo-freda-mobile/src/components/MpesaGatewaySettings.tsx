import { useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Modal,
  PermissionsAndroid,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import {
  getMpesaGatewayConfig,
  isMpesaGatewayAvailable,
  setMpesaGatewayConfig,
  type MpesaGatewayConfig,
} from '../../modules/mpesa-gateway/src';

const EMPTY_CONFIG: MpesaGatewayConfig = { endpoint: '', token: '', enabled: false };

function isPrivateEndpoint(value: string): boolean {
  try {
    const url = new URL(value.trim());
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return false;
    const host = url.hostname.toLowerCase();
    return host.endsWith('.local')
      || /^10\./.test(host)
      || /^192\.168\./.test(host)
      || /^172\.(1[6-9]|2\d|3[01])\./.test(host)
      || /^169\.254\./.test(host);
  } catch {
    return false;
  }
}

export function MpesaGatewaySettings({ visible, onClose }: { visible: boolean; onClose: () => void }) {
  const insets = useSafeAreaInsets();
  const [config, setConfig] = useState<MpesaGatewayConfig>(EMPTY_CONFIG);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('Forwarding is off.');
  const available = Platform.OS === 'android' && isMpesaGatewayAvailable();

  useEffect(() => {
    if (!visible || !available) return;
    let active = true;
    getMpesaGatewayConfig()
      .then((stored) => { if (active) setConfig(stored); })
      .catch((error: unknown) => {
        if (active) setStatus(error instanceof Error ? error.message : 'Could not read the saved settings.');
      });
    return () => { active = false; };
  }, [visible, available]);

  const save = async (next: MpesaGatewayConfig) => {
    setBusy(true);
    try {
      await setMpesaGatewayConfig(next);
      setConfig(next);
      setStatus(next.enabled ? 'Forwarding is on. Only matching M-PESA messages go to your Freeda Mac.' : 'Settings saved. Forwarding is off.');
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Could not save M-PESA settings.');
    } finally {
      setBusy(false);
    }
  };

  const toggleForwarding = async (enabled: boolean) => {
    if (!enabled) {
      await save({ ...config, enabled: false });
      return;
    }
    if (!isPrivateEndpoint(config.endpoint)) {
      setStatus('Enter your Freeda Mac’s private Wi-Fi address, for example http://192.168.1.5:18790.');
      return;
    }
    if (config.token.trim().length < 24) {
      setStatus('Enter the same random token as FREEDA_MPESA_TOKEN in Freeda’s .env file (at least 24 characters).');
      return;
    }
    if (Platform.OS !== 'android') return;
    setBusy(true);
    try {
      const permission = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECEIVE_SMS, {
        title: 'Allow M-PESA SMS forwarding',
        message: 'Freeda needs permission to detect M-PESA confirmation messages and send matching messages to your Freeda Mac on your local Wi-Fi network.',
        buttonPositive: 'Allow',
        buttonNegative: 'Cancel',
      });
      if (permission !== PermissionsAndroid.RESULTS.GRANTED) {
        setStatus('SMS permission was not granted. Forwarding remains off.');
        return;
      }
      await save({ ...config, enabled: true });
    } catch (error) {
      setStatus(error instanceof Error ? error.message : 'Could not request SMS permission.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible={visible} animationType="slide" presentationStyle="pageSheet" onRequestClose={onClose}>
      <View style={[styles.root, { paddingTop: Math.max(insets.top, 20), paddingBottom: Math.max(insets.bottom, 20) }]}>
        <View style={styles.header}>
          <Text style={styles.title}>M-PESA connection</Text>
          <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="Close M-PESA settings">
            <Text style={styles.close}>Done</Text>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          {!available ? (
            <View style={styles.card}>
              <Text style={styles.sectionTitle}>Android build required</Text>
              <Text style={styles.body}>SMS reception is native Android functionality and is not available in Expo Go. Install the EAS-built Freeda APK to configure and enable this connection.</Text>
            </View>
          ) : (
            <>
              <View style={styles.card}>
                <Text style={styles.sectionTitle}>Freeda on your local network</Text>
                <Text style={styles.body}>Keep your phone and Mac on the same trusted Wi-Fi network. On your Mac, set FREEDA_MPESA_TOKEN in the Freeda .env file, then restart Freeda.</Text>
                <TextInput
                  autoCapitalize="none"
                  autoCorrect={false}
                  keyboardType="url"
                  placeholder="http://192.168.1.5:18790"
                  placeholderTextColor="#94a3b8"
                  style={styles.input}
                  value={config.endpoint}
                  onChangeText={(endpoint) => setConfig((old) => ({ ...old, endpoint, enabled: false }))}
                />
                <TextInput
                  autoCapitalize="none"
                  autoCorrect={false}
                  placeholder="Freeda M-PESA token"
                  placeholderTextColor="#94a3b8"
                  secureTextEntry
                  style={styles.input}
                  value={config.token}
                  onChangeText={(token) => setConfig((old) => ({ ...old, token, enabled: false }))}
                />
                <Pressable style={styles.saveButton} onPress={() => save({ ...config, enabled: false })} disabled={busy}>
                  <Text style={styles.saveText}>Save settings</Text>
                </Pressable>
              </View>
              <View style={[styles.card, styles.switchCard]}>
                <View style={styles.switchCopy}>
                  <Text style={styles.sectionTitle}>Forward matching messages</Text>
                  <Text style={styles.body}>Starts off. You can turn it off any time.</Text>
                </View>
                {busy ? <ActivityIndicator color="#a5b4fc" /> : (
                  <Switch value={config.enabled} onValueChange={toggleForwarding} />
                )}
              </View>
              <View style={styles.card}>
                <Text style={styles.sectionTitle}>What is sent and stored</Text>
                <Text style={styles.body}>Only SMS from MPESA or Safaricom senders that contain M-PESA are forwarded. Freeda parses them locally and stores transaction fields, not the raw message. The signed request uses your token and a five-minute timestamp window.</Text>
              </View>
            </>
          )}
          {!!status && <Text accessibilityLiveRegion="polite" style={styles.status}>{status}</Text>}
        </ScrollView>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#0b1020' },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: 22, paddingVertical: 16 },
  title: { color: '#f8fafc', fontSize: 22, fontWeight: '700' },
  close: { color: '#a5b4fc', fontSize: 16, fontWeight: '600' },
  content: { padding: 18, gap: 14 },
  card: { backgroundColor: '#151c30', borderColor: '#2c3653', borderWidth: 1, borderRadius: 18, padding: 18, gap: 12 },
  sectionTitle: { color: '#f8fafc', fontSize: 16, fontWeight: '700' },
  body: { color: '#cbd5e1', fontSize: 14, lineHeight: 21 },
  input: { color: '#f8fafc', backgroundColor: '#0b1020', borderColor: '#36415f', borderWidth: 1, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 12, fontSize: 15 },
  saveButton: { borderRadius: 12, alignItems: 'center', paddingVertical: 12, backgroundColor: '#343c68' },
  saveText: { color: '#f8fafc', fontSize: 15, fontWeight: '700' },
  switchCard: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  switchCopy: { flex: 1, paddingRight: 12, gap: 4 },
  status: { color: '#c7d2fe', fontSize: 14, lineHeight: 20, paddingHorizontal: 4 },
});
