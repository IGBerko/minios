#!/usr/bin/env python3
"""MiniOS Real: SQLite-диск, программы хоста в PTY, процессы хоста, терминал в MDE.
Положите рядом minios.py (0.3.0) и mde.py. Запуск: python minios_real.py"""
import base64, contextlib, json, os, re, secrets, select, shutil, signal, sqlite3
import subprocess, sys, threading, time, types, urllib.parse
from collections.abc import MutableMapping
from http.server import ThreadingHTTPServer
from pathlib import Path
import minios
from minios import CommandError

HERE = Path(__file__).resolve().parent
CAPACITY, BLOCK = 5 * 1024**3, 1024 * 1024
COLS = {"type": "type", "owner": "owner", "group": "grp", "mode": "mode", "mtime": "mtime"}


class Node(MutableMapping):
    def __init__(self, fs, ino): self.fs, self.ino = fs, ino
    def raw(self):
        return b"".join(r[0] for r in self.fs.q("SELECT data FROM blocks WHERE ino=? ORDER BY n", self.ino))
    def store(self, raw):
        self.fs.q("DELETE FROM blocks WHERE ino=?", self.ino)
        for i in range(0, len(raw), BLOCK):
            self.fs.q("INSERT INTO blocks VALUES(?,?,?)", self.ino, i // BLOCK, raw[i:i + BLOCK])
        self.fs.q("UPDATE inodes SET size=? WHERE ino=?", len(raw), self.ino)
    def __getitem__(self, k):
        if k == "content": return self.raw().decode("utf-8", "replace")
        return self.fs.q(f"SELECT {COLS[k]} FROM inodes WHERE ino=?", self.ino)[0][0]
    def __setitem__(self, k, v):
        if k == "content": self.store(v.encode())
        else: self.fs.q(f"UPDATE inodes SET {COLS[k]}=? WHERE ino=?", v, self.ino)
    def __delitem__(self, k): raise KeyError(k)
    def __iter__(self): return iter([*COLS, "content"])
    def __len__(self): return len(COLS) + 1


class Nodes(MutableMapping):
    """path -> inode. pop() не удаляет данные: им пользуется mv."""
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        self.db.executescript("""PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS inodes(ino INTEGER PRIMARY KEY, path TEXT UNIQUE,
            type TEXT, owner TEXT, grp TEXT, mode INT, mtime TEXT, size INT DEFAULT 0);
          CREATE TABLE IF NOT EXISTS blocks(ino INT, n INT, data BLOB, PRIMARY KEY(ino,n));""")
        page = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute(f"PRAGMA max_page_count={CAPACITY // page}")
    def q(self, sql, *a):
        with self.lock: return self.db.execute(sql, a).fetchall()
    def __getitem__(self, path):
        row = self.q("SELECT ino FROM inodes WHERE path=?", path)
        if not row: raise KeyError(path)
        return Node(self, row[0][0])
    def __setitem__(self, path, v):
        with self.lock:
            if path in self: del self[path]
            if isinstance(v, Node):
                self.q("UPDATE inodes SET path=? WHERE ino=?", path, v.ino)
                return
            ino = self.db.execute("INSERT INTO inodes(path,type,owner,grp,mode,mtime) VALUES(?,?,?,?,?,?)",
                                  (path, *(v[k] for k in COLS))).lastrowid
            Node(self, ino).store(base64.b64decode(v["content"]) if v.get("encoding") == "base64"
                                  else v["content"].encode("utf-8", "surrogateescape"))
    def __delitem__(self, path):
        ino = self[path].ino
        self.q("DELETE FROM blocks WHERE ino=?", ino)
        self.q("DELETE FROM inodes WHERE ino=?", ino)
    def pop(self, path): return self[path]
    def __iter__(self): return iter([r[0] for r in self.q("SELECT path FROM inodes")])
    def __len__(self): return self.q("SELECT COUNT(*) FROM inodes")[0][0]


class SqliteVFS(minios.VirtualFileSystem):
    def _load_or_format(self):
        nodes = Nodes(self.disk)
        self.data = {"version": 2, "nodes": nodes}
        if not len(nodes):
            old = self.disk.with_suffix(".img")  # перенос JSON-диска
            if old.exists():
                loaded = json.loads(old.read_text(encoding="utf-8"))
                for path, node in loaded["nodes"].items(): nodes[path] = node
                self.data["version"] = loaded.get("version", 1)
            else:
                for p in ("/", "/bin", "/home", "/etc", "/var", "/var/log", "/var/lib", "/usr", "/usr/bin"):
                    self._put(p, "dir", "", "root", 0o755)
                self._put("/var/log/syslog", "file", "", "root", 0o644)
        self._migrate()
    def _save(self):
        if not self._batch: self.data["nodes"].db.commit()
    @staticmethod
    def payload(node): return node.raw()
    def used(self): return self.data["nodes"].q("SELECT COALESCE(SUM(size),0) FROM inodes")[0][0]
    def write_bytes(self, path, raw, cwd, user, append=False, create=True):
        with self.lock:
            key = self.resolve(path, cwd, user=user)
            node = self.data["nodes"].get(key)
            if node is None:
                if not create: raise FileNotFoundError(path)
                self._parent_dir(key, user)
            else:
                if node["type"] != "file": raise IsADirectoryError(path)
                self._check(node, user, 2)
                if append: raw = node.raw() + raw
            if self.used() + len(raw) - (len(node.raw()) if node else 0) > CAPACITY:
                raise OSError("Нет места на виртуальном диске")
            if node is None:
                self._put(key, "file", "", user, 0o644)
                node = self.data["nodes"][key]
            node.store(raw)
            node["mtime"] = minios.now()
            self._save()


class PTY:
    def __init__(self, argv, cols=80, rows=24, env=None):
        env = dict(env or os.environ, TERM="xterm-256color")
        if os.name == "nt":
            try: from winpty import PtyProcess
            except ImportError: raise RuntimeError("Установите pywinpty: pip install pywinpty")
            self.proc = PtyProcess.spawn(argv, dimensions=(rows, cols), env=env)
        else:
            import pty
            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                try: os.execvpe(argv[0], argv, env)
                finally: os._exit(127)
            self.resize(cols, rows)
    def read(self, timeout):
        """bytes; b'' — нет данных; None — процесс закрыл терминал."""
        try:
            if os.name == "nt":  # чтение pywinpty блокирующее
                return self.proc.read(4096).encode()
            if not select.select([self.fd], [], [], timeout)[0]: return b""
            return os.read(self.fd, 4096) or None
        except (OSError, EOFError): return None
    def write(self, data):
        if os.name == "nt": self.proc.write(data.decode("utf-8", "replace"))
        else:
            while data: data = data[os.write(self.fd, data):]
    def resize(self, cols, rows):
        if os.name == "nt": return self.proc.setwinsize(rows, cols)
        import fcntl, struct, termios
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    def close(self):
        if os.name == "nt":
            self.proc.terminate(force=True)
            return 0
        os.close(self.fd)
        done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            time.sleep(0.2)
            done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            os.kill(self.pid, signal.SIGKILL)
            status = os.waitpid(self.pid, 0)[1]
        return os.waitstatus_to_exitcode(status)

    def attach(self):
        out = sys.__stdout__
        def show(data): out.buffer.write(data); out.flush()
        if os.name == "nt":
            import msvcrt
            def pump():
                while (data := self.read(0)) is not None: show(data)
            reader = threading.Thread(target=pump, daemon=True); reader.start()
            arrows = {"H": "A", "P": "B", "M": "C", "K": "D"}
            while reader.is_alive():
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in "\x00\xe0": ch = "\x1b[" + arrows.get(msvcrt.getwch(), "")
                    self.write(ch.encode())
                else: time.sleep(0.01)
            return self.close()
        import termios, tty
        old = termios.tcgetattr(0)
        try:
            tty.setraw(0)
            while True:
                ready = select.select([0, self.fd], [], [], 0.2)[0]
                if self.fd in ready:
                    data = self.read(0)
                    if data is None: break
                    show(data)
                if 0 in ready: self.write(os.read(0, 1024))
                self.resize(*shutil.get_terminal_size())
        finally: termios.tcsetattr(0, termios.TCSADRAIN, old)
        return self.close()


def host_processes():
    """(pid, user, rss_kb, name)"""
    try:
        import psutil
        return [(p.info["pid"], p.info["username"] or "?",
                 (p.info["memory_info"].rss // 1024) if p.info["memory_info"] else 0, p.info["name"])
                for p in psutil.process_iter(["pid", "username", "memory_info", "name"])]
    except ImportError:
        if not Path("/proc").is_dir(): raise RuntimeError("Установите psutil: pip install psutil")
        import pwd
        rows = []
        for d in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError, KeyError):
                info = dict(l.split(":", 1) for l in (d / "status").read_text().splitlines() if ":" in l)
                rows.append((int(d.name), pwd.getpwuid(d.stat().st_uid).pw_name,
                             int(info.get("VmRSS", "0").split()[0]), info["Name"].strip()))
        return rows


class RealOS(minios.MiniOS):
    host_cwd = os.getcwd()

    def _command_table(self):
        table = super()._command_table()
        table.update({n: getattr(self, "cmd_" + n) for n in ("host", "hcd", "jobs", "mde")})
        return table
    def _cron_loop(self):
        if not os.environ.get("MINIOS_NO_CRON"): super()._cron_loop()  # без двойного запуска
    def dispatch(self, argv, stdin=""):
        name = argv[0]
        if name not in self.commands and name not in self.installed and "/" not in name and shutil.which(name):
            return self.cmd_host(argv, stdin)
        return super().dispatch(argv, stdin)
    def _need_host(self):
        if self.user not in self._lines("/etc/sudoers"):
            raise PermissionError("доступ к хосту только для пользователей из /etc/sudoers")
    def cmd_host(self, args, stdin):
        self._need_host()
        if not args: args = [os.environ.get("COMSPEC", "cmd.exe") if os.name == "nt" else os.environ.get("SHELL", "/bin/sh")]
        exe = shutil.which(args[0])
        if not exe: raise CommandError(f"{args[0]}: не найдено на хосте", code=127)
        argv = [exe, *args[1:]]
        if self.session.tty and not stdin and minios.is_tty():
            old = os.getcwd(); os.chdir(self.host_cwd)
            try: code = PTY(argv, *shutil.get_terminal_size()).attach()
            finally: os.chdir(old)
            if code: raise CommandError(code=code)
            return ""
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, errors="replace",
                           cwd=self.host_cwd, timeout=300)
        if r.returncode: raise CommandError(r.stderr, stdout=r.stdout, code=r.returncode)
        return r.stdout + r.stderr
    def cmd_hcd(self, args, stdin):
        self._need_host()
        path = Path(self.host_cwd, os.path.expanduser(args[0] if args else "~")).resolve()
        if not path.is_dir(): raise NotADirectoryError(str(path))
        self.host_cwd = str(path)
        return f"Каталог хоста: {path}\n"

    def cmd_ps(self, args, stdin):
        return "    PID USER         RSS-KB COMMAND\n" + "".join(
            f"{p:>7} {u[:10]:<10} {m:>8} {minios.clip(n, 60)}\n" for p, u, m, n in sorted(host_processes()))
    def cmd_jobs(self, args, stdin):
        return "".join(f"%{p.pid:<3} {p.status:<9} {p.name}\n" for p in self.processes.list() if p.pid in self.jobs)
    def cmd_kill(self, args, stdin):
        sig = signal.SIGTERM
        if args and args[0] == "-9": sig, args = getattr(signal, "SIGKILL", sig), args[1:]
        if len(args) != 1: raise ValueError("kill [-9] PID  |  kill %задание")
        if args[0].startswith("%"): return super().cmd_kill([args[0][1:]], stdin)
        self._need_host()
        pid = int(args[0])
        if pid <= 1 or pid == os.getpid(): raise PermissionError("этот процесс завершать нельзя")
        os.kill(pid, sig)
        return f"Сигнал отправлен процессу {pid}\n"
    def _top_frame(self, cpu):
        procs = sorted(host_processes(), key=lambda p: -p[2])
        return [f"top — процессов: {len(procs)}  CPU MiniOS: {cpu:.1f}%", "",
                "    PID USER         RSS-KB COMMAND",
                *(f"{p:>7} {u[:10]:<10} {m:>8} {n}" for p, u, m, n in procs)]

    def cmd_mde(self, args, stdin):
        port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
        serve_mde(self, port)
        return ""


TERMINAL_JS = r"""
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/css/xterm.min.css">
<script src="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/lib/xterm.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0/lib/addon-fit.min.js"></script>
<script>
const rawWindow = makeWindow;
makeWindow = function(app, title, ...rest) {   // имя файла не должно стать HTML
  const d = document.createElement('div'); d.textContent = title;
  return rawWindow(app, d.innerHTML, ...rest);
};
appTerminal = function() {
  const win = makeWindow('terminal', 'Terminal', '💻', '<div style="height:100%;background:#000"></div>', 760, 440);
  const box = win.el.querySelector('.window-body').firstChild;
  const term = new Terminal({cursorBlink: true, fontSize: 13}), fit = new FitAddon.FitAddon();
  term.loadAddon(fit); term.open(box); fit.fit();
  const post = (op, data) => api('/api/pty/' + op, {method: 'POST', body: JSON.stringify(data)});
  post('open', {cols: term.cols, rows: term.rows}).then(async ({id}) => {
    let queue = Promise.resolve();   // сохраняем порядок нажатий
    term.onData(d => queue = queue.then(() => post('write', {id, data: d})).catch(() => {}));
    term.onResize(s => post('resize', {id, cols: s.cols, rows: s.rows}));
    new ResizeObserver(() => box.offsetWidth && fit.fit()).observe(box);
    term.focus();
    while (win.el.isConnected) {
      const r = await post('read', {id});
      if (r.data) term.write(Uint8Array.from(atob(r.data), c => c.charCodeAt(0)));
      if (r.eof) return;
    }
    post('close', {id});
  }).catch(e => term.write('Ошибка: ' + e.message));
};
</script></body>"""


def desktop_source(system):
    """Код рабочего стола: пакет из VFS или mde.py рядом (нужен файл с DESKTOP_HTML)."""
    readers = (lambda: system.vfs.read("/bin/mde.py", "/", "root"),
               lambda: (HERE / "mde.py").read_text(encoding="utf-8"))
    for read in readers:
        with contextlib.suppress(OSError):
            source = read()
            if re.search(r'^DESKTOP_HTML = r?"""', source, re.M):
                return source
    raise RuntimeError(f"не найден рабочий стол MDE: положите исходный mde.py "
                       f"(с DESKTOP_HTML) в {HERE}")


def serve_mde(system, port):
    source = desktop_source(system)
    mde = types.ModuleType("mde"); exec(compile(source, "mde.py", "exec"), mde.__dict__)
    mde.DESKTOP_HTML = mde.DESKTOP_HTML.replace("</body>", TERMINAL_JS)
    token, ptys = secrets.token_urlsafe(24), {}
    Base = mde.make_handler(mde.MDEState(system))

    class Handler(Base):
        def allowed(self):
            host = f"127.0.0.1:{port}"
            return (self.headers.get("Host") == host
                    and self.headers.get("Origin") in (None, "http://" + host)
                    and f"mde{port}={token}" in self.headers.get("Cookie", "").split("; "))
        def do_OPTIONS(self): self.send_error(403)
        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.query == "t=" + token:
                self.send_response(303)
                self.send_header("Set-Cookie", f"mde{port}={token}; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Location", "/")
                return self.end_headers()
            if not self.allowed(): return self.send_error(403)
            if url.path == "/api/fs/list":
                try:
                    path = urllib.parse.parse_qs(url.query).get("path", ["/"])[0]
                    entries = [{"name": n, "type": d["type"], "mtime": d["mtime"], "size": len(d.raw())}
                               for n, d in system.vfs.listdir(path, "/", system.user, True)]
                    return self._json(200, {"path": system.vfs.resolve(path), "entries": entries})
                except OSError as exc: return self._json(400, {"error": str(exc)})
            super().do_GET()
        def do_POST(self):
            if not self.allowed(): return self.send_error(403)
            if not self.path.startswith("/api/pty/"): return super().do_POST()
            body, op = self._read_json(), self.path.rsplit("/", 1)[1]
            try:
                if op == "open":
                    key = secrets.token_hex(8)
                    ptys[key] = PTY([sys.executable, str(HERE / "minios_real.py")], body["cols"], body["rows"],
                                    dict(os.environ, MINIOS_NO_CRON="1"))
                    return self._json(200, {"id": key})
                pty_ = ptys[body["id"]]
                if op == "read":
                    data = pty_.read(10)
                    return self._json(200, {"data": base64.b64encode(data or b"").decode(), "eof": data is None})
                if op == "write": pty_.write(body["data"].encode())
                elif op == "resize": pty_.resize(body["cols"], body["rows"])
                elif op == "close": ptys.pop(body["id"]).close()
                self._json(200, {})
            except Exception as exc: self._json(400, {"error": str(exc)})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"MDE: {url}\nСсылка даёт доступ к вашему ПК, никому её не передавайте. Стоп: Ctrl+C")
    import webbrowser; webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nMDE остановлен")
    finally:
        server.server_close()
        for p in ptys.values():
            with contextlib.suppress(OSError): p.close()


