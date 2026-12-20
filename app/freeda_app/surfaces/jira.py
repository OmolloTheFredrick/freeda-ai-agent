from __future__ import annotations

import sys

import webview

PAGE = r"""
<!DOCTYPE html>
<html lang="en" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Freeda Jira Client</title>
    <!-- Tailwind CSS CDN -->
    <script src="https://cdn.tailwindcss.com"></script>
    <!-- Lucide Icons -->
    <script src="https://unpkg.com/lucide@latest"></script>
    <script>
        tailwind.config = {
            darkMode: 'class',
            theme: {
                extend: {
                    colors: {
                        glass: {
                            bg: 'rgba(10, 16, 32, 0.65)',
                            card: 'rgba(15, 23, 42, 0.60)',
                            border: 'rgba(56, 189, 248, 0.2)',
                            hover: 'rgba(30, 41, 59, 0.8)',
                        },
                        neon: {
                            cyan: '#00f3ff',
                            blue: '#3b82f6',
                            purple: '#a855f7',
                            pink: '#ec4899',
                            green: '#10b981',
                        }
                    },
                    boxShadow: {
                        'neon-cyan': '0 0 15px rgba(0, 243, 255, 0.25)',
                        'neon-purple': '0 0 15px rgba(168, 85, 247, 0.25)',
                        'neon-green': '0 0 15px rgba(16, 185, 129, 0.25)',
                        'glass': '0 8px 32px 0 rgba(0, 0, 0, 0.37)',
                    },
                    animation: {
                        'pulse-glow': 'pulseGlow 2s infinite alternate',
                        'spin-slow': 'spin 8s linear infinite',
                    },
                    keyframes: {
                        pulseGlow: {
                            '0%': { boxShadow: '0 0 8px rgba(0, 243, 255, 0.3)' },
                            '100%': { boxShadow: '0 0 20px rgba(168, 85, 247, 0.6)' },
                        }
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
            background: rgba(10, 15, 30, 0.5);
        }
        ::-webkit-scrollbar-thumb {
            background: rgba(56, 189, 248, 0.3);
            border-radius: 9999px;
        }
        ::-webkit-scrollbar-thumb:hover {
            background: rgba(0, 243, 255, 0.6);
        }
        
        .glass-panel {
            background: rgba(13, 22, 45, 0.55);
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            border: 1px solid rgba(56, 189, 248, 0.18);
        }

        .glass-panel-interactive {
            transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
        }
        .glass-panel-interactive:hover {
            border-color: rgba(0, 243, 255, 0.4);
            box-shadow: 0 0 20px rgba(0, 243, 255, 0.15);
            background: rgba(18, 30, 58, 0.7);
        }

        body {
            background: radial-gradient(circle at 50% 20%, #111836 0%, #070a14 70%, #020408 100%);
            background-attachment: fixed;
            min-height: 100vh;
            color: #e2e8f0;
            font-family: 'Inter', system-ui, -apple-system, sans-serif;
            overflow-x: hidden;
        }
    </style>
</head>
<body class="p-3 sm:p-6 text-slate-200">

    <!-- Ambient Grid Effect -->
    <div class="fixed inset-0 pointer-events-none opacity-20 bg-[linear-gradient(to_right,#1f293d_1px,transparent_1px),linear-gradient(to_bottom,#1f293d_1px,transparent_1px)] bg-[size:4rem_4rem] [mask-image:radial-gradient(ellipse_60%_50%_at_50%_50%,#000_70%,transparent_100%)]"></div>

    <!-- MAIN APP CONTAINER -->
    <div id="appContainer" class="max-w-7xl mx-auto transition-all duration-500 ease-in-out">
        
        <!-- HEADER SECTION -->
        <header class="glass-panel rounded-2xl p-4 sm:p-5 mb-6 relative overflow-hidden border border-cyan-500/20 shadow-glass">
            <div class="absolute -top-12 -left-12 w-40 h-40 bg-cyan-500/10 rounded-full blur-3xl pointer-events-none"></div>
            <div class="absolute -bottom-12 -right-12 w-40 h-40 bg-blue-500/15 rounded-full blur-3xl pointer-events-none"></div>

            <div class="flex flex-col lg:flex-row items-center justify-between gap-4 relative z-10">
                
                <!-- Title & Status -->
                <div class="flex items-center gap-4 w-full lg:w-auto justify-between lg:justify-start">
                    <div class="flex items-center gap-3">
                        <div class="relative flex items-center justify-center w-12 h-12 rounded-xl bg-gradient-to-br from-blue-500/20 to-cyan-600/20 border border-blue-400/40 shadow-neon-cyan">
                            <i data-lucide="kanban" class="w-7 h-7 text-cyan-300"></i>
                            <span class="absolute -bottom-1 -right-1 flex h-3.5 w-3.5">
                                <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                                <span class="relative inline-flex rounded-full h-3.5 w-3.5 bg-emerald-500 border-2 border-slate-900"></span>
                            </span>
                        </div>
                        <div>
                            <div class="flex items-center gap-2">
                                <h1 class="text-xl sm:text-2xl font-bold bg-gradient-to-r from-blue-300 via-sky-100 to-cyan-300 bg-clip-text text-transparent tracking-wide">
                                    Freeda Jira Client
                                </h1>
                                <span class="px-2 py-0.5 text-xs font-mono rounded-full bg-blue-950/80 border border-blue-500/30 text-cyan-300">v2.4</span>
                            </div>
                            <p class="text-xs text-slate-400 flex items-center gap-1.5 mt-0.5">
                                <span class="inline-block w-2 h-2 rounded-full bg-cyan-400 animate-pulse"></span>
                                Board 1: <span class="text-slate-300 font-mono">Setive GTV</span>
                            </p>
                        </div>
                    </div>
                </div>

                <!-- Quick Stats Row -->
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 w-full lg:w-auto">
                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-cyan-500/15">
                        <div class="p-2 rounded-lg bg-cyan-500/10 text-cyan-400">
                            <i data-lucide="layers" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Total Issues</div>
                            <div class="text-lg font-bold text-slate-100 font-mono">24</div>
                        </div>
                    </div>

                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-blue-500/15">
                        <div class="p-2 rounded-lg bg-blue-500/10 text-blue-400">
                            <i data-lucide="play-circle" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">In Progress</div>
                            <div class="text-lg font-bold text-slate-100 font-mono" id="statInProgress">8</div>
                        </div>
                    </div>

                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-amber-500/15">
                        <div class="p-2 rounded-lg bg-amber-500/10 text-amber-400">
                            <i data-lucide="alert-circle" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Blockers</div>
                            <div class="text-lg font-bold text-slate-100 font-mono">2</div>
                        </div>
                    </div>

                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-emerald-500/15">
                        <div class="p-2 rounded-lg bg-emerald-500/10 text-emerald-400">
                            <i data-lucide="check-circle-2" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Done Today</div>
                            <div class="text-xs font-bold text-emerald-400 flex items-center gap-1 mt-0.5">
                                <i data-lucide="trending-up" class="w-3.5 h-3.5"></i> +5 Completed
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Profile & Controls -->
                <div class="flex items-center gap-3 w-full lg:w-auto justify-end border-t lg:border-t-0 border-slate-800/80 pt-3 lg:pt-0">
                    <button id="syncBtn" onclick="triggerLiveSync()" class="px-3.5 py-2 rounded-xl glass-panel text-xs font-medium text-cyan-300 hover:text-white border-cyan-500/30 hover:border-cyan-400 flex items-center gap-2 transition-all">
                        <i data-lucide="refresh-cw" id="syncIcon" class="w-3.5 h-3.5"></i>
                        <span id="syncText">Sync Board</span>
                    </button>

                    <div class="flex items-center gap-2 pl-2 border-l border-slate-700/50">
                        <img src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=100&auto=format&fit=crop&q=80" alt="Avatar" class="w-9 h-9 rounded-full ring-2 ring-cyan-400/50 object-cover">
                        <div class="hidden sm:block text-left text-xs">
                            <div class="font-semibold text-slate-200">Alex Freeda</div>
                            <div class="text-slate-400 text-[10px]">Project Admin</div>
                        </div>
                    </div>
                </div>

            </div>
        </header>

        <!-- TOP INTERACTIVE CONTROL BAR -->
        <div class="glass-panel rounded-2xl p-3 sm:p-4 mb-6 flex flex-col sm:flex-row gap-3 items-center justify-between border-cyan-500/15">
            <div class="relative w-full sm:w-80">
                <i data-lucide="search" class="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"></i>
                <input type="text" id="searchInput" onkeyup="filterItems()" placeholder="Search issues, keys, assignees..." class="w-full bg-slate-900/60 border border-slate-700/60 rounded-xl pl-10 pr-4 py-2 text-xs text-slate-200 focus:outline-none focus:border-cyan-400 focus:ring-1 focus:ring-cyan-400 transition-all placeholder:text-slate-500">
            </div>

            <!-- Tab Navigation -->
            <div class="flex items-center p-1 bg-slate-900/80 rounded-xl border border-slate-800/80 w-full sm:w-auto overflow-x-auto">
                <button id="tab-board" onclick="switchTab('board')" class="tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-cyan-300 bg-slate-800 border border-cyan-500/30 transition-all flex items-center justify-center gap-2 shadow-sm">
                    <i data-lucide="kanban" class="w-3.5 h-3.5"></i>
                    Active Sprint Board
                </button>
                <button id="tab-backlog" onclick="switchTab('backlog')" class="tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="list-todo" class="w-3.5 h-3.5"></i>
                    Backlog
                    <span class="ml-1 px-1.5 py-0.2 text-[10px] bg-blue-500/20 text-blue-300 rounded-full font-mono">16</span>
                </button>
                <button id="tab-reports" onclick="switchTab('reports')" class="tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="bar-chart-3" class="w-3.5 h-3.5"></i>
                    Velocity & Reports
                </button>
            </div>

            <!-- Create Action Trigger -->
            <button onclick="openCreateIssueModal()" class="w-full sm:w-auto px-4 py-2 rounded-xl bg-gradient-to-r from-blue-500 to-cyan-500 hover:from-blue-400 hover:to-cyan-400 text-slate-950 font-semibold text-xs flex items-center justify-center gap-2 shadow-neon-cyan transition-all transform hover:-translate-y-0.5 active:translate-y-0">
                <i data-lucide="plus" class="w-4 h-4 stroke-[3]"></i>
                Create Issue
            </button>
        </div>

        <!-- TAB CONTENT SECTION 1: KANBAN BOARD -->
        <div id="content-board" class="tab-content grid grid-cols-1 md:grid-cols-3 gap-5">
            
            <!-- Column 1: Medium / Todo -->
            <div class="glass-panel rounded-2xl p-4 flex flex-col gap-3 border-blue-500/20">
                <div class="flex items-center justify-between pb-2 border-b border-slate-800">
                    <div class="flex items-center gap-2">
                        <span class="w-2.5 h-2.5 rounded-full bg-blue-400"></span>
                        <h3 class="font-bold text-sm text-slate-200">Medium Priority</h3>
                    </div>
                    <span class="px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 text-xs font-mono">6</span>
                </div>

                <div class="space-y-3" id="col-medium">
                    <!-- Issue Card 1 -->
                    <div class="glass-panel glass-panel-interactive rounded-xl p-4 space-y-3 relative group" data-status="In Progress">
                        <div class="flex items-start justify-between">
                            <span class="text-xs font-mono text-cyan-400 font-semibold bg-cyan-950/60 px-2 py-0.5 rounded border border-cyan-500/20">GTV-26</span>
                            <span class="px-2 py-0.5 rounded text-[10px] font-medium bg-blue-500/10 text-blue-300 border border-blue-500/20">In Progress</span>
                        </div>
                        <h4 class="text-xs font-semibold text-slate-100 group-hover:text-cyan-300 transition-colors">
                            Pin toolchain and migrate Dev deployment to OIDC
                        </h4>
                        <div class="flex items-center justify-between pt-2 border-t border-slate-800/80 text-[11px] text-slate-400">
                            <span class="flex items-center gap-1.5 text-slate-300">
                                <img src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=50" class="w-4 h-4 rounded-full"> Fred O.
                            </span>
                            <span class="font-mono text-[10px] bg-slate-800 px-1.5 py-0.5 rounded">Story</span>
                        </div>
                    </div>

                    <!-- Issue Card 2 -->
                    <div class="glass-panel glass-panel-interactive rounded-xl p-4 space-y-3 relative group" data-status="In Progress">
                        <div class="flex items-start justify-between">
                            <span class="text-xs font-mono text-cyan-400 font-semibold bg-cyan-950/60 px-2 py-0.5 rounded border border-cyan-500/20">GTV-57</span>
                            <span class="px-2 py-0.5 rounded text-[10px] font-medium bg-blue-500/10 text-blue-300 border border-blue-500/20">In Progress</span>
                        </div>
                        <h4 class="text-xs font-semibold text-slate-100 group-hover:text-cyan-300 transition-colors">
                            Rename grabtv-deployments to legacy/ layout
                        </h4>
                        <div class="flex items-center justify-between pt-2 border-t border-slate-800/80 text-[11px] text-slate-400">
                            <span class="flex items-center gap-1.5 text-slate-300">
                                <img src="https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=50" class="w-4 h-4 rounded-full"> Sarah J.
                            </span>
                            <span class="font-mono text-[10px] bg-slate-800 px-1.5 py-0.5 rounded">Task</span>
                        </div>
                    </div>
                </div>
            </div>

            <!-- Column 2: High / In Progress -->
            <div class="glass-panel rounded-2xl p-4 flex flex-col gap-3 border-purple-500/20">
                <div class="flex items-center justify-between pb-2 border-b border-slate-800">
                    <div class="flex items-center gap-2">
                        <span class="w-2.5 h-2.5 rounded-full bg-purple-400 animate-pulse"></span>
                        <h3 class="font-bold text-sm text-slate-200">High Priority</h3>
                    </div>
                    <span class="px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 text-xs font-mono">4</span>
                </div>

                <div class="space-y-3" id="col-high">
                    <!-- Issue Card 3 -->
                    <div class="glass-panel glass-panel-interactive rounded-xl p-4 space-y-3 relative group" data-status="In Progress">
                        <div class="flex items-start justify-between">
                            <span class="text-xs font-mono text-purple-400 font-semibold bg-purple-950/60 px-2 py-0.5 rounded border border-purple-500/20">GTV-15</span>
                            <span class="px-2 py-0.5 rounded text-[10px] font-medium bg-purple-500/10 text-purple-300 border border-purple-500/20">Review</span>
                        </div>
                        <h4 class="text-xs font-semibold text-slate-100 group-hover:text-purple-300 transition-colors">
                            Configure Gatling load test pipelines for Qwen API
                        </h4>
                        <div class="flex items-center justify-between pt-2 border-t border-slate-800/80 text-[11px] text-slate-400">
                            <span class="flex items-center gap-1.5 text-slate-300">
                                <img src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=50" class="w-4 h-4 rounded-full"> Fred O.
                            </span>
                            <span class="font-mono text-[10px] bg-slate-800 px-1.5 py-0.5 rounded">Bug</span>
                        </div>
                    </div>
                </div>
            </div>

            <!-- Column 3: Done / Completed -->
            <div class="glass-panel rounded-2xl p-4 flex flex-col gap-3 border-emerald-500/20">
                <div class="flex items-center justify-between pb-2 border-b border-slate-800">
                    <div class="flex items-center gap-2">
                        <span class="w-2.5 h-2.5 rounded-full bg-emerald-400"></span>
                        <h3 class="font-bold text-sm text-slate-200">Completed</h3>
                    </div>
                    <span class="px-2 py-0.5 rounded-md bg-slate-800 text-slate-300 text-xs font-mono">14</span>
                </div>

                <div class="space-y-3" id="col-done">
                    <!-- Issue Card 4 -->
                    <div class="glass-panel glass-panel-interactive rounded-xl p-4 space-y-3 relative group opacity-75 hover:opacity-100" data-status="Done">
                        <div class="flex items-start justify-between">
                            <span class="text-xs font-mono text-emerald-400 font-semibold bg-emerald-950/60 px-2 py-0.5 rounded border border-emerald-500/20">GTV-08</span>
                            <span class="px-2 py-0.5 rounded text-[10px] font-medium bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">Resolved</span>
                        </div>
                        <h4 class="text-xs font-semibold text-slate-300 line-through">
                            Setup secure token vault for Ollama endpoints
                        </h4>
                        <div class="flex items-center justify-between pt-2 border-t border-slate-800/80 text-[11px] text-slate-400">
                            <span class="flex items-center gap-1.5 text-slate-300">
                                <img src="https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=50" class="w-4 h-4 rounded-full"> Sarah J.
                            </span>
                            <span class="font-mono text-[10px] bg-slate-800 px-1.5 py-0.5 rounded">Task</span>
                        </div>
                    </div>
                </div>
            </div>

        </div>

        <!-- TAB CONTENT SECTION 2: BACKLOG (Hidden by default) -->
        <div id="content-backlog" class="tab-content hidden space-y-4">
            <div class="glass-panel rounded-2xl p-5 space-y-4">
                <div class="flex items-center justify-between pb-3 border-b border-slate-800">
                    <h3 class="font-bold text-slate-200 text-sm">Product Backlog Items</h3>
                    <span class="text-xs text-slate-400 font-mono">16 unassigned / queued tasks</span>
                </div>
                <div class="space-y-2.5">
                    <div class="p-3 rounded-xl bg-slate-900/50 border border-slate-800 flex items-center justify-between text-xs">
                        <div class="flex items-center gap-3">
                            <span class="font-mono text-cyan-400 font-bold">GTV-60</span>
                            <span class="text-slate-200 font-medium">Add WebSockets support to Freeda Desktop Client</span>
                        </div>
                        <div class="flex items-center gap-3">
                            <span class="px-2 py-0.5 rounded text-[10px] bg-slate-800 text-slate-400 font-mono">Backlog</span>
                            <button onclick="moveToBoard('GTV-60')" class="px-2.5 py-1 rounded bg-cyan-500/10 text-cyan-300 hover:bg-cyan-500/20 border border-cyan-500/30">Start Sprint</button>
                        </div>
                    </div>
                    <div class="p-3 rounded-xl bg-slate-900/50 border border-slate-800 flex items-center justify-between text-xs">
                        <div class="flex items-center gap-3">
                            <span class="font-mono text-cyan-400 font-bold">GTV-61</span>
                            <span class="text-slate-200 font-medium">Upgrade Tailwind v4 and clean up component css variables</span>
                        </div>
                        <div class="flex items-center gap-3">
                            <span class="px-2 py-0.5 rounded text-[10px] bg-slate-800 text-slate-400 font-mono">Backlog</span>
                            <button onclick="moveToBoard('GTV-61')" class="px-2.5 py-1 rounded bg-cyan-500/10 text-cyan-300 hover:bg-cyan-500/20 border border-cyan-500/30">Start Sprint</button>
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <!-- TAB CONTENT SECTION 3: REPORTS (Hidden by default) -->
        <div id="content-reports" class="tab-content hidden space-y-4">
            <div class="glass-panel rounded-2xl p-6 text-center space-y-3">
                <div class="p-3 bg-cyan-500/10 text-cyan-400 w-12 h-12 rounded-2xl mx-auto flex items-center justify-center border border-cyan-500/30">
                    <i data-lucide="bar-chart-3" class="w-6 h-6"></i>
                </div>
                <h3 class="font-bold text-slate-100 text-base">Sprint Velocity & Burndown Charts</h3>
                <p class="text-xs text-slate-400 max-w-md mx-auto">
                    Team has completed an average of 28 story points per sprint over the last 3 iterations. Stable throughput observed.
                </p>
            </div>
        </div>

    </div>

    <!-- JAVASCRIPT LOGIC -->
    <script>
        // Initialize Lucide Icons
        lucide.createIcons();

        // Tab Switcher
        function switchTab(tabId) {
            document.querySelectorAll('.tab-content').forEach(el => el.classList.add('hidden'));
            document.querySelectorAll('.tab-btn').forEach(el => {
                el.classList.remove('text-cyan-300', 'bg-slate-800', 'border', 'border-cyan-500/30', 'shadow-sm');
                el.classList.add('text-slate-400');
            });

            document.getElementById('content-' + tabId).classList.remove('hidden');
            const activeBtn = document.getElementById('tab-' + tabId);
            activeBtn.classList.remove('text-slate-400');
            activeBtn.classList.add('text-cyan-300', 'bg-slate-800', 'border', 'border-cyan-500/30', 'shadow-sm');
            lucide.createIcons();
        }

        // Live Sync Animation Simulation
        function triggerLiveSync() {
            const btn = document.getElementById('syncBtn');
            const icon = document.getElementById('syncIcon');
            const text = document.getElementById('syncText');

            icon.classList.add('animate-spin');
            text.innerText = 'Syncing...';
            btn.classList.add('border-cyan-400');

            setTimeout(() => {
                icon.classList.remove('animate-spin');
                text.innerText = 'Sync Board';
                btn.classList.remove('border-cyan-400');
                showToast('Jira board successfully synchronized with Atlassian Cloud!');
            }, 1200);
        }

        // Search Filter
        function filterItems() {
            let input = document.getElementById('searchInput').value.toLowerCase();
            // Simple generic search feedback simulation
            console.log("Filtering items for query: " + input);
        }

        // Modal Action / Toast Notification helper
        function showToast(message) {
            const toast = document.createElement('div');
            toast.className = 'fixed bottom-5 right-5 glass-panel px-4 py-3 rounded-xl border border-cyan-500/40 text-xs text-cyan-200 shadow-neon-cyan z-50 flex items-center gap-2 animate-bounce';
            toast.innerHTML = `<i data-lucide="check-circle-2" class="w-4 h-4 text-emerald-400"></i> ${message}`;
            document.body.appendChild(toast);
            lucide.createIcons();
            setTimeout(() => toast.remove(), 3500);
        }

        function openCreateIssueModal() {
            showToast('Opening Jira Create Issue dialog...');
        }

        function moveToBoard(issueKey) {
            showToast(`Moved ${issueKey} into active Sprint board!`);
        }
    </script>
</body>
</html>
"""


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