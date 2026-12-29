#!/usr/bin/env python3
"""MATA 01 - satu mata ASCII hidup di terminal.

Gerakkan mouse   = mata mengikuti
TAHAN klik kiri  = marah: pupil celah, darah, glitch, mata gemetar, dan
                   gelombang denyut saraf dari balik mata
TAHAN klik kanan = hipnotis: iris spiral ungu
M                = ganti mode: DISTORSI <-> SHARINGAN. Di mode SHARINGAN:
                   klik kiri = 3 tomoe -> Kakashi -> Madara -> mata biasa,
                   TAHAN klik kiri saat Kakashi = Kamui: layar tersedot ke kursor,
                   TAHAN klik kanan = Rinne Sharingan, lama-lama menangis darah,
                   TAHAN klik kiri saat Madara = Susanoo,
                   klik kanan saat Madara = Mugen Tsukuyomi (klik lagi = bubar)
Di mode awal mata punya perasaan (kaget, risih, curiga, mengantuk) dan mata-mata
kecil sesekali terbuka di kegelapan (Swarm).
Diam 3 detik     = autopilot: menatap, berkedip, melacak, menyala, terdistorsi
Spasi = kedip, p = warna (CRIMSON/AZURE), h = info, q = keluar

Cara kerja singkat:
  1. Tiap frame dihitung dua peta pada 2x4 titik per karakter: L (terang) dan
     C (warna, 0 = merah .. 1 = krem) (Eye.maps, Eye.ball).
  2. Yang terlalu gelap jadi hitam kosong; noise membuat tepinya compang-camping.
  3. Area halus memakai tangga huruf, tepi memakai huruf yang bentuknya paling
     cocok dengan 2x4 titik di kotak itu (glyphs).
  4. Autopilot (Pilot) adalah naskah adegan yang diacak sedikit tiap putaran.
"""
import math
import os
import re
import select
import signal
import sys
import termios
import time
import tty

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # matriks kecil: 1 utas lebih cepat
import numpy as np  # noqa: E402

# ---------------------------------------------------- perkakas terminal ----
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])")
ON = "\x1b[?1049h\x1b[?25l\x1b[?7l\x1b[?1000h\x1b[?1003h\x1b[?1006h\x1b[2J"
OFF = "\x1b[?1006l\x1b[?1003l\x1b[?1000l\x1b[0m\x1b[?7h\x1b[?25h\x1b[?1049l"


def put(chars, col, x, y, text, c):
    rows, cols = chars.shape
    if not 0 <= y < rows:
        return
    for i, ch in enumerate(text):
        if 0 <= x + i < cols:
            chars[y, x + i], col[y, x + i] = ch, c


def write_all(fd, data):
    while data:
        data = data[os.write(fd, data):]



SX, SY = 2, 4                   # titik per karakter
FPS = 60
VIEW_W, VIEW_H = 2.72, 1.62     # luas pandang; setengah lebar mata = 1
EYE_Y = .03                     # mata sedikit di atas tengah
BALL = 1.16                     # jari-jari bola mata
TAP = .25                       # klik lebih singkat dari ini = ganti mata, bukan kamui
IDLE = 3.0                      # detik tanpa mouse sebelum autopilot

NORMAL, PREDATOR, HYPNO, SHARINGAN, MANGEKYO, RINNE, MADARA = range(7)
#              redup           dasar            terang           krem
PALETTES = [("CRIMSON", [(120, 14, 4), (255, 42, 8), (255, 122, 48), (255, 224, 138)]),
            ("AZURE", [(6, 34, 120), (22, 104, 255), (84, 178, 255), (222, 242, 255)])]
DISTORT = [(120, 6, 4), (255, 28, 8), (255, 96, 62), (255, 206, 178)]
BLOOD = [(112, 2, 6), (232, 12, 18), (255, 92, 70), (250, 232, 214)]     # sharingan
LILAC = [(74, 52, 104), (140, 112, 172), (180, 162, 200), (232, 222, 240)]   # rinne
CHAKRA = [(14, 26, 104), (36, 92, 240), (112, 184, 255), (230, 246, 255)]  # susanoo
BARK = [(46, 30, 22), (112, 80, 56), (176, 134, 96), (244, 214, 176)]
VIOLET = [(58, 10, 120), (150, 40, 255), (222, 104, 255), (255, 214, 255)]

# cakupan tinta tiap huruf pada kisi 2x4 (basis 36)
CHARS = np.array(list(" .'`,-_:;~\"^/\\()<>+=*xoX#%&@8"))
INK = ("00000000000011441177000061140000000013d60000aa00000000kk00661144003913d600a47c00"
       "33ee000011jj7700021mk36020m13k0602ean06c00bc0oc8008ege0000e8eg000088ij0000ffff00"
       "22op220000ddon8700hhppbb33nnml7722vxxv5562zkjz6f51uhxyfe23yzzzid44utrrcb")
INK = np.array([int(c, 36) for c in INK], np.float32).reshape(-1, SX * SY) / 35


def smooth(x, a, b):
    x = np.clip((x - a) / (b - a), 0, 1)
    return x * x * (3 - 2 * x)


def ease(x):
    x = min(1., max(0., x))
    return x * x * (3 - 2 * x)


def ramp(stops):
    """Palet 4 warna -> tabel 64 warna."""
    x, a = np.linspace(0, 1, 64), np.array(stops, float)
    return np.stack([np.interp(x, (0, .11, .5, 1), a[:, k]) for k in range(3)], -1)


# ------------------------------------------------------------- tekstur ----
class Tex:
    N = 1024                       # sisi tekstur; berulang tiap 4 satuan
    TH, RD = 2048, 192             # tekstur iris: sudut x jarak

    def __init__(self, seed=11):
        self.rng = np.random.default_rng(seed)
        n = self.N
        self.fbm = self.cloud(n, n, 12, 12, 5)
        self.fine = self.cloud(n, n, 120, 120, 2)
        self.streak = self.cloud(n, n, 26, 150, 2)     # goresan tegak
        self.dash = self.cloud(n, n, 170, 60, 2)       # goresan mendatar
        # urat besar meliuk seperti asap: noise yang dibengkokkan noise lain
        a, wy, wx = self.cloud(n, n, 25, 14, 2), self.cloud(n, n, 17, 17, 2), self.cloud(n, n, 17, 17, 2)
        iy, ix = np.mgrid[0:n, 0:n]
        a = a[(iy + (wy - .5) * 105).astype(int) % n, (ix + (wx - .5) * 105).astype(int) % n]
        self.swirl = np.exp(-((a - .5) / .12) ** 2).astype(np.float32)
        # saraf: garis bercabang yang memanjang menjauhi mata
        a, b = self.cloud(n, n, 9, 30, 3), self.cloud(n, n, 16, 62, 2)
        w = self.cloud(n, n, 14, 14, 3)
        a = a[iy, (ix + (w - .5) * 120).astype(int) % n]
        b = b[iy, (ix + (w - .5) * 150).astype(int) % n]
        self.nerve = np.maximum(np.exp(-((a - .5) / .036) ** 2),
                                .7 * np.exp(-((b - .5) / .042) ** 2)).astype(np.float32)
        self.iris()
        self.mangekyo()

    def mangekyo(self):
        """Bilah hitam Mangekyou (1 = hitam) pada sudut x jarak, disalin dari foto."""
        R, T = 160, 1024
        # tepi dua daerah merah bagian bawah, satuan piksel foto (pusat 966, 966)
        rim = np.radians(np.linspace(33.3, 146.9, 24))
        outer = [(210, 1458), (340, 1449), (470, 1424), (600, 1527), (770, 1613), (940, 1660),
                 (1120, 1674), (1330, 1650), (1530, 1580), (1720, 1462)]
        outer += [(966 + 902 * math.cos(a), 966 + 902 * math.sin(a)) for a in rim]
        inner = [(966, 1266), (1140, 1333), (1334, 1392), (1230, 1477), (1080, 1545), (912, 1571),
                 (770, 1554), (640, 1500), (521, 1412), (750, 1350)]
        th = np.arange(T) * 2 * math.pi / T
        e = (np.arange(R)[:, None] + .5) / R * 966
        x, y = e * np.cos(th), -e * np.sin(th)             # layar: y ke bawah
        red = np.zeros((R, T), bool)
        for poly in (outer, inner):
            q, hit = np.array(poly, float) - 966, np.zeros((R, T), bool)
            for (ax, ay), (bx, by) in zip(q, np.roll(q, -1, 0)):
                if ay != by:
                    hit ^= ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
            red |= hit
        # sudut dibulatkan ke kelipatan 3 supaya ketiga bilah sama persis
        turn = [red[:, (np.arange(T) + round(k * T / 3)) % T] for k in range(3)]
        red = turn[0] | turn[1] | turn[2] | (e < 180)
        self.blade = (~red).astype(np.float32)
        # Madara, juga dari foto (pusat 223.5, jari-jari 223.5): sabuk luar di atas,
        # daerah dalam, dan tiga lingkaran merah
        rim = np.radians(np.linspace(44.6, 135.4, 24))
        belt = [(75, 78), (115, 100), (140, 80), (170, 64), (188, 45), (223, 34), (252, 40),
                (290, 57), (318, 76), (338, 96), (372, 77)]
        belt += [(223.5 + 208 * math.cos(a), 223.5 - 208 * math.sin(a)) for a in rim]
        core = [(268, 123), (290, 118), (325, 130), (355, 165), (369, 210), (368, 240), (340, 235),
                (310, 243), (290, 268), (284, 290), (289, 315), (285, 340), (262, 358), (220, 363),
                (170, 355), (137, 342), (152, 328), (163, 300), (160, 270), (140, 243), (113, 235),
                (100, 215), (93, 190), (100, 150), (125, 112), (160, 92), (167, 92), (175, 115),
                (195, 137), (223, 145), (250, 137)]
        x, y, e = x / 966 * 223.5, y / 966 * 223.5, e / 966 * 223.5
        red = np.zeros((R, T), bool)
        for poly in (belt, core):
            q, hit = np.array(poly, float) - 223.5, np.zeros((R, T), bool)
            for (ax, ay), (bx, by) in zip(q, np.roll(q, -1, 0)):
                if ay != by:
                    hit ^= ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
            red |= hit
        red |= np.hypot(x, y + 134.5) < 34
        turn = [red[:, (np.arange(T) + round(k * T / 3)) % T] for k in range(3)]
        dark = ~(turn[0] | turn[1] | turn[2]) | (e < 41)
        self.blade2 = dark.astype(np.float32)

    def cloud(self, h, w, fy, fx, octaves):
        """Noise halus yang tersambung di tepinya, nilai 0..1."""
        out, amp = np.zeros((h, w), np.float32), 1.
        for _ in range(octaves):
            g = self.rng.random((fy, fx), np.float32)
            y, x = np.arange(h) * fy / h, np.arange(w) * fx / w
            iy, ix = y.astype(int), x.astype(int)
            ty, tx = smooth(y - iy, 0, 1)[:, None], smooth(x - ix, 0, 1)[None]
            jy, jx = (iy + 1) % fy, (ix + 1) % fx
            top = g[iy][:, ix] * (1 - tx) + g[iy][:, jx] * tx
            bot = g[jy][:, ix] * (1 - tx) + g[jy][:, jx] * tx
            out += (amp * (top * (1 - ty) + bot * ty)).astype(np.float32)
            amp, fy, fx = amp * .5, min(h, fy * 2), min(w, fx * 2)
        lo, hi = np.percentile(out, [1, 99])
        return np.clip((out - lo) / (hi - lo), 0, 1).astype(np.float32)

    def iris(self):
        R, T = self.RD, self.TH
        e = np.linspace(0, 1, R, dtype=np.float32)[:, None]
        big = self.cloud(R, T, 1, 58, 1)
        thin = self.cloud(R, T, 4, 130, 1)
        hole = self.cloud(R, T, 5, 34, 1)
        # celah hitam: baji bergerigi yang melebar ke tepi, plus lubang kecil
        th = np.arange(T, dtype=np.float32)[None] / T
        crypt = np.zeros((R, T), np.float32)
        n = 46
        for c in range(n):
            mid = (c + self.rng.uniform(-.28, .28)) / n
            start, width = self.rng.uniform(.24, .66), self.rng.uniform(.22, .62) / n
            lean = self.rng.uniform(-.25, .25) / n
            d = np.abs((th - mid - lean * (e - start) + .5) % 1 - .5)
            half = width * np.clip((e - start) / (1 - start), 0, 1) ** .6 * (.65 + .7 * thin)
            crypt = np.maximum(crypt, np.clip((half - d) * n * 9, 0, 1))
        pits = smooth(hole + .25 * (thin - .5) - 1.0 + .12 * smooth(e, .3, .7), 0, .07)
        self.crypt = np.maximum(crypt, pits * smooth(e, .22, .34)).astype(np.float32)
        ring = np.exp(-((e - .20 - .05 * (big - .5)) / .022) ** 2)
        self.ring = (ring * (thin > .38)).astype(np.float32)
        self.fiber = np.clip(.80 + .55 * (thin - .5) + .25 * (big - .5), 0, 1.2).astype(np.float32)

    def at(self, tex, u, v):
        n = self.N
        return tex[(v * (n / 4)).astype(np.int32) & (n - 1),
                   (u * (n / 4)).astype(np.int32) & (n - 1)]