minios.VirtualFileSystem, minios.MiniOS = SqliteVFS, RealOS
minios.DISK_CAPACITY = CAPACITY
minios.DISK_PATH = Path(os.environ.get("MINIOS_DISK") or HERE / "minios_disk.db").with_suffix(".db")

if __name__ == "__main__":
    minios.main()#!/usr/bin/env python3
"""MiniOS Real: SQLite-диск, программы хоста в PTY, процессы хоста, терминал в MDE.
Положите рядом minios.py (0.3.0) и mde.py. Запуск: python minios_real.py"""
import base64, contextlib, json, os, re, secrets, select, shutil, signal, sqlite3
import subprocess, sys, threading, time, types, urllib.parse
from collections.abc import MutableMapping
from http.server import ThreadingHTTPServer
from pathlib import Path
import minios
from minios import CommandError

HERE = Path(__file__).resolve().parent
CAPACITY, BLOCK = 5 * 1024**3, 1024 * 1024
COLS = {"type": "type", "owner": "owner", "group": "grp", "mode": "mode", "mtime": "mtime"}


class Node(MutableMapping):
    def __init__(self, fs, ino): self.fs, self.ino = fs, ino
    def raw(self):
        return b"".join(r[0] for r in self.fs.q("SELECT data FROM blocks WHERE ino=? ORDER BY n", self.ino))
    def store(self, raw):
        self.fs.q("DELETE FROM blocks WHERE ino=?", self.ino)
        for i in range(0, len(raw), BLOCK):
            self.fs.q("INSERT INTO blocks VALUES(?,?,?)", self.ino, i // BLOCK, raw[i:i + BLOCK])
        self.fs.q("UPDATE inodes SET size=? WHERE ino=?", len(raw), self.ino)
    def __getitem__(self, k):
        if k == "content": return self.raw().decode("utf-8", "replace")
        return self.fs.q(f"SELECT {COLS[k]} FROM inodes WHERE ino=?", self.ino)[0][0]
    def __setitem__(self, k, v):
        if k == "content": self.store(v.encode())
        else: self.fs.q(f"UPDATE inodes SET {COLS[k]}=? WHERE ino=?", v, self.ino)
    def __delitem__(self, k): raise KeyError(k)
    def __iter__(self): return iter([*COLS, "content"])
    def __len__(self): return len(COLS) + 1


class Nodes(MutableMapping):
    """path -> inode. pop() не удаляет данные: им пользуется mv."""
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        self.db.executescript("""PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS inodes(ino INTEGER PRIMARY KEY, path TEXT UNIQUE,
            type TEXT, owner TEXT, grp TEXT, mode INT, mtime TEXT, size INT DEFAULT 0);
          CREATE TABLE IF NOT EXISTS blocks(ino INT, n INT, data BLOB, PRIMARY KEY(ino,n));""")
        page = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute(f"PRAGMA max_page_count={CAPACITY // page}")
    def q(self, sql, *a):
        with self.lock: return self.db.execute(sql, a).fetchall()
    def __getitem__(self, path):
        row = self.q("SELECT ino FROM inodes WHERE path=?", path)
        if not row: raise KeyError(path)
        return Node(self, row[0][0])
    def __setitem__(self, path, v):
        with self.lock:
            if path in self: del self[path]
            if isinstance(v, Node):
                self.q("UPDATE inodes SET path=? WHERE ino=?", path, v.ino)
                return
            ino = self.db.execute("INSERT INTO inodes(path,type,owner,grp,mode,mtime) VALUES(?,?,?,?,?,?)",
                                  (path, *(v[k] for k in COLS))).lastrowid
            Node(self, ino).store(base64.b64decode(v["content"]) if v.get("encoding") == "base64"
                                  else v["content"].encode("utf-8", "surrogateescape"))
    def __delitem__(self, path):
        ino = self[path].ino
        self.q("DELETE FROM blocks WHERE ino=?", ino)
        self.q("DELETE FROM inodes WHERE ino=?", ino)
    def pop(self, path): return self[path]
    def __iter__(self): return iter([r[0] for r in self.q("SELECT path FROM inodes")])
    def __len__(self): return self.q("SELECT COUNT(*) FROM inodes")[0][0]


class SqliteVFS(minios.VirtualFileSystem):
    def _load_or_format(self):
        nodes = Nodes(self.disk)
        self.data = {"version": 2, "nodes": nodes}
        if not len(nodes):
            old = self.disk.with_suffix(".img")  # перенос JSON-диска
            if old.exists():
                loaded = json.loads(old.read_text(encoding="utf-8"))
                for path, node in loaded["nodes"].items(): nodes[path] = node
                self.data["version"] = loaded.get("version", 1)
            else:
                for p in ("/", "/bin", "/home", "/etc", "/var", "/var/log", "/var/lib", "/usr", "/usr/bin"):
                    self._put(p, "dir", "", "root", 0o755)
                self._put("/var/log/syslog", "file", "", "root", 0o644)
        self._migrate()
    def _save(self):
        if not self._batch: self.data["nodes"].db.commit()
    @staticmethod
    def payload(node): return node.raw()
    def used(self): return self.data["nodes"].q("SELECT COALESCE(SUM(size),0) FROM inodes")[0][0]
    def write_bytes(self, path, raw, cwd, user, append=False, create=True):
        with self.lock:
            key = self.resolve(path, cwd, user=user)
            node = self.data["nodes"].get(key)
            if node is None:
                if not create: raise FileNotFoundError(path)
                self._parent_dir(key, user)
            else:
                if node["type"] != "file": raise IsADirectoryError(path)
                self._check(node, user, 2)
                if append: raw = node.raw() + raw
            if self.used() + len(raw) - (len(node.raw()) if node else 0) > CAPACITY:
                raise OSError("Нет места на виртуальном диске")
            if node is None:
                self._put(key, "file", "", user, 0o644)
                node = self.data["nodes"][key]
            node.store(raw)
            node["mtime"] = minios.now()
            self._save()


class PTY:
    def __init__(self, argv, cols=80, rows=24, env=None):
        env = dict(env or os.environ, TERM="xterm-256color")
        if os.name == "nt":
            try: from winpty import PtyProcess
            except ImportError: raise RuntimeError("Установите pywinpty: pip install pywinpty")
            self.proc = PtyProcess.spawn(argv, dimensions=(rows, cols), env=env)
        else:
            import pty
            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                try: os.execvpe(argv[0], argv, env)
                finally: os._exit(127)
            self.resize(cols, rows)
    def read(self, timeout):
        """bytes; b'' — нет данных; None — процесс закрыл терминал."""
        try:
            if os.name == "nt":  # чтение pywinpty блокирующее
                return self.proc.read(4096).encode()
            if not select.select([self.fd], [], [], timeout)[0]: return b""
            return os.read(self.fd, 4096) or None
        except (OSError, EOFError): return None
    def write(self, data):
        if os.name == "nt": self.proc.write(data.decode("utf-8", "replace"))
        else:
            while data: data = data[os.write(self.fd, data):]
    def resize(self, cols, rows):
        if os.name == "nt": return self.proc.setwinsize(rows, cols)
        import fcntl, struct, termios
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    def close(self):
        if os.name == "nt":
            self.proc.terminate(force=True)
            return 0
        os.close(self.fd)
        done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            time.sleep(0.2)
            done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            os.kill(self.pid, signal.SIGKILL)
            status = os.waitpid(self.pid, 0)[1]
        return os.waitstatus_to_exitcode(status)

    def attach(self):
        out = sys.__stdout__
        def show(data): out.buffer.write(data); out.flush()
        if os.name == "nt":
            import msvcrt
            def pump():
                while (data := self.read(0)) is not None: show(data)
            reader = threading.Thread(target=pump, daemon=True); reader.start()
            arrows = {"H": "A", "P": "B", "M": "C", "K": "D"}
            while reader.is_alive():
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in "\x00\xe0": ch = "\x1b[" + arrows.get(msvcrt.getwch(), "")
                    self.write(ch.encode())
                else: time.sleep(0.01)
            return self.close()
        import termios, tty
        old = termios.tcgetattr(0)
        try:
            tty.setraw(0)
            while True:
                ready = select.select([0, self.fd], [], [], 0.2)[0]
                if self.fd in ready:
                    data = self.read(0)
                    if data is None: break
                    show(data)
                if 0 in ready: self.write(os.read(0, 1024))
                self.resize(*shutil.get_terminal_size())
        finally: termios.tcsetattr(0, termios.TCSADRAIN, old)
        return self.close()


def host_processes():
    """(pid, user, rss_kb, name)"""
    try:
        import psutil
        return [(p.info["pid"], p.info["username"] or "?",
                 (p.info["memory_info"].rss // 1024) if p.info["memory_info"] else 0, p.info["name"])
                for p in psutil.process_iter(["pid", "username", "memory_info", "name"])]
    except ImportError:
        if not Path("/proc").is_dir(): raise RuntimeError("Установите psutil: pip install psutil")
        import pwd
        rows = []
        for d in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError, KeyError):
                info = dict(l.split(":", 1) for l in (d / "status").read_text().splitlines() if ":" in l)
                rows.append((int(d.name), pwd.getpwuid(d.stat().st_uid).pw_name,
                             int(info.get("VmRSS", "0").split()[0]), info["Name"].strip()))
        return rows


class RealOS(minios.MiniOS):
    host_cwd = os.getcwd()

    def _command_table(self):
        table = super()._command_table()
        table.update({n: getattr(self, "cmd_" + n) for n in ("host", "hcd", "jobs", "mde")})
        return table
    def _cron_loop(self):
        if not os.environ.get("MINIOS_NO_CRON"): super()._cron_loop()  # без двойного запуска
    def dispatch(self, argv, stdin=""):
        name = argv[0]
        if name not in self.commands and name not in self.installed and "/" not in name and shutil.which(name):
            return self.cmd_host(argv, stdin)
        return super().dispatch(argv, stdin)
    def _need_host(self):
        if self.user not in self._lines("/etc/sudoers"):
            raise PermissionError("доступ к хосту только для пользователей из /etc/sudoers")
    def cmd_host(self, args, stdin):
        self._need_host()
        if not args: args = [os.environ.get("COMSPEC", "cmd.exe") if os.name == "nt" else os.environ.get("SHELL", "/bin/sh")]
        exe = shutil.which(args[0])
        if not exe: raise CommandError(f"{args[0]}: не найдено на хосте", code=127)
        argv = [exe, *args[1:]]
        if self.session.tty and not stdin and minios.is_tty():
            old = os.getcwd(); os.chdir(self.host_cwd)
            try: code = PTY(argv, *shutil.get_terminal_size()).attach()
            finally: os.chdir(old)
            if code: raise CommandError(code=code)
            return ""
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, errors="replace",
                           cwd=self.host_cwd, timeout=300)
        if r.returncode: raise CommandError(r.stderr, stdout=r.stdout, code=r.returncode)
        return r.stdout + r.stderr
    def cmd_hcd(self, args, stdin):
        self._need_host()
        path = Path(self.host_cwd, os.path.expanduser(args[0] if args else "~")).resolve()
        if not path.is_dir(): raise NotADirectoryError(str(path))
        self.host_cwd = str(path)
        return f"Каталог хоста: {path}\n"

    def cmd_ps(self, args, stdin):
        return "    PID USER         RSS-KB COMMAND\n" + "".join(
            f"{p:>7} {u[:10]:<10} {m:>8} {minios.clip(n, 60)}\n" for p, u, m, n in sorted(host_processes()))
    def cmd_jobs(self, args, stdin):
        return "".join(f"%{p.pid:<3} {p.status:<9} {p.name}\n" for p in self.processes.list() if p.pid in self.jobs)
    def cmd_kill(self, args, stdin):
        sig = signal.SIGTERM
        if args and args[0] == "-9": sig, args = getattr(signal, "SIGKILL", sig), args[1:]
        if len(args) != 1: raise ValueError("kill [-9] PID  |  kill %задание")
        if args[0].startswith("%"): return super().cmd_kill([args[0][1:]], stdin)
        self._need_host()
        pid = int(args[0])
        if pid <= 1 or pid == os.getpid(): raise PermissionError("этот процесс завершать нельзя")
        os.kill(pid, sig)
        return f"Сигнал отправлен процессу {pid}\n"
    def _top_frame(self, cpu):
        procs = sorted(host_processes(), key=lambda p: -p[2])
        return [f"top — процессов: {len(procs)}  CPU MiniOS: {cpu:.1f}%", "",
                "    PID USER         RSS-KB COMMAND",
                *(f"{p:>7} {u[:10]:<10} {m:>8} {n}" for p, u, m, n in procs)]

    def cmd_mde(self, args, stdin):
        port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
        serve_mde(self, port)
        return ""


TERMINAL_JS = r"""
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/css/xterm.min.css">
<script src="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/lib/xterm.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0/lib/addon-fit.min.js"></script>
<script>
const rawWindow = makeWindow;
makeWindow = function(app, title, ...rest) {   // имя файла не должно стать HTML
  const d = document.createElement('div'); d.textContent = title;
  return rawWindow(app, d.innerHTML, ...rest);
};
appTerminal = function() {
  const win = makeWindow('terminal', 'Terminal', '💻', '<div style="height:100%;background:#000"></div>', 760, 440);
  const box = win.el.querySelector('.window-body').firstChild;
  const term = new Terminal({cursorBlink: true, fontSize: 13}), fit = new FitAddon.FitAddon();
  term.loadAddon(fit); term.open(box); fit.fit();
  const post = (op, data) => api('/api/pty/' + op, {method: 'POST', body: JSON.stringify(data)});
  post('open', {cols: term.cols, rows: term.rows}).then(async ({id}) => {
    let queue = Promise.resolve();   // сохраняем порядок нажатий
    term.onData(d => queue = queue.then(() => post('write', {id, data: d})).catch(() => {}));
    term.onResize(s => post('resize', {id, cols: s.cols, rows: s.rows}));
    new ResizeObserver(() => box.offsetWidth && fit.fit()).observe(box);
    term.focus();
    while (win.el.isConnected) {
      const r = await post('read', {id});
      if (r.data) term.write(Uint8Array.from(atob(r.data), c => c.charCodeAt(0)));
      if (r.eof) return;
    }
    post('close', {id});
  }).catch(e => term.write('Ошибка: ' + e.message));
};
</script></body>"""


def desktop_source(system):
    """Код рабочего стола: пакет из VFS или mde.py рядом (нужен файл с DESKTOP_HTML)."""
    readers = (lambda: system.vfs.read("/bin/mde.py", "/", "root"),
               lambda: (HERE / "mde.py").read_text(encoding="utf-8"))
    for read in readers:
        with contextlib.suppress(OSError):
            source = read()
            if re.search(r'^DESKTOP_HTML = r?"""', source, re.M):
                return source
    raise RuntimeError(f"не найден рабочий стол MDE: положите исходный mde.py "
                       f"(с DESKTOP_HTML) в {HERE}")


def serve_mde(system, port):
    source = desktop_source(system)
    mde = types.ModuleType("mde"); exec(compile(source, "mde.py", "exec"), mde.__dict__)
    mde.DESKTOP_HTML = mde.DESKTOP_HTML.replace("</body>", TERMINAL_JS)
    token, ptys = secrets.token_urlsafe(24), {}
    Base = mde.make_handler(mde.MDEState(system))

    class Handler(Base):
        def allowed(self):
            host = f"127.0.0.1:{port}"
            return (self.headers.get("Host") == host
                    and self.headers.get("Origin") in (None, "http://" + host)
                    and f"mde{port}={token}" in self.headers.get("Cookie", "").split("; "))
        def do_OPTIONS(self): self.send_error(403)
        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.query == "t=" + token:
                self.send_response(303)
                self.send_header("Set-Cookie", f"mde{port}={token}; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Location", "/")
                return self.end_headers()
            if not self.allowed(): return self.send_error(403)
            if url.path == "/api/fs/list":
                try:
                    path = urllib.parse.parse_qs(url.query).get("path", ["/"])[0]
                    entries = [{"name": n, "type": d["type"], "mtime": d["mtime"], "size": len(d.raw())}
                               for n, d in system.vfs.listdir(path, "/", system.user, True)]
                    return self._json(200, {"path": system.vfs.resolve(path), "entries": entries})
                except OSError as exc: return self._json(400, {"error": str(exc)})
            super().do_GET()
        def do_POST(self):
            if not self.allowed(): return self.send_error(403)
            if not self.path.startswith("/api/pty/"): return super().do_POST()
            body, op = self._read_json(), self.path.rsplit("/", 1)[1]
            try:
                if op == "open":
                    key = secrets.token_hex(8)
                    ptys[key] = PTY([sys.executable, str(HERE / "minios_real.py")], body["cols"], body["rows"],
                                    dict(os.environ, MINIOS_NO_CRON="1"))
                    return self._json(200, {"id": key})
                pty_ = ptys[body["id"]]
                if op == "read":
                    data = pty_.read(10)
                    return self._json(200, {"data": base64.b64encode(data or b"").decode(), "eof": data is None})
                if op == "write": pty_.write(body["data"].encode())
                elif op == "resize": pty_.resize(body["cols"], body["rows"])
                elif op == "close": ptys.pop(body["id"]).close()
                self._json(200, {})
            except Exception as exc: self._json(400, {"error": str(exc)})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"MDE: {url}\nСсылка даёт доступ к вашему ПК, никому её не передавайте. Стоп: Ctrl+C")
    import webbrowser; webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nMDE остановлен")
    finally:
        server.server_close()
        for p in ptys.values():
            with contextlib.suppress(OSError): p.close()


