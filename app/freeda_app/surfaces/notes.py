from __future__ import annotations

import sys

import webview

PAGE = r"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Freeda Notes Manager</title>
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

        .glow-orb {
            background: radial-gradient(circle, rgba(0,243,255,0.4) 0%, rgba(59,130,246,0.1) 60%, transparent 100%);
            filter: blur(8px);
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
            <div class="absolute -bottom-12 -right-12 w-40 h-40 bg-purple-500/15 rounded-full blur-3xl pointer-events-none"></div>

            <div class="flex flex-col lg:flex-row items-center justify-between gap-4 relative z-10">
                
                <!-- Title & Status -->
                <div class="flex items-center gap-4 w-full lg:w-auto justify-between lg:justify-start">
                    <div class="flex items-center gap-3">
                        <div class="relative flex items-center justify-center w-12 h-12 rounded-xl bg-gradient-to-br from-cyan-500/20 to-purple-600/20 border border-cyan-400/40 shadow-neon-cyan">
                            <i data-lucide="sticky-note" class="w-7 h-7 text-cyan-300"></i>
                            <span class="absolute -bottom-1 -right-1 flex h-3.5 w-3.5">
                                <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                                <span class="relative inline-flex rounded-full h-3.5 w-3.5 bg-emerald-500 border-2 border-slate-900"></span>
                            </span>
                        </div>
                        <div>
                            <div class="flex items-center gap-2">
                                <h1 class="text-xl sm:text-2xl font-bold bg-gradient-to-r from-cyan-300 via-sky-100 to-purple-300 bg-clip-text text-transparent tracking-wide">
                                    Freeda Notes
                                </h1>
                                <span class="px-2 py-0.5 text-xs font-mono rounded-full bg-cyan-950/80 border border-cyan-500/30 text-cyan-300">v2.4</span>
                            </div>
                            <p class="text-xs text-slate-400 flex items-center gap-1.5 mt-0.5">
                                <span class="inline-block w-2 h-2 rounded-full bg-cyan-400 animate-pulse"></span>
                                Synchronized with <span class="text-slate-300 font-mono">Freeda OS Cloud</span>
                            </p>
                        </div>
                    </div>
                </div>

                <!-- Quick Stats Row -->
                <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 w-full lg:w-auto">
                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-cyan-500/15">
                        <div class="p-2 rounded-lg bg-cyan-500/10 text-cyan-400">
                            <i data-lucide="file-text" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Total Notes</div>
                            <div class="text-lg font-bold text-slate-100 font-mono" id="statTotalNotes">12</div>
                        </div>
                    </div>

                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-purple-500/15">
                        <div class="p-2 rounded-lg bg-purple-500/10 text-purple-400">
                            <i data-lucide="check-square" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Checklists</div>
                            <div class="text-lg font-bold text-slate-100 font-mono">5</div>
                        </div>
                    </div>

                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-amber-500/15">
                        <div class="p-2 rounded-lg bg-amber-500/10 text-amber-400">
                            <i data-lucide="pin" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Pinned</div>
                            <div class="text-lg font-bold text-slate-100 font-mono">3</div>
                        </div>
                    </div>

                    <div class="glass-panel rounded-xl p-2.5 px-3.5 flex items-center gap-3 border-emerald-500/15">
                        <div class="p-2 rounded-lg bg-emerald-500/10 text-emerald-400">
                            <i data-lucide="hard-drive" class="w-4 h-4"></i>
                        </div>
                        <div>
                            <div class="text-xs text-slate-400 font-medium">Local Sync</div>
                            <div class="text-xs font-bold text-emerald-400 flex items-center gap-1 mt-0.5">
                                <i data-lucide="check-circle-2" class="w-3.5 h-3.5"></i> Active
                            </div>
                        </div>
                    </div>
                </div>

                <!-- Profile & Controls -->
                <div class="flex items-center gap-3 w-full lg:w-auto justify-end border-t lg:border-t-0 border-slate-800/80 pt-3 lg:pt-0">
                    <button id="syncBtn" onclick="triggerLiveSync()" class="px-3.5 py-2 rounded-xl glass-panel text-xs font-medium text-cyan-300 hover:text-white border-cyan-500/30 hover:border-cyan-400 flex items-center gap-2 transition-all">
                        <i data-lucide="refresh-cw" id="syncIcon" class="w-3.5 h-3.5"></i>
                        <span id="syncText">Sync Notes</span>
                    </button>

                    <div class="flex items-center gap-2 pl-2 border-l border-slate-700/50">
                        <img src="https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=100&auto=format&fit=crop&q=80" alt="Avatar" class="w-9 h-9 rounded-full ring-2 ring-cyan-400/50 object-cover">
                        <div class="hidden sm:block text-left text-xs">
                            <div class="font-semibold text-slate-200">Alex Freeda</div>
                            <div class="text-slate-400 text-[10px]">Note Author</div>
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
                <input type="text" id="searchInput" onkeyup="filterNotes()" placeholder="Search notes, checklists, ideas..." class="w-full bg-slate-900/60 border border-slate-700/60 rounded-xl pl-10 pr-4 py-2 text-xs text-slate-200 focus:outline-none focus:border-cyan-400 focus:ring-1 focus:ring-cyan-400 transition-all placeholder:text-slate-500">
            </div>

            <!-- Category / Filter Navigation -->
            <div class="flex items-center p-1 bg-slate-900/80 rounded-xl border border-slate-800/80 w-full sm:w-auto overflow-x-auto">
                <button id="filter-all" onclick="setFilter('all')" class="filter-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-cyan-300 bg-slate-800 border border-cyan-500/30 transition-all flex items-center justify-center gap-2 shadow-sm">
                    <i data-lucide="grid" class="w-3.5 h-3.5"></i>
                    All Notes
                </button>
                <button id="filter-checklists" onclick="setFilter('checklists')" class="filter-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="check-square" class="w-3.5 h-3.5"></i>
                    Checklists
                </button>
                <button id="filter-meetings" onclick="setFilter('meetings')" class="filter-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="clock" class="w-3.5 h-3.5"></i>
                    Meetings
                </button>
                <button id="filter-ideas" onclick="setFilter('ideas')" class="filter-btn flex-1 sm:flex-none px-4 py-1.5 rounded-lg text-xs font-medium text-slate-400 hover:text-slate-200 transition-all flex items-center justify-center gap-2">
                    <i data-lucide="lightbulb" class="w-3.5 h-3.5"></i>
                    Ideas
                </button>
            </div>

            <!-- Create Action Trigger -->
            <button onclick="createNewNote()" class="w-full sm:w-auto px-4 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-slate-950 font-semibold text-xs flex items-center justify-center gap-2 shadow-neon-cyan transition-all transform hover:-translate-y-0.5 active:translate-y-0">
                <i data-lucide="plus" class="w-4 h-4 stroke-[3]"></i>
                New Note +
            </button>
        </div>

        <!-- MAIN LAYOUT: NOTES GRID + WIDGET PREVIEW SIDEBAR -->
        <div class="grid grid-cols-1 lg:grid-cols-3 gap-6">
            
            <!-- LEFT 2 COLUMNS: EDITABLE NOTES GRID -->
            <div class="lg:col-span-2 space-y-4">
                
                <!-- Active Editor Box -->
                <div class="glass-panel rounded-2xl p-4 border-cyan-500/20 relative space-y-3">
                    <div class="flex items-center justify-between">
                        <input type="text" id="newNoteTitle" placeholder="Title for new quick note..." class="bg-transparent text-sm font-bold text-slate-100 placeholder:text-slate-500 focus:outline-none w-full mr-2">
                        <select id="newNoteCategory" class="bg-slate-900 border border-slate-700 text-xs text-cyan-300 rounded-lg px-2.5 py-1 focus:outline-none">
                            <option value="Checklist">Checklist</option>
                            <option value="Meeting">Meeting</option>
                            <option value="Idea">Idea</option>
                        </select>
                    </div>
                    <textarea id="newNoteContent" rows="3" placeholder="Type your note content or checklist items here..." class="w-full bg-slate-900/60 border border-slate-800 rounded-xl p-3 text-xs text-slate-200 focus:outline-none focus:border-cyan-400 transition-all placeholder:text-slate-500 resize-none"></textarea>
                    <div class="flex items-center justify-between pt-1">
                        <div class="flex items-center gap-2 text-slate-400 text-xs">
                            <i data-lucide="sparkles" class="w-4 h-4 text-cyan-400"></i>
                            <span class="text-[11px]">Freeda AI will format tags automatically</span>
                        </div>
                        <button onclick="saveQuickNote()" class="px-3.5 py-1.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-bold text-xs shadow-neon-cyan transition-all">
                            Save Note
                        </button>
                    </div>
                </div>

                <!-- Notes Dynamic Container -->
                <div class="grid grid-cols-1 md:grid-cols-2 gap-4" id="notesGrid">
                    
                    <!-- Note Card 1 (Checklist - Groceries) -->
                    <div class="note-card glass-panel glass-panel-interactive rounded-2xl p-5 flex flex-col justify-between relative group" data-category="checklists">
                        <div>
                            <div class="flex items-start justify-between mb-3">
                                <div class="flex items-center gap-2">
                                    <div class="p-1.5 rounded-lg bg-cyan-500/10 text-cyan-300 border border-cyan-500/20">
                                        <i data-lucide="shopping-cart" class="w-4 h-4"></i>
                                    </div>
                                    <h3 class="font-bold text-slate-100 text-sm group-hover:text-cyan-300 transition-colors">Groceries</h3>
                                </div>
                                <i data-lucide="pin" class="w-4 h-4 text-amber-400 fill-amber-400/20 cursor-pointer"></i>
                            </div>
                            
                            <div class="space-y-2 my-3">
                                <label class="flex items-center gap-2.5 text-xs text-slate-200 cursor-pointer hover:text-cyan-300 transition-colors">
                                    <input type="checkbox" checked onclick="toggleCheck(this)" class="rounded bg-slate-900 border-slate-700 text-cyan-500 focus:ring-0">
                                    <span class="line-through text-slate-400">Milk</span>
                                </label>
                                <label class="flex items-center gap-2.5 text-xs text-slate-200 cursor-pointer hover:text-cyan-300 transition-colors">
                                    <input type="checkbox" checked onclick="toggleCheck(this)" class="rounded bg-slate-900 border-slate-700 text-cyan-500 focus:ring-0">
                                    <span class="line-through text-slate-400">Eggs</span>
                                </label>
                                <label class="flex items-center gap-2.5 text-xs text-slate-200 cursor-pointer hover:text-cyan-300 transition-colors">
                                    <input type="checkbox" onclick="toggleCheck(this)" class="rounded bg-slate-900 border-slate-700 text-cyan-500 focus:ring-0">
                                    <span>Coffee</span>
                                </label>
                            </div>
                        </div>

                        <div class="flex items-center justify-between border-t border-slate-800/80 pt-3 text-[10px] text-slate-400 font-mono">
                            <span>10:30 AM</span>
                            <span class="px-2 py-0.5 rounded bg-cyan-950/80 text-cyan-300 border border-cyan-500/20">Checklist</span>
                        </div>
                    </div>

                    <!-- Note Card 2 (Meeting) -->
                    <div class="note-card glass-panel glass-panel-interactive rounded-2xl p-5 flex flex-col justify-between relative group" data-category="meetings">
                        <div>
                            <div class="flex items-start justify-between mb-3">
                                <div class="flex items-center gap-2">
                                    <div class="p-1.5 rounded-lg bg-purple-500/10 text-purple-300 border border-purple-500/20">
                                        <i data-lucide="clock" class="w-4 h-4"></i>
                                    </div>
                                    <h3 class="font-bold text-slate-100 text-sm group-hover:text-purple-300 transition-colors">Meeting tomorrow</h3>
                                </div>
                                <i data-lucide="pin" class="w-4 h-4 text-amber-400 fill-amber-400/20 cursor-pointer"></i>
                            </div>
                            
                            <p class="text-xs text-slate-300 mb-4 leading-relaxed">
                                10 AM w/ Team. Agenda: Sync on release candidate build & review upcoming sprint goals.
                            </p>
                        </div>

                        <div class="flex items-center justify-between border-t border-slate-800/80 pt-3 text-[10px] text-slate-400 font-mono">
                            <span>Yesterday</span>
                            <span class="px-2 py-0.5 rounded bg-purple-950/80 text-purple-300 border border-purple-500/20">Meeting</span>
                        </div>
                    </div>

                    <!-- Note Card 3 (Ideas) -->
                    <div class="note-card glass-panel glass-panel-interactive rounded-2xl p-5 flex flex-col justify-between relative group" data-category="ideas">
                        <div>
                            <div class="flex items-start justify-between mb-3">
                                <div class="flex items-center gap-2">
                                    <div class="p-1.5 rounded-lg bg-amber-500/10 text-amber-300 border border-amber-500/20">
                                        <i data-lucide="lightbulb" class="w-4 h-4"></i>
                                    </div>
                                    <h3 class="font-bold text-slate-100 text-sm group-hover:text-amber-300 transition-colors">Ideas</h3>
                                </div>
                                <i data-lucide="pin" class="w-4 h-4 text-slate-600 hover:text-amber-400 cursor-pointer"></i>
                            </div>
                            
                            <p class="text-xs text-slate-300 mb-4 leading-relaxed">
                                New project scope... Integration with local Llama model and dynamic context streaming widgets.
                            </p>
                        </div>

                        <div class="flex items-center justify-between border-t border-slate-800/80 pt-3 text-[10px] text-slate-400 font-mono">
                            <span>2 days ago</span>
                            <span class="px-2 py-0.5 rounded bg-amber-950/80 text-amber-300 border border-amber-500/20">Idea</span>
                        </div>
                    </div>

                    <!-- Note Card 4 (TechCrunch Research) -->
                    <div class="note-card glass-panel glass-panel-interactive rounded-2xl p-5 flex flex-col justify-between relative group" data-category="meetings">
                        <div>
                            <div class="flex items-start justify-between mb-3">
                                <div class="flex items-center gap-2">
                                    <div class="p-1.5 rounded-lg bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                                        <i data-lucide="book-open" class="w-4 h-4"></i>
                                    </div>
                                    <h3 class="font-bold text-slate-100 text-sm group-hover:text-emerald-300 transition-colors">TechCrunch research</h3>
                                </div>
                                <i data-lucide="pin" class="w-4 h-4 text-slate-600 hover:text-amber-400 cursor-pointer"></i>
                            </div>
                            
                            <div class="text-xs text-slate-300 space-y-1 mb-4">
                                <div>- Verify local Llama endpoint.</div>
                                <div>- Review recent TechCrunch API updates.</div>
                                <div>- Note: Kenyan Ebola case, follow-up.</div>
                            </div>
                        </div>

                        <div class="flex items-center justify-between border-t border-slate-800/80 pt-3 text-[10px] text-slate-400 font-mono">
                            <span>10:38 AM</span>
                            <span class="px-2 py-0.5 rounded bg-emerald-950/80 text-emerald-300 border border-emerald-500/20">Research</span>
                        </div>
                    </div>

                </div>
            </div>

            <!-- RIGHT COLUMN: DESKTOP WIDGET SIMULATION -->
            <div class="space-y-4">
                <div class="glass-panel rounded-2xl p-4 border-cyan-500/30 relative overflow-hidden shadow-neon-cyan">
                    
                    <!-- Header Bar of Widget -->
                    <div class="flex items-center justify-between pb-3 border-b border-slate-800/80">
                        <div class="flex items-center gap-2">
                            <i data-lucide="file-text" class="w-4 h-4 text-cyan-400"></i>
                            <span class="font-bold text-xs tracking-wider text-slate-100 uppercase">Notes Widget Preview</span>
                        </div>
                        <button onclick="showToast('Widget docked to Freeda OS desktop!')" class="p-1 rounded bg-slate-800 text-slate-400 hover:text-cyan-300">
                            <i data-lucide="x" class="w-3.5 h-3.5"></i>
                        </button>
                    </div>

                    <!-- Glowing Animated Visual (Matching Desktop Visual in Screenshot) -->
                    <div class="my-4 relative h-32 rounded-xl bg-slate-950/70 border border-cyan-500/20 flex items-center justify-center overflow-hidden">
                        <div class="absolute inset-0 bg-[radial-gradient(circle_at_30%_50%,rgba(0,243,255,0.15),transparent_70%)]"></div>
                        <div class="relative z-10 flex items-center gap-6">
                            <!-- Glowing Orb Graphic -->
                            <div class="relative w-16 h-16 rounded-full flex items-center justify-center border border-cyan-400/40 shadow-neon-cyan bg-cyan-950/30">
                                <i data-lucide="globe" class="w-8 h-8 text-cyan-300 animate-spin-slow"></i>
                                <div class="absolute inset-0 rounded-full glow-orb animate-pulse"></div>
                            </div>
                            <!-- Energy Ray lines -->
                            <div class="space-y-1.5">
                                <div class="w-20 h-1 rounded bg-gradient-to-r from-cyan-400 to-transparent"></div>
                                <div class="w-14 h-1 rounded bg-gradient-to-r from-purple-400 to-transparent"></div>
                                <div class="w-24 h-1 rounded bg-gradient-to-r from-blue-400 to-transparent"></div>
                            </div>
                        </div>
                    </div>

                    <!-- Compact Notes List matching desktop overlay -->
                    <div class="space-y-2.5 mb-4" id="compactWidgetList">
                        
                        <div class="p-3 rounded-xl bg-slate-900/80 border border-cyan-500/20 space-y-1.5 hover:border-cyan-400/50 transition-all cursor-pointer">
                            <div class="flex items-center gap-2 text-xs font-semibold text-slate-100">
                                <i data-lucide="check-square" class="w-3.5 h-3.5 text-cyan-400"></i>
                                Groceries
                            </div>
                            <div class="text-[11px] text-slate-400 pl-5">
                                Milk, eggs, coffee
                            </div>
                        </div>

                        <div class="p-3 rounded-xl bg-slate-900/80 border border-cyan-500/20 space-y-1.5 hover:border-cyan-400/50 transition-all cursor-pointer">
                            <div class="flex items-center gap-2 text-xs font-semibold text-slate-100">
                                <i data-lucide="clock" class="w-3.5 h-3.5 text-purple-400"></i>
                                Meeting tomorrow
                            </div>
                            <div class="text-[11px] text-slate-400 pl-5">
                                10AM w/ Team
                            </div>
                        </div>

                        <div class="p-3 rounded-xl bg-slate-900/80 border border-cyan-500/20 space-y-1.5 hover:border-cyan-400/50 transition-all cursor-pointer">
                            <div class="flex items-center gap-2 text-xs font-semibold text-slate-100">
                                <i data-lucide="lightbulb" class="w-3.5 h-3.5 text-amber-400"></i>
                                Ideas
                            </div>
                            <div class="text-[11px] text-slate-400 pl-5">
                                New project scope...
                            </div>
                        </div>

                    </div>

                    <!-- Widget Quick Add Action button -->
                    <button onclick="createNewNote()" class="w-full py-2.5 rounded-xl bg-cyan-400 hover:bg-cyan-300 text-slate-950 font-bold text-xs flex items-center justify-center gap-2 shadow-neon-cyan transition-all">
                        New Note +
                    </button>

                </div>
            </div>

        </div>

    </div>

    <!-- JAVASCRIPT LOGIC -->
    <script>
        // Initialize Icons
        lucide.createIcons();

        // Sync Simulation
        function triggerLiveSync() {
            const btn = document.getElementById('syncBtn');
            const icon = document.getElementById('syncIcon');
            const text = document.getElementById('syncText');

            icon.classList.add('animate-spin');
            text.innerText = 'Syncing...';

            setTimeout(() => {
                icon.classList.remove('animate-spin');
                text.innerText = 'Sync Notes';
                showToast('Notes synchronized with Freeda Desktop Widget!');
            }, 1000);
        }

        // Search Filter
        function filterNotes() {
            const query = document.getElementById('searchInput').value.toLowerCase();
            document.querySelectorAll('.note-card').forEach(card => {
                const text = card.innerText.toLowerCase();
                if (text.includes(query)) {
                    card.classList.remove('hidden');
                } else {
                    card.classList.add('hidden');
                }
            });
        }

        // Category Switcher
        function setFilter(cat) {
            document.querySelectorAll('.filter-btn').forEach(btn => {
                btn.classList.remove('text-cyan-300', 'bg-slate-800', 'border', 'border-cyan-500/30', 'shadow-sm');
                btn.classList.add('text-slate-400');
            });

            const activeBtn = document.getElementById('filter-' + cat);
            activeBtn.classList.remove('text-slate-400');
            activeBtn.classList.add('text-cyan-300', 'bg-slate-800', 'border', 'border-cyan-500/30', 'shadow-sm');

            document.querySelectorAll('.note-card').forEach(card => {
                if (cat === 'all' || card.dataset.category === cat) {
                    card.classList.remove('hidden');
                } else {
                    card.classList.add('hidden');
                }
            });
        }

        // Save Note Functionality
        function saveQuickNote() {
            const title = document.getElementById('newNoteTitle').value.trim();
            const content = document.getElementById('newNoteContent').value.trim();
            const category = document.getElementById('newNoteCategory').value;

            if (!title) {
                showToast('Please enter a note title!');
                return;
            }

            const grid = document.getElementById('notesGrid');
            const newCard = document.createElement('div');
            newCard.className = 'note-card glass-panel glass-panel-interactive rounded-2xl p-5 flex flex-col justify-between relative group';
            newCard.dataset.category = category.toLowerCase() + 's';

            let iconName = 'sticky-note';
            let colorClass = 'cyan';
            if (category === 'Meeting') { iconName = 'clock'; colorClass = 'purple'; }
            if (category === 'Idea') { iconName = 'lightbulb'; colorClass = 'amber'; }

            newCard.innerHTML = `
                <div>
                    <div class="flex items-start justify-between mb-3">
                        <div class="flex items-center gap-2">
                            <div class="p-1.5 rounded-lg bg-${colorClass}-500/10 text-${colorClass}-300 border border-${colorClass}-500/20">
                                <i data-lucide="${iconName}" class="w-4 h-4"></i>
                            </div>
                            <h3 class="font-bold text-slate-100 text-sm group-hover:text-${colorClass}-300 transition-colors">${title}</h3>
                        </div>
                        <i data-lucide="pin" class="w-4 h-4 text-slate-600 hover:text-amber-400 cursor-pointer"></i>
                    </div>
                    <p class="text-xs text-slate-300 mb-4 leading-relaxed">${content}</p>
                </div>
                <div class="flex items-center justify-between border-t border-slate-800/80 pt-3 text-[10px] text-slate-400 font-mono">
                    <span>Just now</span>
                    <span class="px-2 py-0.5 rounded bg-${colorClass}-950/80 text-${colorClass}-300 border border-${colorClass}-500/20">${category}</span>
                </div>
            `;

            grid.prepend(newCard);
            lucide.createIcons();

            // Clear inputs
            document.getElementById('newNoteTitle').value = '';
            document.getElementById('newNoteContent').value = '';

            // Update stats
            const statTotal = document.getElementById('statTotalNotes');
            statTotal.innerText = parseInt(statTotal.innerText) + 1;

            showToast('New note created & appended to Freeda Widget!');
        }

        function createNewNote() {
            document.getElementById('newNoteTitle').focus();
        }

        function toggleCheck(checkbox) {
            const textSpan = checkbox.nextElementSibling;
            if (checkbox.checked) {
                textSpan.classList.add('line-through', 'text-slate-400');
            } else {
                textSpan.classList.remove('line-through', 'text-slate-400');
            }
        }

        // Toast Helper
        function showToast(message) {
            const toast = document.createElement('div');
            toast.className = 'fixed bottom-5 right-5 glass-panel px-4 py-3 rounded-xl border border-cyan-500/40 text-xs text-cyan-200 shadow-neon-cyan z-50 flex items-center gap-2 animate-bounce';
            toast.innerHTML = `<i data-lucide="check-circle-2" class="w-4 h-4 text-emerald-400"></i> ${message}`;
            document.body.appendChild(toast);
            lucide.createIcons();
            setTimeout(() => toast.remove(), 3500);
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