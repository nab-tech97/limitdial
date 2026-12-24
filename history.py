"""Riwayat 24 jam, limit mingguan AI per hari, dan total pemakaian data: penyimpanan (History) dan jendelanya (HistoryWindow)."""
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
AI = {"claude": ("Claude", "#e8835f", "#c4532a"), "codex": ("Codex", "#8f9bff", "#5560d8"), "gemini": ("Gemini", "#4fa3ff", "#1a6fd4")}   # warna gelap, terang
WDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
TABS = 36                               # tinggi pilihan 24 jam / 7 hari

class History:
    """Satu baris per menit: [menit, cpu, gpu, suhu gpu, ram, unggah, unduh] (rata-rata menit itu)."""
    def __init__(self, path):
        self.path, self.saved = path, time.monotonic()
        self.rows, self.days = deque(maxlen=DAY), {}
        self.used, self.last = {}, {}       # {layanan: {tanggal: % limit mingguan}}, {layanan: [%, reset, jam baca]}
        self.minute, self.sum, self.n = None, [0.0] * 6, [0] * 6
        try:
            with open(path, encoding="utf-8") as f:
                j = json.load(f)
            now = int(time.time() // 60)
            self.rows.extend(r for r in j["rows"] if len(r) == 7 and now - DAY < r[0] <= now)
            self.days = {str(k): [float(v[0]), float(v[1])] for k, v in j["days"].items()}
            ai = j.get("ai") or {}
            self.used = {k: {str(d): float(n) for d, n in v.items()} for k, v in ai.get("used", {}).items() if k in AI}
            self.last = {k: [float(v[0]), v[1] and float(v[1]), float(v[2])] for k, v in ai.get("last", {}).items() if k in AI}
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

    def add_ai(self, ai, now=None):
        """Catat berapa persen limit mingguan yang terpakai hari ini: selisih dari pembacaan sebelumnya."""
        now = now or time.time()
        for k, d in ai.items():
            week = next((w for w in d["windows"] if w[0] == "week"), None)
            if k not in AI or not week or d.get("stale"):
                continue
            _, pct, reset = week
            more = 0
            if k in self.last:
                was, was_reset, at = self.last[k]
                fresh = pct < was - 2 or bool(reset and was_reset and abs(reset - was_reset) > 60480)     # limitnya sudah reset
                if 0 <= now - at <= 86400:      # lebih lama dari sehari: tidak diketahui hari apa terpakainya
                    more = pct if fresh else max(0, pct - was)
            day, days = date.fromtimestamp(now).isoformat(), self.used.setdefault(k, {})
            days[day] = round(days.get(day, 0) + more, 2)
            self.last[k] = [pct, reset, now]

    def week(self, k, today=None):
        """-> [(tanggal, % terpakai)] 7 hari terakhir; None = widget tidak berjalan hari itu."""
        today = today or date.today()
        days = [today - timedelta(days=n) for n in range(6, -1, -1)]
        return [(d, self.used.get(k, {}).get(d.isoformat())) for d in days]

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
        self.used = {s: {k: v for k, v in d.items() if k >= keep} for s, d in self.used.items()}
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(dict(rows=list(self.rows) + self.current(), days=self.days, ai=dict(used=self.used, last=self.last)), f, separators=(",", ":"))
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
        self.plots, self.tabs, self.weekly = [], [], False
        self.setMouseTracking(True)
        self.setMinimumSize(800, 560)
        room = self.screen().availableGeometry()
        self.resize(min(900, room.width() - 40), min(720, room.height() - 80))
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
        self.p = p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(self.w.T["shell1"]))
        self.plots, foot = [], 112
        self.draw_tabs()
        top = self.PAD + TABS + self.GAP
        area = QRectF(self.PAD, top, self.width() - 2 * self.PAD, self.height() - top - self.PAD - foot - self.GAP)
        (self.seven_days if self.weekly else self.one_day)(area)
        self.usage(QRectF(self.PAD, self.height() - self.PAD - foot, area.width(), foot))
        p.end()

    def draw_tabs(self):
        p, T, x = self.p, self.w.T, self.PAD
        fm = QFontMetricsF(self.w.font(13, QFont.DemiBold))
        names = tr("24 hours"), tr("7 days")
        w = max(fm.horizontalAdvance(s) for s in names) + 36
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(T["track"]))
        p.drawRoundedRect(QRectF(x, x, 2 * w + 8, TABS), 9, 9)
        self.tabs = [QRectF(x + 4 + i * w, x + 4, w, TABS - 8) for i in (0, 1)]
        for i, (r, s) in enumerate(zip(self.tabs, names)):
            on = i == self.weekly
            if on:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#55565b" if T["fg"] == "#f5f5f7" else "#ffffff"))
                p.drawRoundedRect(r, 7, 7)
            self.text(r.center().x(), r.center().y() + 4.5, s, 13, "fg" if on else "sub", bold=on, align="c")
        if self.weekly:
            self.text(self.width() - x, x + 23, tr("Weekly limit used per day"), 13, "sub", align="r")

    def seven_days(self, area):
        """Dua kartu per baris, yang ketiga selebar jendela, seperti kartu AI di widget. Skala semuanya sama."""
        h, G = self.w.history, self.GAP
        rows = [(k, h.week(k)) for k in AI if self.w.ai_on(k) and any(v is not None for _, v in h.week(k))]
        if not rows:
            self.card(area)
            return self.text(area.center().x(), area.center().y(), tr("The graph fills up while the widget runs"), 13, "sub", align="c")
        top = max(10, nice_max(max(v or 0 for _, d in rows for _, v in d)))
        lines = math.ceil(len(rows) / 2)
        ch, cw = (area.height() - G * (lines - 1)) / lines, (area.width() - G) / 2
        for i, (k, d) in enumerate(rows):
            alone = i == len(rows) - 1 and i % 2 == 0
            self.bars(QRectF(area.x() + i % 2 * (cw + G), area.y() + i // 2 * (ch + G), area.width() if alone else cw, ch), k, d, top)

    def bars(self, r, k, days, top):
        self.card(r)
        p, T, n = self.p, self.w.T, len(days)
        name, dark, light = AI[k]
        at = self.at if self.at is not None and self.at < n else None
        x = r.x() + 16
        self.text(x, r.y() + 26, name, 15, bold=True)
        d, v = days[at] if at is not None else (None, sum(v or 0 for _, v in days))
        num = "–" if v is None else "<1%" if 0 < v < 1 else f"{v:.0f}%"
        self.text(r.right() - 16, r.y() + 26, f"{self.day(d)} {num}" if d else f"{num} " + tr("in 7 days"), 13, "fg" if d else "sub", align="r")
        g = QRectF(x + 32, r.y() + 58, r.width() - 64, r.height() - 58 - 34)
        for q in (0, .5, 1):
            y = g.bottom() - g.height() * q
            p.setPen(QPen(QColor(T["cardedge"]), 1))
            p.drawLine(QPointF(g.x(), y), QPointF(g.right(), y))
            self.text(g.x() - 8, y + 4.5, f"{top * q:g}", 12, "sub", align="r")
        slot, best = g.width() / n, max(v or 0 for _, v in days)
        half = min(24, slot * .4) / 2
        for i, (d, v) in enumerate(days):
            cx = g.x() + slot * (i + .5)
            now = i == n - 1
            self.text(cx, g.bottom() + 19, self.day(d), 12, "fg" if now or i == at else "sub", align="c")
            if v is None:
                self.text(cx, g.bottom() - 7, "–", 12, "sub", align="c")
                continue
            y = g.bottom() - max(2, g.height() * v / top)
            c = min(4, (g.bottom() - y) / 2)
            path = QPainterPath(QPointF(cx - half, g.bottom()))
            path.lineTo(cx - half, y + c)
            path.quadTo(cx - half, y, cx - half + c, y)
            path.lineTo(cx + half - c, y)
            path.quadTo(cx + half, y, cx + half, y + c)
            path.lineTo(cx + half, g.bottom())
            col = QColor(dark if T["fg"] == "#f5f5f7" else light)
            col.setAlphaF(1 if at is None or i == at else .45)
            p.fillPath(path, col)
            if v and (v == best or now or i == at):
                self.text(cx, y - 6, f"{v:.0f}%" if v >= 1 else "<1%", 12, bold=True, align="c")
        self.plots.append((g, n, True))

    def day(self, d):
        return tr("Today") if d == date.today() else tr(WDAYS[d.weekday()])

    def one_day(self, area):
        h = self.w.history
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

        G, W = self.GAP, area.width()
        lines = math.ceil(len(charts) / 2)
        ch = (area.height() - G * (lines - 1)) / lines
        cw = (W - G) / 2
        for i, c in enumerate(charts):
            alone = i == len(charts) - 1 and i % 2 == 0         # jumlah ganjil: yang terakhir selebar jendela
            self.chart(QRectF(area.x() + i % 2 * (cw + G), area.y() + i // 2 * (ch + G), W if alone else cw, ch), *c, rows, end)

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
        self.plots.append((g, n, False))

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
        for g, n, bars in self.plots:
            if g.adjusted(-6, -10, 6, 24 if bars else 10).contains(q):
                f = (q.x() - g.x()) / g.width()
                at = max(0, min(n - 1, int(f * n) if bars else round(f * (n - 1))))
        self.setCursor(Qt.PointingHandCursor if any(r.contains(q) for r in self.tabs) else Qt.ArrowCursor)
        if at != self.at:
            self.at = at
            self.update()

    def show_week(self, on):
        if on != self.weekly:
            self.weekly, self.at = on, None
            self.update()

    def mousePressEvent(self, e):
        for i, r in enumerate(self.tabs):
            if r.contains(e.position()):
                self.show_week(bool(i))

    def leaveEvent(self, _):
        self.at = None
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        elif e.key() in (Qt.Key_Left, Qt.Key_Right):
            self.show_week(e.key() == Qt.Key_Right)
