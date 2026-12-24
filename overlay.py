"""Overlay kecil di atas semua aplikasi, termasuk game: jendela biasa yang selalu di depan dan tembus klik. Tidak menyentuh proses game."""
import logging, os, threading

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

import fps
from layer import Hotkey, foreground, fullscreen_at, pid_of, place

log = logging.getLogger("widget")

IS_WIN = os.name == "nt"
KEYS = {"o": "Ctrl+Alt+O", "p": "Ctrl+Alt+P"}
CORNERS = {"kiri_atas": "Top left", "kanan_atas": "Top right", "kiri_bawah": "Bottom left", "kanan_bawah": "Bottom right"}
LINES = {"cpu": ("CPU", "#35c9d6"), "gpu": ("GPU", "#3ddc5a"), "vram": ("VRAM", "#3ddc5a"), "ram": ("RAM", "#ffa51f"),
         "claude": ("Claude", "#e8835f"), "codex": ("Codex", "#8f9bff"), "gemini": ("Gemini", "#4fa3ff")}
NAMES = {"fps": ("FPS", "#ffd84d"), **LINES}
AI = ("claude", "codex", "gemini")
WARN = ((90, "#ff6259"), (75, "#ff9f0a"))        # limit AI hampir habis: warna angkanya
STEP, PAD_X, PAD_Y, SPLIT, EDGE = 23, 15, 11, 15, 16

def lines(pc, ai, shown, until, rate=None):
    """Baris yang datanya ada. -> [(kunci, nilai, keterangan)]"""
    gpu, ram, out = pc.get("gpu"), pc.get("ram"), []
    if rate is not None:
        out.append(("fps", f"{rate:.0f}" if rate else "–", ""))
    if "cpu" in pc:
        out.append(("cpu", f"{pc['cpu']:.0f}%", ""))
    if gpu:
        out.append(("gpu", f"{gpu['load']:.0f}%", f"{gpu['temp']:.0f}°C"))
        out.append(("vram", f"{gpu['used']:.1f} GB", f"/ {gpu['total']:.0f} GB"))
    if ram:
        out.append(("ram", f"{ram['pct']:.0f}%", f"{ram['used']:.1f} GB"))
    for k in AI:
        windows = (ai.get(k) or {}).get("windows")
        if windows:
            _, pct, reset = windows[0]
            out.append((k, f"{pct:.0f}%", until(reset) if reset else ""))
    return [x for x in out if x[0] in shown or x[0] == "fps"]

