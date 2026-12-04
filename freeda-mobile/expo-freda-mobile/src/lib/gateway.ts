export type ModeId = 'chat' | 'plan' | 'work' | 'research' | 'review' | 'voice' | 'guest' | 'code';

export type ModesInfo = {
  mode: ModeId;
  label: string;
  modes: { id: ModeId; label: string }[];
  codeBackend?: string;
  folder?: string;
};

export type Approval = {
  id: string;
  kind: string;
  title: string;
  message: string;
  code: string;
  meta: { label?: string; value?: string }[];
  question: string;
  approve_label: string;
  deny_label: string;
  options: { id: string; label: string }[];
  fields?: {
    key: string;
    title?: string;
    description?: string;
    type?: string;
    multiple?: boolean;
    required?: boolean;
    custom?: boolean;
    options?: { value: string; label?: string; description?: string }[];
  }[];
};

export type FileChip = { name: string; mime: string; uri?: string };
/** One part of a turn's body: a thought, a response stream, or a tool call. */
export type TurnBlock = {
  kind: 'reasoning' | 'text' | 'narration' | 'tool' | 'notice' | 'route' | 'brain_switch' | 'event';
  /** The body for `reasoning`/`text`, or extra detail for a `notice`. */
  text?: string;
  name?: string;
  args?: unknown;
  result?: string;
  error?: boolean;
  data?: Record<string, any>;
};
/** Effective system and injected context attached to one user turn. */
export type PromptDetails = {
  system_prompt?: string;
  system_label?: string;
  system_note?: string;
  injected_prompt?: string;
  injected_note?: string;
};
/** The fold and metadata a finished code turn keeps, rebuilt from the log. */
export type HistoryTurn = {
  /** Durable id from the session turn journal, used by recovery actions. */
  id?: string;
  session?: string;
  events?: { type: string; data?: Record<string, any>; at?: number }[];
  /** The turn's ordered parts, so thoughts and response streams persist. */
  blocks?: TurnBlock[];
  reasoning?: string;
  tools?: string[];
  model?: string;
  mode?: string;
  backend?: string;
  ts?: number;
  tps?: number;
  response_at?: number;
  tps_estimated?: boolean;
  status?: 'active' | 'complete' | 'error' | 'stopped';
  error?: string;
  recovery?: TurnRecovery;
  started_at?: number;
  finished_at?: number;
  prompt_details?: PromptDetails;
};
export type HistoryMessage = {
  role: 'user' | 'assistant'; text: string; history_id?: string; html?: string; files?: FileChip[];
  turn?: HistoryTurn;
  prompt_details?: PromptDetails;
};
export type HistoryPage = {
  messages: HistoryMessage[];
  session?: string;
  cursor: number;
  has_more: boolean;
  total_messages?: number;
};
/** A file going out with a prompt; ``data`` is base64. */
export type OutgoingFile = { name: string; mime: string; data: string };

export type ChatState = { following: boolean; active: string };
/** The explicit step a running turn is in, derived by the bridge. */
export type TurnActivity = {
  phase?: string;
  label?: string;
  detail?: string;
  tool?: string;
  at?: number;
};
export type TurnRecovery = {
  schema: number;
  category: string;
  title: string;
  message: string;
  cleanup: 'unknown' | 'pending' | 'confirmed_stopped';
  cleanup_ack?: { scope: 'local_request_handler'; state: 'exited' };
  actions: { id: string; label: string; disabled?: boolean }[];
  details?: Record<string, string>;
};
export type TurnRecoveryActionResult = {
  ok: boolean;
  message?: string;
  turn?: LiveTurnSnapshot;
  started?: boolean;
  prompt?: string;
  mode?: ModeId;
};
export type LiveTurnSnapshot = {
  id?: string;
  /** The session (Freeda conversation) this turn belongs to. */
  session?: string;
  /** The last journal sequence number, for resuming from `since`. */
  seq?: number;
  source?: string;
  /** The device that started the turn, and the one that now owns its approvals. */
  origin?: string;
  owner?: string;
  mode?: string;
  prompt?: string;
  prompt_details?: PromptDetails;
  status: 'idle' | 'active' | 'complete' | 'error' | 'stopped';
  /** The explicit step in flight (thinking, reasoning, tool, responding, ...). */
  phase?: string;
  activity?: TurnActivity;
  /** Epoch seconds the turn started and finished (from the journal). */
  started_at?: number;
  finished_at?: number;
  text?: string;
  /** Live narration between tool calls, shown in the fold while a turn runs. */
  stream?: string;
  reply?: string;
  reasoning?: string;
  error?: string;
  recovery?: TurnRecovery;
  events: { type: string; data?: Record<string, any>; at?: number }[];
  /** The turn's ordered parts: thoughts, response streams, and tool calls. */
  blocks?: TurnBlock[];
  /** Canonical Thought-process step count from the journal fold (answer text
   *  included). The phone renders this exact number so it matches the desktop. */
  step_count?: number;
  /** The newest turn running in *another* session, if any (from `chat.live`). */
  elsewhere?: LiveTurnSnapshot | null;
};

