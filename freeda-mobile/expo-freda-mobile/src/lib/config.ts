// The Freeda bridge this app connects to. Override at build/dev time with
// EXPO_PUBLIC_GATEWAY_URL (see README). The default keeps the previous LAN URL.
export const GATEWAY_URL = process.env.EXPO_PUBLIC_GATEWAY_URL ?? 'ws://192.168.1.3:18789';

// The shared bridge token. There is no hard-coded default any more: set
// EXPO_PUBLIC_GATEWAY_TOKEN once (see README) or the app will not connect.
export const GATEWAY_TOKEN = process.env.EXPO_PUBLIC_GATEWAY_TOKEN ?? '';
