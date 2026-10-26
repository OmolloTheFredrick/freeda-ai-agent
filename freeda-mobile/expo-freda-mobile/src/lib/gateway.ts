export type GatewayEvent =
  | { type: 'state'; name: 'idle' | 'listening' | 'thinking' | 'speaking' }
  | { type: 'reasoning'; text: string }
  | { type: 'text'; text: string }
  | { type: 'tool_start'; name: string }
  | { type: 'tool_end'; name: string }
  | { type: 'route'; label: string }
  | { type: 'reply'; text: string; isHtml?: boolean }
  | { type: 'error'; error: string };

type Pending = {
  resolve: (v: any) => void;
  reject: (e: Error) => void;
  onEvent?: (ev: GatewayEvent) => void;
};

export class GatewayClient {
  private ws: WebSocket | null = null;
  private pending = new Map<string, Pending>();
  private sessionKey: string;
  private msgCounter = 0;

  constructor(private config: { url: string; token: string }, sessionKey?: string) {
    this.sessionKey = sessionKey || `mobile-${Date.now()}`;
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
            if (msg.ok) resolve(); else reject(new Error(msg.error || 'handshake rejected'));
            return;
          }
          if (msg.type === 'event') {
            const p = this.pending.get(msg.id);
            if (p && p.onEvent) {
              // Construct the event correctly
              const eventObj = { type: msg.name, ...msg.data } as GatewayEvent;
              p.onEvent(eventObj);
            }
            return;
          }
          const p = this.pending.get(msg.id);
          if (p && msg.type === 'res') {
            this.pending.delete(msg.id);
            if (msg.ok) p.resolve(msg.result || {});
            else p.reject(new Error(msg.error || 'request failed'));
          }
        } catch {}
      };
      this.ws.onerror = (e: any) => { clearTimeout(timeout); reject(new Error(e.message || 'ws error')); };
      this.ws.onclose = () => {
        this.pending.forEach((p) => p.reject(new Error('connection closed')));
        this.pending.clear();
      };
    });
  }

  async chat(text: string, onEvent: (ev: GatewayEvent) => void): Promise<string> {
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
      });
      this.ws!.send(JSON.stringify({
        type: 'req', id, method: 'chat.send',
        params: { sessionKey: this.sessionKey, message: text, idempotencyKey: id },
      }));
    });
  }

  async transcribe(audioBase64: string, format: string): Promise<string> {
    if (!this.ws) throw new Error('not connected');
    const id = `asr-${++this.msgCounter}-${Date.now()}`;
    return new Promise((resolve, reject) => {
      this.pending.set(id, {
        resolve: (v) => resolve(typeof v?.text === 'string' ? v.text : ''),
        reject,
      });
      this.ws!.send(JSON.stringify({
        type: 'req', id, method: 'audio.transcribe',
        params: { audio: audioBase64, format },
      }));
    });
  }

  disconnect() { this.ws?.close(); this.ws = null; }
}