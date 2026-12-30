import importlib
import os
import subprocess
import sys


def _bootstrap():
    deps = ["numpy", "sounddevice"]
    missing = []
    for pkg in deps:
        try:
            importlib.import_module(pkg)
        except ImportError:
            missing.append(pkg)
    if not missing:
        return
    if os.environ.get("EVILEYE_BOOT") == "1":
        print("Не удалось установить: " + ", ".join(missing))
        print("Установи вручную: pip install " + " ".join(missing))
        sys.exit(1)
    os.environ["EVILEYE_BOOT"] = "1"
    for pkg in missing:
        print(f"Устанавливаю {pkg}...")
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
        except Exception as e:
            print("Ошибка установки:", e)
            sys.exit(1)
    os.execv(sys.executable, [sys.executable] + sys.argv)


_bootstrap()

import argparse
import math
import random
import threading
import time
import traceback
from collections import deque

import numpy as np
import tkinter as tk
import tkinter.font as tkfont

HAVE_WIN = False
try:
    import ctypes
    import ctypes.wintypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    HAVE_WIN = True
except Exception:
    pass

try:
    import sounddevice as sd
except Exception:
    sd = None

EYE_W, EYE_H = 64, 18
PAD_X, PAD_Y = 6, 3
FLAME_H = 5
BASE_FONT_SIZE = 9
PANEL_ROWS = 12
PANEL_COLS = 21
MAX_PW = 10

VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_MENU = 0x12
VK_L = 0x4C

GLYPHS = " .:-=+*#%@"
IRIS_FIBERS = 16
FLAME_GLYPHS = " ..::^^++*///###%%@"
MARQUEE = "*-+"
RING_CHARS = ".-~="

KEY_MASK = [
    "  ███  ",
    "  █ █  ",
    "  ███  ",
    "   █   ",
    "   █   ",
    "   ███ ",
    "   █   ",
]

GAME_KEYS = {
    "W": 0x57, "A": 0x41, "S": 0x53, "D": 0x44,
    "SHIFT": 0x10, "CTRL": 0x11, "SPACE": 0x20,
}
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
FALLBACK_MAP = {
    "w": "W", "a": "A", "s": "S", "d": "D",
    "Shift_L": "SHIFT", "Shift_R": "SHIFT",
    "Control_L": "CTRL", "Control_R": "CTRL",
    "space": "SPACE",
}

_LET = {
    "E": ["███████",
          "██     ",
          "█████  ",
          "██     ",
          "███████"],
    "V": ["██   ██",
          "██   ██",
          "██   ██",
          " ██ ██ ",
          "  ███  "],
    "I": ["███████",
          "   █   ",
          "   █   ",
          "   █   ",
          "███████"],
    "L": ["██     ",
          "██     ",
          "██     ",
          "██     ",
          "███████"],
    "Y": ["██   ██",
          " ██ ██ ",
          "  ███  ",
          "   █   ",
          "   █   "],
}

def _build_logo():
    letters = []
    col = 0
    for word in ("EVIL", "EYE"):
        for ch in word:
            letters.append((ch, col))
            col += max(len(s) for s in _LET[ch]) + 2
        col += 3
    W = col - 5
    H = 5
    out = [[" "] * (W + 2) for _ in range(H)]
    for ch, c0 in letters:
        g = _LET[ch]
        for r in range(H):
            for ci, cell in enumerate(g[r]):
                if cell == "█":
                    out[r][c0 + ci] = "█"
    return ["".join(o).rstrip() for o in out]

LOGO = _build_logo()

_D3 = {
    "0": ["███", "█ █", "█ █", "█ █", "███"],
    "1": [" █ ", "██ ", " █ ", " █ ", "███"],
    "2": ["███", "  █", "███", "█  ", "███"],
    "3": ["███", "  █", "███", "  █", "███"],
    "4": ["█ █", "█ █", "███", "  █", "  █"],
    "5": ["███", "█  ", "███", "  █", "███"],
    "6": ["███", "█  ", "███", "█ █", "███"],
    "7": ["███", "  █", "  █", "  █", "  █"],
    "8": ["███", "█ █", "███", "█ █", "███"],
    "9": ["███", "█ █", "███", "  █", "███"],
    ":": ["   ", " █ ", "   ", " █ ", "   "],
    " ": ["   ", "   ", "   ", "   ", "   "],
}

PRESETS = [
    ("RED", (255, 42, 42)),
    ("AMBER", (255, 150, 20)),
    ("LIME", (80, 255, 60)),
    ("CYAN", (0, 220, 255)),
    ("VIOLET", (170, 60, 255)),
    ("WHITE", (230, 230, 230)),
]

LEVEL_TAGS = ["deep", "blood", "hot", "glow", "white"]
FLAME_TAGS = ["f1", "f2", "f3", "f4"]

def clamp(v, a, b):
    return max(a, min(b, v))

def _shade(c, f):
    return tuple(clamp(int(v * f), 0, 255) for v in c)

def _mix(c1, c2, t):
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))

def _hex(c):
    return "#%02x%02x%02x" % c

def make_palette(accent):
    white = (255, 255, 255)
    eye = [_shade(accent, 0.40), _shade(accent, 0.70), accent,
           _mix(accent, white, 0.55), white]
    flame = [_shade(accent, 0.35), _shade(accent, 0.70),
             _shade(accent, 1.05), _mix(accent, white, 0.60)]
    return {
        "dim": _hex(_shade(accent, 0.35)),
        "eye": [_hex(c) for c in eye],
        "flame": [_hex(c) for c in flame],
        "spark": _hex(_mix(accent, white, 0.75)),
        "btn": _hex(_mix(accent, white, 0.15)),
        "lab": _hex(_mix(accent, white, 0.35)),
        "trough": _hex(_shade(accent, 0.16)),
        "active": _hex(_shade(accent, 0.15)),
        "hint": _hex(_shade(accent, 0.28)),
    }

def make_eye_state(w, h):
    return {
        "w": w, "h": h,
        "spikes_up": [random.random() for _ in range(w)],
        "spikes_dn": [random.random() for _ in range(w)],
        "teeth_up": [random.choice("v\\/|") for _ in range(w)],
        "teeth_dn": [random.choice("^/|\\") for _ in range(w)],
        "phase": [[random.uniform(0, math.tau) for _ in range(w)]
                  for _ in range(h)],
        "rate": [[random.uniform(0.3, 1.0) for _ in range(w)]
                 for _ in range(h)],
        "noise": [[0.5] * w for _ in range(h)],
        "cx": w / 2, "cy": h / 2,
        "gx": w / 2, "gy": h / 2, "tx": w / 2, "ty": h / 2,
        "blink": 0.0, "blink_start": -10.0,
        "next_blink": time.time() + random.uniform(2.0, 5.0),
    }

def update_noise(st, t):
    w, h = st["w"], st["h"]
    for j in range(h):
        rj, pj, nj = st["rate"][j], st["phase"][j], st["noise"][j]
        for i in range(w):
            nj[i] = 0.5 + 0.5 * math.sin(t * rj[i] + pj[i])

