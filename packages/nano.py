# nano2 2.0 — полноэкранный редактор для MiniOS (пакет mpkg)
import codecs
import os
import shutil
import sys

# MiniOS перехватывает sys.stdout пакетов, поэтому экран рисуем напрямую
OUT = sys.__stdout__

KEYS = {"[A": "UP", "[B": "DOWN", "[C": "RIGHT", "[D": "LEFT", "[H": "HOME",
        "[F": "END", "OH": "HOME", "OF": "END", "[1~": "HOME", "[4~": "END",
        "[3~": "DEL", "[5~": "PGUP", "[6~": "PGDN"}
WINKEYS = {"H": "UP", "P": "DOWN", "M": "RIGHT", "K": "LEFT", "G": "HOME",
           "O": "END", "S": "DEL", "I": "PGUP", "Q": "PGDN"}


def read_key():
    if os.name == "nt":
        import msvcrt
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return WINKEYS.get(msvcrt.getwch(), "")
        return ch
    import select
    fd = sys.stdin.fileno()
    decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def char(timeout=None):
        while select.select([fd], [], [], timeout)[0]:
            data = os.read(fd, 1)
            if not data:
                raise EOFError
            text = decoder.decode(data)
            if text:
                return text
        return ""

    ch = char()
    if ch != "\x1b":
        return ch
    seq = ""
    while len(seq) < 4 and seq not in KEYS:
        nxt = char(0.03)
        if not nxt:
            break
        seq += nxt
    return KEYS.get(seq, "ESC")


def visible(text):
    return "".join(c if c.isprintable() else "·" for c in text.expandtabs(4))


