import { Fragment, useEffect, useMemo, useRef, useState, type ComponentRef } from 'react';
import {
  AppState, StyleSheet, Text, View, TextInput, Pressable, Animated,
  KeyboardAvoidingView, Platform, ScrollView, ActivityIndicator,
  Share,
  type ScrollViewInstance, type NativeSyntheticEvent, type NativeScrollEvent,
} from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaView } from 'react-native-safe-area-context';
import { WebView } from 'react-native-webview';
import * as Clipboard from 'expo-clipboard';
import {
  AudioModule,
  RecordingPresets,
  useAudioRecorder,
} from 'expo-audio';
import { File } from 'expo-file-system';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { Image } from 'expo-image';
import { Ionicons, MaterialCommunityIcons } from '@expo/vector-icons';
import { OrbView, type OrbPose } from '../components/OrbView';
import { SessionDrawer } from '../components/SessionDrawer';
import { GlassSurface } from '../components/GlassSurface';
import { LauncherHome } from '../components/LauncherHome';
import { MediaPanel } from '../components/MediaPanel';
import { ModeSettings } from '../components/ModeSettings';
import { MediaPlayer } from '../components/MediaPlayer';
import { useMediaQueue } from '../hooks/use-media-queue';
import {
  GatewayClient, type Approval, type ChatState, type ChatView, type FileChip, type HistoryMessage, type HistoryPage, type HistoryTurn,
  type LiveTurnSnapshot, type MediaAnswer, type MediaCommand, type MediaHit, type MediaQueueKind, type ModeId, type ModesInfo, type OutgoingFile, type PromptDetails,
  type TurnBlock, phoneLog,
} from '../lib/gateway';
import { GATEWAY_URL, GATEWAY_TOKEN } from '../lib/config';
import { configureAudioMode } from '../lib/audio-mode';
import { setToolsButtonVisible } from 'expo-dev-client';

// The dev client's floating tools button sits on top of the header pill on Android.
if (__DEV__ && Platform.OS === 'android') {
  try { setToolsButtonVisible(false); } catch { /* not a dev-client build */ }
}

const ASSISTANT_BUBBLE_BG = '#1e293b';
/** Freeda's portrait, shown beside every answer as it is in the workspace. */
const FREEDA_AVATAR = require('@/assets/images/freeda-avatar.jpg');

const HTML_BUBBLE_CSS = `
  :root { color-scheme: dark; }
  html, body { margin: 0; padding: 0; background: transparent; overflow: hidden; }
  /* The measured element: its own height is the content's, not the viewport's. */
  #m { display: flow-root; }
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

type Attachment = FileChip & { uri?: string };
type PendingFile = OutgoingFile & { uri: string; key: string };
type ChatMessage = {
  role: 'user' | 'assistant'; text: string; isHtml?: boolean; files?: Attachment[];
  historyId?: string;
  promptDetails?: PromptDetails;
  /** The plain text under an HTML answer, so the copy button copies prose. */
  plain?: string;
  /** The fold and metadata a finished code turn keeps, rebuilt from the log. */
  turn?: HistoryTurn;
};

// The bridge stages up to 10 files of 25 MB each per message.
const MAX_FILES = 10;
const MAX_FILE_BYTES = 25 * 1024 * 1024;

const isImageFile = (f: FileChip) => /^image\//.test(f.mime) || /\.(png|jpe?g|gif|webp|heic|heif)$/i.test(f.name);

function FileChips({ files, onRemove }: { files: Attachment[]; onRemove?: (i: number) => void }) {
  return (
    <View style={styles.chipRow}>
      {files.map((f, i) => (
        <View key={`${f.name}-${i}`} style={styles.chip}>
          {f.uri && isImageFile(f)
            ? <Image source={{ uri: f.uri }} style={styles.chipThumb} contentFit="cover" />
            : <Ionicons name={isImageFile(f) ? 'image-outline' : 'document-text-outline'} size={16} color="#cbd5e1" />}
          <Text style={styles.chipText} numberOfLines={1}>{f.name}</Text>
          {onRemove && (
            <Pressable onPress={() => onRemove(i)} hitSlop={8} accessibilityLabel={`Remove ${f.name}`}>
              <Ionicons name="close-circle" size={16} color="#94a3b8" />
            </Pressable>
          )}
        </View>
      ))}
    </View>
  );
}

const MODE_NAMES: Record<ModeId, string> = {
  chat: 'Chat', plan: 'Plan', work: 'Work', research: 'Research',
  review: 'Review', voice: 'Voice', guest: 'Guest', code: 'Code',
};

function fromHistory(rows: HistoryMessage[]): ChatMessage[] {
  return rows.map((r) => (r.role === 'assistant' && r.html
    ? { role: 'assistant', text: r.html, isHtml: true, plain: r.text, turn: r.turn, historyId: r.history_id }
    : { role: r.role, text: r.text, files: r.files, turn: r.turn, promptDetails: r.prompt_details, historyId: r.history_id }));
}

/**
 * The user's own words, without the model-only trailing
 * ``<attachments>...</attachments>`` block the backend appends to a prompt.
 */
function stripAttachments(text: string): string {
  return String(text || '')
    .replace(/\s*<attachments>[\s\S]*?<\/attachments>\s*$/i, '')
    .trim();
}

/** The readable text of an HTML answer, for the copy button. */
function plainFrom(html: string): string {
  return html
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|li|h[1-6]|tr|pre|blockquote)>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&')
    .replace(/\n{3,}/g, '\n\n').trim();
}

/** A finished history turn as the same snapshot `TurnProgress` renders. */
function historySnapshot(turn: HistoryTurn, currentSavedTurnId?: string): LiveTurnSnapshot {
  const origin = turn.backend || 'desktop';
  return {
    id: turn.id, session: turn.session, source: origin, origin, owner: origin,
    mode: turn.mode, status: turn.status || 'complete', reasoning: turn.reasoning,
    error: turn.error, started_at: turn.started_at, finished_at: turn.finished_at,
    recovery: turn.id && turn.id === currentSavedTurnId ? turn.recovery : undefined,
    events: turn.events || [],
    // Carry the ordered parts too: without them a finished turn collapses to
    // bare event rows and its Thought/Response foldables disappear.
    blocks: turn.blocks,
    prompt_details: turn.prompt_details,
  };
}

/**
 * Strip fenced code and markup from a streamed chunk and collapse whitespace,
 * without cutting anything: the live narration is replaced in place, so it is
 * shown whole while the turn runs.
 */
function cleanStream(text: string): string {
  return String(text || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/[*_`>#]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/**
 * Condense a long reasoning/narration stream to something readable: clean it,
 * then cut at a sentence boundary.
 */
function summarize(text: string, max = 220): string {
  const clean = cleanStream(text);
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max);
  const end = Math.max(cut.lastIndexOf('. '), cut.lastIndexOf('; '), cut.lastIndexOf(', '));
  return `${(end > max * 0.45 ? cut.slice(0, end + 1) : cut).trim()}…`;
}

/**
 * Fold a streamed chunk into the visible text. OpenCode re-sends a part's whole
 * text each time (cumulative), other backends send deltas: a chunk that already
 * starts with what we hold *replaces* it, anything else is appended, and a
 * repeat of the tail is ignored, so nothing is ever duplicated.
 */
function mergeLiveText(prev: string, chunk: string): string {
  const next = String(chunk || '');
  if (!next) return prev;
  if (next.startsWith(prev)) return next;
  if (prev.endsWith(next)) return prev;
  return prev + next;
}

function liveProgressLabel(turn: LiveTurnSnapshot): string {
  const activity = turn.activity;
  if (activity?.label) return activity.label;
  const item = turn.events?.[turn.events.length - 1];
  if (!item) return 'Resuming live turn';
  const data = item.data || {};
  const detail = data.name || data.label || data.detail || data.error ||
    (item.type === 'text' ? String(data.text || '').slice(-100) : '');
  return item.type + (detail ? `: ${detail}` : '');
}

// One folded block per runnable step, the way Claude groups a turn: a tool call
// and its result become a single row that opens for the arguments and output.
type EventBlockData = {
  key: string;
  kind: string;
  name: string;
  args?: unknown;
  result?: string;
  detail?: string;
  error?: boolean;
};

/** Pair tool_start/tool_end into one block; keep notices and switches as rows. */
function foldEventBlocks(events: LiveTurnSnapshot['events']): EventBlockData[] {
  const blocks: EventBlockData[] = [];
  const running: Record<string, number> = {};
  events.forEach((e, i) => {
    const d = e.data || {};
    const name = String(d.name || d.label || d.detail || '');
    if (e.type === 'tool_start') {
      const key = name || 'tool';
      blocks.push({ key: `${i}`, kind: 'tool', name: key, args: d.args });
      running[key] = blocks.length - 1;
    } else if (e.type === 'tool_end') {
      const key = name || 'tool';
      const result = d.result == null
        ? ''
        : (typeof d.result === 'string' ? d.result : JSON.stringify(d.result));
      const at = running[key];
      if (at !== undefined) {
        blocks[at] = { ...blocks[at], result, error: d.error === true };
        delete running[key];
      } else {
        blocks.push({ key: `${i}`, kind: 'tool', name: key, result, error: d.error === true });
      }
    } else {
      blocks.push({ key: `${i}`, kind: e.type, name: name || e.type,
                    detail: String(d.detail || d.error || d.text || ''), error: d.error === true });
    }
  });
  return blocks;
}

function eventBlockTitle(b: EventBlockData): string {
  if (b.error) return `${b.name} failed`;
  switch (b.kind) {
    case 'tool': return `Ran ${b.name}`;
    case 'brain_switch': return `Switched to ${b.name}`;
    default: return b.name;
  }
}

function eventBlockIcon(b: EventBlockData): keyof typeof Ionicons.glyphMap {
  if (b.error) return 'alert-circle-outline';
  switch (b.kind) {
    case 'tool': return 'checkmark-circle-outline';
    case 'route': return 'git-branch-outline';
    case 'notice': return 'information-circle-outline';
    case 'brain_switch': return 'swap-horizontal-outline';
    case 'reasoning': return 'sparkles-outline';
    default: return 'ellipse-outline';
  }
}

/** A compact timeline event that opens to show its captured payload. */
function EventBlock({ block }: { block: EventBlockData }) {
  const [open, setOpen] = useState(false);
  const body = [
    block.args != null
      ? `$ ${typeof block.args === 'string' ? block.args : JSON.stringify(block.args)}` : '',
    block.result || '',
    block.detail || '',
  ].filter(Boolean).join('\n').trim();
  const title = eventBlockTitle(block);
  return (
    <View style={styles.eventBlock}>
      <Pressable
        onPress={() => body && setOpen((value) => !value)}
        style={styles.eventRow}
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        accessibilityLabel={`${title}, ${open ? 'collapse' : 'expand'}`}
      >
        <Ionicons name={eventBlockIcon(block)} size={15} color={block.error ? '#fca5a5' : '#68d6ff'} />
        <Text style={styles.eventName} numberOfLines={1}>{title}</Text>
        <Text style={styles.timelineKind} numberOfLines={1}>{block.kind}</Text>
        {!!body && (
          <Ionicons name={open ? 'chevron-down' : 'chevron-forward'} size={12} color="#7c88a6" style={{ marginLeft: 'auto' }} />
        )}
      </Pressable>
      {open && !!body && <Text style={styles.eventBody}>{body}</Text>}
    </View>
  );
}

// A "Thought" foldable: one reasoning block, kept inside the turn so it is still
// there in the Progress/Done fold after the turn ends, like Claude's.
function ThoughtBlock({ text, label = 'Reasoning', nested }: { text: string; label?: string; nested?: boolean }) {
  const [open, setOpen] = useState(false);
  const preview = summarize(text, 70);
  return (
    <View style={nested ? styles.thoughtNested : styles.thoughtBlock}>
      <Pressable
        onPress={() => setOpen((value) => !value)}
        style={styles.eventRow}
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        accessibilityLabel={`Thought, ${open ? 'collapse' : 'expand'}`}
      >
        <Ionicons name={label === 'Narration' ? 'chatbubble-ellipses-outline' : 'bulb-outline'} size={15} color="#68d6ff" />
        <Text style={styles.thoughtTitle}>{label}</Text>
        {!open && !!preview && (
          <Text style={styles.thoughtPreview} numberOfLines={1}>{preview}</Text>
        )}
        <Ionicons
          name={open ? 'chevron-down' : 'chevron-forward'}
          size={12}
          color="#7c88a6"
          style={styles.eventChevron}
        />
      </Pressable>
      {open && <Text style={styles.thoughtBody}>{text.trim()}</Text>}
    </View>
  );
}

/** Map a stored turn block onto the event row the fold already renders. */
function toEventBlock(block: TurnBlock, key: string): EventBlockData {
  return {
    key,
    kind: block.kind,
    name: block.name || (block.kind === 'tool' ? 'tool' : block.kind),
    args: block.args,
    result: block.result,
    detail: block.kind === 'notice' ? (block.text || '')
      : block.kind === 'event' ? String(block.data?.detail ||
          (block.data?.agents ? `${block.data.agents.length} delegated task(s) still running` : '') ||
          JSON.stringify(block.data || {})) : undefined,
    error: block.error === true,
  };
}

/** Rebuild ordered blocks from a turn's raw events, for older history rows. */
function blocksFromEvents(events: LiveTurnSnapshot['events']): TurnBlock[] {
  return foldEventBlocks(events).map((b) => ({
    kind: (b.kind === 'tool' ? 'tool' : b.kind) as TurnBlock['kind'],
    name: b.name,
    args: b.args,
    result: b.result,
    error: b.error,
    text: b.detail,
  }));
}

type ProcessNode = { key: string; kind: 'reasoning' | 'narration' | 'event'; block: TurnBlock };

/** Split the activity journal into the same two independent sections as desktop. */
function splitTurnBlocks(blocks: TurnBlock[], streamingText: string): { process: ProcessNode[]; tools: EventBlockData[] } {
  const process: ProcessNode[] = [];
  const tools: EventBlockData[] = [];
  blocks.forEach((block, index) => {
    if (block.kind === 'tool') {
      tools.push(toEventBlock(block, `tool-${index}`));
      return;
    }
    if (block.kind === 'reasoning') {
      if (String(block.text || '').trim()) process.push({ key: `reason-${index}`, kind: 'reasoning', block });
      return;
    }
    if (block.kind === 'text' || block.kind === 'narration') {
      // The current narration is shown as the page text while live. Historical
      // narration remains available as a foldable timeline entry.
      if (String(block.text || '').trim() && (!streamingText || block.text !== streamingText)) {
        process.push({ key: `narration-${index}`, kind: 'narration', block });
      }
      return;
    }
    process.push({ key: `event-${index}`, kind: 'event', block });
  });
  return { process, tools };
}

function ToolCallBlock({ block, running = false }: { block: EventBlockData; running?: boolean }) {
  const [argsOpen, setArgsOpen] = useState(false);
  const [outputOpen, setOutputOpen] = useState(false);
  const hasArgs = block.args !== undefined && block.args !== null;
  const hasOutput = !!block.result || !!block.detail || block.error;
  const state = running ? 'Running' : block.error ? 'Failed' : 'Success';
  const serializedArgs = typeof block.args === 'string' ? block.args : JSON.stringify(block.args ?? {}, null, 2);
  return (
    <View style={styles.toolCall}>
      <View style={styles.toolCallRow}>
        <Ionicons name="construct-outline" size={15} color="#68d6ff" />
        <Text style={styles.toolCallName} numberOfLines={1}>{block.name}</Text>
        <Text style={styles.toolCallSummary} numberOfLines={1}>{summarize(typeof block.args === 'string' ? block.args : block.args ? JSON.stringify(block.args) : String(block.result || ''), 72)}</Text>
        <Text style={[styles.toolCallState, running && styles.toolCallRunning, block.error && styles.toolCallError]}>{state}</Text>
      </View>
      {hasArgs && <Pressable onPress={() => setArgsOpen((v) => !v)} style={styles.toolNestedToggle} accessibilityRole="button" accessibilityState={{ expanded: argsOpen }}>
        <Ionicons name={argsOpen ? 'chevron-down' : 'chevron-forward'} size={12} color="#74cfff" /><Text style={styles.toolNestedLabel}>Arguments</Text>
      </Pressable>}
      {argsOpen && <Text selectable style={styles.eventBody}>{serializedArgs}</Text>}
      {hasOutput && <Pressable onPress={() => setOutputOpen((v) => !v)} style={styles.toolNestedToggle} accessibilityRole="button" accessibilityState={{ expanded: outputOpen }}>
        <Ionicons name={outputOpen ? 'chevron-down' : 'chevron-forward'} size={12} color="#74cfff" /><Text style={styles.toolNestedLabel}>Output</Text>
      </Pressable>}
      {outputOpen && <Text selectable style={styles.eventBody}>{block.result || block.detail || (block.error ? 'Tool failed.' : '(empty result)')}</Text>}
    </View>
  );
}

function liveDeviceName(face?: string): string {
  const name = String(face || '').toLowerCase();
  if (name === 'phone' || name === 'mobile') return 'Freeda Mobile';
  if (name === 'terminal') return 'Freeda Terminal';
  if (name === 'tv') return 'Freeda TV';
  return 'Freeda Desktop';
}

/** The bare, lower-case device word (`mobile`, `desktop`) for the fold's line. */
function liveDeviceShort(face?: string): string {
  return liveDeviceName(face).replace(/^Freeda\s+/, '').toLowerCase();
}

