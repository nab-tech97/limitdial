"""Jendela pengaturan. Setiap perubahan langsung diterapkan ke widget, tanpa tombol simpan."""
import ctypes, os, sys

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

import i18n
from i18n import tr

IS_WIN = os.name == "nt"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "LimitDial"
WIDTH = 540          # minimal; melebar sendiri kalau teks suatu bahasa lebih panjang

def startup_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, RUN_NAME)[0])
    except OSError:
        return False

def set_startup(active):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if active:
            exe = sys.executable
            installed = os.path.basename(exe).lower() == "limitdial.exe"
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "widget.py")
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{exe}"' if installed else f'"{exe}" "{script}"')
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass

class Switch(QAbstractButton):
    def __init__(self, T, on, name):
        super().__init__(checkable=True, checked=on)
        self.T, self.pos_ = T, float(on)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(name)
        self.anim = QVariantAnimation(self, duration=150, easingCurve=QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self.slide)
        self.toggled.connect(self.go)

    def go(self, on):
        self.anim.stop()
        self.anim.setStartValue(self.pos_)
        self.anim.setEndValue(float(on))
        self.anim.start()

    def slide(self, v):
        self.pos_ = v
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1 if self.isEnabled() else .5)
        a, b = QColor(self.T["off"]), QColor(self.T["blue"])
        mix = QColor(*(round(x + (y - x) * self.pos_) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))
        p.setPen(QPen(QColor(self.T["fg"]), 1.5) if self.hasFocus() and self.focus_ring else Qt.NoPen)
        p.setBrush(mix)
        p.drawRoundedRect(QRectF(1, 1, 40, 22), 11, 11)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QPointF(12 + 18 * self.pos_, 12), 8, 8)

    focus_ring = False

    def focusInEvent(self, e):
        self.focus_ring = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

