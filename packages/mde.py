"""MDE 2.0 — рабочий стол MiniOS. Запуск: mde [--port 8080]"""
import ctypes, json, os, platform, re, secrets, shutil, signal, subprocess, sys, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

DESKTOP_HTML = r"""<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>MDE</title><style>
*{box-sizing:border-box;margin:0;padding:0}
body{height:100vh;overflow:hidden;font:13px "Segoe UI",system-ui,sans-serif;color:#e8eaed;background:linear-gradient(150deg,#4a9fe8,#0d47a1)}
body.dark{background:linear-gradient(150deg,#232526,#414345)}body.violet{background:linear-gradient(150deg,#8e2de2,#2a0845)}
button,input,textarea,select{font:inherit;color:inherit;background:#35363a;border:0;border-radius:6px;padding:6px 10px;outline:0}
button{cursor:pointer}button:hover{background:#4a4b50}
#desk{position:fixed;inset:0 0 44px}
.win{position:absolute;display:flex;flex-direction:column;background:#202124;border-radius:10px;overflow:hidden;box-shadow:0 12px 40px #0008;resize:both;min-width:340px;min-height:220px}
.win.max{inset:0!important;width:auto!important;height:auto!important}
.titlebar{display:flex;gap:6px;align-items:center;padding:5px 8px;background:#292a2d;cursor:grab;user-select:none}.title{flex:1}
.window-body{flex:1;min-height:0;display:flex;flex-direction:column}
.bar{display:flex;gap:5px;padding:6px;align-items:center}.grow{flex:1;min-width:0}.list{flex:1;overflow:auto;padding:4px 8px}
.row{display:grid;grid-template-columns:1fr 100px 70px;gap:8px;padding:5px;border-radius:6px}.row:hover,.row.sel{background:#8ab4f833}
textarea{flex:1;resize:none;border-radius:0;background:#111;font-family:Consolas,monospace}
iframe{flex:1;border:0;background:#fff}pre{white-space:pre-wrap;font-family:Consolas,monospace}
#task{position:fixed;inset:auto 0 0;height:44px;display:flex;gap:5px;align-items:center;padding:0 8px;background:#202124ee;z-index:99999}
#menu{position:fixed;left:8px;bottom:50px;display:none;flex-direction:column;gap:4px;padding:8px;background:#292a2d;border-radius:10px;z-index:99999;min-width:190px}
meter{width:100%}
</style></head><body><div id="desk"></div><div id="menu"></div>
<div id="task"><button id="start">◉ Пуск</button><span id="tasks" class="grow"></span><span id="clock"></span></div>
<script>
let z = 10, count = 0;
const $ = s => document.querySelector(s);
function el(tag, props, ...kids) { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; }
const btn = (text, onclick, title) => el('button', {textContent: text, onclick, title: title || ''});
async function api(path, opts) {
  const r = await fetch(path, opts), d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || r.statusText);
  return d;
}
const post = (path, data) => api(path, {method: 'POST', body: JSON.stringify(data)});
const fail = e => alert(e.message);
function makeWindow(app, title, icon, bodyHtml, w = 700, h = 450) {
  const body = el('div', {className: 'window-body', innerHTML: bodyHtml});
  const name = el('span', {className: 'title', innerHTML: icon + ' ' + title});
  const bar = el('div', {className: 'titlebar'}, name);
  const win = el('div', {className: 'win'}, bar, body);
  const n = count++ % 8;
  Object.assign(win.style, {width: w + 'px', height: h + 'px', left: 40 + n * 28 + 'px', top: 20 + n * 24 + 'px'});
  const front = () => { win.style.display = 'flex'; win.style.zIndex = ++z; };
  const task = btn(icon + ' ' + title, () => {
    if (win.style.display !== 'none' && +win.style.zIndex === z) win.style.display = 'none'; else front();
  });
  const api_ = {el: win, body, canClose: () => true,
    title: t => { name.textContent = task.textContent = icon + ' ' + t; }};
  bar.append(btn('—', () => win.style.display = 'none'), btn('▢', () => win.classList.toggle('max')),
    btn('✕', () => { if (api_.canClose()) { win.remove(); task.remove(); } }));
  win.onmousedown = front;
  bar.onmousedown = e => {
    if (e.target.tagName === 'BUTTON' || win.classList.contains('max')) return;
    const x = e.clientX - win.offsetLeft, y = e.clientY - win.offsetTop;
    document.body.style.userSelect = 'none';
    onmousemove = m => { win.style.left = m.clientX - x + 'px'; win.style.top = Math.max(0, m.clientY - y) + 'px'; };
    onmouseup = () => { onmousemove = onmouseup = null; document.body.style.userSelect = ''; };
  };
  $('#desk').append(win); $('#tasks').append(task); front();
  return api_;
}
function appTerminal() {
  const w = makeWindow('terminal', 'Терминал', '💻', '');
  const out = el('pre', {className: 'list'}), inp = el('input', {placeholder: 'команда MiniOS'}), hist = [];
  let i = 0;
  w.body.append(out, inp); inp.focus();
  inp.onkeydown = async e => {
    if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      e.preventDefault(); i = Math.max(0, Math.min(hist.length, i + (e.key === 'ArrowUp' ? -1 : 1))); inp.value = hist[i] || '';
    }
    if (e.key !== 'Enter' || !inp.value.trim()) return;
    const cmd = inp.value; inp.value = ''; i = hist.push(cmd);
    if (cmd === 'clear') return out.textContent = '';
    out.append('$ ' + cmd + '\n');
    try { out.append((await post('/api/exec', {cmd})).output); } catch (x) { out.append(x.message + '\n'); }
    out.scrollTop = out.scrollHeight;
  };
}
function appNotepad(path = '/home/user/notes.txt') {
  const w = makeWindow('notepad', 'Блокнот', '📝', '');
  const file = el('input', {className: 'grow', value: path}), text = el('textarea', {spellcheck: false});
  const info = el('div', {className: 'bar'});
  let saved = '';
  const update = () => {
    info.textContent = `Символов: ${text.value.length} · строк: ${text.value.split('\n').length}`;
    w.title((text.value !== saved ? '● ' : '') + file.value.split('/').pop());
  };
  const discard = () => text.value === saved || confirm('Отбросить несохранённые изменения?');
  const open = async () => {
    try { text.value = saved = (await api('/api/fs/read?path=' + encodeURIComponent(file.value))).content; }
    catch (e) { fail(e); }
    update();
  };
  const save = async () => {
    try { await post('/api/fs/write', {path: file.value, content: text.value}); saved = text.value; update(); } catch (e) { fail(e); }
  };
  w.body.append(el('div', {className: 'bar'}, btn('Новый', () => { if (discard()) { text.value = saved = ''; file.value = '/home/user/new.txt'; update(); } }),
    file, btn('Открыть', () => discard() && open()), btn('Сохранить', save, 'Ctrl+S'),
    btn('Перенос', () => text.wrap = text.wrap === 'off' ? 'soft' : 'off')), text, info);
  w.canClose = discard;
  text.oninput = update;
  w.el.onkeydown = e => { if ((e.ctrlKey || e.metaKey) && e.code === 'KeyS') { e.preventDefault(); save(); } };
  if (arguments.length) open(); else update();
}
function appFiles() {
  const w = makeWindow('files', 'Файлы', '📁', '');
  const path = el('input', {className: 'grow'}), list = el('div', {className: 'list'});
  let cur = '/home/user', sel = null;
  const join = n => cur.replace(/\/$/, '') + '/' + n;
  async function load(p = cur) {
    try {
      const d = await api('/api/fs/list?path=' + encodeURIComponent(p));
      cur = path.value = d.path; sel = null; list.textContent = '';
      for (const f of d.entries) {
        const dir = f.type === 'dir';
        const row = el('div', {className: 'row'}, el('span', {textContent: (dir ? '📁 ' : '📄 ') + f.name}),
          el('span', {textContent: dir ? '' : f.size + ' B'}), el('span', {textContent: f.type}));
        row.onclick = () => { list.querySelector('.sel')?.classList.remove('sel'); row.classList.add('sel'); sel = f.name; };
        row.ondblclick = () => dir ? load(join(f.name)) : appNotepad(join(f.name));
        list.append(row);
      }
    } catch (e) { fail(e); }
  }
  const act = async (op, p, extra) => { try { await post('/api/fs/' + op, {path: p, ...extra}); load(); } catch (e) { fail(e); } };
  const ask = (q, v) => prompt(q, v || '');
  path.onkeydown = e => e.key === 'Enter' && load(path.value);
  w.body.append(el('div', {className: 'bar'}, btn('↑', () => load(cur + '/..')), path, btn('↻', () => load()),
    btn('+📁', () => { const n = ask('Имя папки'); if (n) act('mkdir', join(n)); }),
    btn('+📄', () => { const n = ask('Имя файла'); if (n) appNotepad(join(n)); }),
    btn('✎', () => { const n = sel && ask('Новое имя', sel); if (n) act('rename', join(sel), {to: join(n)}); }),
    btn('🗑', () => sel && confirm('Удалить ' + sel + '?') && act('delete', join(sel)))), list);
  load();
}
function appBrowser() {
  const w = makeWindow('browser', 'Браузер', '🌐', '', 900, 560);
  const addr = el('input', {className: 'grow', placeholder: 'Адрес или поисковый запрос'});
  const frame = el('iframe'), hist = [];
  const mode = el('select', {}, el('option', {value: 'read', textContent: 'Без скриптов'}), el('option', {value: 'live', textContent: 'Напрямую'}));
  let pos = -1;
  const url = s => /^https?:\/\//i.test(s) ? s : /^\S+\.\S+$/.test(s) ? 'https://' + s : 'https://html.duckduckgo.com/html/?q=' + encodeURIComponent(s);
  async function show() {
    const u = addr.value = hist[pos];
    frame.removeAttribute('srcdoc'); frame.removeAttribute('src');
    if (mode.value === 'live') {
      if (new URL(u).port === location.port && /^(localhost|127\.)/.test(new URL(u).hostname)) return;
      frame.sandbox = 'allow-scripts allow-same-origin allow-forms'; frame.src = u; return;
    }
    frame.sandbox = 'allow-same-origin';   // без allow-scripts: чужой код не выполняется
    w.title('Загрузка…');
    try {
      const d = await api('/api/web?url=' + encodeURIComponent(u));
      if (u !== hist[pos]) return;
      frame.onload = () => {
        const doc = frame.contentDocument;
        w.title(doc.title || 'Браузер');
        doc.addEventListener('click', e => {
          const a = e.target.closest('a[href]');
          if (a) { e.preventDefault(); if (/^https?:/.test(a.href)) go(a.href); }
        });
      };
      frame.srcdoc = d.html;
    } catch (e) { frame.srcdoc = ''; fail(e); }
  }
  function go(s) { if (!s.trim()) return; hist.splice(++pos, Infinity, url(s.trim())); show(); }
  const step = n => { if (hist[pos + n]) { pos += n; show(); } };
  addr.onkeydown = e => e.key === 'Enter' && go(addr.value);
  mode.onchange = () => pos >= 0 && show();
  const marks = el('div', {className: 'bar'});
  const draw = () => marks.replaceChildren(...JSON.parse(localStorage.marks || '["https://wikipedia.org"]')
    .map(m => btn(new URL(m).hostname, () => go(m), m)));
  const star = () => { if (pos < 0) return;
    const m = new Set(JSON.parse(localStorage.marks || '[]')); m.has(hist[pos]) ? m.delete(hist[pos]) : m.add(hist[pos]);
    localStorage.marks = JSON.stringify([...m]); draw(); };
  w.body.append(el('div', {className: 'bar'}, btn('←', () => step(-1)), btn('→', () => step(1)), btn('↻', () => pos >= 0 && show()),
    addr, btn('★', star), mode, btn('↗', () => pos >= 0 && open(hist[pos], '_blank', 'noopener'), 'В обычной вкладке')), marks, frame);
  draw();
}
function appMonitor() {
  const w = makeWindow('monitor', 'Диспетчер задач', '📊', '', 640, 500);
  const stats = el('div', {className: 'bar'}), list = el('div', {className: 'list'});
  w.body.append(stats, list);
  async function tick() {
    if (!w.el.isConnected) return;
    try {
      const d = await api('/api/system'), gb = n => (n / 2 ** 30).toFixed(1) + ' ГБ';
      const gauge = (label, used, total) => el('div', {className: 'grow'}, `${label}: ${gb(used)} / ${gb(total)}`,
        el('meter', {max: total || 1, value: used}));
      stats.replaceChildren(gauge('Память ПК', d.mem[0] - d.mem[1], d.mem[0]), gauge('Диск ПК', d.disk[0], d.disk[1]));
      const rows = (title, items, kind) => [el('h3', {textContent: title}), ...items.map(([pid, name, kb]) =>
        el('div', {className: 'row'}, el('span', {textContent: pid + '  ' + name}),
          el('span', {textContent: (kb / 1024).toFixed(1) + ' МБ'}),
          btn('Снять', () => confirm('Завершить ' + name + '?') && post('/api/kill', {pid, kind}).then(tick, fail))))];
      list.replaceChildren(...rows('Задания MiniOS', d.jobs, 'job'), ...rows('Процессы ПК (топ 40 по памяти)', d.procs, 'host'));
    } catch (e) { stats.textContent = e.message; }
    setTimeout(tick, 3000);
  }
  tick();
}
function appSettings() {
  const w = makeWindow('settings', 'Настройки', '⚙️', '', 340, 220);
  w.body.append(el('div', {className: 'bar'}, 'Обои: ', ...[['Синие', ''], ['Тёмные', 'dark'], ['Фиолет', 'violet']]
    .map(([t, c]) => btn(t, () => document.body.className = localStorage.wall = c))));
}
document.body.className = localStorage.wall || '';
$('#menu').append(...[['💻 Терминал', () => appTerminal()], ['📁 Файлы', () => appFiles()], ['📝 Блокнот', () => appNotepad()],
  ['🌐 Браузер', () => appBrowser()], ['📊 Диспетчер задач', () => appMonitor()], ['⚙️ Настройки', () => appSettings()]]
  .map(([t, f]) => btn(t, () => { $('#menu').style.display = 'none'; f(); })));
$('#start').onclick = () => $('#menu').style.display = $('#menu').style.display === 'flex' ? 'none' : 'flex';
setInterval(() => $('#clock').textContent = new Date().toLocaleString('ru', {weekday: 'short', hour: '2-digit', minute: '2-digit'}), 1000);
</script></body></html>"""