# -------------------------------------------------------- mata kecil ----
class Swarm:
    """Mata-mata kecil di kegelapan: terbuka, menatap kursor, menutup kalau didekati."""

    def __init__(self, rng):
        self.rng, self.eyes, self.next = rng, [], 2.

    def step(self, dt, t, eye, on, rage):
        rng, xm, ym = self.rng, float(eye.x[-1]), float(eye.y[0])
        yb = -float(eye.y[-1])
        cap = (7 + 7 * rage) if on else 0
        if on and t > self.next and len(self.eyes) < cap:
            self.next = t + rng.uniform(.7, 2.6) * (1 - .9 * rage)
            for _ in range(30):                        # cari tempat gelap yang kosong
                size = rng.uniform(.13, .27)
                x, y = rng.uniform(size - xm, xm - size), rng.uniform(.6 * size + .03 - yb, ym - .6 * size - .03)
                gap = np.hypot(x / (1.08 + size), y / (.57 + .6 * size))
                if (gap > 1 and np.hypot(*(eye.mark - (x, y))) > .35
                        and all(np.hypot(x - e["x"], (y - e["y"]) * 1.5) > size + e["s"] + .04 for e in self.eyes)):
                    self.eyes.append({"x": x, "y": y, "s": size, "open": 0., "end": t + rng.uniform(3.5, 9),
                                      "tilt": rng.uniform(-.35, .35), "look": np.zeros(2), "slit": rng.random() < .4,
                                      "blink": t + rng.uniform(1, 4), "dim": rng.uniform(.62, 1), "lag": rng.uniform(3, 9)})
                    break
        for e in self.eyes:
            d = eye.mark - (e["x"], e["y"])
            far = float(np.hypot(*d))
            if far < .26 + e["s"] or not on:           # didekati: takut, menutup
                e["end"] = min(e["end"], t)
            shut = t > e["end"] or 0 < t - e["blink"] < .13
            if t > e["blink"] + .13:
                e["blink"] = t + rng.uniform(1.2, 4.5)
            e["open"] = min(1., max(0., e["open"] + (-dt / .16 if shut else dt / .45)))
            e["look"] += (d / (far + .35) - e["look"]) * (1 - math.exp(-dt * e["lag"]))
        self.eyes = [e for e in self.eyes if e["open"] > 0 or t <= e["end"]]

    def draw(self, L, C, eye, t):
        px = eye.px
        for e in self.eyes:
            if e["open"] <= 0:
                continue
            s = e["s"]
            rows = np.flatnonzero(np.abs(eye.y - e["y"]) < s * .95)
            cols = np.flatnonzero(np.abs(eye.x - e["x"]) < s * 1.12)
            if not len(rows) or not len(cols):
                continue
            x, y = (eye.x[cols][None] - e["x"]) / s, (eye.y[rows][:, None] - e["y"]) / s
            y = y - e["tilt"] * x
            q, o = px / s, ease(e["open"])
            arc = np.clip(1 - x * x, 0, 1)
            up, lo = .60 * arc ** .7 * o, -.44 * arc ** .8 * o
            ins = np.minimum(up - y, y - lo) * (np.abs(x) < 1)
            gx, gy = e["look"][0] * .42, e["look"][1] * .20
            rad = np.hypot(x - gx, y - gy)
            hole = np.hypot((x - gx) / (.45 if e["slit"] else 1), y - gy)
            iris = smooth(.42 - rad, -q * .7, q * .7)
            v = (.60 + .30 * (1 - np.abs(x))) * (1 - iris) + (.80 - .45 * smooth(rad, .30, .42)) * iris
            c = .14 * iris + (.52 + .42 * (1 - np.abs(x))) * (1 - iris)
            v = v * (1 - smooth((.24 if e["slit"] else .17) - hole, -q * .7, q * .7))
            glint = smooth(.085 - np.hypot(x - gx + .13, y - gy - .13), -q * .5, q * .5)
            v, c = v + (1 - v) * glint, c + (.95 - c) * glint
            v = v * smooth(ins, 0, max(.10, q * 1.5)) * (.55 + .45 * smooth(up - y, 0, .3))
            lid = np.exp(-((y - up - .10) / max(.05, q)) ** 2) * smooth(1.08 - np.abs(x), 0, .3) * .42 * min(1., o * 3)
            v = np.maximum(v * (ins > 0), lid) * e["dim"]
            at = np.ix_(rows, cols)
            on = v > np.maximum(L[at], .05)
            L[at], C[at] = np.where(on, v, L[at]), np.where(on, np.where(ins > 0, c, .08), C[at])


# ------------------------------------------------------ mugen tsukuyomi ----
class Mugen:
    """Akar tumbuh dari bawah, melingkar, bulan terbentuk, lalu menyinari kursor.

    Semua adalah fungsi jam adegan `sc` (detik), jadi membubarkannya cukup
    memutar jam itu mundur.
    """
    CY, RING, MOON = .13, .455, .355
    GONE, FULL, LIGHT, END = 1.7, 6.0, 7.6, 9.4        # mata hilang, bulan, cahaya, selesai

    def __init__(self, eye, seed=5):
        self.tex, self.px, self.W, self.HT = eye.tex, eye.px, eye.W, eye.HT
        self.X, self.Y, self.S = eye.S["X"], eye.S["Y"], eye.S
        self.rng = np.random.default_rng(seed)
        self.beam = np.array([0., -.5])
        self.dist = np.hypot(self.X, self.Y - self.CY)
        self.disc = np.flatnonzero(self.dist < self.MOON + 2 * self.px)
        self.layers = []
        self.roots()

    def roots(self):
        rng, main, twigs = self.rng, [], []
        for j in range(9):
            way = 1 if j % 2 else -1                    # arah melingkar bergantian
            x0 = -way * (.12 + .11 * j + rng.uniform(0, .08))
            a0 = -math.pi / 2 + way * rng.uniform(-.35, .30)
            off = rng.uniform(-.020, .055)
            join = np.array([math.cos(a0), math.sin(a0)]) * (self.RING + off) + (0, self.CY)
            h = np.linspace(0, 1, 90)[:, None]
            m0, m1 = np.array([-.5 * way * (j % 3), 1.5]), way * np.array([-math.sin(a0), math.cos(a0)]) * 1.1
            rise = ((2 * h ** 3 - 3 * h ** 2 + 1) * np.array([x0, -1.0]) + (h ** 3 - 2 * h ** 2 + h) * m0
                    + (3 * h ** 2 - 2 * h ** 3) * join + (h ** 3 - h ** 2) * m1)
            q = np.linspace(0, 1, 260)
            span, ph, f = rng.uniform(1.25, 2.05) * math.pi, rng.uniform(0, 6.3), rng.uniform(2.2, 3.6)
            a = a0 + way * span * q
            rad = self.RING + off + smooth(q, 0, .1) * .045 * np.sin(q * span * f + ph) + .13 * smooth(q, .86, 1) ** 2
            pts = np.concatenate([rise[:-1], np.stack([np.cos(a) * rad, np.sin(a) * rad + self.CY], -1)])
            way_len = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
            g = way_len / way_len[-1]
            pts[:, 0] += .018 * np.sin(way_len * 11 + ph)
            when = .9 + .10 * j + 4.3 * g ** .85
            width = (.066 - .003 * j) * (1 - g) ** .55 * .8 + .014
            main.append((pts, width, when))
            for _ in range(6):                          # ranting keriting
                i = int(rng.integers(30, len(pts) - 30))
                n = 60
                d = pts[i] - (0, self.CY)
                turn = math.atan2(d[1], d[0]) + rng.uniform(-.9, .9)
                bend = rng.choice([-1, 1]) * rng.uniform(1.5, 5.5) * np.linspace(.2, 1.6, n)
                size = rng.uniform(.16, .42)
                head = turn + np.cumsum(bend) / n
                path = pts[i] + np.cumsum(np.stack([np.cos(head), np.sin(head)], -1), 0) * size / n
                s = np.linspace(0, 1, n)
                twigs.append((path, .017 * (1 - s) + .004, when[i] + .25 + 1.5 * s))
        for item in twigs + main[::-1]:
            self.stamp(*item)

    def stamp(self, pts, width, when):
        """Garis tengah + tebal -> daftar titik layar dengan bayangan kulit kayu."""
        px, T = self.px, self.tex
        width = np.maximum(width, .8 * px)
        s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
        step = max(px * .8, float(width.mean()) * .3)
        at = np.arange(0, s[-1], step)
        x, y, w, tm = (np.interp(at, s, v) for v in (pts[:, 0], pts[:, 1], width, when))
        tx, ty = np.gradient(x), np.gradient(y)
        n = np.hypot(tx, ty) + 1e-9
        tx, ty = tx / n, ty / n
        K = math.ceil(w.max() / px) + 1
        oy, ox = (v.ravel() for v in np.mgrid[-K:K + 1, -K:K + 1])
        col = np.floor(x / px + self.W / 2).astype(int)[:, None] + ox
        row = np.floor(-(y + EYE_Y) / px + self.HT / 2).astype(int)[:, None] + oy
        i, j = np.nonzero((col >= 0) & (row >= 0) & (col < self.W) & (row < self.HT))
        idx = row[i, j] * self.W + col[i, j]
        dx, dy = self.X.ravel()[idx] - x[i], self.Y.ravel()[idx] - y[i]
        u = (-dx * ty[i] + dy * tx[i]) / w[i]                 # melintang, -1..1
        ok = (np.abs(u) <= 1) & (np.abs(dx * tx[i] + dy * ty[i]) < step * 1.6)
        i, idx, u, far = i[ok], idx[ok], u[ok], np.hypot(dx, dy)[ok]
        best = np.full(self.W * self.HT, -1)
        order = np.argsort(-far)
        best[idx[order]] = order                        # yang terdekat menang
        k = best[best >= 0]
        i, idx, u = i[k], idx[k], u[k]
        nz = np.sqrt(np.maximum(1 - u * u, 0))
        grain = T.at(T.streak, u * w[i] * 3.2 + at[i] * .35 + 2, at[i] * 1.1)
        knot = T.at(T.fbm, at[i] * 2.2, u * .2 + x[0] + 2)
        bark = (.50 + .62 * smooth(grain, .25, .70)) * (.75 + .45 * knot)
        rim = .22 + .78 * smooth(1 - np.abs(u), 0, .38)     # celah gelap antar akar
        mx, my = -x[i], self.CY - y[i]
        m = np.hypot(mx, my) + 1e-6
        face = np.clip(u * (-ty[i] * mx + tx[i] * my) / m + .30 * nz, 0, 1)
        lit = face * np.exp(-np.maximum(m - self.RING, 0) * 1.9)
        F = np.float32
        self.layers.append((idx, tm[i].astype(F), np.abs(u).astype(F),
                            ((.16 + .40 * nz) * bark * rim).astype(F), (.95 * lit * bark * rim).astype(F)))

    def draw(self, L, C, sc, t, aim, dt, tomoe):
        """Lukis adegan ke L dan C -> peta kulit kayu 0..1."""
        S, px, B = self.S, self.px, np.zeros_like(L)
        l, c, b = L.ravel(), C.ravel(), B.ravel()
        pale = ease((sc - 4.6) / 1.5)                   # bulan pucat muncul
        red = ease((sc - self.FULL) / 1.4)              # lalu pola merah menyebar
        light = ease((sc - self.LIGHT) / 1.6)
        self.beam += (aim - self.beam) * (1 - math.exp(-dt * 5))

        # ---- kabut merah di sekitar bulan ----
        if pale > 0:
            haze = np.exp(-np.maximum(self.dist - self.MOON, 0) * 3.4)
            haze = haze * (.10 + .24 * self.tex.at(self.tex.fbm, self.X * 1.1 + 2 + t * .03, self.Y * 1.4 + 2))
            haze = haze * pale * (.88 + .12 * math.sin(t * 1.3))
            on = haze > L
            L[on], C[on] = haze[on], .10
            self.moon(l, c, sc, t, pale, red, tomoe)

        # ---- akar ----
        glow = .35 * pale + .65 * red
        for idx, when, u, base, lit in self.layers:
            grown = np.clip((sc - when) / .8, 0, 1) ** .6     # ujung selalu runcing
            m = u < grown
            if not m.any():
                continue
            i, w = idx[m], when[m]
            sap = np.exp(-(((w - t * .7) % 2.4 - 1.2) / .13) ** 2) * (.10 + .22 * glow)
            v = base[m] * (.85 + .15 * glow) + lit[m] * glow + sap * (1 - u[m])
            l[i], c[i], b[i] = v, .10 + .62 * v, 1

        if light > 0:
            self.shine(L, C, B, t, light)
        return B

    def moon(self, l, c, sc, t, pale, red, tomoe):
        """Bulan yang berubah jadi Rinne Sharingan merah; polanya melirik kursor."""
        i, px, R = self.disc, self.px, self.MOON
        x, y, r = self.X.ravel()[i], self.Y.ravel()[i] - self.CY, self.dist.ravel()[i]
        look = np.array([self.beam[0], self.beam[1] - self.CY])
        look = .05 * look / (np.hypot(*look) + .35) * red
        ex, ey = x - look[0], y - look[1]
        e, th = np.hypot(ex, ey) / R, np.arctan2(ey, ex)
        crisp = lambda d: smooth(d, -px / R * .7, px / R * .7)
        T = self.tex
        sea = T.at(T.fbm, x * 1.7 + 2.3, y * 1.7 + 2.1)
        ball = np.sqrt(np.clip(1 - (r / R) ** 2, 0, 1))
        v = (.52 + .46 * ball ** .7) * (.72 + .42 * smooth(sea, .25, .65))
        tone = .98 - .28 * (1 - sea)
        if red > 0:
            w = smooth(red * 1.6 - e, 0, .35)
            line = max(.020, .75 * px / R)
            dark = np.zeros_like(e)
            for ring in (.30, .54, .78):
                dark = np.maximum(dark, .92 * crisp(line - np.abs(e - ring)))
            for k, ring in enumerate((.30, .54, .78)):  # sembilan tomoe
                turn = (tomoe if k % 2 == 0 else -tomoe) + k * .7
                a = (th - turn) % (2 * math.pi / 3) - .32
                head, tail = .082 * red, .20 / ring
                body = head - np.sqrt(np.maximum(e * e + ring * ring - 2 * e * ring * np.cos(a), 0))
                q = np.clip(a / tail, 0, 1)
                out = ring + head * (1 + .5 * q)
                tip = np.minimum(np.minimum(out - e, e - out + 1.25 * head * (1 - q) ** 1.1),
                                 np.minimum(a, tail - a) * ring)
                dark = np.maximum(dark, crisp(np.maximum(body, tip)))
            dark = np.maximum(dark, crisp(.105 - e))
            wave = .10 * np.sin(e * 16 - t * 2.4)       # riak halus ke luar
            v = v + ((.62 + .30 * ball + wave) * (.85 + .2 * sea) * (1 - dark) - v) * w
            tone = tone + (.12 + .08 * ball - tone) * w
        show = smooth(pale * 1.35 - .35 * sea - .6 * (r / R) ** 2 * (1 - pale), 0, .4) * smooth(R - r, -px, px)
        l[i] += (v - l[i]) * show
        c[i] += (tone - c[i]) * show

    def shine(self, L, C, B, t, light):
        """Sorot lembut dari bulan ke kursor: tipis, berdebu, pinggirnya larut."""
        T, ax = self.tex, self.beam - (0, self.CY)
        size = float(np.hypot(*ax)) + 1e-3
        ax = ax / size
        dx, dy = self.X, self.Y - np.float32(self.CY)
        p = (dx * ax[0] + dy * ax[1]) / size            # 0 di bulan, 1 di kursor
        q = -dx * ax[1] + dy * ax[0]
        w = .10 + .09 * np.clip(p, 0, 1)
        dust = T.at(T.fbm, self.X * 1.3 + 2 + t * .05, self.Y * 1.3 + 2 - t * .04)
        ray = np.exp(-(q / w) ** 2) * smooth(p, 0, .15) * (1 - smooth(p, .90, 1.10))
        ray = ray * (.78 + .22 * np.sin(q * 60 + 3 * dust)) * smooth(self.dist, self.MOON * .96, self.MOON * 1.10)
        gx, gy = self.X - np.float32(self.beam[0]), self.Y - np.float32(self.beam[1])
        pool = np.exp(-(gx * gx + (gy * 1.25) ** 2) / .020)
        beam = (.36 * ray * (.60 + .7 * dust) + .24 * pool) * light * (.94 + .06 * math.sin(t * 2.2))
        new = np.minimum(L + beam * (1 + .5 * L), 1)
        on = beam > .012
        mix = np.clip(beam / (new + 1e-3), 0, 1)
        mix = np.minimum(mix * 1.5, 1)
        C[on] = (C + (.90 - C) * mix)[on]
        B[on] *= (1 - .75 * mix)[on]            # kulit kayu ikut memucat kena cahaya
        L[on] = new[on]


