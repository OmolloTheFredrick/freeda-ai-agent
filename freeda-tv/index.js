import { registerRootComponent } from 'expo';
import TrackPlayer from 'react-native-track-player';

import App from './App';
import { playbackService } from './src/playbackService';

// Wire the TV remote / notification transport controls to the playback service.
// This must run in the entry file so the service is registered before playback.
TrackPlayer.registerPlaybackService(() => playbackService);

registerRootComponent(App);