def memory():
    """(всего, доступно) в байтах."""
    if os.name == "nt":
        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + \
                       [(n, ctypes.c_ulonglong) for n in ("total", "avail", "a", "b", "c", "d", "e")]
        s = Status(length=ctypes.sizeof(Status))
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
        return s.total, s.avail
    try:
        info = dict(line.split(":") for line in open("/proc/meminfo"))
        return tuple(int(info[k].split()[0]) * 1024 for k in ("MemTotal", "MemAvailable"))
    except OSError:
        return 0, 0


def processes():
    """[pid, имя, КБ] — 40 самых тяжёлых."""
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             errors="replace").stdout
        rows = [[int(p[1]), p[0], int(re.sub(r"\D", "", p[-1]) or 0)]
                for p in (line.strip('"').split('","') for line in out.splitlines()) if len(p) >= 5]
    else:
        out = subprocess.run(["ps", "-axo", "pid=,rss=,comm="], capture_output=True, text=True).stdout
        rows = [[int(p[0]), p[2], int(p[1])] for p in (line.split(None, 2) for line in out.splitlines()) if len(p) == 3]
    return sorted(rows, key=lambda r: -r[2])[:40]


class MDEState:
    def __init__(self, os_api):
        self.os_api, self.lock, self.token = os_api, threading.RLock(), secrets.token_urlsafe(24)


