"""Riwayat 24 jam dan total pemakaian data: penyimpanan (History) dan jendelanya (HistoryWindow)."""
import json, logging, math, os, time
from collections import deque
from datetime import date, datetime, timedelta

from PySide6.QtCore import QDate, QLocale, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QFont
from PySide6.QtWidgets import QWidget

import i18n
from i18n import tr
from settings import dark_titlebar

log = logging.getLogger("widget")
DAY = 1440                              # menit
STEP = 5                                # menit per titik di grafik
CPU, GPU, TEMP, RAM, UP, DOWN = range(6)

class History:
    """Satu baris per menit: [menit, cpu, gpu, suhu gpu, ram, unggah, unduh] (rata-rata menit itu)."""
    def __init__(self, path):
        self.path, self.saved = path, time.monotonic()
        self.rows, self.days = deque(maxlen=DAY), {}
        self.minute, self.sum, self.n = None, [0.0] * 6, [0] * 6
        try:
            with open(path, encoding="utf-8") as f:
                j = json.load(f)
            now = int(time.time() // 60)
            self.rows.extend(r for r in j["rows"] if len(r) == 7 and now - DAY < r[0] <= now)
            self.days = {str(k): [float(v[0]), float(v[1])] for k, v in j["days"].items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            log.exception("riwayat tidak terbaca, mulai dari kosong")

    def add(self, d, now=None):
        now = now or time.time()
        minute = int(now // 60)
        if minute != self.minute:
            self.close_minute()
            if self.rows and self.rows[-1][0] >= minute:        # jam PC dimundurkan, atau menit yang sama setelah dibuka ulang
                self.rows = deque((r for r in self.rows if r[0] < minute), maxlen=DAY)
            self.minute = minute
            if time.monotonic() - self.saved > 300:
                self.save()
        gpu, net = d.get("gpu") or {}, d.get("net") or {}
        for i, v in enumerate((d["cpu"], gpu.get("load"), gpu.get("temp"), d["ram"]["pct"], net.get("up"), net.get("down"))):
            if v is not None:
                self.sum[i] += v
                self.n[i] += 1
        up, down = net.get("bytes", (0, 0))
        if up or down:
            t = self.days.setdefault(date.fromtimestamp(now).isoformat(), [0.0, 0.0])
            t[0] += up
            t[1] += down

    def current(self):
        if self.minute is None or not any(self.n):
            return []
        return [[self.minute] + [round(s / n, 2) if n else None for s, n in zip(self.sum, self.n)]]

    def close_minute(self):
        self.rows.extend(self.current())
        self.sum, self.n = [0.0] * 6, [0] * 6

    def save(self):
        self.saved = time.monotonic()
        keep = (date.today() - timedelta(days=400)).isoformat()
        self.days = {k: v for k, v in self.days.items() if k >= keep}
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(dict(rows=list(self.rows) + self.current(), days=self.days), f, separators=(",", ":"))
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            log.exception("riwayat tidak tersimpan")

    def recent(self, now=None):
        first = int((now or time.time()) // 60) - DAY
        return [r for r in list(self.rows) + self.current() if r[0] > first]

    def total(self, days, today=None):
        """Total beberapa hari terakhir. days="month" = sejak tanggal 1. -> (unggah, unduh)"""
        today = today or date.today()
        first = today.replace(day=1) if days == "month" else today - timedelta(days=days - 1)
        ok = [v for k, v in self.days.items() if first.isoformat() <= k <= today.isoformat()]
        return sum(v[0] for v in ok), sum(v[1] for v in ok)

def series(rows, col, end):
    """-> titik tiap 5 menit selama 24 jam; None = PC mati atau tidak terukur."""
    n = DAY // STEP
    acc = [[0.0, 0] for _ in range(n)]
    for r in rows:
        i = n - 1 - (end - r[0]) // STEP
        if 0 <= i < n and r[col + 1] is not None:
            acc[i][0] += r[col + 1]
            acc[i][1] += 1
    return [s / c if c else None for s, c in acc]

def fmt_data(b):
    mb = b / 2**20
    if mb < 1000:
        return f"{mb:.0f}", "MB"
    gb = mb / 1024
    return (f"{gb:.1f}", "GB") if gb < 1000 else (f"{gb / 1024:.2f}", "TB")

def fmt_speed(v):
    return f"{v:.0f}" if v >= 100 else f"{v:.1f}" if v >= 10 else f"{v:.2f}"

def nice_max(v):
    """Batas atas sumbu yang enak dibaca: 1, 2, 5, 10, 20, 50, ..."""
    if v <= 1:
        return 1
    e = 10 ** math.floor(math.log10(v))
    return next(m * e for m in (1, 2, 5, 10) if m * e >= v)

class HistoryWindow(QWidget):
    PAD, GAP = 20, 14

    def __init__(self, w, clock):
        super().__init__(None, Qt.Window)
        self.w, self.clock = w, clock
        self.at = None                  # titik yang ditunjuk mouse, sama untuk semua grafik
        self.plots = []
        self.setMouseTracking(True)
        self.setMinimumSize(700, 480)
        room = self.screen().availableGeometry()
        self.resize(min(900, room.width() - 40), min(640, room.height() - 80))
        self.move(room.center().x() - self.width() // 2, room.top() + max(30, (room.height() - self.height()) // 2))
        self.retheme()

    def retheme(self):
        self.setWindowTitle(tr("History") + " · LimitDial")
        dark_titlebar(self, self.w.T["fg"] == "#f5f5f7")
        self.update()

    # --- gambar ---
    def text(self, x, y, s, size=13, color="fg", bold=False, align="l", maxw=None):
        f = self.w.font(size, QFont.DemiBold if bold else QFont.Medium)
        fm = QFontMetricsF(f)
        if maxw is not None:
            s = fm.elidedText(s, Qt.ElideRight, max(0, maxw))
        tw = fm.horizontalAdvance(s)
        self.p.setFont(f)
        self.p.setPen(QColor(self.w.T[color]))
        self.p.drawText(QPointF(x - (tw if align == "r" else tw / 2 if align == "c" else 0), y), s)
        return tw

    def card(self, r):
        self.p.setPen(QPen(QColor(self.w.T["cardedge"]), 1))
        self.p.setBrush(QColor(self.w.T["card1"]))
        self.p.drawRoundedRect(r, 10, 10)

    def paintEvent(self, _):
        h = self.w.history
        self.p = p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(self.w.T["shell1"]))
        end = int(time.time() // 60)
        rows = h.recent()
        S = {c: series(rows, c, end) for c in range(6)}
        pct = lambda v: f"{v:.0f}%"
        charts = [("CPU", "", [(S[CPU], "cyan", "")], pct, 100)]
        if any(v is not None for v in S[GPU]):
            hot = max((r[TEMP + 1] for r in rows if r[TEMP + 1] is not None), default=None)
            charts.append(("GPU", tr("highest temp {0}°C", round(hot)) if hot else "", [(S[GPU], "green", "")], pct, 100))
        charts.append(("RAM", "", [(S[RAM], "orange", "")], pct, 100))
        top = max((v for c in (UP, DOWN) for v in S[c] if v is not None), default=1)
        net = self.w.net or {}
        charts.append((tr("Network"), " · ".join(x for x in ("Mbps", net.get("name")) if x),
                       [(S[UP], "dial1", "↑"), (S[DOWN], "dial2", "↓")], fmt_speed, nice_max(top)))

        P, G = self.PAD, self.GAP
        W, foot = self.width() - 2 * P, 112
        lines = math.ceil(len(charts) / 2)
        ch = (self.height() - 2 * P - foot - G * lines) / lines
        cw = (W - G) / 2
        self.plots = []
        for i, c in enumerate(charts):
            alone = i == len(charts) - 1 and i % 2 == 0         # jumlah ganjil: yang terakhir selebar jendela
            self.chart(QRectF(P + i % 2 * (cw + G), P + i // 2 * (ch + G), W if alone else cw, ch), *c, rows, end)
        self.usage(QRectF(P, self.height() - P - foot, W, foot))
        p.end()

    def chart(self, r, title, note, lines, fmt, top, rows, end):
        self.card(r)
        p, T = self.p, self.w.T
        x, w = r.x() + 16, r.width() - 32
        tw = self.text(x, r.y() + 26, title, 15, bold=True)
        n = len(lines[0][0])
        at = self.at if self.at is not None and any(s[self.at] is not None for s, _, _ in lines) else None
        # kanan atas: nilai di titik yang ditunjuk, atau ringkasan 24 jam
        xx = r.right() - 16
        if at is not None:
            when = self.clock((end - (n - 1 - at) * STEP) * 60)
            parts = [(when, None)] + [(f"{a} {fmt(s[at])}".strip(), c) for s, c, a in lines if s[at] is not None]
        elif len(lines) > 1:
            parts = [(f"{a} " + tr("max {0}", fmt(max((v for v in s if v is not None), default=0))), c) for s, c, a in lines]
        else:
            v = [v for v in lines[0][0] if v is not None]
            parts = [(tr("average {0}", fmt(sum(v) / len(v))), None), (tr("max {0}", fmt(max(v))), None)] if v else []
        for s, col in reversed(parts):
            xx -= self.text(xx, r.y() + 26, s, 13, "sub" if at is None or col is None else "fg", align="r")
            if col and len(lines) > 1:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(T[col]))
                p.drawRoundedRect(QRectF(xx - 14, r.y() + 20, 9, 3), 1.5, 1.5)
                xx -= 14
            xx -= 14
        room, fm = xx - x - tw - 10, QFontMetricsF(self.w.font(13))
        while note and fm.horizontalAdvance(note) > room:       # tidak muat: buang bagian terakhir, jangan dipotong di tengah kata
            note = note.rpartition(" · ")[0]
        self.text(x + tw + 10, r.y() + 26, note, 13, "sub")

        axis = 40 if top >= 100 or top < 10 else 32
        g = QRectF(x + axis, r.y() + 46, w - axis, r.height() - 46 - 34)
        px = lambda i: g.x() + g.width() * i / (n - 1)
        # dua garis (jaringan): unggah ke atas, unduh ke bawah, supaya bedanya tidak bergantung pada warna
        two = len(lines) > 1
        zero, size = (g.center().y(), g.height() / 2) if two else (g.bottom(), g.height())
        py = lambda v, down=False: zero + (1 if down else -1) * size * min(v, top) / top
        for q in (-1, 0, 1) if two else (0, .5, 1):
            y = zero - size * q
            p.setPen(QPen(QColor(T["cardedge"]), 1))
            p.drawLine(QPointF(g.x(), y), QPointF(g.right(), y))
            self.text(g.x() - 8, y + 4.5, f"{abs(top * q):g}", 12, "sub", align="r")
        # jam di sumbu bawah: tiap 6 jam bulat waktu setempat
        t = datetime.fromtimestamp(end * 60).replace(minute=0)
        for k in range(24):
            tt = t - timedelta(hours=k)
            i = n - 1 - (end - tt.timestamp() / 60) / STEP
            if tt.hour % 6 == 0 and i >= 0:
                tx = px(i)
                p.setPen(QPen(QColor(T["cardedge"]), 1))
                p.drawLine(QPointF(tx, g.bottom()), QPointF(tx, g.bottom() + 4))
                self.text(max(g.x() + 14, min(g.right() - 16, tx)), g.bottom() + 19, self.clock(tt.timestamp(), True), 12, "sub", align="c")
        for j, (s, col, _) in enumerate(lines):
            self.draw_line(s, px, lambda v: py(v, j == 1), zero, QColor(T[col]))
        if rows and end - rows[0][0] < 60:
            self.text(g.center().x(), g.y() + g.height() / 4 + 5, tr("The graph fills up while the widget runs"), 13, "sub", align="c")
        if at is not None:
            p.setPen(QPen(QColor(T["sub"]), 1))
            p.drawLine(QPointF(px(at), g.y()), QPointF(px(at), g.bottom()))
            for j, (s, col, _) in enumerate(lines):
                if s[at] is not None:
                    p.setPen(QPen(QColor(T["card1"]), 2))
                    p.setBrush(QColor(T[col]))
                    p.drawEllipse(QPointF(px(at), py(s[at], j == 1)), 5, 5)
        self.plots.append((g, n))

    def draw_line(self, s, px, py, zero, col):
        """Garis terputus di waktu PC mati, tidak disambung seolah-olah ada data."""
        runs, run = [], []
        for i, v in enumerate(s + [None]):
            if v is not None:
                run.append(QPointF(px(i), py(v)))
            elif run:
                runs.append(run)
                run = []
        soft = QColor(col)
        soft.setAlphaF(.14)
        for run in runs:
            if len(run) == 1:
                self.p.setPen(Qt.NoPen)
                self.p.setBrush(col)
                self.p.drawEllipse(run[0], 2, 2)
                continue
            path = QPainterPath(run[0])
            for q in run[1:]:
                path.lineTo(q)
            area = QPainterPath(path)
            area.lineTo(run[-1].x(), zero)
            area.lineTo(run[0].x(), zero)
            self.p.fillPath(area, soft)
            self.p.setPen(QPen(col, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            self.p.setBrush(Qt.NoBrush)
            self.p.drawPath(path)

    def usage(self, r):
        h = self.w.history
        self.card(r)
        self.text(r.x() + 16, r.y() + 26, tr("Data used"), 15, bold=True)
        first = min(h.days, default=date.today().isoformat())
        d = QLocale("id" if i18n.current == "id" else "en").toString(QDate.fromString(first, Qt.ISODate), "d MMM yyyy")
        self.text(r.right() - 16, r.y() + 26, tr("Counted since {0}, only while the widget runs", d), 13, "sub", align="r")
        cw = (r.width() - 32) / 3
        for i, (name, days) in enumerate((("Today", 1), ("Last 7 days", 7), ("This month", "month"))):
            x = r.x() + 16 + i * cw
            up, down = h.total(days)
            v, unit = fmt_data(up + down)
            tw = self.text(x, r.y() + 68, v, 24, bold=True)
            tw += self.text(x + tw + 5, r.y() + 68, unit, 16, "sub") + 5
            self.text(x + tw + 12, r.y() + 68, tr(name), 14, maxw=cw - tw - 20)
            self.text(x, r.y() + 92, "↓ " + " ".join(fmt_data(down)) + "   ↑ " + " ".join(fmt_data(up)), 13, "sub", maxw=cw - 12)

    # --- mouse ---
    def mouseMoveEvent(self, e):
        q, at = e.position(), None
        for g, n in self.plots:
            if g.adjusted(-6, -10, 6, 10).contains(q):
                at = max(0, min(n - 1, round((q.x() - g.x()) / g.width() * (n - 1))))
        if at != self.at:
            self.at = at
            self.update()

    def leaveEvent(self, _):
        self.at = None
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
