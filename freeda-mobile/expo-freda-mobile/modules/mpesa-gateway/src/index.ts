import { Platform } from 'react-native';
import { requireNativeModule } from 'expo';

export type MpesaGatewayConfig = {
  endpoint: string;
  token: string;
  enabled: boolean;
};

type NativeMpesaGateway = {
  getConfig(): Promise<MpesaGatewayConfig>;
  setConfig(endpoint: string, token: string, enabled: boolean): Promise<{ saved: boolean }>;
};

let nativeModule: NativeMpesaGateway | null = null;
if (Platform.OS === 'android') {
  try {
    nativeModule = requireNativeModule<NativeMpesaGateway>('MpesaGateway');
  } catch {
    // Expo Go has no SMS receiver module; the EAS-built Android app does.
  }
}

export const isMpesaGatewayAvailable = () => nativeModule !== null;

export async function getMpesaGatewayConfig(): Promise<MpesaGatewayConfig> {
  if (!nativeModule) throw new Error('M-PESA gateway requires the Freeda Android build.');
  return nativeModule.getConfig();
}

export async function setMpesaGatewayConfig(config: MpesaGatewayConfig): Promise<void> {
  if (!nativeModule) throw new Error('M-PESA gateway requires the Freeda Android build.');
  await nativeModule.setConfig(config.endpoint, config.token, config.enabled);
}
