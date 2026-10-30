const { withAndroidManifest } = require('expo/config-plugins');

// Must match SCHEME in radio.py.
const SCHEME = 'freedaradio';
const ACTIVITY = '.MainActivity';
const TRANSPARENT_THEME = '@style/Theme.AppCompat.Transparent.NoActionBar';

/**
 * Turns the main activity into a transparent, single-task overlay that can be
 * woken with a `freedaradio://play?...` deep link (this is how radio.py pushes a
 * station to the TV over adb).
 */
module.exports = function withTransparentActivity(config) {
  return withAndroidManifest(config, (config) => {
    const manifest = config.modResults;
    const application = manifest.manifest.application && manifest.manifest.application[0];
    const activities = (application && application.activity) || [];
    const activity = activities.find(
      (item) => item.$ && item.$['android:name'] === ACTIVITY,
    );

    if (!activity) {
      throw new Error(
        `withTransparentActivity: could not find ${ACTIVITY} in the Android manifest`,
      );
    }

    // 1. Transparent, borderless window.
    activity.$['android:theme'] = TRANSPARENT_THEME;

    // 2. singleTask so repeated `am start` calls deliver onNewIntent instead of
    //    stacking a new activity on top of the previous one.
    activity.$['android:launchMode'] = 'singleTask';

    // 3. Receive VIEW intents for freedaradio://
    activity['intent-filter'] = activity['intent-filter'] || [];
    const alreadyRegistered = activity['intent-filter'].some((filter) =>
      (filter.data || []).some((data) => data.$ && data.$['android:scheme'] === SCHEME),
    );
    if (!alreadyRegistered) {
      activity['intent-filter'].push({
        action: [{ $: { 'android:name': 'android.intent.action.VIEW' } }],
        category: [
          { $: { 'android:name': 'android.intent.category.DEFAULT' } },
          { $: { 'android:name': 'android.intent.category.BROWSABLE' } },
        ],
        data: [{ $: { 'android:scheme': SCHEME } }],
      });
    }

    return config;
  });
};