/** The newest active turn running in *another* session, from a `chat.live` read. */
function elsewhereLive(snapshot: LiveTurnSnapshot | null | undefined): LiveTurnSnapshot | null {
  const other = snapshot?.elsewhere;
  return other?.id && other.status === 'active' ? other : null;
}

/** A short wall-clock duration: `6s`, `1m 4s`, `2m`. */
function formatDuration(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return seconds ? `${minutes}m ${seconds}s` : `${minutes}m`;
}

/**
 * How long a turn took, in ms. The journal stamps `started_at`/`finished_at` in
 * epoch seconds; a turn still running is measured against now.
 */
function turnElapsedMs(turn: LiveTurnSnapshot): number {
  const start = Number(turn.started_at || 0) * 1000;
  if (!start) return 0;
  const end = Number(turn.finished_at || 0) * 1000
    || (turn.status === 'active' ? Date.now() : 0);
  return end > start ? end - start : 0;
}

/**
 * The steps a fold counts, the same whether a turn is live or read back from
 * history: its tool calls and reasoning segments. Ephemeral route/notice rows
 * and the answer text are not steps, so the live and stored counts agree.
 */
/** A friendly phrase for a tool call, from its name. */
function toolPhrase(name: string): string {
  switch (String(name || '').toLowerCase()) {
    case 'read': return 'Reading a file';
    case 'edit':
    case 'write':
    case 'patch':
    case 'multiedit': return 'Editing a file';
    case 'shell':
    case 'bash':
    case 'exec':
    case 'terminal': return 'Running a command';
    case 'grep':
    case 'search': return 'Searching the code';
    case 'glob':
    case 'list':
    case 'ls': return 'Listing files';
    case 'task': return 'Working on a task';
    case 'webfetch':
    case 'fetch':
    case 'websearch': return 'Fetching a page';
    case 'todo':
    case 'todowrite': return 'Updating the plan';
    default: return name ? `Calling ${name}` : 'Calling a tool';
  }
}

/** The tool call still waiting for its matching `tool_end`, if any. */
function pendingTool(events: LiveTurnSnapshot['events']): { name: string } | null {
  let current: { name: string } | null = null;
  events.forEach((e) => {
    const name = String(e.data?.name || e.data?.label || 'tool');
    if (e.type === 'tool_start') current = { name };
    else if (e.type === 'tool_end' && current && current.name === name) current = null;
  });
  return current;
}

/**
 * What the fold's lead says while a turn runs: the specific kind of step in
 * flight — a described tool call, `Reasoning`, `Responding`, a route or notice —
 * rather than a flat `Thinking`. The tone drives the status dot: `active`
 * pulses, `error` turns red, `done` is steady.
 */
function turnActivity(turn: LiveTurnSnapshot, streaming?: boolean): {
  label: string; tone: 'active' | 'error' | 'done';
} {
  const events = turn.events || [];
  const last = events[events.length - 1];
  const data = last?.data || {};
  const active = streaming || turn.status === 'active';
  const reasoning = String(turn.reasoning || '').trim();
  const narration = String(turn.stream || '').trim();
  if (turn.status === 'error' || last?.type === 'error'
      || turn.activity?.phase === 'error') {
    const err = String(data.error || '').trim();
    return { label: err ? `Failed: ${err.slice(0, 60)}` : 'Failed', tone: 'error' };
  }
  if (!active) {
    const elapsed = turnElapsedMs(turn);
    return { label: elapsed ? `Thought for ${formatDuration(elapsed)}` : 'Completed', tone: 'done' };
  }
  // The bridge publishes the explicit step; the status bar names only the
  // process ("Reading a file", "Running a command"), not its arguments.
  const activity = turn.activity;
  if (activity?.label) {
    return { label: activity.label, tone: 'active' };
  }
  const tool = pendingTool(events);
  if (tool) return { label: toolPhrase(tool.name), tone: 'active' };
  // The phone's own turn keeps reasoning/stream per step, so those describe the
  // current work even when the last stored event was only a route or notice.
  if (turn.id === 'local' && narration) return { label: 'Responding', tone: 'active' };
  if (turn.id === 'local' && reasoning) return { label: 'Reasoning', tone: 'active' };
  switch (last?.type) {
    case 'route': {
      const label = String(data.label || '').trim();
      return { label: label ? `Routing to ${label}` : 'Routing', tone: 'active' };
    }
    case 'brain_switch': {
      const label = String(data.label || '').trim();
      return { label: label ? `Switching to ${label}` : 'Switching brain', tone: 'active' };
    }
    case 'notice':
      return { label: String(data.label || data.detail || 'Notice'), tone: 'active' };
    case 'text':
      return { label: 'Responding', tone: 'active' };
    case 'reasoning':
      return { label: 'Reasoning', tone: 'active' };
    case 'state': {
      const name = String(data.name || '').trim();
      if (name && !/think/i.test(name)) {
        return { label: name.charAt(0).toUpperCase() + name.slice(1), tone: 'active' };
      }
      return { label: 'Thinking', tone: 'active' };
    }
    default:
      break;
  }
  if (narration) return { label: 'Responding', tone: 'active' };
  if (reasoning) return { label: 'Reasoning', tone: 'active' };
  return { label: 'Thinking', tone: 'active' };
}

/** A small status dot: pulses while live, red on error, steady green when done. */
function StatusDot({ tone }: { tone: 'active' | 'error' | 'done' }) {
  const [pulse] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (tone !== 'active') { pulse.setValue(0); return; }
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(pulse, { toValue: 1, duration: 850, useNativeDriver: true }),
      Animated.timing(pulse, { toValue: 0, duration: 850, useNativeDriver: true }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [tone, pulse]);
  const color = tone === 'error' ? '#f87171' : tone === 'done' ? '#4ade80' : '#35d6e8';
  return (
    <Animated.View
      style={[
        styles.statusDot,
        { backgroundColor: color },
        tone === 'active' && { opacity: pulse.interpolate({ inputRange: [0, 1], outputRange: [0.35, 1] }) },
      ]}
    />
  );
}

// Mirrors the improved workspace's chat turn: a live status beside Freeda,
// independent Thought process and Tool calls folds, then page-style response.
function TurnProgress({ turn, streaming, onRefresh, onRecoveryAction }: { turn: LiveTurnSnapshot; streaming?: boolean; onRefresh?: () => Promise<string | void>; onRecoveryAction?: (action: string) => Promise<string | void> }) {
  const [thoughtsOpen, setThoughtsOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const origin = turn.origin || turn.source;
  const owner = turn.owner || origin;
  const events = [...(turn.events || [])].sort((a, b) => (a.at || 0) - (b.at || 0));
  const reasoning = String(turn.reasoning || '').trim();
  // The narration is the one part still in flight: the local phone turn keeps it
  // in `stream`, and a turn published by the server now does too. `text` joins
  // every part, so it must not fill the tail (doing so appended each narration);
  // only a snapshot with no parts at all falls back to it. Reasoning is never
  // shown in the strip — it lives in the fold's Thought blocks.
  const narration = String(
    turn.stream || ((turn.blocks && turn.blocks.length) ? '' : turn.text) || ''
  ).trim();
  const active = streaming || turn.status === 'active';
  // The lead names the step in flight (with a status dot); a finished turn
  // reads `Completed`. While the turn runs its response stream is shown whole
  // below — it is replaced in place, so clipping it would lose the text — and
  // once the turn ends it lives only inside the fold body.
  const { label } = turnActivity(turn, streaming);
  const liveText = active ? cleanStream(narration) : '';
  const detail = summarize(reasoning || narration, 700);
  // Keep every journalled item in order, but separate the two desktop sections:
  // reasoning/narration/events under Thought process and tool cards under Tool calls.
  const blocks = (
    turn.blocks && turn.blocks.length
      ? turn.blocks
      : [
          ...(reasoning ? [{ kind: 'reasoning' as const, text: reasoning }] : []),
          ...blocksFromEvents(events),
        ]
  );
  const { process, tools } = splitTurnBlocks(blocks, active ? narration : '');
  // Prefer the canonical fold count from the bridge (answer text included) so
  // the phone matches the desktop; fall back to the rendered rows.
  const stepCount = typeof turn.step_count === 'number' ? turn.step_count : process.length;
  const pendingName = active ? pendingTool(events)?.name : undefined;
  const pendingKey = pendingName ? [...tools].reverse().find((tool) => tool.name === pendingName)?.key : undefined;
  return (
    <View style={styles.turnRow}>
      <View style={styles.turnHead}>
        <View style={styles.foldAvatarFrame}>
          <Image source={FREEDA_AVATAR} style={styles.foldAvatar} contentFit="cover" accessibilityIgnoresInvertColors />
        </View>
        <Text style={styles.turnName}>Freeda</Text>
        {active ? (
          <View style={styles.turnStatusPill}><StatusDot tone="active" /><Text style={styles.turnStatusText}>{label}</Text></View>
        ) : <Text style={styles.turnDone}>{turn.status === 'error' ? 'Failed' : turn.status === 'stopped' ? 'Stopped' : 'Done'}</Text>}
      </View>
      {!!process.length && <View style={styles.activitySection}>
        <Pressable onPress={() => setThoughtsOpen((v) => !v)} style={styles.sectionToggle}
          accessibilityRole="button" accessibilityState={{ expanded: thoughtsOpen }}
          accessibilityLabel={`${thoughtsOpen ? 'Collapse' : 'Expand'} thought process, ${stepCount} steps`}>
          <Ionicons name="sparkles-outline" size={17} color="#67d5ff" style={styles.blueGlow} />
          <Text style={styles.sectionTitle}>Thought process</Text>
          <Text style={styles.sectionCount}>• {stepCount} {stepCount === 1 ? 'step' : 'steps'}</Text>
          <Ionicons name={thoughtsOpen ? 'chevron-down' : 'chevron-forward'} size={16} color="#8398bf" style={styles.sectionChevron} />
        </Pressable>
        {thoughtsOpen && <View style={styles.timelineList}>
          {process.map((node) => node.kind === 'reasoning' || node.kind === 'narration'
            ? <ThoughtBlock key={node.key} text={String(node.block.text || '')} label={node.kind === 'narration' ? 'Narration' : 'Reasoning'} />
            : <EventBlock key={node.key} block={toEventBlock(node.block, node.key)} />)}
        </View>}
      </View>}
      {!!tools.length && <View style={styles.activitySection}>
        <Pressable onPress={() => setToolsOpen((v) => !v)} style={styles.sectionToggle}
          accessibilityRole="button" accessibilityState={{ expanded: toolsOpen }}
          accessibilityLabel={`${toolsOpen ? 'Collapse' : 'Expand'} tool calls, ${tools.length} calls`}>
          <View style={styles.toolSectionIcon}><Ionicons name="checkmark" size={13} color="#31d6a2" /></View>
          <Text style={styles.sectionTitle}>Tool calls</Text>
          <Text style={styles.sectionCount}>• {tools.length}</Text>
          <Ionicons name={toolsOpen ? 'chevron-down' : 'chevron-forward'} size={16} color="#8398bf" style={styles.sectionChevron} />
        </Pressable>
        {toolsOpen && <View style={styles.toolList}>{tools.map((block) => <ToolCallBlock key={block.key} block={block} running={block.key === pendingKey} />)}</View>}
      </View>}
      {!!liveText && <Text style={styles.liveNarration}>{liveText}</Text>}
      {owner !== origin && <Text style={styles.foldActive}>Active on {liveDeviceShort(owner)}</Text>}
      {!process.length && !tools.length && !!detail && <Text style={styles.foldDetail}>{detail}</Text>}
      {!!turn.error && <TurnErrorDisclosure message={turn.error} />}
      {!!turn.recovery && <MobileRecoveryCard recovery={turn.recovery} onRefresh={onRefresh} onAction={onRecoveryAction} />}
    </View>
  );
}

/** Shared, conservative recovery notice. Retry/Continue remain unavailable
 * until a backend can confirm all relevant work has stopped. */
function MobileRecoveryCard({ recovery, onRefresh, onAction }: {
  recovery: NonNullable<LiveTurnSnapshot['recovery']>;
  onRefresh?: () => Promise<string | void>;
  onAction?: (action: string) => Promise<string | void>;
}) {
  const [refreshing, setRefreshing] = useState(false);
  const [refreshMessage, setRefreshMessage] = useState('');
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [handoverOpen, setHandoverOpen] = useState(false);
  const runAction = async (action: string) => {
    if (refreshing) return;
    setRefreshing(true);
    setRefreshMessage('');
    try {
      const message = await (onAction ? onAction(action) : onRefresh?.());
      setRefreshMessage(message || (action === 'check_status' ? 'Turn status updated.' : 'Recovery started.'));
    } catch (error: any) {
      setRefreshMessage(error?.message || String(error));
    } finally { setRefreshing(false); }
  };
  const actions = recovery.actions || [];
  const actionIds = new Set(actions.map((item) => item.id));
  const shownActions = [
    { id: 'check_status', label: 'Check Previous Work' },
    { id: 'continue', label: 'Continue With Handover' },
    { id: 'retry', label: 'Retry Original Request' },
  ];
  const canStart = recovery.cleanup === 'confirmed_stopped';
  return (
    <View accessibilityRole="summary" style={{
      marginTop: 10, padding: 14, borderRadius: 15,
      borderWidth: 1, borderColor: 'rgba(77,157,255,.28)', borderLeftWidth: 2,
      borderLeftColor: 'rgba(67,184,255,.82)', backgroundColor: 'rgba(11,29,68,.8)', gap: 8,
    }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: -2 }}>
        <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: '#56caff', shadowColor: '#56caff', shadowOpacity: .8, shadowRadius: 7 }} />
        <Text style={{ color: '#78cfff', fontSize: 10, letterSpacing: 1.5, fontWeight: '700' }}>TURN RECOVERY</Text>
      </View>
      <Text style={{ color: '#e6efff', fontSize: 15, lineHeight: 21, fontWeight: '700' }}>{recovery.title}</Text>
      <Text style={{ color: '#adbbd9', fontSize: 13, lineHeight: 19 }}>{recovery.message}</Text>
      <View>
        <Pressable onPress={() => setHandoverOpen((open) => !open)} accessibilityRole="button"
          accessibilityState={{ expanded: handoverOpen }}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 7, paddingVertical: 3 }}>
          <Ionicons name="git-branch-outline" size={15} color="#69cfff" />
          <Text style={{ color: '#88baf0', fontSize: 11.5 }}>What Freeda Will Carry Forward</Text>
          <Ionicons name={handoverOpen ? 'chevron-down' : 'chevron-forward'} size={14} color="#69cfff" />
        </Pressable>
        {handoverOpen && <Text style={{ color: '#91a9cf', fontSize: 11, lineHeight: 16, marginLeft: 22 }}>
          The original request, visible partial response, and recorded activity. Freeda will inspect the current state first and avoid repeating actions that already completed.
        </Text>}
      </View>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 7, marginTop: 1 }}>
        <View style={{ width: 7, height: 7, borderRadius: 4, backgroundColor: '#56caff' }} />
        <Text accessibilityRole="text" style={{ color: '#8dbce9', fontSize: 11.5, lineHeight: 17, flex: 1 }}>
          {canStart
            ? 'Previous work is stopped.'
            : 'Previous work is not confirmed stopped; retry and continue are paused.'}
        </Text>
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'flex-start', gap: 7, marginTop: 2 }}>
        {shownActions.map((item) => {
          const check = item.id === 'check_status';
          const supported = actionIds.has(item.id);
          const unavailable = (!check && (!canStart || !supported)) || !onAction;
          return <Pressable key={item.id} onPress={() => void runAction(item.id)} disabled={refreshing || unavailable}
            accessibilityRole="button" accessibilityLabel={item.label}
            style={{ minHeight: 36, paddingHorizontal: 12, flexDirection: 'row', alignItems: 'center', gap: 7,
              borderRadius: 9, borderWidth: 1, borderColor: check ? 'rgba(95,162,239,.42)' : 'rgba(66,180,255,.3)',
              backgroundColor: check ? 'rgba(20,49,94,.75)' : 'rgba(18,40,78,.52)', opacity: unavailable ? .48 : 1 }}>
            <Ionicons name={check ? 'sync-outline' : item.id === 'retry' ? 'refresh-outline' : 'arrow-forward'} size={14} color="#cfe5ff" />
            <Text style={{ color: unavailable && !check ? '#8da0bf' : '#dceaff', fontSize: 11.5, fontWeight: '600' }}>{refreshing && check ? 'Checking…' : item.label}</Text>
          </Pressable>;
        })}
      </View>
      <View>
        <Pressable onPress={() => setDetailsOpen((open) => !open)} accessibilityRole="button"
          accessibilityState={{ expanded: detailsOpen }} style={{ flexDirection: 'row', alignItems: 'center', gap: 6, paddingVertical: 3 }}>
          <Ionicons name={detailsOpen ? 'chevron-down' : 'chevron-forward'} size={13} color="#86a7d4" />
          <Text style={{ color: '#91a9cf', fontSize: 11 }}>More details</Text>
        </Pressable>
        {detailsOpen && <View>
          {Object.entries(recovery.details || {}).map(([label, value]) =>
            <Text key={label} style={{ color: '#91a9cf', fontSize: 11, lineHeight: 16, marginLeft: 19 }}>{label}: {value}</Text>)}
          {recovery.cleanup_ack?.state === 'exited' && <Text style={{ color: '#91a9cf', fontSize: 11, lineHeight: 16, marginLeft: 19 }}>
            Freeda’s local request handler has exited. Remote work and tool side effects are not confirmed stopped.
          </Text>}
        </View>}
      </View>
      {!!refreshMessage && <Text accessibilityRole="text" style={{ color: '#9fb7e8', fontSize: 11, lineHeight: 16 }}>{refreshMessage}</Text>}
    </View>
  );
}

