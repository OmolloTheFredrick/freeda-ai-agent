
<script>
(function () {
  // -- bridge log ----------------------------------------------------------
  // workspace.py writes this panel through ``_log`` (a global ``log`` call) and
  // through its own event stream. The mockup's five demo lines are replaced by
  // live ones on first use; the panel keeps at most LOG_MAX rows and pins itself
  // to the bottom, exactly like the live workspace's "Bridge log".
  const LOG_MAX = 60;
  function logStamp() {
    const d = new Date(), p = n => String(n).padStart(2, '0');
    return '[' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds()) + ']';
  }
  function logLine(msg, color) {
    const text = String(msg == null ? '' : msg);
    try { console.log('[freeda]', text); } catch (e) {}
    const box = document.getElementById('sessionLogList');
    if (!box) return;
    if (!box.dataset.live) { box.innerHTML = ''; box.dataset.live = '1'; }
    const row = document.createElement('div');
    row.className = 'session-log-entry' + (color ? ' text-' + color + '-300' : '');
    const stamp = document.createElement('span');
    stamp.className = 'session-log-time';
    stamp.textContent = logStamp();
    const body = document.createElement('span');
    body.className = 'session-log-text';
    body.textContent = ' ' + text;
    row.appendChild(stamp);
    row.appendChild(body);
    box.appendChild(row);
    while (box.children.length > LOG_MAX) box.firstChild.remove();
    box.scrollTop = box.scrollHeight;
  }
  window.log = logLine;
  window.FreedaLog = logLine;
  window.refreshProjects = window.refreshProjects || function () {};

  const HAS_PY = () => !!(window.pywebview && window.pywebview.api);
  function bridgeCall(method, ...args) {
    if (HAS_PY() && typeof window.pywebview.api[method] === 'function') {
      try {
        return Promise.resolve(window.pywebview.api[method](...args)).then(result => {
          setBridgeConnection(true); return result;
        }).catch(err => {
          setBridgeConnection(false);
          logLine('bridge error: ' + method + ': ' + ((err && err.message) || err), 'rose');
          return null;
        });
      } catch (e) {
        setBridgeConnection(false);
        logLine('bridge error: ' + method + ': ' + e, 'rose');
        return Promise.resolve(null);
      }
    }
    setBridgeConnection(false);
    return Promise.resolve(null);
  }
  window.bridgeCall = bridgeCall;

  let currentMode = 'chat';
  let busy = false;
  let cur = null;
  let currentTurnModel = '';
  let transcriptTarget = null;
  let batchRendering = false;
  let stickToBottom = true;
  let scrollFrame = 0;
  let latestTurnUnseen = false;
  let restoredLiveTurnId = '';
  let restoredLiveSeq = 0;
  let restoredPrompt = '';
  let lastUiProgressAt = Date.now();

  const live = () => transcriptTarget || document.getElementById('liveMessages');
  const scroller = () => document.getElementById('chatScroll');
  function paintLatestButton() {
    const button = document.getElementById('latestTurnButton');
    const s = scroller();
    const away = !!s && (s.scrollHeight - s.clientHeight - s.scrollTop > 100);
    const visible = away || latestTurnUnseen;
    if (button) {
      button.hidden = !visible;
      button.classList.toggle('is-visible', visible);
      button.classList.toggle('has-unseen-turn', latestTurnUnseen);
      button.title = latestTurnUnseen ? 'Refresh live turn and go to latest' : 'Scroll to latest message';
      button.setAttribute('aria-label', button.title);
    }
  }
  function scroll(force) {
    if (batchRendering || (!force && !stickToBottom)) { paintLatestButton(); return; }
    if (scrollFrame) cancelAnimationFrame(scrollFrame);
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = 0;
      const s = scroller();
      if (s && (force || stickToBottom)) s.scrollTop = s.scrollHeight;
      paintLatestButton();
    });
  }
  function scrollToLatest() {
    stickToBottom = true;
    scroll(true);
  }
  function alignNodeToTop(node) {
    if (!node) return;
    requestAnimationFrame(() => {
      const s = scroller(); if (!s || !node.isConnected) return;
      s.scrollTop += node.getBoundingClientRect().top - s.getBoundingClientRect().top - 8;
      stickToBottom = false;
      paintLatestButton();
    });
  }
  function observeChatScroll() {
    const s = scroller(); if (!s || s.dataset.latestObserver) return;
    s.dataset.latestObserver = '1';
    s.addEventListener('scroll', () => {
      stickToBottom = s.scrollHeight - s.clientHeight - s.scrollTop <= 100;
      paintLatestButton();
    }, { passive: true });
    paintLatestButton();
  }
  const icons = () => { if (batchRendering) return; if (window.lucide) { try { lucide.createIcons(); } catch (_) {} } };
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>]/g,
      c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
  }
  function escAttr(s) {
    return esc(s).replace(/["']/g, c => (c === '"' ? '&quot;' : '&#39;'));
  }
  const mdInline = (s) => s.replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^*\w])\*([^*\n]+)\*/g, '$1<em>$2</em>')
    .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
    .replace(/\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  function mdRender(source) {
    const codes = [];
    const body = String(source == null ? '' : source).replace(/```[\w+-]*\n?([\s\S]*?)(?:```|$)/g, (_, code) => {
      codes.push(code.replace(/\n$/, '')); return '\u0000' + (codes.length - 1) + '\u0000';
    });
    const lines = body.split('\n'), out = [];
    const rule = s => /^\s*([-*_])(\s*\1){2,}\s*$/.test(s);
    const li = s => /^\s*[-*+]\s+/.test(s), oli = s => /^\s*\d+[.)]\s+/.test(s);
    const quote = s => /^\s*>\s?/.test(s), heading = s => /^#{1,6}\s+/.test(s);
    const code = s => /^\u0000\d+\u0000$/.test(s);
    const table = (s, n) => /^\s*\|.*\|\s*$/.test(s) && n !== undefined && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[n]);
    const expand = s => s.replace(/\u0000(\d+)\u0000/g, (_, n) => '<pre class="trace-code chat-code">' + esc(codes[+n]) + '</pre>');
    const inlineRows = rows => expand(mdInline(rows.map(esc).join('<br>')));
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i]; if (!line.trim()) continue;
      const cm = line.match(/^\u0000(\d+)\u0000$/); if (cm) { out.push('<pre class="trace-code chat-code">' + esc(codes[+cm[1]]) + '</pre>'); continue; }
      const hm = line.match(/^(#{1,6})\s+(.*)$/); if (hm) { const n = Math.min(hm[1].length, 4); out.push('<h' + n + '>' + mdInline(esc(hm[2].trim())) + '</h' + n + '>'); continue; }
      if (rule(line)) { out.push('<hr>'); continue; }
      if (quote(line)) { const rows = []; while (i < lines.length && quote(lines[i])) rows.push(lines[i++].replace(/^\s*>\s?/, '')); i--; out.push('<blockquote>' + inlineRows(rows) + '</blockquote>'); continue; }
      if (table(line, i + 1)) {
        const cells = s => s.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|').map(x => x.trim());
        const head = cells(line); i += 2; const rows = [];
        while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++])); i--;
        out.push('<table><thead><tr>' + head.map(x => '<th>' + mdInline(esc(x)) + '</th>').join('') + '</tr></thead><tbody>' + rows.map(r => '<tr>' + r.map(x => '<td>' + mdInline(esc(x)) + '</td>').join('') + '</tr>').join('') + '</tbody></table>'); continue;
      }
      if (li(line) || oli(line)) { const ordered = oli(line), rows = []; while (i < lines.length && (li(lines[i]) || oli(lines[i]))) rows.push(lines[i++].replace(/^\s*(?:[-*+]|\d+[.)])\s+/, '')); i--; out.push('<' + (ordered ? 'ol' : 'ul') + '>' + rows.map(x => '<li>' + mdInline(esc(x)) + '</li>').join('') + '</' + (ordered ? 'ol' : 'ul') + '>'); continue; }
      const rows = [line]; while (i + 1 < lines.length && lines[i + 1].trim() && !rule(lines[i + 1]) && !quote(lines[i + 1]) && !heading(lines[i + 1]) && !li(lines[i + 1]) && !oli(lines[i + 1]) && !code(lines[i + 1]) && !table(lines[i + 1], i + 2)) rows.push(lines[++i]);
      out.push('<p>' + inlineRows(rows) + '</p>');
    }
    return out.join('');
  }
  function splitPromptText(value) {
    let text = String(value || ''), carried = '';
    const handover = /^\s*\[Handover from previous segment[^\]]*\][^\n]*\n?/i.exec(text);
    if (handover) {
      const rest = text.slice(handover[0].length).split(/\n\s*\n+/, 2);
      carried = handover[0] + (rest[0] || '');
      text = rest.length > 1 ? rest[1] : '';
    }
    const marker = /(?:^|\n)[ \t]*\[(?:Relevant memory|Working memory|Handover from previous segment[^\]]*)\][ \t]*(?:\n|$)/im;
    const match = marker.exec(text);
    if (!match) return { authored: text, injected: carried };
    return { authored: text.slice(0, match.index).trim(), injected: [carried, text.slice(match.index).trim()].filter(Boolean).join('\n\n') };
  }
  function splitPromptAttachments(value) {
    const text = String(value || '');
    const match = /(?:^|\n)\s*<attachments>\s*([\s\S]*?)\s*<\/attachments>\s*$/.exec(text);
    if (!match) return { text, files: [] };
    const decode = value => { const node = document.createElement('textarea'); node.innerHTML = String(value || ''); return node.value; };
    const files = [];
    const fileRe = /<file\b([^>]*?)(?:\/>|>([\s\S]*?)<\/file>)/g;
    let fileMatch;
    while ((fileMatch = fileRe.exec(match[1]))) {
      const meta = {};
      String(fileMatch[1] || '').replace(/([\w-]+)="([^"]*)"/g, (_, key, value) => { meta[key] = decode(value); return ''; });
      meta.size = Number(meta.size || 0);
      if (meta.name || meta.path) files.push(meta);
    }
    return { text: text.slice(0, match.index).replace(/\s+$/, ''), files };
  }

  function clearDemo() {
    const host = document.querySelector('#chatScroll .max-w-4xl');
    if (!host) return;
    for (const node of Array.from(host.children)) {
      if (node.id !== 'liveMessages') node.remove();
    }
  }
  function mount() { clearDemo(); return live(); }

  function renderSend() {
    const label = document.querySelector('form.composer-box .send-btn span');
    if (label) label.textContent = busy ? 'Stop' : 'Send';
  }

  let dictationRecognition = null;
  let dictationActive = false;
  let dictationRecorder = null;
  let dictationStream = null;
  let dictationChunks = [];
  function insertDictationText(text) {
    const input = document.getElementById('composerInput');
    const spoken = String(text || '').trim();
    if (!input || !spoken) return;
    const start = input.selectionStart == null ? input.value.length : input.selectionStart;
    const end = input.selectionEnd == null ? start : input.selectionEnd;
    const before = input.value.slice(0, start);
    const spacer = before && !/\s$/.test(before) ? ' ' : '';
    input.setRangeText(spacer + spoken + ' ', start, end, 'end');
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.focus();
  }
  function setDictationState(active, message) {
    dictationActive = !!active;
    const button = document.getElementById('composerDictationBtn');
    const status = document.getElementById('dictationStatus');
    if (button) {
      button.classList.toggle('is-listening', dictationActive);
      button.disabled = /^Transcribing/.test(message || '');
      button.setAttribute('aria-pressed', String(dictationActive));
      button.title = dictationActive ? 'Stop Dictation' : 'Start Dictation';
      button.setAttribute('aria-label', button.title);
    }
    if (status) {
      status.textContent = message || (dictationActive ? 'Listening…' : '');
      status.classList.toggle('is-visible', !!status.textContent);
    }
  }
  function stopDictation(message) {
    dictationActive = false;
    if (dictationRecognition) {
      const recognition = dictationRecognition;
      dictationRecognition = null;
      try { recognition.stop(); } catch (_) {}
    }
    if (dictationRecorder && dictationRecorder.state !== 'inactive') {
      try { dictationRecorder.stop(); } catch (_) {}
    }
    setDictationState(false, message || '');
  }
  async function startRecorderDictation() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      setDictationState(false, 'Dictation Is Not Supported In This Window'); return;
    }
    setDictationState(true, 'Requesting Microphone…');
    try {
      dictationStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      dictationChunks = [];
      const preferred = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
        .find(type => !MediaRecorder.isTypeSupported || MediaRecorder.isTypeSupported(type));
      dictationRecorder = preferred ? new MediaRecorder(dictationStream, { mimeType: preferred }) : new MediaRecorder(dictationStream);
      dictationRecorder.ondataavailable = event => { if (event.data && event.data.size) dictationChunks.push(event.data); };
      dictationRecorder.onerror = () => stopDictation('Dictation Recording Failed');
      dictationRecorder.onstop = async () => {
        const recorder = dictationRecorder; dictationRecorder = null;
        if (dictationStream) dictationStream.getTracks().forEach(track => track.stop());
        dictationStream = null;
        const chunks = dictationChunks; dictationChunks = [];
        if (!chunks.length) { setDictationState(false, 'No Speech Recorded'); return; }
        setDictationState(false, 'Transcribing…');
        try {
          const blob = new Blob(chunks, { type: recorder && recorder.mimeType || 'audio/webm' });
          const bytes = new Uint8Array(await blob.arrayBuffer());
          let binary = ''; for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
          const format = (blob.type.split('/')[1] || 'webm').split(';')[0].replace(/[^a-z0-9]/gi, '').toLowerCase();
          const result = await bridgeCall('transcribe_dictation', btoa(binary), format);
          if (!result || result.ok === false) throw new Error((result && result.error) || 'Transcription Failed');
          insertDictationText(result.text || '');
          setDictationState(false, result.text ? 'Dictation Added' : 'No Speech Detected');
        } catch (error) {
          setDictationState(false, 'Transcription Failed: ' + (error && error.message || 'Try Again'));
        }
      };
      dictationRecorder.start(250);
      setDictationState(true, 'Listening… Click The Mic To Finish');
    } catch (error) {
      if (dictationStream) dictationStream.getTracks().forEach(track => track.stop());
      dictationStream = null; dictationRecorder = null; dictationActive = false;
      const message = error && error.name === 'NotAllowedError' ? 'Allow Microphone Access To Dictate' : 'Could Not Start Dictation';
      setDictationState(false, message);
    }
  }
  async function toggleDictation() {
    if (dictationActive) { stopDictation('Dictation Stopped'); return; }
    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Recognition) {
      dictationActive = true;
      await startRecorderDictation();
      return;
    }
    const input = document.getElementById('composerInput');
    if (!input) return;
    const recognition = new Recognition();
    dictationRecognition = recognition;
    recognition.lang = navigator.language || 'en-US';
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.onstart = () => setDictationState(true, 'Listening…');
    recognition.onresult = (event) => {
      let finalText = '', interimText = '';
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const part = event.results[i][0] && event.results[i][0].transcript || '';
        if (event.results[i].isFinal) finalText += part;
        else interimText += part;
      }
      if (finalText) {
        insertDictationText(finalText);
      }
      setDictationState(true, interimText ? 'Hearing: ' + interimText.trim() : 'Listening…');
    };
    recognition.onerror = (event) => {
      const messages = {
        'not-allowed': 'Allow Microphone Access To Dictate',
        'service-not-allowed': 'Speech Recognition Is Blocked',
        'no-speech': 'No Speech Detected',
        'audio-capture': 'No Microphone Was Found',
        'network': 'Speech Recognition Lost Its Connection'
      };
      stopDictation(messages[event.error] || 'Dictation Stopped: ' + (event.error || 'Unknown Error'));
    };
    recognition.onend = () => {
      if (dictationRecognition === recognition) {
        dictationRecognition = null;
        setDictationState(false, '');
      }
    };
    setDictationState(true, 'Starting Dictation…');
    try { recognition.start(); }
    catch (error) {
      dictationRecognition = null;
      setDictationState(false, 'Could Not Start Dictation');
    }
  }

  function fmtTok(n) {
    n = Number(n) || 0;
    if (n >= 1e9) return (n / 1e9).toFixed(1).replace(/\.0$/, '') + 'B';
    if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M';
    if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'k';
    return String(Math.round(n));
  }
  function titleCase(s) {
    s = String(s || 'Chat');
    return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
  }
  function modeKey() { return String(currentMode || 'chat').toLowerCase(); }

  async function refreshModelInfo() {
    const label = document.getElementById('modelValue');
    try {
      const info = await bridgeCall('model_info', modeKey());
      if (info && !info.error) {
        // Never show the chain label: it can carry a key alias and account
        // email. Provider/model (or the OpenCode id) is enough here.
        let text = '';
        if (info.provider && info.model) text = info.provider + '/' + info.model;
        else if (info.opencode) text = 'OpenCode \u00b7 ' + info.opencode;
        else if (info.brain) text = String(info.brain);
        else if (info.label) text = String(info.label).replace(/\s*\(.*$/, '');
        if (text && label) label.textContent = text;
      }
    } catch (e) { console.error('[improved] model_info', e); }
    await renderCtx();
    await renderTools();
  }

  async function renderTools() {
    const data = await bridgeCall('get_tools', modeKey());
    const tools = Array.isArray(data && data.tools) ? data.tools : [];
    const count = document.getElementById('toolsCount');
    if (count) count.textContent = tools.length + ' active';
    const label = document.getElementById('composerToolsLabel');
    if (label) label.textContent = tools.length + ' tools \u2022 ' + modeLabel(modeKey());
    const box = document.getElementById('toolsList');
    if (box) {
      box.innerHTML = tools.length ? tools.slice(0, 14).map(t =>
        '<div class="flex items-center gap-2 text-[#b9cdef]">' +
        '<span class="font-mono text-sky-300/90 text-[11px]">' + esc(t.name || '') + '</span>' +
        '<span class="text-[#7d98c7]">' + esc(t.desc || '') + '</span></div>').join('')
        : '<div class="text-[#7d98c7]">No tools in this mode.</div>';
    }
  }

  async function renderCtx() {
    const c = await bridgeCall('context_info', modeKey());
    if (!c) return;
    const used = Number(c.used) || 0, limit = Number(c.limit) || 0;
    const txt = document.getElementById('ctxTxt');
    if (txt) txt.textContent = fmtTok(used) + ' / ' + fmtTok(limit);
    const pct = limit ? Math.min(100, used / limit * 100) : 0;
    const bar = document.getElementById('ctxBar');
    if (bar) bar.style.width = pct.toFixed(2) + '%';
    const p = document.getElementById('ctxPct');
    if (p) p.textContent = pct.toFixed(1).replace(/\.0$/, '') + '% used';
    const tps = document.getElementById('ctxTps');
    if (tps) tps.textContent = (c.tps ? Number(c.tps).toFixed(1) : '--') + ' tok/s';
  }
  window.renderCtx = renderCtx;

  // -- projects ------------------------------------------------------------
  // A project card carries OpenCode's project id; its sessions are fetched on
  // click (``list_project_sessions``) and the card opens the project's
  // "Default Session" when it has one, so one click lands in the conversation
  // the project is actually continuing.
  const PROJECTS = {};
  let curProject = '';
  function projectById(id) { return PROJECTS[String(id || '')] || { name: String(id || ''), path: '', ids: String(id || '') }; }
  function projectLastWorked(value) {
    const stamp = Number(value) || 0;
    if (!stamp) return 'Last worked · unknown';
    const seconds = Math.max(0, Math.floor((Date.now() - stamp) / 1000));
    if (seconds < 60) return 'Last worked just now';
    if (seconds < 3600) return 'Last worked ' + Math.floor(seconds / 60) + 'm ago';
    if (seconds < 86400) return 'Last worked ' + Math.floor(seconds / 3600) + 'h ago';
    if (seconds < 604800) return 'Last worked ' + Math.floor(seconds / 86400) + 'd ago';
    return 'Last worked ' + new Date(stamp).toLocaleDateString([], { month: 'short', day: 'numeric' });
  }
  function setHeadings(title) {
    if (!title) return;
    const main = document.getElementById('mainSessionTitle');
    if (main) main.textContent = title;
    const right = document.getElementById('rightSessionTitle');
    if (right) right.textContent = title;
    const workspace = document.getElementById('workspaceSessionTitle');
    if (workspace) workspace.textContent = title;
    if (title) document.title = 'Freeda Workspace · ' + title;
  }
  function newProjectButton() {
    return '<button type="button" id="newProjectBtn" class="new-proj-btn cursor-pointer" ' +
      'title="Start a session in another folder">' +
      '<i data-lucide="folder-plus" class="ui-ico ui-ico-sm"></i><span>New Project</span></button>';
  }

  async function refreshProjects() {
    const data = await bridgeCall('list_projects');
    const box = document.getElementById('projectsList');
    if (!box) return;
    curProject = '';
    const list = (data && data.projects) || [];
    for (const key of Object.keys(PROJECTS)) delete PROJECTS[key];
    list.forEach(p => {
      const id = String(p.id || p.name || '');
      if (!id) return;
      PROJECTS[id] = {
        name: p.name || id,
        path: p.path || '',
        ids: (p.ids && p.ids.length ? p.ids.join(',') : String(p.id || '')),
      };
    });
    if (!data || !data.ok || !list.length) {
      box.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">' +
        esc((data && data.error) || 'No projects found.') + '</div>' + newProjectButton();
      icons();
      logLine('projects: ' + ((data && data.error) || 'none'), 'amber');
      return;
    }
    box.innerHTML = list.map(p => {
      const id = String(p.id || p.name || '');
      const name = p.name || id || 'project';
      const path = p.path || '';
      const repo = p.vcs || '';
      const badge = p.current ? '' : ' hidden';
      const gitAction = repo
        ? '<button type="button" class="proj-pill-btn is-active cursor-pointer" data-git="' + escAttr(path) + '" title="Open on the Git panel">' +
          '<i data-lucide="git-branch" class="ui-ico ui-ico-xs"></i><span>Git</span></button>'
        : '<button type="button" class="proj-pill-btn" disabled title="This project has no Git repository">' +
          '<i data-lucide="git-branch" class="ui-ico ui-ico-xs"></i><span>Git</span></button>';
      // The live card's three actions: open the folder in Freeda Code, open it
      // on the Git panel, or reveal it in the OS file manager.
      const acts = !path ? '' :
        '<div class="project-card-actions flex flex-wrap items-center gap-3 pt-1">' +
        '<button type="button" class="proj-pill-btn cursor-pointer" data-ide="' + escAttr(path) + '" title="Open in Freeda Code">' +
        '<i data-lucide="code-2" class="ui-ico ui-ico-xs text-[#9cb2db]"></i><span>IDE</span></button>' +
        gitAction +
        '<button type="button" class="proj-pill-btn cursor-pointer" data-browse="' + escAttr(path) + '" title="Reveal this folder on disk">' +
        '<i data-lucide="folder" class="ui-ico ui-ico-xs text-[#9cb2db]"></i><span>Files</span></button>' +
        '</div>';
      return '<div data-project="' + escAttr(id) + '" data-path="' + escAttr(path) + '" ' +
        'class="sidebar-entry proj-card' + (p.current ? ' is-current' : '') + ' cursor-pointer space-y-3">' +
        '<div class="flex items-center justify-between gap-2">' +
        '<span class="flex items-center gap-2 min-w-0"><i data-lucide="' + (repo ? 'folder-git-2' : 'folder') + '" class="ui-ico ui-ico-sm text-sky-300 shrink-0"></i>' +
        '<span class="text-[14.5px] font-medium text-[#dce8ff] truncate">' + esc(name) + '</span></span>' +
        '<span class="proj-status' + badge + ' text-[12px] font-medium text-[#6aa6ff] shrink-0">Current</span>' +
        '</div>' +
        '<div class="project-last-worked">' + esc(projectLastWorked(p.last_active)) + '</div>' +
        acts + '</div>';
    }).join('<div class="glass-line mx-1 my-1"></div>') + newProjectButton();
    icons();
    // Coming back from a project's session list: restore the tab's own heading.
    try {
      if (typeof activeSidebarTab !== 'undefined' && activeSidebarTab === 'projects') {
        const heading = document.getElementById('sidebarListHeading');
        if (heading) heading.textContent = 'Projects';
      }
    } catch (e) { /* the design's tab state is optional */ }
    logLine('projects: ' + list.length + ' loaded');
  }
  window.refreshProjects = refreshProjects;

  function projectSessionRow(row) {
    const id = String(row.id || '');
    const title = String(row.title || row.name || id);
    const sub = String(row.subtitle || row.outcome || row.directory || '');
    const age = String(row.age || '');
    const conv = String(row.kind || '') === 'conversation';
    return '<div data-psession="' + escAttr(id) + '" data-title="' + escAttr(title) + '" ' +
      'class="sidebar-entry rounded-xl px-2.5 py-2.5 flex items-start gap-2.5 cursor-pointer">' +
      '<div class="w-8 h-8 rounded-lg bg-sky-500/15 flex items-center justify-center shrink-0 mt-0.5">' +
      '<i data-lucide="' + (conv ? 'message-square' : 'terminal') + '" class="w-4 h-4 text-sky-300"></i></div>' +
      '<div class="min-w-0 flex-1"><div class="flex items-center justify-between gap-1.5">' +
      '<span class="text-[12.5px] font-medium text-slate-200 truncate">' + esc(title) + '</span>' +
      '<span class="text-[11px] text-[#7d98c7] shrink-0">' + esc(age) + '</span></div>' +
      (sub ? '<p class="text-[11px] text-[#8fa8d6] truncate mt-0.5">' + esc(sub) + '</p>' : '') +
      '</div><button type="button" class="session-delete" data-delete-project-session="' + escAttr(id) + '" title="Delete project session" aria-label="Delete project session">×</button></div>';
  }

  async function openProject(id) {
    if (busy) { logLine('project click ignored: a turn is still running', 'amber'); return; }
    const p = projectById(id);
    curProject = String(id || '');
    const box = document.getElementById('projectsList');
    if (!box) return;
    box.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">Loading sessions\u2026</div>';
    const heading = document.getElementById('sidebarListHeading');
    if (heading) heading.textContent = p.name + ' \u00b7 sessions';
    const data = await bridgeCall('list_project_sessions', p.ids || String(id || ''), p.path || '');
    const rows = (data && data.sessions) || [];
    const back = '<button type="button" id="projectsBack" class="proj-pill-btn cursor-pointer mb-1" ' +
      'title="All projects"><i data-lucide="arrow-left" class="ui-ico ui-ico-xs"></i>' +
      '<span>All projects</span></button>';
    if (!rows.length) {
      box.innerHTML = back + '<div class="text-[12px] text-[#7d98c7] px-2 py-3">' +
        'No sessions in this project yet. Send a message in Code mode to start one.</div>';
      icons();
      logLine('project ' + p.name + ': no sessions', 'amber');
      return;
    }
    box.innerHTML = back + rows.map(projectSessionRow).join('<div class="glass-line mx-2 my-0.5"></div>');
    icons();
    logLine('project ' + p.name + ': ' + rows.length + ' session' + (rows.length === 1 ? '' : 's'));
    // The project's Default Session is what its card opens.
    const def = rows.find(r => /^default\s+session$/i.test(String(r.title || '').trim()));
    if (def) await openProjectSession(def.id, def.title || 'Default Session');
  }
  window.openProject = openProject;

  function markActiveSession(id) {
    document.querySelectorAll('[data-psession]').forEach(row => {
      row.classList.toggle('conv-item-active', String(row.dataset.psession || '') === String(id || ''));
    });
    document.querySelectorAll('#conversationList [data-session]').forEach(row => {
      row.classList.toggle('conv-item-active', String(row.dataset.session || '') === String(id || ''));
    });
  }

  async function deleteChat(name, title) {
    if (!name || !window.confirm('Delete chat session “' + (title || name) + '”? This cannot be undone.')) return;
    const result = await bridgeCall('delete_session', name);
    if (!result || !result.ok) { showToast((result && result.error) || 'Could not delete this session.'); return; }
    const active = document.querySelector('#conversationList [data-session].conv-item-active');
    if (active && active.dataset.session === name) await bridgeCall('new_session');
    await refreshSessions(); logLine('chat session deleted');
  }
  async function deleteProjectSession(id) {
    if (!id || !window.confirm('Delete this project session? This cannot be undone.')) return;
    const result = await bridgeCall('delete_project_session', id);
    if (!result || !result.ok) { showToast((result && result.error) || 'Could not delete this project session.'); return; }
    if (curProject) await openProject(curProject); else await refreshProjects();
    logLine('project session deleted');
  }
  function renameCurrentSession() {
    const active = document.querySelector('#conversationList [data-session].conv-item-active');
    if (!active) { showToast('Open a saved chat before renaming it.'); return; }
    const oldTitle = document.getElementById('mainSessionTitle')?.textContent || '';
    const title = window.prompt('Rename this chat', oldTitle);
    if (!title || !title.trim()) return;
    bridgeCall('rename_session', active.dataset.session, title.trim()).then(ok => {
      if (!ok) { showToast('Could not rename this chat.'); return; }
      setHeadings(title.trim()); refreshSessions(); logLine('chat renamed');
    });
  }
  function transcriptText() { const host = live(); return host ? host.innerText.trim() : ''; }
  async function copyTranscript() {
    const text = transcriptText(); if (!text) { showToast('This conversation is empty.'); return; }
    try { await navigator.clipboard.writeText(text); showToast('Conversation copied'); }
    catch (_) { showToast('Could not copy the conversation.'); }
  }
  function setCopyFeedback(button, label) {
    if (!button) return;
    clearTimeout(button._copyResetTimer);
    button.classList.add('is-copied');
    button.setAttribute('aria-label', 'Copied ' + label.toLowerCase());
    button.title = 'Copied';
    button.innerHTML = '<svg class="ui-ico ui-ico-sm copy-feedback-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>';
    button._copyResetTimer = setTimeout(() => {
      button.classList.remove('is-copied');
      button.setAttribute('aria-label', 'Copy ' + label.toLowerCase());
      button.title = 'Copy ' + label.toLowerCase();
      button.innerHTML = '<svg class="ui-ico ui-ico-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
    }, 1500);
  }
  async function copyUiText(text, label, button) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(text);
      else {
        const area = document.createElement('textarea'); area.value = text; area.style.position = 'fixed'; area.style.opacity = '0';
        document.body.appendChild(area); area.select(); const copied = document.execCommand('copy'); area.remove();
        if (!copied) throw new Error('copy failed');
      }
      setCopyFeedback(button, label);
      showToast(label + ' copied');
    } catch (_) { showToast('Could not copy ' + label.toLowerCase() + '.'); }
  }
  function styledResponseHtml(source) {
    const clone = source.cloneNode(true);
    clone.querySelectorAll('script,style,iframe,object,embed,form,button,[contenteditable]').forEach(node => node.remove());
    const styles = [
      ['p', 'margin:0 0 12px'], ['h1', 'margin:18px 0 8px;font-size:1.55em;font-weight:700;color:#eef5ff'],
      ['h2', 'margin:16px 0 7px;font-size:1.35em;font-weight:700;color:#eef5ff'],
      ['h3,h4', 'margin:14px 0 6px;font-size:1.15em;font-weight:650;color:#eef5ff'],
      ['ul,ol', 'margin:6px 0 12px;padding-left:24px'], ['li', 'margin:3px 0'],
      ['blockquote', 'margin:10px 0;padding:2px 12px;border-left:3px solid #5798ff;color:#a9c4ee'],
      ['a', 'color:#78baff;text-decoration:underline'],
      ['code', 'padding:2px 5px;border-radius:4px;background:#17294b;color:#c5ddff;font-family:ui-monospace,SFMono-Regular,Menlo,monospace'],
      ['pre', 'margin:10px 0;padding:12px;border:1px solid #263d67;border-radius:8px;background:#071226;color:#dbe7ff;white-space:pre-wrap;overflow-wrap:anywhere'],
      ['pre code', 'padding:0;background:transparent;color:inherit'],
      ['table', 'border-collapse:collapse;width:100%;margin:10px 0'],
      ['th,td', 'border:1px solid #38517c;padding:6px 9px;text-align:left'],
      ['hr', 'border:0;border-top:1px solid #38517c;margin:14px 0']
    ];
    styles.forEach(([selector, style]) => clone.querySelectorAll(selector).forEach(node => {
      node.style.cssText += ';' + style;
    }));
    clone.querySelectorAll('*').forEach(node => {
      Array.from(node.attributes).forEach(attr => {
        if (/^on/i.test(attr.name) || ((attr.name === 'href' || attr.name === 'src') && /^\s*javascript:/i.test(attr.value))) node.removeAttribute(attr.name);
      });
    });
    return '<div style="font:15px/1.65 -apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;color:#dbe7ff;overflow-wrap:anywhere">' + clone.innerHTML + '</div>';
  }
  async function copyResponseMarkup(button, source) {
    const plain = source.innerText.trim();
    if (!plain) return;
    const html = styledResponseHtml(source);
    async function copyRichFallback() {
      const holder = document.createElement('div');
      holder.contentEditable = 'true'; holder.setAttribute('aria-hidden', 'true'); holder.innerHTML = html;
      holder.style.cssText = 'position:fixed;left:-10000px;top:0;opacity:0;pointer-events:none';
      document.body.appendChild(holder);
      const selection = window.getSelection(), previous = [];
      if (selection) for (let i = 0; i < selection.rangeCount; i++) previous.push(selection.getRangeAt(i).cloneRange());
      const range = document.createRange(); range.selectNodeContents(holder);
      if (selection) { selection.removeAllRanges(); selection.addRange(range); }
      const copied = document.execCommand('copy');
      holder.remove();
      if (selection) { selection.removeAllRanges(); previous.forEach(oldRange => selection.addRange(oldRange)); }
      if (!copied) throw new Error('Rich clipboard unavailable');
    }
    try {
      if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
        try {
          await navigator.clipboard.write([new ClipboardItem({
            'text/html': new Blob([html], { type: 'text/html' }),
            'text/plain': new Blob([plain], { type: 'text/plain' })
          })]);
        } catch (_) { await copyRichFallback(); }
      } else {
        await copyRichFallback();
      }
      setCopyFeedback(button, 'response');
    } catch (_) {
      await copyUiText(plain, 'Response', button);
    }
  }
  function exportTranscript() {
    const text = transcriptText(); if (!text) { showToast('This conversation is empty.'); return; }
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob), a = document.createElement('a');
    a.href = url; a.download = ((document.getElementById('mainSessionTitle')?.textContent || 'freeda-chat').replace(/[^a-z0-9-_]+/gi, '-')) + '.txt';
    a.click(); URL.revokeObjectURL(url); showToast('Conversation exported as text');
  }

  async function openProjectSession(id, title) {
    if (busy || !id) return;
    const p = projectById(curProject);
    logLine('open session: ' + (title || id));
    const data = await bridgeCall('open_project_session', String(id), p.path || '');
    if (!data || !data.ok) {
      const why = (data && data.error) || 'Could not open that session.';
      if (typeof showToast === 'function') showToast(why);
      logLine('open failed: ' + why, 'rose');
      return;
    }
    configureTranscript(data);
    renderItems(data.items || []);
    attachRecoveryToLatestTurn();
    reconcileLatestRenderedTurn();
    setHeadings(title || (data.session && data.session.title) || String(id));
    markActiveSession(id);
    refreshModelInfo();
  }
  window.openProjectSession = openProjectSession;

  // Keep the chat presentation from the design: prompt bubble, Freeda header,
  // and three foldable sections for thought process, tool calls and response.
  const toolCards = Object.create(null);
  const liveParts = Object.create(null);
  let renderedItems = [], transcriptSession = '', transcriptCursor = 0, transcriptHasMore = false, transcriptLoading = false;
  let compactNode = null, compactRaw = '';
  let activeTurnPrompt = '';
  let activeTurnStartedAt = 0;
  let liveCompletionPollTimer = 0;
  let pendingPromptDetails = { injected_prompt: '', system_prompt: '', system_note: 'Prompt details were not saved for this earlier turn.' };
  function promptDisclosureMarkup() {
    return '<details class="prompt-disclosure" data-prompt-disclosure><summary><i data-lucide="shield-ellipsis" class="ui-ico ui-ico-sm text-sky-300"></i>' +
      '<span>System &amp; injected prompts</span><i data-lucide="chevron-down" class="ui-ico ui-ico-sm text-slate-400 fold-chevron"></i></summary>' +
      '<div class="prompt-disclosure-body"><section><h4>System prompt</h4><p class="prompt-system-note"></p><pre class="prompt-system-text"></pre></section>' +
      '<section><h4>Injected context</h4><pre class="prompt-injected-text"></pre></section></div></details>';
  }
  function updatePromptDisclosure(detail) {
    const current = cur && cur.root ? cur.root.previousElementSibling : null;
    const cards = Array.from(document.querySelectorAll('#liveMessages > [data-prompt-disclosure]'));
    const card = current && current.matches('[data-prompt-disclosure]') ? current : cards[cards.length - 1];
    pendingPromptDetails = Object.assign({}, pendingPromptDetails || {}, detail || {});
    if (!card) return;
    detail = detail || {};
    card.querySelector('.prompt-system-note').textContent = String(detail.system_note || detail.system_label || '');
    card.querySelector('.prompt-system-text').textContent = String(detail.system_prompt || 'Not available for this turn.');
    card.querySelector('.prompt-injected-text').textContent = String(detail.injected_prompt || detail.injected_note || 'No additional context was recorded.');
  }
  function sectionMarkup(key, title, icon, initiallyOpen) {
    // Keep thought history and final answers at their full natural height.
    // Only auxiliary sections keep the compact scrolling limit.
    const bodyStyle = (key === 'thoughts' || key === 'response') ? '' : ' style="max-height:260px;"';
    return '<section class="fold-section trace-section' + (initiallyOpen ? '' : ' collapsed') + '" data-chat-section="' + key + '">' +
      '<button type="button" onclick="toggleFold(this)" class="py-1 inline-flex items-center gap-2 text-left group cursor-pointer">' +
      '<i data-lucide="' + icon + '" class="ui-ico ui-ico-sm text-sky-300"></i>' +
      '<span class="text-[13px] font-medium text-slate-100 group-hover:text-white">' + title + '</span>' +
      '<span class="section-count text-[12px] text-[#7d98c7] font-mono"></span>' +
      '<i data-lucide="chevron-down" class="ui-ico ui-ico-sm text-slate-400 group-hover:text-sky-300 fold-chevron"></i></button>' +
      '<div class="fold-body mt-2.5 pl-1" data-chat-body="' + key + '"' + bodyStyle + '></div></section>';
  }
  function ensureTurn() {
    if (cur) return cur;
    const host = mount(); if (!host) return null;
    host.insertAdjacentHTML('beforeend', promptDisclosureMarkup());
    host.insertAdjacentHTML('beforeend',
      '<div class="flex items-start gap-3.5" data-assistant-turn="1">' +
      '<div class="w-9 h-9 rounded-full freeda-star-badge flex items-center justify-center shrink-0 mt-0.5 overflow-hidden"><img class="freeda-avatar-img" src="' + escAttr(window.FREEDA_AVATAR || '') + '" alt="Freeda"></div>' +
      '<div class="assistant-turn-content flex-1 min-w-0 space-y-4">' +
      '<div class="flex items-center gap-2.5"><span class="text-[14px] font-semibold text-white">Freeda</span>' +
      '<span class="thinking-pill turn-status-wrap hidden px-2.5 py-0.5 rounded-full text-[11.5px] font-medium inline-flex items-center gap-1.5"><i data-lucide="sparkles" class="ui-ico ui-ico-xs text-purple-300"></i><span class="turn-status">Thinking…</span></span>' +
      '<i data-lucide="loader-circle" class="w-4 h-4 text-sky-300 spin-dots turn-spinner hidden"></i></div>' +
      sectionMarkup('thoughts', 'Thought process', 'sparkles', false) +
      '<section class="fold-section trace-section collapsed" data-chat-section="tools"><button type="button" onclick="toggleFold(this)" class="py-1 inline-flex items-center gap-2 text-left group cursor-pointer">' +
      '<span class="w-4 h-4 rounded-full bg-emerald-400/20 border border-emerald-400/60 flex items-center justify-center text-emerald-300"><i data-lucide="check" class="ui-ico ui-ico-xs"></i></span>' +
      '<span class="text-[13px] font-medium text-slate-100 group-hover:text-white">Tool calls</span><span class="section-count text-[12px] text-[#7d98c7] font-mono"></span>' +
      '<i data-lucide="chevron-down" class="ui-ico ui-ico-sm text-slate-400 group-hover:text-sky-300 fold-chevron"></i></button><div class="fold-body mt-2 pl-6 space-y-2" data-chat-body="tools"></div></section>' +
      '<div class="turn-response-body hidden" data-chat-body="response"></div>' +
      '<div class="flex items-center justify-between gap-3 pt-0.5 chat-turn-footer"><div class="flex items-center gap-0.5 response-actions">' +
      '<button type="button" data-response-feedback="up" aria-label="Helpful response" aria-pressed="false" class="response-action" title="Helpful"><i data-lucide="thumbs-up" class="ui-ico ui-ico-sm"></i></button>' +
      '<button type="button" data-response-feedback="down" aria-label="Unhelpful response" aria-pressed="false" class="response-action" title="Not helpful"><i data-lucide="thumbs-down" class="ui-ico ui-ico-sm"></i></button>' +
      '<button type="button" class="response-action" title="Copy response" aria-label="Copy response" data-copy-response><i data-lucide="copy" class="ui-ico ui-ico-sm"></i></button>' +
      '<button type="button" class="response-action" title="Share response" aria-label="Share response" data-share-response><i data-lucide="external-link" class="ui-ico ui-ico-sm"></i></button>' +
      '</div><div class="flex flex-wrap items-center justify-end gap-x-2.5 gap-y-1 text-[11.5px] text-[#8fa8d6] font-medium"><span class="turn-model truncate" data-turn-model title="Model used">—</span><span class="turn-response-time" data-turn-time hidden></span><span class="inline-flex items-center gap-1"><i data-lucide="zap" class="ui-ico ui-ico-xs text-sky-400/80"></i><span data-turn-tps>— tok/s</span></span></div></div>' +
      '</div></div>');
    const root = host.lastElementChild;
    const disclosure = root.previousElementSibling;
    disclosure.querySelector('.prompt-system-note').textContent = String(pendingPromptDetails.system_note || '');
    disclosure.querySelector('.prompt-system-text').textContent = String(pendingPromptDetails.system_prompt || 'Not recorded for this earlier turn.');
    disclosure.querySelector('.prompt-injected-text').textContent = String(pendingPromptDetails.injected_prompt || pendingPromptDetails.injected_note || 'No additional context was recorded.');
    pendingPromptDetails = { injected_prompt: '', system_prompt: '', system_note: 'Prompt details were not saved for this earlier turn.' };
    const thoughtBody = root.querySelector('[data-chat-body="thoughts"]');
    thoughtBody.innerHTML = '<div class="timeline-list space-y-2 text-[12.5px] text-[#b9cdef]"></div>';
    cur = { root, thoughts: thoughtBody.firstElementChild, tools: root.querySelector('[data-chat-body="tools"]'),
      response: root.querySelector('[data-chat-body="response"]'), thoughtSteps: 0, toolCount: 0, thoughtCount: root.querySelector('[data-chat-section="thoughts"] .section-count'),
      toolCountLabel: root.querySelector('[data-chat-section="tools"] .section-count'),
      status: root.querySelector('.turn-status'), spinner: root.querySelector('.turn-spinner'), finalText: null,
      replaceResponseOnNextText: false };
    icons(); scroll();
    return cur;
  }
  function addThought(text, icon) {
    const turn = activityTurn(); if (!turn) return null;
    const node = document.createElement('div'); node.className = 'timeline-step chat-markdown';
    if (icon && icon !== 'sparkles') node.dataset.eventIcon = icon;
    node.innerHTML = mdRender(String(text || ''));
    turn.thoughts.appendChild(node); incrementThoughtCount(turn);
    scroll(); return node;
  }
  function addThoughtBlock(text, label, icon) {
    const turn = activityTurn(); if (!turn) return null;
    const detail = document.createElement('details'); detail.className = 'trace-thought';
    const preview = String(text || '').replace(/\s+/g, ' ').slice(0, 96);
    detail.innerHTML = '<summary><i data-lucide="' + (icon || 'brain') + '" class="ui-ico ui-ico-sm text-sky-300/90"></i><span>' + esc(label || 'Reasoning') + '</span><span class="trace-thought-preview">' + esc(preview) + '</span><i data-lucide="chevron-down" class="ui-ico ui-ico-xs text-slate-500 fold-chevron"></i></summary><div class="trace-thought-body chat-markdown"></div>';
    detail.querySelector('.trace-thought-body').innerHTML = mdRender(String(text || ''));
    turn.thoughts.appendChild(detail); incrementThoughtCount(turn);
    icons(); scroll(); return detail;
  }
  function redactEventValue(value, depth) {
    if (depth > 5) return '[nested data omitted]';
    if (Array.isArray(value)) return value.slice(0, 40).map(v => redactEventValue(v, depth + 1));
    if (!value || typeof value !== 'object') return value;
    const clean = {};
    for (const [key, item] of Object.entries(value)) {
      if (/api.?key|secret|token|password|authorization|credential/i.test(key)) clean[key] = '[redacted]';
      else clean[key] = redactEventValue(item, depth + 1);
    }
    return clean;
  }
  function addEventBlock(eventName, payload, step) {
    payload = redactEventValue(payload || {}, 0);
    const summary = payload.label || payload.title || payload.message || payload.detail || eventName || 'Event';
    const detail = document.createElement('details'); detail.className = 'trace-thought trace-event';
    // A step is a folded content block (route, model, notice, session, ...).
    // The UI-only rows (turn start/finish, status, mode, compaction, ...) still
    // render in Thought process but carry data-step="0" so they are not counted,
    // matching the way mobile counts the journal's fold blocks.
    if (step === false) detail.dataset.step = '0';
    const serialized = JSON.stringify(payload, null, 2);
    detail.innerHTML = '<summary><i data-lucide="activity" class="ui-ico ui-ico-sm text-sky-300/90"></i><span>' + esc(String(summary)) + '</span><span class="trace-thought-preview">' + esc(String(eventName || 'event')) + '</span><i data-lucide="chevron-down" class="ui-ico ui-ico-xs text-slate-500 fold-chevron"></i></summary><pre class="trace-thought-body trace-code">' + esc(serialized) + '</pre>';
    const turn = activityTurn(); if (!turn) return null;
    delete liveParts['chat-reasoning'];   // a non-reasoning block ends the reasoning segment
    turn.thoughts.appendChild(detail); incrementThoughtCount(turn);
    icons(); scroll(); return detail;
  }
  function addTurnErrorFold(root, message) {
    if (!root) return null;
    const prior = root.querySelector('.improved-turn-error');
    if (prior) prior.remove();
    const fold = document.createElement('details');
    fold.className = 'improved-turn-error';
    const summary = document.createElement('summary');
    summary.innerHTML = '<i data-lucide="circle-alert" class="ui-ico ui-ico-sm"></i><span>Error Details</span><i data-lucide="chevron-down" class="ui-ico ui-ico-xs fold-chevron"></i>';
    const body = document.createElement('pre');
    body.className = 'improved-turn-error__body';
    body.textContent = String(message || 'Freeda could not finish this turn.');
    fold.append(summary, body);
    const content = root.querySelector('.assistant-turn-content') || root;
    content.appendChild(fold);
    icons(); scroll();
    return fold;
  }
  function incrementThoughtCount(turn) {
    // Count only step blocks (reasoning / narration / content events); skip the
    // UI-only rows marked data-step="0" so the desktop count matches mobile.
    const count = turn.thoughts
      ? Array.from(turn.thoughts.children).filter((n) => n.dataset.step !== '0').length
      : 0;
    if (turn.thoughtCount) turn.thoughtCount.textContent = '• ' + count + (count === 1 ? ' step' : ' steps');
  }
  // One canonical step count for every surface (decision 0146): the journal
  // fold's non-tool blocks, counting the answer text too. This mirrors
  // live_turn.fold_step_count so the desktop and the phone cannot drift.
  function countFoldSteps(blocks) {
    let n = 0;
    for (const b of (blocks || [])) {
      const k = String((b && b.kind) || '');
      if (k === 'tool') continue;
      if ((k === 'reasoning' || k === 'text' || k === 'narration') &&
          !String((b && b.text) || '').trim()) continue;
      n += 1;
    }
    return n;
  }
  function stepCountFor(snap) {
    if (!snap) return null;
    if (typeof snap.step_count === 'number') return snap.step_count;
    if (Array.isArray(snap.blocks) && snap.blocks.length) return countFoldSteps(snap.blocks);
    return null;
  }
  function applyStepLabel(labelEl, snap) {
    if (!labelEl) return;
    const n = stepCountFor(snap);
    if (n === null || n <= 0) return;
    labelEl.textContent = '• ' + n + (n === 1 ? ' step' : ' steps');
  }
  // A finished turn's step count comes from the journal fold, not the live DOM
  // estimate (which misses the answer text and resume/retry blocks). Reads the
  // bridge snapshot and retries briefly while the last events land.
  async function reconcileThoughtCount(turn) {
    if (!turn || !turn.thoughtCount) return;
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const snap = await bridgeCall('live_turn_snapshot');
        if (stepCountFor(snap) !== null) { applyStepLabel(turn.thoughtCount, snap); return; }
      } catch (e) { /* keep the live estimate */ }
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
  }
  // After a conversation is loaded from its persisted blocks, the newest
  // finished turn still takes its step count from the journal fold, so a
  // restart does not show the conversation's smaller block count instead.
  async function reconcileLatestRenderedTurn() {
    const turns = document.querySelectorAll('[data-assistant-turn="1"]');
    const last = turns.length ? turns[turns.length - 1] : null;
    if (!last) return;
    try {
      const snap = await bridgeCall('live_turn_snapshot');
      if (!snap || snap.status === 'active') return;
      applyStepLabel(last.querySelector('[data-chat-section="thoughts"] .section-count'), snap);
    } catch (e) { /* leave the persisted count */ }
  }
  function activityTurn() {
    if (cur) return cur;
    const host = live(); if (!host) return null;
    const roots = Array.from(host.querySelectorAll(':scope > [data-assistant-turn]'));
    const root = roots[roots.length - 1];
    const last = host.lastElementChild;
    if (root && last === root) {
      const body = root.querySelector('[data-chat-body="thoughts"]');
      return {
        root,
        thoughts: body && body.firstElementChild,
        thoughtCount: root.querySelector('[data-chat-section="thoughts"] .section-count'),
        tools: root.querySelector('[data-chat-body="tools"]'),
        toolCountLabel: root.querySelector('[data-chat-section="tools"] .section-count'),
      };
    }
    return ensureTurn();
  }
  function toolCard(item, running) {
    item = item || {};
    const turn = activityTurn(); if (!turn) return null;
    const id = String(item.id || ('hist-' + Date.now() + Math.random()));
    const name = String(item.name || item.label || item.title || 'Tool call');
    const detail = document.createElement('details'); detail.className = 'trace-tool'; detail.dataset.toolId = id;
    const summary = document.createElement('summary'); summary.className = 'flex items-center justify-between gap-3 text-[12.5px] py-1';
    const briefValue = item.summary || item.query || item.url || item.prompt || item.detail || item.title || item.args || {};
    const brief = typeof briefValue === 'string' ? briefValue : JSON.stringify(briefValue);
    const toolIcon = /(search|exa)/i.test(name) ? 'search' : /(fetch|web|http)/i.test(name) ? 'globe-2' : /(memory|recall)/i.test(name) ? 'database' : 'wrench';
    summary.innerHTML = '<span class="flex items-center gap-2.5 min-w-0 flex-1"><i data-lucide="' + toolIcon + '" class="ui-ico ui-ico-sm text-sky-300/80 shrink-0"></i>' +
      '<span class="font-mono text-sky-200 font-medium w-28 shrink-0 tool-name">' + esc(name) + '</span><span class="text-[#9cb4df] truncate tool-brief">' + esc(brief.slice(0, 100)) + '</span></span>' +
      '<span class="flex items-center gap-3 shrink-0"><span class="text-[11.5px] font-medium tool-state ' + (running ? 'text-sky-300' : item.error ? 'text-rose-300' : 'text-emerald-400') + '">' + (running ? 'Running' : item.error ? 'Failed' : 'Success') + '</span>' +
      '<span class="font-mono text-[11.5px] text-[#7d98c7] w-8 text-right tool-time">' + (item.ms == null ? '' : (Number(item.ms) >= 1000 ? (Number(item.ms) / 1000).toFixed(1) + 's' : item.ms + 'ms')) + '</span><i data-lucide="chevron-down" class="ui-ico ui-ico-xs text-slate-400"></i></span>';
    detail.appendChild(summary);
    const body = document.createElement('div'); body.className = 'tool-detail ml-6 pl-3 border-l border-sky-400/20 space-y-1.5';
    const args = document.createElement('details'); args.className = 'trace-nested';
    args.innerHTML = '<summary>Arguments</summary><pre class="trace-code"></pre>';
    args.querySelector('pre').textContent = typeof item.args === 'string' ? item.args : JSON.stringify(item.args || {}, null, 2);
    const output = document.createElement('details'); output.className = 'trace-nested';
    output.innerHTML = '<summary>Output</summary><pre class="trace-code"></pre>';
    output.querySelector('pre').textContent = running ? 'Waiting for the tool to finish…' : String(item.result || item.output || '(empty result)');
    body.append(args, output); detail.appendChild(body); turn.tools.appendChild(detail);
    const toolCount = turn.tools ? turn.tools.children.length : 0;
    if (turn.toolCountLabel) turn.toolCountLabel.textContent = '• ' + toolCount;
    toolCards[id] = { el: detail, args: args.querySelector('pre'), output: output.querySelector('pre'), state: summary.querySelector('.tool-state'), time: summary.querySelector('.tool-time'), brief: summary.querySelector('.tool-brief') };
    icons(); scroll(); return detail;
  }
  function renderItems(items, target) {
    transcriptTarget = target || null;
    clearDemo();
    const host = live();
    if (host) host.innerHTML = '';
    renderedItems = Array.isArray(items) ? items.slice() : [];
    cur = null;
    for (const k of Object.keys(toolCards)) delete toolCards[k];
    for (const k of Object.keys(liveParts)) delete liveParts[k];
    const rows = Array.isArray(items) ? items : [];
    const wasBatchRendering = batchRendering;
    batchRendering = true;
    try { for (let index = 0; index < rows.length; index++) {
      const item = rows[index];
      const kind = String((item && item.kind) || '');
      if (kind === 'user') {
        if (cur) endAssistant(true);
        appendUser(item.text || '', item.files || [], false, item.id || '', item.prompt_details); cur = null; continue;
      }
      if (kind === 'assistant') {
        let narration = false;
        for (let next = index + 1; next < rows.length && String((rows[next] && rows[next].kind) || '') !== 'user'; next++) {
          if (['assistant', 'reasoning', 'tool', 'error'].includes(String((rows[next] && rows[next].kind) || ''))) { narration = true; break; }
        }
        // An assistant text part with later activity before the next prompt is
        // narration: keep it in Thought process (narration retention plan),
        // rather than dropping it, so history shows every progress line in order.
        if (narration) { addThoughtBlock(item.text || '', item.label || 'Narration', 'message-square-text'); continue; }
        const turn = ensureTurn(); if (!turn) continue;
        appendText(item.text || '');
        if (item.turn_meta) setTurnMetrics(turn, item.turn_meta);
        if (item.key) liveParts[String(item.key)] = { kind: 'text', raw: String(item.text || ''), el: turn.finalText, final: true };
      } else if (kind === 'reasoning') {
        const step = addThoughtBlock(item.text || '', 'Reasoning', 'brain');
        if (item.key) liveParts[String(item.key)] = { kind: 'reason', raw: String(item.text || ''), el: step, final: true };
      } else if (kind === 'narration') addThoughtBlock(item.text || '', item.label || 'Narration', 'message-square-text');
      else if (kind === 'tool') toolCard(item, false);
      else if (kind === 'error') {
        const turn = ensureTurn();
        if (turn) {
          addTurnErrorFold(turn.root, item.message || item.error || item.label || 'Freeda could not finish this turn.');
          endAssistant(false);
        }
      }
      else addEventBlock(kind || 'event', item);
    } } finally { batchRendering = wasBatchRendering; }
    if (cur) endAssistant(true);
    renderRelatedResources(renderedItems);
    renderOlderControl();
    icons();
    if (!target) scrollToLatest(); else scroll();
    restoreResponseFeedback(host);
    transcriptTarget = null;
  }

  function prependOlderItems(items) {
    const host = live(); if (!host) return;
    const saved = { cur, busy, renderedItems, pendingPromptDetails, compactNode, compactRaw,
      toolCards: Object.assign(Object.create(null), toolCards),
      liveParts: Object.assign(Object.create(null), liveParts) };
    const scratch = document.createElement('div');
    renderItems(items, scratch);
    const olderControl = scratch.querySelector('#loadOlderTurns');
    if (olderControl) olderControl.remove();
    const fragment = document.createDocumentFragment();
    while (scratch.firstChild) fragment.appendChild(scratch.firstChild);
    const firstReloadedTurn = fragment.firstElementChild;
    transcriptTarget = null;
    cur = saved.cur; busy = saved.busy; renderedItems = saved.renderedItems;
    pendingPromptDetails = saved.pendingPromptDetails;
    compactNode = saved.compactNode; compactRaw = saved.compactRaw;
    for (const key of Object.keys(toolCards)) delete toolCards[key];
    Object.assign(toolCards, saved.toolCards);
    for (const key of Object.keys(liveParts)) delete liveParts[key];
    Object.assign(liveParts, saved.liveParts);
    host.insertBefore(fragment, host.firstChild);
    renderedItems = items.concat(renderedItems);
    renderRelatedResources(renderedItems);
    renderOlderControl(); icons();
    alignNodeToTop(firstReloadedTurn);
  }

  function renderRelatedResources(items) {
    const heading = Array.from(document.querySelectorAll('h2')).find(el => el.textContent.trim() === 'Related resources');
    const section = heading && heading.closest('.fold-section');
    const body = section && section.querySelector('.fold-body');
    if (!body) return;
    const seen = new Set();
    const files = [];
    for (const item of (Array.isArray(items) ? items : [])) {
      if (!item || item.kind !== 'user' || !Array.isArray(item.files)) continue;
      for (const file of item.files) {
        const path = String((file && (file.path || file.name)) || '').trim();
        if (!path || seen.has(path)) continue;
        seen.add(path); files.push({ name: String(file.name || path.split('/').pop() || path), path });
      }
    }
    const rows = files.map(file => '<button type="button" data-related-file="' + escAttr(file.path) + '" ' +
      'class="w-full flex items-center gap-2.5 text-left text-slate-200 hover:text-white py-1 px-1.5 rounded-lg hover:bg-sky-400/10">' +
      '<i data-lucide="file-text" class="w-4 h-4 text-sky-300 shrink-0"></i><span class="truncate">' + esc(file.name) + '</span></button>').join('');
    body.innerHTML = '<div class="text-[11.5px] text-[#7d98c7]">' + files.length + ' attached file' + (files.length === 1 ? '' : 's') + '</div>' +
      (rows || '<div class="text-[11px] text-[#7d98c7]">Files attached to prompts in this conversation will appear here.</div>');
    icons();
  }

  function configureTranscript(data) {
    const session = data && data.session ? data.session : {};
    const nextSession = String(session.id || (data && data.name ? 'chat:' + data.name : ''));
    if (nextSession !== transcriptSession) {
      restoredLiveTurnId = ''; restoredLiveSeq = 0; restoredPrompt = '';
      latestTurnUnseen = false;
    }
    transcriptSession = nextSession;
    transcriptCursor = Number(data && data.cursor) || 0;
    transcriptHasMore = !!(data && data.has_more);
    renderOlderControl();
  }
  function ensureFeedbackIdentity(turn) {
    if (!turn || !turn.root) return '';
    if (turn.root.dataset.feedbackId) return turn.root.dataset.feedbackId;
    const disclosure = turn.root.previousElementSibling;
    const promptRow = disclosure && disclosure.previousElementSibling;
    const prompt = promptRow && promptRow.querySelector('.neon-card');
    const promptText = prompt ? prompt.innerText.trim() : '';
    const responseText = turn.finalText ? String(turn.finalText.dataset.rawMarkdown || '') : '';
    const time = Number(turn.root.dataset.responseAt || 0);
    let hash = 2166136261;
    const source = transcriptSession + '\n' + (time ? String(time) : promptText + '\n' + responseText);
    for (let i = 0; i < source.length; i++) { hash ^= source.charCodeAt(i); hash = Math.imul(hash, 16777619); }
    const id = (transcriptSession || 'current') + ':' + (time ? String(time) : (hash >>> 0).toString(16));
    turn.root.dataset.feedbackId = id.slice(0, 760);
    return turn.root.dataset.feedbackId;
  }
  async function restoreResponseFeedback(host) {
    if (!host) return;
    const turns = Array.from(host.querySelectorAll('[data-assistant-turn]'));
    const ids = turns.map(root => ensureFeedbackIdentity({ root, finalText: root.querySelector('[data-chat-body="response"] > .chat-markdown') })).filter(Boolean);
    if (!ids.length) return;
    const ratings = await bridgeCall('get_response_feedback', ids);
    if (!ratings || typeof ratings !== 'object') return;
    for (const root of turns) {
      const rating = ratings[root.dataset.feedbackId];
      if (!rating) continue;
      root.querySelectorAll('[data-response-feedback]').forEach(button =>
        button.setAttribute('aria-pressed', button.dataset.responseFeedback === rating ? 'true' : 'false'));
    }
  }
  function renderOlderControl() {
    const host = live(); if (!host) return;
    const old = document.getElementById('loadOlderTurns'); if (old) old.remove();
    if (!transcriptHasMore || !transcriptSession) return;
    const btn = document.createElement('button'); btn.id = 'loadOlderTurns'; btn.type = 'button';
    btn.className = 'older-turns-btn'; btn.textContent = transcriptLoading ? 'Loading earlier messages…' : 'Load earlier messages';
    btn.onclick = loadOlderTranscript; host.insertBefore(btn, host.firstChild);
  }
  async function loadOlderTranscript() {
    if (transcriptLoading || !transcriptSession || !transcriptHasMore) return;
    transcriptLoading = true; renderOlderControl();
    const host = live();
    const data = await bridgeCall('load_transcript_page', transcriptSession, transcriptCursor);
    transcriptLoading = false;
    if (!data || !data.ok) { showToast((data && data.error) || 'Could not load earlier messages.'); renderOlderControl(); return; }
    const older = Array.isArray(data.items) ? data.items : [];
    if (!older.length) transcriptHasMore = false;
    transcriptCursor = Number(data.cursor) || transcriptCursor;
    transcriptHasMore = !!data.has_more && older.length > 0;
    prependOlderItems(older);
  }

  function paintSnapshotBlock(block, lastTextIndex) {
    const kind = String((block && block.kind) || '');
    if (kind === 'text') {
      // Only the final text part is the answer. Every earlier part is retained
      // as narration in Thought process instead of being dropped (narration
      // retention plan): a tool or thought between two parts must not erase the
      // part before it.
      if (block._index === lastTextIndex) appendText(String(block.text || ''));
      else addThoughtBlock(String(block.text || ''), 'Narration', 'message-square-text');
    } else if (kind === 'reasoning') addThoughtBlock(String(block.text || ''), 'Reasoning', 'brain');
    else if (kind === 'tool') toolCard({ id: 'snapshot-' + Math.random().toString(36).slice(2),
      name: block.name, args: block.args || {}, result: block.result || '', error: !!block.error }, false);
    else addEventBlock(block.name || kind || 'event', block.data || {});
  }
  function renderLiveSnapshot(snapshot) {
    if (!snapshot || !snapshot.id) return;
    const sameRestoredTurn = restoredLiveTurnId === String(snapshot.id);
    if (cur && cur.root && cur.root.dataset.liveTurnId === String(snapshot.id)) {
      const root = cur.root, disclosure = root.previousElementSibling;
      cur = null; busy = false;
      if (disclosure && disclosure.matches('[data-prompt-disclosure]')) disclosure.remove();
      root.remove();
    } else if (cur) {
      // A separately restored live turn must not replace an already visible local turn.
      scrollToLatest(); return;
    }
    if (!sameRestoredTurn) {
      restoredLiveTurnId = String(snapshot.id);
      restoredPrompt = String(snapshot.prompt || '');
      if (restoredPrompt) {
        const host = live();
        const lastPrompt = host && Array.from(host.children).reverse()
          .map(node => node.querySelector('.neon-card'))
          .find(node => node && node.closest('.flex-row-reverse'));
        if (!lastPrompt || lastPrompt.innerText.trim() !== restoredPrompt.trim()) appendUser(restoredPrompt, [], false);
      }
    }
    const turn = ensureTurn(); if (!turn) return;
    turn.root.dataset.liveTurnId = restoredLiveTurnId;
    const blocks = Array.isArray(snapshot.blocks) ? snapshot.blocks.slice() : [];
    let lastTextIndex = -1;
    blocks.forEach((block, index) => { if (block && block.kind === 'text') lastTextIndex = index; });
    blocks.forEach((block, index) => paintSnapshotBlock(Object.assign({}, block, { _index: index }), lastTextIndex));
    if (!blocks.length) {
      if (snapshot.reasoning) addThoughtBlock(String(snapshot.reasoning), 'Reasoning', 'brain');
      if (snapshot.stream) appendText(String(snapshot.stream));
    }
    const status = String(snapshot.status || 'active');
    if (status === 'active') {
      busy = true;
      if (turn.status) turn.status.textContent = String((snapshot.activity && snapshot.activity.label) || 'Working…');
      if (turn.spinner) turn.spinner.classList.remove('hidden');
      turn.root.querySelector('.turn-status-wrap')?.classList.remove('hidden');
    } else {
      addEventBlock(status === 'complete' ? 'turn complete' : 'turn ended', {
        status, error: snapshot.error || '', note: snapshot.note || '' });
      endAssistant(status === 'complete');
    }
    restoredLiveSeq = Number(snapshot.seq || 0);
    lastUiProgressAt = Date.now();
    latestTurnUnseen = false;
    icons(); scrollToLatest(); paintLatestButton();
  }
  function snapshotMatchesCurrentTurn(snapshot, turn) {
    if (!snapshot || !turn || cur !== turn) return false;
    const expected = String(activeTurnPrompt || '').trim().toLocaleLowerCase();
    const actual = String(snapshot.prompt || '').trim().toLocaleLowerCase();
    if (expected && actual && !actual.includes(expected) && !expected.includes(actual)) return false;
    const updatedAt = Number(snapshot.updated_at || snapshot.started_at || 0) * 1000;
    return !activeTurnStartedAt || !updatedAt || updatedAt >= activeTurnStartedAt - 2000;
  }
  function finalReplyFromSnapshot(snapshot) {
    const reply = String(snapshot && snapshot.reply || '');
    if (reply.trim()) return reply;
    const blocks = Array.isArray(snapshot && snapshot.blocks) ? snapshot.blocks : [];
    for (let i = blocks.length - 1; i >= 0; i--) {
      const text = String(blocks[i] && blocks[i].text || '');
      if (blocks[i] && blocks[i].kind === 'text' && text.trim()) return text;
    }
    return '';
  }
  function restoreFinalReply(turn, snapshot) {
    const reply = finalReplyFromSnapshot(snapshot);
    if (!reply || !turn || cur !== turn) return;
    const existing = String(turn.finalText && turn.finalText.dataset.rawMarkdown || '').trim();
    if (existing === reply) return;
    if (turn.replaceResponseOnNextText && existing) retireResponseToNarration(turn);
    if (turn.finalText) {
      turn.finalText.dataset.rawMarkdown = reply;
      turn.finalText.innerHTML = mdRender(reply);
      turn.response.classList.remove('hidden');
      turn.replaceResponseOnNextText = false;
      scroll();
    } else appendText(reply);
  }
  async function settleAssistantFromBridge(turn, explicitDone) {
    if (!turn || cur !== turn) return;
    let snapshot = null;
    try { snapshot = await bridgeCall('live_turn_snapshot'); } catch (e) { /* retry on next poll */ }
    if (cur !== turn) return;
    const matches = snapshotMatchesCurrentTurn(snapshot, turn);
    const status = matches ? String(snapshot.status || 'idle') : 'idle';
    if (matches && ['complete', 'error', 'stopped'].includes(status)) {
      if (status === 'complete') restoreFinalReply(turn, snapshot);
      if (status === 'error' && !turn.root.querySelector('.improved-turn-error'))
        addTurnErrorFold(turn.root, snapshot.error || 'Freeda could not finish this turn.');
      addEventBlock(status === 'complete' ? 'turn complete' : 'turn ended', {
        status, error: snapshot.error || '', note: snapshot.note || '' }, false);
      await reconcileThoughtCount(turn);
      if (cur !== turn) return;
      this.setState('idle'); endAssistant(status === 'complete');
      activeTurnPrompt = ''; activeTurnStartedAt = 0;
      latestTurnUnseen = false; paintLatestButton(); refreshSessions(); refreshModelInfo();
      return;
    }
    if (explicitDone) {
      // WorkspaceApi emits `done` only after its durable finish call. If the
      // snapshot is temporarily unavailable, preserve the streamed answer and
      // close from that finalization event rather than leaving a dead spinner.
      restoreFinalReply(turn, matches ? snapshot : null);
      await reconcileThoughtCount(turn);
      if (cur === turn) {
        addEventBlock('turn complete', { status: 'done' }, false);
        this.setState('idle'); endAssistant(true);
        activeTurnPrompt = ''; activeTurnStartedAt = 0;
        latestTurnUnseen = false; paintLatestButton(); refreshSessions(); refreshModelInfo();
      }
      return;
    }
    if (turn.status) turn.status.textContent = 'Finishing…';
    if (!liveCompletionPollTimer && cur === turn) {
      liveCompletionPollTimer = window.setTimeout(() => {
        liveCompletionPollTimer = 0;
        settleAssistantFromBridge.call(this, turn, false);
      }, 900);
    }
  }
  async function refreshLatestTurn() {
    const button = document.getElementById('latestTurnButton');
    if (button) button.classList.add('is-refreshing');
    try {
      if (latestTurnUnseen) {
        const snapshot = await bridgeCall('live_turn_snapshot');
        if (snapshot && snapshot.id && snapshot.status === 'active' &&
            (!busy || (restoredLiveTurnId && restoredLiveTurnId === String(snapshot.id)))) {
          renderLiveSnapshot(snapshot);
        }
      }
      scrollToLatest();
    } finally {
      if (button) button.classList.remove('is-refreshing');
      paintLatestButton();
    }
  }
  async function pollLiveTurnForButton() {
    if (!HAS_PY()) return;
    const snapshot = await bridgeCall('live_turn_snapshot');
    const active = snapshot && snapshot.id && snapshot.status === 'active';
    const renderedLocally = !!(active && busy && cur && !restoredLiveTurnId);
    const renderedSnapshot = !!(active && busy && cur && restoredLiveTurnId === String(snapshot.id));
    if (renderedLocally && cur && cur.root) {
      restoredLiveTurnId = String(snapshot.id);
      cur.root.dataset.liveTurnId = restoredLiveTurnId;
      restoredLiveSeq = Number(snapshot.seq || 0);
    }
    const journalAhead = Number(snapshot && snapshot.updated_at || 0) * 1000 > lastUiProgressAt + 1800;
    latestTurnUnseen = !!(active && ((!renderedLocally && !renderedSnapshot) || journalAhead));
    paintLatestButton();
  }

  async function newProject() {
    logLine('new project: choosing a folder');
    const res = await bridgeCall('new_project');
    if (!res || !res.ok) {
      const why = (res && res.error) || '';
      if (why && typeof showToast === 'function') showToast(why);
      logLine('new project cancelled' + (why ? ': ' + why : ''), 'amber');
      return;
    }
    logLine('new project: ' + (res.path || ''));
    if (typeof showToast === 'function') showToast('New project: ' + (res.name || res.path || ''));
    await refreshProjects();
    await refreshSessions();
    await requestMode('code');
  }
  window.newProject = newProject;

  function wireLists() {
    const projects = document.getElementById('projectsList');
    if (projects && !projects.dataset.wired) {
      projects.dataset.wired = '1';
      projects.addEventListener('click', (e) => {
        const nw = e.target.closest('#newProjectBtn');
        if (nw) { e.stopPropagation(); newProject(); return; }
        const back = e.target.closest('#projectsBack');
        if (back) { e.stopPropagation(); refreshProjects(); return; }
        const browse = e.target.closest('[data-browse]');
        if (browse) {
          e.stopPropagation();
          bridgeCall('reveal_path', browse.dataset.browse);
          return;
        }
        const ide = e.target.closest('[data-ide]');
        if (ide) { e.stopPropagation(); openIDE(ide.dataset.ide, {}); return; }
        const git = e.target.closest('[data-git]');
        if (git) {
          e.stopPropagation();
          bridgeCall('open_git_app', git.dataset.git).then(result => {
            if (!result || !result.ok) showToast((result && result.error) || 'Could not open Freeda Git.');
          });
          return;
        }
        const remove = e.target.closest('[data-delete-project-session]');
        if (remove) return;
        const row = e.target.closest('[data-psession]');
        if (row) { e.stopPropagation(); openProjectSession(row.dataset.psession, row.dataset.title); return; }
        const card = e.target.closest('[data-project]');
        if (card) { openProject(card.dataset.project); return; }
      });
    }
    const conv = document.getElementById('conversationList');
    if (conv && !conv.dataset.wired) {
      conv.dataset.wired = '1';
      conv.addEventListener('click', (e) => {
        const remove = e.target.closest('[data-delete-session]');
        if (remove) return;
        const row = e.target.closest('[data-session]');
        if (row) openSession(row.dataset.session);
      });
    }
  }

  const originalSelectNav = window.selectNav;
  if (typeof originalSelectNav === 'function') {
    window.selectNav = function (button, tab) {
      originalSelectNav(button, tab);
      if (tab === 'files') renderWorkspaceFiles();
    };
  }

  function appendUser(text, files, record, messageId, savedPromptDetails) {
    const host = mount();
    if (!host) return;
    const parsedFiles = splitPromptAttachments(text);
    text = parsedFiles.text;
    files = (Array.isArray(files) ? files : []).concat(parsedFiles.files).map(file => {
      if (messageId && file.inline && file.index != null)
        return Object.assign({}, file, { ref: { session: transcriptSession, message: String(messageId), index: Number(file.index) } });
      return file;
    });
    const promptParts = splitPromptText(text);
    text = promptParts.authored;
    pendingPromptDetails = Object.assign({ injected_prompt: promptParts.injected,
      system_prompt: '', system_note: 'System prompt details were not saved for this earlier turn.' },
      savedPromptDetails || {});
    host.insertAdjacentHTML('beforeend', `
      <div class="flex items-start gap-3.5 flex-row-reverse">
        <div class="w-9 h-9 rounded-full avatar-glow flex items-center justify-center shrink-0 mt-0.5">
          <i data-lucide="user" class="w-4 h-4 text-sky-300"></i>
        </div>
        <div class="flex-1 min-w-0">
          <div class="neon-card rounded-2xl px-4 py-3 text-[13.5px] text-slate-100 whitespace-pre-wrap">${esc(text)}</div>
          <div class="flex items-center justify-end gap-1 mt-1.5 pr-0.5"><button type="button" data-copy-prompt="${escAttr(text)}" class="response-action prompt-copy-action" aria-label="Copy prompt" title="Copy prompt"><i data-lucide="copy" class="ui-ico ui-ico-sm"></i></button><button type="button" data-edit-prompt="${escAttr(text)}" class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-sky-400/10" title="Edit prompt"><i data-lucide="pencil" class="ui-ico ui-ico-sm"></i></button></div>
        </div>
      </div>`);
    const promptCard = host.lastElementChild && host.lastElementChild.querySelector('.neon-card');
    if (promptCard && files.length) renderTurnAttachments(promptCard, files);
    if (record !== false) {
      renderedItems.push({ kind: 'user', text: String(text || ''), files: Array.isArray(files) ? files.slice() : [] });
      renderRelatedResources(renderedItems);
    }
    icons(); scroll();
  }

  function startAssistant() {
    return ensureTurn();
  }

  // Move the response bubble's text into Thought process as a Narration block
  // and clear the bubble. Used when a new text part replaces it, and when a turn
  // ends without an answer (error, stop, interruption): narration is never just
  // displayed and then discarded (narration retention plan).
  function retireResponseToNarration(turn) {
    if (!turn) return;
    const el = turn.finalText;
    const raw = String((el && el.dataset.rawMarkdown) || '');
    if (raw.trim()) addThoughtBlock(raw, 'Narration', 'message-square-text');
    if (raw.trim()) delete liveParts['chat-reasoning'];   // a narration block ends the reasoning segment
    if (el) el.remove();
    turn.finalText = null;
    if (turn.response) turn.response.classList.add('hidden');
    turn.replaceResponseOnNextText = false;
  }
  function appendText(text) {
    const turn = ensureTurn(); if (!turn) return;
    if (turn.replaceResponseOnNextText) retireResponseToNarration(turn);
    if (!turn.finalText) {
      turn.finalText = document.createElement('div');
      turn.finalText.className = 'chat-markdown text-[13.5px] text-slate-100 leading-relaxed';
      turn.response.appendChild(turn.finalText);
      turn.response.classList.remove('hidden');
    }
    turn.finalText.dataset.rawMarkdown = (turn.finalText.dataset.rawMarkdown || '') + String(text || '');
    turn.finalText.innerHTML = mdRender(turn.finalText.dataset.rawMarkdown);
    scroll();
  }
  function setTurnMetrics(turn, meta) {
    if (!turn || !turn.root || !meta) return;
    const model = turn.root.querySelector('[data-turn-model]');
    const tps = turn.root.querySelector('[data-turn-tps]');
    const stamp = turn.root.querySelector('[data-turn-time]');
    const modelText = String(meta.model || '').trim();
    if (model && modelText) { model.textContent = modelText; model.title = 'Model used: ' + modelText; }
    if (tps && Number(meta.tps) > 0) {
      tps.textContent = Number(meta.tps).toFixed(1) + ' tok/s';
      if (meta.tps_estimated) tps.title = 'Estimated from the saved transcript';
    }
    const at = Number(meta.response_at || 0);
    if (stamp && at > 0) {
      turn.root.dataset.responseAt = String(at);
      const date = new Date(at * 1000);
      stamp.textContent = date.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
      stamp.title = 'Final response received at ' + date.toLocaleString();
      stamp.hidden = false;
    }
  }
  function foldResponseAsNarration() {
    if (!cur || !cur.finalText || !cur.finalText.dataset.rawMarkdown) return;
    // Keep the latest narration visible while tools or reasoning run. The next
    // text segment replaces it in place.
    cur.replaceResponseOnNextText = true;
  }

  function endAssistant(ok) {
    if (!cur) return;
    // A failed, stopped or interrupted turn has no answer: what it streamed was
    // narration, so it stays in Thought process instead of reading as a reply.
    if (!ok) retireResponseToNarration(cur);
    if (cur.status) cur.status.textContent = ok ? 'Done' : 'Interrupted';
    if (cur.spinner) cur.spinner.classList.add('hidden');
    const statusWrap = cur.root.querySelector('.turn-status-wrap');
    if (statusWrap) statusWrap.classList.add('hidden');
    cur.root.dataset.turnState = ok ? 'done' : 'interrupted';
    ensureFeedbackIdentity(cur);
    cur = null;
    busy = false;
    activeTurnPrompt = ''; activeTurnStartedAt = 0;
    if (liveCompletionPollTimer) { clearTimeout(liveCompletionPollTimer); liveCompletionPollTimer = 0; }
    renderSend();
  }

  async function sendUserMessage(e) {
    if (e) e.preventDefault();
    if (dictationActive) { stopDictation('Dictation Stopped'); return; }
    if (busy) { await bridgeCall('stop'); window.FreedaBridge.setState('idle'); endAssistant(false); return; }
    const input = document.getElementById('composerInput');
    const text = input ? (input.value || '').trim() : '';
    if (!text && !selectedFiles.length) return;
    activeTurnPrompt = text || 'See the attached files.';
    activeTurnStartedAt = Date.now();
    if (liveCompletionPollTimer) { clearTimeout(liveCompletionPollTimer); liveCompletionPollTimer = 0; }
    input.value = '';
    appendUser(text || (selectedFiles.length ? 'See the attached files.' : ''), selectedFiles);
    const sendFiles = selectedFiles.slice();
    selectedFiles = [];
    renderAttachments();
    busy = true;
    renderSend();
    window.FreedaBridge.onEvent('turn_start');
    try {
      if (!HAS_PY()) throw new Error('The workspace bridge is not connected.');
      const result = await window.pywebview.api.ask(text, currentMode.toLowerCase(), sendFiles);
      if (result && result.ok === false) throw new Error(result.error || 'Freeda could not start the turn.');
    }
    catch (err) { if (cur) window.FreedaBridge.onEvent('error', { error: String(err && err.message || err || 'Freeda could not finish this turn.') }); }
  }
  window.sendUserMessage = sendUserMessage;

  let selectedFiles = [];
  let attachmentCounter = 0;
  const attachmentObjects = new Map();
  function addAttachmentCard(container, file, removableIndex) {
    const id = 'attachment-' + (++attachmentCounter);
    attachmentObjects.set(id, file);
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'improved-file-card'; button.dataset.attachmentPreview = id;
    button.title = file.path || file.name || 'Preview attachment';
    const image = /^image\//i.test(file.mime || '') || /\.(png|jpe?g|gif|webp|bmp|heic|tiff?)$/i.test(file.name || file.path || '');
    const icon = image ? 'image' : /pdf/i.test(file.mime || '') || /\.pdf$/i.test(file.name || '') ? 'file-text' : 'paperclip';
    button.innerHTML = '<span class="improved-file-heading"><span class="improved-file-icon"><i data-lucide="' + icon + '" class="ui-ico ui-ico-sm text-sky-300"></i></span>' +
      '<span class="min-w-0 flex-1"><span class="improved-file-name"></span><span class="improved-file-meta"></span></span>' +
      (removableIndex != null ? '<span class="improved-file-remove" data-remove-attachment="' + removableIndex + '" aria-label="Remove attachment">×</span>' : '');
    button.innerHTML += '</span><span class="improved-file-preview"><span class="improved-file-preview-loading">Loading preview…</span></span>';
    button.querySelector('.improved-file-name').textContent = String(file.name || (file.path || '').split('/').pop() || 'Attachment');
    const size = Number(file.size || 0);
    button.querySelector('.improved-file-meta').textContent = [size ? (size < 1048576 ? Math.round(size / 1024) + ' KB' : (size / 1048576).toFixed(1) + ' MB') : '', (file.mime || '').split('/').pop()].filter(Boolean).join(' · ') || 'Click to preview';
    container.appendChild(button);
    loadAttachmentCardPreview(button, file);
  }
  function renderTurnAttachments(container, files) {
    const row = document.createElement('div'); row.className = 'improved-file-list';
    files.forEach(file => addAttachmentCard(row, file, null));
    container.appendChild(row); icons();
  }
  function renderAttachments() {
    const form = document.querySelector('form.composer-box');
    if (!form) return;
    let box = document.getElementById('selectedAttachments');
    if (!box) { box = document.createElement('div'); box.id = 'selectedAttachments'; box.className = 'improved-attachments'; form.insertBefore(box, form.firstChild); }
    box.replaceChildren();
    selectedFiles.forEach((file, index) => addAttachmentCard(box, file, index));
    box.classList.toggle('hidden', !selectedFiles.length); icons();
  }
  async function previewAttachment(file) {
    if (!file) return;
    let result = null;
    if (file.ref) result = await bridgeCall('project_attachment', file.ref.session, file.ref.message, file.ref.index);
    else if (file.path) {
      const image = /^image\//i.test(file.mime || '') || /\.(png|jpe?g|gif|webp|bmp|heic|tiff?|svg)$/i.test(file.name || file.path || '');
      const pdf = /pdf/i.test(file.mime || '') || /\.pdf$/i.test(file.name || file.path || '');
      if (image || pdf) result = await bridgeCall('preview_attachment', file.path);
      else result = await bridgeCall('file_text_preview', file.path);
      if ((!result || !result.ok) && pdf) result = await bridgeCall('preview_attachment', file.path);
    }
    const mime = String((result && result.mime) || file.mime || '');
    if (result && result.ok && result.url && /^(text\/|application\/(json|xml|javascript))/i.test(mime)) {
      try { result.text = await (await fetch(result.url)).text(); result.url = ''; }
      catch (_) { /* Use the native opener if embedded text cannot be read. */ }
    }
    if (result && result.ok && (result.url || result.text != null)) {
      showAttachmentPreview(file, result); return;
    }
    if (file.path) {
      const opened = await bridgeCall('open_attachment', file.path);
      if (opened === false) showToast((file.name || 'Attachment') + ' is no longer available.');
      else showToast('This file type opened in its default app.');
    } else showToast((file.name || 'Attachment') + ' could not be previewed.');
  }
  async function loadAttachmentCardPreview(card, file) {
    const preview = card && card.querySelector('.improved-file-preview');
    if (!preview || !file) return;
    const mimeHint = String(file.mime || '');
    const image = /^image\//i.test(mimeHint) || /\.(png|jpe?g|gif|webp|bmp|heic|tiff?|svg)$/i.test(file.name || file.path || '');
    const pdf = /pdf/i.test(mimeHint) || /\.pdf$/i.test(file.name || file.path || '');
    let result = null;
    if (file.ref) result = await bridgeCall('project_attachment', file.ref.session, file.ref.message, file.ref.index);
    else if (file.path && (image || pdf)) result = await bridgeCall('preview_attachment', file.path);
    else if (file.path) result = await bridgeCall('file_text_preview', file.path);
    if (!card.isConnected) return;
    preview.replaceChildren();
    const mime = String((result && result.mime) || mimeHint);
    if (result && result.ok && result.url && /^image\//i.test(mime)) {
      const img = document.createElement('img'); img.src = result.url; img.alt = file.name || 'Attachment preview'; preview.appendChild(img); return;
    }
    if (result && result.ok && result.url && (pdf || /pdf/i.test(mime))) {
      const frame = document.createElement('iframe'); frame.src = result.url; frame.title = file.name || 'PDF preview'; frame.tabIndex = -1; preview.appendChild(frame); return;
    }
    if (result && result.ok && result.url && /^(text\/|application\/(json|xml|javascript))/i.test(mime)) {
      try { result.text = await (await fetch(result.url)).text(); } catch (_) {}
    }
    if (result && result.ok && result.text != null) {
      const excerpt = document.createElement('pre');
      const content = String(result.text || '').trim();
      excerpt.textContent = content ? content.slice(0, 220) : 'Text preview is empty.';
      preview.appendChild(excerpt); return;
    }
    const unavailable = document.createElement('span'); unavailable.className = 'improved-file-preview-loading';
    unavailable.textContent = result && result.error ? 'Preview unavailable · open to view' : 'Preview unavailable';
    preview.appendChild(unavailable);
  }
  function showAttachmentPreview(file, data) {
    closeAttachmentPreview();
    const overlay = document.createElement('div'); overlay.id = 'attachmentPreview'; overlay.className = 'attachment-preview-overlay';
    overlay.addEventListener('click', event => { if (event.target === overlay) closeAttachmentPreview(); });
    const panel = document.createElement('section'); panel.className = 'attachment-preview-panel';
    const header = document.createElement('header'); header.className = 'attachment-preview-header';
    const title = document.createElement('div'); title.className = 'min-w-0';
    const name = document.createElement('div'); name.className = 'attachment-preview-name'; name.textContent = file.name || 'Attachment';
    const detail = document.createElement('div'); detail.className = 'attachment-preview-meta'; detail.textContent = [file.mime || data.mime || '', file.size ? (file.size / 1048576).toFixed(1) + ' MB' : ''].filter(Boolean).join(' · ');
    title.append(name, detail);
    const close = document.createElement('button'); close.type = 'button'; close.className = 'response-action'; close.setAttribute('aria-label', 'Close preview'); close.innerHTML = '<i data-lucide="x" class="ui-ico ui-ico-sm"></i>'; close.onclick = closeAttachmentPreview;
    header.append(title, close); panel.appendChild(header);
    const body = document.createElement('div'); body.className = 'attachment-preview-body';
    const mime = String(data.mime || file.mime || '');
    if (data.url && /^image\//i.test(mime)) { const img = document.createElement('img'); img.src = data.url; img.alt = file.name || ''; body.appendChild(img); }
    else if (data.url && (/pdf/i.test(mime) || /\.pdf$/i.test(file.name || ''))) { const frame = document.createElement('iframe'); frame.src = data.url; frame.title = file.name || 'PDF preview'; body.appendChild(frame); }
    else { const pre = document.createElement('pre'); pre.textContent = String(data.text || ''); body.appendChild(pre); if (data.truncated) { const note = document.createElement('div'); note.className = 'attachment-preview-meta'; note.textContent = 'Preview truncated'; body.appendChild(note); } }
    panel.appendChild(body); overlay.appendChild(panel); document.body.appendChild(overlay); icons();
  }
  function closeAttachmentPreview() { const overlay = document.getElementById('attachmentPreview'); if (overlay) overlay.remove(); }
  window.closeAttachmentPreview = closeAttachmentPreview;
  async function pickAttachments() {
    const result = await bridgeCall('pick_attachments');
    if (!result || !result.ok) { if (result && result.error) showToast(result.error); return; }
    const known = new Set(selectedFiles.map(f => f.path));
    selectedFiles.push(...(result.files || []).filter(f => f && f.path && !known.has(f.path)));
    renderAttachments();
    if ((result.errors || []).length) showToast(result.errors.join(' · '));
  }
  window.pickAttachments = pickAttachments;

  function currentTurnBody() { return ensureTurn(); }
  function addLiveTextPart(key, kind, icon, label, cls) {
    if (!key || liveParts[key]) return liveParts[key];
    const turn = currentTurnBody(); if (!turn) return null;
    // Each text part gets its own bubble; the previous part becomes narration
    // rather than being overwritten by this part's deltas.
    if (kind === 'response' && turn.finalText && String(turn.finalText.dataset.rawMarkdown || '').trim()) turn.replaceResponseOnNextText = true;
    if (kind === 'response') appendText('');
    const el = kind === 'response' ? turn.finalText : addThoughtBlock('', 'Reasoning', 'brain');
    liveParts[key] = { el, raw: '', kind };
    icons(); scroll(); return liveParts[key];
  }
  function liveTextStart(p) { addLiveTextPart(p && p.key, 'response', 'message-square-text', 'Response', 'response-block'); }
  function liveTextDelta(p) { const s = p && liveParts[p.key]; if (!s) return; s.raw += String(p.delta || ''); s.el.dataset.rawMarkdown = s.raw; s.el.innerHTML = mdRender(s.raw); scroll(); }
  function liveTextEnd(p) { const s = p && liveParts[p.key]; if (s && typeof p.text === 'string' && p.text) { s.raw = p.text; s.el.dataset.rawMarkdown = s.raw; s.el.innerHTML = mdRender(s.raw); } }
  function liveReasonStart(p) { addLiveTextPart(p && p.key, 'reason'); }
  function liveReasonDelta(p) { const s = p && liveParts[p.key]; if (!s) return; s.raw += String(p.delta || ''); const body = s.el.querySelector('.trace-thought-body'); if (body) body.innerHTML = mdRender(s.raw); const preview = s.el.querySelector('.trace-thought-preview'); if (preview) preview.textContent = s.raw.replace(/\s+/g, ' ').slice(0, 96); scroll(); }
  function liveReasonEnd(p) { const s = p && liveParts[p.key]; if (s && typeof p.text === 'string' && p.text) { s.raw = p.text; const body = s.el.querySelector('.trace-thought-body'); if (body) body.innerHTML = mdRender(s.raw); const preview = s.el.querySelector('.trace-thought-preview'); if (preview) preview.textContent = s.raw.replace(/\s+/g, ' ').slice(0, 96); } }
  function liveToolStart(p) {
    foldResponseAsNarration();
    // A tool block ends the current reasoning segment, so the next reasoning
    // event opens a new Thought node (the journal fold splits the same way).
    delete liveParts['chat-reasoning'];
    toolCard(p || {}, true);
  }
  function liveToolArgs(p) {
    const c = p && toolCards[String(p.id || '')];
    if (c) { c.args.textContent = JSON.stringify(p.args || {}, null, 2); if (c.brief) c.brief.textContent = JSON.stringify(p.args || {}).slice(0, 100); return; }
    liveToolStart(p);
  }
  function liveToolEnd(p) {
    const c = p && toolCards[String(p.id || '')]; if (!c) return;
    const result = p.result;
    c.output.textContent = result == null || result === '' ? '(empty result)' :
      (typeof result === 'string' ? result : JSON.stringify(result, null, 2));
    c.state.textContent = p.error ? 'Failed' : 'Success';
    c.state.className = 'text-[11.5px] font-medium tool-state ' + (p.error ? 'text-rose-300' : 'text-emerald-400');
    c.time.textContent = p.ms == null ? '' : (Number(p.ms) >= 1000 ? (Number(p.ms) / 1000).toFixed(1) + 's' : p.ms + 'ms');
  }
  function liveItem(p) {
    if (!p) return;
    const eventName = String(p.kind || 'event');
    // 'status' rows (phase labels) are UI chrome, not journal blocks: no step.
    addEventBlock(eventName, p, p.step !== false && eventName !== 'status');
  }
  function liveStatus(p) {
    liveItem({ kind: 'status', icon: 'cpu', label: (p && p.label) || 'Status', detail: '' });
    // The header pill names the specific step in flight (the bridge's status
    // label: Routing to X, Responding, Running a tool, ...), matching the phone,
    // instead of the flat "Thinking…"/"Speaking…" from setState.
    if (cur && cur.status && p && p.label) cur.status.textContent = String(p.label);
  }
  function liveCompaction(p) {
    p = p || {};
    if (p.phase === 'start') {
      compactNode = addEventBlock('context compaction', { phase: 'start', reason: p.reason || 'Compacting context' }, false); compactRaw = ''; return;
    }
    if (p.phase === 'delta') {
      if (compactNode) { compactRaw += String(p.delta || ''); const body = compactNode.querySelector('pre'); if (body) body.textContent = compactRaw; }
      return;
    }
    if (p.item) {
      if (compactNode && p.phase === 'end') {
        const body = compactNode.querySelector('pre');
        if (body) body.textContent = String(p.item.summary || compactRaw || p.item.detail || 'Context was compacted.');
      } else liveItem(p.item);
    }
    compactNode = null; compactRaw = '';
  }
  function liveRetry(p) { liveItem({ kind: 'notice', step: false, icon: 'refresh-cw', label: 'Retrying' + (p && p.attempt ? ' · attempt ' + p.attempt : ''), detail: (p && p.message) || '' }); }
  function liveConn(p) { liveItem({ kind: 'notice', step: false, icon: (p && p.up) ? 'wifi' : 'wifi-off', label: (p && p.up) ? 'Reconnected' : 'Connection interrupted', detail: (p && p.detail) || '' }); }
  function liveModel(p) { const model = (p && (p.last || p.selected || p.model || p.agent)) || ''; if (model) liveItem({ kind: 'model', icon: 'cpu', label: 'Model / agent', detail: model }); }
  function liveIdle() {
    const finishing = cur;
    if (finishing) {
      if (finishing.status) finishing.status.textContent = 'Finishing…';
      settleAssistantFromBridge.call(window.FreedaBridge, finishing, false);
    }
    else { busy = false; renderSend(); }
    try { Orb.setState('idle'); } catch (_) {}
  }

  // -- mode ---------------------------------------------------------------
  // The selector is the same one workspace.py has (Chat/Plan/Work/Code). A
  // change goes through ``set_mode``, which runs the live workspace's gates and
  // can raise an approval card; the design's own pickMode then paints the
  // dropdown, the round header button, the right panel and the composer from
  // that one mode.
  // The mode list and labels come from the shared config (context, via
  // bridgeCall('modes_info')), so the dropdown and the phone read one source.
  // The fallback matches the design's own buttons until loadModes() repaints.
  const MODE_BY_KEY = { chat: 'Chat', plan: 'Plan', work: 'Work', code: 'Code' };
  function modeLabel(mode) { return MODE_BY_KEY[String(mode || '').toLowerCase()] || MODE_BY_KEY.chat; }
  // "Brain Mode" reads as "Brain" in the compact dropdown.
  function shortModeLabel(full) { return String(full || '').replace(/\s*mode$/i, '').trim() || 'Chat'; }

  async function loadModes() {
    try {
      const info = await bridgeCall('modes_info');
      const modes = (info && info.modes) || [];
      if (!modes.length) return;
      window.FREEDA_MODES = info;
      modes.forEach((m) => {
        if (m && m.id) MODE_BY_KEY[String(m.id).toLowerCase()] = shortModeLabel(m.label || m.id);
      });
      document.querySelectorAll('#modeDropdownMenu .mode-dropdown-item').forEach((btn) => {
        const id = String(btn.dataset.mode || '').toLowerCase();
        const label = MODE_BY_KEY[id];
        if (!label) return;
        btn.dataset.modeKey = id;
        btn.dataset.mode = label;
        const wrap = btn.querySelector('span');
        const span = wrap && wrap.querySelector('span');
        if (span) span.textContent = label;
      });
      const sel = document.querySelector('#modeDropdownMenu .mode-dropdown-item.selected');
      if (sel && sel.dataset.mode) {
        currentMode = String(sel.dataset.modeKey || sel.dataset.mode || 'chat').toLowerCase();
        const value = document.getElementById('rightModeValue');
        if (value) value.textContent = modeLabel(currentMode);
      }
    } catch (e) { console.error('[improved] modes_info', e); }
  }

  function paintMode(mode, quiet) {
    const key = String(mode || 'chat').toLowerCase();
    const label = modeLabel(key);
    currentMode = key;
    const pick = window.__origPickMode;
    const btn = Array.from(document.querySelectorAll('.mode-dropdown-item'))
      .find(b => String(b.dataset.modeKey || '').toLowerCase() === key
        || (!b.dataset.modeKey && String(b.dataset.mode || '') === label));
    if (pick && btn) {
      // The design's pickMode ends with a "Switched to ..." toast; a restore
      // (startup, or reopening a session in its own mode) is not a switch.
      const prevToast = window.showToast;
      if (quiet) window.showToast = function () {};
      try { pick(btn); } catch (e) { console.error('[improved] pickMode', e); }
      finally { if (prevToast) window.showToast = prevToast; }
    }
    const value = document.getElementById('rightModeValue');
    if (value) value.textContent = label;
    icons();
    refreshModelInfo();
  }
  function setModeUI(mode) { paintMode(mode, true); }
  window.setModeUI = setModeUI;
  window.paintMode = paintMode;

  async function requestMode(mode) {
    const raw = String(mode || '').trim().toLowerCase();
    const key = MODE_BY_KEY[raw] ? raw : (Object.keys(MODE_BY_KEY).find(k =>
      String(MODE_BY_KEY[k] || '').trim().toLowerCase() === raw) || raw);
    if (!MODE_BY_KEY[key]) {
      // Terminal and the P5 modes are not in this workspace's toggles, so the
      // selector offers them but the bridge refuses them (the live gate).
      const why = String(mode || key) + ' is not available in this workspace';
      if (typeof showToast === 'function') showToast(why);
      logLine('mode not available: ' + key, 'amber');
      return false;
    }
    if (busy) { logLine('mode change ignored: a turn is still running', 'amber'); return false; }
    if (key === modeKey()) { paintMode(key); return true; }
    const res = await bridgeCall('set_mode', key);
    if (!res || res.ok === false) {
      logLine('mode change cancelled, still ' + modeKey(), 'amber');
      return false;
    }
    logLine('mode -> ' + key);
    paintMode(res.mode || key);
    return true;
  }
  window.requestMode = requestMode;

  if (typeof window.pickMode === 'function') {
    window.__origPickMode = window.pickMode;
    // The dropdown item only paints once the bridge has allowed the switch, so
    // a refused or unconfirmed change never moves the selector.
    window.pickMode = function (btn) {
      const mode = btn && btn.dataset
        ? (btn.dataset.modeKey || btn.dataset.mode) : 'chat';
      requestMode(mode);
    };
  }

  let initialSessionLoaded = false;
  async function refreshSessions() {
    const list = document.getElementById('conversationList');
    if (!list) return;
    if (!HAS_PY()) {
      list.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">Connecting to Freeda…</div>';
      return;
    }
    let rows = [];
    try { rows = await bridgeCall('list_sessions'); } catch (e) { rows = null; }
    if (!Array.isArray(rows)) {
      list.innerHTML = '<div class="text-[12px] text-rose-200 px-2 py-3">Could not load conversations. Check the workspace connection.</div>';
      return;
    }
    if (!Array.isArray(rows) || !rows.length) {
      list.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">No saved conversations yet.</div>';
      if (!initialSessionLoaded) { initialSessionLoaded = true; renderItems([]); setHeadings('New session'); }
      return;
    }
    list.innerHTML = rows.slice(0, 30).map(row => `
      <div data-session="${escAttr(row.name || '')}" data-title="${escAttr(row.title || row.name || '')}"
           class="sidebar-entry ${row.active ? 'conv-item-active' : 'hover:bg-sky-400/10'} rounded-xl px-2.5 py-2.5 flex items-start gap-2.5 cursor-pointer transition-all">
        <div class="w-8 h-8 rounded-lg bg-sky-500/15 flex items-center justify-center shrink-0 mt-0.5">
          <i data-lucide="message-square" class="w-4 h-4 text-sky-300"></i>
        </div>
        <div class="min-w-0 flex-1">
          <div class="flex items-center justify-between gap-1.5">
            <span class="text-[12.5px] font-medium ${row.active ? 'text-white' : 'text-slate-200'} truncate">${esc(row.title || row.name || '')}</span>
            <span class="text-[11px] text-[#7d98c7] shrink-0">${esc(row.age || '')}</span>
          </div>
          <p class="text-[11px] text-[#8fa8d6] truncate mt-0.5">${esc(row.preview || '')}</p>
        </div>
        <button type="button" class="session-delete" data-delete-session="${escAttr(row.name || '')}" data-title="${escAttr(row.title || '')}" title="Delete chat session" aria-label="Delete chat session">×</button>
      </div>`).join('');
    icons();
    const active = rows.find(r => r.active);
    if (active) {
      setHeadings(active.title || active.name || '');
      const age = document.getElementById('rightLastActive'); if (age) age.textContent = 'Last active · ' + (active.age || 'recently');
    }
    logLine('conversations: ' + rows.length + ' loaded' + (active ? ' (active)' : ''));
    if (!initialSessionLoaded) {
      initialSessionLoaded = true;
      if (active && active.name) await openSession(active.name);
      else { renderItems([]); setHeadings('New session'); }
    }
  }
  window.refreshSessions = refreshSessions;

  async function openSession(name) {
    if (busy || !name) return;
    const data = await bridgeCall('open_session', name);
    if (!data || !data.ok) {
      const why = (data && data.error) || 'Could not open that conversation.';
      if (typeof showToast === 'function') showToast(why);
      logLine('open failed: ' + why, 'rose');
      return;
    }
    logLine('open chat: ' + (data.title || name));
    configureTranscript(data);
    renderItems(data.items || []);
    attachRecoveryToLatestTurn();
    reconcileLatestRenderedTurn();
    if (data.warning) logLine(data.warning, 'amber');
    setHeadings(data.title || name);
    markActiveSession(name);
    renderCtx();
    refreshSessions();
  }
  window.openSession = openSession;

  let browsePath = '';
  let browseShowHidden = false;
  async function renderWorkspaceFiles(path) {
    const box = document.getElementById('sessionFilesList'); if (!box) return;
    if (path !== undefined) browsePath = String(path || '');
    box.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">Loading files…</div>';
    const data = await bridgeCall('browse_dir', browsePath, browseShowHidden);
    if (!data || !data.ok) {
      box.innerHTML = '<div class="text-[12px] text-rose-200 px-2 py-3">' + esc((data && data.error) || 'Could not read this folder.') + '</div>';
      return;
    }
    browsePath = String(data.path || browsePath || '');
    const crumbs = Array.isArray(data.crumbs) ? data.crumbs : [];
    const entries = Array.isArray(data.entries) ? data.entries : [];
    const crumbHtml = crumbs.map((c, i) => '<button type="button" class="text-[10.5px] text-[#9cb8eb] hover:text-white truncate" data-fs-dir="' + escAttr(c.path || '') + '" title="' + escAttr(c.path || '') + '">' + esc(c.name || '') + '</button>' +
      (i < crumbs.length - 1 ? '<span class="text-[#5874a8]">/</span>' : '')).join('');
    const toolbar = '<div class="sticky top-0 z-10 rounded-xl border border-sky-400/15 bg-[#0b1734]/95 p-2 space-y-2">' +
      '<div class="flex items-center gap-1.5"><button type="button" data-fs-dir="' + escAttr(data.parent || '') + '" ' + (data.parent ? '' : 'disabled ') + 'class="proj-pill-btn" title="Up one folder">↑</button>' +
      '<div class="flex items-center gap-1 min-w-0 flex-1 overflow-hidden">' + (crumbHtml || '<span class="text-[10.5px] text-[#9cb8eb]">' + esc(data.name || 'Files') + '</span>') + '</div></div>' +
      '<div class="flex items-center justify-between gap-2"><button type="button" data-fs-recent="1" class="text-[10.5px] text-sky-300 hover:text-white">Recent files</button>' +
      (data.virtual === 'recent' ? '' : '<button type="button" data-fs-hidden="1" class="text-[10.5px] text-[#8fa8d6] hover:text-white">' + (browseShowHidden ? 'Hide hidden' : 'Show hidden') + '</button>') + '</div></div>';
    const rows = entries.map(f => {
      const isDir = !!f.dir;
      const size = isDir ? 'Folder' : formatBytes(f.size || 0);
      return '<div class="sidebar-entry rounded-xl px-2.5 py-2.5 flex items-center gap-2.5" data-file-row="1">' +
        '<button type="button" class="flex items-center gap-2.5 min-w-0 flex-1 text-left" ' + (isDir ? 'data-fs-dir="' : 'data-fs-open="') + escAttr(f.path || '') + '">' +
        '<i data-lucide="' + (isDir ? 'folder' : 'file-text') + '" class="w-4 h-4 text-sky-300 shrink-0"></i><span class="min-w-0 flex-1 truncate text-[11.5px] text-slate-200">' + esc(f.name || '') + '</span>' +
        '<span class="text-[10px] text-[#7d98c7] shrink-0">' + esc(size) + '</span></button>' +
        '<button type="button" class="session-delete" data-fs-reveal="' + escAttr(f.path || '') + '" title="Reveal in Finder" aria-label="Reveal in Finder">↗</button></div>';
    }).join('');
    const empty = entries.length ? '' : '<div class="text-[11px] text-[#7d98c7] px-2 py-3">This folder is empty.</div>';
    const note = data.truncated ? '<div class="text-[10px] text-[#7d98c7] px-2">Showing the first page of entries.</div>' : '';
    box.innerHTML = toolbar + (data.virtual === 'recent' ? '<div class="text-[10.5px] text-[#7d98c7] px-2 pt-1">Recently attached files</div>' : '') + rows + empty + note;
    icons();
  }
  function formatBytes(value) {
    const n = Number(value) || 0;
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(0) + ' KB';
    return (n / (1024 * 1024)).toFixed(1) + ' MB';
  }

  function syncSpeechControl(on) {
    const btn = document.getElementById('speechToggleBtn');
    const label = document.getElementById('speechStatusLabel');
    const icon = document.getElementById('speechSpeakerIcon');
    if (btn) {
      btn.classList.toggle('active', !!on);
      btn.setAttribute('aria-pressed', String(!!on));
      btn.setAttribute('aria-label', on ? 'Turn voice off' : 'Turn voice on');
      btn.title = on ? 'Turn voice off' : 'Turn voice on';
    }
    if (label) {
      label.textContent = on ? 'Voice On' : 'Voice Off';
      label.classList.toggle('text-sky-300', !!on);
    }
    if (icon) icon.innerHTML = on
      ? '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/>'
      : '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" y1="9" x2="16" y2="15"/><line x1="16" y1="9" x2="22" y2="15"/>';
  }

  // Voice (spoken replies) is off until the owner turns it on. This one flag is
  // the toggle's state; the mockup's own toggle kept a separate copy (and set
  // the orb to "Listening"), so it drifted from what the backend was doing.
  let speechOn = false;
  window.toggleSpeechState = function () {
    speechOn = !speechOn;
    syncSpeechControl(speechOn);
    bridgeCall('toggle_voice', speechOn);
  };
  syncSpeechControl(speechOn);

  // IDE overlay, ported from workspace.py. ``ide.PAGE`` runs in a same-origin
  // srcdoc iframe and reaches Python through ``window.FreedaIDEHost``.
  let ideRoot = '';
  function ideHost() {
    if (!HAS_PY()) return null;
    return new Proxy({}, {
      get: (_, name) => (name === 'then' || typeof name !== 'string') ? undefined
        : (...args) => Promise.resolve(window.pywebview.api.ide_call(name, args)),
    });
  }
  function ideForward(kind, payload) {
    const frame = document.getElementById('ideFrame');
    const w = frame && frame.contentWindow;
    if (w && typeof w.ideEvent === 'function') { try { w.ideEvent(kind, payload || {}); } catch (e) {} }
  }
  async function openIDE(path, opts) {
    opts = opts || {};
    if (!path) return;
    let info = { ok: true, path: path, root: String(path).split('/').filter(Boolean).pop() || path,
      session: opts.session || '' };
    if (HAS_PY()) {
      const r = await bridgeCall('ide_open', path, opts.session || '');
      if (!r || !r.ok) {
        if (typeof window.showToast === 'function') window.showToast('Could not open ' + path);
        return;
      }
      info = r;
    }
    window.FreedaIDEHost = ideHost();
    const layer = document.getElementById('ideLayer'), frame = document.getElementById('ideFrame');
    if (!layer || !frame) return;
    layer.classList.remove('hidden');
    layer.setAttribute('aria-hidden', 'false');
    if (!frame.getAttribute('srcdoc')) {
      window.FreedaIDEBoot = { info: info, opts: opts };
      frame.setAttribute('srcdoc', document.getElementById('ideSrc').value);
    } else if (frame.contentWindow && frame.contentWindow.ideReload) {
      frame.contentWindow.ideReload(info, opts);
    }
    ideRoot = info.path || path;
    setTimeout(() => { try { frame.focus(); } catch (e) {} }, 60);
  }
  function closeIDE() {
    const layer = document.getElementById('ideLayer'); if (!layer) return;
    layer.classList.add('hidden');
    layer.setAttribute('aria-hidden', 'true');
  }
  window.openIDE = openIDE;
  window.closeIDE = closeIDE;
  window.ideForward = ideForward;

  // Window controls (frameless window) + approval fallback.
  document.querySelectorAll('button[title="Minimize"]').forEach(b => { b.onclick = () => bridgeCall('minimize_window'); });
  document.addEventListener('click', e => {
    const closeButton = e.target.closest('button[title="Close"]');
    if (!closeButton) return;
    e.preventDefault();
    bridgeCall('close_window');
  });

  let approvalCurrent = null, approvalFields = [];
  function approvalCard(p) {
    p = p || {};
    const layer = document.getElementById('approvalLayer');
    if (!layer) { logLine('approval requested, but its dialog is unavailable', 'amber'); return; }
    approvalCurrent = String(p.id || '');
    layer.dataset.approval = approvalCurrent;
    approvalFields = Array.isArray(p.fields) ? p.fields.filter(f => f && (f.key || f.id)) : [];
    const byId = id => document.getElementById(id);
    byId('approvalTitle').textContent = p.title || 'Freeda needs your approval';
    byId('approvalMessage').textContent = p.message || '';
    byId('approvalMessage').classList.toggle('hidden', !p.message);
    byId('approvalCode').textContent = String(p.code || '');
    byId('approvalCodeBox').classList.toggle('hidden', !p.code);
    byId('approvalQuestion').textContent = p.question || 'Do you want me to proceed?';
    byId('approvalApproveLabel').textContent = p.approve_label || 'Approve';
    byId('approvalDenyLabel').textContent = p.deny_label || 'Deny';
    const meta = byId('approvalMeta');
    const rows = Array.isArray(p.meta) ? p.meta.filter(r => r && (r.label || r.value)) : [];
    meta.innerHTML = rows.map(r => '<div class="fap-meta-item"><span class="fap-meta-icon"><i data-lucide="' +
      escAttr(r.icon || 'circle-dot') + '" class="w-4 h-4"></i></span><div class="min-w-0"><span class="fap-meta-label">' +
      esc(r.label || '') + '</span><span class="fap-meta-value" title="' + escAttr(r.value || '') + '">' + esc(r.value || '') +
      '</span></div></div>').join('');
    meta.classList.toggle('hidden', !rows.length);
    const fields = byId('approvalFields'); fields.innerHTML = '';
    approvalFields.forEach(f => {
      const key = String(f.key || f.id), wrap = document.createElement('section');
      wrap.className = 'fap-field'; wrap.dataset.key = key;
      if (f.title) { const title = document.createElement('div'); title.className = 'fap-field-title'; title.textContent = f.title; wrap.appendChild(title); }
      if (f.description) { const desc = document.createElement('div'); desc.className = 'fap-field-desc'; desc.textContent = f.description; wrap.appendChild(desc); }
      const multiple = !!f.multiple || f.type === 'multiselect' || f.type === 'multi';
      const opts = Array.isArray(f.options) ? f.options.filter(o => o && o.value != null) : [];
      if (opts.length) {
        const optionList = document.createElement('div'); optionList.className = 'fap-field-opts';
        opts.forEach(o => {
          const b = document.createElement('button'); b.type = 'button'; b.className = 'fap-opt';
          b.dataset.value = String(o.value); b.textContent = o.label || String(o.value);
          if (o.description) { const d = document.createElement('span'); d.className = 'fap-opt-desc'; d.textContent = o.description; b.appendChild(d); }
          b.addEventListener('click', () => {
            if (!multiple) { wrap.querySelectorAll('.fap-opt').forEach(x => x.classList.remove('sel')); b.classList.add('sel'); const input = wrap.querySelector('.fap-input'); if (input) input.value = ''; }
            else b.classList.toggle('sel');
          });
          optionList.appendChild(b);
        });
        wrap.appendChild(optionList);
      }
      if (f.custom || !opts.length) {
        const input = document.createElement('input'); input.type = 'text'; input.className = 'fap-input';
        input.placeholder = opts.length ? 'Or type your own answer' : 'Type your answer';
        input.addEventListener('input', () => { if (!multiple) wrap.querySelectorAll('.fap-opt').forEach(x => x.classList.remove('sel')); });
        if (approvalFields.length === 1) input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); resolveApproval(true); } });
        wrap.appendChild(input);
      }
      fields.appendChild(wrap);
    });
    fields.classList.toggle('hidden', !approvalFields.length);
    const optionBox = byId('approvalOptions'); optionBox.innerHTML = '';
    const options = Array.isArray(p.options) ? p.options.filter(o => o && (o.id || o.value) && o.label) : [];
    options.forEach(o => {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'fap-btn fap-alt';
      b.textContent = o.label; b.addEventListener('click', () => resolveApproval(true, o.id || o.value)); optionBox.appendChild(b);
    });
    optionBox.classList.toggle('hidden', !options.length);
    layer.classList.remove('hidden'); layer.setAttribute('aria-hidden', 'false');
    if (window.lucide) lucide.createIcons();
    const firstInput = fields.querySelector('.fap-input');
    if (firstInput) setTimeout(() => firstInput.focus(), 70);
    else { const first = options.length ? optionBox.querySelector('button') : byId('approvalApproveLabel').closest('button'); if (first) first.focus(); }
    logLine('approval requested' + (p.kind ? ' (' + p.kind + ')' : ''));
  }
  function hideApproval() {
    const layer = document.getElementById('approvalLayer');
    if (layer) { layer.classList.add('hidden'); layer.setAttribute('aria-hidden', 'true'); delete layer.dataset.approval; }
    const fields = document.getElementById('approvalFields'); if (fields) { fields.innerHTML = ''; fields.classList.add('hidden'); }
    approvalFields = []; approvalCurrent = null;
  }
  function collectApprovalAnswers() {
    const out = {}, box = document.getElementById('approvalFields');
    if (!box) return out;
    approvalFields.forEach(f => {
      const key = String(f.key || f.id), wrap = Array.from(box.children).find(el => el.dataset.key === key);
      if (!wrap) return;
      const selected = Array.from(wrap.querySelectorAll('.fap-opt.sel')).map(b => b.dataset.value);
      const input = wrap.querySelector('.fap-input'), custom = input ? input.value.trim() : '';
      if (f.multiple || f.type === 'multiselect' || f.type === 'multi') { if (custom) selected.push(custom); if (selected.length) out[key] = selected; }
      else { const value = custom || selected[0]; if (value) out[key] = value; }
    });
    return out;
  }
  function resolveApproval(approved, option) {
    const id = approvalCurrent;
    if (!id) { hideApproval(); return; }
    const answers = approved && approvalFields.length ? collectApprovalAnswers() : {};
    bridgeCall('resolve_approval', id, !!approved, option || '', Object.keys(answers).length ? answers : null);
    logLine((approved ? 'approved' : 'denied') + (option ? ' ' + option : '') + ' ' + id, approved ? 'emerald' : 'amber');
    hideApproval();
  }
  async function copyApprovalCode() {
    const text = document.getElementById('approvalCode')?.textContent || '';
    if (!text) return;
    try { await navigator.clipboard.writeText(text); showToast('Approval details copied'); }
    catch (_) { showToast('Could not copy approval details'); }
  }
  document.addEventListener('click', e => {
    if (e.target.closest('[data-approval-dismiss]')) { resolveApproval(false); return; }
    if (e.target.closest('[data-approval-copy]')) { copyApprovalCode(); return; }
    const answer = e.target.closest('[data-approval-answer]');
    if (answer && answer.closest('#approvalLayer')) { resolveApproval(answer.dataset.approvalAnswer === '1'); return; }
    if (e.target && e.target.id === 'approvalLayer') resolveApproval(false);
  });
  document.addEventListener('keydown', e => {
    const layer = document.getElementById('approvalLayer');
    if (e.key === 'Escape' && layer && !layer.classList.contains('hidden')) { e.preventDefault(); resolveApproval(false); }
  });
  document.addEventListener('click', (e) => {
    const copyResponse = e.target.closest('[data-copy-response]');
    if (copyResponse) {
      const turn = copyResponse.closest('[data-assistant-turn]');
      const text = turn && turn.querySelector('[data-chat-body="response"] > .chat-markdown');
      if (text) copyResponseMarkup(copyResponse, text);
      return;
    }
    const feedback = e.target.closest('[data-response-feedback]');
    if (feedback) {
      const turnRoot = feedback.closest('[data-assistant-turn]');
      const actions = feedback.closest('.response-actions');
      const selected = feedback.getAttribute('aria-pressed') !== 'true';
      const rating = selected ? feedback.dataset.responseFeedback : '';
      if (!turnRoot || !rating) return;
      const feedbackId = ensureFeedbackIdentity({ root: turnRoot,
        finalText: turnRoot.querySelector('[data-chat-body="response"] > .chat-markdown') });
      const model = turnRoot.querySelector('[data-turn-model]')?.textContent || '';
      bridgeCall('save_response_feedback', feedbackId, rating, transcriptSession, currentMode, model).then(result => {
        if (!result || !result.ok) { showToast((result && result.error) || 'Could not save response feedback.'); return; }
        if (actions) actions.querySelectorAll('[data-response-feedback]').forEach(button =>
          button.setAttribute('aria-pressed', button.dataset.responseFeedback === rating ? 'true' : 'false'));
      });
      return;
    }
    const shareResponse = e.target.closest('[data-share-response]');
    if (shareResponse) {
      const turn = shareResponse.closest('[data-assistant-turn]');
      const body = turn && turn.querySelector('[data-chat-body="response"]');
      const text = body && body.innerText.trim();
      if (text && navigator.share) navigator.share({ title: 'Freeda response', text }).catch(() => {});
      else if (text) copyUiText(text, 'Response');
      return;
    }
    const copyPrompt = e.target.closest('[data-copy-prompt]');
    if (copyPrompt) { copyUiText(copyPrompt.dataset.copyPrompt || '', 'Prompt', copyPrompt); return; }
    const editPrompt = e.target.closest('[data-edit-prompt]');
    if (editPrompt) { const input = document.getElementById('composerInput'); if (input) { input.value = editPrompt.dataset.editPrompt || ''; input.focus(); input.dispatchEvent(new Event('input', { bubbles: true })); } return; }
    const attachmentPreview = e.target.closest('[data-attachment-preview]');
    if (attachmentPreview) { const file = attachmentObjects.get(attachmentPreview.dataset.attachmentPreview); previewAttachment(file); return; }
    const relatedFile = e.target.closest('[data-related-file]');
    if (relatedFile) { previewAttachment({ path: relatedFile.dataset.relatedFile, name: relatedFile.textContent.trim() }); return; }
    const fsDir = e.target.closest('[data-fs-dir]');
    if (fsDir) { renderWorkspaceFiles(fsDir.dataset.fsDir); return; }
    const fsRecent = e.target.closest('[data-fs-recent]');
    if (fsRecent) { browsePath = ':recent'; renderWorkspaceFiles(':recent'); return; }
    const fsHidden = e.target.closest('[data-fs-hidden]');
    if (fsHidden) { browseShowHidden = !browseShowHidden; renderWorkspaceFiles(); return; }
    const fsOpen = e.target.closest('[data-fs-open]');
    if (fsOpen) { bridgeCall('open_attachment', fsOpen.dataset.fsOpen); return; }
    const fsReveal = e.target.closest('[data-fs-reveal]');
    if (fsReveal) { bridgeCall('reveal_path', fsReveal.dataset.fsReveal); return; }
  });

  async function attachRecovery(root) {
    if (!root || root.querySelector('.freeda-extra-actions') || !window.FREEDA_TURN_RECOVERY_ENABLED) return;
    try {
      const result = await bridgeCall('turn_recovery_html', '');
      if (!result || !result.html || !root.isConnected) return;
      const host = document.createElement('div');
      host.className = 'improved-recovery-host';
      host.innerHTML = result.html;
      decorateRecovery(host);
      const content = root.querySelector('.assistant-turn-content') || root;
      content.appendChild(host);
      icons(); scroll();
    } catch (e) { console.error('[improved] recovery', e); }
  }

  function attachRecoveryToLatestTurn() {
    const host = live();
    const turns = host ? host.querySelectorAll(':scope > [data-assistant-turn]') : [];
    if (turns.length) attachRecovery(turns[turns.length - 1]);
  }

  function decorateRecovery(container) {
    const card = container && container.matches('.freeda-extra-actions')
      ? container : container && container.querySelector('.freeda-extra-actions');
    if (!card || card.dataset.improvedRecovery === '1') return;
    card.dataset.improvedRecovery = '1';
    card.classList.add('improved-recovery');
    const head = card.querySelector('.freeda-extra-actions__head');
    if (head) head.lastChild.textContent = 'Turn Recovery';
    const title = card.querySelector('.freeda-extra-actions__title');
    const isTimeout = /response|timed out|timeout/i.test((title && title.textContent) || '');
    const message = card.querySelector('.freeda-extra-actions__message');
    if (isTimeout && message && !message.dataset.timeoutNote) {
      message.dataset.timeoutNote = '1';
      message.textContent = 'The request timed out after a long wait. It may still have completed remotely, so Freeda will check what actually finished before continuing. Retrying the original request can repeat its actions.';
    }
    card.querySelectorAll('[data-recovery-action]').forEach((button) => {
      const labels = { check_status: 'Check Previous Work', continue: 'Continue With Handover',
        retry: 'Retry Original Request', fresh_session: 'Continue In A New Session',
        check_availability: 'Check Availability', choose_model: 'Choose Another Model',
        open_settings: 'Open Settings', retry_attachment: 'Try Attachment Again',
        remove_attachment: 'Remove Attachment', reload_history: 'Reload History' };
      const label = button.querySelector('span');
      if (label && labels[button.dataset.recoveryAction]) label.textContent = labels[button.dataset.recoveryAction];
    });
    if (card.querySelector('[data-recovery-action="continue"]')) {
      const handover = document.createElement('details');
      handover.className = 'improved-recovery__handover';
      handover.innerHTML = '<summary><i data-lucide="git-branch" class="ui-ico ui-ico-sm"></i><span>What Freeda Will Carry Forward</span><i data-lucide="chevron-down" class="ui-ico ui-ico-sm improved-recovery__chevron"></i></summary>' +
        '<p>The original request, visible partial response, and recorded activity. Freeda will inspect the current state first and avoid repeating actions that already completed.</p>';
      const messageNode = card.querySelector('.freeda-extra-actions__message');
      if (messageNode) messageNode.insertAdjacentElement('afterend', handover);
    }
    icons();
  }
  window.FreedaRecoveryDecorate = decorateRecovery;

  window.FreedaBridge = {
    onEvent(kind, p) {
      p = p || {};
      if (kind !== 'state') lastUiProgressAt = Date.now();
      if (kind === 'turn_start') {
        restoredLiveTurnId = ''; restoredLiveSeq = 0; restoredPrompt = '';
        latestTurnUnseen = false; paintLatestButton();
        currentTurnModel = '';
        for (const k of Object.keys(liveParts)) delete liveParts[k];
        for (const k of Object.keys(toolCards)) delete toolCards[k];
        busy = true; renderSend(); startAssistant(); this.setState('thinking');
        addEventBlock('turn_start', { mode: currentMode, active: true }, false);
        logLine('turn started in ' + currentMode);
      }
      else if (kind === 'text') { this.setState('speaking'); appendText(p.text || ''); }
      else if (kind === 'reasoning') {
        foldResponseAsNarration();
        const key = 'chat-reasoning';
        let part = liveParts[key];
        if (!part) part = addLiveTextPart(key, 'reason', 'brain', 'Reasoning', 'reason-block');
        if (part) {
          part.raw += String(p.text || '');
          const body = part.el && part.el.querySelector('.trace-thought-body');
          if (body) body.innerHTML = mdRender(part.raw);
          const preview = part.el && part.el.querySelector('.trace-thought-preview');
          if (preview) preview.textContent = part.raw.replace(/\s+/g, ' ').slice(0, 96);
        }
      }
      else if (kind === 'prompt_details') updatePromptDisclosure(p);
      else if (kind === 'tool_start') liveToolStart(p);
      else if (kind === 'tool_args') liveToolArgs(p);
      else if (kind === 'tool_end') liveToolEnd(p);
      else if (kind === 'notice') liveItem(Object.assign({ kind: 'notice' }, p));
      else if (kind === 'delegation_start' || kind === 'delegation_end' || kind === 'delegation_wait') {
        const label = p.label || (kind === 'delegation_wait' ? 'Waiting for delegated reports' :
          kind === 'delegation_start' ? 'Delegated work started' : 'Delegated work reported');
        if (kind === 'delegation_wait') liveStatus({ label });
        liveItem({ kind, label, detail: p.detail || label, step: true });
      }
      else if (kind === 'status') liveStatus(p);
      else if (kind === 'compaction') liveCompaction(p);
      else if (kind === 'ide') { addEventBlock('IDE activity', { kind: p.kind || 'event' }, false); ideForward(p.kind, p.payload); }
      else if (kind === 'brain_model') {
        liveModel(p);
        currentTurnModel = String(p.label || [p.provider, p.model].filter(Boolean).join('/'));
        if (cur && currentTurnModel) setTurnMetrics(cur, { model: currentTurnModel });
      }
      else if (kind === 'turn_metrics') {
        const model = String(p.model || currentTurnModel || '');
        if (model) currentTurnModel = model;
        setTurnMetrics(cur, Object.assign({}, p, { model }));
      }
      else if (kind === 'error') {
    this.setState('idle');
        if (!cur) startAssistant();
        const root = cur && cur.root;
        addTurnErrorFold(root, p.error || 'Freeda could not finish this turn.');
        endAssistant(false);
        logLine('turn error: ' + (p.error || 'unknown'), 'rose');
        attachRecovery(root);
      }
      else if (kind === 'done') {
        const finishing = cur;
        if (finishing) settleAssistantFromBridge.call(this, finishing, true);
        else { this.setState('idle'); latestTurnUnseen = false; paintLatestButton(); refreshSessions(); refreshModelInfo(); }
        logLine('turn finished');
      }
      else if (kind === 'mode') { if (cur) addEventBlock('mode changed', p, false); if (p.mode) setModeUI(p.mode); }
      else if (kind === 'model') {
        addEventBlock('model selected', p); refreshModelInfo();
        currentTurnModel = String(p.name || [p.backend, p.id].filter(Boolean).join('/'));
        if (cur && currentTurnModel) setTurnMetrics(cur, { model: currentTurnModel });
      }
      else if (kind === 'activity_event') {
        const activity = p.payload || {};
        if (p.event === 'delegation_wait') liveStatus({ label: activity.label || 'Waiting for delegated reports' });
        addEventBlock(p.event || 'event', p.payload || {}, false);
      }
      else if (kind === 'route' || kind === 'brain_switch') addEventBlock(kind, p);
      else if (kind === 'approval_request') { addEventBlock('approval requested', p, false); approvalCard(p); }
      else if (kind === 'approval_closed') {
        addEventBlock('approval closed', p, false);
        if (approvalCurrent && approvalCurrent === String(p.id || '')) hideApproval();
        logLine('approval withdrawn: ' + (p.reason || p.id || ''));
      }
      else if (!['text', 'prompt_details'].includes(kind)) addEventBlock(kind || 'event', p);
    },
    setState(state) {
      if (state === 'thinking') busy = true;
      else if (state === 'idle') busy = false;
      if (cur && (state === 'thinking' || state === 'speaking' || state === 'listening')) {
        const statusWrap = cur.root.querySelector('.turn-status-wrap');
        if (statusWrap) statusWrap.classList.remove('hidden');
        if (cur.spinner) cur.spinner.classList.remove('hidden');
      }
      if (cur && cur.status) {
        if (state === 'thinking') cur.status.textContent = 'Thinking…';
        else if (state === 'speaking') cur.status.textContent = 'Speaking…';
        else if (state === 'listening') cur.status.textContent = 'Listening…';
      }
      renderSend();
      // Orb.setState already writes #orbLabel and #orbDots; do not also clobber
      // them here, or the label and its dots animation would fight each other.
      try { Orb.setState(state); } catch (e) {}
    },
    setMode(mode) { setModeUI(mode); },
    liveStep(p) { ensureTurn(); if (p && p.label) liveItem({ kind: 'status', label: p.label }); },
    liveTextStart(p) { liveTextStart(p); },
    liveTextDelta(p) { liveTextDelta(p); },
    liveTextEnd(p) { liveTextEnd(p); },
    liveReasonStart(p) { liveReasonStart(p); },
    liveReasonDelta(p) { liveReasonDelta(p); },
    liveReasonEnd(p) { liveReasonEnd(p); },
    liveToolStart(p) { liveToolStart(p); },
    liveToolArgs(p) { liveToolArgs(p); },
    liveToolEnd(p) { liveToolEnd(p); },
    liveStatus(p) { liveStatus(p); },
    liveError(p) { liveItem(Object.assign({ kind: 'error', label: 'Error' }, p)); },
    liveItem(p) { liveItem(p); },
    liveCompaction(p) { liveCompaction(p); },
    liveRetry(p) { liveRetry(p); },
    liveConn(p) { liveConn(p); },
    liveModel(p) { liveModel(p); },
    liveIdle(p) { liveIdle(p); },
    refreshSessions() { refreshSessions(); },
    refreshProjects() { refreshProjects(); },
    newSession() {
      busy = false; cur = null; selectedFiles = []; renderAttachments();
      restoredLiveTurnId = ''; restoredLiveSeq = 0; restoredPrompt = ''; latestTurnUnseen = false;
      transcriptSession = ''; transcriptCursor = 0; transcriptHasMore = false;
      renderItems([]); setHeadings('New session');
      if (activeSidebarTab === 'files') renderWorkspaceFiles();
      logLine('new session'); refreshSessions();
    },
    log(msg, color) { logLine(msg, color); },
    setContext(c) {
      if (typeof c === 'number') { const el = document.getElementById('ctxTxt'); if (el) el.textContent = fmtTok(c) + ' / —'; return; }
      if (!c) return;
      const txt = document.getElementById('ctxTxt'); if (txt) txt.textContent = fmtTok(c.used || 0) + ' / ' + fmtTok(c.limit || 0);
      const pct = c.limit ? Math.min(100, Number(c.used || 0) / Number(c.limit) * 100) : 0;
      const bar = document.getElementById('ctxBar'); if (bar) bar.style.width = pct.toFixed(2) + '%';
      const label = document.getElementById('ctxPct'); if (label) label.textContent = pct.toFixed(1).replace(/\.0$/, '') + '% used';
    },
    setUsageSession() {}, usageChanged() { renderCtx(); },
    setTps(v) {
      const value = (v ? Number(v).toFixed(1) : '--') + ' tok/s';
      const el = document.getElementById('ctxTps'); if (el) el.textContent = value;
      if (cur) setTurnMetrics(cur, { tps: Number(v) || 0 });
    },
    setVoice(v) {
      speechOn = !!v;
      syncSpeechControl(speechOn);
    },
    pushOrbData(d) { try { Orb.feed(d || {}); } catch (e) {} },
  };

  wireLists();
  observeChatScroll();
  const latestButton = document.getElementById('latestTurnButton');
  if (latestButton) latestButton.onclick = refreshLatestTurn;
  window.addEventListener('pywebviewready', async () => {
    setBridgeConnection(true);
    logLine('bridge ready'); pollLiveTurnForButton();
    icons(); wireLists(); await loadModes();
    refreshSessions(); refreshProjects(); refreshModelInfo();
  });
  setInterval(pollLiveTurnForButton, 2200);
  window.addEventListener('load', () => {
    icons(); wireLists();
    setTimeout(() => { refreshSessions(); refreshProjects(); refreshModelInfo(); loadModes(); }, 400);
  });

  // Wire actions that were visual placeholders in the design mock-up.
  const attachButton = document.querySelector('form.composer-box button[title="Attach file"]');
  if (attachButton) attachButton.onclick = pickAttachments;
  const voiceButton = document.querySelector('form.composer-box button[title="Voice input"]');
  if (voiceButton) {
    voiceButton.id = 'composerDictationBtn';
    voiceButton.title = 'Start Dictation';
    voiceButton.setAttribute('aria-label', 'Start Dictation');
    voiceButton.setAttribute('aria-pressed', 'false');
    voiceButton.onclick = toggleDictation;
    const actions = voiceButton.parentElement;
    if (actions && !document.getElementById('dictationStatus')) {
      const status = document.createElement('span'); status.id = 'dictationStatus'; status.setAttribute('aria-live', 'polite');
      actions.insertBefore(status, voiceButton);
    }
  }
  const webSearchButton = document.querySelector('form.composer-box button[title="Web search"]');
  if (webSearchButton) webSearchButton.remove();
  document.addEventListener('click', (e) => {
    const remove = e.target.closest('[data-remove-attachment]');
    if (remove) { selectedFiles.splice(Number(remove.dataset.removeAttachment), 1); renderAttachments(); return; }
    const del = e.target.closest('[data-delete-session]');
    if (del) { e.stopPropagation(); deleteChat(del.dataset.deleteSession, del.dataset.title || ''); return; }
    const delProject = e.target.closest('[data-delete-project-session]');
    if (delProject) { e.stopPropagation(); deleteProjectSession(delProject.dataset.deleteProjectSession); return; }
    const openHistoryFile = e.target.closest('[data-open-history-file]');
    if (openHistoryFile) { previewAttachment({ path: openHistoryFile.dataset.openHistoryFile, name: openHistoryFile.textContent.trim() }); return; }
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeAttachmentPreview(); });
  const shareButton = Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === 'Share');
  if (shareButton) shareButton.onclick = copyTranscript;
  const exportButton = Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim().startsWith('Export'));
  if (exportButton) exportButton.onclick = exportTranscript;
  const activityButton = document.querySelector('button[title="Activity"]');
  if (activityButton) activityButton.onclick = () => { const box = document.getElementById('sessionLogList'); if (box) { box.closest('.fold-section')?.classList.remove('collapsed'); box.scrollTop = box.scrollHeight; } };
  const plus = document.getElementById('newSessionBtn');
  if (plus) plus.onclick = () => { if (!busy) bridgeCall('new_session'); };
  const rename = document.querySelector('button[title="Rename session"]');
  if (rename) rename.onclick = renameCurrentSession;
  const seeAll = document.getElementById('sidebarSeeAllBtn');
  if (seeAll) seeAll.onclick = () => activeSidebarTab === 'projects' ? refreshProjects() : refreshSessions();
  const profileRow = document.querySelector('#leftSidebar > div:first-child > div:first-child');
  if (profileRow) {
    profileRow.classList.add('justify-between');
    if (!document.getElementById('bridgeConnectionPill')) {
      const pill = document.createElement('span'); pill.id = 'bridgeConnectionPill'; pill.className = 'bridge-connection is-off';
      pill.innerHTML = '<span class="bridge-connection-dot"></span><span class="bridge-connection-label">Disconnected</span>';
      pill.setAttribute('role', 'status'); pill.setAttribute('aria-live', 'polite'); profileRow.appendChild(pill);
    }
  }
  function setBridgeConnection(connected) {
    const pill = document.getElementById('bridgeConnectionPill'); if (!pill) return;
    pill.classList.toggle('is-on', !!connected); pill.classList.toggle('is-off', !connected);
    const label = pill.querySelector('.bridge-connection-label'); if (label) label.textContent = connected ? 'Connected' : 'Disconnected';
  }
  setBridgeConnection(HAS_PY());
  renderItems([]);
  const chatList = document.getElementById('conversationList');
  if (chatList) chatList.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">Connecting to Freeda…</div>';
  const projectList = document.getElementById('projectsList');
  if (projectList) projectList.innerHTML = '<div class="text-[12px] text-[#7d98c7] px-2 py-3">Projects load when you open this tab.</div>';
  const fileList = document.getElementById('sessionFilesList');
  if (fileList) fileList.innerHTML = '';
  // The existing design's MCP rows are example data and WorkspaceApi does not
  // expose MCP health yet. Never present those sample names/latencies as live.
  const mcpList = document.getElementById('mcpList');
  if (mcpList) mcpList.innerHTML = '<div class="text-[12px] leading-relaxed text-[#8fa8d6]">Live MCP connection status is not available from the workspace bridge yet.</div>';
})();
</script>