export type ChatRow = {
  name: string; title: string; age: string; subtitle: string;
  preview: string; turns: number; updated: number; active: boolean;
};

export type Project = { id: string; ids?: string[]; name: string; path: string; current: boolean };

export type ProjectSession = {
  id: string; title: string; subtitle: string; age: string; active: boolean;
};

// Result of opening, starting or following a chat or project session.
export type MediaKind = 'radio' | 'music' | 'video' | 'movie';

/** Videos and movies keep separate queues, playlists and Likes in the shared store. */
export type MediaQueueKind = 'video' | 'movie';
export type MediaStation = { id: string; label: string };
export type MediaHit = { title: string; subtitle: string; thumb: string; target: string; duration?: number };
/** AI notes on a song, cached on Freeda Desktop and shared by every device. */
export type SongInfo = {
  title: string; artist: string; featuring: string[]; album: string; year: number | null; released: string;
  genres: string[]; labels: string[]; producers: string[]; writers: string[];
  country?: string; language?: string; moods?: string[];
  album_info?: { type: string; year: number | null; tracks: number | null; about: string };
  summary: string; story: string; artist_bio: string; charts: string; facts: string[];
  lyrics?: string;
  similar: { title: string; artist: string }[]; confidence: 'high' | 'medium' | 'low';
};
/** Freeda's answer about the player, and what she did (``play``/``station`` are for the phone to start). */
export type MediaAnswer = {
  answer: string; done: string[]; actions: { type: string }[];
  play: MediaHit | null; station: string | null; model?: string;
};
/** Ways saved songs group: genre, mood, artist, album, label, producer, decade, year, country, language. */
export type GroupKind = 'genre' | 'mood' | 'artist' | 'album' | 'label' | 'producer' | 'decade' | 'year' | 'country' | 'language';
export type GroupCount = { tag: string; count: number };
/** Groups from the saved song notes, across the queue, Liked and playlists; ``songs`` is the genre slice. */
export type MediaTags = {
  tags: GroupCount[]; songs: Record<string, string[]>;
  groups: Partial<Record<GroupKind, GroupCount[]>>; songsBy: Record<string, Partial<Record<GroupKind, string[]>>>;
  kinds: { kind: GroupKind; label: string }[];
};
/** Song info plus the groups the song is in and search links (Spotify, Genius, Wikipedia...). */
export type SongInfoResult = {
  info: SongInfo; model: string; cached: boolean;
  facets?: Partial<Record<GroupKind, string[]>>; links?: { group: 'listen' | 'read'; label: string; url: string }[];
  sources?: { title: string; url: string }[];
  /** How many other saved songs share each group value: {artist: {Drake: 4}}. */
  related?: Partial<Record<GroupKind, Record<string, number>>>;
};

/** "More by X", "More from the 2010s"... for a group. */
export function groupPhrase(kind: GroupKind, v: string): string {
  const w: Record<GroupKind, string> = {
    genre: `more ${v}`, mood: `more ${v}`, artist: `more by ${v}`, album: `more from ${v}`, label: `more on ${v}`,
    producer: `more produced by ${v}`, decade: `more from the ${v}`, year: `more from ${v}`, country: `more from ${v}`,
    language: `more in ${v}`,
  };
  return w[kind] ?? `more ${v}`;
}

