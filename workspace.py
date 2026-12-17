"""Freeda Workspace - a full desktop UI bridging the HTML design to Python.

Run this directly for a standalone window:
    python workspace.py

Integrate with Freeda:
    import workspace

    api = workspace.WorkspaceApi()
    win = webview.create_window("Freeda Workspace", html=workspace.PAGE,
                                js_api=api)
    workspace.attach(win, api)   # shares assistant.TTS + one busy lock
"""
from __future__ import annotations

import base64
import difflib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

import gmail_inbox
import outlook_inbox
import m365_calendar
import m365_session
import google_calendar
import macos_app
import inplace_restart
import webview


def load_env(path: Optional[Path] = None) -> None:
    """Load the project ``.env`` into this process, with the file winning.

    A standalone window (``python workspace.py``, including the spawn from
    Freeda's app tool) inherits the environment of whatever launched it, and a
    long-lived parent can hand it a stale environment. Reading ``.env`` here
    keeps workspace config -- such as ``FREEDA_TURN_RECOVERY_UI`` -- in step with
    the file, matching ``mobile_bridge.py``. ``freeda.py`` already loads ``.env``
    before importing this module in-process, so that path is unchanged; tests
    import the module (they never run it as ``__main__``), so they keep their
    isolated environment.
    """
    from dotenv import load_dotenv

    load_dotenv(path or Path(__file__).with_name(".env"), override=True)


if __name__ == "__main__":
    load_env()

# Dock identity (macOS): re-exec into a real "Freeda Workspace.app" so the tile
# is named and iconed instead of showing the generic Python rocket.
IDENTITY = macos_app.Identity(
    name="Freeda Workspace",
    bundle_id="ai.freeda.workspace",
    icons=("workspace-icon.png", "freeda-avatar.png"),
    script=__file__,
)

# ---------------------------------------------------------------------------
# The UI (Your HTML)
# ---------------------------------------------------------------------------
# (This is the exact HTML you provided, just wrapped in a Python string)
PAGE = r"""<!DOCTYPE html>
<html lang="en" class="h-full antialiased">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Freeda – Desktop Workspace</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<script src="https://cdn.tailwindcss.com/3.4.17"></script>
<script src="https://unpkg.com/lucide@0.454.0/dist/umd/lucide.min.js"></script>
<script>
tailwind.config = { theme: { extend: {
  colors: {
    cyan:  { 50:'#eef3ff',100:'#dde7ff',200:'#bcd0ff',300:'#93b4ff',400:'#6a96ff',500:'#4a78f5',600:'#3a5fdc',700:'#2f4bb0',800:'#273e8a',900:'#1f3068' },
    blue:  { 50:'#eef3ff',100:'#dde7ff',200:'#bcd0ff',300:'#93b4ff',400:'#6a96ff',500:'#4a78f5',600:'#3a5fdc',700:'#2f4bb0',800:'#273e8a',900:'#1f3068' },
    sky:   { 200:'#bcd0ff',300:'#93b4ff',400:'#6a96ff',500:'#4a78f5' },
    violet:{ 200:'#dcc8ff',300:'#c3a4ff',400:'#a56bff',500:'#8b4dff' },
    slate: { 100:'#e7edff',200:'#d3dcf7',300:'#b0bde0',400:'#8a97b8',500:'#66739a',600:'#4a5679',700:'#2c3555',800:'#1a2140',900:'#0e1530',950:'#070c1c' } },
  fontFamily: {
    sans: ['-apple-system','BlinkMacSystemFont','SF Pro Text','Inter','system-ui','sans-serif'],
    display: ['-apple-system','BlinkMacSystemFont','SF Pro Display','Inter','system-ui','sans-serif'],
    mono: ['SF Mono','JetBrains Mono','ui-monospace','monospace'] } } } }
</script>
<style>
:root { --line:rgba(110,140,255,.15); --line2:rgba(110,140,255,.32); --acc:#6a96ff; --acc2:#4a78f5; --vio:#a56bff; --ink:#e7edff; --mute:#8a97b8; --cyan:#6a96ff; }
html, body { background:transparent; }
body { color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,'SF Pro Text','Inter',system-ui,sans-serif; font-size:14px; letter-spacing:-.006em; -webkit-font-smoothing:antialiased; }
::-webkit-scrollbar { width:6px; height:6px; } ::-webkit-scrollbar-track { background:transparent; }
::-webkit-scrollbar-thumb { background:rgba(106,150,255,.24); border-radius:9999px; } ::-webkit-scrollbar-thumb:hover { background:rgba(106,150,255,.5); }
:focus-visible { outline:2px solid var(--acc); outline-offset:2px; }
.display { font-family:-apple-system,BlinkMacSystemFont,'SF Pro Display','Inter',sans-serif; letter-spacing:-.015em; }
.tag { font-size:11px; letter-spacing:.01em; color:var(--mute); font-variant-numeric:tabular-nums; }
.hair { border-color:var(--line); }
.grad-text { background:linear-gradient(90deg,#fff,#b9ccff 60%,#93b4ff); -webkit-background-clip:text; background-clip:text; color:transparent; }

/* Surfaces: windows, widgets, composer, palette, dock all share one panel style */
.glass, .window, .widget { background:linear-gradient(180deg,#0c1530f7,#08101ff2); border:1px solid var(--line); border-radius:18px; box-shadow:0 18px 44px -24px rgba(0,0,0,.85), inset 0 1px 0 rgba(255,255,255,.04); }
.widget { overflow:hidden; }
#leftSidebar { overflow-x:hidden; overflow-y:auto; }
/* Transcript paging keeps its own scroll anchor when prepending older turns;
   the browser's scroll anchoring would otherwise fight that compensation. */
#chatStream { overflow-anchor:none; }
#rightSidebar > .widget { flex-shrink:0; } #rightSidebar { scrollbar-gutter:stable; }
.card { background:#0c1630; border:1px solid var(--line); }
.card-user { background:linear-gradient(135deg,rgba(74,120,245,.34),rgba(74,120,245,.14)); border:1px solid rgba(106,150,255,.42); }
.card-bot { border-left:2px solid var(--acc); }
/* Freeda's chat avatar: the profile portrait, bevelled and rounded to sit with the bubbles. */
.freeda-avatar { position:relative; width:2.25rem; height:2.25rem; flex-shrink:0; border-radius:14px; object-fit:cover; background:#050a1a; border:1px solid rgba(147,197,253,.38); box-shadow:inset 0 1px 0 rgba(255,255,255,.5), inset 0 -4px 8px rgba(2,6,23,.9), inset 0 0 0 1px rgba(255,255,255,.06), 0 0 22px -4px rgba(106,150,255,.85); }
#menubar { background:rgba(5,9,19,.8); backdrop-filter:blur(18px); -webkit-backdrop-filter:blur(18px); border-bottom:1px solid var(--line); }
.titlebar { background:linear-gradient(180deg,rgba(255,255,255,.035),transparent); }
.wh { display:flex; align-items:center; justify-content:space-between; padding:13px 16px 4px; font-weight:600; font-size:14px; letter-spacing:-.012em; }
.wx { width:26px; height:26px; border-radius:8px; display:grid; place-items:center; color:var(--mute); border:1px solid var(--line); transition:all .15s; }
.wx:hover { color:#fff; border-color:var(--line2); background:rgba(106,150,255,.14); }
.chip { border:1px solid var(--line2); background:rgba(106,150,255,.07); color:#d3dcf7; transition:all .15s; }
.chip:hover { background:rgba(106,150,255,.18); border-color:rgba(106,150,255,.7); color:#fff; }

/* Composer */
#composer { transition:border-color .25s, box-shadow .25s; border-radius:22px; }
#composer:focus-within { border-color:rgba(106,150,255,.7); box-shadow:0 0 0 1px rgba(106,150,255,.3), 0 0 28px -6px rgba(106,150,255,.45); }
#composer.code-mode { border-color:#b79bff; animation:codePulse 2.6s ease-in-out infinite; }
@keyframes codePulse { 0%,100% { box-shadow:0 0 0 1px rgba(165,107,255,.55), 0 0 16px rgba(165,107,255,.25); } 50% { box-shadow:0 0 0 1px #c4a6ff, 0 0 32px 2px rgba(165,107,255,.45); } }
.wave { display:flex; align-items:center; gap:3px; height:22px; } .wave i { width:2px; height:7px; border-radius:2px; background:var(--acc); opacity:.6; }
.wave i:nth-child(3n) { height:13px; } .wave i:nth-child(3n+1) { height:10px; } .wave i:nth-child(5n) { height:17px; }
body[data-busy="1"] .wave i { animation:eq 1s ease-in-out infinite; } body[data-busy="1"] .wave i:nth-child(3n) { animation-delay:-.3s; } body[data-busy="1"] .wave i:nth-child(3n+1) { animation-delay:-.6s; }
@keyframes eq { 0%,100% { transform:scaleY(.45); } 50% { transform:scaleY(1.5); } }

/* Outlined capsules (modes, orb views) */
.mode-btn, .view-btn { transition:all .15s; font-weight:500; border:1px solid transparent; }
.mode-btn.on, .view-btn.on { background:rgba(106,150,255,.16); border-color:rgba(106,150,255,.6); color:#e7edff; box-shadow:0 0 14px -4px rgba(106,150,255,.7); }
.mode-btn.on[data-mode="code"] { background:rgba(165,107,255,.18); border-color:rgba(165,107,255,.65); box-shadow:0 0 14px -4px rgba(165,107,255,.75); }
.view-btn { flex:1; padding:5px 0; font-size:12px; border-radius:9px; color:var(--mute); } .view-btn:hover { color:#fff; }

/* Tool calls + message text */
details.tool > summary { list-style:none; cursor:pointer; } details.tool > summary::-webkit-details-marker { display:none; }
details.tool[open] .chev { transform:rotate(90deg); } .chev { transition:transform .15s; }
details.tool pre { white-space:pre-wrap; word-break:break-word; max-height:14rem; overflow:auto; }
/* C5b: a code_task's sub-agent steps nest under its card as a collapsible
   timeline, so the parent card reads as one job with its own steps inside. */
.substeps { margin:8px 0 0 6px; padding-left:10px; border-left:1px solid var(--line2); display:flex; flex-direction:column; gap:6px; }
.substeps > details.tool { background:rgba(3,6,18,.45); border-color:var(--line); }
.substeps > details.tool > summary { font-size:11px; }

/* Replayed OpenCode transcripts: reasoning blocks + per-message status chips. */
details.reason > summary { list-style:none; cursor:pointer; } details.reason > summary::-webkit-details-marker { display:none; }
details.reason[open] .chev { transform:rotate(90deg); }
details.reason pre { white-space:pre-wrap; word-break:break-word; max-height:18rem; overflow:auto; }
/* Reasoning is model prose too: run it through the Markdown renderer, but
   keep it quieter and tighter than the answer it precedes. */
.reason-body { white-space:normal; word-break:break-word; max-height:22rem; overflow:auto; }
.prose-r { font-size:12px; color:#94a3b8; line-height:1.6; }
.prose-r > * + * { margin-top:.45rem; }
.prose-r h1, .prose-r h2, .prose-r h3, .prose-r h4 { font-size:12.5px; color:#c4b5fd; margin-top:.7rem; }
.prose-r strong { color:#e2e8f0; }
.prose-r code { font-size:11px; }
.prose-r pre.code { font-size:11px; max-height:16rem; }
.prose-r blockquote { color:#c7d2fe; }
.err-card { border:1px solid rgba(251,113,133,.35); background:rgba(76,5,25,.32); border-radius:12px; padding:10px 14px; }
.notice { display:flex; align-items:center; gap:.45rem; width:fit-content; max-width:100%; padding:3px 9px; border-radius:8px; font-size:11.5px; border:1px solid; }
.notice.info { color:#b4bffd; border-color:rgba(129,140,248,.25); background:rgba(67,56,202,.10); }
.notice.warn { color:#fcd34d; border-color:rgba(251,191,36,.28); background:rgba(120,53,15,.18); }
.notice.ok { color:#86efac; border-color:rgba(74,222,128,.25); background:rgba(20,83,45,.16); }
.notice.error { color:#fda4af; border-color:rgba(251,113,133,.3); background:rgba(136,19,55,.18); }
#backendPop .cb-opt { display:flex; align-items:center; gap:.5rem; width:100%; text-align:left; padding:.4rem .6rem; border-radius:.6rem; font-size:12.5px; color:#cbd5e1; }
#backendPop .cb-opt:hover { background:rgba(255,255,255,.05); color:#f1f5f9; }
#backendPop .cb-opt.on { background:rgba(34,211,238,.10); color:#a5f3fc; box-shadow:inset 0 0 0 1px rgba(34,211,238,.28); }
#fileDialog.pick .fx-link { display:none; }
.notice button { margin-left:.25rem; padding:0 .45rem; border-radius:6px; border:1px solid currentColor; opacity:.85; } .notice button:hover { opacity:1; }
.att-list { display:flex; flex-wrap:wrap; align-items:flex-end; gap:.4rem; }
.att { display:inline-flex; align-items:center; gap:.45rem; max-width:16rem; padding:4px 8px 4px 5px; border-radius:10px; font-size:12px; color:#cbd5e1; background:rgba(148,163,184,.08); border:1px solid rgba(148,163,184,.2); text-align:left; }
.att:hover { border-color:rgba(34,211,238,.45); }
.att .ico { width:28px; height:28px; flex:none; border-radius:7px; display:flex; align-items:center; justify-content:center; background:rgba(15,23,42,.6); color:#7dd3fc; overflow:hidden; }
.att .ico img { width:100%; height:100%; object-fit:cover; }
.att .n { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; display:block; }
.att .s { color:#64748b; font-size:10.5px; display:block; }
.att .x { margin-left:.15rem; padding:2px; border-radius:6px; color:#94a3b8; } .att .x:hover { background:rgba(244,63,94,.18); color:#fda4af; }
.att.missing { opacity:.6; } .att.bad { border-color:rgba(251,113,133,.45); }
.att-img { display:block; padding:0; border-radius:12px; overflow:hidden; border:1px solid rgba(148,163,184,.22); background:rgba(15,23,42,.6); width:11rem; height:8rem; }
.att-img img { width:100%; height:100%; object-fit:cover; } .att-img:hover { border-color:rgba(34,211,238,.5); }
.att-img.missing { display:flex; align-items:center; justify-content:center; color:#64748b; font-size:11px; }
#composer.drag { outline:2px dashed rgba(34,211,238,.6); outline-offset:3px; }
#lightbox { position:fixed; inset:0; z-index:115; background:rgba(2,6,23,.86); display:flex; flex-direction:column; align-items:center; justify-content:center; gap:.6rem; cursor:zoom-out; }
#lightbox img { max-width:92vw; max-height:84vh; border-radius:10px; box-shadow:0 20px 60px -10px rgba(0,0,0,.8); }
/* In-app file dialog (sits above the workspace, below approvals and the lightbox). */
#fileDialog { position:fixed; inset:0; z-index:110; display:flex; align-items:center; justify-content:center; padding:3vh 3vw; background:rgba(1,4,12,.7); backdrop-filter:blur(8px); -webkit-backdrop-filter:blur(6px); }
#fileDialog.hidden { display:none; }
/* Usage panel (above the workspace and IDE, below approvals and the lightbox). */
#usageLayer { position:fixed; inset:0; z-index:112; display:flex; align-items:center; justify-content:center; padding:3vh 3vw; background:rgba(1,4,12,.7); backdrop-filter:blur(8px); -webkit-backdrop-filter:blur(6px); }
#usageLayer.hidden { display:none; }
#usageLayer .fx-win { grid-template-rows:auto minmax(0,1fr); }
.us-seg { display:inline-flex; padding:2px; border-radius:10px; background:rgba(0,0,0,.3); border:1px solid rgba(0,170,255,.15); flex-shrink:0; }
.us-seg button { padding:4px 10px; border-radius:8px; font-size:12px; color:#8fb7d9; }
.us-seg button:hover { color:#e0f4ff; }
.us-seg button.on { background:rgba(0,163,255,.2); color:#7fdcff; }
.us-title { display:flex; align-items:center; gap:.45rem; font-weight:600; font-size:13.5px; color:#e6f6ff; margin-right:.4rem; flex-shrink:0; }
.us-title svg { width:16px; height:16px; color:#4fa9de; }
.us-body { overflow:auto; padding:1rem 1.1rem 1.2rem; display:flex; flex-direction:column; gap:.9rem; }
.us-cards { display:grid; grid-template-columns:repeat(auto-fill,minmax(132px,1fr)); gap:.55rem; }
.us-card { padding:.6rem .75rem; border-radius:12px; background:rgba(10,24,48,.5); border:1px solid rgba(0,170,255,.12); }
.us-card b { display:block; font-size:17px; font-weight:600; color:#e6f6ff; font-variant-numeric:tabular-nums; }
.us-card span { font-size:10.5px; letter-spacing:.1em; text-transform:uppercase; color:#5f86ab; }
.us-card em { display:block; font-style:normal; font-size:11px; color:#7f9fc0; margin-top:1px; }
.us-cur { padding:.7rem .85rem; border-radius:12px; background:rgba(8,38,90,.35); border:1px solid rgba(0,163,255,.3); font-size:12.5px; color:#bcd8f0; }
.us-cur .bar, .us-bar { height:6px; border-radius:9999px; background:#060b1c; overflow:hidden; border:1px solid rgba(110,140,255,.15); }
.us-cur .bar > i, .us-bar > i { display:block; height:100%; border-radius:9999px; background:linear-gradient(90deg,#22d3ee,#3b82f6); }
.us-bar > i.warn { background:#fbbf24; } .us-bar > i.hot { background:#f43f5e; }
.us-chart { display:flex; align-items:flex-end; gap:3px; height:74px; padding:.4rem .2rem 0; border-bottom:1px solid rgba(0,170,255,.15); }
.us-chart div { flex:1; min-width:3px; display:flex; flex-direction:column-reverse; border-radius:3px 3px 0 0; overflow:hidden; cursor:default; }
.us-chart div:hover { filter:brightness(1.35); }
.us-chart .i { background:#3b82f6; } .us-chart .c { background:#1e3a8a; } .us-chart .o { background:#22d3ee; }
.us-legend { display:flex; gap:.9rem; font-size:11px; color:#7f9fc0; }
.us-legend i { display:inline-block; width:8px; height:8px; border-radius:2px; margin-right:4px; }
.us-tabs { display:flex; align-items:center; gap:.3rem; border-bottom:1px solid rgba(0,170,255,.15); }
.us-tabs button { padding:.45rem .75rem; font-size:12.5px; color:#8fb7d9; border-bottom:2px solid transparent; margin-bottom:-1px; }
.us-tabs button.on { color:#7fdcff; border-color:#00a3ff; }
.us-tabs .chip2 { margin-left:auto; display:inline-flex; align-items:center; gap:.35rem; font-size:11.5px; color:#bcd8f0; padding:2px 4px 2px 9px; border-radius:9999px; background:rgba(0,163,255,.14); border:1px solid rgba(0,163,255,.3); max-width:50%; }
.us-tabs .chip2 span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.us-tabs .chip2 button { padding:0 4px; border:0; margin:0; color:#8fb7d9; }
.us-table { width:100%; border-collapse:collapse; font-size:12px; color:#bcd8f0; font-variant-numeric:tabular-nums; }
.us-table th { position:sticky; top:0; text-align:right; font-weight:500; font-size:10.5px; letter-spacing:.08em; text-transform:uppercase; color:#5f86ab; padding:.4rem .5rem; background:rgba(4,12,28,.97); }
.us-table td { text-align:right; padding:.42rem .5rem; border-top:1px solid rgba(0,170,255,.07); white-space:nowrap; }
.us-table th:first-child, .us-table td:first-child { text-align:left; }
.us-table td:first-child { max-width:340px; overflow:hidden; text-overflow:ellipsis; }
.us-table tr.click { cursor:pointer; } .us-table tr.click:hover td { background:rgba(0,163,255,.07); }
.us-table tr.cur td:first-child { box-shadow:inset 2px 0 0 #00a3ff; }
.us-table .sub { display:block; font-size:10.5px; color:#5f86ab; overflow:hidden; text-overflow:ellipsis; }
.us-table .us-bar { width:84px; display:inline-block; vertical-align:middle; margin-right:.4rem; }
.us-pill { display:inline-block; font-size:10px; padding:0 6px; border-radius:9999px; border:1px solid rgba(0,170,255,.25); color:#8fb7d9; margin-left:4px; }
.us-pill.est { border-color:rgba(251,191,36,.4); color:#fcd34d; }
.us-empty { padding:2rem; text-align:center; color:#5f86ab; font-size:12.5px; }
.us-warn { font-size:12px; color:#fcd34d; }
.fx-win { width:min(1120px,100%); height:min(84vh,780px); display:grid; grid-template-rows:auto minmax(0,1fr) auto; background:rgba(4,12,28,.93); backdrop-filter:blur(28px) saturate(140%); -webkit-backdrop-filter:blur(28px) saturate(140%); border:1px solid rgba(0,170,255,.25); border-radius:18px; box-shadow:0 30px 80px -20px rgba(0,0,0,.85), 0 0 60px -28px #00d2ff; overflow:hidden; color:#cfe8ff; animation:fxIn .16s ease-out; }
@keyframes fxIn { from { opacity:0; transform:translateY(8px) scale(.985); } }
.fx-head { display:flex; align-items:center; gap:.4rem; padding:.65rem .8rem; border-bottom:1px solid rgba(0,170,255,.15); background:rgba(2,8,20,.55); }
.fx-btn { display:inline-flex; align-items:center; justify-content:center; flex-shrink:0; width:30px; height:30px; border-radius:9px; color:#8fb7d9; border:1px solid transparent; transition:background .12s, color .12s, border-color .12s; }
.fx-btn svg { width:16px; height:16px; }
.fx-btn:hover:not(:disabled) { background:rgba(0,163,255,.12); color:#e0f4ff; border-color:rgba(0,170,255,.25); }
.fx-btn:disabled { opacity:.3; cursor:default; }
.fx-btn.on { background:rgba(0,163,255,.18); color:#7fdcff; border-color:rgba(0,170,255,.35); }
.fx-crumbs { flex:1; min-width:0; display:flex; align-items:center; gap:1px; height:32px; padding:0 .4rem; border-radius:10px; background:rgba(0,0,0,.25); border:1px solid rgba(0,170,255,.12); overflow:hidden; cursor:text; }
.fx-crumbs:focus-within { border-color:#00a3ff; box-shadow:0 0 0 3px rgba(0,163,255,.15); }
.fx-crumbs button { flex-shrink:1; min-width:24px; max-width:200px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; padding:2px 6px; border-radius:6px; font-size:12.5px; color:#9cc3e4; cursor:pointer; }
.fx-crumbs button:hover { background:rgba(0,163,255,.14); color:#fff; }
.fx-crumbs button:last-of-type { flex-shrink:0; color:#e6f6ff; font-weight:600; }
.fx-crumbs .sep { flex-shrink:0; color:#3b5878; }
.fx-crumbs .sep svg { width:12px; height:12px; }
.fx-crumbs input { flex:1; min-width:0; background:transparent; outline:none; font:12.5px ui-monospace, Menlo, monospace; color:#e6f6ff; }
.fx-search { display:flex; align-items:center; gap:.4rem; width:200px; flex-shrink:0; height:32px; padding:0 .6rem; border-radius:10px; background:rgba(0,0,0,.25); border:1px solid rgba(0,170,255,.12); color:#6f93b5; }
.fx-search svg { width:14px; height:14px; flex-shrink:0; }
.fx-search:focus-within { border-color:#00a3ff; box-shadow:0 0 0 3px rgba(0,163,255,.15); }
.fx-search input { flex:1; min-width:0; background:transparent; outline:none; font-size:12.5px; color:#e6f6ff; }
.fx-search input::placeholder { color:#4f7396; }
.fx-div { width:1px; height:20px; background:rgba(0,170,255,.15); margin:0 .15rem; flex-shrink:0; }
.fx-mid { display:grid; grid-template-columns:200px minmax(0,1fr); min-height:0; }
.fx-mid.insp { grid-template-columns:200px minmax(0,1fr) 264px; }
.fx-mid:not(.insp) .fx-insp { display:none; }
.fx-side { overflow:auto; padding:.4rem .5rem .8rem; border-right:1px solid rgba(0,170,255,.12); background:rgba(2,8,20,.35); }
.fx-side h4 { font-size:10px; letter-spacing:.14em; text-transform:uppercase; color:#4f7396; padding:.75rem .6rem .3rem; }
.fx-loc { display:flex; align-items:center; gap:.55rem; width:100%; padding:.38rem .6rem; border-radius:9px; font-size:12.5px; color:#a9c8e4; text-align:left; }
.fx-loc svg { width:15px; height:15px; flex-shrink:0; color:#4fa9de; }
.fx-loc span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.fx-loc:hover { background:rgba(0,163,255,.1); color:#fff; }
.fx-loc.on { background:rgba(8,38,90,.7); color:#7fdcff; box-shadow:inset 2px 0 0 #00a3ff; }
.fx-body { position:relative; overflow:auto; padding:.9rem; outline:none; }
.fx-body:focus-visible { box-shadow:inset 0 0 0 1px rgba(0,163,255,.35); }
.fx-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(116px, 1fr)); gap:.6rem; }
.fx-card { display:flex; flex-direction:column; align-items:center; gap:.3rem; padding:.7rem .45rem .55rem; border-radius:14px; background:rgba(10,24,48,.45); border:1px solid rgba(0,170,255,.1); user-select:none; transition:background .12s, border-color .12s, transform .12s; }
.fx-card:hover { background:rgba(14,36,70,.6); border-color:rgba(0,170,255,.3); transform:translateY(-1px); }
.fx-card.sel, .fx-row.sel { background:rgba(8,38,90,.82); border-color:#00a3ff; box-shadow:0 0 18px -4px rgba(0,163,255,.55); }
.fx-card.dim, .fx-row.dim { opacity:.38; }
.fx-card.hid .fx-name, .fx-row.hid .nm span { font-style:italic; opacity:.75; }
.fx-thumb { width:72px; height:58px; display:flex; align-items:center; justify-content:center; border-radius:10px; overflow:hidden; }
.fx-thumb img { width:100%; height:100%; object-fit:cover; border-radius:8px; }
.fx-thumb svg { width:38px; height:38px; stroke-width:1.5; }
.fx-name { width:100%; font-size:12px; line-height:1.25; color:#dcefff; text-align:center; word-break:break-word; display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }
.fx-sub { font-size:10.5px; color:#5f84a8; white-space:nowrap; }
.c-dir { color:#38bdf8; } .c-img { color:#c084fc; } .c-code { color:#34d399; } .c-doc { color:#fbbf24; }
.c-arc { color:#fb923c; } .c-media { color:#f472b6; } .c-file { color:#94a3b8; }
.fx-lhead, .fx-row { display:grid; grid-template-columns:minmax(0,1fr) 150px 130px 76px; gap:.75rem; align-items:center; padding:.36rem .6rem; }
.fx-lhead { position:sticky; top:-.9rem; z-index:1; margin:-.9rem -.9rem .3rem; padding:.55rem 1.5rem; background:rgba(4,12,28,.96); border-bottom:1px solid rgba(0,170,255,.12); }
.fx-lhead button { display:flex; align-items:center; gap:.25rem; font-size:10.5px; letter-spacing:.1em; text-transform:uppercase; color:#4f7396; text-align:left; }
.fx-lhead button:hover, .fx-lhead button.on { color:#7fdcff; }
.fx-lhead svg { width:11px; height:11px; }
.fx-row { border-radius:9px; border:1px solid transparent; color:#cfe3f7; font-size:12.5px; user-select:none; }
.fx-row:hover { background:rgba(14,36,70,.5); }
.fx-row .nm { display:flex; align-items:center; gap:.55rem; min-width:0; }
.fx-row .nm span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.fx-row svg { width:16px; height:16px; flex-shrink:0; }
.fx-row .mut { color:#6f93b5; font-size:11.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.fx-state { position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; gap:.6rem; color:#6f93b5; font-size:13px; text-align:center; padding:2rem; }
.fx-state svg { width:34px; height:34px; color:#2f5577; }
.fx-state .err { max-width:420px; color:#fda4af; font-size:12.5px; }
.fx-state button { font-size:12px; color:#7fdcff; padding:.3rem .8rem; border-radius:8px; border:1px solid rgba(0,170,255,.3); }
.fx-state button:hover { background:rgba(0,163,255,.12); }
.fx-insp { overflow:auto; border-left:1px solid rgba(0,170,255,.12); background:rgba(2,8,20,.35); padding:1rem; display:flex; flex-direction:column; gap:.85rem; }
.fx-prev { height:170px; flex-shrink:0; display:flex; align-items:center; justify-content:center; border-radius:14px; background:rgba(0,0,0,.3); border:1px solid rgba(0,170,255,.12); overflow:hidden; }
.fx-prev img { max-width:100%; max-height:100%; object-fit:contain; }
.fx-prev pre { align-self:stretch; width:100%; margin:0; padding:.6rem .7rem; font:10.5px/1.45 ui-monospace, Menlo, monospace; color:#9fc4e4; white-space:pre-wrap; word-break:break-all; overflow:hidden; }
.fx-prev svg { width:56px; height:56px; stroke-width:1.3; }
.fx-ttl { font-size:14px; font-weight:600; color:#eaf7ff; word-break:break-word; line-height:1.3; }
.fx-meta { display:grid; grid-template-columns:auto minmax(0,1fr); gap:.4rem .8rem; font-size:11.5px; margin:0; }
.fx-meta dt { color:#4f7396; } .fx-meta dd { color:#bcd8f0; word-break:break-all; margin:0; }
.fx-acts { display:flex; flex-direction:column; gap:.35rem; margin-top:auto; }
.fx-act { display:flex; align-items:center; gap:.5rem; padding:.45rem .65rem; border-radius:9px; font-size:12px; color:#a9c8e4; background:rgba(0,163,255,.06); border:1px solid rgba(0,170,255,.14); }
.fx-act:hover { background:rgba(0,163,255,.14); color:#fff; }
.fx-act svg { width:14px; height:14px; }
.fx-act kbd { margin-left:auto; font:10px ui-monospace, Menlo, monospace; color:#4f7396; }
.fx-foot { display:flex; align-items:center; gap:.6rem; padding:.65rem .9rem; border-top:1px solid rgba(0,170,255,.15); background:rgba(2,8,20,.55); }
.fx-sum { flex:1; min-width:0; font-size:12px; color:#7d9fc0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.fx-sel { height:32px; border-radius:9px; background:rgba(0,0,0,.3); border:1px solid rgba(0,170,255,.18); color:#bcd8f0; font-size:12px; padding:0 .5rem; outline:none; }
.fx-sel option { background:#06142b; }
.fx-link { font-size:11.5px; color:#4f7396; text-decoration:underline dotted; text-underline-offset:3px; white-space:nowrap; }
.fx-link:hover { color:#7fdcff; }
.fx-cancel { height:34px; padding:0 1rem; border-radius:10px; font-size:13px; color:#a9c8e4; border:1px solid rgba(0,170,255,.18); }
.fx-cancel:hover { background:rgba(255,255,255,.05); color:#fff; }
.fx-ok { height:34px; min-width:96px; padding:0 1.1rem; border-radius:10px; font-size:13px; font-weight:600; color:#001526; background:linear-gradient(180deg,#38d4ff,#00a3ff); box-shadow:0 0 22px -6px #00a3ff; }
.fx-ok:disabled { opacity:.35; box-shadow:none; cursor:default; }
.fx-ok:not(:disabled):hover { filter:brightness(1.1); }
@media (max-width: 860px) { .fx-mid, .fx-mid.insp { grid-template-columns:minmax(0,1fr); } .fx-side, .fx-insp { display:none; } .fx-search { width:140px; } }
.status-chip { display:inline-flex; align-items:center; gap:.4rem; padding:2px 8px; border-radius:8px; }
.turn-attribution { align-self:flex-start; }
.transcript-copy { display:inline-grid; place-items:center; width:22px; height:22px; margin:-3px -4px -3px 2px; border-radius:6px; color:#7186aa; opacity:0; pointer-events:none; transition:opacity .12s, color .12s, background .12s; }
.transcript-copy:hover, .transcript-copy:focus-visible { color:#dbeafe; background:rgba(106,150,255,.18); outline:none; }
.turn-attribution:hover .transcript-copy, .turn-attribution:focus-within .transcript-copy,
.prompt-copy-wrap:hover .transcript-copy, .prompt-copy-wrap:focus-within .transcript-copy { opacity:1; pointer-events:auto; }
.transcript-copy svg { width:13px; height:13px; }
.prompt-copy-wrap { position:relative; display:inline-flex; max-width:100%; }
.prompt-copy-wrap .card-user { padding-right:2.85rem !important; }
.prompt-copy-wrap .transcript-copy { position:absolute; top:7px; right:7px; margin:0; }
@keyframes spin { to { transform:rotate(360deg); } } .spin { animation:spin 1s linear infinite; }
.caret > :last-child::after, .caret:empty::after { content:'▍'; color:var(--acc); animation:blink 1s steps(1) infinite; } @keyframes blink { 50% { opacity:0; } }
.prose-f { line-height:1.65; } .prose-f strong { font-weight:600; color:#fff; }
.prose-f code { font-family:'SF Mono','JetBrains Mono',monospace; font-size:12px; padding:1px 6px; border-radius:6px; background:rgba(106,150,255,.12); border:1px solid rgba(106,150,255,.24); color:#bcd0ff; }
.prose-f pre.code { font-family:'SF Mono','JetBrains Mono',monospace; font-size:12px; margin:8px 0; padding:12px 14px; border-radius:12px; background:#050916; border:1px solid var(--line); color:#d3dcf7; overflow:auto; max-height:24rem; white-space:pre; }
/* Markdown blocks in assistant replies: headings, lists, quotes, rules, tables. */
.prose-f > * { margin:0; } .prose-f > * + * { margin-top:.55rem; }
.prose-f h1, .prose-f h2, .prose-f h3, .prose-f h4 { font-weight:600; color:#fff; line-height:1.35; margin-top:.9rem; }
.prose-f h1 { font-size:1.3rem; } .prose-f h2 { font-size:1.16rem; } .prose-f h3 { font-size:1.05rem; } .prose-f h4 { font-size:.98rem; }
.prose-f ul, .prose-f ol { padding-left:1.15rem; } .prose-f ul { list-style:disc; } .prose-f ol { list-style:decimal; }
.prose-f li { margin-top:.2rem; padding-left:.15rem; } .prose-f li::marker { color:#64748b; }
.prose-f blockquote { border-left:3px solid rgba(106,150,255,.4); padding:.15rem .8rem; margin-left:0; color:#c7d2fe; background:rgba(106,150,255,.06); border-radius:0 8px 8px 0; }
.prose-f hr { border:0; border-top:1px solid var(--line); margin:.85rem 0; }
.prose-f a { color:#7dd3fc; text-decoration:underline; text-underline-offset:2px; }
.prose-f del { color:#94a3b8; }
.prose-f table { width:100%; border-collapse:collapse; font-size:12.5px; word-break:break-word; }
.prose-f th, .prose-f td { border:1px solid var(--line); padding:.35rem .55rem; text-align:left; vertical-align:top; }
.prose-f th { background:rgba(106,150,255,.09); color:#e2e8f0; font-weight:600; }

/* Orb dock (lower left of the left column) */
#orbDock { position:relative; height:19rem; flex-shrink:0; overflow:hidden; border-top:1px solid var(--line); background:radial-gradient(75% 62% at 50% 38%, rgba(74,120,245,.18), transparent 75%); }
#stage { position:absolute; inset:0 0 3.6rem 0; }
#stage canvas { position:absolute; inset:0; width:100%; height:100%; pointer-events:none; }
#orbFace { position:absolute; opacity:0; pointer-events:none; filter:drop-shadow(0 0 16px rgba(106,150,255,.5)); transition:filter .8s; }
#orbDock[data-state="thinking"] #orbFace { filter:hue-rotate(62deg) drop-shadow(0 0 22px rgba(165,107,255,.75)); }
#orbDock[data-state="speaking"] #orbFace { filter:brightness(1.15) saturate(1.2) drop-shadow(0 0 24px rgba(106,150,255,.8)); }
#orbDock[data-state="listening"] #orbFace { filter:drop-shadow(0 0 22px rgba(106,150,255,.7)); }
.dots::after { content:''; animation:dots 1.4s steps(4) infinite; } @keyframes dots { 0% { content:''; } 25% { content:'.'; } 50% { content:'..'; } 75% { content:'...'; } }
/* Rolling loader: shown at the end of the stream while a turn is running. */
#loader { display:none; align-items:center; gap:.75rem; max-width:56rem; margin:0 auto; width:100%; padding:2px 0 2px 3.1rem; }
#loader.on { display:flex; }
#loader .roll { position:relative; width:46px; height:4px; border-radius:9999px; overflow:hidden; background:rgba(106,150,255,.16); flex-shrink:0; }
#loader .roll::after { content:''; position:absolute; inset:0 auto 0 0; width:40%; border-radius:9999px; background:linear-gradient(90deg,transparent,var(--acc),var(--vio),transparent); animation:rollbar 1.15s cubic-bezier(.4,0,.2,1) infinite; }
@keyframes rollbar { from { transform:translateX(-110%); } to { transform:translateX(260%); } }
#loader .lbl { font-size:12px; background:linear-gradient(90deg,#6a7a9f 0%,#e7edff 45%,#6a7a9f 90%); background-size:220% 100%; -webkit-background-clip:text; background-clip:text; color:transparent; animation:shimmer 2s linear infinite; }
@keyframes shimmer { from { background-position:120% 0; } to { background-position:-100% 0; } }
#loader .el { font-size:11px; color:var(--mute); font-variant-numeric:tabular-nums; }
.tool-timer { color:var(--mute); font-variant-numeric:tabular-nums; }
#jumpLatest { position:absolute; left:50%; bottom:.9rem; transform:translateX(-50%); z-index:20; display:none; align-items:center; gap:.4rem; padding:5px 12px; font-size:12px; border-radius:9999px; color:#e7edff; background:rgba(12,22,48,.94); border:1px solid var(--line2); box-shadow:0 10px 30px -10px rgba(0,0,0,.8); cursor:pointer; }
#jumpLatest.on { display:flex; } #jumpLatest:hover { border-color:rgba(106,150,255,.7); }
#chatStream { overscroll-behavior:contain; overflow-anchor:none; }

/* Per-turn fold: one status line per turn holding the work (thoughts, tool calls,
   notices) behind a chevron, the way the phone's TurnProgress does. The reply
   bubble stays visible below, so a collapsed fold still shows the answer. */
.fold { display:flex; flex-direction:column; gap:.35rem; }
.fold-line { display:flex; align-items:center; gap:.5rem; width:100%; padding:6px 10px; text-align:left; border-radius:.75rem; border:1px solid rgba(255,255,255,.08); background:rgba(255,255,255,.02); color:#b0bde0; font-size:12px; cursor:pointer; }
.fold-line:hover { border-color:rgba(106,150,255,.35); background:rgba(106,150,255,.05); }
.fold-dot { flex:none; width:6px; height:6px; border-radius:9999px; background:#35d6e8; }
.fold[data-tone="error"] .fold-dot { background:#f87171; }
.fold[data-tone="done"] .fold-dot { background:#4ade80; }
.fold[data-tone="active"] .fold-dot { animation:foldpulse 1.7s ease-in-out infinite; }
@keyframes foldpulse { 0%,100% { opacity:.35; } 50% { opacity:1; } }
.fold-label { color:#dbe4ff; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.fold-meta { margin-left:auto; color:#8a97b8; font-size:11px; font-variant-numeric:tabular-nums; white-space:nowrap; }
.fold-chev { flex:none; width:14px; height:14px; color:#9aa6c4; }
.fold-tail { color:#b9c6e6; font-size:13px; line-height:1.45; white-space:pre-wrap; padding:0 2px; }
.turn:not(.fold-open) > .fold-body { display:none; }
@media (prefers-reduced-motion: reduce) { .fold-dot { animation:none !important; } }
@media (prefers-reduced-motion: reduce) { #loader .roll::after, #loader .lbl, #composer.code-mode, .spin, .caret > :last-child::after, .caret:empty::after, .dots::after, body[data-busy="1"] .wave i { animation:none; } }

/* Reusable approval card: skill drafts today, any tool tomorrow. */
#approvalLayer { position:fixed; inset:0; z-index:120; display:flex; align-items:center; justify-content:center; padding:24px; background:rgba(3,7,18,.66); backdrop-filter:blur(7px); -webkit-backdrop-filter:blur(7px); }
#approvalLayer.hidden { display:none; }
.fap-card { position:relative; width:100%; max-width:580px; border-radius:24px; padding:24px; color:#e7edff; user-select:text; background:linear-gradient(180deg,rgba(8,18,37,.98),rgba(6,13,28,.98)); border:1px solid rgba(59,130,246,.22); box-shadow:0 28px 80px -24px rgba(2,6,23,.95),0 0 0 1px rgba(59,130,246,.05),inset 0 1px 0 rgba(255,255,255,.04); backdrop-filter:blur(20px); -webkit-backdrop-filter:blur(20px); }
.fap-head { display:flex; align-items:center; justify-content:space-between; gap:12px; padding-bottom:16px; }
.fap-head-left { display:flex; align-items:center; gap:12px; min-width:0; }
.fap-icon { display:flex; align-items:center; justify-content:center; width:32px; height:32px; flex-shrink:0; border-radius:9999px; border:1px solid rgba(96,165,250,.5); background:rgba(59,130,246,.1); color:#60a5fa; box-shadow:0 0 12px rgba(59,130,246,.3); }
.fap-title { font-size:18px; font-weight:600; letter-spacing:.01em; color:#fff; }
.fap-x { padding:4px; border-radius:8px; color:#94a3b8; transition:color .15s,background .15s; }
.fap-x:hover { color:#fff; background:rgba(59,130,246,.12); }
.fap-message { margin-bottom:16px; font-size:13.5px; line-height:1.65; color:#cbd5e1; white-space:pre-wrap; }
.fap-message.hidden { display:none; }
.fap-code { margin-bottom:20px; padding:16px; border-radius:16px; background:rgba(4,9,20,.8); border:1px solid rgba(30,64,175,.4); }
.fap-code.hidden { display:none; }
.fap-code-row { display:flex; align-items:flex-start; justify-content:space-between; gap:12px; }
.fap-code-left { display:flex; align-items:flex-start; gap:12px; min-width:0; }
.fap-prompt { margin-top:1px; color:#60a5fa; font-family:'SF Mono','JetBrains Mono',monospace; font-weight:500; user-select:none; }
.fap-pre { margin:0; max-height:15rem; overflow:auto; white-space:pre-wrap; word-break:break-word; font-family:'SF Mono','JetBrains Mono',monospace; font-size:12.5px; line-height:1.7; color:rgba(147,197,253,.92); }
.fap-copy { flex-shrink:0; padding:6px; border-radius:8px; color:#94a3b8; transition:color .15s,background .15s; }
.fap-copy:hover { color:#93c5fd; background:rgba(59,130,246,.12); }
.fap-meta { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; padding-bottom:20px; border-bottom:1px solid rgba(30,64,175,.3); }
.fap-meta.hidden { display:none; }
.fap-meta-item { display:flex; align-items:center; gap:12px; min-width:0; }
.fap-meta-icon { flex-shrink:0; color:rgba(96,165,250,.8); }
.fap-meta-label { display:block; font-size:11px; font-weight:500; color:#94a3b8; }
.fap-meta-value { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-family:'SF Mono','JetBrains Mono',monospace; font-size:11px; color:#cbd5e1; }
.fap-foot { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:16px; padding-top:20px; }
.fap-question { font-size:13px; font-weight:500; color:#cbd5e1; }
.fap-actions { display:flex; align-items:center; gap:12px; }
.fap-btn { border-radius:12px; padding:10px 20px; font-size:13px; font-weight:500; transition:all .15s; }
.fap-deny { border:1px solid rgba(30,64,175,.5); background:rgba(23,37,84,.2); color:#e2e8f0; }
.fap-deny:hover { border-color:rgba(59,130,246,.5); background:rgba(30,58,138,.3); }
.fap-approve { display:flex; align-items:center; gap:8px; background:#2563eb; color:#fff; box-shadow:0 0 20px rgba(37,99,235,.5); }
.fap-approve:hover { background:#3b82f6; box-shadow:0 0 25px rgba(59,130,246,.7); }
.fap-options { display:flex; align-items:center; gap:12px; }
.fap-options.hidden { display:none; }
.fap-alt { border:1px solid rgba(52,211,153,.45); background:rgba(16,185,129,.12); color:#a7f3d0; }
.fap-alt:hover { border-color:rgba(52,211,153,.7); background:rgba(16,185,129,.22); color:#d1fae5; }
/* Multi-field question form (OpenCode's question tool). */
.fap-fields { display:flex; flex-direction:column; gap:18px; padding-bottom:20px; border-bottom:1px solid rgba(30,64,175,.3); max-height:52vh; overflow:auto; }
.fap-fields.hidden { display:none; }
.fap-field { display:flex; flex-direction:column; gap:8px; }
.fap-field-title { font-size:13.5px; font-weight:600; color:#e2e8f0; }
.fap-field-desc { font-size:12.5px; line-height:1.6; color:#94a3b8; white-space:pre-wrap; }
.fap-field-opts { display:flex; flex-wrap:wrap; gap:8px; }
.fap-opt { border:1px solid rgba(30,64,175,.5); background:rgba(23,37,84,.25); color:#cbd5e1; border-radius:10px; padding:8px 14px; font-size:12.5px; text-align:left; transition:all .15s; }
.fap-opt:hover { border-color:rgba(59,130,246,.6); background:rgba(30,58,138,.35); }
.fap-opt.sel { border-color:rgba(52,211,153,.7); background:rgba(16,185,129,.2); color:#d1fae5; box-shadow:0 0 0 1px rgba(52,211,153,.35); }
.fap-opt-desc { display:block; margin-top:3px; font-size:11px; line-height:1.45; color:#94a3b8; }
.fap-input { box-sizing:border-box; width:100%; border-radius:10px; border:1px solid rgba(30,64,175,.5); background:rgba(4,9,20,.7); color:#e2e8f0; font-size:12.5px; padding:9px 12px; outline:none; }
.fap-input:focus { border-color:rgba(59,130,246,.7); box-shadow:0 0 0 2px rgba(59,130,246,.18); }
@media (max-width:640px) { .fap-meta { grid-template-columns:1fr; } .fap-foot { flex-direction:column; align-items:flex-start; } .fap-actions { width:100%; justify-content:flex-end; } }
/* IDE overlay (ide.PAGE in an iframe): above the workspace, below dialogs/approvals. */
#ideLayer { position:fixed; inset:0; z-index:105; display:flex; padding:18px; background:rgba(2,6,18,.58); -webkit-backdrop-filter:blur(12px); backdrop-filter:blur(12px); animation:ideIn .18s ease-out; }
#ideLayer.hidden { display:none; }
#ideShell { position:relative; flex:1; border-radius:18px; box-shadow:0 30px 90px rgba(0,0,0,.65), 0 0 0 1px rgba(80,130,220,.18); }
#ideFrame { position:absolute; inset:0; width:100%; height:100%; border:0; border-radius:18px; background:transparent; color-scheme:dark; }
@keyframes ideIn { from { opacity:0; transform:scale(.985); } to { opacity:1; transform:none; } }
.cardact { display:inline-flex; align-items:center; gap:.3rem; padding:.2rem .55rem; border-radius:999px; font-size:10.5px; color:#94a3b8; border:1px solid rgba(148,163,184,.18); background:rgba(255,255,255,.02); }
.cardact:hover { color:#a5f3fc; border-color:rgba(34,211,238,.45); background:rgba(34,211,238,.08); }
.cardact svg { width:12px; height:12px; }
.rowact { display:none; gap:.25rem; }
.group:hover .rowact, .group:focus-within .rowact { display:flex; }
.group:hover .rowage, .group:focus-within .rowage { display:none; }
.rowact button { width:24px; height:24px; display:grid; place-items:center; border-radius:7px; color:#94a3b8; }
.rowact button:hover { color:#a5f3fc; background:rgba(34,211,238,.1); }
.rowact svg { width:14px; height:14px; }
</style>
</head>

<body class="h-full overflow-hidden flex flex-col select-none" data-busy="0">
<!-- Desktop -->
<div id="desktop" class="relative z-10 flex-1 min-h-0 flex gap-3 p-3">

  <!-- Left widget: workspace + Freeda orb (lower left) -->
  <aside id="leftSidebar" class="widget w-[19rem] shrink-0 flex flex-col min-h-0">
    <div class="p-4 space-y-3.5 border-b hair">
      <div class="relative">
        <i data-lucide="search" class="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"></i>
        <input type="text" placeholder="Search chats, files, projects" class="w-full bg-[#060b1c]/70 text-[13px] placeholder-slate-500 rounded-xl pl-9 pr-3 py-2 border border-blue-300/15 focus:outline-none focus:border-blue-300/60 select-text">
      </div>
      <div class="flex p-1 bg-[#060b1c]/70 rounded-xl border border-blue-300/10 text-[13px] font-medium text-slate-400" role="tablist">
        <button onclick="switchTab('chats')" id="tab-chats" class="flex-1 py-1 rounded-lg bg-blue-500/25 text-cyan-200">Chats</button>
        <button onclick="switchTab('projects')" id="tab-projects" class="flex-1 py-1 rounded-lg hover:text-slate-200">Projects</button>
        <button style="margin-left: 0.6rem;" class="wx" title="New session" onclick="bridgeCall('new_session')" aria-label="New session"><i data-lucide="square-plus" class="w-4 h-4"></i></button>
      </div>
    </div>
    <div class="flex-1 min-h-[9rem] overflow-y-auto p-3">
        <div id="section-chats" class="space-y-1.5">
          <div id="recentChats" class="space-y-1.5">
            <p class="tag px-2 py-1">Loading sessions&hellip;</p>
          </div>
        </div>
        <div id="section-projects" class="space-y-2 hidden">
          <div id="recentProjects" class="space-y-2">
            <p class="tag px-2 py-1">Loading OpenCode projects&hellip;</p>
          </div>
        </div>
      </div>


      <!-- ORB DOCK: lower left. Views mirror orb_widget.py layers -->
      <section id="orbDock" data-state="idle">
        <div id="stage">
          <canvas id="orbBack"></canvas>
          <img id="orbFace" src="freeda-face.png" alt="">
          <canvas id="orbFront"></canvas>
          <div id="avatarBox" class="absolute inset-0 cursor-pointer" title="Click to pulse Freeda"></div>
          <div class="absolute left-4 top-3 pointer-events-none">
            <div class="display text-[15px] font-semibold text-white leading-none" style="display:none;">Freeda</div>
            <div class="tag text-cyan-300 mt-1.5"><span id="orbLabel">Idle</span><span id="orbDots" class="dots"></span></div>
          </div>
          <div class="absolute right-3 top-3 flex items-center gap-2">
            <span id="voiceStatus" class="tag">Speech on</span>
            <button id="voiceToggleBtn" onclick="toggleVoice()" class="w-8 h-8 rounded-full bg-cyan-300 text-white shadow-[0_0_20px_rgba(106,150,255,.7)] flex items-center justify-center" aria-label="Toggle speech"><i data-lucide="volume-2" class="w-4 h-4"></i></button>
          </div>
        </div>
        <div id="viewSwitch" style="display: flex;border: none;" class="absolute inset-x-3 bottom-3 flex gap-1 p-1 rounded-xl bg-[#050a1a]/85 border border-slate-700/50" role="radiogroup" aria-label="Orb view (V to cycle)" style="display: block;">
          <div style="margin:auto;" class="wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
      
        </div>
      </section>
  </aside>

  <!-- Center: chat window -->
  <main class="window flex-1 flex flex-col min-w-0 min-h-0 overflow-hidden">
    <div class="titlebar h-14 px-4 grid grid-cols-[auto_1fr_auto] items-center gap-4 border-b hair shrink-0 pywebview-drag-region" style="display: inline-flex;
  justify-content: space-between;">
      <div class="min-w-0"><h2 id="sessionTitle" class="display text-[14px] font-semibold truncate">New session</h2><p id="modeDesc" class="tag truncate"></p></div>
      <div id="modeSwitch" class="flex p-1 bg-[#060b1c]/70 rounded-xl border border-blue-300/15 text-[13px]" role="radiogroup" aria-label="Freeda mode"></div>
    </div>

    <div class="relative flex-1 min-h-0 flex flex-col">
    <button id="jumpLatest" type="button" onclick="scrollDown(true)"><i data-lucide="arrow-down" class="w-3.5 h-3.5"></i>Jump to latest</button>
    <div id="chatStream" class="flex-1 overflow-y-auto px-6 py-7 space-y-6 select-text">
      <div id="welcome" class="max-w-2xl mx-auto pt-[9vh]">
          <h3 class="display text-[30px] font-semibold grad-text leading-tight">Welcome sir.</h3>
          <p class="text-slate-400 mt-2 text-[14px]">What are we working on today?</p>
          <br>
          <p class="text-slate-400 mt-2 text-[10px]">Type <span class="font-mono text-cyan-300">/</span> to use a tool.</p>
          <div class="flex flex-wrap gap-2.5 mt-6">
            <button class="chip rounded-full px-4 py-2 text-[13px] text-slate-200" onclick="quick('Summarize my inbox')">Summarize my inbox</button>
            <button class="chip rounded-full px-4 py-2 text-[13px] text-slate-200" onclick="quick('What\'s on my calendar?')">What's on my calendar?</button>
            <button class="chip rounded-full px-4 py-2 text-[13px] text-slate-200" onclick="quick('Check Jira updates')">Check Jira updates</button>
            <button class="chip rounded-full px-4 py-2 text-[13px] text-slate-200" onclick="quick('Draft a response')">Draft a response</button>
          </div>
        </div>
    </div>
    <div class="shrink-0 px-6 pb-1 max-w-4xl w-full mx-auto flex justify-end items-center gap-1">
      <button id="refreshLiveTurn" type="button" onclick="refreshLiveTurn()" class="text-[11px] text-slate-400 hover:text-cyan-200 inline-flex items-center gap-1.5 px-2 py-1 rounded-lg hover:bg-white/5" title="Recover the latest live turn from any device">
        <i data-lucide="refresh-cw" class="w-3 h-3"></i><span>Refresh live turn</span>
      </button>
      <button id="takeoverLiveTurn" type="button" onclick="workFromHere()" disabled class="text-[11px] text-slate-400 hover:text-cyan-200 inline-flex items-center gap-1.5 px-2 py-1 rounded-lg hover:bg-white/5 opacity-40 disabled:cursor-default" title="Continue this turn in this window and receive its approval cards">
        <i data-lucide="laptop" class="w-3 h-3"></i><span>Work from here</span>
      </button>
      <span id="liveTurnRefreshStatus" class="text-[10px] text-slate-500 self-center ml-2"></span>
    </div>
    </div>

    <div class="px-5 pb-5 pt-2 shrink-0 relative z-30">
      <div class="max-w-3xl mx-auto relative">
        <div id="palette" class="hidden absolute bottom-full left-0 right-0 mb-2 glass rounded-2xl overflow-hidden max-h-64 overflow-y-auto z-40 shadow-[0_20px_60px_-20px_rgba(37,99,235,.7)]" role="listbox" aria-label="Freeda tools"></div>
        <div id="backendPop" class="hidden absolute bottom-full left-0 mb-2 w-[22rem] max-w-full glass rounded-2xl p-3 z-40 space-y-3 shadow-[0_20px_60px_-20px_rgba(37,99,235,.7)]" role="dialog" aria-label="Code backend"></div>

          <form id="composer" onsubmit="handleSend(event)" class="glass p-3 space-y-2">
            <div id="attachTray" class="att-list px-2 pt-1 hidden" aria-label="Attachments"></div>
            <input id="filePicker" type="file" multiple class="hidden">
            <textarea id="userPrompt" rows="2" class="w-full bg-transparent text-[14px] placeholder-slate-500 resize-none focus:outline-none px-3 pt-1 select-text max-h-40" aria-label="Message Freeda"></textarea>
            <div class="flex items-center justify-between pt-2 border-t hair px-1">
              <div class="flex items-center gap-2 text-slate-400">
                <button id="attachBtn" type="button" onclick="pickFiles()" class="p-1.5 rounded-lg hover:bg-white/5 hover:text-cyan-300" title="Attach files (or paste / drop them)" aria-label="Attach files"><i data-lucide="paperclip" class="w-4 h-4"></i></button>
                <button type="button" onclick="openPalette()" class="p-1.5 w-7 rounded-lg hover:bg-white/5 hover:text-cyan-300 font-mono text-sm leading-none" title="Browse tools (/)">/</button>
                <span id="toolBadge" class="tag bg-cyan-400/10 text-cyan-300 border border-cyan-400/25 px-2.5 py-1 rounded-lg flex items-center gap-1.5"></span>
                <button id="backendChip" type="button" onclick="toggleBackendPop()" class="hidden tag bg-white/[.03] text-slate-300 border hair px-2.5 py-1 rounded-lg items-center gap-1.5 hover:text-cyan-200 hover:border-cyan-400/25 min-w-0" title="Code backend and project folder" aria-haspopup="dialog"><i id="backendIco" data-lucide="terminal-square" class="w-3 h-3 shrink-0"></i><span id="backendTxt" class="truncate max-w-[16rem]">OpenCode</span><i data-lucide="chevron-up" class="w-3 h-3 shrink-0 opacity-60"></i></button>
              </div>
                <div class="flex items-center gap-2">
                <button id="stopBtn" type="button" onclick="handleStop()" class="hidden p-2.5 rounded-xl border border-rose-400/50 bg-rose-500/10 text-rose-300 hover:bg-rose-500/25 items-center justify-center" title="Stop generation" aria-label="Stop generation"><i data-lucide="square" class="w-4 h-4 fill-current"></i></button>
                <button id="sendBtn" type="submit" class="px-5 py-2.5 rounded-xl bg-gradient-to-r from-cyan-400 to-blue-600 text-white font-semibold text-[13px] flex items-center gap-2 hover:brightness-110 active:scale-95 shadow-[0_0_22px_-4px_rgba(106,150,255,.7)] disabled:opacity-40 disabled:cursor-not-allowed"><span>Send</span><i data-lucide="send" class="w-3.5 h-3.5"></i></button>
              </div>
            </div>
          </form>
      </div>
    </div>
  </main>

  <!-- Right: diagnostics widgets -->
  <aside id="rightSidebar" class="w-72 shrink-0 flex flex-col gap-3 min-h-0 overflow-y-auto pb-1">
    <section class="widget">
      <div class="wh"><span class="flex items-center gap-2"><i data-lucide="brain" class="w-4 h-4 text-cyan-300"></i>Model</span></div>
      <div class="p-4 pt-2 space-y-2">
        <div class="flex items-center justify-between">
        <div>
          <div class="flex items-center" style="gap: 2rem;">
            
              <div style="line-height: 1.4rem;">
                <div>
                
                <p id="modelLabel" class="tag text-cyan-300/80">Reading model…</p>
                <p id="modelNote" class="tag hidden"></p>
              </div>
              <div class="model-specifics">
                <div class="tag">
                  <span class="flex items-center gap-1.5"><span id="srvDot" class="w-1.5 h-1.5 rounded-full bg-sky-400 animate-pulse"></span><span id="srvTxt" class="text-sky-300">—</span></span>
                  
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      </div>
    </section>
    <section class="widget">
      <div class="wh"><span class="flex items-center gap-2"><i data-lucide="gauge" class="w-4 h-4 text-cyan-300"></i>Context window</span><span class="flex items-center gap-2"><span id="ctxTxt" class="tag text-cyan-300"></span></span></div>
      <div class="p-4 pt-2 space-y-2">
        <div class="w-full h-1.5 bg-[#060b1c] rounded-full overflow-hidden border border-blue-300/15" role="progressbar" aria-label="Context window usage"><div id="ctxBar" class="h-full rounded-full transition-all duration-500"></div></div>
        <div id="ctxHint" class="tag"></div>
        <div id="ctxSess" class="tag hidden cursor-pointer hover:text-blue-200" title="Open usage for this session" onclick="openUsage('current')"></div>
        <div class="tag">
          <span class="flex items-center gap-1.5"><svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" data-lucide="activity" class="lucide lucide-activity w-3 h-3 text-blue-300"><path d="M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2"></path></svg><span id="tps" class="text-blue-200">--</span> tokens/second</span>
        </div>
      </div>
    </section>
    <section class="widget">
      <div class="wh"><span class="flex items-center gap-2"><i data-lucide="server" class="w-4 h-4 text-cyan-300"></i>MCP servers</span><button id="closeRightSidebar" class="wx" aria-label="Close diagnostics"><i data-lucide="x" class="w-3.5 h-3.5"></i></button></div>
      <div id="mcpList" class="p-4 pt-2 space-y-2 max-h-72 overflow-y-auto"></div>
    </section>
    <section class="widget">
      <div class="wh"><span class="flex items-center gap-2"><i data-lucide="wrench" class="w-4 h-4 text-cyan-300"></i><span>Tools in <span id="toolsMode" class="text-cyan-300"></span> mode</span></span></div>
      <div id="toolChips" class="p-4 pt-2 flex flex-wrap content-start gap-1.5 max-h-44 overflow-y-auto"></div>
    </section>
    <section class="widget">
      <div class="wh"><span class="flex items-center gap-2"><i data-lucide="square-terminal" class="w-4 h-4 text-cyan-300"></i>Terminal</span><button id="terminalReset" class="wx" title="Clear terminal brain cooldowns"><i data-lucide="rotate-ccw" class="w-3.5 h-3.5"></i></button></div>
      <div class="p-4 pt-2 space-y-2">
        <p id="terminalModel" class="tag text-cyan-300/80">Reading terminal model...</p>
        <p id="terminalSrv" class="tag"></p>
        <p id="terminalTools" class="tag"></p>
        <div id="terminalChain" class="space-y-1"></div>
        <p id="terminalStatus" class="tag hidden"></p>
      </div>
    </section>
    <section class="widget grow min-h-[9rem] flex flex-col">
      <div class="wh"><span class="flex items-center gap-2"><i data-lucide="scroll-text" class="w-4 h-4 text-cyan-300"></i>Bridge log</span></div>
      <div id="log" class="m-4 mt-2 flex-1 max-h-64 bg-[#050916]/80 p-3 rounded-xl border border-blue-300/10 font-mono text-[10.5px] text-slate-400 leading-relaxed space-y-1 overflow-y-auto select-text"></div>
    </section>
  </aside>
</div>

<script>
lucide.createIcons();
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const fmt = (s) => mdRender(String(s == null ? '' : s));

/* A small Markdown renderer for assistant replies: fenced code, headings,
   lists, blockquotes, rules, tables, plus inline code / bold / italic /
   links. Input is opaque text; everything is escaped before it becomes HTML. */
const mdInline = (t) => t
  .replace(/`([^`\n]+)`/g, '<code>$1</code>')
  .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
  .replace(/(^|[^*\w])\*([^*\n]+)\*/g, '$1<em>$2</em>')
  .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
  .replace(/\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
function mdRender(src) {
  const codes = [];
  // Fenced blocks are pulled out first so their contents stay verbatim.
  const body = src.replace(/```[\w+-]*\n?([\s\S]*?)(?:```|$)/g, (_, code) => {
    codes.push(code.replace(/\n$/, ''));
    return '\u0000' + (codes.length - 1) + '\u0000';
  });
  const lines = body.split('\n');
  const isRule = (l) => /^\s*([-*_])(\s*\1){2,}\s*$/.test(l);
  const isLi = (l) => /^\s*[-*+]\s+/.test(l);
  const isOl = (l) => /^\s*\d+[.)]\s+/.test(l);
  const isQuote = (l) => /^\s*>\s?/.test(l);
  const isHead = (l) => /^#{1,6}\s+/.test(l);
  const isCode = (l) => /^\u0000\d+\u0000$/.test(l);
  const isTable = (l, n) => /^\s*\|.*\|\s*$/.test(l) && n !== undefined && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[n]);
  // Escaping happens per line, just before inline formatting, so block
  // detection can still see the original `#`, `>`, `-`, `|` markers.
  // A fence that shares its line with prose still needs to render: swap any
  // leftover placeholder for its verbatim block after inline escaping.
  const expandCodes = (row) => row.replace(/\u0000(\d+)\u0000/g, (_, n) => '<pre class="code">' + esc(codes[+n]) + '</pre>');
  const inlineRows = (rows) => expandCodes(mdInline(rows.map(esc).join('<br>')));
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (!line.trim()) continue;
    const cm = line.match(/^\u0000(\d+)\u0000$/);
    if (cm) { out.push('<pre class="code">' + esc(codes[+cm[1]]) + '</pre>'); continue; }
    const hm = line.match(/^(#{1,6})\s+(.*)$/);
    if (hm) { const lv = Math.min(hm[1].length, 4); out.push('<h' + lv + '>' + mdInline(esc(hm[2].trim())) + '</h' + lv + '>'); continue; }
    if (isRule(line)) { out.push('<hr>'); continue; }
    if (isQuote(line)) {
      const buf = [];
      while (i < lines.length && isQuote(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ''));
      i--; out.push('<blockquote>' + inlineRows(buf) + '</blockquote>'); continue;
    }
    if (isTable(line, i + 1)) {
      const cells = (r) => r.replace(/^\s*\|/, '').replace(/\|\s*$/, '').split('|').map((c) => c.trim());
      const head = cells(line); i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      i--;
      out.push('<table><thead><tr>' + head.map((c) => '<th>' + mdInline(esc(c)) + '</th>').join('') +
        '</tr></thead><tbody>' + rows.map((r) => '<tr>' + r.map((c) => '<td>' + mdInline(esc(c)) + '</td>').join('') + '</tr>').join('') +
        '</tbody></table>');
      continue;
    }
    if (isLi(line) || isOl(line)) {
      const ordered = isOl(line); const buf = [];
      while (i < lines.length && (isLi(lines[i]) || isOl(lines[i])))
        buf.push(lines[i++].replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ''));
      i--;
      out.push('<' + (ordered ? 'ol' : 'ul') + '>' + buf.map((x) => '<li>' + mdInline(esc(x)) + '</li>').join('') + '</' + (ordered ? 'ol' : 'ul') + '>');
      continue;
    }
    const buf = [line];
    while (i + 1 < lines.length && lines[i + 1].trim() && !isRule(lines[i + 1]) && !isQuote(lines[i + 1]) &&
           !isHead(lines[i + 1]) && !isLi(lines[i + 1]) && !isOl(lines[i + 1]) && !isCode(lines[i + 1]) && !isTable(lines[i + 1], i + 2))
      buf.push(lines[++i]);
    out.push('<p>' + inlineRows(buf) + '</p>');
  }
  return out.join('');
}

/* ---------- Python <-> JS bridge ---------- */
const HAS_PY = () => !!(window.pywebview && window.pywebview.api);
function bridgeCall(method, ...args) {
  if (HAS_PY() && typeof window.pywebview.api[method] === 'function') {
    try { return Promise.resolve(window.pywebview.api[method](...args)); } catch (e) { log('bridge error: ' + e, 'rose'); }
  }
  log('mock: ' + method + '(' + args.map(a => JSON.stringify(a)).join(', ') + ')');
  return Promise.resolve(null);
}
function log(msg, color) {
  const el = $('log'), t = new Date().toTimeString().slice(0, 8);
  el.insertAdjacentHTML('beforeend', '<p><span class="text-' + (color || 'cyan') + '-400">[' + t + ']</span> ' + esc(msg) + '</p>');
  while (el.children.length > 60) el.firstChild.remove();
  el.scrollTop = el.scrollHeight;
}

/* ---------- Modes & tools (modes from context.py, tools from freeda_tools.json) ---------- */
const MODES = {
  chat: { label: 'Chat', icon: 'message-circle', desc: 'Memory tools only' },
  plan: { label: 'Plan', icon: 'map',            desc: 'Read-only tools: ls, grep, read' },
  work: { label: 'Work', icon: 'briefcase',      desc: 'Full toolset: Jira, email, media, memory, web' },
  code: { label: 'Code', icon: 'terminal',       desc: 'Coding agent takes over this chat' },
};
// Fallback tool list, injected from freeda_tools.json by workspace.py at load.
// The live list (discovered ∩ allowed) arrives from the bridge and supersedes it.
const TOOLS = /*FREEDA_TOOLS*/[];
let mode = 'work', busy = false;
let liveTools = null;  // {mode, tools:[...], missing:[...], note} from Python

function toolsInMode(m) {
  if (liveTools && liveTools.mode === m) return liveTools.tools || [];
  return TOOLS.filter(t => t.modes.includes(m));
}
function renderTools() {
  const live = liveTools && liveTools.mode === mode;
  const list = toolsInMode(mode);
  const missing = live ? (liveTools.missing || []) : [];
  const note = live ? (liveTools.note || '') : '';
  $('toolBadge').innerHTML = '<i data-lucide="zap" class="w-3 h-3"></i>' + list.length + ' tools · ' + MODES[mode].label;
  $('toolsMode').textContent = MODES[mode].label.toLowerCase();
  const chip = (t, dim) =>
    '<span title="' + esc(t.desc || t.name) + '" class="px-2 py-1 rounded-md ' +
    (dim ? 'bg-slate-700/30 border border-slate-600/40 text-slate-500'
         : 'bg-cyan-400/10 border border-cyan-400/20 text-cyan-200') +
    ' font-mono text-[10.5px]">' + esc(t.name) + '</span>';
  let html = list.map(t => chip(t, false)).join('') + missing.map(t => chip(t, true)).join('');
  if (!list.length && !missing.length && note) {
    html = '<div class="text-[11px] text-slate-400 leading-relaxed">' + esc(note) + '</div>';
  }
  $('toolChips').innerHTML = html;
  lucide.createIcons();
}
async function refreshTools() {
  if (!HAS_PY() || typeof window.pywebview.api.get_tools !== 'function') {
    liveTools = null; renderTools(); return;
  }
  try {
    const payload = await window.pywebview.api.get_tools(mode);
    if (payload && payload.mode === mode) liveTools = payload;
  } catch (e) { liveTools = null; }
  renderTools();
}

function renderModes() {
  $('modeSwitch').innerHTML = Object.entries(MODES).map(([k, m]) =>
    '<button type="button" role="radio" aria-checked="' + (k === mode) + '" data-mode="' + k + '" class="mode-btn px-3.5 py-1.5 rounded-lg flex items-center gap-1.5 text-slate-400 hover:text-slate-100 ' + (k === mode ? 'on' : '') + '" onclick="setMode(\'' + k + '\', true)">' +
    '<i data-lucide="' + m.icon + '" class="w-3.5 h-3.5"></i>' + m.label + '</button>').join('');
  lucide.createIcons();
}
function applyMode(next) {
  mode = next;
  const code = mode === 'code';
  renderModes();
  $('modeDesc').textContent = MODES[mode].desc + (code ? ' · ' + backendDesc() : ' · PyClaw agent loop');
  renderBackendChip(); renderModel(); refreshModelInfo();
  $('composer').classList.toggle('code-mode', code);
  $('userPrompt').placeholder = 'Message Freeda, or type / to see tools…';
  renderTools();
  refreshTools();
  Orb.hueBias = code ? 42 : 0;
}
async function setMode(next, fromUser) {
  if (!MODES[next] || (busy && fromUser)) return;
  if (!fromUser) { applyMode(next); return; }
  if (next === mode) return;
  // Python confirms a switch that would touch an open project session through
  // the approvals card; it returns ok:false (mode unchanged) when denied.
  let res = null;
  try { res = await bridgeCall('set_mode', next); } catch (e) { res = null; }
  if (res && res.ok === false) { log('mode change cancelled, still ' + mode); return; }
  applyMode(next);
  log('mode -> ' + next);
}

/* ---------- Slash command palette ---------- */
let palIdx = 0, palItems = [];
function paletteItems(q) {
  q = q.toLowerCase();
  return toolsInMode(mode)
    .filter(t => !q || (t.cmd || '').replace(/^\//, '').startsWith(q) || (t.name || '').includes(q));
}
function renderPalette(q) {
  palItems = paletteItems(q);
  const p = $('palette');
  if (!palItems.length) { p.classList.add('hidden'); return; }
  palIdx = Math.min(palIdx, palItems.length - 1);
  p.innerHTML = '<div class="px-4 py-2 tag border-b hair">Tools · ↑↓ move · Enter insert · Esc close</div>' +
    palItems.map((t, i) =>
      '<button type="button" role="option" aria-selected="' + (i === palIdx) + '" data-i="' + i + '" class="w-full text-left px-4 py-2.5 flex items-center gap-3 ' + (i === palIdx ? 'bg-blue-500/20' : 'hover:bg-white/5') + '">' +
      '<span class="font-mono text-[12px] text-cyan-300 w-28 shrink-0">' + esc(t.cmd || '· ' + t.name) + '</span>' +
      '<span class="text-[13px] text-slate-200 flex-1 truncate">' + esc(t.desc || t.name) + '</span>' +
      '<span class="tag">' + esc(t.name) + '</span></button>').join('');
  p.classList.remove('hidden');
  const on = p.querySelector('[aria-selected="true"]'); if (on) on.scrollIntoView({ block: 'nearest' });
}
function closePalette() { $('palette').classList.add('hidden'); }
function openPalette() { const t = $('userPrompt'); if (!t.value.startsWith('/')) t.value = '/' + t.value; t.focus(); palIdx = 0; renderPalette(t.value.slice(1)); }
function pickCommand(i) {
  const t = palItems[i]; if (!t) return;
  const a = $('userPrompt');
  a.value = t.cmd ? t.cmd + ' ' : 'Use the `' + t.name + '` tool: ';
  closePalette(); a.focus();
}
$('palette').addEventListener('mousedown', (e) => { const b = e.target.closest('[data-i]'); if (b) { e.preventDefault(); pickCommand(+b.dataset.i); } });
const ta = $('userPrompt');
ta.addEventListener('input', () => {
  ta.style.height = 'auto'; ta.style.height = Math.min(ta.scrollHeight, 160) + 'px';
  const m = ta.value.match(/^\/(\w*)$/);
  if (m) { palIdx = 0; renderPalette(m[1]); } else closePalette();
});
ta.addEventListener('keydown', (e) => {
  if (!$('palette').classList.contains('hidden')) {
    if (e.key === 'ArrowDown') { e.preventDefault(); palIdx = (palIdx + 1) % palItems.length; renderPalette(ta.value.slice(1)); return; }
    if (e.key === 'ArrowUp')   { e.preventDefault(); palIdx = (palIdx - 1 + palItems.length) % palItems.length; renderPalette(ta.value.slice(1)); return; }
    if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pickCommand(palIdx); return; }
    if (e.key === 'Escape') { e.preventDefault(); closePalette(); return; }
  }
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('composer').requestSubmit(); }
});
ta.addEventListener('blur', () => setTimeout(closePalette, 120));
function quick(t) { ta.value = t; $('composer').requestSubmit(); }

/* ---------- Attachments ---------- */
// Pending composer files: {key, name, mime, size, path, thumb?, staging?, error?}
let pendingFiles = [];
let attSeq = 0;
const MAX_ATTACH = 25 * 1024 * 1024;
const ATT_RE = /\s*<attachments>\n([\s\S]*?)\n?<\/attachments>\s*$/;
function unescHtml(s) { const t = document.createElement('textarea'); t.innerHTML = s; return t.value; }
function splitAttachments(text) {
  text = typeof text === 'string' ? text : '';
  const m = text.match(ATT_RE);
  if (!m) return { text, files: [] };
  const files = [], re = /<file\b([^>]*?)(?:\/>|>\n?([\s\S]*?)\n?<\/file>)/g;
  let f;
  while ((f = re.exec(m[1]))) {
    const meta = {};
    f[1].replace(/(\w+)="([^"]*)"/g, (_, k, v) => { meta[k] = unescHtml(v); return ''; });
    meta.size = +meta.size || 0;
    if (meta.path || meta.name) files.push(meta);
  }
  return { text: text.slice(0, m.index).replace(/\s+$/, ''), files };
}
function fmtSize(n) {
  if (!n) return '';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return Math.round(n / 1024) + ' KB';
  return (n / 1024 / 1024).toFixed(n < 10 * 1024 * 1024 ? 1 : 0) + ' MB';
}
const isImage = (f) => /^image\//.test(f.mime || '') || /\.(png|jpe?g|gif|webp|bmp|heic|svg)$/i.test(f.name || f.path || '');
function fileIcon(f) {
  const m = f.mime || '', n = (f.name || '').toLowerCase();
  if (isImage(f)) return 'image';
  if (/^audio\//.test(m)) return 'file-audio';
  if (/^video\//.test(m)) return 'file-video';
  if (/zip|tar|gzip|compressed/.test(m) || /\.(zip|tgz|gz|tar|rar|7z)$/.test(n)) return 'file-archive';
  if (/\.(py|js|ts|tsx|jsx|go|rs|java|kt|swift|c|h|cpp|rb|php|sh|sql|html|css|json|ya?ml|toml)$/.test(n)) return 'file-code';
  if (/^text\//.test(m) || /pdf|document|msword/.test(m) || /\.(md|txt|pdf|docx?|csv|log)$/.test(n)) return 'file-text';
  return 'file';
}
// Thumbnails come over the bridge (local path, or bytes kept by OpenCode) and
// only once the chip scrolls into view, so long histories stay cheap.
const thumbCache = new Map();
function thumbFor(f) {
  if (f.thumb) return Promise.resolve(f.thumb);
  const key = f.ref ? f.ref.session + '/' + f.ref.message + '/' + f.ref.index : f.path;
  if (!key) return Promise.resolve(null);
  if (!thumbCache.has(key)) {
    const call = f.ref ? bridgeCall('project_attachment', f.ref.session, f.ref.message, f.ref.index)
                       : bridgeCall('attachment_preview', f.path);
    thumbCache.set(key, call.then((r) => (r && r.ok && r.url) || null).catch(() => null));
  }
  return thumbCache.get(key);
}
let thumbObserver = null;
function lazyThumb(el, f, fallback, eager) {
  const load = () => thumbFor(f).then((url) => {
    if (url) { const img = new Image(); img.alt = f.name || ''; img.src = url; el.replaceChildren(img); el.dataset.url = url; }
    else fallback && fallback();
  });
  if (eager || f.thumb || !('IntersectionObserver' in window)) { load(); return; }
  if (!thumbObserver) thumbObserver = new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) { thumbObserver.unobserve(e.target); e.target._load && e.target._load(); }
  }, { root: $('chatStream'), rootMargin: '400px' });
  el._load = load; thumbObserver.observe(el);
}
function openAttachment(f, el) {
  const url = el && el.dataset.url;
  if (isImage(f) && url) return showLightbox(url, f.name);
  if (f.path) bridgeCall('open_attachment', f.path).then((ok) => { if (ok === false) log((f.name || 'file') + ' is no longer on disk', 'amber'); });
  else log((f.name || 'This file') + ' has no local copy to open', 'amber');
}
function showLightbox(url, name) {
  closeLightbox();
  const box = document.createElement('div'); box.id = 'lightbox';
  box.innerHTML = '<img alt=""><div class="tag text-slate-300"></div>';
  box.firstChild.src = url; box.lastChild.textContent = name || '';
  box.addEventListener('click', closeLightbox);
  document.body.appendChild(box);
}
function closeLightbox() { const b = $('lightbox'); if (b) b.remove(); }
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeLightbox(); });
function attChip(f, opts) {
  opts = opts || {};
  const tile = opts.big && isImage(f);
  const el = document.createElement('button'); el.type = 'button';
  el.title = (f.path || f.name || '') + (f.error ? '\n' + f.error : '');
  if (tile) {
    el.className = 'att-img';
    el.innerHTML = '<i data-lucide="image" class="w-5 h-5 m-auto mt-12 text-slate-500"></i>';
    lazyThumb(el, f, () => { el.classList.add('missing'); el.textContent = (f.name || 'image') + ' · unavailable'; });
  } else {
    el.className = 'att' + (f.error ? ' bad' : '');
    el.innerHTML = '<span class="ico"><i data-lucide="' + (f.staging ? 'loader-circle' : fileIcon(f)) + '" class="w-4 h-4' + (f.staging ? ' spin' : '') + '"></i></span>' +
      '<span class="min-w-0"><span class="n"></span><span class="s"></span></span>';
    el.querySelector('.n').textContent = f.name || (f.path || '').split('/').pop() || 'file';
    el.querySelector('.s').textContent = f.error ? 'failed' : f.staging ? 'adding…' : [fmtSize(f.size), (f.mime || '').split('/').pop()].filter(Boolean).join(' · ');
    if (isImage(f) && !f.staging && !f.error) lazyThumb(el.querySelector('.ico'), f, null, !!opts.remove);
    if (opts.remove) {
      const x = document.createElement('span'); x.className = 'x'; x.setAttribute('role', 'button'); x.title = 'Remove';
      x.innerHTML = '<i data-lucide="x" class="w-3.5 h-3.5"></i>';
      x.addEventListener('click', (e) => { e.stopPropagation(); opts.remove(f); });
      el.appendChild(x);
    }
  }
  el.addEventListener('click', () => openAttachment(f, tile ? el : el.querySelector('.ico')));
  return el;
}
function attList(files, opts) {
  const box = document.createElement('div'); box.className = 'att-list';
  files.forEach((f) => box.appendChild(attChip(f, opts)));
  return box;
}
// OpenCode transcript user items carry file parts (the bytes stay with OpenCode).
function ocFiles(it) {
  return (it.files || []).map((f) => Object.assign({}, f, it.id && f.inline ? { ref: { session: transcriptSession, message: it.id, index: f.index } } : {}));
}
function renderTray() {
  const tray = $('attachTray');
  tray.replaceChildren(...pendingFiles.map((f) => attChip(f, { remove: (g) => { pendingFiles = pendingFiles.filter((x) => x !== g); renderTray(); } })));
  tray.classList.toggle('hidden', !pendingFiles.length);
  if (window.lucide) lucide.createIcons();
}
function addPending(list) {
  for (const f of list) {
    const k = f.path || f.key;
    if (f.path && pendingFiles.some((x) => x.path === f.path)) continue;
    pendingFiles.push(Object.assign({ key: k || 'a' + (++attSeq) }, f));
  }
  renderTray();
}
function readDataUrl(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => rej(r.error); r.readAsDataURL(file); });
}
// Pasted / dropped files have no path the model can open, so Python copies
// them under ~/.freeda/attachments first.
async function stageFiles(fileList) {
  for (const file of Array.from(fileList || [])) {
    const name = file.name || ('pasted' + (file.type ? '.' + file.type.split('/').pop() : ''));
    if (file.size > MAX_ATTACH) { log(name + ' is larger than 25 MB', 'rose'); continue; }
    const f = { key: 'a' + (++attSeq), name, mime: file.type || '', size: file.size, staging: true };
    if (isImage(f)) f.thumb = URL.createObjectURL(file);
    pendingFiles.push(f); renderTray();
    try {
      const data = await readDataUrl(file);
      const r = HAS_PY() ? await bridgeCall('stage_attachment', name, data, file.type || '') : { ok: true, file: { name, mime: f.mime, size: f.size, path: '/mock/' + name } };
      if (!r || !r.ok) throw new Error((r && r.error) || 'could not save');
      Object.assign(f, r.file, { staging: false });
    } catch (e) {
      Object.assign(f, { staging: false, error: String(e.message || e) });
      log('attach ' + name + ' failed: ' + f.error, 'rose');
    }
    renderTray();
  }
}
// --- In-app file dialog. Python lists folders; this draws them. ---
var projectRoots = [];
var projectPaths = {};
var projectIds = {};

/* ---------- IDE overlay ---------- */
// ide.PAGE runs in a same-origin srcdoc iframe; it reaches Python through
// window.FreedaIDEHost (a proxy onto WorkspaceApi.ide_call) and receives
// terminal output / chat deltas through ideForward().
let ideRoot = '';
function ideHost() {
  if (!HAS_PY()) return null;
  return new Proxy({}, {
    get: (_, name) => (name === 'then' || typeof name !== 'string') ? undefined
      : (...args) => Promise.resolve(window.pywebview.api.ide_call(name, args)),
  });
}
function ideForward(kind, payload) {
  const w = $('ideFrame') && $('ideFrame').contentWindow;
  if (w && typeof w.ideEvent === 'function') { try { w.ideEvent(kind, payload || {}); } catch (e) {} }
}
async function openIDE(path, opts) {
  opts = opts || {};
  if (!path) { log('IDE: this project has no folder on disk', 'amber'); return; }
  let info = { ok: true, path: path, root: String(path).split('/').filter(Boolean).pop() || path, session: opts.session || '' };
  if (HAS_PY()) {
    const r = await bridgeCall('ide_open', path, opts.session || '');
    if (!r || !r.ok) { log('IDE: ' + ((r && r.error) || 'could not open ' + path), 'rose'); return; }
    info = r;
  }
  window.FreedaIDEHost = ideHost();
  const layer = $('ideLayer'), frame = $('ideFrame');
  layer.classList.remove('hidden');
  layer.setAttribute('aria-hidden', 'false');
  if (!frame.getAttribute('srcdoc')) {
    window.FreedaIDEBoot = { info: info, opts: opts };
    frame.setAttribute('srcdoc', $('ideSrc').value);
  } else if (frame.contentWindow && frame.contentWindow.ideReload) {
    frame.contentWindow.ideReload(info, opts);
  }
  ideRoot = info.path || path;
  setTimeout(() => { try { frame.focus(); } catch (e) {} }, 60);
}
function closeIDE() {
  const layer = $('ideLayer'); if (!layer) return;
  layer.classList.add('hidden');
  layer.setAttribute('aria-hidden', 'true');
}
// WebKit throws SecurityError on localStorage for about:blank pages (pywebview html=).
const __ls = {};
function lsGet(k) { try { const v = localStorage.getItem(k); return v == null ? (k in __ls ? __ls[k] : null) : v; } catch (e) { return k in __ls ? __ls[k] : null; } }
function lsSet(k, v) { __ls[k] = String(v); try { localStorage.setItem(k, v); } catch (e) {} }
const fx = {
  open: false, data: null, list: [], idx: new Map(), sel: new Set(), cursor: null, anchor: null,
  back: [], fwd: [], seq: 0, locs: null, sort: { key: 'name', dir: 1 }, ta: '', taTimer: 0,
  view: lsGet('fx.view') || 'grid',
  insp: lsGet('fx.insp') !== '0',
  hidden: lsGet('fx.hidden') === '1',
};
const fxIconCache = {};
// Lucide SVG markup is cached as strings so big folders don't re-scan the DOM.
function fxIco(name, cls) {
  const k = name + '|' + (cls || '');
  if (fxIconCache[k]) return fxIconCache[k];
  let html = '<i data-lucide="' + name + '" class="' + (cls || '') + '"></i>';
  try {
    const L = window.lucide, key = name.replace(/(^|-)(\w)/g, (_, a, b) => b.toUpperCase());
    const node = L && L.icons && L.icons[key];
    if (node && L.createElement) {
      const svg = L.createElement(node);
      svg.setAttribute('class', ('lucide lucide-' + name + ' ' + (cls || '')).trim());
      html = svg.outerHTML;
    }
  } catch (e) { /* fall back to <i data-lucide> + createIcons */ }
  return (fxIconCache[k] = html);
}
function fxIcons(root) { if (window.lucide && root.querySelector('i[data-lucide]')) lucide.createIcons(); }
const fxKey = (d) => (d ? (d.virtual ? ':recent' : d.path) : '');
function fxCat(e) {
  if (e.dir) return 'dir';
  if (isImage(e)) return 'img';
  const n = (e.name || '').toLowerCase(), m = e.mime || '';
  if (/^(audio|video)\//.test(m)) return 'media';
  if (/zip|tar|gzip|compressed|x-7z|rar/.test(m) || /\.(zip|tgz|gz|tar|rar|7z|dmg|bz2|xz)$/.test(n)) return 'arc';
  if (/\.(pdf|docx?|xlsx?|pptx?|key|pages|numbers|rtf|odt|ods|epub)$/.test(n)) return 'doc';
  if (/^text\//.test(m) || /json|xml|javascript|yaml|toml|x-sh|python/.test(m) || !/\.[^.]+$/.test(n) ||
      /\.(py|js|mjs|cjs|ts|tsx|jsx|go|rs|java|kt|swift|c|h|cc|cpp|hpp|cs|rb|php|sh|zsh|bash|fish|sql|html?|css|scss|less|vue|svelte|json|jsonl|ya?ml|toml|ini|cfg|conf|env|md|mdx|txt|csv|tsv|log|xml|lock|gradle|lua|r|pl|ipynb)$/.test(n)) return 'code';
  return 'file';
}
function fxEntryIcon(e, cls) {
  const c = fxCat(e);
  const name = c === 'dir' ? (/\.app$/.test(e.name) ? 'app-window' : 'folder') : c === 'img' ? 'image'
    : c === 'arc' ? 'file-archive' : c === 'doc' ? 'file-text' : c === 'code' ? fileIcon(e) : c === 'media' ? fileIcon(e) : 'file';
  return fxIco(name, (cls || '') + ' c-' + c);
}
function fxTypeOk(e) {
  const t = $('fxType').value, c = fxCat(e);
  return t === 'all' || c === 'dir' || c === t;
}
function fxDate(t) {
  if (!t) return '—';
  const d = new Date(t * 1000), now = new Date(), tm = { hour: 'numeric', minute: '2-digit' };
  if (d.toDateString() === now.toDateString()) return 'Today, ' + d.toLocaleTimeString([], tm);
  if (d.toDateString() === new Date(now - 864e5).toDateString()) return 'Yesterday, ' + d.toLocaleTimeString([], tm);
  return d.toLocaleDateString([], { month: 'short', day: 'numeric', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' });
}
const fxShort = (p) => (fx.locs && fx.locs.home && p && p.indexOf(fx.locs.home) === 0 ? '~' + p.slice(fx.locs.home.length) : p || '');

async function pickFiles() {
  if (HAS_PY() && typeof window.pywebview.api.browse_dir === 'function') return openFileDialog();
  return systemPickFiles();
}
async function systemPickFiles() {
  if (HAS_PY() && typeof window.pywebview.api.pick_attachments === 'function') {
    let r = null;
    try { r = await window.pywebview.api.pick_attachments(); } catch (e) { r = { ok: false, error: String(e) }; }
    if (!r || !r.ok) { if (r && r.error) log('attach failed: ' + r.error, 'rose'); return; }
    (r.errors || []).forEach((e) => log('attach: ' + e, 'amber'));
    addPending(r.files || []);
    ta.focus();
  } else $('filePicker').click();
}
async function openFileDialog(start) {
  const layer = $('fileDialog');
  if (fx.open) return;
  fx.open = true; fx.back = []; fx.fwd = []; fx.data = null; fx.sel.clear();
  $('fxFilter').value = '';
  layer.classList.remove('hidden');
  fxPrefs();
  fxIcons(layer);
  $('fxBody').focus();
  fxLoadLocations();
  const last = start || lsGet('fx.last') || '';
  await fxGo(last, { hist: false, fallback: !start });
}
function fxClose() {
  if (!fx.open) return;
  fx.open = false; fx.seq++; fx.pick = null;
  $('fileDialog').classList.add('hidden');
  $('fileDialog').classList.remove('pick');
  $('fileDialog').setAttribute('aria-label', 'Attach files');
  if (fxThumbObs) fxThumbObs.disconnect();
  ta.focus();
}
function fxSystemPicker() { fxClose(); systemPickFiles(); }
function fxPrefs() {
  $('fxMid').classList.toggle('insp', fx.insp);
  $('fxInspBtn').classList.toggle('on', fx.insp);
  $('fxGridBtn').classList.toggle('on', fx.view === 'grid');
  $('fxListBtn').classList.toggle('on', fx.view === 'list');
  const h = $('fxHiddenBtn');
  h.classList.toggle('on', fx.hidden);
  h.innerHTML = fxIco(fx.hidden ? 'eye' : 'eye-off');
  h.title = (fx.hidden ? 'Hide' : 'Show') + ' hidden files (⌘⇧.)';
}
function fxSetView(v) {
  fx.view = v; lsSet('fx.view', v); fxPrefs(); fxRender();
  fxScrollTo(fx.cursor);
}
function fxToggle(what) {
  if (what === 'insp') { fx.insp = !fx.insp; lsSet('fx.insp', fx.insp ? '1' : '0'); fxPrefs(); fxInspect(); return; }
  if (what === 'hidden') {
    fx.hidden = !fx.hidden; lsSet('fx.hidden', fx.hidden ? '1' : '0'); fxPrefs();
    if (fx.data) fxGo(fxKey(fx.data), { hist: false, keep: true });
  }
}
function fxTypeChanged() {
  for (const p of [...fx.sel]) { const e = fx.list[fx.idx.get(p)]; if (e && !fxTypeOk(e)) fx.sel.delete(p); }
  fxRender();
}
async function fxLoadLocations() {
  const r = await bridgeCall('browse_locations', projectRoots).catch(() => null);
  if (!fx.open || !r || !r.ok) return;
  fx.locs = r; fxSide();
}
function fxSide() {
  const box = $('fxSide'), L = fx.locs;
  if (!L) { box.innerHTML = ''; return; }
  const cur = fxKey(fx.data);
  const group = (title, rows) => !rows || !rows.length ? '' : '<h4>' + esc(title) + '</h4>' + rows.map((r) => {
    const key = r.id === 'recent' ? ':recent' : r.path;
    return '<button type="button" class="fx-loc' + (key === cur ? ' on' : '') + '" data-go="' + escAttr(key) + '" title="' + escAttr(fxShort(r.path) || r.name) + '">' +
      fxIco(r.icon || 'folder') + '<span>' + esc(r.name) + '</span></button>';
  }).join('');
  box.innerHTML = group('Quick access', L.quick) + group('Projects', L.projects) + group('Locations', L.places);
  fxIcons(box);
}
function fxState(kind, msg) {
  const body = $('fxBody');
  if (kind === 'loading') body.innerHTML = '<div class="fx-state">' + fxIco('loader-circle', 'spin') + '<span>Reading folder…</span></div>';
  else if (kind === 'error') body.innerHTML = '<div class="fx-state">' + fxIco('folder-x') + '<div class="err"></div>' +
    '<div class="flex gap-2"><button type="button" onclick="fxRetry()">Try again</button><button type="button" onclick="fxGo(\'\')">Go home</button></div></div>';
  if (kind === 'error') body.querySelector('.err').textContent = msg || 'This folder could not be read.';
  fxIcons(body);
}
function fxRetry() { fxGo(fx.failed || '', { hist: false }); }
async function fxGo(target, opts) {
  opts = opts || {};
  const seq = ++fx.seq;
  const spin = setTimeout(() => { if (seq === fx.seq) fxState('loading'); }, 160);
  let r = await bridgeCall('browse_dir', target || '', fx.hidden).catch((e) => ({ ok: false, error: String(e) }));
  if ((!r || !r.ok) && opts.fallback && target) r = await bridgeCall('browse_dir', '', fx.hidden).catch(() => r);
  clearTimeout(spin);
  if (seq !== fx.seq || !fx.open) return;
  if (!r || !r.ok) {
    fx.failed = target;
    fxState('error', (r && r.error) || 'This folder could not be read.');
    log('file dialog: ' + ((r && r.error) || 'could not read ' + target), 'amber');
    return;
  }
  const prev = fx.data;
  if (opts.hist !== false && prev && fxKey(prev) !== fxKey(r)) { fx.back.push(fxKey(prev)); fx.fwd = []; }
  const keep = opts.keep && prev && fxKey(prev) === fxKey(r) ? [...fx.sel] : [];
  fx.data = r;
  fx.sel = new Set(keep); fx.cursor = keep[keep.length - 1] || null; fx.anchor = fx.cursor;
  if (!opts.keep) { $('fxFilter').value = ''; fx.sort = r.virtual ? { key: '', dir: 1 } : { key: 'name', dir: 1 }; }
  lsSet('fx.last', fxKey(r));
  fxRender();
  if (opts.select && fx.idx.has(opts.select)) { fxSelectOnly(opts.select); }
  if (opts.select || opts.keep) fxScrollTo(fx.cursor);
  else $('fxBody').scrollTop = 0;
  fxSide();
}
function fxUp() { if (fx.data && fx.data.parent) fxGo(fx.data.parent, { select: fx.data.path }); }
function fxHist(dir) {
  const from = dir < 0 ? fx.back : fx.fwd, to = dir < 0 ? fx.fwd : fx.back;
  if (!from.length) return;
  const target = from.pop();
  if (fx.data) to.push(fxKey(fx.data));
  fxGo(target, { hist: false });
}
function fxVisible() {
  const d = fx.data;
  if (!d) return [];
  const q = $('fxFilter').value.trim().toLowerCase();
  let rows = (d.entries || []).filter((e) => !q || e.name.toLowerCase().includes(q));
  const { key, dir } = fx.sort;
  if (key) {
    const cmp = key === 'name' ? (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
      : key === 'kind' ? (a, b) => (a.kind || '').localeCompare(b.kind || '') || a.name.localeCompare(b.name)
      : (a, b) => (a[key] || 0) - (b[key] || 0) || a.name.localeCompare(b.name);
    rows = rows.slice().sort((a, b) => (b.dir - a.dir) || cmp(a, b) * dir);
  }
  return rows;
}
function fxCrumbs() {
  const box = $('fxCrumbs'), d = fx.data;
  if (!d) { box.innerHTML = ''; return; }
  const crumbs = d.virtual ? [{ name: d.name || 'Recent', path: ':recent' }] : (d.crumbs || []);
  const sep = '<span class="sep">' + fxIco('chevron-right') + '</span>';
  box.innerHTML = crumbs.map((c) => '<button type="button" data-go="' + escAttr(c.path) + '" title="' + escAttr(c.path) + '">' +
    (c.name === '~' ? fxIco('house', 'inline w-3.5 h-3.5 -mt-0.5') : esc(c.name)) + '</button>').join(sep);
  fxIcons(box);
}
function fxEditPath(seed) {
  const box = $('fxCrumbs'), d = fx.data;
  if (box.querySelector('input')) return;
  const inp = document.createElement('input');
  inp.id = 'fxPath'; inp.spellcheck = false; inp.autocomplete = 'off';
  inp.value = seed != null ? seed : (d && !d.virtual ? fxShort(d.path) + (d.path === '/' ? '' : '/') : '~/');
  box.replaceChildren(inp); inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length);
  let done = false;
  const finish = (go) => {
    if (done) return; done = true;
    const v = inp.value.trim();
    fxCrumbs(); if (go && v) fxGo(v); else $('fxBody').focus();
  };
  inp.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false); }
  });
  inp.addEventListener('blur', () => finish(false));
}
function fxRender() {
  const body = $('fxBody'), d = fx.data;
  if (!d) return;
  fx.list = fxVisible();
  fx.idx = new Map(fx.list.map((e, i) => [e.path, i]));
  for (const p of [...fx.sel]) if (!fx.idx.has(p)) fx.sel.delete(p);
  if (fx.cursor && !fx.idx.has(fx.cursor)) fx.cursor = null;
  fxCrumbs();
  $('fxBack').disabled = !fx.back.length;
  $('fxFwd').disabled = !fx.fwd.length;
  $('fxUpBtn').disabled = !d.parent;
  const q = $('fxFilter').value.trim();
  if (!fx.list.length) {
    body.innerHTML = '<div class="fx-state">' + fxIco(q ? 'search-x' : d.virtual ? 'clock' : 'folder-open') + '<span></span></div>';
    body.querySelector('span').textContent = q ? 'Nothing here matches “' + q + '”.'
      : d.virtual ? 'Files you attach will show up here.' : d.hidden && !fx.hidden ? 'Only hidden files here — press ⌘⇧. to show them.' : 'This folder is empty.';
  } else if (fx.view === 'list') {
    const col = (key, label) => '<button type="button" data-sort="' + key + '" class="' + (fx.sort.key === key ? 'on' : '') + '">' + label +
      (fx.sort.key === key ? fxIco(fx.sort.dir > 0 ? 'chevron-up' : 'chevron-down') : '') + '</button>';
    body.innerHTML = '<div class="fx-list"><div class="fx-lhead">' + col('name', 'Name') + col('mtime', 'Modified') + col('kind', 'Kind') + col('size', 'Size') + '</div>' +
      fx.list.map((e, i) => '<div class="fx-row' + fxCls(e) + '" data-i="' + i + '" title="' + escAttr(e.path) + '">' +
        '<div class="nm">' + fxEntryIcon(e) + '<span>' + esc(e.name) + '</span></div>' +
        '<div class="mut">' + esc(fxDate(e.mtime)) + '</div><div class="mut">' + esc(e.kind || '') + '</div>' +
        '<div class="mut">' + (e.dir ? '—' : esc(fmtSize(e.size) || '0 B')) + '</div></div>').join('') + '</div>';
  } else {
    body.innerHTML = '<div class="fx-grid">' + fx.list.map((e, i) => '<div class="fx-card' + fxCls(e) + '" data-i="' + i + '" title="' + escAttr(e.path) + '">' +
      '<div class="fx-thumb"' + (fxCat(e) === 'img' ? ' data-t="' + i + '"' : '') + '>' + fxEntryIcon(e) + '</div>' +
      '<div class="fx-name">' + esc(e.name) + '</div>' +
      '<div class="fx-sub">' + esc(e.dir ? (d.virtual ? fxShort(e.path) : 'Folder') : (fmtSize(e.size) || '0 B')) + '</div></div>').join('') + '</div>';
    fxThumbs(body);
  }
  fxIcons(body);
  fxFoot(); fxInspect();
}
function fxCls(e) {
  return (fx.sel.has(e.path) ? ' sel' : '') + (fxTypeOk(e) ? '' : ' dim') + (e.hidden ? ' hid' : '');
}
// Only image cards ask Python for a thumbnail, and only once they scroll near view.
const fxThumbCache = new Map();
let fxThumbObs = null;
function fxThumbUrl(e) {
  const k = e.path + '@' + e.mtime;
  if (!fxThumbCache.has(k)) fxThumbCache.set(k, bridgeCall('file_thumbnail', e.path).then((r) => (r && r.ok && r.url) || null).catch(() => null));
  return fxThumbCache.get(k);
}
function fxThumbs(body) {
  const cells = body.querySelectorAll('.fx-thumb[data-t]');
  if (!cells.length) return;
  const load = (el) => {
    const e = fx.list[+el.dataset.t];
    if (!e) return;
    fxThumbUrl(e).then((url) => { if (url && el.isConnected) { const img = new Image(); img.alt = ''; img.decoding = 'async'; img.src = url; el.replaceChildren(img); } });
  };
  if (!('IntersectionObserver' in window)) { cells.forEach(load); return; }
  if (fxThumbObs) fxThumbObs.disconnect();
  fxThumbObs = new IntersectionObserver((list) => {
    for (const it of list) if (it.isIntersecting) { fxThumbObs.unobserve(it.target); load(it.target); }
  }, { root: body, rootMargin: '300px' });
  cells.forEach((c) => fxThumbObs.observe(c));
}
function fxSelected() { return fx.list.filter((e) => fx.sel.has(e.path)); }
function fxFiles() { return fxSelected().filter((e) => !e.dir && fxTypeOk(e)); }
function fxFoot() {
  const d = fx.data, sel = fxSelected(), files = sel.filter((e) => !e.dir && fxTypeOk(e)), ok = $('fxOk');
  let sum;
  if (sel.length) {
    const size = files.reduce((n, e) => n + (e.size || 0), 0), dirs = sel.length - files.length;
    sum = [files.length ? files.length + ' file' + (files.length === 1 ? '' : 's') + (size ? ' · ' + fmtSize(size) : '') : '',
      dirs ? dirs + ' folder' + (dirs === 1 ? '' : 's') : ''].filter(Boolean).join(', ') + ' selected';
  } else {
    sum = fx.list.length + ' item' + (fx.list.length === 1 ? '' : 's');
    if (d && d.hidden && !fx.hidden) sum += ' · ' + d.hidden + ' hidden';
    if (d && d.truncated) sum += ' · showing the first ' + (d.entries || []).length;
  }
  $('fxSum').textContent = sum;
  if (fx.pick) {
    const dir = sel.length === 1 && sel[0].dir ? sel[0] : null;
    ok.disabled = !(dir || (d && !d.virtual));
    ok.textContent = dir ? 'Use \u201c' + (dir.name || dir.path.split('/').pop()) + '\u201d' : 'Use this folder';
    return;
  }
  const openDir = !files.length && sel.length === 1 && sel[0].dir;
  ok.disabled = !files.length && !openDir;
  ok.textContent = openDir ? 'Open' : files.length > 1 ? 'Attach ' + files.length : 'Attach';
}
const fxTextCache = new Map();
function fxInspect() {
  const box = $('fxInsp');
  if (!fx.insp || !fx.data) { box.innerHTML = ''; return; }
  const sel = fxSelected(), d = fx.data;
  const row = (k, v) => v ? '<dt>' + esc(k) + '</dt><dd>' + esc(v) + '</dd>' : '';
  const act = (fn, icon, label, kbd) => '<button type="button" class="fx-act" data-act="' + fn + '">' + fxIco(icon) + label + (kbd ? '<kbd>' + kbd + '</kbd>' : '') + '</button>';
  let prev, title, meta, acts;
  if (sel.length === 1) {
    const e = sel[0];
    prev = fxEntryIcon(e); title = e.name;
    meta = row('Kind', e.kind) + (e.dir ? '' : row('Size', fmtSize(e.size) || '0 B')) + row('Modified', e.mtime ? new Date(e.mtime * 1000).toLocaleString() : '') +
      row('Where', fxShort(e.path.slice(0, e.path.lastIndexOf('/')) || '/'));
    acts = (e.dir ? act('open', 'folder-open', 'Open folder', '⌘↓') : act('look', 'eye', 'Quick Look', 'Space')) +
      act('copy', 'copy', 'Copy path') + act('reveal', 'folder-search', 'Show in Finder');
  } else if (sel.length > 1) {
    const size = sel.reduce((n, e) => n + (e.size || 0), 0);
    prev = fxIco('files', 'c-dir'); title = sel.length + ' items';
    meta = row('Total size', fmtSize(size) || '—') + row('Kinds', [...new Set(sel.map((e) => e.kind))].slice(0, 4).join(', '));
    acts = act('copy', 'copy', 'Copy paths');
  } else {
    prev = fxIco(d.virtual ? 'clock' : 'folder-open', 'c-dir'); title = d.name || '/';
    meta = row('Items', String((d.entries || []).length)) + (d.virtual ? '' : row('Path', fxShort(d.path)));
    acts = d.virtual ? '' : act('copy', 'copy', 'Copy path') + act('reveal', 'folder-search', 'Show in Finder');
  }
  box.innerHTML = '<div class="fx-prev">' + prev + '</div><div class="fx-ttl"></div><dl class="fx-meta">' + meta + '</dl><div class="fx-acts">' + acts + '</div>';
  box.querySelector('.fx-ttl').textContent = title;
  fxIcons(box);
  if (sel.length !== 1) return;
  const e = sel[0], pv = box.querySelector('.fx-prev'), cat = fxCat(e);
  if (cat === 'img') fxThumbUrl(e).then((url) => { if (url && pv.isConnected) { const img = new Image(); img.alt = ''; img.src = url; pv.replaceChildren(img); } });
  else if (cat === 'code' && e.size && e.size < 5e6) {
    if (!fxTextCache.has(e.path)) fxTextCache.set(e.path, bridgeCall('file_text_preview', e.path).then((r) => (r && r.ok ? r.text : null)).catch(() => null));
    fxTextCache.get(e.path).then((text) => { if (text && pv.isConnected) { const pre = document.createElement('pre'); pre.textContent = text; pv.replaceChildren(pre); } });
  }
}
function fxCopy(text) {
  const done = () => log('copied ' + (text.includes('\n') ? 'paths' : 'path'));
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(text).then(done, () => fallback());
  else fallback();
  function fallback() {
    const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select();
    try { document.execCommand('copy'); done(); } catch (e) { log('copy failed', 'rose'); }
    t.remove();
  }
}
function fxQuickLook(e) {
  if (!e || e.dir) return;
  if (fxCat(e) === 'img') {
    bridgeCall('attachment_preview', e.path).then((r) => {
      if (r && r.ok && r.url) showLightbox(r.url, e.name);
      else bridgeCall('open_attachment', e.path);
    });
  } else bridgeCall('open_attachment', e.path);
}
function fxAction(kind) {
  const sel = fxSelected(), e = sel[0], d = fx.data;
  if (kind === 'open' && e && e.dir) fxGo(e.path);
  else if (kind === 'look') fxQuickLook(e);
  else if (kind === 'copy') fxCopy(sel.length ? sel.map((x) => x.path).join('\n') : d.path);
  else if (kind === 'reveal') bridgeCall('reveal_path', e ? e.path : d.path);
}
function fxPaint() {
  $('fxBody').querySelectorAll('[data-i]').forEach((el) => {
    const e = fx.list[+el.dataset.i];
    el.classList.toggle('sel', !!e && fx.sel.has(e.path));
  });
  fxFoot(); fxInspect();
}
function fxScrollTo(path) {
  if (!path || !fx.idx.has(path)) return;
  const el = $('fxBody').querySelector('[data-i="' + fx.idx.get(path) + '"]');
  if (el) el.scrollIntoView({ block: 'nearest' });
}
function fxSelectOnly(path) { fx.sel = new Set(path ? [path] : []); fx.cursor = fx.anchor = path || null; fxPaint(); }
function fxClick(i, ev) {
  const e = fx.list[i];
  if (!e) return;
  if (ev.metaKey || ev.ctrlKey) {
    fx.sel.has(e.path) ? fx.sel.delete(e.path) : fx.sel.add(e.path);
    fx.cursor = fx.anchor = e.path;
  } else if (ev.shiftKey && fx.anchor && fx.idx.has(fx.anchor)) {
    const a = fx.idx.get(fx.anchor), lo = Math.min(a, i), hi = Math.max(a, i);
    fx.sel = new Set(fx.list.slice(lo, hi + 1).map((x) => x.path));
    fx.cursor = e.path;
  } else { fx.sel = new Set([e.path]); fx.cursor = fx.anchor = e.path; }
  fxPaint();
}
function fxOpen(e) {
  if (!e) return;
  if (e.dir) return fxGo(e.path);
  if (!fxTypeOk(e)) return;
  fx.sel = new Set([e.path]);
  fxAttach();
}
async function fxAttach() {
  const files = fxFiles(), sel = fxSelected();
  if (fx.pick) {
    const dir = sel.length === 1 && sel[0].dir ? sel[0].path : (fx.data && !fx.data.virtual ? fx.data.path : '');
    if (!dir) return;
    const cb = fx.pick; fxClose(); cb(dir); return;
  }
  if (!files.length) { if (sel.length === 1 && sel[0].dir) fxGo(sel[0].path); return; }
  const ok = $('fxOk'); ok.disabled = true; ok.textContent = 'Attaching…';
  const r = await bridgeCall('choose_files', files.map((e) => e.path)).catch((e) => ({ ok: false, error: String(e) }));
  if (!r || !r.ok) { log('attach failed: ' + ((r && r.error) || 'no response'), 'rose'); fxFoot(); return; }
  (r.errors || []).forEach((e) => log('attach: ' + e, 'amber'));
  addPending(r.files || []);
  fxClose();
}
function fxCols() {
  if (fx.view !== 'grid') return 1;
  const cards = $('fxBody').querySelectorAll('.fx-card');
  if (cards.length < 2) return 1;
  const top = cards[0].offsetTop;
  let n = 0;
  while (n < cards.length && cards[n].offsetTop === top) n++;
  return n || 1;
}
function fxMove(delta, extend) {
  if (!fx.list.length) return;
  const cur = fx.cursor && fx.idx.has(fx.cursor) ? fx.idx.get(fx.cursor) : -1;
  const i = cur < 0 ? (delta > 0 ? 0 : fx.list.length - 1) : Math.max(0, Math.min(fx.list.length - 1, cur + delta));
  const path = fx.list[i].path;
  if (extend && fx.anchor && fx.idx.has(fx.anchor)) {
    const a = fx.idx.get(fx.anchor), lo = Math.min(a, i), hi = Math.max(a, i);
    fx.sel = new Set(fx.list.slice(lo, hi + 1).map((x) => x.path)); fx.cursor = path; fxPaint();
  } else fxSelectOnly(path);
  fxScrollTo(path);
}
function fxTypeAhead(ch) {
  clearTimeout(fx.taTimer);
  fx.ta += ch.toLowerCase();
  fx.taTimer = setTimeout(() => { fx.ta = ''; }, 800);
  const hit = fx.list.find((e) => e.name.toLowerCase().startsWith(fx.ta));
  if (hit) { fxSelectOnly(hit.path); fxScrollTo(hit.path); }
}
function wireFileDialog() {
  const layer = $('fileDialog'), body = $('fxBody'), filter = $('fxFilter');
  layer.addEventListener('mousedown', (e) => { if (e.target === layer) fxClose(); });
  body.addEventListener('click', (e) => {
    const s = e.target.closest('[data-sort]');
    if (s) {
      const k = s.dataset.sort;
      fx.sort = fx.sort.key === k ? { key: k, dir: -fx.sort.dir } : { key: k, dir: k === 'name' || k === 'kind' ? 1 : -1 };
      fxRender(); return;
    }
    const card = e.target.closest('[data-i]');
    if (card) fxClick(+card.dataset.i, e);
    else if (!e.target.closest('button')) fxSelectOnly(null);
    if (!e.target.closest('button')) body.focus();
  });
  body.addEventListener('dblclick', (e) => { const c = e.target.closest('[data-i]'); if (c) fxOpen(fx.list[+c.dataset.i]); });
  $('fxSide').addEventListener('click', (e) => { const b = e.target.closest('[data-go]'); if (b) fxGo(b.dataset.go); });
  $('fxCrumbs').addEventListener('click', (e) => {
    const b = e.target.closest('[data-go]');
    if (b) fxGo(b.dataset.go); else if (!e.target.closest('input')) fxEditPath();
  });
  $('fxInsp').addEventListener('click', (e) => { const b = e.target.closest('[data-act]'); if (b) fxAction(b.dataset.act); });
  filter.addEventListener('input', () => { fxRender(); body.scrollTop = 0; });
  filter.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); if (filter.value) { filter.value = ''; fxRender(); } else body.focus(); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); body.focus(); fxMove(1); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (!fx.sel.size && fx.list.length) fxSelectOnly(fx.list[0].path);
      body.focus();
      if (fx.list.length === 1) fxOpen(fx.list[0]);
    }
  });
  // Capture phase so workspace shortcuts (view toggles, composer keys) stay quiet while the dialog is up.
  window.addEventListener('keydown', (e) => {
    if (!fx.open) return;
    if ($('lightbox')) return;
    const appr = $('approvalLayer');
    if (appr && !appr.classList.contains('hidden')) return;
    const t = e.target, inField = t && /INPUT|TEXTAREA|SELECT/.test(t.tagName) && layer.contains(t);
    const mod = e.metaKey || e.ctrlKey;
    // Fields and focused buttons keep their own keys (their handlers run after this).
    if (inField && !(mod && /^[li]$/i.test(e.key))) return;
    if (t && t.tagName === 'BUTTON' && layer.contains(t) && (e.key === 'Enter' || e.key === ' ')) return;
    let handled = true;
    if (e.key === 'Escape') fxClose();
    else if (mod && e.shiftKey && (e.key === '.' || e.key === '>')) fxToggle('hidden');
    else if (mod && e.key === 'ArrowUp') fxUp();
    else if (mod && e.key === 'ArrowDown') fxOpen(fxSelected()[0]);
    else if (mod && e.key === '[') fxHist(-1);
    else if (mod && e.key === ']') fxHist(1);
    else if (mod && (e.key === 'l' || e.key === 'L')) fxEditPath();
    else if (mod && (e.key === 'f' || e.key === 'F')) { filter.focus(); filter.select(); }
    else if (mod && (e.key === 'i' || e.key === 'I')) fxToggle('insp');
    else if (mod && e.key === '1') fxSetView('grid');
    else if (mod && e.key === '2') fxSetView('list');
    else if (mod && (e.key === 'a' || e.key === 'A')) { fx.sel = new Set(fx.list.filter((x) => !x.dir && fxTypeOk(x)).map((x) => x.path)); fxPaint(); }
    else if (e.key === 'Enter') fxAttach();
    else if (e.key === 'Backspace' && !mod) fxUp();
    else if (e.key === ' ' && !mod) fxQuickLook(fxSelected()[0]);
    else if (e.key === 'ArrowRight') fxMove(1, e.shiftKey);
    else if (e.key === 'ArrowLeft') fxMove(-1, e.shiftKey);
    else if (e.key === 'ArrowDown') fxMove(fxCols(), e.shiftKey);
    else if (e.key === 'ArrowUp') fxMove(-fxCols(), e.shiftKey);
    else if (e.key === 'Home') fxMove(-fx.list.length);
    else if (e.key === 'End') fxMove(fx.list.length);
    else if ((e.key === '/' || e.key === '~') && !mod) fxEditPath(e.key === '~' ? '~/' : '/');
    else if (e.key.length === 1 && !mod && !e.altKey) fxTypeAhead(e.key);
    else handled = false;
    if (handled) { e.preventDefault(); }
    e.stopPropagation();
  }, true);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wireFileDialog);
else wireFileDialog();

$('filePicker').addEventListener('change', (e) => { stageFiles(e.target.files); e.target.value = ''; });
ta.addEventListener('paste', (e) => {
  const files = e.clipboardData && e.clipboardData.files;
  if (files && files.length) { e.preventDefault(); stageFiles(files); }
});
(() => {
  const zone = $('composer'), main = zone.closest('main') || zone;
  let depth = 0;
  const hasFiles = (e) => e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files');
  main.addEventListener('dragenter', (e) => { if (!hasFiles(e)) return; e.preventDefault(); depth++; zone.classList.add('drag'); });
  main.addEventListener('dragover', (e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
  main.addEventListener('dragleave', () => { if (--depth <= 0) { depth = 0; zone.classList.remove('drag'); } });
  main.addEventListener('drop', (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault(); depth = 0; zone.classList.remove('drag');
    stageFiles(e.dataTransfer.files); ta.focus();
  });
})();

/* ---------- Chat rendering ---------- */
const stream = $('chatStream');
let curTurn = null, curText = null, curRaw = '', tools = {};
/* C5b: parent call id -> the container its sub-agent steps append to. */
let nestedHosts = {};
// A text part that a later step (tool/thought/notice) has moved past: it stays
// on screen until the *next* text part replaces it, then folds.
let curTextDone = false;
let curReason = null, curReasonRaw = '';
// Live OpenCode transcript state: `liveParts` maps a delta key to the bubble
// it streams into, `histTools` remembers replayed tool cards so a later
// success/failure event can update them in place.
let liveTurn = null;
let liveTurnSnapshot = null; // last snapshot from refreshLiveTurn, for Work from here
const liveParts = {};
const histTools = {};
function jumpScroll(v) {
  // #chatStream uses `scroll-smooth`; programmatic jumps must be instant, or
  // anchoring lands mid-animation and the scroll listener re-fires on the way.
  const prev = stream.style.scrollBehavior;
  stream.style.scrollBehavior = 'auto';
  stream.scrollTop = v;
  stream.style.scrollBehavior = prev;
}
// Follow new output only while the reader is at the bottom; scrolling up to
// read history (or load earlier turns) must not be yanked back by live events.
let followTail = true;
function updateJump() {
  const j = $('jumpLatest');
  if (j) j.classList.toggle('on', !followTail && stream.scrollHeight > stream.clientHeight + 120);
}
function scrollDown(force) {
  placeLoader();
  if (force === true) followTail = true;
  if (followTail) jumpScroll(stream.scrollHeight);
  updateJump();
}

function liveDeviceName(face) {
  const name = String(face || '').toLowerCase();
  if (name === 'phone' || name === 'mobile') return 'Freeda Mobile';
  if (name === 'terminal') return 'Freeda Terminal';
  if (name === 'tv') return 'Freeda TV';
  return 'Freeda Desktop';
}

let adoptedLive = null; // {id, turn, body, textEl, status, errorEl}
let adoptedTimer = null;
const ADOPTED_POLL_MS = 1500;

function liveProgressEvents(snapshot) {
  return ((snapshot && Array.isArray(snapshot.events)) ? snapshot.events : [])
    .slice().sort((a, b) => (Number(a && a.at) || 0) - (Number(b && b.at) || 0));
}

function updateTakeoverButton(snapshot) {
  const take = $('takeoverLiveTurn');
  if (!take) return;
  const owned = (snapshot && (snapshot.owner || snapshot.source)) || '';
  take.disabled = !snapshot || !snapshot.id || snapshot.status !== 'active' || owned === 'workspace';
  take.classList.toggle('opacity-40', take.disabled);
}

/* Which tool, if any, is still running: the last `tool_start` without its
   `tool_end`. Drives the fold lead while an adopted turn works. */
function liveRunningTool(events) {
  const open = {};
  (events || []).forEach((e) => {
    const name = String((e.data && e.data.name) || '');
    if (!name) return;
    if (e.type === 'tool_start') open[name] = (open[name] || 0) + 1;
    else if (e.type === 'tool_end') open[name] = Math.max(0, (open[name] || 0) - 1);
  });
  const names = Object.keys(open).filter((n) => open[n] > 0);
  return names.length ? names[names.length - 1] : '';
}

/* How long a snapshot's turn took, in ms. The journal stamps started_at and
   finished_at in epoch seconds; a turn still running is measured against now. */
function foldElapsedMs(snapshot) {
  const start = Number((snapshot && snapshot.started_at) || 0) * 1000;
  if (!start) return 0;
  const end = Number((snapshot && snapshot.finished_at) || 0) * 1000
    || ((snapshot && snapshot.status === 'active') ? Date.now() : 0);
  return end > start ? end - start : 0;
}
/* A short duration: `6s`, `1m 4s`, `2m`. Mirrors the phone's ``formatDuration``. */
function foldDuration(ms) {
  const total = Math.max(0, Math.round(ms / 1000));
  if (total < 60) return total + 's';
  const minutes = Math.floor(total / 60), seconds = total % 60;
  return seconds ? minutes + 'm ' + seconds + 's' : minutes + 'm';
}

/* What an adopted turn's fold line reads: the specific step in flight, or
   `Completed` once it ends, with the tone that drives the status dot. Mirrors
   the phone's ``turnActivity``. */
function foldActivity(snapshot) {
  const events = liveProgressEvents(snapshot);
  const last = events[events.length - 1];
  const data = (last && last.data) || {};
  if ((snapshot && snapshot.status === 'error') || (last && last.type === 'error')) {
    const err = String(data.error || (snapshot && snapshot.error) || '').trim();
    return { label: err ? 'Failed: ' + err.slice(0, 60) : 'Failed', tone: 'error' };
  }
  if (!(snapshot && snapshot.status === 'active')) {
    const ms = foldElapsedMs(snapshot);
    return { label: ms ? 'Thought for ' + foldDuration(ms) : 'Completed', tone: 'done' };
  }
  const running = liveRunningTool(events);
  if (running) return { label: 'Running ' + running, tone: 'active' };
  switch (last && last.type) {
    case 'reasoning': return { label: 'Reasoning', tone: 'active' };
    case 'text': return { label: 'Responding', tone: 'active' };
    case 'tool_start': return { label: 'Running ' + String(data.name || 'tool'), tone: 'active' };
    case 'notice': return { label: String(data.label || data.detail || 'Working'), tone: 'active' };
    default: break;
  }
  if (String((snapshot && snapshot.reasoning) || '').trim()) return { label: 'Reasoning', tone: 'active' };
  if (String((snapshot && (snapshot.text || snapshot.reply)) || '').trim()) return { label: 'Responding', tone: 'active' };
  return { label: 'Thinking', tone: 'active' };
}

/* One row inside an adopted turn's fold body: a Thought, a Response, or a tool
   row — the same shapes the phone's fold shows, so a recovered turn reads like
   a locally-run one. */
function adoptedBlockNode(block) {
  const kind = String((block && block.kind) || '');
  const text = String((block && block.text) || '');
  // A text part is narration, not the reply: fold it as a collapsed response row
  // the way the live and history paths do, so only the turn's current response
  // stays a bubble.
  if (kind === 'text') return answerCard(text);
  if (kind === 'reasoning') return reasonCard(text, 'reasoning');
  // Notices, routes and brain switches render as the same event rows the live
  // stream and history use. Tool blocks are painted by historyTool, so every
  // surface shares one tool renderer.
  const name = String((block && block.name) || kind || 'step');
  if (kind === 'notice') return itemNode({ kind: 'notice', label: name, detail: text });
  return itemNode({ kind: 'event', label: name, detail: text });
}

function paintAdoptedProgress(snapshot) {
  const a = adoptedLive;
  if (!a) return;
  const origin = (snapshot && snapshot.origin) || (snapshot && snapshot.source) || 'desktop';
  const owner = (snapshot && snapshot.owner) || origin;
  const activity = foldActivity(snapshot);
  const device = liveDeviceName(origin) + (owner !== origin ? ' \u00b7 approvals on ' + liveDeviceName(owner) : '');
  // A turn this window is driving fills the fold from its own live events, so
  // leave that body alone and only keep the line current.
  if (!a.freezeProgress) {
    a.body.innerHTML = '';
    const blocks = Array.isArray(snapshot && snapshot.blocks) ? snapshot.blocks : [];
    // One append path per block kind: tool blocks go through historyTool (the
    // same renderer the live stream and history use), everything else through
    // adoptedBlockNode.
    const paint = (b, i) => {
      if (b && b.kind === 'tool') {
        historyTool(a.turn, { id: 'ab' + i + ':' + String(b.name || 'tool'), name: b.name || 'tool',
          args: (b && b.args) || {}, result: b && b.result != null ? String(b.result) : '',
          error: b && b.error === true, parent_call_id: b && b.parent_call_id,
          agent: b && b.agent, child_session: b && b.child_session });
      } else {
        a.body.appendChild(adoptedBlockNode(b));
      }
    };
    // A failed or stopped turn has an empty bubble (see updateAdoptedLive), so
    // its last narration part must stay in the fold rather than vanish.
    const ended = snapshot && (snapshot.status === 'error' || snapshot.status === 'stopped');
    const reply = String((snapshot && snapshot.reply) || '').trim();
    if (blocks.length) {
      // The bubble holds the latest narration part (the snapshot's `stream`)
      // while running, then the `reply`; every other text part folds. Skip the
      // *last text* block only while the bubble is showing it, so the running
      // narration is not doubled and a finished turn loses none of it.
      let lastText = -1;
      blocks.forEach((b, i) => { if (b.kind === 'text') lastText = i; });
      if (lastText >= 0 && (reply ? String(blocks[lastText].text || '').trim() !== reply : ended)) lastText = -1;
      blocks.forEach((b, i) => { if (i !== lastText) paint(b, i); });
    } else {
      const reasoning = String((snapshot && snapshot.reasoning) || '').trim();
      if (reasoning) a.body.appendChild(adoptedBlockNode({ kind: 'reasoning', text: reasoning }));
      const items = liveProgressEvents(snapshot);
      const tailText = !(ended && !reply) && items.length && items[items.length - 1].type === 'text';
      items.forEach((item, i) => {
        if (tailText && i === items.length - 1 && item.type === 'text') return;
        const data = (item && item.data) || {};
        if (item.type === 'reasoning') a.body.appendChild(adoptedBlockNode({ kind: 'reasoning', text: String(data.text || '') }));
        else if (item.type === 'text') a.body.appendChild(answerCard(String(data.text || '')));
        else paint({ kind: 'tool', name: data.name || item.type, args: data.args,
          result: data.result == null ? '' : (typeof data.result === 'string' ? data.result : JSON.stringify(data.result)),
          error: data.error === true, parent_call_id: data.parent_call_id,
          agent: data.agent, child_session: data.child_session }, i);
      });
      if (!a.body.children.length) {
        const line = document.createElement('div');
        line.className = 'text-slate-500';
        line.textContent = 'Waiting for progress\u2026';
        a.body.appendChild(line);
      }
    }
  }
  setFold(a.turn, { label: activity.label, tone: activity.tone, meta: foldMetaText(a.turn, device) });
  if (window.lucide) lucide.createIcons();
}

async function attachTurnRecovery(turn, turnId) {
  if (!window.FREEDA_TURN_RECOVERY_ENABLED || !turn) return;
  if (turn.querySelector('.freeda-extra-actions') || turn.dataset.recoveryRequested) return;
  turn.dataset.recoveryRequested = '1';
  try {
    const result = await bridgeCall('turn_recovery_html', String(turnId || ''));
    if (!result || !result.html || !turn.isConnected) { delete turn.dataset.recoveryRequested; return; }
    const host = document.createElement('div');
    host.innerHTML = result.html;
    turn.appendChild(host);
  } catch (_) { delete turn.dataset.recoveryRequested; /* Optional UI cannot disturb the transcript. */ }
}

function updateAdoptedLive(snapshot) {
  const a = adoptedLive;
  if (!a || !snapshot || snapshot.id !== a.id) return;
  // The bubble is the turn's current response: while it runs that is the part
  // still streaming (`stream`, the trailing text block), and once it ends the
  // final `reply`. The full `text` joins every part, so it must never fill the
  // bubble -- earlier parts live folded in the body. A turn that errored or was
  // stopped has no answer: its narration stays in the fold, never in the bubble.
  const failed = snapshot.status === 'error' || snapshot.status === 'stopped';
  const text = String(snapshot.reply || (failed ? '' : (snapshot.stream || '')) || '');
  const prev = String(a.textEl.dataset.rawMarkdown || '');
  // A poll can trail the live event stream: a continuing part only grows, while
  // a new part (one that does not extend what we hold) replaces it in place.
  const replace = text !== prev && (text.length >= prev.length || !text.startsWith(prev));
  if (text && replace && !a.freezeProgress) {
    a.textEl.dataset.rawMarkdown = text;
    a.textEl.innerHTML = fmt(text);
    if (curText === a.textEl) curRaw = text;
  } else if (failed && !text && prev && !a.freezeProgress) {
    // The streamed narration moves into the fold (paintAdoptedProgress), so the
    // bubble must not keep showing it as if it were the answer.
    a.textEl.dataset.rawMarkdown = '';
    a.textEl.innerHTML = '';
    a.textEl.classList.add('hidden');
  }
  a.status = snapshot.status || 'active';
  if (a.status !== 'active') {
    a.textEl.classList.remove('caret');
    liveTurnSnapshot = snapshot;
    updateTakeoverButton(snapshot);
    // The turn is over. Drop the "Live turn restored" note and stop polling, so
    // a finished (or reconciled) turn cannot read as still running.
    const st = $('liveTurnRefreshStatus');
    if (st && st.textContent === 'Live turn restored') st.textContent = '';
    stopAdoptedPolling();
  }
  // The fold line always tracks the turn; its body is only repainted when this
  // window is not streaming the same work into it.
  paintAdoptedProgress(snapshot);
  // Close the turn out: a genuine failure reads as an error, while a neutral
  // `note` (for example a planned restart) reads as a plain end, so a restart
  // is never shown to the owner as a failure.
  const ended = snapshot.error
    ? { text: 'Turn error: ' + snapshot.error, warn: true }
    : (a.status !== 'active' && snapshot.note
        ? { text: 'Turn ended \u00b7 ' + snapshot.note, warn: false } : null);
  if (ended) {
    if (!a.errorEl) {
      a.errorEl = document.createElement('div');
      a.errorEl.className = 'text-[12px] border-t border-white/10 pt-2';
      a.turn.appendChild(a.errorEl);
    }
    a.errorEl.classList.toggle('text-amber-200', ended.warn);
    a.errorEl.classList.toggle('text-slate-400', !ended.warn);
    a.errorEl.textContent = ended.text;
    if (snapshot.error && a.status === 'error') attachTurnRecovery(a.turn, a.id);
  } else if (a.errorEl) {
    a.errorEl.remove();
    a.errorEl = null;
  }
  if (window.lucide) lucide.createIcons();
  scrollDown();
}

/* Render a recovered turn as the ordinary transcript it is: the prompt in a
   user bubble, past progress in a collapsed panel, and the reply in the same
   card a locally-streamed answer uses, so polling can keep growing it. */
function adoptLiveTurn(snapshot) {
  if (!snapshot || !snapshot.id) return null;
  if (adoptedLive && adoptedLive.id === snapshot.id) {
    updateAdoptedLive(snapshot);
    return adoptedLive;
  }
  if (adoptedLive) {
    adoptedLive.textEl.classList.remove('caret');
    stopAdoptedPolling();
  }
  const prompt = String(snapshot.prompt || '');
  const cards = stream.querySelectorAll('.card-user');
  const lastPrompt = cards[cards.length - 1];
  if (prompt && !(lastPrompt && lastPrompt.textContent.trim() === prompt.trim())) {
    addUser(prompt, []);
  }
  const t = botTurn();
  t.row.dataset.liveTurn = snapshot.id;
  const tag = t.row.querySelector('.tag');
  if (tag) tag.textContent = String(snapshot.mode || mode) + ' mode';
  const textEl = document.createElement('div');
  textEl.className = 'card card-bot prose-f rounded-2xl rounded-tl-md px-4 py-3.5 text-[14px] caret';
  t.turn.appendChild(textEl);
  stream.appendChild(t.row);
  adoptedLive = { id: snapshot.id, row: t.row, turn: t.turn, body: t.body, textEl,
                  session: String(snapshot.session || ''),
                  status: snapshot.status || 'active', errorEl: null,
                  freezeProgress: false };
  // A turn from this window still has events in flight: attach them to this
  // turn and let them fill the fold, so nothing is shown twice. A turn from
  // another device has no event stream here, so polling keeps the fold current.
  const ownTurn = String(snapshot.origin || snapshot.source || '') === 'workspace';
  const attached = ownTurn && !curTurn;
  adoptedLive.freezeProgress = attached;
  if (attached) {
    curTurn = t.turn;
    curText = textEl;
    // Seed with the current part, not the whole `text` (which joins every
    // part): the live events will grow this one bubble in place.
    curRaw = String(snapshot.stream || '');
    if (curRaw) { textEl.dataset.rawMarkdown = curRaw; textEl.innerHTML = fmt(curRaw); }
  }
  updateAdoptedLive(snapshot);
  pollAdoptedLive();
  scrollDown(true);
  return adoptedLive;
}

async function pollAdoptedLive() {
  if (!adoptedLive || adoptedTimer) return;
  adoptedTimer = setInterval(async () => {
    if (!adoptedLive) { stopAdoptedPolling(); return; }
    try {
      const snapshot = await bridgeCall('live_turn_snapshot');
      const sameSession = String((snapshot && snapshot.session) || '') ===
                          String(adoptedLive.session || '');
      if (!snapshot || !sameSession) {
        // The window moved to another chat, or the turn is gone. Never adopt a
        // turn from a session this window is not showing.
        stopAdoptedPolling();
        return;
      }
      if (snapshot.id !== adoptedLive.id) {
        stopAdoptedPolling();
        // A newer turn replaced the one we were showing. Follow it only if
        // this window is not already rendering a turn of its own.
        if (snapshot.status === 'active' && !curTurn) {
          liveTurnSnapshot = snapshot;
          adoptLiveTurn(snapshot);
          updateTakeoverButton(snapshot);
        }
        return;
      }
      liveTurnSnapshot = snapshot;
      updateAdoptedLive(snapshot);
      updateTakeoverButton(snapshot);
      if (snapshot.status !== 'active') stopAdoptedPolling();
    } catch (err) {
      // Keep the last render; the next tick will retry.
    }
  }, ADOPTED_POLL_MS);
}
function stopAdoptedPolling() {
  if (adoptedTimer) clearInterval(adoptedTimer);
  adoptedTimer = null;
}

async function refreshLiveTurn() {
  const button = $('refreshLiveTurn'), status = $('liveTurnRefreshStatus');
  if (button) button.disabled = true;
  if (status) status.textContent = 'Checking...';
  try {
    const snapshot = await bridgeCall('live_turn_snapshot');
    liveTurnSnapshot = snapshot && snapshot.id ? snapshot : null;
    updateTakeoverButton(snapshot);
    if (!snapshot || !snapshot.id || snapshot.status === 'idle') {
      if (status) status.textContent = 'No live turn';
      return;
    }
    if (snapshot.status !== 'active') {
      if (status) status.textContent = 'No active turn';
      if (adoptedLive && adoptedLive.id === snapshot.id) updateAdoptedLive(snapshot);
      return;
    }
    // This window is already streaming a turn into the transcript. Adopting the
    // snapshot too would render the same run twice -- a second Freeda row with
    // its own fold and a copy of every reasoning/tool/text part -- so leave the
    // live stream to own the in-flight turn.
    if (liveTurn) {
      if (status) status.textContent = 'Showing the running turn';
      return;
    }
    adoptLiveTurn(snapshot);
    if (status) status.textContent = 'Live turn restored';
  } catch (err) {
    if (status) status.textContent = 'Refresh failed';
    log('live turn refresh failed: ' + String(err), 'amber');
  } finally {
    if (button) button.disabled = false;
  }
}

/* Continue this turn here, so this window shows it and receives approvals. */
async function workFromHere() {
  const status = $('liveTurnRefreshStatus');
  if (!liveTurnSnapshot || liveTurnSnapshot.status !== 'active') {
    await refreshLiveTurn();
  }
  if (!liveTurnSnapshot || liveTurnSnapshot.status !== 'active') {
    if (status) status.textContent = 'No active turn to join';
    return;
  }
  if (status) status.textContent = 'Working from here...';
  try {
    const result = await bridgeCall('live_turn_claim', liveTurnSnapshot.id);
    const turn = (result && result.turn) || liveTurnSnapshot;
    if (result && result.claimed) {
      liveTurnSnapshot = turn;
      adoptLiveTurn(turn);
      updateTakeoverButton(turn);
      if (status) status.textContent = 'Working from here \u2014 approvals come to this window';
    } else if (status) {
      status.textContent = 'The turn already finished';
    }
  } catch (err) {
    if (status) status.textContent = 'Could not work from here';
    log('work from here failed: ' + String(err), 'amber');
  }
}

/* Rolling loader: pinned to the end of the stream while a turn runs. */
let liveActive = false, lastLiveAt = 0, loaderT0 = 0, loaderTimer = null;
function placeLoader() {
  let el = $('loader');
  if (!el) {
    el = document.createElement('div'); el.id = 'loader'; el.setAttribute('role', 'status');
    el.innerHTML = '<span class="roll"></span><span class="lbl"></span><span class="el"></span>';
  }
  if (stream.lastElementChild !== el) stream.appendChild(el);
  return el;
}
let loaderNote = '';  // overrides the loader label (compaction, retry, reconnect)
function liveTouch(note) {
  lastLiveAt = Date.now();
  const changed = loaderNote !== (note || '');
  loaderNote = note || '';
  if (!liveActive) { liveActive = true; syncLoader(); }
  else if (changed && loaderTimer) tickLoader();
}
function loaderLabel() {
  if (loaderNote) return loaderNote;
  const run = stream.querySelectorAll('details.tool[data-running="1"]');
  if (run.length) return 'Running ' + (run[run.length - 1].dataset.name || 'tool');
  if (curReason || Object.values(liveParts).some((p) => p.kind === 'reason' && !p.final)) return 'Reasoning';
  if (stream.querySelector('.card-bot.caret')) return 'Responding';
  return 'Thinking';
}
function tickLoader() {
  const now = Date.now();
  // A dropped stream must not leave the loader spinning forever.
  if (liveActive && !busy && now - lastLiveAt > 120000 && !stream.querySelector('details.tool[data-running="1"]')) { liveActive = false; syncLoader(); return; }
  const el = $('loader'); if (!el) return;
  el.querySelector('.lbl').textContent = loaderLabel() + '\u2026';
  el.querySelector('.el').textContent = Math.round((now - loaderT0) / 1000) + 's';
  stream.querySelectorAll('.tool-timer[data-t0]').forEach((t) => { t.textContent = ((now - +t.dataset.t0) / 1000).toFixed(1) + 's'; });
}
function syncLoader() {
  const on = busy || liveActive, el = placeLoader();
  el.classList.toggle('on', on);
  if (on) {
    if (!loaderT0) loaderT0 = Date.now();
    if (!loaderTimer) loaderTimer = setInterval(tickLoader, 400);
    tickLoader(); scrollDown();
  } else {
    loaderT0 = 0; clearInterval(loaderTimer); loaderTimer = null;
    stream.querySelectorAll('.tool-timer[data-t0]').forEach((t) => t.removeAttribute('data-t0'));
  }
}
function userRow(text, files) {
  const w = $('welcome'); if (w) w.remove();
  // Prompts sent with attachments end in an <attachments> block; show it as
  // chips (merged with any native file parts the caller passed in).
  const sp = splitAttachments(text), seen = new Set(), all = [];
  for (const f of (files || []).concat(sp.files)) {
    const k = (f.path || f.name || '').split('/').pop();
    if (seen.has(k)) continue; seen.add(k); all.push(f);
  }
  const row = document.createElement('div');
  row.className = 'flex gap-3.5 max-w-4xl mx-auto justify-end';
  row.innerHTML =
    '<div class="max-w-2xl space-y-1.5 flex flex-col items-end"><div class="flex justify-end tag">You</div>' +
    (sp.text.trim() ? '<div class="prompt-copy-wrap group"><div class="card-user rounded-2xl rounded-tr-md px-4 py-3 text-[14px] leading-relaxed whitespace-pre-wrap">' + esc(sp.text) + '</div>' +
      '<button type="button" class="transcript-copy" title="Copy prompt" aria-label="Copy prompt"><i data-lucide="copy"></i></button></div>' : '') +
    '</div>' +
    '<div class="w-9 h-9 rounded-xl bg-slate-800/80 border border-slate-600/50 flex items-center justify-center shrink-0"><i data-lucide="user" class="w-4 h-4 text-slate-300"></i></div>';
  const promptCopy = row.querySelector('.prompt-copy-wrap .transcript-copy');
  if (promptCopy) promptCopy.addEventListener('click', () => copyTranscriptText(sp.text, promptCopy));
  if (all.length) {
    const list = attList(all, { big: true });
    list.classList.add('justify-end');
    row.firstElementChild.appendChild(list);
  }
  return row;
}
function addUser(text, files) {
  stream.appendChild(userRow(text, files));
  lucide.createIcons(); scrollDown(true);
}
function freedaAvatar() {
  // Freeda's portrait replaces the generic bot glyph in the chat row. If the
  // asset is missing (or fails to decode) fall back to the old gradient badge
  // so the turn still renders.
  const img = document.createElement('img');
  img.className = 'freeda-avatar';
  img.alt = 'Freeda';
  img.src = 'freeda-avatar.jpg';
  img.addEventListener('error', () => {
    const box = document.createElement('div');
    box.className = 'w-9 h-9 rounded-xl bg-gradient-to-br from-cyan-400 to-blue-600 flex items-center justify-center shrink-0 shadow-[0_0_20px_-3px_rgba(106,150,255,.6)]';
    box.innerHTML = '<i data-lucide="bot" class="w-[18px] h-[18px] text-white"></i>';
    img.replaceWith(box);
    if (window.lucide) lucide.createIcons();
  });
  return img;
}
function botTurn() {
  // Build (but do not attach) one Freeda row, so callers can place it in the
  // live stream or in a fragment prepended above for older pages. Each turn
  // carries a fold line: the step in flight while it runs, `Completed` when it
  // ends, with the work (thoughts, tools, notices) behind the chevron and the
  // reply bubble kept visible below.
  const w = $('welcome'); if (w) w.remove();
  const row = document.createElement('div');
  row.className = 'flex gap-3.5 max-w-4xl mx-auto';
  row.appendChild(freedaAvatar());
  row.insertAdjacentHTML('beforeend',
    '<div class="flex-1 min-w-0 space-y-2"><div class="display text-[13px] font-semibold text-cyan-200 flex items-center gap-2">Freeda<span class="tag font-normal">' + MODES[mode].label.toLowerCase() + ' mode</span></div>' +
    '<div class="turn space-y-2">' +
    '<div class="fold" data-tone="active" data-open="0">' +
    '<button type="button" class="fold-line" aria-expanded="false" title="Show or hide this turn\u2019s work">' +
    '<span class="fold-dot"></span><span class="fold-label">Thinking</span>' +
    '<span class="fold-meta"></span>' +
    '<i data-lucide="chevron-down" class="fold-chev"></i></button>' +
    '<div class="fold-tail"></div></div>' +
    '<div class="fold-body space-y-2"></div>' +
    '</div></div>');
  const turn = row.querySelector('.turn');
  const fold = turn.querySelector('.fold');
  const api = { row, turn, fold, body: turn.querySelector('.fold-body'),
    line: fold.querySelector('.fold-line'), label: fold.querySelector('.fold-label'),
    meta: fold.querySelector('.fold-meta'), tail: fold.querySelector('.fold-tail') };
  api.line.addEventListener('click', () => {
    const open = fold.dataset.open !== '1';
    fold.dataset.open = open ? '1' : '0';
    turn.classList.toggle('fold-open', open);
    api.line.setAttribute('aria-expanded', open ? 'true' : 'false');
    if (window.lucide) lucide.createIcons();
  });
  return api;
}
/* The work container inside a Freeda row: thoughts, tool calls and notices live
   here, so collapsing the fold hides them without hiding the reply bubble. */
function turnBody(turn) {
  return (turn && turn.querySelector && turn.querySelector('.fold-body')) || turn;
}
function turnFold(turn) {
  return (turn && turn.querySelector && turn.querySelector('.fold')) || null;
}
/* Set the fold line: the step label, the status tone (dot colour) and the
   right-aligned meta (the work count, plus a device for an adopted turn). */
function setFold(turn, state) {
  const fold = turnFold(turn); if (!fold || !state) return;
  if (state.label != null) fold.querySelector('.fold-label').textContent = String(state.label);
  if (state.tone) fold.dataset.tone = String(state.tone);
  if (state.meta != null) fold.querySelector('.fold-meta').textContent = String(state.meta);
  if (state.tail != null) fold.querySelector('.fold-tail').textContent = String(state.tail || '');
}
function foldWorkCount(turn) {
  const body = turnBody(turn);
  if (!body) return 0;
  // Folded narration (`answerCard`) is reply text, not a step: the count is the
  // turn's thoughts, tools and notices, as before narration folded into the body.
  let n = 0;
  for (const child of body.children) {
    if (child.dataset && child.dataset.narration === '1') continue;
    n += 1;
  }
  return n;
}
function foldMetaText(turn, device) {
  const n = foldWorkCount(turn);
  return [n ? n + ' step' + (n === 1 ? '' : 's') : '', device || ''].filter(Boolean).join(' \u00b7 ');
}
function newBotTurn() {
  // Anchor to *this* row: querySelector('.turn:last-of-type') used to return
  // the first turn in the stream, so every reply piled into the first bubble.
  const t = botTurn();
  stream.appendChild(t.row);
  return t.turn;
}
let curTurnStartedAt = 0;
function startTurn() {
  curTurn = newBotTurn();
  curTurnStartedAt = Date.now();
  curText = null; curRaw = ''; tools = {}; nestedHosts = {}; curReason = null; curReasonRaw = '';
  liveTurnMeta = null;
  curTextDone = false;
  setFold(curTurn, { label: 'Thinking', tone: 'active', meta: '' });
  lucide.createIcons(); scrollDown();
}
let liveTurnMeta = null;
let activeCodeCompaction = null, activeCodeCompactionRaw = '';
function appendTurnAttribution() {
  if (!curTurn || !liveTurnMeta) return;
  const label = [liveTurnMeta.agent, liveTurnMeta.model].filter(Boolean).join(' · ');
  if (!label) return;
  curTurn.appendChild(turnAttribution(curTurn, label));
  if (window.lucide) lucide.createIcons();
}
function turnAttribution(turn, label, detail) {
  const badge = document.createElement('div');
  badge.className = 'status-chip tag text-slate-400 turn-attribution';
  const text = document.createElement('span');
  text.textContent = label || '';
  badge.appendChild(text);
  if (detail) badge.title = detail;
  if (turn.querySelector('.card-bot')) {
    const copy = document.createElement('button');
    copy.type = 'button';
    copy.className = 'transcript-copy';
    copy.title = 'Copy reply';
    copy.setAttribute('aria-label', 'Copy reply');
    copy.innerHTML = '<i data-lucide="copy"></i>';
    copy.addEventListener('click', () => copyTranscriptText(
      [...turn.querySelectorAll('.card-bot')].map((node) =>
        node.dataset.rawMarkdown != null ? node.dataset.rawMarkdown : (node.innerText || node.textContent || '')
      ).join('\n\n'), copy));
    badge.appendChild(copy);
  }
  return badge;
}
function copyTranscriptText(value, button) {
  const text = String(value || '');
  if (!text.trim()) return;
  const copied = () => {
    button.innerHTML = '<i data-lucide="check"></i>';
    button.title = 'Copied';
    button.setAttribute('aria-label', 'Copied');
    if (window.lucide) lucide.createIcons();
    setTimeout(() => {
      if (!button.isConnected) return;
      button.innerHTML = '<i data-lucide="copy"></i>';
      button.title = button.closest('.prompt-copy-wrap') ? 'Copy prompt' : 'Copy reply';
      button.setAttribute('aria-label', button.title);
      if (window.lucide) lucide.createIcons();
    }, 1200);
  };
  const fallback = () => {
    const input = document.createElement('textarea');
    input.value = text;
    input.style.position = 'fixed'; input.style.opacity = '0';
    document.body.appendChild(input); input.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (_) {}
    input.remove();
    if (ok) copied(); else log('copy failed', 'rose');
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(copied, fallback);
  } else fallback();
}
function codeCompaction(p = {}) {
  if (!curTurn) startTurn();
  if (p.phase === 'start') {
    curTextDone = true;
    activeCodeCompaction = compactionCard({ meta: p.reason || '' });
    activeCodeCompaction.querySelector('.c-lbl').textContent = 'compacting context…';
    activeCodeCompactionRaw = '';
    turnBody(curTurn).appendChild(activeCodeCompaction);
  } else if (p.phase === 'delta') {
    if (!activeCodeCompaction) return;
    activeCodeCompactionRaw += p.delta || '';
    activeCodeCompaction.querySelector('.reason-body').innerHTML = fmt(activeCodeCompactionRaw);
  } else if (p.phase === 'end') {
    const item = p.item || {};
    const card = activeCodeCompaction || compactionCard(item);
    card.querySelector('.c-lbl').textContent = 'context compacted';
    card.querySelector('.c-meta').textContent = item.meta || '';
    card.querySelector('.reason-body').innerHTML = fmt(item.summary || activeCodeCompactionRaw);
    if (!activeCodeCompaction) turnBody(curTurn).appendChild(card);
    activeCodeCompaction = null; activeCodeCompactionRaw = '';
  } else {
    if (activeCodeCompaction) activeCodeCompaction.remove();
    activeCodeCompaction = null; activeCodeCompactionRaw = '';
    if (p.item) appendTurnItem(curTurn, itemNode(p.item), p.item);
  }
  setFold(curTurn, { meta: foldMetaText(curTurn) });
  if (window.lucide) lucide.createIcons();
  scrollDown();
}
function toolBrief(args) {
  // A one-line preview of a tool call: prefer a human-meaningful field over
  // dumping the whole argument object into the summary.
  if (!args || typeof args !== 'object') return '';
  for (const k of ['command', 'query', 'pattern', 'path', 'filePath', 'task', 'url', 'prompt']) {
    if (typeof args[k] === 'string' && args[k].trim()) return args[k];
  }
  return Object.keys(args).length ? JSON.stringify(args) : '';
}
/* One reasoning row for every surface: the desktop's own live turn, an adopted
   turn, and history all render the same summary + body. */
function reasonCard(text, label) {
  const det = document.createElement('details');
  det.className = 'reason card rounded-xl';
  const preview = String(text || '').replace(/\s+/g, ' ').slice(0, 70);
  det.innerHTML =
    '<summary class="px-3.5 py-2.5 flex items-center gap-2 text-[12px] font-mono text-slate-400">' +
    '<i data-lucide="chevron-right" class="chev w-3.5 h-3.5"></i>' +
    '<i data-lucide="brain" class="w-3.5 h-3.5 text-violet-300"></i>' +
    '<span class="text-violet-200">' + esc(label || 'reasoning') + '</span>' +
    '<span class="text-slate-500 truncate">' + esc(preview) + '</span></summary>' +
    '<div class="reason-body prose-f prose-r px-3.5 pb-3.5">' + fmt(String(text || '')) + '</div>';
  return det;
}
/* A folded Narration row in the turn's Thought process. A turn's in-between
   text lives here once the next part starts, so only the final answer stays as
   the reply bubble -- the same Narration row the phone's fold shows. */
function answerCard(text) {
  const det = document.createElement('details');
  det.className = 'reason card rounded-xl';
  det.dataset.narration = '1';  // folded reply text is not a "step"
  const preview = String(text || '').replace(/\s+/g, ' ').slice(0, 70);
  det.innerHTML =
    '<summary class="px-3.5 py-2.5 flex items-center gap-2 text-[12px] font-mono text-slate-400">' +
    '<i data-lucide="chevron-right" class="chev w-3.5 h-3.5"></i>' +
    '<i data-lucide="message-square-text" class="w-3.5 h-3.5 text-cyan-300"></i>' +
    '<span class="text-cyan-200">narration</span>' +
    '<span class="text-slate-500 truncate">' + esc(preview) + '</span></summary>' +
    '<div class="reason-body prose-f prose-r px-3.5 pb-3.5">' + fmt(String(text || '')) + '</div>';
  return det;
}
/* The text part now on screen is done: fold it into the body and drop the
   bubble, so the next part replaces it in place. The last part is never folded
   here -- `finish` leaves it as the visible answer. */
function foldTextPart() {
  if (curTurn && curText && curRaw.trim()) {
    turnBody(curTurn).appendChild(answerCard(curRaw));
  }
  if (curText && curText.remove) curText.remove();
  curText = null; curRaw = '';
  curTextDone = false;
}
function appendReasoning(t, seq) {
  if (!t) return;
  if (!curTurn) startTurn();
  if (!curReason) {
    curTextDone = true;
    const det = reasonCard('', 'reasoning');
    det.dataset.seq = String(seq || '');
    turnBody(curTurn).appendChild(det);
    curReason = { el: det, body: det.querySelector('.reason-body'), preview: det.querySelector('.truncate') };
    curReasonRaw = '';
    setFold(curTurn, { label: 'Reasoning', tone: 'active' });
    if (window.lucide) lucide.createIcons();
  }
  curReasonRaw += t;
  curReason.body.innerHTML = fmt(curReasonRaw);
  curReason.preview.textContent = curReasonRaw.replace(/\s+/g, ' ').slice(0, 70);
  setFold(curTurn, { meta: foldMetaText(curTurn) });
  scrollDown();
}
function endReasoning() { curReason = null; curReasonRaw = ''; }
function toolStart(p) {
  const { id, name, args } = p || {};
  if (!curTurn) startTurn();
  endReasoning();
  const d = document.createElement('details');
  d.className = 'tool card rounded-xl';
  d.dataset.running = '1'; d.dataset.name = name;
  const short = toolBrief(args);
  d.innerHTML =
    '<summary class="px-3.5 py-2.5 flex items-center gap-2 text-[12px] font-mono"><i data-lucide="chevron-right" class="chev w-3.5 h-3.5 text-slate-400"></i>' +
    '<i data-lucide="cog" class="w-3.5 h-3.5 text-cyan-300"></i><span class="text-cyan-200">' + esc(name) + '</span>' +
    '<span class="text-slate-400 truncate" data-short>"' + esc(String(short || '').slice(0, 60)) + '"</span>' +
    '<span class="st ml-auto flex items-center gap-1 text-amber-300"><i data-lucide="loader" class="w-3 h-3 spin"></i>running <span class="tool-timer" data-t0="' + Date.now() + '">0.0s</span></span></summary>' +
    '<div class="px-3.5 pb-3.5 space-y-2 text-[11px] font-mono"><div class="text-slate-500">arguments sent</div>' +
    '<pre class="args bg-[#030612] border border-slate-800 rounded-lg p-2.5 text-cyan-100">' + esc(JSON.stringify(args || {}, null, 2)) + '</pre>' +
    '<div class="text-slate-500">output</div><pre class="res bg-[#030612] border border-slate-800 rounded-lg p-2.5 text-slate-500">waiting for the tool to finish</pre></div>';
  if (p && p.seq) d.dataset.seq = String(p.seq);
  curTextDone = true;
  // C5b: a sub-agent step nests under the card of the code_task that spawned
  // it; the parent card itself sits in the turn body and owns the host.
  const pcid = String((p && p.parent_call_id) || '');
  const isParent = /^code_task:/.test(String(name || ''));
  const parentHost = (!isParent && pcid) ? nestedHosts[pcid] : null;
  if (parentHost) {
    d.dataset.subtool = '1'; d.classList.add('sub');
    parentHost.appendChild(d);
  } else {
    turnBody(curTurn).appendChild(d);
  }
  tools[id] = d;
  if (isParent && pcid) {
    const box = document.createElement('div');
    box.className = 'substeps';
    d.appendChild(box);
    nestedHosts[pcid] = box;
  }
  if (!parentHost) {
    setFold(curTurn, { label: 'Running ' + (name || 'tool'), tone: 'active', meta: foldMetaText(curTurn) });
  }
  lucide.createIcons(); scrollDown();
}
function toolEnd({ id, result, ms, error }) {
  const d = tools[id]; if (!d) return;
  const st = d.querySelector('.st');
  const t0 = d.querySelector('.tool-timer'), started = t0 && +t0.dataset.t0;
  if (ms == null && started) ms = Date.now() - started;
  delete d.dataset.running;
  st.className = 'st ml-auto flex items-center gap-1 ' + (error ? 'text-rose-400' : 'text-emerald-400');
  st.title = error ? 'finished with an error' : 'finished successfully';
  st.innerHTML = '<i data-lucide="' + (error ? 'x' : 'check') + '" class="w-3 h-3"></i>' +
    (ms != null ? (ms >= 1000 ? (ms / 1000).toFixed(1) + 's' : Math.round(ms) + 'ms') : '');
  const r = d.querySelector('.res');
  r.className = 'res bg-[#030612] border rounded-lg p-2.5 ' +
    (error ? 'border-rose-500/40 text-rose-300' : 'border-slate-800 text-sky-200');
  const out = typeof result === 'string' ? result : JSON.stringify(result, null, 2);
  r.textContent = (out && out.trim()) ? out : (error ? '(no output)' : '(empty result)');
  // The fold tracks the most recent still-running tool, else falls back to the
  // answer. An errored tool flags the turn's status dot. A nested sub-agent step
  // does not drive the line: its parent code_task card owns it.
  if (d.dataset.subtool !== '1') {
    const owner = d.closest('.turn');
    if (owner) {
      const running = turnBody(owner).querySelector('details.tool[data-running="1"]');
      if (error) setFold(owner, { label: 'Failed', tone: 'error', meta: foldMetaText(owner) });
      else if (running) setFold(owner, { label: 'Running ' + (running.dataset.name || 'tool'), tone: 'active', meta: foldMetaText(owner) });
      else setFold(owner, { meta: foldMetaText(owner) });
    }
  }
  lucide.createIcons(); scrollDown();
}
function appendText(t, seq) {
  endReasoning();
  // The previous part was moved past by a step: fold it now so this part
  // replaces it in place, rather than folding it the moment the step began.
  if (curText && curTextDone) foldTextPart();
  if (!curText) {
    curText = document.createElement('div');
    if (seq) curText.dataset.seq = String(seq);
    curText.className = 'card card-bot prose-f rounded-2xl rounded-tl-md px-4 py-3.5 text-[14px] caret';
    curTurn.appendChild(curText); curRaw = '';
  }
  setFold(curTurn, { label: 'Responding', tone: 'active' });
  curRaw += t; curText.dataset.rawMarkdown = curRaw; curText.innerHTML = fmt(curRaw); scrollDown();
}

/* ---------- Live OpenCode transcript (streamed from /api/event) ---------- */
function liveEnsureTurn() {
  if (!liveTurn) liveTurn = newBotTurn();
  return liveTurn;
}
function liveStep() { liveEnsureTurn(); liveTouch(); lastRetry = ''; }
/* Fold every finished text part of this live turn into its body and drop its
   bubble, so only the turn's *latest* narration stays a bubble. Called when a
   new text part starts (the old one is replaced in place) -- not on a tool or
   thought boundary, which only pauses the narration: it stays on screen until
   the next part replaces it, then folds. */
function liveFoldText() {
  Object.keys(liveParts).forEach((k) => {
    const s = liveParts[k];
    if (!s || s.kind !== 'text' || s.folded || !s.el) return;
    if (!liveTurn || !liveTurn.contains(s.el)) return;  // only this turn's text
    if (s.raw && String(s.raw).trim()) turnBody(liveTurn).appendChild(answerCard(s.raw));
    if (s.el.remove) s.el.remove();
    s.final = true; s.folded = true; s.el = null;
  });
}
function liveTextStart(p) {
  const key = p && p.key; if (!key || liveParts[key]) return;
  liveEnsureTurn(); liveTouch();
  liveFoldText();
  const el = document.createElement('div');
  el.className = 'card card-bot prose-f rounded-2xl rounded-tl-md px-4 py-3.5 text-[14px] caret';
  el.dataset.rawMarkdown = '';
  liveTurn.appendChild(el);
  liveParts[key] = { kind: 'text', raw: '', el, final: false };
  setFold(liveTurn, { label: 'Responding', tone: 'active' });
  scrollDown();
}
function liveTextDelta(p) {
  const s = p && liveParts[p.key]; if (!s || s.final) return;
  s.raw += ((p && p.delta) || '');
  liveTouch(); s.el.dataset.rawMarkdown = s.raw; s.el.innerHTML = fmt(s.raw); scrollDown();
}
function liveTextEnd(p) {
  const s = p && liveParts[p.key]; if (!s || s.final) return;
  if (typeof p.text === 'string' && p.text) s.raw = p.text;
  s.final = true;
  s.el.dataset.rawMarkdown = s.raw;
  s.el.innerHTML = fmt(s.raw);
  s.el.classList.remove('caret');
  scrollDown();
}
function liveReasonStart(p) {
  const key = p && p.key; if (!key || liveParts[key]) return;
  liveEnsureTurn(); liveTouch();
  const det = document.createElement('details');
  det.className = 'reason card rounded-xl';
  det.innerHTML =
    '<summary class="px-3.5 py-2.5 flex items-center gap-2 text-[12px] font-mono text-slate-400">' +
    '<i data-lucide="chevron-right" class="chev w-3.5 h-3.5"></i>' +
    '<i data-lucide="brain" class="w-3.5 h-3.5 text-violet-300"></i>' +
    '<span class="text-violet-200">reasoning</span>' +
    '<span class="text-slate-500 truncate"></span></summary>' +
    '<div class="reason-body prose-f prose-r px-3.5 pb-3.5"></div>';
  turnBody(liveTurn).appendChild(det);
  liveParts[key] = { kind: 'reason', raw: '', el: det,
    body: det.querySelector('.reason-body'), preview: det.querySelector('.truncate'), final: false };
  setFold(liveTurn, { label: 'Reasoning', tone: 'active', meta: foldMetaText(liveTurn) });
  if (window.lucide) lucide.createIcons();
  scrollDown();
}
function liveReasonDelta(p) {
  const s = p && liveParts[p.key]; if (!s || s.final) return;
  s.raw += ((p && p.delta) || '');
  s.body.innerHTML = fmt(s.raw); liveTouch();
  if (s.preview) s.preview.textContent = s.raw.replace(/\s+/g, ' ').slice(0, 70);
  scrollDown();
}
function liveReasonEnd(p) {
  const s = p && liveParts[p.key]; if (!s || s.final) return;
  if (typeof p.text === 'string' && p.text) s.raw = p.text;
  s.final = true;
  s.body.innerHTML = fmt(s.raw);
  if (s.preview) s.preview.textContent = s.raw.replace(/\s+/g, ' ').slice(0, 70);
  scrollDown();
}
function liveToolStart(p) {
  liveEnsureTurn(); liveTouch();
  curTurn = liveTurn;  // toolStart appends to curTurn and registers tools[id]
  toolStart(p);
}
function liveToolArgs(p) {
  const id = p && p.id;
  const node = (id && tools[id]) || (id && histTools[id]);
  const args = (p && p.args) || {};
  if (node) {
    const pre = node.querySelector('pre.args');
    if (pre) pre.textContent = JSON.stringify(args, null, 2);
    const short = node.querySelector('summary [data-short]');
    if (short) short.textContent = '"' + String(toolBrief(args) || '').slice(0, 60) + '"';
    return;
  }
  // The start event was missed (attached mid-run): create the card now.
  liveToolStart({ id, name: (p && p.name) || 'tool', args });
}
function liveToolEnd(p) {
  lastLiveAt = Date.now();
  const id = p && p.id;
  if (id && !tools[id] && histTools[id]) tools[id] = histTools[id];
  toolEnd(p);
}
function liveStatus(p) {
  liveEnsureTurn();
  const s = document.createElement('div');
  s.className = 'status-chip tag text-slate-400';
  s.textContent = (p && p.label) || '';
  turnBody(liveTurn).appendChild(s);
  setFold(liveTurn, { meta: foldMetaText(liveTurn) });
  scrollDown();
}
/* Errors, notices and compaction: shared by history replay and the live stream. */
function errorCard(it) {
  const d = document.createElement('div');
  d.className = 'err-card';
  d.innerHTML =
    '<div class="flex items-center gap-2 text-[13px] text-rose-200 font-medium">' +
    '<i data-lucide="triangle-alert" class="w-4 h-4 text-rose-400 shrink-0"></i>' + esc(it.title || 'Error') + '</div>' +
    '<div class="text-[13px] text-rose-100/90 mt-1 whitespace-pre-wrap break-words select-text">' + esc(it.message || '') + '</div>' +
    (it.meta ? '<div class="tag text-rose-300/70 mt-1.5">' + esc(it.meta) + '</div>' : '');
  return d;
}
function noticeChip(it) {
  const d = document.createElement('div');
  d.className = 'notice ' + ({ warn: 'warn', ok: 'ok', error: 'error' }[it.tone] || 'info');
  d.innerHTML = '<i data-lucide="' + escAttr(it.icon || 'info') + '" class="w-3 h-3 shrink-0"></i>' +
    '<span class="shrink-0">' + esc(it.label || '') + '</span>' +
    (it.detail ? '<span class="opacity-70 truncate">' + esc(it.detail) + '</span>' : '');
  if (it.detail) d.title = it.detail;
  return d;
}
function eventCard(it) {
  const d = document.createElement('details');
  d.className = 'reason card rounded-xl';
  d.innerHTML =
    '<summary class="px-3.5 py-2.5 flex items-center gap-2 text-[12px] font-mono text-slate-400">' +
    '<i data-lucide="chevron-right" class="chev w-3.5 h-3.5"></i>' +
    '<i data-lucide="' + escAttr(it.icon || 'activity') + '" class="w-3.5 h-3.5 text-cyan-300"></i>' +
    '<span class="text-cyan-200 shrink-0">' + esc(it.label || 'Event') + '</span>' +
    (it.detail ? '<span class="text-slate-500 truncate">' + esc(it.detail) + '</span>' : '') +
    '</summary>' +
    (it.detail ? '<div class="reason-body prose-f prose-r px-3.5 pb-3.5 whitespace-pre-wrap">' +
      esc(it.detail) + '</div>' : '');
  return d;
}
function compactionCard(it) {
  const det = document.createElement('details');
  det.className = 'reason card rounded-xl';
  det.innerHTML =
    '<summary class="px-3.5 py-2.5 flex items-center gap-2 text-[12px] font-mono text-slate-400">' +
    '<i data-lucide="chevron-right" class="chev w-3.5 h-3.5"></i>' +
    '<i data-lucide="archive" class="w-3.5 h-3.5 text-amber-300"></i>' +
    '<span class="text-amber-200 c-lbl shrink-0">context compacted</span>' +
    '<span class="text-slate-500 truncate c-meta">' + esc(it.meta || '') + '</span></summary>' +
    '<div class="reason-body prose-f prose-r px-3.5 pb-3.5">' + fmt(it.summary || '') + '</div>';
  return det;
}
function itemNode(it) {
  if (it.kind === 'error') return errorCard(it);
  if (it.kind === 'compaction') return compactionCard(it);
  if (it.kind === 'event') return eventCard(it);
  return noticeChip(it);
}
function appendTurnItem(turn, node, item) {
  const body = turnBody(turn);
  const label = String((item && item.label) || '');
  if (/^(Caught up from|Restored conversation context)\b/.test(label)) {
    body.insertBefore(node, body.firstChild);
  } else {
    const seq = Number(item && item.seq) || 0;
    let placed = false;
    if (seq) {
      node.dataset.seq = String(seq);
      for (const child of body.children) {
        if (Number(child.dataset.seq || 0) > seq) { body.insertBefore(node, child); placed = true; break; }
      }
    }
    // Two waits can raise the same notice; keep one, at its first position.
    if (!placed && item && node.classList.contains('notice')) {
      const text = String((item.label || '') + (item.detail || ''));
      node.dataset.notice = text;
      const last = body.lastElementChild;
      if (last && last.classList.contains('notice') && (last.dataset.notice || '') === text) placed = true;
    }
    if (!placed) body.appendChild(node);
  }
  if (node.classList && node.classList.contains('err-card')) {
    setFold(turn, { tone: 'error', label: 'Failed', meta: foldMetaText(turn) });
  } else {
    setFold(turn, { meta: foldMetaText(turn) });
  }
}
function liveItem(p) {
  if (!p) return;
  liveEnsureTurn();
  // A failed turn has no answer: fold its narration before the error shows.
  if (p.kind === 'error') liveFoldText();
  appendTurnItem(liveTurn, itemNode(p), p);
  lastLiveAt = Date.now();
  if (window.lucide) lucide.createIcons();
  scrollDown();
}
let liveCompact = null, liveCompactRaw = '';
function liveCompaction(p) {
  p = p || {};
  if (p.phase === 'start') {
    liveEnsureTurn(); liveTouch('Compacting context');
    liveCompact = compactionCard({ meta: p.reason || '' }); liveCompactRaw = '';
    liveCompact.querySelector('.c-lbl').textContent = 'compacting context\u2026';
    turnBody(liveTurn).appendChild(liveCompact);
    if (window.lucide) lucide.createIcons();
    scrollDown();
  } else if (p.phase === 'delta') {
    if (!liveCompact) return;
    liveTouch('Compacting context');
    liveCompactRaw += p.delta || '';
    liveCompact.querySelector('.reason-body').innerHTML = fmt(liveCompactRaw);
    scrollDown();
  } else {
    const it = p.item || {};
    if (p.phase === 'end' && liveCompact) {
      liveCompact.querySelector('.c-lbl').textContent = 'context compacted';
      liveCompact.querySelector('.c-meta').textContent = it.meta || '';
      liveCompact.querySelector('.reason-body').innerHTML = fmt(it.summary || liveCompactRaw);
    } else {
      if (liveCompact) liveCompact.remove();
      liveItem(it);
    }
    liveCompact = null; liveCompactRaw = '';
    liveTouch();
  }
}
let lastRetry = '';
function liveRetry(p) {
  p = p || {};
  const label = 'Retrying' + (p.attempt ? ' (attempt ' + p.attempt + ')' : '');
  liveTouch(label + (p.wait ? ' in ' + p.wait + 's' : ''));
  const key = label + '|' + (p.message || '');
  if (key === lastRetry) return;
  lastRetry = key;
  liveItem({ kind: 'notice', tone: 'warn', icon: 'refresh-cw', label, detail: p.message || '' });
}
let connDown = false;
function liveConn(p) {
  p = p || {};
  if (!p.up) {
    if (connDown) return;
    connDown = true;
    if (liveActive) liveTouch('Reconnecting to OpenCode');
    liveItem({ kind: 'notice', tone: 'warn', icon: 'wifi-off',
               label: 'Lost connection to OpenCode \u00b7 reconnecting', detail: p.detail || '' });
    return;
  }
  if (!connDown) return;
  connDown = false;
  if (loaderNote) loaderNote = '';
  liveEnsureTurn();
  const n = noticeChip({ kind: 'notice', tone: 'info', icon: 'wifi', label: 'Reconnected',
                         detail: 'output from the outage may be missing' });
  const sid = transcriptSession, title = curSession && curSession.title;
  if (sid) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = 'Refresh';
    b.addEventListener('click', () => openProjectSession(sid, title));
    n.appendChild(b);
  }
  turnBody(liveTurn).appendChild(n);
  setFold(liveTurn, { meta: foldMetaText(liveTurn) });
  if (window.lucide) lucide.createIcons();
  scrollDown();
}

/* Model widget: the model the next turn will use. Code mode follows the
   OpenCode session (or the Copilot/Codex pick), and chat/plan/work follow the
   active brain's chain, so the panel never shows a model that cannot run. */
/* ---------- code backend (OpenCode / Copilot / Codex) ---------- */
var CB = { backend: 'opencode', folder: '', workdir: '', copilot_model: 'auto', copilot: {}, codex_model: '', codex: {}, busy: false };
var cpLast = null, cpModels = null, cxLast = null, cxModels = null;
function cxName(id) {
  if (!id) return 'Default';
  const m = (cxModels || []).find((x) => x.id === id);
  return m ? (m.name || m.id) : id;
}
const BACKEND_LABEL = { opencode: 'OpenCode', copilot: 'Copilot', codex: 'Codex' };
function cpName(id) {
  if (!id || id === 'auto') return 'Auto';
  const m = (cpModels || []).find((x) => x.id === id);
  return m ? (m.name || m.id) : id;
}
function backendDesc() { return CB.backend === 'copilot' ? 'GitHub Copilot' : CB.backend === 'codex' ? 'OpenAI Codex' : 'OpenCode subprocess'; }
function shortPath(p) { return String(p || '').replace(/^\/Users\/[^/]+/, '~'); }
function renderBackendChip() {
  const chip = $('backendChip'); if (!chip) return;
  const code = mode === 'code';
  chip.classList.toggle('hidden', !code); chip.classList.toggle('flex', code);
  const base = (CB.folder || CB.workdir || '').split('/').filter(Boolean).pop();
  $('backendTxt').textContent = (BACKEND_LABEL[CB.backend] || 'OpenCode') + (base ? ' \u00b7 ' + base : '');
  chip.title = backendDesc() + (CB.folder || CB.workdir ? ' in ' + shortPath(CB.folder || CB.workdir) : '') + ' \u2014 click to change';
  if (!$('backendPop').classList.contains('hidden')) renderBackendPop();
}
function renderBackendPop() {
  const pop = $('backendPop'), cp = CB.backend === 'copilot', cx = CB.backend === 'codex', st = CB.copilot || {}, xt = CB.codex || {};
  const opt = (id, ico, name, sub) => '<button type="button" role="radio" aria-checked="' + (CB.backend === id) + '" class="cb-opt ' + (CB.backend === id ? 'on' : '') + '" onclick="pickBackend(\'' + id + '\')"><i data-lucide="' + ico + '" class="w-3.5 h-3.5 shrink-0"></i><span class="flex-1 min-w-0"><span class="block">' + name + '</span><span class="block text-[11px] text-slate-500 truncate">' + esc(sub) + '</span></span>' + (CB.backend === id ? '<i data-lucide="check" class="w-3.5 h-3.5"></i>' : '') + '</button>';
  let cpSub = 'GitHub Copilot SDK';
  if (st.available === false) cpSub = 'SDK not installed (pip install github-copilot-sdk)';
  else if (st.error) cpSub = st.error;
  else if (st.login) cpSub = 'signed in as ' + st.login;
  else if (st.state) cpSub = st.state;
  let cxSub = 'OpenAI Codex app-server';
  if (xt.available === false) cxSub = 'CLI not found (npm i -g @openai/codex)';
  else if (xt.error) cxSub = xt.error;
  else if (xt.state && xt.state !== 'idle') cxSub = xt.state;
  if (!xt.error && xt.available !== false && xt.account) cxSub = 'account ' + xt.account + (xt.state && xt.state !== 'idle' ? ' \u00b7 ' + xt.state : '');
  let html = '<div class="text-[10px] uppercase tracking-[.18em] text-slate-500 px-1">Code backend</div><div class="space-y-1" role="radiogroup">' +
    opt('opencode', 'terminal-square', 'OpenCode', 'opencode subprocess') + opt('copilot', 'bot', 'Copilot', cpSub) + opt('codex', 'sparkles', 'Codex', cxSub) + '</div>';
  const where = CB.folder || CB.workdir || '';
  html += '<div><div class="text-[10px] uppercase tracking-[.18em] text-slate-500 px-1 mb-1">Project folder</div><div class="flex items-center gap-2 px-1"><i data-lucide="folder" class="w-3.5 h-3.5 text-slate-400 shrink-0"></i><span class="flex-1 min-w-0 truncate text-[12.5px] text-slate-300" title="' + esc(where) + '">' + esc(shortPath(where) || 'not set') + (CB.folder ? '' : ' <span class="text-slate-500">(launch dir)</span>') + '</span><button type="button" class="text-[11.5px] text-cyan-300 hover:text-cyan-200" onclick="pickCodeFolder()">Change\u2026</button></div></div>';
  if (cp) {
    const list = [{ id: 'auto', name: 'Auto' }].concat((cpModels || []).filter((m) => m.id !== 'auto'));
    html += '<div><div class="text-[10px] uppercase tracking-[.18em] text-slate-500 px-1 mb-1">Copilot model \u00b7 next turn</div>';
    if (cpModels === null) html += '<div class="text-[12px] text-slate-500 px-1">loading models\u2026</div>';
    html += '<div class="max-h-40 overflow-y-auto space-y-0.5">' + list.map((m) => '<button type="button" class="cb-opt ' + ((CB.copilot_model || 'auto') === m.id ? 'on' : '') + '" onclick="pickCopilotModel(\'' + esc(m.id).replace(/'/g, '&#39;') + '\')"><span class="flex-1 min-w-0 truncate">' + esc(m.name || m.id) + '</span>' + (m.context ? '<span class="text-[10.5px] text-slate-500">' + Math.round(m.context / 1000) + 'k</span>' : '') + '</button>').join('') + '</div></div>';
  }
  if (cx) {
    const list = [{ id: '', name: 'Default' }].concat(cxModels || []);
    html += '<div><div class="text-[10px] uppercase tracking-[.18em] text-slate-500 px-1 mb-1">Codex model \u00b7 next turn</div>';
    if (cxModels === null) html += '<div class="text-[12px] text-slate-500 px-1">loading models\u2026</div>';
    html += '<div class="max-h-40 overflow-y-auto space-y-0.5">' + list.map((m) => '<button type="button" class="cb-opt ' + ((CB.codex_model || '') === m.id ? 'on' : '') + '" onclick="pickCodexModel(\'' + esc(m.id).replace(/'/g, '&#39;') + '\')"><span class="flex-1 min-w-0 truncate">' + esc(m.name || m.id) + '</span></button>').join('') + '</div></div>';
  }
  if (CB.busy) html += '<div class="text-[11.5px] text-amber-300/90 px-1">A turn is running \u2014 changes apply to the next turn.</div>';
  pop.innerHTML = html;
  if (window.lucide) lucide.createIcons();
}
function applyBackend(d) {
  if (!d) return;
  const was = CB.backend;
  Object.assign(CB, d);
  renderBackendChip(); renderModel();
  if (mode === 'code' && CB.backend !== was) refreshTools();
  if (mode === 'code') $('modeDesc').textContent = MODES[mode].desc + ' \u00b7 ' + backendDesc();
}
async function loadBackend() { applyBackend(await bridgeCall('get_code_backend')); }
async function loadCodexModels() {
  const r = await bridgeCall('codex_models');
  if (!r) { cxModels = cxModels || []; return; }
  cxModels = r.models || [];
  if (r.error) CB.codex = Object.assign({}, CB.codex, { error: r.error });
  if (!$('backendPop').classList.contains('hidden')) renderBackendPop();
  renderModel();
}
async function loadCopilotModels() {
  const r = await bridgeCall('copilot_models');
  if (!r) { cpModels = cpModels || []; return; }
  cpModels = r.models || [];
  if (r.login) CB.copilot = Object.assign({}, CB.copilot, { login: r.login });
  if (r.error) CB.copilot = Object.assign({}, CB.copilot, { error: r.error });
  if (!$('backendPop').classList.contains('hidden')) renderBackendPop();
  renderModel();
}
function toggleBackendPop(force) {
  const pop = $('backendPop'), show = force != null ? force : pop.classList.contains('hidden');
  if (show) { closePalette && closePalette(); renderBackendPop(); if (CB.backend === 'copilot' && cpModels === null) loadCopilotModels(); if (CB.backend === 'codex' && cxModels === null) loadCodexModels(); }
  pop.classList.toggle('hidden', !show);
  $('backendChip').setAttribute('aria-expanded', String(show));
}
async function pickBackend(b) {
  if (b === CB.backend) return;
  const r = await bridgeCall('set_code_backend', b);
  if (r && r.ok === false) { log('backend: ' + (r.error || 'could not switch'), 'rose'); return; }
  applyBackend(r || { backend: b });
  if (b === 'copilot' && cpModels === null) loadCopilotModels();
  if (b === 'codex' && cxModels === null) loadCodexModels();
  renderBackendPop();
}
async function pickCopilotModel(id) {
  const r = await bridgeCall('set_copilot_model', id);
  if (r && r.ok === false) { log('copilot model: ' + (r.error || 'failed'), 'rose'); return; }
  CB.copilot_model = id; renderBackendPop(); renderModel();
}
async function pickCodexModel(id) {
  const r = await bridgeCall('set_codex_model', id);
  if (r && r.ok === false) { log('codex model: ' + (r.error || 'failed'), 'rose'); return; }
  CB.codex_model = id; renderBackendPop(); renderModel();
}
async function setCodeFolder(path, quiet) {
  if (!path) return;
  const r = await bridgeCall('set_code_folder', path);
  if (r && r.error) { applyBackend(r); return; }
  applyBackend(r || { folder: path });
}
function useProjectFolder(path) { if (path && path !== CB.folder) setCodeFolder(path, true); }
function pickCodeFolder() {
  toggleBackendPop(false);
  if (fx.open) return;
  fx.pick = (dir) => setCodeFolder(dir);
  const layer = $('fileDialog');
  layer.classList.add('pick'); layer.setAttribute('aria-label', 'Choose project folder');
  openFileDialog(CB.folder || CB.workdir || '');
}
document.addEventListener('mousedown', (e) => {
  const pop = $('backendPop');
  if (!pop || pop.classList.contains('hidden')) return;
  if (pop.contains(e.target) || $('backendChip').contains(e.target)) return;
  toggleBackendPop(false);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('backendPop').classList.contains('hidden')) { e.stopPropagation(); toggleBackendPop(false); $('backendChip').focus(); }
}, true);

let ocModel = null, ocServer = '';
let brainInfo = null;   // { mode, brain, label, srv, ... } from Python
const modelName = (m) => (m && m.id ? [m.provider, m.id, m.variant].filter(Boolean).join(' \u00b7 ') : '');

/* Ask Python which model the next turn will use in this mode, so the panel
   tracks the brain's chain instead of a fixed default. Re-run on a mode change,
   on a brain rotation, and once the bridge is up. */
async function refreshModelInfo() {
  if (!HAS_PY()) { renderModel(); return; }
  const want = mode;
  let r = null;
  try { r = await bridgeCall('model_info', want); } catch (e) { r = null; }
  if (r && r.mode === want) brainInfo = r;
  else if (!brainInfo || brainInfo.mode !== want) brainInfo = null;
  renderModel();
}

function renderModel() {
  const lbl = $('modelLabel'), note = $('modelNote');
  // The selected backend wins: an opened session's OpenCode model only
  // applies when OpenCode will run the next turn.
  if (mode === 'code' && CB.backend === 'copilot') {
    const next = cpName(CB.copilot_model || 'auto'), last = cpLast && cpLast.name;
    lbl.textContent = 'Copilot \u00b7 ' + next;
    lbl.title = 'Model for the next turn: ' + next;
    const bits = [];
    if (last && last !== next) bits.push('last turn ran on ' + last);
    if (CB.folder) bits.push(CB.folder.split('/').pop() + ' folder');
    note.textContent = bits.join(' \u00b7 ');
    note.classList.toggle('hidden', !bits.length);
    const st = CB.copilot || {};
    $('srvTxt').textContent = 'GitHub Copilot' + (st.login ? ' \u00b7 ' + st.login : st.state && st.state !== 'ready' ? ' \u00b7 ' + st.state : '');
    return;
  }
  if (mode === 'code' && CB.backend === 'codex') {
    const next = cxName(CB.codex_model || ''), last = cxLast && cxLast.name;
    lbl.textContent = 'Codex \u00b7 ' + next;
    lbl.title = 'Model for the next turn: ' + next;
    const bits = [];
    if (last && (CB.codex_model ? last !== next : false)) bits.push('last turn ran on ' + last);
    else if (last && !CB.codex_model) bits.push('running ' + last);
    if (CB.folder) bits.push(CB.folder.split('/').pop() + ' folder');
    note.textContent = bits.join(' \u00b7 ');
    note.classList.toggle('hidden', !bits.length);
    const st = CB.codex || {};
    $('srvTxt').textContent = 'OpenAI Codex' + (st.account ? ' \u00b7 ' + st.account : '') + (st.state && st.state !== 'ready' ? ' \u00b7 ' + st.state : '');
    return;
  }
  if (!ocModel && mode === 'code') {
    // OpenCode before its first turn: the configured model, not a local one.
    const id = (brainInfo && brainInfo.mode === 'code' && brainInfo.opencode) || '';
    lbl.textContent = 'OpenCode \u00b7 ' + (id || 'default model');
    lbl.title = 'Model for the next turn: ' + (id || 'the OpenCode default');
    note.classList.add('hidden'); note.textContent = '';
    $('srvTxt').textContent = ocServer ? ocServer.replace(/^https?:\/\//, '') : 'OpenCode';
    return;
  }
  if (ocModel && mode === 'code') {
    // Freeda passes `--model` each turn, so its pick beats the session's own.
    const forced = brainInfo && brainInfo.mode === 'code' && brainInfo.opencode;
    const fm = forced ? { provider: forced.split('/')[0], id: forced.split('/').slice(1).join('/') } : null;
    const next = fm || ocModel.selected || ocModel.last, name = modelName(next) || 'default model';
    lbl.textContent = 'OpenCode \u00b7 ' + name;
    lbl.title = 'Model for the next turn: ' + name;
    const bits = [];
    if (ocModel.agent) bits.push(ocModel.agent + ' agent');
    if (ocModel.last && next && modelName(ocModel.last) !== modelName(next)) bits.push('last turn ran on ' + modelName(ocModel.last));
    note.textContent = bits.join(' \u00b7 ');
    note.classList.toggle('hidden', !bits.length);
    if (ocServer) $('srvTxt').textContent = ocServer.replace(/^https?:\/\//, '');
    return;
  }
  // chat / plan / work: the chain head of the brain that serves this mode, so
  // a rotation or a chain-head change shows up before the next turn runs.
  if (brainInfo && brainInfo.mode === mode && brainInfo.label) {
    lbl.textContent = brainInfo.label;
    lbl.title = 'Model for the next turn: ' + brainInfo.label;
    const bits = brainInfo.brain ? [brainInfo.brain + ' brain'] : [];
    note.textContent = bits.join(' \u00b7 ');
    note.classList.toggle('hidden', !bits.length);
    $('srvTxt').textContent = brainInfo.srv || '\u2014';
    return;
  }
  const failed = brainInfo && brainInfo.error;
  lbl.textContent = failed ? 'model unavailable' : 'Reading model\u2026';
  lbl.title = failed ? String(brainInfo.error) : '';
  note.classList.add('hidden'); note.textContent = '';
  $('srvTxt').textContent = '\u2014';
}
function setOcModel(m, server) { ocModel = m ? Object.assign({}, m) : null; ocServer = server || ''; renderModel(); }

/* Terminal mode is its own device mode, so it gets its own widget: the model
   chain it will run and the tools it will get, without moving this window. */
function renderTerminal(info) {
  if (!info || !info.mode) return;
  const model = $('terminalModel'), srv = $('terminalSrv'), tools = $('terminalTools');
  if (model) {
    model.textContent = info.model_label || info.label || 'Terminal Mode';
    model.title = 'Model for the next terminal turn';
  }
  if (tools) tools.textContent = (info.tools || 0) + ' tools · ' + (info.brain || 'terminal') + ' brain';
  if (srv) srv.textContent = info.srv ? String(info.srv).replace(/^https?:\/\//, '') : '';
  const rows = (info.chain || []).map((c) => {
    const on = c.available !== false;
    return '<button type="button" class="w-full text-left px-2 py-1 rounded-md border ' +
      (on ? 'border-cyan-400/20 bg-cyan-400/10 text-cyan-200'
          : 'border-amber-400/20 bg-amber-400/10 text-amber-200') +
      ' font-mono text-[10.5px] truncate" data-provider="' + escAttr(c.provider) +
      '" data-model="' + escAttr(c.model) + '" title="' +
      escAttr(on ? 'Use this model' : 'Cooling down for ' + c.cooldown_s + 's') + '">' +
      esc(c.label || (c.provider + '/' + c.model)) + (on ? '' : ' · ' + c.cooldown_s + 's') +
      '</button>';
  }).join('');
  const chain = $('terminalChain');
  if (chain) {
    chain.innerHTML = rows || '<p class="tag">No terminal chain configured.</p>';
    chain.querySelectorAll('button[data-provider]').forEach((b) => {
      b.onclick = () => setTerminalBrain(b.dataset.provider, b.dataset.model);
    });
  }
  const status = $('terminalStatus');
  if (status) {
    status.textContent = info.error || '';
    status.classList.toggle('hidden', !info.error);
  }
}
async function refreshTerminal() {
  if (!HAS_PY() || typeof window.pywebview.api.terminal_info !== 'function') return;
  let info = null;
  try { info = await window.pywebview.api.terminal_info(); } catch (e) { info = null; }
  renderTerminal(info);
}
async function setTerminalBrain(provider, model) {
  const status = $('terminalStatus');
  if (status) { status.textContent = 'Saving...'; status.classList.remove('hidden'); }
  const r = await bridgeCall('set_terminal_brain', provider, model);
  if (r && r.ok) { renderTerminal(r); log('terminal brain -> ' + provider + '/' + model); }
  else if (status) status.textContent = (r && r.error) || 'Could not set the terminal model';
}
async function resetTerminalBrain() {
  const r = await bridgeCall('reset_terminal_brain');
  renderTerminal(r);
  log('terminal brain cooldowns cleared');
}
document.addEventListener('DOMContentLoaded', () => {
  const button = $('terminalReset');
  if (button) button.onclick = resetTerminalBrain;
});
function liveModel(p) {
  p = p || {};
  if (!ocModel) ocModel = {};
  if (p.selected) ocModel.selected = p.selected;
  if (p.last) {
    // A step running on a new model means that model is now the selection.
    if (!ocModel.selected || modelName(ocModel.last) === modelName(ocModel.selected)) ocModel.selected = p.last;
    ocModel.last = p.last;
  }
  if (p.agent) ocModel.agent = p.agent;
  renderModel();
}

function liveIdle() {
  if (liveTurn) {
    liveTurn.querySelectorAll('.card-bot.caret').forEach((el) => el.classList.remove('caret'));
  }
  // The turn is done: the last text part stays as the visible answer. Mark
  // every part final so a stray delta cannot rewrite a finished bubble.
  Object.values(liveParts).forEach((s) => { if (s && s.kind === 'text') s.final = true; });
  liveTurn = null; liveActive = false; loaderNote = ''; syncLoader();
  if (window.lucide) lucide.createIcons();
}

/* ---------- Sessions (sidebar list + transcript replay) ---------- */
let curSession = null;
const WELCOME_HTML = (() => { const w = $('welcome'); return w ? w.outerHTML : ''; })();
const escAttr = (s) => esc(s).replace(/"/g, '&quot;');

function setSessionData(d) {
  curSession = d || null;
  const h = $('sessionTitle');
  if (h) h.textContent = d && d.title ? d.title : 'New session';
}

function renderSessions(list) {
  const box = $('recentChats'); if (!box) return;
  if (!list || !list.length) {
    box.innerHTML = '<p class="tag px-2 py-1">No saved sessions yet.</p>';
    if (window.lucide) lucide.createIcons();
    return;
  }
  box.innerHTML = list.map((s) => {
    const on = !!(s.active || (curSession && curSession.name === s.name));
    return '<div class="w-full p-3 rounded-xl flex items-start gap-3 group ' +
      (on ? 'bg-blue-500/15 border border-cyan-400/30' : 'hover:bg-white/5 border border-transparent') + '" ' +
      '>' +
      '<button type="button" data-name="' + escAttr(s.name) + '" onclick="openSession(this.dataset.name)" ' +
      'class="flex-1 min-w-0 text-left flex items-start gap-3" title="' + escAttr(s.preview || s.title) + '">' +
      '<i data-lucide="' + (s.rotated ? 'archive' : 'message-square') + '" class="w-4 h-4 mt-0.5 shrink-0 ' +
      (on ? 'text-cyan-300' : 'text-slate-500 group-hover:text-cyan-300') + '"></i>' +
      '<span class="flex-1 min-w-0"><span class="block text-[13px] truncate ' +
      (on ? 'font-medium text-white' : 'text-slate-200') + '">' + esc(s.title) + '</span>' +
      '<span class="tag block truncate mt-0.5">' + esc(s.subtitle) + '</span></span>' +
      '<span class="tag rowage ' + (on ? 'text-cyan-300' : '') + '">' + esc(s.age) + '</span></button>' +
      '<span class="rowact shrink-0 -my-1"><button type="button" data-name="' + escAttr(s.name) +
      '" data-title="' + escAttr(s.title) + '" title="Delete chat session" aria-label="Delete chat session" ' +
      'onclick="deleteChatSession(this.dataset.name, this.dataset.title)"><i data-lucide="trash-2"></i></button></span></div>';
  }).join('');
  if (window.lucide) lucide.createIcons();
}

function refreshSessions() {
  return bridgeCall('list_sessions').then((list) => {
    list = list || [];
    renderSessions(list);
    // A fresh conversation has no title until the model names it; adopt the
    // active row once it appears so the header follows along.
    if (!curSession) {
      const on = list.find((s) => s.active);
      if (on) setSessionData(on);
    }
    return list;
  }).catch(() => {});
}

function renderProjects(data) {
  const box = $('recentProjects'); if (!box) return;
  if (!data || !data.ok) {
    box.innerHTML = '<p class="tag px-2 py-1 text-amber-300">' +
      esc((data && data.error) || 'OpenCode project service is unavailable.') + '</p>';
    if (window.lucide) lucide.createIcons();
    return;
  }
  const list = data.projects || [];
  projectRoots = list.filter((p) => p.path).map((p) => ({ name: p.name, path: p.path }));
  if (!list.length) {
    box.innerHTML = '<p class="tag px-2 py-1">No OpenCode projects found.</p>';
    if (window.lucide) lucide.createIcons();
    return;
  }
  list.forEach((p) => {
    projectPaths[p.id] = p.path || '';
    // One folder can map to several OpenCode project ids; ask for all of them
    // so the folder's sessions are complete.
    projectIds[p.id] = (p.ids && p.ids.length ? p.ids.join(',') : p.id);
  });
  box.innerHTML = list.map((p) =>
    '<div role="button" tabindex="0" data-id="' + escAttr(p.id) + '" onclick="openProject(this.dataset.id)" ' +
      'onkeydown="if(event.key===\'Enter\'&&event.target===this)openProject(this.dataset.id)" ' +
      'class="w-full text-left p-3 rounded-xl card hover:border-cyan-400/40 transition-colors cursor-pointer">' +
      '<div class="flex items-center justify-between gap-2">' +
        '<div class="display text-[13px] font-medium text-cyan-200 truncate">' + esc(p.name) + '</div>' +
        (p.current ? '<span class="tag text-cyan-300 shrink-0">Current</span>' : '') +
      '</div>' +
      '<p class="text-[11px] text-slate-400 mt-1 break-all">' + esc(p.path || 'Path unavailable') + '</p>' +
      (p.vcs ? '<p class="tag mt-1">' + esc(p.vcs) + '</p>' : '') +
      (p.path ? '<div class="flex gap-1.5 mt-2">' +
        '<button type="button" class="cardact" data-path="' + escAttr(p.path) + '" title="Open this project in Freeda Code" ' +
          'onclick="event.stopPropagation();openIDE(this.dataset.path)"><i data-lucide="code-2"></i>Open in IDE</button>' +
        '<button type="button" class="cardact" data-path="' + escAttr(p.path) + '" title="Browse this project\'s files" ' +
          'onclick="event.stopPropagation();openFileDialog(this.dataset.path)"><i data-lucide="folder-open"></i>Files</button>' +
      '</div>' : '') +
    '</div>'
  ).join('');
  if (window.lucide) lucide.createIcons();
}

function refreshProjects() {
  return bridgeCall('list_projects').then(renderProjects).catch((error) => {
    renderProjects({ ok: false, error: String(error || 'Could not load OpenCode projects.') });
  });
}

function openProject(id) {
  if (!id) return;
  curProject = id;
  useProjectFolder(projectPaths[id]);
  const box = $('recentProjects');
  if (box) box.innerHTML = '<p class="tag px-2 py-1">Loading sessions&hellip;</p>';
  bridgeCall('list_project_sessions', projectIds[id] || id, projectPaths[id] || '').then(renderProjectSessions).catch((error) => {
    renderProjectSessions({ ok: false, error: String(error || 'Could not load OpenCode sessions.') });
  });
}

function renderProjectSessions(data) {
  const box = $('recentProjects'); if (!box) return;
  const back = '<button onclick="refreshProjects()" class="w-full text-left px-2 py-1.5 tag hover:text-cyan-200 flex items-center gap-1.5">' +
    '<i data-lucide="arrow-left" class="w-3.5 h-3.5"></i>All projects</button>';
  if (!data || !data.ok) {
    box.innerHTML = back + '<p class="tag px-2 py-1 text-amber-300">' +
      esc((data && data.error) || 'OpenCode sessions are unavailable.') + '</p>';
    if (window.lucide) lucide.createIcons();
    return;
  }
  const list = data.sessions || [];
  if (!list.length) {
    box.innerHTML = back + '<p class="tag px-2 py-1">No sessions in this project yet.</p>';
    if (window.lucide) lucide.createIcons();
    return;
  }
  const projPath = projectPaths[curProject] || '';
  box.innerHTML = back + list.map((s) => {
    const dir = s.directory || projPath;
    const conv = s.kind === 'conversation';
    const icon = conv ? 'messages-square' : ((s.backends || []).length > 1 ? 'messages-square' : 'message-square');
    return '<div role="button" tabindex="0" data-id="' + escAttr(s.id) + '" data-title="' + escAttr(s.title || '') + '" onclick="openProjectSession(this.dataset.id, this.dataset.title)" ' +
      'onkeydown="if(event.key===\'Enter\'&&event.target===this)openProjectSession(this.dataset.id, this.dataset.title)" ' +
      'class="w-full text-left p-3 rounded-xl flex items-start gap-3 group hover:bg-white/5 border border-transparent cursor-pointer" ' +
      'title="' + escAttr(s.title || '') + '">' +
      '<i data-lucide="' + icon + '" class="w-4 h-4 mt-0.5 shrink-0 text-slate-500 group-hover:text-cyan-300"></i>' +
      '<div class="flex-1 min-w-0"><div class="text-[13px] truncate text-slate-200">' + esc(s.title) + '</div>' +
      '<div class="tag truncate mt-0.5">' + esc(s.subtitle || '') + '</div></div>' +
      '<span class="tag shrink-0 rowage">' + esc(s.age || '') + '</span>' +
      '<span class="rowact shrink-0 -my-1">' +
        (dir ?
        '<button type="button" data-path="' + escAttr(dir) + '" data-sid="' + escAttr(conv ? '' : s.id) + '" title="' + (conv ? 'Open in IDE' : 'Open in IDE and continue this session in its chat') + '" ' +
          'onclick="event.stopPropagation();openIDE(this.dataset.path,{session:this.dataset.sid})"><i data-lucide="code-2"></i></button>' +
        '<button type="button" data-path="' + escAttr(dir) + '" title="Browse files" ' +
          'onclick="event.stopPropagation();openFileDialog(this.dataset.path)"><i data-lucide="folder-open"></i></button>' : '') +
        '<button type="button" data-id="' + escAttr(s.id) + '" data-title="' + escAttr(s.title || '') + '" ' +
          'title="' + (conv ? 'Forget conversation' : 'Delete OpenCode session') + '" aria-label="' + (conv ? 'Forget conversation' : 'Delete OpenCode session') + '" ' +
          'onclick="event.stopPropagation();deleteOpenCodeSession(this.dataset.id, this.dataset.title)"><i data-lucide="trash-2"></i></button>' +
      '</span>' +
    '</div>';
  }).join('');
  if (window.lucide) lucide.createIcons();
}

async function openProjectSession(id, title) {
  if (!id) return;
  if (busy) { log('Freeda is still working', 'amber'); return; }
  bridgeCall('unwatch_project_session');
  useProjectFolder(projectPaths[curProject]);
  liveActive = true; loaderNote = 'Opening session'; syncLoader();
  let d;
  try { d = await bridgeCall('open_project_session', id, projectPaths[curProject] || ''); }
  catch (e) { d = { ok: false, error: String((e && e.message) || e) }; }
  if (!d) { liveActive = false; loaderNote = ''; syncLoader(); return; }  // mock mode
  if (!d.ok) {
    log('open failed: ' + (d.error || 'unknown'), 'rose');
    showOpenError(id, title, d.error || 'unknown error');
    return;
  }
  const isConv = id.startsWith('conv:');
  setSessionData({ title: title || (d.session && d.session.title) || (isConv ? 'Code conversation' : 'OpenCode session') });
  renderTranscript(d);
  setOcModel(d.model, d.server);
  // The next prompt continues this session (on either backend); the folder
  // may have changed with it, so refresh the backend chip.
  bridgeCall('get_code_backend').then((r) => { if (r) { applyBackend(r); renderBackendPop(); } });
  // Tail the event stream so a running session keeps filling in live.
  if (!isConv) bridgeCall('watch_project_session', id);
  // The gauge shows this session's last measured fill and its running totals.
  usageCur = isConv ? null : { source: 'opencode', id };
  try { FreedaBridge.setContext(d.context || 0); FreedaBridge.setTps(d.context ? d.context.tps : null); } catch (e) {}
  if (US.open) loadUsage();
  log('opencode session: ' + (title || (d.session && d.session.title) || id));
}

async function deleteOpenCodeSession(id, title) {
  const ask = String(id || '').startsWith('conv:')
    ? 'Forget "' + (title || id) + '"? Its shared history is removed from Freeda; the native agent session is kept.'
    : 'Permanently delete "' + (title || id) + '" from OpenCode? Its child sessions will also be deleted.';
  if (!id || !await confirmDialog(ask)) return;
  const result = await bridgeCall('delete_project_session', id).catch((error) => ({
    ok: false, error: String((error && error.message) || error),
  }));
  if (!result || !result.ok) {
    log('delete failed: ' + ((result && result.error) || 'unknown error'), 'rose');
    return;
  }
  if (transcriptSession === id) {
    bridgeCall('unwatch_project_session');
    newSession();
  }
  if (curProject) openProject(curProject);
  else refreshProjects();
  log('deleted OpenCode session: ' + (title || id));
}

function showOpenError(id, title, msg) {
  renderTranscript({ items: [] });
  setSessionData({ title: title || 'OpenCode session' });
  setOcModel(null);
  const card = errorCard({ title: 'Could not open this OpenCode session', message: msg,
                           meta: 'Check that OpenCode is running (opencode service status), then retry.' });
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'mt-2.5 tag px-2.5 py-1 rounded-lg border border-rose-400/40 text-rose-200 hover:bg-rose-500/15';
  b.textContent = 'Retry';
  b.addEventListener('click', () => openProjectSession(id, title));
  card.appendChild(b);
  const wrap = document.createElement('div');
  wrap.className = 'max-w-3xl mx-auto w-full';
  wrap.appendChild(card);
  stream.insertBefore(wrap, stream.firstChild);
  if (window.lucide) lucide.createIcons();
}

function historyTool(turnEl, tool) {
  const savedTurn = curTurn, savedText = curText, savedRaw = curRaw, savedTools = tools, savedReason = curReason, savedReasonRaw = curReasonRaw;
  curTurn = turnEl; curText = null; curRaw = ''; tools = {};
  toolStart({ id: tool.id, name: tool.name, args: tool.args || {},
              parent_call_id: tool.parent_call_id, agent: tool.agent,
              child_session: tool.child_session });
  const node = tools[tool.id];
  if (node && tool.id) histTools[tool.id] = node;
  toolEnd({ id: tool.id, name: tool.name, result: tool.result || '',
            error: !!tool.error, ms: null });
  curTurn = savedTurn; curText = savedText; curRaw = savedRaw; tools = savedTools; curReason = savedReason; curReasonRaw = savedReasonRaw;
}

// Transcript paging: the newest page opens immediately; older pages are
// fetched on scroll-up and prepended without moving the reading position.
let transcriptSession = '';
let transcriptCursor = 0;
let transcriptHasMore = false;
let transcriptLoading = false;
let transcriptStalled = false;  // server error: wait for a manual retry

function transcriptItemsFrag(items, opts) {
  // Build one detached fragment for a flat list of items. Turn grouping and
  // the per-item markup are identical for the newest page and for older pages,
  // so both the initial render and scroll-up reuse this.
  opts = opts || {};
  const live = opts.live !== false;
  const frag = document.createDocumentFragment();
  // Within a turn only the last assistant text is the answer. Every earlier
  // assistant text is narration: it folds into the body the way the phone's
  // fold drops its in-between text, so a reopened turn never stacks narration
  // bubbles above its final reply.
  const narrationOnly = new Set();
  let assistantAt = -1;
  (items || []).forEach((it, i) => {
    if (it.kind === 'user') { assistantAt = -1; return; }
    if (it.kind !== 'assistant') return;
    if (assistantAt >= 0) narrationOnly.add(assistantAt);
    assistantAt = i;
  });
  let turn = null;
  (items || []).forEach((it, i) => {
    if (it.kind === 'user') { frag.appendChild(userRow(it.text, ocFiles(it))); turn = null; return; }
    if (!turn) {
      const t = botTurn(); frag.appendChild(t.row); turn = t.turn;
      // History is finished work: it reads `Completed` (or the stored status),
      // with its thoughts/tools/notices behind the fold.
      turn.dataset.foldLabel = 'Completed';
      setFold(turn, { label: 'Completed', tone: 'done' });
    }
    if (it.kind === 'assistant') {
      if (narrationOnly.has(i)) {
        turnBody(turn).appendChild(answerCard(it.text));
      } else {
        const box = document.createElement('div');
        box.className = 'card card-bot prose-f rounded-2xl rounded-tl-md px-4 py-3.5 text-[14px]';
        box.dataset.rawMarkdown = it.text || '';
        box.innerHTML = fmt(it.text);
        turn.appendChild(box);
        // Seed live correlation so deltas for an in-flight part append here
        // instead of creating a duplicate bubble.
        if (live && it.key) liveParts[it.key] = { kind: 'text', raw: it.text || '', el: box, final: false };
      }
    } else if (it.kind === 'narration') {
      // A failed/stopped turn rebuilt from its journal has no answer: every
      // text part it streamed is narration and stays in the fold.
      if (String(it.text || '').trim()) turnBody(turn).appendChild(answerCard(it.text));
    } else if (it.kind === 'tool') {
      historyTool(turn, Object.assign({}, it, { id: it.id || ('h' + i) }));
    } else if (it.kind === 'reasoning') {
      const det = reasonCard(it.text, 'reasoning');
      turnBody(turn).appendChild(det);
      if (live && it.key) {
        liveParts[it.key] = { kind: 'reason', raw: it.text || '', el: det,
          body: det.querySelector('.reason-body'), preview: det.querySelector('.truncate'), final: false };
      }
    } else if (it.kind === 'error' || it.kind === 'notice' || it.kind === 'compaction' || it.kind === 'event') {
      appendTurnItem(turn, itemNode(it), it);
    } else if (it.kind === 'status') {
      // A backend/model attribution line is not a step status: it stays the chip
      // below the turn, so the fold keeps reading `Completed`/`Failed`.
      if (it.label && !it.attribution) turn.dataset.foldLabel = it.label;
      turn.appendChild(turnAttribution(turn, it.label, it.detail));
    }
    // Settle the fold after each part: history keeps its done/error tone and
    // step count even though the live tool helpers flipped it while building.
    const failed = !!turnBody(turn).querySelector('.err-card');
    setFold(turn, { label: failed ? 'Failed' : (turn.dataset.foldLabel || 'Completed'),
                    tone: failed ? 'error' : 'done',
                    meta: foldMetaText(turn) });
  });
  return frag;
}

function renderMoreBanner() {
  const old = $('transcriptMore'); if (old) old.remove();
  if (!transcriptHasMore || !transcriptSession) return;
  const b = document.createElement('button');
  b.id = 'transcriptMore';
  b.type = 'button';
  b.className = 'tag max-w-4xl w-full mx-auto text-center text-slate-400 hover:text-slate-200 cursor-pointer';
  b.innerHTML = transcriptLoading
    ? '<span class="dots">loading earlier turns</span>'
    : '<i data-lucide="chevrons-up" class="inline w-3 h-3"></i> ' +
      (transcriptSession.startsWith('conv:') ? 'load previous conversation' : 'earlier turns');
  b.addEventListener('click', loadOlderTranscript);
  stream.insertBefore(b, stream.firstChild);
  if (window.lucide) lucide.createIcons();
}

async function loadOlderTranscript() {
  if (transcriptLoading || !transcriptHasMore || !transcriptSession) return;
  transcriptStalled = false;
  transcriptLoading = true;
  renderMoreBanner();
  let d;
  try { d = await bridgeCall('load_transcript_page', transcriptSession, transcriptCursor); }
  catch (e) { d = { ok: false, error: String((e && e.message) || e) }; }
  transcriptLoading = false;
  if (d && !d.ok) transcriptStalled = true;
  if (!d || !d.ok) {
    log('earlier turns failed: ' + ((d && d.error) || 'unknown'), 'rose');
    renderMoreBanner();
    return;
  }
  const anchor = $('transcriptMore');
  // Anchor the reader on a bubble that survives the merge below, so the
  // reading position holds no matter how the rows are regrouped.
  const firstRow = anchor ? anchor.nextElementSibling : stream.firstElementChild;
  const anchorEl = firstRow && firstRow.querySelector
    ? (firstRow.querySelector('.turn > *') || firstRow) : null;
  const anchorTop = anchorEl ? anchorEl.getBoundingClientRect().top : 0;

  const frag = transcriptItemsFrag(d.items, { live: false });
  // A page can begin or end mid-reply (a long assistant run has no user
  // boundary to split on). When the older page ends with a Freeda row and the
  // transcript currently starts with its continuation, fold them into one row
  // so the reply keeps a single header.
  const existing = anchor ? anchor.nextSibling : stream.firstChild;
  const tailRow = frag.lastChild;
  if (existing && tailRow && tailRow.querySelector && tailRow.querySelector('.turn') &&
      existing.querySelector && existing.querySelector('.turn')) {
    const dst = tailRow.querySelector('.turn');
    const src = existing.querySelector('.turn');
    // One turn, one fold: move the continuation's work into the destination's
    // fold body, move its reply bubbles across, and drop the second fold line
    // (keeping only the fold itself out of the direct children).
    const dstBody = dst.querySelector('.fold-body');
    const srcBody = src.querySelector('.fold-body');
    // The older page's visible reply is no longer this turn's answer once the
    // newer page's parts follow it, so fold it into the body before the newer
    // work moves across: only the turn's final response stays a bubble.
    if (dstBody) {
      for (const child of Array.from(dst.children)) {
        if (!(child.classList && child.classList.contains('card-bot'))) continue;
        const raw = child.dataset.rawMarkdown || child.textContent || '';
        if (String(raw).trim()) dstBody.appendChild(answerCard(raw));
        child.remove();
      }
    }
    if (dstBody && srcBody) {
      while (srcBody.firstChild) dstBody.appendChild(srcBody.firstChild);
    }
    for (const child of Array.from(src.children)) {
      if (child.classList && child.classList.contains('fold')) continue;
      dst.appendChild(child);
    }
    setFold(dst, { meta: foldMetaText(dst) });
    existing.remove();
  }
  stream.insertBefore(frag, anchor ? anchor.nextSibling : stream.firstChild);
  const prevCursor = transcriptCursor;
  transcriptCursor = typeof d.cursor === 'number' ? d.cursor : 0;
  // The cursor counts newest messages shown; never spin if it did not grow.
  transcriptHasMore = !!d.has_more && (d.unreachable || (transcriptCursor > prevCursor && (d.loaded_messages || 0) > 0));
  transcriptStalled = !!d.unreachable;
  if (d.unreachable) log('older history could not be read from OpenCode: ' + (d.error_detail || 'server error') + ' - click "earlier turns" to retry', 'amber');
  renderMoreBanner();
  if (window.lucide) lucide.createIcons();
  if (anchorEl) jumpScroll(stream.scrollTop + (anchorEl.getBoundingClientRect().top - anchorTop));
  log('loaded ' + (d.loaded_messages || 0) + ' earlier messages');
}

stream.addEventListener('scroll', () => {
  followTail = stream.scrollHeight - stream.scrollTop - stream.clientHeight < 80;
  updateJump();
  if (transcriptHasMore && !transcriptLoading && !transcriptStalled &&
      stream.scrollHeight > stream.clientHeight + 8 && stream.scrollTop <= 400) loadOlderTranscript();
});

function renderTranscript(d) {
  curTurn = null; curText = null; curRaw = ''; tools = {};
  liveTurn = null; liveActive = false; loaderNote = ''; syncLoader();
  liveCompact = null; liveCompactRaw = ''; lastRetry = ''; connDown = false;
  for (const k in liveParts) delete liveParts[k];
  for (const k in histTools) delete histTools[k];
  stream.innerHTML = '';
  transcriptSession = (d.session && d.session.id) || (d.name ? 'chat:' + d.name : '');
  transcriptCursor = typeof d.cursor === 'number' ? d.cursor : 0;
  transcriptHasMore = !!d.has_more;
  transcriptLoading = false;
  transcriptStalled = !!d.unreachable;
  stream.appendChild(transcriptItemsFrag(d.items, { live: true }));
  renderMoreBanner();
  curTurn = null; curText = null;
  if (window.lucide) lucide.createIcons();
  scrollDown(true);
}

async function openSession(name) {
  if (busy) { log('Freeda is still working', 'amber'); return; }
  bridgeCall('unwatch_project_session');
  const d = await bridgeCall('open_session', name);
  if (!d || !d.ok) { log('open failed: ' + ((d && d.error) || 'unknown'), 'rose'); return; }
  setSessionData(d);
  renderTranscript(d);
  setOcModel(null);
  usageCur = d.id ? { source: 'freeda', id: d.id } : null;
  if (US.open) loadUsage();
  // Restore the Context window gauge and the throughput chip from the last
  // turn the session stored (falling back to a transcript estimate for
  // transcripts written before usage was recorded).
  try {
    if (d.context) {
      FreedaBridge.setContext(d.context);
      FreedaBridge.setTps(d.context.tps);
    } else {
      FreedaBridge.setContext(0);
      FreedaBridge.setTps(null);
    }
  } catch (e) {}
  refreshSessions();
  log('session: ' + (d.title || d.name));
  if (d.warning) log('resume warning: ' + d.warning, 'amber');
}

async function deleteChatSession(name, title) {
  if (!name || !await confirmDialog('Permanently delete the chat session "' + (title || name) + '"?')) return;
  const result = await bridgeCall('delete_session', name).catch((error) => ({
    ok: false, error: String((error && error.message) || error),
  }));
  if (!result || !result.ok) {
    log('delete failed: ' + ((result && result.error) || 'unknown error'), 'rose');
    return;
  }
  if (curSession && curSession.name === name) newSession();
  await refreshSessions();
  log('deleted chat session: ' + (title || name));
}

function newSession() {
  curTurn = null; curText = null; curRaw = ''; tools = {};
  bridgeCall('unwatch_project_session');
  liveTurn = null;
  transcriptSession = ''; transcriptCursor = 0; transcriptHasMore = false; transcriptLoading = false;
  setSessionData(null);
  setOcModel(null);
  stream.innerHTML = WELCOME_HTML;
  try { ctx.used = 0; ctx.info = null; renderCtx(); FreedaBridge.setTps(null); } catch (e) {}
  usageCur = null;
  finish();
  refreshSessions();
}

/* ---------- Approval card (reusable: skill drafts today, any tool tomorrow) ---------- */
let approvalCurrent = null;
let approvalFields = [];
function showApproval(p) {
  p = p || {};
  approvalCurrent = p.id || null;
  $('approvalTitle').textContent = p.title || 'Freeda needs your approval';
  const msg = $('approvalMessage');
  msg.textContent = p.message || '';
  msg.classList.toggle('hidden', !p.message);
  const code = String(p.code || '');
  $('approvalCodeBox').classList.toggle('hidden', !code);
  $('approvalCode').textContent = code;
  $('approvalQuestion').textContent = p.question || 'Do you want me to proceed?';
  $('approvalApproveLabel').textContent = p.approve_label || 'Approve';
  $('approvalDenyLabel').textContent = p.deny_label || 'Deny';
  const opts = Array.isArray(p.options) ? p.options.filter(o => o && o.id && o.label) : [];
  const optBox = $('approvalOptions');
  optBox.innerHTML = '';
  opts.forEach(o => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'fap-btn fap-alt';
    b.textContent = o.label;
    b.addEventListener('click', () => resolveApproval(true, o.id));
    optBox.appendChild(b);
  });
  optBox.classList.toggle('hidden', !opts.length);
  renderApprovalFields(Array.isArray(p.fields) ? p.fields : []);
  const rows = Array.isArray(p.meta) ? p.meta.filter(r => r && (r.label || r.value)) : [];
  const meta = $('approvalMeta');
  meta.classList.toggle('hidden', !rows.length);
  meta.innerHTML = rows.map(r =>
    '<div class="fap-meta-item">' +
      '<span class="fap-meta-icon"><i data-lucide="' + escAttr(r.icon || 'dot') + '" class="w-5 h-5"></i></span>' +
      '<div class="overflow-hidden">' +
        '<span class="fap-meta-label">' + esc(r.label || '') + '</span>' +
        '<span class="fap-meta-value" title="' + escAttr(r.value || '') + '">' + esc(r.value || '') + '</span>' +
      '</div>' +
    '</div>').join('');
  $('approvalLayer').classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
  log('approval requested' + (p.kind ? ' (' + p.kind + ')' : ''));
}
function hideApproval() {
  $('approvalLayer').classList.add('hidden');
  const box = $('approvalFields');
  if (box) { box.innerHTML = ''; box.classList.add('hidden'); }
  approvalFields = [];
  approvalCurrent = null;
}
/* Multi-field question form: one control per field, options and/or free text. */
function renderApprovalFields(fields) {
  approvalFields = Array.isArray(fields) ? fields.filter(f => f && f.key) : [];
  const box = $('approvalFields');
  box.innerHTML = '';
  approvalFields.forEach((f) => {
    const wrap = document.createElement('div');
    wrap.className = 'fap-field';
    wrap.dataset.key = f.key;
    if (f.title) {
      const t = document.createElement('div');
      t.className = 'fap-field-title'; t.textContent = f.title;
      wrap.appendChild(t);
    }
    if (f.description) {
      const d = document.createElement('div');
      d.className = 'fap-field-desc'; d.textContent = f.description;
      wrap.appendChild(d);
    }
    const multiple = !!f.multiple || f.type === 'multiselect';
    const opts = Array.isArray(f.options) ? f.options.filter(o => o && o.value !== undefined && o.value !== null) : [];
    if (opts.length) {
      const row = document.createElement('div');
      row.className = 'fap-field-opts';
      opts.forEach((o) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'fap-opt';
        b.dataset.value = String(o.value);
        b.textContent = o.label || String(o.value);
        if (o.description) {
          const s = document.createElement('span');
          s.className = 'fap-opt-desc'; s.textContent = o.description;
          b.appendChild(s);
        }
        b.addEventListener('click', () => toggleFieldOption(wrap, b, multiple));
        row.appendChild(b);
      });
      wrap.appendChild(row);
    }
    if (f.custom || !opts.length) {
      const input = document.createElement('input');
      input.type = 'text';
      input.className = 'fap-input';
      input.placeholder = opts.length ? 'Or type your own answer' : 'Type your answer';
      input.addEventListener('input', () => { if (!multiple) clearFieldSelection(wrap); });
      wrap.appendChild(input);
    }
    box.appendChild(wrap);
  });
  box.classList.toggle('hidden', !approvalFields.length);
  if (approvalFields.length) {
    const first = box.querySelector('.fap-input');
    if (first) setTimeout(() => first.focus(), 60);
    // One question: Enter sends, matching the usual chat-input expectation.
    if (approvalFields.length === 1) {
      box.querySelectorAll('.fap-input').forEach((inp) => {
        inp.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); resolveApproval(true); }
        });
      });
    }
  }
}
function toggleFieldOption(wrap, btn, multiple) {
  if (!multiple) {
    const was = btn.classList.contains('sel');
    wrap.querySelectorAll('.fap-opt').forEach(b => b.classList.remove('sel'));
    if (!was) btn.classList.add('sel');
    const input = wrap.querySelector('.fap-input');
    if (input) input.value = '';
  } else {
    btn.classList.toggle('sel');
  }
}
function clearFieldSelection(wrap) {
  wrap.querySelectorAll('.fap-opt').forEach(b => b.classList.remove('sel'));
}
function collectApprovalAnswers() {
  const out = {};
  const box = $('approvalFields');
  approvalFields.forEach((f) => {
    let wrap = null;
    Array.prototype.forEach.call(box.children, (c) => { if (c.dataset.key === String(f.key)) wrap = c; });
    if (!wrap) return;
    const sel = Array.prototype.slice.call(wrap.querySelectorAll('.fap-opt.sel')).map(b => b.dataset.value);
    const input = wrap.querySelector('.fap-input');
    const custom = input ? (input.value || '').trim() : '';
    if (f.multiple || f.type === 'multiselect') {
      const vals = sel.slice();
      if (custom) vals.push(custom);
      if (vals.length) out[f.key] = vals;
    } else {
      const v = custom || sel[0] || '';
      if (v) out[f.key] = v;
    }
  });
  return out;
}
function resolveApproval(approved, option, answers) {
  const id = approvalCurrent;
  if (!id) { hideApproval(); return; }
  if (approved && !answers && approvalFields.length) {
    const collected = collectApprovalAnswers();
    answers = Object.keys(collected).length ? collected : null;
  }
  bridgeCall('resolve_approval', id, !!approved, option || '', answers || null);
  log(approved ? (option ? 'approval -> granted (' + option + ')' : 'approval -> granted') : 'approval -> denied', approved ? 'cyan' : 'amber');
  hideApproval();
}
function copyApprovalCode() {
  const el = $('approvalCode');
  const text = el ? el.textContent : '';
  if (!text) return;
  try {
    navigator.clipboard.writeText(text);
    log('approval details copied');
  } catch (e) { log('copy failed: ' + e, 'rose'); }
}
document.addEventListener('keydown', (e) => {
  const layer = $('approvalLayer');
  if (e.key === 'Escape' && layer && !layer.classList.contains('hidden')) {
    e.preventDefault();
    resolveApproval(false);
  }
});

/* ---------- Bridge surface (called from Python) ---------- */
const FreedaBridge = {
  setState(s) { Orb.setState(s); setBusy(s === 'thinking'); },
  setMode(m) { setMode(m, false); },
  refreshSessions() { window.refreshSessions(); },
  refreshProjects() { window.refreshProjects(); },
  newSession() { window.newSession(); },
  onEvent(kind, p = {}) {
    if (kind === 'turn_start') { startTurn(); Orb.setState('thinking'); setBusy(true); }
    else if (kind === 'route') { $('modeDesc').textContent = p.label || ''; log('route: ' + (p.label || '')); }
    else if (kind === 'brain_switch') { const lbl = p.label || ((p.provider || '') + '/' + (p.model || '')); $('modeDesc').textContent = lbl; log('brain switch: ' + (p.brain || '') + ' -> ' + lbl); }
    else if (kind === 'brain_model') { if (mode !== 'code' && p.label) { brainInfo = { mode: mode, brain: p.brain, label: p.label, provider: p.provider, model: p.model, srv: p.srv }; renderModel(); } }
    else if (kind === 'mode') { if (p.mode && p.mode !== mode) { setMode(p.mode, false); log('mode -> ' + p.mode); } }
    else if (kind === 'reasoning') { appendReasoning(p.text || '', p.seq); }
    else if (kind === 'compaction') { codeCompaction(p); }
    else if (kind === 'tool_start') toolStart(p);
    else if (kind === 'tool_end') toolEnd(p);
    else if (kind === 'text') { if (!curTurn) startTurn(); Orb.setState('speaking'); appendText(p.text || '', p.seq); }
    else if (kind === 'error') {
      if (!curTurn) startTurn();
      const failedTurn = curTurn;
      // The streamed text was narration, not an answer: fold it into the
      // Thought process and show the failure as its own card.
      endReasoning();
      foldTextPart();
      appendTurnItem(curTurn, errorCard({ title: 'Turn error', message: p.error || 'unknown' }), p);
      if (window.lucide) lucide.createIcons();
      finish();
      attachTurnRecovery(failedTurn, '');
      refreshModelInfo();
    }
    else if (kind === 'notice') { if (!curTurn) startTurn(); endReasoning(); curTextDone = true; appendTurnItem(curTurn, noticeChip(p), p); if (window.lucide) lucide.createIcons(); scrollDown(); }
    else if (kind === 'model') {
      const agents = { opencode: 'OpenCode', copilot: 'Copilot', codex: 'Codex' };
      if (mode === 'code' && p.backend) liveTurnMeta = { agent: agents[p.backend] || p.backend, model: p.name || p.id || '' };
      if (p.backend === 'copilot') { cpLast = { id: p.id, name: p.name || p.id }; renderModel(); }
      else if (p.backend === 'codex') { cxLast = { id: p.id, name: p.name || p.id }; renderModel(); }
    }
    else if (kind === 'approval_request') { showApproval(p); }
    else if (kind === 'ide') { ideForward(p.kind, p.payload); }
    else if (kind === 'approval_closed') { if (p.id && p.id === approvalCurrent) { hideApproval(); log('approval withdrawn: ' + (p.reason || ''), 'amber'); } }
    else if (kind === 'done') {
      finish(true); refreshModelInfo(); refreshSessions(); setTimeout(refreshSessions, 3000);
      if (mode === 'code' && curProject) {
        bridgeCall('list_project_sessions', projectIds[curProject] || curProject, projectPaths[curProject] || '')
          .then(renderProjectSessions).catch(() => {});
      }
    }
  },
  setMcp(o) { Object.assign(MCP, o); renderMcp(); },
  setContext(a, b) {
    if (a && typeof a === 'object') {
      if (typeof a.used === 'number') ctx.used = a.used;
      if (a.limit) ctx.max = a.limit;
      ctx.info = a;
    } else {
      ctx.used = Number(a) || 0;
      if (b) ctx.max = b;
      ctx.info = null;
    }
    renderCtx();
  },
  setUsageSession(o) { usageCur = (o && o.id) ? { source: o.source || 'freeda', id: o.id } : null; },
  usageChanged() {
    if (!US.open) return;
    clearTimeout(US.timer); US.timer = setTimeout(loadUsage, 800);
  },
  setTps(n) { $('tps').textContent = (n == null || n === 0) ? '--' : Number(n).toFixed(1); },
  setVoice(on) { voiceOn = !!on; renderVoice(); },
  pushOrbData(d) { Orb.feed(d); },
  // Live OpenCode transcript (see live* functions above).
  liveStep(p) { liveStep(p); },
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
  liveItem(p) { liveItem(p); },
  liveCompaction(p) { liveCompaction(p); },
  liveRetry(p) { liveRetry(p); },
  liveConn(p) { liveConn(p); },
  liveModel(p) { liveModel(p); },
  liveIdle(p) { liveIdle(p); },
};
window.FreedaBridge = FreedaBridge;
function finish(completed = false) {
  endReasoning();
  if (curText) curText.classList.remove('caret');
  if (completed) appendTurnAttribution();
  if (curTurn) {
    const failed = !!turnBody(curTurn).querySelector('.err-card');
    const ms = curTurnStartedAt ? Date.now() - curTurnStartedAt : 0;
    setFold(curTurn, { label: failed ? 'Failed' : (ms ? 'Thought for ' + foldDuration(ms) : 'Completed'),
                       tone: failed ? 'error' : 'done',
                       meta: foldMetaText(curTurn) });
  }
  liveTurnMeta = null;
  curTurn = null; curText = null; Orb.setState('idle'); setBusy(false);
  curTurnStartedAt = 0;
}
function setBusy(on) {
  busy = on;
  syncLoader();
  $('stopBtn').classList.toggle('hidden', !on); $('stopBtn').classList.toggle('flex', on);
  $('sendBtn').disabled = on; document.body.dataset.busy = on ? '1' : '0';
  document.querySelectorAll('.mode-btn').forEach(b => b.disabled = on);
}

/* ---------- Send / stop ---------- */
let runId = 0;
async function handleSend(e) {
  e.preventDefault();
  const text = ta.value.trim();
  if (pendingFiles.some((f) => f.staging)) { log('still adding attachments…', 'amber'); return; }
  const files = pendingFiles.filter((f) => f.path && !f.error)
    .map((f) => ({ name: f.name, path: f.path, mime: f.mime, size: f.size, thumb: f.thumb }));
  if ((!text && !files.length) || busy) return;
  ta.value = ''; ta.style.height = 'auto'; closePalette();
  pendingFiles = []; renderTray();
  addUser(text, files);
  log('ask [' + mode + ']: ' + (text.slice(0, 48) || '(attachments)') + (files.length ? ' · ' + files.length + ' file' + (files.length > 1 ? 's' : '') : ''));
  if (HAS_PY() && typeof window.pywebview.api.ask === 'function') {
    FreedaBridge.onEvent('turn_start');
    const send = files.map(({ name, path, mime, size }) => ({ name, path, mime, size }));
    window.pywebview.api.ask(text, mode, send).catch((err) => FreedaBridge.onEvent('error', { error: String(err) }));
  } else mockRun(text || 'attached files');
}
function handleStop() {
  runId++;
  bridgeCall('stop');
  if (curText) { curRaw += '\n[stopped]'; curText.dataset.rawMarkdown = curRaw; curText.innerHTML = fmt(curRaw); }
  log('generation stopped', 'amber');
  finish();
}

/* ---------- Mock agent run (when there is no Python behind the page) ---------- */
async function mockRun(text) {
  const me = ++runId, alive = () => me === runId;
  FreedaBridge.onEvent('turn_start');
  ctx.used += Math.round(text.length / 3) + 40; renderCtx();
  await sleep(700); if (!alive()) return;
  const slash = text.match(/^\/(\w+)/), t = slash && TOOLS.find(x => x.cmd === '/' + slash[1]);
  const plan = mode === 'code'
    ? { name: 'opencode_run', args: { task: text, model: 'local/Qwen3.5-9B-MLX-4bit' }, result: '$ opencode run …\n✓ read local_qwen_client.py\n✓ patched get_tools()\n3 files changed', ms: 4210 }
    : mode === 'chat' ? null
    : { name: (t || TOOLS.find(x => x.modes.includes(mode) && x.name === 'jcode_search')).name, args: { query: text.replace(/^\/\w+\s*/, '') || 'select_tools' }, result: { matches: 2, top: 'local_qwen_client.py:241' }, ms: 180 + Math.floor(Math.random() * 300) };
  if (plan) {
    FreedaBridge.onEvent('tool_start', { id: 'm' + me, name: plan.name, args: plan.args });
    await sleep(plan.ms > 1000 ? 1400 : 900); if (!alive()) return;
    FreedaBridge.onEvent('tool_end', { id: 'm' + me, result: plan.result, ms: plan.ms });
    await sleep(250); if (!alive()) return;
  }
  const reply = mode === 'code'
    ? 'OpenCode finished the task and changed **3 files**. Review the diff before committing.'
    : mode === 'chat' ? 'Chat mode only has memory tools, so I answered from the conversation. Switch to Plan or Work to let me search the code.'
    : 'Done. The tool returned two matches and the top hit is `local_qwen_client.py:241`. I can open it or search related call sites next.';
  for (const w of reply.split(' ')) {
    FreedaBridge.onEvent('text', { text: w + ' ' }); ctx.used += 2; renderCtx(); FreedaBridge.setTps(24 + Math.floor(Math.random() * 6));
    await sleep(45); if (!alive()) return;
  }
  FreedaBridge.onEvent('done'); FreedaBridge.setTps(null);
}

/* ---------- MCP status + context window ---------- */
const MCP = {
  context7: { status: 'ok',   latency: 640, tools: 2, transport: 'remote' },
  jcode:    { status: 'ok',   latency: 12,  tools: 8, transport: 'stdio' },
  aimemory: { status: 'warn', latency: 95,  tools: 5, transport: 'stdio' },
};
const ST = { ok: ['bg-sky-400', 'text-sky-300', 'connected'], warn: ['bg-amber-400', 'text-amber-300', 'slow'], down: ['bg-rose-500', 'text-rose-400', 'offline'] };
function renderMcp() {
  $('mcpList').innerHTML = Object.entries(MCP).map(([n, s]) => {
    const c = ST[s.status] || ST.down;
    return '<div class="rounded-xl card p-3 flex items-center gap-3">' +
      '<span class="w-2 h-2 rounded-full ' + c[0] + (s.status === 'ok' ? ' animate-pulse' : '') + '"></span>' +
      '<div class="flex-1 min-w-0"><div class="text-[13px] font-medium text-slate-100">' + n + '</div><div class="tag">' + s.transport + ' · ' + s.tools + ' tools</div></div>' +
      '<div class="text-right"><div class="' + c[1] + ' text-[11px] font-medium">' + c[2] + '</div><div class="tag">' + (s.status === 'down' ? '--' : s.latency + 'ms') + '</div></div></div>';
  }).join('');
}
const ctx = { used: 0, max: 32768, info: null };
function renderCtx() {
  const p = ctx.max ? Math.min(100, ctx.used / ctx.max * 100) : 0;
  $('ctxTxt').textContent = ctx.used.toLocaleString() + ' / ' + ctx.max.toLocaleString();
  const bar = $('ctxBar'); bar.style.width = p.toFixed(1) + '%';
  bar.className = 'h-full rounded-full transition-all duration-500 ' + (p > 90 ? 'bg-rose-500' : p > 70 ? 'bg-amber-400' : 'bg-gradient-to-r from-cyan-400 to-blue-500');
  const bits = [];
  if (ctx.info && ctx.info.estimated) bits.push('estimated');
  if (ctx.info && ctx.info.known_model === false) bits.push('assumed limit');
  const note = bits.length ? ' (' + bits.join(', ') + ')' : '';
  $('ctxHint').textContent = p > 90 ? 'Nearly full. Start a new session soon.' : p.toFixed(0) + '% used' + note;
  const s = ctx.info && ctx.info.session, line = $('ctxSess');
  if (line) {
    line.classList.toggle('hidden', !s);
    if (s) line.textContent = 'This session: ' + fmtTok(s.input + s.cache_read + s.cache_write) + ' in · ' +
      fmtTok(s.output) + ' out · ' + s.turns.toLocaleString() + ' turn' + (s.turns === 1 ? '' : 's') +
      (s.peak ? ' · peak ' + fmtTok(s.peak) : '') + (s.cost ? ' · $' + s.cost.toFixed(2) : '');
  }
}
function fmtTok(n) {
  n = Number(n) || 0;
  if (n >= 1e9) return (n / 1e9).toFixed(n >= 1e10 ? 0 : 1) + 'B';
  if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + 'k';
  return String(Math.round(n));
}

/* ---------- Usage panel: tokens and context by session, model and turn ---------- */
let usageCur = null;  // {source, id} of the session shown in the transcript
const US = { open: false, scope: 'all', tab: 'sessions', session: null, data: null, seq: 0, timer: 0 };
function openUsage(scope) {
  wireUsage();
  US.open = true;
  if (scope) US.scope = scope;
  else if (!usageCur && US.scope === 'current') US.scope = 'all';
  $('usageLayer').classList.remove('hidden');
  if (window.lucide) lucide.createIcons();
  loadUsage();
}
function closeUsage() {
  if (!US.open) return;
  US.open = false; US.seq++;
  $('usageLayer').classList.add('hidden');
}
function usageOpts() {
  return { scope: US.scope, current: usageCur, source: $('usSource').value, model: $('usModel').value,
           days: Number($('usDays').value) || 0,
           session: US.session ? US.session.id : '', session_source: US.session ? US.session.source : '' };
}
async function loadUsage() {
  if (!US.open) return;
  document.querySelectorAll('#usScope button').forEach(b => b.classList.toggle('on', b.dataset.v === US.scope));
  const seq = ++US.seq;
  if (!US.data) $('usBody').innerHTML = '<div class="us-empty">Reading usage…</div>';
  let d;
  try { d = await bridgeCall('usage_summary', usageOpts()); } catch (e) { d = { ok: false, error: String(e) }; }
  if (seq !== US.seq) return;
  if (!d) { $('usBody').innerHTML = '<div class="us-empty">Usage needs the Freeda bridge.</div>'; return; }
  if (!d.ok) { $('usBody').innerHTML = '<div class="us-empty">Could not read usage: ' + esc(d.error || 'unknown') + '</div>'; return; }
  US.data = d;
  const sel = $('usModel'), keep = sel.value;
  sel.innerHTML = '<option value="">All models</option>' + (d.filters.models || []).map(m => '<option value="' + escAttr(m) + '">' + esc(m) + '</option>').join('');
  if (keep && !(d.filters.models || []).includes(keep)) sel.insertAdjacentHTML('beforeend', '<option value="' + escAttr(keep) + '">' + esc(keep) + '</option>');
  sel.value = keep;
  renderUsage();
}
function usAgo(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return 'just now';
  if (s < 3600) return Math.floor(s / 60) + 'm ago';
  if (s < 86400) return Math.floor(s / 3600) + 'h ago';
  if (s < 86400 * 30) return Math.floor(s / 86400) + 'd ago';
  return new Date(ts * 1000).toLocaleDateString();
}
function usFill(used, limit) {
  const p = limit ? Math.min(100, used / limit * 100) : 0;
  return '<span class="us-bar"><i class="' + (p > 90 ? 'hot' : p > 70 ? 'warn' : '') + '" style="width:' + p.toFixed(1) + '%"></i></span>' + fmtTok(used);
}
const US_SRC = { freeda: 'Freeda', opencode: 'OpenCode', ide: 'IDE', terminal: 'Terminal', pyclaw: 'PyClaw' };
function renderUsage() {
  const d = US.data; if (!d) return;
  const t = d.totals, out = [];
  if (d.warning) out.push('<div class="us-warn">OpenCode history unavailable: ' + esc(d.warning) + '</div>');
  const c = d.current;
  if (c && c.id && c.context) {
    const x = c.context, p = x.limit ? Math.min(100, x.used / x.limit * 100) : 0, s = x.session || {};
    out.push('<div class="us-cur"><div class="flex items-center justify-between gap-3 mb-1.5"><span class="truncate"><b class="text-white">' +
      esc(c.title || c.id) + '</b> <span class="us-pill">' + esc(US_SRC[c.source] || c.source) + '</span> <span class="us-pill">' + esc(x.model || '') + '</span></span>' +
      '<span class="shrink-0">' + x.used.toLocaleString() + ' / ' + x.limit.toLocaleString() + ' (' + p.toFixed(0) + '%)</span></div>' +
      '<div class="bar"><i style="width:' + p.toFixed(1) + '%"></i></div>' +
      '<div class="mt-1.5 text-[11.5px] text-[#7f9fc0]">' + (s.turns || 0).toLocaleString() + ' turns · peak ' + fmtTok(s.peak) + ' · ' +
      fmtTok(s.input) + ' in · ' + fmtTok(s.cache_read) + ' cached · ' + fmtTok(s.output) + ' out' + (s.cost ? ' · $' + s.cost.toFixed(2) : '') + '</div></div>');
  }
  const card = (label, val, sub) => '<div class="us-card"><span>' + label + '</span><b>' + val + '</b>' + (sub ? '<em>' + sub + '</em>' : '') + '</div>';
  const cacheIn = t.input + t.cache_read + t.cache_write;
  out.push('<div class="us-cards">' +
    card('Sessions', t.sessions.toLocaleString()) +
    card('Turns', t.turns.toLocaleString(), t.estimated ? t.estimated.toLocaleString() + ' estimated' : '') +
    card('Input', fmtTok(t.input), 'uncached prompt') +
    card('Cache', fmtTok(t.cache_read), (cacheIn ? Math.round(t.cache_read / cacheIn * 100) : 0) + '% hit' + (t.cache_write ? ' · ' + fmtTok(t.cache_write) + ' written' : '')) +
    card('Output', fmtTok(t.output), t.reasoning ? fmtTok(t.reasoning) + ' reasoning' : '') +
    (t.cost ? card('Cost', '$' + t.cost.toFixed(2)) : '') + '</div>');
  const days = d.daily || [], peak = Math.max(1, ...days.map(x => x.input + x.output + x.cache));
  if (days.some(x => x.turns)) {
    out.push('<div><div class="us-chart">' + days.map(x => {
      const h = v => (v / peak * 100).toFixed(2) + '%';
      return '<div title="' + escAttr(x.day + ': ' + fmtTok(x.input) + ' in, ' + fmtTok(x.cache) + ' cached, ' + fmtTok(x.output) + ' out, ' + x.turns + ' turns') + '">' +
        '<span class="c" style="height:' + h(x.cache) + '"></span><span class="i" style="height:' + h(x.input) + '"></span><span class="o" style="height:' + h(x.output) + '"></span></div>';
    }).join('') + '</div><div class="us-legend mt-1.5"><span><i style="background:#3b82f6"></i>input</span><span><i style="background:#1e3a8a"></i>cache read</span><span><i style="background:#22d3ee"></i>output</span><span class="ml-auto">' +
      esc(days[0].day) + ' – ' + esc(days[days.length - 1].day) + '</span></div></div>');
  }
  const tab = (k, label, n) => '<button type="button" data-tab="' + k + '" class="' + (US.tab === k ? 'on' : '') + '">' + label + (n != null ? ' <span class="text-[#5f86ab]">' + n + '</span>' : '') + '</button>';
  out.push('<div class="us-tabs">' + tab('sessions', 'Sessions', d.sessions.length) + tab('models', 'Models', d.models.length) + tab('turns', 'Turns') +
    (US.session ? '<span class="chip2"><span>' + esc(US.session.title || US.session.id) + '</span><button type="button" title="Show all sessions" data-clear="1">✕</button></span>' : '') + '</div>');
  out.push('<div>' + (US.tab === 'models' ? usModels(d) : US.tab === 'turns' ? usTurns(d) : usSessions(d)) + '</div>');
  $('usBody').innerHTML = out.join('');
}
function usSessions(d) {
  if (!d.sessions.length) return '<div class="us-empty">No sessions match these filters.</div>';
  return '<table class="us-table"><tr><th>Session</th><th>Model</th><th>Turns</th><th>Input</th><th>Cached</th><th>Output</th><th>Last context</th><th>Peak</th><th>Last</th></tr>' +
    d.sessions.map((s, i) => '<tr class="click' + (s.current ? ' cur' : '') + '" data-si="' + i + '"><td title="' + escAttr(s.title) + '">' + esc(s.title) +
      '<span class="sub">' + esc(US_SRC[s.source] || s.source) + (s.subagent ? ' · subagent' : '') + (s.compactions ? ' · ' + s.compactions + ' compaction' + (s.compactions > 1 ? 's' : '') : '') +
      (s.estimated ? ' · ' + s.estimated + ' estimated' : '') + '</span></td>' +
      '<td title="' + escAttr((s.models || []).join(', ')) + '">' + esc(s.model || '—') + (s.models && s.models.length > 1 ? '<span class="us-pill">+' + (s.models.length - 1) + '</span>' : '') + '</td>' +
      '<td>' + s.turns.toLocaleString() + '</td><td>' + fmtTok(s.input) + '</td><td>' + fmtTok(s.cache_read) + '</td><td>' + fmtTok(s.output) + '</td>' +
      '<td>' + usFill(s.last_ctx, s.limit) + '</td><td>' + fmtTok(s.peak) + '</td><td>' + usAgo(s.last) + '</td></tr>').join('') + '</table>';
}
function usModels(d) {
  if (!d.models.length) return '<div class="us-empty">No models match these filters.</div>';
  return '<table class="us-table"><tr><th>Model</th><th>Window</th><th>Sessions</th><th>Turns</th><th>Input</th><th>Cached</th><th>Output</th><th>Avg context</th><th>Peak</th><th>Last used</th></tr>' +
    d.models.map(m => '<tr class="click" data-model="' + escAttr(m.model) + '"><td>' + esc(m.model) + '<span class="sub">' + esc(m.provider || '') + '</span></td>' +
      '<td>' + fmtTok(m.limit) + (m.known ? '' : '<span class="us-pill est" title="Context limit is assumed">?</span>') + '</td>' +
      '<td>' + m.sessions.toLocaleString() + '</td><td>' + m.turns.toLocaleString() + '</td><td>' + fmtTok(m.input) + '</td><td>' + fmtTok(m.cache_read) + '</td><td>' + fmtTok(m.output) + '</td>' +
      '<td>' + usFill(m.avg_ctx, m.limit) + '</td><td>' + fmtTok(m.peak) + '</td><td>' + usAgo(m.last) + '</td></tr>').join('') + '</table>';
}
function usTurns(d) {
  if (!d.turns.length) return '<div class="us-empty">No turns match these filters.</div>';
  return '<table class="us-table"><tr><th>' + (US.session ? 'When' : 'Session') + '</th><th>Model</th><th>Input</th><th>Cached</th><th>Output</th><th>Reasoning</th><th>Context</th></tr>' +
    d.turns.map(r => '<tr><td title="' + escAttr(new Date(r.ts * 1000).toLocaleString()) + '">' + (US.session ? usAgo(r.ts) : esc(r.title) + '<span class="sub">' + usAgo(r.ts) + ' · ' + esc(US_SRC[r.source] || r.source) + '</span>') +
      (r.estimated ? '<span class="us-pill est" title="Provider sent no usage; estimated from text">est</span>' : '') + '</td>' +
      '<td>' + esc(r.model || '—') + '</td><td>' + fmtTok(r.input) + '</td><td>' + fmtTok(r.cache_read) + '</td><td>' + fmtTok(r.output) + '</td><td>' + (r.reasoning ? fmtTok(r.reasoning) : '—') + '</td>' +
      '<td>' + usFill(r.ctx, r.limit) + '</td></tr>').join('') + '</table>';
}
function wireUsage() {
  if (US.wired) return; US.wired = true;
  $('usScope').addEventListener('click', (e) => {
    const b = e.target.closest('button'); if (!b) return;
    US.scope = b.dataset.v; US.session = null; loadUsage();
  });
  ['usSource', 'usModel', 'usDays'].forEach(id => $(id).addEventListener('change', () => { US.session = null; loadUsage(); }));
  $('usBody').addEventListener('click', (e) => {
    const t = e.target.closest('[data-tab]');
    if (t) { US.tab = t.dataset.tab; renderUsage(); return; }
    if (e.target.closest('[data-clear]')) { US.session = null; US.tab = 'sessions'; loadUsage(); return; }
    const row = e.target.closest('tr[data-si]');
    if (row && US.data) {
      const s = US.data.sessions[Number(row.dataset.si)];
      if (s) { US.session = s; US.tab = 'turns'; loadUsage(); }
      return;
    }
    const m = e.target.closest('tr[data-model]');
    if (m) { $('usModel').value = m.dataset.model; US.tab = 'sessions'; loadUsage(); }
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && US.open) { e.stopPropagation(); closeUsage(); } }, true);
}

/* ---------- Orb: face / particles / orb views (layers ported from orb_widget.py) ----------
   face      freeda-face.png lit by state, with tilted comet belts over it
   particles rotating particle cloud with a live network between nodes
   orb       glass globe on its platform
   all       particles + globe + face + belts stacked (the full widget) */
const Orb = (() => {
  const back = $('orbBack'), front = $('orbFront'), bg = back.getContext('2d'), fg = front.getContext('2d'), faceEl = $('orbFace'), stageEl = $('stage');
  const S = { idle: [222, .5, .15], listening: [214, .8, .28], thinking: [268, 1.5, .55], speaking: [210, .9, .7] };
  const VIEWS = { face: ['face', 'orbit'], particles: ['dots'], orb: ['orb'], all: ['dots', 'orb', 'face', 'orbit'] };
  const KEYS = ['dots', 'orb', 'face', 'orbit'], ORDER = Object.keys(VIEWS);
  const L = { dots: 0, orb: 0, face: 0, orbit: 0 };
  let view = 'all'; try { view = lsGet('freeda.view') || 'all'; } catch (e) {}
  if (!VIEWS[view]) view = 'all';
  let st = 'idle', hue = 222, spin = .5, glow = .15, level = 0, kick = 0, W = 0, H = 0, D = 1, hueOverride = null, rot = 0, last = 0, tt = 0;
  let faceOk = false, faceBad = false, S_ = .25, OX = 0, OY = 0, GX = 0, GY = 0, GR = 60;
  faceEl.addEventListener('load', () => faceOk = true);
  faceEl.addEventListener('error', () => { faceBad = true; faceEl.remove(); });
  if (faceEl.complete) { if (faceEl.naturalWidth) faceOk = true; else faceBad = true; }
  const P = Array.from({ length: 140 }, () => { const u = Math.random() * 2 - 1, th = Math.random() * 6.283, r = Math.cbrt(Math.random()) * .9 + .1, s = Math.sqrt(1 - u * u); return [Math.cos(th) * s * r, u * r, Math.sin(th) * s * r]; });
  const BELTS = [[0, .42, 1, 1], [.8, -.3, 1.14, -.7], [-.6, .2, .9, .5]];
  const hs = (h, l, a) => 'hsla(' + h + ',100%,' + l + '%,' + a + ')';
  const ART_W = 1108, ART_H = 960;

  function size() {
    D = Math.min(2, devicePixelRatio || 1);
    const r = stageEl.getBoundingClientRect(); W = r.width; H = r.height; if (!W || !H) return;
    for (const c of [back, front]) { c.width = W * D; c.height = H * D; }
    S_ = Math.min(W / ART_W, H / ART_H) * .98; OX = W / 2 - 543 * S_; OY = H / 2 - 459 * S_;
    Object.assign(faceEl.style, { left: OX + 'px', top: OY + 'px', width: ART_W * S_ + 'px', height: ART_H * S_ + 'px' });
  }
  new ResizeObserver(size).observe(stageEl); size();

  function drawDots(a, h, v, t) {
    bg.globalAlpha = a; bg.globalCompositeOperation = 'lighter';
    const c = Math.cos(rot), s = Math.sin(rot), ct = Math.cos(.3), sn = Math.sin(.3), pr = [], src = (api.nodes || P).slice(0, 200);
    for (const p of src) {
      const x = p[0] * c + p[2] * s, z = -p[0] * s + p[2] * c, y = p[1] * ct - z * sn, z2 = p[1] * sn + z * ct, k = 1 + v * .07 * Math.sin(p[1] * 9 - t * 11);
      pr.push([GX + x * GR * k, GY + y * GR * k, (z2 + 1) / 2]);
    }
    const lim = GR * .42; bg.lineWidth = .8;
    for (let i = 0; i < pr.length; i++) for (let j = i + 1; j < pr.length; j++) {
      const dx = pr[i][0] - pr[j][0], dy = pr[i][1] - pr[j][1], d = Math.hypot(dx, dy);
      if (d < lim) { bg.strokeStyle = hs(h, 70, (1 - d / lim) * .4 * (.3 + (pr[i][2] + pr[j][2]) / 2)); bg.beginPath(); bg.moveTo(pr[i][0], pr[i][1]); bg.lineTo(pr[j][0], pr[j][1]); bg.stroke(); }
    }
    for (const q of pr) { bg.fillStyle = hs(h, 78, .2 + .8 * q[2]); bg.beginPath(); bg.arc(q[0], q[1], .6 + 1.7 * q[2], 0, 7); bg.fill(); }
    bg.globalCompositeOperation = 'source-over';
  }
  function drawOrb(a, h, v) {
    bg.globalAlpha = a; bg.globalCompositeOperation = 'source-over';
    const x = GX, y = GY, r = GR * (1 + v * .05);
    for (let i = 0; i < 4; i++) { bg.strokeStyle = hs(h, 70, .42 - i * .09); bg.lineWidth = 1.2; bg.beginPath(); bg.ellipse(x, y + r * 1.28, r * (1.55 - i * .3), r * (.34 - i * .07), 0, 0, 7); bg.stroke(); }
    const body = bg.createRadialGradient(x - r * .3, y - r * .35, r * .1, x, y, r);
    body.addColorStop(0, hs(h, 70, .26)); body.addColorStop(.7, 'hsla(' + h + ',90%,12%,.45)'); body.addColorStop(1, hs(h, 55, .4));
    bg.fillStyle = body; bg.beginPath(); bg.arc(x, y, r, 0, 7); bg.fill();
    bg.lineWidth = 1.4; bg.strokeStyle = hs(h, 70, .85); bg.stroke();
    bg.strokeStyle = 'rgba(255,255,255,.35)'; bg.lineWidth = 1.6; bg.beginPath(); bg.arc(x, y, r * .86, 3.6, 4.4); bg.stroke();
  }
  function drawOrbit(a, h, v) {
    fg.globalAlpha = a; fg.globalCompositeOperation = 'lighter';
    const cx = OX + 535 * S_, cy = OY + 370 * S_, R0 = 330 * S_ * (1 + v * .03);
    BELTS.forEach((b, i) => {
      const ry = Math.abs(Math.sin(.9 + b[1])) * .55 + .2, rr = R0 * b[2], head = rot * 2.2 * b[3] + i * 2.1;
      fg.save(); fg.translate(cx, cy); fg.rotate(b[0]);
      fg.strokeStyle = hs(h + i * 14, 70, .12); fg.lineWidth = 1; fg.beginPath(); fg.ellipse(0, 0, rr, rr * ry, 0, 0, 7); fg.stroke();
      for (let k = 0; k < 40; k++) {
        const ang = head - k * .075 * b[3], f = 1 - k / 40, back = Math.sin(ang) < 0;
        fg.fillStyle = hs(h + i * 14, 76, f * f * (back ? .3 : .95));
        fg.beginPath(); fg.arc(Math.cos(ang) * rr, Math.sin(ang) * rr * ry, .6 + 2.4 * f * (back ? .7 : 1), 0, 7); fg.fill();
      }
      const hx = Math.cos(head) * rr, hy = Math.sin(head) * rr * ry, gl = fg.createRadialGradient(hx, hy, 0, hx, hy, 9);
      gl.addColorStop(0, hs(h + i * 14, 88, .9)); gl.addColorStop(1, hs(h, 70, 0)); fg.fillStyle = gl; fg.beginPath(); fg.arc(hx, hy, 9, 0, 7); fg.fill();
      fg.restore();
    });
  }
  function frame(now) {
    const dt = Math.min(.05, (now - last) / 1000 || .016); last = now; tt += dt;
    const tgt = S[st], k = 1 - Math.exp(-dt * 5);
    hue += (tgt[0] - hue) * .05; spin += (tgt[1] - spin) * .05; glow += (tgt[2] - glow) * .05; rot += dt * spin * .9; kick *= .94;
    let on = VIEWS[view].filter(x => !(x === 'face' && faceBad));
    if (!on.length || (on.length === 1 && on[0] === 'orbit')) on = ['orb'];
    for (const key of KEYS) { const g = on.includes(key) ? 1 : 0; L[key] += (g - L[key]) * k; if (Math.abs(g - L[key]) < .003) L[key] = g; }
    if (W && H) {
      const h = (hueOverride ?? hue) + api.hueBias, fa = faceOk ? L.face : 0;
      const sv = st === 'speaking' ? .35 + .3 * Math.abs(Math.sin(tt * 7) * Math.sin(tt * 2.3)) : st === 'listening' ? .15 + .15 * Math.abs(Math.sin(tt * 4)) : 0;
      const v = Math.max(level, kick, sv);
      GX = W / 2 + (OX + 535 * S_ - W / 2) * fa; GY = H * .46 + (OY + 370 * S_ - H * .46) * fa; GR = Math.min(W, H) * .3 + (338 * S_ - Math.min(W, H) * .3) * fa;
      for (const c of [bg, fg]) { c.setTransform(D, 0, 0, D, 0, 0); c.globalAlpha = 1; c.globalCompositeOperation = 'source-over'; c.clearRect(0, 0, W, H); }
      bg.globalCompositeOperation = 'lighter';
      const halo = bg.createRadialGradient(GX, GY, GR * .4, GX, GY, GR * 2);
      halo.addColorStop(0, hs(h, 55, .2 + glow * .3)); halo.addColorStop(1, hs(h, 50, 0)); bg.fillStyle = halo; bg.fillRect(0, 0, W, H);
      if (L.dots > .01) drawDots(L.dots, h, v, tt);
      if (L.orb > .01) drawOrb(L.orb, h, v);
      faceEl.style.opacity = fa;
      if (L.orbit > .01 && faceOk) drawOrbit(L.orbit, h, v);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
  $('avatarBox').addEventListener('click', () => { kick = 1; });
  function paint() { document.querySelectorAll('.view-btn').forEach(b => { const o = b.dataset.v === view; b.classList.toggle('on', o); b.setAttribute('aria-checked', o); }); }
  document.querySelectorAll('.view-btn').forEach(b => b.addEventListener('click', () => api.setView(b.dataset.v)));
  document.addEventListener('keydown', (e) => { if (e.key === 'v' && !e.metaKey && !e.ctrlKey && !/TEXTAREA|INPUT/.test(e.target.tagName)) api.setView(ORDER[(ORDER.indexOf(view) + 1) % ORDER.length]); });
  const api = {
    hueBias: 0, nodes: null,
    setView(v) { if (!VIEWS[v]) return; view = v; try { lsSet('freeda.view', v); } catch (e) {} paint(); log('orb view -> ' + v); },
    setState(s) {
      if (!S[s]) return; st = s;
      $('orbDock').dataset.state = s;
      $('orbLabel').textContent = s === 'idle' ? 'Idle' : s === 'listening' ? 'Listening' : s === 'thinking' ? 'Thinking' : 'Speaking';
      $('orbDots').className = s === 'thinking' ? 'dots' : '';
    },
    feed(d) { if (d.level != null) level = d.level; if (d.hue != null) hueOverride = d.hue; if (d.nodes) this.nodes = d.nodes; },
    kick() { kick = 1; },
    cycle() { this.setView(ORDER[(ORDER.indexOf(view) + 1) % ORDER.length]); },
  };
  paint();
  return api;
})();

/* ---------- Misc UI ---------- */
// window.confirm() blocks the WKWebView main thread under pywebview and
// freezes the app, so confirmations render in-page instead.
function confirmDialog(message) {
  return new Promise((resolve) => {
    const layer = document.createElement('div');
    layer.id = 'confirmLayer'; layer.setAttribute('role', 'dialog'); layer.setAttribute('aria-modal', 'true');
    layer.style.cssText = 'position:fixed;inset:0;z-index:200;display:flex;align-items:center;justify-content:center;padding:24px;background:rgba(3,7,18,.66)';
    const card = document.createElement('div');
    card.className = 'fap-card'; card.style.maxWidth = '420px';
    const p = document.createElement('p');
    p.className = 'fap-message'; p.textContent = message;
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;justify-content:flex-end;gap:8px;margin-top:16px';
    const done = (v) => { document.removeEventListener('keydown', onKey, true); layer.remove(); resolve(v); };
    const mk = (label, v, cls) => {
      const b = document.createElement('button');
      b.type = 'button'; b.textContent = label; b.className = 'px-3 py-1.5 rounded-lg text-[13px] ' + cls;
      b.addEventListener('click', () => done(v));
      return b;
    };
    const cancel = mk('Cancel', false, 'text-slate-300 hover:bg-white/10');
    const ok = mk('Delete', true, 'bg-rose-500/80 text-white hover:bg-rose-500');
    const onKey = (e) => { if (e.key === 'Escape') { e.preventDefault(); done(false); } };
    document.addEventListener('keydown', onKey, true);
    layer.addEventListener('click', (e) => { if (e.target === layer) done(false); });
    row.append(cancel, ok); card.append(p, row); layer.append(card);
    document.body.append(layer);
    cancel.focus();
  });
}
function switchTab(n) {
  ['chats', 'projects'].forEach(t => {
    $('tab-' + t).className = 'flex-1 py-1 rounded-lg ' + (t === n ? 'bg-blue-500/20 text-cyan-200' : 'hover:text-slate-200');
    $('section-' + t).classList.toggle('hidden', t !== n);
  });
  if (n === 'projects') refreshProjects();
}
let voiceOn = true;
function renderVoice() {
  $('voiceStatus').textContent = voiceOn ? 'Speech on' : 'Speech off';
  $('voiceStatus').className = 'tag ' + (voiceOn ? 'text-cyan-300' : '');
  const btn = $('voiceToggleBtn');
  btn.className = 'w-8 h-8 rounded-full flex items-center justify-center ' + (voiceOn ? 'bg-cyan-300 text-white shadow-[0_0_20px_rgba(106,150,255,.7)]' : 'bg-cyan-400/15 border border-cyan-300/50 text-cyan-200 hover:bg-cyan-400/35');
  btn.innerHTML = '<i data-lucide="' + (voiceOn ? 'volume-2' : 'volume-x') + '" class="w-4 h-4"></i>';
  if (window.lucide) lucide.createIcons();
}
function toggleVoice() {
  voiceOn = !voiceOn;
  renderVoice();
  bridgeCall('toggle_voice', voiceOn);
}
$('closeRightSidebar').addEventListener('click', () => $('rightSidebar').classList.add('hidden'));

/* Boot */
setMode('work', false); renderMcp(); renderCtx(); renderVoice(); refreshTerminal();
const tick = () => { const el = $('clock'); if (el) el.textContent = new Date().toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }); }; tick(); setInterval(tick, 20000);
log('workspace ready · ' + (HAS_PY() ? 'pywebview bridge' : 'mock mode'));
window.addEventListener('pywebviewready', () => { log('pywebview bridge connected'); refreshTools(); refreshProjects(); loadBackend(); refreshModelInfo(); refreshTerminal(); refreshLiveTurn(); });
// Cooldowns expire, quota windows reset and the CLI can rotate keys between
// turns, so re-read the next-turn model while idle and on focus.
setInterval(() => { if (!busy && !document.hidden) refreshModelInfo(); }, 30000);
window.addEventListener('focus', () => { if (!busy) refreshModelInfo(); });
setInterval(() => {
  if (HAS_PY()) return;
  MCP.jcode.latency = 8 + Math.floor(Math.random() * 10);
  MCP.context7.latency = 560 + Math.floor(Math.random() * 180);
  renderMcp();
}, 4000);
</script>

<!-- In-app file dialog for composer attachments. -->
<div id="ideLayer" class="hidden" role="dialog" aria-modal="true" aria-label="Freeda Code">
  <div id="ideShell"><iframe id="ideFrame" title="Freeda Code"></iframe></div>
</div>
<textarea id="ideSrc" hidden>__FREEDA_IDE_PAGE__</textarea>
<div id="usageLayer" class="hidden" role="dialog" aria-modal="true" aria-label="Token usage" onclick="if(event.target===this)closeUsage()">
  <div class="fx-win">
    <div class="fx-head flex-wrap">
      <span class="us-title"><i data-lucide="chart-column"></i>Usage</span>
      <div class="us-seg" id="usScope">
        <button type="button" data-v="current">Current session</button><button type="button" data-v="past">Past</button><button type="button" data-v="all">All</button>
      </div>
      <select class="fx-sel" id="usSource" title="Source">
        <option value="all">All sources</option><option value="freeda">Freeda</option><option value="opencode">OpenCode</option><option value="copilot">Copilot</option><option value="codex">Codex</option><option value="ide">IDE</option><option value="terminal">Terminal</option><option value="pyclaw">PyClaw (legacy)</option>
      </select>
      <select class="fx-sel" id="usModel" title="Model"><option value="">All models</option></select>
      <select class="fx-sel" id="usDays" title="Time range">
        <option value="1">24 hours</option><option value="7">7 days</option><option value="30" selected>30 days</option><option value="0">All time</option>
      </select>
      <span class="flex-1"></span>
      <button type="button" class="fx-btn" title="Refresh" onclick="loadUsage()"><i data-lucide="refresh-cw"></i></button>
      <button type="button" class="fx-btn" title="Close (Esc)" aria-label="Close" onclick="closeUsage()"><i data-lucide="x"></i></button>
    </div>
    <div class="us-body" id="usBody"></div>
  </div>
</div>
<div id="fileDialog" class="hidden" role="dialog" aria-modal="true" aria-label="Attach files">
  <div class="fx-win">
    <div class="fx-head">
      <button type="button" class="fx-btn" id="fxBack" title="Back (⌘[)" onclick="fxHist(-1)"><i data-lucide="chevron-left"></i></button>
      <button type="button" class="fx-btn" id="fxFwd" title="Forward (⌘])" onclick="fxHist(1)"><i data-lucide="chevron-right"></i></button>
      <button type="button" class="fx-btn" id="fxUpBtn" title="Enclosing folder (⌘↑)" onclick="fxUp()"><i data-lucide="arrow-up"></i></button>
      <div class="fx-crumbs" id="fxCrumbs" title="Click to type a path (⌘L)"></div>
      <label class="fx-search"><i data-lucide="search"></i><input id="fxFilter" type="text" placeholder="Filter this folder" spellcheck="false" autocomplete="off"></label>
      <span class="fx-div"></span>
      <button type="button" class="fx-btn" id="fxHiddenBtn" title="Show hidden files (⌘⇧.)" onclick="fxToggle('hidden')"></button>
      <button type="button" class="fx-btn" id="fxGridBtn" title="Icons (⌘1)" onclick="fxSetView('grid')"><i data-lucide="layout-grid"></i></button>
      <button type="button" class="fx-btn" id="fxListBtn" title="List (⌘2)" onclick="fxSetView('list')"><i data-lucide="list"></i></button>
      <button type="button" class="fx-btn" id="fxInspBtn" title="Inspector (⌘I)" onclick="fxToggle('insp')"><i data-lucide="panel-right"></i></button>
      <span class="fx-div"></span>
      <button type="button" class="fx-btn" title="Close (Esc)" aria-label="Close" onclick="fxClose()"><i data-lucide="x"></i></button>
    </div>
    <div class="fx-mid" id="fxMid">
      <nav class="fx-side" id="fxSide" aria-label="Locations"></nav>
      <div class="fx-body" id="fxBody" tabindex="0" aria-label="Files"></div>
      <aside class="fx-insp" id="fxInsp" aria-label="Inspector"></aside>
    </div>
    <div class="fx-foot">
      <div class="fx-sum" id="fxSum"></div>
      <button type="button" class="fx-link" onclick="fxSystemPicker()" title="Open the operating system's file picker instead">Use system picker</button>
      <select class="fx-sel" id="fxType" onchange="fxTypeChanged()" title="Show files of type">
        <option value="all">All files</option>
        <option value="code">Code &amp; text</option>
        <option value="img">Images</option>
        <option value="doc">Documents</option>
      </select>
      <button type="button" class="fx-cancel" onclick="fxClose()">Cancel</button>
      <button type="button" class="fx-ok" id="fxOk" onclick="fxAttach()">Attach</button>
    </div>
  </div>
</div>

<!-- Reusable approval card: any tool that must ask first renders through here. -->
<div id="approvalLayer" class="hidden" role="dialog" aria-modal="true" aria-labelledby="approvalTitle">
  <div class="fap-card">
    <div class="fap-head">
      <div class="fap-head-left">
        <div class="fap-icon"><i data-lucide="info" class="w-5 h-5"></i></div>
        <h3 id="approvalTitle" class="fap-title">Freeda needs your approval</h3>
      </div>
      <button type="button" class="fap-x" title="Deny and close" aria-label="Deny and close" onclick="resolveApproval(false)">
        <i data-lucide="x" class="w-5 h-5"></i>
      </button>
    </div>
    <p id="approvalMessage" class="fap-message"></p>
    <div id="approvalCodeBox" class="fap-code">
      <div class="fap-code-row">
        <div class="fap-code-left">
          <span class="fap-prompt">&gt;_</span>
          <pre id="approvalCode" class="fap-pre"></pre>
        </div>
        <button type="button" class="fap-copy" title="Copy" aria-label="Copy" onclick="copyApprovalCode()">
          <i data-lucide="copy" class="w-4 h-4"></i>
        </button>
      </div>
    </div>
    <div id="approvalMeta" class="fap-meta"></div>
    <div id="approvalFields" class="fap-fields hidden"></div>
    <div class="fap-foot">
      <span id="approvalQuestion" class="fap-question">Do you want me to proceed?</span>
      <div class="fap-actions">
        <button type="button" class="fap-btn fap-deny" onclick="resolveApproval(false)"><span id="approvalDenyLabel">Deny</span></button>
        <span id="approvalOptions" class="fap-options hidden"></span>
        <button type="button" class="fap-btn fap-approve" onclick="resolveApproval(true)">
          <span id="approvalApproveLabel">Approve</span>
          <i data-lucide="chevron-right" class="w-4 h-4"></i>
        </button>
      </div>
    </div>
  </div>
</div>
</body>
</html>
"""


def _embed_asset(html: str, filename: str, needle: Optional[str] = None,
                 mime: Optional[str] = None, replace: str = "{uri}") -> str:
    """Inline a local image as a data URI in ``html``.

    pywebview renders a raw HTML string without a base URL, so relative asset
    paths never resolve. ``needle`` (default: the bare filename) is what gets
    replaced, so callers can scope the substitution to avoid bloating comments.
    ``replace`` is the template written in its place: ``{uri}`` becomes the data
    URI, letting callers keep surrounding markup (such as ``src="..."``) intact.
    A missing file is left untouched; callers keep a fallback for that case.
    """
    path = Path(__file__).with_name(filename)
    if not path.is_file():
        return html
    if mime is None:
        mime = {
            ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml",
        }.get(path.suffix.lower(), "application/octet-stream")
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        return html
    uri = f"data:{mime};base64,{data}"
    return html.replace(needle or filename, replace.format(uri=uri))


def _embed_face(html: str) -> str:
    """Inline ``freeda-face.png`` so the orb face survives ``html=`` loading."""
    return _embed_asset(html, "freeda-face.png",
                        needle='src="freeda-face.png"', replace='src="{uri}"')


def _embed_avatar(html: str) -> str:
    """Inline ``freeda-avatar.jpg`` so the chat avatar survives ``html=`` loading."""
    return _embed_asset(html, "freeda-avatar.jpg")


_HOME_PAGE: Optional[str] = None

#: Which Home page the workspace serves (a file beside this module). The
#: workspace-home-improvements work serves the Claude-designed homepage; set
#: ``FREEDA_HOME_PAGE=workspace_home.html`` to go back to the original without a
#: code edit. Read once at import.
_HOME_PAGE_FILE = os.environ.get("FREEDA_HOME_PAGE") or "workspace_home_claude.html"


def _home_page() -> str:
    """The static homepage HTML (``_HOME_PAGE_FILE``), read once.

    Shown in the workspace's own Home view (an iframe over the centre column),
    not a separate window.
    """
    global _HOME_PAGE
    if _HOME_PAGE is None:
        try:
            _HOME_PAGE = Path(__file__).with_name(_HOME_PAGE_FILE).read_text(
                encoding="utf-8")
        except OSError:
            _HOME_PAGE = (
                "<!doctype html><meta charset='utf-8'>"
                "<body style='background:#061634;color:#e2e8f0;"
                "font-family:Inter,sans-serif;padding:2rem'><h1>Freeda Home</h1>"
                f"<p>{_HOME_PAGE_FILE} is missing.</p></body>")
    return _HOME_PAGE


#: The Ihsan header line when the demo is off (identical to the static design).
_IHSAN_REFRESH_STATIC = "Executive overview · refreshed 9:49 A.M. EAT"
#: Markers around the Ihsan Fund section body in the Home page.
_IHSAN_BODY_START = "<!--IHSAN_FUND_BODY_START-->"
_IHSAN_BODY_END = "<!--IHSAN_FUND_BODY_END-->"
#: Markers around the "Ihsan Fund approvals" card body in the Approvals page.
_IHSAN_APPROVALS_START = "<!--IHSAN_APPROVALS_START-->"
_IHSAN_APPROVALS_END = "<!--IHSAN_APPROVALS_END-->"
#: Markers around the scan-record JSON slot and the demo inbox rows.
_IHSAN_SCANS_START = "<!--IHSAN_SCANS_START-->"
_IHSAN_SCANS_END = "<!--IHSAN_SCANS_END-->"
_IHSAN_INBOX_START = "<!--IHSAN_INBOX_START-->"
_IHSAN_INBOX_END = "<!--IHSAN_INBOX_END-->"


def _ihsan_demo_on() -> bool:
    """True when the Ihsan demo is switched on (``FREEDA_IHSAN_DEMO``)."""
    return str(os.environ.get("FREEDA_IHSAN_DEMO", "")).strip().lower() in (
        "1", "true", "yes", "on")


def _ihsan_refresh_html() -> str:
    """The Ihsan header line: live time with the demo on, else the static text."""
    if _ihsan_demo_on():
        try:
            from freeda_core.ihsan_demo import home

            return home.refresh_label()
        except Exception:  # noqa: BLE001 - fall back to the static header
            pass
    return _IHSAN_REFRESH_STATIC


def _ihsan_demo_body() -> str:
    """The Ihsan Fund widgets rendered from the demo, or "" if unavailable."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import home

        return home.render()
    except Exception:  # noqa: BLE001 - a broken demo must never break Home
        return ""


def _ihsan_approvals_body() -> str:
    """The "Ihsan Fund approvals" card rendered from the demo, or "" if off."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import home

        return home.approvals()
    except Exception:  # noqa: BLE001 - a broken demo must never break Home
        return ""


def _ihsan_scans_body() -> str:
    """The demo scan records as escaped JSON for the Home slot, or "" when off.

    The ``<`` is escaped exactly as the brief/approvals JSON is, so a record can
    never break out of its ``<script type="application/json">`` block.
    """
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import scans

        return json.dumps(scans.current()).replace("<", "\\u003c")
    except Exception:  # noqa: BLE001 - a broken demo must never break Home
        return ""


def _ihsan_inbox_body() -> str:
    """The demo inbox rows (with ``data-mail-id``) when the demo is on, else ""."""
    if not _ihsan_demo_on():
        return ""
    try:
        from freeda_core.ihsan_demo import home

        return home.inbox_rows()
    except Exception:  # noqa: BLE001
        return ""


def _ihsan_region(page: str, start: str, end: str, demo: str) -> str:
    """Swap a marked region for ``demo`` when it is non-empty, else keep the static.

    With the demo off (``demo == ""``) the markers are removed and the static
    design is left exactly as it was, so the flag-off Home is unchanged.
    """
    if start not in page or end not in page:
        return page
    head, _, rest = page.partition(start)
    static, _, tail = rest.partition(end)
    if not demo:
        return head + static + tail
    return head + "\n" + demo + "\n" + tail


def _ihsan_fund_body(page: str) -> str:
    """Swap the Ihsan Fund body for the demo's widgets when the demo is on."""
    return _ihsan_region(page, _IHSAN_BODY_START, _IHSAN_BODY_END, _ihsan_demo_body())


def _ihsan_approvals(page: str) -> str:
    """Swap the "Ihsan Fund approvals" card body for the demo's when on."""
    return _ihsan_region(page, _IHSAN_APPROVALS_START, _IHSAN_APPROVALS_END,
                         _ihsan_approvals_body())


def _ihsan_scans(page: str) -> str:
    """Fill the scan-record JSON slot for the Home integration (empty when off)."""
    return _ihsan_region(page, _IHSAN_SCANS_START, _IHSAN_SCANS_END,
                         _ihsan_scans_body())


def _ihsan_inbox(page: str) -> str:
    """Swap the demo inbox rows (with ids) for the static ones when the demo is on."""
    return _ihsan_region(page, _IHSAN_INBOX_START, _IHSAN_INBOX_END,
                         _ihsan_inbox_body())


_LEVEL_STYLE = {
    "info": ("bg-[#38bdf8]", "bg-sky-500/15 border border-sky-400/30 text-sky-300"),
    "success": ("bg-emerald-400", "bg-emerald-500/15 border border-emerald-400/30 text-emerald-400"),
    "warning": ("bg-amber-400", "bg-amber-500/15 border border-amber-400/30 text-amber-300"),
    "critical": ("bg-rose-400", "bg-rose-500/15 border border-rose-400/30 text-rose-300"),
}


def _relative_age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    if seconds < 86400:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def _notif_row_html(item: dict[str, Any], now: float, prefix: str) -> str:
    """One notification row; ``prefix`` namespaces the classes for each list.

    The Home notifications widget uses the ``notif`` prefix; the header bell's
    panel uses ``notif-bell`` so the two lists act independently.
    """
    import html as _html

    level = str(item.get("level") or "info")
    dot, tag_cls = _LEVEL_STYLE.get(level, _LEVEL_STYLE["info"])
    read = not bool(item.get("unread"))
    title = _html.escape(str(item.get("title") or ""))
    body = _html.escape(str(item.get("body") or ""))
    source = _html.escape(str(item.get("source") or "")) or level.capitalize()
    when = _html.escape(_relative_age(now - float(item.get("created") or now)))
    nid = _html.escape(str(item.get("id") or ""))
    target = item.get("target") if isinstance(item.get("target"), dict) else {}
    twidget = _html.escape(str(target.get("widget") or ""))
    tmail = _html.escape(str(target.get("mail_id") or ""))
    return (
        '<div data-notif-id="' + nid + '"'
        ' data-notif-target-widget="' + twidget + '"'
        ' data-notif-target-mail="' + tmail + '"'
        ' data-notif-unread="'
        + ("false" if read else "true") + '" '
        'class="' + prefix + '-row py-3 flex items-start justify-between gap-3'
        + (" opacity-75" if read else "") + '">'
        '<div class="flex items-start gap-3 min-w-0">'
        '<span class="' + prefix + '-dot w-2 h-2 rounded-full ' + dot + ' mt-1.5 shrink-0"></span>'
        '<div class="min-w-0"><div class="flex flex-wrap items-center gap-2">'
        '<span class="text-[13.5px] font-medium text-[#f8fafc]">' + title + '</span>'
        '<span class="px-1.5 py-0.5 rounded ' + tag_cls + ' text-[10px] font-mono">' + source + '</span>'
        '</div>'
        '<p class="mt-0.5 text-xs text-[#94a3b8] leading-relaxed">' + body + '</p>'
        '</div></div>'
        '<div class="flex items-center gap-2.5 shrink-0">'
        '<span class="text-[11px] font-mono text-[#64748b]">' + when + '</span>'
        '<button type="button" class="' + prefix + '-dismiss-btn text-[11px] text-[#7f8ca8] '
        'hover:text-white cursor-pointer" title="Dismiss notification">&times;</button>'
        '</div></div>'
    )


def _notifications_bell_html() -> tuple[str, int]:
    """The header bell panel's rows and unread count.

    The owner's notifications rendered with a ``notif-bell-`` class namespace
    so the panel's controls never collide with anything else. Empty when there
    is nothing to show, so the panel's own empty state shows instead.
    """
    import time

    try:
        from freeda_core import notifications as store

        rows = store.items()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return "", 0
    if not rows:
        return "", 0
    now = time.time()
    unread = sum(1 for item in rows if item.get("unread"))
    return "\n".join(_notif_row_html(item, now, "notif-bell") for item in rows), unread


# ---------------------------------------------------------------------------
# Home inbox (``FREEDA_HOME_INBOX``)
#
# ``home_html()`` renders from this cache so the UI thread never calls Gmail;
# ``WorkspaceApi.inbox_refresh()`` (the card's Refresh, on a bridge thread) is
# the only writer. The flag is off by default, so the card keeps its demo body.
# ---------------------------------------------------------------------------
_INBOX_LOCK = threading.Lock()
_INBOX_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_INBOX_TTL = 120.0
# The expandable list (§13): the newest messages across sources, unread first
# then read. `_INBOX_PREVIEW` show in the mini card; the rest sit behind
# "Show more" up to `_INBOX_EXPANDED`. `_INBOX_FETCH` is the newest fetched per
# source, and `_INBOX_QUERY` reads the inbox (read + unread) so the expanded view
# can include the newest read mail.
_INBOX_PREVIEW = 5
_INBOX_EXPANDED = 15
_INBOX_FETCH = 15
_INBOX_QUERY = "in:inbox"

# The Outlook leg of the same card (scope §12): its own cache + TTL, merged in
# only when both FREEDA_HOME_INBOX and FREEDA_OFFICE_365 are on.
_OUTLOOK_INBOX_LOCK = threading.Lock()
_OUTLOOK_INBOX_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_OUTLOOK_INBOX_TTL = 120.0


def _inbox_note_html(text: str) -> str:
    import html as _html

    return ('<p class="py-3 text-xs text-[#7f8ca8] leading-relaxed">'
            + _html.escape(text) + "</p>")


def _inbox_rows_html(rows: list[dict[str, Any]], now: float) -> str:
    """The newest threads as rows: subject, sender + snippet, and relative age.

    Gmail rows link to Gmail with a sky dot and a sky "Gmail" chip; Outlook rows
    (``source == "outlook"``) link to Outlook with a violet dot and chip. Read rows
    are dimmed with a grey dot. Rows past ``_INBOX_PREVIEW`` carry ``inbox-extra
    hidden`` so "Show more" reveals them.
    """
    import html as _html

    parts = []
    for i, item in enumerate(rows):
        mid = _html.escape(str(item.get("id") or ""))
        sender = _html.escape(str(item.get("sender") or "")) or "(unknown sender)"
        subject = _html.escape(str(item.get("subject") or "")) or "(no subject)"
        snippet = _html.escape(str(item.get("snippet") or ""))
        ts = float(item.get("ts") or 0.0)
        when = _html.escape(_relative_age(now - ts)) if ts else ""
        detail = sender + ((" &middot; " + snippet) if snippet else "")
        is_read = bool(item.get("read"))
        if str(item.get("source") or "") == "outlook":
            href = str(item.get("url") or "") or "https://outlook.office.com/mail/"
            dot = "bg-violet-400"
            tag = ('<span class="ml-2 px-1.5 py-0.5 rounded bg-violet-500/15 '
                   'border border-violet-400/30 text-[10px] font-mono text-violet-300 '
                   'align-middle">Outlook</span>')
        else:
            href = "https://mail.google.com/mail/u/0/#inbox/" + mid
            dot = "bg-[#38bdf8]"
            tag = ('<span class="ml-2 px-1.5 py-0.5 rounded bg-sky-500/15 '
                   'border border-sky-400/30 text-[10px] font-mono text-sky-300 '
                   'align-middle">Gmail</span>')
        if is_read:
            dot = "bg-[#3b4a63]"
        row_class = ("inbox-mail-row py-3 flex items-start justify-between gap-3 "
                     "hover:bg-[#0d2650]/40 rounded transition-colors"
                     + (" inbox-extra hidden" if i >= _INBOX_PREVIEW else "")
                     + (" opacity-70" if is_read else ""))
        parts.append(
            '<a href="' + _html.escape(href) + '" target="_blank" '
            'rel="noopener" class="' + row_class + '">'
            '<div class="flex items-start gap-3 min-w-0">'
            '<span class="w-2 h-2 rounded-full ' + dot + ' mt-1.5 shrink-0"></span>'
            '<div class="min-w-0">'
            '<div class="text-[13px] font-medium text-[#f8fafc] truncate">' + subject + tag + '</div>'
            '<div class="text-xs text-[#7f8ca8] truncate">' + detail + '</div>'
            '</div></div>'
            '<span class="text-[11px] font-mono text-[#64748b] shrink-0">' + when + '</span>'
            '</a>'
        )
    return "\n".join(parts)


def _inbox_more_html() -> str:
    """The "Show more" button the page toggles (only when rows exceed the preview)."""
    return ('<button type="button" id="inboxMoreBtn" aria-expanded="false" '
            'class="inbox-more w-full mt-2 py-1.5 rounded-full border border-[#194b8c] '
            'text-[11px] font-medium text-[#38bdf8] hover:text-white hover:border-[#2d88ff] '
            'transition-colors cursor-pointer">Show more</button>')


def _inbox_source_order(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One inbox's rows, unread first then newest first within each group."""
    unread = sorted((r for r in rows if not r.get("read")),
                    key=lambda r: float(r.get("ts") or 0.0), reverse=True)
    read = sorted((r for r in rows if r.get("read")),
                  key=lambda r: float(r.get("ts") or 0.0), reverse=True)
    return unread + read


def _merge_inbox_sources(buckets: list[list[dict[str, Any]]], cap: int) -> list[dict[str, Any]]:
    """Interleave the inboxes so no single source crowds the others off the card.

    Each bucket is one source's rows; it is ordered unread-first, newest-first by
    :func:`_inbox_source_order`. We take one row per source in turn until ``cap`` is
    reached, so a chatty inbox (many newer messages) cannot hide another inbox's
    newest mail. A single non-empty source keeps its own order.
    """
    orders = [_inbox_source_order(b) for b in buckets if b]
    merged: list[dict[str, Any]] = []
    i = 0
    while len(merged) < cap and any(i < len(order) for order in orders):
        for order in orders:
            if i < len(order):
                merged.append(order[i])
                if len(merged) >= cap:
                    break
        i += 1
    return merged


def _gmail_inbox_html() -> dict[str, str]:
    """The Home inbox card's live state, or the demo mode when the flag is off.

    Never touches the network. Merges the owner's Gmail and (when
    ``FREEDA_OFFICE_365`` is on) Outlook, newest first. The mini card shows the
    first ``_INBOX_PREVIEW``; a "Show more" button (``more``) reveals the rest up
    to ``_INBOX_EXPANDED``. Unread rows come before recently-read ones. A cold or
    stale cache shows the last rows (or a short loading note) and asks the page to
    refresh through the bridge.
    """
    if not gmail_inbox.enabled():
        return {"mode": "demo", "badge": "3 Unread", "rows": "", "refresh": "0", "more": ""}

    now = time.time()
    use_outlook = outlook_inbox.enabled()
    gmail_ready = gmail_inbox.available()
    outlook_ready = use_outlook and outlook_inbox.available()
    if not gmail_ready and not outlook_ready:
        hint = gmail_inbox.setup_hint() or "Gmail is not connected."
        return {"mode": "live", "badge": "Not set up",
                "rows": _inbox_note_html(hint), "refresh": "0", "more": ""}

    gmail_rows: list[dict[str, Any]] = []
    outlook_rows: list[dict[str, Any]] = []
    notes: list[str] = []
    stale = False
    cold = False

    if gmail_ready:
        with _INBOX_LOCK:
            snap = dict(_INBOX_CACHE)
        grown = list(snap.get("rows") or [])
        gerr = str(snap.get("error") or "")
        gmail_rows = grown
        gcold = snap.get("status") != "ready"
        cold = cold or gcold
        stale = stale or gcold or (now - float(snap.get("at") or 0.0)) >= _INBOX_TTL
        if gerr and grown:
            notes.append("Gmail refresh failed: " + gerr)
        elif gerr:
            notes.append(gmail_inbox.error_note(gerr))
    else:
        notes.append(gmail_inbox.setup_hint() or "Gmail is not connected.")

    if outlook_ready:
        with _OUTLOOK_INBOX_LOCK:
            osnap = dict(_OUTLOOK_INBOX_CACHE)
        orows = list(osnap.get("rows") or [])
        oerr = str(osnap.get("error") or "")
        outlook_rows = orows
        ocold = osnap.get("status") != "ready"
        cold = cold or ocold
        stale = stale or ocold or (now - float(osnap.get("at") or 0.0)) >= _OUTLOOK_INBOX_TTL
        if oerr and orows:
            notes.append("Outlook refresh failed: " + oerr)
        elif oerr:
            notes.append("Could not read Outlook: " + oerr)
    elif use_outlook:
        notes.append(outlook_inbox.setup_hint() or "Outlook is not connected.")

    rows = _merge_inbox_sources([gmail_rows, outlook_rows], _INBOX_EXPANDED)
    unread_shown = sum(1 for r in rows if not r.get("read"))
    refresh = "1" if (stale or cold) else "0"

    if rows:
        body = _inbox_rows_html(rows, now) + "".join(_inbox_note_html(n) for n in notes)
        badge = f"{unread_shown} unread" if unread_shown else "Recent"
        more = _inbox_more_html() if len(rows) > _INBOX_PREVIEW else ""
        return {"mode": "live", "badge": badge, "rows": body, "refresh": refresh,
                "more": more}
    if notes:
        return {"mode": "live", "badge": "Inbox",
                "rows": "".join(_inbox_note_html(n) for n in notes),
                "refresh": refresh, "more": ""}
    if cold:
        return {"mode": "live", "badge": "\u2026",
                "rows": _inbox_note_html("Loading your inbox\u2026"), "refresh": "1", "more": ""}
    return {"mode": "live", "badge": "All caught up",
            "rows": _inbox_note_html("You're all caught up."), "refresh": refresh, "more": ""}


def _inbox_cache_fetch() -> dict[str, Any]:
    """Read Gmail into the cache and return the new snapshot (bridge thread only).

    A failed read keeps the last good rows and just records the reason, so a
    transient failure (an SSL "record layer failure" on a reused connection) never
    blanks the card; the next successful read replaces them.
    """
    try:
        rows, error = gmail_inbox.fetch(limit=_INBOX_FETCH, query=_INBOX_QUERY)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _INBOX_LOCK:
        previous = list(_INBOX_CACHE.get("rows") or [])
        keep = bool(error) and not rows and bool(previous)
        _INBOX_CACHE.update({"at": time.time(), "rows": previous if keep else rows,
                             "error": error, "status": "ready"})
        return dict(_INBOX_CACHE)


def _outlook_inbox_fetch() -> dict[str, Any]:
    """Read the Outlook inbox into its cache (bridge thread only)."""
    try:
        rows, error = outlook_inbox.fetch(limit=_INBOX_FETCH)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _OUTLOOK_INBOX_LOCK:
        _OUTLOOK_INBOX_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                     "status": "ready"})
        return dict(_OUTLOOK_INBOX_CACHE)


_OUTLOOK_CAL_LOCK = threading.Lock()
_OUTLOOK_CAL_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_OUTLOOK_CAL_TTL = 120.0


def _outlook_calendar_state() -> dict[str, Any]:
    """Today's Outlook events from the cache: the rows and whether to refresh."""
    if not (m365_session.enabled() and m365_session.available()):
        return {"rows": [], "refresh": "0"}
    with _OUTLOOK_CAL_LOCK:
        snap = dict(_OUTLOOK_CAL_CACHE)
    fresh = (snap.get("status") == "ready"
             and (time.time() - float(snap.get("at") or 0.0)) < _OUTLOOK_CAL_TTL)
    return {"rows": list(snap.get("rows") or []), "refresh": "0" if fresh else "1"}


def _outlook_calendar_fetch() -> dict[str, Any]:
    """Read today's Outlook events into the cache (bridge thread only)."""
    import datetime as _dt

    today = _dt.date.today().isoformat()
    try:
        rows, error = m365_calendar.fetch_events(today, today, limit=50)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _OUTLOOK_CAL_LOCK:
        _OUTLOOK_CAL_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                   "status": "ready"})
        return dict(_OUTLOOK_CAL_CACHE)


def _outlook_calendar_row(row: dict[str, Any]) -> dict[str, Any]:
    """One Outlook event as a widget row (kind 'outlook')."""
    detail = " · ".join(t for t in (str(row.get("location") or ""),
                                    "Teams" if row.get("teams") else "") if t)
    return {"kind": "outlook", "id": str(row.get("id") or ""),
            "title": str(row.get("subject") or "(no subject)"),
            "start": int(row.get("start") or 0), "end": int(row.get("end") or 0),
            "all_day": bool(row.get("all_day")), "detail": detail, "notes": ""}


def _google_calendar_row(row: dict[str, Any]) -> dict[str, Any]:
    """One Google Calendar event as a widget row (kind 'google')."""
    detail = " · ".join(t for t in (str(row.get("location") or ""),
                                    "Google Meet" if row.get("meet") else "") if t)
    return {"kind": "google", "id": str(row.get("id") or ""),
            "title": str(row.get("subject") or "(no subject)"),
            "start": int(row.get("start") or 0), "end": int(row.get("end") or 0),
            "all_day": bool(row.get("all_day")), "detail": detail, "notes": ""}


_GOOGLE_CAL_LOCK = threading.Lock()
_GOOGLE_CAL_CACHE: dict[str, Any] = {"at": 0.0, "rows": [], "error": "", "status": "cold"}
_GOOGLE_CAL_TTL = 120.0


def _google_calendar_state() -> dict[str, Any]:
    """Today's Google Calendar events from the cache: the rows and whether to refresh."""
    if not (google_calendar.enabled() and google_calendar.available()):
        return {"rows": [], "refresh": "0"}
    with _GOOGLE_CAL_LOCK:
        snap = dict(_GOOGLE_CAL_CACHE)
    fresh = (snap.get("status") == "ready"
             and (time.time() - float(snap.get("at") or 0.0)) < _GOOGLE_CAL_TTL)
    return {"rows": list(snap.get("rows") or []), "refresh": "0" if fresh else "1"}


def _google_calendar_fetch() -> dict[str, Any]:
    """Read today's Google Calendar events into the cache (bridge thread only)."""
    import datetime as _dt

    today = _dt.date.today().isoformat()
    try:
        rows, error = google_calendar.fetch_events(today, today, limit=50)
    except Exception as exc:  # noqa: BLE001 - a read must never break the bridge
        rows, error = [], f"{type(exc).__name__}: {exc}"
    with _GOOGLE_CAL_LOCK:
        _GOOGLE_CAL_CACHE.update({"at": time.time(), "rows": rows, "error": error,
                                  "status": "ready"})
        return dict(_GOOGLE_CAL_CACHE)


def _human_due(epoch: Any) -> str:
    import time as _time
    try:
        ts = int(epoch)
    except (TypeError, ValueError):
        return ""
    return _time.strftime("%a %d %b, %H:%M", _time.localtime(ts))


def _tasks_html() -> dict[str, Any]:
    """The task planner's fragments for the Home tasks widget.

    Returns the goal cards, each group's rows, the counts the badge/filters show
    and the "N open" label. Any failure returns empty fragments so the Home view
    still renders.
    """
    import html as _html
    import time

    empty = {"counts": {"all": 0, "open": 0, "freeda": 0, "me": 0, "overdue": 0,
                        "goals": 0},
             "goals": "", "freeda": "", "me": "", "goal_options": "",
             "ak5_board": ""}
    try:
        from freeda_core import tasks as store

        counts = store.summary()
        goal_rows = store.goals()
        grouped = store.groups()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return empty

    ak5_board = ""
    try:
        from freeda_core import ak5
        if ak5.enabled():
            board_counts = ak5.board_counts()
            ak5_board = (
                '<div class="mt-3 p-2.5 rounded bg-[#091128]/90 border border-[#1e294f]">'
                '<div class="flex items-center justify-between gap-2">'
                '<span class="text-[11px] font-semibold uppercase tracking-wider text-sky-300">'
                'AK5 board · ' + _html.escape(ak5.default_board()) + '</span>'
                '<span class="text-[10px] font-mono text-[#7f8ca8]">Snapshot · read only</span>'
                '</div><div class="mt-1.5 flex flex-wrap gap-3 text-[11px] text-[#94a3b8]">'
                '<span>Assigned ' + str(board_counts["assigned"]) + '</span>'
                '<span>Blocked ' + str(board_counts["blocked"]) + '</span>'
                '<span>Awaiting review ' + str(board_counts["awaiting_review"]) + '</span>'
                '</div></div>')
    except Exception:  # noqa: BLE001 - optional board must not break Home
        pass

    now = time.time()

    def tag(task: dict) -> str:
        if task.get("status") == "done":
            return "bg-[#131c3d] border border-[#2b3867] text-[#94a3b8]", "Done"
        due = task.get("due")
        if due is not None and float(due) <= now:
            return "bg-amber-500/15 border border-amber-400/30 text-amber-300", "Overdue"
        if due is not None:
            return "bg-sky-500/15 border border-sky-400/30 text-sky-300", _human_due(due)
        return "bg-indigo-500/15 border border-indigo-400/30 text-indigo-300", \
            str(task.get("cadence") or "once").capitalize()

    def row_html(task: dict) -> str:
        tid = _html.escape(str(task.get("id") or ""))
        title = _html.escape(str(task.get("title") or ""))
        done = task.get("status") == "done"
        cls, when = tag(task)
        other = "freeda" if task.get("assignee") == "me" else "me"
        notes = _html.escape(str(task.get("notes") or ""))
        ticket = _html.escape(str(task.get("ticket") or ""), quote=True)
        ticket_badge = ('<span class="px-1.5 py-0.5 rounded bg-sky-500/10 border '
                        'border-sky-400/25 text-sky-300 text-[10px] font-mono">'
                        + ticket + '</span>') if ticket else ""
        return (
            '<div class="plan-task-row py-2.5" data-task-id="' + tid
            + '" data-task-done="' + ("true" if done else "false") + '">'
            '<div class="flex items-center justify-between gap-2">'
            '<label class="flex items-center gap-2.5 min-w-0 cursor-pointer select-none">'
            '<input type="checkbox" class="task-checkbox w-4 h-4 rounded border-[#475569] '
            'bg-[#091128] text-sky-500 focus:ring-0 cursor-pointer"'
            + (" checked" if done else "") + ' />'
            '<span class="task-title text-[13.5px] font-normal text-[#f8fafc] truncate'
            + (" line-through text-[#64748b]" if done else "") + '">' + title + '</span></label>'
            '<div class="flex items-center gap-1.5 shrink-0">'
            '<span class="task-tag px-2 py-0.5 rounded ' + cls + ' text-[10px] font-mono">'
            + when + '</span>'
            + ticket_badge +
            '<button type="button" class="task-assign-btn px-1.5 py-0.5 rounded btn-secondary '
            'text-[10px] cursor-pointer" data-task-assign="' + other
            + '" title="Assign to ' + other + '">→ ' + other.capitalize() + '</button>'
            '<button type="button" class="task-delete-btn px-1.5 py-0.5 rounded btn-secondary '
            'text-[10px] cursor-pointer" title="Delete task">×</button>'
            '</div></div>'
            + ('<div class="mt-1 pl-6 text-[11px] text-[#7f8ca8]">' + notes + '</div>'
               if notes else "")
            + '</div>'
        )

    def group_html(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return '<p class="py-3 text-xs text-[#7f8ca8]">Nothing here yet.</p>'
        return "".join(row_html(t) for t in rows[:12])

    def goal_html(goal: dict[str, Any]) -> str:
        gid = _html.escape(str(goal.get("id") or ""))
        title = _html.escape(str(goal.get("title") or ""))
        total = int(goal.get("total") or 0)
        done = int(goal.get("done") or 0)
        pct = int(round((done / total) * 100)) if total else 0
        due = (", due " + _html.escape(_human_due(goal["due"]))) if goal.get("due") else ""
        return (
            '<div class="goal-row p-2.5 rounded bg-[#091128]/90 border border-[#1e294f]" '
            'data-goal-id="' + gid + '">'
            '<div class="flex items-center justify-between gap-2">'
            '<span class="text-[12.5px] font-medium text-[#f8fafc] truncate">' + title + '</span>'
            '<button type="button" class="goal-delete-btn px-1.5 py-0.5 rounded btn-secondary '
            'text-[10px] cursor-pointer" title="Delete goal">×</button></div>'
            '<div class="mt-1.5 h-1.5 rounded bg-[#0c1530] overflow-hidden">'
            '<div class="h-full bg-sky-500" style="width:' + str(pct) + '%"></div></div>'
            '<div class="mt-1 flex items-center justify-between text-[10px] font-mono">'
            '<span class="text-indigo-300">' + _html.escape(str(goal.get("kind") or ""))
            + ' · ' + str(done) + '/' + str(total) + ' done</span>'
            '<span class="text-[#7f8ca8]">' + due.lstrip(", ") + '</span></div></div>'
        )

    fragment = {
        "counts": counts,
        "freeda": group_html(grouped.get("freeda", [])),
        "me": group_html(grouped.get("me", [])),
        "goals": ("".join(goal_html(g) for g in goal_rows[:6]) if goal_rows else
                  '<p class="py-2 text-xs text-[#7f8ca8]">No goals yet.</p>'),
        "goal_options": "".join(
            '<option value="' + _html.escape(str(g["id"]), quote=True) + '">'
            + _html.escape(str(g["title"])) + '</option>' for g in goal_rows),
        "ak5_board": ak5_board,
    }
    return fragment


def _approvals_counts() -> dict[str, int]:
    """Live approvals-hub counts: pending cards + memory-inbox proposals."""
    actions = 0
    try:
        import approvals

        actions = int(approvals.BROKER.pending_count())
    except Exception:  # noqa: BLE001 - a missing broker is simply zero
        actions = 0
    weekly = 0
    try:
        from freeda_core import mem

        weekly = len(mem.proposed("owner", k=100))
    except Exception:  # noqa: BLE001
        weekly = 0
    ihsan = 0
    if _ihsan_demo_on():
        try:
            from freeda_core.ihsan_demo import home

            ihsan = int(home.approvals_count())
        except Exception:  # noqa: BLE001 - a broken demo is simply zero
            ihsan = 0
    return {"actions": actions, "weekly": weekly, "plan": 0, "ihsan": ihsan}


def _brief_saved() -> Optional[dict[str, Any]]:
    """Today's saved brief (``FREEDA_DAILY_BRIEF``), or ``None``. Never raises."""
    try:
        from freeda_core import brief

        if not brief.enabled():
            return None
        return brief.read()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return None


def _brief_lines_map() -> dict[str, str]:
    """The brief's lines keyed by label (empty when there is no brief)."""
    saved = _brief_saved()
    if not saved:
        return {}
    try:
        from freeda_core import brief

        return {label: text for label, text in brief.brief_lines(saved)}
    except Exception:  # noqa: BLE001
        return {}


def _brief_bullets_html() -> str:
    """The brief as the Home design's bullet list, for the "Your brief" card."""
    saved = _brief_saved()
    if not saved:
        return ""
    import html as _html

    try:
        from freeda_core import brief

        rows = brief.brief_lines(saved)
    except Exception:  # noqa: BLE001
        return ""
    items = "".join(
        '<li><span class="text-slate-200">' + _html.escape(label) + ':</span> '
        + _html.escape(text) + '</li>' for label, text in rows)
    return ('<p class="text-[#cbd5e1]">Your brief for today is ready '
            '(<span class="text-white font-medium">' + str(len(rows))
            + ' items</span>):</p>'
            '<ul class="list-disc pl-5 space-y-1 text-xs text-[#94a3b8]">'
            + items + '</ul>')


def _brief_row_text(label: str) -> str:
    """One brief line's text (escaped) for a design card row."""
    import html as _html

    return _html.escape(_brief_lines_map().get(label, ""))


def _brief_card_html() -> str:
    """The Home daily-brief card: today's saved brief (``FREEDA_DAILY_BRIEF``).

    Read-only and never touches the network: it shows what the 08:00 loop already
    wrote, or nothing when the feature is off or no brief exists yet.
    """
    import html as _html

    saved = _brief_saved()
    if not saved:
        return ""
    day = _html.escape(str(saved.get("day") or ""))
    body = _html.escape(str(saved.get("text") or ""))
    return (
        '<article class="cos-card p-5">'
        '<div class="flex items-center justify-between gap-2">'
        '<span class="text-[11px] font-semibold uppercase tracking-wider text-sky-300">'
        'Daily brief</span>'
        '<span class="text-[10px] font-mono text-[#7f8ca8]">' + day + '</span>'
        '</div>'
        '<pre class="mt-2 whitespace-pre-wrap text-[12px] leading-relaxed '
        'text-[#cbd5e1] font-sans">' + body + '</pre></article>')


def _calendar_event_over(row: dict[str, Any], now: float) -> bool:
    """True for a calendar event whose end time has passed.

    The Home Calendar & Meetings widget hides these instead of deleting them, so
    an event drops off as soon as it is over but stays in the store. Reminders and
    tasks (``end`` is None) are never hidden this way.
    """
    if str(row.get("kind")) not in ("event", "outlook", "google"):
        return False
    end = row.get("end")
    if not end:
        return False
    try:
        return int(end) <= float(now)
    except (TypeError, ValueError):
        return False


def _calendar_html() -> dict[str, Any]:
    """The Calendar & Meetings widget: today's agenda and its badge/date.

    Events come from the calendar store; due reminders and open tasks with a due
    time today appear in the same list (read at render time, not copied).
    """
    import html as _html
    import time

    empty = {"rows": '<p class="py-3 text-xs text-[#7f8ca8]">Nothing scheduled today.</p>',
             "badge": "Nothing today", "date": "", "refresh": "0"}
    try:
        from freeda_core import calendar as store

        rows = store.today()
        date_label = time.strftime("%a, %b %d")
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return empty

    now = time.time()
    next_event = next((r["id"] for r in rows
                       if r["kind"] == "event" and int(r["start"]) >= now), None)

    def when(row: dict[str, Any]) -> str:
        if row.get("all_day"):
            return "All day"
        return time.strftime("%H:%M", time.localtime(int(row["start"])))

    def details(row: dict[str, Any]) -> str:
        bits = []
        if row.get("end") and not row.get("all_day"):
            bits.append(when(row) + " – " + time.strftime(
                "%H:%M", time.localtime(int(row["end"]))))
        if row.get("detail"):
            bits.append(str(row["detail"]))
        return " · ".join(bits)

    def row_html(row: dict[str, Any]) -> str:
        kind = row["kind"]
        cid = _html.escape(str(row.get("id") or ""))
        title = _html.escape(str(row.get("title") or ""))
        chip = {
            "event": "bg-sky-500/15 border border-sky-400/30 text-sky-300",
            "reminder": "bg-amber-500/15 border border-amber-400/30 text-amber-300",
            "task": "bg-emerald-500/15 border border-emerald-400/30 text-emerald-300",
            "outlook": "bg-violet-500/15 border border-violet-400/30 text-violet-300",
            "google": "bg-rose-500/15 border border-rose-400/30 text-rose-300",
        }[kind]
        time_cls = ("text-sky-300" if kind == "event"
                    else "text-amber-300" if kind == "reminder"
                    else "text-emerald-300" if kind == "task"
                    else "text-violet-300" if kind == "outlook" else "text-rose-300")
        next_chip = ('<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 border '
                     'border-emerald-400/30 text-[10px] font-mono text-emerald-400 shrink-0">'
                     'Next</span>' if row["id"] == next_event else "")
        actions = ""
        if kind == "event" and row.get("notes"):
            actions += ('<button type="button" class="meeting-prep-btn px-2.5 py-1.5 rounded '
                        'btn-secondary text-xs font-medium cursor-pointer" data-meeting-prep="'
                        + _html.escape(title, quote=True) + '" data-meeting-notes="'
                        + _html.escape(str(row["notes"]), quote=True) + '">Prep Brief</button>')
        if kind == "event":
            actions += ('<button type="button" class="cal-delete-btn px-2 py-1 rounded '
                        'btn-secondary text-[11px] cursor-pointer" title="Delete event">×</button>')
        return (
            '<div class="cal-row py-3 first:pt-0 flex flex-col sm:flex-row sm:items-center '
            'justify-between gap-3" data-cal-id="' + cid + '" data-cal-kind="' + kind + '">'
            '<div class="flex items-start gap-3 min-w-0">'
            '<div class="px-2.5 py-1 rounded bg-[#091128] border border-[#1e294f] text-xs '
            'font-mono shrink-0 ' + time_cls + '">' + when(row) + '</div>'
            '<div class="min-w-0"><div class="flex items-center gap-2">'
            '<span class="text-[14px] font-medium text-[#f8fafc] truncate">' + title + '</span>'
            '<span class="px-1.5 py-0.5 rounded ' + chip + ' text-[10px] font-mono shrink-0">'
            + kind.capitalize() + '</span>' + next_chip + '</div>'
            '<p class="mt-0.5 text-xs text-[#7f8ca8] truncate">' + details(row) + '</p>'
            '</div></div>'
            '<div class="flex items-center gap-2 shrink-0">' + actions + '</div>'
            '</div>'
        )

    outlook = _outlook_calendar_state()
    google = _google_calendar_state()
    rows = (rows + [_outlook_calendar_row(r) for r in outlook["rows"]]
            + [_google_calendar_row(r) for r in google["rows"]])
    # An event that has already ended drops off the widget (it stays in the store).
    rows = [row for row in rows if not _calendar_event_over(row, now)]
    refresh = "1" if (outlook["refresh"] == "1" or google["refresh"] == "1") else "0"

    return {
        "rows": "".join(row_html(r) for r in rows[:16]),
        "badge": f"{len(rows)} today" if rows else "Nothing today",
        "date": date_label,
        "refresh": refresh,
    }


def _home_orb_page() -> str:
    """The mini orb's orb-only page, base64 for the Home card's orb iframe.

    ``home_html()`` puts this in a ``data-`` attribute; the page's own script
    decodes it into the iframe's ``srcdoc``, so the launcher orb and the Home
    card orb are one implementation (``mini_orb.ORBCARD_PAGE``). Base64 keeps a
    script document out of the HTML text (the page has no prompt box), and the
    attribute stays inert. Empty when the launcher module is unavailable, so the
    Home view still renders without its orb.
    """
    import base64

    try:
        import mini_orb

        return base64.b64encode(mini_orb.ORBCARD_PAGE.encode("utf-8")).decode("ascii")
    except Exception:  # noqa: BLE001 - the Home view must render without the orb
        return ""


def _reminders_html() -> tuple[str, int]:
    """The Reminders widget's rows and due count, from the owner's reminders."""
    import html as _html
    import time

    try:
        from freeda_core import reminders as store

        rows = store.items()
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return "", 0
    if not rows:
        return '<p class="py-3 text-xs text-[#7f8ca8]">No reminders yet.</p>', 0
    now = time.time()
    due_count = sum(1 for item in rows if not item.get("done"))
    parts = []
    for item in rows:
        rid = _html.escape(str(item.get("id") or ""))
        text = _html.escape(str(item.get("text") or ""))
        source = _html.escape(str(item.get("source") or "")) or "Freeda reminder"
        done = bool(item.get("done"))
        due = float(item.get("due") or 0)
        overdue = (not done) and due <= now
        if done:
            tag_cls = "bg-[#131c3d] border border-[#2b3867] text-[#cbd5e1]"
            when = "Done"
        elif overdue:
            tag_cls = "bg-amber-500/15 border border-amber-400/30 text-amber-300"
            when = "Overdue"
        else:
            tag_cls = "bg-sky-500/15 border border-sky-400/30 text-sky-300"
            when = _html.escape(_human_due(due))
        parts.append(
            '<div data-reminder-id="' + rid + '" data-reminder-done="'
            + ("true" if done else "false") + '" class="reminder-row py-3 flex items-center '
            'justify-between gap-3' + (" opacity-60" if done else "") + '">'
            '<label class="flex items-start gap-3 min-w-0 cursor-pointer select-none">'
            '<input type="checkbox" class="reminder-checkbox mt-0.5 w-4 h-4 rounded border-[#475569] '
            'bg-[#091128] text-sky-500 focus:ring-0 cursor-pointer"' + (" checked" if done else "")
            + ' /><div class="min-w-0"><div class="reminder-title text-[13.5px] font-medium text-[#f8fafc] '
            'truncate' + (" line-through text-[#64748b]" if done else "") + '">' + text + '</div>'
            '<div class="text-xs text-[#7f8ca8] truncate">' + source + '</div></div></label>'
            '<div class="flex items-center gap-2 shrink-0">'
            f'<span class="reminder-time-tag px-2 py-0.5 rounded {tag_cls} text-[11px] font-mono">{when}</span>'
            '<button type="button" class="reminder-snooze-btn px-2 py-0.5 rounded btn-secondary text-[11px] '
            'cursor-pointer" title="Snooze 1 hour">+1h</button></div></div>'
        )
    return "\n".join(parts), due_count


_CAREER_STATE_STYLE = {
    "applied":     ("bg-emerald-500/15 border border-emerald-400/30 text-emerald-300", "applied"),
    "tailored":    ("bg-emerald-500/15 border border-emerald-400/30 text-emerald-300", "tailored"),
    "shortlisted": ("bg-sky-500/15 border border-sky-400/30 text-sky-300", "shortlisted"),
    "briefed":     ("bg-indigo-500/15 border border-indigo-400/30 text-indigo-300", "briefed"),
    "failed":      ("bg-red-500/15 border border-red-400/30 text-red-300", "failed"),
    "new":         ("bg-amber-500/15 border border-amber-400/30 text-amber-300", "new"),
}


def _career_score_style(score: int) -> str:
    if score >= 85:
        return "bg-emerald-500/15 border border-emerald-400/30 text-emerald-300"
    if score >= 70:
        return "bg-sky-500/15 border border-sky-400/30 text-sky-300"
    return "bg-amber-500/15 border border-amber-400/30 text-amber-300"


def _career_html() -> dict[str, str]:
    """The Home career widgets' fragments from the owner's briefing and job store.

    Gated by ``FREEDA_CAREER``: when it is off, both widgets show an "off" state
    and no career file or database is touched, so the flag-off path is unchanged.
    """
    import html as _html

    def esc(value: Any) -> str:
        return _html.escape(str(value or ""))

    off = {
        "status_span": ('<span id="careerStatusText" class="text-xs font-medium '
                        'text-[#7f8ca8]">Career agent off</span>'),
        "score": "—",
        "arc": "0 220",
        "count": "Enable FREEDA_CAREER to see your briefing.",
        "role": "No briefing yet",
        "subtext": "Set your CV and preferences to start.",
        "drawer": "",
        "badge": "0 shortlisted",
        "rows": '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "cards": '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "active_badge": "0 shortlisted",
    }
    try:
        from freeda_core import career
        from freeda_core.career import briefing as brief, store
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return off
    if not career.enabled():
        return off
    try:
        jobs = store.list_jobs(limit=6)
        shortlisted = (store.count(state="shortlisted") + store.count(state="tailored")
                       + store.count(state="applied"))
        data = brief.read("today") or {}
    except Exception:  # noqa: BLE001 - the Home view must render even if this fails
        return off

    counts = data.get("counts") or {}
    top = jobs[0] if jobs else None
    score_int = 0
    if top and top.get("score") is not None:
        try:
            score_int = max(0, min(100, int(round(float(top["score"])))))
        except (TypeError, ValueError):
            score_int = 0
    new = int(counts.get("new") or 0)
    if not data:
        new = sum(1 for job in jobs if str(job.get("state") or "") in ("new", "briefed"))

    # One briefing-style card per shortlisted (or progressed) role. A role appears
    # here the moment it is shortlisted and keeps its place through tailored/applied.
    active_states = ("shortlisted", "tailored", "applied")
    try:
        active = [job for job in store.list_jobs(limit=100)
                  if str(job.get("state") or "") in active_states]
    except Exception:  # noqa: BLE001 - the widget must render even if the store fails
        active = []

    def _score_of(job: dict[str, Any]) -> float:
        try:
            return float(job.get("score") or 0)
        except (TypeError, ValueError):
            return 0.0

    active.sort(key=_score_of, reverse=True)
    state_text = {"shortlisted": "CV-aligned role",
                  "tailored": "Tailored draft ready",
                  "applied": "Application submitted"}
    cards = []
    for job in active:
        state = str(job.get("state") or "shortlisted")
        chip_cls, _ = _CAREER_STATE_STYLE.get(state, _CAREER_STATE_STYLE["new"])
        card_score = max(0, min(100, int(round(_score_of(job)))))
        arc = f"{round(220 * card_score / 100)} 220"
        where = " · ".join(part for part in
                           (esc(job.get("company")), esc(job.get("location"))) if part)
        cards.append(
            '<div class="rounded-lg border border-[#1e294f] bg-[#091128]/60 p-4">'
            '<div class="flex items-center justify-between gap-2">'
            '<div class="flex items-center gap-2.5 text-xs tracking-wider uppercase min-w-0">'
            '<span class="font-mono text-[#7f8ca8] shrink-0">SHORTLISTED</span>'
            f'<span class="font-medium text-[#7f8ca8] truncate">{where}</span></div>'
            f'<span class="px-2 py-0.5 rounded {chip_cls} text-[10px] font-mono shrink-0">'
            f'{esc(state)}</span></div>'
            '<div class="mt-3 flex items-center gap-4">'
            '<div class="relative w-[68px] h-[68px] shrink-0 flex items-center justify-center">'
            '<svg class="w-full h-full -rotate-90" viewBox="0 0 84 84" aria-hidden="true">'
            '<circle cx="42" cy="42" r="35" fill="none" stroke="#18274d" stroke-width="4.5" '
            'stroke-dasharray="220" stroke-linecap="round" />'
            f'<circle cx="42" cy="42" r="35" fill="none" stroke="#1d8cf8" stroke-width="4.5" '
            f'stroke-dasharray="{arc}" stroke-dashoffset="0" stroke-linecap="round" /></svg>'
            '<div class="absolute inset-0 flex flex-col items-center justify-center text-center leading-none">'
            f'<span class="text-[17px] font-semibold text-[#f8fafc] tracking-tight">{card_score}</span>'
            '<span class="mt-1 text-[10px] font-normal text-[#7f8ca8]">match</span></div></div>'
            '<div class="min-w-0">'
            f'<h4 class="text-[15px] font-semibold text-[#f8fafc] leading-snug truncate">'
            f'{esc(job.get("title") or "(no title)")}</h4>'
            f'<p class="mt-1 text-xs text-[#7f8ca8] leading-relaxed">{state_text.get(state, "CV-aligned role")}</p>'
            '</div></div>'
            f'<button type="button" class="career-about-btn mt-3 pt-3 border-t border-[#1e294f] w-full '
            f'text-left cursor-pointer text-xs font-medium text-[#38bdf8] hover:text-sky-300" '
            f'data-career-role="{esc(job.get("id"))}">+ About This Role</button></div>')

    if top:
        role = esc(top.get("title") or "(no title)")
        company = esc(top.get("company") or "")
        role = f"{role} &middot; {company}" if company else role
        state = str(top.get("state") or "")
        subtext = {"tailored": "Tailored draft ready",
                   "applied": "Application submitted"}.get(state, "CV-aligned role")
    else:
        role = "No roles yet"
        subtext = "The next daily run will search your preferences."

    drawer = "".join(
        '<div class="flex items-center justify-between gap-2 text-[#cbd5e1]">'
        f'<span class="min-w-0 truncate">{esc(reason)}</span>'
        '<span class="font-mono text-emerald-300 shrink-0">+</span></div>'
        for reason in ((top or {}).get("reasons") or [])[:3]
    )

    rows = []
    for job in jobs:
        jid = esc(job.get("id"))
        title = esc(job.get("title") or "(no title)")
        company = esc(job.get("company") or "")
        state = str(job.get("state") or "new")
        chip_cls, state_txt = _CAREER_STATE_STYLE.get(state, _CAREER_STATE_STYLE["new"])
        try:
            job_score = int(round(float(job.get("score"))))
        except (TypeError, ValueError):
            job_score = 0
        score_cls = _career_score_style(job_score)
        if state in ("new", "briefed"):
            action, label = "shortlist", "Shortlist"
        elif state == "shortlisted":
            action, label = "dismiss", "Dismiss"
        else:
            action, label = "", ""
        button = ""
        if action:
            button = (f'<button type="button" class="career-action-btn px-2.5 py-1 rounded '
                      f'btn-secondary text-[11px] font-medium cursor-pointer" '
                      f'data-career-action="{action}" data-career-id="{jid}">{label}</button>')
        company_chip = (f'<span class="px-1.5 py-0.5 rounded bg-[#131c3d] border border-[#2b3867] '
                        f'text-[10px] font-mono text-[#94a3b8]">{company}</span>' if company else "")
        rows.append(
            '<div class="career-row py-3 flex items-start justify-between gap-3">'
            '<div class="min-w-0"><div class="flex flex-wrap items-center gap-2">'
            f'<span class="text-[13.5px] font-medium text-[#f8fafc]">{title}</span>{company_chip}'
            f'</div><p class="mt-0.5 text-xs text-[#94a3b8]">{state_txt}</p></div>'
            '<div class="flex items-center gap-2 shrink-0">'
            f'<span class="px-2 py-0.5 rounded {score_cls} text-[10px] font-mono">{job_score}</span>'
            f'<span class="px-2 py-0.5 rounded {chip_cls} text-[10px] font-mono">{state_txt}</span>'
            f'{button}</div></div>'
        )

    if data.get("setup"):
        status_text, status_cls = "Set up your CV", "text-[#7f8ca8]"
    elif not jobs:
        status_text, status_cls = "No matches yet", "text-[#7f8ca8]"
    else:
        status_text, status_cls = "Ready for review", "text-emerald-400"

    return {
        "status_span": (f'<span id="careerStatusText" class="text-xs font-medium '
                        f'{status_cls}">{status_text}</span>'),
        "score": str(score_int),
        "arc": f"{round(220 * score_int / 100)} 220",
        "count": (f"{new} new match{'es' if new != 1 else ''} &middot; "
                  f"{shortlisted} shortlisted"),
        "role": role,
        "subtext": subtext,
        "drawer": drawer,
        "badge": f"{shortlisted} shortlisted",
        "rows": "\n".join(rows) if rows
        else '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "cards": "\n".join(cards) if cards
        else '<p class="py-3 text-xs text-[#7f8ca8]">No shortlisted roles yet.</p>',
        "active_badge": f"{len(active)} shortlisted",
    }


def _bootstrap_tools() -> list[dict[str, Any]]:
    """Fallback tool list for the UI, built from ``freeda_tools.json``.

    The live list (discovered ∩ allowed) arrives from the bridge; this only
    fills the gap before that first response and in mock mode. Deriving it from
    the config keeps the page in step with whatever the user has edited.
    """
    try:
        import context as ctx

        ctx.reload_tool_config()
        membership: dict[str, set[str]] = {}
        for mode in ctx.VISIBLE_MODES:
            names = ctx.MODE_TOOL_NAMES.get(mode)
            if names is None:
                continue
            for name in names:
                membership.setdefault(name, set()).add(mode)
        every = set(membership) | set(ctx.TOOL_META)
        if ctx.MODE_TOOL_NAMES.get("work") is None:
            for name in every:
                membership.setdefault(name, set()).add("work")
        out: list[dict[str, Any]] = []
        for name in sorted(every):
            meta = ctx.TOOL_META.get(name, {})
            out.append({
                "name": name,
                "cmd": meta.get("cmd", ""),
                "desc": meta.get("desc", ""),
                "source": meta.get("source", ""),
                "modes": sorted(membership.get(name, set())),
            })
        return out
    except Exception as exc:  # pragma: no cover - page must still load
        print(f"[workspace] tool bootstrap failed: {exc}", flush=True)
        return []


def _inject_tools(html: str) -> str:
    """Replace the ``/*FREEDA_TOOLS*/[]`` placeholder with the config-derived list."""
    payload = json.dumps(_bootstrap_tools())
    return html.replace("/*FREEDA_TOOLS*/[]", payload, 1)


def _embed_ide(html: str) -> str:
    """Inline the IDE page into a hidden textarea; the overlay iframe loads it on demand."""
    import html as _html

    try:
        import ide

        source = _html.escape(ide.PAGE, quote=False)
    except Exception as exc:  # pragma: no cover - the workspace must still load
        print(f"[workspace] IDE page unavailable: {exc}", flush=True)
        source = ""
    return html.replace("__FREEDA_IDE_PAGE__", source, 1)


PAGE = _embed_ide(_inject_tools(_embed_avatar(_embed_face(PAGE))))


def _enable_turn_recovery_page(html: str) -> str:
    """Install the recovery block (default off, behind FREEDA_TURN_RECOVERY_UI).

    The card starts with Continue and Retry greyed out; a status check swaps in
    the same block with them enabled once the host confirms the previous turn
    stopped.
    """
    try:
        import turn_recovery

        if not turn_recovery.enabled():
            return html
        from turn_recovery_component import extra_actions_css, recovery_action_script

        html = html.replace("</style>", extra_actions_css() + "\n</style>", 1)
        host = "window.FREEDA_TURN_RECOVERY_ENABLED = true;\n" + recovery_action_script() + r"""
        window.addEventListener('freeda:recovery-action', async function (event) {
          const detail = event.detail || {};
          const action = detail.action;
          const turnId = detail.turnId;
          if (!action || !turnId) return;
          const button = Array.from(document.querySelectorAll('[data-recovery-action="' + action + '"]'))
            .find((item) => item.dataset.turnId === turnId);
          if (!button || button.disabled) return;
          const block = button.closest('.freeda-extra-actions');
          const status = block && block.querySelector('.freeda-extra-actions__state');
          button.disabled = true;
          if (status) {
            status.textContent = action === 'check_status'
              ? 'Checking the saved turn status...'
              : 'Starting the next turn...';
          }
          try {
            const result = await bridgeCall('turn_recovery_action', turnId, action);
            // A status check swaps the whole block so the newly allowed
            // buttons arrive enabled, carrying the state line the host chose.
            if (action === 'check_status' && result && result.html && block) {
              const parent = block.parentElement;
              block.outerHTML = result.html;
              if (window.FreedaRecoveryDecorate && parent)
                window.FreedaRecoveryDecorate(parent);
              return;
            }
            if (result && result.started) {
              // The new turn's own events take over from here.
              if (block) block.remove();
              return;
            }
            if (status) status.textContent = (result && result.message) || 'That action could not run.';
          } catch (_) {
            if (status) status.textContent = 'That action could not run.';
          } finally {
            button.disabled = false;
          }
        });
        """
        # Put the optional handler before the page's main inline script. The
        # main script remains the last block (used by diagnostics and tests),
        # and its later bridge definitions are ready before a user can click.
        main_script = html.rfind("<script>")
        if main_script >= 0:
            return (html[:main_script] + "<script>" + host + "</script>\n"
                    + html[main_script:])
        return html.replace("</body>", "<script>" + host + "</script>\n</body>", 1)
    except Exception as exc:  # pragma: no cover - optional UI must never block startup
        print(f"[workspace] recovery UI unavailable: {type(exc).__name__}", flush=True)
        return html


PAGE = _enable_turn_recovery_page(PAGE)


# ---------------------------------------------------------------------------
# Python Bridge (JS -> Python)
# ---------------------------------------------------------------------------
class _OpenCodeTransportError(RuntimeError):
    """An HTTP or connection failure talking to the OpenCode API.

    ``status`` is the HTTP status code, or 0 when the request never got a
    response (timeout, refused connection, reset). ``transient`` marks the
    failures worth retrying: 5xx responses and dropped connections.
    """

    def __init__(self, message: str, *, status: int = 0, transient: bool = True) -> None:
        super().__init__(message)
        self.status = status
        self.transient = transient


_OC_ERROR_TITLES = (
    ("provider.quota", "Usage limit reached"),
    ("provider.free-limit", "Usage limit reached"),
    ("provider.rate", "Rate limited by provider"),
    ("provider.auth", "Provider rejected the credentials"),
    ("provider.transport", "Network error talking to the provider"),
    ("provider.content-filter", "Response blocked by the provider"),
    ("provider.context", "Context window exceeded"),
    ("provider", "Provider error"),
    ("tool", "Tool error"),
)


def _oc_error_text(value: Any) -> str:
    """A readable message from an OpenCode error value (str, dict or None)."""
    if isinstance(value, dict):
        message = value.get("message")
        if not message:
            body = value.get("response", {}).get("body") if isinstance(value.get("response"), dict) else None
            try:
                inner = json.loads(body) if isinstance(body, str) else None
                inner = inner.get("error") if isinstance(inner, dict) else None
                message = inner.get("message") if isinstance(inner, dict) else None
            except ValueError:
                message = None
        value = message or value.get("type") or value.get("name") or json.dumps(value, default=str)
    return str(value or "").strip()


def _oc_model_label(model: Any) -> str:
    if not isinstance(model, dict):
        return ""
    model_id = str(model.get("id") or model.get("modelID") or "")
    provider = str(model.get("providerID") or "")
    return f"{provider}/{model_id}" if provider and model_id else model_id


def _oc_model(model: Any) -> dict[str, str]:
    """Normalise the two OpenCode model shapes ({id, providerID} / {modelID, providerID})."""
    if not isinstance(model, dict):
        return {}
    model_id = str(model.get("id") or model.get("modelID") or "")
    if not model_id:
        return {}
    variant = str(model.get("variant") or "")
    return {"id": model_id, "provider": str(model.get("providerID") or ""),
            "variant": "" if variant == "default" else variant}


def _oc_error_item(error: Any, retry: Any = None) -> dict[str, Any]:
    """Transcript item for an OpenCode error: an ``error`` card, or a softer
    ``notice`` when the run was interrupted on purpose."""
    etype = str(error.get("type") or "") if isinstance(error, dict) else ""
    message = _oc_error_text(error) or "Unknown error"
    if etype == "aborted":
        return {"kind": "notice", "tone": "warn", "icon": "circle-stop",
                "label": "Interrupted",
                "detail": "" if message in ("Step interrupted", "aborted") else message}
    title = next((t for prefix, t in _OC_ERROR_TITLES if etype.startswith(prefix)), "Error")
    bits = [etype] if etype else []
    status = error.get("status") if isinstance(error, dict) else None
    if isinstance(status, int) and status >= 400:
        bits.append(f"HTTP {status}")
    if isinstance(retry, dict):
        try:
            bits.append(f"gave up after {int(retry.get('attempt') or 0)} attempts")
        except (TypeError, ValueError):
            pass
    return {"kind": "error", "title": title, "message": message, "meta": " · ".join(bits)}


def _oc_synthetic_notice(text: Any) -> Optional[dict[str, Any]]:
    """Synthetic messages worth surfacing (recoveries), skipping injected context."""
    text = str(text or "").strip()
    if not text or text.startswith("<") or text.startswith("Instructions from"):
        return None
    restarted = "server restarted" in text.lower()
    return {"kind": "notice", "tone": "warn" if restarted or "interrupted" in text.lower() else "info",
            "icon": "rotate-ccw", "label": "Server restarted · resumed" if restarted else "Resumed",
            "detail": text[:400]}


def _oc_compaction_item(data: dict[str, Any], text: Any = None) -> dict[str, Any]:
    tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    bits = [str(data.get("reason") or "")]
    label = _oc_model_label(data.get("model"))
    if label:
        bits.append(label)
    try:
        if int(tokens.get("output") or 0):
            bits.append(f"{int(tokens['output'])} tok summary")
    except (TypeError, ValueError):
        pass
    summary = text if isinstance(text, str) else data.get("summary")
    return {"kind": "compaction", "summary": summary if isinstance(summary, str) else "",
            "meta": " · ".join(b for b in bits if b)}


class _OpenCodeProjectService:
    """Read OpenCode's project registry through its local HTTP API.

    OpenCode v2 serves JSON under ``/api``. Freeda normally talks to the server
    it starts itself (``freeda power up`` -> ``opencode serve``, whose URL and
    password arrive as ``FREEDA_OPENCODE_SERVER_URL`` /
    ``FREEDA_OPENCODE_PASSWORD``); failing that it falls back to OpenCode's
    background service (``opencode service``) and its password in
    ``~/.config/opencode/service.json``. Every ``/api`` route requires HTTP
    Basic auth, and there is no "/project/current" endpoint: the active project
    is whichever one has the most recent ``time.active`` stamp.
    """

    _PROJECTS_PATH = "/api/project"
    _SESSIONS_PATH = "/api/session"
    _EVENTS_PATH = "/api/event"
    # ``/api/session`` answers one page (50 rows by default) plus a
    # ``cursor.next``. Asking for a bigger page covers most histories, and the
    # cursor is followed for the rest, so no project is ever listed as empty
    # just because its sessions fell off the first page.
    _SESSIONS_PAGE = 200
    _SESSIONS_MAX_PAGES = 40
    # A long session can hold thousands of message records. The transcript is a
    # read-only replay, so it pages by messages: the newest page on open, older
    # pages on scroll-up. Pages prefer to start at a user message (so a reply
    # is not split) but still chunk a single very long assistant run.
    _TRANSCRIPT_TURNS = 8  # recent user turns shown per transcript page

    def __init__(self) -> None:
        self._configured_url = os.environ.get("FREEDA_OPENCODE_SERVER_URL", "").strip().rstrip("/")
        self._background: Optional[tuple[str, dict[str, str]]] = None
        self._base_url: Optional[str] = None
        self._lock = threading.RLock()
        self._transcript_cache: dict[str, dict[str, Any]] = {}
        self._transcript_lock = threading.Lock()  # guards the lock table only
        self._transcript_locks: dict[str, threading.RLock] = {}

    # -- server discovery --------------------------------------------------
    @staticmethod
    def _opencode_bin() -> Optional[str]:
        """Absolute path to the opencode CLI, tolerating a minimal PATH.

        Freeda is often launched from Finder/launchd, which does not include
        ``~/.local/bin`` or Homebrew in ``PATH``.
        """
        found = shutil.which("opencode")
        if found:
            return found
        for candidate in (
            Path.home() / ".local" / "bin" / "opencode",
            Path("/opt/homebrew/bin/opencode"),
            Path("/usr/local/bin/opencode"),
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return None

    @staticmethod
    def _status_url(executable: str) -> Optional[str]:
        """URL of the running background service, or None when it is stopped."""
        try:
            result = subprocess.run(
                [executable, "service", "status"],
                capture_output=True, text=True, timeout=10, check=False,
            )
        except Exception:
            return None
        for token in (result.stdout or "").split():
            if token.startswith("http://") or token.startswith("https://"):
                return token.rstrip("/")
        return None

    def _service_url(self) -> str:
        """Resolve the base URL of OpenCode's API server."""
        if self._configured_url:
            return self._configured_url

        executable = self._opencode_bin()
        if executable is None:
            raise RuntimeError(
                "OpenCode CLI not found. Install OpenCode, or point Freeda at a "
                "running server with FREEDA_OPENCODE_SERVER_URL."
            )

        url = self._status_url(executable)
        if url is None:
            # The background service is stopped; ask OpenCode to start it.
            try:
                subprocess.run(
                    [executable, "service", "start"],
                    capture_output=True, text=True, timeout=30, check=False,
                )
            except Exception:
                pass
            url = self._status_url(executable)
        if url is None:
            raise RuntimeError(
                "OpenCode's background service is not running. Start it with "
                "`opencode service start`, or set FREEDA_OPENCODE_SERVER_URL."
            )
        return url

    def _ensure_server(self) -> str:
        with self._lock:
            if self._base_url is None:
                self._base_url = self._service_url()
            return self._base_url

    def _invalidate(self) -> None:
        with self._lock:
            self._base_url = None

    # -- auth / transport --------------------------------------------------
    def _service_password(self) -> str:
        # FREEDA_OPENCODE_PASSWORD is set by `freeda wake` for the server Freeda
        # runs itself; it takes precedence over the background service's secret.
        for key in ("FREEDA_OPENCODE_PASSWORD", "OPENCODE_SERVER_PASSWORD"):
            password = os.environ.get(key, "").strip()
            if password:
                return password
        # Otherwise the background service stores its shared password here.
        path = Path.home() / ".config" / "opencode" / "service.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return ""
        if isinstance(data, dict):
            return str(data.get("password") or "")
        return ""

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        password = self._service_password()
        if password:
            username = os.environ.get("OPENCODE_SERVER_USERNAME", "").strip() or "opencode"
            token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
        return headers

    def _get_json(self, base_url: str, path: str, timeout: float = 4.0,
                  headers: Optional[dict[str, str]] = None) -> Any:
        request = urllib.request.Request(
            f"{base_url}{path}", headers=headers or self._headers(), method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            # OpenCode's 500 response usually includes a useful structured
            # error (for example a corrupt message row or a project mismatch).
            # Preserve a short, single-line version so the workspace log can
            # explain the failure instead of only reporting the status code.
            try:
                detail = exc.read(1200).decode("utf-8", errors="replace").strip()
            except Exception:
                detail = ""
            if detail:
                try:
                    parsed_detail = json.loads(detail)
                    if isinstance(parsed_detail, dict):
                        detail = str(
                            parsed_detail.get("message")
                            or parsed_detail.get("error")
                            or parsed_detail.get("_tag")
                            or detail
                        )
                except ValueError:
                    pass
                detail = " ".join(detail.split())[:500]
            if exc.code in (401, 403):
                raise _OpenCodeTransportError(
                    "OpenCode rejected the request (HTTP 401/403). The shared "
                    "password in ~/.config/opencode/service.json may be stale.",
                    status=exc.code, transient=False,
                ) from exc
            raise _OpenCodeTransportError(
                f"OpenCode returned HTTP {exc.code} for {path}"
                f"{': ' + detail if detail else '.'}",
                status=exc.code, transient=exc.code >= 500,
            ) from exc
        except Exception as exc:
            # Timeouts, refused connections, and resets: the server may have
            # restarted, so the caller is allowed to re-resolve its port.
            raise _OpenCodeTransportError(
                f"Could not reach OpenCode at {base_url}: {exc}", status=0,
            ) from exc
        try:
            return json.loads(payload)
        except ValueError as exc:
            raise RuntimeError(f"OpenCode returned a non-JSON response for {path}.") from exc

    def _fetch_json(self, path: str, timeout: float = 4.0, attempts: int = 3) -> Any:
        """GET ``path``, retrying transient failures with a short backoff.

        OpenCode occasionally answers 500 while a session is being written, and
        a restarted service can briefly refuse connections. Those are retried
        in place. A 4xx (bad id, stale password) is permanent and raised at
        once. The resolved port is only discarded for connection-level
        failures, since a 5xx still means the server is up.
        """
        last: Optional[Exception] = None
        for attempt in range(max(1, attempts)):
            base_url = self._ensure_server()
            try:
                return self._get_json(base_url, path, timeout=timeout)
            except _OpenCodeTransportError as exc:
                last = exc
                if exc.status == 0:
                    self._invalidate()  # the port may have changed
                if not exc.transient:
                    raise
            if attempt + 1 < attempts:
                time.sleep(min(0.4 * (2 ** attempt), 2.0))
        raise RuntimeError(f"OpenCode did not answer {path} ({last}).") from last

    def _cli_json(self, path: str) -> Any:
        """Fallback: let the CLI talk to its own service (it handles auth)."""
        executable = self._opencode_bin()
        if executable is None:
            return None
        try:
            result = subprocess.run(
                [executable, "api", "GET", path],
                capture_output=True, text=True, timeout=20, check=False,
            )
        except Exception:
            return None
        if result.returncode != 0:
            return None
        text = (result.stdout or "").strip()
        if not text or text.startswith("<"):
            return None
        try:
            return json.loads(text)
        except ValueError:
            return None

    # -- shaping -----------------------------------------------------------
    @staticmethod
    def _timestamp(project: dict[str, Any]) -> float:
        value = project.get("time")
        if isinstance(value, dict):
            value = value.get("active") or value.get("updated") or value.get("created")
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @classmethod
    def _normalise_projects(cls, raw: Any) -> list[dict[str, Any]]:
        if isinstance(raw, dict):
            items = raw.get("projects") or raw.get("data") or []
        elif isinstance(raw, list):
            items = raw
        else:
            items = []

        # "Current" = the project OpenCode touched most recently.
        active_id = ""
        newest = -1.0
        for item in items:
            if not isinstance(item, dict):
                continue
            stamp = cls._timestamp(item)
            if stamp > newest:
                newest = stamp
                active_id = str(item.get("id") or "")

        # OpenCode can list the same folder more than once: a git project and a
        # directory project share a canonical path but have different ids. The
        # browser is folder-oriented, so fold those into one row and keep every
        # id in ``ids`` so no session is lost when it loads that folder.
        rows: list[dict[str, Any]] = []
        index: dict[str, dict[str, Any]] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            path = str(
                item.get("canonical") or item.get("worktree")
                or item.get("path") or item.get("directory") or ""
            )
            project_id = str(item.get("id") or "")
            name = str(item.get("name") or "").strip() or (Path(path).name if path else "")
            vcs = item.get("vcs")
            if isinstance(vcs, dict):
                vcs = vcs.get("type") or vcs.get("name")
            key = os.path.realpath(path) if path else ""
            row = index.get(key)
            if row is None:
                row = {
                    "id": "", "ids": [], "name": "OpenCode project", "path": path,
                    "vcs": "", "active": 0.0, "current": False,
                }
                index[key] = row
                rows.append(row)
            if project_id and project_id not in row["ids"]:
                row["ids"].append(project_id)
            if not row["id"]:
                row["id"] = project_id
            if row["name"] == "OpenCode project" and name:
                row["name"] = name
            if not row["vcs"] and isinstance(vcs, str) and vcs:
                row["vcs"] = vcs
            row["active"] = max(row["active"], cls._timestamp(item))
            if bool(active_id) and project_id == active_id:
                row["current"] = True

        rows.sort(key=lambda row: (
            not row["current"], -row["active"], row["name"].casefold(), row["path"].casefold(),
        ))
        for row in rows:
            # Keep the OpenCode activity timestamp so project browsers can
            # display when each folder was last used. The value is Unix ms,
            # matching OpenCode's project time fields.
            row["last_active"] = row.pop("active", 0.0)
        return rows

    # -- shaping: sessions + transcripts ----------------------------------
    @staticmethod
    def _age(ms: float) -> str:
        """Compact relative age ("now", "5m", "3h", "2d", else a date)."""
        if not ms:
            return ""
        seconds = max(0.0, time.time() - (ms / 1000.0))
        if seconds < 60:
            return "now"
        if seconds < 3600:
            return f"{int(seconds // 60)}m"
        if seconds < 86400:
            return f"{int(seconds // 3600)}h"
        if seconds < 604800:
            return f"{int(seconds // 86400)}d"
        return time.strftime("%b %d", time.localtime(ms / 1000.0))

    @classmethod
    def _normalise_sessions(cls, raw: Any, project_id: str) -> list[dict[str, Any]]:
        if isinstance(raw, dict):
            items = raw.get("data") or raw.get("sessions") or []
        elif isinstance(raw, list):
            items = raw
        else:
            items = []

        # ``project_id`` may hold one id or a comma-joined list of ids, because
        # one folder can map to several OpenCode projects (see
        # ``_normalise_projects``); a session belongs to the folder if it
        # matches any of them.
        wanted = {p for p in (str(project_id or "").split(",")) if p}
        rows: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("projectID") or item.get("project_id") or "")
            if wanted and pid not in wanted:
                continue
            # A subagent runs in a child session (it carries a ``parentID``);
            # it is not a conversation the reader can continue, so it is never
            # listed. Showing it invited opening it, which linked the child and
            # moved the conversation's OpenCode session pointer onto a
            # read-only run (incident 001).
            parent = str(item.get("parentID") or item.get("parent_id")
                         or item.get("parentId") or "").strip()
            if parent:
                continue
            title = str(item.get("title") or "").strip() or "Untitled session"
            model = item.get("model")
            model_id = model.get("id") if isinstance(model, dict) else ""
            agent = str(item.get("agent") or "")
            outcome = str(item.get("outcome") or "").strip()
            bits = [b for b in (agent, model_id) if b]
            subtitle = " · ".join(bits)
            if outcome:
                subtitle = f"{subtitle} · {outcome}" if subtitle else outcome
            stamp = item.get("time")
            updated = 0.0
            if isinstance(stamp, dict):
                try:
                    updated = float(stamp.get("updated") or stamp.get("created") or 0.0)
                except (TypeError, ValueError):
                    updated = 0.0
            rows.append({
                "id": str(item.get("id") or ""),
                "directory": str(item.get("directory") or ""),
                "title": title,
                "subtitle": subtitle,
                "outcome": outcome,
                "updated": updated,
                "age": cls._age(updated),
            })

        rows.sort(key=lambda row: row["updated"], reverse=True)
        return rows

    @classmethod
    def _tool_item(cls, part: dict[str, Any]) -> dict[str, Any]:
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        status = str(state.get("status") or "").lower()
        result = ""
        content = state.get("content")
        if isinstance(content, list):
            chunks = [
                str(c.get("text"))
                for c in content
                if isinstance(c, dict) and isinstance(c.get("text"), str)
            ]
            result = "\n".join(chunks)
        elif isinstance(state.get("output"), str):
            result = state["output"]
        error = status in {"error", "failed", "aborted"} or bool(state.get("error"))
        if state.get("error"):
            result = _oc_error_text(state.get("error"))
        return {
            "kind": "tool",
            "id": str(part.get("id") or ""),
            "name": str(part.get("name") or "tool"),
            "args": state.get("input") if isinstance(state.get("input"), dict) else {},
            "result": result,
            "error": error,
            "status": status or "unknown",
        }

    @staticmethod
    def _page_starts(messages: list[Any], size: int) -> list[int]:
        """Ascending start indices for message pages (``[0, ..., total]``).

        Walking back from the newest message in ``size`` chunks, each page is
        nudged forward to begin at a user message when one falls within a short
        window. A single very long assistant run, which has no user boundary to
        align to, is still chunked so it can load progressively.
        """
        total = len(messages)
        if total <= 0:
            return [0]
        starts = [total]
        end = total
        while end > 0:
            start = max(0, end - size)
            if start > 0:
                limit = min(end, start + max(4, size // 4))
                j = start
                while j < limit and str(messages[j].get("type") or "").lower() != "user":
                    j += 1
                if j < limit:
                    start = j
            starts.append(start)
            end = start
        starts.reverse()
        return starts

    @staticmethod
    def _user_files(msg: dict[str, Any]) -> list[dict[str, Any]]:
        """Chip metadata for a user message's file parts (bytes stay server-side)."""
        out: list[dict[str, Any]] = []
        for index, f in enumerate(msg.get("files") or []):
            if not isinstance(f, dict):
                continue
            name = str(f.get("name") or f.get("filename") or "")
            source = f.get("source") if isinstance(f.get("source"), dict) else {}
            uri = str(source.get("uri") or f.get("url") or "")
            path = ""
            if uri.startswith("file://"):
                path = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
            elif name.startswith("/"):
                path = name
            data = f.get("data")
            size = (len(data) * 3) // 4 if isinstance(data, str) else 0
            out.append({"name": Path(name or path or uri).name or f"file {index + 1}",
                        "mime": str(f.get("mime") or ""), "size": size,
                        "path": path, "index": index,
                        "inline": isinstance(data, str) and bool(data)})
        return out

    def attachment(self, session_id: str, message_id: str, index: int) -> dict[str, Any]:
        """One file part of a user message, as a data URL for previews."""
        session_id, message_id = str(session_id or ""), str(message_id or "")
        msg = None
        entry = self._transcript_cache.get(session_id)
        for row in reversed((entry or {}).get("messages") or []):
            if isinstance(row, dict) and row.get("id") == message_id:
                msg = row
                break
        if msg is None:
            path = (f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
                    f"/message/{urllib.parse.quote(message_id, safe='')}")
            raw = self._fetch_json(path, timeout=15.0, attempts=1)
            msg = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
        files = msg.get("files") if isinstance(msg, dict) else None
        if not isinstance(files, list) or not 0 <= int(index) < len(files):
            raise RuntimeError("That attachment is not in the session any more.")
        f = files[int(index)]
        mime = str(f.get("mime") or "application/octet-stream")
        data = f.get("data")
        if isinstance(data, str) and data:
            return {"mime": mime, "url": f"data:{mime};base64,{data}"}
        uri = str((f.get("source") or {}).get("uri") or "")
        if uri.startswith("file://"):
            import attachments

            return attachments.preview(urllib.parse.unquote(urllib.parse.urlparse(uri).path))
        raise RuntimeError("OpenCode kept no copy of this attachment.")

    @classmethod
    def _transcript_items(cls, messages: list[Any]) -> list[dict[str, Any]]:
        """Fold OpenCode message records into the workspace's transcript items."""
        items: list[dict[str, Any]] = []
        turn_started_at = 0.0
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "").lower()
            if mtype == "user":
                text = msg.get("text")
                if not isinstance(text, str) or not text.strip():
                    meta = msg.get("metadata")
                    text = meta.get("displayText") if isinstance(meta, dict) else ""
                files = cls._user_files(msg)
                if (isinstance(text, str) and text.strip()) or files:
                    item = {"kind": "user", "text": text if isinstance(text, str) else ""}
                    if isinstance(msg.get("prompt_details"), dict):
                        item["prompt_details"] = msg["prompt_details"]
                    elif isinstance(text, str):
                        recovered = cls._recover_opencode_prompt_details(text)
                        if recovered:
                            item["prompt_details"] = recovered
                    if files:
                        item.update(id=str(msg.get("id") or ""), files=files)
                    items.append(item)
                    turn_started_at = cls._created(msg)
            elif mtype == "assistant":
                message_id = str(msg.get("id") or "")
                text_ord = 0
                reason_ord = 0
                final_text_item: Optional[dict[str, Any]] = None
                for part in msg.get("content") or []:
                    if not isinstance(part, dict):
                        continue
                    ptype = str(part.get("type") or "").lower()
                    if ptype == "reasoning":
                        text = part.get("text")
                        if isinstance(text, str) and text.strip():
                            items.append({"kind": "reasoning", "text": text,
                                          "key": f"reason:{message_id}:{reason_ord}"})
                        reason_ord += 1
                    elif ptype == "text":
                        text = part.get("text")
                        if isinstance(text, str) and text.strip():
                            final_text_item = {"kind": "assistant", "text": text,
                                               "key": f"text:{message_id}:{text_ord}"}
                            items.append(final_text_item)
                        text_ord += 1
                    elif ptype == "tool":
                        items.append(cls._tool_item(part))
                    elif ptype:
                        items.append({"kind": "event", "label": ptype,
                                      "payload": part})
                if final_text_item is not None:
                    stamp = msg.get("time") if isinstance(msg.get("time"), dict) else {}
                    created_ms = int(stamp.get("created") or 0)
                    completed_ms = int(stamp.get("completed") or created_ms)
                    elapsed = max(0.0, (completed_ms - created_ms) / 1000.0)
                    token_usage = msg.get("tokens") if isinstance(msg.get("tokens"), dict) else {}
                    output_tokens = int(token_usage.get("output") or 0)
                    if not output_tokens:
                        try:
                            import context_utils
                            output_tokens = context_utils.estimate_tokens(final_text_item["text"])
                        except Exception:
                            output_tokens = 0
                    try:
                        import context_utils
                        tps = context_utils.tokens_per_second(output_tokens, elapsed)
                    except Exception:
                        tps = 0.0
                    final_text_item["turn_meta"] = {
                        "model": _oc_model_label(msg.get("model")),
                        "tps": tps,
                        "tps_estimated": not bool(token_usage.get("output")),
                        "response_at": completed_ms / 1000.0 if completed_ms else cls._created(msg),
                    }
                label = cls._assistant_status(msg)
                if label:
                    # The backend/model/token line, not a step status: it renders
                    # as the attribution chip below the turn, so the fold keeps
                    # reading `Completed`/`Failed` rather than this line.
                    items.append({"kind": "status", "label": label, "attribution": True})
                if msg.get("error"):
                    cls._push_unique(items, _oc_error_item(msg["error"], msg.get("retry")))
            elif mtype == "compaction":
                if str(msg.get("status") or "completed") == "failed":
                    cls._push_unique(items, _oc_error_item(msg.get("error") or "Context compaction failed"))
                else:
                    items.append(_oc_compaction_item(msg))
            elif mtype == "idle":
                outcome = str(msg.get("outcome") or "").strip()
                if outcome == "failed":
                    cls._push_unique(items, _oc_error_item(msg.get("error") or "The run failed"))
                elif outcome == "interrupted":
                    cls._push_unique(items, _oc_error_item({"type": "aborted"}))
                elif outcome and outcome.lower() not in {"success", "succeeded", "completed"}:
                    items.append({"kind": "status", "label": outcome})
            elif mtype == "model-switched":
                label = _oc_model_label(msg.get("model"))
                prev = _oc_model_label(msg.get("previous"))
                if label and label != prev:
                    items.append({"kind": "notice", "tone": "info", "icon": "cpu",
                                  "label": f"Model → {label}",
                                  "detail": f"was {prev}" if prev else ""})
            elif mtype == "agent-switched":
                agent = str(msg.get("agent") or "")
                if agent and agent != str(msg.get("previous") or ""):
                    items.append({"kind": "notice", "tone": "info", "icon": "bot",
                                  "label": f"Agent → {agent}", "detail": ""})
            elif mtype == "synthetic":
                notice = _oc_synthetic_notice(msg.get("text"))
                if notice:
                    items.append(notice)
            elif mtype == "woven":
                woven = cls._woven_items(msg)
                if msg.get("role") == "user":
                    turn_started_at = cls._created(msg)
                else:
                    response_at = cls._created(msg)
                    replies = [item for item in woven if item.get("kind") == "assistant"]
                    if replies:
                        reply = replies[-1]
                        try:
                            import context_utils
                            out_tokens = context_utils.estimate_tokens(reply.get("text") or "")
                            tps = context_utils.tokens_per_second(
                                out_tokens, response_at - turn_started_at)
                        except Exception:
                            tps = 0.0
                        reply["turn_meta"] = {
                            "model": str(msg.get("model") or ""), "tps": tps,
                            "tps_estimated": tps > 0,
                            "response_at": response_at,
                        }
                items.extend(woven)
            elif mtype:
                items.append({"kind": "event", "label": mtype, "payload": msg})
        return items

    @staticmethod
    def _recover_opencode_prompt_details(text: str) -> dict[str, str]:
        """Recover legacy details only when the saved native prompt has our markers."""
        current = "CURRENT USER REQUEST — THIS IS THE TASK FOR THIS TURN."
        background = "HISTORICAL CONTEXT — BACKGROUND ONLY."
        if current not in text or background not in text:
            return {}
        before_current, _, _request = text.partition(current)
        system, _, injected = before_current.partition(background)
        if not system.strip():
            return {}
        return {
            "system_prompt": system.strip(),
            "system_label": "Recovered from the saved OpenCode prompt",
            "system_note": "Recovered from this turn's stored OpenCode request.",
            "injected_prompt": injected.strip(),
        }

    @classmethod
    def _woven_items(cls, msg: dict[str, Any]) -> list[dict[str, Any]]:
        """Render a canonical code turn, retaining its reasoning and tools."""
        text = str(msg.get("text") or "")
        if msg.get("role") == "user":
            return [{"kind": "user", "text": text,
                     "prompt_details": msg.get("prompt_details") or {}}] if text.strip() else []
        name = cls._BACKEND_NAMES.get(str(msg.get("backend") or ""),
                                      str(msg.get("backend") or "another agent").title())
        blocks = msg.get("blocks") if isinstance(msg.get("blocks"), list) else []
        tool_blocks = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool"]
        tools = tool_blocks or msg.get("tools") or []
        bits = [name, str(msg.get("model") or "")]
        if tools:
            bits.append(f"{len(tools)} tool{'s' if len(tools) != 1 else ''}")
        items: list[dict[str, Any]] = []
        if blocks:
            text_ord = reason_ord = 0
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                kind = str(block.get("type") or "")
                if kind == "text" and str(block.get("text") or "").strip():
                    items.append({"kind": "assistant", "text": str(block["text"]),
                                  "key": f"text:{msg.get('id')}:{text_ord}"})
                    text_ord += 1
                elif kind == "reasoning" and str(block.get("text") or "").strip():
                    items.append({"kind": "reasoning", "text": str(block["text"]),
                                  "key": f"reason:{msg.get('id')}:{reason_ord}"})
                    reason_ord += 1
                elif kind == "narration" and str(block.get("text") or "").strip():
                    items.append({"kind": "narration", "text": str(block["text"]),
                                  "label": "Narration"})
                elif kind == "tool":
                    items.append({"kind": "tool", "id": str(block.get("id") or ""),
                                  "name": str(block.get("name") or "tool"),
                                  "args": block.get("args") or {},
                                  "result": block.get("result") or "",
                                  "error": bool(block.get("error")),
                                  "status": str(block.get("status") or "unknown")})
                elif kind == "compaction":
                    items.append({"kind": "compaction",
                                  "summary": str(block.get("summary") or ""),
                                  "meta": str(block.get("meta") or "")})
                elif kind == "event":
                    label = str(block.get("label") or "Event")
                    if not label.startswith(("Model ·", "Model →")):
                        detail = str(block.get("detail") or "")
                        if str(block.get("tone") or "") == "error":
                            items.append({"kind": "error", "label": label,
                                          "message": detail or label})
                        else:
                            item = {"kind": "event", "label": label,
                                    "detail": detail,
                                    "icon": str(block.get("icon") or "activity"),
                                    "tone": str(block.get("tone") or "info")}
                            if isinstance(block.get("payload"), dict):
                                item["payload"] = block["payload"]
                            items.append(item)
        else:
            reasoning = str(msg.get("reasoning") or "")
            if reasoning.strip():
                items.append({"kind": "reasoning", "text": reasoning,
                              "key": f"reason:{msg.get('id')}:0"})
            if text.strip():
                items.append({"kind": "assistant", "text": text,
                              "key": f"text:{msg.get('id')}:0"})
        # `name · model · N tools` is the attribution line, not a step status;
        # flagged so the fold still reads `Completed` for a history turn.
        items.append({"kind": "status", "label": " · ".join(b for b in bits if b),
                      "attribution": True})
        return items

    @staticmethod
    def _push_unique(items: list[dict[str, Any]], item: dict[str, Any]) -> None:
        """Append ``item`` unless it repeats the error/notice just before it.

        OpenCode records a failure on the assistant step *and* on the idle
        marker that ends the run; showing both would double every error.
        """
        for prev in reversed(items[-3:]):
            if prev.get("kind") not in ("error", "notice", "status"):
                break
            if prev.get("kind") == item.get("kind") and (
                (item["kind"] == "error" and prev.get("message") == item.get("message"))
                or (item["kind"] == "notice" and prev.get("label") == item.get("label"))
            ):
                return
        items.append(item)

    @staticmethod
    def _model_summary(info: Any, messages: list[Any]) -> dict[str, Any]:
        """The session's selected model (used for the next turn) and the model
        the most recent step actually ran on."""
        info = info if isinstance(info, dict) else {}
        last: dict[str, str] = {}
        selected = _oc_model(info.get("model"))
        for msg in reversed(messages):
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "")
            if not last and mtype == "assistant":
                last = _oc_model(msg.get("model"))
            if not selected and mtype == "model-switched":
                selected = _oc_model(msg.get("model"))
            if not selected and mtype == "user" and isinstance(msg.get("metadata"), dict):
                selected = _oc_model(msg["metadata"].get("model"))
            if last and selected:
                break
        return {"selected": selected or last, "last": last,
                "agent": str(info.get("agent") or "")}

    @staticmethod
    def _assistant_status(msg: dict[str, Any]) -> str:
        model = msg.get("model")
        model_id = model.get("id") if isinstance(model, dict) else ""
        finish = str(msg.get("finish") or "").strip()
        if finish.lower() in {"success", "succeeded", "completed"}:
            finish = ""
        tokens = msg.get("tokens") if isinstance(msg.get("tokens"), dict) else {}
        bits = [b for b in ("OpenCode", model_id, finish) if b]
        try:
            out = int(tokens.get("output") or 0)
            if out:
                bits.append(f"{out} tok")
        except (TypeError, ValueError):
            pass
        return " · ".join(bits)

    # -- public ------------------------------------------------------------
    def list_projects(self) -> dict[str, Any]:
        last_error: Optional[Exception] = None
        raw: Any = None
        try:
            raw = self._fetch_json(self._PROJECTS_PATH)
        except Exception as exc:
            last_error = exc
        if raw is not None:
            return {
                "ok": True,
                "projects": self._normalise_projects(raw),
                "server": self._ensure_server(),
            }

        # HTTP failed; when a URL was explicitly configured we respect it and
        # report the failure rather than silently using a different server.
        if not self._configured_url:
            raw = self._cli_json(self._PROJECTS_PATH)
            if raw is not None:
                return {
                    "ok": True,
                    "projects": self._normalise_projects(raw),
                    "server": self._configured_url or "",
                }
        raise RuntimeError(
            f"OpenCode did not return a project list ({last_error}). "
            "Check that `opencode service status` reports a running server."
        )

    def list_sessions(self, project_id: str = "") -> dict[str, Any]:
        last_error: Optional[Exception] = None
        rows: Optional[list[dict[str, Any]]] = None
        try:
            rows = self._all_sessions()
        except Exception as exc:
            last_error = exc
        if rows is not None:
            return {
                "ok": True,
                "sessions": self._normalise_sessions({"data": rows}, project_id),
                "server": self._ensure_server(),
            }

        if not self._configured_url:
            raw = self._cli_json(f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}")
            if raw is not None:
                return {
                    "ok": True,
                    "sessions": self._normalise_sessions(raw, project_id),
                    "server": self._configured_url or "",
                }
        raise RuntimeError(
            f"OpenCode did not return a session list ({last_error}). "
            "Check that `opencode service status` reports a running server."
        )

    def _all_sessions(self) -> list[dict[str, Any]]:
        """Every session the server knows, newest first.

        OpenCode pages ``/api/session``: a fixed-size list plus
        ``cursor.next``. Reading only the first page hides older projects
        entirely, which the workspace then shows as "No sessions in this
        project yet." Follow the cursor until it runs out, de-duplicating by
        id because a row can move between pages while sessions are written.
        """
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        path = f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}"
        for page in range(self._SESSIONS_MAX_PAGES):
            try:
                raw = self._fetch_json(path, timeout=8.0)
            except Exception:
                if page == 0:
                    raise  # first page failed: let the caller fall back
                break  # keep the pages already read rather than lose them all
            items, cursor = self._session_page(raw)
            added = 0
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("id") or "")
                if key and key in seen:
                    continue
                seen.add(key)
                rows.append(item)
                added += 1
            if not cursor or not added:
                break
            path = (f"{self._SESSIONS_PATH}?limit={self._SESSIONS_PAGE}"
                    f"&cursor={urllib.parse.quote(cursor, safe='')}")
        return rows

    @staticmethod
    def _session_page(raw: Any) -> tuple[list[Any], str]:
        """Split one ``/api/session`` response into rows and its next cursor."""
        cursor: Any = None
        if isinstance(raw, dict):
            items = raw.get("data") or raw.get("sessions") or []
            cursor = raw.get("cursor")
        elif isinstance(raw, list):
            items = raw
        else:
            items = []
        if not isinstance(items, list):
            items = []
        if isinstance(cursor, dict):
            cursor = cursor.get("next")
        return items, str(cursor or "")

    def delete_session(self, session_id: str) -> bool:
        """Permanently delete an OpenCode session and its child sessions."""
        session_id = str(session_id or "").strip()
        if not session_id:
            raise ValueError("A session id is required.")
        path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
        request = urllib.request.Request(
            f"{self._ensure_server()}{path}",
            headers=self._headers(),
            method="DELETE",
        )
        try:
            # Do not retry a destructive request after a lost connection: the
            # server may already have completed the deletion.
            with urllib.request.urlopen(request, timeout=15.0) as response:
                if response.status not in (200, 202, 204):
                    raise RuntimeError(
                        f"OpenCode returned HTTP {response.status} deleting session."
                    )
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read(800).decode("utf-8", errors="replace").strip()
            except Exception:
                detail = ""
            if detail:
                try:
                    data = json.loads(detail)
                    if isinstance(data, dict):
                        detail = str(data.get("message") or data.get("error") or detail)
                except ValueError:
                    pass
                detail = " ".join(detail.split())[:300]
            raise RuntimeError(
                f"OpenCode returned HTTP {exc.code} deleting session"
                f"{': ' + detail if detail else '.'}"
            ) from exc
        except Exception as exc:
            raise RuntimeError(f"Could not delete OpenCode session: {exc}") from exc

        with self._session_lock(session_id):
            self._transcript_cache.pop(session_id, None)
        return True

    def _session_lock(self, session_id: str) -> "threading.RLock":
        """One lock per session, so a slow history fetch never blocks other sessions."""
        with self._transcript_lock:
            return self._transcript_locks.setdefault(session_id, threading.RLock())

    _FETCH_PAGE = 100  # messages per OpenCode request; usually covers eight turns

    def _fetch_older(self, session_id: str, entry: dict[str, Any]) -> None:
        """Pull one more (older) page from OpenCode into ``entry['messages']``.

        Pages run newest-first and are prepended, so the list stays oldest-first
        and indices measured from its end never shift. A page the server cannot
        serialize (HTTP 500) is retried with a smaller limit to isolate the bad
        record; if it still fails, older history is marked unreachable.
        """
        path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}/message"
        while True:
            query: dict[str, str] = {"limit": str(entry["limit"])}
            if entry["cursor"]:
                # OpenCode rejects ``order`` once a cursor is supplied.
                query["cursor"] = entry["cursor"]
            else:
                query["order"] = "desc"
            try:
                page = self._fetch_json(
                    f"{path}?{urllib.parse.urlencode(query)}", timeout=15.0, attempts=3,
                )
            except Exception as exc:
                if entry["limit"] > 5:
                    entry["limit"] = 5
                    continue
                if entry["limit"] > 1:
                    entry["limit"] = 1
                    continue
                # Transient or poisoned page: stay retryable (scroll up / click
                # the banner) instead of ending history for good.
                entry["error"] = exc
                return
            entry["error"] = None
            entry["limit"] = min(self._FETCH_PAGE, entry["limit"] * 5)
            if isinstance(page, dict):
                rows = page.get("data") or []
                cur = page.get("cursor")
                nxt = cur.get("next") if isinstance(cur, dict) else None
            else:
                rows = page if isinstance(page, list) else []
                nxt = None
            if isinstance(rows, list):
                entry["messages"][:0] = list(reversed(rows))
            nxt = str(nxt or "")
            if not nxt or nxt == entry["cursor"] or not rows:
                entry["done"] = True
            entry["cursor"] = nxt
            return

    def _background_service(self) -> Optional[tuple[str, dict[str, str]]]:
        """The OpenCode background service, when Freeda is pinned to another server.

        ``FREEDA_OPENCODE_SERVER_URL`` can point at an older ``opencode serve``
        that shares the database with a newer OpenCode (the desktop app). The
        older server then fails to decode records the newer one wrote, so
        transcript reads fall back to the background service, which uses its
        own password from ``service.json`` rather than Freeda's.
        """
        if not self._configured_url:
            return None
        if self._background is None:
            url = ""
            executable = self._opencode_bin()
            if executable:
                url = self._status_url(executable) or ""
            if url.rstrip("/") == self._configured_url:
                url = ""
            headers = {"Accept": "application/json"}
            try:
                data = json.loads((Path.home() / ".config" / "opencode" / "service.json")
                                  .read_text(encoding="utf-8"))
                password = str(data.get("password") or "") if isinstance(data, dict) else ""
            except Exception:
                password = ""
            if password:
                token = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
                headers["Authorization"] = f"Basic {token}"
            self._background = (url, headers)
        url, headers = self._background
        return (url, headers) if url else None

    def _load_export(self, session_id: str, entry: dict[str, Any]) -> bool:
        path = (f"/api/experimental/session/"
                f"{urllib.parse.quote(session_id, safe='')}/export")
        try:
            raw = self._fetch_json(path, timeout=30.0, attempts=1)
        except Exception:
            raw = None
            fallback = self._background_service()
            if fallback is not None:
                try:
                    raw = self._get_json(fallback[0], path, timeout=30.0, headers=fallback[1])
                except Exception:
                    raw = None
        data = raw.get("data") if isinstance(raw, dict) else None
        rows = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not rows:
            return False
        entry.update(messages=[m for m in rows if isinstance(m, dict)],
                     done=True, error=None, info=data.get("info"))
        return True

    def _session_info(self, session_id: str, entry: dict[str, Any]) -> Any:
        """Session metadata (selected model, agent); comes free with the export."""
        if isinstance(entry.get("info"), dict):
            return entry["info"]
        path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}"
        try:
            raw = self._fetch_json(path, timeout=5.0, attempts=1)
        except Exception:
            return None
        info = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
        entry["info"] = info if isinstance(info, dict) else None
        return entry["info"]

    def _transcript_entry(self, session_id: str, refresh: bool) -> dict[str, Any]:
        """Per-session paging state. ``refresh`` restarts it from the newest page."""
        with self._session_lock(session_id):
            entry = self._transcript_cache.get(session_id)
            if entry and not refresh:
                return entry
            entry = {"messages": [], "cursor": "", "done": False,
                     "limit": self._FETCH_PAGE, "error": None}
            self._transcript_cache[session_id] = entry
            # Start with the newest page. Export reads the entire session in a
            # single response and makes opening a large session wait on history
            # the user has not asked to see yet; older pages load on demand.
            self._fetch_older(session_id, entry)
            if not entry["messages"] and entry["error"] is not None:
                # Keep export as a recovery path for servers that cannot page
                # this session, rather than the normal open path.
                if self._load_export(session_id, entry):
                    self._weave(session_id, entry)
                    return entry
                entry["done"] = True
                self._transcript_cache.pop(session_id, None)
                raw = None
                if not self._configured_url:
                    path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}/message"
                    raw = self._cli_json(f"{path}?limit=1000&order=desc")
                rows = raw.get("data") if isinstance(raw, dict) else raw
                if not isinstance(rows, list) or not rows:
                    raise RuntimeError(
                        f"OpenCode did not return the session transcript ({entry['error']})."
                    ) from entry["error"]
                entry.update(messages=list(reversed(rows)), done=True, error=None)
                self._weave(session_id, entry)
                self._transcript_cache[session_id] = entry
            return entry

    _BACKEND_NAMES = {"opencode": "OpenCode", "copilot": "Copilot", "codex": "Codex"}

    @staticmethod
    def _created(msg: Any) -> float:
        stamp = msg.get("time") if isinstance(msg, dict) else None
        try:
            return float((stamp or {}).get("created") or 0) / 1000.0
        except (TypeError, ValueError, AttributeError):
            return 0.0

    @classmethod
    def woven_messages(cls, conv: str, *, include_opencode: bool = False,
                       rows_override: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
        """Conversation turns from the shared log as transcript records."""
        import code_backend

        out = []
        rows = list(enumerate(rows_override if rows_override is not None
                              else code_backend.read_turns(conv)))
        rows.sort(key=lambda pair: (float(pair[1].get("ts") or 0), pair[0]))
        for i, row in rows:
            if not include_opencode and row.get("backend") == "opencode":
                continue
            role = str(row.get("role") or "")
            common = {"id": f"woven:{conv}:{i}",
                      "time": {"created": int(float(row.get("ts") or 0) * 1000)}}
            if role == "compaction":
                out.append({**common, "type": "compaction", "status": "completed",
                            "summary": str(row.get("content") or ""),
                            "reason": "OpenCode compacted context",
                            "model": {"id": str(row.get("model") or "")}})
            elif role == "compaction_error":
                out.append({**common, "type": "compaction", "status": "failed",
                            "error": str(row.get("content") or "Context compaction failed")})
            else:
                out.append({**common, "type": "woven", "role": role,
                            "backend": str(row.get("backend") or "freeda"),
                            "text": str(row.get("content") or ""),
                            "tools": list(row.get("tools") or []),
                            "blocks": list(row.get("blocks") or []),
                            "reasoning": str(row.get("reasoning") or ""),
                            "model": str(row.get("model") or ""),
                            "prompt_details": row.get("prompt_details") or {}})
        return out

    def _weave(self, session_id: str, entry: dict[str, Any]) -> None:
        """Interleave turns other agents (Copilot) ran in this session's
        Freeda conversation, so one transcript shows the whole conversation."""
        try:
            import code_backend

            conv = code_backend.conversation_for("opencode", session_id)
            woven = self.woven_messages(conv) if conv else []
            all_rows = self.woven_messages(conv, include_opencode=True) if conv else []
        except Exception as exc:
            print(f"[workspace] weave {session_id}: {exc}", flush=True)
            return
        if not woven:
            woven = []
        # OpenCode's native transcript is shown instead of a duplicate woven
        # user row. Copy saved prompt details onto that native row by exact
        # authored text so capture survives refresh and older-message paging.
        prompt_rows: dict[str, dict[str, Any]] = {}
        for row in all_rows:
            if row.get("type") == "woven" and row.get("role") == "user" and row.get("prompt_details"):
                prompt_rows[str(row.get("text") or "").strip()] = row["prompt_details"]
        merged: list[Any] = []
        native = [m for m in entry["messages"] if not (isinstance(m, dict) and m.get("type") == "woven")]
        for msg in native:
            if not isinstance(msg, dict) or str(msg.get("type") or "").lower() != "user":
                continue
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                meta = msg.get("metadata")
                text = meta.get("displayText") if isinstance(meta, dict) else ""
            detail = prompt_rows.get(str(text or "").strip())
            if detail:
                msg["prompt_details"] = detail
        j = 0
        last = 0.0
        for msg in native:
            stamp = self._created(msg) or last
            while j < len(woven) and self._created(woven[j]) <= stamp:
                merged.append(woven[j]); j += 1
            merged.append(msg)
            last = stamp
        merged.extend(woven[j:])
        entry["messages"] = merged

    @staticmethod
    def native_rows(messages: list[Any]) -> list[dict[str, Any]]:
        """User/assistant text of an OpenCode session, for the shared log.

        Consecutive assistant steps of one run are joined into one reply.
        """
        rows: list[dict[str, Any]] = []
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "")
            ts = _OpenCodeProjectService._created(msg)
            if mtype == "user":
                text = msg.get("text")
                if not isinstance(text, str) or not text.strip():
                    meta = msg.get("metadata")
                    text = meta.get("displayText") if isinstance(meta, dict) else ""
                if isinstance(text, str) and text.strip():
                    rows.append({"role": "user", "content": text.strip(), "ts": ts})
            elif mtype == "assistant":
                parts = [str(p.get("text") or "") for p in msg.get("content") or []
                         if isinstance(p, dict) and p.get("type") == "text"]
                text = "\n\n".join(t.strip() for t in parts if t.strip())
                if not text:
                    continue
                model = msg.get("model")
                model_id = str(model.get("id") or "") if isinstance(model, dict) else ""
                if rows and rows[-1]["role"] == "assistant":
                    rows[-1]["content"] += "\n\n" + text
                    rows[-1]["ts"] = ts or rows[-1]["ts"]
                else:
                    rows.append({"role": "assistant", "content": text, "ts": ts,
                                 "model": model_id})
        return rows

    def cached_messages(self, session_id: str) -> list[Any]:
        entry = self._transcript_cache.get(session_id) or {}
        return [m for m in entry.get("messages") or []
                if not (isinstance(m, dict) and m.get("type") == "woven")]

    def _ensure_turns(self, session_id: str, entry: dict[str, Any], shown: int,
                      turns: int) -> None:
        """Fetch pages until the visible window contains ``turns`` user turns."""
        with self._session_lock(session_id):
            while not entry["done"]:
                messages = entry["messages"]
                end = max(0, len(messages) - shown)
                user_turns = sum(
                    1 for msg in messages[:end]
                    if str(msg.get("type") or "").lower() == "user"
                )
                if user_turns >= turns:
                    break
                self._fetch_older(session_id, entry)
                if entry["error"] is not None:
                    break

    def _transcript_page(
        self, session_id: str, entry: dict[str, Any], shown: int,
    ) -> dict[str, Any]:
        """The page ending ``shown`` messages before the newest one.

        ``cursor`` is the count of newest messages displayed so far (distance
        from the end), which stays valid as older history is fetched lazily.
        """
        with self._session_lock(session_id):
            self._ensure_turns(session_id, entry, shown, self._TRANSCRIPT_TURNS)
            messages = entry["messages"]
            end = max(0, len(messages) - shown)
            starts = [i for i, msg in enumerate(messages[:end])
                      if str(msg.get("type") or "").lower() == "user"]
            start = starts[-self._TRANSCRIPT_TURNS] if len(starts) >= self._TRANSCRIPT_TURNS else 0
            window = messages[start:end]
            has_more = start > 0 or not entry["done"]
            return {
                "ok": True,
                "session": {"id": session_id},
                "items": self._transcript_items(window),
                "cursor": len(messages) - start,
                "has_more": has_more and (bool(window) or entry["error"] is not None),
                "loaded_messages": len(window),
                "unreachable": entry["error"] is not None and start == 0,
                "error_detail": str(entry["error"])[:300] if entry["error"] is not None else "",
            }

    def session_transcript(self, session_id: str) -> dict[str, Any]:
        """Newest page of a session's transcript, plus a cursor for older pages."""
        session_id = str(session_id or "").strip()
        if not session_id:
            raise RuntimeError("A session id is required.")
        entry = self._transcript_entry(session_id, refresh=True)
        page = self._transcript_page(session_id, entry, 0)
        info = self._session_info(session_id, entry)
        page["model"] = self._model_summary(info, entry["messages"])
        # A subagent runs in a child session, which carries a ``parentID``; the
        # caller must not open it as a project conversation (incident 001).
        page["parentID"] = (str((info or {}).get("parentID") or "")
                            if isinstance(info, dict) else "")
        try:
            page["server"] = self._ensure_server()
        except Exception:
            page["server"] = ""
        return page

    def transcript_page(self, session_id: str, cursor: int) -> dict[str, Any]:
        """The page of messages older than the ``cursor`` newest (for scroll-up)."""
        session_id = str(session_id or "").strip()
        if not session_id:
            raise RuntimeError("A session id is required.")
        try:
            shown = max(0, int(cursor))
        except (TypeError, ValueError):
            shown = 0
        entry = self._transcript_entry(session_id, refresh=False)
        return self._transcript_page(session_id, entry, shown)

    def stream_events(self, stop: threading.Event, on_event: Any,
                      on_state: Any = None) -> None:
        """Read ``/api/event`` (SSE) and pass each decoded event to ``on_event``.

        Runs until ``stop`` is set. A dropped connection re-resolves the
        server and reconnects with backoff, so a restarted service is picked
        up without the caller doing anything. ``on_state(up, detail)`` is
        told when the connection is lost and when it comes back.
        """
        down = False
        delay = 1.0
        while not stop.is_set():
            try:
                base_url = self._ensure_server()
                request = urllib.request.Request(
                    f"{base_url}{self._EVENTS_PATH}",
                    headers=self._headers(), method="GET",
                )
                # Heartbeats keep this connection warm; the timeout only fires
                # when the server has gone quiet for over a minute.
                with urllib.request.urlopen(request, timeout=70) as response:
                    if down and on_state is not None:
                        on_state(True, "")
                    down = False
                    delay = 1.0
                    for raw in response:
                        if stop.is_set():
                            return
                        line = raw.decode("utf-8", "replace").strip()
                        if not line or line.startswith(":") or not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if not payload:
                            continue
                        try:
                            event = json.loads(payload)
                        except ValueError:
                            continue
                        if isinstance(event, dict):
                            on_event(event)
                raise ConnectionError("OpenCode closed the event stream")
            except Exception as exc:
                if stop.is_set():
                    return
                if not down and on_state is not None:
                    on_state(False, f"{type(exc).__name__}: {exc}"[:200])
                down = True
                self._invalidate()
                stop.wait(delay)
                delay = min(delay * 2, 15.0)

    def close(self) -> None:
        self._invalidate()


CONV_PREFIX = "conv:"

# An in-place restart waits for the running turn before it re-execs, polling every
# ``_RESTART_POLL`` seconds; ``RESTART_MAX_WAIT`` caps the wait so a genuinely
# stuck turn cannot hold the restart forever (0 disables the cap). See
# ``WorkspaceApi.finish_live_turns_for_restart``.
_RESTART_POLL = 0.5
RESTART_MAX_WAIT = float(os.environ.get("FREEDA_WORKSPACE_RESTART_MAX_WAIT") or 1800)
# If the wait cap elapses with the turn still running, the restart asks this
# window's own turn to stop and gives its backend this long to tear down the
# process tree before the turn is closed (incident 009, docs/INCIDENTS.md).
_RESTART_CLEANUP_WAIT = float(
    os.environ.get("FREEDA_WORKSPACE_RESTART_CLEANUP_WAIT") or 10)


def weave_code_conversations(data: dict[str, Any], folder: str) -> None:
    """Expose one stable ``conv:`` row per Freeda conversation in this folder.

    OpenCode native session rows linked to a Freeda conversation are hidden;
    unlinked native sessions remain available as standalone legacy rows.

    Phase 3 (spec §10.2): one project session per code folder, so only the
    newest conversation in this folder is listed. Its older siblings are still
    hidden from the native list (they are Freeda sessions, not standalone).
    """
    import code_backend

    conversations = code_backend.conversations_in(folder)
    visible_conversations = {row["conversation"] for row in conversations}
    rows = [row for row in (data.get("sessions") or [])
            if code_backend.conversation_for("opencode", str(row.get("id") or ""))
            not in visible_conversations]
    extra = []
    for conv in conversations[:1]:
        turns = code_backend.read_turns(conv["conversation"])
        first = next((t["content"] for t in turns if t.get("role") == "user"), "")
        # A stored title (``code_backend.set_title``) is the owner's name for the
        # session; only fall back to the first prompt when none was set.
        title = (str(conv.get("title") or "").strip()
                 or " ".join(str(first).split())[:80] or "Code conversation")
        names = [_OpenCodeProjectService._BACKEND_NAMES.get(b, b) for b in conv["backends"]]
        labels = " · ".join(names or ["Freeda"])
        extra.append({
            "id": CONV_PREFIX + conv["conversation"],
            "directory": folder, "title": title,
            "subtitle": labels + f" · {sum(1 for t in turns if t.get('role') == 'assistant')} turns",
            "outcome": "", "kind": "conversation", "backends": conv["backends"],
            "updated": conv["updated"] * 1000.0,
            "age": _OpenCodeProjectService._age(conv["updated"] * 1000.0),
        })
    if extra:
        rows = sorted(rows + extra, key=lambda r: float(r.get("updated") or 0), reverse=True)
    data["sessions"] = rows


class WorkspaceApi:
    """pywebview bridge: JS -> Python for turns, modes, sessions and voice.

    Python -> JS goes through ``window.FreedaBridge.onEvent(...)``. The model
    client's own stream (route/reasoning/tool_start/tool_end/text/error) is
    forwarded by registering this object as an event sink on ``assistant``.
    """

    # The UI has one mode; Freeda has three independent toggles.
    _TOGGLES = {
        "chat": (0, 0, 0),
        "plan": (1, 0, 0),   # "Brain" in the UI
        "work": (0, 1, 0),
        "code": (0, 0, 1),
    }

    def __init__(self) -> None:
        self._window: Optional[webview.Window] = None
        self._sink = self._on_client_event
        self._registered = False
        self._lock = threading.Lock()
        self._active = False
        self._stop = False
        self._streamed = ""
        # The mode this window last applied, the project conversation the
        # composer is pointed at (set by ``_continue_code``), and the title of
        # the chat transcript most recently resumed. A mode change while either
        # session is live asks first via the approvals card, so a turn cannot be
        # written into it from another mode unnoticed.
        self._mode = ""
        self._open_conv = ""
        self._chat_title = ""
        self._tool_ids: dict[str, list[tuple[str, float]]] = {}
        self._tool_calls: dict[str, tuple[str, float]] = {}
        self._tool_seq = 0
        # Monotonic UI sequence so a late notice can be inserted where it
        # happened instead of being appended under the answer.
        self._emit_seq = 0
        self._emit_lock = threading.Lock()
        self._last_reason = 0.0
        self._opencode_projects = _OpenCodeProjectService()
        self._native_history_cache: dict[tuple[str, str], list[dict[str, Any]]] = {}
        # Turn ids whose recovery block already started a new turn, so a double
        # click cannot run the continuation twice.
        self._recovered: set[str] = set()
        # Approval requests arrive on the agent thread; the card is only usable
        # if this window is actually on screen, so a presenter callback raises it.
        self._approval_sink = self._on_approval_request
        self._approval_closer = self._on_approval_closed
        self._presenter: Optional[Any] = None
        # Live OpenCode transcript: one SSE reader + one delta flusher per
        # watched session. Buffers are coalesced so a fast model does not
        # hammer the JS bridge once per token.
        self._live_lock = threading.RLock()
        self._live_session = ""
        self._live_stop: Optional[threading.Event] = None
        self._live_text: dict[str, str] = {}
        self._live_reason: dict[str, str] = {}
        self._live_closed: set[str] = set()
        self._live_models: dict[str, str] = {}
        self._live_compact = ""
        self._live_last_error = ""
        self._live_flush = threading.Event()
        # The live_turn journal this watcher is publishing (Phase 2): a native
        # OpenCode session a workspace turn is not driving still reaches the
        # phone. ``_live_turn_tools`` maps a tool id to its name so tool_start
        # and tool_end pair up.
        self._live_turn_id = ""
        self._live_turn_session = ""
        self._live_turn_tools: dict[str, str] = {}
        self._chat_journal_turn_id = ""
        self._compaction_watch_lock = threading.RLock()
        self._compaction_watch_session = ""
        self._compaction_watch_stop: Optional[threading.Event] = None
        self._ide: Optional[Any] = None

    # -- wiring ------------------------------------------------------------
    def attach(self, win: webview.Window) -> None:
        self._window = win
        threading.Thread(target=_warm_usage, daemon=True).start()
        try:
            win.events.closed += lambda *args: (self.unwatch_project_session(),
                                           self.stop_compaction_watch(),
                                           self._opencode_projects.close(),
                                           self._close_ide(),
                                           _stop_copilot())
        except Exception:
            pass
        threading.Thread(target=_start_copilot, daemon=True).start()
        threading.Thread(target=self._watch_relayed_approvals, daemon=True).start()
        try:
            import approvals

            approvals.set_sink(self._approval_sink)
            approvals.on_close(self._approval_closer)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] approvals not attached: {exc}", flush=True)
        try:
            import assistant

            assistant.add_sink(self._sink)
            self._registered = True
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] assistant not attached: {exc}", flush=True)

    def home_html(self) -> str:
        """The static homepage HTML for the in-workspace Home view.

        The page is rendered in an iframe that covers the centre column; it has
        no prompt box, so the view is display-only. The owner's notifications are
        rendered into the header bell panel here, so the bell shows the current
        list each open.
        """
        page = _home_page()
        bell_rows, bell_unread = _notifications_bell_html()
        page = page.replace("<!--FREEDA_NOTIF_BELL_ROWS-->", bell_rows, 1)
        page = page.replace("<!--FREEDA_NOTIF_BELL_BADGE-->", str(bell_unread), 1)
        page = page.replace("<!--FREEDA_NOTIF_BELL_COUNT-->",
                            f"{bell_unread} unread" if bell_unread else "All read", 1)
        inbox = _gmail_inbox_html()
        page = page.replace("<!--FREEDA_INBOX-->", inbox["rows"], 1)
        page = page.replace("<!--FREEDA_INBOX_BADGE-->", inbox["badge"], 1)
        page = page.replace("<!--FREEDA_INBOX_MODE-->", inbox["mode"], 1)
        page = page.replace("<!--FREEDA_INBOX_REFRESH-->", inbox["refresh"], 1)
        page = page.replace("<!--FREEDA_INBOX_MORE-->", inbox.get("more", ""), 1)
        rrows, rdue = _reminders_html()
        page = page.replace("<!--FREEDA_REMINDERS-->", rrows, 1)
        page = page.replace("<!--FREEDA_REMINDERS_BADGE-->", f"{rdue} due", 1)
        career = _career_html()
        page = page.replace("<!--FREEDA_CAREER_STATUS-->", career["status_span"], 1)
        page = page.replace("<!--FREEDA_CAREER_SCORE-->", career["score"], 1)
        page = page.replace("<!--FREEDA_CAREER_ARC-->", career["arc"], 1)
        page = page.replace("<!--FREEDA_CAREER_COUNT-->", career["count"], 1)
        page = page.replace("<!--FREEDA_CAREER_ROLE-->", career["role"], 1)
        page = page.replace("<!--FREEDA_CAREER_SUBTEXT-->", career["subtext"], 1)
        page = page.replace("<!--FREEDA_CAREER_DRAWER-->", career["drawer"], 1)
        page = page.replace("<!--FREEDA_CAREER_BADGE-->", career["badge"], 1)
        page = page.replace("<!--FREEDA_CAREER_ROWS-->", career["rows"], 1)
        page = page.replace("<!--FREEDA_CAREER_CARDS-->", career["cards"], 1)
        page = page.replace("<!--FREEDA_CAREER_ACTIVE_BADGE-->", career["active_badge"], 1)
        tasks = _tasks_html()
        counts = tasks["counts"]
        page = page.replace("<!--FREEDA_TASKS_COUNT-->", f"{counts['open']} open", 1)
        page = page.replace("<!--FREEDA_TASKS_ALL-->", str(counts["open"]), 1)
        page = page.replace("<!--FREEDA_TASKS_FREEDA-->", str(counts["freeda"]), 1)
        page = page.replace("<!--FREEDA_TASKS_ME-->", str(counts["me"]), 1)
        badge = (f"{counts['open']} open"
                 + (f" · {counts['overdue']} overdue" if counts["overdue"] else ""))
        page = page.replace("<!--FREEDA_TASKS_BADGE-->", badge, 1)
        page = page.replace("<!--FREEDA_GOALS_BADGE-->", f"{counts['goals']} active", 1)
        page = page.replace("<!--FREEDA_GOALS-->", tasks["goals"], 1)
        page = page.replace("<!--FREEDA_TASKS_FREEDA-->", tasks["freeda"], 1)
        page = page.replace("<!--FREEDA_TASKS_ME-->", tasks["me"], 1)
        page = page.replace("<!--FREEDA_GOAL_OPTIONS-->", tasks["goal_options"], 1)
        page = page.replace("<!--FREEDA_AK5_BOARD_CARD-->", tasks["ak5_board"], 1)
        page = page.replace("<!--FREEDA_BRIEF-->", _brief_card_html(), 1)
        page = page.replace("<!--FREEDA_BRIEF_JSON-->",
                            json.dumps(_brief_bullets_html()).replace("<", "\\u003c"), 1)
        page = page.replace("<!--FREEDA_BRIEF_CAREER-->",
                            _brief_row_text("Career Discovery"), 1)
        page = page.replace("<!--FREEDA_BRIEF_REFLECTION-->",
                            _brief_row_text("Yesterday's Reflection"), 1)
        page = page.replace("<!--FREEDA_APPROVALS_JSON-->",
                            json.dumps(_approvals_counts()).replace("<", "\\u003c"), 1)
        calendar = _calendar_html()
        page = page.replace("<!--FREEDA_CALENDAR-->", calendar["rows"], 1)
        page = page.replace("<!--FREEDA_CALENDAR_BADGE-->", calendar["badge"], 1)
        page = page.replace("<!--FREEDA_CALENDAR_DATE-->", calendar["date"], 1)
        page = page.replace("<!--FREEDA_CALENDAR_REFRESH-->", calendar.get("refresh", "0"), 1)
        page = page.replace("<!--FREEDA_HOME_ORB-->", _home_orb_page(), 1)
        page = page.replace("<!--IHSAN_REFRESH-->", _ihsan_refresh_html(), 1)
        page = _ihsan_fund_body(page)
        page = _ihsan_approvals(page)
        page = _ihsan_scans(page)
        page = _ihsan_inbox(page)
        return page

    def ihsan_demo_dashboard(self) -> dict[str, Any]:
        """Write and open the Ihsan demo dashboard (no-op unless demo mode is on)."""
        try:
            from freeda_core.ihsan_demo import wiring

            return wiring.open_dashboard()
        except Exception as exc:  # noqa: BLE001 - never break the workspace
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def notifications_delete(self, nid: str = "") -> dict[str, Any]:
        """Delete one Home notification (owner only); the widget calls this."""
        return self._notification_action("delete", nid)

    def notifications_mark_read(self, nid: str = "") -> dict[str, Any]:
        """Mark one Home notification read (owner only)."""
        return self._notification_action("read", nid)

    def notifications_mark_all_read(self) -> dict[str, Any]:
        """Mark every Home notification read (owner only)."""
        return self._notification_action("read_all", "")

    def outlook_calendar_refresh(self) -> dict[str, Any]:
        """Refresh today's Outlook events for the Home calendar widget (owner only)."""
        if not m365_session.enabled():
            return {"ok": False, "error": "the Microsoft 365 account is off"}
        if not m365_session.available() or m365_session.owner_only_error():
            return {"ok": False, "error": m365_session.setup_hint() or "not ready"}
        snap = _outlook_calendar_fetch()
        return {"ok": not snap.get("error"), "count": len(snap.get("rows") or []),
                "error": snap.get("error") or ""}

    def google_calendar_refresh(self) -> dict[str, Any]:
        """Refresh today's Google Calendar events for the Home calendar widget."""
        if not google_calendar.enabled():
            return {"ok": False, "error": "Google Calendar is off (FREEDA_GOOGLE_CALENDAR=0)"}
        if not google_calendar.available():
            return {"ok": False,
                    "error": google_calendar.setup_hint() or "Google Calendar is not connected."}
        snap = _google_calendar_fetch()
        return {"ok": not snap.get("error"), "count": len(snap.get("rows") or []),
                "error": snap.get("error") or ""}

    def inbox_refresh(self) -> dict[str, Any]:
        """Refresh the Home inbox caches (Gmail, and Outlook when enabled).

        Runs on a bridge thread, so a network read never blocks the UI. A no-op
        when the feature flag is off or Gmail is not configured.
        """
        if not gmail_inbox.enabled():
            return {"ok": False, "error": "the Home inbox is off (FREEDA_HOME_INBOX=0)"}
        if not gmail_inbox.available():
            return {"ok": False,
                    "error": gmail_inbox.setup_hint() or "Gmail is not connected."}
        snap = _inbox_cache_fetch()
        count = len(snap.get("rows") or [])
        error = snap.get("error") or ""
        if outlook_inbox.enabled() and outlook_inbox.available():
            osnap = _outlook_inbox_fetch()
            count += len(osnap.get("rows") or [])
            error = error or (osnap.get("error") or "")
        return {"ok": not error, "count": count, "error": error}

    @staticmethod
    def _notification_action(action: str, nid: str) -> dict[str, Any]:
        try:
            from freeda_core import access, notifications as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "unread": 0}
        try:
            if action == "delete":
                ok = store.delete(access.OWNER_LOCAL, str(nid or ""))
            elif action == "read":
                ok = store.mark_read(access.OWNER_LOCAL, str(nid or ""))
            else:
                store.mark_all_read(access.OWNER_LOCAL)
                ok = True
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), "unread": store.unread_count()}
        return {"ok": bool(ok), "unread": store.unread_count()}

    # -- career (Home career widgets) -------------------------------------
    def career_shortlist(self, jid: str = "") -> dict[str, Any]:
        """Move a job to the shortlist (owner only); the widget calls this."""
        return self._career_action("shortlist", jid)

    def career_dismiss(self, jid: str = "") -> dict[str, Any]:
        """Dismiss a job so it never comes back (owner only)."""
        return self._career_action("dismiss", jid)

    def career_add_link(self, url: str = "") -> dict[str, Any]:
        """Fetch, score and add one pasted job link (owner only); the widget calls this."""
        return self._career_action("add_link", "", {"url": url})

    def career_role_detail(self, jid: str = "") -> dict[str, Any]:
        """Deterministic data for the role modal's About tab (owner only).

        No model call and no browser. Generated insights (salary estimate, a day
        in the role, gaps, learning) arrive in a later slice behind a Generate
        button; this method returns only what the store and the draft check hold.
        """
        try:
            from freeda_core import career
            from freeda_core.career import store, tailor
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        job = store.get(str(jid or ""))
        if job is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        check = tailor.read_check(job.get("id")) or {}
        files: list[dict[str, Any]] = []
        folder = tailor.application_dir(str(job.get("id") or ""))
        for name in ("cv.md", "cover.md", "answers.json", "job.json"):
            path = folder / name
            if path.is_file():
                files.append({"name": name, "chars": path.stat().st_size})
        drafts: dict[str, str] = {}
        for name in ("cv.md", "cover.md"):
            path = folder / name
            if path.is_file():
                try:
                    drafts[name] = path.read_text(encoding="utf-8")
                except OSError:
                    pass
        state = str(job.get("state") or "new")
        reasons = [str(reason) for reason in (job.get("reasons") or []) if str(reason).strip()]
        flagged = [str(item) for item in (check.get("flagged") or []) if str(item).strip()]
        try:
            from freeda_core.career import insights as career_insights
            cached = career_insights.read(str(job.get("id") or ""))
        except Exception:  # noqa: BLE001 - the About tab must render without it
            cached = None
        form = None
        try:
            form_path = folder / "form.json"
            if form_path.is_file():
                form = json.loads(form_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            form = None
        return {
            "ok": True,
            "id": job.get("id"),
            "title": job.get("title") or "(no title)",
            "company": job.get("company") or "",
            "location": job.get("location") or "",
            "url": job.get("canonical_url") or job.get("url") or "",
            "score": job.get("score"),
            "state": state,
            "source": job.get("source") or "",
            "posted_at": job.get("posted_at") or "",
            "reasons": reasons,      # the match details / pros
            "gaps": [],              # not stored; generated insights fill this later
            "cons": [],              # not stored; generated insights fill this later
            "check": {"ok": bool(check.get("ok")), "flagged": flagged},
            "tailored": state in ("tailored", "applied") and bool(check.get("ok")),
            "files": files,
            "drafts": drafts,
            "insights": cached,
            "insights_error": "",
            "form": form,
            "form_error": "",
        }

    def career_save_drafts(self, jid: str = "", cv: str = "", cover: str = "") -> dict[str, Any]:
        """Save edited job-local drafts and re-run the fact check (owner only).

        Never touches the master CV. Returns the refreshed role detail so the
        open modal can re-render; a failing check makes the job ``shortlisted``
        again, so Apply is refused until it passes.
        """
        try:
            from freeda_core import career
            from freeda_core.career import store, tailor
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        if store.get(str(jid or "")) is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        try:
            if str(cv or "").strip():
                tailor.write_draft(jid, "cv.md", cv)
            if str(cover or "").strip():
                tailor.write_draft(jid, "cover.md", cover)
            result = tailor.recheck(jid)
        except (ValueError, KeyError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        detail = self.career_role_detail(jid)
        if isinstance(detail, dict) and detail.get("ok"):
            detail["check"] = {"ok": bool(result["ok"]), "flagged": result["flagged"]}
            detail["tailored"] = bool(result["ok"])
        return detail

    def career_generate_insights(self, jid: str = "") -> dict[str, Any]:
        """Generate and cache role insights on demand (owner only, one click).

        Returns the full role detail (so the open modal can re-render) with
        ``insights`` set, or ``insights_error`` when generation fails. Nothing is
        generated unless this method is called; the cache is reused on open.
        """
        try:
            from freeda_core import career
            from freeda_core.career import insights as career_insights
            from freeda_core.career import profile as prof, store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        job = store.get(str(jid or ""))
        if job is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        result = career_insights.generate(job, prof.read_cv())
        detail = self.career_role_detail(jid)
        if not isinstance(detail, dict) or not detail.get("ok"):
            return detail if isinstance(detail, dict) else {"ok": False, "error": "detail failed"}
        if result.get("valid"):
            career_insights.write(jid, result)
            detail["insights"] = result
        else:
            detail["insights_error"] = str(result.get("error") or "generation failed")
        return detail

    def career_preview_form(self, jid: str = "", refresh: bool = False) -> dict[str, Any]:
        """Snapshot the application form headlessly (cached) and return the detail.

        No window opens and nothing is submitted; values are planned from the
        profile and the tailored files. Owner only.
        """
        try:
            from freeda_core import career
            from freeda_core.career import store
            import career_browser
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        if store.get(str(jid or "")) is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        result = career_browser.preview(str(jid), refresh=bool(refresh))
        detail = self.career_role_detail(jid)
        if isinstance(detail, dict) and detail.get("ok"):
            detail["form"] = result if result.get("ok") else None
            detail["form_error"] = ("" if result.get("ok")
                                    else str(result.get("error") or "preview failed"))
        return detail

    #: Live apply runs started from the UI, keyed by job id.
    _APPLY_THREADS: dict[str, Any] = {}

    def career_apply_start(self, jid: str = "", overrides: Any = None) -> dict[str, Any]:
        """Start the existing two-card apply flow for one tailored job (owner only).

        Runs in a background thread so the bridge call returns at once; the
        approval cards reach this workspace window through the broker, and the
        outcome is written to ``fill.json``. Requires ``FREEDA_CAREER_APPLY``.
        """
        import threading

        try:
            from freeda_core import career
            from freeda_core.career import store, tailor
            import career_browser
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        if not career_browser.enabled():
            return {"ok": False, "error": "career apply is disabled (FREEDA_CAREER_APPLY=0)"}
        job = store.get(str(jid or ""))
        if job is None:
            return {"ok": False, "error": f"No job {jid!r}"}
        if str(job.get("state")) not in ("tailored", "applied"):
            return {"ok": False, "error": "tailor the job and pass the check first"}
        if not tailor.passed(str(jid)):
            return {"ok": False, "error": "the draft has not passed the fact check"}
        chosen: dict[str, str] = {}
        if isinstance(overrides, dict):
            chosen = {str(key): str(value) for key, value in overrides.items()
                      if str(value).strip()}
        elif isinstance(overrides, str) and overrides.strip():
            try:
                parsed = json.loads(overrides)
                if isinstance(parsed, dict):
                    chosen = {str(key): str(value) for key, value in parsed.items()
                              if str(value).strip()}
            except (ValueError, TypeError):
                chosen = {}
        running = WorkspaceApi._APPLY_THREADS.get(str(jid))
        if running is not None and running.is_alive():
            return {"ok": True, "status": "running"}

        def _run() -> None:
            try:
                career_browser.start(str(jid), overrides=chosen)
            except Exception:  # noqa: BLE001 - the outcome lands in fill.json
                pass

        thread = threading.Thread(target=_run, daemon=True,
                                  name=f"career-apply-{str(jid)[:8]}")
        WorkspaceApi._APPLY_THREADS[str(jid)] = thread
        thread.start()
        return {"ok": True, "status": "started"}

    @staticmethod
    def _career_action(action: str, jid: str,
                       extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        try:
            from freeda_core import career
            from freeda_core.career import store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not career.enabled():
            return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
        try:
            if action == "add_link":
                import asyncio

                from freeda_core.career import link
                row = asyncio.run(link.add(str((extra or {}).get("url") or "")))
                return {"ok": bool(row), "job": row}
            if action == "shortlist":
                ok = store.set_state(str(jid or ""), "shortlisted")
            else:
                ok = store.dismiss(str(jid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc)}
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": bool(ok)}

    def reminders_add(self, text: str = "", due: str = "") -> dict[str, Any]:
        """Add one Home reminder (owner only); ``due`` is ISO 8601, HH:MM, or empty."""
        return self._reminder_action("add", "", {"text": text, "due": due})

    def reminders_done(self, rid: str = "") -> dict[str, Any]:
        return self._reminder_action("done", rid, {})

    def reminders_undo(self, rid: str = "") -> dict[str, Any]:
        return self._reminder_action("undo", rid, {})

    def reminders_snooze(self, rid: str = "", minutes: float = 60) -> dict[str, Any]:
        return self._reminder_action("snooze", rid, {"minutes": minutes})

    def reminders_delete(self, rid: str = "") -> dict[str, Any]:
        return self._reminder_action("delete", rid, {})

    # -- task planner (Home tasks widget) ---------------------------------
    def tasks_add(self, text: str = "", assignee: str = "me", cadence: str = "once",
                  due: str = "", goal: str = "", project: str = "",
                  priority: str = "normal") -> dict[str, Any]:
        """Add one Home task; ``due`` is epoch, ISO 8601, YYYY-MM-DD or HH:MM."""
        return self._task_action("add", "", {
            "text": text, "assignee": assignee, "cadence": cadence, "due": due,
            "goal": goal, "project": project, "priority": priority})

    def tasks_done(self, tid: str = "") -> dict[str, Any]:
        return self._task_action("done", tid, {})

    def tasks_undo(self, tid: str = "") -> dict[str, Any]:
        return self._task_action("undo", tid, {})

    def tasks_assign(self, tid: str = "", assignee: str = "") -> dict[str, Any]:
        return self._task_action("assign", tid, {"assignee": assignee})

    def tasks_delete(self, tid: str = "") -> dict[str, Any]:
        return self._task_action("delete", tid, {})

    def tasks_goal_add(self, text: str = "", kind: str = "project",
                       due: str = "") -> dict[str, Any]:
        """Add one Home goal (product/project/personal) with an optional deadline."""
        return self._task_action("add_goal", "", {"text": text, "kind": kind, "due": due})

    def tasks_goal_delete(self, gid: str = "") -> dict[str, Any]:
        return self._task_action("delete_goal", gid, {})

    # -- calendar (Home Calendar & Meetings widget) -----------------------
    def calendar_add(self, title: str = "", start: str = "",
                     duration_minutes: float = 60, location: str = "",
                     notes: str = "", link: str = "",
                     all_day: bool = False) -> dict[str, Any]:
        """Add one event; ``start`` is epoch, ISO 8601, YYYY-MM-DD or HH:MM."""
        return self._calendar_action("add", "", {
            "title": title, "start": start, "duration_minutes": duration_minutes,
            "location": location, "notes": notes, "link": link, "all_day": all_day})

    def calendar_delete(self, cid: str = "") -> dict[str, Any]:
        return self._calendar_action("delete", cid, {})

    @classmethod
    def _calendar_action(cls, action: str, cid: str,
                         extra: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        try:
            from freeda_core import access, calendar as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "today": 0}
        owner = access.OWNER_LOCAL
        try:
            if action == "add":
                start = cls._resolve_due_text(extra.get("start"), _time.time())
                duration = extra.get("duration_minutes")
                minutes = float(duration) if duration not in (None, "") else 60.0
                store.add(owner, str(extra.get("title") or ""), start,
                          duration_minutes=minutes,
                          all_day=bool(extra.get("all_day")),
                          location=str(extra.get("location") or ""),
                          link=str(extra.get("link") or ""),
                          notes=str(extra.get("notes") or ""))
                ok = True
            else:
                ok = store.delete(owner, str(cid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        return {"ok": bool(ok), **store.summary()}

    @classmethod
    def _resolve_due_optional(cls, raw: Any, now: float) -> Optional[int]:
        """A due epoch, or ``None`` when empty (a task need not have a deadline)."""
        text = str(raw or "").strip()
        if not text:
            return None
        return cls._resolve_due_text(text, now)

    @classmethod
    def _task_action(cls, action: str, tid: str, extra: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        try:
            from freeda_core import access, tasks as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        owner = access.OWNER_LOCAL
        try:
            if action == "add":
                store.add(owner, str(extra.get("text") or ""),
                          assignee=str(extra.get("assignee") or "me"),
                          cadence=str(extra.get("cadence") or "once"),
                          due=cls._resolve_due_optional(extra.get("due"), _time.time()),
                          goal=str(extra.get("goal") or ""),
                          project=str(extra.get("project") or ""),
                          priority=str(extra.get("priority") or "normal"))
                ok = True
            elif action == "done":
                store.complete(owner, str(tid or ""))
                ok = True
            elif action == "undo":
                store.reopen(owner, str(tid or ""))
                ok = True
            elif action == "assign":
                store.assign(owner, str(tid or ""), str(extra.get("assignee") or "me"))
                ok = True
            elif action == "add_goal":
                store.add_goal(owner, str(extra.get("text") or ""),
                               kind=str(extra.get("kind") or "project"),
                               due=cls._resolve_due_optional(extra.get("due"), _time.time()))
                ok = True
            elif action == "delete_goal":
                ok = store.delete_goal(owner, str(tid or ""))
            else:
                ok = store.delete(owner, str(tid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), **store.summary()}
        return {"ok": bool(ok), **store.summary()}

    @staticmethod
    def _resolve_due_text(raw: Any, now: float) -> int:
        """A due epoch from an epoch, an ISO 8601 string, or a clock time (HH:MM[ AM])."""
        from datetime import datetime

        text = str(raw or "").strip()
        if not text:
            return int(now) + 3600
        try:
            return int(float(text))
        except ValueError:
            pass
        try:
            return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
        for fmt in ("%I:%M %p", "%I:%M%p", "%H:%M"):
            try:
                clock = datetime.strptime(text, fmt)
            except ValueError:
                continue
            when = datetime.fromtimestamp(now).replace(
                hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
            ts = int(when.timestamp())
            return ts + 86400 if ts <= now else ts
        return int(now) + 3600

    @classmethod
    def _reminder_action(cls, action: str, rid: str, extra: dict[str, Any]) -> dict[str, Any]:
        import time as _time

        try:
            from freeda_core import access, reminders as store
        except Exception as exc:  # noqa: BLE001 - never break the widget
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "due": 0}
        owner = access.OWNER_LOCAL
        try:
            if action == "add":
                due = cls._resolve_due_text(extra.get("due"), _time.time())
                store.add(owner, str(extra.get("text") or ""), due)
                ok = True
            elif action == "done":
                ok = store.set_done(owner, str(rid or ""), True)
            elif action == "undo":
                ok = store.set_done(owner, str(rid or ""), False)
            elif action == "snooze":
                raw = extra.get("minutes")
                minutes = int(float(raw)) if raw not in (None, "") else store.DEFAULT_SNOOZE_MINUTES
                store.snooze(owner, str(rid or ""), minutes)
                ok = True
            else:
                ok = store.delete(owner, str(rid or ""))
        except PermissionError as exc:
            return {"ok": False, "error": str(exc), "due": store.due_count()}
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), "due": store.due_count()}
        return {"ok": bool(ok), "due": store.due_count()}

    def detach(self) -> None:
        self._close_ide()
        try:
            import approvals

            approvals.clear_sink(self._approval_sink)
            approvals.off_close(self._approval_closer)
            # A card nobody can answer must not leave a tool waiting: deny it.
            approvals.deny_all("the Freeda workspace was closed")
        except Exception:
            pass
        if not self._registered:
            return
        try:
            import assistant

            assistant.remove_sink(self._sink)
        except Exception:
            pass
        self._registered = False

    def set_presenter(self, fn: Optional[Any]) -> None:
        """Register a callback that raises the window before a card is shown."""
        self._presenter = fn

    def sync_state(self) -> None:
        """Push the current Freeda mode into a freshly loaded page."""
        # Sessions do not depend on assistant being configured, so populate the
        # sidebar before anything that can bail out.
        self._js("window.FreedaBridge && FreedaBridge.refreshSessions && "
                 "FreedaBridge.refreshSessions()")
        self._js("window.FreedaBridge && FreedaBridge.refreshProjects && "
                 "FreedaBridge.refreshProjects()")
        try:
            import assistant

            m = assistant.get_modes()
        except Exception:
            return
        mode = ("code" if m.get("code") else
                "work" if m.get("work") else
                "plan" if m.get("brain") else "chat")
        self._js(f"window.FreedaBridge && FreedaBridge.setMode({json.dumps(mode)})")
        voice = os.environ.get("FREEDA_TTS", "1") != "0"
        self._js(f"window.FreedaBridge && FreedaBridge.setVoice({json.dumps(voice)})")

    def get_tools(self, mode: str) -> dict[str, Any]:
        """Tools the agent would get for a mode, merged with config metadata."""
        import context as ctx

        mode = str(mode or "").strip().lower()
        if mode != "terminal" and mode not in self._TOGGLES:
            mode = "work"
        if mode == "terminal":
            # The terminal is its own device mode, outside the orb toggles.
            modes = {"terminal"}
        else:
            b, w, c = self._TOGGLES[mode]
            modes = ctx.active_modes_from_toggles(b, w, c)
        note = ctx.ui_note(mode)
        if mode == "code":
            note = self._code_tools_note() or note
        try:
            import assistant

            client = getattr(assistant.Z, "c", None)
            if client is None:
                raise RuntimeError("model client not ready")
            discovered = client.describe_tools(modes)
        except Exception as exc:
            print(f"[workspace] tools for {mode} failed: {exc}", flush=True)
            return {"mode": mode, "tools": [], "missing": [],
                    "note": note or f"Tools unavailable: {exc}"}

        snapshot = ctx.tools_snapshot(modes, discovered)
        return {"mode": mode, "note": note, **snapshot}

    _CODE_TOOL_NOTES = {
        "opencode": "OpenCode runs this turn with its own tools via `opencode run`.",
        "copilot": "GitHub Copilot runs this turn with its own tools via the Copilot SDK.",
        "codex": "OpenAI Codex runs this turn with its own tools via `codex app-server`.",
    }

    def _code_tools_note(self) -> str:
        """Tools-panel text for code mode, naming the selected backend."""
        try:
            import code_backend

            text = self._CODE_TOOL_NOTES.get(code_backend.backend(), "")
        except Exception:
            return ""
        return (text + " Freeda's own tools aren't used; edits and commands ask "
                "for approval here.") if text else ""

    def model_info(self, mode: str = "") -> dict[str, Any]:
        """The model the next turn will use in a mode, for the Model widget.

        Reads the same chain ordering the turn loop walks, so the panel shows
        what will actually run rather than a fixed default. Code mode reports
        the OpenCode model instead; Copilot and Codex models come from the
        backend chip, which the page already tracks.
        """
        import brains
        import context as ctx

        mode = str(mode or "").strip().lower()
        if mode == "terminal":
            brain = "terminal"
            info: dict[str, Any] = {"mode": "terminal", "brain": brain}
        else:
            if mode not in self._TOGGLES:
                mode = "work"
            b, w, c = self._TOGGLES[mode]
            brain = ctx.brain_for_modes(ctx.active_modes_from_toggles(b, w, c))
            info = {"mode": mode, "brain": brain}
        if brain == "code":
            # The exact `--model` the next OpenCode turn passes (env override,
            # forced model, or the code brain's next candidate).
            info["opencode"] = ""
            client = self._client()
            if client is not None and hasattr(client, "_opencode_provider"):
                try:
                    info["opencode"] = str(client._opencode_provider().model or "")
                except Exception as exc:
                    print(f"[workspace] opencode next model: {exc}", flush=True)
            if not info["opencode"]:
                try:
                    import opencode_model

                    info["opencode"] = opencode_model.get_opencode_model() or ""
                except Exception as exc:
                    print(f"[workspace] opencode model: {exc}", flush=True)
            return info
        try:
            cand = brains.upcoming(brain)
        except Exception as exc:
            print(f"[workspace] model info for {mode}: {exc}", flush=True)
            return {**info, "error": f"{type(exc).__name__}: {exc}"}
        if cand is None:
            return info
        info.update({
            "provider": cand.provider,
            "model": cand.model,
            "label": cand.label,
            "srv": cand.endpoint,
        })
        return info

    def terminal_info(self) -> dict[str, Any]:
        """Terminal mode's model chain and toolset, for its diagnostics widget.

        The terminal keeps its own mode on the Mac, so this reads the
        ``terminal`` brain and the terminal mode's tool list without moving the
        workspace's mode.
        """
        import brains
        import context as ctx

        data: dict[str, Any] = {
            "mode": "terminal",
            "brain": "terminal",
            "label": ctx.label_for_mode("terminal"),
            "tools": 0,
            "chain": [],
            "note": ctx.ui_note("terminal"),
        }
        try:
            snapshot = self.get_tools("terminal")
            data["tools"] = len(snapshot.get("tools") or [])
            data["missing"] = len(snapshot.get("missing") or [])
            data["note"] = snapshot.get("note") or data["note"]
        except Exception as exc:  # noqa: BLE001 - a widget never fails
            print(f"[workspace] terminal tools: {exc}", flush=True)
        try:
            health = brains.health("terminal")
            # One row per model: a provider key pool expands into several
            # candidates, and the widget should not repeat the same model.
            rows: dict[tuple[str, str], dict[str, Any]] = {}
            for cand in brains.chain("terminal"):
                state = health.get(cand.id) or {}
                row = rows.setdefault((cand.provider, cand.model), {
                    "provider": cand.provider,
                    "model": cand.model,
                    "label": f"{cand.provider}/{cand.model}",
                    "available": False,
                    "cooldown_s": 0,
                })
                if state.get("available", True):
                    row["available"] = True
                    row["cooldown_s"] = 0
                elif not row["available"]:
                    row["cooldown_s"] = max(
                        row["cooldown_s"], round(float(state.get("cooldown_s") or 0)))
            data["chain"] = list(rows.values())
        except Exception as exc:  # noqa: BLE001
            data["error"] = f"{type(exc).__name__}: {exc}"
        try:
            cand = brains.upcoming("terminal")
            if cand is not None:
                data.update({"provider": cand.provider, "model": cand.model,
                             "model_label": f"{cand.provider}/{cand.model}",
                             "srv": cand.endpoint})
        except Exception as exc:  # noqa: BLE001
            print(f"[workspace] terminal model: {exc}", flush=True)
        return data

    def set_terminal_brain(self, provider: str, model: str = "") -> dict[str, Any]:
        """Make a chain candidate the terminal brain's head."""
        try:
            import brains

            brains.set_head("terminal", str(provider or "").strip(),
                            model=(str(model or "").strip() or None))
            return {"ok": True, **self.terminal_info()}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def reset_terminal_brain(self) -> dict[str, Any]:
        """Clear the terminal brain's failure cooldowns."""
        try:
            import brains

            brains.reset_cooldowns("terminal")
            return {"ok": True, **self.terminal_info()}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    # -- sessions ----------------------------------------------------------
    def list_projects(self) -> dict[str, Any]:
        """Return known OpenCode projects for the workspace sidebar."""
        try:
            return self._opencode_projects.list_projects()
        except Exception as exc:
            message = f"Could not load OpenCode projects: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "projects": []}

    def list_project_sessions(self, project_id: str, folder: str = "") -> dict[str, Any]:
        """Return one project's sessions: OpenCode's own, plus Freeda
        conversations that so far ran only on Copilot in that folder."""
        try:
            data = self._opencode_projects.list_sessions(str(project_id or ""))
        except Exception as exc:
            message = f"Could not load OpenCode sessions: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "sessions": []}
        try:
            self._weave_session_list(data, str(folder or ""))
        except Exception as exc:
            print(f"[workspace] code conversations: {exc}", flush=True)
        return data

    _CONV_PREFIX = CONV_PREFIX

    def _weave_session_list(self, data: dict[str, Any], folder: str) -> None:
        weave_code_conversations(data, folder)

    def delete_project_session(self, session_id: str) -> dict[str, Any]:
        """Delete one OpenCode session from the workspace project browser."""
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working; try again when the turn finishes."}
        session_id = str(session_id or "")
        if session_id.startswith(self._CONV_PREFIX):
            import code_backend

            if code_backend.delete_conversation(session_id[len(self._CONV_PREFIX):]):
                return {"ok": True}
            return {"ok": False, "error": "That conversation no longer exists."}
        try:
            self._opencode_projects.delete_session(str(session_id or ""))
            return {"ok": True}
        except Exception as exc:
            message = f"Could not delete OpenCode session: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message}

    def set_backend_session(self, conversation: str, backend: str,
                            session_id: str) -> dict[str, Any]:
        """JS -> Python: pin a conversation to a chosen backend session.

        The supported way to return a project session to a native session it is
        already linked to (``adopt`` only re-points sessions it has never seen),
        and the way to keep the pointer there. Returns the session now in use.
        """
        import code_backend

        conv = str(conversation or "")
        if conv.startswith(self._CONV_PREFIX):
            conv = conv[len(self._CONV_PREFIX):]
        backend = str(backend or "").strip().lower()
        session_id = str(session_id or "").strip()
        if not conv or not session_id or backend not in code_backend.BACKENDS:
            return {"ok": False,
                    "error": "a conversation, a known backend and a session are required"}
        pinned = code_backend.set_backend_session(conv, backend, session_id)
        if not pinned:
            return {"ok": False, "error": "could not set the session"}
        self._log(f"{backend} session -> {session_id}")
        return {"ok": True, "conversation": conv, "backend": backend,
                "session": pinned}

    # -- Usage metrics -------------------------------------------------------
    def usage_summary(self, opts: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Filtered token/context usage for the Usage panel."""
        opts = opts if isinstance(opts, dict) else {}
        try:
            import usage_metrics

            current = opts.get("current") if isinstance(opts.get("current"), dict) else None
            data = usage_metrics.summary(
                scope=str(opts.get("scope") or "all"),
                current=current,
                source=str(opts.get("source") or "all"),
                model=str(opts.get("model") or ""),
                days=float(opts.get("days") or 0),
                session=str(opts.get("session") or ""),
                session_source=str(opts.get("session_source") or ""),
            )
            return {"ok": True, **data}
        except Exception as exc:
            print(f"[workspace] usage summary: {exc}", flush=True)
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def open_project_session(self, session_id: str, folder: str = "") -> dict[str, Any]:
        """Show a project session and continue it on the next code turn.

        The session's Freeda conversation becomes current, so whichever code
        backend is selected picks up this exact session (Copilot is handed the
        OpenCode history and vice versa). Copilot turns are woven in.
        """
        session_id = str(session_id or "")
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working."}
        if session_id.startswith(self._CONV_PREFIX):
            return self._open_conversation(session_id[len(self._CONV_PREFIX):], folder)
        try:
            data = self._opencode_projects.session_transcript(session_id)
            if isinstance(data, dict) and data.get("ok"):
                data["context"] = _usage_context("opencode", session_id)
        except Exception as exc:
            message = f"Could not load OpenCode session: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "items": []}
        if isinstance(data, dict) and str(data.get("parentID") or ""):
            # A subagent child session is read-only; opening it would link the
            # child and move the conversation's session pointer (incident 001).
            return {"ok": False, "conversation": "", "items": [],
                    "error": "That is a subagent session; open its parent session instead."}
        try:
            import code_backend

            conv, _created = code_backend.adopt("opencode", session_id, folder)
            # Turns typed in OpenCode itself join the shared log, so Copilot
            # sees them after a switch.
            synced = code_backend.sync_native(
                conv, "opencode",
                self._opencode_projects.native_rows(self._opencode_projects.cached_messages(session_id)))
            self._continue_code(conv)
            data["conversation"] = conv
            if synced:
                self._log(f"shared log: +{synced} OpenCode messages")
        except Exception as exc:
            print(f"[workspace] could not bind session {session_id}: {exc}", flush=True)
        return data

    def _continue_code(self, conv: str) -> None:
        """Make the next code turn go to ``conv`` rather than a resumed chat."""
        self._open_conv = str(conv or "")
        self._chat_title = ""
        client = self._client()
        if client is not None and hasattr(client, "unpin_resumed"):
            client.unpin_resumed()

    @staticmethod
    def _history_text_key(value: Any) -> str:
        return " ".join(str(value or "").split()).casefold()

    def _opencode_history_rows(self, session_ids: list[str]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        for session_id in session_ids:
            try:
                entry = self._opencode_projects._transcript_entry(session_id, refresh=True)
            except Exception as exc:
                print(f"[workspace] OpenCode history {session_id}: {type(exc).__name__}: {exc}",
                      flush=True)
                continue
            messages.extend(m for m in entry.get("messages") or []
                            if isinstance(m, dict) and m.get("type") != "woven")
        messages.sort(key=self._opencode_projects._created)
        rows: list[dict[str, Any]] = []
        text_parts: list[str] = []
        blocks: list[dict[str, Any]] = []

        def append_block(kind: str, text: str) -> None:
            if text and blocks and blocks[-1].get("type") == kind:
                blocks[-1]["text"] += text
            elif text:
                blocks.append({"type": kind, "text": text})

        def flush() -> None:
            text = "\n\n".join(part.strip() for part in text_parts if part.strip()).strip()
            if text or blocks:
                rows.append({"text": text, "blocks": list(blocks), "model": ""})
            text_parts.clear()
            blocks.clear()

        for msg in messages:
            kind = str(msg.get("type") or "").lower()
            if kind == "user":
                flush()
            elif kind == "assistant":
                for part in msg.get("content") or []:
                    if not isinstance(part, dict):
                        continue
                    part_type = str(part.get("type") or "").lower()
                    if part_type == "text":
                        text = str(part.get("text") or "")
                        if text.strip():
                            text_parts.append(text)
                            append_block("text", text)
                    elif part_type == "reasoning":
                        append_block("reasoning", str(part.get("text") or ""))
                    elif part_type == "tool":
                        item = self._opencode_projects._tool_item(part)
                        blocks.append({"type": "tool", "id": item.get("id", ""),
                                       "name": item.get("name", "tool"),
                                       "args": item.get("args") or {},
                                       "result": item.get("result") or "",
                                       "error": bool(item.get("error")),
                                       "status": item.get("status") or "unknown"})
                    elif part_type:
                        blocks.append({"type": "event", "label": part_type,
                                       "payload": part,
                                       "icon": "activity", "tone": "info"})
                if msg.get("error"):
                    blocks.append({"type": "event", "label": "OpenCode error",
                                   "detail": str(msg.get("error")), "icon": "alert", "tone": "error"})
            elif kind == "compaction":
                blocks.append({"type": "compaction",
                               "summary": str(msg.get("summary") or msg.get("text") or ""),
                               "meta": str(msg.get("reason") or "")})
            elif kind in {"synthetic", "model-switched", "agent-switched", "idle"}:
                items = self._opencode_projects._transcript_items([msg])
                for item in items:
                    if item.get("kind") in {"notice", "error", "compaction", "status"}:
                        label = str(item.get("label") or item.get("title") or "Event")
                        if label.startswith(("Model ·", "Model →")):
                            continue
                        block = {"type": item["kind"] if item["kind"] == "compaction" else "event",
                                 "label": label,
                                 "detail": item.get("detail") or item.get("message") or "",
                                 "icon": item.get("icon") or "activity",
                                 "tone": item.get("tone") or "info"}
                        blocks.append(block)
        flush()
        return rows

    def _native_history_rows(self, conv: str, backend: str) -> list[dict[str, Any]]:
        import code_backend

        key = (conv, backend)
        if key in self._native_history_cache:
            return self._native_history_cache[key]
        session_ids = code_backend.session_ids_for(conv, backend)
        history: list[dict[str, Any]] = []
        try:
            if backend == "opencode":
                history = self._opencode_history_rows(session_ids)
            elif backend == "copilot" and session_ids:
                import copilot_agent
                if copilot_agent.available():
                    agent = copilot_agent.agent()
                    for session_id in session_ids:
                        try:
                            history.extend(agent.history_rows(session_id))
                        except Exception as exc:
                            print(f"[workspace] Copilot history {session_id}: "
                                  f"{type(exc).__name__}: {exc}", flush=True)
            elif backend == "codex" and session_ids:
                import codex_agent
                if codex_agent.available():
                    agent = codex_agent.agent()
                    for session_id in session_ids:
                        try:
                            history.extend(agent.history_rows(session_id))
                        except Exception as exc:
                            print(f"[workspace] Codex history {session_id}: "
                                  f"{type(exc).__name__}: {exc}", flush=True)
        except Exception as exc:
            print(f"[workspace] native history {backend}/{conv}: {type(exc).__name__}: {exc}",
                  flush=True)
        self._native_history_cache[key] = history
        return history

    def _hydrate_conversation_page(self, conv: str, rows: list[dict[str, Any]]) -> None:
        by_backend: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            blocks = row.get("blocks") if isinstance(row.get("blocks"), list) else []
            has_detail = bool(row.get("reasoning")) or any(
                isinstance(block, dict)
                and str(block.get("type") or "") in {"reasoning", "tool", "event", "compaction"}
                for block in blocks)
            if row.get("role") == "assistant" and not has_detail:
                by_backend.setdefault(str(row.get("backend") or ""), []).append(row)
        for backend, assistant_rows in by_backend.items():
            native_rows = self._native_history_rows(conv, backend)
            unused = set(range(len(native_rows)))
            for index, row in enumerate(assistant_rows):
                source = self._history_text_key(row.get("content"))
                if not source or not unused:
                    continue
                scores = [(difflib.SequenceMatcher(None, source,
                           self._history_text_key(native_rows[i].get("text"))).ratio(), i)
                          for i in unused]
                score, match = max(scores, default=(0.0, -1))
                if score < 0.78:
                    # Native and canonical streams can differ in whitespace or
                    # combine adjacent assistant messages; preserve ordering as
                    # a fallback when both streams contain the same turn count.
                    ordered = sorted(unused)
                    if len(ordered) == len(assistant_rows) - index:
                        match = ordered[0]
                    else:
                        continue
                unused.discard(match)
                detailed = native_rows[match].get("blocks") or []
                existing = row.get("blocks") or []
                if detailed:
                    row["blocks"] = self._merge_native_blocks(existing, detailed)
                    if not row.get("reasoning"):
                        row["reasoning"] = "\n\n".join(
                            str(block.get("text") or "") for block in detailed
                            if block.get("type") == "reasoning")

    @staticmethod
    def _block_key(block: dict[str, Any]) -> tuple[Any, ...]:
        """Identity of a transcript block, used to dedupe native against canonical."""
        kind = str(block.get("type") or "")
        if kind in {"text", "reasoning"}:
            return kind, str(block.get("text") or "")
        if kind == "tool":
            return kind, str(block.get("id") or ""), str(block.get("name") or ""), \
                json.dumps(block.get("args") or {}, sort_keys=True, default=str)
        if kind == "compaction":
            return kind, str(block.get("summary") or "")
        return kind, str(block.get("label") or ""), str(block.get("detail") or "")

    @classmethod
    def _merge_native_blocks(cls, canonical: Any, detailed: Any) -> list[dict[str, Any]]:
        """Add a native row's extra blocks without reordering the canonical turn.

        The canonical log records a turn in stream order and its last text block
        is the reply. A backend can split one turn into several native messages
        (a timeout followed by an auto-continue), so the matched native row may
        begin mid-turn: its blocks are the continuation, not the whole turn.
        Prepending them moved the reply into the fold body and left a narration
        line as the visible answer (incident 012, decision 0112).

        Keep the canonical order and insert only the blocks the canonical log
        lacks, after the native block they followed. The canonical turn's final
        text block always stays last, so the reply stays the answer bubble.
        """
        base = [dict(b) for b in canonical if isinstance(b, dict)] \
            if isinstance(canonical, list) else []
        extra_blocks = [dict(b) for b in detailed if isinstance(b, dict)] \
            if isinstance(detailed, list) else []
        if not extra_blocks:
            return base
        index_of: dict[tuple[Any, ...], int] = {}
        for i, block in enumerate(base):
            index_of.setdefault(cls._block_key(block), i)
        before: list[dict[str, Any]] = []
        after: dict[int, list[dict[str, Any]]] = {}
        anchor = -1
        for block in extra_blocks:
            key = cls._block_key(block)
            if key in index_of:
                anchor = index_of[key]
                continue
            if anchor < 0:
                before.append(block)
            else:
                after.setdefault(anchor, []).append(block)
        if not before and not after:
            return base
        last = len(base) - 1
        keep_final_text = last >= 0 and str(base[last].get("type") or "") == "text"
        merged: list[dict[str, Any]] = list(before)
        for i, block in enumerate(base):
            if i == last and keep_final_text:
                # The canonical reply is the turn's answer; new detail belongs
                # in the fold above it, never after it.
                merged.extend(after.get(i, []))
                merged.append(block)
            else:
                merged.append(block)
                merged.extend(after.get(i, []))
        return merged

    def _conversation_page(self, rows: list[dict[str, Any]], cursor: int = 0,
                           turns_per_page: int = 8, conversation: str = "") -> dict[str, Any]:
        """Return a suffix or preceding page containing whole user turns."""
        total = len(rows)
        try:
            shown = max(0, min(total, int(cursor)))
        except (TypeError, ValueError):
            shown = 0
        end = total - shown if shown else total
        starts = [i for i, row in enumerate(rows[:end]) if row.get("role") == "user"]
        if not starts:
            start = 0
        else:
            start = starts[max(0, len(starts) - max(1, turns_per_page))]
        page = rows[start:end]
        if conversation:
            self._hydrate_conversation_page(conversation, page)
        return {"ok": True, "items": _OpenCodeProjectService._transcript_items(
                    _OpenCodeProjectService.woven_messages(
                        "", include_opencode=True, rows_override=page)),
                "cursor": total - start, "loaded_messages": len(page),
                "has_more": start > 0, "unreachable": False}

    @staticmethod
    def _recover_lost_turn(conv: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Fold a code turn the log lost to an error, a stop or a restart back in.

        A turn's user row is written before it runs and its assistant row only
        when it succeeds, so an interrupted turn leaves the prompt with nothing
        under it (incident 005). The live journal kept the turn's blocks, reply
        and end, so recover it on read. Best effort: a recovery failure must
        never break the history page.
        """
        try:
            import live_turn

            return live_turn.recover_turns(None, conv, rows)
        except Exception as exc:  # noqa: BLE001 - history must still render
            print(f"[workspace] recover {conv}: {exc}", flush=True)
            return rows

    def _open_conversation(self, conv: str, folder: str) -> dict[str, Any]:
        """Open the canonical cross-backend conversation from its shared log."""
        import code_backend

        rows = code_backend.read_turns(conv)
        rows = self._recover_lost_turn(conv, rows)
        if not rows:
            return {"ok": False, "error": "That conversation has no messages.", "items": []}
        page = self._conversation_page(rows, conversation=conv)
        code_backend.adopt_conversation(conv, folder)
        self._continue_code(conv)
        last = next((str(r.get("backend") or "") for r in reversed(rows)
                     if r.get("role") == "assistant"), "")
        cp_session = code_backend.session_for(conv, last)
        title = " ".join(next((r["content"] for r in rows if r.get("role") == "user"), "").split())[:80]
        return {"ok": True, "session": {"id": self._CONV_PREFIX + conv, "title": title},
                "items": page["items"], "cursor": page["cursor"],
                "has_more": page["has_more"],
                "loaded_messages": page["loaded_messages"], "conversation": conv,
                "model": None,
                "context": _usage_context(last, cp_session) if last and cp_session else None}

    def load_transcript_page(self, session_id: str, cursor: int = 0) -> dict[str, Any]:
        """Older messages for the open transcript, loaded as the user scrolls up."""
        session_id = str(session_id or "")
        if session_id.startswith("chat:"):
            try:
                import freeda_sessions as sessions

                name = session_id[len("chat:"):]
                data = sessions.open_session(name, cursor=cursor)
                return {"ok": True, **self._restore_failed_chat_activity(data)}
            except Exception as exc:
                return {"ok": False, "error": f"Could not load earlier chat turns: {exc}",
                        "items": [], "has_more": False}
        if session_id.startswith(self._CONV_PREFIX):
            try:
                import code_backend
                conv = session_id[len(self._CONV_PREFIX):]
                rows = self._recover_lost_turn(conv, code_backend.read_turns(conv))
                return self._conversation_page(rows, cursor, conversation=conv)
            except Exception as exc:
                return {"ok": False, "error": f"Could not load previous conversation: {exc}",
                        "items": [], "has_more": False}
        try:
            return self._opencode_projects.transcript_page(session_id, cursor)
        except Exception as exc:
            message = f"Could not load earlier turns: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message, "items": [], "has_more": False}

    # -- attachments -------------------------------------------------------
    def pick_attachments(self) -> dict[str, Any]:
        """Native file picker for the composer's paperclip."""
        win = self._window
        if win is None:
            return {"ok": False, "error": "No window.", "files": []}
        kind = getattr(getattr(webview, "FileDialog", None), "OPEN", None)
        if kind is None:
            kind = getattr(webview, "OPEN_DIALOG", 10)
        try:
            paths = win.create_file_dialog(kind, allow_multiple=True) or []
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "files": []}
        import attachments

        files, errors = [], []
        for path in paths:
            try:
                files.append(attachments.describe(path))
            except Exception as exc:
                errors.append(str(exc))
        return {"ok": True, "files": files, "errors": errors}

    # -- in-app file dialog ------------------------------------------------
    def browse_locations(self, projects: Any = None) -> dict[str, Any]:
        """Sidebar for the workspace's own file dialog."""
        try:
            import attachments

            rows = [{"name": "Freeda", "path": str(Path(__file__).resolve().parent)}]
            for item in projects if isinstance(projects, list) else []:
                if isinstance(item, dict) and item.get("path"):
                    rows.append({"name": str(item.get("name") or ""), "path": str(item["path"])})
            return {"ok": True, **attachments.locations(rows)}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def browse_dir(self, path: str = "", show_hidden: bool = False) -> dict[str, Any]:
        try:
            import attachments

            if str(path or "") == ":recent":
                return {"ok": True, **attachments.recent()}
            return {"ok": True, **attachments.list_dir(str(path or ""), bool(show_hidden))}
        except (FileNotFoundError, NotADirectoryError) as exc:
            return {"ok": False, "error": str(exc)}
        except PermissionError:
            return {"ok": False, "error": "Freeda isn't allowed to read this folder. "
                                          "Grant access in System Settings › Privacy & Security."}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def file_thumbnail(self, path: str) -> dict[str, Any]:
        try:
            import attachments

            return {"ok": True, **attachments.thumbnail(str(path or ""))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def file_text_preview(self, path: str) -> dict[str, Any]:
        try:
            import attachments

            return {"ok": True, **attachments.text_preview(str(path or ""))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def choose_files(self, paths: Any) -> dict[str, Any]:
        """The dialog's picks, described like native-picker results."""
        import attachments

        files, errors = [], []
        for path in paths if isinstance(paths, list) else []:
            try:
                files.append(attachments.describe(str(path)))
            except Exception as exc:
                errors.append(str(exc))
        attachments.remember(f["path"] for f in files)
        return {"ok": True, "files": files, "errors": errors}

    def reveal_path(self, path: str) -> bool:
        """Show a file in Finder (or open its folder elsewhere)."""
        target = Path(str(path or "")).expanduser()
        if not target.exists():
            return False
        try:
            if os.uname().sysname == "Darwin":
                subprocess.Popen(["open", "-R", str(target)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            else:
                folder = target if target.is_dir() else target.parent
                subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    def stage_attachment(self, name: str, data: str, mime: str = "") -> dict[str, Any]:
        """Save a pasted or dropped file so it has a path the model can open."""
        try:
            import attachments

            return {"ok": True, "file": attachments.stage(str(name or ""), str(data or ""),
                                                          str(mime or ""))}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def attachment_preview(self, path: str) -> dict[str, Any]:
        try:
            import attachments

            return {"ok": True, **attachments.preview(str(path or ""))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def project_attachment(self, session_id: str, message_id: str, index: int) -> dict[str, Any]:
        """Thumbnail data for a file part stored in an OpenCode session."""
        try:
            return {"ok": True, **self._opencode_projects.attachment(session_id, message_id,
                                                                     int(index))}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def open_attachment(self, path: str) -> bool:
        """Open an attached file with its default app."""
        p = Path(str(path or "")).expanduser()
        if not p.is_file():
            self._log(f"attachment missing: {p}")
            return False
        opener = ["open"] if os.uname().sysname == "Darwin" else ["xdg-open"]
        try:
            subprocess.Popen([*opener, str(p)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return True
        except Exception as exc:
            self._log(f"could not open {p.name}: {exc}")
            return False

    # -- live transcript (SSE) --------------------------------------------
    def watch_project_session(self, session_id: str) -> bool:
        """Tail ``/api/event`` and stream updates for one open session."""
        session_id = str(session_id or "").strip()
        if not session_id or session_id.startswith(self._CONV_PREFIX):
            return False
        with self._live_lock:
            if self._live_stop is not None:
                self._live_stop.set()
            stop = threading.Event()
            self._live_stop = stop
            self._live_session = session_id
            self._live_text = {}
            self._live_reason = {}
            self._live_closed = set()
            self._live_models = {}
            self._live_compact = ""
            self._live_last_error = ""
            self._live_flush.clear()
            self._live_turn_id = ""
            self._live_turn_session = ""
            self._live_turn_tools = {}
        threading.Thread(target=self._live_reader, args=(session_id, stop),
                         daemon=True).start()
        threading.Thread(target=self._live_flusher, args=(stop,),
                         daemon=True).start()
        self._log(f"live: watching {session_id}")
        return True

    def unwatch_project_session(self) -> bool:
        """Stop tailing the OpenCode event stream."""
        with self._live_lock:
            stop = self._live_stop
            if stop is None:
                return False
            stop.set()
            self._live_stop = None
            self._live_session = ""
            self._live_text = {}
            self._live_reason = {}
            published = self._live_turn_id
            self._live_turn_id = ""
            self._live_turn_session = ""
            self._live_turn_tools = {}
        if published:
            self._live_turn_finish("stopped")
        return True

    def watch_code_compactions(self, session_id: str, conv: str) -> bool:
        """Persist and display compaction summaries for the active Code turn."""
        session_id, conv = str(session_id or "").strip(), str(conv or "").strip()
        if not session_id or not conv:
            return False
        with self._compaction_watch_lock:
            if (session_id == self._compaction_watch_session
                    and self._compaction_watch_stop is not None
                    and not self._compaction_watch_stop.is_set()):
                return True
            if self._compaction_watch_stop is not None:
                self._compaction_watch_stop.set()
            stop = threading.Event()
            self._compaction_watch_stop = stop
            self._compaction_watch_session = session_id

        def receive(event: dict[str, Any]) -> None:
            if stop.is_set():
                return
            data = event.get("data") if isinstance(event.get("data"), dict) else {}
            if str(data.get("sessionID") or "") != session_id:
                return
            kind = str(event.get("type") or "")
            def emit_live(phase: str, **payload: Any) -> None:
                with self._lock:
                    active = self._active and not self._stop
                if active:
                    self._emit("compaction", {"phase": phase, **payload})

            if kind == "session.compaction.started":
                emit_live("start", reason=str(data.get("reason") or ""))
            elif kind == "session.compaction.delta":
                delta = str(data.get("text") or "")
                if delta:
                    emit_live("delta", delta=delta)
            elif kind == "session.compaction.ended":
                summary = str(data.get("text") or data.get("summary") or "").strip()
                if summary:
                    import code_backend
                    code_backend.append_turn(conv, "opencode", "compaction", summary,
                                             model=_oc_model_label(data.get("model")))
                emit_live("end", item=_oc_compaction_item(data, data.get("text")))
            elif kind == "session.compaction.failed":
                error = _oc_error_text(data.get("error") or "Context compaction failed")
                if error:
                    import code_backend
                    code_backend.append_turn(conv, "opencode", "compaction_error", error)
                item = _oc_error_item(data.get("error") or "Context compaction failed")
                if item.get("kind") == "error":
                    item["title"] = "Context compaction failed"
                emit_live("failed", item=item)

        def run() -> None:
            try:
                self._opencode_projects.stream_events(stop, receive)
            except Exception as exc:  # pragma: no cover - defensive
                if not stop.is_set():
                    print(f"[workspace] compaction watch failed: {exc}", flush=True)

        threading.Thread(target=run, daemon=True).start()
        return True

    def stop_compaction_watch(self) -> bool:
        with self._compaction_watch_lock:
            stop = self._compaction_watch_stop
            self._compaction_watch_stop = None
            self._compaction_watch_session = ""
        if stop is None:
            return False
        stop.set()
        return True

    def _live_reader(self, session_id: str, stop: threading.Event) -> None:
        def handle(event: dict[str, Any]) -> None:
            if stop.is_set():
                return
            try:
                self._live_event(session_id, event)
            except Exception as exc:  # pragma: no cover - defensive
                print(f"[workspace] live event failed: {exc}", flush=True)

        def state(up: bool, detail: str) -> None:
            if not stop.is_set():
                self._live_call("liveConn", {"up": up, "detail": detail})
                if not up:
                    self._log(f"live: lost OpenCode event stream ({detail}); reconnecting")
                else:
                    self._log("live: reconnected to OpenCode")

        try:
            self._opencode_projects.stream_events(stop, handle, state)
        except Exception as exc:  # pragma: no cover - defensive
            if not stop.is_set():
                print(f"[workspace] live stream stopped: {exc}", flush=True)

    @staticmethod
    def _part_key(prefix: str, data: dict[str, Any]) -> str:
        # OpenCode keys a part by (message id, ordinal). One text and one
        # reasoning part per message is the norm, but carrying the ordinal
        # keeps the correlation correct if that ever changes.
        ordinal = data.get("ordinal")
        try:
            ordinal = int(ordinal)
        except (TypeError, ValueError):
            ordinal = 0
        return f"{prefix}:{data.get('assistantMessageID') or ''}:{ordinal}"

    @staticmethod
    def _error_text(value: Any) -> str:
        return _oc_error_text(value)

    @classmethod
    def _tool_output(cls, data: dict[str, Any]) -> str:
        content = data.get("content")
        if isinstance(content, list):
            chunks = [
                str(c.get("text"))
                for c in content
                if isinstance(c, dict) and isinstance(c.get("text"), str)
            ]
            return "\n".join(chunks)
        return ""

    def _status_label(self, model_id: str, data: dict[str, Any]) -> str:
        finish = str(data.get("finish") or "").strip()
        if finish.lower() in {"success", "succeeded", "completed"}:
            finish = ""
        bits = [b for b in (model_id, finish) if b]
        tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
        try:
            out = int(tokens.get("output") or 0)
            if out:
                bits.append(f"{out} tok")
        except (TypeError, ValueError):
            pass
        return " · ".join(bits)

    def _live_event(self, session_id: str, event: dict[str, Any]) -> None:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if str(data.get("sessionID") or "") != session_id:
            return
        kind = str(event.get("type") or "")
        if kind == "session.step.started":
            message_id = str(data.get("assistantMessageID") or "")
            model = data.get("model")
            model_id = model.get("id") if isinstance(model, dict) else ""
            with self._live_lock:
                if message_id and model_id:
                    self._live_models[message_id] = model_id
                self._live_last_error = ""
            self._live_call("liveStep", {"messageID": message_id})
            if _oc_model(model):
                self._live_call("liveModel", {"last": _oc_model(model),
                                              "agent": str(data.get("agent") or "")})
        elif kind == "session.execution.started":
            with self._live_lock:
                self._live_last_error = ""
            self._live_call("liveStep", {})
        elif kind == "session.model.selected":
            model = _oc_model(data.get("model"))
            if model:
                self._live_call("liveModel", {"selected": model})
                prev = _oc_model_label(data.get("previous"))
                label = _oc_model_label(data.get("model"))
                if label != prev:
                    self._live_call("liveItem", {"kind": "notice", "tone": "info", "icon": "cpu",
                                                 "label": f"Model → {label}",
                                                 "detail": f"was {prev}" if prev else ""})
        elif kind == "session.agent.selected":
            agent = str(data.get("agent") or "")
            if agent and agent != str(data.get("previous") or ""):
                self._live_call("liveModel", {"agent": agent})
                self._live_call("liveItem", {"kind": "notice", "tone": "info", "icon": "bot",
                                             "label": f"Agent → {agent}", "detail": ""})
        elif kind == "session.compaction.started":
            self._live_call("liveCompaction", {"phase": "start",
                                               "reason": str(data.get("reason") or "")})
        elif kind == "session.compaction.delta":
            delta = str(data.get("text") or "")
            if delta:
                with self._live_lock:
                    self._live_compact += delta
                self._live_flush.set()
        elif kind == "session.compaction.ended":
            with self._live_lock:
                self._live_compact = ""
            self._live_call("liveCompaction", {"phase": "end",
                                               "item": _oc_compaction_item(data, data.get("text"))})
        elif kind == "session.compaction.failed":
            with self._live_lock:
                self._live_compact = ""
            item = _oc_error_item(data.get("error") or "Context compaction failed")
            if item["kind"] == "error":
                item["title"] = "Context compaction failed"
            self._live_call("liveCompaction", {"phase": "failed", "item": item})
        elif kind == "session.retry.scheduled":
            try:
                attempt = int(data.get("attempt") or 0)
            except (TypeError, ValueError):
                attempt = 0
            wait = 0.0
            try:
                wait = max(0.0, (float(data.get("at") or 0) / 1000.0) - time.time())
            except (TypeError, ValueError):
                pass
            self._live_call("liveRetry", {
                "attempt": attempt,
                "wait": round(wait),
                "message": _oc_error_text(data.get("error")),
            })
        elif kind == "session.status":
            status = data.get("status") if isinstance(data.get("status"), dict) else {}
            if str(status.get("type") or "") == "retry":
                self._live_call("liveRetry", {
                    "attempt": status.get("attempt") or 0,
                    "wait": 0,
                    "message": _oc_error_text(status.get("message")),
                })
        elif kind == "session.synthetic":
            notice = _oc_synthetic_notice(data.get("text"))
            if notice:
                self._live_call("liveItem", notice)
        elif kind == "session.text.started":
            self._live_call("liveTextStart", {"key": self._part_key("text", data)})
        elif kind == "session.text.delta":
            self._queue_delta(self._part_key("text", data),
                              str(data.get("delta") or ""), False)
        elif kind == "session.text.ended":
            self._close_part(self._part_key("text", data),
                             str(data.get("text") or ""), False)
        elif kind == "session.reasoning.started":
            self._live_call("liveReasonStart", {"key": self._part_key("reason", data)})
        elif kind == "session.reasoning.delta":
            self._queue_delta(self._part_key("reason", data),
                              str(data.get("delta") or ""), True)
        elif kind == "session.reasoning.ended":
            self._close_part(self._part_key("reason", data),
                             str(data.get("text") or ""), True)
        elif kind == "session.tool.input.started":
            # The tool's name arrives here; the parsed arguments arrive on
            # ``session.tool.called`` a moment later.
            self._live_call("liveToolStart", {
                "id": str(data.get("id") or ""),
                "name": str(data.get("name") or "tool"),
                "args": {},
            })
        elif kind == "session.tool.called":
            self._live_call("liveToolArgs", {
                "id": str(data.get("id") or ""),
                "args": data.get("input") if isinstance(data.get("input"), dict) else {},
            })
        elif kind == "session.tool.success":
            self._live_call("liveToolEnd", {
                "id": str(data.get("id") or ""),
                "result": self._tool_output(data),
                "error": False,
            })
        elif kind == "session.tool.failed":
            self._live_call("liveToolEnd", {
                "id": str(data.get("id") or ""),
                "result": self._error_text(data.get("error")) or self._tool_output(data),
                "error": True,
            })
        elif kind == "session.step.ended":
            message_id = str(data.get("assistantMessageID") or "")
            with self._live_lock:
                model_id = self._live_models.get(message_id, "")
            label = self._status_label(model_id, data)
            if label:
                self._live_call("liveStatus", {"label": label})
            if isinstance(data.get("tokens"), dict):
                threading.Thread(target=self._live_gauge,
                                 args=(session_id, model_id, data["tokens"]),
                                 daemon=True).start()
        elif kind in ("session.step.failed", "session.execution.failed"):
            self._live_error(_oc_error_item(data.get("error") or "The run failed"))
            if kind == "session.execution.failed":
                self._live_call("liveIdle", {})
        elif kind == "session.execution.interrupted":
            reason = str(data.get("reason") or "")
            self._live_error({"kind": "notice", "tone": "warn", "icon": "circle-stop",
                              "label": "Interrupted", "detail": reason})
            self._live_call("liveIdle", {})
        elif kind in ("session.idle", "session.execution.succeeded"):
            self._live_call("liveIdle", {})
        self._live_publish(session_id, kind, data)

    def _live_gauge(self, session_id: str, model_id: str, tokens: dict[str, Any]) -> None:
        """Refresh the Context window from a finished OpenCode step."""
        try:
            import usage_metrics

            info = usage_metrics.opencode_context({"id": model_id}, tokens)
            past = usage_metrics.session_context("opencode", session_id) or {}
            if past.get("session"):
                info["session"] = past["session"]
        except Exception as exc:
            print(f"[workspace] usage gauge: {exc}", flush=True)
            return
        with self._live_lock:
            if self._live_session != session_id:
                return
        self._live_call("setContext", info)
        self._live_call("usageChanged", {})

    def _live_error(self, item: dict[str, Any]) -> None:
        """Show an error/notice once, even when a step and its run both fail."""
        key = f"{item.get('kind')}:{item.get('message') or item.get('label')}"
        with self._live_lock:
            if key == self._live_last_error:
                return
            self._live_last_error = key
        self._live_call("liveItem", item)

    # -- live journal publishing (Phase 2) --------------------------------
    # A native OpenCode session this window is merely *watching* (not one of
    # Freeda's own turns, which assistant.ask already journals) is mirrored into
    # the same session journal, so the phone can follow it too. Every step is
    # best-effort: a journal failure must never disturb the live view.
    def _live_session_for(self, session_id: str) -> str:
        try:
            import code_backend

            return code_backend.conversation_for("opencode", session_id) or str(session_id or "")
        except Exception:
            return str(session_id or "")

    def _live_prompt_for_session(self, session_id: str) -> str:
        """Read the newest user prompt for a watched native OpenCode turn."""
        try:
            entry = self._opencode_projects._transcript_entry(session_id, refresh=True)
            for message in reversed(entry.get("messages") or []):
                if not isinstance(message, dict) or str(message.get("type") or "").lower() != "user":
                    continue
                text = message.get("text")
                if not isinstance(text, str) or not text.strip():
                    meta = message.get("metadata")
                    text = meta.get("displayText") if isinstance(meta, dict) else ""
                return str(text or "").strip()
        except Exception as exc:  # noqa: BLE001 - journaling must not disrupt the live view
            print(f"[workspace] could not capture watched turn prompt: {exc}", flush=True)
        return ""

    def _live_turn_start(self, session_id: str) -> None:
        with self._live_lock:
            if self._live_turn_id:
                return
            session = self._live_session_for(session_id)
            self._live_turn_session = session
        prompt = self._live_prompt_for_session(session_id)
        try:
            import live_turn

            turn_id = live_turn.begin(prompt, "desktop", "code", session=session)
        except Exception:
            turn_id = None
        with self._live_lock:
            if turn_id:
                self._live_turn_id = turn_id

    def _live_turn_push(self, name: str, payload: dict[str, Any]) -> None:
        with self._live_lock:
            turn_id = self._live_turn_id
        if not turn_id:
            return
        try:
            import live_turn

            if live_turn.stop_requested(turn_id):
                self._live_abort_local()
            live_turn.event(turn_id, name, payload)
        except Exception:
            pass

    def _live_turn_finish(self, status: str = "complete", reply: str = "",
                          error: str = "", note: str = "") -> None:
        with self._live_lock:
            turn_id = self._live_turn_id
            self._live_turn_id = ""
            self._live_turn_tools = {}
        if not turn_id:
            return
        try:
            import live_turn

            live_turn.finish(turn_id, status, reply=reply, error=error, note=note)
        except Exception:
            pass

    def _live_turn_busy(self) -> bool:
        """True while this window still has a turn in flight."""
        with self._lock:
            if self._active:
                return True
        with self._live_lock:
            return bool(self._live_turn_id)

    @staticmethod
    def _assistant_busy() -> bool:
        """True while any in-process assistant turn (including an orb turn) runs.

        ``assistant`` owns one busy flag for the process; the orb and any other
        in-process surface use it without touching this window's ``_active``.
        A restart that only waited on ``_active`` could cut one of those turns.
        """
        try:
            import assistant

            return bool(getattr(assistant.Z, "b", False))
        except Exception:  # noqa: BLE001 - a missing assistant is not busy
            return False

    def _restart_busy(self) -> bool:
        return self._live_turn_busy() or self._assistant_busy()

    def finish_live_turns_for_restart(self) -> None:
        """Wait for the running turn, then close any that remain, before re-exec.

        A restart that cuts a turn mid-stream loses it: the reply is never
        written to the conversation log and the window comes back with the run's
        reasoning, tools and events gone (they lived only in the streamed DOM), so
        the turn reads as if it never happened. Wait for the turn to finish and be
        recorded first; a truly stuck turn is only waited out for
        ``RESTART_MAX_WAIT`` seconds, then closed as ``stopped`` so the fresh
        window still starts clean. ``live_turn`` also reconciles any turn whose
        driver has already gone.
        """
        deadline = time.monotonic() + RESTART_MAX_WAIT if RESTART_MAX_WAIT > 0 else None
        waited = 0.0
        while self._restart_busy() and (deadline is None or time.monotonic() < deadline):
            time.sleep(_RESTART_POLL)
            waited += _RESTART_POLL
            if waited % 30 < _RESTART_POLL:
                self._log(f"restart waiting: a turn has been active for {waited:.0f}s")
        if self._restart_busy():
            # The cap elapsed with work still running. Closing the turn journal
            # is not the same as stopping the work, so ask this window's own
            # turn to stop first, then give its backend a bounded interval to
            # tear down the process tree before re-exec (incident 009).
            self._log("restart deadline: stopping the active turn before restart")
            self._live_abort_local()
            cleanup_deadline = time.monotonic() + _RESTART_CLEANUP_WAIT
            while self._restart_busy() and time.monotonic() < cleanup_deadline:
                time.sleep(_RESTART_POLL)
            if self._restart_busy():
                self._log("restart proceeding with a turn still active after cleanup wait")
        note = "the workspace restarted"
        self._live_turn_finish("stopped", note=note)
        try:
            import live_turn

            live_turn.finish_all_local("stopped", note=note)
        except Exception:
            pass

    def _live_abort_local(self) -> None:
        """Stop this window's own turn when the journal asks for it."""
        try:
            client = self._client()
        except Exception:
            client = None
        abort = getattr(client, "abort", None)
        if callable(abort):
            threading.Thread(target=abort, daemon=True).start()

    def _live_publish(self, session_id: str, kind: str, data: dict[str, Any]) -> None:
        """Map an OpenCode stream event to a live_turn journal mutation."""
        try:
            with self._lock:
                if self._active:
                    return  # Freeda's own turn: assistant.ask already journals it
            content = kind in (
                "session.text.delta", "session.reasoning.delta",
                "session.tool.input.started", "session.tool.called",
                "session.tool.success", "session.tool.failed", "session.synthetic",
            )
            # A turn opens on its own start signal, or on the first content event
            # if the start did not reach us (a session already mid-run).
            if content or kind in ("session.execution.started", "session.step.started"):
                self._live_turn_start(session_id)
            if kind == "session.text.delta":
                delta = str(data.get("delta") or "")
                if delta:
                    self._live_turn_push("text", {"text": delta})
            elif kind == "session.reasoning.delta":
                delta = str(data.get("delta") or "")
                if delta:
                    self._live_turn_push("reasoning", {"text": delta})
            elif kind == "session.tool.input.started":
                tool_id = str(data.get("id") or "")
                if tool_id:
                    with self._live_lock:
                        self._live_turn_tools[tool_id] = str(data.get("name") or "tool")
            elif kind == "session.tool.called":
                tool_id = str(data.get("id") or "")
                with self._live_lock:
                    name = self._live_turn_tools.get(tool_id, "tool")
                args = data.get("input") if isinstance(data.get("input"), dict) else {}
                self._live_turn_push("tool_start", {"name": name, "args": args})
            elif kind in ("session.tool.success", "session.tool.failed"):
                tool_id = str(data.get("id") or "")
                with self._live_lock:
                    name = self._live_turn_tools.pop(tool_id, "tool")
                failed = kind == "session.tool.failed"
                result = (self._error_text(data.get("error")) or self._tool_output(data)) \
                    if failed else self._tool_output(data)
                self._live_turn_push("tool_end",
                                     {"name": name, "result": result, "error": failed})
            elif kind == "session.synthetic":
                notice = _oc_synthetic_notice(data.get("text"))
                if notice:
                    self._live_turn_push("notice", {"label": notice.get("label") or "",
                                                    "detail": notice.get("detail") or ""})
            elif kind in ("session.model.selected", "session.agent.selected"):
                # A model/agent switch reads as a notice in the fold.
                pass
            elif kind in ("session.step.failed", "session.execution.failed"):
                error = self._error_text(data.get("error")) or "The run failed"
                self._live_turn_push("error", {"error": error})
                if kind == "session.execution.failed":
                    self._live_turn_finish("error", error=error)
            elif kind == "session.execution.interrupted":
                self._live_turn_finish("stopped")
            elif kind in ("session.idle", "session.execution.succeeded"):
                self._live_turn_finish("complete")
        except Exception:
            pass

    def _queue_delta(self, key: str, delta: str, is_reason: bool) -> None:
        if not delta:
            return
        with self._live_lock:
            if key in self._live_closed:
                return
            buffer = self._live_reason if is_reason else self._live_text
            buffer[key] = buffer.get(key, "") + delta
        self._live_flush.set()

    def _close_part(self, key: str, text: str, is_reason: bool) -> None:
        with self._live_lock:
            self._live_closed.add(key)
            (self._live_reason if is_reason else self._live_text).pop(key, None)
        method = "liveReasonEnd" if is_reason else "liveTextEnd"
        self._live_call(method, {"key": key, "text": text})

    def _live_flusher(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self._live_flush.wait(0.08)
            self._live_flush.clear()
            with self._live_lock:
                text, self._live_text = self._live_text, {}
                reason, self._live_reason = self._live_reason, {}
                compact, self._live_compact = self._live_compact, ""
                closed = set(self._live_closed)
            if compact:
                self._live_call("liveCompaction", {"phase": "delta", "delta": compact})
            for key, delta in text.items():
                if key not in closed:
                    self._live_call("liveTextDelta", {"key": key, "delta": delta})
            for key, delta in reason.items():
                if key not in closed:
                    self._live_call("liveReasonDelta", {"key": key, "delta": delta})

    def _live_call(self, method: str, payload: dict[str, Any]) -> None:
        win = self._window
        if win is None:
            return
        try:
            win.evaluate_js(
                f"window.FreedaBridge && FreedaBridge.{method} && "
                f"FreedaBridge.{method}({json.dumps(payload or {}, default=str)})"
            )
        except Exception:
            pass

    def _client(self) -> Any:
        try:
            import assistant

            return getattr(assistant.Z, "c", None)
        except Exception:
            return None

    def list_sessions(self) -> list[dict[str, Any]]:
        """Sidebar rows: every stored transcript, newest first."""
        try:
            import freeda_sessions as sessions

            rows = sessions.list_sessions()
        except Exception as exc:
            print(f"[workspace] list sessions failed: {exc}", flush=True)
            return []
        active = ""
        client = self._client()
        if client is not None:
            try:
                active = Path(client.active_session_path()).name
            except Exception:
                active = ""
        for row in rows:
            row["active"] = bool(active) and row["name"] == active
        return rows

    def delete_session(self, name: str) -> dict[str, Any]:
        """Delete a saved Freeda transcript without disrupting a live turn."""
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working; try again when the turn finishes."}
        try:
            import freeda_sessions as sessions

            raw_name = str(name or "")
            if Path(raw_name).name != raw_name:
                return {"ok": False, "error": "Invalid session name."}
            path = sessions.session_path(raw_name)
            if not path.is_file():
                return {"ok": False, "error": "That chat session no longer exists."}

            client = self._client()
            if client is not None:
                active_path = str(client.active_session_path() or "")
                if active_path:
                    try:
                        is_active = Path(active_path).resolve() == path.resolve()
                    except OSError:
                        is_active = Path(active_path).absolute() == path.absolute()
                    if is_active and not client.forget_session_file(path):
                        return {
                            "ok": False,
                            "error": "This is Freeda's active chat. Start a new session before deleting it.",
                        }
                client.discard_session_cache(path)

            if not sessions.delete_session(raw_name):
                return {"ok": False, "error": "That chat session no longer exists."}
            return {"ok": True}
        except Exception as exc:
            message = f"Could not delete chat session: {type(exc).__name__}: {exc}"
            print(f"[workspace] {message}", flush=True)
            return {"ok": False, "error": message}

    @staticmethod
    def _restore_failed_chat_activity(data: dict[str, Any]) -> dict[str, Any]:
        """Rebuild missing failed-turn activity from its durable live journal."""
        session = str(data.get("id") or "")
        items = data.get("items")
        if not session or not isinstance(items, list):
            return data
        try:
            import live_turn

            snapshots = live_turn.session_history(None, session)
        except Exception:  # noqa: BLE001 - history remains readable without the journal
            return data
        by_prompt: dict[str, list[dict[str, Any]]] = {}

        def prompt_key(value: Any) -> str:
            text = str(value or "")
            try:
                from freeda_core import inject
                text = inject.request(text)
            except Exception:
                pass
            try:
                import attachments
                text, _files = attachments.split(text)
            except Exception:
                pass
            return " ".join(text.split()).casefold()

        for snapshot in snapshots:
            key = prompt_key(snapshot.get("prompt"))
            if key:
                by_prompt.setdefault(key, []).append(snapshot)
        rebuilt: list[dict[str, Any]] = []
        index = 0
        while index < len(items):
            user = items[index]
            rebuilt.append(user)
            if user.get("kind") != "user":
                index += 1
                continue
            key = prompt_key(user.get("text"))
            matches = by_prompt.get(key) or []
            end = next((pos for pos in range(index + 1, len(items))
                        if items[pos].get("kind") == "user"), len(items))
            if matches:
                snapshot = matches.pop(0)
                status = str(snapshot.get("status") or "active")
                if status in {"error", "stopped"}:
                    for block in snapshot.get("blocks") or []:
                        if not isinstance(block, dict):
                            continue
                        kind = str(block.get("kind") or "")
                        text = str(block.get("text") or "")
                        if kind == "reasoning" and text.strip():
                            rebuilt.append({"kind": "reasoning", "text": text})
                        elif kind == "text" and text.strip():
                            rebuilt.append({"kind": "narration", "text": text, "label": "Narration"})
                        elif kind == "tool":
                            rebuilt.append({"kind": "tool", "id": str(block.get("id") or ""),
                                            "name": str(block.get("name") or "tool"),
                                            "args": block.get("args") or {},
                                            "result": str(block.get("result") or ""),
                                            "error": bool(block.get("error"))})
                        elif kind:
                            rebuilt.append({"kind": "event", "label": str(block.get("name") or kind),
                                            "detail": text})
                    rebuilt.append({"kind": "error", "message": str(snapshot.get("error") or
                                                                      f"The turn was {status}.")})
                    index = end
                    continue
            rebuilt.extend(items[index + 1:end])
            index = end
        data["items"] = rebuilt
        return data

    def open_session(self, name: str, cursor: int = 0) -> dict[str, Any]:
        """Load a transcript for display and continue it on the next turn."""
        with self._lock:
            if self._active:
                return {"ok": False, "error": "Freeda is still working."}
        try:
            import freeda_sessions as sessions
        except Exception as exc:  # pragma: no cover - defensive
            return {"ok": False, "error": str(exc)}
        try:
            data = sessions.open_session(name, cursor=cursor)
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        data = self._restore_failed_chat_activity(data)
        # Remember which chat transcript is now live, so a later mode change can
        # name it in the confirmation card (the chat-session anchor).
        self._chat_title = str(data.get("title") or name or "")
        client = self._client()
        if client is not None:
            try:
                info = client.resume_session(sessions.session_path(name))
                dropped = int(info.get("dropped") or 0) if isinstance(info, dict) else 0
                if dropped:
                    data["warning"] = (
                        f"resumed with the last {info.get('kept')} messages in context "
                        f"({dropped} older messages stay on disk)"
                    )
            except Exception as exc:
                data["warning"] = str(exc)
        measured = _usage_context("freeda", str(data.get("id") or ""))
        if measured:
            if isinstance(data.get("context"), dict) and data["context"].get("tps"):
                measured.setdefault("tps", data["context"]["tps"])
            data["context"] = measured
        self._log(f"session: {data.get('title') or name}")
        return {"ok": True, **data}

    def rename_session(self, name: str, title: str) -> bool:
        try:
            import freeda_sessions as sessions

            return sessions.rename(name, title)
        except Exception as exc:
            print(f"[workspace] rename session failed: {exc}", flush=True)
            return False

    # -- IDE overlay -------------------------------------------------------
    # The IDE page (ide.PAGE) runs in an iframe above the workspace and calls
    # ide_call(); its terminal output and chat stream come back as "ide" events.
    _IDE_METHODS = frozenset({
        "info", "list_files", "read", "write", "run", "new_file", "set_root", "ui_get", "ui_set",
        "chat", "chat_stop", "chat_new", "chat_backends",
        "term_create", "term_write", "term_resize", "term_kill",
        # git panel (gitkit.GitApiMixin): read-only views, stage/commit/switch/fetch, AI helpers
        "git_status", "git_log", "git_branches", "git_worktrees", "git_show", "git_diff",
        "git_stage", "git_unstage", "git_commit", "git_switch", "git_fetch", "git_ai",
    })

    def _ide_api(self) -> Any:
        if self._ide is None:
            import ide

            self._ide = ide.Api(push=lambda kind, payload: self._emit(
                "ide", {"kind": kind, "payload": payload}))
        return self._ide

    def _close_ide(self) -> None:
        ide_api, self._ide = self._ide, None
        if ide_api is not None:
            try:
                ide_api.chat_stop()
                ide_api.close_terminals()
            except Exception:
                pass

    def ide_open(self, path: str, session: str = "") -> dict[str, Any]:
        """Point the IDE at a project folder (and optionally an OpenCode session)."""
        try:
            result = self._ide_api().set_root(str(path or ""), str(session or ""))
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if result.get("ok"):
            self._log(f"IDE: {result.get('path')}")
        return result

    def ide_call(self, name: str, args: Optional[list] = None) -> Any:
        name = str(name or "")
        if name not in self._IDE_METHODS:
            return {"ok": False, "error": f"unknown IDE call: {name}"}
        try:
            return getattr(self._ide_api(), name)(*(args or []))
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def _live_view_session(self) -> str:
        """The journal session this window is showing, or ``""`` for the legacy doc.

        A turn is published under the session the next turn would join
        (:func:`live_turn.session_for`): the resumed chat transcript, else the
        open project conversation, else the code folder's conversation. Reading
        with the same key is what keeps the desktop from adopting a turn running
        in another chat.
        """
        client = self._client()
        if self._chat_session_resumed():
            try:
                path = client.active_session_path() if client is not None else ""
            except Exception:  # noqa: BLE001
                path = ""
            return Path(str(path)).stem if path else ""
        if self._open_conv:
            return str(self._open_conv)
        if str(getattr(self, "_mode", "") or "") == "code":
            try:
                import code_backend

                return str(code_backend.conversation())
            except Exception:  # noqa: BLE001
                return ""
        try:
            path = client.active_session_path() if client is not None else ""
        except Exception:  # noqa: BLE001
            path = ""
        return Path(str(path)).stem if path else ""

    def live_turn_snapshot(self, session: str = "") -> dict[str, Any]:
        """Read the live turn for ``session`` (else the one this window shows).

        With a session this folds that session's journal instead of the legacy
        per-principal document, so a turn in another conversation is neither
        lost nor mistaken for this window's.
        """
        try:
            import live_turn

            session = str(session or "") or self._live_view_session()
            return live_turn.snapshot(None, session or None)
        except Exception as exc:
            return {"status": "idle", "events": [],
                    "error": f"{type(exc).__name__}: {exc}"}

    def turn_recovery_html(self, turn_id: str = "") -> dict[str, Any]:
        """Render the Extra actions block for this session's failed turn.

        The planned actions render at once, with Continue and Retry disabled by
        the component because ``cleanup`` starts as ``unknown``. A status check
        is what later enables them.
        """
        try:
            import turn_recovery

            if not turn_recovery.enabled():
                return {"html": ""}
            import live_turn
            from turn_recovery_component import render_extra_actions

            snapshot = live_turn.snapshot(None, self._live_view_session() or None)
            expected = str(turn_id or "")
            if expected and str(snapshot.get("id") or "") != expected:
                return {"html": ""}
            if snapshot.get("status") != "error" or not snapshot.get("error"):
                return {"html": ""}
            recovery = snapshot.get("recovery")
            if not isinstance(recovery, dict):
                recovery = turn_recovery.classify_failure(
                    snapshot.get("error"), str(snapshot.get("mode") or "chat"))
            recovery = {
                **recovery,
                "actions": turn_recovery.planned_actions(str(recovery.get("category") or "")),
                "turn_id": str(snapshot.get("id") or ""),
            }
            return {"html": render_extra_actions(recovery)}
        except Exception:
            return {"html": ""}

    def _turn_running(self) -> bool:
        """Whether a turn is running in this window right now."""
        with self._lock:
            if getattr(self, "_active", False):
                return True
        try:
            import assistant

            return bool(getattr(assistant.Z, "b", False))
        except Exception:  # noqa: BLE001 - a missing client cannot be busy
            return False

    @staticmethod
    def _continue_prompt(snapshot: Optional[dict[str, Any]] = None) -> str:
        """Build a compact handover for a user-approved continuation.

        The live journal keeps the original request, visible partial response,
        and a structured activity timeline. Use those as handover material, but
        never include hidden reasoning or raw tool arguments/results. A timeout
        can happen after a remote provider accepted the request, so the next
        turn is explicitly asked to inspect current state before repeating any
        side effect.
        """
        snap = snapshot if isinstance(snapshot, dict) else {}
        original = " ".join(str(snap.get("prompt") or "").split())
        if len(original) > 12_000:
            original = original[:8_000] + "\n[Middle of the original request omitted]\n" + original[-4_000:]
        partial = str(snap.get("text") or "").strip()[-6_000:]
        blocks = snap.get("blocks") if isinstance(snap.get("blocks"), list) else []
        activity: list[str] = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            kind = str(block.get("kind") or "")
            if kind == "tool":
                name = " ".join(str(block.get("name") or "tool").split())[:80]
                state = "failed" if block.get("error") else "ran"
                item = f"{name} ({state})"
            elif kind == "event":
                item = " ".join(str(block.get("name") or "event").split())[:80]
            else:
                continue
            if item and item not in activity:
                activity.append(item)
        activity_text = "; ".join(activity[-20:])
        recovery = snap.get("recovery") if isinstance(snap.get("recovery"), dict) else {}
        category = str(recovery.get("category") or "").replace("_", " ")
        timeout_note = (
            "The previous request may have completed remotely even though its "
            "response timed out. Verify the current state before repeating work.\n\n"
            if category == "timeout" else ""
        )
        handover = [
            "Continue the interrupted turn from the saved conversation and current workspace state.",
            timeout_note.rstrip(),
            "First inspect what actually completed. Treat the saved timeline and partial response as clues, "
            "not proof that a side effect succeeded. Do not repeat completed edits, commands, commits, "
            "messages, or other external actions. If an action's outcome is uncertain, check its current "
            "state before doing it again. Then complete the remaining parts of the original request and "
            "report what is done and anything still blocked.",
        ]
        if original:
            handover.extend(["Original user request:", original])
        if activity_text:
            handover.extend(["Recorded activity (tool names/status only):", activity_text])
        if partial:
            handover.extend(["Partial visible response (may be incomplete):", partial])
        return "\n\n".join(part for part in handover if part)

    def turn_recovery_action(self, turn_id: str, action: str) -> dict[str, Any]:
        """Refresh the turn status, or start its approved recovery action.

        ``check_status`` re-reads the journal and returns the re-rendered block,
        with Continue and Retry enabled only when the turn is finished and
        nothing is running here. ``continue``, ``retry`` and ``fresh_session``
        start a new turn only after the same validation, and only once per turn
        id. Every refusal changes nothing.
        """
        action = str(action or "").strip()
        try:
            import live_turn
            import turn_recovery

            if not turn_recovery.enabled():
                return {"ok": False, "message": "Turn recovery is currently off."}
            if action != "check_status" and action not in turn_recovery.STARTERS:
                return {"ok": False, "message": "That action is not available."}
            from turn_recovery_component import render_extra_actions

            session = self._live_view_session() or ""
            stopped, snapshot = live_turn.work_stopped(None, session or None)
        except Exception:  # noqa: BLE001 - a guidance renderer never raises
            return {"ok": False, "message": "Could not read this turn's status."}
        turn_id = str(turn_id or "")
        if str(snapshot.get("id") or "") != turn_id:
            return {"ok": False, "message": "This turn is no longer the current saved turn."}
        recovery = snapshot.get("recovery")
        if not isinstance(recovery, dict):
            recovery = turn_recovery.classify_failure(
                snapshot.get("error"), str(snapshot.get("mode") or "chat"))
        recovery = {**recovery, "turn_id": turn_id}
        active = str(snapshot.get("status") or "") == "active"
        if action == "check_status":
            busy = self._turn_running()
            updated = turn_recovery.after_status(
                recovery, stopped=stopped, active=active or busy)
            message = ("Freeda is still finishing the previous turn."
                       if (active or busy)
                       else "No work is running. Continue or retry when you are ready.")
            return {"ok": True, "cleanup": updated.get("cleanup"),
                    "html": render_extra_actions(updated), "message": message}

        # Everything below starts a new turn, so re-validate the whole gate.
        if active or self._turn_running():
            return {"ok": False,
                    "message": "Freeda is still finishing the previous turn, so nothing was started."}
        if str(snapshot.get("status") or "") != "error":
            return {"ok": False, "message": "This turn is no longer in a failed state."}
        if turn_id in self._recovered:
            return {"ok": False, "message": "This turn was already recovered."}
        if session and session != (self._live_view_session() or ""):
            return {"ok": False, "message": "Open the conversation this turn belongs to first."}
        mode = str(snapshot.get("mode") or "chat").lower()
        if mode not in self._TOGGLES:
            mode = "chat"
        if action == "fresh_session":
            text = self._continue_prompt(snapshot)
            with self._lock:
                if self._active:
                    return {"ok": False,
                            "message": "Freeda is still working, so nothing was started."}
                if turn_id in self._recovered:
                    return {"ok": False, "message": "This turn was already recovered."}
                self._recovered.add(turn_id)
            self.new_session()
            self.ask(text, mode)
            return {"ok": True, "started": True, "mode": mode,
                    "message": "Continuing with a handover in a fresh session."}
        if action == "retry":
            text = str(snapshot.get("prompt") or "").strip()
            if not text:
                return {"ok": False,
                        "message": "The original request was not saved, so there is nothing to retry."}
        else:
            text = self._continue_prompt(snapshot)
        with self._lock:
            if self._active:
                return {"ok": False,
                        "message": "Freeda is still working, so nothing was started."}
            if turn_id in self._recovered:
                return {"ok": False, "message": "This turn was already recovered."}
            self._recovered.add(turn_id)
        self.ask(text, mode)
        return {"ok": True, "started": True, "mode": mode,
                "message": "Continuing this conversation."}

    def live_turn_since(self, session: str = "", seq: int = 0) -> dict[str, Any]:
        """Journal records newer than ``seq`` for a reconnecting client."""
        try:
            import live_turn

            session = str(session or "") or self._live_view_session()
            records = live_turn.since(None, session or None, seq)
            return {"records": records}
        except Exception as exc:
            return {"records": [], "error": f"{type(exc).__name__}: {exc}"}

    def live_turn_claim(self, turn_id: str) -> dict[str, Any]:
        """JS -> Python: this window takes over the turn's approval cards."""
        try:
            import live_turn

            claimed = live_turn.claim(str(turn_id or ""), "workspace",
                                      None, self._live_view_session() or None)
            return {"claimed": bool(claimed),
                    "turn": claimed or live_turn.snapshot(
                        None, self._live_view_session() or None)}
        except Exception as exc:
            return {"claimed": False, "turn": {"status": "idle", "events": []},
                    "error": f"{type(exc).__name__}: {exc}"}

    # -- Python -> JS ------------------------------------------------------
    def _js(self, code: str) -> bool:
        win = self._window
        if win is None:
            return False
        try:
            win.evaluate_js(code)
            return True
        except Exception:
            return False

    def _emit(self, kind: str, payload: Optional[dict[str, Any]] = None) -> bool:
        data = dict(payload or {})
        with self._emit_lock:
            self._emit_seq += 1
            data.setdefault("seq", self._emit_seq)
        data.setdefault("at", time.time())
        with self._lock:
            journal_turn = self._chat_journal_turn_id
        if journal_turn and kind not in {"prompt_details", "status"}:
            try:
                import live_turn

                live_turn.event(journal_turn, kind, data)
            except Exception:
                pass
        return self._js(
            "window.FreedaBridge && FreedaBridge.onEvent("
            f"{json.dumps(kind)}, {json.dumps(data, default=str)})"
        )

    # -- approvals ---------------------------------------------------------
    def _on_approval_request(self, payload: dict[str, Any]) -> bool:
        """Presenter for ``approvals``: raise the window, then render the card.

        Return True only if the card reached the page, so the broker falls back
        to the terminal (or a denial) instead of waiting on an unseen request.
        """
        if self._relay_approval(payload):
            return True
        if self._presenter is not None:
            try:
                self._presenter()
            except Exception:
                pass
        return self._emit("approval_request", payload)

    def _relay_approval(self, payload: dict[str, Any]) -> bool:
        """Hand a card to the phone when the turn was handed over to it."""
        try:
            import approvals
            import approval_relay

            if approval_relay.owner() != approval_relay.SURFACE_PHONE:
                return False
            if approval_relay.delegate(payload, approval_relay.SURFACE_PHONE,
                                       approvals.DEFAULT_TIMEOUT):
                self._log("approval sent to the phone")
                return True
        except Exception as exc:  # noqa: BLE001 - fall back to the local card
            print(f"[workspace] approval relay failed: {exc}", flush=True)
        return False

    def _watch_relayed_approvals(self) -> None:
        """Show cards another process handed to this window (a phone turn)."""
        seen: set[str] = set()
        while True:
            try:
                import approval_relay
                cards = approval_relay.pending_for(approval_relay.SURFACE_DESKTOP)
            except Exception:
                cards = []
            waiting: set[str] = set()
            for card in cards:
                request_id = str(card.get("id") or "")
                if not request_id:
                    continue
                waiting.add(request_id)
                if request_id in seen:
                    continue
                if self._emit("approval_request", card):
                    seen.add(request_id)
            seen &= waiting
            time.sleep(1.0)

    def _on_approval_closed(self, request_id: str, reason: str) -> None:
        """A request was withdrawn (e.g. its OpenCode turn stopped): drop the card."""
        try:
            import approval_relay
            approval_relay.withdraw(request_id)
        except Exception:
            pass
        self._emit("approval_closed", {"id": request_id, "reason": reason})

    def resolve_approval(self, request_id: str, approved: bool,
                         option: str = "",
                         answers: Optional[dict[str, Any]] = None) -> bool:
        """JS -> Python: the user answered an approval card."""
        payload = answers if isinstance(answers, dict) else {}
        try:
            import approvals

            ok = approvals.resolve(str(request_id or ""), bool(approved),
                                   option=str(option or ""), answers=payload)
            if not ok:
                # A card handed over by the phone: answer it in the relay.
                import approval_relay
                ok = approval_relay.answer(str(request_id or ""), bool(approved),
                                           str(option or ""), "", "workspace",
                                           answers=payload)
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] resolve approval failed: {exc}", flush=True)
            return False
        self._log(("approved " if approved else "denied ") + str(request_id or ""))
        return ok

    def _log(self, msg: str) -> None:
        self._js(f"window.FreedaBridge && log({json.dumps(str(msg))})")

    def _begin_chat_journal(self, prompt: str) -> str:
        """Start durable progress capture for ordinary desktop chat turns."""
        mode = self._current_mode()
        # OpenCode/code turns publish their own session-scoped journal from the
        # native event stream; do not record that same activity a second time.
        if mode == "code":
            return ""
        session = ""
        try:
            import assistant
            import freeda_sessions as sessions

            client = getattr(assistant.Z, "c", None)
            path = client.active_session_path() if client is not None else ""
            if path:
                session = str(sessions.describe(Path(path)).get("id") or "")
        except Exception as exc:  # noqa: BLE001 - journaling stays best effort
            print(f"[workspace] chat journal session unavailable: {exc}", flush=True)
        try:
            import live_turn

            turn_id = live_turn.begin(prompt, "desktop", mode, session=session)
        except Exception:
            turn_id = None
        turn_id = str(turn_id or "")
        with self._lock:
            self._chat_journal_turn_id = turn_id
        return turn_id

    def _finish_chat_journal(self, status: str, reply: str = "", error: str = "",
                             note: str = "") -> None:
        with self._lock:
            turn_id = self._chat_journal_turn_id
            self._chat_journal_turn_id = ""
        if not turn_id:
            return
        try:
            import live_turn

            live_turn.finish(turn_id, status, reply=reply, error=error, note=note)
        except Exception:
            pass

    # -- client event sink -------------------------------------------------
    def _on_client_event(self, kind: str, payload: Optional[dict[str, Any]]) -> None:
        p = payload or {}
        # Mode changes must reach the UI even outside a workspace turn, so this
        # is handled before the active-turn guard below.
        if kind == "mode":
            mode = str(p.get("mode") or "")
            if mode:
                self._emit("mode", {"mode": mode})
            return
        with self._lock:
            if not self._active or self._stop:
                return

        if kind == "route":
            self._emit("route", {"label": p.get("label", "")})
        elif kind == "brain_switch":
            brain = str(p.get("brain", ""))
            label = p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}"
            self._emit("brain_switch", {
                "brain": brain, "label": label,
                "provider": p.get("provider", ""), "model": p.get("model", ""),
            })
            self._log(f"brain switch: {brain} -> {label}")
        elif kind == "brain_model":
            # The model this turn is running on, so the Model widget tracks the
            # chain instead of a static default. Code mode reports its own.
            self._emit("brain_model", {
                "brain": str(p.get("brain", "")),
                "label": p.get("label") or f"{p.get('provider', '')}/{p.get('model', '')}",
                "provider": p.get("provider", ""), "model": p.get("model", ""),
                "srv": str(p.get("srv", "")),
            })
        elif kind == "reasoning":
            text = str(p.get("text", ""))
            if text:
                self._emit("reasoning", {"text": text})
            # Deltas arrive per token; throttle so the activity log stays readable.
            now = time.monotonic()
            if now - self._last_reason >= 0.6:
                self._last_reason = now
                self._log("thinking: " + str(p.get("text", ""))[:80])
        elif kind == "tool_start":
            name = str(p.get("name", "tool"))
            call = str(p.get("call_id") or "")
            with self._lock:
                self._tool_seq += 1
                tid = f"t{self._tool_seq}"
                entry = (tid, time.monotonic())
                if call:
                    self._tool_calls[call] = entry
                else:
                    self._tool_ids.setdefault(name, []).append(entry)
            frame: dict[str, Any] = {"id": tid, "name": name,
                                     "args": p.get("args") or {}}
            for key in ("parent_call_id", "agent", "child_session"):
                if p.get(key):
                    frame[key] = p[key]
            self._emit("tool_start", frame)
        elif kind == "tool_end":
            name = str(p.get("name", "tool"))
            call = str(p.get("call_id") or "")
            with self._lock:
                stack = self._tool_ids.get(name) or []
                if call and call in self._tool_calls:
                    tid, started = self._tool_calls.pop(call)
                else:
                    tid, started = (
                        stack.pop(0) if stack else (f"t{self._tool_seq}", time.monotonic())
                    )
            ms = int((time.monotonic() - started) * 1000)
            frame = {"id": tid, "name": name,
                     "result": p.get("result") or "",
                     "error": bool(p.get("error")),
                     "ms": ms}
            for key in ("parent_call_id", "agent", "child_session"):
                if p.get(key):
                    frame[key] = p[key]
            self._emit("tool_end", frame)
        elif kind == "text":
            text = str(p.get("text", ""))
            if text:
                with self._lock:
                    self._streamed += text
                self._emit("text", {"text": text})
        elif kind == "error":
            self._emit("error", {"error": str(p.get("error", "unknown"))})
        elif kind == "notice":
            # Non-fatal status (retries, compaction, approvals, folder lock).
            note = {k: str(p.get(k) or "") for k in ("tone", "icon", "label", "detail")}
            self._emit("notice", note)
            self._log(note["label"] + (f": {note['detail'][:100]}" if note["detail"] else ""))
        elif kind in {"delegation_start", "delegation_end", "delegation_wait"}:
            # Keep this lifecycle in the canonical live-turn journal so every
            # bridge reader sees the same delegated-work progress.
            self._emit(kind, dict(p))
        elif kind == "model":
            self._emit("model", {k: str(p.get(k) or "") for k in ("backend", "id", "name")})
        elif kind == "opencode_session":
            session_id = str(p.get("session_id") or "")
            conv = str(p.get("conversation") or "")
            cwd = str(p.get("cwd") or "")
            if session_id and conv:
                import code_backend
                code_backend.register_session(conv, "opencode", session_id, cwd)
                self.watch_code_compactions(session_id, conv)

    # -- code backend ------------------------------------------------------
    def get_code_backend(self) -> dict[str, Any]:
        """Backend, folder and Copilot status for the composer's backend chip."""
        import code_backend
        import codex_agent
        import copilot_agent

        s = code_backend.settings()
        return {"backend": s["backend"], "folder": code_backend.folder(),
                "workdir": code_backend.workdir(), "copilot_model": s.get("copilot_model") or "",
                "codex_model": s.get("codex_model") or "",
                "copilot": copilot_agent.agent().status(),
                "codex": codex_agent.agent().status(),
                "busy": code_backend.holder(code_backend.workdir())}

    def set_code_backend(self, backend: str) -> dict[str, Any]:
        import code_backend
        import codex_agent
        import copilot_agent

        name = code_backend.set_backend(backend)
        if name == "copilot" and copilot_agent.available():
            copilot_agent.agent().start()
        elif name == "codex" and codex_agent.available():
            codex_agent.agent().start()
        self._log(f"code backend -> {_OpenCodeProjectService._BACKEND_NAMES.get(name, name)}")
        return self.get_code_backend()

    def set_code_folder(self, path: str) -> dict[str, Any]:
        import code_backend

        try:
            folder = code_backend.set_folder(path)
        except ValueError as exc:
            self._log(f"code folder: {exc}")
            return {**self.get_code_backend(), "error": str(exc)}
        if folder:
            self._log(f"code folder -> {folder}")
        return self.get_code_backend()

    def set_copilot_model(self, model: str) -> dict[str, Any]:
        import code_backend

        code_backend.update(copilot_model=str(model or ""))
        self._log(f"copilot model -> {model or 'auto'}")
        return self.get_code_backend()

    def set_codex_model(self, model: str) -> dict[str, Any]:
        import code_backend

        code_backend.update(codex_model=str(model or ""))
        self._log(f"codex model -> {model or 'default'}")
        return self.get_code_backend()

    def codex_models(self) -> dict[str, Any]:
        import codex_agent

        if not codex_agent.available():
            return {"models": [], "error": "Codex CLI not found (npm i -g @openai/codex)"}
        cx = codex_agent.agent()
        models = cx.models(wait=25.0)
        return {"models": models, "error": "" if models else (cx.status().get("error") or "Codex did not list models")}

    def copilot_models(self) -> dict[str, Any]:
        import copilot_agent

        if not copilot_agent.available():
            return {"models": [], "error": "github-copilot-sdk is not installed"}
        cp = copilot_agent.agent()
        models = cp.models(wait=25.0)
        status = cp.status()
        return {"models": models, "login": status.get("login", ""),
                "error": "" if models else (status.get("error") or "Copilot did not list models")}

    # -- modes -------------------------------------------------------------
    @property
    def _MODE_LABELS(self) -> dict[str, str]:
        """Mode display names, from the shared config (freeda.modes.json)."""
        try:
            import context as _ctx

            return dict(_ctx.MODE_LABELS)
        except Exception:  # noqa: BLE001 - a broken config must not block a switch
            return {"chat": "Chat Mode", "plan": "Brain Mode",
                    "work": "Work Mode", "code": "Code Mode"}

    def modes_info(self) -> dict[str, Any]:
        """The selectable modes and models, from the one shared config.

        The set is what this window can switch to (``_TOGGLES``); the labels,
        tiers and model names come from ``context`` (``freeda.modes.json``), so
        the mode dropdown and the phone read one source.
        """
        try:
            import context as ctx

            ctx.reload_tool_config()
            return {
                "default": ctx.DEFAULT_MODE,
                "modes": [{"id": m, "label": ctx.label_for_mode(m),
                           "tier": ctx.MODE_TIERS.get(m, "")} for m in self._TOGGLES],
                "models": list(ctx.MODELS),
            }
        except Exception as exc:  # noqa: BLE001 - never break the header
            return {"modes": [], "models": [], "error": f"{type(exc).__name__}: {exc}"}

    def _set_mode(self, mode: str) -> None:
        mode = str(mode or "").strip().lower()
        if mode in self._TOGGLES:
            self._mode = mode
        b, w, c = self._TOGGLES.get(mode, (0, 1, 0))
        try:
            import assistant

            assistant.set_modes(b, w, c)
        except Exception as exc:
            print(f"[workspace] set_modes failed: {exc}", flush=True)

    def _current_mode(self) -> str:
        """The mode in effect for this window: last applied, else the assistant's."""
        if self._mode:
            return self._mode
        try:
            import assistant

            m = assistant.get_modes()
        except Exception:
            return "chat"
        return ("code" if m.get("code") else "work" if m.get("work")
                else "plan" if m.get("brain") else "chat")

    def _conversation_title(self, conv: str) -> str:
        """The project session's title, for the mode-change card."""
        try:
            import code_backend

            rows = code_backend.read_turns(conv)
        except Exception:  # noqa: BLE001 - the card still renders without it
            return ""
        stored = str(code_backend.record(conv).get("title") or "").strip()
        if stored:
            return stored
        first = next((str(r.get("content") or "") for r in rows
                      if r.get("role") == "user"), "")
        return " ".join(first.split())[:80]

    def _chat_session_resumed(self) -> bool:
        """Whether the next turn continues a resumed PyClaw chat session.

        Mirrors ``_resolve_code_conversation``, which lands a turn in the
        resumed transcript whenever one is pinned. Falls back to the client's
        ``_resumed`` when no accessor is available.
        """
        client = self._client()
        if client is None:
            return False
        fn = getattr(client, "has_resumed_session", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:  # noqa: BLE001 - treat an error as not resumed
                return False
        return getattr(client, "_resumed", None) is not None

    def _open_session(self) -> tuple[str, str]:
        """Which session a turn would be recorded in now: ``(kind, where)``.

        A resumed chat session wins over the project conversation, mirroring
        ``_resolve_code_conversation`` (the next turn continues the resumed
        transcript wherever the pointer sits). Otherwise the open project
        conversation is the anchor. ``("", "")`` means neither is live, so a
        plain switch is not carded.
        """
        if self._chat_session_resumed():
            return "chat", self._chat_title
        if self._open_conv:
            return "project", self._conversation_title(self._open_conv)
        return "", ""

    def _confirm_mode_change(self, mode: str, previous: str, kind: str,
                             where: str) -> bool:
        """Ask the owner before a switch that would touch a live session.

        Returns True only when they approve. With no connected card sink (a
        headless run, or a window mid-load) the switch is allowed to proceed, so
        a missing UI can never wedge the mode change.
        """
        try:
            import approvals

            if not approvals.has_sink():
                return True
        except Exception:  # noqa: BLE001 - no broker, no confirmation
            return True
        label = self._MODE_LABELS
        if kind == "chat":
            heading = "Changing mode with a chat session resumed"
            meta_label = "Resumed chat"
            if where:
                context = (f'and the chat session "{where}" is still resumed. A turn '
                           "you send after the switch continues that transcript.")
            else:
                context = ("and a chat session is still resumed. A turn you send after "
                           "the switch continues that transcript.")
        else:
            heading = "Changing mode with a project session open"
            meta_label = "Open session"
            if where:
                context = (f'and the project session "{where}" is still open. A turn you '
                           "send after the switch is recorded in that session's conversation.")
            else:
                context = ("and a project session is still open. A turn you send after "
                           "the switch is recorded in that session's conversation.")
        try:
            decision = approvals.request_approval(
                title=heading,
                message=(
                    f"This window is switching from {label.get(previous, previous)} to "
                    f"{label.get(mode, mode)}, {context}"),
                meta=[{"label": "Mode",
                       "value": f"{label.get(previous, previous)} -> {label.get(mode, mode)}"},
                      {"label": meta_label, "value": where or self._open_conv}],
                question=f"Switch to {label.get(mode, mode)}?",
                approve_label=f"Switch to {label.get(mode, mode)}",
                deny_label=f"Stay in {label.get(previous, previous)}",
                kind="mode_change",
            )
        except Exception as exc:  # noqa: BLE001 - never block a mode change
            print(f"[workspace] mode-change approval failed: {exc}", flush=True)
            return True
        return bool(decision)

    # -- JS -> Python ------------------------------------------------------
    def ask(self, text: str, mode: str, files: Optional[list] = None) -> None:
        """Run one Freeda turn in the background; events stream over the bridge."""
        text = (text or "").strip()
        files = [f for f in (files or []) if isinstance(f, dict) and f.get("path")]
        if files:
            import attachments

            # Code agents open the files themselves; the other modes also get
            # small text files and PDF/Office text inlined (images are sent as
            # image parts by local_qwen_client).
            text = (text or "See the attached files.") + attachments.format_block(
                files, inline_text=(mode != "code"))
            self._log(f"attached {len(files)} file{'s' if len(files) != 1 else ''}")
        if not text:
            return
        self._set_mode(mode)
        with self._lock:
            self._active = True
            self._stop = False
            self._streamed = ""
            self._tool_ids = {}
            self._tool_calls = {}
        threading.Thread(target=self._run, args=(text,), daemon=True).start()

    def _run(self, text: str) -> None:
        started = time.monotonic()
        self._begin_chat_journal(text)
        reply, error, usage, context = "", None, {}, None
        result: dict[str, Any] = {}
        response_at = 0.0
        try:
            import assistant

            prompt_observer = getattr(self, "_prompt_observer", None)
            if callable(prompt_observer):
                result = assistant.ask(text, source="workspace",
                                       prompt_observer=prompt_observer) or {}
            else:
                result = assistant.ask(text, source="workspace") or {}
            response_at = time.time()
            reply = result.get("reply") or ""
            error = result.get("error")
            usage = result.get("usage") or {}
            context = result.get("_context")
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"

        with self._lock:
            stopped = self._stop
            streamed = self._streamed
            self._active = False
        if stopped:
            self._finish_chat_journal("stopped", note="The turn was stopped.")
            return

        if error:
            self._finish_chat_journal("error", error=str(error))
            self._emit("error", {"error": str(error)})
        elif reply:
            tail = reply[len(streamed):] if reply.startswith(streamed) else ""
            if tail:
                self._emit("text", {"text": tail})

            # TTS keeps assistant.busy set after the text is ready. Wait for it
            # so a quick follow-up doesn't bounce off "Freeda is still working."
            import assistant

            deadline = time.monotonic() + min(30.0, max(8.0, len(reply) * 0.06))
            while time.monotonic() < deadline:
                with self._lock:
                    should_stop = self._stop
                if should_stop:
                    self._finish_chat_journal("stopped", note="The turn was stopped.")
                    return
                if not getattr(assistant.Z, "b", False):
                    break
                time.sleep(0.1)

        client = self._client()
        sid = str(getattr(client, "last_usage_session", "") or "") if client else ""
        source = str(getattr(client, "last_usage_source", "") or "freeda") if client else "freeda"
        measured = _usage_context(source, sid)
        if measured:
            if isinstance(context, dict):
                measured = {**context, "session": measured.get("session")}
            context = measured
        if sid:
            self._js("window.FreedaBridge && FreedaBridge.setUsageSession && "
                     f"FreedaBridge.setUsageSession({json.dumps({'source': source, 'id': sid})})")
        if context:
            self._js("window.FreedaBridge && FreedaBridge.setContext("
                     f"{json.dumps(context)})")
        else:
            total = usage.get("total_tokens") if isinstance(usage, dict) else None
            if total:
                self._js(f"window.FreedaBridge && FreedaBridge.setContext({int(total)})")

        # Throughput: prefer the real number the client measured; fall back to
        # a rough reply-length estimate only when the client had none.
        tps = None
        if isinstance(context, dict):
            tps = context.get("tps")
        if not tps:
            elapsed = time.monotonic() - started
            if reply and elapsed >= 0.25:
                tps = round((len(reply) / 4) / elapsed, 1)
        if tps:
            self._js(f"window.FreedaBridge && FreedaBridge.setTps({float(tps):.1f})")
        else:
            self._js("window.FreedaBridge && FreedaBridge.setTps(null)")
        if reply:
            self._emit("turn_metrics", {
                "model": str(result.get("model") or ""),
                "tps": float(tps or 0.0),
                "response_at": response_at or time.time(),
            })
        self._finish_chat_journal("error" if error else "complete", reply=reply,
                                  error=str(error or ""))
        self._js("window.FreedaBridge && FreedaBridge.usageChanged && FreedaBridge.usageChanged()")
        self._emit("done", {})

    def set_mode(self, mode: str) -> dict[str, Any]:
        """JS -> Python: switch this window's mode, confirming with the owner.

        A plain switch applies at once. When a session a turn would land in is
        live -- a resumed chat transcript, or the project conversation code mode
        is pointed at -- the switch is confirmed through the approvals card
        first, so the owner catches a move that would otherwise record a turn in
        that session from another mode. Returns ``{"ok": bool, "mode": <mode now
        in effect>}``; a denied or timed-out card leaves the previous mode.
        """
        mode = str(mode or "").strip().lower()
        previous = self._current_mode()
        if mode not in self._TOGGLES:
            return {"ok": False, "mode": previous}
        if mode == previous:
            return {"ok": True, "mode": mode}
        kind, where = self._open_session()
        if kind and not self._confirm_mode_change(mode, previous, kind, where):
            self._set_mode(previous)
            self._emit("mode", {"mode": previous})
            self._log(f"mode change to {mode} cancelled")
            return {"ok": False, "mode": previous}
        self._set_mode(mode)
        self._log(f"mode -> {mode}")
        return {"ok": True, "mode": mode}

    def new_session(self) -> None:
        self._open_conv = ""
        self._chat_title = ""
        rotated = []
        try:
            import assistant

            client = getattr(assistant.Z, "c", None)
            if client is not None:
                rotated = client.reset_session()
        except Exception as exc:
            print(f"[workspace] new session failed: {exc}", flush=True)
        self._js("window.FreedaBridge && FreedaBridge.newSession && "
                 "FreedaBridge.newSession()")
        self._log("new session" + (f" · {len(rotated)} archived" if rotated else ""))

    def stop(self) -> None:
        with self._lock:
            self._stop = True
        aborted = False
        try:
            import assistant

            aborted = bool(assistant.stop())
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[workspace] stop failed: {exc}", flush=True)
        if not aborted:
            # The turn is owned by another process (the phone bridge). Drop a
            # stop marker the owner notices at its next stream event.
            try:
                import live_turn

                snap = live_turn.snapshot()
                turn_id = str(snap.get("id") or "")
                if turn_id and str(snap.get("status")) == "active":
                    aborted = live_turn.request_stop(turn_id)
            except Exception as exc:  # pragma: no cover - defensive
                print(f"[workspace] cross-surface stop failed: {exc}", flush=True)
        self._log("stop requested" + (" · turn aborted" if aborted else ""))

    def toggle_voice(self, on: bool) -> None:
        os.environ["FREEDA_TTS"] = "1" if on else "0"
        self._log(f"voice {'on' if on else 'off'}")


def _usage_context(source: str, session: str) -> Optional[dict[str, Any]]:
    """Measured gauge + totals for a session, or None when nothing is recorded."""
    if not session:
        return None
    try:
        import usage_metrics

        return usage_metrics.session_context(source, session)
    except Exception as exc:
        print(f"[workspace] usage context: {exc}", flush=True)
        return None


def _start_copilot() -> None:
    """Start Copilot's runtime early when it is the selected code backend."""
    try:
        import atexit

        import code_backend
        import codex_agent
        import copilot_agent

        atexit.register(copilot_agent.shutdown)
        atexit.register(codex_agent.shutdown)
        if code_backend.backend() == "copilot" and copilot_agent.available():
            copilot_agent.agent().start()
        elif code_backend.backend() == "codex" and codex_agent.available():
            codex_agent.agent().start()
    except Exception as exc:
        print(f"[workspace] copilot start: {exc}", flush=True)


def _stop_copilot() -> None:
    try:
        import codex_agent
        import copilot_agent

        threading.Thread(target=copilot_agent.shutdown, daemon=True).start()
        threading.Thread(target=codex_agent.shutdown, daemon=True).start()
    except Exception:
        pass


def _warm_usage() -> None:
    try:
        import usage_metrics

        usage_metrics.turns()
    except Exception:
        pass


def attach(win: webview.Window, api: Optional[WorkspaceApi] = None) -> WorkspaceApi:
    """Register the bridge against a window created by ``freeda.py``."""
    api = api or WorkspaceApi()
    api.attach(win)
    return api


# ---------------------------------------------------------------------------
# Standalone Launcher
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    # Dock identity first: adopt() may re-exec into "Freeda Workspace.app", and
    # the rename must land before anything touches AppKit.
    IDENTITY.adopt(sys.argv[1:])
    IDENTITY.prepare()

    print("Starting Freeda Workspace...", flush=True)

    import assistant
    from local_qwen_client import LocalLMClient

    try:
        _client = LocalLMClient()
    except Exception as exc:  # noqa: BLE001 - report, then let the bridge surface it
        print(f"[workspace] model client failed to start: {exc}", flush=True)
        _client = None

    # The orb window is optional here; assistant tolerates orb_window() -> None.
    assistant.configure(client=_client, orb_window=lambda: None)

    api = WorkspaceApi()
    geo = {"width": 1280, "height": 850}
    geo.update(inplace_restart.saved_geometry("workspace"))
    window = webview.create_window(
        "Freeda Workspace",
        html=PAGE,
        js_api=api,
        min_size=(900, 600),
        frameless=True,
        easy_drag=False,
        on_top=False,
        transparent=True,
        **geo,
    )
    api.attach(window)
    window.events.loaded += api.sync_state
    # An in-place restart (SIGHUP from `freeda restart workspace`) re-execs this
    # script and reopens the window where it was (see ``inplace_restart``).
    inplace_restart.track(lambda: (window.x, window.y, window.width, window.height))
    inplace_restart.install("workspace",
                            before_restart=api.finish_live_turns_for_restart)
    webview.start(IDENTITY.on_gui_ready, debug=False)
