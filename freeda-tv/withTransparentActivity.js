const {
  AndroidConfig,
  withAndroidManifest,
  withAndroidStyles,
  withGradleProperties,
  withProjectBuildGradle,
} = require('expo/config-plugins');

// Register CLI playback schemes and the separate Movie player shortcut.
const SCHEMES = ['freedaradio', 'freedamusic', 'freedavideo', 'freedamovie'];
const ACTIVITY = '.MainActivity';
const APP_THEME = '@style/AppTheme';

// Turns the app into a transparent, single-task overlay that can be woken with a
// `freedaradio://`, `freedamusic://`, `freedavideo://` or `freedamovie://` deep link (this is how
// freeda-cli/freeda_cli_tv.py pushes media to the TV over adb).
//
// Why we modify `AppTheme` instead of pointing the activity at a stock
// transparent theme:
//   * `MainActivity extends ReactActivity`, which extends AppCompat's
//     `AppCompatActivity`, so the theme MUST be AppCompat-derived. AppCompat
//     ships no `Transparent`/`Translucent` theme at all.
//   * `MainActivity.onCreate` also calls `setTheme(R.style.AppTheme)`, which
//     overrides the manifest theme at runtime. Making `AppTheme` itself
//     translucent keeps the manifest theme and the runtime theme identical.
const TRANSPARENT_ITEMS = {
  'android:windowIsTranslucent': 'true',
  'android:windowBackground': '@android:color/transparent',
  'android:windowNoTitle': 'true',
  'android:windowContentOverlay': '@null',
  'android:backgroundDimEnabled': 'false',
};

function withTransparentTheme(config) {
  return withAndroidStyles(config, (config) => {
    const parent = AndroidConfig.Styles.getAppThemeGroup();
    for (const [name, value] of Object.entries(TRANSPARENT_ITEMS)) {
      config.modResults = AndroidConfig.Styles.assignStylesValue(config.modResults, {
        add: true,
        name,
        value,
        parent,
      });
    }
    return config;
  });
}

function withDeepLinkActivity(config) {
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

    // 1. Transparent, borderless window (see TRANSPARENT_ITEMS above).
    activity.$['android:theme'] = APP_THEME;

    // 2. singleTask so repeated `am start` calls deliver onNewIntent instead of
    //    stacking a new activity on top of the previous one.
    activity.$['android:launchMode'] = 'singleTask';
    activity.$['android:exported'] = 'true';

    // 3. Receive VIEW intents for every media scheme (radio/music/video).
    activity['intent-filter'] = activity['intent-filter'] || [];
    for (const scheme of SCHEMES) {
      const alreadyRegistered = activity['intent-filter'].some((filter) =>
        (filter.data || []).some((data) => data.$ && data.$['android:scheme'] === scheme),
      );
      if (!alreadyRegistered) {
        activity['intent-filter'].push({
          action: [{ $: { 'android:name': 'android.intent.action.VIEW' } }],
          category: [
            { $: { 'android:name': 'android.intent.category.DEFAULT' } },
            { $: { 'android:name': 'android.intent.category.BROWSABLE' } },
          ],
          data: [{ $: { 'android:scheme': scheme } }],
        });
      }
    }

    return config;
  });
}

// `expo prebuild --clean` rewrites android/gradle.properties from the template,
// which resets `reactNativeArchitectures`. Re-apply it here so the documented
// `prebuild && gradlew assembleRelease` flow needs no manual edit.
function withTargetArchitectures(config, architectures) {
  if (!architectures) {
    return config;
  }
  return withGradleProperties(config, (config) => {
    const items = config.modResults;
    const existing = items.find(
      (item) => item.type === 'property' && item.key === 'reactNativeArchitectures',
    );
    if (existing && existing.type === 'property') {
      existing.value = architectures;
    } else {
      items.push({
        type: 'property',
        key: 'reactNativeArchitectures',
        value: architectures,
      });
    }
    return config;
  });
}

// AGP runs "lint vital" on release builds. Its Kotlin analysis boots AWT, and
// the Homebrew OpenJDK's AWT font manager fails to load on this machine
// (`libfontmanager.dylib` -> missing `/usr/lib/libhvf.dylib`), which aborts the
// release build. Lint is not required to ship, so skip those tasks.
const LINT_VITAL_OPT_OUT = `
// --- Freeda Radio: skip release lint-vital (broken AWT in Homebrew OpenJDK) ---
subprojects {
    tasks.matching { it.name.startsWith("lintVital") }.configureEach { enabled = false }
}
`;

function withReleaseLintDisabled(config) {
  return withProjectBuildGradle(config, (config) => {
    const { language, contents } = config.modResults;
    if (language === 'groovy' && !contents.includes('lintVital')) {
      config.modResults.contents = `${contents}\n${LINT_VITAL_OPT_OUT}`;
    }
    return config;
  });
}

module.exports = function withTransparentActivity(config, props = {}) {
  config = withTargetArchitectures(config, props.architectures ?? 'armeabi-v7a');
  config = withReleaseLintDisabled(config);
  config = withTransparentTheme(config);
  config = withDeepLinkActivity(config);
  return config;
};
