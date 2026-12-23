"""Hubungan dengan jendela lain di Windows: deteksi layar penuh, klik di luar widget, dan pintasan keyboard."""
import ctypes, logging, os, threading

from PySide6.QtCore import QObject, Signal

log = logging.getLogger("widget")
IS_WIN = os.name == "nt"
SHELL = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow", "TopLevelWindowForXamlIsland",
         "XamlExplorerHostIslandWindow", "ForegroundStaging", "#32769")      # tampilan Alt+Tab dan desktop juga menutupi layar
KEYS = {"m": "Ctrl+Alt+M", "w": "Ctrl+Alt+W"}

if IS_WIN:
    from ctypes import wintypes as wt
    u32, k32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

    for fn, res, args in ((u32.GetForegroundWindow, wt.HWND, []), (u32.GetWindowRect, wt.BOOL, [wt.HWND, ctypes.POINTER(wt.RECT)]),
                          (u32.MonitorFromWindow, wt.HANDLE, [wt.HWND, wt.DWORD]),
                          (u32.GetMonitorInfoW, wt.BOOL, [wt.HANDLE, ctypes.POINTER(MONITORINFO)]),
                          (u32.GetWindowLongW, wt.LONG, [wt.HWND, ctypes.c_int]), (u32.GetAsyncKeyState, ctypes.c_short, [ctypes.c_int]),
                          (u32.GetClassNameW, ctypes.c_int, [wt.HWND, wt.LPWSTR, ctypes.c_int]),
                          (u32.GetWindowThreadProcessId, wt.DWORD, [wt.HWND, ctypes.POINTER(wt.DWORD)]),
                          (u32.RegisterHotKey, wt.BOOL, [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]),
                          (u32.UnregisterHotKey, wt.BOOL, [wt.HWND, ctypes.c_int]),
                          (u32.GetMessageW, ctypes.c_int, [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]),
                          (u32.PostThreadMessageW, wt.BOOL, [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]),
                          (u32.SetWindowPos, wt.BOOL, [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT]),
                          (u32.GetCursorPos, wt.BOOL, [ctypes.POINTER(wt.POINT)]), (u32.WindowFromPoint, wt.HWND, [wt.POINT]),
                          (k32.GetCurrentThreadId, wt.DWORD, [])):
        fn.restype, fn.argtypes = res, args

def foreground():
    """Jendela aplikasi lain yang sedang aktif, atau 0 (widget ini sendiri, desktop, dan taskbar tidak dihitung)."""
    if not IS_WIN:
        return 0
    h = u32.GetForegroundWindow()
    if not h:
        return 0
    pid, name = wt.DWORD(), ctypes.create_unicode_buffer(64)
    u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    u32.GetClassNameW(h, name, 64)
    return 0 if pid.value == os.getpid() or name.value in SHELL else h

def pid_of(h):
    pid = wt.DWORD()
    u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value

def place(hwnd, front):
    """Urutan jendela langsung lewat Windows: -1 selalu di atas, -2 lepas dari selalu di atas, 1 paling bawah.
    front=None: hanya lepas dari selalu di atas, tetap di tempatnya."""
    if IS_WIN:
        for after in (-1,) if front else (-2,) if front is None else (-2, 1):
            u32.SetWindowPos(hwnd, after, 0, 0, 0, 0, 0x13)     # tanpa pindah, ubah ukuran, atau mengambil fokus

def ours():
    """True kalau mouse berada di atas jendela milik aplikasi ini: widget, Settings, History, atau menunya."""
    if not IS_WIN:
        return False
    pt, pid = wt.POINT(), wt.DWORD()
    u32.GetCursorPos(ctypes.byref(pt))
    u32.GetWindowThreadProcessId(u32.WindowFromPoint(pt), ctypes.byref(pid))
    return pid.value == os.getpid()

def clicked():
    """True kalau tombol mouse ditekan sejak pemeriksaan sebelumnya, di aplikasi mana pun."""
    return IS_WIN and any([u32.GetAsyncKeyState(b) & 0x8001 for b in (1, 2)])

def fullscreen_at(hwnd=None):
    """Kotak monitor (kiri, atas, kanan, bawah) yang sedang dipenuhi game/video, atau None. hwnd: hanya di monitor jendela itu."""
    h = foreground()
    if not h:
        return None
    mon, r, info = u32.MonitorFromWindow(h, 2), wt.RECT(), MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO)) if IS_WIN else None
    if hwnd and mon != u32.MonitorFromWindow(hwnd, 2) or not u32.GetWindowRect(h, ctypes.byref(r)) or not u32.GetMonitorInfoW(mon, ctypes.byref(info)):
        return None
    m = info.rcMonitor
    covers = r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    caption = u32.GetWindowLongW(h, -16) & 0xC00000 == 0xC00000     # jendela maximize biasa masih punya judul
    return (m.left, m.top, m.right, m.bottom) if covers and not caption else None

class Hotkey(QObject):
    """Satu pintasan keyboard yang berlaku di semua aplikasi."""
    pressed = Signal()
    state = Signal(bool)                # berhasil didaftarkan atau sudah dipakai aplikasi lain

    def __init__(self, parent, keys=KEYS):
        super().__init__(parent)
        self.keys = keys
        self.key, self.thread, self.tid = "", None, None

    def set(self, key):
        key = key if key in self.keys else ""
        if key == self.key or not IS_WIN:
            return
        self.key = key
        if self.thread:
            self.ready.wait(1)
            u32.PostThreadMessageW(self.tid, 0x12, 0, 0)        # WM_QUIT
            self.thread.join(1)
            self.thread = None
        if key:
            self.ready = threading.Event()
            self.thread = threading.Thread(target=self.listen, args=(key,), daemon=True)
            self.thread.start()

    def listen(self, key):
        msg = wt.MSG()
        self.tid = k32.GetCurrentThreadId()
        u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)      # membuat antrean pesan sebelum WM_QUIT bisa dikirim
        ok = bool(u32.RegisterHotKey(None, 1, 0x4003, ord(key.upper())))    # Ctrl+Alt, tanpa pengulangan
        self.ready.set()
        self.state.emit(ok)
        if not ok:
            log.warning("pintasan %s sudah dipakai aplikasi lain", self.keys[key])
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x312:
                self.pressed.emit()
        if ok:
            u32.UnregisterHotKey(None, 1)