minios.VirtualFileSystem, minios.MiniOS = SqliteVFS, RealOS
minios.DISK_CAPACITY = CAPACITY
minios.DISK_PATH = Path(os.environ.get("MINIOS_DISK") or HERE / "minios_disk.db").with_suffix(".db")

if __name__ == "__main__":
    minios.main()#!/usr/bin/env python3
"""MiniOS Real: SQLite-диск, программы хоста в PTY, процессы хоста, терминал в MDE.
Положите рядом minios.py (0.3.0) и mde.py. Запуск: python minios_real.py"""
import base64, contextlib, json, os, secrets, select, shutil, signal, sqlite3
import subprocess, sys, threading, time, types, urllib.parse
from collections.abc import MutableMapping
from http.server import ThreadingHTTPServer
from pathlib import Path
import minios
from minios import CommandError

HERE = Path(__file__).resolve().parent
CAPACITY, BLOCK = 5 * 1024**3, 1024 * 1024
COLS = {"type": "type", "owner": "owner", "group": "grp", "mode": "mode", "mtime": "mtime"}


class Node(MutableMapping):
    def __init__(self, fs, ino): self.fs, self.ino = fs, ino
    def raw(self):
        return b"".join(r[0] for r in self.fs.q("SELECT data FROM blocks WHERE ino=? ORDER BY n", self.ino))
    def store(self, raw):
        self.fs.q("DELETE FROM blocks WHERE ino=?", self.ino)
        for i in range(0, len(raw), BLOCK):
            self.fs.q("INSERT INTO blocks VALUES(?,?,?)", self.ino, i // BLOCK, raw[i:i + BLOCK])
        self.fs.q("UPDATE inodes SET size=? WHERE ino=?", len(raw), self.ino)
    def __getitem__(self, k):
        if k == "content": return self.raw().decode("utf-8", "replace")
        return self.fs.q(f"SELECT {COLS[k]} FROM inodes WHERE ino=?", self.ino)[0][0]
    def __setitem__(self, k, v):
        if k == "content": self.store(v.encode())
        else: self.fs.q(f"UPDATE inodes SET {COLS[k]}=? WHERE ino=?", v, self.ino)
    def __delitem__(self, k): raise KeyError(k)
    def __iter__(self): return iter([*COLS, "content"])
    def __len__(self): return len(COLS) + 1


class Nodes(MutableMapping):
    """path -> inode. pop() не удаляет данные: им пользуется mv."""
    def __init__(self, path):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=15, check_same_thread=False)
        self.db.executescript("""PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS inodes(ino INTEGER PRIMARY KEY, path TEXT UNIQUE,
            type TEXT, owner TEXT, grp TEXT, mode INT, mtime TEXT, size INT DEFAULT 0);
          CREATE TABLE IF NOT EXISTS blocks(ino INT, n INT, data BLOB, PRIMARY KEY(ino,n));""")
        page = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute(f"PRAGMA max_page_count={CAPACITY // page}")
    def q(self, sql, *a):
        with self.lock: return self.db.execute(sql, a).fetchall()
    def __getitem__(self, path):
        row = self.q("SELECT ino FROM inodes WHERE path=?", path)
        if not row: raise KeyError(path)
        return Node(self, row[0][0])
    def __setitem__(self, path, v):
        with self.lock:
            if path in self: del self[path]
            if isinstance(v, Node):
                self.q("UPDATE inodes SET path=? WHERE ino=?", path, v.ino)
                return
            ino = self.db.execute("INSERT INTO inodes(path,type,owner,grp,mode,mtime) VALUES(?,?,?,?,?,?)",
                                  (path, *(v[k] for k in COLS))).lastrowid
            Node(self, ino).store(base64.b64decode(v["content"]) if v.get("encoding") == "base64"
                                  else v["content"].encode("utf-8", "surrogateescape"))
    def __delitem__(self, path):
        ino = self[path].ino
        self.q("DELETE FROM blocks WHERE ino=?", ino)
        self.q("DELETE FROM inodes WHERE ino=?", ino)
    def pop(self, path): return self[path]
    def __iter__(self): return iter([r[0] for r in self.q("SELECT path FROM inodes")])
    def __len__(self): return self.q("SELECT COUNT(*) FROM inodes")[0][0]