def render_eye(st, energy, t, key=False):
    w, h = st["w"], st["h"]
    cx, cy = w / 2, h / 2
    noise = st["noise"]
    SPIKES_UP, SPIKES_DN = st["spikes_up"], st["spikes_dn"]
    TEETH_UP, TEETH_DN = st["teeth_up"], st["teeth_dn"]

    breathe = 1.0 + 0.02 * math.sin(t * 1.1)
    pulse = 1.0 + energy * 0.06
    rx = min((w / 2 - 6) * breathe * pulse, w / 2 - 7)
    ry = min(rx * 0.40 * pulse * (1.0 - st["blink"] * 0.94), h / 2 - 2.0)

    jag_up = 0.45 + 0.5 * energy
    jag_dn = 0.30 + 0.35 * energy

    pupil_w = max(0.55, 1.0 - 0.30 * energy)
    pupil_h = max(1.0, ry * 0.45)
    iris_rx = min(4.0 if not key else 4.5, rx * 0.16 + 1.4)
    iris_ry = min(pupil_h * 1.6, ry * 0.58)
    hood = ry * 0.30

    if key:
        lim_x = max(0.5, rx - iris_rx - 1.5)
        lim_y = max(0.5, ry * 0.30)
        ph = math.sin(t * 0.5) * 0.85
        pv = math.sin(t * 0.37 + 1.3) * 0.6
        dx = clamp(ph, -lim_x, lim_x)
        dy = clamp(pv, -lim_y, lim_y)
    else:
        dx = (st["gx"] - cx)
        dy = (st["gy"] - cy)

    px, py = cx + dx, cy + dy
    grid = [[" "] * w for _ in range(h)]
    color_cells = []

    if ry <= 1.6:
        jc = clamp(int(round(cy)), 0, h - 1)
        for i in range(w):
            u = abs(i - cx) / max(rx, 1.0)
            if u > 1.0:
                continue
            n = noise[jc][i]
            grid[jc][i] = "#" if n > 0.35 else "-"
            color_cells.append((i, jc, 2))
        return grid, color_cells, (px, py)

    KH, KW = len(KEY_MASK), len(KEY_MASK[0])

    for i in range(w):
        xv = i - cx
        u = abs(xv) / max(rx, 1.0)
        if u > 1.0:
            continue
        prof = (1.0 - u ** 2.2) ** 0.6
        hh = ry * prof
        if hh < 0.6:
            j = clamp(int(round(cy)), 0, h - 1)
            if random.random() < 0.4:
                grid[j][i] = "@"
                color_cells.append((i, j, 2))
            continue

        sp_up = (SPIKES_UP[i] ** 2) * jag_up * (0.3 + 0.7 * prof)
        sp_dn = (SPIKES_DN[i] ** 2) * jag_dn * (0.3 + 0.7 * prof)
        top = cy - hh * 0.82 + hood * prof + sp_up
        bot = cy + hh * 0.95 - sp_dn
        jt = clamp(int(math.ceil(top)), 0, h - 1)
        jb = clamp(int(math.floor(bot)), 0, h - 1)

        if jt > jb:
            jm = clamp((jt + jb) // 2, 0, h - 1)
            grid[jm][i] = "#"
            color_cells.append((i, jm, 2))
            continue

        grid[jt][i] = "#" if SPIKES_UP[i] > 0.5 else "%"
        color_cells.append((i, jt, 2))
        if SPIKES_UP[i] > 0.78 and jt + 2 <= jb:
            grid[jt + 1][i] = TEETH_UP[i]
            color_cells.append((i, jt + 1, 1))

        grid[jb][i] = "#" if SPIKES_DN[i] > 0.7 else "-"
        color_cells.append((i, jb, 1))
        if SPIKES_DN[i] > 0.84 and jb - 1 > jt:
            grid[jb - 1][i] = TEETH_DN[i]
            color_cells.append((i, jb - 1, 1))

        for j in range(jt + 1, jb):
            n = noise[j][i]
            dyv = j - py
            dxw = i - px

            if j <= jt + 1 and j < py - 1:
                grid[j][i] = "." if n < 0.6 else ","
                continue

            ex = dxw / max(iris_rx, 0.5)
            ey = dyv / max(iris_ry, 0.5)
            dist_ri = math.hypot(ex, ey)

            if dist_ri <= 1.0:
                if key:
                    col = clamp(int(round((ex + 1) * (KW - 1) / 2)), 0, KW - 1)
                    row = clamp(int(round((ey + 1) * (KH - 1) / 2)), 0, KH - 1)
                    mc = KEY_MASK[row][col]
                    if mc == "█":
                        grid[j][i] = "█"
                        color_cells.append((i, j, 4))
                    elif dist_ri < 0.75:
                        grid[j][i] = " "
                    else:
                        gi = clamp(int(n * (len(GLYPHS) - 1)),
                                   0, len(GLYPHS) - 1)
                        grid[j][i] = GLYPHS[gi]
                        if gi >= 6:
                            color_cells.append((i, j, 4))
                        elif gi >= 3:
                            color_cells.append((i, j, 3))
                        elif gi >= 1:
                            color_cells.append((i, j, 1))
                else:
                    sx = dxw / max(pupil_w, 0.3)
                    sy = dyv / max(pupil_h, 0.5)
                    sd = math.hypot(sx, sy)
                    if sd < 1.0:
                        grid[j][i] = " "
                        continue
                    if sd < 1.7:
                        grid[j][i] = "@" if n > 0.45 else "%"
                        color_cells.append((i, j, 4 if n > 0.7 else 3))
                        continue
                    ang = math.atan2(dyv, dxw)
                    fiber = 0.5 + 0.5 * math.sin(ang * IRIS_FIBERS + n * 1.5)
                    base = 0.35 + 0.40 * dist_ri
                    tt = base + fiber * 0.18 + n * 0.06 + energy * 0.20
                    if dyv < 0:
                        tt *= 0.75
                    gi = clamp(int(tt * (len(GLYPHS) - 1)), 0, len(GLYPHS) - 1)
                    grid[j][i] = GLYPHS[gi]
                    if tt >= 1.0:
                        tier = 5
                    elif tt >= 0.85:
                        tier = 4
                    elif tt >= 0.68:
                        tier = 3
                    elif tt >= 0.50:
                        tier = 2
                    elif tt >= 0.35:
                        tier = 1
                    else:
                        tier = 0
                    if tier:
                        color_cells.append((i, j, tier))
            else:
                if n > 0.93:
                    grid[j][i] = ","
                elif n > 0.88 and dist_ri < 1.8:
                    grid[j][i] = "."

    return grid, color_cells, (px, py)

class Flame:
    SEG = 9
    SWITCH = 1.6

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.mask = []
        for x in range(w):
            u = abs(x - (w - 1) / 2) / max((w - 1) / 2, 1.0)
            self.mask.append(1.0 - 0.75 * u ** 1.4)
        self.n_pts = w // self.SEG + 2
        self.cur = [random.random() for _ in range(self.n_pts)]
        self.tgt = [random.random() for _ in range(self.n_pts)]
        self.next_switch = [random.uniform(0.5, 2.5) for _ in range(self.n_pts)]
        self.hbuf = [0.0] * w

    def _noise(self, x):
        f = x / self.SEG
        i0 = int(f)
        frac = f - i0
        a = self.cur[i0 % self.n_pts]
        b = self.cur[(i0 + 1) % self.n_pts]
        s = (1.0 - math.cos(frac * math.pi)) / 2.0
        v = a + (b - a) * s
        v += 0.08 * math.sin(x * 0.9)
        return clamp(v, 0.0, 1.0)

    def step(self, energy, flash, dt, sens=1.0):
        w = self.w
        boost = clamp(0.60 + energy * 0.90 * sens + flash * 0.30 * sens,
                      0.35, 1.30)
        for p in range(self.n_pts):
            self.next_switch[p] -= dt
            if self.next_switch[p] <= 0.0:
                self.next_switch[p] = random.expovariate(1.0 / self.SWITCH)
                self.tgt[p] = random.random()
            self.cur[p] += (self.tgt[p] - self.cur[p]) * min(1.0, dt * 1.2)
        for x in range(w):
            n = self._noise(x) ** 1.3
            H = (0.4 + (self.h - 0.8) * n) * boost * self.mask[x]
            H = min(H, self.h - 0.15)
            self.hbuf[x] += (H - self.hbuf[x]) * min(1.0, dt * 7.0)
        hb = self.hbuf[:]
        for x in range(w):
            xl = hb[x - 1] if x > 0 else hb[x]
            xr = hb[x + 1] if x < w - 1 else hb[x]
            self.hbuf[x] = (xl + hb[x] * 2.0 + xr) / 4.0

    def render(self):
        lines = []
        colored = []
        h = self.h
        for y in range(h):
            depth = (h - 1) - y
            row_chars = []
            for x in range(self.w):
                H = self.hbuf[x]
                if H <= 0.30 or depth >= H:
                    row_chars.append(" ")
                    continue
                rel = depth / max(H, 0.3)
                base = clamp(H / (h * 0.85), 0.0, 1.0)
                v = (1.0 - rel) * (0.35 + 0.65 * base)
                v *= 0.92 + 0.16 * random.random()
                v = clamp(v, 0.0, 1.0)
                if v < 0.10:
                    row_chars.append(" ")
                    continue
                gi = clamp(int(v * (len(FLAME_GLYPHS) - 1)), 1, len(FLAME_GLYPHS) - 1)
                row_chars.append(FLAME_GLYPHS[gi])
                if v >= 0.80:
                    tier = 4
                elif v >= 0.58:
                    tier = 3
                elif v >= 0.34:
                    tier = 2
                else:
                    tier = 1
                colored.append((x, y, tier))
            lines.append("".join(row_chars))
        return lines, colored

class Sparks:
    def __init__(self):
        self.p = []

    def update(self, dt, flame, energy, flash, cols):
        rate = 0.15 + energy * 1.6 + flash * 1.2
        if random.random() < rate * dt * 3.0:
            hot = [x for x in range(cols) if flame.hbuf[x] > 1.3]
            if hot:
                self.p.append({
                    "x": random.choice(hot),
                    "y": random.uniform(0.0, 1.0),
                    "vy": random.uniform(2.5, 5.5),
                    "life": random.uniform(0.5, 1.3),
                    "c": random.choice("*'+"),
                })
        for s in self.p:
            s["y"] += s["vy"] * dt
            s["x"] += random.choice((-1, 0, 0, 1))
            s["life"] -= dt
        self.p = [s for s in self.p
                  if s["life"] > 0.0 and s["y"] < FLAME_H]

    def render(self, lines, rows, cols):
        cells = []
        for s in self.p:
            row = rows - 1 - int(s["y"])
            if not (0 <= row < rows):
                continue
            col = clamp(int(s["x"]), 0, cols - 1)
            ch = s["c"] if s["life"] > 0.25 else "."
            if lines[row][col] == " ":
                lines[row] = lines[row][:col] + ch + lines[row][col + 1:]
                cells.append((col, row))
        return cells

class AudioLevel:
    def __init__(self):
        self.level = 0.0
        self.hist = []
        self._beat = False
        self.last_beat = 0.0
        self.lock = threading.Lock()

    def feed(self, rms, now):
        with self.lock:
            if rms > self.level:
                self.level = rms
            else:
                self.level += (rms - self.level) * 0.06
            self.hist.append(rms)
            if len(self.hist) > 45:
                self.hist.pop(0)
            avg = sum(self.hist) / len(self.hist)
            if rms > avg * 1.4 and rms > 0.02 and now - self.last_beat > 0.25:
                self._beat = True
                self.last_beat = now

    def get(self):
        with self.lock:
            return min(1.0, self.level * 14)

    def beat_pop(self):
        with self.lock:
            b = self._beat
            self._beat = False
            return b

def pick_system_device(devices):
    try:
        out_name = (sd.query_devices(kind="output")["name"] or "").lower()
    except Exception:
        out_name = ""

    cands = [(i, d) for i, d in enumerate(devices)
             if d["max_input_channels"] > 0 and "loopback" in d["name"].lower()]
    for i, d in cands:
        if out_name and out_name in d["name"].lower():
            return i, d, "loopback"
    if cands:
        return cands[0][0], cands[0][1], "loopback"

    st = [(i, d) for i, d in enumerate(devices)
          if d["max_input_channels"] > 0
          and ("стерео микшер" in d["name"].lower()
               or "stereo mix" in d["name"].lower()
               or "what u hear" in d["name"].lower())]
    if st:
        return st[0][0], st[0][1], "stereo-mix"
    return None, None, None

def audio_loop(level):
    if sd is None:
        print("sounddevice не установлен — пламя будет тлеть ровно.")
        print("Установите:  pip install sounddevice numpy")
        return

    print("sounddevice версия:", sd.__version__)

    def cb(indata, frames, t_, status):
        rms = float(np.sqrt(np.mean(indata ** 2)))
        level.feed(rms, time.time())

    stream = None
    try:
        devices = sd.query_devices()
        idx, d, kind = pick_system_device(devices)
        if d is not None:
            try:
                sr = int(d["default_samplerate"]) or 44100
                ch = min(2, max(1, d["max_input_channels"]))
                stream = sd.InputStream(device=idx, callback=cb, channels=ch,
                                        samplerate=sr, blocksize=1024)
                stream.start()
                stream.stop()
                label = ("системный звук (loopback)" if kind == "loopback"
                         else "системный звук (стерео-микшер)")
                print(f"Пламя слушает {label}: «{d['name']}».")
            except Exception as e:
                print(f"Не удалось открыть «{d['name']}»:",
                      type(e).__name__, "->", e)
                stream = None
        if d is None:
            print("Захват системы не найден. Доступные входы:")
            for i, dd in enumerate(devices):
                if dd["max_input_channels"] > 0:
                    print(f"  [{i}] {dd['name']}")
    except Exception as e:
        print("Ошибка выбора устройства:", type(e).__name__, "->", e)

    if stream is None:
        print("Пока не слышу музыку — пламя тлеет на минимуме.")
        try:
            stream = sd.InputStream(callback=cb, channels=1, samplerate=44100,
                                    blocksize=1024)
        except Exception as e:
            print("Аудио не запустилось:", e)
            return
    try:
        with stream:
            threading.Event().wait()
    except Exception as e:
        print("Аудио остановилось:", e)

def get_cursor_rel_window(win):
    if not HAVE_WIN:
        return None
    try:
        pt = ctypes.wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            wx = win.winfo_rootx() + win.winfo_width() / 2
            wy = win.winfo_rooty() + win.winfo_height() / 2
            return pt.x - wx, pt.y - wy
    except Exception:
        pass
    return None

def idle_seconds():
    if HAVE_WIN:
        try:
            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
                return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000.0
        except Exception:
            pass
    return 0.0

def poll_game_keys():
    if not HAVE_WIN:
        return None
    pressed = set()
    for name, vk in GAME_KEYS.items():
        try:
            if ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000:
                pressed.add(name)
        except Exception:
            pass
    return pressed

def poll_mouse_buttons():
    if not HAVE_WIN:
        return None
    try:
        l = bool(ctypes.windll.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
        r = bool(ctypes.windll.user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000)
        return l, r
    except Exception:
        return None

def log_exception():
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "evileye_error.log")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(time.strftime("[%Y-%m-%d %H:%M:%S]\n"))
            traceback.print_exc(file=fh)
            fh.write("\n")
    except Exception:
        pass

class App:
    def __init__(self, root, args):
        self.args = args
        self.root = root
        self.accent = (255, 42, 42)
        self.sens = 1.0
        self.always_top = True
        self.game_mode = False
        self.panel_packed = False
        self.eye_scale = 1.0
        self.palette = make_palette(self.accent)
        self.mode = "menu"
        self.footer_on = True
        self._updating = False
        self._drag = None
        self._active_page = "color"

        self.lock_enabled = True
        self.lock_timeout = 300
        self.password = []
        self.recording = False
        self._pw_buf = []
        self._last_pw_time = 0.0
        self._last_pw_sym = ""
        self.green_until = 0.0
        self.err_until = 0.0
        self._last_focus = 0.0
        self._hk_last = 0.0
        self.demo_lock = False
        self.lock_cols = 0
        self.lock_rows = 0
        self.lock_st = None
        self.rain = []

        self.level = AudioLevel()
        threading.Thread(target=audio_loop, args=(self.level,),
                         daemon=True).start()
        self.no_audio = sd is None

        self.cols = EYE_W + PAD_X * 2
        self.body_w = self.cols + PANEL_COLS
        self.flame_w = self.cols

        root.title("EVIL EYE")
        root.configure(bg="black")
        root.resizable(False, False)
        root.overrideredirect(True)

        self.font_size = self._pick_font_size(root)
        self.font = ("Courier New", self.font_size)
        self.logo_font = self.font

        probe = tkfont.Font(family="Courier New", size=self.font_size,
                            root=root)
        self.base_px = max(8, probe.metrics("linespace"))
        self.eye_px = self.base_px
        self.eye_font = ("Courier New", -self.eye_px)

        f = tkfont.Font(font=self.eye_font, root=root)
        self.row_h = max(1, f.metrics("linespace"))
        self.char_w = max(1, f.measure("M"))

        self._build_widgets()
        self._setup_drag()
        self._set_top(True)

        self.st = make_eye_state(EYE_W, EYE_H)
        self.SENS = 0.45
        self.MAX_DX = EYE_W * 0.20
        self.MAX_DY = EYE_H * 0.28

        self.prev_keys = set()
        self.fb_keys = set()

        self.l_clicks = deque()
        self.r_clicks = deque()
        self.l_held = False
        self.r_held = False
        self.fb_l_held = False
        self.fb_r_held = False

        self.t = 0.0
        self.frame = 0
        self.energy = 0.0
        self.f_flash = 0.0
        self.game_boost = 0.0
        self.last_time = time.time()
        self.last_dbg = 0.0

        self.show_menu()

        self.root.after(50, self._round_corners)

        root.bind("<KeyPress>", self._on_any_key)
        root.bind("<KeyRelease>", self._on_fb_key_up)
        if not HAVE_WIN:
            root.bind_all("<ButtonPress-1>", lambda e: self._fb_mouse(1, True))
            root.bind_all("<ButtonRelease-1>", lambda e: self._fb_mouse(1, False))
            root.bind_all("<ButtonPress-3>", lambda e: self._fb_mouse(3, True))
            root.bind_all("<ButtonRelease-3>", lambda e: self._fb_mouse(3, False))
        self._tick()

    def _round_corners(self):
        if not HAVE_WIN:
            return
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            if not hwnd:
                hwnd = self.root.winfo_id()
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def _pick_font_size(self, root):
        max_w = int(root.winfo_screenwidth() * 0.85)
        size = BASE_FONT_SIZE
        probe = tkfont.Font(family="Courier New", size=size, root=root)
        while size > 4 and self.cols * probe.measure("M") > max_w:
            size -= 1
            probe = tkfont.Font(family="Courier New", size=size, root=root)
        return size

    def _build_widgets(self):
        r = self.root
        p = self.palette
        F = self.font
        LF = self.logo_font

        self.body = tk.Frame(r, bg="black")
        self.body.pack(side="top", fill="both", expand=True)

        self.menu_frame = tk.Frame(self.body, bg="black")
        self.settings_frame = tk.Frame(self.body, bg="black")

        logo_w = max(len(s) for s in LOGO)
        self.logo_text = tk.Text(self.menu_frame, bg="black", fg=p["dim"],
                                 font=LF, width=logo_w, height=len(LOGO),
                                 borderwidth=0, highlightthickness=0,
                                 takefocus=0, wrap="none", cursor="arrow")
        self.logo_text.pack(pady=(20, 2))
        self.logo_text.configure(state="normal")
        self.logo_text.delete("1.0", "end")
        for i, line in enumerate(LOGO):
            self.logo_text.insert("end", line + "\n", f"lg{i}")
        self.logo_text.configure(state="disabled")

        self.menu_sep = tk.Label(self.menu_frame,
                                 text="──────────────────────────",
                                 bg="black", fg=p["dim"], font=F)
        self.menu_sep.pack(pady=(0, 10))

        menu_btn_size = max(8, self.font_size + 2)
        btn_kw = dict(font=("Courier New", menu_btn_size), bg="black",
                      fg=p["btn"], activebackground=p["active"],
                      activeforeground="#ffffff", relief="groove", bd=2,
                      highlightthickness=0, takefocus=0,
                      width=26, pady=5, cursor="hand2")
        self.btn_launch = tk.Button(self.menu_frame, text="  LAUNCH EYE  ",
                                    command=self.show_eye, **btn_kw)
        self.btn_settings = tk.Button(self.menu_frame, text="  SETTINGS  ",
                                      command=self.show_settings, **btn_kw)
        self.btn_exit = tk.Button(self.menu_frame, text="  EXIT  ",
                                  command=r.destroy, **btn_kw)
        self.btn_launch.pack(pady=4)
        self.btn_settings.pack(pady=4)
        self.btn_exit.pack(pady=4)

        for b in (self.btn_launch, self.btn_settings, self.btn_exit):
            self._bind_hover(b)

        self.footer_label = tk.Label(self.menu_frame,
                                     text="flame reacts to your music",
                                     bg="black", fg=p["dim"], font=F)
        self.footer_label.pack(side="bottom", pady=6)

        sf = self.settings_frame
        small_f = ("Courier New", max(6, self.font_size - 1))

        self.set_title = tk.Label(sf, text="╔══════════════════════╗\n"
                                          "║       SETTINGS       ║\n"
                                          "╚══════════════════════╝",
                                  bg="black", fg=p["eye"][2],
                                  font=("Courier New", menu_btn_size, "bold"),
                                  justify="left", anchor="w")
        self.set_title.pack(pady=(10, 4))

        setbody = tk.Frame(sf, bg="black")
        setbody.pack(fill="x", padx=6)
        self.set_side = tk.Frame(setbody, bg="black")
        self.set_side.pack(side="left", fill="y", padx=(4, 10))
        self.set_host = tk.Frame(setbody, bg="black")
        self.set_host.pack(side="left", fill="both", expand=True)

        self.set_pages = {}
        self.set_side_btns = {}
        self.set_side_seps = []
        page_labels = [("color", "COLOR"), ("flame", "FLAME"),
                       ("window", "WINDOW"), ("game", "GAME"),
                       ("lock", "LOCK")]
        for i, (key, label) in enumerate(page_labels):
            pg = tk.Frame(self.set_host, bg="black")
            self.set_pages[key] = pg
            b = tk.Button(self.set_side, text=label, font=small_f,
                          bg="black", fg=p["lab"],
                          activebackground=p["active"],
                          activeforeground="#ffffff", relief="flat",
                          bd=0, highlightthickness=0, takefocus=0,
                          cursor="hand2", anchor="w", width=12,
                          pady=4,
                          command=lambda k=key: self._show_set_page(k))
            b.pack(fill="x", pady=2)
            b.bind("<Enter>", lambda e, btn=b: btn.configure(fg="#ffffff"))
            b.bind("<Leave>", lambda e, k=key: self._side_leave(k))
            self.set_side_btns[key] = b
            if i < len(page_labels) - 1:
                sep = tk.Label(self.set_side, text="─" * 12,
                               bg="black", fg=p["hint"], font=small_f)
                sep.pack(fill="x", pady=0)
                self.set_side_seps.append(sep)

        sep2 = tk.Label(self.set_side, text="─" * 12,
                        bg="black", fg=p["hint"], font=small_f)
        sep2.pack(fill="x", pady=0)
        self.set_side_seps.append(sep2)
        self.btn_back = tk.Button(
            self.set_side, text="BACK TO MENU", font=small_f,
            bg="black", fg=p["lab"],
            activebackground=p["active"],
            activeforeground="#ffffff", relief="flat",
            bd=0, highlightthickness=0, takefocus=0,
            cursor="hand2", anchor="w", width=12, pady=4,
            command=self.show_menu)
        self.btn_back.pack(fill="x", pady=2)
        self.btn_back.bind(
            "<Enter>", lambda e: self.btn_back.configure(fg="#ffffff"))
        self.btn_back.bind(
            "<Leave>", lambda e: self.btn_back.configure(
                fg=self.palette["lab"]))

        # --- страница COLOR ---
        pc = self.set_pages["color"]
        self.sec_color = self._section(pc, "ACCENT COLOR", small_f)
        self.swatch = tk.Label(pc, bg=_hex(self.accent),
                               width=34, height=2, relief="ridge",
                               highlightthickness=0, takefocus=0,
                               cursor="hand2")
        self.swatch.pack(padx=12, pady=(3, 0))
        self.hex_label = tk.Label(pc, text=_hex(self.accent).upper(),
                                  bg="black", fg=p["lab"],
                                  font=("Courier New", small_f[1], "bold"))
        self.hex_label.pack(pady=(1, 2))

        self.preset_row = tk.Frame(pc, bg="black")
        self.preset_row.pack(pady=(2, 0))
        self.preset_btns = []
        for name, rgb in PRESETS:
            b = tk.Button(self.preset_row, text="", width=3, bd=1,
                          bg=_hex(rgb), activebackground=_hex(rgb),
                          activeforeground="#ffffff", relief="ridge",
                          cursor="hand2", highlightthickness=0,
                          takefocus=0,
                          command=lambda rgb=rgb: self._set_preset(rgb))
            b.pack(side="left", padx=3)
            self.preset_btns.append(b)

        self.scales = []
        chan_fg = ("#ff5050", "#50ff80", "#6090ff")
        for name, val, cfg in zip(("R", "G", "B"), self.accent, chan_fg):
            row = tk.Frame(pc, bg="black")
            row.pack(fill="x", padx=12, pady=1)
            tk.Label(row, text=name, bg="black", fg=cfg,
                     font=("Courier New", small_f[1] + 1, "bold"),
                     width=2).pack(side="left")
            s = tk.Scale(row, from_=0, to=255, orient="horizontal",
                         bg="black", fg=p["lab"], highlightthickness=0,
                         takefocus=0, troughcolor=p["trough"], font=small_f,
                         length=220, showvalue=True)
            s.set(val)
            s.pack(side="left")
            self.scales.append(s)

        # --- страница FLAME ---
        pf = self.set_pages["flame"]
        self.sec_flame = self._section(pf, "FLAME SENSITIVITY", small_f)
        self.sens_scale = tk.Scale(pf, from_=0.3, to=2.0, resolution=0.05,
                                   orient="horizontal", bg="black",
                                   fg=p["lab"], highlightthickness=0,
                                   takefocus=0,
                                   troughcolor=p["trough"],
                                   font=small_f, length=260,
                                   showvalue=True)
        self.sens_scale.set(self.sens)
        self.sens_scale.pack(padx=12, pady=3)
        self.sens_hint = tk.Label(pf, text="how hard music pumps the fire",
                                  bg="black", fg=p["hint"], font=small_f)
        self.sens_hint.pack(pady=(0, 2))

        # --- страница WINDOW ---
        pw_ = self.set_pages["window"]
        self.sec_scale = self._section(pw_, "WINDOW SCALE", small_f)
        self.scale_scale = tk.Scale(pw_, from_=50, to=150, resolution=5,
                                    orient="horizontal", bg="black",
                                    fg=p["lab"], highlightthickness=0,
                                    takefocus=0,
                                    troughcolor=p["trough"],
                                    font=small_f, length=260,
                                    showvalue=True)
        self.scale_scale.set(int(self.eye_scale * 100))
        self.scale_scale.pack(padx=12, pady=3)
        self.scale_hint = tk.Label(pw_, text="size of the eye scene, %",
                                   bg="black", fg=p["hint"], font=small_f)
        self.scale_hint.pack(pady=(0, 2))

        self.sec_window = self._section(pw_, "WINDOW", small_f)
        self.tgl_top = self._make_toggle(
            pw_, "ALWAYS ON TOP", lambda: self.always_top, self._set_top)

        # --- страница GAME ---
        pgame = self.set_pages["game"]
        self.sec_game = self._section(pgame, "GAME MODE", small_f)
        self.tgl_game = self._make_toggle(
            pgame, "KEYBOARD OVERLAY", lambda: self.game_mode, self._set_game)
        self.game_hint = tk.Label(
            pgame, text="keys panel on the right of the eye + mouse CPS",
            bg="black", fg=p["hint"], font=small_f)
        self.game_hint.pack(fill="x", padx=12, pady=(0, 2))

        # --- страница LOCK ---
        pl = self.set_pages["lock"]
        self.sec_lock = self._section(pl, "LOCK SCREEN", small_f)
        self.tgl_lock_on = self._make_toggle(
            pl, "LOCK ENABLED", lambda: self.lock_enabled, self._set_lock_on)

        self.lock_body = tk.Frame(pl, bg="black")
        self.lock_body.pack(fill="x")

        self.lock_scale = tk.Scale(self.lock_body, from_=0, to=1800,
                                   resolution=10, orient="horizontal",
                                   bg="black", fg=p["lab"],
                                   highlightthickness=0, takefocus=0,
                                   troughcolor=p["trough"],
                                   font=small_f, length=260,
                                   showvalue=True)
        self.lock_scale.set(self.lock_timeout)
        self.lock_scale.pack(padx=12, pady=3)
        self.lock_hint = tk.Label(self.lock_body,
                                  text="idle seconds before lock"
                                       " (0 = off)",
                                  bg="black", fg=p["hint"], font=small_f)
        self.lock_hint.pack(pady=(0, 4))

        self.pw_label = tk.Label(self.lock_body, text=self._pw_text(),
                                 bg="black", fg=p["lab"], font=small_f)
        self.pw_label.pack(padx=12, pady=(0, 2))
        pw_row = tk.Frame(self.lock_body, bg="black")
        pw_row.pack(pady=(0, 2))
        self.btn_record = tk.Button(pw_row, text=" RECORD PASSWORD ",
                                    font=small_f, bg="black", fg=p["btn"],
                                    activebackground=p["active"],
                                    activeforeground="#ffffff",
                                    relief="groove", bd=2,
                                    highlightthickness=0, takefocus=0,
                                    command=self._start_record,
                                    cursor="hand2", pady=2)
        self.btn_clear = tk.Button(pw_row, text=" CLEAR ",
                                   font=small_f, bg="black", fg=p["btn"],
                                   activebackground=p["active"],
                                   activeforeground="#ffffff",
                                   relief="groove", bd=2,
                                   highlightthickness=0, takefocus=0,
                                   command=self._clear_pw, cursor="hand2",
                                   pady=2)
        self.btn_record.pack(side="left", padx=3)
        self.btn_clear.pack(side="left", padx=3)
        self.btn_test_lock = tk.Button(self.lock_body, text=" TEST LOCK ",
                                       font=small_f, bg="black", fg=p["btn"],
                                       activebackground=p["active"],
                                       activeforeground="#ffffff",
                                       relief="groove", bd=2,
                                       highlightthickness=0, takefocus=0,
                                       command=self._manual_lock,
                                       cursor="hand2", pady=2)
        self.btn_test_lock.pack(pady=(0, 2))
        for b in (self.btn_record, self.btn_clear, self.btn_test_lock):
            self._bind_hover(b)

        for s in self.scales:
            s.configure(command=self._on_rgb)
        self.sens_scale.configure(command=self._on_sens)
        self.scale_scale.configure(command=self._on_eye_scale)
        self.lock_scale.configure(command=self._on_lock_timeout)
        self._show_set_page("color")

        self.eye_text = tk.Text(self.body, bg="black", fg=p["dim"],
                                font=self.eye_font,
                                width=self.cols, height=EYE_H + PAD_Y * 2,
                                borderwidth=0, highlightthickness=0,
                                takefocus=0, insertbackground="black",
                                wrap="none", cursor="arrow")
        self._style_eye_text()

        self.btn_eye_exit = tk.Button(self.body, text=" EXIT ",
                                      font=("Courier New",
                                            -max(10, self.eye_px)),
                                      bg="black", fg=p["btn"],
                                      activebackground=p["active"],
                                      activeforeground="#ffffff",
                                      relief="groove", bd=1,
                                      highlightthickness=0, takefocus=0,
                                      command=self.show_menu, cursor="hand2")
        self._bind_hover(self.btn_eye_exit)

        self.key_panel = tk.Text(self.body, bg="black", fg=p["dim"],
                                 font=self.eye_font,
                                 width=PANEL_COLS, height=PANEL_ROWS,
                                 borderwidth=0, highlightthickness=0,
                                 takefocus=0, insertbackground="black",
                                 wrap="none", cursor="arrow")
        self._style_key_panel()

        self.lock_text = tk.Text(self.body, bg="black", fg=p["dim"],
                                 font=self.eye_font,
                                 width=self.cols, height=10,
                                 borderwidth=0, highlightthickness=0,
                                 takefocus=0, insertbackground="black",
                                 wrap="none", cursor="arrow")
        self._style_lock_text()

        self.flame = Flame(self.flame_w, FLAME_H)
        self.sparks = Sparks()
        self.flame_text = tk.Text(r, bg="black", fg=p["dim"],
                                  font=self.font,
                                  width=self.flame_w, height=FLAME_H,
                                  borderwidth=0, highlightthickness=0,
                                  takefocus=0, wrap="none", cursor="arrow")
        self.flame_text.pack(side="bottom", fill="x")
        self._style_flame_text()

    def _show_set_page(self, key):
        for pg in self.set_pages.values():
            pg.pack_forget()
        self.set_pages[key].pack(fill="both", expand=True)
        self._active_page = key
        self._sync_side_buttons()

    def _sync_side_buttons(self):
        p = self.palette
        for k, b in self.set_side_btns.items():
            b.configure(fg=p["eye"][2] if k == self._active_page
                        else p["lab"],
                        activebackground=p["active"])
        self.btn_back.configure(fg=p["lab"],
                                activebackground=p["active"])
        for sep in self.set_side_seps:
            sep.configure(fg=p["hint"])

    def _side_leave(self, key):
        b = self.set_side_btns[key]
        b.configure(fg=self.palette["eye"][2] if key == self._active_page
                    else self.palette["lab"])

    def _set_lock_on(self, value):
        self.lock_enabled = value
        self._refresh_lock_page()

    def _refresh_lock_page(self):
        if self.lock_enabled:
            self.lock_body.pack(fill="x")
        else:
            self.lock_body.pack_forget()

    def _style_lock_text(self):
        p = self.palette
        t = self.lock_text
        t.configure(state="normal")
        for tag, col in zip(LEVEL_TAGS, p["eye"]):
            t.tag_configure(tag, foreground=col)
        t.tag_configure("mq", foreground=p["btn"])
        t.tag_configure("green", foreground="#00ff66")
        t.tag_configure("lockhint", foreground=p["hint"])
        t.tag_configure("time", foreground=p["eye"][3])
        t.tag_configure("scan", foreground=p["hint"])
        t.tag_configure("dots", foreground=p["spark"])
        t.tag_configure("dotsoff", foreground=p["hint"])
        t.tag_configure("err", foreground="#000000",
                        background=p["eye"][2])
        t.configure(state="disabled")

    def _setup_drag(self):
        for w in (self.body, self.menu_frame, self.settings_frame,
                  self.eye_text, self.flame_text, self.key_panel):
            w.bind("<Button-1>", self._start_drag)
            w.bind("<B1-Motion>", self._do_drag)

    def _start_drag(self, event):
        self._drag = (event.x_root - self.root.winfo_x(),
                      event.y_root - self.root.winfo_y())
        return "break"

    def _do_drag(self, event):
        if self._drag:
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            x = clamp(event.x_root - self._drag[0], 0, max(0, sw - w))
            y = clamp(event.y_root - self._drag[1], 0, max(0, sh - h))
            self.root.geometry(f"+{x}+{y}")
        return "break"

    def _make_toggle(self, parent, label, getter, setter):
        size = max(7, self.font_size - 1)
        font = ("Courier New", size)
        track = 5

        row = tk.Frame(parent, bg="black")
        row.pack(fill="x", padx=12, pady=1)

        lab = tk.Label(row, text=f" {label}", bg="black",
                       fg=self.palette["lab"], font=font, anchor="w")
        lab.pack(side="left")

        t = tk.Text(row, height=1, width=track + 4, bg="black", bd=0,
                    highlightthickness=0, takefocus=0, font=font,
                    cursor="hand2")
        t.pack(side="left", padx=(10, 0))
        t.configure(state="normal")

        def refresh():
            p = self.palette
            on = getter()
            t.delete("1.0", "end")
            t.tag_delete("tk_body", "tk_knob")
            t.tag_configure("tk_body", foreground=p["hint"],
                            background="black")
            t.tag_configure("tk_knob", foreground="#000000",
                            background="#ffffff")
            if on:
                t.insert("1.0", "(" + "█" * track + "O" + ")")
                t.tag_add("tk_body", "1.1", f"1.{1 + track}")
                t.tag_add("tk_knob", f"1.{1 + track}", f"1.{2 + track}")
            else:
                t.insert("1.0", "(" + "O" + "─" * track + ")")
                t.tag_add("tk_knob", "1.1", "1.2")
                t.tag_add("tk_body", "1.2", f"1.{2 + track}")

        def enter(_e):
            lab.configure(fg="#ffffff")

        def leave(_e):
            lab.configure(fg=self.palette["lab"])

        def click(_e):
            setter(not getter())
            refresh()
            return "break"

        t.bind("<Button-1>", click)
        t.bind("<Enter>", enter)
        t.bind("<Leave>", leave)
        lab.bind("<Enter>", enter)
        lab.bind("<Leave>", leave)
        lab.bind("<Button-1>", click)
        t._refresh = refresh
        t._lab = lab
        refresh()
        return t

    def _style_key_panel(self):
        p = self.palette
        t = self.key_panel
        t.configure(state="normal")
        t.configure(fg=p["dim"])
        t.tag_configure("kidle", foreground=p["dim"])
        t.tag_configure("kpress", foreground="#000000",
                        background=p["eye"][2],
                        font=("Courier New", -self.eye_px, "bold"))
        t.tag_configure("cps", foreground=p["spark"],
                        font=("Courier New", -self.eye_px, "bold"))
        t.configure(state="disabled")

    def _flame_target(self):
        if self.mode == "lock":
            return self.lock_cols
        if self.mode == "eye" and self.panel_packed:
            return self.body_w
        return self.cols

    def _sync_flame_width(self):
        tgt = self._flame_target()
        if tgt != self.flame_w:
            self.flame = Flame(tgt, FLAME_H)
            self.flame_w = tgt
            self.flame_text.configure(width=tgt)

    def _sync_flame_font(self):
        fnt = self.eye_font if self.mode in ("eye", "lock") else self.font
        if self.mode == "lock" and hasattr(self, "lock_font"):
            fnt = self.lock_font
        if str(self.flame_text.cget("font")) != str(fnt):
            self.flame_text.configure(font=fnt)

    def _clamp_pos(self, w, h):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = self.root.winfo_x()
        y = self.root.winfo_y()
        nx = clamp(x, 0, max(0, sw - w))
        ny = clamp(y, 0, max(0, sh - h))
        if nx != x or ny != y:
            self.root.geometry(f"+{nx}+{ny}")

    def _apply_geometry(self):
        r = self.root
        if self.mode == "lock":
            sw = r.winfo_screenwidth()
            sh = r.winfo_screenheight()
            r.geometry(f"{sw}x{sh}+0+0")
            return
        self._sync_flame_width()
        r.update_idletasks()
        if self.mode == "eye":
            req_h = self.eye_text.winfo_reqheight()
            req_w = self.eye_text.winfo_reqwidth()
            if self.panel_packed:
                req_h = max(req_h, self.key_panel.winfo_reqheight())
                req_w += self.key_panel.winfo_reqwidth() + 6
        elif self.mode == "settings":
            req_h = self.settings_frame.winfo_reqheight()
            req_w = self.settings_frame.winfo_reqwidth()
        else:
            req_h = self.menu_frame.winfo_reqheight()
            req_w = self.menu_frame.winfo_reqwidth()
        w = max(req_w, self.flame_text.winfo_reqwidth()) + 4
        h = req_h + self.flame_text.winfo_reqheight() + 10
        r.geometry(f"{w}x{h}")
        self._clamp_pos(w, h)

    def _place_overlay(self):
        body_h = self.body.winfo_height()
        body_w = self.body.winfo_width()
        eye_w = self.eye_text.winfo_reqwidth()
        eye_h = self.eye_text.winfo_reqheight()
        panel_w = self.key_panel.winfo_reqwidth() if self.panel_packed else 0
        panel_h = self.key_panel.winfo_reqheight() if self.panel_packed else 0
        block_w = eye_w + ((panel_w + 6) if panel_w else 0)
        block_h = max(eye_h, panel_h)
        x0 = max(2, (body_w - block_w) // 2)
        y0 = max(0, (body_h - block_h) // 2)
        self.eye_text.place(x=x0, y=y0 + max(0, (block_h - eye_h) // 2))
        if self.panel_packed:
            self.key_panel.place(x=x0 + eye_w + 6,
                                 y=y0 + max(0, (block_h - panel_h) // 2))

    def _section(self, parent, title, font):
        pad = max(4, 30 - len(title))
        text = f"── {title} " + "─" * pad
        lbl = tk.Label(parent, text=text,
                       bg="black", fg=self.palette["lab"],
                       font=font, anchor="w")
        lbl.pack(fill="x", padx=8, pady=(10, 2))
        return lbl

    def _bind_hover(self, btn):
        def enter(_e):
            btn.configure(bg=self.palette["active"], fg="#ffffff")
        def leave(_e):
            btn.configure(bg="black", fg=self.palette["btn"])
        btn.bind("<Enter>", enter)
        btn.bind("<Leave>", leave)

    def _style_eye_text(self):
        p = self.palette
        t = self.eye_text
        t.configure(state="normal")
        for tag, col in zip(LEVEL_TAGS, p["eye"]):
            t.tag_configure(tag, foreground=col)
        t.configure(state="disabled")

    def _style_flame_text(self):
        p = self.palette
        t = self.flame_text
        t.configure(state="normal")
        for tag, col in zip(FLAME_TAGS, p["flame"]):
            t.tag_configure(tag, foreground=col)
        t.tag_configure("spark", foreground=p["spark"])
        t.configure(state="disabled")

    def _style_logo(self):
        p = self.palette
        cols = [p["eye"][0], p["eye"][0], p["eye"][1],
                p["eye"][2], p["eye"][3], p["eye"][0]]
        lt = self.logo_text
        lt.configure(state="normal")
        for i in range(len(LOGO)):
            lt.tag_configure(f"lg{i}", foreground=cols[min(i, len(cols) - 1)])
        lt.configure(state="disabled")

    def _pw_text(self):
        if self.recording:
            tail = " ".join(self.password)
            shown = (tail + " _").strip()
            return f"password: {shown}  (ESC to finish)"
        if self.password:
            return "password: " + " ".join(self.password)
        return "password: not set"

    def _update_pw_label(self):
        self.pw_label.configure(text=self._pw_text())

    def _start_record(self):
        self.password = []
        self.recording = True
        self.btn_record.configure(text=" RECORDING... ")
        self._update_pw_label()

    def _clear_pw(self):
        self.password = []
        self.recording = False
        self.btn_record.configure(text=" RECORD PASSWORD ")
        self._update_pw_label()

    def _finish_record(self):
        self.recording = False
        self.btn_record.configure(text=" RECORD PASSWORD ")
        self._update_pw_label()

    def _manual_lock(self):
        self.show_lock()

    def _on_lock_timeout(self, v):
        self.lock_timeout = int(float(v))

    def _check_hotkey(self):
        if not HAVE_WIN or not self.lock_enabled or self.mode == "lock":
            return
        try:
            u32 = ctypes.windll.user32
            win = (u32.GetAsyncKeyState(VK_LWIN) & 0x8000
                   or u32.GetAsyncKeyState(VK_RWIN) & 0x8000)
            alt = u32.GetAsyncKeyState(VK_MENU) & 0x8000
            lk = u32.GetAsyncKeyState(VK_L) & 0x8000
            if win and alt and lk:
                now = time.time()
                if now - self._hk_last > 1.0:
                    self._hk_last = now
                    self.show_lock()
        except Exception:
            pass

    def _on_any_key(self, event):
        if event.keysym == "Escape":
            if self.recording:
                self._finish_record()
                return
            if self.mode == "eye":
                self.show_menu()
                return
            if self.mode == "settings":
                self.show_menu()
                return
        if self.recording:
            if len(self.password) < MAX_PW:
                self.password.append(event.keysym)
                self._update_pw_label()
                if len(self.password) >= MAX_PW:
                    self._finish_record()
            return
        if self.mode == "lock":
            self._lock_key(event.keysym)
            return
        self._on_fb_key(event)

    def _on_fb_key(self, event):
        name = FALLBACK_MAP.get(event.keysym)
        if name:
            self.fb_keys.add(name)

    def _on_fb_key_up(self, event):
        name = FALLBACK_MAP.get(event.keysym)
        if name:
            self.fb_keys.discard(name)

    def _fb_mouse(self, button, down):
        if button == 1:
            self.fb_l_held = down
            if down:
                self._register_click("l")
        else:
            self.fb_r_held = down
            if down:
                self._register_click("r")

    def _register_click(self, side):
        now = time.time()
        (self.l_clicks if side == "l" else self.r_clicks).append(now)
        self.game_boost = min(1.0, self.game_boost + 0.25)
        if not self.no_audio:
            self.f_flash = min(1.2, self.f_flash + 0.35)

    def _prune_cps(self, now):
        for q in (self.l_clicks, self.r_clicks):
            while q and q[0] < now - 1.0:
                q.popleft()

    def _lock_key(self, keysym):
        if not self.password:
            self._exit_lock()
            return
        now = time.time()
        if now - self._last_pw_time < 0.12 and keysym == self._last_pw_sym:
            return
        self._last_pw_time, self._last_pw_sym = now, keysym
        pw = self.password
        buf = self._pw_buf + [keysym]
        if buf != pw[:len(buf)]:
            self._pw_buf = []
            self.err_until = now + 1.2
            if not self.no_audio:
                self.f_flash = min(1.2, self.f_flash + 0.6)
            return
        self._pw_buf = buf
        if self._pw_buf == pw:
            self._pw_buf = []
            self.green_until = now + 1.0

    def _enter_lock_mode(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        px = clamp(int(sh * 0.05), 10, 30)
        lf = ("Courier New", -px)
        f = tkfont.Font(font=lf, root=self.root)
        cw = max(1, f.measure("M"))
        rh = max(1, f.metrics("linespace"))
        self.lock_font = lf
        cols = clamp(int(sw * 0.98 / cw), 60, 240)
        rows = clamp(int(sh * 0.94 / rh), 22, 90)
        eye_h = clamp(rows - 18, 8, 34)
        eye_w = clamp(int(eye_h * 3.4), 40, cols - 10)
        self.lock_cols = cols
        self.lock_rows = rows
        self.lock_st = make_eye_state(eye_w, eye_h)
        self.lock_text.configure(font=lf, width=cols, height=rows)
        self.rain = [
            {"x": random.uniform(0, cols - 1),
             "y": random.uniform(-20, rows),
             "v": random.uniform(3.0, 8.0)}
            for _ in range(max(12, (cols * rows) // 1100))
        ]

    def show_lock(self):
        self.eye_text.place_forget()
        self.btn_eye_exit.place_forget()
        self._update_panel_visibility(False)
        self.menu_frame.pack_forget()
        self.settings_frame.pack_forget()
        self.mode = "lock"
        self.demo_lock = not self.password
        self.green_until = 0.0
        self.err_until = 0.0
        self._pw_buf = []
        self._enter_lock_mode()
        self._sync_flame_width()
        self._sync_flame_font()
        self._style_lock_text()
        self.lock_text.pack(expand=True)
        self.root.update_idletasks()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{sw}x{sh}+0+0")
        self.root.attributes("-topmost", True)
        self._grab_focus()

    def _grab_focus(self):
        try:
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass
        if HAVE_WIN:
            try:
                hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
                if not hwnd:
                    hwnd = self.root.winfo_id()
                ctypes.windll.user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    def _exit_lock(self):
        self.lock_text.pack_forget()
        self.root.attributes("-topmost", self.always_top)
        self.mode = "menu"
        self.show_menu()

    def _check_auto_lock(self, now):
        if self.mode == "lock" or self.recording or not self.lock_enabled:
            return
        if self.lock_timeout <= 0 or not self.password:
            return
        if idle_seconds() >= self.lock_timeout:
            self.show_lock()

    def _render_clock(self, s):
        lines = ["", "", "", "", ""]
        for i, ch in enumerate(s):
            glyph = _D3.get(ch, ["   ", "   ", "   ", "   ", "   "])
            for r in range(5):
                lines[r] += glyph[r] + (" " if i < len(s) - 1 else "")
        return lines

    def _tick_lock(self, now, dt):
        t = self.t
        st = self.lock_st
        if st is None:
            self._exit_lock()
            return
        if now > self.green_until > 0:
            self._exit_lock()
            return

        if now - self._last_focus > 0.5:
            self._last_focus = now
            self._grab_focus()

        if st["blink_start"] >= 0:
            p = (now - st["blink_start"]) / 0.35
            if p >= 1.0:
                st["blink_start"] = -1.0
                st["blink"] = 0.0
                st["next_blink"] = now + random.uniform(3.0, 7.0)
            else:
                st["blink"] = math.sin(p * math.pi) ** 2
        elif now >= st["next_blink"]:
            st["blink_start"] = now

        update_noise(st, t)

        energy = 0.30 + 0.20 * math.sin(t * 0.9)
        if self.err_until > now:
            energy = min(1.0, energy + 0.5)
        self.energy += (energy - self.energy) * 0.12

        grid, color_cells, _ = render_eye(st, self.energy, t, key=True)

        rows, cols = self.lock_rows, self.lock_cols
        g = [[" "] * cols for _ in range(rows)]
        tags = []
        green = self.green_until > now
        err = self.err_until > now
        live_tag = "green" if green else "scan"

        def put(rr, cc, ch, tag):
            g[rr][cc] = ch
            tags.append((rr, cc, tag))

        for d in self.rain:
            d["y"] += d["v"] * dt
            if d["y"] >= rows:
                d["y"] = -random.uniform(0, 8)
                d["x"] = random.uniform(0, cols - 1)
            rr = int(d["y"])
            cc = int(d["x"])
            if 0 <= rr < rows and 0 <= cc < cols:
                put(rr, cc, "," if d["v"] > 5.5 else ".", live_tag)

        sy = int((t * 9.0) % (rows + 24)) - 12
        if 0 <= sy < rows:
            for c in range(1, cols - 1):
                if g[sy][c] == " ":
                    put(sy, c, "-", live_tag)

        mi = int(t * 10)
        ml = len(MARQUEE)
        for c in range(cols):
            for rr in (0, rows - 1):
                ch = MARQUEE[(c + mi + (rr and 1)) % ml]
                put(rr, c, ch, "green" if green else "mq")
        for rr in range(1, rows - 1):
            for c in (0, cols - 1):
                ch = MARQUEE[(rr + mi + 2) % ml]
                put(rr, c, ch, "green" if green else "mq")

        clock = self._render_clock(time.strftime("%H:%M:%S"))
        clock_w = len(clock[0])
        clock_top = 2
        clock_x0 = max(1, (cols - clock_w) // 2)
        clock_bottom = clock_top
        for j, line in enumerate(clock):
            rr = clock_top + j
            for ci, ch in enumerate(line):
                if ch != " ":
                    put(rr, clock_x0 + ci, ch,
                        "green" if green else "time")
            clock_bottom = rr + 1

        eye_w, eye_h = st["w"], st["h"]
        top_zone = clock_bottom + 1
        bot_zone = rows - 7
        oy = top_zone + max(0, (bot_zone - top_zone - eye_h) // 2)
        ox = max(1, (cols - eye_w) // 2)
        cells_by_row = {}
        for ci, cj, tier in color_cells:
            cells_by_row.setdefault(cj, []).append((ci, tier))
        for j in range(eye_h):
            rr = oy + j
            if not (0 <= rr < rows):
                continue
            for ci in range(eye_w):
                col = ox + ci
                if 0 <= col < cols:
                    ch = grid[j][ci]
                    g[rr][col] = ch
                    if green and ch != " ":
                        tags.append((rr, col, "green"))
            if not green:
                for ci, tier in cells_by_row.get(j, ()):
                    col = ox + ci
                    if 0 <= col < cols:
                        tags.append((rr, col, LEVEL_TAGS[tier - 1]))

        ccx = ox + eye_w / 2
        ccy = oy + eye_h / 2
        rrx = eye_w / 2 + 2.5
        rry = eye_h / 2 + 1.5
        seg = 44
        for k in range(seg):
            ang = (k / seg) * math.tau + t * 0.8
            x = int(round(ccx + rrx * math.cos(ang)))
            y = int(round(ccy + rry * math.sin(ang)))
            if not (0 <= y < rows and 1 <= x < cols - 1):
                continue
            if g[y][x] != " ":
                continue
            ch = RING_CHARS[(k + int(t * 3)) % len(RING_CHARS)]
            put(y, x, ch, live_tag)

        for border_y in (oy - 1, oy + eye_h):
            if not (0 <= border_y < rows):
                continue
            for ci in range(eye_w):
                col = ox + ci
                if 1 <= col < cols - 1 and g[border_y][col] == " ":
                    put(border_y, col, "-", live_tag)

        cap = "SYSTEM LOCKED"
        cy_row = rows - 7
        cx0 = max(1, (cols - len(cap)) // 2)
        for ci in range(len(cap)):
            put(cy_row, cx0 + ci, cap[ci], live_tag)

        db = rows - 5
        if err:
            dstr = "WRONG KEY"
            dx = max(1, (cols - len(dstr)) // 2)
            for ci in range(len(dstr)):
                put(db, dx + ci, dstr[ci], "err")
        elif self.password:
            dstr = " ".join("█" if i < len(self._pw_buf) else "─"
                            for i in range(len(self.password)))
            dx = max(1, (cols - len(dstr)) // 2)
            for ci in range(len(dstr)):
                if dstr[ci] != " ":
                    put(db, dx + ci, dstr[ci],
                        "green" if green else
                        ("dots" if dstr[ci] == "█" else "dotsoff"))

        if self.demo_lock:
            hint = "no password set - any key exits"
        elif green:
            hint = "ACCESS GRANTED"
        elif err:
            hint = "start over..."
        else:
            hint = "type your password"
        if int(t * 1.5) % 2 and not green and not err:
            hint += " _"
        hint = hint[:cols - 2]
        hy = rows - 3
        hx = max(1, (cols - len(hint)) // 2)
        for ci in range(len(hint)):
            put(hy, hx + ci, hint[ci],
                "green" if green or self.demo_lock else "lockhint")

        lt = self.lock_text
        lt.configure(state="normal")
        lt.delete("1.0", "end")
        lt.insert("end", "\n".join("".join(g[rr]) for rr in range(rows)))
        tag_spans = {}
        for rr, c, tag in tags:
            tag_spans.setdefault(tag, []).append((rr, c))
        for tag, cells in tag_spans.items():
            for rr, c in cells:
                try:
                    lt.tag_add(tag, f"{rr + 1}.{c}", f"{rr + 1}.{c + 1}")
                except tk.TclError:
                    pass
        lt.configure(state="disabled")

        if self.no_audio:
            f_e = 0.30 + 0.12 * math.sin(t * 0.7)
            f_flash = 0.0
        else:
            f_e = self.level.get()
            if self.level.beat_pop():
                self.f_flash = 0.9
        self.f_flash *= 0.90
        f_flash = self.f_flash

        self.flame.step(f_e, f_flash, dt, self.sens)
        lines, flame_cells = self.flame.render()
        self.sparks.update(dt, self.flame, f_e, f_flash, self.flame_w)
        spark_cells = self.sparks.render(lines, FLAME_H, self.flame_w)

        ft = self.flame_text
        ft.configure(state="normal")
        ft.delete("1.0", "end")
        ft.insert("end", "\n".join(lines))
        for tier, tag in enumerate(FLAME_TAGS, start=1):
            for col, row, _ in [cc for cc in flame_cells if cc[2] == tier]:
                try:
                    ft.tag_add(tag, f"{row + 1}.{col}", f"{row + 1}.{col + 1}")
                except tk.TclError:
                    pass
        for col, row in spark_cells:
            try:
                ft.tag_add("spark", f"{row + 1}.{col}", f"{row + 1}.{col + 1}")
            except tk.TclError:
                pass
        ft.configure(state="disabled")

    def _tick_inner(self):
        now = time.time()
        dt = min(0.1, now - self.last_time)
        self.last_time = now
        self.t += 0.04
        self.frame += 1
        t = self.t

        self._check_hotkey()

        if self.mode == "lock":
            self._tick_lock(now, dt)
        else:
            if self.frame % 12 == 0:
                self._apply_geometry()
            self._check_auto_lock(now)
            if self.mode != "lock":
                self._tick_normal(now, dt, t)

    def _tick(self):
        try:
            self._tick_inner()
        except Exception:
            log_exception()
        self.root.after(40, self._tick)

    def _tick_normal(self, now, dt, t):
        st = self.st

        if self.mode == "eye":
            g = get_cursor_rel_window(self.root)
            if g is not None:
                dxw, dyw = g
                nx = clamp(dxw / max(1, self.root.winfo_screenwidth() / 2 * self.SENS),
                           -1.0, 1.0)
                ny = clamp(dyw / max(1, self.root.winfo_screenheight() / 2 * self.SENS),
                           -1.0, 1.0)
                nx = math.copysign(abs(nx) ** 0.75, nx)
                ny = math.copysign(abs(ny) ** 0.75, ny)
                st["tx"] = st["cx"] + nx * self.MAX_DX
                st["ty"] = st["cy"] + ny * self.MAX_DY
            else:
                st["tx"] = st["cx"] + (0.6 * math.sin(t * 0.21)
                                       + 0.4 * math.sin(t * 0.13 + 1.7)) * 1.5
                st["ty"] = st["cy"] + (0.6 * math.sin(t * 0.17 + 0.8)
                                       + 0.4 * math.sin(t * 0.09)) * 0.8

            st["gx"] += (st["tx"] - st["gx"]) * 0.12
            st["gy"] += (st["ty"] - st["gy"]) * 0.12

            if now >= st["next_blink"] and st["blink_start"] < 0:
                st["blink_start"] = now
            if st["blink_start"] >= 0:
                p = (now - st["blink_start"]) / 0.35
                if p >= 1.0:
                    st["blink_start"] = -1.0
                    st["blink"] = 0.0
                    st["next_blink"] = now + random.uniform(4.0, 9.0)
                else:
                    st["blink"] = math.sin(p * math.pi) ** 2

        game_pressed = set()
        if self.game_mode and self.mode == "eye":
            polled = poll_game_keys()
            if polled is not None:
                game_pressed = polled
            else:
                game_pressed = set(self.fb_keys)
            new_keys = game_pressed - self.prev_keys
            if new_keys:
                self.game_boost = min(1.0, self.game_boost + 0.35)
                if not self.no_audio:
                    self.f_flash = min(1.2, self.f_flash + 0.5)
            self.prev_keys = game_pressed

            mp = poll_mouse_buttons()
            if mp is not None:
                l_now, r_now = mp
                if l_now and not self.l_held:
                    self._register_click("l")
                if r_now and not self.r_held:
                    self._register_click("r")
                self.l_held, self.r_held = l_now, r_now
            else:
                self.l_held = self.fb_l_held
                self.r_held = self.fb_r_held
            self._prune_cps(now)

            self._draw_key_panel(game_pressed,
                                 len(self.l_clicks), len(self.r_clicks))
        self.game_boost *= 0.95

        eye_energy = 0.25 + 0.18 * math.sin(t * 0.9) + self.game_boost * 0.5
        self.energy += (eye_energy - self.energy) * 0.12
        energy = self.energy

        if self.no_audio:
            f_e = 0.30 + 0.12 * math.sin(t * 0.7)
            f_flash = 0.0
        else:
            f_e = self.level.get()
            if self.level.beat_pop():
                self.f_flash = 0.9
        f_e = min(1.0, f_e + self.game_boost * 0.6)
        self.f_flash *= 0.90
        f_flash = self.f_flash

        self.flame.step(f_e, f_flash, dt, self.sens)
        lines, flame_cells = self.flame.render()

        self.sparks.update(dt, self.flame, f_e, f_flash, self.flame_w)
        spark_cells = self.sparks.render(lines, FLAME_H, self.flame_w)

        ft = self.flame_text
        ft.configure(state="normal")
        ft.delete("1.0", "end")
        ft.insert("end", "\n".join(lines))
        for tier, tag in enumerate(FLAME_TAGS, start=1):
            for col, row, _ in [cc for cc in flame_cells if cc[2] == tier]:
                try:
                    ft.tag_add(tag, f"{row + 1}.{col}", f"{row + 1}.{col + 1}")
                except tk.TclError:
                    pass
        for col, row in spark_cells:
            try:
                ft.tag_add("spark", f"{row + 1}.{col}", f"{row + 1}.{col + 1}")
            except tk.TclError:
                pass
        ft.configure(state="disabled")

        if self.mode == "eye":
            update_noise(st, t)
            grid, color_cells, (px, py) = render_eye(st, energy, t)

            et = self.eye_text
            et.configure(state="normal")
            et.delete("1.0", "end")
            for j in range(EYE_H + PAD_Y * 2):
                et.insert("end", "".join(
                    grid[j - PAD_Y][i - PAD_X]
                    if 0 <= j - PAD_Y < EYE_H and 0 <= i - PAD_X < EYE_W else " "
                    for i in range(self.cols)) + "\n")

            def tag_cells(cells, tag, sx, sy):
                for cell in cells:
                    i, j = cell[0], cell[1]
                    col, row = sx + i, sy + j + 1
                    if 0 <= row <= EYE_H + PAD_Y * 2 and 0 <= col < self.cols:
                        try:
                            et.tag_add(tag, f"{row}.{col}", f"{row}.{col + 1}")
                        except tk.TclError:
                            pass

            for tier, tag in enumerate(LEVEL_TAGS, start=1):
                cells = [cc for cc in color_cells if cc[2] == tier]
                if cells:
                    tag_cells(cells, tag, PAD_X, PAD_Y)
            et.configure(state="disabled")

            self._place_overlay()

        if self.mode == "menu" and self.frame % 25 == 0:
            self.footer_on = not self.footer_on
            base = "flame reacts to your music"
            self.footer_label.configure(text=base + " _" if self.footer_on else base)

        if self.args.debug and now - self.last_dbg > 0.5:
            self.last_dbg = now
            print(f"экран={self.mode} огонь={f_e:.2f} вспышка={f_flash:.2f} "
                  f"искр={len(self.sparks.p)} клавиши={len(game_pressed)} "
                  f"CPS L/R={len(self.l_clicks)}/{len(self.r_clicks)}")

    def show_menu(self):
        self.eye_text.place_forget()
        self.btn_eye_exit.place_forget()
        self._update_panel_visibility(False)
        for fr in (self.menu_frame, self.settings_frame):
            fr.pack_forget()
        self.mode = "menu"
        self._sync_flame_font()
        self.menu_frame.pack(fill="both", expand=True)
        self._apply_geometry()

    def show_settings(self):
        self.eye_text.place_forget()
        self.btn_eye_exit.place_forget()
        self._update_panel_visibility(False)
        self.menu_frame.pack_forget()
        self.mode = "settings"
        self._sync_flame_font()
        self.settings_frame.pack(fill="both", expand=True)
        self._apply_geometry()

    def show_eye(self):
        self.menu_frame.pack_forget()
        self.settings_frame.pack_forget()
        self.mode = "eye"
        self._sync_flame_font()
        self._update_panel_visibility(self.game_mode)
        self._apply_geometry()
        self.root.update_idletasks()
        self._place_overlay()
        self.btn_eye_exit.place(relx=1.0, x=-8, y=6, anchor="ne")

    def _update_panel_visibility(self, visible):
        if visible and not self.panel_packed:
            self.panel_packed = True
        elif not visible and self.panel_packed:
            self.key_panel.place_forget()
            self.panel_packed = False

    def _on_rgb(self, *_):
        if self._updating:
            return
        self.accent = (self.scales[0].get(), self.scales[1].get(),
                       self.scales[2].get())
        self.palette = make_palette(self.accent)
        self.swatch.configure(bg=_hex(self.accent))
        self.hex_label.configure(text=_hex(self.accent).upper())
        self._apply_palette()

    def _set_preset(self, rgb):
        self._updating = True
        for s, v in zip(self.scales, rgb):
            s.set(v)
        self._updating = False
        self.accent = rgb
        self.palette = make_palette(rgb)
        self.swatch.configure(bg=_hex(rgb))
        self.hex_label.configure(text=_hex(rgb).upper())
        self._apply_palette()

    def _on_sens(self, v):
        self.sens = float(v)

    def _eye_px_size(self):
        px = max(6, int(round(self.base_px * self.eye_scale)))
        max_w = int(self.root.winfo_screenwidth() * 0.92)
        probe = tkfont.Font(family="Courier New", size=-px, root=self.root)
        while px > 6 and (self.cols + PANEL_COLS) * probe.measure("M") > max_w:
            px -= 1
            probe = tkfont.Font(family="Courier New", size=-px, root=self.root)
        return px

    def _on_eye_scale(self, v):
        self.eye_scale = float(v) / 100.0
        new_px = self._eye_px_size()
        if new_px == self.eye_px:
            return
        self.eye_px = new_px
        self.eye_font = ("Courier New", -self.eye_px)
        f = tkfont.Font(font=self.eye_font, root=self.root)
        self.row_h = max(1, f.metrics("linespace"))
        self.char_w = max(1, f.measure("M"))
        self.eye_text.configure(font=self.eye_font)
        self.key_panel.configure(font=self.eye_font)
        self._sync_flame_font()
        self.btn_eye_exit.configure(
            font=("Courier New", -max(10, self.eye_px)))
        self._style_key_panel()
        self._apply_geometry()
        self.root.update_idletasks()
        if self.mode == "eye":
            self._place_overlay()

    def _set_top(self, value):
        self.always_top = value
        try:
            self.root.attributes("-topmost", self.always_top)
        except tk.TclError:
            pass

    def _set_game(self, value):
        self.game_mode = value
        if self.mode == "eye":
            self._update_panel_visibility(self.game_mode)
            self._apply_geometry()
            self.root.update_idletasks()
            self._place_overlay()
            self.btn_eye_exit.place(relx=1.0, x=-8, y=6, anchor="ne")

    def _apply_palette(self):
        p = self.palette
        self._style_logo()
        self.menu_sep.configure(fg=p["dim"])
        self.footer_label.configure(fg=p["dim"])
        for b in (self.btn_launch, self.btn_settings, self.btn_exit,
                  self.btn_eye_exit,
                  self.btn_record, self.btn_clear, self.btn_test_lock):
            b.configure(fg=p["btn"], activebackground=p["active"])
        self._sync_side_buttons()
        self.set_title.configure(fg=p["eye"][2])
        for sec in (self.sec_color, self.sec_flame, self.sec_scale,
                    self.sec_window, self.sec_game, self.sec_lock):
            sec.configure(fg=p["lab"])
        self.hex_label.configure(fg=p["lab"])
        self.pw_label.configure(fg=p["lab"])
        for h in (self.sens_hint, self.scale_hint, self.game_hint,
                  self.lock_hint):
            h.configure(fg=p["hint"])
        for tg in (self.tgl_top, self.tgl_game, self.tgl_lock_on):
            tg._lab.configure(fg=p["lab"])
        for s in self.scales + [self.sens_scale, self.scale_scale,
                                self.lock_scale]:
            s.configure(fg=p["lab"], troughcolor=p["trough"],
                        activebackground=p["active"])
        self.tgl_top._refresh()
        self.tgl_game._refresh()
        self.tgl_lock_on._refresh()
        self.eye_text.configure(fg=p["dim"])
        self._style_eye_text()
        self._style_flame_text()
        self._style_key_panel()
        self._style_lock_text()

    def _draw_key_panel(self, pressed, l_cps, r_cps):
        bo = 1
        wo = bo + 6

        lines = []
        idle_spans = []
        press_spans = []
        cps_spans = []

        lines.append(" " * wo + "┌─────┐")
        lines.append(" " * wo + "│  W  │")
        idle_spans.append((1, wo + 1, wo + 6))
        if "W" in pressed:
            press_spans.append((1, wo + 1, wo + 6))

        lines.append(" " * bo + "┌─────┬─────┬─────┐")
        lines.append(" " * bo + "│  A  │  S  │  D  │")
        for k, name in enumerate(("A", "S", "D")):
            a, b = bo + 1 + k * 6, bo + 6 + k * 6
            idle_spans.append((3, a, b))
            if name in pressed:
                press_spans.append((3, a, b))

        lines.append(" " * bo + "├" + "─" * 17 + "┤")
        lines.append(" " * bo + "│" + "SPACE".center(17) + "│")
        idle_spans.append((5, bo + 1, bo + 18))
        if "SPACE" in pressed:
            press_spans.append((5, bo + 1, bo + 18))

        lines.append(" " * bo + "├" + "─" * 8 + "┬" + "─" * 8 + "┤")
        lines.append(" " * bo + "│" + "SHIFT".center(8) + "│"
                     + "CTRL".center(8) + "│")
        idle_spans.append((7, bo + 1, bo + 9))
        idle_spans.append((7, bo + 10, bo + 18))
        if "SHIFT" in pressed:
            press_spans.append((7, bo + 1, bo + 9))
        if "CTRL" in pressed:
            press_spans.append((7, bo + 10, bo + 18))

        lines.append(" " * bo + "├" + "─" * 8 + "┬" + "─" * 8 + "┤")
        lines.append(" " * bo + "│" + " LMB ".center(8) + "│"
                     + " RMB ".center(8) + "│")
        lw = str(min(99, l_cps)).center(8)
        rw = str(min(99, r_cps)).center(8)
        lines.append(" " * bo + "│" + lw + "│" + rw + "│")
        lines.append(" " * bo + "└" + "─" * 8 + "┴" + "─" * 8 + "┘")
        for row_i in (9, 10):
            idle_spans.append((row_i, bo + 1, bo + 9))
            if self.l_held:
                press_spans.append((row_i, bo + 1, bo + 9))
            idle_spans.append((row_i, bo + 10, bo + 18))
            if self.r_held:
                press_spans.append((row_i, bo + 10, bo + 18))
        cps_spans.append((10, bo + 1, bo + 9))
        cps_spans.append((10, bo + 10, bo + 18))

        kp = self.key_panel
        kp.configure(state="normal")
        kp.delete("1.0", "end")
        for line in lines:
            kp.insert("end", line + "\n")
        for row_i, a, b in idle_spans:
            try:
                kp.tag_add("kidle", f"{row_i + 1}.{a}", f"{row_i + 1}.{b}")
            except tk.TclError:
                pass
        for row_i, a, b in cps_spans:
            try:
                kp.tag_add("cps", f"{row_i + 1}.{a}", f"{row_i + 1}.{b}")
            except tk.TclError:
                pass
        for row_i, a, b in press_spans:
            try:
                kp.tag_add("kpress", f"{row_i + 1}.{a}", f"{row_i + 1}.{b}")
            except tk.TclError:
                pass
        kp.configure(state="disabled")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mic", action="store_true", help="слушать микрофон")
    ap.add_argument("--debug", action="store_true")
    args = ap.parse_args()

    root = tk.Tk()
    try:
        App(root, args)
        root.mainloop()
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()
