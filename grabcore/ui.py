"""Interactive terminal UI: arrow-key menus and a progress bar."""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time

from .util import human_size, human_time

IS_WIN = os.name == "nt"

# ---------------------------------------------------------------- colors
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
CYAN = "\x1b[36m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
RED = "\x1b[31m"
GREY = "\x1b[90m"


def color(text: str, code: str) -> str:
    return f"{code}{text}{RESET}"


def term_width(default: int = 100) -> int:
    try:
        return shutil.get_terminal_size((default, 24)).columns
    except Exception:
        return default


def trunc(text: str, width: int | None = None) -> str:
    width = (width or term_width()) - 1
    if len(text) <= width:
        return text
    return text[: max(0, width - 1)] + "..."


# ---------------------------------------------------------------- keys
if IS_WIN:
    import msvcrt

    def read_key() -> str:
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            ch2 = msvcrt.getwch()
            return {
                "H": "up",
                "P": "down",
                "K": "left",
                "M": "right",
                "I": "pgup",
                "Q": "pgdn",
                "G": "home",
                "O": "end",
            }.get(ch2, "other")
        if ch in ("\r", "\n"):
            return "enter"
        if ch == "\x1b":
            return "esc"
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch in ("\x08",):
            return "backspace"
        return ch

else:  # pragma: no cover - windows primary target
    import termios
    import tty

    def read_key() -> str:
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            ch = sys.stdin.read(1)
            if ch == "\x1b":
                seq = sys.stdin.read(2)
                return {"[A": "up", "[B": "down", "[C": "right", "[D": "left"}.get(seq, "esc")
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        if ch in ("\r", "\n"):
            return "enter"
        return ch


class _Screen:
    """Redraws a block of lines in place."""

    def __init__(self) -> None:
        self.drawn = 0

    def render(self, lines: list[str]) -> None:
        out = []
        if self.drawn:
            out.append(f"\x1b[{self.drawn}A")
        for line in lines:
            out.append("\x1b[2K" + line + "\n")
        sys.stdout.write("".join(out))
        sys.stdout.flush()
        self.drawn = len(lines)

    def clear(self) -> None:
        if self.drawn:
            sys.stdout.write(f"\x1b[{self.drawn}A")
            for _ in range(self.drawn):
                sys.stdout.write("\x1b[2K\n")
            sys.stdout.write(f"\x1b[{self.drawn}A")
            sys.stdout.flush()
            self.drawn = 0


def select(
    title: str,
    options: list[str],
    footer: str = "Up/Down move  |  Enter select  |  q quit",
    default: int = 0,
    page_size: int = 18,
) -> int:
    """Arrow-key menu. Returns the selected index. Raises KeyboardInterrupt on q."""
    if not options:
        raise ValueError("no options")
    if not sys.stdin.isatty():
        return default

    screen = _Screen()
    idx = max(0, min(default, len(options) - 1))
    top = 0

    def draw() -> None:
        nonlocal top
        height = min(page_size, len(options))
        if idx < top:
            top = idx
        if idx >= top + height:
            top = idx - height + 1
        lines = [trunc(BOLD + title + RESET)]
        for i in range(top, top + height):
            label = trunc(options[i])
            if i == idx:
                lines.append(trunc(f"  {CYAN}{BOLD}>{RESET} {BOLD}{label}{RESET}"))
            else:
                lines.append("    " + label)
        if len(options) > height:
            lines.append(trunc(color(f"  ({idx + 1}/{len(options)})", GREY)))
        lines.append(trunc(color("  " + footer, GREY)))
        screen.render(lines)

    draw()
    while True:
        key = read_key()
        if key == "up":
            idx = (idx - 1) % len(options)
            draw()
        elif key == "down":
            idx = (idx + 1) % len(options)
            draw()
        elif key == "pgup":
            idx = max(0, idx - page_size)
            draw()
        elif key == "pgdn":
            idx = min(len(options) - 1, idx + page_size)
            draw()
        elif key == "home":
            idx = 0
            draw()
        elif key == "end":
            idx = len(options) - 1
            draw()
        elif key in ("enter", "right"):
            screen.clear()
            return idx
        elif key in ("esc",):
            screen.clear()
            raise KeyboardInterrupt
        elif key == "q":
            screen.clear()
            raise KeyboardInterrupt
        elif key.isdigit():
            n = int(key)
            if 1 <= n <= min(9, len(options)):
                screen.clear()
                return n - 1


# ---------------------------------------------------------------- progress
class Progress:
    """Overall progress across several parallel chunk workers."""

    def __init__(self, total: int | None, label: str = "") -> None:
        self.total = total
        self.label = label
        self.done = 0
        self.lock = threading.Lock()
        self._stop = False
        self._thread: threading.Thread | None = None
        self._samples: list[tuple[float, int]] = []
        self.start_time = time.time()

    def add(self, n: int) -> None:
        with self.lock:
            self.done += n

    def start(self) -> None:
        if not sys.stdout.isatty():
            return
        self._samples = [(time.time(), 0)]
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _speed(self) -> float:
        now = time.time()
        self._samples.append((now, self.done))
        while len(self._samples) > 2 and now - self._samples[0][0] > 5:
            self._samples.pop(0)
        if len(self._samples) < 2:
            return 0.0
        dt = self._samples[-1][0] - self._samples[0][0]
        if dt <= 0:
            return 0.0
        return (self._samples[-1][1] - self._samples[0][1]) / dt

    def _loop(self) -> None:
        while not self._stop:
            self._draw()
            time.sleep(0.25)

    def _draw(self) -> None:
        with self.lock:
            done = self.done
        speed = self._speed()
        width = min(34, max(16, term_width() - 60))
        if self.total:
            frac = min(1.0, done / self.total)
            filled = int(frac * width)
            bar = "#" * filled + "." * (width - filled)
            pct = frac * 100
            eta = (self.total - done) / speed if speed > 1 else None
            line = (
                f"  [{bar}] {pct:5.1f}%  "
                f"{human_size(done)}/{human_size(self.total)}  "
                f"{human_size(speed)}/s  ETA {human_time(eta)}"
            )
        else:
            line = f"  {human_size(done)}  {human_size(speed)}/s"
        if self.label:
            line = f"  {DIM}{self.label}{RESET}\n" + line
        sys.stdout.write("\r\x1b[2K" + trunc(line))
        sys.stdout.flush()

    def stop(self) -> None:
        self._stop = True
        if self._thread:
            self._thread.join(timeout=1)
        if sys.stdout.isatty():
            sys.stdout.write("\n")
            sys.stdout.flush()