const fold = (x: string) => x.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
/** Same rule as song_info.facet_matches: genres and moods nest, the rest are exact (case- and accent-blind) names. */
export function groupMatches(kind: GroupKind, want: string, have: string[] | undefined): boolean {
  if (kind === 'genre' || kind === 'mood') return tagMatches(want, have);
  const w = fold(want);
  return !!w && !!have?.some((h) => fold(h) === w);
}
/** A saved song in a genre, with where it lives ("Queue", "Liked", playlist names). */
export type GenreHit = MediaHit & { tags: string[]; in: string[] };

/** Whether a song tagged ``have`` belongs under ``want`` ("R&B" covers "Contemporary R&B"); same rule as the desktop. */
export function tagMatches(want: string, have: string[] | undefined): boolean {
  const w = want.toLowerCase().replace(/[\s_-]+/g, ' ').trim();
  if (!w || !have?.length) return false;
  const re = new RegExp('(^|[^\\w&])' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '(?![\\w&])');
  return have.some((h) => re.test(h.toLowerCase().replace(/-/g, ' ')) || re.test(h.toLowerCase()));
}

export type MediaItem = {
  kind: MediaKind; url: string; audio: string; hls: boolean;
  title: string; subtitle: string; thumb: string;
  qualities?: { id: string; label: string; url: string; audio: string; muxed: boolean }[];
  shareUrl?: string;
};

export type ChatView = ChatState & HistoryPage & { modes: ModesInfo };

export type GatewayEvent =
  | { type: 'state'; name: 'idle' | 'listening' | 'thinking' | 'speaking' }
  | { type: 'status'; phase?: string; label?: string; detail?: string; tool?: string }
  | { type: 'reasoning'; text: string }
  | { type: 'text'; text: string }
  | { type: 'tool_start'; name: string; args?: unknown }
  | { type: 'tool_end'; name: string; result?: unknown; error?: boolean }
  | { type: 'route'; label: string }
  | { type: 'notice'; label?: string; detail?: string; tone?: string }
  | { type: 'brain_switch'; label?: string; provider?: string; model?: string }
  | { type: 'reply'; text: string; isHtml?: boolean }
  | { type: 'meta'; mode?: string; route?: string; provider?: string; model?: string }
  | ({ type: 'prompt_details' } & PromptDetails)
  | { type: 'error'; error: string };

// Events the bridge pushes outside any request (approval cards).
export type CodeBackend = 'opencode' | 'copilot' | 'codex';

export type CodeModel = { id: string; name?: string; context?: number };

export type CodeConfig = {
  backend: CodeBackend;
  backends: CodeBackend[];
  folder: string;
  workdir: string;
  copilotModel: string;
  codexModel: string;
  available: Record<CodeBackend, boolean>;
  busy: string;
};

export type BridgeInfo = {
  pid: number;
  python: string;
  script: string;
  startedAt: number;
  uptime: number;
  port: number;
  phones: number;
  busy: boolean;
  restarting: boolean;
};

let logClient: GatewayClient | null = null;
const logBacklog: string[] = [];

/** Send a diagnostic line to the bridge's ~/.pyclaw/phone.log (buffered until connected). */
export function phoneLog(msg: string) {
  if (!logClient?.connected) {
    if (logBacklog.length < 100) logBacklog.push(`${new Date().toTimeString().slice(0, 8)} ${msg}`);
    return;
  }
  logClient.log(msg);
}

/** A list-sized thumbnail: YouTube's maxres art is 1280x720 and costs memory per row. */
export const smallThumb = (url: string) => url.replace(/\/(maxresdefault|sddefault|hqdefault)\.jpg/, '/mqdefault.jpg');

/** The queue shared with Freeda Desktop's music player and Freeda's tools. */
export type SharedQueue = {
  items: MediaHit[];
  index: number;
  shuffle: boolean;
  repeat: 'off' | 'all' | 'one';
  devices: Record<string, { title: string; artist: string; playing: boolean }>;
};

/** Freeda driving the phone's player. */
export type MediaCommand = {
  action: 'play' | 'pause' | 'resume' | 'next' | 'previous' | 'stop' | 'like' | 'shuffle' | 'repeat' | 'sync';
  hits?: MediaHit[];
  /** Where in ``hits`` to start. */
  start?: number;
  /** What ``hits`` is: "shared" (the queue every device edits) or "playlist:<name>". */
  source?: string;
  item?: MediaItem;
};

