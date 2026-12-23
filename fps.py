"""FPS game yang sedang aktif, dibaca PresentMon (Intel) dari catatan kejadian Windows. Tidak menyentuh proses game."""
import collections, ctypes, logging, os, re, subprocess, threading, time

log = logging.getLogger("widget")
IS_WIN = os.name == "nt"
EXE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "PresentMon.exe")
SESSION = ["--session_name", "LimitDialFPS"]
GROUP = "S-1-5-32-559"                  # Performance Log Users: boleh membaca catatan kejadian tanpa admin
HIDE = 0x08000000

def allowed():
    """Berlaku sejak masuk Windows: anggota baru grup itu baru terhitung setelah keluar lalu masuk lagi."""
    if not IS_WIN:
        return False
    adv, k32 = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32")
    adv.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    adv.CheckTokenMembership.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    sid, member = ctypes.c_void_p(), ctypes.c_int(0)
    if adv.ConvertStringSidToSidW(GROUP, ctypes.byref(sid)):
        adv.CheckTokenMembership(None, sid, ctypes.byref(member))
        k32.LocalFree(sid)
    return bool(member.value or ctypes.windll.shell32.IsUserAnAdmin())

def grant():
    """Minta persetujuan admin sekali untuk memasukkan pengguna ini ke grup di atas. -> berhasil"""
    out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, stdin=subprocess.DEVNULL, timeout=20, creationflags=HIDE)
    user = re.search(rb"S-1-[\d-]+", out.stdout)
    if not user:
        return False
    add = (f"try {{ Add-LocalGroupMember -SID '{GROUP}' -Member '{user[0].decode()}' -ErrorAction Stop }} "
           "catch { if ($_.FullyQualifiedErrorId -notlike 'MemberExists*') { exit 1 } }")
    ask = ("try { $p = Start-Process powershell -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList "
           f"'-NoProfile','-NonInteractive','-Command',\"{add.replace('$', '`$')}\"; exit $p.ExitCode }} catch {{ exit 1 }}")
    p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ask], capture_output=True, stdin=subprocess.DEVNULL, creationflags=HIDE)
    return p.returncode == 0

def rate(times):
    """FPS rata-rata satu detik terakhir dari jarak antar frame (ms), terbaru di belakang."""
    total = n = 0
    for ms in reversed(times):
        if total >= 1000:
            break
        total, n = total + ms, n + 1
    return 1000 * n / total if total > 0 else None

class Meter:
    """Menjalankan PresentMon hanya selama ada game yang diukur."""
    def __init__(self):
        self.pid, self.proc, self.retry = None, None, 0
        self.lock, self.chains, self.last = threading.Lock(), {}, 0

    def watch(self, pid):
        dead = self.proc is not None and self.proc.poll() is not None
        if pid == self.pid and not dead:
            return
        if pid == self.pid and time.monotonic() < self.retry:       # berhenti sendiri: jangan dicoba terus-menerus
            return
        self.stop()
        self.pid = pid
        if not pid or not os.path.exists(EXE):
            return
        self.retry = time.monotonic() + 30
        try:
            self.proc = subprocess.Popen([EXE, "--process_id", str(pid), "--output_stdout", "--no_console_stats", "--no_track_gpu", "--no_track_input",
                                          "--no_track_display", "--stop_existing_session", "--terminate_on_proc_exit", *SESSION],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=HIDE if IS_WIN else 0)
        except OSError:
            log.exception("PresentMon tidak bisa dijalankan")
            return
        for target in (self.read, self.errors):
            threading.Thread(target=target, args=(self.proc,), daemon=True).start()

    def read(self, proc):
        head = None
        for raw in proc.stdout:
            row = raw.decode("utf-8", "replace").strip().split(",")
            if head is None:
                if "MsBetweenPresents" in row:
                    head = row.index("SwapChainAddress") - len(row), row.index("MsBetweenPresents") - len(row)     # dari belakang: nama game bisa memuat koma
                continue
            try:
                chain, ms = row[head[0]], float(row[head[1]])
            except (IndexError, ValueError):
                continue
            with self.lock:
                if proc is self.proc and ms > 0:
                    self.chains.setdefault(chain, collections.deque(maxlen=1000)).append((time.monotonic(), ms))
                    self.last = time.monotonic()

    def errors(self, proc):
        text = proc.stderr.read().decode("utf-8", "replace").strip()
        if text and proc is self.proc:
            log.warning("PresentMon: %s", text[:400])

    def value(self):
        """-> FPS; 0 kalau gamenya sedang tidak menggambar; None kalau belum pernah ada data."""
        with self.lock:
            now = time.monotonic()
            live = [[ms for _, ms in d] for d in self.chains.values() if now - d[-1][0] < 3]
            return max((rate(d) for d in live), default=0 if self.last else None)

    def stop(self):
        proc, self.proc = self.proc, None
        with self.lock:
            self.chains, self.last = {}, 0
        self.pid = None
        if proc and proc.poll() is None:
            threading.Thread(target=self.close, args=(proc,)).start()

    def close(self, proc):
        """Sesi catatan Windows tidak ikut berhenti kalau prosesnya dimatikan paksa, jadi diminta berhenti dulu."""
        try:
            subprocess.run([EXE, "--terminate_existing_session", *SESSION], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, creationflags=HIDE if IS_WIN else 0)
            proc.wait(3)
        except (OSError, subprocess.SubprocessError):
            proc.kill()