class SqliteVFS(minios.VirtualFileSystem):
    def _load_or_format(self):
        nodes = Nodes(self.disk)
        self.data = {"version": 2, "nodes": nodes}
        if not len(nodes):
            old = self.disk.with_suffix(".img")  # перенос JSON-диска
            if old.exists():
                loaded = json.loads(old.read_text(encoding="utf-8"))
                for path, node in loaded["nodes"].items(): nodes[path] = node
                self.data["version"] = loaded.get("version", 1)
            else:
                for p in ("/", "/bin", "/home", "/etc", "/var", "/var/log", "/var/lib", "/usr", "/usr/bin"):
                    self._put(p, "dir", "", "root", 0o755)
                self._put("/var/log/syslog", "file", "", "root", 0o644)
        self._migrate()
    def _save(self):
        if not self._batch: self.data["nodes"].db.commit()
    @staticmethod
    def payload(node): return node.raw()
    def used(self): return self.data["nodes"].q("SELECT COALESCE(SUM(size),0) FROM inodes")[0][0]
    def write_bytes(self, path, raw, cwd, user, append=False, create=True):
        with self.lock:
            key = self.resolve(path, cwd, user=user)
            node = self.data["nodes"].get(key)
            if node is None:
                if not create: raise FileNotFoundError(path)
                self._parent_dir(key, user)
            else:
                if node["type"] != "file": raise IsADirectoryError(path)
                self._check(node, user, 2)
                if append: raw = node.raw() + raw
            if self.used() + len(raw) - (len(node.raw()) if node else 0) > CAPACITY:
                raise OSError("Нет места на виртуальном диске")
            if node is None:
                self._put(key, "file", "", user, 0o644)
                node = self.data["nodes"][key]
            node.store(raw)
            node["mtime"] = minios.now()
            self._save()