// Response provenance and actions sit below the completed page-style answer.
function responseFeedbackId(session: string, mode: string, ts: number | undefined, text: string): string {
  // Stable, content-free response key: session/time plus a short FNV-1a digest.
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193);
  return `${session || 'active'}:${mode || 'chat'}:${Math.round(ts || 0)}:${(hash >>> 0).toString(16)}`;
}

function TurnMeta({ model, ts, tps, tpsEstimated, text, gateway, feedbackId, session, mode, savedRating, onRatingSaved }: {
  model?: string; ts?: number; tps?: number; tpsEstimated?: boolean; text: string;
  gateway: GatewayClient | null; feedbackId: string; session: string; mode?: string;
  savedRating?: 'up' | 'down';
  onRatingSaved: (id: string, rating: 'up' | 'down') => void;
}) {
  const [copied, setCopied] = useState(false);
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const rating = savedRating || '';
  const at = ts ? new Date(ts * 1000) : null;
  const clock = at
    ? at.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
    : '';
  const rate = tps && tps > 0 ? `${tps.toFixed(1)} tok/s${tpsEstimated ? ' est.' : ''}` : '';
  const bits = [model || '', rate, clock].filter(Boolean);
  const copy = async () => {
    if (!text) return;
    try { await Clipboard.setStringAsync(text); setCopied(true); setTimeout(() => setCopied(false), 1500); }
    catch {}
  };
  const rateResponse = async (next: 'up' | 'down') => {
    if (!gateway || feedbackBusy) return;
    if (rating === next) return;
    setFeedbackBusy(true);
    try {
      await gateway.saveResponseFeedback(feedbackId, next, session, mode || '', model || '');
      onRatingSaved(feedbackId, next);
    } catch { /* Feedback is optional; don't interrupt reading the answer. */ }
    finally { setFeedbackBusy(false); }
  };
  const share = async () => {
    if (!text) return;
    try { await Share.share({ message: text, ...(model ? { title: model } : {}) }); } catch {}
  };
  if (!bits.length && !text) return null;
  return (
    <View style={styles.turnFooter}>
      <View style={styles.turnMeta}>
        {bits.map((b, i) => <Fragment key={`${b}-${i}`}>
          {i > 0 && <Text style={styles.turnMetaDot}>·</Text>}
          <Text style={styles.turnMetaText}>{b}</Text>
        </Fragment>)}
      </View>
      {!!text && <View style={styles.responseActions}>
        <Pressable onPress={() => void rateResponse('up')} disabled={!gateway || feedbackBusy} hitSlop={8} accessibilityRole="button" accessibilityLabel="Helpful response" accessibilityState={{ selected: rating === 'up' }} style={styles.responseAction}>
          <Ionicons name={rating === 'up' ? 'thumbs-up' : 'thumbs-up-outline'} size={17} color={rating === 'up' ? '#60a5fa' : '#8da4c7'} />
        </Pressable>
        <Pressable onPress={() => void rateResponse('down')} disabled={!gateway || feedbackBusy} hitSlop={8} accessibilityRole="button" accessibilityLabel="Unhelpful response" accessibilityState={{ selected: rating === 'down' }} style={styles.responseAction}>
          <Ionicons name={rating === 'down' ? 'thumbs-down' : 'thumbs-down-outline'} size={17} color={rating === 'down' ? '#60a5fa' : '#8da4c7'} />
        </Pressable>
        <Pressable onPress={() => void copy()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Copy response" style={styles.responseAction}>
          <Ionicons name={copied ? 'checkmark' : 'copy-outline'} size={17} color={copied ? '#35d6e8' : '#8da4c7'} />
        </Pressable>
        <Pressable onPress={() => void share()} hitSlop={8} accessibilityRole="button" accessibilityLabel="Share response" style={styles.responseAction}>
          <Ionicons name="share-outline" size={17} color="#8da4c7" />
        </Pressable>
      </View>}
    </View>
  );
}

function PromptActions({ text, onEdit }: { text: string; onEdit: (text: string) => void }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await Clipboard.setStringAsync(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1400);
    } catch {}
  };
  return (
    <View style={styles.promptActions}>
      <Pressable onPress={() => void copy()} hitSlop={8} accessibilityRole="button"
        accessibilityLabel={copied ? 'Prompt copied' : 'Copy prompt'} style={styles.promptAction}>
        <Ionicons name={copied ? 'checkmark' : 'copy-outline'} size={16}
          color={copied ? '#35d6e8' : '#8da4c7'} />
      </Pressable>
      <Pressable onPress={() => onEdit(text)} hitSlop={8} accessibilityRole="button"
        accessibilityLabel="Edit prompt" style={styles.promptAction}>
        <Ionicons name="pencil-outline" size={16} color="#8da4c7" />
      </Pressable>
    </View>
  );
}

/** Text-first prompt provenance fold, aligned with the workspace turn folds. */
function PromptDisclosure({ details }: { details?: PromptDetails }) {
  const [open, setOpen] = useState(false);
  const info = details || {};
  return (
    <View style={styles.promptDisclosure}>
      <Pressable onPress={() => setOpen((value) => !value)} style={styles.promptDisclosureToggle}
        accessibilityRole="button" accessibilityState={{ expanded: open }}
        accessibilityLabel={`${open ? 'Collapse' : 'Expand'} system and injected prompts`}>
        <Ionicons name="shield-checkmark-outline" size={16} color="#77d9ff" />
        <Text style={styles.promptDisclosureTitle}>System &amp; injected prompts</Text>
        <Ionicons name={open ? 'chevron-down' : 'chevron-forward'} size={15} color="#8398bf" />
      </Pressable>
      {open && <View style={styles.promptDisclosureBody}>
        <Text style={styles.promptDisclosureSection}>{info.system_label || 'System prompt'}</Text>
        {info.system_note ? <Text style={styles.promptDisclosureNote}>{info.system_note}</Text> : null}
        <Text selectable style={styles.promptDisclosureText}>
          {info.system_prompt?.trim() || 'Not recorded for this earlier turn.'}
        </Text>
        <Text style={styles.promptDisclosureSection}>Injected context</Text>
        <Text selectable style={styles.promptDisclosureText}>
          {info.injected_prompt?.trim() || info.injected_note || 'No additional context was recorded.'}
        </Text>
      </View>}
    </View>
  );
}

function TurnErrorDisclosure({ message }: { message: string }) {
  const [open, setOpen] = useState(false);
  return (
    <View style={styles.turnErrorDisclosure}>
      <Pressable onPress={() => setOpen((value) => !value)} style={styles.turnErrorToggle}
        accessibilityRole="button" accessibilityState={{ expanded: open }}
        accessibilityLabel={`${open ? 'Collapse' : 'Expand'} turn error details`}>
        <Ionicons name="alert-circle-outline" size={16} color="#fb929e" />
        <Text style={styles.turnErrorTitle}>Error Details</Text>
        <Ionicons name={open ? 'chevron-down' : 'chevron-forward'} size={15} color="#b98191" />
      </Pressable>
      {open && <Text selectable style={styles.turnErrorText}>{message}</Text>}
    </View>
  );
}

// The "Jump to latest" pill, folded in from the old "Refresh live turn": a
// round icon that floats over the transcript. It shows when the reader has
// scrolled up or a live turn is unseen, and its ring pulses only while a turn
// is actually live.
function JumpPill({ glow, onPress, busy }: { glow: boolean; onPress: () => void; busy?: boolean }) {
  const [pulse] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (!glow) { pulse.setValue(0); return; }
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(pulse, { toValue: 1, duration: 900, useNativeDriver: true }),
      Animated.timing(pulse, { toValue: 0, duration: 900, useNativeDriver: true }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [glow, pulse]);
  return (
    <Pressable onPress={onPress} hitSlop={10} style={styles.jumpWrap} accessibilityRole="button" accessibilityLabel="Jump to latest turn">
      <View style={styles.jumpInner}>
        {glow && (
          <Animated.View pointerEvents="none" style={[styles.jumpGlow, { opacity: pulse.interpolate({ inputRange: [0, 1], outputRange: [0.3, 0.95] }) }]} />
        )}
        {busy
          ? <ActivityIndicator size="small" color="#e7edff" />
          : <Ionicons name="arrow-down" size={18} color="#e7edff" />}
      </View>
    </Pressable>
  );
}

function ApprovalCard({ approval, onAnswer }: {
  approval: Approval;
  onAnswer: (approved: boolean, option?: string, answers?: Record<string, unknown>) => Promise<unknown>;
}) {
  const fields = approval.fields || [];
  const isQuestion = fields.length > 0;
  const [answers, setAnswers] = useState<Record<string, unknown>>({});
  const [submitting, setSubmitting] = useState(false);
  const [answerError, setAnswerError] = useState('');
  const [codeCopied, setCodeCopied] = useState(false);
  const requiredComplete = fields.every((field) => {
    if (!field.required) return true;
    const value = answers[field.key];
    return Array.isArray(value) ? value.length > 0 : String(value || '').trim().length > 0;
  });
  const submit = async (approved: boolean, option = '', values: Record<string, unknown> = {}) => {
    if (submitting || (approved && isQuestion && !requiredComplete)) return;
    setSubmitting(true);
    setAnswerError('');
    try { await onAnswer(approved, option, values); }
    catch (error: any) { setAnswerError(error?.message || 'Could not send your answer. Please try again.'); }
    finally { setSubmitting(false); }
  };
  const setFieldValue = (key: string, value: unknown, multiple: boolean) => {
    setAnswers((current) => {
      if (!multiple) return { ...current, [key]: value };
      const existing = Array.isArray(current[key]) ? current[key] as string[] : [];
      const next = existing.includes(String(value))
        ? existing.filter((entry) => entry !== String(value))
        : [...existing, String(value)];
      return { ...current, [key]: next };
    });
  };
  return (
    <View style={styles.approvalBackdrop}>
      <View style={styles.approvalCard}>
        <View style={styles.approvalHeading}>
          <Ionicons name={isQuestion ? 'help-circle-outline' : 'shield-checkmark-outline'} size={20} color="#69cfff" />
          <Text style={styles.approvalTitle}>{approval.title}</Text>
          <Pressable onPress={() => void submit(false)} disabled={submitting} hitSlop={10}
            accessibilityRole="button" accessibilityLabel="Close approval or question">
            <Ionicons name="close" size={21} color="#9fb9df" />
          </Pressable>
        </View>
        <ScrollView style={styles.approvalContent} contentContainerStyle={styles.approvalContentInner} keyboardShouldPersistTaps="handled">
          {!!approval.message && <Text style={styles.approvalText}>{approval.message}</Text>}
          {approval.meta?.map((m, i) => (
            <Text key={i} style={styles.approvalMeta}>
              <Text style={{ fontWeight: '700' }}>{m.label}: </Text>{m.value}
            </Text>
          ))}
          {!!approval.code && <View>
            <View style={{ alignSelf: 'flex-end', marginBottom: -5, zIndex: 1 }}>
              <Pressable onPress={async () => { await Clipboard.setStringAsync(approval.code); setCodeCopied(true); setTimeout(() => setCodeCopied(false), 1300); }}
                accessibilityRole="button" accessibilityLabel="Copy approval details" style={{ flexDirection: 'row', alignItems: 'center', gap: 4, padding: 5 }}>
                <Ionicons name={codeCopied ? 'checkmark' : 'copy-outline'} size={13} color={codeCopied ? '#69d8ff' : '#93b8e8'} />
                <Text style={{ color: '#93b8e8', fontSize: 10 }}>{codeCopied ? 'Copied' : 'Copy'}</Text>
              </Pressable>
            </View>
            <Text selectable style={styles.approvalCode}>{approval.code}</Text>
          </View>}
          {!!approval.question && <Text style={styles.approvalQuestion}>{approval.question}</Text>}
          {fields.map((field) => {
            const selected = answers[field.key];
            const selectedValues = Array.isArray(selected) ? selected.map(String) : [String(selected || '')];
            const options = field.options || [];
            return (
              <View key={field.key} style={styles.approvalField}>
                <Text style={styles.approvalFieldTitle}>{field.title || field.key}{field.required ? ' *' : ''}</Text>
                {!!field.description && <Text style={styles.approvalMeta}>{field.description}</Text>}
                {options.length > 0 && (
                  <View style={styles.approvalChoices}>
                    {options.map((option) => {
                      const value = String(option.value);
                      const active = selectedValues.includes(value);
                      return (
                        <Pressable key={value} onPress={() => setFieldValue(field.key, value, !!field.multiple)}
                          accessibilityRole="button" accessibilityState={{ selected: active }}
                          style={[styles.approvalChoice, active && styles.approvalChoiceActive]}>
                          <Text style={[styles.approvalChoiceText, active && styles.approvalChoiceTextActive]}>{option.label || value}</Text>
                          {!!option.description && <Text style={styles.approvalMeta}>{option.description}</Text>}
                        </Pressable>
                      );
                    })}
                  </View>
                )}
                {(options.length === 0 || field.custom) && (
                  <TextInput
                    value={typeof selected === 'string' ? selected : ''}
                    onChangeText={(value) => setFieldValue(field.key, value, false)}
                    placeholder={field.custom && options.length ? 'Other answer' : 'Type your answer'}
                    placeholderTextColor="#8294b7"
                    multiline
                    style={styles.approvalInput}
                    accessibilityLabel={`${field.title || field.key} answer`}
                  />
                )}
              </View>
            );
          })}
        </ScrollView>
        <View style={styles.approvalButtons}>
          <Pressable disabled={submitting} style={[styles.approvalButton, styles.denyButton, submitting && styles.approvalDisabled]} onPress={() => void submit(false)}>
            <Text style={styles.approvalButtonText}>{approval.deny_label || 'Deny'}</Text>
          </Pressable>
          {approval.options?.map((o) => (
            <Pressable key={o.id} disabled={submitting} style={[styles.approvalButton, submitting && styles.approvalDisabled]} onPress={() => void submit(true, o.id)}>
              <Text style={styles.approvalButtonText}>{o.label}</Text>
            </Pressable>
          ))}
          <Pressable disabled={submitting || (isQuestion && !requiredComplete)} style={[styles.approvalButton, styles.approveButton, (submitting || (isQuestion && !requiredComplete)) && styles.approvalDisabled]} onPress={() => void submit(true, '', isQuestion ? answers : {})}>
            <Text style={[styles.approvalButtonText, { color: '#061329' }]}>{submitting ? 'Sending…' : isQuestion ? 'Submit answers' : approval.approve_label || 'Approve'}</Text>
          </Pressable>
        </View>
        {!!answerError && <Text accessibilityRole="alert" style={styles.approvalError}>{answerError}</Text>}
      </View>
    </View>
  );
}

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
<div id="m">${html}</div>
<script>
  // Measure the content wrapper alone. The document's scrollHeight is at least
  // the WebView's own viewport, so reading it ratcheted each bubble to its old
  // (larger) height and left a tall blank tail under short replies.
  const root = document.getElementById('m');
  let last = 0;
  const sendHeight = () => {
    const h = Math.ceil(root.getBoundingClientRect().height);
    if (h > 0 && Math.abs(h - last) > 1) {
      last = h;
      window.ReactNativeWebView.postMessage(String(h));
    }
  };
  window.addEventListener('load', sendHeight);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(sendHeight).catch(() => {});
  }
  new ResizeObserver(sendHeight).observe(root);
  setTimeout(sendHeight, 60);
