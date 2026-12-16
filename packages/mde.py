"""
MDE — MiniOS Desktop Environment
ChromeOS-inspired web desktop with Terminal, Files, Browser and more.
Run: mde [--port 8080] [--host 127.0.0.1]
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

DESKTOP_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>MDE — MiniOS Desktop</title>
<style>
:root {
  --shelf-h: 56px;
  --top-h: 28px;
  --font: "Google Sans Text", "Google Sans", "Segoe UI", system-ui, -apple-system, sans-serif;
  --mono: "Roboto Mono", "Cascadia Code", Consolas, monospace;
  --text: #e8eaed;
  --text-dim: #9aa0a6;
  --accent: #8ab4f8;
  --shadow: 0 12px 40px rgba(0,0,0,.35);
}
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { height: 100%; overflow: hidden; font-family: var(--font); color: var(--text); }
body {
  background:
    radial-gradient(ellipse 90% 70% at 70% 20%, #5eb3ff 0%, transparent 55%),
    radial-gradient(ellipse 80% 60% at 10% 90%, #1a73e8 0%, transparent 50%),
    linear-gradient(160deg, #7ec8ff 0%, #4a9fe8 35%, #1a73e8 70%, #0d47a1 100%);
  background-color: #1a73e8;
}
#topbar {
  position: fixed; inset: 0 0 auto 0; height: var(--top-h);
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 14px; font-size: 12px; color: rgba(255,255,255,.9);
  background: rgba(0,0,0,.18); backdrop-filter: blur(10px);
  z-index: 1000; user-select: none;
}
#topbar .left, #topbar .right { display: flex; gap: 12px; align-items: center; }
#clock { font-variant-numeric: tabular-nums; font-weight: 500; }
#desktop {
  position: fixed; top: var(--top-h); left: 0; right: 0; bottom: var(--shelf-h);
  overflow: hidden;
}
.window {
  position: absolute; min-width: 340px; min-height: 240px;
  background: #202124; border-radius: 12px;
  box-shadow: var(--shadow); display: flex; flex-direction: column;
  border: 1px solid rgba(255,255,255,.08); overflow: hidden; z-index: 10;
}
.window.active { z-index: 50; box-shadow: 0 16px 48px rgba(0,0,0,.45); }
.window.maximized {
  left: 6px !important; top: 6px !important;
  width: calc(100% - 12px) !important; height: calc(100% - 12px) !important;
}
.titlebar {
  height: 38px; display: flex; align-items: center; gap: 8px;
  padding: 0 12px; background: #292a2d; cursor: grab; user-select: none;
}
.titlebar:active { cursor: grabbing; }
.titlebar .icon {
  width: 20px; height: 20px; border-radius: 6px;
  display: grid; place-items: center; font-size: 12px;
  background: rgba(255,255,255,.08);
}
.titlebar .title {
  flex: 1; font-size: 13px; font-weight: 500;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.titlebar .controls { display: flex; gap: 8px; }
.titlebar .btn {
  width: 12px; height: 12px; border-radius: 50%; border: none; cursor: pointer;
}
.titlebar .btn.min { background: #fdd663; }
.titlebar .btn.max { background: #81c995; }
.titlebar .btn.close { background: #f28b82; }
.window-body { flex: 1; overflow: auto; position: relative; background: #202124; }
.resize-handle {
  position: absolute; right: 0; bottom: 0; width: 16px; height: 16px;
  cursor: nwse-resize; z-index: 2;
}
#shelf {
  position: fixed; left: 50%; bottom: 8px; transform: translateX(-50%);
  height: 48px; padding: 4px 8px;
  display: flex; align-items: center; gap: 4px;
  background: rgba(32,33,36,.78); backdrop-filter: blur(24px) saturate(1.2);
  border-radius: 28px; border: 1px solid rgba(255,255,255,.1);
  box-shadow: 0 8px 32px rgba(0,0,0,.3); z-index: 900;
}
.shelf-btn {
  width: 40px; height: 40px; border-radius: 50%; border: none;
  background: transparent; color: #fff; cursor: pointer;
  display: grid; place-items: center; font-size: 18px; transition: .15s;
  position: relative;
}
.shelf-btn:hover { background: rgba(255,255,255,.12); transform: translateY(-3px) scale(1.06); }
.shelf-btn.active::after {
  content: ""; position: absolute; bottom: 3px; width: 4px; height: 4px;
  border-radius: 50%; background: #fff;
}
.shelf-btn.launcher {
  background: rgba(255,255,255,.12); font-size: 14px; font-weight: 700;
}
.shelf-sep { width: 1px; height: 22px; background: rgba(255,255,255,.15); margin: 0 4px; }
#launcher-bg {
  position: fixed; inset: 0; z-index: 940;
  background: rgba(0,0,0,.25); backdrop-filter: blur(2px);
  opacity: 0; pointer-events: none; transition: .2s;
}
#launcher-bg.open { opacity: 1; pointer-events: auto; }
#launcher {
  position: fixed; left: 50%; top: 50%; transform: translate(-50%, -46%) scale(.96);
  width: min(640px, 92vw); max-height: min(520px, 78vh);
  background: rgba(41, 42, 45, 0.94); backdrop-filter: blur(28px) saturate(1.3);
  border-radius: 24px; border: 1px solid rgba(255,255,255,.1);
  box-shadow: 0 24px 64px rgba(0,0,0,.45);
  padding: 20px 22px 24px; z-index: 950;
  opacity: 0; pointer-events: none; transition: .2s ease;
  display: flex; flex-direction: column; gap: 16px;
}
#launcher.open { opacity: 1; pointer-events: auto; transform: translate(-50%, -50%) scale(1); }
.launcher-search {
  display: flex; align-items: center; gap: 10px;
  background: rgba(255,255,255,.08); border-radius: 24px;
  padding: 10px 16px; border: 1px solid rgba(255,255,255,.06);
}
.launcher-search span { opacity: .7; }
.launcher-search input {
  flex: 1; background: transparent; border: none; outline: none;
  color: #e8eaed; font-size: 14px; font-family: inherit;
}
.launcher-search input::placeholder { color: #9aa0a6; }
.launcher-section { font-size: 12px; color: #9aa0a6; margin-bottom: 4px; }
.apps-grid {
  display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px 6px;
  overflow: auto; padding-bottom: 4px;
}
.app-tile {
  display: flex; flex-direction: column; align-items: center; gap: 8px;
  padding: 12px 6px 10px; border-radius: 16px; border: none;
  background: transparent; color: #e8eaed; cursor: pointer; transition: .12s;
}
.app-tile:hover { background: rgba(255,255,255,.08); }
.app-tile .ai {
  width: 52px; height: 52px; border-radius: 50%;
  display: grid; place-items: center; font-size: 24px;
  box-shadow: 0 2px 8px rgba(0,0,0,.2);
}
.app-tile span { font-size: 12px; text-align: center; line-height: 1.2; max-width: 88px; }
.ai-term { background: linear-gradient(145deg, #34a853, #0d652d); }
.ai-files { background: linear-gradient(145deg, #fbbc04, #f9ab00); color: #202124; }
.ai-web { background: linear-gradient(145deg, #4285f4, #1a73e8); }
.ai-edit { background: linear-gradient(145deg, #ea4335, #c5221f); }
.ai-set { background: linear-gradient(145deg, #9aa0a6, #5f6368); }
.ai-about { background: linear-gradient(145deg, #a142f4, #681da8); }
.ai-sys { background: linear-gradient(145deg, #24c1e0, #007b83); }
.ai-help { background: linear-gradient(145deg, #ff6d01, #e37400); }
.term {
  height: 100%; display: flex; flex-direction: column;
  font-family: var(--mono); font-size: 13px; background: #0d1117; color: #c9d1d9;
}
.term-out {
  flex: 1; overflow: auto; padding: 12px 14px; white-space: pre-wrap; word-break: break-word;
  line-height: 1.45;
}
.term-out .err { color: #f85149; }
.term-out .ok { color: #3fb950; }
.term-out .cmd { color: #79c0ff; }
.term-in {
  display: flex; align-items: center; gap: 8px; padding: 8px 12px;
  border-top: 1px solid #21262d; background: #010409;
}
.term-in .ps1 { color: #7ee787; white-space: nowrap; }
.term-in input {
  flex: 1; background: transparent; border: none; outline: none;
  color: #c9d1d9; font-family: inherit; font-size: inherit;
}
.files { height: 100%; display: flex; flex-direction: column; background: #202124; }
.files-bar {
  display: flex; gap: 8px; align-items: center; padding: 8px 12px;
  background: #292a2d; border-bottom: 1px solid rgba(255,255,255,.06);
}
.files-bar input {
  flex: 1; background: #17181b; border: 1px solid rgba(255,255,255,.1);
  border-radius: 20px; color: var(--text); padding: 7px 12px; font-size: 13px; outline: none;
}
.files-bar button {
  background: rgba(255,255,255,.08); border: none; color: var(--text);
  border-radius: 18px; padding: 7px 12px; cursor: pointer; font-size: 12px;
}
.files-bar button:hover { background: rgba(255,255,255,.14); }
.files-list { flex: 1; overflow: auto; padding: 8px; }
.file-row {
  display: grid; grid-template-columns: 28px 1fr 90px 150px;
  gap: 8px; align-items: center; padding: 9px 12px; border-radius: 10px;
  cursor: pointer; font-size: 13px;
}
.file-row:hover { background: rgba(255,255,255,.06); }
.file-row .nm { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-row .meta { color: var(--text-dim); font-size: 12px; }
.browser { height: 100%; display: flex; flex-direction: column; background: #fff; color: #202124; }
.browser-bar {
  display: flex; gap: 8px; padding: 8px; background: #f1f3f4; border-bottom: 1px solid #dadce0;
}
.browser-bar input {
  flex: 1; border: 1px solid #dadce0; border-radius: 20px; padding: 8px 14px;
  font-size: 13px; outline: none; background: #fff;
}
.browser-bar button {
  border: none; background: #e8eaed; border-radius: 18px; padding: 6px 14px; cursor: pointer; font-size: 12px;
}
.browser-frame { flex: 1; border: none; width: 100%; background: #fff; }
.browser-home {
  flex: 1; overflow: auto; padding: 48px 28px;
  background: linear-gradient(180deg, #fff 0%, #f8f9fa 100%);
}
.browser-home h1 { font-size: 28px; margin-bottom: 8px; }
.browser-home p { color: #5f6368; margin-bottom: 28px; max-width: 520px; }
.quick-links { display: grid; grid-template-columns: repeat(auto-fill, minmax(110px, 1fr)); gap: 12px; max-width: 560px; }
.ql {
  display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 16px 10px;
  border-radius: 16px; background: #fff; border: 1px solid #e8eaed; cursor: pointer;
  text-decoration: none; color: #202124; font-size: 12px; transition: .15s;
}
.ql:hover { box-shadow: 0 2px 12px rgba(0,0,0,.08); }
.ql .ico {
  width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center;
  font-size: 18px; background: #e8f0fe; color: #1a73e8;
}
.panel { padding: 22px; line-height: 1.55; }
.panel h1 { font-size: 20px; margin-bottom: 14px; font-weight: 500; }
.panel h2 { font-size: 13px; color: var(--accent); margin: 16px 0 8px; font-weight: 500; }
.panel .card {
  background: #292a2d; border-radius: 14px; padding: 14px 16px; margin-bottom: 10px;
  border: 1px solid rgba(255,255,255,.05);
}
.kv { display: grid; grid-template-columns: 110px 1fr; gap: 6px 12px; font-size: 13px; }
.kv .k { color: var(--text-dim); }
.editor { height: 100%; display: flex; flex-direction: column; background: #0d1117; }
.editor textarea {
  flex: 1; width: 100%; border: none; outline: none; resize: none;
  background: #0d1117; color: #c9d1d9; font-family: var(--mono); font-size: 13px;
  padding: 14px; line-height: 1.5;
}
.editor-bar {
  display: flex; gap: 8px; padding: 8px 12px; background: #161b22; border-top: 1px solid #21262d;
}
.editor-bar button {
  background: #238636; color: #fff; border: none; border-radius: 18px;
  padding: 7px 14px; cursor: pointer; font-size: 12px;
}
.editor-bar button.secondary { background: #21262d; color: #c9d1d9; }
#toast {
  position: fixed; bottom: 72px; left: 50%; transform: translateX(-50%) translateY(12px);
  background: #3c4043; color: #fff; padding: 10px 18px; border-radius: 20px;
  font-size: 13px; opacity: 0; pointer-events: none; transition: .2s; z-index: 2000;
  box-shadow: var(--shadow);
}
#toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
</style>
</head>
<body>
<div id="topbar">
  <div class="left">
    <span style="font-weight:600;letter-spacing:.02em">MDE</span>
    <span id="sys-user">user@minios</span>
  </div>
  <div class="right">
    <span id="sys-status">● 0.2.1</span>
    <span id="clock">--:--</span>
  </div>
</div>
<div id="desktop"></div>
<div id="launcher-bg" onclick="toggleLauncher(false)"></div>
<div id="launcher">
  <div class="launcher-search">
    <span>⌕</span>
    <input id="launcher-q" placeholder="Search apps…" autocomplete="off"/>
  </div>
  <div>
    <div class="launcher-section">Apps</div>
    <div class="apps-grid" id="apps-grid"></div>
  </div>
</div>
<div id="shelf">
  <button class="shelf-btn launcher" title="Launcher" onclick="toggleLauncher()">◯</button>
  <div class="shelf-sep"></div>
  <button class="shelf-btn" data-app="terminal" title="Terminal" onclick="openApp('terminal')">💻</button>
  <button class="shelf-btn" data-app="files" title="Files" onclick="openApp('files')">📁</button>
  <button class="shelf-btn" data-app="browser" title="Browser" onclick="openApp('browser')">🌐</button>
  <button class="shelf-btn" data-app="editor" title="Editor" onclick="openApp('editor')">📝</button>
  <button class="shelf-btn" data-app="settings" title="Settings" onclick="openApp('settings')">⚙️</button>
  <button class="shelf-btn" data-app="about" title="About" onclick="openApp('about')">ℹ️</button>
</div>
<div id="toast"></div>
<script>
const APPS = [
  { id: 'terminal', name: 'Terminal', icon: '💻', cls: 'ai-term' },
  { id: 'files', name: 'Files', icon: '📁', cls: 'ai-files' },
  { id: 'browser', name: 'Browser', icon: '🌐', cls: 'ai-web' },
  { id: 'editor', name: 'Editor', icon: '📝', cls: 'ai-edit' },
  { id: 'settings', name: 'Settings', icon: '⚙️', cls: 'ai-set' },
  { id: 'about', name: 'About', icon: 'ℹ️', cls: 'ai-about' },
  { id: 'fetch', name: 'System', icon: '📊', cls: 'ai-sys' },
  { id: 'help', name: 'Help', icon: '❓', cls: 'ai-help' },
];
const state = {
  z: 10, windows: {}, drag: null, resize: null,
  termHistory: [], termIdx: -1, cwd: '/home/user', user: 'user',
};
function uid(prefix) { return prefix + '-' + Math.random().toString(36).slice(2, 9); }
function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg; t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2200);
}
function tickClock() {
  const d = new Date();
  document.getElementById('clock').textContent = d.toLocaleString(undefined, {
    weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'
  });
}
setInterval(tickClock, 1000); tickClock();
async function api(path, opts) {
  opts = opts || {};
  const res = await fetch(path, {
    headers: Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {}),
    method: opts.method, body: opts.body
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
async function refreshInfo() {
  try {
    const info = await api('/api/info');
    state.user = info.user || 'user';
    state.cwd = info.cwd || '/home/user';
    document.getElementById('sys-user').textContent = (info.user || 'user') + '@minios';
    document.getElementById('sys-status').textContent = '● ' + (info.version || 'MDE');
  } catch (e) {
    document.getElementById('sys-status').textContent = '● offline';
  }
}
refreshInfo(); setInterval(refreshInfo, 15000);
function renderLauncher(filter) {
  const q = (filter || '').trim().toLowerCase();
  const grid = document.getElementById('apps-grid');
  grid.innerHTML = '';
  APPS.filter(function(a) {
    return !q || a.name.toLowerCase().indexOf(q) >= 0 || a.id.indexOf(q) >= 0;
  }).forEach(function(a) {
    const btn = document.createElement('button');
    btn.className = 'app-tile';
    btn.innerHTML = '<div class="ai ' + a.cls + '">' + a.icon + '</div><span>' + a.name + '</span>';
    btn.onclick = function() { openApp(a.id); toggleLauncher(false); };
    grid.appendChild(btn);
  });
}
renderLauncher();
document.getElementById('launcher-q').addEventListener('input', function(e) {
  renderLauncher(e.target.value);
});
function toggleLauncher(force) {
  const open = force === undefined
    ? !document.getElementById('launcher').classList.contains('open')
    : !!force;
  document.getElementById('launcher').classList.toggle('open', open);
  document.getElementById('launcher-bg').classList.toggle('open', open);
  if (open) {
    const inp = document.getElementById('launcher-q');
    inp.value = ''; renderLauncher();
    setTimeout(function() { inp.focus(); }, 50);
  }
}
document.addEventListener('keydown', function(e) {
  if (e.key === 'Escape') toggleLauncher(false);
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'l') {
    e.preventDefault(); toggleLauncher();
  }
});
function bringFront(id) {
  state.z += 1;
  const w = state.windows[id];
  if (!w) return;
  w.el.style.zIndex = state.z;
  document.querySelectorAll('.window').forEach(function(x) { x.classList.remove('active'); });
  w.el.classList.add('active');
  document.querySelectorAll('.shelf-btn[data-app]').forEach(function(b) {
    b.classList.toggle('active', b.dataset.app === w.app);
  });
}
function closeWindow(id) {
  const w = state.windows[id];
  if (!w) return;
  w.el.remove();
  delete state.windows[id];
}
function minimizeWindow(id) {
  const w = state.windows[id];
  if (!w) return;
  w.el.style.display = 'none';
}
function toggleMax(id) {
  const w = state.windows[id];
  if (!w) return;
  w.el.classList.toggle('maximized');
}
function makeWindow(app, title, icon, bodyHtml, w, h) {
  w = w || 720; h = h || 460;
  const id = uid(app);
  const el = document.createElement('div');
  el.className = 'window active';
  el.style.width = w + 'px';
  el.style.height = h + 'px';
  el.style.left = (48 + Object.keys(state.windows).length * 28) + 'px';
  el.style.top = (28 + Object.keys(state.windows).length * 22) + 'px';
  el.innerHTML =
    '<div class="titlebar">' +
      '<div class="icon">' + icon + '</div>' +
      '<div class="title">' + title + '</div>' +
      '<div class="controls">' +
        '<button class="btn min" title="Minimize"></button>' +
        '<button class="btn max" title="Maximize"></button>' +
        '<button class="btn close" title="Close"></button>' +
      '</div></div>' +
    '<div class="window-body">' + bodyHtml + '</div>' +
    '<div class="resize-handle"></div>';
  document.getElementById('desktop').appendChild(el);
  state.windows[id] = { el: el, app: app, title: title };
  bringFront(id);
  el.querySelector('.titlebar').addEventListener('mousedown', function(e) {
    if (e.target.classList.contains('btn')) return;
    if (el.classList.contains('maximized')) return;
    bringFront(id);
    const r = el.getBoundingClientRect();
    state.drag = { id: id, ox: e.clientX - r.left, oy: e.clientY - r.top };
  });
  el.querySelector('.btn.close').onclick = function() { closeWindow(id); };
  el.querySelector('.btn.min').onclick = function() { minimizeWindow(id); };
  el.querySelector('.btn.max').onclick = function() { toggleMax(id); };
  el.addEventListener('mousedown', function() { bringFront(id); });
  el.querySelector('.resize-handle').addEventListener('mousedown', function(e) {
    e.preventDefault(); bringFront(id);
    state.resize = { id: id, sx: e.clientX, sy: e.clientY, sw: el.offsetWidth, sh: el.offsetHeight };
  });
  return { id: id, el: el };
}
document.addEventListener('mousemove', function(e) {
  if (state.drag) {
    const w = state.windows[state.drag.id];
    if (!w) return;
    w.el.style.left = Math.max(0, e.clientX - state.drag.ox) + 'px';
    w.el.style.top = Math.max(0, e.clientY - state.drag.oy) + 'px';
  }
  if (state.resize) {
    const w = state.windows[state.resize.id];
    if (!w) return;
    w.el.style.width = Math.max(340, state.resize.sw + (e.clientX - state.resize.sx)) + 'px';
    w.el.style.height = Math.max(240, state.resize.sh + (e.clientY - state.resize.sy)) + 'px';
  }
});
document.addEventListener('mouseup', function() { state.drag = null; state.resize = null; });
function openApp(name) {
  Object.keys(state.windows).forEach(function(id) {
    const w = state.windows[id];
    if (w.app === name && w.el.style.display === 'none') {
      w.el.style.display = 'flex'; bringFront(id);
    }
  });
  for (const id of Object.keys(state.windows)) {
    const w = state.windows[id];
    if (w.app === name && w.el.style.display !== 'none') return;
  }
  if (name === 'terminal') return appTerminal();
  if (name === 'files') return appFiles();
  if (name === 'browser') return appBrowser();
  if (name === 'editor') return appEditor();
  if (name === 'settings') return appSettings();
  if (name === 'about') return appAbout();
  if (name === 'fetch') return appFetch();
  if (name === 'help') return appTerminal();
}
function appTerminal() {
  const outId = uid('out'), inId = uid('in'), psId = uid('ps');
  const win = makeWindow('terminal', 'Terminal', '💻',
    '<div class="term"><div class="term-out" id="' + outId + '"></div>' +
    '<div class="term-in"><span class="ps1" id="' + psId + '">user@minios:~$</span>' +
    '<input id="' + inId + '" autocomplete="off" spellcheck="false" placeholder="MiniOS command…"/></div></div>',
    760, 440);
  const out = win.el.querySelector('#' + outId);
  const input = win.el.querySelector('#' + inId);
  const ps1 = win.el.querySelector('#' + psId);
  function print(text, cls) {
    const span = document.createElement('span');
    if (cls) span.className = cls;
    span.textContent = text; out.appendChild(span); out.scrollTop = out.scrollHeight;
  }
  print('MiniOS Terminal — help, ls, cat, mpkg…\n', 'ok');
  async function run(cmd) {
    if (!cmd.trim()) return;
    print('$ ' + cmd + '\n', 'cmd');
    state.termHistory.unshift(cmd); state.termIdx = -1;
    try {
      const res = await api('/api/exec', { method: 'POST', body: JSON.stringify({ cmd: cmd }) });
      if (res.output) print(res.output.endsWith('\n') ? res.output : res.output + '\n');
      if (res.cwd) {
        state.cwd = res.cwd;
        ps1.textContent = (res.user || state.user) + '@minios:' + res.cwd.replace(/^\/home\/user/, '~') + '$';
      }
      if (res.user) state.user = res.user;
    } catch (e) { print('error: ' + e.message + '\n', 'err'); }
  }
  input.addEventListener('keydown', function(e) {
    if (e.key === 'Enter') { const v = input.value; input.value = ''; run(v); }
    else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (state.termIdx < state.termHistory.length - 1) {
        state.termIdx++; input.value = state.termHistory[state.termIdx] || '';
      }
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (state.termIdx > 0) { state.termIdx--; input.value = state.termHistory[state.termIdx] || ''; }
      else { state.termIdx = -1; input.value = ''; }
    }
  });
  setTimeout(function() { input.focus(); }, 40);
}
function appFiles() {
  const pathId = uid('path'), listId = uid('list');
  const win = makeWindow('files', 'Files', '📁',
    '<div class="files"><div class="files-bar">' +
    '<button type="button" data-act="up">↑</button>' +
    '<button type="button" data-act="home">Home</button>' +
    '<button type="button" data-act="root">/</button>' +
    '<input id="' + pathId + '" value="/home/user"/>' +
    '<button type="button" data-act="go">Go</button>' +
    '<button type="button" data-act="refresh">↻</button></div>' +
    '<div class="files-list" id="' + listId + '"></div></div>', 800, 500);
  const pathInput = win.el.querySelector('#' + pathId);
  const list = win.el.querySelector('#' + listId);
  let current = '/home/user';
  async function load(path) {
    try {
      const data = await api('/api/fs/list?path=' + encodeURIComponent(path));
      current = data.path; pathInput.value = current; list.innerHTML = '';
      if (current !== '/') {
        const up = document.createElement('div');
        up.className = 'file-row';
        up.innerHTML = '<div>📂</div><div class="nm">..</div><div class="meta">dir</div><div class="meta"></div>';
        up.onclick = function() {
          let p = current.replace(/\/[^/]+\/?$/, ''); if (!p) p = '/'; load(p);
        };
        list.appendChild(up);
      }
      (data.entries || []).forEach(function(item) {
        const row = document.createElement('div');
        row.className = 'file-row';
        const isDir = item.type === 'dir';
        row.innerHTML = '<div>' + (isDir ? '📁' : '📄') + '</div><div class="nm"></div>' +
          '<div class="meta">' + (isDir ? 'dir' : (item.size + ' B')) + '</div>' +
          '<div class="meta">' + (item.mtime || '') + '</div>';
        row.querySelector('.nm').textContent = item.name;
        row.onclick = function() {
          const p = (current.endsWith('/') ? current : current + '/') + item.name;
          if (isDir) load(p); else openFilePreview(item.name, p);
        };
        list.appendChild(row);
      });
    } catch (e) { toast(e.message); }
  }
  win.el.querySelector('[data-act="go"]').onclick = function() { load(pathInput.value || '/'); };
  win.el.querySelector('[data-act="refresh"]').onclick = function() { load(current); };
  win.el.querySelector('[data-act="home"]').onclick = function() { load('/home/user'); };
  win.el.querySelector('[data-act="root"]').onclick = function() { load('/'); };
  win.el.querySelector('[data-act="up"]').onclick = function() {
    let p = current.replace(/\/[^/]+\/?$/, ''); if (!p) p = '/'; load(p);
  };
  pathInput.addEventListener('keydown', function(e) { if (e.key === 'Enter') load(pathInput.value); });
  load(current);
}
function openFilePreview(name, path) {
  const taId = uid('ta');
  const win = makeWindow('preview', name, '📄',
    '<div class="editor"><textarea id="' + taId + '" readonly style="color:#9aa0a6"></textarea>' +
    '<div class="editor-bar"><button type="button" class="secondary" data-act="close">Close</button></div></div>',
    640, 420);
  win.el.querySelector('[data-act="close"]').onclick = function() { closeWindow(win.id); };
  const ta = win.el.querySelector('#' + taId);
  api('/api/fs/read?path=' + encodeURIComponent(path)).then(function(d) {
    ta.value = d.content || ''; ta.style.color = '#c9d1d9';
  }).catch(function(e) { ta.value = 'Error: ' + e.message; });
}
function appEditor() {
  const pathId = uid('ep'), bodyId = uid('eb');
  const win = makeWindow('editor', 'Editor', '📝',
    '<div class="editor"><div class="files-bar" style="background:#161b22">' +
    '<input id="' + pathId + '" value="/home/user/notes.txt"/>' +
    '<button type="button" data-act="load">Open</button>' +
    '<button type="button" data-act="save">Save</button></div>' +
    '<textarea id="' + bodyId + '" placeholder="File text…"></textarea></div>', 740, 500);
  const path = win.el.querySelector('#' + pathId);
  const body = win.el.querySelector('#' + bodyId);
  win.el.querySelector('[data-act="load"]').onclick = async function() {
    try {
      const d = await api('/api/fs/read?path=' + encodeURIComponent(path.value));
      body.value = d.content || ''; toast('Opened');
    } catch (e) { toast(e.message); }
  };
  win.el.querySelector('[data-act="save"]').onclick = async function() {
    try {
      await api('/api/fs/write', { method: 'POST', body: JSON.stringify({ path: path.value, content: body.value }) });
      toast('Saved');
    } catch (e) { toast(e.message); }
  };
}
function appBrowser() {
  const urlId = uid('url'), homeId = uid('home'), frameId = uid('frame');
  const win = makeWindow('browser', 'Browser', '🌐',
    '<div class="browser"><div class="browser-bar">' +
    '<button type="button" data-act="home">Home</button>' +
    '<input id="' + urlId + '" placeholder="https://example.com"/>' +
    '<button type="button" data-act="go">Go</button></div>' +
    '<div class="browser-home" id="' + homeId + '">' +
    '<h1>MDE Browser</h1>' +
    '<p>Simple MiniOS browser. Some sites block iframes (X-Frame-Options).</p>' +
    '<div class="quick-links">' +
    '<a class="ql" href="#" data-url="minios://about"><div class="ico">ℹ️</div>About</a>' +
    '<a class="ql" href="#" data-url="https://example.com"><div class="ico">🌐</div>Example</a>' +
    '<a class="ql" href="#" data-url="https://wikipedia.org"><div class="ico">📚</div>Wikipedia</a>' +
    '<a class="ql" href="#" data-url="minios://help"><div class="ico">❓</div>Help</a>' +
    '</div></div>' +
    '<iframe class="browser-frame" id="' + frameId + '" style="display:none" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe></div>',
    880, 560);
  const urlIn = win.el.querySelector('#' + urlId);
  const home = win.el.querySelector('#' + homeId);
  const frame = win.el.querySelector('#' + frameId);
  function showHome() { home.style.display = 'block'; frame.style.display = 'none'; frame.src = 'about:blank'; }
  function navigate(raw) {
    let u = (raw || urlIn.value || '').trim();
    if (!u) return showHome();
    if (u.indexOf('minios://') === 0) {
      showHome();
      if (u === 'minios://about') openApp('about');
      if (u === 'minios://help') openApp('terminal');
      return;
    }
    if (!/^https?:\/\//i.test(u)) u = 'https://' + u;
    urlIn.value = u; home.style.display = 'none'; frame.style.display = 'block'; frame.src = u;
  }
  win.el.querySelector('[data-act="go"]').onclick = function() { navigate(); };
  win.el.querySelector('[data-act="home"]').onclick = showHome;
  urlIn.addEventListener('keydown', function(e) { if (e.key === 'Enter') navigate(); });
  home.querySelectorAll('.ql').forEach(function(a) {
    a.addEventListener('click', function(e) {
      e.preventDefault(); navigate(a.getAttribute('data-url'));
    });
  });
}
function appSettings() {
  makeWindow('settings', 'Settings', '⚙️',
    '<div class="panel"><h1>Settings</h1>' +
    '<div class="card"><h2>Desktop</h2>' +
    '<p style="color:var(--text-dim);font-size:13px">MDE is a ChromeOS-like shell over MiniOS. Drag windows by the title bar.</p></div>' +
    '<div class="card"><h2>Shortcuts</h2><div class="kv">' +
    '<div class="k">Ctrl/⌘ + L</div><div>Launcher</div>' +
    '<div class="k">Esc</div><div>Close launcher</div></div></div>' +
    '<div class="card"><h2>Server</h2>' +
    '<p style="font-size:13px;color:var(--text-dim)">Stop MDE with Ctrl+C in the MiniOS terminal.</p></div></div>',
    520, 400);
}
async function appAbout() {
  let info = {};
  try { info = await api('/api/info'); } catch (e) {}
  makeWindow('about', 'About MDE', 'ℹ️',
    '<div class="panel"><h1>MiniOS Desktop Environment</h1>' +
    '<div class="card"><div class="kv">' +
    '<div class="k">Product</div><div>MDE</div>' +
    '<div class="k">MiniOS</div><div>' + (info.version || '?') + '</div>' +
    '<div class="k">User</div><div>' + (info.user || '?') + '</div>' +
    '<div class="k">CWD</div><div>' + (info.cwd || '?') + '</div>' +
    '<div class="k">VFS nodes</div><div>' + (info.vfs_nodes != null ? info.vfs_nodes : '?') + '</div>' +
    '<div class="k">Host</div><div>' + (info.host || '?') + '</div>' +
    '<div class="k">Python</div><div>' + (info.python || '?') + '</div>' +
    '</div></div>' +
    '<p style="color:var(--text-dim);font-size:13px;margin-top:12px">' +
    'ChromeOS-inspired shell on top of the MiniOS educational simulator. Terminal and Files use the real VFS.' +
    '</p></div>', 480, 420);
}
async function appFetch() {
  try {
    const d = await api('/api/exec', { method: 'POST', body: JSON.stringify({ cmd: 'uname' }) });
    const info = await api('/api/info');
    const lines = [
      'OS        MiniOS',
      'Version   ' + (info.version || ''),
      'User      ' + (info.user || ''),
      'CWD       ' + (info.cwd || ''),
      'VFS       ' + (info.vfs_nodes != null ? info.vfs_nodes : '') + ' nodes',
      'Host      ' + (info.host || ''),
      'Python    ' + (info.python || ''),
      'uname     ' + ((d.output || '').trim())
    ].join('\n');
    makeWindow('fetch', 'System', '📊',
      '<div class="panel"><h1>System information</h1>' +
      '<div class="card"><pre style="font-family:var(--mono);font-size:12px;white-space:pre-wrap"></pre></div></div>',
      480, 400);
    const pre = document.querySelector('.window.active pre');
    if (pre) pre.textContent = lines;
  } catch (e) { toast(e.message); }
}
setTimeout(function() { openApp('about'); }, 350);
</script>
</body>
</html>
"""