class PTY:
    def __init__(self, argv, cols=80, rows=24, env=None):
        env = dict(env or os.environ, TERM="xterm-256color")
        if os.name == "nt":
            try: from winpty import PtyProcess
            except ImportError: raise RuntimeError("Установите pywinpty: pip install pywinpty")
            self.proc = PtyProcess.spawn(argv, dimensions=(rows, cols), env=env)
        else:
            import pty
            self.pid, self.fd = pty.fork()
            if self.pid == 0:
                try: os.execvpe(argv[0], argv, env)
                finally: os._exit(127)
            self.resize(cols, rows)
    def read(self, timeout):
        """bytes; b'' — нет данных; None — процесс закрыл терминал."""
        try:
            if os.name == "nt":  # чтение pywinpty блокирующее
                return self.proc.read(4096).encode()
            if not select.select([self.fd], [], [], timeout)[0]: return b""
            return os.read(self.fd, 4096) or None
        except (OSError, EOFError): return None
    def write(self, data):
        if os.name == "nt": self.proc.write(data.decode("utf-8", "replace"))
        else:
            while data: data = data[os.write(self.fd, data):]
    def resize(self, cols, rows):
        if os.name == "nt": return self.proc.setwinsize(rows, cols)
        import fcntl, struct, termios
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    def close(self):
        if os.name == "nt":
            self.proc.terminate(force=True)
            return 0
        os.close(self.fd)
        done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            time.sleep(0.2)
            done, status = os.waitpid(self.pid, os.WNOHANG)
        if not done:
            os.kill(self.pid, signal.SIGKILL)
            status = os.waitpid(self.pid, 0)[1]
        return os.waitstatus_to_exitcode(status)

    def attach(self):
        out = sys.__stdout__
        def show(data): out.buffer.write(data); out.flush()
        if os.name == "nt":
            import msvcrt
            def pump():
                while (data := self.read(0)) is not None: show(data)
            reader = threading.Thread(target=pump, daemon=True); reader.start()
            arrows = {"H": "A", "P": "B", "M": "C", "K": "D"}
            while reader.is_alive():
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in "\x00\xe0": ch = "\x1b[" + arrows.get(msvcrt.getwch(), "")
                    self.write(ch.encode())
                else: time.sleep(0.01)
            return self.close()
        import termios, tty
        old = termios.tcgetattr(0)
        try:
            tty.setraw(0)
            while True:
                ready = select.select([0, self.fd], [], [], 0.2)[0]
                if self.fd in ready:
                    data = self.read(0)
                    if data is None: break
                    show(data)
                if 0 in ready: self.write(os.read(0, 1024))
                self.resize(*shutil.get_terminal_size())
        finally: termios.tcsetattr(0, termios.TCSADRAIN, old)
        return self.close()


