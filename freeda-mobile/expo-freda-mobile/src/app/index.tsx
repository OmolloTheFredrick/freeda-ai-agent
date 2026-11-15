import { useEffect, useMemo, useRef, useState } from 'react';
import {
  SafeAreaView, StyleSheet, Text, View, TextInput, Pressable,
  KeyboardAvoidingView, Platform, ScrollView, ActivityIndicator, useWindowDimensions,
  type ScrollViewInstance,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { WebView } from 'react-native-webview';
import {
  AudioModule,
  RecordingPresets,
  setAudioModeAsync,
  useAudioRecorder,
} from 'expo-audio';
import { File } from 'expo-file-system';
import { Ionicons } from '@expo/vector-icons';
import { OrbView } from '../components/OrbView';
import { GatewayClient } from '../lib/gateway';
import { GATEWAY_URL, GATEWAY_TOKEN } from '../lib/config';

const ASSISTANT_BUBBLE_BG = '#1e293b';

const HTML_BUBBLE_CSS = `
  :root { color-scheme: dark; }
  html, body { margin: 0; padding: 0; background: transparent; }
  body {
    color: #e2e8f0;
    font: 15px/22px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    word-wrap: break-word;
    overflow-wrap: anywhere;
  }
  p { margin: 0 0 8px; }
  p:last-child { margin-bottom: 0; }
  h1, h2, h3, h4 { margin: 2px 0 8px; line-height: 1.25; color: #f8fafc; }
  h1 { font-size: 20px; }
  h2 { font-size: 18px; }
  h3 { font-size: 16px; }
  ul, ol { margin: 0 0 8px; padding-left: 20px; }
  li { margin: 2px 0; }
  code {
    font-family: ui-monospace, Menlo, monospace;
    background: rgba(148, 163, 184, 0.18);
    padding: 2px 4px;
    border-radius: 4px;
    font-size: 13px;
  }
  pre {
    background: rgba(15, 23, 42, 0.9);
    border: 1px solid #334155;
    padding: 10px;
    border-radius: 10px;
    overflow-x: auto;
    margin: 8px 0;
  }
  pre code { background: none; padding: 0; }
  a { color: #8f9be8; }
  table {
    display: block;
    border-collapse: collapse;
    width: 100%;
    margin: 8px 0;
    overflow-x: auto;
    font-size: 13px;
  }
  th, td { border: 1px solid #334155; padding: 6px 8px; text-align: left; }
  th { background: rgba(143, 155, 232, 0.12); }
  blockquote {
    margin: 0 0 8px;
    padding-left: 10px;
    border-left: 3px solid #8f9be8;
    color: #cbd5e1;
  }
  img { max-width: 100%; height: auto; }
`;

function HtmlBubble({ html }: { html: string }) {
  const [height, setHeight] = useState(1);
  const source = useMemo(() => ({
    html: `<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<style>${HTML_BUBBLE_CSS}</style>
</head>
<body>
${html}
<script>
  const sendHeight = () => {
    const height = Math.max(
      document.body.scrollHeight,
      document.documentElement.scrollHeight
    );
    window.ReactNativeWebView.postMessage(String(height));
  };
  window.addEventListener('load', sendHeight);
  new ResizeObserver(sendHeight).observe(document.body);
  setTimeout(sendHeight, 50);
</script>
</body>
</html>`,
  }), [html]);

  return (
    <WebView<object>
      originWhitelist={['*']}
      source={source}
      style={{ height, width: '100%', backgroundColor: ASSISTANT_BUBBLE_BG }}
      containerStyle={{ backgroundColor: ASSISTANT_BUBBLE_BG }}
      scrollEnabled={false}
      showsVerticalScrollIndicator={false}
      showsHorizontalScrollIndicator={false}
      pointerEvents="none"
      onMessage={(event) => {
        const next = Number(event.nativeEvent.data);
        if (Number.isFinite(next) && next > 0) {
          setHeight((prev) => (Math.abs(prev - next) > 1 ? Math.ceil(next) : prev));
        }
      }}
    />
  );
}

export default function Index() {
  const [status, setStatus] = useState<'connecting' | 'ready' | 'error'>('connecting');
  const [errMsg, setErrMsg] = useState('');
  const [gateway, setGateway] = useState<GatewayClient | null>(null);
  
  const [inputText, setInputText] = useState('');
  const [messages, setMessages] = useState<{ role: 'user' | 'assistant'; text: string; isHtml?: boolean }[]>([]);
  const [isThinking, setIsThinking] = useState(false);
  const [, setOrbState] = useState<'idle' | 'thinking' | 'speaking' | 'listening'>('idle');
  const { width: screenWidth } = useWindowDimensions();
  const htmlBubbleWidth = Math.min(screenWidth * 0.85, 560);

  const [isRecording, setIsRecording] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [micNotice, setMicNotice] = useState('');
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const recordTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const stopInFlightRef = useRef(false);

  const webRef = useRef<WebView<object>>(null);
  const scrollViewRef = useRef<ScrollViewInstance>(null);

  useEffect(() => {
    console.log('[trace] Connecting to gateway...');
    let alive = true;
    const c = new GatewayClient({ url: GATEWAY_URL, token: GATEWAY_TOKEN });
    c.connect()
      .then(() => { 
        console.log('[trace] Gateway connected successfully');
        if (alive) { setGateway(c); setStatus('ready'); } 
      })
      .catch((e) => { 
        console.log('[trace] Gateway connection error:', e.message || e);
        if (alive) { setStatus('error'); setErrMsg(String(e.message || e)); } 
      });
    return () => { alive = false; c.disconnect(); };
  }, []);

  const updateOrbState = (newState: 'idle' | 'thinking' | 'speaking' | 'listening') => {
    console.log('[trace] updateOrbState ->', newState);
    setOrbState(newState);
    webRef.current?.injectJavaScript(`
      if (window.remoteState) window.remoteState('${newState}');
      true;
    `);
  };

  const handleSend = async (text: string) => {
    console.log('[trace] handleSend called with text:', JSON.stringify(text));
    if (!text.trim() || !gateway) {
      console.log('[trace] handleSend aborted. empty text or no gateway.');
      return;
    }
    
    setInputText('');
    setMessages(prev => [...prev, { role: 'user', text }]);
    setIsThinking(true);
    updateOrbState('thinking');

    let currentAssistantText = '';
    let eventCount = 0;
    setMessages(prev => [...prev, { role: 'assistant', text: '', isHtml: false }]);
    console.log('[trace] chat started');

    try {
      await gateway.chat(text, (ev) => {
        eventCount++;
        console.log(`[trace] chat event #${eventCount}:`, ev.type, JSON.stringify(ev).slice(0, 150));
        if (ev.type === 'text') {
          currentAssistantText += ev.text;
          setMessages(prev => {
            const next = [...prev];
            next[next.length - 1] = { role: 'assistant', text: currentAssistantText, isHtml: false };
            return next;
          });
        } else if (ev.type === 'state') {
          updateOrbState(ev.name);
        } else if (ev.type === 'error') {
          setMessages(prev => [...prev, { role: 'assistant', text: 'Error: ' + ev.error, isHtml: false }]);
        }else if (ev.type === 'reply') {

          currentAssistantText = ev.text;
          setMessages(prev => {
            const next = [...prev];
            next[next.length - 1] = { role: 'assistant', text: currentAssistantText, isHtml: ev.isHtml === true };
            return next;
          });
        }
      });
      console.log('[trace] chat finished. reply len:', currentAssistantText.length, 'events:', eventCount);
    } catch (err: any) {
      console.log('[trace] chat error:', err);
      setMessages(prev => [...prev, { role: 'assistant', text: 'Failed to connect.', isHtml: false }]);
    } finally {
      console.log('[trace] chat cleanup: setting idle');
      setIsThinking(false);
      updateOrbState('idle');
    }
  };

  const clearRecordTimer = () => {
    if (recordTimerRef.current) {
      clearTimeout(recordTimerRef.current);
      recordTimerRef.current = null;
    }
  };

  const finishRecording = async () => {
    console.log('[trace] finishRecording called');
    if (stopInFlightRef.current) return;
    stopInFlightRef.current = true;
    clearRecordTimer();
    setIsRecording(false);

    let text = '';
    let failed = false;
    try {
      console.log('[trace] stopping recorder');
      await recorder.stop();
      const uri = recorder.uri;
      console.log('[trace] recorder stopped, uri:', uri);
      await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: false });
      if (!uri) throw new Error('No recording was captured.');
      if (!gateway) throw new Error('Not connected to Freeda.');

      setIsTranscribing(true);
      setMicNotice('Transcribing…');
      console.log('[trace] reading audio file to base64');
      const audio = await new File(uri).base64();
      console.log('[trace] base64 length:', audio.length);
      
      console.log('[trace] calling gateway.transcribe');
      text = (await gateway.transcribe(audio, 'm4a')).trim();
      console.log('[trace] transcribe finished, result:', JSON.stringify(text));
    } catch (err: any) {
      failed = true;
      console.log('[trace] transcribe error:', err.message || err);
      setMicNotice(err?.message ? `Voice input failed: ${err.message}` : 'Voice input failed.');
      updateOrbState('idle');
    } finally {
      setIsTranscribing(false);
      stopInFlightRef.current = false;
    }

    if (text) {
      console.log('[trace] got text, calling handleSend');
      setMicNotice('');
      await handleSend(text);
    } else if (!failed) {
      console.log('[trace] no text found, showing notice');
      setMicNotice('No speech detected. Tap the mic to try again.');
      updateOrbState('idle');
    }
  };

  const beginRecording = async () => {
    console.log('[trace] beginRecording called');
    if (!gateway || isTranscribing || isThinking || stopInFlightRef.current || recorder.isRecording) {
      console.log('[trace] beginRecording aborted by guard');
      return;
    }
    clearRecordTimer();
    setMicNotice('');
    try {
      console.log('[trace] requesting mic permission');
      const permission = await AudioModule.requestRecordingPermissionsAsync();
      console.log('[trace] permission granted:', permission.granted);
      if (!permission.granted) {
        setMicNotice('Microphone permission is required for voice prompts.');
        return;
      }

      await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: true });
      console.log('[trace] preparing recorder');
      await recorder.prepareToRecordAsync();
      console.log('[trace] starting recorder');
      recorder.record();
      setIsRecording(true);
      updateOrbState('listening');
      console.log('[trace] setting 5s timer');
      recordTimerRef.current = setTimeout(() => { 
        console.log('[trace] 5s timer fired');
        void finishRecording(); 
      }, 5000);
    } catch (err: any) {
      console.log('[trace] beginRecording error:', err.message || err);
      clearRecordTimer();
      setIsRecording(false);
      updateOrbState('idle');
      setMicNotice(err?.message ? `Microphone unavailable: ${err.message}` : 'Microphone unavailable.');
      try { await setAudioModeAsync({ playsInSilentMode: true, allowsRecording: false }); } catch {}
    }
  };

  const toggleMic = () => {
    console.log('[trace] toggleMic called, isRecording:', isRecording);
    if (isRecording) {
      void finishRecording();
    } else {
      void beginRecording();
    }
  };

  useEffect(() => {
    scrollViewRef.current?.scrollToEnd({ animated: true });
  }, [messages]);

  return (
      <View style={styles.container}>
        <StatusBar style="light" />
        
        {/* 1. The Background Orb (Layer 0) */}
        <OrbView webRef={webRef} onChangeState={updateOrbState} />
  
        {/* 2. The Native UI Overlay (Layer 1) */}
        <SafeAreaView style={styles.overlayContainer}>
          <KeyboardAvoidingView 
            style={styles.keyboardView} 
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          >
            <View style={styles.header}>
              <Text style={styles.title}>Freeda</Text>
              <Text style={styles.status}>
                {status === 'ready' ? '● Connected' : status === 'error' ? '● ' + errMsg : '○ Connecting…'}
              </Text>
            </View>
  
            <ScrollView 
              ref={scrollViewRef}
              style={styles.chatArea}
              contentContainerStyle={{ paddingBottom: 20 }}
            >
              {messages.map((msg, i) => {
                const isHtml = msg.role === 'assistant' && msg.isHtml === true && msg.text.length > 0;
                return (
                  <View
                    key={i}
                    style={[
                      styles.bubble,
                      msg.role === 'user' ? styles.userBubble : styles.assistantBubble,
                      isHtml && [styles.htmlBubble, { width: htmlBubbleWidth }],
                    ]}
                  >
                    {isHtml
                      ? <HtmlBubble html={msg.text} />
                      : <Text style={styles.bubbleText}>{msg.text}</Text>}
                  </View>
                );
              })}
              {isThinking && (
                 <View style={styles.thinkingBox}>
                    <ActivityIndicator color="#8f9be8" size="small" />
                    <Text style={styles.thinkingText}>Freeda is thinking...</Text>
                 </View>
              )}
            </ScrollView>
  
            {(isRecording || isTranscribing || micNotice) && (
              <Text style={[styles.micStatus, isRecording && styles.micStatusActive]}>
                {isRecording
                  ? 'Listening… tap the mic to stop'
                  : isTranscribing
                    ? 'Transcribing…'
                    : micNotice}
              </Text>
            )}

            <View style={styles.inputContainer}>
              <Pressable
                style={({ pressed }) => [
                  styles.micButton,
                  isRecording && styles.micButtonActive,
                  (isTranscribing || isThinking || !gateway) && styles.micButtonDisabled,
                  pressed && { opacity: 0.7 },
                ]}
                onPress={toggleMic}
                disabled={isTranscribing || isThinking || !gateway}
                accessibilityRole="button"
                accessibilityLabel={isRecording ? 'Stop recording' : 'Record a voice prompt'}
              >
                {isTranscribing ? (
                  <ActivityIndicator color="#8f9be8" size="small" />
                ) : (
                  <Ionicons
                    name={isRecording ? 'stop' : 'mic-outline'}
                    size={20}
                    color={isRecording ? '#35d6e8' : '#cbd5e1'}
                  />
                )}
              </Pressable>

              <TextInput
                style={styles.input}
                placeholder="Ask Freeda anything..."
                placeholderTextColor="#6c7194"
                value={inputText}
                onChangeText={setInputText}
                multiline
                maxLength={2000}
                onSubmitEditing={() => handleSend(inputText)}
              />
              <Pressable 
                style={({ pressed }) => [styles.sendButton, pressed && { opacity: 0.7 }]} 
                onPress={() => handleSend(inputText)}
                disabled={isThinking || !inputText.trim()}
              >
                <Text style={styles.sendIcon}>▶</Text>
              </Pressable>
            </View>
          </KeyboardAvoidingView>
        </SafeAreaView>
      </View>
    );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: 'transparent' },
  overlayContainer: { flex: 1, backgroundColor: 'transparent' },
  keyboardView: { flex: 1, paddingHorizontal: 16, paddingBottom: 10 },
  header: { paddingVertical: 16, zIndex: 10 },
  title: { fontSize: 32, fontWeight: '800', color: '#f8fafc', letterSpacing: 1, textShadowColor: 'rgba(0,0,0,0.5)', textShadowRadius: 10 },
  status: { fontSize: 13, color: '#8f9be8', marginTop: 4, fontWeight: '600' },
  
  chatArea: { flex: 1, marginBottom: 12 },
  bubble: { padding: 14, borderRadius: 18, marginBottom: 10, maxWidth: '85%' },
  userBubble: { backgroundColor: '#4f5fa8', alignSelf: 'flex-end', borderBottomRightRadius: 4 },
  assistantBubble: { backgroundColor: ASSISTANT_BUBBLE_BG, alignSelf: 'flex-start', borderBottomLeftRadius: 4 },
  htmlBubble: { padding: 10, overflow: 'hidden' },
  bubbleText: { color: '#e2e8f0', fontSize: 15, lineHeight: 22 },
  
  thinkingBox: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 4 },
  thinkingText: { color: '#8f9be8', fontStyle: 'italic', fontSize: 13 },

  micStatus: {
    color: '#8f9be8', fontSize: 12, fontWeight: '600', textAlign: 'center', marginBottom: 8
  },
  micStatusActive: { color: '#35d6e8' },

  inputContainer: { 
    flexDirection: 'row', alignItems: 'flex-end', 
    backgroundColor: 'rgba(15, 23, 42, 0.85)', 
    borderWidth: 1, borderColor: '#334155', borderRadius: 24, 
    paddingHorizontal: 12, paddingVertical: 8, marginBottom: 12
  },
  input: { flex: 1, color: '#f8fafc', fontSize: 16, maxHeight: 120, paddingTop: 8, paddingBottom: 8 },
  micButton: {
    width: 36, height: 36, borderRadius: 18,
    alignItems: 'center', justifyContent: 'center',
    backgroundColor: 'rgba(30, 41, 59, 0.9)',
    borderWidth: 1, borderColor: '#334155',
    marginBottom: 4, marginRight: 8
  },
  micButtonActive: {
    backgroundColor: 'rgba(53, 214, 232, 0.18)',
    borderColor: '#35d6e8'
  },
  micButtonDisabled: { opacity: 0.45 },
  sendButton: { 
    backgroundColor: '#8f9be8', width: 36, height: 36, borderRadius: 18, 
    alignItems: 'center', justifyContent: 'center', marginBottom: 4, marginLeft: 8 
  },
  sendIcon: { color: '#0f172a', fontSize: 16, marginLeft: 2 },
});
