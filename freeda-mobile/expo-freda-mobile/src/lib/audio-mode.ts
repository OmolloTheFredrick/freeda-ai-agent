import { setAudioModeAsync } from 'expo-audio';

/**
 * Configure the shared audio session for Freeda media.
 *
 * `setAudioModeAsync` replaces the whole mode, so every field we rely on has to
 * be passed on every call: `shouldPlayInBackground` defaults to `false`, and
 * expo-audio pauses all players as soon as the app is backgrounded or the
 * screen locks when it is false. Routing every mode change through this helper
 * keeps background playback (and lock-screen controls, which need
 * `doNotMix`) alive even when something unrelated, such as the microphone,
 * reconfigures the session.
 */
export function configureAudioMode({ recording = false }: { recording?: boolean } = {}) {
  return setAudioModeAsync({
    playsInSilentMode: true,
    allowsRecording: recording,
    shouldPlayInBackground: true,
    interruptionMode: 'doNotMix',
  });
}
