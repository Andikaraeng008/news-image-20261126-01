#!/usr/bin/env python3
"""THE WORLD ON ONE PAGE - Thursday 26 November 2026.

A deterministic program that draws one broadsheet image summing up the
world news of Thursday 26 November 2026. Pure Python standard library:
the page is rendered into an RGB buffer with a small vector drawing
engine and a TrueType rasterizer for Liberation Serif (SIL OFL, shipped
beside this file), then encoded as PNG with zlib+struct. No network, no
timestamps in the output, no randomness: two runs write identical bytes.

Run:  MAKEFUN_OUTPUT_DIR=out python3 main.py
Writes: <out>/entry.png  (1024x1024, under 1 MiB)
"""

import hashlib
import math
import os
import struct
import zlib

W = 1024
H = 1024

# ---------------------------------------------------------------- palette
PAPER = (247, 243, 232)
INK = (18, 18, 18)
RED = (176, 30, 30)
NAVY = (24, 42, 76)
TEAL = (0, 120, 110)
ORANGE = (198, 102, 18)
PURPLE = (110, 60, 120)
BLUE = (40, 90, 170)
GREY = (120, 116, 104)
LIGHT = (225, 232, 238)   # ocean
SAND = (232, 228, 210)    # land
WHITE = (255, 255, 255)
SKY = (206, 224, 236)
CLOUD = (96, 110, 128)
STEEL = (150, 168, 186)
GREEN = (70, 140, 80)
TAN = (198, 164, 110)

REGION_COLOR = {
    "Asia-Pacific": RED,
    "Europe": NAVY,
    "Americas": TEAL,
    "Middle East": ORANGE,
    "Africa": PURPLE,
    "Oceania": BLUE,
}


# ---------------------------------------------------------------- canvas
class Canvas:
    """An RGB byte buffer with a tiny vector drawing engine."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.buf = bytearray(w * h * 3)

    def px(self, x, y, color):
        if 0 <= x < self.w and 0 <= y < self.h:
            o = (y * self.w + x) * 3
            self.buf[o] = color[0]
            self.buf[o + 1] = color[1]
            self.buf[o + 2] = color[2]

    def fill_rect(self, x, y, w, h, color):
        x = int(x)
        y = int(y)
        w = int(w)
        h = int(h)
        if w <= 0 or h <= 0:
            return
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(self.w, x + w)
        y1 = min(self.h, y + h)
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(y0, y1):
            o = (yy * self.w + x0) * 3
            self.buf[o:o + len(row)] = row

    def hline(self, x0, x1, y, color, wdt=1):
        self.fill_rect(min(x0, x1), y, abs(x1 - x0) + 1, wdt, color)

    def vline(self, x, y0, y1, color, wdt=1):
        self.fill_rect(x, min(y0, y1), wdt, abs(y1 - y0) + 1, color)

    def outline_rect(self, x, y, w, h, color, wdt=1):
        self.fill_rect(x, y, w, wdt, color)
        self.fill_rect(x, y + h - wdt, w, wdt, color)
        self.fill_rect(x, y, wdt, h, color)
        self.fill_rect(x + w - wdt, y, wdt, h, color)

    def line(self, x0, y0, x1, y1, color, wdt=1):
        dx = abs(x1 - x0)
        dy = -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            if wdt <= 1:
                self.px(x0, y0, color)
            else:
                self.fill_rect(x0 - wdt // 2, y0 - wdt // 2, wdt, wdt, color)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def circle(self, cx, cy, r, color):
        r = int(r)
        for dy in range(-r, r + 1):
            dx = int(math.sqrt(r * r - dy * dy))
            self.fill_rect(cx - dx, cy + dy, 2 * dx + 1, 1, color)

    def ellipse(self, cx, cy, rx, ry, color):
        rx = int(rx)
        ry = int(ry)
        for dy in range(-ry, ry + 1):
            t = 1.0 - (dy * dy) / float(ry * ry)
            dx = int(rx * math.sqrt(max(0.0, t)))
            self.fill_rect(cx - dx, cy + dy, 2 * dx + 1, 1, color)

    def poly(self, pts, color):
        """Scanline fill of a simple polygon (even-odd rule)."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0 = max(0, int(math.floor(min(ys))))
        y1 = min(self.h - 1, int(math.ceil(max(ys))))
        n = len(pts)
        for y in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x0, yy0 = pts[i]
                x1, yy1 = pts[(i + 1) % n]
                if yy0 == yy1:
                    continue
                if (yy0 <= y < yy1) or (yy1 <= y < yy0):
                    t = (y + 0.5 - yy0) / (yy1 - yy0)
                    xs.append(x0 + t * (x1 - x0))
            if len(xs) < 2:
                continue
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                xa = int(math.ceil(xs[k]))
                xb = int(math.floor(xs[k + 1]))
                if xb >= xa:
                    self.fill_rect(xa, y, xb - xa + 1, 1, color)

    def blit(self, x, y, w, h, nz, color):
        """Blend a coverage list [(dx, dy, cov 0..255)] onto the canvas."""
        ix = int(round(x))
        iy = int(round(y))
        r, g, b = color
        buf = self.buf
        W = self.w
        H = self.h
        for (dx, dy, c) in nz:
            xx = ix + dx
            yy = iy + dy
            if xx < 0 or xx >= W or yy < 0 or yy >= H:
                continue
            o = (yy * W + xx) * 3
            if c >= 255:
                buf[o] = r
                buf[o + 1] = g
                buf[o + 2] = b
            else:
                a = c
                buf[o] = (r * a + buf[o] * (255 - a)) // 255
                buf[o + 1] = (g * a + buf[o + 1] * (255 - a)) // 255
                buf[o + 2] = (b * a + buf[o + 2] * (255 - a)) // 255


