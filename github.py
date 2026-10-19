"""Standalone pywebview launcher for the Freeda GitHub Manager page.

Purpose: verify the HTML/JS (tabs, filters, modal, kanban moves, toasts) renders
correctly inside pywebview before wiring it to real data and to Freeda's window
stack. No backend, no PyClaw, no JS API. Run it, click through the page, then
close it. When everything looks right, we add a `GitHubApi` class and a real
layout slot in `freeda.py`.

Run:
    python github_manager_widget.py
"""
from __future__ import annotations

import sys

import webview


"""The Freeda GitHub Manager page as a Python string.

This file is a thin wrapper so `github_manager_widget.py` can pass the page to
pywebview without a filesystem path. Replace the content of PAGE with the
contents of your HTML file if you keep editing it in an editor; keeping it
verbatim ensures the pywebview test reflects exactly the page you pasted.
"""


PAGE = r"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Freeda GitHub Manager</title>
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
                        'scanline': 'scanline 8s linear infinite',
                    },
                    keyframes: {
                        pulseGlow: {
                            '0%': { boxShadow: '0 0 8px rgba(0, 243, 255, 0.3)' },
                            '100%': { boxShadow: '0 0 20px rgba(168, 85, 247, 0.6)' },
                        },
                        scanline: {
                            '0%': { transform: 'translateY(-100%)' },
                            '100%': { transform: 'translateY(1000%)' }
                        }
                    }
                }
            }
        }
    </script>
    <style>
        /* Custom Scrollbar for sleek dark vibe */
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

        .glow-text-cyan {
            text-shadow: 0 0 8px rgba(0, 243, 255, 0.5);
        }
        .glow-text-purple {
            text-shadow: 0 0 8px rgba(168, 85, 247, 0.5);
        }

        /* Desktop Wallpaper Simulation Background */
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

    <!-- MAIN APP CONTAINER / WRAPPER -->
    <div id="appContainer" class="max-w-7xl mx-auto transition-all duration-500 ease-in-out">
        
        <!-- HEADER SECTION -->
        <header class="glass-panel rounded-2xl p-4 sm:p-5 mb-6 relative overflow-hidden border border-cyan-500/20 shadow-glass">
            <!-- Background Glow Orbs -->
            <div class="absolute -top-12 -left-12 w-40 h-40 bg-cyan-500/10 rounded-full blur-3xl pointer-events-none"></div>
            <div class="absolute -bottom-12 -right-12 w-40 h-40 bg-purple-500/15 rounded-full blur-3xl pointer-events-none"></div>

            <div class="flex flex-col lg:flex-row items-center justify-between gap-4 relative z-10">
                
                <!-- Title & Status -->
                <div class="flex items-center gap-4 w-full lg:w-auto justify-between lg:justify-start">
                    <div class="flex items-center gap-3">
                        <div class="relative flex items-center justify-center w-12 h-12 rounded-xl bg-gradient-to-br from-cyan-500/20 to-purple-600/20 border border-cyan-400/40 shadow-neon-cyan">
                            <i data-lucide="github" class="w-7 h-7 text-cyan-300"></i>
                            <span class="absolute -bottom-1 -right-1 flex h-3.5 w-3.5">
                                <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                                <span class="relative inline-flex rounded-full h-3.5 w-3.5 bg-emerald-500 border-2 border-slate-900"></span>
                            </span>
                        </div>
                        <div>
                            <div class="flex items-center gap-2">
                                <h1 class="text-xl sm:text-2xl font-bold bg-gradient-to-r from-cyan-300 via-sky-100 to-purple-300 bg-clip-text text-transparent tracking-wide">
                                    Freeda GitHub Manager
                                </h1>
                                <span class="px-2 py-0.5 text-xs font-mono rounded-full bg-cyan-950/80 border border-cyan-500/30 text-cyan-300">v2.4</span>
                            </div>
                            <p class="text-xs text-slate-400 flex items-center gap-1.5 mt-0.5">
                                <span class="inline-block w-2 h-2 rounded-full bg-cyan-400 animate-pulse"></span>
                                Connected to <span class="text-slate-300 font-mono">github.com/freeda-ecosystem</span>
                            </p>
                        </div>
                    </div>

                    <!-- Toggle Mode (Widget View) for small mobile view -->
                    <button id="toggleWidgetBtnMobile" class="lg:hidden p-2 rounded-xl bg-slate-800/80 border border-cyan-500/30 text-cyan-300 hover:bg-slate-700">
                        <i data-lucide="layout-grid" class="w-5 h-5"></i>
                    </button>
                </div>

                <!-- Quick Stats Row -->
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 w-full lg:w-auto">
                    <!-- Stat 1 -->
                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-cyan-500/15">
                        <div class="p-2 rounded-lg bg-cyan-500/10 text-cyan-400">
                            <i data-lucide="folder-git-2" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Active Repos</div>
                            <div class="text-lg font-bold text-slate-100 font-mono">14</div>
                        </div>
                    </div>

                    <!-- Stat 2 -->
                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-purple-500/15">
                        <div class="p-2 rounded-lg bg-purple-500/10 text-purple-400">
                            <i data-lucide="git-pull-request" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Open PRs</div>
                            <div class="text-lg font-bold text-slate-100 font-mono" id="statOpenPRs">5</div>
                        </div>
                    </div>

                    <!-- Stat 3 -->
                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-amber-500/15">
                        <div class="p-2 rounded-lg bg-amber-500/10 text-amber-400">
                            <i data-lucide="eye" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Reviews Due</div>
                            <div class="text-lg font-bold text-slate-100 font-mono">2</div>
                        </div>
                    </div>

                    <!-- Stat 4 -->
                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-emerald-500/15">
                        <div class="p-2 rounded-lg bg-emerald-500/10 text-emerald-400">
                            <i data-lucide="activity" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">CI Build</div>
                            <div class="text-xs font-bold text-emerald-400 flex items-center gap-1 mt-0.5">
                                <i data-lucide="check-circle-2" class="w-3.5 h-3.5"></i> Passing
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Profile & Controls -->
                <div class="flex items-center gap-3 w-full lg:w-auto justify-end border-t lg:border-t-0 border-slate-800/80 pt-3 lg:pt-0">
                    <button id="syncBtn" onclick="triggerLiveSync()" class="px-3.5 py-2 rounded-xl glass-panel text-xs font-medium text-cyan-300 hover:text-white border-cyan-500/30 hover:border-cyan-400 flex items-center gap-2 transition-all">
                        <i data-lucide="refresh-cw" id="syncIcon" class="w-3.5 h-3.5"></i>
                        <span id="syncText">Sync Data</span>
                    </button>

                    <button id="toggleWidgetBtn" onclick="toggleWidgetMode()" class="hidden lg:flex px-3.5 py-2 rounded-xl glass-panel text-xs font-medium text-purple-300 hover:text-white border-purple-500/30 hover:border-purple-400 items-center gap-2 transition-all">
                        <i data-lucide="maximize-2" id="widgetIcon" class="w-3.5 h-3.5"></i>
                        <span id="widgetText">Compact Mode</span>
                    </button>

                    <div class="flex items-center gap-2 pl-2 border-l border-slate-700/50">
                        <img src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=100&auto=format&fit=crop&q=80" alt="Avatar" class="w-9 h-9 rounded-full ring-2 ring-cyan-400/50 object-cover">
                        <div class="hidden sm:block text-left text-xs">
                            <div class="font-semibold text-slate-200">Alex Freeda</div>
                            <div class="text-slate-400 text-[10px]">Lead Arch</div>
                        </div>
                    </div>
                </div>

            </div>
        </header>

        <!-- TOP INTERACTIVE CONTROL BAR -->
        <div class="glass-panel rounded-2xl p-3 sm:p-4 mb-6 flex flex-col sm:flex-row gap-3 items-center justify-between border-cyan-500/15">
            <!-- Search Input -->
            <div class="relative w-full sm:w-80">
                <i data-lucide="search" class="w-4 h-4 absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"></i>
                <input type="text" id="searchInput" onkeyup="filterItems()" placeholder="Search repos, PRs, issues..." class="w-full bg-slate-900/60 border border-slate-700/60 rounded-xl pl-10 pr-4 py-2 text-xs text-slate-200 focus:outline-none focus:border-cyan-400 focus:ring-1 focus:ring-cyan-400 transition-all placeholder:text-slate-500">
            </div>

            <!-- Tab Navigation Switches -->
            <div class="flex items-center p-1 bg-slate-900/80 rounded-xl border border-slate-800/80 w-full sm:w-auto overflow-x-auto">
                <button id="tab-repos" onclick="switchTab('repos')" class="tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-cyan-300 bg-slate-800 border border-cyan-500/30 transition-all flex items-center justify-center gap-2 shadow-sm">
                    <i data-lucide="folder-git-2" class="w-3.5 h-3.5"></i>
                    Repositories
                </button>
                <button id="tab-prs" onclick="switchTab('prs')" class="tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="git-pull-request" class="w-3.5 h-3.5"></i>
                    Pull Requests
                    <span class="ml-1 px-1.5 py-0.2 text-[10px] bg-purple-500/20 text-purple-300 rounded-full font-mono">5</span>
                </button>
                <button id="tab-issues" onclick="switchTab('issues')" class="tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="circle-dot" class="w-3.5 h-3.5"></i>
                    Issues & Board
                </button>
            </div>

            <!-- Create Action Trigger -->
            <button onclick="openCreatePRModal()" class="w-full sm:w-auto px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-slate-950 font-semibold text-xs flex items-center justify-center gap-2 shadow-neon-cyan transition-all transform hover:-translate-y-0.5 active:translate-y-0">
                <i data-lucide="plus" class="w-4 h-4 stroke-[3]"></i>
                New Pull Request
            </button>
        </div>

        <!-- TAB CONTENT SECTION 1: REPOSITORIES -->
        <div id="content-repos" class="tab-content space-y-4">
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4" id="repoGrid">
                
                <!-- Repo Card 1 -->
                <div class="glass-panel glass-panel-interactive rounded-2xl p-5 relative overflow-hidden flex flex-col justify-between group">
                    <div class="absolute top-0 right-0 w-24 h-24 bg-cyan-500/5 rounded-bl-full pointer-events-none group-hover:bg-cyan-500/10 transition-all"></div>
                    <div>
                        <div class="flex items-start justify-between mb-3">
                            <div class="flex items-center gap-2.5">
                                <div class="p-2 rounded-lg bg-cyan-500/10 text-cyan-300 border border-cyan-500/20">
                                    <i data-lucide="cpu" class="w-4 h-4"></i>
                                </div>
                                <div>
                                    <h3 class="font-bold text-slate-100 group-hover:text-cyan-300 transition-colors">freeda-core-agent</h3>
                                    <span class="text-[10px] text-slate-400 font-mono">Public • Python</span>
                                </div>
                            </div>
                            <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 flex items-center gap-1">
                                <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse"></span> CI Passed
                            </span>
                        </div>
                        <p class="text-xs text-slate-400 line-clamp-2 mb-4">
                            Autonomous agent framework with local LLM integration and real-time desktop control.
                        </p>
                    </div>

                    <div>
                        <div class="flex items-center justify-between text-xs text-slate-400 font-mono border-t border-slate-800/80 pt-3 mb-3">
                            <span class="flex items-center gap-1 text-slate-300">
                                <i data-lucide="git-branch" class="w-3.5 h-3.5 text-purple-400"></i> main
                            </span>
                            <span class="flex items-center gap-3">
                                <span class="flex items-center gap-1 hover:text-amber-300 cursor-pointer"><i data-lucide="star" class="w-3.5 h-3.5 text-amber-400"></i> 142</span>
                                <span class="flex items-center gap-1 hover:text-cyan-300 cursor-pointer"><i data-lucide="git-fork" class="w-3.5 h-3.5 text-cyan-400"></i> 38</span>
                            </span>
                        </div>

                        <div class="p-2.5 rounded-xl bg-slate-900/60 border border-slate-800 text-[11px] text-slate-300 flex items-center justify-between">
                            <div class="truncate mr-2">
                                <span class="text-slate-500 font-mono">feat:</span> add streaming response handler
                            </div>
                            <span class="text-[10px] text-slate-500 whitespace-nowrap">2h ago</span>
                        </div>
                    </div>
                </div>

                <!-- Repo Card 2 -->
                <div class="glass-panel glass-panel-interactive rounded-2xl p-5 relative overflow-hidden flex flex-col justify-between group">
                    <div class="absolute top-0 right-0 w-24 h-24 bg-purple-500/5 rounded-bl-full pointer-events-none group-hover:bg-purple-500/10 transition-all"></div>
                    <div>
                        <div class="flex items-start justify-between mb-3">
                            <div class="flex items-center gap-2.5">
                                <div class="p-2 rounded-lg bg-purple-500/10 text-purple-300 border border-purple-500/20">
                                    <i data-lucide="layout" class="w-4 h-4"></i>
                                </div>
                                <div>
                                    <h3 class="font-bold text-slate-100 group-hover:text-purple-300 transition-colors">freeda-ui-widgets</h3>
                                    <span class="text-[10px] text-slate-400 font-mono">Public • TypeScript</span>
                                </div>
                            </div>
                            <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-cyan-500/10 text-cyan-400 border border-cyan-500/30 flex items-center gap-1">
                                <span class="w-1.5 h-1.5 rounded-full bg-cyan-400 animate-ping"></span> Building
                            </span>
                        </div>
                        <p class="text-xs text-slate-400 line-clamp-2 mb-4">
                            Futuristic desktop widgets & UI components tailored for Freeda OS glassmorphism look.
                        </p>
                    </div>

                    <div>
                        <div class="flex items-center justify-between text-xs text-slate-400 font-mono border-t border-slate-800/80 pt-3 mb-3">
                            <span class="flex items-center gap-1 text-slate-300">
                                <i data-lucide="git-branch" class="w-3.5 h-3.5 text-purple-400"></i> feature/github-widget
                            </span>
                            <span class="flex items-center gap-3">
                                <span class="flex items-center gap-1 hover:text-amber-300 cursor-pointer"><i data-lucide="star" class="w-3.5 h-3.5 text-amber-400"></i> 89</span>
                                <span class="flex items-center gap-1 hover:text-cyan-300 cursor-pointer"><i data-lucide="git-fork" class="w-3.5 h-3.5 text-cyan-400"></i> 12</span>
                            </span>
                        </div>

                        <div class="p-2.5 rounded-xl bg-slate-900/60 border border-slate-800 text-[11px] text-slate-300 flex items-center justify-between">
                            <div class="truncate mr-2">
                                <span class="text-slate-500 font-mono">style:</span> glow borders & glass panels
                            </div>
                            <span class="text-[10px] text-slate-500 whitespace-nowrap">45m ago</span>
                        </div>
                    </div>
                </div>

                <!-- Repo Card 3 -->
                <div class="glass-panel glass-panel-interactive rounded-2xl p-5 relative overflow-hidden flex flex-col justify-between group">
                    <div class="absolute top-0 right-0 w-24 h-24 bg-rose-500/5 rounded-bl-full pointer-events-none group-hover:bg-rose-500/10 transition-all"></div>
                    <div>
                        <div class="flex items-start justify-between mb-3">
                            <div class="flex items-center gap-2.5">
                                <div class="p-2 rounded-lg bg-blue-500/10 text-blue-300 border border-blue-500/20">
                                    <i data-lucide="server" class="w-4 h-4"></i>
                                </div>
                                <div>
                                    <h3 class="font-bold text-slate-100 group-hover:text-blue-300 transition-colors">freeda-ollama-bridge</h3>
                                    <span class="text-[10px] text-slate-400 font-mono">Private • Go</span>
                                </div>
                            </div>
                            <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-rose-500/10 text-rose-400 border border-rose-500/30 flex items-center gap-1">
                                <span class="w-1.5 h-1.5 rounded-full bg-rose-400"></span> CI Failed
                            </span>
                        </div>
                        <p class="text-xs text-slate-400 line-clamp-2 mb-4">
                            High-throughput local LLM inference proxy and token streaming adapter.
                        </p>
                    </div>

                    <div>
                        <div class="flex items-center justify-between text-xs text-slate-400 font-mono border-t border-slate-800/80 pt-3 mb-3">
                            <span class="flex items-center gap-1 text-slate-300">
                                <i data-lucide="git-branch" class="w-3.5 h-3.5 text-purple-400"></i> main
                            </span>
                            <span class="flex items-center gap-3">
                                <span class="flex items-center gap-1 hover:text-amber-300 cursor-pointer"><i data-lucide="star" class="w-3.5 h-3.5 text-amber-400"></i> 210</span>
                                <span class="flex items-center gap-1 hover:text-cyan-300 cursor-pointer"><i data-lucide="git-fork" class="w-3.5 h-3.5 text-cyan-400"></i> 64</span>
                            </span>
                        </div>

                        <div class="p-2.5 rounded-xl bg-slate-900/60 border border-slate-800 text-[11px] text-slate-300 flex items-center justify-between">
                            <div class="truncate mr-2">
                                <span class="text-slate-500 font-mono">fix:</span> handle socket timeout gracefully
                            </div>
                            <span class="text-[10px] text-slate-500 whitespace-nowrap">1d ago</span>
                        </div>
                    </div>
                </div>

            </div>
        </div>

        <!-- TAB CONTENT SECTION 2: PULL REQUESTS -->
        <div id="content-prs" class="tab-content hidden space-y-4">
            
            <!-- PR Filter Toolbar -->
            <div class="flex items-center justify-between bg-slate-900/40 p-3 rounded-xl border border-slate-800/80">
                <div class="flex items-center gap-2">
                    <span class="text-xs text-slate-400 font-medium">Filter:</span>
                    <button onclick="filterPRCategory('all')" class="pr-filter-btn px-2.5 py-1 rounded-lg text-xs bg-cyan-500/20 text-cyan-300 border border-cyan-500/30">All (5)</button>
                    <button onclick="filterPRCategory('open')" class="pr-filter-btn px-2.5 py-1 rounded-lg text-xs text-slate-400 hover:bg-slate-800">Open (3)</button>
                    <button onclick="filterPRCategory('review')" class="pr-filter-btn px-2.5 py-1 rounded-lg text-xs text-slate-400 hover:bg-slate-800">Needs Review (2)</button>
                </div>
                <div class="text-xs text-slate-400 font-mono hidden sm:block">
                    Showing 5 Active Pull Requests
                </div>
            </div>

            <div class="space-y-3" id="prList">
                
                <!-- PR Item 1 -->
                <div class="pr-card glass-panel glass-panel-interactive rounded-2xl p-4 flex flex-col md:flex-row items-start md:items-center justify-between gap-4" data-status="review">
                    <div class="flex items-start gap-3.5">
                        <div class="p-2.5 rounded-xl bg-purple-500/10 text-purple-400 border border-purple-500/20 mt-1 sm:mt-0">
                            <i data-lucide="git-pull-request" class="w-5 h-5"></i>
                        </div>
                        <div>
                            <div class="flex flex-wrap items-center gap-2 mb-1">
                                <span class="font-mono text-xs text-purple-400 font-semibold">#148</span>
                                <h4 class="font-bold text-slate-100 hover:text-cyan-300 cursor-pointer transition-colors">
                                    Pin toolchain and migrate Dev deployment to OIDC
                                </h4>
                                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-purple-500/10 text-purple-300 border border-purple-500/30">Review Requested</span>
                            </div>
                            <div class="flex flex-wrap items-center gap-3 text-xs text-slate-400 font-mono">
                                <span class="text-slate-300 flex items-center gap-1">
                                    <img src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=50" class="w-4 h-4 rounded-full"> Fred Omondi
                                </span>
                                <span>• Repo: <span class="text-cyan-400">freeda-core-agent</span></span>
                                <span>• +142 / -18 lines</span>
                                <span>• 2h ago</span>
                            </div>
                        </div>
                    </div>

                    <!-- Actions -->
                    <div class="flex items-center gap-2 w-full md:w-auto justify-end border-t md:border-t-0 border-slate-800/80 pt-3 md:pt-0">
                        <button onclick="reviewAction(148, 'Approved')" class="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 text-xs font-medium flex items-center gap-1.5 transition-all">
                            <i data-lucide="check" class="w-3.5 h-3.5"></i> Approve
                        </button>
                        <button onclick="reviewAction(148, 'Changes Requested')" class="px-3 py-1.5 rounded-xl bg-amber-500/10 hover:bg-amber-500/20 text-amber-400 border border-amber-500/30 text-xs font-medium flex items-center gap-1.5 transition-all">
                            <i data-lucide="message-square" class="w-3.5 h-3.5"></i> Request Changes
                        </button>
                        <button onclick="mergePR(148)" class="px-3 py-1.5 rounded-xl bg-gradient-to-r from-purple-500 to-indigo-600 hover:from-purple-400 hover:to-indigo-500 text-white text-xs font-medium flex items-center gap-1.5 shadow-neon-purple transition-all">
                            <i data-lucide="git-merge" class="w-3.5 h-3.5"></i> Merge
                        </button>
                    </div>
                </div>

                <!-- PR Item 2 -->
                <div class="pr-card glass-panel glass-panel-interactive rounded-2xl p-4 flex flex-col md:flex-row items-start md:items-center justify-between gap-4" data-status="open">
                    <div class="flex items-start gap-3.5">
                        <div class="p-2.5 rounded-xl bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 mt-1 sm:mt-0">
                            <i data-lucide="git-pull-request" class="w-5 h-5"></i>
                        </div>
                        <div>
                            <div class="flex flex-wrap items-center gap-2 mb-1">
                                <span class="font-mono text-xs text-cyan-400 font-semibold">#142</span>
                                <h4 class="font-bold text-slate-100 hover:text-cyan-300 cursor-pointer transition-colors">
                                    Rename grabtv-deployments to legacy/ layout
                                </h4>
                                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-cyan-500/10 text-cyan-300 border border-cyan-500/30">In Progress</span>
                            </div>
                            <div class="flex flex-wrap items-center gap-3 text-xs text-slate-400 font-mono">
                                <span class="text-slate-300 flex items-center gap-1">
                                    <img src="https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=50" class="w-4 h-4 rounded-full"> Sarah Jenkins
                                </span>
                                <span>• Repo: <span class="text-cyan-400">freeda-ui-widgets</span></span>
                                <span>• +88 / -92 lines</span>
                                <span>• 5h ago</span>
                            </div>
                        </div>
                    </div>

                    <!-- Actions -->
                    <div class="flex items-center gap-2 w-full md:w-auto justify-end border-t md:border-t-0 border-slate-800/80 pt-3 md:pt-0">
                        <button onclick="reviewAction(142, 'Approved')" class="px-3 py-1.5 rounded-xl bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 text-xs font-medium flex items-center gap-1.5 transition-all">
                            <i data-lucide="check" class="w-3.5 h-3.5"></i> Approve
                        </button>
                        <button onclick="mergePR(142)" class="px-3 py-1.5 rounded-xl bg-gradient-to-r from-purple-500 to-indigo-600 text-white text-xs font-medium flex items-center gap-1.5 shadow-neon-purple transition-all">
                            <i data-lucide="git-merge" class="w-3.5 h-3.5"></i> Merge
                        </button>
                    </div>
                </div>

                <!-- PR Item 3 -->
                <div class="pr-card glass-panel glass-panel-interactive rounded-2xl p-4 flex flex-col md:flex-row items-start md:items-center justify-between gap-4" data-status="review">
                    <div class="flex items-start gap-3.5">
                        <div class="p-2.5 rounded-xl bg-amber-500/10 text-amber-400 border border-amber-500/20 mt-1 sm:mt-0">
                            <i data-lucide="git-pull-request" class="w-5 h-5"></i>
                        </div>
                        <div>
                            <div class="flex flex-wrap items-center gap-2 mb-1">
                                <span class="font-mono text-xs text-amber-400 font-semibold">#139</span>
                                <h4 class="font-bold text-slate-100 hover:text-cyan-300 cursor-pointer transition-colors">
                                    Configure GitHub environments and rulesets for OIDC
                                </h4>
                                <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/10 text-amber-300 border border-amber-500/30">Draft</span>
                            </div>
                            <div class="flex flex-wrap items-center gap-3 text-xs text-slate-400 font-mono">
                                <span class="text-slate-300 flex items-center gap-1">
                                    <img src="https://images.unsplash.com/photo-1500648767791-00dcc994a43e?w=50" class="w-4 h-4 rounded-full"> David K.
                                </span>
                                <span>• Repo: <span class="text-cyan-400">freeda-ollama-bridge</span></span>
                                <span>• +310 / -4 lines</span>
                                <span>• 1d ago</span>
                            </div>
                        </div>
                    </div>

                    <!-- Actions -->
                    <div class="flex items-center gap-2 w-full md:w-auto justify-end border-t md:border-t-0 border-slate-800/80 pt-3 md:pt-0">
                        <button onclick="reviewAction(139, 'Commented')" class="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 text-xs font-medium flex items-center gap-1.5 transition-all">
                            <i data-lucide="message-square" class="w-3.5 h-3.5"></i> Comment
                        </button>
                    </div>
                </div>

            </div>
        </div>

        <!-- TAB CONTENT SECTION 3: ISSUES & KANBAN BOARD -->
        <div id="content-issues" class="tab-content hidden space-y-4">
            <div class="grid grid-cols-1 md:grid-cols-3 gap-4">
                
                <!-- Column 1: TODO -->
                <div class="glass-panel rounded-2xl p-4 border-slate-800 flex flex-col h-full">
                    <div class="flex items-center justify-between mb-3 pb-2 border-b border-slate-800/80">
                        <div class="flex items-center gap-2">
                            <span class="w-2.5 h-2.5 rounded-full bg-slate-400"></span>
                            <h3 class="font-bold text-xs uppercase tracking-wider text-slate-300">To Do</h3>
                        </div>
                        <span class="px-2 py-0.5 rounded-full text-[10px] bg-slate-800 text-slate-400 font-mono">2</span>
                    </div>

                    <div class="space-y-3 flex-1" id="col-todo">
                        <!-- Issue Card -->
                        <div class="glass-panel glass-panel-interactive rounded-xl p-3.5 border-slate-800 relative group cursor-grab">
                            <div class="flex items-center justify-between mb-2">
                                <span class="px-2 py-0.5 rounded text-[10px] font-bold bg-rose-500/10 text-rose-400 border border-rose-500/30">HIGH</span>
                                <span class="text-[10px] font-mono text-slate-500">GTV-88</span>
                            </div>
                            <h4 class="text-xs font-semibold text-slate-200 mb-2">Implement token rate limiting for Ollama API proxy</h4>
                            <div class="flex items-center justify-between text-[10px] text-slate-400 pt-2 border-t border-slate-800/60">
                                <span class="flex items-center gap-1"><i data-lucide="user" class="w-3 h-3 text-slate-500"></i> Alex Freeda</span>
                                <button onclick="moveIssue(this, 'in-progress')" class="hover:text-cyan-300 flex items-center gap-1">Start <i data-lucide="arrow-right" class="w-3 h-3"></i></button>
                            </div>
                        </div>

                        <!-- Issue Card -->
                        <div class="glass-panel glass-panel-interactive rounded-xl p-3.5 border-slate-800 relative group cursor-grab">
                            <div class="flex items-center justify-between mb-2">
                                <span class="px-2 py-0.5 rounded text-[10px] font-bold bg-amber-500/10 text-amber-400 border border-amber-500/30">MEDIUM</span>
                                <span class="text-[10px] font-mono text-slate-500">GTV-91</span>
                            </div>
                            <h4 class="text-xs font-semibold text-slate-200 mb-2">Add dark mode contrast adjustments for widgets</h4>
                            <div class="flex items-center justify-between text-[10px] text-slate-400 pt-2 border-t border-slate-800/60">
                                <span class="flex items-center gap-1"><i data-lucide="user" class="w-3 h-3 text-slate-500"></i> Sarah J.</span>
                                <button onclick="moveIssue(this, 'in-progress')" class="hover:text-cyan-300 flex items-center gap-1">Start <i data-lucide="arrow-right" class="w-3 h-3"></i></button>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Column 2: IN PROGRESS -->
                <div class="glass-panel rounded-2xl p-4 border-cyan-500/20 flex flex-col h-full">
                    <div class="flex items-center justify-between mb-3 pb-2 border-b border-slate-800/80">
                        <div class="flex items-center gap-2">
                            <span class="w-2.5 h-2.5 rounded-full bg-cyan-400 animate-pulse"></span>
                            <h3 class="font-bold text-xs uppercase tracking-wider text-cyan-300">In Progress</h3>
                        </div>
                        <span class="px-2 py-0.5 rounded-full text-[10px] bg-cyan-950/80 text-cyan-300 font-mono">1</span>
                    </div>

                    <div class="space-y-3 flex-1" id="col-in-progress">
                        <!-- Issue Card -->
                        <div class="glass-panel glass-panel-interactive rounded-xl p-3.5 border-cyan-500/30 relative group cursor-grab shadow-sm">
                            <div class="flex items-center justify-between mb-2">
                                <span class="px-2 py-0.5 rounded text-[10px] font-bold bg-cyan-500/10 text-cyan-300 border border-cyan-500/30">IN PROGRESS</span>
                                <span class="text-[10px] font-mono text-cyan-400">GTV-20</span>
                            </div>
                            <h4 class="text-xs font-semibold text-slate-100 mb-2">GitHub Manager Widget redesign with neon glowing UI</h4>
                            <div class="flex items-center justify-between text-[10px] text-slate-400 pt-2 border-t border-slate-800/60">
                                <span class="flex items-center gap-1 text-slate-300"><i data-lucide="user" class="w-3 h-3 text-cyan-400"></i> Alex Freeda</span>
                                <button onclick="moveIssue(this, 'done')" class="hover:text-emerald-400 flex items-center gap-1">Complete <i data-lucide="check-circle" class="w-3 h-3"></i></button>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Column 3: DONE -->
                <div class="glass-panel rounded-2xl p-4 border-emerald-500/20 flex flex-col h-full">
                    <div class="flex items-center justify-between mb-3 pb-2 border-b border-slate-800/80">
                        <div class="flex items-center gap-2">
                            <span class="w-2.5 h-2.5 rounded-full bg-emerald-400"></span>
                            <h3 class="font-bold text-xs uppercase tracking-wider text-emerald-400">Done</h3>
                        </div>
                        <span class="px-2 py-0.5 rounded-full text-[10px] bg-emerald-950/80 text-emerald-300 font-mono">2</span>
                    </div>

                    <div class="space-y-3 flex-1" id="col-done">
                        <!-- Issue Card -->
                        <div class="glass-panel rounded-xl p-3.5 border-emerald-500/20 opacity-75 relative group">
                            <div class="flex items-center justify-between mb-2">
                                <span class="px-2 py-0.5 rounded text-[10px] font-bold bg-emerald-500/10 text-emerald-400 border border-emerald-500/30">COMPLETED</span>
                                <span class="text-[10px] font-mono text-slate-500">GTV-18</span>
                            </div>
                            <h4 class="text-xs font-semibold text-slate-300 line-through mb-2">Setup GitHub OAuth authentication scope</h4>
                            <div class="flex items-center justify-between text-[10px] text-slate-400 pt-2 border-t border-slate-800/60">
                                <span class="flex items-center gap-1"><i data-lucide="check-circle-2" class="w-3 h-3 text-emerald-400"></i> Closed</span>
                                <span class="text-[10px] text-slate-500">Yesterday</span>
                            </div>
                        </div>
                    </div>
                </div>

            </div>
        </div>

    </div>

    <!-- CREATE PULL REQUEST MODAL -->
    <div id="createPrModal" class="fixed inset-0 bg-slate-950/80 backdrop-blur-md z-50 flex items-center justify-center p-4 hidden transition-opacity duration-300 opacity-0">
        <div class="glass-panel max-w-lg w-full rounded-2xl p-6 border-cyan-500/30 shadow-neon-cyan relative transform transition-transform duration-300 scale-95" id="modalCard">
            <!-- Modal Header -->
            <div class="flex items-center justify-between pb-4 mb-4 border-b border-slate-800">
                <div class="flex items-center gap-2">
                    <div class="p-2 rounded-lg bg-cyan-500/10 text-cyan-300 border border-cyan-500/20">
                        <i data-lucide="git-pull-request" class="w-5 h-5"></i>
                    </div>
                    <h3 class="text-lg font-bold text-slate-100">Create New Pull Request</h3>
                </div>
                <button onclick="closeCreatePRModal()" class="text-slate-400 hover:text-slate-200 p-1 rounded-lg hover:bg-slate-800">
                    <i data-lucide="x" class="w-5 h-5"></i>
                </button>
            </div>

            <!-- Form -->
            <form id="prForm" onsubmit="handlePRSubmit(event)" class="space-y-4">
                <div>
                    <label class="block text-xs font-medium text-slate-300 mb-1">Target Repository</label>
                    <select id="prRepo" class="w-full bg-slate-900 border border-slate-700 rounded-xl p-2.5 text-xs text-slate-200 focus:border-cyan-400 focus:outline-none">
                        <option value="freeda-core-agent">freeda-core-agent</option>
                        <option value="freeda-ui-widgets">freeda-ui-widgets</option>
                        <option value="freeda-ollama-bridge">freeda-ollama-bridge</option>
                    </select>
                </div>

                <div>
                    <label class="block text-xs font-medium text-slate-300 mb-1">PR Title</label>
                    <input type="text" id="prTitle" required placeholder="e.g. feat: add glassy toast notifications" class="w-full bg-slate-900 border border-slate-700 rounded-xl p-2.5 text-xs text-slate-200 focus:border-cyan-400 focus:outline-none">
                </div>

                <div class="grid grid-cols-2 gap-3">
                    <div>
                        <label class="block text-xs font-medium text-slate-300 mb-1">Base Branch</label>
                        <input type="text" value="main" readonly class="w-full bg-slate-950 border border-slate-800 rounded-xl p-2.5 text-xs text-slate-400 font-mono">
                    </div>
                    <div>
                        <label class="block text-xs font-medium text-slate-300 mb-1">Compare Branch</label>
                        <input type="text" id="prBranch" required placeholder="feature/new-widget" class="w-full bg-slate-900 border border-slate-700 rounded-xl p-2.5 text-xs text-slate-200 font-mono focus:border-cyan-400 focus:outline-none">
                    </div>
                </div>

                <div>
                    <label class="block text-xs font-medium text-slate-300 mb-1">Description</label>
                    <textarea id="prDesc" rows="3" placeholder="Summary of changes and tests..." class="w-full bg-slate-900 border border-slate-700 rounded-xl p-2.5 text-xs text-slate-200 focus:border-cyan-400 focus:outline-none resize-none"></textarea>
                </div>

                <div class="flex items-center justify-end gap-3 pt-3 border-t border-slate-800">
                    <button type="button" onclick="closeCreatePRModal()" class="px-4 py-2 rounded-xl text-xs text-slate-400 hover:text-slate-200">Cancel</button>
                    <button type="submit" class="px-5 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-slate-950 font-bold text-xs shadow-neon-cyan transition-all">
                        Submit Pull Request
                    </button>
                </div>
            </form>
        </div>
    </div>

    <!-- NOTIFICATION TOAST CONTAINER -->
    <div id="toastContainer" class="fixed bottom-5 right-5 z-50 space-y-2 pointer-events-none"></div>

    <script>
        // Initialize Lucide Icons
        lucide.createIcons();

        // TAB SWITCHING LOGIC
        function switchTab(tabName) {
            // Hide all tab contents
            document.querySelectorAll('.tab-content').forEach(el => el.classList.add('hidden'));
            
            // Remove active styles from all buttons
            document.querySelectorAll('.tab-btn').forEach(btn => {
                btn.className = 'tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2';
            });

            // Show target content
            const targetContent = document.getElementById(`content-${tabName}`);
            if (targetContent) targetContent.classList.remove('hidden');

            // Highlight active button
            const activeBtn = document.getElementById(`tab-${tabName}`);
            if (activeBtn) {
                activeBtn.className = 'tab-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-cyan-300 bg-slate-800 border border-cyan-500/30 transition-all flex items-center justify-center gap-2 shadow-sm';
            }
        }

        // FLOATING COMPACT WIDGET MODE TOGGLE
        let isWidgetMode = false;
        function toggleWidgetMode() {
            const container = document.getElementById('appContainer');
            const widgetText = document.getElementById('widgetText');
            const widgetIcon = document.getElementById('widgetIcon');

            isWidgetMode = !isWidgetMode;

            if (isWidgetMode) {
                container.classList.add('max-w-xl', 'scale-95');
                container.classList.remove('max-w-7xl');
                widgetText.innerText = "Expand View";
                showToast("Switched to Compact Desktop Overlay Mode", "info");
            } else {
                container.classList.remove('max-w-xl', 'scale-95');
                container.classList.add('max-w-7xl');
                widgetText.innerText = "Compact Mode";
                showToast("Restored Full Dashboard View", "info");
            }
        }

        // LIVE SYNC ANIMATION SIMULATION
        function triggerLiveSync() {
            const syncIcon = document.getElementById('syncIcon');
            const syncText = document.getElementById('syncText');

            syncIcon.classList.add('animate-spin', 'text-cyan-400');
            syncText.innerText = "Syncing...";

            setTimeout(() => {
                syncIcon.classList.remove('animate-spin', 'text-cyan-400');
                syncText.innerText = "Sync Data";
                showToast("GitHub sync complete. All repositories up to date.", "success");
            }, 1200);
        }

        // REVIEW ACTION (Approve / Request Changes)
        function reviewAction(prNumber, actionType) {
            showToast(`PR #${prNumber} marked as ${actionType}`, "purple");
        }

        // MERGE PR ACTION
        function mergePR(prNumber) {
            const prList = document.getElementById('prList');
            showToast(`Pull Request #${prNumber} successfully merged into main!`, "success");
            
            // Update Stat Count
            const statPRs = document.getElementById('statOpenPRs');
            if (statPRs) {
                let count = parseInt(statPRs.innerText) || 5;
                if (count > 0) statPRs.innerText = count - 1;
            }
        }

        // PR FILTER CATEGORY TOGGLE
        function filterPRCategory(category) {
            const prCards = document.querySelectorAll('.pr-card');
            prCards.forEach(card => {
                if (category === 'all') {
                    card.classList.remove('hidden');
                } else if (category === 'open' && card.dataset.status === 'open') {
                    card.classList.remove('hidden');
                } else if (category === 'review' && card.dataset.status === 'review') {
                    card.classList.remove('hidden');
                } else {
                    card.classList.add('hidden');
                }
            });
        }

        // KANBAN MOVE ISSUE LOGIC
        function moveIssue(btnElement, targetCol) {
            const card = btnElement.closest('.glass-panel');
            if (targetCol === 'in-progress') {
                document.getElementById('col-in-progress').appendChild(card);
                btnElement.outerHTML = `<button onclick="moveIssue(this, 'done')" class="hover:text-emerald-400 flex items-center gap-1">Complete <i data-lucide="check-circle" class="w-3 h-3"></i></button>`;
                showToast("Issue moved to In Progress", "info");
            } else if (targetCol === 'done') {
                document.getElementById('col-done').appendChild(card);
                card.classList.add('opacity-75');
                btnElement.outerHTML = `<span class="text-[10px] text-emerald-400 font-semibold">Done</span>`;
                showToast("Issue marked as Complete", "success");
            }
            lucide.createIcons();
        }

        // CREATE PR MODAL LOGIC
        function openCreatePRModal() {
            const modal = document.getElementById('createPrModal');
            const modalCard = document.getElementById('modalCard');
            modal.classList.remove('hidden');
            setTimeout(() => {
                modal.classList.remove('opacity-0');
                modalCard.classList.remove('scale-95');
                modalCard.classList.add('scale-100');
            }, 10);
        }

        function closeCreatePRModal() {
            const modal = document.getElementById('createPrModal');
            const modalCard = document.getElementById('modalCard');
            modal.classList.add('opacity-0');
            modalCard.classList.remove('scale-100');
            modalCard.classList.add('scale-95');
            setTimeout(() => {
                modal.classList.add('hidden');
            }, 300);
        }

        function handlePRSubmit(e) {
            e.preventDefault();
            const title = document.getElementById('prTitle').value;
            const repo = document.getElementById('prRepo').value;
            
            closeCreatePRModal();
            showToast(`Created PR: "${title}" in ${repo}`, "success");
            
            // Increment stat
            const statPRs = document.getElementById('statOpenPRs');
            if (statPRs) {
                let count = parseInt(statPRs.innerText) || 5;
                statPRs.innerText = count + 1;
            }

            // Reset form
            document.getElementById('prForm').reset();
        }

        // SEARCH FILTER FUNCTION
        function filterItems() {
            const query = document.getElementById('searchInput').value.toLowerCase();
            
            // Filter Repos
            document.querySelectorAll('#repoGrid > div').forEach(card => {
                const text = card.innerText.toLowerCase();
                if (text.includes(query)) {
                    card.classList.remove('hidden');
                } else {
                    card.classList.add('hidden');
                }
            });

            // Filter PRs
            document.querySelectorAll('.pr-card').forEach(card => {
                const text = card.innerText.toLowerCase();
                if (text.includes(query)) {
                    card.classList.remove('hidden');
                } else {
                    card.classList.add('hidden');
                }
            });
        }

        // TOAST NOTIFICATION UTILITY
        function showToast(message, type = "info") {
            const toastContainer = document.getElementById('toastContainer');
            const toast = document.createElement('div');
            toast.className = `glass-panel pointer-events-auto px-4 py-3 rounded-xl border text-xs font-medium flex items-center gap-2.5 shadow-lg transform transition-all duration-300 translate-y-4 opacity-0`;
            
            let borderColor = "border-cyan-500/40";
            let icon = "info";
            let iconColor = "text-cyan-400";

            if (type === "success") {
                borderColor = "border-emerald-500/40";
                icon = "check-circle-2";
                iconColor = "text-emerald-400";
            } else if (type === "purple") {
                borderColor = "border-purple-500/40";
                icon = "sparkles";
                iconColor = "text-purple-400";
            }

            toast.classList.add(borderColor);
            toast.innerHTML = `<i data-lucide="${icon}" class="w-4 h-4 ${iconColor}"></i> <span class="text-slate-100">${message}</span>`;
            
            toastContainer.appendChild(toast);
            lucide.createIcons();

            setTimeout(() => {
                toast.classList.remove('translate-y-4', 'opacity-0');
            }, 10);

            setTimeout(() => {
                toast.classList.add('translate-y-4', 'opacity-0');
                setTimeout(() => toast.remove(), 300);
            }, 3500);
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