QSS = """
QWidget#root, QWidget#page, QScrollArea { background: %(shell1)s; border: none; }
QLabel { color: %(fg)s; font-size: 14px; background: transparent; }
QLabel#head { color: %(sub)s; font-size: 13px; font-weight: 600; }
QLabel#note, QLabel#value { color: %(sub)s; font-size: 13px; }
QFrame#box { background: %(card1)s; border: 1px solid %(cardedge)s; border-radius: 10px; }
QFrame#line { background: %(cardedge)s; border: none; }
QFrame#seg { background: %(track)s; border-radius: 8px; }
QPushButton { color: %(fg)s; font-size: 13px; border: 1px solid %(cardedge)s; background: %(chip)s; border-radius: 7px; padding: 7px 16px; }
QPushButton:hover { border-color: %(sub)s; }
QPushButton:disabled { color: %(sub)s; }
QPushButton:pressed { background: %(track)s; }
QPushButton:focus { border-color: %(blue)s; }
QPushButton#primary { background: %(blue)s; border-color: %(blue)s; color: #ffffff; font-weight: 600; }
QPushButton#opt { border: 1px solid transparent; background: transparent; border-radius: 6px; padding: 5px 12px; color: %(sub)s; }
QPushButton#opt:hover { color: %(fg)s; }
QPushButton#opt:checked { background: %(pick)s; color: %(fg)s; font-weight: 600; }
QPushButton#opt:focus { border-color: %(blue)s; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: %(track)s; }
QSlider::sub-page:horizontal { background: %(blue)s; border-radius: 2px; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -7px 0; border-radius: 9px; background: #ffffff; border: 1px solid %(sub)s; }
QScrollBar:vertical { width: 10px; background: transparent; }
QScrollBar::handle:vertical { background: %(cardedge)s; border-radius: 4px; margin: 1px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""

def dark_titlebar(win, dark):
    if IS_WIN:
        try:
            v = ctypes.c_int(dark)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(int(win.winId()), 20, ctypes.byref(v), 4)
        except (OSError, AttributeError):
            pass

class SettingsWindow(QWidget):
    def __init__(self, w, api):
        super().__init__(None, Qt.Window | Qt.WindowCloseButtonHint | Qt.WindowMinimizeButtonHint)
        self.w, self.api = w, api
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFont(w.font(14))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.area = QScrollArea(widgetResizable=True, frameShape=QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.area)
        self.pending = {}
        self.save_timer = QTimer(self, interval=120, singleShot=True, timeout=self.flush)
        self.build()
        room = self.screen().availableGeometry()
        self.resize(self.width(), min(self.page.sizeHint().height(), room.height() - 60))
        self.move(room.center().x() - self.width() // 2, room.top() + max(30, (room.height() - self.height()) // 2))

    # --- simpan ---
    def later(self, key, value):
        """Slider: kumpulkan perubahan sebentar supaya file tidak ditulis puluhan kali per detik."""
        self.pending[key] = value
        if not self.save_timer.isActive():
            self.save_timer.start()

    def flush(self):
        ch, self.pending = self.pending, {}
        if ch:
            self.w.apply(ch)

    def closeEvent(self, e):
        self.save_timer.stop()
        self.flush()
        super().closeEvent(e)

    # --- komponen ---
    def section(self, title):
        head = QLabel(tr(title), objectName="head")
        head.setContentsMargins(4, 0, 0, 0)
        self.col.addWidget(head)
        self.col.addSpacing(8)
        box = QFrame(objectName="box")
        self.box = QVBoxLayout(box)
        self.box.setContentsMargins(16, 6, 16, 6)
        self.box.setSpacing(0)
        self.col.addWidget(box)
        self.col.addSpacing(22)

    def line(self):
        f = QFrame(objectName="line")
        f.setFixedHeight(1)
        self.box.addWidget(f)

    def row(self, title, control, note=None):
        if self.box.count():
            self.line()
        h = QHBoxLayout()
        h.setContentsMargins(0, 11, 0, 11)
        h.setSpacing(16)
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(QLabel(tr(title)))
        if note:
            text.addWidget(QLabel(tr(note), objectName="note"))
        h.addLayout(text, 1)
        h.addWidget(control, 0, Qt.AlignVCenter)
        self.box.addLayout(h)

    def segmented(self, options, value, pick):
        f = QFrame(objectName="seg")
        h = QHBoxLayout(f)
        h.setContentsMargins(3, 3, 3, 3)
        h.setSpacing(2)
        group = QButtonGroup(f)
        for val, label in options:
            b = QPushButton(label, objectName="opt", checkable=True, checked=val == value)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=val: pick(v))
            group.addButton(b)
            h.addWidget(b)
        return f

    def slider(self, key, lo, hi, step, value, store):
        f = QWidget()
        h = QHBoxLayout(f)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        s = QSlider(Qt.Horizontal, minimum=lo // step, maximum=hi // step, value=round(value / step))
        s.setFixedWidth(190)
        s.setMinimumHeight(22)
        lab = QLabel(f"{s.value() * step}%", objectName="value")
        lab.setFixedWidth(42)
        lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def change(v):
            lab.setText(f"{v * step}%")
            self.later(key, store(v * step))
        s.valueChanged.connect(change)
        h.addWidget(s)
        h.addWidget(lab)
        return f

    def switch(self, on, toggle, name):
        s = Switch(self.T, on, name)
        s.toggled.connect(toggle)
        return s

    # --- isi ---
    def rebuild(self):
        QTimer.singleShot(0, self.build)        # setelah tombol yang diklik selesai diproses

    def build(self):
        a, w = self.api, self.w
        dark = w.T is a.THEMES["Gelap"]
        self.T = dict(w.T, off="#5a5b60" if dark else "#b9bac1", pick="#55565b" if dark else "#ffffff")
        families = ", ".join(f'"{n}"' for n in w.font(14).families() or [w.font(14).family()])
        self.setStyleSheet("QWidget { font-family: %s; }" % families + QSS % self.T)     # tanpa ini hurufnya berganti saat tema diganti
        self.setWindowTitle(tr("Settings") + " · LimitDial")
        dark_titlebar(self, dark)
        scroll = self.area.verticalScrollBar().value()
        self.page = QWidget(objectName="page")
        self.col = QVBoxLayout(self.page)
        self.col.setContentsMargins(22, 20, 22, 22)
        self.col.setSpacing(0)

        self.section("General")
        self.row("Language", self.segmented([(k, v[0]) for k, v in i18n.LANGS.items()], i18n.current,
                                            lambda v: self.pick({("umum", "bahasa"): v})))
        if IS_WIN:
            self.row("Start with Windows", self.switch(startup_enabled(), set_startup, tr("Start with Windows")))

        tray = a.opt("lainnya", "tray", "logo").lower()
        self.row("Icon near the clock", self.segmented(([] if w.mode == "panggil" else [("off", tr("Off"))]) + list(a.TRAY.items()),
                                                         tray if tray in a.TRAY else "logo" if w.mode == "panggil" else "off",
                                                         lambda v: self.pick({("lainnya", "tray"): v})), "Point at it for details, click to call the widget" if w.mode == "panggil" else "Point at it for details, click for History")

        self.section("Position")
        self.row("Keep the widget", self.segmented([("panggil", tr("Call")), ("depan", tr("In front")), ("desktop", tr("Desktop"))], w.mode,
                                                   lambda v: self.pick({("tampilan", "mode"): v}, True)),
                 {"panggil": "Comes forward when you click or call it", "depan": "Hides during fullscreen games and videos"}.get(
                     w.mode, "Comes forward when you click it"))
        if w.mode == "panggil":
            key = a.opt("tampilan", "pintasan", "m").lower()
            self.row("Shortcut", self.segmented([("off", tr("Off"))] + list(a.KEYS.items()), key if key in a.KEYS else "off",
                                                lambda v: self.pick({("tampilan", "pintasan"): v}, True)),
                     "Used by another app, pick the other one" if key in a.KEYS and not w.hot_ok else "Works in any app")
        if w.mode == "depan":
            self.row("Opacity in front", self.slider(("tampilan", "transparansi_depan"), 30, 100, 5,
                                                     a.num("tampilan", "transparansi_depan", .8, .3, 1) * 100, lambda v: v / 100),
                     "Clear when you point at it")

        self.section("Appearance")
        theme = a.opt("tampilan", "tema", "Otomatis").capitalize()
        self.row("Theme", self.segmented([("Otomatis", tr("Auto")), ("Terang", tr("Light")), ("Gelap", tr("Dark"))],
                                         theme if theme in a.THEMES else "Otomatis",
                                         lambda v: self.pick({("tampilan", "tema"): v})))
        self.row("AI cards", self.segmented([("lengkap", tr("Detailed")), ("ringkas", tr("Simple"))],
                                            "ringkas" if a.simple_ai() else "lengkap", w.ai_view),
                 "Simple shows only the percentage and time left")
        self.row("Size", self.slider(("tampilan", "ukuran"), 60, 200, 5, a.num("tampilan", "ukuran", 100, 60, 200), int),
                 "Shrinks to fit short screens")
        self.row("Opacity", self.slider(("tampilan", "transparansi"), 30, 100, 5,
                                        a.num("tampilan", "transparansi", 1, .3, 1) * 100, lambda v: v / 100))

        self.section("Cards")
        grid = QGridLayout()
        grid.setHorizontalSpacing(36)
        grid.setVerticalSpacing(0)
        self.card_switches = {}
        for i, (k, card) in enumerate(a.CARDS.items()):
            h = QHBoxLayout()
            h.setContentsMargins(0, 9, 0, 9)
            h.addWidget(QLabel(tr(card[0])), 1)
            s = self.switch(a.on(k), lambda v, k=k: w.act(("add:" if v else "hide:") + k), tr(card[0]))
            self.card_switches[k] = s
            h.addWidget(s)
            grid.addLayout(h, i // 2, i % 2)
        self.box.addLayout(grid)
        self.line()
        h = QHBoxLayout()
        h.setContentsMargins(0, 13, 0, 13)
        h.setSpacing(10)
        for text, name, act in (("Arrange cards", "primary", self.arrange), ("Reset layout", "", self.reset)):
            b = QPushButton(tr(text), objectName=name)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(act)
            if text == "Reset layout":
                b.setToolTip(tr("Shows every card in its original place"))
            h.addWidget(b)
        h.addStretch()
        self.box.addLayout(h)

        self.section("Drives")
        grid = QGridLayout()
        grid.setHorizontalSpacing(36)
        grid.setVerticalSpacing(0)
        self.drives = a.list_drives()
        chosen = a.shown_drives(self.drives)
        self.drive_switches = {}
        for i, d in enumerate(self.drives):
            h = QHBoxLayout()
            h.setContentsMargins(0, 9, 0, 9)
            h.setSpacing(10)
            name = d.rstrip("\\") or d
            h.addWidget(QLabel(name))
            h.addWidget(QLabel(self.capacity(d), objectName="note"), 1)
            s = self.drive_switches[d] = self.switch(d in chosen, self.pick_drives, name)
            h.addWidget(s)
            grid.addLayout(h, i // 2, i % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.box.addLayout(grid)
        self.lock_last_drive()

        self.section("Overlay")
        over = w.overlay
        self.row("Show overlay", self.switch(over.enabled(), self.overlay_on, tr("Show overlay")), "Over every app and borderless games")
        if over.enabled():
            key = over.key()
            self.row("Show or hide", self.segmented([("off", tr("Off"))] + list(a.OVER_KEYS.items()), key if key in a.OVER_KEYS else "off",
                                                    lambda v: self.pick({("overlay", "pintasan"): v}, True)),
                     "Used by another app, pick the other one" if key in a.OVER_KEYS and not over.hot_ok else "Works in any app")
            self.row("Corner", self.segmented([(k, tr(v)) for k, v in a.CORNERS.items()], over.corner(),
                                              lambda v: self.pick({("overlay", "posisi"): v})))
            self.row("Overlay size", self.slider(("overlay", "ukuran"), 80, 200, 5, a.num("overlay", "ukuran", 100, 80, 200), int))
            self.row("Background opacity", self.slider(("overlay", "transparansi"), 20, 100, 5,
                                                       a.num("overlay", "transparansi", .7, .2, 1) * 100, lambda v: v / 100), "The numbers stay clear")
            if over.fps_ok:
                self.row("FPS", self.switch(over.fps_on(), lambda v: self.w.apply({("overlay", "fps"): "ya" if v else "tidak"}), "FPS"), "Only in fullscreen")
            else:
                done = a.opt("overlay", "fps_izin", "") == "ya"
                b = QPushButton(tr("Allow"))
                b.setCursor(Qt.PointingHandCursor)
                b.setEnabled(not done and not over.asking)
                b.clicked.connect(lambda: (over.ask(), self.rebuild()))
                self.row("FPS", b, "Sign out of Windows once to finish" if done else "Needs admin approval once, then sign out and in")
            self.line()
            grid = QGridLayout()
            grid.setHorizontalSpacing(36)
            grid.setVerticalSpacing(0)
            self.over_switches = {}
            for i, (k, (name, _)) in enumerate(a.OVER_LINES.items()):
                h = QHBoxLayout()
                h.setContentsMargins(0, 9, 0, 9)
                h.addWidget(QLabel(name), 1)
                s = self.over_switches[k] = self.switch(k in over.shown(), self.pick_lines, name)
                h.addWidget(s)
                grid.addLayout(h, i // 2, i % 2)
            self.box.addLayout(grid)

        self.section("Notifications")
        now = a.opt("notifikasi", "batas", "75, 90")
        self.row("When an AI limit reaches", self.segmented([("off", tr("Off")), ("90", "90%"), ("75, 90", "75% + 90%")], now,
                                                            lambda v: self.pick({("notifikasi", "batas"): v})))
        self.row("When a low limit resets", self.switch(a.opt("notifikasi", "pulih", "ya") == "ya",
                                                        lambda v: self.pick({("notifikasi", "pulih"): "ya" if v else "tidak"}), tr("When a low limit resets")),
                 "Only if it was above 75%")
        b = QPushButton(tr("Send a test"))
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(w.test_alert)
        self.row("Check that Windows shows them", b)

        self.section("Data")
        b = QPushButton(tr("Open"))
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(w.open_history)
        self.row("History", b, "24 hours, 7 days and data used")
        self.row("Refresh PC stats", self.segmented([(n, tr("{0} s", n)) for n in (1, 2, 5, 10)],
                                                    int(a.num("interval", "pc", 2, 1, 60)),
                                                    lambda v: self.pick({("interval", "pc"): v})))
        self.row("Refresh AI limits", self.segmented([(n * 60, tr("{0} min", n)) for n in (5, 10, 15, 30)],
                                                     int(a.num("interval", "ai", 900, 300, 86400)),
                                                     lambda v: self.pick({("interval", "ai"): v})),
                 "Checking too often can get blocked for an hour")
        self.col.addStretch()
        self.area.setWidget(self.page)
        self.page.ensurePolished()
        self.setFixedWidth(max(WIDTH, self.page.minimumSizeHint().width() + 12))     # 12 = ruang scrollbar
        QTimer.singleShot(0, lambda: self.area.verticalScrollBar().setValue(scroll))

    def capacity(self, d):
        try:
            return " ".join(self.api.fmt_size(self.api.psutil.disk_usage(d).total / 2**30))
        except OSError:
            return ""

    def overlay_on(self, on):
        self.pick({("overlay", "aktif"): "ya" if on else "tidak"}, True)

    def pick_lines(self, _):
        self.w.apply({("overlay", "sembunyi"): ", ".join(k for k, s in self.over_switches.items() if not s.isChecked())})

    def pick_drives(self, _):
        on = [d for d, s in self.drive_switches.items() if s.isChecked()]
        self.lock_last_drive()
        self.w.apply({("lainnya", "drives"): "*" if len(on) == len(self.drives) else ", ".join(on)})

    def lock_last_drive(self):
        """Minimal satu drive. Untuk menyembunyikan semuanya, matikan kartu Disk."""
        on = [s for s in self.drive_switches.values() if s.isChecked()]
        for s in self.drive_switches.values():
            s.setEnabled(len(on) > 1 or s not in on)

    def pick(self, change, rebuild=False):
        before = (i18n.current, self.w.T)
        self.w.apply(change)
        if rebuild or before != (i18n.current, self.w.T):
            self.rebuild()

    def sync_cards(self):
        """Kartu ditutup/dimunculkan dari widget: samakan sakelarnya."""
        for k, s in self.card_switches.items():
            if s.isChecked() != self.api.on(k):
                s.blockSignals(True)
                s.setChecked(self.api.on(k))
                s.go(s.isChecked())
                s.blockSignals(False)

    def arrange(self):
        self.close()
        self.w.set_edit(True)

    def reset(self):
        self.w.act("reset")