class Editor:
    def __init__(self, path, text, save):
        self.path, self.save_file = path, save
        self.newline_at_end = text.endswith("\n") or not text
        self.lines = (text[:-1] if text.endswith("\n") else text).split("\n")
        self.x = self.y = self.top = self.left = 0
        self.saved = list(self.lines)
        self.undo, self.clipboard = [], []
        self.message, self.last = "", ""

    @property
    def dirty(self):
        return self.lines != self.saved

    def draw(self, prompt=None):
        width, height = shutil.get_terminal_size()
        body = max(1, height - 3)
        gutter = len(str(len(self.lines))) + 1
        room = max(1, width - gutter - 1)
        col = len(self.lines[self.y][:self.x].expandtabs(4))
        self.top = min(max(self.top, self.y - body + 1), self.y)
        self.left = min(max(self.left, col - room + 1), col)

        title = f" nano2 — {self.path}{' *' if self.dirty else ''}"
        rows = [f"\033[7m{visible(title)[:width - 1]}\033[0m"]
        for i in range(self.top, self.top + body):
            if i < len(self.lines):
                text = visible(self.lines[i])[self.left:self.left + room]
                rows.append(f"\033[2m{i + 1:>{gutter - 1}}\033[0m {text}")
            else:
                rows.append("~")
        status = self.message or f"стр {self.y + 1}/{len(self.lines)}, кол {self.x + 1}"
        rows.append(visible(prompt if prompt is not None else status)[:width - 1])
        rows.append("^O Сохр ^X Выход ^K Вырез ^U Встав ^Z Отмена ^W Поиск ^G Строка"[:width - 1])

        if prompt is None:
            cursor = (self.y - self.top + 2, gutter + col - self.left + 1)
        else:
            cursor = (height - 1, min(width - 1, len(prompt) + 1))
        OUT.write("\033[?25l\033[H" + "\r\n".join(r + "\033[K" for r in rows)
                  + f"\033[J\033[{cursor[0]};{cursor[1]}H\033[?25h")
        OUT.flush()

    def ask(self, question):
        answer = ""
        while True:
            self.draw(question + answer)
            key = read_key()
            if key in ("\r", "\n"):
                return answer
            if key in ("ESC", "\x03"):
                return None
            if key in ("\x7f", "\b"):
                answer = answer[:-1]
            elif len(key) == 1 and key.isprintable():
                answer += key

    def snapshot(self):
        self.undo.append((list(self.lines), self.x, self.y))
        del self.undo[:-200]

    def save(self):
        text = "\n".join(self.lines)
        if text and self.newline_at_end:
            text += "\n"
        try:
            self.save_file(text)
        except Exception as error:
            self.message = f"Не сохранено: {error}"
            return False
        self.saved = list(self.lines)
        self.message = f"Сохранено строк: {len(self.lines)}"
        return True

    def may_exit(self):
        if not self.dirty:
            return True
        answer = self.ask("Сохранить? (y/n, Esc — отмена): ")
        if answer is None:
            return False
        answer = answer.strip().lower()
        if answer in ("y", "д"):
            return self.save()
        return answer in ("n", "н")

    def find(self):
        query = self.ask("Найти: ")
        if not query:
            return
        # после курсора, затем по кругу с начала
        order = [*range(self.y, len(self.lines)), *range(self.y + 1)]
        for n, i in enumerate(order):
            pos = self.lines[i].lower().find(query.lower(), self.x + 1 if n == 0 else 0)
            if pos >= 0:
                self.y, self.x = i, pos
                return
        self.message = "Не найдено"

    def handle(self, key):
        line = self.lines[self.y]
        page = max(1, shutil.get_terminal_size().lines - 3)
        if key in ("\x0f", "\x13"):
            self.save()
        elif key == "\x17":
            self.find()
        elif key == "\x07":
            number = self.ask("Номер строки: ")
            if number and number.isdecimal():
                self.y, self.x = max(0, min(int(number), len(self.lines)) - 1), 0
        elif key == "\x1a":
            if self.undo:
                self.lines, self.x, self.y = self.undo.pop()
            else:
                self.message = "Отменять нечего"
        elif key == "\x0b":
            self.snapshot()
            if self.last != "\x0b":
                self.clipboard = []
            self.clipboard.append(self.lines.pop(self.y))
            self.lines = self.lines or [""]
            self.y, self.x = min(self.y, len(self.lines) - 1), 0
        elif key == "\x15" and self.clipboard:
            self.snapshot()
            self.lines[self.y:self.y] = self.clipboard
            self.y, self.x = self.y + len(self.clipboard), 0
            if self.y >= len(self.lines):
                self.lines.append("")
        elif key in ("UP", "DOWN", "PGUP", "PGDN"):
            step = {"UP": -1, "DOWN": 1, "PGUP": -page, "PGDN": page}[key]
            self.y = max(0, min(self.y + step, len(self.lines) - 1))
        elif key == "LEFT":
            if self.x:
                self.x -= 1
            elif self.y:
                self.y -= 1
                self.x = len(self.lines[self.y])
        elif key == "RIGHT":
            if self.x < len(line):
                self.x += 1
            elif self.y + 1 < len(self.lines):
                self.y, self.x = self.y + 1, 0
        elif key == "HOME":
            self.x = 0
        elif key == "END":
            self.x = len(line)
        elif key in ("\r", "\n"):
            self.snapshot()
            indent = line[:len(line) - len(line.lstrip(" \t"))][:self.x]
            if line[:self.x].rstrip().endswith(":"):
                indent += "    "
            self.lines[self.y:self.y + 1] = [line[:self.x], indent + line[self.x:]]
            self.y, self.x = self.y + 1, len(indent)
        elif key in ("\x7f", "\b"):
            if self.x:
                self.snapshot()
                self.lines[self.y] = line[:self.x - 1] + line[self.x:]
                self.x -= 1
            elif self.y:
                self.snapshot()
                self.x = len(self.lines[self.y - 1])
                self.lines[self.y - 1] += self.lines.pop(self.y)
                self.y -= 1
        elif key == "DEL":
            if self.x < len(line):
                self.snapshot()
                self.lines[self.y] = line[:self.x] + line[self.x + 1:]
            elif self.y + 1 < len(self.lines):
                self.snapshot()
                self.lines[self.y] += self.lines.pop(self.y + 1)
        elif len(key) == 1 and (key.isprintable() or key == "\t"):
            self.snapshot()
            text = "    " if key == "\t" else key
            self.lines[self.y] = line[:self.x] + text + line[self.x:]
            self.x += len(text)
        self.x = min(self.x, len(self.lines[self.y]))

    def run(self):
        old = None
        if os.name == "nt":
            os.system("")
        else:
            import termios
            import tty
            old = termios.tcgetattr(sys.stdin.fileno())
            tty.setraw(sys.stdin.fileno())
        try:
            OUT.write("\033[?1049h\033[2J")
            while True:
                self.draw()
                self.message = ""
                key = read_key()
                if key == "\x18":
                    if self.may_exit():
                        return
                else:
                    self.handle(key)
                self.last = key
        finally:
            OUT.write("\033[?25h\033[?1049l")
            OUT.flush()
            if old is not None:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old)


def main(args, stdin, os_api):
    if len(args) != 1:
        return "Использование: nano2 <файл>"
    if not (sys.stdin.isatty() and OUT.isatty()):
        return "nano2: нужен интерактивный терминал"

    path = args[0]
    vfs, cwd, user = os_api.vfs, os_api.cwd, os_api.user
    try:
        text = vfs.read(path, cwd, user)
    except FileNotFoundError:
        text = ""  # новый файл
    except Exception as error:
        return f"nano2: {error}"  # нет прав, каталог и т. п.
    if "\0" in text or "\ufffd" in text:
        return "nano2: похоже на бинарный файл, не открываю"

    editor = Editor(path, text, lambda data: vfs.write(path, data, cwd, user))
    editor.run()
    return None