export type PushEvent =
  | { type: 'approval'; approval: Approval }
  | { type: 'bridge_restarting'; reason?: string; pid?: number }
  | { type: 'modes'; modes: ModesInfo }
  | { type: 'media'; command: MediaCommand }
  | { type: 'approval_closed'; id: string; reason?: string }
  /** The socket died outside an in-place bridge restart; the app should reconnect. */
  | { type: 'offline'; reason?: string };

type Pending = {
  resolve: (v: any) => void;
  reject: (e: Error) => void;
  onEvent?: (ev: GatewayEvent) => void;
  timer?: ReturnType<typeof setTimeout>;
  idleMs?: number;
};

/** How often the phone checks that the socket is really alive. */
const HEARTBEAT_MS = 20_000;
/** A heartbeat with no answer in this long means the socket is half-open. */
const HEARTBEAT_TIMEOUT_MS = 10_000;
/** Plain requests should never outlive this. */
const REQUEST_TIMEOUT_MS = 30_000;
/** A turn is abandoned after this long with no event and no reply. */
const CHAT_IDLE_TIMEOUT_MS = 240_000;

export class GatewayClient {
  private ws: WebSocket | null = null;
  private pending = new Map<string, Pending>();
  private sessionKey: string;
  private msgCounter = 0;
  private pushListeners = new Set<(ev: PushEvent) => void>();
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  /** True between a successful handshake and the socket dropping. */
  private ready = false;
  modes: ModesInfo | null = null;
  chatState: ChatState | null = null;

  constructor(private config: { url: string; token: string }, sessionKey?: string) {
    this.sessionKey = sessionKey || `mobile-${Date.now()}`;
  }

  onPush(fn: (ev: PushEvent) => void): () => void {
    this.pushListeners.add(fn);
    return () => { this.pushListeners.delete(fn); };
  }

  private push(ev: PushEvent) {
    this.pushListeners.forEach((fn) => { try { fn(ev); } catch {} });
  }

  /** Forget one in-flight request and cancel its watchdog. */
  private take(id: string): Pending | undefined {
    const p = this.pending.get(id);
    if (p?.timer) clearTimeout(p.timer);
    this.pending.delete(id);
    return p;
  }

  /** Re-arm the watchdog of a streaming request whenever it shows life. */
  private bumpIdle(id: string) {
    const p = this.pending.get(id);
    if (!p?.idleMs) return;
    if (p.timer) clearTimeout(p.timer);
    p.timer = setTimeout(() => this.expire(id, 'Freeda stopped responding.'), p.idleMs);
  }

  private expire(id: string, message: string) {
    const p = this.take(id);
    if (!p) return;
    p.reject(new Error(message));
    // An unanswered heartbeat means a half-open socket: drop it so the app
    // reconnects. Any other slow call (a media search, a long history page)
    // only says that handler was slow, so check the socket before tearing it
    // down and failing every other request with it.
    if (id.startsWith('hb-') || id.startsWith('ping-')) {
      this.dropSocket(`heartbeat unanswered (${message})`);
      return;
    }
    phoneLog(`gateway: ${message}; probing the socket`);
    this.request('modes.get', {}, 'hb', HEARTBEAT_TIMEOUT_MS).catch(() => {});
  }

  /** True while the handshake has succeeded and the socket is open. */
  get connected(): boolean {
    return this.ready && !!this.ws;
  }

  /** Reject everything still in flight and tear the socket down. */
  private dropSocket(reason = 'connection lost') {
    this.stopHeartbeat();
    const waiting = [...this.pending.keys()];
    waiting.forEach((id) => this.take(id)?.reject(new Error('connection lost')));
    const ws = this.ws;
    this.ws = null;
    const wasReady = this.ready;
    this.ready = false;
    try { ws?.close(); } catch {}
    // The heartbeat/request watchdog found a dead socket. Announce it so the
    // app can rebuild the client instead of staying "connected" forever.
    if (ws && wasReady) {
      phoneLog(`gateway offline: ${reason}`);
      this.push({ type: 'offline', reason });
    }
  }

  private startHeartbeat() {
    this.stopHeartbeat();
    this.heartbeat = setInterval(() => {
      if (!this.ws) return;
      this.request('modes.get', {}, 'hb', HEARTBEAT_TIMEOUT_MS)
        .then((info: any) => { if (info?.modes) this.modes = info as ModesInfo; })
        .catch((e) => { this.dropSocket(`heartbeat failed: ${e?.message || e}`); });
    }, HEARTBEAT_MS);
  }

