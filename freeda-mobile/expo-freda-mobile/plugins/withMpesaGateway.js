const { withAndroidManifest } = require('expo/config-plugins');

const RECEIVER = 'expo.modules.mpesagateway.MpesaSmsReceiver';
const SMS_ACTION = 'android.provider.Telephony.SMS_RECEIVED';

function addPermission(manifest, permission) {
  const entries = manifest['uses-permission'] || (manifest['uses-permission'] = []);
  if (!entries.some((entry) => entry.$?.['android:name'] === permission)) {
    entries.push({ $: { 'android:name': permission } });
  }
}

function withMpesaGateway(config) {
  return withAndroidManifest(config, (modConfig) => {
    const manifest = modConfig.modResults.manifest;
    addPermission(manifest, 'android.permission.INTERNET');
    addPermission(manifest, 'android.permission.RECEIVE_SMS');

    const application = manifest.application?.[0];
    if (!application) throw new Error('Android manifest has no application element.');
    application.$ ||= {};
    application.$['android:allowBackup'] = 'false';
    application.$['android:usesCleartextTraffic'] = 'true';
    application.receiver ||= [];

    let receiver = application.receiver.find((entry) => entry.$?.['android:name'] === RECEIVER);
    if (!receiver) {
      receiver = {
        $: {
          'android:name': RECEIVER,
          'android:enabled': 'true',
          'android:exported': 'true',
        },
        'intent-filter': [],
      };
      application.receiver.push(receiver);
    }
    receiver['intent-filter'] ||= [];
    const hasSmsAction = receiver['intent-filter'].some((filter) =>
      filter.action?.some((action) => action.$?.['android:name'] === SMS_ACTION));
    if (!hasSmsAction) {
      receiver['intent-filter'].push({ action: [{ $: { 'android:name': SMS_ACTION } }] });
    }
    return modConfig;
  });
}

module.exports = withMpesaGateway;