def make_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8", "replace"), "application/json")

        def _read_json(self):
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")

        def allowed(self):
            host = f"127.0.0.1:{self.server.server_address[1]}"
            return (self.headers.get("Host") == host and self.headers.get("Origin") in (None, "http://" + host)
                    and f"mde={state.token}" in self.headers.get("Cookie", "").split("; "))

        def do_GET(self):
            url, api = urlsplit(self.path), state.os_api
            query = parse_qs(url.query)
            if url.query == "t=" + state.token:
                self.send_response(303)
                self.send_header("Set-Cookie", f"mde={state.token}; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Location", "/")
                return self.end_headers()
            if not self.allowed():
                return self._json(403, {"error": "откройте ссылку из терминала"})
            try:
                if url.path == "/":
                    return self._send(200, DESKTOP_HTML.encode())
                if url.path == "/api/system":
                    disk = shutil.disk_usage(os.path.expanduser("~"))
                    jobs = [[p.pid, p.name, p.memory] for p in api.processes.list() if p.pid in api.jobs]
                    return self._json(200, {"mem": memory(), "disk": [disk.used, disk.total],
                                            "jobs": jobs, "procs": processes()})
                if url.path == "/api/web":
                    target = query["url"][0]
                    if urlsplit(target).scheme not in ("http", "https"):
                        raise ValueError("только http и https")
                    request = urllib.request.Request(target, headers={"User-Agent": "Mozilla/5.0 MDE/2.0"})
                    with urllib.request.urlopen(request, timeout=15) as r:
                        ctype, final = r.headers.get_content_type(), r.geturl()
                        text = r.read(2_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
                    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
                    if ctype != "text/html":
                        text = "<pre>" + esc(text if ctype.startswith("text/") else f"Тип {ctype}: откройте кнопкой ↗") + "</pre>"
                    return self._json(200, {"html": f'<base href="{esc(final)}">' + text})
                with state.lock:
                    path = query["path"][0]
                    if url.path == "/api/fs/list":
                        entries = [{"name": n, "type": d["type"], "size": len(
                            api.vfs.payload(d) if hasattr(api.vfs, "payload") else d["content"].encode())}
                            for n, d in api.vfs.listdir(path, "/", api.user, True)]
                        return self._json(200, {"path": api.vfs.normalize(path), "entries": entries})
                    if url.path == "/api/fs/read":
                        content = api.vfs.read(path, "/", api.user)
                        if "\0" in content or "\ufffd" in content:
                            raise ValueError("бинарный файл не открывается в блокноте")
                        return self._json(200, {"content": content})
                self._json(404, {"error": "not found"})
            except Exception as exc:
                self._json(400, {"error": str(exc)})

        def do_POST(self):
            if not self.allowed():
                return self._json(403, {"error": "нет доступа"})
            api = state.os_api
            try:
                body = self._read_json()
                with state.lock:
                    if self.path == "/api/exec":
                        first = (body["cmd"].split() or [""])[0]
                        if first in ("mde", "exit", "su", "sudo", "passwd", "python", "java") \
                                or first in api.installed or first.endswith(".py"):
                            raise ValueError(f"{first}: запустите эту команду в консоли MiniOS")
                        out = api.execute(body["cmd"], background_allowed=False)
                        return self._json(200, {"output": re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out)})
                    if self.path == "/api/kill":
                        pid = int(body["pid"])
                        if body["kind"] == "job":
                            arg = f"%{pid}" if hasattr(api, "cmd_jobs") else str(pid)
                            api.cmd_kill([arg], "")
                        elif pid <= 4 or pid == os.getpid() or api.user not in ("user", "root"):
                            raise PermissionError("этот процесс завершать нельзя")
                        else:
                            os.kill(pid, signal.SIGTERM)
                    elif self.path == "/api/fs/write":
                        api.vfs.write(body["path"], body["content"], "/", api.user)
                    elif self.path == "/api/fs/mkdir":
                        api.vfs.mkdir(body["path"], "/", api.user)
                    elif self.path == "/api/fs/delete":
                        api.vfs.remove(body["path"], "/", api.user, True)
                    elif self.path == "/api/fs/rename":
                        api.vfs.move(body["path"], body["to"], "/", api.user)
                    else:
                        return self._json(404, {"error": "not found"})
                self._json(200, {})
            except Exception as exc:
                self._json(400, {"error": str(exc)})

    return Handler


def main(args, stdin, os_api):
    port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
    state = MDEState(os_api)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    url = f"http://127.0.0.1:{port}/?t={state.token}"
    # MiniOS перехватывает print пакетов, поэтому пишем в настоящий stdout
    print(f"MDE: {url}\nСтоп: Ctrl+C. Ссылку никому не передавайте.", file=sys.__stdout__, flush=True)
    import webbrowser
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return "MDE остановлен"
