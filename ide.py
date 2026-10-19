
from __future__ import annotations

import sys

import webview

PAGE = r'''
<!DOCTYPE html>
<html lang="en" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CodeForge.io - freeda.py</title>
    <!-- Tailwind CSS CDN -->
    <script src="https://cdn.tailwindcss.com"></script>
    <!-- Lucide Icons -->
    <script src="https://unpkg.com/lucide@latest"></script>
    <!-- Prism.js for syntax highlighting -->
    <link href="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/themes/prism-tomorrow.min.css" rel="stylesheet" />
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/prism.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-python.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-yaml.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/prism/1.29.0/components/prism-markdown.min.js"></script>
    
    <script>
        tailwind.config = {
            darkMode: 'class',
            theme: {
                extend: {
                    colors: {
                        glass: {
                            bg: 'rgba(7, 10, 20, 0.75)',
                            panel: 'rgba(13, 20, 38, 0.65)',
                            border: 'rgba(56, 189, 248, 0.18)',
                            hover: 'rgba(30, 41, 59, 0.7)',
                            active: 'rgba(15, 23, 42, 0.95)',
                        },
                        neon: {
                            cyan: '#00f3ff',
                            blue: '#3b82f6',
                            purple: '#a855f7',
                            green: '#10b981',
                        }
                    },
                    boxShadow: {
                        'neon-cyan': '0 0 15px rgba(0, 243, 255, 0.2)',
                        'neon-green': '0 0 15px rgba(16, 185, 129, 0.25)',
                        'neon-purple': '0 0 15px rgba(168, 85, 247, 0.2)',
                        'glass': '0 8px 32px 0 rgba(0, 0, 0, 0.4)',
                    },
                    fontFamily: {
                        mono: ['Fira Code', 'JetBrains Mono', 'Consolas', 'monospace']
                    }
                }
            }
        }
    </script>
    <style>
        ::-webkit-scrollbar {
            width: 6px;
            height: 6px;
        }
        ::-webkit-scrollbar-track {
            background: rgba(7, 10, 20, 0.6);
        }
        ::-webkit-scrollbar-thumb {
            background: rgba(56, 189, 248, 0.25);
            border-radius: 9999px;
        }
        ::-webkit-scrollbar-thumb:hover {
            background: rgba(0, 243, 255, 0.5);
        }
        
        body {
            background: radial-gradient(circle at 50% 10%, #111836 0%, #070a14 70%, #020408 100%);
            background-attachment: fixed;
            min-height: 100vh;
            color: #e2e8f0;
            font-family: 'Inter', system-ui, -apple-system, sans-serif;
            overflow: hidden;
        }

        .glass-panel {
            background: rgba(10, 16, 32, 0.7);
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            border: 1px solid rgba(56, 189, 248, 0.15);
        }

        /* Editor Overlap Syncing */
        .editor-container {
            position: relative;
            font-family: 'Fira Code', 'JetBrains Mono', Consolas, monospace;
            font-size: 13px;
            line-height: 1.6;
        }
        
        .code-textarea, .code-highlight {
            white-space: pre;
            tab-size: 4;
            margin: 0;
            padding: 12px 16px;
            border: 0;
            width: 100%;
            height: 100%;
            font-family: inherit;
            font-size: inherit;
            line-height: inherit;
            overflow: auto;
            background: transparent !important;
        }

        .code-textarea {
            position: absolute;
            top: 0;
            left: 0;
            z-index: 2;
            color: transparent;
            caret-color: #00f3ff;
            resize: none;
            outline: none;
        }

        .code-highlight {
            position: absolute;
            top: 0;
            left: 0;
            z-index: 1;
            pointer-events: none;
        }

        code[class*="language-"] {
            font-family: inherit;
            font-size: inherit;
            text-shadow: none !important;
        }

        pre[class*="language-"] {
            margin: 0 !important;
            padding: 0 !important;
            background: transparent !important;
        }
    </style>
</head>
<body class="h-screen w-screen flex flex-col p-2 sm:p-4 gap-3 select-none">

    <!-- Ambient Grid Effect -->
    <div class="fixed inset-0 pointer-events-none opacity-15 bg-[linear-gradient(to_right,#1f293d_1px,transparent_1px),linear-gradient(to_bottom,#1f293d_1px,transparent_1px)] bg-[size:4rem_4rem] [mask-image:radial-gradient(ellipse_60%_50%_at_50%_50%,#000_70%,transparent_100%)]"></div>

    <!-- MAIN WINDOW CONTAINER -->
    <div class="glass-panel rounded-2xl flex-1 flex flex-col overflow-hidden border border-cyan-500/20 shadow-glass relative z-10">
        
        <!-- HEADER / TOP NAVIGATION TOOLBAR -->
        <header class="h-12 bg-slate-950/80 border-b border-cyan-500/15 flex items-center justify-between px-4 flex-shrink-0">
            <!-- Left: Mac Window Controls & App Title -->
            <div class="flex items-center gap-4">
                <div class="flex items-center gap-2">
                    <button onclick="showToast('Close window disabled in preview')" class="w-3 h-3 rounded-full bg-red-500/80 hover:bg-red-400 transition-colors cursor-pointer" title="Close"></button>
                    <button onclick="showToast('Window minimized')" class="w-3 h-3 rounded-full bg-yellow-500/80 hover:bg-yellow-400 transition-colors cursor-pointer" title="Minimize"></button>
                    <button onclick="toggleFullscreen()" class="w-3 h-3 rounded-full bg-green-500/80 hover:bg-green-400 transition-colors cursor-pointer" title="Fullscreen"></button>
                </div>

                <div class="h-4 w-[1px] bg-slate-800"></div>

                <!-- Window Title & Python Badge -->
                <div class="flex items-center gap-2">
                    <span class="text-xs font-semibold text-slate-200 tracking-wide">CodeForge.io</span>
                    <span class="text-slate-500 text-xs">-</span>
                    <span id="activeFileTitle" class="text-xs text-cyan-300 font-mono">freeda.py</span>
                </div>
            </div>

            <!-- Center: Active File Tab Bar -->
            <div class="hidden md:flex items-center gap-1 bg-slate-900/60 p-1 rounded-xl border border-slate-800/80" id="tabsBar">
                <button onclick="switchTab('freeda.py')" id="tab-freeda.py" class="px-3 py-1 rounded-lg text-xs font-mono flex items-center gap-2 bg-slate-800 text-cyan-300 border border-cyan-500/30 transition-all">
                    <i data-lucide="file-code" class="w-3.5 h-3.5 text-cyan-400"></i>
                    freeda.py
                </button>
                <button onclick="switchTab('config.yaml')" id="tab-config.yaml" class="px-3 py-1 rounded-lg text-xs font-mono flex items-center gap-2 text-slate-400 hover:text-slate-200 transition-all">
                    <i data-lucide="file-cog" class="w-3.5 h-3.5 text-amber-400"></i>
                    config.yaml
                </button>
                <button onclick="switchTab('README.md')" id="tab-README.md" class="px-3 py-1 rounded-lg text-xs font-mono flex items-center gap-2 text-slate-400 hover:text-slate-200 transition-all">
                    <i data-lucide="file-text" class="w-3.5 h-3.5 text-blue-400"></i>
                    README.md
                </button>
            </div>

            <!-- Right: Actions & Controls -->
            <div class="flex items-center gap-2">
                <span class="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-cyan-950/60 border border-cyan-500/30 text-[11px] font-mono text-cyan-300">
                    <span class="w-2 h-2 rounded-full bg-cyan-400 animate-pulse"></span>
                    Python 3.11
                </span>

                <button onclick="runCode()" class="px-3 py-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-600 hover:from-emerald-400 hover:to-teal-500 text-slate-950 font-bold text-xs flex items-center gap-1.5 shadow-neon-green transition-all transform active:scale-95">
                    <i data-lucide="play" class="w-3.5 h-3.5 fill-slate-950"></i>
                    <span>Run</span>
                </button>

                <div class="h-4 w-[1px] bg-slate-800"></div>

                <button onclick="toggleConsole()" id="consoleToggleBtn" class="p-1.5 rounded-lg bg-slate-900 border border-slate-800 text-cyan-400 hover:border-cyan-500/40 transition-colors" title="Toggle Terminal Output">
                    <i data-lucide="terminal" class="w-4 h-4"></i>
                </button>
                <button onclick="toggleOutline()" id="outlineToggleBtn" class="p-1.5 rounded-lg bg-slate-900 border border-slate-800 text-purple-400 hover:border-purple-500/40 transition-colors" title="Toggle Outline Symbol Tree">
                    <i data-lucide="list-tree" class="w-4 h-4"></i>
                </button>
            </div>
        </header>

        <!-- MIDDLE WORKSPACE AREA -->
        <div class="flex-1 flex overflow-hidden relative">
            
            <!-- LEFT SIDEBAR: PROJECT FILE TREE -->
            <aside id="fileSidebar" class="w-56 bg-slate-950/60 border-r border-cyan-500/15 flex flex-col flex-shrink-0 transition-all duration-300">
                <div class="p-3 border-b border-slate-800/80 flex items-center justify-between text-slate-400 text-xs font-bold tracking-wider uppercase">
                    <span class="flex items-center gap-1.5 text-slate-300">
                        <i data-lucide="folder-tree" class="w-3.5 h-3.5 text-cyan-400"></i>
                        Project
                    </span>
                    <button onclick="createNewFile()" class="hover:text-cyan-300 transition-colors" title="New File">
                        <i data-lucide="file-plus" class="w-3.5 h-3.5"></i>
                    </button>
                </div>

                <div class="p-2 space-y-1 overflow-y-auto text-xs font-mono">
                    <!-- Root Folder -->
                    <div class="flex items-center gap-1.5 text-slate-300 py-1 px-2 rounded hover:bg-slate-900/60 cursor-pointer">
                        <i data-lucide="chevron-down" class="w-3.5 h-3.5 text-slate-500"></i>
                        <i data-lucide="folder-open" class="w-4 h-4 text-cyan-400"></i>
                        <span class="font-semibold">project_root</span>
                    </div>

                    <!-- Subfolders -->
                    <div class="pl-4 space-y-1 border-l border-slate-800/80 ml-3">
                        <!-- docs -->
                        <div class="flex items-center gap-1.5 text-slate-400 py-1 px-2 rounded hover:bg-slate-900/60 cursor-pointer">
                            <i data-lucide="chevron-right" class="w-3.5 h-3.5 text-slate-500"></i>
                            <i data-lucide="folder" class="w-3.5 h-3.5 text-slate-500"></i>
                            <span>docs</span>
                        </div>

                        <!-- src -->
                        <div class="space-y-1">
                            <div class="flex items-center gap-1.5 text-slate-300 py-1 px-2 rounded hover:bg-slate-900/60 cursor-pointer">
                                <i data-lucide="chevron-down" class="w-3.5 h-3.5 text-slate-500"></i>
                                <i data-lucide="folder-open" class="w-3.5 h-3.5 text-cyan-400"></i>
                                <span class="font-medium text-slate-200">src</span>
                            </div>

                            <!-- Files inside src -->
                            <div class="pl-4 space-y-0.5 border-l border-slate-800/80 ml-2">
                                <div onclick="switchTab('freeda.py')" id="file-freeda.py" class="file-item flex items-center gap-2 py-1 px-2 rounded text-cyan-300 bg-cyan-950/40 border border-cyan-500/30 cursor-pointer">
                                    <i data-lucide="file-code" class="w-3.5 h-3.5 text-cyan-400"></i>
                                    <span>freeda.py</span>
                                </div>
                                <div onclick="switchTab('local_qwen_client.py')" id="file-local_qwen_client.py" class="file-item flex items-center gap-2 py-1 px-2 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-900/60 cursor-pointer">
                                    <i data-lucide="file-code" class="w-3.5 h-3.5 text-purple-400"></i>
                                    <span>local_qwen_client.py</span>
                                </div>
                                <div onclick="switchTab('agent.py')" id="file-agent.py" class="file-item flex items-center gap-2 py-1 px-2 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-900/60 cursor-pointer">
                                    <i data-lucide="file-code" class="w-3.5 h-3.5 text-emerald-400"></i>
                                    <span>agent.py</span>
                                </div>
                            </div>
                        </div>

                        <!-- techcrunch-widget folder -->
                        <div class="flex items-center gap-1.5 text-slate-400 py-1 px-2 rounded hover:bg-slate-900/60 cursor-pointer">
                            <i data-lucide="chevron-right" class="w-3.5 h-3.5 text-slate-500"></i>
                            <i data-lucide="folder" class="w-3.5 h-3.5 text-slate-500"></i>
                            <span>techcrunch-widget</span>
                        </div>

                        <!-- Root Files -->
                        <div onclick="switchTab('config.yaml')" id="file-config.yaml" class="file-item flex items-center gap-2 py-1 px-2 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-900/60 cursor-pointer">
                            <i data-lucide="file-cog" class="w-3.5 h-3.5 text-amber-400"></i>
                            <span>config.yaml</span>
                        </div>
                        <div onclick="switchTab('README.md')" id="file-README.md" class="file-item flex items-center gap-2 py-1 px-2 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-900/60 cursor-pointer">
                            <i data-lucide="file-text" class="w-3.5 h-3.5 text-blue-400"></i>
                            <span>README.md</span>
                        </div>
                    </div>
                </div>
            </aside>

            <!-- CENTER: CODE EDITOR AREA -->
            <main class="flex-1 flex flex-col min-w-0 bg-slate-950/40 relative">
                
                <!-- Line Numbers + Editor Stack -->
                <div class="flex-1 flex overflow-hidden">
                    <!-- Line Numbers Bar -->
                    <div id="lineNumbers" class="w-12 py-3 bg-slate-950/80 text-right pr-3 text-slate-600 font-mono text-xs select-none border-r border-slate-800/60 leading-[1.6]">
                        <!-- Populated by JS -->
                    </div>

                    <!-- Editable Code View -->
                    <div class="flex-1 relative editor-container overflow-auto" id="editorContainer">
                        <!-- Highlighting Overlay -->
                        <pre class="code-highlight"><code id="codeHighlight" class="language-python"></code></pre>
                        <!-- Real Editable Textarea -->
                        <textarea id="codeEditor" class="code-textarea" spellcheck="false" autocomplete="off" autocapitalize="off"></textarea>
                    </div>
                </div>

                <!-- BOTTOM TERMINAL / CONSOLE PANEL -->
                <div id="consolePanel" class="h-44 bg-slate-950/95 border-t border-cyan-500/20 flex flex-col flex-shrink-0 transition-all duration-300">
                    <!-- Console Header Bar -->
                    <div class="h-8 bg-slate-900/80 px-3 flex items-center justify-between border-b border-slate-800 text-xs">
                        <div class="flex items-center gap-4">
                            <button class="flex items-center gap-1.5 text-cyan-300 font-semibold border-b-2 border-cyan-400 pb-0.5">
                                <i data-lucide="terminal" class="w-3.5 h-3.5"></i>
                                Output
                            </button>
                            <button class="flex items-center gap-1.5 text-slate-400 hover:text-slate-200 pb-0.5">
                                <i data-lucide="clock" class="w-3.5 h-3.5"></i>
                                Timeline
                            </button>
                        </div>
                        <div class="flex items-center gap-2">
                            <button onclick="clearConsole()" class="text-slate-400 hover:text-cyan-300 transition-colors" title="Clear Console">
                                <i data-lucide="trash-2" class="w-3.5 h-3.5"></i>
                            </button>
                            <button onclick="toggleConsole()" class="text-slate-400 hover:text-cyan-300 transition-colors">
                                <i data-lucide="chevron-down" class="w-3.5 h-3.5"></i>
                            </button>
                        </div>
                    </div>

                    <!-- Console Logs Content -->
                    <div id="consoleOutput" class="flex-1 p-3 font-mono text-xs overflow-y-auto space-y-1">
                        <div class="text-slate-400"><span class="text-blue-400">[INFO]</span> freeda.py loaded for Python 3.11</div>
                        <div class="text-slate-400"><span class="text-blue-400">[INFO]</span> Freeda Agent pipeline connected...</div>
                        <div class="text-emerald-400"><span class="text-emerald-500">&gt;</span> Running freeda.py...</div>
                        <div class="text-emerald-300 font-semibold"><span class="text-emerald-400">[SUCCESS]</span> local server started on http://localhost:8080</div>
                    </div>
                </div>

            </main>

            <!-- RIGHT SIDEBAR: OUTLINE PANEL -->
            <aside id="outlinePanel" class="w-52 bg-slate-950/60 border-l border-cyan-500/15 flex flex-col flex-shrink-0 transition-all duration-300">
                <div class="p-3 border-b border-slate-800/80 flex items-center justify-between text-slate-400 text-xs font-bold tracking-wider uppercase">
                    <span class="flex items-center gap-1.5 text-purple-300">
                        <i data-lucide="list-tree" class="w-3.5 h-3.5 text-purple-400"></i>
                        Outline
                    </span>
                    <i data-lucide="filter" class="w-3.5 h-3.5 text-slate-500"></i>
                </div>

                <div class="p-2 space-y-2 overflow-y-auto text-xs font-mono" id="outlineList">
                    <!-- Populated dynamically based on active file -->
                </div>
            </aside>

        </div>

        <!-- FREEDA VOICE / ASSISTANT OVERLAY WIDGET (Matching Screenshot) -->
        <div class="p-3 bg-slate-950/90 border-t border-cyan-500/20 flex flex-col sm:flex-row items-center justify-between gap-3 relative z-20">
            <!-- Assistant Prompt Input -->
            <div class="relative w-full sm:w-96 flex items-center">
                <div class="absolute left-3 p-1 rounded-full bg-purple-500/20 border border-purple-400/40 text-purple-300 animate-pulse">
                    <i data-lucide="mic" class="w-3.5 h-3.5"></i>
                </div>
                <input type="text" id="aiPromptInput" placeholder="Ask Freeda anything..." onkeypress="handleAiPrompt(event)" class="w-full bg-slate-900/80 border border-purple-500/30 rounded-xl pl-10 pr-10 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-purple-400 focus:ring-1 focus:ring-purple-400 transition-all shadow-neon-purple">
                <button onclick="sendAiPrompt()" class="absolute right-2.5 p-1 rounded-lg text-purple-400 hover:text-cyan-300 transition-colors">
                    <i data-lucide="sparkles" class="w-4 h-4"></i>
                </button>
            </div>

            <!-- Quick Prompt Action Pills -->
            <div class="flex items-center gap-2 overflow-x-auto w-full sm:w-auto pb-1 sm:pb-0">
                <button onclick="applyAiPill('Summarize my inbox')" class="px-3 py-1.5 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-cyan-500/20 text-slate-300 hover:text-cyan-300 text-xs transition-all whitespace-nowrap">
                    Summarize my inbox
                </button>
                <button onclick="applyAiPill('What\'s on my calendar?')" class="px-3 py-1.5 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-cyan-500/20 text-slate-300 hover:text-cyan-300 text-xs transition-all whitespace-nowrap">
                    What's on my calendar?
                </button>
                <button onclick="applyAiPill('Check Jira updates')" class="px-3 py-1.5 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-cyan-500/20 text-slate-300 hover:text-cyan-300 text-xs transition-all whitespace-nowrap">
                    Check Jira updates
                </button>
                <button onclick="applyAiPill('Draft a response')" class="px-3 py-1.5 rounded-xl bg-slate-900/80 hover:bg-slate-800 border border-cyan-500/20 text-slate-300 hover:text-cyan-300 text-xs transition-all whitespace-nowrap">
                    Draft a response
                </button>
            </div>
        </div>

    </div>

    <!-- JAVASCRIPT LOGIC -->
    <script>
        // Sample Files Storage
        const fileSystem = {
            'freeda.py': {
                language: 'python',
                content: `from syntax_selection import import_data

class FreedaAgent:
    def __init__(self, test_config=None, query=None):
        # Main loop for Freeda AI agent
        self.freeda_agent = "Initialized"
        self.total_results = False

    def process_query(self, query):
        """Process query with local model endpoint"""
        if self.update_ready():
            response = self.run_agent_pipeline(query)
            return self.update_display("initialize", response)

    def update_ready(self):
        return True

# Running Freeda Agent Local Server
if __name__ == "__main__":
    agent = FreedaAgent()
    print("[INFO] freeda.py loaded successfully")
    print("[SUCCESS] local server started on localhost:8080")`,
                outline: [
                    { type: 'class', name: 'FreedaAgent' },
                    { type: 'method', name: 'initialize' },
                    { type: 'method', name: 'process_query' },
                    { type: 'method', name: 'update_display' }
                ]
            },
            'local_qwen_client.py': {
                language: 'python',
                content: `import json
import requests

class QwenClient:
    def __init__(self, endpoint="http://localhost:11434"):
        self.endpoint = endpoint

    def generate(self, prompt):
        print(f"[QWEN] Processing prompt: {prompt[:30]}...")
        return {"status": 200, "response": "Qwen model response generated successfully"}`,
                outline: [
                    { type: 'class', name: 'QwenClient' },
                    { type: 'method', name: '__init__' },
                    { type: 'method', name: 'generate' }
                ]
            },
            'agent.py': {
                language: 'python',
                content: `class AgentPipeline:
    def run(self):
        print("[AGENT] Executing local Freeda pipeline...")
        return True`,
                outline: [
                    { type: 'class', name: 'AgentPipeline' },
                    { type: 'method', name: 'run' }
                ]
            },
            'config.yaml': {
                language: 'yaml',
                content: `version: "2.4"
server:
  host: "127.0.0.1"
  port: 8080
  debug: true

models:
  default: "qwen-2.5-coder"
  fallback: "freeda-local-mini"`,
                outline: [
                    { type: 'config', name: 'server' },
                    { type: 'config', name: 'models' }
                ]
            },
            'README.md': {
                language: 'markdown',
                content: `# CodeForge.io - Freeda OS Suite

A sleek, dark-themed Code Editor integrated with local AI agent pipelines.

## Features
- Full Python & Local Model Execution
- Live Terminal Logging
- Real-time Freeda Assistant Command Overlay`,
                outline: [
                    { type: 'section', name: 'CodeForge.io' },
                    { type: 'section', name: 'Features' }
                ]
            }
        };

        let currentActiveFile = 'freeda.py';

        // DOM Elements
        const editor = document.getElementById('codeEditor');
        const highlight = document.getElementById('codeHighlight');
        const lineNumbers = document.getElementById('lineNumbers');

        // Initialize Lucide Icons
        lucide.createIcons();

        // Sync Text & Scroll between Textarea and Prism Highlight
        function updateEditor() {
            const code = editor.value;
            const fileData = fileSystem[currentActiveFile];
            
            // Set code text & trigger Prism syntax highlighting
            highlight.textContent = code;
            highlight.className = `language-${fileData.language}`;
            Prism.highlightElement(highlight);

            // Update line numbers
            const lines = code.split('\n').length;
            lineNumbers.innerHTML = Array.from({ length: lines }, (_, i) => i + 1).join('<br>');

            // Save to memory
            fileSystem[currentActiveFile].content = code;
        }

        // Sync Scrolls
        editor.addEventListener('scroll', () => {
            const highlightPre = highlight.parentElement;
            highlightPre.scrollTop = editor.scrollTop;
            highlightPre.scrollLeft = editor.scrollLeft;
            lineNumbers.scrollTop = editor.scrollTop;
        });

        // Tab Switching Logic
        function switchTab(fileName) {
            if (!fileSystem[fileName]) return;
            currentActiveFile = fileName;

            // Update Title
            document.getElementById('activeFileTitle').innerText = fileName;

            // Load File Content
            editor.value = fileSystem[fileName].content;
            updateEditor();

            // Update Active Tab Styles
            document.querySelectorAll('#tabsBar button').forEach(btn => {
                btn.className = 'px-3 py-1 rounded-lg text-xs font-mono flex items-center gap-2 text-slate-400 hover:text-slate-200 transition-all';
            });
            const activeTab = document.getElementById(`tab-${fileName}`);
            if (activeTab) {
                activeTab.className = 'px-3 py-1 rounded-lg text-xs font-mono flex items-center gap-2 bg-slate-800 text-cyan-300 border border-cyan-500/30 transition-all';
            }

            // Update Active Sidebar Item Styles
            document.querySelectorAll('.file-item').forEach(item => {
                item.className = 'file-item flex items-center gap-2 py-1 px-2 rounded text-slate-400 hover:text-slate-200 hover:bg-slate-900/60 cursor-pointer';
            });
            const activeSidebarItem = document.getElementById(`file-${fileName}`);
            if (activeSidebarItem) {
                activeSidebarItem.className = 'file-item flex items-center gap-2 py-1 px-2 rounded text-cyan-300 bg-cyan-950/40 border border-cyan-500/30 cursor-pointer';
            }

            // Render Outline Panel
            renderOutline(fileName);
        }

        // Render Symbol Outline Tree
        function renderOutline(fileName) {
            const outlineContainer = document.getElementById('outlineList');
            const outlineData = fileSystem[fileName].outline || [];

            outlineContainer.innerHTML = outlineData.map(item => {
                if (item.type === 'class') {
                    return `
                        <div class="flex items-center gap-2 text-cyan-300 font-semibold py-1">
                            <i data-lucide="box" class="w-3.5 h-3.5 text-cyan-400"></i>
                            <span>Class ${item.name}</span>
                        </div>
                    `;
                } else if (item.type === 'method') {
                    return `
                        <div class="pl-4 flex items-center gap-2 text-slate-300 py-0.5 hover:text-purple-300 cursor-pointer">
                            <i data-lucide="corner-down-right" class="w-3 h-3 text-purple-400"></i>
                            <span>${item.name}</span>
                        </div>
                    `;
                } else {
                    return `
                        <div class="flex items-center gap-2 text-slate-300 py-1">
                            <i data-lucide="hash" class="w-3.5 h-3.5 text-amber-400"></i>
                            <span>${item.name}</span>
                        </div>
                    `;
                }
            }).join('');

            lucide.createIcons();
        }

        // Run Code Simulation
        function runCode() {
            const consoleOutput = document.getElementById('consoleOutput');
            const time = new Date().toLocaleTimeString();

            // Append live execution logs
            consoleOutput.innerHTML += `
                <div class="text-slate-400 pt-2 border-t border-slate-800/60">
                    <span class="text-slate-500">[${time}]</span> <span class="text-emerald-400">&gt; Executing ${currentActiveFile}...</span>
                </div>
                <div class="text-cyan-300">[INFO] Compiling AST and running locally...</div>
            `;

            setTimeout(() => {
                consoleOutput.innerHTML += `
                    <div class="text-emerald-300 font-semibold"><span class="text-emerald-400">[SUCCESS]</span> Process finished with exit code 0</div>
                `;
                consoleOutput.scrollTop = consoleOutput.scrollHeight;
            }, 600);

            showToast(`Executed ${currentActiveFile} in local runtime`);
        }

        // Toggle Console View
        function toggleConsole() {
            const panel = document.getElementById('consolePanel');
            panel.classList.toggle('hidden');
        }

        // Toggle Outline Panel View
        function toggleOutline() {
            const panel = document.getElementById('outlinePanel');
            panel.classList.toggle('hidden');
        }

        function clearConsole() {
            document.getElementById('consoleOutput').innerHTML = '<div class="text-slate-500">// Console cleared</div>';
        }

        function createNewFile() {
            const name = prompt("Enter file name (e.g., utils.py):");
            if (name && !fileSystem[name]) {
                fileSystem[name] = {
                    language: 'python',
                    content: `# ${name}\n\ndef init():\n    pass`,
                    outline: [{ type: 'method', name: 'init' }]
                };
                switchTab(name);
                showToast(`Created new file ${name}`);
            }
        }

        // AI Prompt Handling
        function handleAiPrompt(e) {
            if (e.key === 'Enter') {
                sendAiPrompt();
            }
        }

        function sendAiPrompt() {
            const input = document.getElementById('aiPromptInput');
            const text = input.value.trim();
            if (!text) return;

            showToast(`Freeda AI: Processing "${text}"...`);
            input.value = '';

            const consoleOutput = document.getElementById('consoleOutput');
            consoleOutput.innerHTML += `
                <div class="text-purple-300 pt-1">
                    <span class="text-purple-400">[FREEDA AI]</span> Answered: Processed prompt "${text}". Pipeline synchronized.
                </div>
            `;
            consoleOutput.scrollTop = consoleOutput.scrollHeight;
        }

        function applyAiPill(promptText) {
            document.getElementById('aiPromptInput').value = promptText;
            sendAiPrompt();
        }

        function toggleFullscreen() {
            if (!document.fullscreenElement) {
                document.documentElement.requestFullscreen();
            } else {
                document.exitFullscreen();
            }
        }

        // Simple Toast Notification
        function showToast(msg) {
            const toast = document.createElement('div');
            toast.className = 'fixed top-5 right-5 glass-panel px-4 py-2.5 rounded-xl border border-cyan-500/40 text-xs text-cyan-200 shadow-neon-cyan z-50 flex items-center gap-2 animate-bounce';
            toast.innerHTML = `<i data-lucide="info" class="w-4 h-4 text-cyan-400"></i> ${msg}`;
            document.body.appendChild(toast);
            lucide.createIcons();
            setTimeout(() => toast.remove(), 3000);
        }

        // Event Listeners for Editor Typing
        editor.addEventListener('input', updateEditor);
        editor.addEventListener('keydown', (e) => {
            // Support Tab key inside editor
            if (e.key === 'Tab') {
                e.preventDefault();
                const start = editor.selectionStart;
                const end = editor.selectionEnd;
                editor.value = editor.value.substring(0, start) + "    " + editor.value.substring(end);
                editor.selectionStart = editor.selectionEnd = start + 4;
                updateEditor();
            }
        });

        // Window Load Setup
        window.onload = function() {
            switchTab('freeda.py');
        };
    </script>
</body>
</html>
'''


def main() -> None:
    # The page already has its own dark radial-gradient body; keep the window
    # transparent so the native title bar (if any) doesn't fight it.
    window = webview.create_window(
        "Freeda GitHub Manager",
        html=PAGE,
        width=1400,
        height=900,
        min_size=(900, 600),
        resizable=True,
        background_color="#070a14",
    )

    def on_loaded() -> None:
        print("[github] page loaded", flush=True)
        # The compact/full toggle is driven by a CSS class on #appContainer.
        # We keep the default (full) so the widget looks like the screenshot.
        # Toggling it from the page's own button still works.

    window.events.loaded += on_loaded

    try:
        webview.start(debug=True)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