class MDEState:
    def __init__(self, os_api: Any):
        self.os_api = os_api
        self.lock = threading.RLock()


def make_handler(state: MDEState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, code: int, body: bytes, content_type: str = "text/html; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj: dict):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(code, data, "application/json; charset=utf-8")

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            try:
                return json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                return {}

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                self._send(200, DESKTOP_HTML.encode("utf-8"))
                return

            if path == "/api/info":
                api = state.os_api
                nodes = 0
                try:
                    nodes = len(getattr(api.vfs, "data", {}).get("nodes", {}))
                except Exception:
                    pass
                import platform as plat
                self._json(200, {
                    "user": getattr(api, "user", "user"),
                    "cwd": getattr(api, "cwd", "/"),
                    "version": getattr(api, "env", {}).get("VERSION", "?"),
                    "vfs_nodes": nodes,
                    "host": plat.node(),
                    "python": plat.python_version(),
                    "installed": sorted(getattr(api, "installed", set())),
                })
                return

            if path == "/api/fs/list":
                target = unquote((qs.get("path") or ["/"])[0])
                api = state.os_api
                try:
                    with state.lock:
                        entries = []
                        for name, node in api.vfs.listdir(target, "/", api.user, all_entries=True):
                            entries.append({
                                "name": name,
                                "type": node.get("type", "file"),
                                "size": len(node.get("content", "").encode("utf-8")),
                                "mtime": node.get("mtime", ""),
                                "owner": node.get("owner", ""),
                            })
                        norm = api.vfs.normalize(target, "/")
                    self._json(200, {"path": norm, "entries": entries})
                except Exception as exc:
                    self._json(400, {"error": str(exc)})
                return

            if path == "/api/fs/read":
                target = unquote((qs.get("path") or [""])[0])
                api = state.os_api
                try:
                    with state.lock:
                        content = api.vfs.read(target, "/", api.user)
                    if len(content) > 400_000:
                        content = content[:400_000] + "\n… [truncated]"
                    self._json(200, {"path": target, "content": content})
                except Exception as exc:
                    self._json(400, {"error": str(exc)})
                return

            self._json(404, {"error": "not found"})

        def do_POST(self):
            parsed = urlparse(self.path)
            path = parsed.path
            body = self._read_json()
            api = state.os_api

            if path == "/api/exec":
                cmd = (body.get("cmd") or "").strip()
                if not cmd:
                    self._json(400, {"error": "empty command"})
                    return
                first = cmd.split()[0] if cmd.split() else ""
                if first in ("mde", "exit"):
                    self._json(400, {"error": f"command '{first}' is not available from MDE Terminal"})
                    return
                try:
                    with state.lock:
                        output = api.execute(cmd, background_allowed=False)
                        result = {
                            "output": output or "",
                            "cwd": api.cwd,
                            "user": api.user,
                        }
                    self._json(200, result)
                except Exception as exc:
                    self._json(500, {"error": str(exc)})
                return

            if path == "/api/fs/write":
                target = body.get("path") or ""
                content = body.get("content")
                if content is None:
                    content = ""
                if not target:
                    self._json(400, {"error": "path required"})
                    return
                try:
                    with state.lock:
                        api.vfs.write(target, str(content), "/", api.user)
                    self._json(200, {"ok": True, "path": target})
                except Exception as exc:
                    self._json(400, {"error": str(exc)})
                return

            self._json(404, {"error": "not found"})

    return Handler


def run_server(os_api: Any, host: str = "127.0.0.1", port: int = 8080) -> None:
    state = MDEState(os_api)
    handler = make_handler(state)
    server = ThreadingHTTPServer((host, port), handler)
    url = f"http://{host}:{port}/"
    print("\n  MDE (MiniOS Desktop Environment)")
    print(f"  -> Open in browser: {url}")
    print("  -> Stop: Ctrl+C\n")
    try:
        import webbrowser
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMDE: shutdown.")
    finally:
        server.server_close()


def main(args, stdin, os_api):
    host = "127.0.0.1"
    port = 8080
    i = 0
    while i < len(args):
        if args[i] in ("-p", "--port") and i + 1 < len(args):
            port = int(args[i + 1])
            i += 2
        elif args[i] == "--host" and i + 1 < len(args):
            host = args[i + 1]
            i += 2
        elif args[i] in ("-h", "--help"):
            return "Usage: mde [--port 8080] [--host 127.0.0.1]\n"
        else:
            i += 1
    run_server(os_api, host=host, port=port)
    return ""