# ---------------------------------------------------------------- PNG out
def write_png(path, w, h, rgb):
    """Write an RGB buffer as a deterministic PNG (no metadata chunks)."""
    raw = b"".join(b"\x00" + rgb[y * w * 3:(y + 1) * w * 3]
                   for y in range(h))

    def chunk(tag, data):
        c = tag + data
        return (struct.pack(">I", len(data)) + c +
                struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
           chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


# ---------------------------------------------------------------- TrueType
class TTFont:
    """Minimal TrueType reader: cmap (format 4/12), hmtx, loca, glyf.

    Only what a text rasterizer needs: glyph ids, advances, outlines
    (simple glyphs and composites). No kerning, no hinting.
    """

    def __init__(self, path):
        with open(path, "rb") as f:
            d = f.read()
        self.data = d
        n = struct.unpack(">H", d[4:6])[0]
        self.tabs = {}
        for i in range(n):
            off = 12 + i * 16
            tag = d[off:off + 4].decode("latin1")
            to, ln = struct.unpack(">II", d[off + 8:off + 16])
            self.tabs[tag] = (to, ln)
        hto, _ = self.tabs["head"]
        self.upem = struct.unpack(">H", d[hto + 18:hto + 20])[0]
        self.locfmt = struct.unpack(">h", d[hto + 50:hto + 52])[0]
        mto, _ = self.tabs["maxp"]
        self.nglyphs = struct.unpack(">H", d[mto + 4:mto + 6])[0]
        hto2, _ = self.tabs["hhea"]
        self.nhmtx = struct.unpack(">H", d[hto2 + 34:hto2 + 36])[0]
        self.cap = 0
        if "OS/2" in self.tabs:
            oto, _ = self.tabs["OS/2"]
            if len(d) >= oto + 90:
                self.cap = struct.unpack(">h", d[oto + 88:oto + 90])[0]
        if not self.cap:
            self.cap = int(self.upem * 0.729)
        self.loca, _ = self.tabs["loca"]
        self.glyf, _ = self.tabs["glyf"]
        self.hmtx, _ = self.tabs["hmtx"]
        self.cmap4 = None
        self.cmap12 = None
        cto, _ = self.tabs["cmap"]
        nsub = struct.unpack(">H", d[cto + 2:cto + 4])[0]
        for i in range(nsub):
            _plat, _enc, sub = struct.unpack(">HHI",
                                             d[cto + 4 + i * 8:cto + 12 + i * 8])
            base = cto + sub
            fmt = struct.unpack(">H", d[base:base + 2])[0]
            if fmt == 12 and self.cmap12 is None:
                ng = struct.unpack(">I", d[base + 12:base + 16])[0]
                groups = []
                for j in range(ng):
                    s, e, g = struct.unpack(
                        ">III", d[base + 16 + j * 12:base + 28 + j * 12])
                    groups.append((s, e, g))
                self.cmap12 = groups
            elif fmt == 4 and self.cmap4 is None:
                seg = struct.unpack(">H", d[base + 6:base + 8])[0] // 2
                eo = base + 14
                ends = struct.unpack(">%dH" % seg, d[eo:eo + 2 * seg])
                so = eo + 2 * seg + 2
                starts = struct.unpack(">%dH" % seg, d[so:so + 2 * seg])
                do = so + 2 * seg
                deltas = struct.unpack(">%dh" % seg, d[do:do + 2 * seg])
                ro = do + 2 * seg
                ros = struct.unpack(">%dH" % seg, d[ro:ro + 2 * seg])
                self.cmap4 = (ends, starts, deltas, ros, ro)

    def glyph_id(self, ch):
        cp = ord(ch)
        if self.cmap12 is not None:
            for s, e, g in self.cmap12:
                if s <= cp <= e:
                    return g + (cp - s)
            return 0
        ends, starts, deltas, ros, ro = self.cmap4
        for j in range(len(ends)):
            if starts[j] <= cp <= ends[j]:
                if ros[j] == 0:
                    return (cp + deltas[j]) % 65536
                idx = ro + j * 2 + ros[j] + 2 * (cp - starts[j])
                return struct.unpack(">H", self.data[idx:idx + 2])[0]
        return 0

    def advance(self, gid):
        if gid < self.nhmtx:
            return struct.unpack(
                ">H", self.data[self.hmtx + gid * 4:self.hmtx + gid * 4 + 2])[0]
        return struct.unpack(
            ">H", self.data[self.hmtx + (self.nhmtx - 1) * 4:
                            self.hmtx + (self.nhmtx - 1) * 4 + 2])[0]

    def glyph_offset(self, gid):
        if gid < 0 or gid >= self.nglyphs:
            return (self.glyf, self.glyf)
        if self.locfmt == 0:
            a = struct.unpack(
                ">H", self.data[self.loca + gid * 2:
                                self.loca + gid * 2 + 2])[0] * 2
            b = struct.unpack(
                ">H", self.data[self.loca + gid * 2 + 2:
                                self.loca + gid * 2 + 4])[0] * 2
        else:
            a = struct.unpack(
                ">I", self.data[self.loca + gid * 4:
                                self.loca + gid * 4 + 4])[0]
            b = struct.unpack(
                ">I", self.data[self.loca + gid * 4 + 4:
                                self.loca + gid * 4 + 8])[0]
        return (self.glyf + a, self.glyf + b)

    def outline(self, gid, depth=0):
        """Return [contours]; a contour is [(x, y, on_curve)]."""
        if depth > 4:
            return []
        start, end = self.glyph_offset(gid)
        if end <= start:
            return []
        d = self.data
        ncont = struct.unpack(">h", d[start:start + 2])[0]
        if ncont == 0:
            return []
        if ncont < 0:
            # composite glyph
            off = start + 10
            contours = []
            for _ in range(64):
                flags, comp = struct.unpack(">HH", d[off:off + 4])
                off += 4
                if flags & 0x0002:  # ARGS_ARE_XY_VALUES
                    if flags & 0x0001:  # ARG_1_AND_2_ARE_WORDS
                        dx, dy = struct.unpack(">hh", d[off:off + 4])
                        off += 4
                    else:
                        dx, dy = struct.unpack(">bb", d[off:off + 2])
                        off += 2
                else:
                    dx, dy = 0, 0
                    if flags & 0x0001:
                        off += 4
                    else:
                        off += 2
                m00, m01, m10, m11 = 1.0, 0.0, 0.0, 1.0
                if flags & 0x0008:  # WE_HAVE_A_SCALE
                    s = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                    m00, m11 = s, s
                elif flags & 0x0040:  # X_AND_Y_SCALE
                    m00 = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                    m11 = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                elif flags & 0x0080:  # TWO_BY_TWO
                    m00 = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                    m01 = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                    m10 = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                    m11 = struct.unpack(">h", d[off:off + 2])[0] / 16384.0
                    off += 2
                for contour in self.outline(comp, depth + 1):
                    contours.append([
                        (x * m00 + y * m10 + dx,
                         x * m01 + y * m11 + dy, on)
                        for (x, y, on) in contour])
                if not (flags & 0x0020):  # MORE_COMPONENTS
                    break
            return contours
        ends = struct.unpack(">%dh" % ncont,
                             d[start + 10:start + 10 + 2 * ncont])
        npts = ends[-1] + 1 if ncont else 0
        ioff = start + 10 + 2 * ncont
        ilen = struct.unpack(">H", d[ioff:ioff + 2])[0]
        foff = ioff + 2 + ilen
        flags = []
        i = 0
        while len(flags) < npts:
            f = d[foff + i]
            i += 1
            flags.append(f)
            if f & 0x08:  # REPEAT_FLAG
                r = d[foff + i]
                i += 1
                flags.extend([f] * r)
        xoff = foff + i
        xs = []
        x = 0
        for f in flags:
            if f & 0x02:  # X_SHORT_VECTOR
                v = d[xoff]
                xoff += 1
                x += v if (f & 0x10) else -v
            elif not (f & 0x10):  # X_IS_SAME_OR_POSITIVE_X_SHORT
                v = struct.unpack(">h", d[xoff:xoff + 2])[0]
                xoff += 2
                x += v
            xs.append(x)
        ys = []
        y = 0
        for f in flags:
            if f & 0x04:  # Y_SHORT_VECTOR
                v = d[xoff]
                xoff += 1
                y += v if (f & 0x20) else -v
            elif not (f & 0x20):
                v = struct.unpack(">h", d[xoff:xoff + 2])[0]
                xoff += 2
                y += v
            ys.append(y)
        contours = []
        s0 = 0
        for e in ends:
            contours.append([(xs[k], ys[k], bool(flags[k] & 0x01))
                             for k in range(s0, e + 1)])
            s0 = e + 1
        return contours


def flatten(contour, steps=10):
    """Expand one outline contour to polygon vertices (floats)."""
    pts = list(contour)
    n = len(pts)
    if n == 0:
        return []
    if n == 1:
        return [(float(pts[0][0]), float(pts[0][1]))]
    if not pts[0][2]:
        if not pts[-1][2]:
            mx = (pts[-1][0] + pts[0][0]) / 2.0
            my = (pts[-1][1] + pts[0][1]) / 2.0
            pts = [(mx, my, True)] + pts
        else:
            pts = pts[-1:] + pts[:-1]
    verts = [(float(pts[0][0]), float(pts[0][1]))]
    i = 1
    m = len(pts)
    while i < m:
        x, y, on = pts[i]
        if on:
            verts.append((float(x), float(y)))
            i += 1
        else:
            nx, ny, non = pts[(i + 1) % m]
            if non:
                ex, ey = float(nx), float(ny)
                i += 2
            else:
                ex, ey = (x + nx) / 2.0, (y + ny) / 2.0
                i += 1
            x0, y0 = verts[-1]
            for s in range(1, steps + 1):
                t = s / steps
                u = 1.0 - t
                verts.append((u * u * x0 + 2 * u * t * x + t * t * ex,
                              u * u * y0 + 2 * u * t * y + t * t * ey))
    return verts


def rasterize_glyph(font, gid, px):
    """Render one glyph at `px` em pixels.

    Returns (w, h, bx, by, nz): bitmap size, bearing of its top-left
    corner from the glyph origin (baseline, left), and a coverage list
    [(dx, dy, cov 0..255)] of non-empty pixels. Rendered at 3x and
    box-downsampled for antialiasing (round 3: 2x left stems too soft
    at 10-12px on a phone zoom, 3x sharpens coverage estimates).
    """
    contours = font.outline(gid)
    if not contours:
        return (0, 0, 0.0, 0.0, [])
    scale = px / font.upem
    SS = 3
    polys = []
    minx = miny = 1e18
    maxx = maxy = -1e18
    for c in contours:
        verts = flatten(c)
        if len(verts) < 2:
            continue
        pv = [(x * scale, -y * scale) for (x, y) in verts]
        polys.append(pv)
        for (x, y) in pv:
            if x < minx:
                minx = x
            if x > maxx:
                maxx = x
            if y < miny:
                miny = y
            if y > maxy:
                maxy = y
    if not polys:
        return (0, 0, 0.0, 0.0, [])
    x0 = int(math.floor(minx * SS))
    x1 = int(math.ceil(maxx * SS))
    y0 = int(math.floor(miny * SS))
    y1 = int(math.ceil(maxy * SS))
    sw = max(1, x1 - x0)
    sh = max(1, y1 - y0)
    sub = bytearray(sw * sh)
    rows = {}
    for pv in polys:
        n = len(pv)
        for i in range(n):
            ax, ay = pv[i]
            bx, by = pv[(i + 1) % n]
            ax = ax * SS - x0
            ay = ay * SS - y0
            bx = bx * SS - x0
            by = by * SS - y0
            if ay == by:
                continue
            ylo = ay if ay < by else by
            yhi = by if ay < by else ay
            direction = 1 if by > ay else -1
            r0 = int(math.floor(ylo))
            r1 = int(math.ceil(yhi)) - 1
            if r1 < 0 or r0 >= sh:
                continue
            r0 = max(r0, 0)
            r1 = min(r1, sh - 1)
            for r in range(r0, r1 + 1):
                yc = r + 0.5
                if yc < ylo or yc >= yhi:
                    continue
                t = (yc - ay) / (by - ay)
                xc = ax + t * (bx - ax)
                rows.setdefault(r, []).append((xc, direction))
    for r, cr in rows.items():
        cr.sort()
        winding = 0
        for k in range(len(cr) - 1):
            winding += cr[k][1]
            if winding != 0:
                xa = cr[k][0]
                xb = cr[k + 1][0]
                c0 = int(math.ceil(xa - 0.5))
                c1 = int(math.floor(xb - 0.5))
                if c1 >= c0:
                    c0 = max(c0, 0)
                    c1 = min(c1, sw - 1)
                    if c1 >= c0:
                        base = r * sw + c0
                        sub[base:base + (c1 - c0 + 1)] = (
                            b"\x01" * (c1 - c0 + 1))
    w = (sw + SS - 1) // SS
    h = (sh + SS - 1) // SS
    nz = []
    for oy in range(h):
        for ox in range(w):
            s = 0
            sx = SS * ox
            sy = SS * oy
            for dy in range(SS):
                if sy + dy >= sh:
                    break
                row = (sy + dy) * sw
                for dx in range(SS):
                    if sx + dx < sw:
                        s += sub[row + sx + dx]
            if s:
                nz.append((ox, oy, (s * 255) // (SS * SS)))
    return (w, h, x0 / SS, y0 / SS, nz)


# ---------------------------------------------------------------- text
class Fonts:
    """Regular + bold Liberation Serif with a glyph bitmap cache."""

    def __init__(self, base):
        self.reg = TTFont(os.path.join(base, "LiberationSerif-Regular.ttf"))
        self.bold = TTFont(os.path.join(base, "LiberationSerif-Bold.ttf"))
        self.cache = {}

    def _font(self, bold):
        return self.bold if bold else self.reg

    def _glyph(self, bold, ch, px):
        f = self._font(bold)
        gid = f.glyph_id(ch)
        key = (bold, gid, px)
        g = self.cache.get(key)
        if g is None:
            g = rasterize_glyph(f, gid, px)
            self.cache[key] = g
        return g

    def advance_px(self, bold, ch, px):
        f = self._font(bold)
        return f.advance(f.glyph_id(ch)) * px / f.upem

    def text_w(self, s, size, tracking=0.0, bold=False):
        px = max(1, int(round(size)))
        w = 0.0
        for ch in s:
            w += self.advance_px(bold, ch, px)
        if len(s) > 1:
            w += tracking * (len(s) - 1)
        return w

    def draw_text(self, cv, x, y_base, size, s, color, align="l",
                  tracking=0.0, bold=False):
        """Draw one line; y_base is the baseline. Returns width drawn."""
        if not s:
            return 0.0
        px = max(1, int(round(size)))
        w = self.text_w(s, size, tracking, bold)
        if align == "c":
            x -= w / 2.0
        elif align == "r":
            x -= w
        cx = x
        for ch in s:
            bw, bh, bx, by, nz = self._glyph(bold, ch, px)
            if bw and bh:
                cv.blit(cx + bx, y_base + by, bw, bh, nz, color)
            cx += self.advance_px(bold, ch, px) + tracking
        return w


def wrap_text(fonts, s, size, width, bold=False):
    """Greedy word wrap; returns a list of lines."""
    words = s.split(" ")
    lines = []
    cur = ""
    for wd in words:
        trial = wd if not cur else cur + " " + wd
        if fonts.text_w(trial, size, 0.0, bold) <= width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = wd
    if cur:
        lines.append(cur)
    return lines


def wrap_balanced(fonts, s, size, width, bold=False):
    """Greedy wrap, then fix a one-word orphan on a two-line wrap."""
    lines = wrap_text(fonts, s, size, width, bold)
    if len(lines) == 2 and len(lines[1].split(" ")) == 1:
        w1 = lines[0].split(" ")
        if len(w1) > 1:
            moved = w1[-1]
            trial1 = " ".join(w1[:-1])
            trial2 = moved + " " + lines[1]
            if fonts.text_w(trial2, size, 0.0, bold) <= width:
                lines = [trial1, trial2]
    return lines


# ---------------------------------------------------------------- the day
# Every story happened or was first reported on Thursday 26 November 2026.
# Items first reported earlier are listed in DATE_CHECK, not here.
LEADS = [
    {"n": 1, "head": "Thanksgiving storm slams the East Coast",
     "deck": "A nor'easter brings 60 mph gusts to New York on "
             "Thanksgiving Day, as the 100th Macy's parade steps off.",
     "badge": "FORECAST · NWS", "place": "NEW YORK", "data": "60 MPH",
     "region": "Americas", "lon": -74.0, "lat": 40.7, "panel": "storm"},
    {"n": 2, "head": "Kim orders wider spread of tactical nukes",
     "deck": "KCNA reports the North Korean leader's call on Thursday "
             "to deploy tactical nuclear weapons more widely.",
     "badge": "REPORTED · KCNA", "place": "PYONGYANG",
     "data": "TACTICAL NUKES",
     "region": "Asia-Pacific", "lon": 125.75, "lat": 39.0,
     "panel": "missile"},
    {"n": 3, "head": "India marks 77 years of its Constitution",
     "deck": "Constitution Day honours the 1949 charter, and Mumbai "
             "remembers 18 years since the 26/11 attacks killed 160+.",
     "badge": "CONFIRMED · INDIA", "place": "NEW DELHI", "data": "77 YEARS",
     "region": "Asia-Pacific", "lon": 77.2, "lat": 28.6,
     "panel": "parliament"},
]

SECONDARY = [
    {"n": 4, "head": "Taiwan answers US tariff plan",
     "deck": "Taipei responds as Washington proposes tariffs up to 15% "
             "on Taiwan goods.",
     "badge": "REPORTED · TAIWAN", "place": "TAIPEI", "data": "UP TO 15%",
     "region": "Asia-Pacific", "lon": 121.5, "lat": 25.0, "panel": "taipei"},
    {"n": 5, "head": "Pyongyang tells Swiss to shut mission",
     "deck": "North Korea orders Switzerland to close its diplomatic "
             "office in Pyongyang.",
     "badge": "REPORTED", "place": "PYONGYANG", "data": "MISSION SHUT",
     "region": "Asia-Pacific", "lon": 125.75, "lat": 39.0,
     "panel": "embassy"},
    {"n": 6, "head": "Colombia marks 10 years of peace deal",
     "deck": "The UN warns commitments from the 2016 accord remain "
             "unfinished.",
     "badge": "CONFIRMED · UN", "place": "BOGOTA", "data": "10 YEARS",
     "region": "Americas", "lon": -74.1, "lat": 4.7, "panel": "dove"},
    {"n": 7, "head": "Bangladesh raises garment pay 36%",
     "deck": "The minimum wage for garment workers rises by more than "
             "a third.",
     "badge": "REPORTED", "place": "DHAKA", "data": "+36%",
     "region": "Asia-Pacific", "lon": 90.4, "lat": 23.8,
     "panel": "garment"},
    {"n": 8, "head": "Hasina asks to return on 16 December",
     "deck": "The ousted leader seeks to come back to Bangladesh next "
             "month.",
     "badge": "REPORTED", "place": "DHAKA", "data": "16 DEC",
     "region": "Asia-Pacific", "lon": 90.4, "lat": 23.8, "panel": "plane"},
    {"n": 9, "head": "Gukesh faces Sindarov in Geneva",
     "deck": "The world chess title match continues in Switzerland.",
     "badge": "REPORTED", "place": "GENEVA", "data": "TITLE MATCH",
     "region": "Europe", "lon": 6.1, "lat": 46.2, "panel": "chess"},
    {"n": 10, "head": "1,220 players sign up for IPL auction",
     "deck": "A record entry list for the 2027 Indian Premier League "
             "auction.",
     "badge": "CONFIRMED", "place": "INDIA", "data": "1,220",
     "region": "Asia-Pacific", "lon": 72.8, "lat": 19.1, "panel": "ipl"},
    {"n": 11, "head": "Sooryavanshi, 15, smashes List A record",
     "deck": "204 runs off 53 balls against the UAE, a new List A mark.",
     "badge": "REPORTED", "place": "UAE", "data": "204 OFF 53",
     "region": "Middle East", "lon": 55.3, "lat": 25.2,
     "panel": "record"},
    {"n": 12, "head": "Flipkart chief to step down in December",
     "deck": "Kalyan Krishnamurthy leaves the top job at the Indian "
             "retailer.",
     "badge": "REPORTED", "place": "BENGALURU", "data": "CEO EXITS",
     "region": "Asia-Pacific", "lon": 77.6, "lat": 13.0, "panel": "box"},
    {"n": 13, "head": "US consumer confidence at near 2-year high",
     "deck": "American shoppers turn more upbeat, a survey finds.",
     "badge": "REPORTED", "place": "WASHINGTON", "data": "2-YEAR HIGH",
     "region": "Americas", "lon": -77.0, "lat": 38.9,
     "panel": "chart"},
]

# (n, text, region, lon, lat) - one line each in the ALSO ON columns.
# Round 3 (27 Nov): 18 briefs in 2 columns at 12px BOLD so the text
# stays readable when Ahmad zooms on his phone. 9 weakest briefs cut
# from round 2 (Ecuador talks, Nepal package, US AG/Nvidia, El Salvador
# debt, Vietnam farming, France minerals, Poland airspace, school
# coconuts, "States press Russia"); 6 continents still covered.
BRIEFS = [
    (14, "Lebanon to open a second international airport",
     "Middle East", 35.5, 33.9),
    (15, "Kyiv claims strike on Russian airbase, 5 jets hit",
     "Europe", 39.7, 47.2),
    (16, "ISIS attack kills 2 security men in Hasaka",
     "Middle East", 40.7, 36.5),
    (17, "IIT India adds 6,000 robotics and AI seats",
     "Asia-Pacific", 80.3, 26.4),
    (18, "India space economy: $9bn to $45bn in a decade",
     "Asia-Pacific", 80.3, 13.1),
    (19, "Colombia police free 20 hostages after 17 hours",
     "Americas", -74.1, 4.7),
    (20, "Xi graft probe targets rising Shanghai star",
     "Asia-Pacific", 121.5, 31.2),
    (21, "Russia's own figures: nearly 500,000 war dead",
     "Europe", 37.6, 55.8),
    (22, "Petrobras unveils $122bn investment plan",
     "Americas", -47.9, -15.8),
    (23, "Australia, Solomons sign historic security pact",
     "Oceania", 160.0, -9.6),
    (24, "South Korea boosts its electric vehicle industry",
     "Asia-Pacific", 127.0, 37.5),
    (25, "Ethiopia pushes for health self-reliance",
     "Africa", 38.7, 9.0),
    (26, "Egypt hails Suez Canal revenue recovery",
     "Africa", 31.2, 30.0),
    (27, "Iran faces deepening financial troubles",
     "Middle East", 51.4, 35.7),
    (28, "UK probes legacy of nuclear-test veterans",
     "Europe", -0.1, 51.5),
    (29, "Wolbachia mosquitoes cut Brazil virus cases 68%",
     "Americas", -46.6, -23.5),
    (30, "Emirates tops global airline ranking",
     "Middle East", 55.3, 25.2),
    (31, "NFL: Bears-Lions, Eagles-Cowboys, Chiefs-Bills",
     "Americas", -83.0, 42.3),
]

UTC_SLOTS = [
    ("00:30 UTC", "Taipei answers the US tariff plan"),
    ("ASIA DAY", "India: Constitution Day; Mumbai marks 26/11"),
    ("MORNING", "Pyongyang: KCNA reports Kim's nuclear call"),
    ("13:30 UTC", "New York: 100th Macy's parade steps off"),
    ("15:00 UTC", "New York: high-wind warning; nor'easter hits"),
    ("EUROPE DAY", "Geneva: Gukesh-Sindarov world title chess"),
    ("AMERICAS", "Thanksgiving Day across the United States"),
]

NUMBERS = [
    ("60 mph", "peak gusts forecast in New York"),
    ("100", "years of the Macy's parade; 100 balloons"),
    ("1,220", "players entered for the IPL 2027 auction"),
    ("36%", "rise in Bangladesh garment minimum wage"),
    ("18", "years since the 26/11 Mumbai attacks"),
    ("500,000", "Russian war dead, by Russia's own count"),
]

# DATE CHECK as a dated table (rank-1 pattern, 18 Nov winner): each
# excluded story carries its own date. Three 25 Nov items from the old
# prose list (Taiwan stocks, Thanksgiving proclamation, Kenyan cult
# leader charged) are dropped so the 3x3 table fits the box; they stay
# excluded from the stories, just not enumerated here.
DATE_CHECK_ITEMS = [
    ("Shenzhou-24 + Pakistan's first astronaut", "25 NOV", "OUT"),
    ("Trump tariffs on 14 partners", "25 NOV", "OUT"),
    ("Houthi Ras Tanura claim, Brent $94.61", "25 NOV", "OUT"),
    ("Fed Beige Book", "25 NOV", "OUT"),
    ("BepiColombo at Mercury", "21 NOV", "OUT"),
    ("Murmansk governor held", "25 NOV", "OUT"),
    ("F-15EX at Kadena", "25 NOV", "OUT"),
    ("Hera's Dimorphos close-up", "25 NOV", "OUT"),
    ("BepiColombo briefing", "FRI 27 NOV", "NOT YET"),
]
# Prose form kept for the glyph-coverage check in verify.py.
DATE_CHECK = (
    "LEFT OUT \u2014 first reported before Thursday: " +
    "; ".join("%s (%s)" % (t, d) for (t, d, _k) in DATE_CHECK_ITEMS[:-1]) +
    ". NOT YET: " + DATE_CHECK_ITEMS[-1][0] + " (" +
    DATE_CHECK_ITEMS[-1][1].title() + ")."
)

ALL_STORIES = LEADS + SECONDARY + [
    {"n": n, "head": t, "region": r, "lon": lo, "lat": la}
    for (n, t, r, lo, la) in BRIEFS
]


# ---------------------------------------------------------------- panels
# Original flat vector illustrations, drawn programmatically from the
# headline each card carries. No photographs, no copied artwork.
def p_storm(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (166, 186, 208))
    cv.fill_rect(x, y + int(h * 0.82), w, h - int(h * 0.82),
                 (118, 128, 118))
    for (cx, cy, r) in [(0.18, 0.24, 0.20), (0.34, 0.18, 0.24),
                        (0.50, 0.26, 0.18), (0.78, 0.16, 0.16)]:
        cv.circle(x + int(w * cx), y + int(h * cy), int(h * r), CLOUD)
    for i in range(6):
        rx = x + int(w * (0.08 + i * 0.07))
        cv.line(rx, y + int(h * 0.48), rx - 5, y + int(h * 0.68),
                (90, 110, 135))
    # sun breaking through the nor'easter clouds
    cv.circle(x + int(w * 0.88), y + int(h * 0.16), int(h * 0.13),
              (240, 196, 90))
    cv.circle(x + int(w * 0.88), y + int(h * 0.16), int(h * 0.09),
              (250, 216, 130))
    # parade balloons: highlight + seams + basket (not a stop sign)
    bx = x + int(w * 0.74)
    by = y + int(h * 0.58)
    cv.ellipse(bx, by, int(w * 0.09), int(h * 0.30), RED)
    cv.ellipse(bx - int(w * 0.04), by - int(h * 0.12), int(w * 0.02),
               int(h * 0.10), (255, 150, 150))
    cv.line(bx, by - int(h * 0.28), bx, by + int(h * 0.28),
            (140, 20, 20), 1)
    cv.fill_rect(bx - 6, by + int(h * 0.30), 12, 7, TAN)
    sx = x + int(w * 0.52)
    sy = y + int(h * 0.62)
    cv.ellipse(sx, sy, int(w * 0.06), int(h * 0.20), NAVY)
    cv.ellipse(sx - int(w * 0.025), sy - int(h * 0.08), int(w * 0.015),
               int(h * 0.07), (150, 180, 230))
    cv.fill_rect(sx - 4, sy + int(h * 0.20), 8, 5, TAN)


def p_missile(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (204, 218, 232))
    cv.fill_rect(x, y + int(h * 0.78), w, h - int(h * 0.78),
                 (122, 126, 110))
    tx = x + int(w * 0.10)
    ty = y + int(h * 0.62)
    cv.fill_rect(tx, ty, int(w * 0.42), int(h * 0.16), (70, 76, 84))
    cv.circle(tx + int(w * 0.08), ty + int(h * 0.16), max(2, int(h * 0.06)),
              INK)
    cv.circle(tx + int(w * 0.34), ty + int(h * 0.16), max(2, int(h * 0.06)),
              INK)
    mx0 = tx + int(w * 0.30)
    my0 = ty - int(h * 0.06)
    mx1 = mx0 + int(w * 0.22)
    my1 = my0 - int(h * 0.52)
    cv.line(mx0, my0, mx1, my1, NAVY, max(3, int(h * 0.08)))
    cv.circle(mx1, my1, max(2, int(h * 0.05)), RED)
    cv.poly([(mx0 - 6, my0 + 4), (mx0 + 6, my0 + 4),
             (mx0, my0 + int(h * 0.16))], ORANGE)
    for (sx, sy) in [(0.72, 0.18), (0.84, 0.30), (0.62, 0.32)]:
        cv.circle(x + int(w * sx), y + int(h * sy), 2, (200, 170, 60))


def p_parliament(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (200, 216, 234))
    cv.fill_rect(x, y + int(h * 0.80), w, h - int(h * 0.80),
                 (150, 148, 138))
    bx = x + int(w * 0.30)
    bw = int(w * 0.40)
    cx = bx + bw // 2
    cv.circle(cx, y + int(h * 0.42), int(w * 0.11), (186, 178, 160))
    cv.fill_rect(bx, y + int(h * 0.42), bw, int(h * 0.36),
                 (212, 206, 190))
    for i in range(4):
        colx = bx + int(bw * (0.16 + i * 0.22))
        cv.fill_rect(colx, y + int(h * 0.50), 4, int(h * 0.28), WHITE)
    cv.line(cx, y + int(h * 0.14), cx, y + int(h * 0.30), INK, 2)
    # Indian tricolour on the dome flagpole (saffron-white-green)
    fw = int(w * 0.07)
    cv.fill_rect(cx, y + int(h * 0.14), fw, 5, (255, 153, 51))
    cv.fill_rect(cx, y + int(h * 0.14) + 5, fw, 5, WHITE)
    cv.fill_rect(cx, y + int(h * 0.14) + 10, fw, 5, (19, 136, 8))
    for cxx in [x + int(w * 0.10), x + int(w * 0.88)]:
        cv.fill_rect(cxx, y + int(h * 0.66), 5, int(h * 0.14), WHITE)
        cv.ellipse(cxx + 2, y + int(h * 0.62), 3, 5, ORANGE)


def p_taipei(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (196, 214, 236))
    cv.fill_rect(x, y + int(h * 0.82), w, h - int(h * 0.82),
                 (140, 140, 134))
    cv.fill_rect(x + int(w * 0.08), y + int(h * 0.40), int(w * 0.16),
                 int(h * 0.42), (120, 126, 136))
    cv.fill_rect(x + int(w * 0.28), y + int(h * 0.28), int(w * 0.18),
                 int(h * 0.54), (96, 104, 118))
    cv.poly([(x + int(w * 0.52), y + int(h * 0.82)),
             (x + int(w * 0.56), y + int(h * 0.18)),
             (x + int(w * 0.62), y + int(h * 0.18)),
             (x + int(w * 0.66), y + int(h * 0.82))], (150, 158, 170))
    cv.fill_rect(x + int(w * 0.72), y + int(h * 0.50), int(w * 0.14),
                 int(h * 0.32), (120, 126, 136))
    fonts.draw_text(cv, x + int(w * 0.80), y + int(h * 0.55),
                    max(14, int(h * 0.34)), "%", RED, align="c", bold=True)
    cv.poly([(x + int(w * 0.86), y + int(h * 0.30)),
             (x + int(w * 0.94), y + int(h * 0.30)),
             (x + int(w * 0.90), y + int(h * 0.44))], RED)


def p_embassy(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (208, 216, 204))
    cv.fill_rect(x, y + int(h * 0.80), w, h - int(h * 0.80),
                 (150, 148, 138))
    bx = x + int(w * 0.28)
    bw = int(w * 0.44)
    cv.fill_rect(bx, y + int(h * 0.34), bw, int(h * 0.46), (180, 178, 168))
    cv.poly([(bx - 6, y + int(h * 0.34)), (bx + bw // 2, y + int(h * 0.18)),
             (bx + bw + 6, y + int(h * 0.34))], (150, 146, 136))
    for i in range(3):
        wx = bx + int(bw * (0.18 + i * 0.30))
        cv.fill_rect(wx, y + int(h * 0.44), int(w * 0.07), int(h * 0.14),
                     SKY)
    dx = bx + bw // 2 - 8
    cv.fill_rect(dx, y + int(h * 0.62), 16, int(h * 0.18), (90, 84, 76))
    cv.line(dx, y + int(h * 0.62), dx + 16, y + int(h * 0.80), RED, 3)
    cv.line(dx + 16, y + int(h * 0.62), dx, y + int(h * 0.80), RED, 3)
    cv.line(bx + bw + 10, y + int(h * 0.22), bx + bw + 10, y + int(h * 0.55),
            INK, 2)
    # Swiss flag on the mission flagpole (red square, white cross)
    fx = bx + bw + 10
    fy = y + int(h * 0.22)
    cv.fill_rect(fx, fy, 14, 14, RED)
    cv.fill_rect(fx + 6, fy + 2, 2, 10, WHITE)
    cv.fill_rect(fx + 2, fy + 6, 10, 2, WHITE)


def p_dove(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (186, 224, 186))
    cv.circle(x + int(w * 0.82), y + int(h * 0.18), int(h * 0.12),
              (240, 200, 90))
    for (ccx, ccy, cr) in [(0.14, 0.20, 0.13), (0.28, 0.13, 0.16)]:
        cv.circle(x + int(w * ccx), y + int(h * ccy), int(h * cr), WHITE)
    cv.fill_rect(x, y + int(h * 0.80), w, h - int(h * 0.80),
                 (150, 160, 140))
    bx = x + int(w * 0.42)
    by = y + int(h * 0.46)
    cv.ellipse(bx, by, int(w * 0.16), int(h * 0.16), WHITE)
    cv.circle(bx + int(w * 0.15), by - int(h * 0.12), int(h * 0.09), WHITE)
    cv.poly([(bx + int(w * 0.21), by - int(h * 0.12)),
             (bx + int(w * 0.27), by - int(h * 0.09)),
             (bx + int(w * 0.21), by - int(h * 0.07))], ORANGE)
    cv.poly([(bx - int(w * 0.10), by - int(h * 0.06)),
             (bx + int(w * 0.02), by - int(h * 0.26)),
             (bx + int(w * 0.06), by - int(h * 0.04))], (235, 235, 235))
    cv.line(bx - int(w * 0.16), by + int(h * 0.10), bx - int(w * 0.04),
            by + int(h * 0.14), GREEN, 2)
    for i in range(3):
        lx = bx - int(w * (0.15 - i * 0.05))
        cv.ellipse(lx, by + int(h * (0.08 + i * 0.03)), 4, 2, GREEN)
    # Colombian flag on a small pole (yellow-blue-red, peace deal story)
    fx = x + int(w * 0.08)
    cv.line(fx, y + int(h * 0.52), fx, y + int(h * 0.80), INK, 2)
    cv.fill_rect(fx, y + int(h * 0.52), 16, 7, (252, 209, 22))
    cv.fill_rect(fx, y + int(h * 0.52) + 7, 16, 4, (0, 56, 147))
    cv.fill_rect(fx, y + int(h * 0.52) + 11, 16, 3, (206, 17, 38))


def p_garment(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (210, 220, 228))
    cv.fill_rect(x, y + int(h * 0.80), w, h - int(h * 0.80),
                 (150, 148, 138))
    fx = x + int(w * 0.08)
    fw = int(w * 0.40)
    cv.fill_rect(fx, y + int(h * 0.44), fw, int(h * 0.36), (140, 142, 148))
    cv.poly([(fx, y + int(h * 0.44)), (fx + fw // 3, y + int(h * 0.30)),
             (fx + 2 * fw // 3, y + int(h * 0.44)),
             (fx + fw, y + int(h * 0.30)),
             (fx + fw, y + int(h * 0.44))], (110, 112, 118))
    cv.fill_rect(fx + fw - 12, y + int(h * 0.18), 8, int(h * 0.28),
                 (110, 112, 118))
    cv.circle(fx + fw - 8, y + int(h * 0.14), 6, (200, 200, 200))
    cv.circle(fx + fw - 2, y + int(h * 0.08), 4, (210, 210, 210))
    sx = x + int(w * 0.58)
    sy = y + int(h * 0.40)
    cv.poly([(sx, sy), (sx + int(w * 0.05), sy),
             (sx + int(w * 0.05), sy + int(h * 0.10)),
             (sx + int(w * 0.14), sy + int(h * 0.10)),
             (sx + int(w * 0.14), sy + int(h * 0.30)),
             (sx, sy + int(h * 0.30))], WHITE)
    cv.poly([(sx + int(w * 0.14), sy), (sx + int(w * 0.19), sy),
             (sx + int(w * 0.19), sy + int(h * 0.10)),
             (sx + int(w * 0.14), sy + int(h * 0.10))], WHITE)
    fonts.draw_text(cv, x + int(w * 0.86), y + int(h * 0.66),
                    max(12, int(h * 0.22)), "+36%", RED, align="c",
                    bold=True)


def p_plane(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (192, 214, 234))
    cv.fill_rect(x, y + int(h * 0.82), w, h - int(h * 0.82),
                 (150, 148, 138))
    px = x + int(w * 0.30)
    py = y + int(h * 0.34)
    cv.ellipse(px, py, int(w * 0.22), int(h * 0.10), WHITE)
    cv.poly([(px - int(w * 0.04), py), (px + int(w * 0.06), py - int(h * 0.22)),
             (px + int(w * 0.12), py - int(h * 0.22)),
             (px + int(w * 0.08), py)], (220, 224, 228))
    cv.poly([(px + int(w * 0.16), py - int(h * 0.06)),
             (px + int(w * 0.24), py - int(h * 0.20)),
             (px + int(w * 0.24), py - int(h * 0.06))], (200, 204, 210))
    cv.poly([(px - int(w * 0.20), py - int(h * 0.02)),
             (px - int(w * 0.24), py - int(h * 0.14)),
             (px - int(w * 0.20), py - int(h * 0.14))], RED)
    cx = x + int(w * 0.72)
    cy = y + int(h * 0.30)
    cw = int(w * 0.20)
    ch = int(h * 0.42)
    cv.fill_rect(cx, cy, cw, ch, WHITE)
    cv.fill_rect(cx, cy, cw, int(h * 0.10), RED)
    for i in range(3):
        cv.hline(cx + 4, cx + cw - 4, cy + int(h * (0.18 + i * 0.10)), GREY)
    fonts.draw_text(cv, cx + cw // 2, cy + int(h * 0.36),
                    max(11, int(h * 0.20)), "16", NAVY, align="c", bold=True)


def p_chess(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (218, 212, 196))
    s = max(5, int(min(w, h) * 0.085))
    bx = x + int(w * 0.10)
    by = y + int(h * 0.50) - 4 * s
    for r in range(8):
        for c in range(8):
            col = WHITE if (r + c) % 2 == 0 else NAVY
            cv.fill_rect(bx + c * s, by + r * s, s, s, col)
    kx = bx + 2 * s + s // 2
    ky = by + 5 * s + s // 2
    cv.circle(kx, ky, s // 2 + 1, INK)
    cv.poly([(kx - s // 2, ky), (kx, ky - s), (kx + s // 2, ky)], INK)
    qx = bx + 5 * s + s // 2
    qy = by + 2 * s + s // 2
    cv.circle(qx, qy, s // 2 + 1, RED)
    cv.line(qx - 3, qy, qx + 3, qy, WHITE, 2)
    cv.line(qx, qy - 3, qx, qy + 3, WHITE, 2)


def p_ipl(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (200, 222, 190))
    cv.fill_rect(x, y + int(h * 0.80), w, h - int(h * 0.80),
                 (150, 158, 130))
    bx = x + int(w * 0.30)
    by = y + int(h * 0.30)
    cv.poly([(bx, by), (bx + int(w * 0.10), by - int(h * 0.10)),
             (bx + int(w * 0.16), by - int(h * 0.02)),
             (bx + int(w * 0.06), by + int(h * 0.08))], TAN)
    cv.line(bx + int(w * 0.10), by - int(h * 0.10), bx + int(w * 0.16),
            by - int(h * 0.22), TAN, 4)
    cv.circle(x + int(w * 0.62), y + int(h * 0.62), max(4, int(h * 0.09)),
              RED)
    cv.line(x + int(w * 0.62) - 5, y + int(h * 0.62),
            x + int(w * 0.62) + 5, y + int(h * 0.62), WHITE, 1)
    for i in range(3):
        sx = x + int(w * (0.74 + i * 0.03))
        cv.fill_rect(sx, y + int(h * 0.56), 3, int(h * 0.24), TAN)


def p_record(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (200, 222, 190))
    cv.fill_rect(x, y + int(h * 0.80), w, h - int(h * 0.80),
                 (150, 158, 130))
    bx = x + int(w * 0.12)
    by = y + int(h * 0.34)
    cv.poly([(bx, by), (bx + int(w * 0.09), by - int(h * 0.08)),
             (bx + int(w * 0.14), by - int(h * 0.02)),
             (bx + int(w * 0.05), by + int(h * 0.06))], TAN)
    cv.circle(x + int(w * 0.34), y + int(h * 0.60), max(4, int(h * 0.08)),
              RED)
    fonts.draw_text(cv, x + int(w * 0.70), y + int(h * 0.62),
                    max(14, int(h * 0.30)), "204", NAVY, align="c",
                    bold=True)


def p_box(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (216, 216, 226))
    cv.fill_rect(x, y + int(h * 0.82), w, h - int(h * 0.82),
                 (150, 148, 138))
    bx = x + int(w * 0.28)
    by = y + int(h * 0.42)
    bw = int(w * 0.24)
    bh = int(h * 0.34)
    cv.poly([(bx, by), (bx + bw // 2, by - int(h * 0.12)),
             (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)], TAN)
    cv.poly([(bx, by), (bx + bw // 2, by - int(h * 0.12)),
             (bx + bw // 2, by + int(h * 0.12)),
             (bx, by + int(h * 0.24))], (214, 182, 128))
    cv.line(bx + bw // 2, by - int(h * 0.12), bx + bw // 2, by + bh,
            (170, 140, 96), 2)
    ax = x + int(w * 0.72)
    cv.poly([(ax - 8, y + int(h * 0.24)), (ax + 8, y + int(h * 0.24)),
             (ax + 8, y + int(h * 0.52)), (ax + 14, y + int(h * 0.52)),
             (ax, y + int(h * 0.68)), (ax - 14, y + int(h * 0.52)),
             (ax - 8, y + int(h * 0.52))], RED)


def p_chart(cv, fonts, x, y, w, h):
    cv.fill_rect(x, y, w, h, (204, 220, 216))
    cv.fill_rect(x, y + int(h * 0.82), w, h - int(h * 0.82),
                 (150, 152, 140))
    base = y + int(h * 0.78)
    for i, bh in enumerate([0.18, 0.30, 0.44]):
        bx = x + int(w * (0.16 + i * 0.20))
        cv.fill_rect(bx, base - int(h * bh), int(w * 0.12), int(h * bh),
                     [TEAL, NAVY, RED][i])
    cv.poly([(x + int(w * 0.16), base - int(h * 0.18)),
             (x + int(w * 0.36), base - int(h * 0.30)),
             (x + int(w * 0.56), base - int(h * 0.44)),
             (x + int(w * 0.62), base - int(h * 0.44)),
             (x + int(w * 0.56), base - int(h * 0.52)),
             (x + int(w * 0.50), base - int(h * 0.40)),
             (x + int(w * 0.36), base - int(h * 0.24)),
             (x + int(w * 0.22), base - int(h * 0.12))], INK)
    gx = x + int(w * 0.74)
    cv.fill_rect(gx, y + int(h * 0.52), int(w * 0.14), int(h * 0.26), RED)
    cv.line(gx + 4, y + int(h * 0.52), gx + int(w * 0.14) - 4,
            y + int(h * 0.52), WHITE, 2)


PANELS = {"storm": p_storm, "missile": p_missile,
          "parliament": p_parliament, "taipei": p_taipei,
          "embassy": p_embassy, "dove": p_dove, "garment": p_garment,
          "plane": p_plane, "chess": p_chess, "ipl": p_ipl,
          "record": p_record, "box": p_box, "chart": p_chart}


def draw_panel(cv, fonts, kind, x, y, w, h):
    PANELS[kind](cv, fonts, x, y, w, h)


def chip(cv, fonts, x, y, text, size, fg, bg):
    w = fonts.text_w(text, size, 0.3, True) + 10
    h = size + 8
    cv.fill_rect(x, y, w, h, bg)
    fonts.draw_text(cv, x + 5, y + size + 3, size, text, fg, bold=True,
                    tracking=0.3)


# ---------------------------------------------------------------- map
# Simplified continent outlines (own rough shapes, equirectangular).
CONTINENTS = [
    [(-168, 66), (-150, 70), (-135, 69), (-125, 71), (-110, 68),
     (-95, 80), (-85, 76), (-80, 73), (-75, 72), (-65, 62), (-60, 55),
     (-55, 47), (-60, 45), (-70, 42), (-75, 35), (-80, 26), (-85, 20),
     (-90, 21), (-95, 17), (-97, 16), (-100, 18), (-105, 20),
     (-110, 23), (-115, 28), (-120, 34), (-125, 40), (-125, 49),
     (-130, 55), (-140, 60), (-155, 58), (-165, 60)],
    [(-80, 9), (-75, 11), (-70, 12), (-62, 10), (-55, 6), (-52, 5),
     (-50, 0), (-44, -3), (-38, -5), (-35, -8), (-38, -15), (-40, -22),
     (-48, -27), (-55, -34), (-60, -38), (-65, -41), (-68, -50),
     (-70, -54), (-73, -50), (-73, -40), (-72, -30), (-70, -20),
     (-75, -15), (-78, -8), (-80, -3)],
    [(-10, 36), (-9, 43), (-2, 48), (0, 50), (4, 53), (8, 57), (12, 59),
     (18, 56), (21, 54), (24, 58), (28, 60), (30, 65), (30, 70),
     (22, 70), (15, 68), (10, 64), (5, 59), (3, 55), (0, 51), (-3, 49),
     (-6, 46), (-9, 42)],
    [(-17, 15), (-16, 21), (-15, 27), (-10, 31), (-6, 34), (0, 36),
     (10, 37), (12, 34), (20, 32), (30, 31), (32, 31), (35, 28),
     (37, 22), (39, 18), (43, 12), (48, 11), (51, 11), (46, 5), (42, 0),
     (40, -5), (38, -10), (35, -18), (33, -25), (30, -30), (26, -34),
     (20, -35), (17, -32), (15, -27), (13, -18), (12, -10), (10, -2),
     (9, 4), (5, 6), (-2, 5), (-8, 5), (-13, 8)],
    [(30, 70), (45, 68), (60, 69), (75, 72), (90, 75), (105, 77),
     (120, 73), (135, 72), (150, 70), (160, 65), (162, 58), (155, 52),
     (145, 48), (140, 40), (135, 33), (128, 34), (124, 38), (120, 30),
     (115, 22), (110, 20), (107, 12), (104, 8), (100, 7), (97, 12),
     (94, 18), (91, 22), (88, 22), (85, 19), (82, 16), (79, 10),
     (76, 9), (74, 14), (71, 21), (68, 23), (65, 25), (61, 25),
     (58, 26), (55, 27), (52, 28), (49, 30), (46, 29), (43, 30),
     (40, 33), (37, 36), (34, 34), (31, 32), (30, 36)],
    [(113, -22), (114, -30), (115, -34), (120, -34), (124, -33),
     (129, -32), (132, -32), (135, -35), (138, -35), (140, -38),
     (145, -38), (147, -39), (150, -37), (153, -32), (153, -27),
     (151, -24), (147, -19), (143, -15), (142, -11), (138, -12),
     (136, -14), (133, -12), (130, -13), (126, -14), (122, -17),
     (118, -20)],
    [(167, -45), (169, -43), (172, -41), (175, -38), (178, -38),
     (176, -40), (173, -42), (170, -44), (167, -46)],
    [(131, -1), (135, -2), (139, -3), (143, -4), (146, -6), (149, -8),
     (147, -9), (143, -8), (139, -8), (135, -6), (132, -3)],
]


def project(lon, lat, mx, my, mw, mh):
    x = mx + (lon + 180.0) / 360.0 * mw
    y = my + (75.0 - lat) / 135.0 * mh
    return (x, y)


def draw_map(cv, fonts):
    mx, my, mw, mh = 6, 762, 324, 120
    cv.fill_rect(mx, my, mw, mh, LIGHT)
    cv.outline_rect(mx, my, mw, mh + 23, INK, 1)
    for cont in CONTINENTS:
        pts = [project(lon, lat, mx, my, mw, mh) for (lon, lat) in cont]
        cv.poly(pts, SAND)
        for i in range(len(pts)):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % len(pts)]
            cv.line(int(x0), int(y0), int(x1), int(y1), GREY)
    for st in ALL_STORIES:
        px, py = project(st["lon"], st["lat"], mx, my, mw, mh)
        jx = ((st["n"] * 7) % 5) - 2
        jy = ((st["n"] * 11) % 5) - 2
        col = REGION_COLOR[st["region"]]
        if st["n"] <= 13:
            cv.circle(int(px) + jx, int(py) + jy, 6, col)
            fonts.draw_text(cv, int(px) + jx, int(py) + jy + 3, 7,
                            str(st["n"]), WHITE, align="c", bold=True)
        else:
            cv.circle(int(px) + jx, int(py) + jy, 3, col)
    counts = {}
    for st in ALL_STORIES:
        counts[st["region"]] = counts.get(st["region"], 0) + 1
    order = ["Asia-Pacific", "Europe", "Americas",
             "Middle East", "Africa", "Oceania"]
    line1 = " \u00b7 ".join("%s %d" % (r.upper(), counts[r])
                           for r in order[:3])
    line2 = " \u00b7 ".join("%s %d" % (r.upper(), counts[r])
                           for r in order[3:])
    cv.fill_rect(mx, my + mh, mw, 22, WHITE)
    fonts.draw_text(cv, mx + mw // 2, my + mh + 9, 10.5, line1, INK,
                    align="c", bold=True)
    fonts.draw_text(cv, mx + mw // 2, my + mh + 20, 10.5, line2, INK,
                    align="c", bold=True)


# ---------------------------------------------------------------- cards
def draw_card(cv, fonts, st, x0, y0, w, big):
    if big:
        ph = 96
        badge_size = 11
        head_size = 19
        deck_size = 11.5
        num_r = 12
        num_size = 14
        chip_size = 11
        badge_y = y0 + ph + 18
        head_y = y0 + ph + 42
        deck_y = y0 + ph + 83
    else:
        ph = 50
        badge_size = 9.5
        head_size = 16
        deck_size = 12
        num_r = 9
        num_size = 11
        chip_size = 9.5
        badge_y = y0 + ph + 16
        head_y = y0 + ph + 34
        deck_y = y0 + ph + 69
    draw_panel(cv, fonts, st["panel"], x0, y0, w, ph)
    cv.outline_rect(x0, y0, w, ph, INK, 1)
    chip(cv, fonts, x0 + 4, y0 + 4, st["place"], chip_size, WHITE, NAVY)
    dw = fonts.text_w(st["data"], chip_size, 0.3, True) + 10
    chip(cv, fonts, x0 + w - dw - 4, y0 + ph - chip_size - 12,
         st["data"], chip_size, WHITE, RED)
    bcx = x0 + num_r + 1
    bcy = badge_y - 4
    cv.circle(bcx, bcy, num_r, RED)
    fonts.draw_text(cv, bcx, bcy + num_size * 0.36, num_size, str(st["n"]),
                    WHITE, align="c", bold=True)
    fonts.draw_text(cv, x0 + 2 * num_r + 7, badge_y, badge_size,
                    st["badge"], RED, bold=True)
    hl = wrap_balanced(fonts, st["head"], head_size, w, True)
    lh = 23 if big else 18
    for j, ln in enumerate(hl[:2]):
        fonts.draw_text(cv, x0, head_y + j * lh, head_size, ln, INK,
                        bold=True)
    dl = wrap_balanced(fonts, st["deck"], deck_size, w)
    for j, ln in enumerate(dl[:2]):
        fonts.draw_text(cv, x0, deck_y + j * 14, deck_size, ln, INK)


# ---------------------------------------------------------------- build
def build():
    assert len(LEADS) == 3 and len(SECONDARY) == 10 and len(BRIEFS) == 18
    assert [s["n"] for s in ALL_STORIES] == list(range(1, 32))
    cv = Canvas(W, H)
    cv.fill_rect(0, 0, W, H, PAPER)
    fonts = Fonts(os.path.dirname(os.path.abspath(__file__)))
    total = len(ALL_STORIES)
    ncont = len({s["region"] for s in ALL_STORIES})

    # masthead
    fonts.draw_text(cv, 6, 24, 12, "THE WORLD ON ONE PAGE", RED,
                    bold=True, tracking=1.2)
    fonts.draw_text(cv, 1018, 24, 11, "ONE DAY \u00b7 ONE PICTURE", INK,
                    align="r")
    fonts.draw_text(cv, 512, 68, 52, "Thursday 26 November 2026", INK,
                    align="c", bold=True)
    sub = ("%d STORIES \u00b7 %d CONTINENTS \u00b7 7 FIELDS \u00b7 "
           "EVERY ONE FROM THIS THURSDAY" % (total, ncont))
    fonts.draw_text(cv, 512, 88, 12, sub, INK, align="c", tracking=0.5)
    cv.fill_rect(6, 94, 1012, 2, INK)
    cv.fill_rect(6, 97, 1012, 1, INK)

    # THE DAY IN UTC
    fonts.draw_text(cv, 6, 112, 11, "THE DAY IN UTC", RED, bold=True,
                    tracking=0.5)
    slot_w = 1012.0 / 7.0
    for i, (t, ev) in enumerate(UTC_SLOTS):
        sx = 6 + i * slot_w
        if i:
            cv.vline(int(sx) - 3, 118, 156, GREY)
        fonts.draw_text(cv, sx + 4, 128, 11, t, NAVY, bold=True)
        lines = wrap_balanced(fonts, ev, 11, slot_w - 12)
        for j, ln in enumerate(lines[:2]):
            fonts.draw_text(cv, sx + 4, 141 + j * 15, 11, ln, INK)

    cv.hline(6, 1018, 162, GREY)

    # THE DAY IN NUMBERS
    fonts.draw_text(cv, 6, 178, 11, "THE DAY IN NUMBERS", RED, bold=True,
                    tracking=0.5)
    met_w = 1012.0 / 6.0
    for i, (num, label) in enumerate(NUMBERS):
        cx = 6 + (i + 0.5) * met_w
        if i:
            cv.vline(int(6 + i * met_w) - 3, 184, 234, GREY)
        fonts.draw_text(cv, cx, 204, 24, num, NAVY, align="c", bold=True)
        lines = wrap_balanced(fonts, label, 11, met_w - 12)
        for j, ln in enumerate(lines[:2]):
            fonts.draw_text(cv, cx, 219 + j * 15, 11, ln, INK, align="c")

    cv.hline(6, 1018, 240, GREY)

    # 3 leads
    for k, st in enumerate(LEADS):
        draw_card(cv, fonts, st, 6 + k * 341, 246, 330, True)
    # 10 secondary cards
    for row in range(2):
        for col in range(5):
            st = SECONDARY[row * 5 + col]
            draw_card(cv, fonts, st, 6 + col * 204, 452 + row * 148,
                      196, False)

    # map + ALSO ON
    fonts.draw_text(cv, 6, 754, 11,
                    "WHERE IT HAPPENED \u2014 %d STORIES, %d CONTINENTS"
                    % (total, ncont), INK, bold=True)
    fonts.draw_text(cv, 1018, 754, 11,
                    "ALSO ON THURSDAY 26 NOVEMBER \u00b7 18 MORE STORIES",
                    RED, align="r", bold=True)
    draw_map(cv, fonts)
    # Round 3: 2 columns x 9 rows at 12px BOLD, leading 17 — the text
    # must stay readable when Ahmad zooms on his phone.
    cols = [BRIEFS[0:9], BRIEFS[9:18]]
    colx = [344, 687]
    for ci, col in enumerate(cols):
        for j, (n, t, _r, _lo, _la) in enumerate(col):
            by = 770 + j * 17
            fonts.draw_text(cv, colx[ci], by, 12, str(n), RED, bold=True)
            fonts.draw_text(cv, colx[ci] + 16, by, 12, t, INK, bold=True)

    # DATE CHECK - dated table (rank-1 pattern): 3 columns x 3 rows,
    # each excluded story with its own date; the last cell is NOT YET.
    cv.hline(6, 1018, 912, GREY)
    fonts.draw_text(cv, 6, 927, 11, "DATE CHECK \u2014 LEFT OUT ON PURPOSE",
                    RED, bold=True, tracking=0.5)
    dc_cols = [6, 344, 682]
    dc_w = 322
    for i, (item, date, kind) in enumerate(DATE_CHECK_ITEMS):
        cx = dc_cols[i % 3]
        ry = 940 + (i // 3) * 15
        if kind == "NOT YET":
            fonts.draw_text(cv, cx, ry, 11, "NOT YET: " + item, RED,
                            bold=True)
        else:
            fonts.draw_text(cv, cx, ry, 11, item, INK)
        fonts.draw_text(cv, cx + dc_w, ry, 11, date, RED, align="r",
                        bold=True)
    for cx in (344, 682):
        cv.vline(cx - 6, 934, 970, GREY)

    # footer
    cv.hline(6, 1018, 974, GREY)
    fonts.draw_text(cv, 512, 986, 11,
                    "CONFIRMED on the record \u00b7 OFFICIALS officials "
                    "say \u00b7 REPORTED news report \u00b7 FORECAST "
                    "forecast \u00b7 CLAIM one side's account",
                    INK, align="c")
    fonts.draw_text(cv, 512, 1001, 11.5,
                    "THURSDAY 26 NOVEMBER 2026 \u00b7 SOURCES: NBC "
                    "\u00b7 NWS \u00b7 KCNA \u00b7 BBC \u00b7 REUTERS "
                    "\u00b7 AP \u00b7 AFP \u00b7 IANS \u00b7 YONHAP",
                    INK, align="c", bold=True)
    fonts.draw_text(cv, 512, 1016, 11,
                    "ALL ILLUSTRATIONS DRAWN BY THIS PROGRAM "
                    "\u00b7 NO PHOTOGRAPHS",
                    INK, align="c", tracking=0.5)
    cv.outline_rect(2, 2, 1020, 1020, INK, 2)
    return cv.buf


def main():
    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(outdir, exist_ok=True)
    rgb = build()
    path = os.path.join(outdir, "entry.png")
    n = write_png(path, W, H, rgb)
    with open(path, "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    print("wrote %s (%d bytes) sha256=%s" % (path, n, digest))


if __name__ == "__main__":
    main()