  private stopHeartbeat() {
    if (this.heartbeat) clearInterval(this.heartbeat);
    this.heartbeat = null;
  }

  connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      let sock: WebSocket;
      try { sock = new WebSocket(this.config.url); }
      catch (e: any) { return reject(new Error(e.message || 'ws init failed')); }
      this.ws = sock;
      const handshakeId = `hs-${Date.now()}`;
      const timeout = setTimeout(() => {
        // Close the half-made socket so a late handshake cannot leave an orphan.
        if (this.ws === sock) this.ws = null;
        try { sock.close(); } catch {}
        reject(new Error('handshake timeout'));
      }, 8000);
      this.ws.onopen = () => {
        this.ws!.send(JSON.stringify({
          type: 'req', method: 'connect', id: handshakeId,
          params: { token: this.config.token, role: 'operator' },
        }));
      };
      this.ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === 'res' && msg.id === handshakeId) {
            clearTimeout(timeout);
            if (msg.ok) {
              if (msg.result?.modes) this.modes = msg.result as ModesInfo;
              if (msg.result?.chat) this.chatState = msg.result.chat as ChatState;
              this.ready = true;
              this.startHeartbeat();
              resolve();
            } else reject(new Error(msg.error || 'handshake rejected'));
            return;
          }
          if (msg.type === 'event') {
            if (msg.name === 'approval') {
              this.push({ type: 'approval', approval: msg.data as Approval });
              return;
            }
            if (msg.name === 'approval_closed') {
              this.push({ type: 'approval_closed', id: msg.data?.id, reason: msg.data?.reason });
              return;
            }
            if (msg.name === 'bridge_restarting') {
              this.push({ type: 'bridge_restarting', reason: msg.data?.reason, pid: msg.data?.pid });
              return;
            }
            // Freeda switched her own mode mid-turn, or another device did.
            if (msg.name === 'modes') {
              if (msg.data?.mode) {
                this.modes = msg.data as ModesInfo;
                this.push({ type: 'modes', modes: this.modes });
              }
              return;
            }
            if (msg.name === 'media') {
              if (msg.data?.action) this.push({ type: 'media', command: msg.data as MediaCommand });
              return;
            }
            const p = this.pending.get(msg.id);
            if (p) {
              this.bumpIdle(msg.id);
              if (p.onEvent) p.onEvent({ type: msg.name, ...msg.data } as GatewayEvent);
            }
            return;
          }
          if (msg.type === 'res') {
            const p = this.take(msg.id);
            if (!p) return;
            if (msg.ok) p.resolve(msg.result || {});
            else p.reject(new Error(msg.error || 'request failed'));
          }
        } catch {}
      };
      this.ws.onerror = (e: any) => {
        clearTimeout(timeout);
        reject(new Error(e.message || 'ws error'));
        this.dropSocket(`socket error: ${e?.message || 'unknown'}`);
      };
      this.ws.onclose = (ev: any) => {
        this.stopHeartbeat();
        [...this.pending.keys()].forEach(
          (id) => this.take(id)?.reject(new Error('connection closed')));
        // A close we did not ask for (the bridge died, the network changed)
        // must reach the app so it can reconnect; disconnect()/dropSocket()
        // clear this.ws first and stay silent here.
        if (this.ws === sock) {
          this.ws = null;
          const wasReady = this.ready;
          this.ready = false;
          if (wasReady) {
            const reason = `socket closed (${ev?.code ?? '?'}${ev?.reason ? ` ${ev.reason}` : ''})`;
            phoneLog(`gateway offline: ${reason}`);
            this.push({ type: 'offline', reason });
          }
        }
      };
    });
  }

  private request<T = any>(method: string, params: object, prefix = 'req',
                           timeoutMs = REQUEST_TIMEOUT_MS): Promise<T> {
    if (!this.ws) return Promise.reject(new Error('not connected'));
    const id = `${prefix}-${++this.msgCounter}-${Date.now()}`;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(
        () => this.expire(id, `${method} timed out`), timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      try {
        this.ws!.send(JSON.stringify({ type: 'req', id, method, params }));
      } catch (e: any) {
        this.take(id);
        reject(new Error(e?.message || 'send failed'));
      }
    });
  }

  async chat(text: string, mode: ModeId | undefined, onEvent: (ev: GatewayEvent) => void,
             attachments: OutgoingFile[] = []): Promise<string> {
    if (!this.ws) throw new Error('not connected');
    const id = `chat-${++this.msgCounter}-${Date.now()}`;
    return new Promise((resolve, reject) => {
      this.pending.set(id, {
        resolve: (v) => {
          const r = v?.reply ?? '';
          onEvent({ type: 'meta', mode: v?.mode, route: v?.route, provider: v?.provider, model: v?.model });
          onEvent({ type: 'reply', text: r, isHtml: v?.isHtml === true });
          resolve(r);
        },
        reject: (e) => { onEvent({ type: 'error', error: e.message }); reject(e); },
        onEvent,
        idleMs: CHAT_IDLE_TIMEOUT_MS,
      });
      this.bumpIdle(id);
      try {
        this.ws!.send(JSON.stringify({
          type: 'req', id, method: 'chat.send',
          params: {
            sessionKey: this.sessionKey, message: text, idempotencyKey: id, mode,
            ...(attachments.length ? { attachments } : {}),
          },
        }));
      } catch (e: any) {
        const p = this.take(id);
        p?.reject(new Error(e?.message || 'send failed'));
      }
    });
  }

  stop(): Promise<{ stopped: boolean }> {
    return this.request('chat.stop', {});
  }

  liveTurn(session?: string): Promise<LiveTurnSnapshot> {
    return this.request('chat.live', session ? { session } : {});
  }

  turnRecoveryAction(id: string, action: string, session?: string): Promise<TurnRecoveryActionResult> {
    return this.request('turn.recovery.action', { id, action, ...(session ? { session } : {}) });
  }

  /** Continue a turn started on another device, so approvals arrive here. */
  liveTurnClaim(id: string): Promise<{ claimed: boolean; turn: LiveTurnSnapshot }> {
    return this.request('live_turn_claim', { id });
  }

  /** Approval cards another device handed over to this phone. */
  async approvalsPending(): Promise<Approval[]> {
    const r = await this.request<{ items: Approval[] }>('approvals.pending', {});
    return r.items ?? [];
  }

  async getModes(): Promise<ModesInfo> {
    this.modes = await this.request<ModesInfo>('modes.get', {});
    return this.modes;
  }

  async setMode(mode: ModeId): Promise<ModesInfo> {
    this.modes = await this.request<ModesInfo>('modes.set', { mode });
    return this.modes;
  }

  async history(mode?: ModeId, limit = 30): Promise<HistoryMessage[]> {
    const r = await this.request<{ messages: HistoryMessage[] }>('chat.history', { mode, limit });
    return r.messages || [];
  }

  historyPage(mode?: ModeId, cursor = 0, session = ''): Promise<HistoryPage> {
    return this.request<HistoryPage>('chat.history.page', {
      mode, cursor, session: session || undefined, turns_per_page: 8,
    });
  }

  saveResponseFeedback(feedbackId: string, rating: 'up' | 'down', session: string,
                       mode: string, model: string): Promise<{ feedback_id: string; rating: string }> {
    return this.request('response.feedback.save', {
      feedback_id: feedbackId, rating, session, mode, model,
    });
  }

  async responseFeedback(feedbackIds: string[]): Promise<Record<string, 'up' | 'down'>> {
    const r = await this.request<{ ratings?: Record<string, 'up' | 'down'> }>(
      'response.feedback.get', { feedback_ids: feedbackIds.slice(0, 1000) });
    return r.ratings ?? {};
  }

  listChats(): Promise<ChatState & { chats: ChatRow[] }> {
    return this.request('chats.list', {});
  }

  private async view(method: string, params: object = {}): Promise<ChatView> {
    const v = await this.request<ChatView>(method, params);
    this.modes = v.modes;
    this.chatState = { following: v.following, active: v.active };
    return v;
  }

  openChat(name: string): Promise<ChatView> { return this.view('chats.open', { name }); }

  newChat(): Promise<ChatView> { return this.view('chats.new'); }

  followDesktop(): Promise<ChatView> { return this.view('chats.follow'); }

  async listProjects(): Promise<Project[]> {
    const r = await this.request<{ projects: Project[] }>('projects.list', {});
    return r.projects || [];
  }

  async projectSessions(project: Project): Promise<ProjectSession[]> {
    // One folder can map to several OpenCode projects, so ask for all its ids.
    const ids = (project.ids && project.ids.length ? project.ids : [project.id])
      .filter(Boolean).join(',');
    const r = await this.request<{ sessions: ProjectSession[] }>(
      'projects.sessions', { id: project.id, ids, path: project.path });
    return r.sessions || [];
  }

  openProjectSession(project: Project, sessionId: string): Promise<ChatView> {
    return this.view('projects.open', { id: sessionId, path: project.path });
  }

  mediaRadio(): Promise<{ default: string; stations: MediaStation[] }> {
    return this.request('media.radio', {});
  }

  async mediaSearch(kind: MediaKind, query: string): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.search', { kind, query });
    return r.items ?? [];
  }

  mediaPlay(kind: MediaKind, target: string): Promise<MediaItem> {
    return this.request('media.play', { kind, target });
  }

  mediaQueue(): Promise<SharedQueue> {
    return this.request('media.queue', {});
  }

  mediaQueueSet(items: MediaHit[], index: number): Promise<SharedQueue> {
    return this.request('media.queue.set', { items, index });
  }

  mediaQueueAdd(items: MediaHit[]): Promise<SharedQueue> {
    return this.request('media.queue.add', { items });
  }

  mediaQueueRemove(target: string): Promise<SharedQueue> {
    return this.request('media.queue.remove', { target });
  }

  mediaQueueClear(): Promise<SharedQueue> {
    return this.request('media.queue.clear', {});
  }

  videoQueue(kind: MediaQueueKind = 'video'): Promise<{ items: MediaHit[]; index: number }> { return this.request('media.video.queue', { kind }); }
  videoQueueSet(items: MediaHit[], index: number, kind: MediaQueueKind = 'video'): Promise<{ items: MediaHit[]; index: number }> {
    return this.request('media.video.queue.set', { items, index, kind });
  }
  videoQueueAdd(items: MediaHit[], kind: MediaQueueKind = 'video'): Promise<{ items: MediaHit[]; index: number }> {
    return this.request('media.video.queue.add', { items, kind });
  }
  videoQueueRemove(target: string, kind: MediaQueueKind = 'video'): Promise<{ items: MediaHit[]; index: number }> {
    return this.request('media.video.queue.remove', { target, kind });
  }
  videoQueueClear(kind: MediaQueueKind = 'video'): Promise<{ items: MediaHit[]; index: number }> { return this.request('media.video.queue.clear', { kind }); }
  videoLibrary(kind: MediaQueueKind = 'video'): Promise<{ playlists: { name: string; count: number }[] }> { return this.request('media.video.library', { kind }); }
  async videoPlaylist(name: string, kind: MediaQueueKind = 'video'): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.video.playlist', { name, kind }); return r.items ?? [];
  }
  async videoPlaylistAdd(name: string, item: MediaHit, kind: MediaQueueKind = 'video'): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.video.playlist.add', { name, item, kind }); return r.items ?? [];
  }
  async videoPlaylistRemove(name: string, target: string, kind: MediaQueueKind = 'video'): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.video.playlist.remove', { name, target, kind }); return r.items ?? [];
  }
  async videoPlaylistCreate(name: string, kind: MediaQueueKind = 'video'): Promise<{ name: string; count: number }[]> {
    const r = await this.request<{ playlists: { name: string; count: number }[] }>('media.video.playlist.create', { name, kind }); return r.playlists ?? [];
  }
  async videoPlaylistDelete(name: string, kind: MediaQueueKind = 'video'): Promise<{ name: string; count: number }[]> {
    const r = await this.request<{ playlists: { name: string; count: number }[] }>('media.video.playlist.delete', { name, kind }); return r.playlists ?? [];
  }

  mediaNow(item: MediaHit | null, playing = true): Promise<{ ok: boolean }> {
    return this.request('media.now', { item, playing });
  }

  /** Where the phone has reached in an item, so it can be resumed later. */
  mediaProgress(item: MediaHit, sec: number, duration: number, kind: MediaKind,
                playing: boolean, completed = false): Promise<Record<string, unknown>> {
    return this.request('media.progress', { item, sec, duration, kind, playing, completed, device: 'phone' });
  }

  /** The saved position for an item, for resume on open. */
  mediaResume(target: string): Promise<{ sec?: number; duration?: number; completed?: boolean }> {
    return this.request('media.resume', { target });
  }

  mediaLibrary(): Promise<{ playlists: { name: string; count: number }[] }> {
    return this.request('media.library', {});
  }

  async mediaPlaylist(name: string): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.playlist', { name });
    return r.items ?? [];
  }

  async mediaPlaylistAdd(name: string, item: MediaHit): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.playlist.add', { name, item });
    return r.items ?? [];
  }

  async mediaPlaylistRemove(name: string, target: string): Promise<MediaHit[]> {
    const r = await this.request<{ items: MediaHit[] }>('media.playlist.remove', { name, target });
    return r.items ?? [];
  }

  async mediaPlaylistCreate(name: string): Promise<{ name: string; count: number }[]> {
    const r = await this.request<{ playlists: { name: string; count: number }[] }>('media.playlist.create', { name });
    return r.playlists ?? [];
  }

  async mediaPlaylistDelete(name: string): Promise<{ name: string; count: number }[]> {
    const r = await this.request<{ playlists: { name: string; count: number }[] }>('media.playlist.delete', { name });
    return r.playlists ?? [];
  }

  mediaInfo(item: MediaHit, refresh = false): Promise<SongInfoResult> {
    return this.request('media.info', { item, refresh }, 'req', 180_000);
  }

  mediaTags(): Promise<MediaTags> {
    return this.request('media.tags', {});
  }

  /** Saved songs in a group (a genre unless ``kind`` says otherwise). */
  mediaGenre(tag: string, exclude = '', kind: GroupKind = 'genre'): Promise<{ kind: GroupKind; tag: string; items: GenreHit[] }> {
    return this.request('media.genre', { tag, exclude, kind });
  }

  mediaAsk(question: string, kind: 'music' | 'radio', item?: MediaHit | null, station?: string): Promise<MediaAnswer> {
    return this.request('media.ask', { question, kind, item: item ?? null, station: station ?? '' }, 'req', 180_000);
  }

  log(msg: string) {
    logClient = this;
    this.request('client.log', { msg }).catch(() => {});
  }

  /** Make this client the one diagnostics go through, flushing anything buffered. */
  useForLogs() {
    logClient = this;
    for (const m of logBacklog.splice(0)) this.log(m);
  }

  bridgeInfo(): Promise<BridgeInfo> {
    return this.request('bridge.info', {});
  }

  codeConfig(): Promise<CodeConfig> {
    return this.request('code.config', {});
  }

  setCodeBackend(backend: CodeBackend): Promise<CodeConfig> {
    return this.request('code.setBackend', { backend });
  }

  setCodeModel(backend: CodeBackend, model: string): Promise<CodeConfig> {
    return this.request('code.setModel', { backend, model });
  }

  async codeModels(backend: CodeBackend): Promise<{ models: CodeModel[]; error?: string }> {
    const r = await this.request<{ models?: CodeModel[]; error?: string }>('code.models', { backend });
    return { models: r.models ?? [], error: r.error };
  }

  // The bridge re-executes itself in place, so this returns before it goes
  // down; the phone reconnects when the `bridge_restarting` push arrives.
  bridgeRestart(reason = 'phone'): Promise<BridgeInfo & { scheduled: boolean }> {
    return this.request('bridge.restart', { reason });
  }

  resolveApproval(id: string, approved: boolean, option = '', answers: Record<string, unknown> = {}): Promise<unknown> {
    return this.request('approval.resolve', { id, approved, option, answers });
  }

  async transcribe(audioBase64: string, format: string): Promise<string> {
    // The bridge allows the ASR worker up to 180s, so outlast it.
    const v = await this.request<{ text?: string }>(
      'audio.transcribe', { audio: audioBase64, format }, 'asr', 200_000);
    return typeof v?.text === 'string' ? v.text : '';
  }

  /** True when the socket still answers; used after the app wakes up. */
  async ping(): Promise<boolean> {
    try {
      const info = await this.request<ModesInfo>('modes.get', {}, 'ping', HEARTBEAT_TIMEOUT_MS);
      if (info?.modes) this.modes = info;
      return true;
    } catch {
      return false;
    }
  }

  disconnect() {
    this.stopHeartbeat();
    const ws = this.ws;
    this.ws = null;
    try { ws?.close(); } catch {}
  }
}