class Overlay(QWidget):
    granted = Signal(bool)

    def __init__(self, w, api):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("LimitDial Overlay")
        self.w, self.api = w, api
        self.rows, self.cols, self.k, self.back = [], (0, 0, 0), 1, 179
        self.active, self.hidden, self.game, self.hot_ok = False, False, None, True
        self.meter, self.fps_ok, self.asking = fps.Meter(), fps.allowed(), False
        self.granted.connect(self.on_granted)
        self.timer = QTimer(self, interval=700, timeout=self.watch)
        self.hotkey = Hotkey(self, KEYS)
        self.hotkey.pressed.connect(self.toggle)
        self.hotkey.state.connect(self.on_hotkey)

    # --- pengaturan ---
    def enabled(self):
        return self.api.opt("overlay", "aktif", "tidak") == "ya"

    def key(self):
        return self.api.opt("overlay", "pintasan", "o").lower()

    def shown(self):
        off = self.api.opt("overlay", "sembunyi", "").lower().replace(" ", "").split(",")
        return [k for k in LINES if k not in off]

    def fps_on(self):
        return self.fps_ok and self.api.opt("overlay", "fps", "ya") == "ya"

    def ask(self):
        """Izin membaca FPS: Windows meminta persetujuan admin satu kali."""
        def run():
            try:
                ok = fps.grant()
            except Exception:
                log.exception("izin FPS gagal")
                ok = False
            self.granted.emit(ok)
        if not self.asking:
            self.asking = True
            threading.Thread(target=run, daemon=True).start()

    def on_granted(self, ok):
        self.asking = False
        if ok:
            self.api.save_cfg({("overlay", "fps_izin"): "ya"})
            self.api.load_cfg()
        if self.w.win and self.w.win.isVisible():
            self.w.win.rebuild()

    def corner(self):
        c = self.api.opt("overlay", "posisi", "kiri_atas").lower()
        return c if c in CORNERS else "kiri_atas"

    def sync(self):
        """Pengaturan berubah."""
        active = self.enabled()
        if active != self.active:
            self.active, self.hidden = active, False
            (self.timer.start if active else self.timer.stop)()
        self.hotkey.set(self.key() if active else "")
        self.k = self.api.num("overlay", "ukuran", 100, 80, 200) / 100
        self.back = round(255 * self.api.num("overlay", "transparansi", .7, .2, 1))      # latarnya saja: angka tetap jelas
        self.update()
        self.watch()

    def on_hotkey(self, ok):
        self.hot_ok = ok
        if self.w.win and self.w.win.isVisible():
            self.w.win.rebuild()

    # --- muncul dan hilang ---
    def toggle(self):
        """Pintasan: sembunyikan atau tampilkan sampai ditekan lagi."""
        if self.active:
            self.hidden = not self.hidden
            self.watch()

    def watch(self):
        game, self.game = self.game, fullscreen_at() if self.active else None
        if self.game != game:
            self.hide()                 # game mulai atau selesai: dipasang ulang supaya pasti di depan
        want = self.active and not self.hidden
        h = foreground() if want and self.fps_on() and self.game else 0        # FPS hanya saat layar penuh
        self.meter.watch(pid_of(h) if h else None)
        old = self.rows
        self.rows = lines(self.w.pc, self.w.ai, self.shown(), self.api.fmt_until, self.meter.value()) if want else []
        if not self.rows:
            return self.hide()
        self.arrange()
        self.show()
        if self.rows != old:
            self.update()
        if IS_WIN:
            place(int(self.winId()), True)          # game bisa ikut memasang dirinya selalu di atas

    def refresh(self):
        if self.isVisible():
            self.watch()

    # --- gambar ---
    def fonts(self):
        f, bold = QFont(self.w.font(14)), QFont(self.w.font(14))
        bold.setWeight(QFont.DemiBold)
        return f, bold

    def arrange(self):
        f, bold = (QFontMetricsF(x) for x in self.fonts())
        wide = [k in ("vram", "ram") for k, _, _ in self.rows]      # lebar tetap walaupun angkanya berubah
        a = max(bold.horizontalAdvance(NAMES[k][0]) for k, _, _ in self.rows) + 14
        b = max([bold.horizontalAdvance(v) for _, v, _ in self.rows] + [bold.horizontalAdvance("88.8 GB" if self.has("vram") else "100%")]) + 14
        c = max([f.horizontalAdvance(s) for _, _, s in self.rows] + [f.horizontalAdvance("88.8 GB") if any(wide) else 0])
        self.cols = (a, b, c)
        w = 2 * PAD_X + a + b + c - (0 if c else 14)
        h = 2 * PAD_Y + STEP * len(self.rows) + (SPLIT if self.split() else 0)
        size = round(w * self.k), round(h * self.k)
        if (self.width(), self.height()) != size:
            self.setFixedSize(*size)
        s = self.target()
        g = s.geometry() if self.game else s.availableGeometry()       # di luar game: jangan menutupi taskbar
        corner = self.corner()
        x = g.left() + EDGE if corner.startswith("kiri") else g.left() + g.width() - EDGE - size[0]
        y = g.top() + EDGE if corner.endswith("atas") else g.top() + g.height() - EDGE - size[1]
        if (self.x(), self.y()) != (x, y):
            self.move(x, y)

    def has(self, key):
        return any(k == key for k, _, _ in self.rows)

    def split(self):
        """Nomor baris AI pertama kalau ada data PC di atasnya, selain itu 0."""
        return next((i for i, r in enumerate(self.rows) if r[0] in AI), 0)

    def target(self):
        """Layar tempat game berada. Sudut kiri atas layar di Qt sama dengan milik Windows walaupun skalanya berbeda."""
        for s in QGuiApplication.screens():
            if self.game and (s.geometry().left(), s.geometry().top()) == self.game[:2]:
                return s
        return self.w.screen() or QGuiApplication.primaryScreen()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.scale(self.k, self.k)
        w, h = self.width() / self.k, self.height() / self.k
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(20, 21, 25, self.back))
        p.drawRoundedRect(QRectF(0, 0, w, h), 10, 10)
        f, bold = self.fonts()
        y, split = PAD_Y + 16.5, self.split()
        for i, (k, value, note) in enumerate(self.rows):
            if split and i == split:
                line = round(y - 16.5 + SPLIT / 2) + .5
                p.setPen(QPen(QColor(255, 255, 255, 41), 1))
                p.drawLine(QPointF(PAD_X, line), QPointF(w - PAD_X, line))
                y += SPLIT
            name, col = NAMES[k]
            main = next((c for n, c in WARN if k in AI and int(value[:-1]) >= n), "#ffffff")
            x = PAD_X
            for font, color, s, step in ((bold, col, name, self.cols[0]), (bold, main, value, self.cols[1]), (f, "#d5d8de", note, 0)):
                p.setFont(font)
                p.setPen(QColor(color))
                p.drawText(QPointF(x, y), s)
                x += step
            y += STEP
