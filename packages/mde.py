"""
MDE — MiniOS Desktop Environment
ChromeOS-inspired web desktop with Terminal, Files, Browser and more.
Run: mde [--port 8080] [--host 127.0.0.1]
"""

from __future__ import annotations

import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

# ---------------------------------------------------------------------------
# Embedded ChromeOS-like desktop (single page app)
# ---------------------------------------------------------------------------

DESKTOP_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>MDE — MiniOS Desktop</title>
<style>
:root {
  --bg: #202124;
  --surface: #303134;
  --surface2: #3c4043;
  --accent: #8ab4f8;
  --accent2: #aecbfa;
  --text: #e8eaed;
  --text-dim: #9aa0a6;
  --danger: #f28b82;
  --ok: #81c995;
  --shadow: 0 8px 32px rgba(0,0,0,.45);
  --radius: 12px;
  --shelf-h: 56px;
  --top-h: 36px;
  --font: "Google Sans", "Segoe UI", system-ui, -apple-system, sans-serif;
  --mono: "Roboto Mono", "Cascadia Code", "Consolas", monospace;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { height: 100%; overflow: hidden; font-family: var(--font); background: #000; color: var(--text); }
body {
  background:
    radial-gradient(1200px 600px at 20% 10%, #3c4a6b 0%, transparent 55%),
    radial-gradient(900px 500px at 85% 80%, #2a3a4a 0%, transparent 50%),
    linear-gradient(160deg, #1a1c20 0%, #121316 100%);
}

/* Top status bar */
#topbar {
  position: fixed; top: 0; left: 0; right: 0; height: var(--top-h);
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 14px; font-size: 12px; color: var(--text-dim);
  background: rgba(0,0,0,.25); backdrop-filter: blur(12px);
  z-index: 1000; user-select: none;
}
#topbar .left, #topbar .right { display: flex; gap: 14px; align-items: center; }
#clock { font-variant-numeric: tabular-nums; color: var(--text); font-weight: 500; }

/* Desktop area */
#desktop {
  position: fixed; top: var(--top-h); left: 0; right: 0; bottom: var(--shelf-h);
  overflow: hidden;
}

/* Windows */
.window {
  position: absolute; min-width: 320px; min-height: 220px;
  background: var(--surface); border-radius: var(--radius);
  box-shadow: var(--shadow); display: flex; flex-direction: column;
  border: 1px solid rgba(255,255,255,.06); overflow: hidden;
  z-index: 10;
}
.window.active { z-index: 50; border-color: rgba(138,180,248,.25); }
.window.maximized {
  left: 8px !important; top: 8px !important;
  width: calc(100% - 16px) !important; height: calc(100% - 16px) !important;
  border-radius: 10px;
}
.titlebar {
  height: 36px; display: flex; align-items: center; gap: 8px;
  padding: 0 10px; background: var(--surface2); cursor: grab; user-select: none;
}
.titlebar:active { cursor: grabbing; }
.titlebar .icon { width: 18px; height: 18px; border-radius: 4px; display: grid; place-items: center; font-size: 11px; }
.titlebar .title { flex: 1; font-size: 13px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.titlebar .controls { display: flex; gap: 6px; }
.titlebar .btn {
  width: 14px; height: 14px; border-radius: 50%; border: none; cursor: pointer;
  background: #5f6368;
}
.titlebar .btn.min { background: #fdd663; }
.titlebar .btn.max { background: #81c995; }
.titlebar .btn.close { background: #f28b82; }
.window-body { flex: 1; overflow: auto; position: relative; background: #1e1f22; }
.resize-handle {
  position: absolute; right: 0; bottom: 0; width: 14px; height: 14px;
  cursor: nwse-resize; z-index: 2;
}

/* Shelf */
#shelf {
  position: fixed; left: 50%; bottom: 10px; transform: translateX(-50%);
  height: 48px; padding: 6px 10px;
  display: flex; align-items: center; gap: 6px;
  background: rgba(32,33,36,.85); backdrop-filter: blur(20px);
  border-radius: 28px; border: 1px solid rgba(255,255,255,.08);
  box-shadow: 0 10px 40px rgba(0,0,0,.4); z-index: 900;
}
.shelf-btn {
  width: 40px; height: 40px; border-radius: 12px; border: none;
  background: transparent; color: var(--text); cursor: pointer;
  display: grid; place-items: center; font-size: 18px; transition: .15s;
  position: relative;
}
.shelf-btn:hover { background: rgba(255,255,255,.08); transform: translateY(-2px); }
.shelf-btn.active::after {
  content: ""; position: absolute; bottom: 2px; width: 6px; height: 3px;
  border-radius: 2px; background: var(--accent);
}
.shelf-sep { width: 1px; height: 24px; background: rgba(255,255,255,.12); margin: 0 4px; }

/* Launcher */
#launcher {
  position: fixed; left: 50%; bottom: 70px; transform: translateX(-50%) scale(.96);
  width: min(720px, 92vw); max-height: 70vh; overflow: auto;
  background: rgba(32,33,36,.92); backdrop-filter: blur(24px);
  border-radius: 20px; border: 1px solid rgba(255,255,255,.08);
  box-shadow: var(--shadow); padding: 20px; z-index: 950;
  opacity: 0; pointer-events: none; transition: .18s ease;
}
#launcher.open { opacity: 1; pointer-events: auto; transform: translateX(-50%) scale(1); }
#launcher h2 { font-size: 14px; color: var(--text-dim); margin-bottom: 14px; font-weight: 500; }
.apps-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(90px, 1fr)); gap: 12px; }
.app-tile {
  display: flex; flex-direction: column; align-items: center; gap: 8px;
  padding: 12px 8px; border-radius: 14px; border: none; background: transparent;
  color: var(--text); cursor: pointer; transition: .15s;
}
.app-tile:hover { background: rgba(255,255,255,.07); }
.app-tile .ai {
  width: 48px; height: 48px; border-radius: 14px; display: grid; place-items: center;
  font-size: 22px; background: linear-gradient(145deg, #4a5568, #2d3340);
}
.app-tile span { font-size: 12px; }

/* Terminal */
.term {
  height: 100%; display: flex; flex-direction: column;
  font-family: var(--mono); font-size: 13px; background: #0d1117; color: #c9d1d9;
}
.term-out {
  flex: 1; overflow: auto; padding: 12px 14px; white-space: pre-wrap; word-break: break-word;
  line-height: 1.45;
}
.term-out .err { color: var(--danger); }
.term-out .ok { color: var(--ok); }
.term-out .cmd { color: var(--accent2); }
.term-in {
  display: flex; align-items: center; gap: 8px; padding: 8px 12px;
  border-top: 1px solid #21262d; background: #010409;
}
.term-in .ps1 { color: #7ee787; white-space: nowrap; }
.term-in input {
  flex: 1; background: transparent; border: none; outline: none;
  color: #c9d1d9; font-family: inherit; font-size: inherit;
}

/* Files */
.files { height: 100%; display: flex; flex-direction: column; background: #1e1f22; }
.files-bar {
  display: flex; gap: 8px; align-items: center; padding: 8px 12px;
  background: var(--surface2); border-bottom: 1px solid rgba(255,255,255,.06);
}
.files-bar input {
  flex: 1; background: var(--bg); border: 1px solid rgba(255,255,255,.1);
  border-radius: 8px; color: var(--text); padding: 6px 10px; font-size: 13px; outline: none;
}
.files-bar button {
  background: var(--surface); border: 1px solid rgba(255,255,255,.1);
  color: var(--text); border-radius: 8px; padding: 6px 10px; cursor: pointer; font-size: 12px;
}
.files-bar button:hover { background: var(--surface2); }
.files-list { flex: 1; overflow: auto; padding: 8px; }
.file-row {
  display: grid; grid-template-columns: 28px 1fr 90px 160px;
  gap: 8px; align-items: center; padding: 8px 10px; border-radius: 8px;
  cursor: pointer; font-size: 13px;
}
.file-row:hover { background: rgba(255,255,255,.05); }
.file-row .nm { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.file-row .meta { color: var(--text-dim); font-size: 12px; }

/* Browser */
.browser { height: 100%; display: flex; flex-direction: column; background: #fff; color: #202124; }
.browser-bar {
  display: flex; gap: 8px; padding: 8px; background: #f1f3f4; border-bottom: 1px solid #dadce0;
}
.browser-bar input {
  flex: 1; border: 1px solid #dadce0; border-radius: 20px; padding: 8px 14px;
  font-size: 13px; outline: none; background: #fff;
}
.browser-bar button {
  border: none; background: #e8eaed; border-radius: 8px; padding: 6px 12px; cursor: pointer; font-size: 12px;
}
.browser-frame { flex: 1; border: none; width: 100%; background: #fff; }
.browser-home {
  flex: 1; overflow: auto; padding: 40px 24px; background: linear-gradient(180deg, #fff 0%, #f8f9fa 100%);
}
.browser-home h1 { font-size: 28px; margin-bottom: 8px; color: #202124; }
.browser-home p { color: #5f6368; margin-bottom: 24px; }
.quick-links { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 12px; max-width: 640px; }
.ql {
  display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 16px;
  border-radius: 16px; background: #fff; border: 1px solid #e8eaed; cursor: pointer;
  text-decoration: none; color: #202124; font-size: 13px; transition: .15s;
}
.ql:hover { box-shadow: 0 2px 12px rgba(0,0,0,.08); }
.ql .ico { width: 40px; height: 40px; border-radius: 50%; display: grid; place-items: center; font-size: 18px; background: #e8f0fe; color: #1a73e8; }

/* Settings / About */
.panel { padding: 20px; line-height: 1.6; }
.panel h1 { font-size: 20px; margin-bottom: 12px; }
.panel h2 { font-size: 14px; color: var(--accent); margin: 18px 0 8px; }
.panel .card {
  background: var(--surface2); border-radius: 12px; padding: 14px 16px; margin-bottom: 10px;
  border: 1px solid rgba(255,255,255,.05);
}
.kv { display: grid; grid-template-columns: 120px 1fr; gap: 6px 12px; font-size: 13px; }
.kv .k { color: var(--text-dim); }

/* Toast */
#toast {
  position: fixed; bottom: 80px; left: 50%; transform: translateX(-50%) translateY(20px);
  background: #3c4043; color: var(--text); padding: 10px 18px; border-radius: 20px;
  font-size: 13px; opacity: 0; pointer-events: none; transition: .2s; z-index: 2000;
  box-shadow: var(--shadow);
}
#toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }

/* Preview / editor in files */
.editor {
  height: 100%; display: flex; flex-direction: column; background: #0d1117;
}
.editor textarea {
  flex: 1; width: 100%; border: none; outline: none; resize: none;
  background: #0d1117; color: #c9d1d9; font-family: var(--mono); font-size: 13px;
  padding: 12px; line-height: 1.5;
}
.editor-bar {
  display: flex; gap: 8px; padding: 8px; background: #161b22; border-top: 1px solid #21262d;
}
.editor-bar button {
  background: #238636; color: #fff; border: none; border-radius: 6px;
  padding: 6px 12px; cursor: pointer; font-size: 12px;
}
.editor-bar button.secondary { background: #21262d; color: #c9d1d9; }
</style>
</head>
<body>
<div id="topbar">
  <div class="left">
    <span style="color:var(--accent);font-weight:600">MDE</span>
    <span id="sys-user">user@minios</span>
  </div>
  <div class="right">
    <span id="sys-status">● online</span>
    <span id="clock">--:--</span>
  </div>
</div>

<div id="desktop"></div>

<div id="shelf">
  <button class="shelf-btn" title="Launcher" onclick="toggleLauncher()">⬤</button>
  <div class="shelf-sep"></div>
  <button class="shelf-btn" data-app="terminal" title="Terminal" onclick="openApp('terminal')">💻</button>
  <button class="shelf-btn" data-app="files" title="Files" onclick="openApp('files')">📁</button>
  <button class="shelf-btn" data-app="browser" title="Browser" onclick="openApp('browser')">🌐</button>
  <button class="shelf-btn" data-app="settings" title="Settings" onclick="openApp('settings')">⚙️</button>
  <button class="shelf-btn" data-app="about" title="About" onclick="openApp('about')">ℹ️</button>
</div>

<div id="launcher">
  <h2>Приложения</h2>
  <div class="apps-grid">
    <button class="app-tile" onclick="openApp('terminal');toggleLauncher(false)"><div class="ai">💻</div><span>Terminal</span></button>
    <button class="app-tile" onclick="openApp('files');toggleLauncher(false)"><div class="ai">📁</div><span>Files</span></button>
    <button class="app-tile" onclick="openApp('browser');toggleLauncher(false)"><div class="ai">🌐</div><span>Browser</span></button>
    <button class="app-tile" onclick="openApp('editor');toggleLauncher(false)"><div class="ai">📝</div><span>Editor</span></button>
    <button class="app-tile" onclick="openApp('settings');toggleLauncher(false)"><div class="ai">⚙️</div><span>Settings</span></button>
    <button class="app-tile" onclick="openApp('about');toggleLauncher(false)"><div class="ai">ℹ️</div><span>About</span></button>
    <button class="app-tile" onclick="openApp('fetch');toggleLauncher(false)"><div class="ai">📊</div><span>System</span></button>
  </div>
</div>

<div id="toast"></div>

<script>
const state = {
  z: 10,
  windows: {},
  drag: null,
  resize: null,
  termHistory: [],
  termIdx: -1,
  cwd: '/home/user',
  user: 'user',
};

function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2200);
}

function tickClock() {
  const d = new Date();
  document.getElementById('clock').textContent = d.toLocaleString(undefined, {
    weekday: 'short', hour: '2-digit', minute: '2-digit'
  });
}
setInterval(tickClock, 1000); tickClock();

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) },
    ...opts,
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
    document.getElementById('sys-user').textContent = `${info.user}@minios`;
    document.getElementById('sys-status').textContent = '● ' + (info.version || 'MDE');
  } catch (e) {
    document.getElementById('sys-status').textContent = '● offline';
  }
}
refreshInfo();
setInterval(refreshInfo, 15000);

function toggleLauncher(force) {
  const el = document.getElementById('launcher');
  const open = force === undefined ? !el.classList.contains('open') : force;
  el.classList.toggle('open', open);
}

document.addEventListener('keydown', (e) => {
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
  document.querySelectorAll('.window').forEach(x => x.classList.remove('active'));
  w.el.classList.add('active');
  document.querySelectorAll('.shelf-btn[data-app]').forEach(b => {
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

function makeWindow(app, title, icon, bodyHtml, w = 720, h = 460) {
  const id = app + '-' + Math.random().toString(36).slice(2, 8);
  const el = document.createElement('div');
  el.className = 'window active';
  el.style.width = w + 'px';
  el.style.height = h + 'px';
  el.style.left = (40 + Object.keys(state.windows).length * 24) + 'px';
  el.style.top = (30 + Object.keys(state.windows).length * 20) + 'px';
  el.innerHTML = `
    <div class="titlebar">
      <div class="icon">${icon}</div>
      <div class="title">${title}</div>
      <div class="controls">
        <button class="btn min" title="Minimize"></button>
        <button class="btn max" title="Maximize"></button>
        <button class="btn close" title="Close"></button>
      </div>
    </div>
    <div class="window-body">${bodyHtml}</div>
    <div class="resize-handle"></div>
  `;
  document.getElementById('desktop').appendChild(el);
  state.windows[id] = { el, app, title };
  bringFront(id);

  const bar = el.querySelector('.titlebar');
  bar.addEventListener('mousedown', (e) => {
    if (e.target.classList.contains('btn')) return;
    if (el.classList.contains('maximized')) return;
    bringFront(id);
    const r = el.getBoundingClientRect();
    state.drag = { id, ox: e.clientX - r.left, oy: e.clientY - r.top };
  });
  el.querySelector('.btn.close').onclick = () => closeWindow(id);
  el.querySelector('.btn.min').onclick = () => minimizeWindow(id);
  el.querySelector('.btn.max').onclick = () => toggleMax(id);
  el.addEventListener('mousedown', () => bringFront(id));

  const handle = el.querySelector('.resize-handle');
  handle.addEventListener('mousedown', (e) => {
    e.preventDefault();
    bringFront(id);
    state.resize = { id, sx: e.clientX, sy: e.clientY, sw: el.offsetWidth, sh: el.offsetHeight };
  });

  return { id, el };
}

document.addEventListener('mousemove', (e) => {
  if (state.drag) {
    const w = state.windows[state.drag.id];
    if (!w) return;
    w.el.style.left = Math.max(0, e.clientX - state.drag.ox) + 'px';
    w.el.style.top = Math.max(0, e.clientY - state.drag.oy) + 'px';
  }
  if (state.resize) {
    const w = state.windows[state.resize.id];
    if (!w) return;
    w.el.style.width = Math.max(320, state.resize.sw + (e.clientX - state.resize.sx)) + 'px';
    w.el.style.height = Math.max(220, state.resize.sh + (e.clientY - state.resize.sy)) + 'px';
  }
});
document.addEventListener('mouseup', () => { state.drag = null; state.resize = null; });

// ---- Apps ----

function openApp(name) {
  // restore minimized of same type
  for (const [id, w] of Object.entries(state.windows)) {
    if (w.app === name && w.el.style.display === 'none') {
      w.el.style.display = 'flex';
      bringFront(id);
      return;
    }
  }
  if (name === 'terminal') return appTerminal();
  if (name === 'files') return appFiles();
  if (name === 'browser') return appBrowser();
  if (name === 'editor') return appEditor();
  if (name === 'settings') return appSettings();
  if (name === 'about') return appAbout();
  if (name === 'fetch') return appFetch();
}

function appTerminal() {
  const { id, el } = makeWindow('terminal', 'Terminal', '💻', `
    <div class="term">
      <div class="term-out" id="term-out-${id}"></div>
      <div class="term-in">
        <span class="ps1" id="term-ps1-${id}">user@minios:~$</span>
        <input id="term-in-${id}" autocomplete="off" spellcheck="false" placeholder="команда MiniOS…"/>
      </div>
    </div>
  `, 760, 420);
  const out = el.querySelector(`#term-out-${id}`);
  const input = el.querySelector(`#term-in-${id}`);
  const ps1 = el.querySelector(`#term-ps1-${id}`);

  function print(text, cls = '') {
    const span = document.createElement('span');
    if (cls) span.className = cls;
    span.textContent = text;
    out.appendChild(span);
    out.scrollTop = out.scrollHeight;
  }
  print('MiniOS Terminal — введите help или ls\n', 'ok');

  async function run(cmd) {
    if (!cmd.trim()) return;
    print(`$ ${cmd}\n`, 'cmd');
    state.termHistory.unshift(cmd);
    state.termIdx = -1;
    try {
      const res = await api('/api/exec', { method: 'POST', body: JSON.stringify({ cmd }) });
      if (res.output) print(res.output.endsWith('\n') ? res.output : res.output + '\n');
      if (res.cwd) {
        state.cwd = res.cwd;
        const short = res.cwd.replace(/^\/home\/user/, '~');
        ps1.textContent = `${res.user || state.user}@minios:${short}$`;
      }
      if (res.user) state.user = res.user;
    } catch (e) {
      print('error: ' + e.message + '\n', 'err');
    }
  }

  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      const v = input.value;
      input.value = '';
      run(v);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (state.termIdx < state.termHistory.length - 1) {
        state.termIdx++;
        input.value = state.termHistory[state.termIdx] || '';
      }
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (state.termIdx > 0) {
        state.termIdx--;
        input.value = state.termHistory[state.termIdx] || '';
      } else {
        state.termIdx = -1;
        input.value = '';
      }
    }
  });
  setTimeout(() => input.focus(), 50);
}

function appFiles() {
  const { id, el } = makeWindow('files', 'Files', '📁', `
    <div class="files">
      <div class="files-bar">
        <button data-act="up">↑</button>
        <button data-act="home">Home</button>
        <button data-act="root">/</button>
        <input id="files-path-${id}" value="/home/user"/>
        <button data-act="go">Go</button>
        <button data-act="refresh">↻</button>
      </div>
      <div class="files-list" id="files-list-${id}"></div>
    </div>
  `, 780, 480);

  const pathInput = el.querySelector(`#files-path-${id}`);
  const list = el.querySelector(`#files-list-${id}`);
  let current = '/home/user';

  async function load(path) {
    try {
      const data = await api('/api/fs/list?path=' + encodeURIComponent(path));
      current = data.path;
      pathInput.value = current;
      list.innerHTML = '';
      if (current !== '/') {
        const up = document.createElement('div');
        up.className = 'file-row';
        up.innerHTML = `<div>📂</div><div class="nm">..</div><div class="meta">dir</div><div class="meta"></div>`;
        up.onclick = () => {
          const p = current.replace(/\/[^/]+\/?$/, '') || '/';
          load(p === '' ? '/' : p);
        };
        list.appendChild(up);
      }
      for (const item of data.entries) {
        const row = document.createElement('div');
        row.className = 'file-row';
        const isDir = item.type === 'dir';
        row.innerHTML = `
          <div>${isDir ? '📁' : '📄'}</div>
          <div class="nm">${item.name}</div>
          <div class="meta">${isDir ? 'dir' : (item.size + ' B')}</div>
          <div class="meta">${item.mtime || ''}</div>`;
        row.onclick = () => {
          const p = (current.endsWith('/') ? current : current + '/') + item.name;
          if (isDir) load(p);
          else openFilePreview(item.name, p);
        };
        list.appendChild(row);
      }
    } catch (e) {
      toast(e.message);
    }
  }

  el.querySelector('[data-act="go"]').onclick = () => load(pathInput.value || '/');
  el.querySelector('[data-act="refresh"]').onclick = () => load(current);
  el.querySelector('[data-act="home"]').onclick = () => load('/home/user');
  el.querySelector('[data-act="root"]').onclick = () => load('/');
  el.querySelector('[data-act="up"]').onclick = () => {
    const p = current.replace(/\/[^/]+\/?$/, '') || '/';
    load(p === '' ? '/' : p);
  };
  pathInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') load(pathInput.value); });
  load(current);
}

function openFilePreview(name, path) {
  makeWindow('preview', name, '📄', `
    <div class="editor">
      <textarea id="prev-${btoa(path).replace(/=/g,'')}" readonly style="color:#9aa0a6"></textarea>
      <div class="editor-bar">
        <button class="secondary" onclick="this.closest('.window').querySelector('.btn.close').click()">Close</button>
      </div>
    </div>
  `, 640, 420);
  const ta = document.querySelector(`#prev-${btoa(path).replace(/=/g,'')}`);
  api('/api/fs/read?path=' + encodeURIComponent(path)).then(d => {
    ta.value = d.content || '';
    ta.style.color = '#c9d1d9';
  }).catch(e => { ta.value = 'Error: ' + e.message; });
}

function appEditor() {
  const { id, el } = makeWindow('editor', 'Editor', '📝', `
    <div class="editor">
      <div class="files-bar" style="background:#161b22">
        <input id="ed-path-${id}" placeholder="/home/user/notes.txt" value="/home/user/notes.txt"/>
        <button data-act="load">Open</button>
        <button data-act="save">Save</button>
      </div>
      <textarea id="ed-body-${id}" placeholder="Текст файла…"></textarea>
    </div>
  `, 720, 480);
  const path = el.querySelector(`#ed-path-${id}`);
  const body = el.querySelector(`#ed-body-${id}`);
  el.querySelector('[data-act="load"]').onclick = async () => {
    try {
      const d = await api('/api/fs/read?path=' + encodeURIComponent(path.value));
      body.value = d.content || '';
      toast('Открыто');
    } catch (e) { toast(e.message); }
  };
  el.querySelector('[data-act="save"]').onclick = async () => {
    try {
      await api('/api/fs/write', { method: 'POST', body: JSON.stringify({ path: path.value, content: body.value }) });
      toast('Сохранено');
    } catch (e) { toast(e.message); }
  };
}

function appBrowser() {
  const { id, el } = makeWindow('browser', 'Browser', '🌐', `
    <div class="browser">
      <div class="browser-bar">
        <button data-act="home">Home</button>
        <input id="br-url-${id}" placeholder="https://example.com или minios://about"/>
        <button data-act="go">Go</button>
      </div>
      <div class="browser-home" id="br-home-${id}">
        <h1>MDE Browser</h1>
        <p>Простой браузер внутри MiniOS Desktop. Внешние сайты открываются в iframe (могут блокироваться X-Frame-Options).</p>
        <div class="quick-links">
          <a class="ql" data-url="minios://about"><div class="ico">ℹ️</div>About</a>
          <a class="ql" data-url="https://example.com"><div class="ico">🌐</div>Example</a>
          <a class="ql" data-url="https://wikipedia.org"><div class="ico">📚</div>Wikipedia</a>
          <a class="ql" data-url="minios://help"><div class="ico">❓</div>Help</a>
        </div>
      </div>
      <iframe class="browser-frame" id="br-frame-${id}" style="display:none" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe>
    </div>
  `, 860, 560);

  const urlIn = el.querySelector(`#br-url-${id}`);
  const home = el.querySelector(`#br-home-${id}`);
  const frame = el.querySelector(`#br-frame-${id}`);

  function showHome() {
    home.style.display = 'block';
    frame.style.display = 'none';
    frame.src = 'about:blank';
  }
  function navigate(raw) {
    let u = (raw || urlIn.value || '').trim();
    if (!u) return showHome();
    if (u.startsWith('minios://')) {
      showHome();
      if (u === 'minios://about') openApp('about');
      if (u === 'minios://help') openApp('terminal');
      return;
    }
    if (!/^https?:\/\//i.test(u)) u = 'https://' + u;
    urlIn.value = u;
    home.style.display = 'none';
    frame.style.display = 'block';
    frame.src = u;
  }
  el.querySelector('[data-act="go"]').onclick = () => navigate();
  el.querySelector('[data-act="home"]').onclick = showHome;
  urlIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') navigate(); });
  home.querySelectorAll('.ql').forEach(a => a.addEventListener('click', (e) => {
    e.preventDefault(); navigate(a.dataset.url);
  }));
}

function appSettings() {
  makeWindow('settings', 'Settings', '⚙️', `
    <div class="panel">
      <h1>Настройки</h1>
      <div class="card">
        <h2>Рабочий стол</h2>
        <p style="color:var(--text-dim);font-size:13px">MDE — веб-окружение MiniOS. Окна перетаскиваются за заголовок, масштабируются за правый нижний угол.</p>
      </div>
      <div class="card">
        <h2>Горячие клавиши</h2>
        <div class="kv">
          <div class="k">Ctrl/⌘ + L</div><div>Launcher</div>
          <div class="k">Esc</div><div>Закрыть launcher</div>
        </div>
      </div>
      <div class="card">
        <h2>Сервер</h2>
        <p style="font-size:13px;color:var(--text-dim)">Остановите MDE в терминале MiniOS через Ctrl+C.</p>
      </div>
    </div>
  `, 520, 400);
}

async function appAbout() {
  let info = {};
  try { info = await api('/api/info'); } catch (_) {}
  makeWindow('about', 'About MDE', 'ℹ️', `
    <div class="panel">
      <h1>MiniOS Desktop Environment</h1>
      <div class="card">
        <div class="kv">
          <div class="k">Product</div><div>MDE</div>
          <div class="k">MiniOS</div><div>${info.version || '?'}</div>
          <div class="k">User</div><div>${info.user || '?'}</div>
          <div class="k">CWD</div><div>${info.cwd || '?'}</div>
          <div class="k">VFS nodes</div><div>${info.vfs_nodes ?? '?'}</div>
          <div class="k">Host</div><div>${info.host || '?'}</div>
          <div class="k">Python</div><div>${info.python || '?'}</div>
        </div>
      </div>
      <p style="color:var(--text-dim);font-size:13px;margin-top:12px">
        ChromeOS-inspired shell поверх учебного симулятора MiniOS. Терминал и Files работают с реальной VFS.
      </p>
    </div>
  `, 480, 420);
}

async function appFetch() {
  try {
    const d = await api('/api/exec', { method: 'POST', body: JSON.stringify({ cmd: 'uname' }) });
    const info = await api('/api/info');
    makeWindow('fetch', 'System', '📊', `
      <div class="panel">
        <h1>System information</h1>
        <div class="card"><pre style="font-family:var(--mono);font-size:12px;white-space:pre-wrap">${
          [
            'OS        MiniOS',
            'Version   ' + (info.version || ''),
            'User      ' + (info.user || ''),
            'CWD       ' + (info.cwd || ''),
            'VFS       ' + (info.vfs_nodes ?? '') + ' nodes',
            'Host      ' + (info.host || ''),
            'Python    ' + (info.python || ''),
            'uname     ' + ((d.output || '').trim()),
          ].join('\\n')
        }</pre></div>
      </div>
    `, 480, 380);
  } catch (e) {
    toast(e.message);
  }
}

// First-run welcome
setTimeout(() => openApp('about'), 400);
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# HTTP backend bound to MiniOS os_api
# ---------------------------------------------------------------------------

class MDEState:
    def __init__(self, os_api: Any):
        self.os_api = os_api
        self.lock = threading.RLock()


def make_handler(state: MDEState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # quieter server log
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
                    # limit preview size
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
                # block dangerous long-running / nested mde
                first = cmd.split()[0] if cmd.split() else ""
                if first in ("mde", "exit"):
                    self._json(400, {"error": f"команда '{first}' недоступна из MDE Terminal"})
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
    print(f"\n  MDE (MiniOS Desktop Environment)")
    print(f"  → Откройте в браузере: {url}")
    print(f"  → Остановка: Ctrl+C\n")
    try:
        # try to open browser on host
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