# ------------------------------------------------------------- susanoo ----
class Susanoo:
    """Percikan di bawah, kain chakra menyilang menutup mata, api dari tengah,
    lalu mata Susanoo. Seperti Mugen: semuanya fungsi jam `su` (detik)."""
    CLOTH, SPREAD, FIRE, FADE, END = 1.3, 2.3, 4.5, 6.0, 8.0

    def __init__(self, eye, seed=8):
        self.tex, self.S, self.px = eye.tex, eye.S, eye.px
        self.X, self.Y = X, Y = eye.S["X"], eye.S["Y"]
        self.floor = Y - float(eye.y[-1])               # tinggi dari dasar layar
        self.r = np.hypot(X, Y * 1.25)
        self.aura = np.hypot(X / 1.13, (eye.S["ys"] - .02) / .60)
        rng, F = np.random.default_rng(seed), np.float32
        xm, ym = float(eye.x[-1]), max(float(eye.y[0]), -float(eye.y[-1]))
        lean, half = .58, .205
        reach = ym + lean * xm
        n = math.ceil(2 * reach / (half * 1.62)) + 1
        self.bands = []
        for j in range(2 * n):
            way = 1 if j % 2 else -1                    # bergantian dari kiri dan kanan
            y0 = -reach + (j // 2 + (.5 if way > 0 else 0)) * 2 * reach / (n - 1) + rng.uniform(-.03, .03)
            ph = rng.uniform(0, 6.3)
            u = (Y - y0 - way * lean * X - .035 * np.sin(X * 3.1 + ph)) / half
            idx = np.flatnonzero(np.abs(u) < 1)
            if not len(idx):
                continue
            u, x = u.ravel()[idx], X.ravel()[idx]
            along = (x * way + xm) / (2 * xm)           # 0 di sisi masuk, 1 di seberang
            rag = self.tex.at(self.tex.fbm, along * 2 + ph, u * .5 + 2)
            late = along + .16 * np.abs(u) ** 2 + .16 * rag    # ujung kain lancip dan koyak
            hem = np.exp(-((np.abs(u) - .86) / .05) ** 2)
            rim = .12 + .88 * smooth(1 - np.abs(u), .02, .12)    # bayangan di tepi lipatan
            self.bands.append((idx, u.astype(F), (along * 2 * xm).astype(F), late.astype(F),
                               hem.astype(F), rim.astype(F), ph, self.CLOTH + self.SPREAD * (j / (2 * n)) ** .62,
                               (1.0, .60, .88, .74)[j % 4]))
        # setelah semua kain terbentang, cukup lukis bagian yang tidak tertutup kain lain
        top = np.full(X.size, -1)
        for j, b in enumerate(self.bands):
            top[b[0]] = j
        self.seen = []
        for j, b in enumerate(self.bands):
            m = top[b[0]] == j
            self.seen.append(tuple(v[m] if isinstance(v, np.ndarray) else v for v in b))

    def flames(self, t, size=1.):
        """Tekstur lidah api yang naik, 0..1."""
        # dihitung pada setengah kerapatan lalu digandakan: api cukup lembut untuk itu
        T, X, Y = self.tex, self.X[::2, ::2] * size, self.Y[::2, ::2] * size
        sway = .30 * (T.at(T.fbm, X * 1.3 + 3, Y * 1.0 - t * .6) - .5)
        a = T.at(T.fbm, X * 2.5 + sway * 2 + 5, Y * 1.35 - t * 1.5)
        b = T.at(T.swirl, X * .8 + sway + 5, Y * .55 - t * .8)
        a = (.74 * a + .34 * b).astype(np.float32)
        return a.repeat(2, 0).repeat(2, 1)[:self.X.shape[0], :self.X.shape[1]]

    def draw(self, L, C, su, t):
        """Lukis adegan ke L dan C -> peta chakra 0..1 (1 = berwarna biru)."""
        fl, V = self.flames(t), np.zeros_like(L)

        # ---- mata susanoo: aura api yang naik dari sekeliling mata ----
        if su > self.FIRE:
            V[:] = 1
            up = np.clip(self.Y, 0, None) * .55
            heat = smooth(1.62 + up - self.aura, 0, .75) * smooth(self.aura, .90, 1.05)
            a = .78 * smooth(fl * (.55 + .75 * heat), .50, .92) * heat
            on = a > L
            L[on], C[on] = a[on], (.06 + .55 * a)[on]

        # ---- kain ----
        if su < self.FADE and su > self.CLOTH:
            l, c, v = L.ravel(), C.ravel(), V.ravel()
            T = self.tex
            burn = 9.
            if su > self.FIRE:
                hole = (su - self.FIRE) * 1.9 - .05
                burn = (self.r + .55 * (fl - .5) - hole).ravel()     # > 0 = belum terbakar
            for idx, u, along, late, hem, rim, ph, start, dye in self.seen if su > self.FIRE else self.bands:
                front = ease((su - start) / 1.0) * 1.36
                m = late < front
                if su > self.FIRE:
                    m &= burn[idx] > 0
                if not m.any():
                    continue
                if m.all():
                    i, uu, ss, hh, rr = idx, u, along, hem, rim
                else:
                    i, uu, ss, hh, rr = idx[m], u[m], along[m], hem[m], rim[m]
                flow = ss - 1.2 * front + t * .10       # lipatan ikut mengalir bersama kain
                bend = T.at(T.fbm, flow * .55 + ph + 4, uu * .16 + 2)
                fold = np.sin(uu * 4.2 + bend * 6 + math.sin(t * 1.4 + ph) * .5)
                val = ((.50 + .22 * fold + .16 * bend) * rr + .50 * hh) * dye
                l[i], c[i], v[i] = val, .02 + .62 * val, 1

        # ---- api kecil di dasar layar ----
        low = ease(su / 1.5) * (1 - .45 * ease((su - self.FADE) / 1.5))
        if low > 0:
            tall = (.10 + .26 * low) * (.55 + .9 * self.tex.at(self.tex.fbm, self.X * .9 + 3, 0 * self.Y + t * .22))
            heat = np.clip(1 - self.floor / tall, 0, 1) * low
            a = smooth(fl * .75 + heat * .75, .62, 1.05) * (heat > 0)
            on = a > L * (.35 if su < self.FIRE else 1)
            on &= a > .06
            L[on], C[on], V[on] = a[on], (.05 + .85 * a * heat)[on], 1

        # ---- api dari tengah, membakar kain lalu memudar ----
        if self.FIRE - .5 < su < self.END:
            grow, fade = su - self.FIRE, ease((su - self.FADE) / 1.9)
            if grow < 0:                                # bara pertama tembus di tengah kain
                size = .16 * ease(grow / .5 + 1)
            else:
                size = .16 + grow * 1.9
            edge = size - self.r - .55 * (fl - .5)
            heat = smooth(edge, -.10, .22)
            rim = np.exp(-(edge / .10) ** 2)
            a = heat * (.16 + .84 * smooth(fl, .22, .86)) + .40 * rim
            a = np.clip(a, 0, 1) * smooth(fl + .25 * heat - 1.35 * fade, -.05, .22)
            on = a > L * (1 - heat) + L * heat * fade
            on &= a > .05
            hot = np.clip(.10 + .80 * a * (.55 + .45 * np.exp(-self.r * 1.2)) + .3 * rim, 0, 1)
            mix = np.where(on, np.clip(a * 1.6, 0, 1), 0)
            L += (np.maximum(a, L * fade) - L) * mix
            C += (hot - C) * mix
            V[on] = 1
        return V


# ----------------------------------------------------------- autopilot ----
class Pilot:
    """Naskah adegan seperti di video: tiap langkah = (durasi, aksi, nilai)."""

    def __init__(self, rng):
        self.rng, self.steps, self.until = rng, [], 0.
        self.target, self.mode, self.sweep = np.zeros(2), NORMAL, None

    def script(self):
        r, s = self.rng.uniform, self.rng.choice([-1, 1])
        look = lambda x, y=0.: ("look", (x, y))
        acts = [
            [(r(.8, 1.4), *look(0, r(-.02, .05))), (.45, "blink", 0),
             (r(1.0, 1.5), *look(-s * .62, r(-.14, .02))),
             (r(1.0, 1.4), "sweep", (s * .58, r(.0, .16))),
             (r(1.0, 1.4), "pupil", -1.), (.5, "blink", 0), (.3, "pupil", .1)],
            [(1.6, "glow", 1), (1.6, "sweep", (r(-.12, .12), .04)), (1.5, "pupil", .9)],
            [(1.3, "distort", 1), (.7, *look(-s * .46, -.04)), (.5, *look(-s * .12, .04)),
             (r(1.1, 1.6), *look(s * .50, -.02)), (.25, "distort", 0), (.45, "blink", 0),
             (r(1.0, 1.5), "pupil", .6)],
            [(r(.7, 1.1), *look(s * r(.2, .4), r(-.16, .2))), (r(.5, .9), *look(-s * r(.1, .5), r(-.1, .2))),
             (.4, "blink", 0), (.32, "blink", 0), (r(.9, 1.4), *look(0, .02))]]
        return acts[0] + acts[1] + acts[2] + acts[3]

    def run(self, t, eye):
        if t >= self.until:
            if not self.steps:
                self.steps = self.script()
            length, act, value = self.steps.pop(0)
            self.until = t + length
            self.sweep = None
            if act == "look":
                self.target = np.array(value)
            elif act == "sweep":           # tanda + meluncur, mata menguntit
                self.sweep = (t, length * .75, self.target.copy(), np.array(value))
            elif act == "blink":
                eye.blink(t)
            elif act == "pupil":
                eye.dil_to, eye.next_dil = value, t + length + .6
            elif act == "glow":
                eye.glow_t = t
            elif act == "distort":
                self.mode = PREDATOR if value else NORMAL
        if self.sweep:
            t0, d, a, b = self.sweep
            self.target = a + (b - a) * ease((t - t0) / d)
        return self.target


# ---------------------------------------------------------------- mata ----
class Eye:
    GLOW = 5.2                             # lama satu kali menyala

    def __init__(self, cols, rows, seed=None):
        self.rng = np.random.default_rng(seed)
        self.tex = Tex()
        self.pilot = Pilot(self.rng)
        self.palette, self.held = 0, NORMAL
        self.P = self.H = 0.               # kemajuan berubah, 0..1
        self.M = self.R = 0.                # mangekyou, rinne
        self.A, self.tomoe, self.tomoe_v, self.next_whirl = 0., 0., 0., 0.
        self.N, self.mugen, self.sc, self.scene, self.dt = 0., False, 0., None, 0.   # madara
        self.wild, self.swarm = True, Swarm(np.random.default_rng(seed))      # mode awal
        self.startle = self.annoy = self.wary = self.sleep = 0.               # perasaan, 0..1
        self.jolt = self.nap = 0.              # startle dan sleep yang dihaluskan, ini yang digambar
        self.calm_t, self.idle_t, self.edge_t, self.speed = 0., 0., 0., 0.
        self.burst_g, self.next_g = 0., 0.                                    # hentakan glitch
        self.susanoo, self.su, self.suit = False, 0., None
        self.kamui, self.sink = None, np.zeros(2)      # titik kamui (None = lepas), titik sedot
        self.K, self.burst_t, self.burst = 0., -9., 0.
        self.wet = self.strain = self.rinne_t = 0.     # air mata darah
        self.tears, self.drops = [], []
        self.look, self.vel = np.zeros(2), np.zeros(2)
        self.lid_y = 0.                    # kelopak menyusul gerak bola mata
        self.jit, self.next_jit = np.zeros(2), 0.
        self.blink_t, self.blink_len, self.next_blink = -9., .42, 3.
        self.dil, self.dil_v, self.dil_to, self.next_dil = 0., 0., .3, 2.
        self.glow, self.glow_t, self.shock, self.twist = 0., -99., 0., 0.
        self.still, self.spin, self.mark = 0., 0., np.zeros(2)
        n = 260
        self.pp, self.pv = np.zeros((n, 2)), np.zeros((n, 2))
        self.pl, self.pc = np.zeros(n), self.rng.choice(list("..''`:,*"), n)
        self.auto = True
        self.beat_t, self.beat, self.rage, self.waves = -9., 0., 0., []   # detak jantung saat marah
        self.resize(cols, rows)

    # ---- ukuran layar ----
    def resize(self, cols, rows):
        self.cols, self.rows = cols, rows
        self.W, self.HT = cols * SX, rows * SY
        self.scene = self.suit = None      # adegan dibangun ulang saat perlu
        self.f = min(cols / VIEW_W, rows * 2 / VIEW_H)
        px = self.px = float(1 / (self.f * SX))
        x = ((np.arange(self.W) + .5 - self.W / 2) * px).astype(np.float32)
        y = (-(np.arange(self.HT) + .5 - self.HT / 2) * px - EYE_Y).astype(np.float32)
        self.x, self.y = x, y
        X, Y = np.meshgrid(x, y)
        T = self.tex
        S = self.S = {}
        S["rag"] = T.at(T.fbm, X * 1.6, Y * 1.6)
        S["fine"] = T.at(T.fine, X, Y)
        S["streak"] = T.at(T.streak, X + .25 * Y, Y)
        S["dash"] = T.at(T.dash, X, Y)
        S["hair"] = T.at(T.streak, X * .8 + 1, 0 * Y)
        # kelopak sebagai kubah: puncak cahaya di kiri atas
        nx, ny = X / 1.12, (Y - .02) / .66
        nz = np.sqrt(np.clip(1 - nx * nx - ny * ny, 0, 1))
        S["dome"] = np.clip(.34 * nz + .52 * np.clip(-.32 * nx + .50 * ny + .80 * nz, 0, 1) ** 2.2, 0, 1)
        # semua yang hanya bergantung pada posisi dihitung sekali
        arc = np.clip(1 - X * X, 0, 1)
        duct = .60 + .40 * smooth(X, -1.0, -.45)
        S["ys"] = Y - .085 * X
        S["arc"] = arc
        S["up"] = .405 * arc ** .66 * duct
        S["lo"] = -.315 * arc ** .80 * (.80 + .20 * duct)
        S["gap"] = .35 + .65 * arc ** .5
        S["roof"] = .405 * np.clip(1 - (X / 1.10) ** 2, 0, 1) ** .60 + .215
        S["body"] = np.clip(1.10 - (X / 1.10) ** 2, 0, 1) ** .5
        S["bodyl"] = np.clip(1.16 - (X / 1.06) ** 2, 0, 1) ** .6
        S["notch"] = np.exp(-((X + .10 + .04 * S["fine"]) / .035) ** 2)
        S["lash"] = smooth(S["hair"], .52, .66) * smooth(X, -.6, .3)
        S["comb"] = smooth(S["streak"], .56, .70) * smooth(X, -.85, -.3)
        S["ends"] = smooth(1.12 - np.abs(X), 0, .12)
        S["skin"] = .86 + .22 * S["fine"]
        S["z"] = np.sqrt(np.clip(BALL ** 2 - X * X - Y * Y, .01, None))
        S["X"], S["Y"] = X, Y
        # jarak dari siluet mata (1 = tepi kulit), dibengkokkan noise supaya
        # gelombangnya berlekuk alami, bukan lingkaran sempurna
        d = np.hypot(X / 1.13, (S["ys"] - .01) / .60)
        self.outside = np.flatnonzero(d > .93)
        o = self.outside
        bend = (T.at(T.fbm, X * .9 + 2, Y * .9) - .5) * .62 + (S["rag"] - .5) * .20
        self.far = (d + bend * np.clip(d - .55, 0, 1)).ravel()[o].astype(np.float32)
        self.edge = smooth(d, .98, 1.20).ravel()[o].astype(np.float32)
        turn = np.arctan2(Y, X) / (2 * math.pi) * 4
        self.nerves = T.at(T.nerve, turn + .12 * bend, np.log(d + .2) * 1.3).ravel()[o]
        for n in S:
            S[n] = S[n].astype(np.float32)

    def cursor(self, x, y):
        """Posisi kursor -> arah pandang, kira-kira -1..1."""
        return np.array([(x + .5 - self.cols / 2) / self.f,
                         -(y + .5 - self.rows / 2) * 2 / self.f - EYE_Y])

    def hold(self, mode):
        if mode != self.held:
            self.shock = 1. if mode else .4
            if mode >= SHARINGAN:
                self.next_whirl = 0.
            if not mode:                   # serat iris terurai setelah terpilin
                self.twist = 1.
            self.held = mode

    def blink(self, t):
        self.blink_t = t
        again = self.rng.random() < .15
        self.next_blink = t + (.5 if again else self.rng.uniform(2.4, 5.5))

    # ---- gerak ----
    def step(self, dt, t, target, held=NORMAL):
        """target None = autopilot."""
        rng = self.rng
        self.auto = target is None
        self.idle_t = self.idle_t + dt if self.auto and self.wild and not held else 0.
        if self.auto and self.doze(dt, t):
            target = np.array([0., -.12])
        elif self.auto:
            target = self.pilot.run(t, self)
            held = held or self.pilot.mode
        else:
            self.pilot.steps, self.pilot.until, self.pilot.mode = [], 0., NORMAL
            self.pilot.target = np.array(self.look)
            if t > self.next_blink:
                self.blink(t)
            if t > self.glow_t + self.GLOW + 5 and self.still > 1.2:
                self.glow_t = t
        self.feel(dt, t, target, held)
        self.jolt += (self.startle - self.jolt) * (1 - math.exp(-dt * 11))
        self.nap += (self.sleep - self.nap) * (1 - math.exp(-dt * 8))
        self.hold(held)
        self.still = self.still + dt if np.hypot(*(target - self.mark)) < .01 else 0.
        self.mark = np.array(target, float)

        # bola mata: pegas kencang, sedikit kelewatan; ditambah getar halus
        if t > self.next_jit:
            self.jit, self.next_jit = rng.normal(0, .012, 2), t + rng.uniform(.12, .6)
        if held == PREDATOR:
            self.jit = rng.normal(0, .035 + .030 * self.beat, 2) * (1, .7)
        aim = np.array([.66 * math.tanh(target[0] * 1.15), .24 * math.tanh(target[1] * 2.)])
        if held == HYPNO:
            aim = aim * .5 + .05 * np.array([math.cos(t * 1.9), math.sin(t * 1.9)])
        k = 620 if held == PREDATOR else 330
        n = max(1, math.ceil(dt / .008))
        for _ in range(n):
            self.vel += ((aim + self.jit - self.look) * k - self.vel * 1.5 * math.sqrt(k)) * dt / n
            self.look += self.vel * dt / n
        self.lid_y += (float(self.look[1]) - self.lid_y) * (1 - math.exp(-dt * 9))

        self.P = min(1., max(0., self.P + (dt / .50 if held == PREDATOR else -dt / .38)))
        self.H = min(1., max(0., self.H + (dt / .60 if held == HYPNO else -dt / .45)))
        self.A = min(1., max(0., self.A + (dt / .55 if held in (SHARINGAN, MANGEKYO, MADARA) else -dt / .40)))
        self.M = min(1., max(0., self.M + (dt / .75 if held in (MANGEKYO, MADARA) else -dt / .40)))
        self.N = min(1., max(0., self.N + (dt / .75 if held == MADARA else -dt / .40)))
        self.sc = min(Mugen.END, self.sc + dt) if self.mugen else max(0., self.sc - dt * 4)
        self.dt = dt
        if held == MADARA and self.scene is None:
            self.scene = Mugen(self)
        self.su = min(Susanoo.END, self.su + dt) if self.susanoo else max(0., self.su - dt * 4)
        if self.su > 0 and self.suit is None:
            self.suit = Susanoo(self)
        self.R = min(1., max(0., self.R + (dt / .70 if held == RINNE else -dt / .45)))
        # kamui: makin lama ditahan makin luas sedotannya; dilepas = menyembur balik
        if self.kamui is not None:
            if self.K == 0:
                self.sink = np.array(self.kamui, float)
            self.sink += (self.kamui - self.sink) * (1 - math.exp(-dt * 7))
            self.K = min(1., self.K + dt / 3.4)
            self.burst = self.K
        elif self.K > 0:
            if self.K == self.burst:
                self.burst_t, self.shock = t, .5 + .5 * self.burst
                d = self.pp - self.sink
                d /= np.linalg.norm(d, axis=1, keepdims=True) + 1e-3
                self.pv += d * rng.uniform(.6, 2.4, (len(d), 1)) * self.burst
            self.K = max(0., self.K - dt / .38)
        self.weep(dt, t, held == RINNE)
        self.swarm.step(dt, t, self, self.wild and self.sc == 0 and self.su == 0 and t > 1.5, self.P)
        # hentakan glitch: letupan pendek yang datang tak teratur
        self.burst_g *= math.exp(-dt * 9)
        if self.P > .3 and t > self.next_g:
            self.burst_g, self.next_g = 1., t + rng.uniform(.18, .85)
        # tomoe berputar kencang saat bangkit, lalu pelan dengan sentakan sesekali
        if held >= SHARINGAN and t > self.next_whirl and self.su == 0:
            self.tomoe_v, self.next_whirl = 15. if held in (MANGEKYO, MADARA) else 9., t + rng.uniform(4, 7)
        if self.susanoo and self.su < Susanoo.FADE:        # susanoo: dari pelan makin kencang
            want, grip = .45 + 21 * min(1., self.su / Susanoo.FIRE) ** 2.2, 5.
        elif self.susanoo:                                 # mata susanoo: berhenti perlahan
            want, grip = 0., .55 + .22 * (self.su - Susanoo.FADE)
        else:
            want, grip = .45, 2.4
        self.tomoe_v += (want - self.tomoe_v) * (1 - math.exp(-dt * grip))
        self.tomoe = (self.tomoe + self.tomoe_v * dt) % (2 * math.pi)
        self.shock *= math.exp(-dt * 3.5)
        self.twist *= math.exp(-dt * 2.6)
        # detak "dug-dug": makin lama marah, makin cepat
        if self.P > .15:
            self.rage = min(1., self.rage + dt / 5)
            if t > self.beat_t + .98 - .26 * self.rage:
                self.beat_t = t
        else:
            self.rage = 0.
        a = t - self.beat_t
        self.beat = self.P * (math.exp(-a * 9) + (.65 * math.exp(-(a - .20) * 9) if a > .20 else 0))
        self.waves = [w for w in self.waves if t - w[0] < 2.2]
        for delay, power in ((0., 1.), (.20, .62)):
            if self.P > .15 and a - dt < delay <= a:
                self.waves.append((t, power, rng.uniform(.95, 1.2)))
        # pupil: pegas lembek supaya terasa berotot
        if t > self.next_dil:
            self.dil_to, self.next_dil = rng.uniform(-.8, 1), t + rng.uniform(1.4, 3.6)
        want = min(1., self.dil_to + min(.6, float(np.hypot(*self.vel)) * .12))
        for _ in range(n):
            self.dil_v += ((want - self.dil) * 60 - self.dil_v * 10) * dt / n
            self.dil += self.dil_v * dt / n
        self.dil = min(1.15, max(-1.1, self.dil))
        g = (t - self.glow_t) / self.GLOW
        self.glow = ease(g / .45) * ease((1 - g) / .28) if 0 < g < 1 else 0.
        self.glow *= .93 + .07 * math.sin(t * 9)
        self.spin += dt * (1 + 5 * self.H)
        self.ash(dt, t)

    def doze(self, dt, t):
        """Lama ditinggal: mengantuk, tertidur sebentar, lalu tersentak bangun."""
        a = self.idle_t % 75 - 34
        if not 0 < a < 24:
            if self.sleep > .5 and self.idle_t > 1:
                self.startle, self.sleep = .8, 0.
            return False
        nod = .10 * math.sin(t * 2.1) + .16 * max(0., math.sin(t * .9)) ** 3      # terangguk-angguk
        self.sleep = min(1., ease(a / 9) * .92 + (nod if a < 9 else .05 + .02 * math.sin(t * 1.3)))
        self.sleep = max(0., self.sleep)
        return True

    def feel(self, dt, t, target, held):
        """Kaget, risih, dan curiga terhadap gerak kursor."""
        move = target - self.mark
        self.startle *= math.exp(-dt * 1.5)
        self.speed += (float(np.hypot(*move)) / max(dt, 1e-3) - self.speed) * (1 - math.exp(-dt * 25))
        if self.auto or held or not self.wild:
            self.annoy, self.wary = max(0., self.annoy - dt * 2), max(0., self.wary - dt * 2)
            return
        if self.sleep > 0:                      # dibangunkan mouse
            self.startle, self.sleep = max(self.startle, self.sleep), 0.
        near, was = float(np.hypot(*target)), float(np.hypot(*self.mark))
        if self.speed > 9 and near < .6 and near < was - .05 and t > self.calm_t:
            self.startle, self.calm_t = 1., t + 8
            self.dil_to, self.next_dil = -1.1, t + 1.1
        on_pupil = np.hypot(*(target - self.look * .95)) < .17 and self.still > .7
        self.annoy = min(1., self.annoy + dt / 2.2) if on_pupil else max(0., self.annoy - dt / .7)
        if self.annoy >= 1:                     # tak tahan lagi: kedip paksa
            self.blink(t)
            self.annoy = .45
        rim = max(abs(target[0]) / float(self.x[-1]), abs(target[1]) / float(self.y[0])) > .74
        self.edge_t = self.edge_t + dt if rim and self.speed > .15 else max(0., self.edge_t - dt * .6)
        self.wary = min(1., self.wary + dt / .8) if self.edge_t > .5 and rim else max(0., self.wary - dt / .9)

    def weep(self, dt, t, on):
        """Air mata darah: merembes, mengalir tersendat, lalu menetes."""
        rng = self.rng
        self.rinne_t = self.rinne_t + dt if on else 0.
        on = self.rinne_t > 1.1
        self.wet = min(1., self.wet + dt / 1.4) if on else max(0., self.wet - dt / 2.6)
        self.strain = min(1., self.strain + dt / 6) if on else max(0., self.strain - dt / 1.2)
        if self.wet == 0:
            self.tears = []
        elif on and not self.tears:
            for i, x in enumerate((-.50, .10, .46, -.16, .30, -.72)):
                self.tears.append({"x": x + rng.uniform(-.05, .05), "wait": .3 + i * .75 + rng.uniform(0, .4),
                                   "len": 0., "max": rng.uniform(.25, .36) * (1 - .4 * abs(x)),
                                   "w": rng.uniform(.013, .021), "ph": rng.uniform(0, 6.3), "drip": 0.})
        for q in self.tears if on else ():
            q["wait"] -= dt
            if q["wait"] > 0:
                continue
            slip = max(0., math.sin(t * 2.3 + q["ph"]) + .35)
            q["len"] = min(q["max"], q["len"] + dt * (.02 + .16 * slip))
            if q["len"] == q["max"] and t > q["drip"] and "tip" in q:
                self.drops.append([*q["tip"], 0., q["w"]])
                q["drip"] = t + rng.uniform(.7, 1.9)
        for d in self.drops:
            d[2] += 1.7 * dt
            d[1] -= d[2] * dt
        self.drops = [d for d in self.drops if d[1] > -1.2]

    def closed(self, t):
        k = (t - self.blink_t) / self.blink_len
        c = 0.
        if 0 < k < 1:                      # menutup cepat, membuka pelan
            c = ease(k / .30) if k < .30 else 1. if k < .42 else 1 - ease((k - .42) / .58)
        return max(c, 1 - ease((t - .5) / 1.1), ease(self.sc / .6), self.nap)

    def ash(self, dt, t):
        rng, n = self.rng, 0
        self.pl -= dt * .42
        rate = 150 * self.P + 60 * self.H + 22 * self.A + 40 * self.M + 40 * self.R + 170 * self.K + 90 * (self.su > 0) + 1.2
        free = np.flatnonzero(self.pl <= 0)[:rng.poisson(rate * dt)]
        n = len(free)
        if n:
            a, r = rng.uniform(0, 2 * math.pi, n), rng.uniform(.82, 1.18, n)
            d = np.stack([np.cos(a), np.sin(a) * .58], -1)
            self.pp[free] = d * r[:, None]
            self.pv[free] = d * rng.uniform(.05, .42, n)[:, None]
            self.pl[free] = rng.uniform(.4, 1, n)
            if self.su > 0:                    # percikan chakra naik dari dasar layar
                wide = float(self.x[-1])
                self.pp[free] = np.stack([rng.uniform(-wide, wide, n), np.full(n, float(self.y[-1]))], -1)
                self.pv[free] = np.stack([rng.normal(0, .10, n), rng.uniform(.25, .95, n)], -1)
        x, y = self.pp.T
        self.pv += np.stack([np.sin(y * 7 + t * 2.1), np.cos(x * 6 - t * 1.7) + .25], -1) * dt * .22
        if self.H > 0:
            self.pv += np.stack([-y, x], -1) * dt * 1.8 * self.H
        if self.kamui is not None:              # abu terseret berputar ke titik sedot
            d = self.sink - self.pp
            far = np.hypot(*d.T)[:, None] + .05
            self.pv += (d / far * 3.2 + np.stack([d[:, 1], -d[:, 0]], -1) / far * 2.2) * dt * self.K / (far + .25)
            self.pl[far[:, 0] < .10] = 0
        self.pv *= math.exp(-dt * .8)
        self.pp += self.pv * dt

    # ---- keadaan bersama untuk satu frame ----
    def frame(self, t):
        F = {"t": t, "k": self.closed(t), "P": ease(self.P), "H": ease(self.H), "A": ease(self.A),
             "M": ease(self.M), "N": ease(self.N), "V": float(self.su > Susanoo.FIRE), "R": ease(self.R)}
        g = np.array([self.look[0], self.look[1], 1.])
        g /= np.linalg.norm(g)
        right = np.array([g[2], 0, -g[0]])
        right /= np.linalg.norm(right)
        F["g"], F["right"] = g.astype(np.float32), right.astype(np.float32)
        F["up"] = np.cross(g, right).astype(np.float32)
        # geser tiap baris: gelombang + irisan glitch
        rng, HT = self.rng, self.HT
        power = min(1., self.P * .6 + self.shock * max(self.P, self.H, .5 * self.A, .5 * self.R) + .4 * self.twist * self.shock)
        dx = np.zeros(HT, np.float32)
        if power > .03:
            yy = np.arange(HT) / HT
            dx += (.006 * power * np.sin(yy * 46 + t * 13) * (rng.random() < .7))
            hit = self.P * (1 + 1.8 * self.burst_g)
            for _ in range(rng.poisson(2.6 * power + 3.5 * hit)):
                a, h = int(rng.integers(0, HT)), int(rng.integers(2, max(3, HT // 14)))
                dx[a:a + h] += rng.normal(0, .05 * power + .055 * hit)
        if self.H > 0:
            dx += (.012 * F["H"] * np.sin(np.arange(HT) / HT * 20 - t * 5)).astype(np.float32)
        F["dx"], F["power"] = dx, power
        return F

    # ---- peta terang L dan warna C ----
    def maps(self, F):
        S, k, P, H = self.S, F["k"], F["P"], F["H"]
        X, Y, ys = S["X"], S["Y"], S["ys"]
        glow = float(self.glow)

        # ---- bentuk bukaan: sudut dalam (kiri) runcing dan lebih rendah ----
        wide = .24 * P + .05 * self.shock - .10 * H + .05 * self.beat + .20 * max(F["A"], F["R"])
        wide += .22 * self.jolt - .50 * ease(self.annoy) - .42 * ease(self.wary)
        wide -= self.strain * (.10 + .08 * math.sin(F["t"] * 2.1))      # menahan sakit
        up = S["up"] * (1 + wide + .42 * self.lid_y)
        lo = S["lo"] * (1 + .35 * wide - .30 * self.lid_y)
        meet = lo * .74
        top, bot = up + (meet - up) * k, lo + (meet - lo) * k * .8
        if F["V"]:
            top = top - (.20 * smooth(-X, -.35, .85) * S["arc"] * (1 - k))      # alis menukik garang
        hu, hd = ys - top, bot - ys
        F["bot"], F["hd"] = bot[0], hd
        inside = (hu < 0) & (hd < 0)

        # ---- kulit kelopak atas: kubah yang tepinya compang-camping ----
        rag, streak = S["rag"], S["streak"]
        gap = (.085 * (1 - k) + .012) * S["gap"] * (1 + .25 * P)
        inner = smooth(hu - gap, 0, .018)
        outer = smooth(S["roof"] + .085 * self.lid_y + .02 * k + .07 * P - ys, 0, .15)
        ragged = outer * (1.12 + .3 * glow) + (.55 * (rag - .5) + .60 * (streak - .5)) * (1 - outer) * 1.3
        lum = .50 + .52 * S["dome"] * (.45 + .55 * k) + .22 * glow - .12 * P * (1 - k)
        lid = lum * inner * smooth(ragged, .22, .42) * (outer > .01) * S["body"]
        # helai bulu mata menggaris kulit kelopak yang terbuka
        lid = lid * (1 - .85 * (1 - k) * (1 - .6 * glow) * S["comb"] * (.35 + .65 * (1 - outer)))
        lid = lid * S["skin"]
        lid = lid * smooth(lid + .30 * (S["fine"] - .5), .20, .30)      # tepi luruh jadi serpihan

        # ---- kulit bawah: pita, lekuk kantung mata, lalu serpihan ----
        depth = .15 + .13 * glow + .04 * k + .03 * P
        fall = 1 - smooth(hd, .05, depth + .16)
        notch = S["notch"] * smooth(hd, .14, .24)
        bag = np.exp(-((hd - .215 - .05 * X * X) / .028) ** 2) * (1 - .85 * glow)
        rg = fall * S["bodyl"] + (.85 * (rag - .5) + .40 * (S["dash"] - .5)) * (1 - .45 * glow) * smooth(hd, .04, .2)
        rg = rg - .45 * bag - .5 * notch
        low = (.62 + .30 * glow) * smooth(hd, .016, .040) * smooth(rg, .16, .40) * (fall > .01)
        low = low * S["skin"] * S["ends"]
        low = low * (1 - .9 * np.exp(-((hd - .03) / .022) ** 2) * S["lash"])

        L = np.where(hu >= 0, lid, np.where(hd >= 0, low, 0))
        L = np.where((hu >= 0) & (hd >= 0), np.maximum(lid, low), L)
        L = L * (1 - .42 * max(F["A"], F["R"]))            # kulit meredup supaya iris menyala
        if F["V"]:
            fl = self.suit.flames(F["t"], 1.3)
            L = L * 1.35 * (.35 + 1.05 * smooth(fl, .22, .78))
        C = .13 + 1.15 * np.clip(L - .70, 0, 1) * (.35 + .65 * k)

        # ---- pusaran di latar saat hipnotis ----
        if H > 0:
            r = np.hypot(X, Y * 1.25)
            sp = np.sin(3 * np.arctan2(Y, X) + 9 * np.log(r + .2) - self.spin * 1.6)
            halo = .34 * H * smooth(sp, .55, .95) * smooth(r, .75, 1.1) * smooth(F["H"] * 2.4 - r, 0, .4)
            L = np.where(L < .10, np.maximum(L, halo * (.6 + .6 * S["fine"])), L)

        # ---- riak cincin di latar saat rinne ----
        if F["R"] > 0:
            r = np.hypot(X, Y * 1.25)
            wave = smooth(np.sin(r * 19 - F["t"] * 3.2), .72, .98) * smooth(r, .80, 1.15)
            halo = .30 * wave * smooth(F["R"] * 2.4 - r, 0, .4) * (.4 + .9 * rag)
            L = np.where(L < .10, np.maximum(L, halo), L)

        if self.annoy > .15:                    # berair
            wet = ease(self.annoy) * np.exp(-((hd - .012) / .016) ** 2) * smooth(.85 - np.abs(X), 0, .3)
            wet = wet * (.6 + .4 * np.sin(X * 23 + F["t"] * 3))
            L, C = np.maximum(L, wet), C + (.95 - C) * wet

        i = np.nonzero(inside)
        if len(i[0]):
            L[i], C[i] = self.ball(F, X[i], Y[i], S["z"][i], hu[i], hd[i], S["fine"][i], S["dash"][i])
        return L, C

    # ---- bola mata ----
    def ball(self, F, x, y, z, hu, hd, fine, dash):
        T, t, P, H, glow = self.tex, F["t"], F["P"], F["H"], float(self.glow)
        g, px = F["g"], self.px
        d = lambda w: (x * float(w[0]) + y * float(w[1]) + z * float(w[2])) / BALL
        u, v = d(F["right"]), d(F["up"])
        g = [float(w) for w in g]
        r, th = np.hypot(u, v), np.arctan2(v, u)

        # ---- putih mata: krem di dekat iris, merah berurat ke sudut ----
        bu, bv = u + 1.4, v + .6
        swirl = T.at(T.swirl, bu * 1.05 + .010 * math.sin(t * .8), bv * 1.05)
        cloud = T.at(T.fbm, bu * 1.2, bv * 2.0)
        ri = .408 + .030 * P + .05 * H + .008 * glow
        side = smooth(np.abs(x + .03) + .50 * (cloud - .5), .50, .95)
        far = smooth(r, ri + .02, ri + .20)
        c = 1.02 - .72 * side - (.66 - .12 * P) * swirl * (.25 + .75 * far) - .10 * glow
        c = np.clip(c, .11, 1) * (1 - .12 * P)
        l = .56 + .44 * c + .06 * (dash - .5)
        # darah menggenang saat terdistorsi
        if P > 0:
            pool = T.at(T.fbm, bu * .95 + .37, bv * 1.2 + .2) + .10 * (fine - .5)
            blood = smooth(pool + .62 * P - 1.17, 0, .035) * far
            rim = np.exp(-((pool + .62 * P - 1.17) / .022) ** 2) * far
            l += ((.40 + .16 * fine) - l) * blood
            c += (.05 - c) * blood
            l *= 1 - .75 * rim * (P > .4)
        l *= 1 - .85 * np.exp(-((r - ri) / .022) ** 2) * (1 - .6 * P)      # bayangan tepi iris

        # ---- iris ----
        rp0 = (.160 + .072 * self.dil) * (1 + .03 * math.sin(t * 6.3))
        slit = .030 + .010 * math.sin(t * 3.1) + .05 * self.shock + .012 * self.beat
        s = ease(P * 1.25)
        pw = rp0 + (max(slit, 1.2 * px) - rp0) * s
        ph = rp0 + (.185 + .02 * math.sin(t * 2.3) - rp0) * s
        pw, ph = (w + (.05 + .018 * math.sin(t * 5) - w) * H for w in (pw, ph))
        q = 2 - .7 * s
        rp = ((np.abs(np.cos(th)) / pw) ** q + (np.abs(np.sin(th)) / ph) ** q) ** (-1 / q)
        e = np.clip((r - rp) / (ri - rp), 0, 1)
        # serat terpilin saat berubah, terurai lagi saat pulih
        tw = th + (2.6 * self.twist + 1.5 * P) * e
        ia = ((tw / (2 * math.pi) + 1) * T.TH).astype(np.int32) % T.TH
        ib = (e * (T.RD - 1)).astype(np.int32)
        fill = min(1., .85 * glow + 1.4 * P + .55 * self.twist)
        crypt = T.crypt[ib, ia]
        # nyala mengisi celah dari pupil ke tepi
        crypt = crypt * (1 - fill * smooth(1.5 * fill + .25 - e, 0, .5))
        il = T.fiber[ib, ia] * (.86 + .14 * (1 - e)) * (1 - crypt) * (1 - .70 * T.ring[ib, ia] * (1 - fill))
        il = il + (.94 - il) * min(1., .75 * min(1., P * 1.3) + .60 * glow)
        il = il * (1 + .16 * glow * math.sin(t * 7))
        ic = .16 + .10 * (T.fiber[ib, ia] - .8) + .05 * glow
        if H > 0:
            sp = np.sin(3 * th + 30 * np.sqrt(r + .015) - self.spin * 1.9)
            sp = smooth(sp, -.18, .22)
            il = il + (sp * (.72 + .3 * T.fiber[ib, ia]) - il) * H
            ic = ic + (.18 + .55 * (1 - e) - ic) * H
        m = smooth(ri + .010 * (T.fiber[ib, ia] - .8) * 4 * (1 - P) - r, -px * .7, px * .7)
        l, c = l + (il - l) * m, c + (ic - c) * m

        A = F["A"]
        if A > 0:
            sl, sc = self.sharingan(r, th, ri, A, F["M"], F["N"], T.fiber[ib, ia], glow)
            l, c = l + (sl - l) * m * A, c + (sc - c) * m * A
            rp = rp + (.082 - rp) * A
            rp = rp + (-.03 - rp) * F["M"]                  # pusat mangekyou merah
        R = F["R"]
        if R > 0:                                           # menyapu dari pupil ke seluruh mata
            w = smooth(R * 1.9 - r, 0, .3)
            sl, sc = self.rinne(r, th, R, fine)
            l, c = l + (sl - l) * w, c + (sc - c) * w
            rp = rp + (.062 - rp) * R
        if F["V"]:                                          # iris menyala, putih mata gelap
            pulse = .05 * math.sin(t * 3.1)
            l = l * (.30 + .70 * m) + (.16 * np.exp(-np.maximum(r - ri, 0) / .10)) * (1 - m)
            l = np.minimum(l * (1 + .25 * m), 1)
            c = c + ((.22 + .1 * dash) - c) * (1 - m) + m * (.62 + .22 * (1 - r / ri) + pulse)
        A = max(A, R)

        # ---- pupil dan bara di dalamnya ----
        core = smooth(glow * 1.15 - .12, 0, 1) * (1 - H) * (1 - P) * (1 - A)
        ember = core * smooth(.072 * (.6 + .5 * glow) - r + .035 * (fine - .5), -.01, .03)
        hole = smooth(rp - r, -px * .7, px * .7)
        l, c = l + (ember * (.55 + .5 * fine) - l) * hole, c + (.06 - c) * hole
        # kilau kecil merah di seberang jendela
        gl = np.hypot(x - g[0] * .92 - .125, y - g[1] * .92 - .085)
        gm = smooth(.020 - gl, -px * .5, px * .5) * (1 - P) * (1 - A)
        l, c = l + (.85 - l) * gm, c + (.14 - c) * gm

        # ---- bayangan kelopak ----
        l = l * (.10 + .90 * smooth(-hu, .0, .085))
        l = l * smooth(-hd, -.002, .016)

        # ---- pantulan jendela ----
        wx = x - g[0] * .62 + .185 - .06 * A
        wy = y - g[1] * .62 - .150 + .02 * A - .06 * wx
        w, h = .092 * (1 - .6 * A), .070 * (1 - .6 * A)      # mengecil supaya tomoe terlihat
        ins = np.minimum(w - np.abs(wx + .10 * wy), h - np.abs(wy))
        bar = np.minimum(np.abs(wx + .012), np.abs(wy + .004)) - max(.004, .45 * px)
        pane = smooth(ins, -px * .5, px * .5)
        cross = 1 - smooth(bar, 0, px)
        wl, wc = 1 - .35 * cross, .96 - .52 * cross - .22 * glow - .18 * P
        pane = pane * smooth(-hu, .0, .02) * (.97 - .15 * P)
        return l + (wl - l) * pane, c + (wc - c) * pane

    # ---- pola sharingan: ubah bentuknya di sini ----
    def comma(self, r, th, n, turn, orbit, head, tail):
        """n tomoe di jarak orbit -> jarak ke tepinya, positif di dalam."""
        a = (th - turn) % (2 * math.pi / n) - .32          # sudut dilipat: hitung satu saja
        body = head - np.sqrt(np.maximum(r * r + orbit ** 2 - 2 * r * orbit * np.cos(a), 0))
        k = np.clip(a / tail, 0, 1)
        outer = orbit + head * (1 + .53 * k)               # ekor meruncing ke luar
        inner = outer - 1.25 * head * (1 - k) ** 1.1
        tip = np.minimum(np.minimum(outer - r, r - inner), np.minimum(a, tail - a) * orbit)
        return np.maximum(body, tip)

    def crisp(self, d):
        return smooth(d, -self.px * .7, self.px * .7)

    def sharingan(self, r, th, ri, A, M, N, fiber, glow):
        """Iris merah dengan tiga tomoe, melebur jadi bilah Mangekyou -> terang, warna."""
        px, e = self.px, np.clip(r / ri, 0, 1)
        l = .60 + .26 * smooth(e, .15, .75) + .30 * (fiber - .8) + .10 * glow
        l = l * (1 - .8 * smooth(e, .86, .97))
        c = .10 + .07 * smooth(e, .2, .7) + .10 * (fiber - .8)
        orbit = .070 + .180 * A                            # tomoe keluar dari pupil
        dark = np.maximum(self.crisp(max(.006, .7 * px) - np.abs(r - orbit)) * .72,
                          self.crisp(self.comma(r, th, 3, self.tomoe, orbit, .066 * A, 1.05)))
        if M > 0:
            B, B2 = self.tex.blade, self.tex.blade2
            turn = th - self.tomoe + 1.5 * (1 - M + 2 * N * (1 - N)) * e     # bilah terpilin lalu lurus
            at = ((e * (len(B) - 1)).astype(np.int32),
                  (turn * (B.shape[1] / (2 * math.pi))).astype(np.int32) % B.shape[1])
            blade = B[at]
            if self.tomoe_v > 7 and N >= 1:                # terlalu cepat untuk mata: kabur berputar
                smear = min(.45, self.tomoe_v * .016)
                col = lambda k: ((turn + smear * k) * (B.shape[1] / (2 * math.pi))).astype(np.int32) % B.shape[1]
                blur = (B2[at[0], at[1]] + B2[at[0], col(.33)] + B2[at[0], col(.66)] + B2[at[0], col(1)]) / 4
                B2 = None
                blade = blur
            if N > 0 and B2 is not None:                   # kakashi -> madara, dari pupil ke luar
                blade = blade + (B2[at] - blade) * smooth(N * 1.5 - e, 0, .4)
            dark = dark + (blade - dark) * smooth(M * 1.5 - e, 0, .4)
        return l * (1 - dark), c

    def rinne(self, r, th, R, fine):
        """Seluruh mata ungu pucat, cincin sepusat, enam tomoe -> terang, warna."""
        px, disc, gap = self.px, .215, .150
        inside = self.crisp(disc - r)
        l = .80 + .10 * (fine - .5) - .16 * inside
        c = .52 + .14 * (fine - .5) - .30 * inside
        near = np.abs((r - disc + gap / 2) % gap - gap / 2)            # cincin tiap gap
        dark = self.crisp(max(.007, .75 * px) - near) * (r > disc - gap / 2) * .92
        for turn, orbit in ((self.tomoe, disc), (math.pi / 3 - self.tomoe, disc + gap)):
            dark = np.maximum(dark, self.crisp(self.comma(r, th, 3, turn, orbit, .046 * R, .26 / orbit * .5)))
        return l * (1 - dark), c

    # ---- gabungan ----
    def render(self, t):
        F = self.frame(t)
        if self.sc < Mugen.GONE:
            L, C = self.maps(F)
            if self.sc > .5:                               # kelopak yang tertutup luruh jadi abu
                L *= smooth(self.S["rag"] * .6 + self.S["fine"] * .4 + 1.15 - (self.sc - .5) * 1.9, 0, .15)
        else:
            L, C = np.zeros((self.HT, self.W), np.float32), np.zeros((self.HT, self.W), np.float32)
        wood = None
        if self.sc > 0 and self.scene is None:             # ukuran layar berubah di tengah adegan
            self.scene = Mugen(self)
        if self.sc > .8:
            wood = self.scene.draw(L, C, self.sc, t, self.mark, self.dt, self.tomoe)
        chakra = None
        if self.su > 0:
            if self.suit is None:
                self.suit = Susanoo(self)
            chakra = self.suit.draw(L, C, self.su, t)
        shift = np.round(F["dx"] / self.px).astype(int)
        for y in np.flatnonzero(shift):
            L[y], C[y] = np.roll(L[y], -shift[y]), np.roll(C[y], -shift[y])
        if self.swarm.eyes:
            self.swarm.draw(L, C, self, t)
        B = self.bleed(L, C, F) if (self.wet > 0 or self.drops) and self.sc < Mugen.GONE else None
        maps = [L, C] if B is None else [L, C, B]
        if self.P > 0 or self.strain > .05 or 0 < self.su < Susanoo.FADE:
            self.tremble(maps, t)
        if self.P > 0:
            self.pulse(L, C, t)
        if self.K > 0 or t - self.burst_t < 1.3:
            self.vortex(maps, t)
        if self.P > 0:
            self.corrupt(L, C)
        self.blocks(L, C, F["power"])
        ch, lc, cc = glyphs(L, C)
        if B is not None:
            B = B.reshape(self.rows, SY, self.cols, SX).max((1, 3))
        small = lambda A: None if A is None else A.reshape(self.rows, SY, self.cols, SX).mean((1, 3))
        fg = self.paint(lc, cc, B, small(wood), small(chakra))
        self.overlay(ch, fg, t, F)
        return ch, fg, lc > .55

    def bleed(self, L, C, F):
        """Lukis darah ke peta L dan C -> peta darah 0..1."""
        px, t, B = self.px, F["t"], np.zeros_like(L)
        x, y, hd, fine = self.x, self.y, F["hd"], self.S["fine"]

        def dab(rows, cols, u, m):
            """u = posisi melintang -1..1 (kilau di kiri), m = seberapa tertutup."""
            at = np.ix_(rows, cols)
            shine = np.exp(-((u + .35) / .30) ** 2)
            L[at] += (.66 + .34 * shine - L[at]) * m
            C[at] += (.07 + .36 * shine - C[at]) * m
            B[at] = np.maximum(B[at], m)

        # genangan di sepanjang kelopak bawah
        pool = .030 * self.wet * (.45 + .9 * fine) * smooth(.80 - np.abs(x + .05), 0, .3)
        m = smooth(pool - np.abs(hd - .006), -px * .5, px * .5) * (pool > .002)
        L += (.70 - L) * m
        C += (.08 - C) * m
        B[:] = m
        # aliran: jalurnya berkelok, ujungnya menggembung
        for q in self.tears:
            if q["len"] <= 0:
                continue
            col = int(np.clip(np.searchsorted(x, q["x"]), 0, len(x) - 1))
            y0 = float(F["bot"][col]) + .085 * q["x"]
            path = lambda d: q["x"] * (1 + .10 * d) + .16 * d * np.sin(d * 17 + q["ph"]) + .02 * np.sin(d * 41) * d
            tip = y0 - q["len"]
            q["tip"] = (float(path(q["len"])), tip)
            rows = np.flatnonzero((y < y0 + .01) & (y > tip - .05))
            cols = np.flatnonzero(np.abs(x - q["x"]) < .16)
            if not len(rows) or not len(cols):
                continue
            d = np.clip(y0 - y[rows], 0, None)[:, None]
            w = q["w"] * (.75 + .25 * np.sin(d * 33 + q["ph"]) + .5 * np.exp(-d / .03))
            w = np.maximum(w * min(1., self.wet * 1.6), .9 * px * self.wet)
            dx = x[cols][None] - path(d)
            body = np.where(d <= q["len"], w - np.abs(dx), -1)
            bulb = q["w"] * 1.45 * self.wet - np.hypot(dx, (y[rows][:, None] - tip) * .75)
            dab(rows, cols, dx / w, smooth(np.maximum(body, bulb), -px * .5, px * .5) * min(1., self.wet * 2))
        # tetesan jatuh, memanjang saat makin cepat
        for dx0, dy0, v, w in self.drops:
            w, tall = max(w, 1.1 * px), max(w, 1.6 * px) * (1.3 + 1.6 * v)
            rows = np.flatnonzero(np.abs(y - dy0) < tall + px)
            cols = np.flatnonzero(np.abs(x - dx0) < w + px)
            if len(rows) and len(cols):
                u, h = (x[cols][None] - dx0) / w, (y[rows][:, None] - dy0) / tall
                lean = 1 + .6 * np.clip(h, 0, 1)               # runcing di atas
                dab(rows, cols, u, smooth(1 - np.hypot(u * lean, h), 0, .4))
        return B

    def vortex(self, maps, t):
        """Kamui: seisi layar mengalir berpilin ke satu titik, lalu menyembur balik."""
        px, K = self.px, self.K
        dx, dy = self.S["X"] - np.float32(self.sink[0]), self.S["Y"] - np.float32(self.sink[1])
        r2 = dx * dx + dy * dy + 1e-5
        r = np.sqrt(r2)
        eaten = 2.70 * K ** 2.3 * (1 + .03 * math.sin(t * 9))    # jari-jari yang sudah tertelan
        reach = 1.15 * eaten + .30
        src = np.sqrt(r2 + eaten ** 2 * np.exp(-r2 / reach ** 2))
        turn = 1.25 * np.log(src / r) + 3.4 * ease(K * 1.3) * np.exp(-r / .55)
        age = t - self.burst_t
        ring = 0.
        if age < 1.3:                                  # gelombang kejut
            ring = self.burst * math.exp(-age * 2.2) * np.exp(-((r - 2.4 * age) / (.05 + .10 * age)) ** 2)
            src = np.maximum(src - .16 * ring, 0)
        zoom = src / r
        c, s = np.cos(turn) * zoom, np.sin(turn) * zoom
        col = np.floor((self.sink[0] + dx * c - dy * s) / px + self.W / 2).astype(np.int32)
        row = np.floor(-(self.sink[1] + dx * s + dy * c + EYE_Y) / px + self.HT / 2).astype(np.int32)
        ok = (col >= 0) & (row >= 0) & (col < self.W) & (row < self.HT)
        at = np.where(ok, row * self.W + col, 0)
        for A in maps:
            A[:] = A.ravel()[at] * ok
        L, C = maps[0], maps[1]
        if K > 0:                                      # lengan pusaran, bibir terang, inti hitam
            arm = np.sin(3 * np.arctan2(dy, dx) + 7 * np.log(r) + t * 9)
            arm = .62 * min(1., K * 2.5) * smooth(arm, .25, .95) * np.exp(-r / (.16 + .34 * K))
            arm *= .55 + .75 * self.S["fine"]
            on = arm > L
            L[on], C[on] = arm[on], .10
            hole = (.030 + .055 * K) * (1 + .10 * math.sin(t * 13))
            lip = np.exp(-((r - hole * 1.25) / (hole * .30 + px * .6)) ** 2) * min(1., K * 5)
            L += (.95 - L) * lip
            C += (.42 - C) * lip
            L *= 1 - smooth(hole - r, -px * .7, px * .7) * min(1., K * 5)
        if age < 1.3:
            on = ring * .8 > L
            L[on], C[on] = (ring * .8)[on], .30

    def tremble(self, maps, t):
        """Seluruh mata gemetar menahan marah; menghentak di tiap detak."""
        a = max(.0085 / self.px, .75) * max(self.P, .55 * self.strain, .40 * ease(self.su / 4.5) * (self.su < Susanoo.FADE)) * (1 + 1.5 * self.beat + .5 * self.rage)
        a *= .75 + .25 * math.sin(t * 2.7)                 # datang bergelombang
        dx = round(a * (math.sin(t * 74) + .7 * math.sin(t * 117 + 1)))
        dy = round(a * .7 * (math.sin(t * 89 + 2) + .6 * math.sin(t * 131)))
        if dx or dy:
            for A in maps:
                A[:] = np.roll(A, (dy, dx), (0, 1))

    def pulse(self, L, C, t):
        """Gelombang denyut dari balik mata, menyalakan saraf yang dilewatinya."""
        d, nerve = self.far, self.nerves
        front, trail = np.zeros_like(d), np.zeros_like(d)
        for born, power, speed in self.waves:
            age = t - born
            x = d - (.72 + speed * age)
            fade = power * math.exp(-age * 1.15) * self.P
            front += fade * np.exp(-(x / (.050 + .05 * age)) ** 2)
            trail += fade * np.exp(np.minimum(x, 0) * 3.2) * (x < .04)
        glow = front * (.26 + .62 * nerve) + trail * nerve * .55 + .15 * self.P * nerve * np.exp(-(d - 1) * 1.6)
        glow = np.clip(glow, 0, .80) * self.edge
        o, l, c = self.outside, L.ravel(), C.ravel()       # ravel = tampilan, bukan salinan
        on = glow > l[o]
        o, glow, front = o[on], glow[on], front[on]
        l[o], c[o] = glow, np.clip(.055 * front + .06 * front * nerve[on], 0, .12)

    def corrupt(self, L, C):
        """Sinyal rusak: bayangan ganda, gambar melompat, dan pita yang teriris."""
        rng, b, f = self.rng, self.burst_g * self.P, 1 / self.px
        if b > .25:                                    # bayangan ganda, satu gelap satu pucat
            k = max(2, int(f * .075 * b))
            for way, tone in ((k, .02), (-k, .88)):
                ghost = np.roll(L, way, 1) * .62
                on = ghost > L + .12
                L[on], C[on] = ghost[on], tone
        if b > .6:                                     # gambar meloncat ke atas atau bawah
            hop = int(rng.normal(0, .05) * f)
            L[:], C[:] = np.roll(L, hop, 0), np.roll(C, hop, 0)
        for _ in range(rng.poisson(self.P * 1.1 + 3 * b)):
            y, h = int(rng.integers(0, self.HT)), int(f * rng.uniform(.02, .10))
            k = int(rng.choice([-1, 1]) * f * rng.uniform(.08, .30))
            L[y:y + h], C[y:y + h] = np.roll(L[y:y + h], k, 1), np.roll(C[y:y + h], k, 1)
            if rng.random() < .35:                     # pita tergaris
                L[y:y + h, ::4] *= .15

    def blocks(self, L, C, power):
        """Potongan kecil yang bergeser, terutama di sekitar pupil."""
        rng, f = self.rng, 1 / self.px
        if power < .15:
            return
        cx = self.W / 2 + float(self.look[0]) * f * .9
        cy = self.HT / 2 - (float(self.look[1]) * .9 + EYE_Y) * f
        for _ in range(rng.poisson(2.2 * power + 4 * self.P * (.4 + self.burst_g))):
            w, h = int(f * rng.uniform(.10, .34 + .3 * self.P)), max(2, int(f * rng.uniform(.02, .07)))
            x, y = int(cx + rng.normal(0, .10) * f - w / 2), int(cy + rng.normal(0, .14) * f)
            k = int(rng.choice([-1, 1]) * f * rng.uniform(.02, .07))
            if x < abs(k) or y < 0 or x + w + abs(k) > self.W or y + h > self.HT:
                continue
            for A in (L, C):
                A[y:y + h, x:x + w] = A[y:y + h, x + k:x + k + w].copy()
        for _ in range(rng.poisson(.7 * power)):       # garis merah tipis
            y, w = int(cy + rng.normal(0, .22) * f), int(f * rng.uniform(.25, .8))
            x = int(cx + rng.choice([-1, 1]) * f * rng.uniform(.4, .8) - w / 2)
            if 0 <= y < self.HT - 1:
                L[y:y + 2, max(0, x):x + w], C[y:y + 2, max(0, x):x + w] = .8, .15

    def paint(self, l, c, blood=None, wood=None, chakra=None):
        base = ramp(PALETTES[self.palette][1])
        idx = np.clip(c * 63, 0, 63).astype(np.int32)
        rgb = base[idx]
        # warna baru menjalar dari pupil ke luar
        if self.P > 0 or self.H > 0 or self.A > 0 or self.R > 0:
            x = self.x.reshape(-1, SX).mean(1)[None] - float(self.look[0]) * .9
            y = self.y.reshape(-1, SY).mean(1)[:, None] - float(self.look[1]) * .9
            d = np.hypot(x, y)
            for p, pal in ((self.A, BLOOD), (self.P, DISTORT), (self.H, VIOLET), (self.R, LILAC)):
                if p > 0:
                    w = smooth(p * 3.4 - d, 0, .4)[..., None]
                    rgb = rgb + (ramp(pal)[idx] - rgb) * w
        if wood is not None:                   # adegan mugen: merah bulan, cokelat akar
            red = rgb + (ramp(BLOOD)[idx] - rgb) * ease(self.sc / 1.5)
            rgb = red + (ramp(BARK)[idx] - red) * np.clip(wood * 1.5, 0, 1)[..., None]
        if chakra is not None:
            rgb = rgb + (ramp(CHAKRA)[idx] - rgb) * np.clip(chakra * 1.5, 0, 1)[..., None]
        if blood is not None:
            rgb = rgb + (ramp(BLOOD)[idx] - rgb) * np.clip(blood * 1.4, 0, 1)[..., None]
        shade = np.round(np.clip(.46 + .66 * l, 0, 1) * 12) / 12
        return (rgb * shade[..., None]).astype(np.int32)

    def overlay(self, ch, fg, t, F):
        rng = self.rng
        a = np.flatnonzero(self.pl > 0)
        cx = (self.pp[a, 0] * self.f + self.cols / 2).astype(int)
        cy = (self.rows / 2 - (self.pp[a, 1] + EYE_Y) * self.f / 2).astype(int)
        ok = (cx >= 0) & (cy >= 0) & (cx < self.cols) & (cy < self.rows)
        a, cx, cy = a[ok], cx[ok], cy[ok]
        free = ch[cy, cx] == " "
        a, cx, cy = a[free], cx[free], cy[free]
        ch[cy, cx] = self.pc[a]
        tone = ramp(CHAKRA if self.su > .2 else LILAC if self.R > .3 else VIOLET if self.H > self.P else DISTORT if self.P > 0 else BLOOD if self.A > 0 else PALETTES[self.palette][1])[26]
        fg[cy, cx] = (tone * np.clip(.25 + self.pl[a], 0, .85)[:, None]).astype(int)
        # sobekan sinyal abu-abu selebar layar
        if self.P > .2:                                    # huruf rusak di badan mata
            bad = (ch != " ") & (rng.random(ch.shape) < .015 + .10 * self.burst_g * self.P)
            n = int(bad.sum())
            ch[bad] = rng.choice(list("01#%$&@?/\\|=<>[]{}"), n)
            fg[bad] = np.where(rng.random((n, 1)) < .3, (235, 214, 200), fg[bad])
        if rng.random() < .10 * F["power"] + .10 * self.P:
            self.tear = [int(rng.integers(0, self.rows)), 5]
        y, left = getattr(self, "tear", (0, 0))
        if left > 0:
            h = max(1, self.rows // 48)
            y %= self.rows
            n = fg[y:y + h].shape[:2]
            ch[y:y + h] = rng.choice(list("=#%8&@-~+"), n)
            fg[y:y + h] = (rng.integers(3, 9, n) * 24)[..., None]
            self.tear = [y + int(rng.integers(0, 2)), left - 1]
        # tanda + yang dikejar mata saat autopilot
        if self.auto and F["k"] < .5 and self.P < .3:
            x = int(self.cols / 2 + self.mark[0] * .92 * self.f)
            y = int(self.rows / 2 - (self.mark[1] + EYE_Y) * self.f / 2)
            if 0 <= x < self.cols and 0 <= y < self.rows:
                ch[y, x], fg[y, x] = "+", ramp(PALETTES[self.palette][1])[16].astype(int)


# ----------------------------------------------------- gambar -> teks ----
INK_SQ = (INK * INK).sum(1)
RAMP = np.array(list(" .:-=+*oxX#8&@"))      # untuk area halus, tipis ke tebal
RAMP = RAMP[np.argsort([INK[CHARS.tolist().index(c)].mean() for c in RAMP])]
RAMP_AT = np.linspace(.07, .80, len(RAMP) - 1)


def glyphs(L, C):
    """Peta terang + warna -> huruf, terang kotak, warna kotak."""
    rows, cols = L.shape[0] // SY, L.shape[1] // SX
    v = np.clip(L, 0, 1).reshape(rows, SY, cols, SX).transpose(0, 2, 1, 3).reshape(-1, SX * SY)
    w = C.reshape(rows, SY, cols, SX).transpose(0, 2, 1, 3).reshape(-1, SX * SY)
    avg = v.mean(1)
    ch = RAMP[np.searchsorted(RAMP_AT, avg)]
    e = np.flatnonzero(v.max(1) - v.min(1) > .30)
    if len(e):
        s = v[e]
        s = np.clip(s + .9 * (s - s.mean(1, keepdims=True)), 0, 1)
        ch[e] = CHARS[(INK_SQ - 2 * (s @ INK.T)).argmin(1)]
    peak = .5 * avg + .5 * v.max(1)
    ch[v.max(1) < .12] = " "
    tone = (w * v).sum(1) / np.maximum(v.sum(1), 1e-3)
    return ch.reshape(rows, cols), peak.reshape(rows, cols), tone.reshape(rows, cols)


GLOW = 4                       # warna dasar kotak = 1/4 warna hurufnya


class Screen:
    """Hanya kirim kotak yang berubah."""

    def __init__(self):
        self.old = None

    def encode(self, ch, fg, solid):
        pack = lambda c: (c[..., 0] << 16) | (c[..., 1] << 8) | c[..., 2]
        rows, cols = ch.shape
        F, C = pack(fg).ravel(), ch.ravel()
        F = np.where(C == " ", 0, F)       # kotak kosong = hitam pekat
        F = np.where((C != " ") & solid.ravel(), F | 1 << 24, F)      # bit 24: ada pendar
        new = (C, F)
        if self.old is None or len(self.old[0]) != len(C):
            diff = np.ones(len(C), bool)
        else:
            diff = (C != self.old[0]) | (F != self.old[1])
        self.old = new
        at = np.flatnonzero(diff)
        if not len(at):
            return ""
        f, text = F[at], "".join(C[at].tolist())
        jump = np.ones(len(at), bool)
        jump[1:] = (np.diff(at) != 1) | (at[1:] % cols == 0)
        cut = jump.copy()
        cut[1:] |= np.diff(f) != 0
        cut = np.flatnonzero(cut)
        ends = np.append(cut[1:], len(at)).tolist()
        out, cf = [], -1
        for a, z, p, j, vf in zip(cut.tolist(), ends, at[cut].tolist(),
                                      jump[cut].tolist(), f[cut].tolist()):
            if j:
                out.append(f"\x1b[{p // cols + 1};{p % cols + 1}H")
            if vf != cf:
                r, g, b = vf >> 16 & 255, vf >> 8 & 255, vf & 255
                q = GLOW if vf >> 24 else 999
                out.append(f"\x1b[38;2;{r};{g};{b};48;2;{r // q};{g // q};{b // q}m")
                cf = vf
            out.append(text[a:z])
        return "".join(out)


def hud(eye, ch, fg, fps, t, alt=False):
    c, r = eye.cols, eye.rows
    main = tuple(int(v) for v in ramp(CHAKRA if eye.su > .2 else VIOLET if eye.held == HYPNO else LILAC if eye.held == RINNE
                                      else BLOOD if eye.held >= SHARINGAN
                                      else DISTORT if eye.held
                                      else PALETTES[eye.palette][1])[14])
    pale, dim = (232, 226, 214), (128, 122, 114)
    state = ("SUSANOO" if eye.su > 0 else "MUGEN TSUKUYOMI" if eye.sc > 0 else "KAMUI" if eye.K > 0 else "DISTORTED" if eye.held == PREDATOR else "HYPNOTIC" if eye.held == HYPNO
             else {SHARINGAN: "SHARINGAN", MANGEKYO: "MANGEKYOU KAKASHI", MADARA: "MANGEKYOU MADARA",
                   RINNE: "RINNE SHARINGAN"}[eye.held] if eye.held
             else f"GLOW {eye.glow * 100:.0f}%" if eye.glow > .02
             else "ASLEEP" if eye.sleep > .85 else "DROWSY" if eye.sleep > .1
             else "STARTLED" if eye.startle > .25 else "ANNOYED" if eye.annoy > .15
             else "SUSPICIOUS" if eye.wary > .3
             else "STARING" if eye.still > .8 else "TRACKING")
    put(ch, fg, 1, 0, " MATA ", main)
    put(ch, fg, 7, 0, f"01  {PALETTES[eye.palette][0]} EYE ", pale)
    put(ch, fg, 6, 1, f" {state} ", main)
    info = f" {fps:3.0f} FPS  {eye.W}x{eye.HT} "
    put(ch, fg, c - len(info) - 1, 0, info, pale)
    if eye.auto:
        put(ch, fg, c - 12, 1, " AUTOPILOT ", main)
    put(ch, fg, 1, r - 1, f" M MODE: {'SHARINGAN' if alt else 'DISTORSI'}   "
        f"{'KLIK KIRI GANTI MATA' + '   TAHAN KIRI KAMUI' * (eye.held == MANGEKYO)
             + '   TAHAN KIRI SUSANOO' * (eye.held == MADARA) if alt else 'TAHAN KIRI DISTORSI'}   "
        f"{'KLIK KANAN MUGEN TSUKUYOMI' if eye.held == MADARA else 'TAHAN KANAN RINNE' if alt else 'TAHAN KANAN HIPNOTIS'}   SPASI KEDIP   "
        "P WARNA   H INFO   Q KELUAR ", dim)


# ------------------------------------------------------------ terminal ----
def loop(fin, fout):
    def term_size():
        s = os.get_terminal_size(fout)
        return max(20, s.columns), max(8, s.lines)

    eye, screen, buf = Eye(*term_size()), Screen(), b""
    start = prev = time.perf_counter()
    mouse, moved, show, fps = None, -99., True, 30.
    alt, stage = False, NORMAL                # mode sharingan dan tahap klik kirinya
    press = -9.                               # saat klik kiri mulai ditahan di mangekyou
    down = []                                 # tombol yang sedang ditahan
    while True:
        now = time.perf_counter()
        t, dt = now - start, min(.1, now - prev)
        prev = now
        fps += (1 / max(dt, 1e-3) - fps) * .05

        while select.select([fin], [], [], 0)[0]:
            chunk = os.read(fin, 65536)
            if not chunk:
                return
            buf += chunk
        for m in MOUSE.finditer(buf):
            b = int(m[1])
            mouse, moved = (int(m[2]) - 1, int(m[3]) - 1), t
            if b & 64:                        # roda
                continue
            button = b & 3
            if b & 32:                        # geser
                if b & 3 == 3:                # tak ada tombol: lepasnya terlewat
                    down.clear()
            elif m[4] == b"M":
                if alt and button == 0 and stage in (MANGEKYO, MADARA):
                    if 0 not in down:
                        down.append(0)        # klik singkat atau jurus? tunggu dilepas
                    press = t
                elif alt and button == 2 and stage == MADARA:
                    if eye.su == 0:
                        eye.mugen = not eye.mugen
                elif alt and button == 0:
                    stage = {NORMAL: SHARINGAN, SHARINGAN: MANGEKYO}.get(stage, NORMAL)
                    eye.mugen = False
                    if stage != MANGEKYO:     # berubah di balik kedipan
                        eye.blink(t)
                elif button in (0, 2) and button not in down:
                    down.append(button)
            elif button in down:
                down.remove(button)
                if alt and button == 0 and stage == MANGEKYO and t - press < TAP:
                    stage = MADARA
                elif alt and button == 0 and stage == MADARA and (t - press < TAP or eye.mugen):
                    stage, eye.mugen = NORMAL, False
                    eye.blink(t)
        keys = MOUSE.sub(b"", buf)
        cut = keys.rfind(b"\x1b")             # simpan kode yang belum lengkap
        buf = keys[cut:] if cut >= 0 and re.fullmatch(
            rb"\x1b(\[(<[\d;]{0,16})?)?", keys[cut:]) else b""
        for c in re.sub(rb"\x1b(\[[\d;<?]*[A-Za-z~]?)?", b"", keys).decode("latin1"):
            if c in "qQ":
                return
            if c == " ":
                eye.blink(t)
            elif c in "pP":
                eye.palette = (eye.palette + 1) % len(PALETTES)
            elif c in "mM":
                alt, stage, press = not alt, NORMAL, -9.
                eye.mugen = False
            elif c in "hH":
                show = not show

        size = term_size()
        if size != (eye.cols, eye.rows):
            eye.resize(*size)
            screen.old = None
            write_all(fout, b"\x1b[0m\x1b[2J")

        idle = mouse is None or (not down and t - moved > IDLE + (5 if eye.annoy > .1 else 0))
        eye.kamui, eye.susanoo, eye.wild = None, False, not alt
        if alt:
            held = RINNE if 2 in down else stage
            if held == MANGEKYO and 0 in down and t - press >= TAP:
                eye.kamui = eye.cursor(*mouse)
            eye.susanoo = (held == MADARA and 0 in down and t - press >= TAP
                           and not eye.mugen and eye.sc == 0)
        else:
            held = {0: PREDATOR, 2: HYPNO}[down[-1]] if down else NORMAL
        eye.step(dt, t, None if idle else eye.cursor(*mouse), held)
        ch, fg, solid = eye.render(t)
        if show:
            hud(eye, ch, fg, fps, t, alt)
        write_all(fout, f"\x1b[?2026h{screen.encode(ch, fg, solid)}\x1b[?2026l".encode())
        spare = 1 / FPS - (time.perf_counter() - now)
        if spare > 0:
            time.sleep(spare)


def main():
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        sys.exit("Jalankan langsung di terminal, bukan lewat pipe.")
    fin, fout = sys.stdin.fileno(), sys.stdout.fileno()
    old = termios.tcgetattr(fin)

    def stop(*_):
        raise KeyboardInterrupt

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    try:
        tty.setcbreak(fin)
        write_all(fout, ON.encode())
        loop(fin, fout)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            write_all(fout, OFF.encode())
            termios.tcsetattr(fin, termios.TCSAFLUSH, old)
        except OSError:
            pass


if __name__ == "__main__":
    main()