def host_processes():
    """(pid, user, rss_kb, name)"""
    try:
        import psutil
        return [(p.info["pid"], p.info["username"] or "?",
                 (p.info["memory_info"].rss // 1024) if p.info["memory_info"] else 0, p.info["name"])
                for p in psutil.process_iter(["pid", "username", "memory_info", "name"])]
    except ImportError:
        if not Path("/proc").is_dir(): raise RuntimeError("Установите psutil: pip install psutil")
        import pwd
        rows = []
        for d in Path("/proc").glob("[0-9]*"):
            with contextlib.suppress(OSError, KeyError):
                info = dict(l.split(":", 1) for l in (d / "status").read_text().splitlines() if ":" in l)
                rows.append((int(d.name), pwd.getpwuid(d.stat().st_uid).pw_name,
                             int(info.get("VmRSS", "0").split()[0]), info["Name"].strip()))
        return rows


class RealOS(minios.MiniOS):
    host_cwd = os.getcwd()

    def _command_table(self):
        table = super()._command_table()
        table.update({n: getattr(self, "cmd_" + n) for n in ("host", "hcd", "jobs", "mde")})
        return table
    def _cron_loop(self):
        if not os.environ.get("MINIOS_NO_CRON"): super()._cron_loop()  # без двойного запуска
    def dispatch(self, argv, stdin=""):
        name = argv[0]
        if name not in self.commands and name not in self.installed and "/" not in name and shutil.which(name):
            return self.cmd_host(argv, stdin)
        return super().dispatch(argv, stdin)
    def _need_host(self):
        if self.user not in self._lines("/etc/sudoers"):
            raise PermissionError("доступ к хосту только для пользователей из /etc/sudoers")
    def cmd_host(self, args, stdin):
        self._need_host()
        if not args: args = [os.environ.get("COMSPEC", "cmd.exe") if os.name == "nt" else os.environ.get("SHELL", "/bin/sh")]
        exe = shutil.which(args[0])
        if not exe: raise CommandError(f"{args[0]}: не найдено на хосте", code=127)
        argv = [exe, *args[1:]]
        if self.session.tty and not stdin and minios.is_tty():
            old = os.getcwd(); os.chdir(self.host_cwd)
            try: code = PTY(argv, *shutil.get_terminal_size()).attach()
            finally: os.chdir(old)
            if code: raise CommandError(code=code)
            return ""
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, errors="replace",
                           cwd=self.host_cwd, timeout=300)
        if r.returncode: raise CommandError(r.stderr, stdout=r.stdout, code=r.returncode)
        return r.stdout + r.stderr
    def cmd_hcd(self, args, stdin):
        self._need_host()
        path = Path(self.host_cwd, os.path.expanduser(args[0] if args else "~")).resolve()
        if not path.is_dir(): raise NotADirectoryError(str(path))
        self.host_cwd = str(path)
        return f"Каталог хоста: {path}\n"

    def cmd_ps(self, args, stdin):
        return "    PID USER         RSS-KB COMMAND\n" + "".join(
            f"{p:>7} {u[:10]:<10} {m:>8} {minios.clip(n, 60)}\n" for p, u, m, n in sorted(host_processes()))
    def cmd_jobs(self, args, stdin):
        return "".join(f"%{p.pid:<3} {p.status:<9} {p.name}\n" for p in self.processes.list() if p.pid in self.jobs)
    def cmd_kill(self, args, stdin):
        sig = signal.SIGTERM
        if args and args[0] == "-9": sig, args = getattr(signal, "SIGKILL", sig), args[1:]
        if len(args) != 1: raise ValueError("kill [-9] PID  |  kill %задание")
        if args[0].startswith("%"): return super().cmd_kill([args[0][1:]], stdin)
        self._need_host()
        pid = int(args[0])
        if pid <= 1 or pid == os.getpid(): raise PermissionError("этот процесс завершать нельзя")
        os.kill(pid, sig)
        return f"Сигнал отправлен процессу {pid}\n"
    def _top_frame(self, cpu):
        procs = sorted(host_processes(), key=lambda p: -p[2])
        return [f"top — процессов: {len(procs)}  CPU MiniOS: {cpu:.1f}%", "",
                "    PID USER         RSS-KB COMMAND",
                *(f"{p:>7} {u[:10]:<10} {m:>8} {n}" for p, u, m, n in procs)]

    def cmd_mde(self, args, stdin):
        port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
        serve_mde(self, port)
        return ""


TERMINAL_JS = r"""
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/css/xterm.min.css">
<script src="https://cdn.jsdelivr.net/npm/@xterm/xterm@5.5.0/lib/xterm.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/@xterm/addon-fit@0.10.0/lib/addon-fit.min.js"></script>
<script>
const rawWindow = makeWindow;
makeWindow = function(app, title, ...rest) {   // имя файла не должно стать HTML
  const d = document.createElement('div'); d.textContent = title;
  return rawWindow(app, d.innerHTML, ...rest);
};
appTerminal = function() {
  const win = makeWindow('terminal', 'Terminal', '💻', '<div style="height:100%;background:#000"></div>', 760, 440);
  const box = win.el.querySelector('.window-body').firstChild;
  const term = new Terminal({cursorBlink: true, fontSize: 13}), fit = new FitAddon.FitAddon();
  term.loadAddon(fit); term.open(box); fit.fit();
  const post = (op, data) => api('/api/pty/' + op, {method: 'POST', body: JSON.stringify(data)});
  post('open', {cols: term.cols, rows: term.rows}).then(async ({id}) => {
    let queue = Promise.resolve();   // сохраняем порядок нажатий
    term.onData(d => queue = queue.then(() => post('write', {id, data: d})).catch(() => {}));
    term.onResize(s => post('resize', {id, cols: s.cols, rows: s.rows}));
    new ResizeObserver(() => box.offsetWidth && fit.fit()).observe(box);
    term.focus();
    while (win.el.isConnected) {
      const r = await post('read', {id});
      if (r.data) term.write(Uint8Array.from(atob(r.data), c => c.charCodeAt(0)));
      if (r.eof) return;
    }
    post('close', {id});
  }).catch(e => term.write('Ошибка: ' + e.message));
};
</script></body>"""


def serve_mde(system, port):
    try: source = system.vfs.read("/bin/mde.py", "/", "root")
    except FileNotFoundError: source = (HERE / "mde.py").read_text(encoding="utf-8")
    mde = types.ModuleType("mde"); exec(compile(source, "mde.py", "exec"), mde.__dict__)
    mde.DESKTOP_HTML = mde.DESKTOP_HTML.replace("</body>", TERMINAL_JS)
    token, ptys = secrets.token_urlsafe(24), {}
    Base = mde.make_handler(mde.MDEState(system))

    class Handler(Base):
        def allowed(self):
            host = f"127.0.0.1:{port}"
            return (self.headers.get("Host") == host
                    and self.headers.get("Origin") in (None, "http://" + host)
                    and f"mde{port}={token}" in self.headers.get("Cookie", "").split("; "))
        def do_OPTIONS(self): self.send_error(403)
        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.query == "t=" + token:
                self.send_response(303)
                self.send_header("Set-Cookie", f"mde{port}={token}; HttpOnly; SameSite=Strict; Path=/")
                self.send_header("Location", "/")
                return self.end_headers()
            if not self.allowed(): return self.send_error(403)
            if url.path == "/api/fs/list":
                try:
                    path = urllib.parse.parse_qs(url.query).get("path", ["/"])[0]
                    entries = [{"name": n, "type": d["type"], "mtime": d["mtime"], "size": len(d.raw())}
                               for n, d in system.vfs.listdir(path, "/", system.user, True)]
                    return self._json(200, {"path": system.vfs.resolve(path), "entries": entries})
                except OSError as exc: return self._json(400, {"error": str(exc)})
            super().do_GET()
        def do_POST(self):
            if not self.allowed(): return self.send_error(403)
            if not self.path.startswith("/api/pty/"): return super().do_POST()
            body, op = self._read_json(), self.path.rsplit("/", 1)[1]
            try:
                if op == "open":
                    key = secrets.token_hex(8)
                    ptys[key] = PTY([sys.executable, str(HERE / "minios_real.py")], body["cols"], body["rows"],
                                    dict(os.environ, MINIOS_NO_CRON="1"))
                    return self._json(200, {"id": key})
                pty_ = ptys[body["id"]]
                if op == "read":
                    data = pty_.read(10)
                    return self._json(200, {"data": base64.b64encode(data or b"").decode(), "eof": data is None})
                if op == "write": pty_.write(body["data"].encode())
                elif op == "resize": pty_.resize(body["cols"], body["rows"])
                elif op == "close": ptys.pop(body["id"]).close()
                self._json(200, {})
            except Exception as exc: self._json(400, {"error": str(exc)})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"MDE: {url}\nСсылка даёт доступ к вашему ПК, никому её не передавайте. Стоп: Ctrl+C")
    import webbrowser; webbrowser.open(url)
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nMDE остановлен")
    finally:
        server.server_close()
        for p in ptys.values():
            with contextlib.suppress(OSError): p.close()


minios.VirtualFileSystem, minios.MiniOS = SqliteVFS, RealOS
minios.DISK_CAPACITY = CAPACITY
minios.DISK_PATH = Path(os.environ.get("MINIOS_DISK") or HERE / "minios_disk.db").with_suffix(".db")

if __name__ == "__main__":
    minios.main()
