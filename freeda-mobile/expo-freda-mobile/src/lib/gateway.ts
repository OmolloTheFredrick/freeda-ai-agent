export type ModeId = 'chat' | 'plan' | 'work' | 'code';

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
};

export type FileChip = { name: string; mime: string; uri?: string };
export type HistoryMessage = {
  role: 'user' | 'assistant'; text: string; html?: string; files?: FileChip[];
};
/** A file going out with a prompt; ``data`` is base64. */
export type OutgoingFile = { name: string; mime: string; data: string };

export type ChatState = { following: boolean; active: string };

export type ChatRow = {
  name: string; title: string; age: string; subtitle: string;
  preview: string; turns: number; updated: number; active: boolean;
};

export type Project = { id: string; name: string; path: string; current: boolean };

export type ProjectSession = {
  id: string; title: string; subtitle: string; age: string; active: boolean;
};

// Result of opening, starting or following a chat or project session.
export type MediaKind = 'radio' | 'music' | 'video' | 'movie';
export type MediaStation = { id: string; label: string };
export type MediaHit = { title: string; subtitle: string; thumb: string; target: string };
export type MediaItem = {
  kind: MediaKind; url: string; audio: string; hls: boolean;
  title: string; subtitle: string; thumb: string;
};

export type ChatView = ChatState & { messages: HistoryMessage[]; modes: ModesInfo };

export type GatewayEvent =
  | { type: 'state'; name: 'idle' | 'listening' | 'thinking' | 'speaking' }
  | { type: 'reasoning'; text: string }
  | { type: 'text'; text: string }
  | { type: 'tool_start'; name: string }
  | { type: 'tool_end'; name: string }
  | { type: 'route'; label: string }
  | { type: 'notice'; label?: string; detail?: string; tone?: string }
  | { type: 'brain_switch'; label?: string; provider?: string; model?: string }
  | { type: 'reply'; text: string; isHtml?: boolean }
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

export type PushEvent =
  | { type: 'approval'; approval: Approval }
  | { type: 'bridge_restarting'; reason?: string; pid?: number }
  | { type: 'modes'; modes: ModesInfo }
  | { type: 'approval_closed'; id: string; reason?: string };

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
    // A silent socket is a dead socket: drop it so the app can reconnect.
    this.dropSocket();
  }

  /** Reject everything still in flight and tear the socket down. */
  private dropSocket() {
    this.stopHeartbeat();
    const waiting = [...this.pending.keys()];
    waiting.forEach((id) => this.take(id)?.reject(new Error('connection lost')));
    const ws = this.ws;
    this.ws = null;
    try { ws?.close(); } catch {}
  }

  private startHeartbeat() {
    this.stopHeartbeat();
    this.heartbeat = setInterval(() => {
      if (!this.ws) return;
      this.request('modes.get', {}, 'hb', HEARTBEAT_TIMEOUT_MS)
        .then((info: any) => { if (info?.modes) this.modes = info as ModesInfo; })
        .catch(() => { this.dropSocket(); });
    }, HEARTBEAT_MS);
  }

  private stopHeartbeat() {
    if (this.heartbeat) clearInterval(this.heartbeat);
    this.heartbeat = null;
  }

  connect(): Promise<void> {
    return new Promise((resolve, reject) => {
      try { this.ws = new WebSocket(this.config.url); }
      catch (e: any) { return reject(new Error(e.message || 'ws init failed')); }
      const handshakeId = `hs-${Date.now()}`;
      const timeout = setTimeout(() => reject(new Error('handshake timeout')), 8000);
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
        this.dropSocket();
      };
      this.ws.onclose = () => {
        this.stopHeartbeat();
        [...this.pending.keys()].forEach(
          (id) => this.take(id)?.reject(new Error('connection closed')));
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
    const r = await this.request<{ sessions: ProjectSession[] }>(
      'projects.sessions', { id: project.id, path: project.path });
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

  resolveApproval(id: string, approved: boolean, option = ''): Promise<unknown> {
    return this.request('approval.resolve', { id, approved, option });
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