</script>
</body>
</html>`,
  }), [html]);

  return (
    <WebView<object>
      originWhitelist={['*']}
      source={source}
      style={{ height, width: '100%', backgroundColor: 'transparent' }}
      containerStyle={{ backgroundColor: 'transparent' }}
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
  const [status, setStatus] = useState<'connecting' | 'ready' | 'error'>(GATEWAY_TOKEN ? 'connecting' : 'error');
  const [reconnectTick, setReconnectTick] = useState(0);
  // Failed connect attempts in a row; drives the retry backoff.
  const connectFailures = useRef(0);
  const [errMsg, setErrMsg] = useState(GATEWAY_TOKEN ? '' : 'Set EXPO_PUBLIC_GATEWAY_TOKEN and rebuild (see README).');
  const [gateway, setGateway] = useState<GatewayClient | null>(null);
  
  const [inputText, setInputText] = useState('');
  const composerInputRef = useRef<ComponentRef<typeof TextInput>>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [liveRecovery, setLiveRecovery] = useState<LiveTurnSnapshot | null>(null);
  // A turn running in another chat/session, so this phone shows a badge rather
  // than adopting a foreign turn as its own.
  const [liveElsewhere, setLiveElsewhere] = useState<LiveTurnSnapshot | null>(null);
  const [refreshingLive, setRefreshingLive] = useState(false);
  const [takingOver, setTakingOver] = useState(false);
  const [isThinking, setIsThinking] = useState(false);
  const [modes, setModes] = useState<ModesInfo | null>(null);
  const [activity, setActivity] = useState('');
  // The phone's own in-flight turn, shaped like a live snapshot so the fold and
  // its expand render the same as a recovered (refresh live turn) one.
  const [localTurn, setLocalTurn] = useState<LiveTurnSnapshot | null>(null);
  const localReasoningRef = useRef('');
  // The narration the model streams between tool calls, shown live in the fold
  // and replaced by the final reply only when the turn finishes.
  const localStreamRef = useRef('');
  // The live turn's ordered parts (thoughts, response streams, tool rows), so the
  // fold's Thought/Response foldables still read the same once it becomes history.
  const localBlocksRef = useRef<TurnBlock[]>([]);
  // What the model reported for the phone's own turn, for the metadata row.
  const [localMeta, setLocalMeta] = useState<{ model?: string; mode?: string; route?: string; provider?: string; tps?: number }>({});
  const [localFinishedAt, setLocalFinishedAt] = useState<number | null>(null);
  // Auto-scroll follows the tail until the reader scrolls up; `historyTick`
  // makes entering a chat land on the latest turn instead of the top.
  const [followTail, setFollowTail] = useState(true);
  const followTailRef = useRef(true);
  const [historyTick, setHistoryTick] = useState(0);
  const [historyPageState, setHistoryPageState] = useState({ session: '', cursor: 0, total: 0, hasMore: false, loading: false });
  const pendingHistoryScrollId = useRef('');
  // Loading a chat's history drops any fold left by an unrelated earlier turn,
  // and always jumps to the newest turn.
  const replaceHistoryPage = (page: HistoryPage) => {
    setLocalTurn(null);
    setMessages(fromHistory(page.messages || []));
    setHistoryPageState({ session: page.session || '', cursor: page.cursor || 0,
      total: page.total_messages ?? page.cursor ?? 0,
      hasMore: !!page.has_more, loading: false });
    setFollowTail(true);
    setHistoryTick((t) => t + 1);
  };
  const mergeLatestHistoryPage = (page: HistoryPage) => {
    const incoming = fromHistory(page.messages || []);
    if (historyPageState.session && page.session && historyPageState.session !== page.session) {
      setLocalTurn(null);
      setMessages(incoming);
      setHistoryPageState({ session: page.session, cursor: page.cursor || 0,
        total: page.total_messages ?? page.cursor ?? 0,
        hasMore: !!page.has_more, loading: false });
      setFollowTail(true);
      setHistoryTick((tick) => tick + 1);
      return;
    }
    setMessages((current) => {
      const merged = [...current];
      const matched = new Set<number>();
      const appended: ChatMessage[] = [];
      for (const item of incoming) {
        let index = item.historyId
          ? merged.findIndex((existing) => existing.historyId === item.historyId)
          : -1;
        if (index < 0) {
          const text = item.role === 'user' ? stripAttachments(item.text).trim()
            : (item.isHtml ? (item.plain || plainFrom(item.text)) : item.text).trim();
          for (let candidate = merged.length - 1; candidate >= 0; candidate--) {
            const existing = merged[candidate];
            const other = existing.role === 'user' ? stripAttachments(existing.text).trim()
              : (existing.isHtml ? (existing.plain || plainFrom(existing.text)) : existing.text).trim();
            if (!matched.has(candidate) && existing.role === item.role && text && text === other) {
              index = candidate;
              break;
            }
          }
        }
        if (index >= 0) { merged[index] = item; matched.add(index); }
        else appended.push(item);
      }
      return [...merged, ...appended];
    });
    setHistoryPageState((current) => {
      const total = page.total_messages ?? page.cursor ?? current.total;
      const sameSession = !current.session || !page.session || current.session === page.session;
      const delta = sameSession ? total - current.total : 0;
      return { session: page.session || current.session,
        cursor: sameSession ? Math.max(page.cursor || 0, current.cursor + delta) : (page.cursor || 0),
        total, hasMore: sameSession ? (current.hasMore || !!page.has_more) : !!page.has_more,
        loading: false };
    });
  };

  // A phone socket can close after the bridge has durably finished a turn but
  // before its response frame reaches us. Reconcile that uncertain local turn
  // from the bridge journal; never resubmit the prompt.
  const reconcileTerminalTurn = (snapshot: LiveTurnSnapshot) => {
    if (snapshot.status !== 'complete' || !String(snapshot.reply || '').trim()) return;
    const promptKey = stripAttachments(snapshot.prompt || '').replace(/\s+/g, ' ').trim().toLowerCase();
    if (!promptKey) return;
    const reply = String(snapshot.reply || '').trim();
    const turn: HistoryTurn = {
      id: snapshot.id, session: snapshot.session, mode: snapshot.mode,
      status: 'complete', started_at: snapshot.started_at,
      finished_at: snapshot.finished_at, events: snapshot.events,
      blocks: snapshot.blocks, reasoning: snapshot.reasoning,
    };
    setLocalTurn((current) => {
      const currentPrompt = stripAttachments(current?.prompt || '').replace(/\s+/g, ' ').trim().toLowerCase();
      if (!current || (current.id !== snapshot.id && currentPrompt !== promptKey)) return current;
      return { ...current, ...snapshot, status: 'complete', error: undefined,
        blocks: snapshot.blocks?.length ? snapshot.blocks : current.blocks };
    });
    setMessages((current) => {
      const userIndex = current.findIndex((message) => message.role === 'user'
        && stripAttachments(message.text).replace(/\s+/g, ' ').trim().toLowerCase() === promptKey);
      if (userIndex < 0) return current;
      let assistantIndex = -1;
      for (let index = userIndex + 1; index < current.length; index++) {
        if (current[index].role === 'user') break;
        if (current[index].role === 'assistant') { assistantIndex = index; break; }
      }
      const saved: ChatMessage = { role: 'assistant', text: reply, turn };
      if (assistantIndex < 0) {
        const next = [...current];
        next.splice(userIndex + 1, 0, saved);
        return next;
      }
      const existing = current[assistantIndex];
      const existingText = (existing.isHtml ? (existing.plain || plainFrom(existing.text)) : existing.text).trim();
      if (existingText === reply && existing.turn?.status === 'complete') return current;
      // Replace only an empty/transport-error placeholder. A valid saved answer
      // remains authoritative if the journal copy is stale or abbreviated.
      if (existingText && !/^(APIError:|Error:|connection (closed|lost)|request failed)/i.test(existingText)) return current;
      const next = [...current];
      next[assistantIndex] = saved;
      return next;
    });
  };
  const mergeLatestHistoryPageRef = useRef(mergeLatestHistoryPage);
  useEffect(() => { mergeLatestHistoryPageRef.current = mergeLatestHistoryPage; });
  const loadPreviousMessages = async () => {
    const target = gatewayRef.current;
    if (!target || !historyPageState.hasMore || historyPageState.loading) return;
    setHistoryPageState((current) => ({ ...current, loading: true }));
    try {
      const page = await target.historyPage(modes?.mode, historyPageState.cursor, historyPageState.session);
      const older = fromHistory(page.messages || []);
      if (older.length) {
        pendingHistoryScrollId.current = older[0].historyId || '';
        setFollowTail(false);
        followTailRef.current = false;
        setMessages((current) => {
          const known = new Set(current.map((item) => item.historyId).filter(Boolean));
          return [...older.filter((item) => !item.historyId || !known.has(item.historyId)), ...current];
        });
      }
      setHistoryPageState({ session: page.session || historyPageState.session,
        cursor: page.cursor || historyPageState.cursor,
        total: page.total_messages ?? historyPageState.total,
        hasMore: !!page.has_more, loading: false });
    } catch (error: any) {
      setHistoryPageState((current) => ({ ...current, loading: false }));
      setStatusNotice(`Could not load earlier messages: ${error?.message || error}`);
    }
  };
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [chatState, setChatState] = useState<ChatState | null>(null);
  const [feedbackRatings, setFeedbackRatings] = useState<Record<string, 'up' | 'down'>>({});
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [launched, setLaunched] = useState(false);
  const [mediaOpen, setMediaOpen] = useState(false);
  const [mediaTab, setMediaTab] = useState<'music' | 'radio' | 'video' | 'movie'>('music');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const editPrompt = (text: string) => {
    setInputText(text);
    requestAnimationFrame(() => composerInputRef.current?.focus());
  };
  useEffect(() => {
    if (!gateway || isThinking) return;
    const ids = messages.filter((message) => message.role === 'assistant').map((message) => {
      const text = message.isHtml ? (message.plain || plainFrom(message.text)) : message.text;
      const at = message.turn?.response_at || message.turn?.ts
        || (message === messages[messages.length - 1] && localFinishedAt ? localFinishedAt / 1000 : undefined);
      return responseFeedbackId(chatState?.active || 'active', modes?.mode || message.turn?.mode || 'chat', at, text);
    });
    if (!ids.length) return;
    let active = true;
    gateway.responseFeedback(ids).then((rows) => {
      if (active) setFeedbackRatings((current) => ({ ...current, ...rows }));
    }).catch(() => {});
    return () => { active = false; };
  }, [gateway, isThinking, messages, localFinishedAt, chatState?.active, modes?.mode]);
  const media = useMediaQueue(gateway);
  /** Play the shared video or movie queue (or one of its playlists) from a row. */
  const playMediaQueue = async (kind: MediaQueueKind, hits: MediaHit[], start: number, from?: string | null) => {
    if (gateway) {
      try { await gateway.videoQueueSet(hits, start, kind); } catch (e: any) { gateway.log(`${kind} queue sync failed: ${e?.message || e}`); }
    }
    media.playQueue(hits, start, from ?? 'shared', kind);
  };
  const headerRef = useRef<ComponentRef<typeof View>>(null);
  const [barTop, setBarTop] = useState<number | undefined>(undefined);
  const nowPlaying = media.item;
  // In a chat the face shrinks into the avatar spot in the header.
  const avatarRef = useRef<ComponentRef<typeof View>>(null);
  const rootRef = useRef<ComponentRef<typeof View>>(null);
  const [avatarBox, setAvatarBox] = useState<{ left: number; top: number; width: number; height: number } | null>(null);
  const orbPose = useMemo<OrbPose | undefined>(
    () => (!launched ? 'launch' : avatarBox ?? undefined), [launched, avatarBox]);
  // Window positions shift when the safe area/keyboard insets land, which doesn't re-fire the
  // inner views' onLayout, so re-measure from every level and once more after things settle.
  const measureHeader = () => {
    const run = () => {
      headerRef.current?.measureInWindow((_x, y, _w, h) => setBarTop(y + h));
      // The orb's WebView fills the root view, so place the avatar box in the root's frame:
      // Android's measureInWindow is offset by the status bar, which this cancels out.
      rootRef.current?.measureInWindow((rx, ry) =>
        avatarRef.current?.measureInWindow((x, y, width, height) => {
          const left = x - rx, top = y - ry;
          setAvatarBox((b) => (b && b.left === left && b.top === top && b.width === width ? b : { left, top, width, height }));
        }));
    };
    run();
    setTimeout(run, 400);
  };
  const [remote, setRemote] = useState<{ seq: number; action: 'pause' | 'resume' }>({ seq: 0, action: 'pause' });
  const runMediaCommand = useRef<(c: MediaCommand) => void>(() => {});
  // Assign in an effect rather than during render: the socket handler always
  // calls the latest closure, and the socket itself never needs to reconnect.
  useEffect(() => {
    runMediaCommand.current = (c) => {
      switch (c.action) {
        case 'play':
          if (c.hits?.length) media.playQueue(c.hits, c.start ?? 0, c.source ?? (c.start !== undefined ? 'shared' : null));
          else if (c.item) media.playSingle(c.item);
          break;
        case 'pause': case 'resume': setRemote((r) => ({ seq: r.seq + 1, action: c.action as 'pause' | 'resume' })); break;
        case 'next': media.next(); break;
        case 'previous': media.previous(); break;
        case 'stop': media.stop(); break;
        case 'like': void media.toggleLike(); break;
        case 'sync': media.refresh(); break;
        case 'shuffle': media.toggleShuffle(); break;
        case 'repeat': media.cycleRepeat(); break;
      }
    };
  });
  /** Carry out what Freeda did after a music/radio "ask". */
  const onMediaAsk = async (r: MediaAnswer) => {
    try {
      if (r.play && gateway) {
        const q = await gateway.mediaQueue();
        const at = q.items.findIndex((h) => h.target === r.play!.target);
        if (at >= 0) media.playQueue(q.items, at, 'shared');
        else media.playAdding(r.play);
      } else if (r.actions?.length) {
        media.refresh();
      }
      if (r.station && gateway) media.playSingle(await gateway.mediaPlay('radio', r.station));
    } catch (e: any) {
      gateway?.log(`media ask follow-up failed: ${e?.message || e}`);
    }
  };
  const [showModes, setShowModes] = useState(false);
  const [pendingFiles, setPendingFiles] = useState<PendingFile[]>([]);
  const [attachMenuOpen, setAttachMenuOpen] = useState(false);
  const [orbState, setOrbState] = useState<'idle' | 'thinking' | 'speaking' | 'listening'>('idle');
  const [isRecording, setIsRecording] = useState(false);
  const [isTranscribing, setIsTranscribing] = useState(false);
  const [micNotice, setMicNotice] = useState('');
  // Chat and recovery messages (a switch-mode failure, a takeover result) are
  // not microphone status: they get their own line and clear themselves.
  const [statusNotice, setStatusNotice] = useState('');
  const recorder = useAudioRecorder(RecordingPresets.HIGH_QUALITY);
  const recordTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const stopInFlightRef = useRef(false);

  // A chat/recovery notice is a passing status line: drop it after a few seconds
  // so it never lingers the way a microphone-permission hint may.
  useEffect(() => {
    if (!statusNotice) return;
    const t = setTimeout(() => setStatusNotice(''), 4500);
    return () => clearTimeout(t);
  }, [statusNotice]);

  const webRef = useRef<WebView<object>>(null);
  const scrollViewRef = useRef<ScrollViewInstance>(null);
  const isThinkingRef = useRef(false);
  useEffect(() => { isThinkingRef.current = isThinking; }, [isThinking]);
  useEffect(() => { followTailRef.current = followTail; }, [followTail]);
  // The newest client, so a turn that outlived a reconnect reads the live
  // snapshot through the socket that is actually open.
  const gatewayRef = useRef<GatewayClient | null>(null);
  useEffect(() => { gatewayRef.current = gateway; }, [gateway]);

  const updateOrbState = (newState: 'idle' | 'thinking' | 'speaking' | 'listening') => {
    console.log('[trace] updateOrbState ->', newState);
    setOrbState(newState);
    webRef.current?.injectJavaScript(`
      if (window.remoteState) window.remoteState('${newState}');
      var h = document.getElementById('freeda-hud');
      if (h) h.setAttribute('data-state', '${newState}');
      true;
    `);
  };

  // Auto-scroll: follow the tail while the reader stays at the bottom, stop the
  // moment they scroll up, and jump back on request.
  const scrollToLatest = (animated = true) => {
    scrollViewRef.current?.scrollToEnd({ animated });
  };
  const onChatScroll = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const { contentOffset, contentSize, layoutMeasurement } = e.nativeEvent;
    const distance = contentSize.height - (contentOffset.y + layoutMeasurement.height);
    const atBottom = distance < 56;
    setFollowTail((prev) => (prev === atBottom ? prev : atBottom));
  };
  const onChatContentChange = () => {
    // Content grew or shrank (a live answer, an HTML bubble settling). Only
    // chase it when following, so finishing a turn never drags the reader up.
    if (followTailRef.current) scrollToLatest(true);
  };
  const jumpToLatest = async () => {
    setFollowTail(true);
    followTailRef.current = true;
    scrollToLatest(true);
    try {
      const target = gatewayRef.current;
      if (target) mergeLatestHistoryPage(await target.historyPage(
        modes?.mode, 0, historyPageState.session));
    } catch (error: any) {
      setStatusNotice(`Could not refresh chat history: ${error?.message || error}`);
    }
    await refreshLiveTurn();
    setTimeout(() => scrollToLatest(true), 80);
  };

  const refreshLiveTurn = async (
    target: GatewayClient | null = gatewayRef.current,
    session?: string,
  ): Promise<string | void> => {
    if (!target) return 'Connect to Freeda before refreshing turn status.';
    setRefreshingLive(true);
    try {
      let snapshot = await target.liveTurn(session);
      if (snapshot.id && snapshot.status === 'error' && snapshot.recovery) {
        try {
          const checked = await target.turnRecoveryAction(snapshot.id, 'check_status', session);
          if (checked.turn) snapshot = checked.turn;
        } catch { /* keep the readable snapshot if recovery status is unavailable */ }
      }
      const live = snapshot.id && (snapshot.status === 'active'
        || snapshot.status === 'error' || snapshot.status === 'stopped');
      setLiveRecovery(live ? snapshot : null);
      setLocalTurn((prev) => prev && (snapshot.id === prev.id
        || (!!snapshot.prompt && stripAttachments(snapshot.prompt).trim() === stripAttachments(prev.prompt || '').trim()))
        ? { ...prev, ...snapshot, id: snapshot.id || prev.id,
            blocks: prev.blocks?.length ? prev.blocks : snapshot.blocks }
        : prev);
      setLiveElsewhere(elsewhereLive(snapshot));
      if (snapshot.status === 'active') {
        setIsThinking(true);
        setActivity(liveProgressLabel(snapshot));
        updateOrbState('thinking');
      } else {
        setIsThinking(false);
        setActivity(snapshot.status === 'error' ? snapshot.error || 'Turn failed' : '');
        updateOrbState('idle');
      }
      if (!snapshot.id) return 'No live turn is recorded for this chat right now.';
    } catch (e: any) {
      // A turn that outlived a reconnect tries to read through the socket it
      // was started on. The fresh socket adopts the turn on its own, so this
      // is not something the reader should see as a failure.
      const reason = String(e?.message || e);
      if (!/not connected|connection (lost|closed)|timed out/i.test(reason)) {
        setStatusNotice(`Could not refresh live turn: ${reason}`);
      }
      return `Could not refresh status: ${reason}`;
    } finally {
      setRefreshingLive(false);
    }
  };

  /** Continue this turn here, so this phone shows it and receives approvals. */
  const workFromHere = async () => {
    if (!gateway || !liveRecovery?.id || takingOver) return;
    setTakingOver(true);
    try {
      const result = await gateway.liveTurnClaim(liveRecovery.id);
      if (result.turn?.id) setLiveRecovery(result.turn);
      setStatusNotice(result.claimed
        ? 'Working from here: approvals for this turn now come to this phone.'
        : 'That turn already finished.');
    } catch (e: any) {
      setStatusNotice(`Could not work from here: ${e?.message || e}`);
    } finally {
      setTakingOver(false);
    }
  };

  useEffect(() => {
    console.log('[trace] Connecting to gateway...');
    let alive = true;
    let retryScheduled = false;
    if (!GATEWAY_TOKEN) {
      console.log('[trace] No gateway token configured; not connecting.');
      return () => { alive = false; };
    }
    const c = new GatewayClient({ url: GATEWAY_URL, token: GATEWAY_TOKEN });
    const offPush = c.onPush((ev) => {
      if (!alive) return;
      if (ev.type === 'approval') {
        setApprovals((prev) => (prev.some((a) => a.id === ev.approval.id) ? prev : [...prev, ev.approval]));
      } else if (ev.type === 'bridge_restarting') {
        console.log('[trace] bridge restarting:', ev.reason, ev.pid);
        setStatus('connecting');
        setErrMsg('Freeda is restarting…');
        // The bridge keeps its PID through execv; give it a moment, then
        // rebuild the client so the new process gets a fresh session.
        setTimeout(() => { if (alive) setReconnectTick((n) => n + 1); }, 3000);
      } else if (ev.type === 'offline') {
        // The socket died without a restart event (bridge killed, Wi-Fi
        // changed). Without this the app kept showing "Connected" while every
        // media/chat call failed with "not connected".
        console.log('[trace] gateway offline:', ev.reason || 'socket closed');
        setStatus('connecting');
        setErrMsg('Reconnecting...');
        if (!retryScheduled) {
          retryScheduled = true;
          setTimeout(() => { if (alive) setReconnectTick((n) => n + 1); }, 2000);
        }
      } else if (ev.type === 'media') {
        runMediaCommand.current(ev.command);
      } else if (ev.type === 'modes') {
        // Freeda switched her own mode; mirror it in the mode selector.
        setModes(ev.modes);
      } else {
        setApprovals((prev) => prev.filter((a) => a.id !== ev.id));
      }
    });
    c.connect()
      .then(async () => {
        console.log('[trace] Gateway connected successfully');
        if (!alive) return;
        c.useForLogs();
        if (connectFailures.current) phoneLog(`gateway reconnected after ${connectFailures.current} failed attempt(s)`);
        connectFailures.current = 0;
        setGateway(c); setStatus('ready'); setErrMsg(''); setModes(c.modes); setChatState(c.chatState);
        // A new socket settles whatever the old one failed at; its notice is stale.
        setMicNotice('');
        setStatusNotice('');
        // A fresh socket means any turn we were waiting on is settled one way
        // or another; history below is the source of truth.
        setIsThinking(false); setActivity(''); updateOrbState('idle');
        try {
          const page = await c.historyPage(c.modes?.mode);
          if (alive) replaceHistoryPage(page);
        } catch (e: any) {
          console.log('[trace] history failed:', e?.message || e);
        }
        try {
          const snapshot = await c.liveTurn();
          if (alive) setLiveElsewhere(elsewhereLive(snapshot));
          if (alive && snapshot.id) {
            const live = snapshot.status === 'active'
              || snapshot.status === 'error' || snapshot.status === 'stopped';
            setLiveRecovery(live ? snapshot : null);
            if (snapshot.status === 'active') {
              setIsThinking(true);
              setActivity(liveProgressLabel(snapshot));
              updateOrbState('thinking');
            }
          }
        } catch (e: any) {
          console.log('[trace] live turn recovery failed:', e?.message || e);
        }
      })
      .catch((e) => {
        const reason = String(e?.message || e);
        console.log('[trace] Gateway connection error:', reason);
        phoneLog(`gateway connect failed: ${reason}`);
        if (!alive) return;
        // Keep trying: a phone waking up or rejoining Wi-Fi often fails the
        // first attempt, and one failure used to leave the app offline for good.
        const failures = ++connectFailures.current;
        setStatus(failures >= 3 ? 'error' : 'connecting');
        setErrMsg(failures >= 3 ? `${reason} · retrying` : 'Reconnecting…');
        const delay = Math.min(15_000, 1000 * 2 ** Math.min(failures, 4));
        setTimeout(() => { if (alive) setReconnectTick((n) => n + 1); }, delay);
      });
    return () => { alive = false; offPush(); c.disconnect(); };
  }, [reconnectTick]);

  // iOS freezes sockets in the background, so a turn can finish while the app
  // is away and its reply never arrives. On resume, reconcile both the live
  // bridge snapshot and the same latest history page shown by the workspace.
  useEffect(() => {
    const sub = AppState.addEventListener('change', async (next) => {
      if (next !== 'active' || !gateway) return;
      if (!(await gateway.ping())) {
        setReconnectTick((n) => n + 1);
        return;
      }
      try {
        const live = await gateway.liveTurn(historyPageState.session || undefined);
        setLiveElsewhere(elsewhereLive(live));
        mergeLatestHistoryPageRef.current(await gateway.historyPage(modes?.mode, 0, historyPageState.session));
        if (live.id && live.status === 'active') {
          setLiveRecovery(live);
          setIsThinking(true);
          setActivity(liveProgressLabel(live));
          updateOrbState('thinking');
          return;
        }
        setLiveRecovery(live.id && (live.status === 'error' || live.status === 'stopped') ? live : null);
        setIsThinking(false); setActivity(''); updateOrbState('idle');
      } catch {
        setReconnectTick((n) => n + 1);
      }
    });
    return () => sub.remove();
  }, [gateway, modes?.mode, historyPageState.session]);

  const bridgeLiveKey = useRef('');
  useEffect(() => {
    if (!gateway || !modes?.mode) return;
    let fetching = false;
    let alive = true;
    const sync = async () => {
      if (fetching) return;
      fetching = true;
      try {
        const snapshot = await gateway.liveTurn(historyPageState.session || undefined);
        if (!alive) return;
        setLiveElsewhere(elsewhereLive(snapshot));
        const key = snapshot.id ? `${snapshot.id}:${snapshot.seq || 0}:${snapshot.status}` : 'idle';
        const changedTurn = !!snapshot.id && bridgeLiveKey.current.split(':')[0] !== snapshot.id;
        const terminal = snapshot.status === 'complete' || snapshot.status === 'error' || snapshot.status === 'stopped';
        if (snapshot.id && snapshot.status === 'active') {
          bridgeLiveKey.current = key;
          setLiveRecovery(snapshot);
          setIsThinking(true);
          setActivity(liveProgressLabel(snapshot));
          updateOrbState('thinking');
          setLocalTurn((current) => {
            const currentPrompt = stripAttachments(current?.prompt || '').replace(/\s+/g, ' ').trim().toLowerCase();
            const savedPrompt = stripAttachments(snapshot.prompt || '').replace(/\s+/g, ' ').trim().toLowerCase();
            if (!current || (current.id !== snapshot.id && (!savedPrompt || currentPrompt !== savedPrompt))) return current;
            return { ...current, ...snapshot, status: 'active', error: undefined,
              blocks: snapshot.blocks?.length ? snapshot.blocks : current.blocks };
          });
          if (changedTurn) {
            try { mergeLatestHistoryPageRef.current(await gateway.historyPage(modes.mode, 0, historyPageState.session)); } catch {}
          }
          if ((snapshot.owner || snapshot.source) === 'phone') {
            try {
              const cards = await gateway.approvalsPending();
              if (cards.length) setApprovals((prev) => {
                const known = new Set(prev.map((a) => a.id));
                const fresh = cards.filter((item) => !known.has(item.id));
                return fresh.length ? [...prev, ...fresh] : prev;
              });
            } catch {}
          }
        } else if (snapshot.id && terminal) {
          const wasActive = bridgeLiveKey.current !== '' && bridgeLiveKey.current !== 'idle'
            && bridgeLiveKey.current.split(':')[0] === snapshot.id;
          bridgeLiveKey.current = key;
          setIsThinking(false);
          setActivity(snapshot.status === 'error' ? snapshot.error || 'Turn failed' : '');
          updateOrbState('idle');
          setLiveRecovery(snapshot.status === 'error' || snapshot.status === 'stopped' ? snapshot : null);
          if (snapshot.status === 'complete') reconcileTerminalTurn(snapshot);
          else setLocalTurn((current) => {
            const currentPrompt = stripAttachments(current?.prompt || '').replace(/\s+/g, ' ').trim().toLowerCase();
            const savedPrompt = stripAttachments(snapshot.prompt || '').replace(/\s+/g, ' ').trim().toLowerCase();
            if (!current || (current.id !== snapshot.id && (!savedPrompt || currentPrompt !== savedPrompt))) return current;
            return { ...current, ...snapshot, status: snapshot.status,
              blocks: snapshot.blocks?.length ? snapshot.blocks : current.blocks };
          });
          if (wasActive || changedTurn || snapshot.status !== 'complete') {
            try { mergeLatestHistoryPageRef.current(await gateway.historyPage(modes.mode, 0, historyPageState.session)); } catch {}
          }
        } else {
          bridgeLiveKey.current = 'idle';
          if (!isThinkingRef.current) setLiveRecovery(null);
        }
      } catch { /* keep the last bridge state; the socket reconnect path handles outages */ }
      finally { fetching = false; }
    };
    void sync();
    const timer = setInterval(() => { void sync(); }, 1500);
    return () => { alive = false; clearInterval(timer); };
  }, [gateway, modes?.mode, chatState?.active, historyPageState.session]);

  const switchMode = async (mode: ModeId) => {
    if (!gateway || isThinking || modes?.mode === mode) return;
    try {
      const info = await gateway.setMode(mode);
      setModes(info);
      replaceHistoryPage(await gateway.historyPage(mode));
    } catch (e: any) {
      setStatusNotice(`Could not switch mode: ${e?.message || e}`);
    }
  };

  const applyView = (view: ChatView) => {
    setModes(view.modes);
    setChatState({ following: view.following, active: view.active });
    replaceHistoryPage(view);
    setActivity('');
  };

  const enterChat = (view: ChatView | null) => {
    if (view) applyView(view);
    setLaunched(true);
  };

  const goHome = () => {
    setDrawerOpen(false);
    setAttachMenuOpen(false);
    setLaunched(false);
  };

  const startNewChat = async () => {
    if (!gateway) return;
    try {
      applyView(await gateway.newChat());
    } catch (e: any) {
      setStatusNotice(`Could not start a new chat: ${e?.message || e}`);
    }
  };

  const answerApproval = async (approval: Approval, approved: boolean, option = '', answers: Record<string, unknown> = {}) => {
    if (!gateway) throw new Error('Freeda is disconnected. Reconnect before answering.');
    await gateway.resolveApproval(approval.id, approved, option, answers);
    setApprovals((prev) => prev.filter((a) => a.id !== approval.id));
  };

  const addFiles = (files: PendingFile[]) => {
    if (!files.length) return;
    setPendingFiles((prev) => {
      const next = [...prev, ...files];
      if (next.length > MAX_FILES) setMicNotice(`Only ${MAX_FILES} files can go with one message.`);
      return next.slice(0, MAX_FILES);
    });
  };

  const fromImages = async (result: ImagePicker.ImagePickerResult): Promise<PendingFile[]> => {
    if (result.canceled) return [];
    const files: PendingFile[] = [];
    for (const [i, a] of result.assets.entries()) {
      // The picker can omit base64 for large images; read the file itself then.
      const data = a.base64 || await new File(a.uri).base64();
      if (!data) { setMicNotice('Could not read that photo.'); continue; }
      const base = (a.fileName || `photo-${Date.now()}-${i}`).replace(/\.[^.]+$/, '');
      const isPng = !a.base64 && /\.png$/i.test(a.uri);
      files.push({
        name: `${base}.${isPng ? 'png' : 'jpg'}`, mime: isPng ? 'image/png' : 'image/jpeg',
        data, uri: a.uri, key: `${a.uri}-${i}`,
      });
    }
    return files;
  };

  const pickPhotos = async () => {
    setAttachMenuOpen(false);
    try {
      addFiles(await fromImages(await ImagePicker.launchImageLibraryAsync({
        mediaTypes: ['images'], allowsMultipleSelection: true, selectionLimit: MAX_FILES,
        base64: true, quality: 0.8,
      })));
    } catch (e: any) {
      setMicNotice('Could not open your photos: ' + (e?.message || e));
    }
  };

  const takePhoto = async () => {
    setAttachMenuOpen(false);
    try {
      const perm = await ImagePicker.requestCameraPermissionsAsync();
      if (!perm.granted) { setMicNotice('Camera access is off for Freeda.'); return; }
      addFiles(await fromImages(await ImagePicker.launchCameraAsync({ base64: true, quality: 0.8 })));
    } catch (e: any) {
      setMicNotice('Could not open the camera: ' + (e?.message || e));
    }
  };

  const pickDocuments = async () => {
    setAttachMenuOpen(false);
    try {
      const result = await DocumentPicker.getDocumentAsync({ multiple: true, copyToCacheDirectory: true });
      if (result.canceled) return;
      const files: PendingFile[] = [];
      for (const [i, a] of result.assets.entries()) {
        if ((a.size ?? 0) > MAX_FILE_BYTES) { setMicNotice(`${a.name} is larger than 25 MB.`); continue; }
        files.push({
          name: a.name, mime: a.mimeType || 'application/octet-stream',
          data: await new File(a.uri).base64(), uri: a.uri, key: `${a.uri}-${i}`,
        });
      }
      addFiles(files);
    } catch (e: any) {
      setMicNotice('Could not attach that file: ' + (e?.message || e));
    }
  };

  const handleSend = async (text: string) => {
    console.log('[trace] handleSend called with text:', JSON.stringify(text));
    const files = pendingFiles;
    console.log('[trace] attachments:', files.length);
    if ((!text.trim() && !files.length) || !gateway) {
      console.log('[trace] handleSend aborted. empty text or no gateway.');
      return;
    }

    setInputText('');
    setPendingFiles([]);
    setAttachMenuOpen(false);
    setMicNotice('');
    const chips = files.map(({ name, mime, uri }) => ({ name, mime, uri }));
    setMessages(prev => [...prev, { role: 'user', text, files: chips }]);
    setLiveRecovery(null);
    setIsThinking(true);
    setActivity('');
    updateOrbState('thinking');

    let currentAssistantText = '';
    let terminalError = '';
    let transportInterrupted = false;
    let eventCount = 0;
    // The in-flight turn's fold: it collects the reasoning and the tool/notice
    // events so the phone shows the same Progress line a refreshed turn does.
    localReasoningRef.current = '';
    localStreamRef.current = '';
    localBlocksRef.current = [];
    setLocalMeta({ mode: modes?.mode });
    setLocalFinishedAt(null);
    setLocalTurn({ id: 'local', source: 'phone', origin: 'phone', owner: 'phone',
                   mode: modes?.mode, prompt: text, status: 'active',
                   started_at: Date.now() / 1000,
                   events: [], reasoning: '', blocks: [] });
    console.log('[trace] chat started');

    // The reply bubble is created on demand: nothing empty is shown while the
    // turn is thinking, only once the answer actually starts arriving.
    const writeAssistant = (next: string, isHtml = false) => {
      if (!next) return;
      setMessages(prev => {
        const last = prev[prev.length - 1];
        const row: ChatMessage = { role: 'assistant', text: next, isHtml };
        if (last && last.role === 'assistant') {
          const out = [...prev];
          out[out.length - 1] = row;
          return out;
        }
        return [...prev, row];
      });
    };
    const addEvent = (type: string, data: Record<string, any>) => {
      setLocalTurn(prev => (prev ? { ...prev, events: [...prev.events, { type, data, at: Date.now() }] } : prev));
    };
    // The live fold's body. `mergeBlock` rewrites the trailing reasoning/text
    // block in place (a cumulative part replaces, a delta appends); `pushBlock`
    // starts a new one; `setBlocks` mirrors them onto the turn.
    const setBlocks = (blocks: TurnBlock[]) => {
      localBlocksRef.current = blocks;
      setLocalTurn(prev => (prev ? { ...prev, blocks: [...blocks] } : prev));
    };
    const pushBlock = (block: TurnBlock) => setBlocks([...localBlocksRef.current, block]);
    const mergeBlock = (kind: 'reasoning' | 'text', text: string) => {
      const blocks = [...localBlocksRef.current];
      const last = blocks[blocks.length - 1];
      if (last && last.kind === kind) blocks[blocks.length - 1] = { ...last, text };
      else blocks.push({ kind, text });
      setBlocks(blocks);
    };
    const step = () => {
      // A step (tool/thought/notice) pauses the narration but must not clear it:
      // the last narration stays in the fold tail until the next text part
      // replaces it. The text branch resets its own merge base when a new part
      // starts, so the displayed `stream` is left untouched here.
      localReasoningRef.current = '';
    };

    try {
      await gateway.chat(text, modes?.mode, (ev) => {
        eventCount++;
        // Prompt details can contain private system and user context; never put
        // their contents in the device log.
        console.log(`[trace] chat event #${eventCount}:`, ev.type,
          ev.type === 'prompt_details' ? '[content hidden]' : JSON.stringify(ev).slice(0, 150));
        if (ev.type === 'text') {
          // Narration rewrites the fold line in place: a cumulative OpenCode
          // part replaces what we hold, a delta appends, a repeat is ignored.
          // The answer bubble only appears with the final reply below, so a
          // "Picking up the investigation…" line is never mistaken for the
          // response.
          const tail = localBlocksRef.current[localBlocksRef.current.length - 1];
          const base = tail && tail.kind === 'text' ? localStreamRef.current : '';
          const stream = mergeLiveText(base, ev.text);
          localStreamRef.current = stream;
          mergeBlock('text', stream);
          setLocalTurn(prev => (prev ? { ...prev, stream } : prev));
          setActivity(stream.slice(-120));
        } else if (ev.type === 'reasoning') {
          // The chain of thought rewrites in place too; the full block still
          // lives inside the expand.
          const reasoning = mergeLiveText(localReasoningRef.current, ev.text);
          localReasoningRef.current = reasoning;
          mergeBlock('reasoning', reasoning);
          setLocalTurn(prev => (prev ? { ...prev, reasoning } : prev));
          // The rotating line keeps rolling too, showing the newest reasoning.
          setActivity(reasoning.slice(-120));
        } else if (ev.type === 'status') {
          // The bridge sends one explicit status per phase change, so this
          // line names the step (tool, reasoning, responding, notice) without
          // waiting for the next chunk to infer it.
          const label = String(ev.label || '').trim();
          setActivity(label || ev.phase || '');
          setLocalTurn(prev => (prev ? {
            ...prev,
            phase: ev.phase,
            activity: { phase: ev.phase, label: ev.label, tool: ev.tool },
          } : prev));
        } else if (ev.type === 'state') {
          updateOrbState(ev.name);
        } else if (ev.type === 'route') {
          step();
          pushBlock({ kind: 'route', name: ev.label });
          addEvent('route', { label: ev.label });
          setActivity(ev.label);
        } else if (ev.type === 'tool_start') {
          step();
          pushBlock({ kind: 'tool', name: ev.name, args: ev.args });
          addEvent('tool_start', { name: ev.name, args: ev.args });
          setActivity(`Running ${ev.name}…`);
        } else if (ev.type === 'tool_end') {
          step();
          const result = ev.result == null
            ? ''
            : (typeof ev.result === 'string' ? ev.result : JSON.stringify(ev.result));
          const toolBlocks = [...localBlocksRef.current];
          const lastTool = toolBlocks[toolBlocks.length - 1];
          if (lastTool && lastTool.kind === 'tool' && lastTool.name === ev.name) {
            toolBlocks[toolBlocks.length - 1] = { ...lastTool, result: result.slice(0, 240), error: ev.error === true };
            setBlocks(toolBlocks);
          } else {
            pushBlock({ kind: 'tool', name: ev.name, result: result.slice(0, 240), error: ev.error === true });
          }
          addEvent('tool_end', { name: ev.name, result: result.slice(0, 240), error: ev.error === true });
          setActivity(`${ev.name} finished`);
        } else if (ev.type === 'notice') {
          step();
          pushBlock({ kind: 'notice', name: ev.label || 'notice', text: ev.detail });
          addEvent('notice', { label: ev.label, detail: ev.detail, tone: ev.tone });
          setActivity(ev.label || ev.detail || '');
        } else if (ev.type === 'delegation_start' || ev.type === 'delegation_end' || ev.type === 'delegation_wait') {
          const label = String(ev.label || (ev.type === 'delegation_wait'
            ? 'Waiting for delegated reports'
            : ev.type === 'delegation_start' ? 'Delegated work started' : 'Delegated work reported'));
          pushBlock({ kind: 'event', name: label, data: { detail: ev.detail || label, agents: ev.agents } });
          addEvent(ev.type, { label, detail: ev.detail, agents: ev.agents });
          setActivity(label);
        } else if (ev.type === 'brain_switch') {
          step();
          pushBlock({ kind: 'brain_switch', name: ev.label || 'switch' });
          addEvent('brain_switch', { label: ev.label, provider: ev.provider, model: ev.model });
          setActivity(`Switched to ${ev.label || `${ev.provider}/${ev.model}`}`);
        } else if (ev.type === 'error') {
          terminalError = String(ev.error || 'Freeda could not finish this turn.');
          setLocalTurn(prev => prev ? { ...prev, error: terminalError } : prev);
        } else if (ev.type === 'prompt_details') {
          const { type: _type, ...details } = ev;
          setLocalTurn(prev => (prev ? { ...prev, prompt_details: details } : prev));
        } else if (ev.type === 'meta') {
          setLocalMeta({ mode: ev.mode, model: ev.model, provider: ev.provider, route: ev.route });
        } else if (ev.type === 'reply') {
          // The reply's own text block is the answer the bubble already shows;
          // drop it from the fold only when it matches. A trailing narration
          // part must stay (narration-retention plan, decision 0136).
          const replyBlocks = [...localBlocksRef.current];
          const answer = String(ev.text || '').trim();
          for (let i = replyBlocks.length - 1; i >= 0; i--) {
            if (replyBlocks[i].kind === 'text') {
              const text = String(replyBlocks[i].text || '').trim();
              if (!answer || text === answer) replyBlocks.splice(i, 1);
              break;
            }
          }
          setBlocks(replyBlocks);
          currentAssistantText = ev.text;
          writeAssistant(currentAssistantText, ev.isHtml === true);
        }
      }, files.map(({ name, mime, data }) => ({ name, mime, data })));
      console.log('[trace] chat finished. reply len:', currentAssistantText.length, 'events:', eventCount);
    } catch (err: any) {
      console.log('[trace] chat error:', err);
      const message = String(err?.message || err || 'Freeda could not finish this turn.');
      if (/connection closed|connection lost|socket closed|not connected/i.test(message)) {
        // The bridge may have completed and saved the reply before this socket
        // failure. Keep the turn pending until its durable status is checked.
        transportInterrupted = true;
        terminalError = '';
        setActivity('Reconnecting to check the saved turn…');
        setLocalTurn(prev => prev ? { ...prev, status: 'active', error: undefined,
          phase: 'reconnecting', activity: { phase: 'reconnecting', label: 'Checking saved turn' } } : prev);
        setReconnectTick((n) => n + 1);
      } else {
        terminalError = terminalError || message;
        setLocalTurn(prev => prev ? { ...prev, error: terminalError } : prev);
      }
    } finally {
      console.log('[trace] chat cleanup: setting idle');
      setIsThinking(transportInterrupted);
      setActivity(transportInterrupted ? 'Reconnecting to check the saved turn…' : '');
      updateOrbState(transportInterrupted ? 'thinking' : 'idle');
      setLocalFinishedAt(transportInterrupted ? null : Date.now());
      // The turn is done: freeze the fold from "Progress" to "Done".
      setLocalTurn((prev) => (prev ? {
        ...prev, status: terminalError ? 'error' : transportInterrupted ? 'active' : 'complete',
        ...(terminalError ? { error: terminalError } : {}),
        ...(transportInterrupted ? {} : { finished_at: Date.now() / 1000 }),
      } : prev));
      void refreshLiveTurn();
      const finishedMode = modes?.mode;
      if (gateway) void gateway.historyPage(finishedMode, 0, historyPageState.session).then((page) => {
        if (page.messages.some((row) => row.role === 'assistant' && row.text.trim())) mergeLatestHistoryPage(page);
      }).catch(() => {});
    }
  };

  const handleRecoveryAction = async (turnId: string, action: string, session?: string): Promise<string> => {
    const target = gatewayRef.current;
    if (!target) throw new Error('Connect to Freeda before recovering this turn.');
    const result = await target.turnRecoveryAction(
      turnId, action, session || historyPageState.session || undefined);
    if (!result.ok) throw new Error(result.message || 'That recovery action could not be completed.');
    if (result.turn) {
      const updatedTurn = result.turn;
      setLiveRecovery(updatedTurn.status === 'error' || updatedTurn.status === 'stopped' ? updatedTurn : null);
      setLocalTurn((current) => current?.id === updatedTurn.id ? { ...current, ...updatedTurn, status: updatedTurn.status } : current);
      setMessages((current) => current.map((message) => {
        const savedTurn = message.turn;
        if (!savedTurn || savedTurn.id !== updatedTurn.id) return message;
        return { ...message, turn: { ...savedTurn, ...updatedTurn,
          status: updatedTurn.status === 'idle' ? savedTurn.status : updatedTurn.status } };
      }));
    }
    if (result.started && result.prompt) {
      void handleSend(result.prompt);
      return result.message || 'Recovery started.';
    }
    return result.message || 'Turn status updated.';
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
      await configureAudioMode();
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

      await configureAudioMode({ recording: true });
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
      try { await configureAudioMode(); } catch {}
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

  // Chase the tail as messages stream, but only while following, so finishing
  // a turn (and the HTML bubble settling) never drags the reader upward.
  useEffect(() => {
    if (followTailRef.current) scrollViewRef.current?.scrollToEnd({ animated: true });
  }, [messages]);
  // Entering a chat lands on the newest turn rather than the top.
  useEffect(() => {
    const t = setTimeout(() => { setFollowTail(true); scrollViewRef.current?.scrollToEnd({ animated: false }); }, 60);
    return () => clearTimeout(t);
  }, [historyTick]);

  const lastUserMessage = [...messages].reverse().find((m) => m.role === 'user');
  const lastMessage = messages[messages.length - 1];
  // A recovered turn renders as ordinary bubbles, but only when it is not
  // already on screen: the phone's own turn folds in under its prompt, and a
  // finished turn the loaded transcript already carries must not render twice.
  const historyHasLive = !!liveRecovery && !!lastMessage?.turn
    && stripAttachments(String(lastUserMessage?.text || '')).trim()
      === stripAttachments(String(liveRecovery.prompt || '')).trim();
  const adopted = liveRecovery && liveRecovery.status !== 'complete'
    && !localTurn && !historyHasLive ? liveRecovery : null;
  // A recovered prompt can still carry the model-only attachment block; the
  // phone shows the owner's words (and thumbnails), never the raw XML.
  const adoptedPrompt = stripAttachments(String(adopted?.prompt || ''));
  // A recovered reply can arrive with blank lines still attached; they would
  // only pad the scroll, so trim them the same as a locally streamed answer.
  const adoptedText = String(adopted?.reply || adopted?.text || '').replace(/\s+$/, '');
  const promptShown = !!adoptedPrompt && !!lastUserMessage && lastUserMessage.text.trim() === adoptedPrompt;
  const responseShown = !!adoptedText && !!lastMessage && lastMessage.role === 'assistant'
    && lastMessage.text.trim() === adoptedText.trim();
  // The phone's own turn folds in right under its prompt, so the reply bubble
  // (and anything the turn streams) always sits below the Progress line.
  const foldIndex = localTurn
    ? messages.reduce((found, m, i) => (m.role === 'user' && m.text === localTurn.prompt ? i : found), -1)
    : -1;
  // The "Jump to latest" pill: shows only while the reader has scrolled up,
  // and glows whenever a turn is actually live (below).
  const showJump = !followTail;
  // The pill's ring pulses only while a turn is actually live, not merely
  // because the reader scrolled up.
  const glowPill = isThinking || liveRecovery?.status === 'active';

  return (
      <View style={styles.container} ref={rootRef} onLayout={measureHeader}>
        <StatusBar style="light" />
        
        {/* 1. The Background Orb (Layer 0) */}
        <OrbView webRef={webRef} onChangeState={updateOrbState} pose={orbPose} />
  
        {!launched && (
          <LauncherHome
            status={status}
            errMsg={errMsg}
            orbState={orbState}
            onApp={(app) => {
              if (app === 'chat') { enterChat(null); return; }
              setMediaTab(app);
              setMediaOpen(true);
            }}
          />
        )}

        {/* 2. The Native UI Overlay (Layer 1) */}
        {launched && <SafeAreaView style={styles.overlayContainer} onLayout={measureHeader}>
          <KeyboardAvoidingView onLayout={measureHeader}
            style={styles.keyboardView} 
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          >
            <View style={styles.header} ref={headerRef}
              onLayout={measureHeader}>
              <View style={styles.titleRow}>
                <GlassSurface style={styles.iconButton}>
                  <Pressable
                    style={({ pressed }) => [styles.burgerButton, pressed && { opacity: 0.7 }]}
                    hitSlop={6}
                    onPress={() => setDrawerOpen(true)}
                    disabled={!gateway}
                    accessibilityRole="button"
                    accessibilityLabel="Chats and projects"
                  >
                    <View style={styles.burger}>
                      <View style={styles.burgerLine} />
                      <View style={[styles.burgerLine, styles.burgerLineShort]} />
                    </View>
                  </Pressable>
                </GlassSurface>
                <Pressable style={styles.titleBlock} onPress={goHome} accessibilityRole="button" accessibilityLabel="Home">
                  <View style={styles.avatar} ref={avatarRef} pointerEvents="none" onLayout={measureHeader} />
                  <View style={styles.titleText}>
                    <Text style={styles.title} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.8}>Freeda</Text>
                    <Text style={styles.status} numberOfLines={1}>
                      {status === 'ready' ? '● Connected' : status === 'error' ? '● ' + errMsg : '○ Connecting…'}
                    </Text>
                  </View>
                </Pressable>
                <GlassSurface style={styles.actionPill}>
                  <Pressable
                    hitSlop={{ top: 6, bottom: 6 }}
                    style={({ pressed }) => [styles.pillButton, pressed && { opacity: 0.7 }]}
                    onPress={() => setShowModes((v) => !v)}
                    accessibilityRole="button"
                    accessibilityLabel={showModes ? 'Hide modes' : 'Show modes'}
                    accessibilityState={{ expanded: showModes }}
                  >
                    <MaterialCommunityIcons name="tune-variant" size={18} color={showModes ? '#35d6e8' : '#dbeafe'} style={styles.iconGlow} />
                  </Pressable>
                  <Pressable
                    hitSlop={{ top: 6, bottom: 6 }}
                    style={({ pressed }) => [styles.pillButton, pressed && { opacity: 0.7 }, !gateway && { opacity: 0.45 }]}
                    onPress={() => { setMediaTab('music'); setMediaOpen(true); }}
                    disabled={!gateway}
                    accessibilityRole="button"
                    accessibilityLabel="Media"
                  >
                    <MaterialCommunityIcons name="music-note" size={18} color={nowPlaying ? '#35d6e8' : '#dbeafe'} style={styles.iconGlow} />
                  </Pressable>
                  <Pressable
                    hitSlop={{ top: 6, bottom: 6 }}
                    style={({ pressed }) => [styles.pillButton, pressed && { opacity: 0.7 }, !gateway && { opacity: 0.45 }]}
                    onPress={() => { setMediaTab('video'); setMediaOpen(true); }}
                    disabled={!gateway}
                    accessibilityRole="button"
                    accessibilityLabel="Freeda Video"
                  >
                    <MaterialCommunityIcons name="video" size={18} color="#dbeafe" style={styles.iconGlow} />
                  </Pressable>
                  <Pressable
                    hitSlop={{ top: 6, bottom: 6 }}
                    style={({ pressed }) => [styles.pillButton, pressed && { opacity: 0.7 }, !gateway && { opacity: 0.45 }]}
                    onPress={() => void startNewChat()}
                    disabled={!gateway}
                    accessibilityRole="button"
                    accessibilityLabel="New chat"
                  >
                    <MaterialCommunityIcons name="chat-plus-outline" size={18} color="#dbeafe" style={styles.iconGlow} />
                  </Pressable>
                </GlassSurface>
              </View>
              {modes && showModes && (
                <View style={styles.modeBar}>
                  <ScrollView
                    horizontal
                    showsHorizontalScrollIndicator={false}
                    style={styles.modeScroll}
                    contentContainerStyle={styles.modeScrollContent}
                  >
                  {modes.modes.map((m) => {
                    const active = m.id === modes.mode;
                    // Prefer the server label so a newly added mode still
                    // renders on an app build that predates its MODE_NAMES key.
                    const name = MODE_NAMES[m.id] || m.label || m.id;
                    return (
                      <Pressable
                        key={m.id}
                        onPress={() => void switchMode(m.id)}
                        disabled={isThinking}
                        style={[styles.modePill, active && styles.modePillActive, isThinking && !active && { opacity: 0.5 }]}
                        accessibilityRole="button"
                        accessibilityLabel={`${name} mode`}
                      >
                        <Text style={[styles.modeText, active && styles.modeTextActive]}>{name}</Text>
                      </Pressable>
                    );
                  })}
                  </ScrollView>
                  <Pressable
                    onPress={() => setSettingsOpen(true)}
                    disabled={!gateway}
                    style={({ pressed }) => [styles.modeGear, pressed && { opacity: 0.6 }, !gateway && { opacity: 0.45 }]}
                    accessibilityRole="button"
                    accessibilityLabel="Mode settings"
                  >
                    <MaterialCommunityIcons name="cog-outline" size={16} color="#dbeafe" style={styles.iconGlow} />
                  </Pressable>
                </View>
              )}
            </View>
  
            <View style={styles.chatWrap}>
            <ScrollView 
              ref={scrollViewRef}
              style={styles.chatArea}
              contentContainerStyle={{ paddingHorizontal: 8, paddingBottom: 20 }}
              onScroll={onChatScroll}
              scrollEventThrottle={16}
              onContentSizeChange={onChatContentChange}
            >
              {historyPageState.hasMore && (
                <Pressable
                  onPress={() => void loadPreviousMessages()}
                  disabled={historyPageState.loading}
                  accessibilityRole="button"
                  accessibilityLabel="Load earlier messages"
                  style={{ alignSelf: 'center', marginTop: 8, marginBottom: 14, minHeight: 36,
                    paddingHorizontal: 14, paddingVertical: 8, borderRadius: 18,
                    borderWidth: 1, borderColor: 'rgba(77,157,255,.35)',
                    backgroundColor: 'rgba(7,30,76,.55)', flexDirection: 'row',
                    alignItems: 'center', gap: 7, opacity: historyPageState.loading ? .65 : 1 }}
                >
                  {historyPageState.loading && <ActivityIndicator color="#79cfff" size="small" />}
                  <Text style={{ color: '#a9c8f5', fontSize: 12, fontWeight: '600' }}>
                    {historyPageState.loading ? 'Loading earlier messages…' : 'Load earlier messages'}
                  </Text>
                </Pressable>
              )}
              {messages.map((msg, i) => {
                // Trailing blank lines only pad the scroll, and whitespace-only
                // content would still draw a bubble, so trim before measuring.
                // A user turn never shows the model-only attachment block.
                const body = (msg.role === 'user' ? stripAttachments(msg.text) : msg.text)
                  .replace(/\s+$/, '');
                const isHtml = msg.role === 'assistant' && msg.isHtml === true && body.trim().length > 0;
                const hasBody = isHtml || !!body.trim() || (msg.files?.length ?? 0) > 0;
                // The plain text a copy button should put on the clipboard.
                const copyText = isHtml ? (msg.plain || plainFrom(msg.text)) : msg.text;
                const bubble = msg.role === 'user' && hasBody ? (
                  <View
                    style={[styles.bubble, styles.userBubble]}
                  >
                    {body ? <Text style={styles.bubbleText}>{body}</Text> : null}
                    {msg.files && msg.files.length > 0 && <FileChips files={msg.files} />}
                  </View>
                ) : null;
                const responseAt = msg.turn?.response_at || msg.turn?.ts
                  || (msg.role === 'assistant' && i === foldIndex + 1 && localFinishedAt
                    ? localFinishedAt / 1000 : undefined);
                const feedbackId = responseFeedbackId(chatState?.active || 'active', modes?.mode || msg.turn?.mode || 'chat', responseAt, copyText);
                const historyId = msg.historyId || `${msg.role}:${i}:${body.slice(0, 64)}`;
                return (
                  <View key={historyId} collapsable={false} onLayout={(event) => {
                    if (pendingHistoryScrollId.current !== historyId) return;
                    pendingHistoryScrollId.current = '';
                    scrollViewRef.current?.scrollTo({ y: Math.max(0, event.nativeEvent.layout.y - 4), animated: false });
                  }}>
                    {/* Every finished turn keeps its fold at the top, even history. */}
                    {msg.role === 'assistant' && msg.turn && (
                      <>
                        <PromptDisclosure details={msg.turn.prompt_details || messages[i - 1]?.promptDetails} />
                        <TurnProgress turn={historySnapshot(msg.turn, liveRecovery?.id)}
                          onRecoveryAction={msg.turn.id && msg.turn.id === liveRecovery?.id
                            ? (action) => handleRecoveryAction(msg.turn!.id!, action,
                              msg.turn!.session || historyPageState.session)
                            : undefined} />
                      </>
                    )}
                    {/* Freeda's turn keeps one portrait, in the fold above; the
                        reply sits in the same column, without a second one. */}
                    {msg.role === 'assistant'
                      ? hasBody && (
                          <View style={styles.assistantResponse}>
                            {isHtml ? <HtmlBubble html={body} /> : body ? <Text style={styles.assistantResponseText}>{body}</Text> : null}
                            {msg.files && msg.files.length > 0 && <FileChips files={msg.files} />}
                          </View>
                        )
                      : <>
                          {bubble}
                          {!!body.trim() && <PromptActions text={body} onEdit={editPrompt} />}
                        </>}
                    {i === foldIndex && localTurn && !messages[foldIndex + 1]?.turn && (
                      <>
                        <PromptDisclosure details={localTurn.prompt_details || msg.promptDetails} />
                        <TurnProgress turn={localTurn} streaming={isThinking} onRefresh={() => refreshLiveTurn(gatewayRef.current, localTurn.session)} onRecoveryAction={(action) => handleRecoveryAction(localTurn.id || '', action)} />
                      </>
                    )}
                    {/* Model, time and copy under a finished reply. */}
                    {i === foldIndex + 1 && msg.role === 'assistant' && localTurn && !msg.turn && !isThinking && (
                      <TurnMeta model={localMeta.model}
                                ts={localFinishedAt ? localFinishedAt / 1000 : undefined}
                                tps={localMeta.tps} text={copyText} gateway={gateway}
                                feedbackId={feedbackId} session={chatState?.active || ''} mode={modes?.mode}
                                savedRating={feedbackRatings[feedbackId]}
                                onRatingSaved={(id, value) => setFeedbackRatings((current) => ({ ...current, [id]: value }))} />
                    )}
                    {msg.role === 'assistant' && msg.turn && (
                      <TurnMeta model={msg.turn.model}
                                ts={msg.turn.response_at || msg.turn.ts} tps={msg.turn.tps}
                                tpsEstimated={msg.turn.tps_estimated} text={copyText} gateway={gateway}
                                feedbackId={feedbackId} session={chatState?.active || ''} mode={msg.turn.mode || modes?.mode}
                                savedRating={feedbackRatings[feedbackId]}
                                onRatingSaved={(id, value) => setFeedbackRatings((current) => ({ ...current, [id]: value }))} />
                    )}
                  </View>
                );
              })}
              {adopted && (
                <>
                  {!!adoptedPrompt && !promptShown && (
                    <>
                      <View style={[styles.bubble, styles.userBubble]}>
                        <Text style={styles.bubbleText}>{adoptedPrompt}</Text>
                      </View>
                      <PromptActions text={adoptedPrompt} onEdit={editPrompt} />
                    </>
                  )}
                  <PromptDisclosure details={adopted.prompt_details} />
                  <TurnProgress turn={adopted} streaming={isThinking} onRefresh={() => refreshLiveTurn(gatewayRef.current, adopted.session)} onRecoveryAction={(action) => handleRecoveryAction(adopted.id || '', action)} />
                  {/* While the turn is live its narration is already on screen in
                      the fold (the tail when collapsed, the body's Response block
                      when open), replaced in place as it streams. Rendering a
                      reply bubble too would duplicate it, so the bubble waits
                      for the turn to stop; the completed answer then arrives as
                      history. A stopped/errored turn is no longer streaming its
                      fold tail, so its partial text stands in as the bubble. */}
                  {!!adoptedText && !responseShown && adopted.status !== 'active' && (
                    <>
                      <View style={styles.assistantResponse}><Text style={styles.assistantResponseText}>{adoptedText}</Text></View>
                      <TurnMeta text={adoptedText} model={localMeta.model} ts={adopted.finished_at}
                        tps={localMeta.tps} gateway={gateway}
                        feedbackId={responseFeedbackId(chatState?.active || 'active', modes?.mode || 'chat', adopted.finished_at, adoptedText)}
                        session={chatState?.active || ''} mode={modes?.mode}
                        onRatingSaved={(id, value) => setFeedbackRatings((current) => ({ ...current, [id]: value }))} />
                    </>
                  )}
                </>
              )}
              {isThinking && (
                 <View style={styles.thinkingBox}>
                    <ActivityIndicator color="#8f9be8" size="small" />
                    <Text style={styles.thinkingText} numberOfLines={1}>{activity || 'Freeda is thinking...'}</Text>
                 </View>
              )}
            </ScrollView>
            {/* A turn running on another device: take it over from here. Just an
                icon, pinned bottom-right, and only while a turn is actually
                live elsewhere, so it never sits there when nothing is running. */}
            {liveRecovery?.status === 'active' && (liveRecovery.owner || liveRecovery.source) !== 'phone' && (
              <Pressable
                onPress={() => void workFromHere()}
                disabled={!gateway || takingOver}
                style={[styles.workHere, (!gateway || takingOver) && { opacity: 0.55 }]}
                accessibilityRole="button"
                accessibilityLabel={`Work on this turn from ${liveDeviceShort('phone')}`}
              >
                {takingOver
                  ? <ActivityIndicator color="#cbd5e1" size="small" />
                  : <MaterialCommunityIcons name="laptop" size={18} color="#cbd5e1" />}
              </Pressable>
            )}
            {/* A turn running in another chat: badge it here instead of adopting
                a foreign turn as this phone chat's own. */}
            {liveElsewhere && (
              <View style={styles.liveElsewhere} pointerEvents="none"
                    accessibilityRole="text"
                    accessibilityLabel="Freeda is working in another chat">
                <View style={styles.liveElsewhereDot} />
                <Text style={styles.liveElsewhereText} numberOfLines={1}>Live in another chat</Text>
              </View>
            )}
            {showJump && <JumpPill glow={glowPill} busy={refreshingLive} onPress={() => void jumpToLatest()} />}
            </View>
  
            {(isRecording || isTranscribing || micNotice) && (
              <Text style={[styles.micStatus, isRecording && styles.micStatusActive]}>
                {isRecording
                  ? 'Listening… tap the mic to stop'
                  : isTranscribing
                    ? 'Transcribing…'
                    : micNotice}
              </Text>
            )}
            {statusNotice && (
              <Text style={[styles.micStatus, styles.statusNotice]} numberOfLines={2}>
                {statusNotice}
              </Text>
            )}

            {attachMenuOpen && (
              <View style={styles.attachMenu}>
                {([
                  ['images-outline', 'Photos', pickPhotos],
                  ['camera-outline', 'Camera', takePhoto],
                  ['document-attach-outline', 'Files', pickDocuments],
                ] as const).map(([icon, label, onPress]) => (
                  <Pressable key={label} style={({ pressed }) => [styles.attachItem, pressed && { opacity: 0.7 }]} onPress={onPress}>
                    <Ionicons name={icon} size={18} color="#cbd5e1" />
                    <Text style={styles.attachLabel}>{label}</Text>
                  </Pressable>
                ))}
              </View>
            )}

            {pendingFiles.length > 0 && (
              <FileChips
                files={pendingFiles}
                onRemove={(i) => setPendingFiles((prev) => prev.filter((_, j) => j !== i))}
              />
            )}

            <View style={styles.inputContainer}>
              <Pressable
                style={({ pressed }) => [
                  styles.micButton,
                  attachMenuOpen && styles.micButtonActive,
                  (isThinking || !gateway) && styles.micButtonDisabled,
                  pressed && { opacity: 0.7 },
                ]}
                onPress={() => setAttachMenuOpen((open) => !open)}
                disabled={isThinking || !gateway}
                accessibilityRole="button"
                accessibilityLabel="Attach photos or files"
              >
                <Ionicons name="attach" size={20} color={attachMenuOpen ? '#35d6e8' : '#cbd5e1'} />
              </Pressable>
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
                ref={composerInputRef}
                style={styles.input}
                placeholder="Ask Freeda anything..."
                placeholderTextColor="#6c7194"
                value={inputText}
                onChangeText={setInputText}
                multiline
                onSubmitEditing={() => handleSend(inputText)}
              />
              {isThinking ? (
                <Pressable
                  style={({ pressed }) => [styles.sendButton, pressed && { opacity: 0.7 }]}
                  onPress={() => { gateway?.stop().catch(() => {}); }}
                  accessibilityRole="button"
                  accessibilityLabel="Stop"
                >
                  <Ionicons name="stop" size={16} color="#0f172a" />
                </Pressable>
              ) : (
                <Pressable
                  style={({ pressed }) => [styles.sendButton, pressed && { opacity: 0.7 }]}
                  onPress={() => handleSend(inputText)}
                  disabled={!inputText.trim() && !pendingFiles.length}
                >
                  <Ionicons name="send" size={16} color="#0f172a" />
                </Pressable>
              )}
            </View>
          </KeyboardAvoidingView>
        </SafeAreaView>}
        <SessionDrawer
          gateway={status === 'ready' ? gateway : null}
          visible={drawerOpen}
          chatState={chatState}
          onClose={() => setDrawerOpen(false)}
          onView={applyView}
        />
        <MediaPlayer item={nowPlaying} remote={remote} barTop={barTop} onClose={media.stop}
          gateway={gateway} current={media.current} onAsk={(r) => void onMediaAsk(r)}
          onPlayHit={(h) => void media.playAdding(h)} onPlayHits={(hs, tag, k) => media.playQueue(hs, 0, `${k}:${tag}`)} queue={{
          active: media.hasQueue, loading: media.loading, error: media.error,
          shuffle: media.shuffle, repeat: media.repeat,
          hasNext: media.hasNext, hasPrevious: media.hasPrevious, upNext: media.upNext,
          liked: !!media.current && media.liked.has(media.current.target), onLike: media.toggleLike,
          onNext: media.next, onPrevious: media.previous,
          onJump: (offset) => media.jump(media.position + offset),
          onShuffle: media.toggleShuffle, onRepeat: media.cycleRepeat,
        }} />
        <MediaPanel key={`${mediaTab}:${reconnectTick}`} gateway={gateway} visible={mediaOpen} initialTab={mediaTab} onClose={() => setMediaOpen(false)}
          onPlay={media.playSingle} onPlayQueue={media.playQueue} onPlayMediaQueue={(kind, hs, start, from) => void playMediaQueue(kind, hs, start, from)} onPlayAdding={media.playAdding} shared={media.shared} onOpen={media.refresh}
          playing={media.current?.target ?? null}
          onQueueAdd={media.addToQueue} onQueueRemove={media.removeFromQueue} onQueueClear={media.clearQueue}
          onAsk={(r) => void onMediaAsk(r)} station={nowPlaying?.kind === 'radio' ? nowPlaying.title : ''} />
        <ModeSettings
          gateway={gateway}
          visible={settingsOpen}
          onClose={() => setSettingsOpen(false)}
          onChange={(cfg) => setModes((m) => (m ? { ...m, codeBackend: cfg.backend, folder: cfg.folder } : m))}
        />
        {approvals.length > 0 && (
          <ApprovalCard
            approval={approvals[0]}
            onAnswer={(approved, option, answers) => answerApproval(approvals[0], approved, option, answers)}
          />
        )}
      </View>
    );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: 'transparent' },
  overlayContainer: { flex: 1, backgroundColor: 'transparent' },
  keyboardView: { flex: 1, paddingHorizontal: 16, paddingBottom: 10 },
  header: { paddingTop: 12, paddingBottom: 14, zIndex: 10 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  titleBlock: { flex: 1, flexDirection: 'row', alignItems: 'center', gap: 8 },
  titleText: { flex: 1, minWidth: 0 },
  avatar: {
    width: 36, height: 36, borderRadius: 18, borderWidth: 1, borderColor: 'rgba(96, 165, 250, 0.35)',
    shadowColor: '#60a5fa', shadowOpacity: 0.5, shadowRadius: 8, shadowOffset: { width: 0, height: 0 },
  },
  iconButton: {
    width: 38, height: 38, borderRadius: 19, alignItems: 'center', justifyContent: 'center', overflow: 'hidden',
  },
  burgerButton: { width: 38, height: 38, alignItems: 'center', justifyContent: 'center' },
  burger: { width: 16, gap: 5 },
  burgerLine: {
    height: 2, borderRadius: 1, backgroundColor: '#dbeafe', width: 16,
    shadowColor: '#60a5fa', shadowOpacity: 0.9, shadowRadius: 4, shadowOffset: { width: 0, height: 0 },
  },
  burgerLineShort: { width: 10 },
  actionPill: {
    flexDirection: 'row', alignItems: 'center', height: 38, borderRadius: 19, paddingHorizontal: 3, overflow: 'hidden',
  },
  iconGlow: { textShadowColor: 'rgba(96, 165, 250, 0.8)', textShadowRadius: 6 },
  pillButton: { width: 36, height: 36, borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
  title: { fontSize: 18, fontWeight: '800', color: '#f8fafc', letterSpacing: 0.5, textShadowColor: 'rgba(0,0,0,0.5)', textShadowRadius: 10 },
  status: { fontSize: 11, color: '#8f9be8', marginTop: 1, fontWeight: '600' },
  
  chatWrap: { flex: 1 },
  chatArea: { flex: 1, marginTop: 4, marginBottom: 12 },
  jumpWrap: { position: 'absolute', left: 0, right: 0, bottom: 6, alignItems: 'center' },
  jumpInner: { width: 42, height: 42, borderRadius: 21, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(12, 22, 48, 0.94)', borderWidth: 1, borderColor: 'rgba(106, 150, 255, 0.55)' },
  jumpGlow: { position: 'absolute', top: -3, left: -3, right: -3, bottom: -3, borderRadius: 999, borderWidth: 2, borderColor: '#35d6e8' },
  // The takeover control: an icon-only round button at the bottom-right, shown
  // only while a turn runs on another device.
  workHere: { position: 'absolute', right: 0, bottom: 6, width: 42, height: 42, borderRadius: 21, alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(12, 22, 48, 0.94)', borderWidth: 1, borderColor: 'rgba(106, 150, 255, 0.55)' },
  // A turn running in another chat: a calm pill so the reader knows it is not
  // theirs to see here (and is not adopted).
  liveElsewhere: { position: 'absolute', left: 0, top: 8, flexDirection: 'row', alignItems: 'center', gap: 6, paddingHorizontal: 12, height: 32, borderRadius: 16, backgroundColor: 'rgba(12, 22, 48, 0.94)', borderWidth: 1, borderColor: 'rgba(106, 150, 255, 0.55)' },
  liveElsewhereDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: '#8f9be8' },
  liveElsewhereText: { color: '#cbd5e1', fontSize: 12 },
  bubble: { paddingHorizontal: 15, paddingVertical: 13, borderRadius: 18, marginBottom: 8, maxWidth: '88%' },
  // Workspace-style assistant turn: avatar/name/status, then text-first folds.
  turnRow: { alignSelf: 'stretch', marginHorizontal: 4, marginTop: 18, marginBottom: 4, gap: 5 },
  turnHead: { flexDirection: 'row', alignItems: 'center', gap: 9, marginBottom: 5 },
  turnName: { color: '#f5f8ff', fontSize: 15, fontWeight: '600', letterSpacing: -0.25 },
  turnStatusPill: { flexDirection: 'row', alignItems: 'center', gap: 6, marginLeft: 1, paddingHorizontal: 10, paddingVertical: 4,
    borderRadius: 16, borderWidth: 1, borderColor: 'rgba(156,91,255,.58)', backgroundColor: 'rgba(83,38,155,.36)',
    shadowColor: '#8b5cf6', shadowOpacity: 0.42, shadowRadius: 9, shadowOffset: { width: 0, height: 0 } },
  turnStatusText: { color: '#e4d6ff', fontSize: 11.5, fontWeight: '600' },
  turnDone: { color: '#8db7ff', fontSize: 12, fontWeight: '500', marginLeft: 1 },
  foldAvatarFrame: { width: 38, height: 38, borderRadius: 14, alignItems: 'center', justifyContent: 'center',
    backgroundColor: 'rgba(5, 18, 44, 0.94)', borderWidth: 1, borderColor: 'rgba(85, 183, 255, 0.82)',
    shadowColor: '#218dff', shadowOpacity: 0.58, shadowRadius: 11, shadowOffset: { width: 0, height: 0 },
    elevation: 5 },
  foldAvatar: { width: 30, height: 30, borderRadius: 11 },
  turnErrorDisclosure: { alignSelf: 'stretch', marginTop: 7, marginBottom: 2, borderLeftWidth: 2,
    borderLeftColor: 'rgba(251,146,158,.72)', backgroundColor: 'rgba(49,20,38,.18)' },
  turnErrorToggle: { minHeight: 33, flexDirection: 'row', alignItems: 'center', gap: 7, paddingHorizontal: 7, paddingVertical: 5 },
  turnErrorTitle: { color: '#f0b1bb', fontSize: 12, fontWeight: '600', flexShrink: 1 },
  turnErrorText: { color: '#e2c0c9', fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace', fontSize: 11,
    lineHeight: 16, paddingLeft: 30, paddingRight: 8, paddingBottom: 9, flexShrink: 1 },
  promptDisclosure: { alignSelf: 'stretch', marginLeft: 0, marginTop: 2, marginBottom: 4, minWidth: 0 },
  promptDisclosureToggle: { minHeight: 32, flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 4, paddingHorizontal: 2 },
  promptDisclosureTitle: { color: '#a9c8f5', fontSize: 13, fontWeight: '500', flexShrink: 1 },
  promptDisclosureBody: { paddingLeft: 24, paddingRight: 4, paddingBottom: 8 },
  promptDisclosureSection: { color: '#8fc4ff', fontSize: 13, fontWeight: '600', marginTop: 7, marginBottom: 3 },
  promptDisclosureNote: { color: '#93a9ce', fontSize: 12.5, lineHeight: 18, marginBottom: 3 },
  promptDisclosureText: { color: '#c2d2ec', fontSize: 12.5, lineHeight: 19, flexShrink: 1 },
  activitySection: { alignSelf: 'stretch' },
  sectionToggle: { minHeight: 34, flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 4, paddingRight: 3 },
  blueGlow: { textShadowColor: 'rgba(65,190,255,.7)', textShadowRadius: 8 },
  sectionTitle: { color: '#e5efff', fontSize: 14, fontWeight: '500', letterSpacing: -0.1 },
  sectionCount: { color: '#829dcc', fontSize: 12, fontVariant: ['tabular-nums'] },
  sectionChevron: { marginLeft: 1 },
  timelineList: { marginLeft: 9, paddingLeft: 12, borderLeftWidth: 2, borderLeftColor: 'rgba(47,190,255,.75)', gap: 1,
    shadowColor: '#2abfff', shadowOpacity: 0.28, shadowRadius: 5, shadowOffset: { width: 0, height: 0 } },
  toolSectionIcon: { width: 16, height: 16, borderRadius: 8, alignItems: 'center', justifyContent: 'center',
    borderWidth: 1, borderColor: 'rgba(46,214,162,.75)', backgroundColor: 'rgba(46,214,162,.12)' },
  toolList: { marginLeft: 24, paddingLeft: 10, borderLeftWidth: 1, borderLeftColor: 'rgba(106,150,255,.22)', gap: 5 },
  toolCall: { paddingVertical: 3 },
  toolCallRow: { minHeight: 27, flexDirection: 'row', alignItems: 'center', gap: 7 },
  toolCallName: { width: 88, color: '#aee5ff', fontSize: 12, fontWeight: '600', fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace' },
  toolCallSummary: { flex: 1, minWidth: 0, color: '#9cb4df', fontSize: 11.5 },
  toolCallState: { color: '#34d399', fontSize: 11, fontWeight: '500' },
  toolCallRunning: { color: '#67d5ff' },
  toolCallError: { color: '#fca5a5' },
  toolNestedToggle: { flexDirection: 'row', alignItems: 'center', gap: 5, paddingVertical: 3, marginLeft: 21 },
  toolNestedLabel: { color: '#829dcc', fontSize: 11 },
  timelineKind: { color: '#849cc3', fontSize: 11.5, marginLeft: 2, flexShrink: 0 },
  liveNarration: { color: '#cbdcf7', fontSize: 14, lineHeight: 21, marginTop: 7, marginLeft: 1 },
  // Assistant replies read as formatted page content rather than message bubbles.
  assistantResponse: { alignSelf: 'stretch', marginTop: 14, marginBottom: 2, width: '100%' },
  assistantResponseText: { color: '#e2e8f0', fontSize: 15, lineHeight: 23 },
  userBubble: { backgroundColor: 'rgba(39, 83, 155, 0.78)', alignSelf: 'flex-end', borderBottomRightRadius: 5,
    borderWidth: 1, borderColor: 'rgba(106, 174, 255, 0.36)', shadowColor: '#228dff', shadowOpacity: 0.12, shadowRadius: 12, elevation: 2 },
  assistantBubble: { backgroundColor: ASSISTANT_BUBBLE_BG, alignSelf: 'flex-start', borderBottomLeftRadius: 4 },
  bubbleText: { color: '#e2e8f0', fontSize: 15, lineHeight: 22 },
  // Response actions and provenance sit below the page-style reply.
  turnFooter: { marginTop: 8, marginBottom: 14, paddingHorizontal: 1 },
  turnMeta: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 6, marginBottom: 7 },
  turnMetaText: { color: '#64748b', fontSize: 11 },
  turnMetaDot: { color: '#475569', fontSize: 11 },
  responseActions: { flexDirection: 'row', alignItems: 'center', gap: 18, minHeight: 30 },
  responseAction: { width: 26, height: 28, alignItems: 'center', justifyContent: 'center' },
  promptActions: { alignSelf: 'flex-end', flexDirection: 'row', alignItems: 'center', gap: 12, marginTop: 3, marginBottom: 5, paddingHorizontal: 4 },
  promptAction: { width: 24, height: 24, alignItems: 'center', justifyContent: 'center' },
  
  thinkingBox: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 4 },
  thinkingText: { color: '#8f9be8', fontStyle: 'italic', fontSize: 13, flexShrink: 1 },

  // The fold a turn shows: portrait, then the Progress/Done line and its
  // readable narration tail. Deliberately brighter and larger than the old
  // muted 11px line, so the live work is legible at a glance.
  /* turn avatar is defined with the workspace-matching header styles above */
  foldLine: { paddingVertical: 8, paddingHorizontal: 10, borderRadius: 12,
    backgroundColor: 'rgba(11, 27, 58, 0.5)', borderWidth: 1, borderColor: 'rgba(71, 129, 214, 0.18)' },
  foldRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  // The lead (`Reasoning`, `Reading a file`, `Completed`) with its status dot.
  foldLead: { flexDirection: 'row', alignItems: 'center', gap: 5, flexShrink: 1 },
  statusDot: { width: 5, height: 5, borderRadius: 3 },
  // The step count and device cluster at the far right, next to the chevron.
  foldMetaGroup: { flexDirection: 'row', alignItems: 'center', gap: 2, marginLeft: 'auto' },
  foldTitle: { color: '#dbe4ff', fontSize: 12, fontWeight: '400' },
  foldMeta: { color: '#93a1c4', fontSize: 11, fontWeight: '400' },
  foldDot: { color: '#6b7ba3', fontSize: 11 },
  foldChevron: { marginLeft: 4 },
  foldActive: { color: '#93a1c4', fontSize: 12, fontWeight: '600', marginTop: 3 },
  foldTail: { color: '#c2d4f5', fontSize: 13, lineHeight: 19, marginTop: 7, paddingLeft: 11, paddingRight: 4 },
  foldExpand: { paddingTop: 8, paddingLeft: 10, paddingRight: 3, borderLeftWidth: 1,
    borderLeftColor: 'rgba(63, 164, 255, 0.45)', marginLeft: 6, gap: 2 },
  foldDetail: { color: '#aab6d6', fontSize: 12.5, lineHeight: 18, marginBottom: 6 },
  // One collapsible block per step, hidden until tapped, like Claude's groups.
  eventBlock: { paddingVertical: 1 },
  eventRow: { flexDirection: 'row', alignItems: 'center', gap: 6, paddingVertical: 5 },
  eventName: { color: '#b9d3f4', fontSize: 13, fontWeight: '400', flexShrink: 1 },
  eventBody: {
    color: '#8f9ec0', fontSize: 11.5, lineHeight: 16, marginLeft: 19, marginTop: 2,
    paddingLeft: 8, borderLeftWidth: 1, borderLeftColor: 'rgba(148, 163, 184, 0.22)',
    fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace',
  },
  // A "Thought" foldable: one reasoning block, kept in the turn so it survives
  // into the Progress/Done fold. Nested ones sit inside a Response section.
  thoughtBlock: { paddingVertical: 1 },
  thoughtNested: { paddingVertical: 1, marginLeft: 10 },
  thoughtTitle: { color: '#a8d6ff', fontSize: 13, fontWeight: '400' },
  thoughtPreview: { color: '#7c88a6', fontSize: 11.5, flexShrink: 1 },
  thoughtBody: {
    color: '#9aa3c0', fontSize: 11.5, lineHeight: 16, marginLeft: 19, marginTop: 2,
    paddingLeft: 8, borderLeftWidth: 1, borderLeftColor: 'rgba(148, 163, 184, 0.22)',
  },
  // A "Response" foldable: the streamed text, with the thoughts that came before
  // it folded inside.
  responseBlock: { paddingVertical: 1 },
  responseTitle: { color: '#c3cde8', fontSize: 12.5, fontWeight: '600' },
  responsePreview: { color: '#7c88a6', fontSize: 11.5, flexShrink: 1 },
  responseBody: { marginLeft: 10, marginTop: 2 },
  responseText: { color: '#b9c6e6', fontSize: 12, lineHeight: 17 },
  eventChevron: { marginLeft: 'auto', paddingLeft: 6 },

  modeBar: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 16 },
  modeScroll: { flex: 1 },
  modeScrollContent: { alignItems: 'center', gap: 8, paddingRight: 4 },
  modeGear: {
    marginLeft: 'auto', width: 30, height: 30, borderRadius: 15, alignItems: 'center',
    justifyContent: 'center', borderWidth: 1, borderColor: '#334155',
    backgroundColor: 'rgba(15, 23, 42, 0.75)',
  },
  modePill: {
    paddingHorizontal: 14, paddingVertical: 6, borderRadius: 16,
    borderWidth: 1, borderColor: '#334155', backgroundColor: 'rgba(15, 23, 42, 0.75)',
  },
  modePillActive: { backgroundColor: '#8f9be8', borderColor: '#8f9be8' },
  modeText: { color: '#cbd5e1', fontSize: 13, fontWeight: '600' },
  modeTextActive: { color: '#0f172a' },

  approvalBackdrop: {
    position: 'absolute', top: 0, right: 0, bottom: 0, left: 0, zIndex: 50,
    backgroundColor: 'rgba(2, 9, 28, 0.82)', justifyContent: 'center', paddingHorizontal: 16,
    paddingVertical: 18,
  },
  approvalCard: {
    width: '100%', maxHeight: '92%', alignSelf: 'center',
    backgroundColor: 'rgba(9, 24, 55, 0.98)', borderRadius: 22, padding: 17,
    borderWidth: 1, borderColor: 'rgba(74, 144, 255, 0.48)',
    shadowColor: '#168bff', shadowOpacity: 0.2, shadowRadius: 20, elevation: 12,
  },
  approvalHeading: { flexDirection: 'row', alignItems: 'center', gap: 9, marginBottom: 9 },
  approvalTitle: { color: '#f1f7ff', fontSize: 17, lineHeight: 23, fontWeight: '700', flex: 1 },
  approvalContent: { flexShrink: 1, maxHeight: '68%' },
  approvalContentInner: { paddingBottom: 8, gap: 3 },
  approvalText: { color: '#c4d3ee', fontSize: 14, lineHeight: 21, marginBottom: 8 },
  approvalQuestion: { color: '#e3eeff', fontSize: 14, lineHeight: 21, fontWeight: '600', marginTop: 4, marginBottom: 8 },
  approvalMeta: { color: '#9db2d9', fontSize: 12, lineHeight: 18, marginBottom: 5 },
  approvalField: { gap: 6, paddingTop: 9, paddingBottom: 8, borderTopWidth: 1, borderTopColor: 'rgba(86, 137, 219, 0.2)' },
  approvalFieldTitle: { color: '#e6f1ff', fontSize: 14, fontWeight: '700' },
  approvalChoices: { gap: 7, paddingTop: 2 },
  approvalChoice: { paddingHorizontal: 12, paddingVertical: 10, borderRadius: 12, borderWidth: 1, borderColor: 'rgba(111, 158, 235, 0.3)', backgroundColor: 'rgba(19, 42, 83, 0.72)' },
  approvalChoiceActive: { borderColor: '#47b9ff', backgroundColor: 'rgba(28, 93, 165, 0.46)' },
  approvalChoiceText: { color: '#c8d8f4', fontSize: 13, lineHeight: 18 },
  approvalChoiceTextActive: { color: '#f2f8ff', fontWeight: '700' },
  approvalInput: { minHeight: 44, maxHeight: 110, color: '#edf5ff', fontSize: 14, lineHeight: 20,
    paddingHorizontal: 12, paddingVertical: 10, borderRadius: 12, borderWidth: 1,
    borderColor: 'rgba(111, 158, 235, 0.32)', backgroundColor: 'rgba(3, 14, 36, 0.72)' },
  approvalCode: {
    color: '#d5e5ff', fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace', fontSize: 12,
    backgroundColor: 'rgba(2, 11, 29, 0.9)', borderRadius: 10, padding: 10, marginVertical: 8,
  },
  approvalButtons: { flexDirection: 'column-reverse', gap: 8, marginTop: 10, paddingTop: 10,
    borderTopWidth: 1, borderTopColor: 'rgba(86, 137, 219, 0.25)' },
  approvalButton: {
    minHeight: 44, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 14, paddingVertical: 10,
    borderRadius: 13, borderWidth: 1, borderColor: 'rgba(121, 161, 224, 0.35)',
    backgroundColor: 'rgba(24, 48, 91, 0.8)',
  },
  approvalDisabled: { opacity: 0.45 },
  denyButton: { borderColor: 'rgba(248, 113, 113, 0.55)' },
  approveButton: { backgroundColor: '#55baff', borderColor: '#55baff' },
  approvalButtonText: { color: '#dceaff', fontWeight: '700', fontSize: 14 },
  approvalError: { color: '#ff9b9b', fontSize: 12, lineHeight: 17, marginTop: 8 },

  micStatus: {
    color: '#8f9be8', fontSize: 12, fontWeight: '600', textAlign: 'center', marginBottom: 8
  },
  micStatusActive: { color: '#35d6e8' },
  // Chat/recovery notices share the mic line's geometry but stay neutral, not teal.
  statusNotice: { color: '#cbd5e1' },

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

  attachMenu: {
    flexDirection: 'row', gap: 8, alignSelf: 'flex-start', marginBottom: 8, padding: 6,
    backgroundColor: 'rgba(15, 23, 42, 0.85)', borderWidth: 1, borderColor: '#334155', borderRadius: 18,
  },
  attachItem: {
    flexDirection: 'row', alignItems: 'center', gap: 6,
    paddingHorizontal: 12, paddingVertical: 8, borderRadius: 14, backgroundColor: 'rgba(30, 41, 59, 0.9)',
  },
  attachLabel: { color: '#e2e8f0', fontSize: 13, fontWeight: '600' },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, marginBottom: 8 },
  chip: {
    flexDirection: 'row', alignItems: 'center', gap: 6, maxWidth: 220,
    paddingHorizontal: 8, paddingVertical: 5, borderRadius: 12,
    backgroundColor: 'rgba(15, 23, 42, 0.6)', borderWidth: 1, borderColor: 'rgba(143, 155, 232, 0.35)',
  },
  chipThumb: { width: 24, height: 24, borderRadius: 6 },
  chipText: { color: '#e2e8f0', fontSize: 12, flexShrink: 1 },
});
