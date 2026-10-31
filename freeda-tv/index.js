import { registerRootComponent } from 'expo';
import { AppRegistry } from 'react-native';

import App from './App';
import Launcher from './src/launcher/Launcher';

// The transparent radio overlay (deep-linked from `radio.py`).
registerRootComponent(App);

// The Android TV home screen, hosted by its own activity (LauncherActivity.kt).
AppRegistry.registerComponent('launcher', () => Launcher);
