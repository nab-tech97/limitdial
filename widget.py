"""Widget monitor PC + limit AI (Claude, Codex/ChatGPT, Gemini) untuk Windows.
Dibangun menjadi LimitDial-Setup.exe oleh build/build.sh.
"""
import configparser, ctypes, json, logging, math, os, platform, re, shutil, socket, subprocess, sys
import threading, time, urllib.error, urllib.request
from collections import deque
from datetime import datetime, timezone

import psutil
from shiboken6 import isValid
from PySide6.QtCore import QLocale, QLockFile, QPointF, QRectF, Qt, QTime, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QCursor, QDesktopServices, QFont, QFontMetricsF, QIcon, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

import i18n
from history import History, HistoryWindow, fmt_data, fmt_speed
from i18n import tr
from layer import KEYS, Hotkey, clicked, foreground, fullscreen_at, ours, place
from overlay import CORNERS, KEYS as OVER_KEYS, LINES as OVER_LINES, Overlay     # noqa: F401 (dipakai Settings)
from settings import SettingsWindow

DIR = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
IS_WIN = os.name == "nt"
# pengaturan disimpan di profil pengguna, supaya tetap ada saat aplikasi diperbarui
DATA = os.path.join(os.environ.get("APPDATA", HOME), "LimitDial") if IS_WIN else os.path.join(HOME, ".limitdial")
CFG_PATH = os.path.join(DATA, "config.ini")
WAKE_PATH = os.path.join(DATA, "open-settings")
QUIT_PATH = os.path.join(DATA, "quit")
ALERT_PATH = os.path.join(DATA, "alerts.json")
HIST_PATH = os.path.join(DATA, "history.json")
VERSION = "0.8.3"
log = logging.getLogger("widget")

# ---------- pengaturan ----------
cfg = configparser.ConfigParser(interpolation=None)

def load_cfg():
    global cfg
    c = configparser.ConfigParser(interpolation=None)
    c.read(CFG_PATH, encoding="utf-8-sig")
    cfg = c
    i18n.set_lang(opt("umum", "bahasa", "en").lower())

def opt(sec, key, default):
    return cfg.get(sec, key, fallback=default).strip()

def num(sec, key, default, lo, hi):
    try:
        return min(hi, max(lo, float(opt(sec, key, str(default)).replace(",", "."))))
    except ValueError:
        return default

def migrate():
    """v4.2 mencatat tinggi standar lama (16) kartu limit; dilepas agar baris baru di v4.3 kelihatan.
    v0.6.3: kartu Gemini yang tadinya hanya tombol (5) meninggi sendiri kalau limitnya terbaca."""
    ver = opt("umum", "versi", "")
    if not os.path.exists(CFG_PATH) or ver == "0.6.3":
        return
    ch = {("umum", "versi"): "0.6.3"}
    for p in ("panel1", "panel2"):
        old = opt("susunan", p, "")
        new = re.sub(r"\bgemini:(\d)x5\b", r"gemini:\1", old)
        if not ver:
            new = re.sub(r"\b((?:claude|codex):\d)x16\b", r"\1", new)
        if new != old:
            ch[("susunan", p)] = new
    save_cfg(ch)
    load_cfg()

def simple_ai():
    return opt("tampilan", "kartu_ai", "lengkap").lower() == "ringkas"

def on(key):
    return opt("tampil", key, "ya").lower() in ("ya", "yes", "true", "1", "on")

def save_cfg(changes):
    """changes = {(bagian, kunci): nilai}. Hanya baris terkait yang diganti, komentar tetap utuh."""
    try:
        try:
            with open(CFG_PATH, encoding="utf-8-sig") as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            os.makedirs(os.path.dirname(CFG_PATH), exist_ok=True)
            lines = ["; LimitDial. Change these from the Settings window."]
        for (sec, key), val in changes.items():
            new = f"{key} = {val}"
            start = next((i for i, l in enumerate(lines) if l.strip().lower() == f"[{sec}]"), None)
            if start is None:
                lines += ["", f"[{sec}]", new]
                continue
            end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
            for i in range(start + 1, end):
                if re.match(rf"\s*{re.escape(key)}\s*[=:]", lines[i], re.I):
                    lines[i] = new
                    break
            else:
                while end > start + 1 and not lines[end - 1].strip():
                    end -= 1
                lines.insert(end, new)
        tmp = CFG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, CFG_PATH)
    except OSError:
        log.exception("gagal menyimpan pengaturan")

# ---------- tema ----------
THEMES = {
    "Gelap": dict(shell0="#30343a", shell1="#25272b", edge="#4a4e55", panel="#17181a", card0="#38393c",
                  card1="#2d2e31", cardedge="#48494d", fg="#f5f5f7", sub="#b6b6be", track="#161719",
                  chip="#47484c", circle="#3f4349", circle2="#141517", dot="#1a1b1d", blue="#0a84ff",
                  green="#1fd13a", orange="#ff9f0a", cyan="#35cfdc", red="#ff453a",
                  dial1="#5b74f0", dial2="#bb62e0", dialoff="#4a4b4f", onblue="#ffffff", shadow=90),
    "Terang": dict(shell0="#fafafb", shell1="#eeeef1", edge="#c9c9cf", panel="#dcdde2", card0="#ffffff",
                   card1="#f7f7f9", cardedge="#cfcfd5", fg="#1c1c1f", sub="#4f4f57", track="#dadbe0",
                   chip="#e6e7eb", circle="#dfe0e5", circle2="#2b2d31", dot="#e2e3e8", blue="#0a74e6",
                   green="#1fa83a", orange="#e07f00", cyan="#0f9fb0", red="#d92d22",
                   dial1="#3f58d8", dial2="#9a3fc4", dialoff="#cdced4", onblue="#ffffff", shadow=45),
}

def theme_name():
    t = opt("tampilan", "tema", "Otomatis").capitalize()
    if t in THEMES:
        return t
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                return "Terang" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "Gelap"
        except OSError:
            pass
    return "Gelap"

def os_name():
    if IS_WIN:
        build = sys.getwindowsversion().build
        return f"Windows {'11' if build >= 22000 else '10'}  ·  build {build}"
    return f"{platform.system()} {platform.release()}"

# ---------- data PC ----------
def gpu_stats():
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
            creationflags=0x08000000 if IS_WIN else 0).stdout.strip().splitlines()[0]
        load, used, total, temp = (float(v) for v in out.split(","))
        return dict(load=load, used=used / 1024, total=total / 1024, temp=temp)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None

def list_drives():
    """Semua drive yang bisa menyimpan data (internal dan USB). DVD dan drive jaringan dilewati."""
    out = []
    for p in psutil.disk_partitions():
        if not (IS_WIN and re.search("cdrom|remote", p.opts)) and p.mountpoint not in out:
            out.append(p.mountpoint)
    return out

def shown_drives(have):
    """Pilihan pengguna. Kosong atau * = semua, termasuk drive yang baru dicolok."""
    want = [x.strip().lower() for x in opt("lainnya", "drives", "*").split(",") if x.strip()]
    return [d for d in have if d.lower() in want] if want and "*" not in want else have

def fmt_size(gb):
    return (f"{gb / 1024:.2f}", "TB") if gb >= 1000 else (f"{gb:.0f}", "GB")

_disk = {"t": -99, "key": None, "val": []}

def disk_stats():
    """Dibaca tiap 30 detik saja supaya HDD yang sedang tidur tidak terus dibangunkan."""
    key = opt("lainnya", "drives", "*")
    if time.monotonic() - _disk["t"] < 30 and key == _disk["key"]:
        return _disk["val"]
    out = []
    for path in shown_drives(list_drives()):
        try:
            du = psutil.disk_usage(path)
            out.append(dict(pct=du.percent, free=du.free / 2**30, total=du.total / 2**30, name=path.rstrip("\\") or path))
        except OSError:
            pass
    _disk.update(t=time.monotonic(), key=key, val=out)
    return out

def net_delta(old, new, nic):
    """Byte (unggah, unduh) sejak sampel sebelumnya, hanya dari adaptor yang dipakai ke internet:
    menjumlah semua adaptor menghitung dobel kalau ada VPN atau adaptor virtual."""
    names = [nic] if nic in new else [n for n in new if not re.match(r"lo$|loopback", n, re.I)]
    pairs = [(old[n], new[n]) for n in names if n in old]
    return (sum(max(0, b.bytes_sent - a.bytes_sent) for a, b in pairs),
            sum(max(0, b.bytes_recv - a.bytes_recv) for a, b in pairs))

def pc_stats(prev, nic=None):
    """prev = (waktu, net_io per adaptor) dari sampel sebelumnya."""
    vm = psutil.virtual_memory()
    d = dict(cpu=psutil.cpu_percent(), ram=dict(pct=vm.percent, free=vm.available / 2**30,
             used=(vm.total - vm.available) / 2**30, total=vm.total / 2**30))
    d["gpu"] = gpu_stats() if on("gpu") or opt("lainnya", "tray", "logo") == "gpu" else None
    d["disk"] = disk_stats() if on("disk") else []
    now, io = time.monotonic(), psutil.net_io_counters(pernic=True)
    dt = max(now - prev[0], 0.1)
    up, down = net_delta(prev[1], io, nic)
    d["net"] = dict(up=up * 8 / dt / 1e6, down=down * 8 / dt / 1e6, bytes=(up, down))
    return d, (now, io)

# ---------- jenis & nama jaringan ----------
PS_NET = """[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='SilentlyContinue'
$i=(Get-NetIPAddress -IPAddress '%s' | Select-Object -First 1).InterfaceIndex
$a=Get-NetAdapter -InterfaceIndex $i; $c=Get-NetConnectionProfile -InterfaceIndex $i | Select-Object -First 1
@{medium=[int]$a.NdisPhysicalMedium; virtual=[bool]$a.Virtual; speed=[string]$a.LinkSpeed; name=[string]$c.Name}|ConvertTo-Json -Compress"""

def local_ip():
    """IP adaptor yang dipakai ke internet. connect() pada UDP tidak mengirim data apa pun."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as k:
        try:
            k.connect(("8.8.8.8", 53))
            return k.getsockname()[0]
        except OSError:
            return None

def net_key():
    """Berubah kalau adaptor, IP, atau kecepatan sambungan berubah."""
    ip = local_ip()
    if not ip:
        return None
    nic = next((n for n, a in psutil.net_if_addrs().items() if any(x.address == ip for x in a)), "")
    st = psutil.net_if_stats().get(nic)
    return ip, nic, st.speed if st else 0

def net_kind(medium, virtual, nic):
    if medium in (1, 9):
        return "Wi-Fi"
    if medium == 8:
        return "Cellular"
    if medium == 10:
        return "Bluetooth"
    if (virtual and medium != 14) or re.search(r"vpn|wireguard|tailscale|warp|tun|tap", nic, re.I):
        return "VPN"
    if medium == 14:
        return "Ethernet"
    if re.search(r"wi-?fi|wlan|wireless|^wl", nic, re.I):
        return "Wi-Fi"
    return "Ethernet" if re.search(r"ethernet|^e(th|n)", nic, re.I) else "Other"

def net_info(key):
    if key is None:
        return dict(kind="Offline", name="", speed="")
    ip, nic, mbps = key
    j = {}
    if IS_WIN:
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_NET % ip],
                                 capture_output=True, timeout=20, creationflags=0x08000000).stdout
            j = json.loads(out.decode("utf-8", "replace"))
        except (OSError, ValueError, subprocess.SubprocessError):
            log.warning("nama jaringan tidak terbaca dari PowerShell")
    speed = j.get("speed") or (f"{mbps / 1000:g} Gbps" if mbps >= 1000 else f"{mbps} Mbps" if mbps else "")
    return dict(kind=net_kind(j.get("medium"), j.get("virtual"), nic), name=j.get("name") or nic, speed=speed)

# ---------- data AI (endpoint tidak resmi, bisa berubah sewaktu-waktu) ----------
def http_json(url, headers):
    req = urllib.request.Request(url, headers={"User-Agent": "limitdial", **headers})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)

def read_json(*parts):
    with open(os.path.join(HOME, *parts), encoding="utf-8") as f:
        return json.load(f)

# jendela limit: 5 (jam), "week", atau nama model yang punya limit mingguan sendiri
def window_label(kind):
    return tr("Weekly") if kind == "week" else tr("{0} hours", kind) if isinstance(kind, int) else tr("{0}, weekly", kind[:1].upper() + kind[1:])

def limit_name(kind):
    return (tr("Weekly limit") if kind == "week" else tr("{0}-hour limit", kind) if isinstance(kind, int)
            else tr("{0} weekly limit", kind))

def window_span(kind):
    return kind * 3600 if isinstance(kind, int) else 7 * 86400

DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

def fmt_at(at, bare=False):
    """Jam pasti menurut format jam Windows; ditambah nama hari kalau bukan hari ini."""
    t = datetime.fromtimestamp(at)
    clock = QLocale.system().toString(QTime(t.hour, t.minute), QLocale.ShortFormat)
    return clock if bare or t.date() == datetime.now().date() else f"{tr(DAYS[t.weekday()])} {clock}"

def pace(kind, pct, reset, now=None):
    """Perkiraan dari laju rata-rata sejak jendela dimulai. -> (bagian waktu yang sudah lewat, warna, teks, teks pendek)"""
    now = now or time.time()
    span = window_span(kind)
    gone = min(span, max(0, span - (reset - now)))
    if pct >= 100:
        return gone / span, "red", tr("Limit reached"), tr("Limit reached")
    if pct <= 0:
        return gone / span, None, tr("Not used yet"), tr("Not used yet")
    if gone < span * .05 or (pct < 10 and gone < span * .2):
        return gone / span, None, tr("Estimating…"), "…"
    left = (100 - pct) * gone / pct if pct else span
    if now + left < reset:
        return gone / span, "orange", tr("Runs out around {0}", fmt_at(now + left)), tr("Out {0}", fmt_at(now + left))
    return gone / span, "green", tr("Enough until reset"), tr("Enough")

def fmt_until(at):
    s = int(at - time.time())
    if s < 60:
        return tr("any moment")
    d, r = divmod(s, 86400)
    h, m = divmod(r // 60, 60)
    return tr("{0} d {1} h", d, h) if d else tr("{0} h {1} min", h, m) if h else tr("{0} min", m)

def secs_until(iso):
    try:
        return (datetime.fromisoformat(iso.replace("Z", "+00:00")) - datetime.now(timezone.utc)).total_seconds()
    except (AttributeError, ValueError, TypeError):
        return None

_hold = {}          # server meminta berhenti dulu: alamat -> boleh dicoba lagi kapan

def fetch(url, headers, relogin):
    """-> (json, pesan, sementara?)"""
    busy = "Too many requests, try later"
    if time.time() < _hold.get(url, 0):
        return None, busy, True
    try:
        return http_json(url, headers), None, False
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return None, relogin, False
        if e.code == 429:                   # patuhi Retry-After; memaksa malah memperpanjang blokir
            wait = e.headers.get("Retry-After", "") if e.headers else ""
            _hold[url] = time.time() + (min(7200, max(60, int(wait))) if wait.isdigit() else 900)
            return None, busy, True
        return None, "Server error", True
    except (OSError, ValueError):
        return None, "Can't connect", True

def plan_name(raw, tier=""):
    """Nama paket dari data akun: 'plus' -> Plus, 'max' + 'default_claude_max_20x' -> Max 20x. Bentuk yang tak dikenal tidak ditampilkan."""
    raw = str(raw or "").strip().lower()
    s = ("Business" if "business" in raw else "Enterprise" if "enterprise" in raw
         else {"prolite": "Pro Lite", "edu": "Edu"}.get(raw, raw.replace("_", " ").title()))
    times = re.search(r"_(\d+x)$", str(tier or "")) if raw == "max" else None
    s += f" {times[1]}" if times else ""
    return s if s and len(s) <= 12 and s != "Unknown" else None

def result(windows=(), msg=None, temp=False, plan=None):
    # reset disimpan sebagai jam pasti, supaya hitung mundurnya terus berjalan
    windows = [(label, pct, None if secs is None else time.time() + secs) for label, pct, secs in windows]
    return dict(windows=windows, msg=msg or (None if windows else "No limit data"), temp=temp, stale=False, plan=plan)

def claude_usage():
    try:
        login = read_json(".claude", ".credentials.json")["claudeAiOauth"]
        tok = login["accessToken"]
    except (OSError, ValueError, KeyError, TypeError):
        return result(msg="Not signed in to Claude Code")
    j, msg, temp = fetch("https://api.anthropic.com/api/oauth/usage",
                         {"Authorization": f"Bearer {tok}", "anthropic-beta": "oauth-2025-04-20"},
                         "Open Claude Code once")
    if msg:
        return result(msg=msg, temp=temp)
    listed = [x for x in j.get("limits") or [] if isinstance(x, dict) and x.get("percent") is not None]
    rows = []
    for k, kind, label in (("five_hour", "session", 5), ("seven_day", "weekly_all", "week")):
        old = j.get(k) or {}
        new = next((x for x in listed if x.get("kind") == kind), {})
        pct = old["utilization"] if old.get("utilization") is not None else new.get("percent")
        if pct is not None:
            rows.append((label, float(pct), secs_until(old.get("resets_at") or new.get("resets_at"))))
    models = {}
    for x in listed:
        name = ((x.get("scope") or {}).get("model") or {}).get("display_name")
        if x.get("kind") == "weekly_scoped" and name:
            models.setdefault(str(name), (float(x["percent"]), secs_until(x.get("resets_at"))))
    for k, name in (("seven_day_opus", "Opus"), ("seven_day_sonnet", "Sonnet")):       # bentuk lama
        old = j.get(k) or {}
        if old.get("utilization") is not None and not any(m.startswith(name) for m in models):
            models[name] = (float(old["utilization"]), secs_until(old.get("resets_at")))
    return result(rows + [(name, *v) for name, v in models.items()],
                  plan=plan_name(login.get("subscriptionType"), login.get("rateLimitTier")))

def codex_usage():
    try:
        t = read_json(".codex", "auth.json")["tokens"]
        h = {"Authorization": f"Bearer {t['access_token']}"}
    except (OSError, ValueError, KeyError, TypeError):
        return result(msg="Not signed in to Codex")
    if t.get("account_id"):
        h["ChatGPT-Account-Id"] = t["account_id"]
    j, msg, temp = fetch("https://chatgpt.com/backend-api/wham/usage", h, "Open Codex once")
    if msg:
        return result(msg=msg, temp=temp)
    def windows(limit):
        for k, fallback in (("primary_window", 5), ("secondary_window", "week")):
            w = (limit or {}).get(k) or {}
            if w.get("used_percent") is not None:
                span = w.get("limit_window_seconds")
                label = fallback if not span else ("week" if span >= 6 * 86400 else max(1, round(span / 3600)))
                yield label, float(w["used_percent"]), w.get("reset_after_seconds")
    rows = list(windows(j.get("rate_limit")))
    for x in j.get("additional_rate_limits") or []:     # model dengan jatah sendiri: tampilkan limit mingguannya
        name = isinstance(x, dict) and (x.get("limit_name") or x.get("metered_feature"))
        if name:
            rows += [(re.sub(r"(?i)^gpt[-\s]*[\d.]+\s*", "", str(name).replace("-", " ")) or str(name), pct, secs) for label, pct, secs in windows(x.get("rate_limit")) if label == "week"]
    return result(rows, plan=plan_name(j.get("plan_type")))

AGY_ROW = re.compile(r"^(.+?)(?:\t|\s{2,})(Weekly|Five Hour) Limit Remaining\s+([\d.]+)%(?:[ \t]+(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?)\s*(\S*))?", re.M)

def agy_left(at):
    """Detik sampai reset; None kalau belum ada (CLI menulis tahun 1970)."""
    secs = at.timestamp() - time.time()
    return secs if secs > 0 else None

def parse_agy(text):
    """Keluaran 'agy usage --json' -> {kelompok model: [(jendela, % terpakai, detik ke reset)]}. Teks biasa juga
    diterima: kolomnya dipisah tab saat dibaca program, tapi dirapikan dengan spasi di terminal."""
    groups = {}
    try:
        for g in json.loads(text)["command"]["data"]["groups"]:
            groups[g["name"]] = rows = []
            for b in g.get("buckets") or []:
                label, left = {"5h": 5, "weekly": "week"}.get(b.get("window")), b.get("remaining_fraction")
                if label and left is not None:
                    at = b.get("reset_time")
                    rows.append((label, 100 - 100 * float(left), agy_left(datetime.fromisoformat(at)) if at else None))
    except ValueError:                                      # bukan JSON
        for name, span, left, at, zone in AGY_ROW.findall(text):
            secs = None
            if at:
                try:
                    secs = agy_left(datetime.fromisoformat(at + zone))
                except ValueError:                          # zona waktu berupa nama: anggap jam lokal
                    secs = agy_left(datetime.fromisoformat(at))
            groups.setdefault(name, []).append((5 if span == "Five Hour" else "week", 100 - float(left), secs))
    return {k: sorted(v, key=lambda w: w[0] == "week") for k, v in groups.items()}

def find_agy():
    # PATH milik widget bisa lebih lama daripada pemasangan CLI, jadi lokasi standarnya ikut diperiksa
    path = os.path.join(os.environ.get("LOCALAPPDATA", ""), "agy", "bin", "agy.exe")
    return shutil.which("agy") or (path if os.path.isfile(path) else None)

def gemini_usage():
    """Limit Antigravity dari perintah resmi CLI-nya. Login tetap urusan CLI; None = CLI tidak terpasang."""
    exe = find_agy()
    if not exe:
        return None
    if time.time() < _hold.get("agy", 0):
        return result(msg="Can't read agy usage")
    try:
        p = subprocess.run([exe, "usage", "--json"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60, cwd=DATA if os.path.isdir(DATA) else None,
                           env={**os.environ, "AGY_CLI_DISABLE_AUTO_UPDATE": "true"}, creationflags=0x08000000 if IS_WIN else 0)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("agy usage gagal: %s", type(e).__name__)
        return result(msg="Can't connect", temp=True)
    try:
        groups = parse_agy(p.stdout.decode("utf-8", "replace"))
    except (KeyError, TypeError, AttributeError):
        groups = {}
    rows = next((v for k, v in groups.items() if "gemini" in k.lower()), None)
    if rows is None:                                        # belum login, atau format CLI berubah
        log.warning("agy usage tidak terbaca (kode %s, %d huruf)", p.returncode, len(p.stdout))
        _hold["agy"] = time.time() + 900
        return result(msg="Can't read agy usage")
    return result(rows)

def safe(fn):
    try:
        return fn()
    except Exception:           # format endpoint berubah: jangan sampai widget mati
        log.exception("gagal membaca limit")
        return result(msg="Data format changed")

# ---------- ikon angka di dekat jam ----------
TRAY = {"logo": "Logo", "cpu": "CPU", "gpu": "GPU", "ram": "RAM", "claude": "Claude"}

def tray_number(val):
    """Angka di atas kotak berwarna, supaya terbaca di taskbar terang maupun gelap."""
    s = "–" if val is None else str(min(100, round(val)))
    col = "#5a5b60" if val is None or val < 60 else "#b85c00" if val < 85 else "#c9281e"
    icon = QIcon()
    for n in (16, 20, 24, 32, 48):          # digambar per ukuran: mengecilkan gambar besar membuat angka 16 px buram
        pm = QPixmap(n, n)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(col))
        p.drawRoundedRect(QRectF(0, 0, n, n), n * .2, n * .2)
        f = QFont("Segoe UI" if IS_WIN else "Inter")
        f.setWeight(QFont.Bold)
        f.setPixelSize(round(n * (.74 if len(s) < 3 else .54)))
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        b = QFontMetricsF(f).tightBoundingRect(s)
        p.drawText(QPointF((n - b.width()) / 2 - b.x(), (n - b.height()) / 2 - b.y()), s)
        p.end()
        icon.addPixmap(pm)
    return icon

def tray_tip(pc, ai):
    """Isi yang muncul saat ikon di-hover. Windows membatasi 127 huruf, jadi yang kurang penting dibuang dulu."""
    gpu, ram, net = pc.get("gpu"), pc.get("ram"), pc.get("net")
    def lines(reset, week, speed):
        for k, d in ai.items():
            if d["windows"] and k != "gemini":              # 127 huruf tidak cukup untuk tiga AI
                kind, pct, at = d["windows"][0]
                more = next((w for w in d["windows"][1:] if w[0] == "week"), None) if week else None
                yield " · ".join([f"{CARDS[k][0]} {pct:.0f}%"] + ([tr("week {0}%", round(more[1]))] if more else [])
                                 + ([tr("resets {0}", fmt_at(at))] if reset and at else []))
        if "cpu" in pc:
            yield f"CPU {pc['cpu']:.0f}%" + (f" · RAM {ram['pct']:.0f}%" if ram else "")
        if gpu:
            yield f"GPU {gpu['load']:.0f}% · {gpu['temp']:.0f}°C"
        if net and speed:
            yield f"↓ {fmt_speed(net['down'])} ↑ {fmt_speed(net['up'])} Mbps"
    for keep in ((1, 1, 1), (1, 1, 0), (0, 1, 1), (0, 1, 0), (0, 0, 0)):
        tip = "\n".join(lines(*keep))
        if len(tip) <= 127:
            break
    return tip or "LimitDial"

LOW = 75                        # mulai persen ini sebuah limit dianggap hampir habis

def new_alerts(ai, seen, levels, back=None):
    """Peringatan yang belum pernah dikirim untuk jendela limit ini. seen diperbarui. -> [(layanan, jenis, persen, reset)]
    back (daftar) diisi limit yang tadinya hampir habis (LOW ke atas) dan sekarang sudah reset."""
    out = []
    for service, d in ai.items():
        if d.get("stale"):
            continue
        for kind, pct, reset in d["windows"]:
            key = f"{service}:{kind}"
            old = seen.get(key) or {}
            level, was = old.get("level", 0), old.get("reset")
            top = max(level, old.get("top", 0))
            # jendela baru: jam reset bergeser jauh, atau (tanpa jam reset) angkanya turun
            if (abs(reset - was) > window_span(kind) * .1) if reset and was else pct < top - 10:
                if back is not None and top >= LOW > pct and not any(k == "week" and p >= 100 for k, p, _ in d["windows"]):
                    back.append((service, kind, pct, reset))
                level = top = 0
            hit = max((n for n in levels if pct >= n), default=0)
            if hit > level:
                out.append((service, kind, pct, reset))
            seen[key] = dict(level=max(hit, level), reset=reset or was, top=max(top, round(pct)))
    return out

# ---------- UI (satuan desain = piksel pada ukuran 100%) ----------
W, M, GAP = 480, 16, 10         # lebar panel, margin bayangan, jarak antar kartu
EDGE, INSET = 8, 10             # tepi widget -> panel, tepi panel -> kartu
X0 = EDGE + INSET
TOP = 88                        # tinggi header sampai sisi atas panel pertama
# Irama vertikal di dalam kartu (garis dasar teks / sisi atas bar), sama untuk semua kartu:
Y_NUM, Y_NAME, Y_BAR, Y_NOTE = 38, 60, 75, 100
# Ukuran huruf. Tidak ada teks di bawah 12 piksel.
F_NUM, F_ROW, F_NAME, F_NOTE, F_MIN = 28, 15, 14, 13, 12

COLS, ROW = 6, 2                 # grid: 6 kolom, tinggi kartu = 12 x baris - 10
COLW = (W - 2 * X0 - GAP * (COLS - 1)) / COLS
AI = ("claude", "codex", "gemini")
# kartu: nama, tinggi standar (baris), lebar minimal (kolom), tinggi minimal (baris)
CARDS = {"disk": ("Disk", 13, 2, 7), "gpu": ("GPU", 13, 2, 7), "ram": ("RAM", 11, 2, 7), "jaringan": ("Network", 25, 2, 9),
         "cpu": ("CPU", 14, 2, 7), "claude": ("Claude", 21, 2, 7), "codex": ("Codex", 21, 2, 7), "gemini": ("Gemini", 5, 3, 5)}
MAXH = 60
# potongan isi kartu limit dan tingginya, diurutkan dari yang paling penting saat ruang terbatas
NOTE_H, STRIP_H = 7, 5          # tinggi kartu limit yang belum punya angka: berdampingan, baris tipis
AI_HEAD, AI_BAR, AI_RESET, AI_WRESET, AI_PAD = 69, 14, 20, 20, 14
# jarak (reset -> perkiraan habis, limit sebelumnya -> judul limit mingguan, -> judul limit per model); RAPAT kalau kartu pendek
LEGA, RAPAT = (23, 42, 42), (18, 30, 27)
Y_LIMIT, SIMPLE_STEP = 66, 56    # judul limit pertama; jarak antar limit di tampilan ringkas
DEFAULT = ("disk:3, gpu:3, ram:4, jaringan:2, cpu:4", "claude:3, codex:3, gemini:6")

def parse_order(texts):
    """'cpu:4' = lebar 4, tinggi otomatis; 'cpu:4x20' = tinggi diatur pengguna.
    -> (urutan per panel, lebar, tinggi). Entri salah diabaikan, kartu yang hilang ditambahkan."""
    order, size, tall = [[], []], {}, {}
    std = {x.split(":")[0]: int(x.split(":")[1]) for d in DEFAULT for x in d.split(", ")}
    for given in (texts, DEFAULT):
        for i, t in enumerate(given):
            for item in t.split(","):
                m = re.fullmatch(r"\s*(\w+)(?::(\d+)(?:x(\d+))?)?\s*", item.lower())
                k = m and m[1]
                if k in CARDS and k not in size:
                    order[i].append(k)
                    size[k] = int(m[2]) if m[2] and CARDS[k][2] <= int(m[2]) <= COLS else std[k]
                    if m[3]:
                        tall[k] = max(CARDS[k][3], min(MAXH, int(m[3])))
    return order, size, tall

def card_w(w):
    return w * COLW + (w - 1) * GAP

def card_h(h):
    return h * ROW + (h - 1) * GAP

def drive_cols(n, inner):
    """Drive disusun berkolom-kolom supaya kartu tetap pendek. 1-2 drive: satu kolom dengan teks lengkap."""
    return 1 if n <= 2 and inner < 250 else max(1, min(n, int((inner + 14) / 99)))

def disk_extra(w, drives):
    """Tambahan baris grid kalau drive tetap tidak muat di tinggi standar."""
    lines = math.ceil(drives / drive_cols(drives, card_w(w) - 32))
    return max(0, math.ceil((146 + 34 * (lines - 2) + GAP) / (ROW + GAP)) - CARDS["disk"][1])

def pack(keys, size, tall):
    """Susun kartu ke grid: tiap kartu mengisi celah pertama yang muat. -> {k: (kolom, baris)}, jumlah baris"""
    rows, out, total = [], {}, 0
    for k in keys:
        w, h = size[k], tall.get(k, CARDS[k][1])
        r = 0
        while k not in out:
            while len(rows) < r + h:
                rows.append(0)
            for c in range(COLS - w + 1):
                mask = ((1 << w) - 1) << c
                if not any(rows[r + i] & mask for i in range(h)):
                    for i in range(h):
                        rows[r + i] |= mask
                    out[k] = (c, r)
                    total = max(total, r + h)
                    break
            r += 1
    return out, total

def arrange(keys, size, tall, drives=1):
    """-> {k: [kolom, baris, lebar, tinggi]}, jumlah baris. Kartu melebar/memanjang sendiri menutup celah kosong."""
    cells, total = pack(keys, size, tall)
    box = {k: [c, r, size[k], tall.get(k, CARDS[k][1])] for k, (c, r) in cells.items()}
    extra = disk_extra(size["disk"], drives) if "disk" in box and "disk" not in tall else 0
    if extra:                               # sisipkan baris: kartu di samping Disk ikut memanjang, sisanya turun
        cut = box["disk"][1] + box["disk"][3] - 1
        for b in box.values():
            if b[1] > cut:
                b[1] += extra
            elif b[1] + b[3] > cut:
                b[3] += extra
        total += extra
    used = {(x, y) for c, r, w, h in box.values() for x in range(c, c + w) for y in range(r, r + h)}
    def grow(b, side):
        c, r, w, h = b
        new = {"r": [(c + w, y) for y in range(r, r + h)], "l": [(c - 1, y) for y in range(r, r + h)],
               "d": [(x, r + h) for x in range(c, c + w)], "u": [(x, r - 1) for x in range(c, c + w)]}[side]
        if any(q in used or not (0 <= q[0] < COLS and 0 <= q[1] < total) for q in new):
            return False
        used.update(new)
        b[:] = {"r": [c, r, w + 1, h], "l": [c - 1, r, w + 1, h], "d": [c, r, w, h + 1], "u": [c, r - 1, w, h + 1]}[side]
        return True
    while any([grow(b, side) for side in "rldu" for b in box.values()]):
        pass
    return box, total

def touching(box, line, axis, seed=None):
    """Kartu di kedua sisi sebuah garis yang saling menyambung, mulai dari kartu seed.
    axis 0: garis tegak (kiri | kanan), axis 1: garis datar (atas | bawah)"""
    a = {k for k, b in box.items() if b[axis] + b[axis + 2] == line}
    b = {k for k, b in box.items() if b[axis] == line}
    o = 1 - axis
    near = lambda p, q: box[p][o] < box[q][o] + box[q][o + 2] and box[q][o] < box[p][o] + box[p][o + 2]
    got, todo = {seed}, [seed]
    while todo:
        k = todo.pop()
        for n in (b if k in a else a) - got:
            if near(k, n):
                got.add(n)
                todo.append(n)
    return a & got, b & got

def resized(box, k, sides, dc, dr):
    """Ukuran baru semua kartu sepanel setelah sisi kartu k ditarik dc kolom / dr baris. -> lebar, tinggi"""
    w, h = {x: b[2] for x, b in box.items()}, {x: b[3] for x, b in box.items()}
    c, r, cw, ch = box[k]
    if dc and ("l" in sides or "r" in sides):
        out = dc if "r" in sides else -dc               # > 0: kartu k melebar
        line = c + cw if "r" in sides else c
        left, right = touching(box, line, 0, k)
        shrink, grow = (right, left) if dc > 0 else (left, right)
        room = min((w[x] - CARDS[x][2] for x in shrink), default=0)
        want = max(CARDS[k][2], min(COLS, cw + out))
        if line in (0, COLS) or (out > 0 and room < out):
            w[k] = want                                 # tetangga sudah mentok: kartu lain pindah baris
        else:
            n = min(abs(dc), room)
            for x in shrink:
                w[x] -= n
            for x in grow:
                w[x] += n
    if dr and "b" in sides:                             # kartu di bawahnya ikut terdorong
        end = r + ch
        group = touching(box, end, 1, k)[0]
        if end == max(b[1] + b[3] for b in box.values()):
            group = {x for x, b in box.items() if b[1] + b[3] == end}
        n = max(dr, max(CARDS[x][3] - h[x] for x in group))
        for x in group:
            h[x] = min(MAXH, h[x] + n)
    if dr and "t" in sides and r:
        up, down = touching(box, r, 1, k)
        n = max(max(CARDS[x][3] - h[x] for x in up), min(dr, min(h[x] - CARDS[x][3] for x in down)))
        for x in up:
            h[x] += n
        for x in down:
            h[x] -= n
    return w, h

def animations_on():
    if not IS_WIN:
        return True
    v = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(v), 0)
    return bool(v.value)

# tempat widget: nama, penjelasan
MODES = {"panggil": ("Call when needed", "Stays behind until you click it, its icon near the clock, or press {0}"),
         "depan": ("Always in front", "Slightly see-through, clear when you point at it"),
         "desktop": ("On the desktop", "Stays behind until you click it")}

class Widget(QWidget):
    net_ready = Signal(object)
    pc_ready = Signal(object)
    ai_ready = Signal(object)

    def __init__(self, start=True):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnBottomHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.setWindowTitle("Monitor")
        self.pc, self.ai, self.ai_time = {}, {}, ""
        self.hist, self.ghist, self.rhist = (deque([0.0] * 80, maxlen=80) for _ in range(3))
        self.net = self.win = self.hwin = self.tray_icon = self.nic = None
        self.history = History(HIST_PATH)
        self.auto = {}                      # tinggi kartu limit mengikuti banyaknya limit di akun
        load_cfg()
        migrate()
        self.ndisk = len(shown_drives(list_drives())) or 1
        self.pc_wake = threading.Event()
        self.hits, self.drag, self.moved, self.rose = {}, None, False, False
        self.edit, self.held, self.grab_off, self.pressed = False, None, None, None
        self.rz = self.zoom = self.edge = None        # tarik ukuran kartu, tarik ukuran widget, sisi yang disorot
        self.cards, self.panels, self.tray, self.cache = {}, [], [], {}
        self.H, self.k, self.t0 = 0, 1, time.monotonic()
        self.jiggle = animations_on()
        self.icons = {k: QSvgRenderer(os.path.join(DIR, "ikon", k + ".svg")) for k in AI}
        self.anim = QTimer(self, interval=16, timeout=self.step)
        self.anim.setTimerType(Qt.PreciseTimer)
        self.press_timer = QTimer(self, interval=450, singleShot=True, timeout=self.long_press)
        self.ai_wake = threading.Event()
        self.host, self.osname = socket.gethostname(), os_name()
        self.pc_ready.connect(self.on_pc)
        self.ai_ready.connect(self.on_ai)
        self.net_ready.connect(self.on_net)
        self.front = self.summoned = self.over = False      # di depan sekarang? dipanggil? mouse di atas widget?
        self.mode, self.hot_ok, self.raised_at, self.sent_back_at, self.seen_window = None, True, 0, 0, 0
        self.pressing = False
        self.row = None                     # pilihan yang disorot di layar pertama kali
        self.watch = QTimer(self, timeout=self.watch_windows)
        self.fade = QVariantAnimation(self, duration=140, valueChanged=lambda v: self.setWindowOpacity(v))
        self.hotkey = Hotkey(self)
        self.hotkey.pressed.connect(self.call)
        self.hotkey.state.connect(self.on_hotkey)
        self.overlay = Overlay(self, sys.modules[__name__])
        self.mtime = None
        self.check_settings()
        self.place()
        if start:
            threading.Thread(target=self.pc_loop, daemon=True).start()
            threading.Thread(target=self.ai_loop, daemon=True).start()
            threading.Thread(target=self.net_loop, daemon=True).start()
            self.timer = QTimer(self, interval=2000, timeout=self.check_settings)
            self.timer.start()

    # --- data ---
    def pc_loop(self):
        psutil.cpu_percent()
        prev = (time.monotonic(), psutil.net_io_counters(pernic=True))
        time.sleep(0.5)
        while True:
            try:
                d, prev = pc_stats(prev, self.nic)
                self.pc_ready.emit(d)
            except Exception:
                if not isValid(self):           # widget sudah ditutup
                    return
                log.exception("gagal membaca data PC")
            self.pc_wake.wait(num("interval", "pc", 2, 1, 60))
            self.pc_wake.clear()

    def ai_loop(self):
        gem = {}
        while True:
            self.ai_wake.clear()
            r = {}
            if on("claude"):
                r["claude"] = safe(claude_usage)
            if on("codex"):
                r["codex"] = safe(codex_usage)
            if on("gemini"):                # CLI-nya bisa lama: kartu lain tidak ikut menunggu
                self.ai_ready.emit({**r, **gem})
                g = safe(gemini_usage)
                gem = {"gemini": g} if g else {}
                r.update(gem)
            self.ai_ready.emit(dict(r))
            # cek lagi tepat setelah sebuah limit reset, supaya angkanya tidak telat turun
            soon = [w[2] - time.time() + 45 for d in r.values() for w in d["windows"] if w[2] and w[2] > time.time()]
            self.ai_wake.wait(max(60, min([num("interval", "ai", 900, 300, 86400)] + soon)))

    def net_loop(self):
        last, due = "", 0
        while True:
            try:
                key = net_key()
                self.nic = key and key[1]
                if key != last or time.monotonic() > due:
                    self.net_ready.emit(net_info(key))
                    last, due = key, time.monotonic() + 300
            except Exception:
                if not isValid(self):
                    return
                log.exception("gagal membaca jaringan")
            time.sleep(4)

    def on_net(self, d):
        self.net = d
        self.refresh()

    def refresh(self):
        self.cache.clear()
        self.update()

    def on_pc(self, d):
        self.pc = d
        self.history.add(d)
        if self.hwin and self.hwin.isVisible():
            self.hwin.update()
        self.update_tray()
        self.overlay.refresh()
        self.hist.append(d["cpu"])
        self.ghist.append(d["gpu"]["load"] if d.get("gpu") else 0)
        self.rhist.append(d["ram"]["pct"] if d.get("ram") else 0)
        n = len(d["disk"]) or 1
        if n != self.ndisk:                 # drive dicolok, dicabut, atau dicentang
            if "disk" in self.tall and disk_extra(self.size["disk"], n) + CARDS["disk"][1] > self.tall["disk"]:
                self.tall.pop("disk")       # tinggi buatan pengguna tidak cukup lagi: kembali otomatis
            self.ndisk = n
            self.relayout()
        self.refresh()

    def auto_tall(self):
        if simple_ai():
            n = lambda k: 9 if len((self.ai.get(k) or {}).get("windows") or [0, 0]) == 1 else 14
            out = {k: n(k) for k in ("claude", "codex")}
            if (self.ai.get("gemini") or {}).get("windows"):
                out["gemini"] = 9 if self.size["gemini"] >= 5 else n("gemini")
            return out
        out = {k: math.ceil((sum(h for _, h in self.ai_parts(d)) + AI_PAD + GAP) / (ROW + GAP))
               for k, d in self.ai.items() if len(d["windows"]) > 2 or k == "gemini" and d["windows"]}
        if "gemini" in out and self.size["gemini"] >= 5:
            out["gemini"] = 13                              # lebar: kedua limit berdampingan
        return out

    def no_data(self, k):
        return k in AI and k in self.ai and not self.ai[k]["windows"]

    def fold(self, keys):
        """Kartu limit tanpa angka (belum login) dipendekkan tanpa mengubah ukuran yang tersimpan.
        Kalau tetangganya punya angka, kartunya jadi baris tipis selebar panel. -> lebar, tinggi, kartu yang lebarnya dikunci"""
        size, tall = dict(self.size), {**self.auto_tall(), **self.tall}
        off = [k for k in keys if self.no_data(k)]
        pair = [k for k in off if k != "gemini"]
        for k in off:
            tall[k] = NOTE_H if k in pair else CARDS[k][1]
        if len(pair) == 1 and all(k in AI for k in keys):
            size[pair[0]], tall[pair[0]] = COLS, STRIP_H
            return size, tall, {k for k in keys if k != "gemini"}
        return size, tall, set(off)

    def on_ai(self, r):
        for k, v in r.items():
            old = self.ai.get(k)
            if v["temp"] and old and old["windows"]:    # gangguan sesaat: pertahankan angka terakhir
                r[k] = dict(old, stale=True)
        self.ai, self.ai_time = r, fmt_at(time.time())
        auto = self.auto_tall(), [k for k in AI if self.no_data(k)]
        if auto != self.auto:
            self.auto = auto
            self.relayout()
        self.alert()
        self.update_tray()
        self.history.add_ai(self.ai)
        self.overlay.refresh()
        self.refresh()

    def ai_on(self, key):
        return on(key)

    def check_settings(self):
        try:
            m = os.path.getmtime(CFG_PATH)
        except OSError:
            m = 0
        if m != self.mtime:
            self.mtime = m
            before, had = opt("interval", "ai", ""), [k for k in AI if on(k)]
            try:
                load_cfg()
            except (configparser.Error, UnicodeDecodeError):
                log.exception("config.ini tidak valid, pengaturan lama dipakai")
            self.apply_mode()
            self.order, self.size, self.tall = parse_order([opt("susunan", "panel1", ""), opt("susunan", "panel2", "")])
            self.relayout(snap=True)
            self.overlay.sync()
            if before != opt("interval", "ai", "") or any(on(k) and (k not in had or k in AI[:2] and k not in self.ai) for k in AI):
                _hold.pop("agy", None)
                self.ai_wake.set()
        T = THEMES[theme_name()]
        if T is not getattr(self, "T", None):
            self.T = T
            self.refresh()
            if self.win:
                self.win.rebuild()
        if self.hwin:
            self.hwin.retheme()
        self.update_tray()
        if os.path.exists(QUIT_PATH):           # installer mau memperbarui: tutup dengan rapi
            QApplication.quit()
            return
        if os.path.exists(WAKE_PATH):           # aplikasi dibuka lagi padahal sudah berjalan
            try:
                os.remove(WAKE_PATH)
            except OSError:
                pass
            self.open_settings()

    def place(self):
        x, y = int(num("tampilan", "x", 40, -9999, 19999)), int(num("tampilan", "y", 40, -9999, 19999))
        self.move(x, y)
        if not any(s.availableGeometry().intersects(self.geometry().adjusted(60, 60, -60, -60))
                   for s in QApplication.screens()):
            self.move(40, 40)
        a = self.screen().availableGeometry()
        if self.y() + self.height() > a.bottom() + 1:
            self.move(self.x(), max(a.top(), a.bottom() + 1 - self.height()))

    # --- di depan atau di belakang jendela lain ---
    def apply_mode(self):
        m = opt("tampilan", "mode", "")
        old, self.mode = self.mode, m if m in MODES else None               # None = belum memilih: tampil di depan dengan pilihannya
        self.hotkey.set(opt("tampilan", "pintasan", "m").lower() if self.mode == "panggil" else "")
        if self.mode != "panggil":
            self.summoned = self.summoned and self.mode == "desktop" == old      # yang dinaikkan dengan klik tetap di depan
        elif self.win and self.win.isVisible() and not self.summoned:
            return self.summon()                            # sedang diatur: hasilnya harus kelihatan
        self.layer()

    def layer(self):
        """Pindahkan widget ke depan atau ke belakang sesuai mode dan keadaan sekarang."""
        front = self.mode in (None, "depan") or self.summoned or self.edit
        if front != self.front:
            self.front = front
            flags = self.windowFlags() & ~(Qt.WindowStaysOnTopHint | Qt.WindowStaysOnBottomHint)
            flags |= Qt.WindowStaysOnTopHint if front else Qt.WindowStaysOnBottomHint
            self.overrideWindowFlags(flags)                 # tanpa membuat ulang jendela, jadi tidak berkedip
            if self.windowHandle():
                if not front:
                    place(int(self.winId()), False)         # sebelum Qt mengunci jendela di posisi bawah
                self.windowHandle().setFlags(flags)
                place(int(self.winId()), front)
            for win in (self.win, self.hwin):
                if win and win.isVisible():
                    place(int(win.winId()), front or None)
        if front:
            self.watch.start(100 if self.summoned else 700)
        else:
            self.watch.stop()
        if self.mode in ("panggil", "desktop") and self.windowHandle() and not self.isVisible():
            self.show()                                     # tadinya disembunyikan karena ada layar penuh
        self.fade_to()

    def fade_to(self):
        full = num("tampilan", "transparansi", 0.97, 0.3, 1)
        see = self.mode in (None, "depan") and not self.over and not self.edit
        goal = min(full, num("tampilan", "transparansi_depan", 0.8, 0.3, 1) if self.mode else .92) if see else full
        self.fade.stop()
        if not self.isVisible():
            return self.setWindowOpacity(goal)
        self.fade.setStartValue(self.windowOpacity())
        self.fade.setEndValue(goal)
        self.fade.start()

    def call(self):
        """Ikon di dekat jam atau pintasan: munculkan widget, atau kembalikan kalau sudah di depan."""
        if self.mode != "panggil" or time.monotonic() - self.sent_back_at < .5:     # klik ikon yang sama baru saja menutupnya
            return
        if not self.summoned:
            return self.summon()
        self.summoned = False
        self.layer()

    def summon(self):
        self.summoned, self.pressing = True, True           # tombol yang masih ditekan bukan klik baru
        self.raised_at, self.seen_window = time.monotonic(), None
        self.layer()

    def watch_windows(self):
        if self.summoned:
            down = clicked()
            hit, self.pressing = down and not self.pressing, down   # menarik slider sampai keluar jendela bukan klik di luar
            if time.monotonic() - self.raised_at < .5:      # klik yang memanggil widget jangan dianggap klik di luar
                return
            now = foreground()
            if not self.seen_window:
                self.seen_window = now
            inside = self.geometry().contains(QCursor.pos()) or QApplication.activePopupWidget() or ours()
            if not self.edit and (hit and not inside or now and now != self.seen_window):
                self.summoned, self.sent_back_at = False, time.monotonic()
                self.layer()
            return
        if self.mode != "panggil":
            busy = bool(fullscreen_at(int(self.winId())))
            if busy == self.isVisible():
                self.setVisible(not busy)

    def on_hotkey(self, ok):
        self.hot_ok = ok
        if self.win and self.win.isVisible():
            self.win.rebuild()

    def key_name(self):
        return KEYS.get(opt("tampilan", "pintasan", "m").lower(), "")

    def choose(self, mode):
        self.summoned = mode == "panggil"
        self.raised_at, self.seen_window, self.row = time.monotonic(), None, None
        self.apply({("tampilan", "mode"): mode})
        if mode == "panggil":
            self.notify(tr("The widget is here when you need it"),
                        tr("Click this icon or press {0}. Click anywhere else to send it back.", self.key_name()))

    def draw_choice(self):
        """Pertama kali dibuka: tanya widget mau ditaruh di mana."""
        self.hits, self.handles = {}, {}
        veil = self.c("shell1", 215)
        self.rrect(QRectF(.5, .5, W - 1, self.H - 1), 12, veil)
        x, w, rh = 34, W - 68, 84
        h = 76 + 3 * (rh + 10) + 4
        y = max(10, (self.H - h) / 2)
        self.rrect(QRectF(x - 14, y, w + 28, h), 12, self.c("card1"), self.c("cardedge"))
        self.text(x + 4, y + 36, tr("Where should the widget stay?"), 18, weight=QFont.DemiBold)
        self.text(x + 4, y + 58, tr("You can change this later in Settings"), F_NOTE, "sub")
        for i, (k, (name, note)) in enumerate(MODES.items()):
            r = QRectF(x, y + 76 + i * (rh + 10), w, rh)
            first = i == 0
            self.rrect(r, 8, self.c("chip" if self.row == "mode:" + k else "card0"), self.c("blue" if first else "cardedge"))
            self.text(r.x() + 16, r.y() + 30, tr(name), F_ROW, weight=QFont.DemiBold)
            if first:
                self.text(r.right() - 16, r.y() + 30, tr("Recommended"), F_NOTE, "sub", align="r")
            words, line, yy = tr(note, self.key_name()).split(), "", r.y() + 51
            fm = QFontMetricsF(self.font(F_NOTE))
            for word in words + [None]:                     # paling banyak dua baris
                if word is None or fm.horizontalAdvance(f"{line} {word}") > w - 32:
                    self.text(r.x() + 16, yy, line, F_NOTE, "sub")
                    line, yy = word, yy + 18
                else:
                    line = f"{line} {word}".strip()
            self.hits["mode:" + k] = r

    def enterEvent(self, _):
        self.over = True
        self.fade_to()

    # --- tata letak ---
    def compute(self, order):
        """Hitung posisi tujuan semua kartu untuk suatu urutan."""
        rects, panels, tray, y = {}, [], [], TOP
        self.boxes = {}
        for i, keys in enumerate(order):
            keys = [k for k in keys if on(k)]
            if not keys and not self.edit:
                continue
            size, tall, _ = self.fold(keys)
            cells, rows = arrange(keys, size, tall, self.ndisk)
            self.boxes.update(cells)
            for k, (c, r, w, h) in cells.items():
                rects[k] = QRectF(X0 + c * (COLW + GAP), y + INSET + r * (ROW + GAP),
                                  card_w(w), card_h(h))
            inner = rows * ROW + (rows - 1) * GAP if rows else 40
            ai = [k in AI for k in keys]
            name = "EMPTY" if not keys else "AI LIMITS" if all(ai) else "MONITOR" if any(ai) else "STATUS"
            panels.append((tr(name), QRectF(EDGE, y, W - 2 * EDGE, inner + 2 * INSET)))
            y += inner + 2 * INSET + 31
        hidden = [k for k in CARDS if not on(k)]
        if self.edit and hidden:
            fm, x = QFontMetricsF(self.font(F_NAME)), X0
            y -= 15
            for k in hidden:
                w = fm.horizontalAdvance("+ " + tr(CARDS[k][0])) + 28
                if x + w > W - X0:
                    x, y = X0, y + 38
                tray.append((k, QRectF(x, y, w, 30)))
                x += w + 8
            y += 30 + 34
        return rects, panels, tray, max(y, 190)

    def relayout(self, snap=False):
        self.tgt, self.panels, self.tray, self.tgtH = self.compute(self.order)
        self.cards = {k: QRectF(self.cards[k] if k in self.cards and not snap else r) for k, r in self.tgt.items()}
        if snap:
            self.H = self.tgtH
        else:
            self.last = time.monotonic()
            self.anim.start()
        if not self.edit and not self.rz:   # layar pendek: kecilkan agar tidak terpotong
            scr = self.screen() or QApplication.primaryScreen()
            self.k = min(num("tampilan", "ukuran", 100, 60, 250) / 100,
                         scr.availableGeometry().height() / (self.tgtH + 2 * M))
        self.resize_window()
        self.refresh()

    def resize_window(self):
        size = (math.ceil((W + 2 * M) * self.k), math.ceil((max(self.H, self.tgtH) + 2 * M) * self.k))
        if (self.width(), self.height()) != size:
            self.setFixedSize(*size)

    def step(self):
        """Satu bingkai animasi: kartu meluncur ke tempat barunya."""
        now = time.monotonic()
        f = 1 - math.exp(-(now - self.last) * 16) if self.jiggle else 1
        g = 1 - (1 - f) ** 2.2                  # kartu yang ditarik mengikuti mouse lebih cepat
        self.last, busy = now, False
        for k, r in self.cards.items():
            t = self.tgt[k]
            if k == self.held:
                r.setSize(t.size())
                continue
            if self.rz and k == self.rz["k"]:
                t = self.follow(t)
            if r != t:
                d = [t.x() - r.x(), t.y() - r.y(), t.width() - r.width(), t.height() - r.height()]
                if max(map(abs, d)) < .4:
                    self.cards[k] = QRectF(t)
                else:
                    q = g if self.rz and k == self.rz["k"] else f
                    self.cards[k] = QRectF(r.x() + d[0] * q, r.y() + d[1] * q, r.width() + d[2] * q, r.height() + d[3] * q)
                    busy = True
        dh = self.tgtH - self.H
        self.H = self.tgtH if abs(dh) < .5 else self.H + dh * f
        self.resize_window()
        if self.held:
            self.reorder()
        if not (busy or self.edit or self.rz or dh):
            self.anim.stop()
        self.update()

    def reorder(self):
        """Pilih urutan yang menaruh kartu paling dekat dengan posisi jari/mouse."""
        k, c = self.held, self.cards[self.held].center()
        dist = lambda r: math.hypot(r.center().x() - c.x(), r.center().y() - c.y())
        best, score = None, dist(self.tgt[k]) - 14          # selisih kecil diabaikan agar tidak bergetar
        base = [[x for x in o if x != k] for o in self.order]
        for p in range(2):
            for i in range(len(base[p]) + 1):
                o = [list(x) for x in base]
                o[p].insert(i, k)
                d = dist(self.compute(o)[0][k])
                if d < score:
                    best, score = o, d
        if best and best != self.order:
            self.order = best
            self.tgt, self.panels, self.tray, self.tgtH = self.compute(best)

    # --- tarik ukuran ---
    def edge_at(self, pt):
        """Sisi kartu di bawah mouse. -> (kartu, sisi) misalnya ("cpu", "rb")"""
        if self.mode is None or self.anim.isActive() and not self.edit:
            return None
        for out in (0, 5):                  # celah antar kartu ikut dihitung
            for k, r in self.cards.items():
                if r.adjusted(-out, -out, out, out).contains(pt):
                    near = 7 if self.edit else 5
                    wide = 16               # sudut lebih mudah dipegang
                    dl, dr, dt, db = pt.x() - r.x(), r.right() - pt.x(), pt.y() - r.y(), r.bottom() - pt.y()
                    side = "r" if dr < near else "l" if dl < near else ""
                    side += "b" if db < near else "t" if dt < near else ""
                    if len(side) == 1:
                        side += {True: "b" if db < wide else "t" if dt < wide else "",
                                 False: "r" if dr < wide else "l" if dl < wide else ""}[side in "lr"]
                    c, y = self.boxes[k][:2]
                    keys = next(o for o in self.order if k in o)
                    above = any(b[1] + b[3] == y and self.no_data(x) for x, b in self.boxes.items() if x in keys)
                    if self.no_data(k):
                        return None
                    if k in self.fold([x for x in keys if on(x)])[2]:
                        side = side.replace("l", "").replace("r", "")
                    side = "".join(x for x in side if not (x == "t" and (y == 0 or above)))
                    return (k, side) if side else None
        return None

    def edge_cursor(self, side):
        s = set(side)
        return (Qt.SizeFDiagCursor if s in ({"r", "b"}, {"l", "t"}) else Qt.SizeBDiagCursor if len(s) == 2 else
                Qt.SizeHorCursor if s & {"l", "r"} else Qt.SizeVerCursor)

    def start_resize(self, k, side, pt):
        p = next(i for i, o in enumerate(self.order) if k in o)
        # bekukan susunan yang terlihat, urut baris lalu kolom, supaya hanya garis yang ditarik yang bergerak
        box = {x: list(self.boxes[x]) for x in self.order[p] if x in self.boxes}
        seen = sorted(box, key=lambda x: (box[x][1], box[x][0]))
        before = ([list(o) for o in self.order], dict(self.size), dict(self.tall))
        self.order[p] = seen + [x for x in self.order[p] if x not in box]
        self.rz = dict(before=before, fixed=self.fold(list(box))[2], k=k, side=side, pt=pt, now=pt, box=box, rect=QRectF(self.tgt[k]), step=(0, 0))
        self.last = time.monotonic()
        self.anim.start()

    def drag_resize(self, pt):
        z = self.rz
        d = pt - z["pt"]
        z["now"], step = pt, (round(d.x() / (COLW + GAP)), round(d.y() / (ROW + GAP)))
        if step != z["step"]:
            z["step"] = step
            w, h = resized(z["box"], z["k"], z["side"], *step)
            self.size.update(w)
            self.tall.update(h)
            _, size, tall = z["before"]         # kartu yang sedang dipendekkan: simpan ukuran aslinya
            for k in z["box"]:
                if k in z["fixed"]:
                    self.size[k] = size[k]
                if self.no_data(k):
                    self.tall.pop(k, None)
                    if k in tall:
                        self.tall[k] = tall[k]
            self.relayout()

    def follow(self, t):
        """Sisi yang dipegang menempel pada mouse, sisi lain ikut susunan."""
        z, r = self.rz, QRectF(t)
        d, mw, mh = z["now"] - z["pt"], card_w(CARDS[z["k"]][2]), card_h(CARDS[z["k"]][3])
        lo, hi = X0, W - X0
        if "r" in z["side"]:
            r.setRight(max(r.x() + mw, min(hi, z["rect"].right() + d.x())))
        if "l" in z["side"]:
            r.setLeft(min(r.right() - mw, max(lo, z["rect"].x() + d.x())))
        if "b" in z["side"]:
            r.setBottom(max(r.y() + mh, min(r.y() + card_h(MAXH), z["rect"].bottom() + d.y())))
        if "t" in z["side"]:
            r.setTop(min(r.bottom() - mh, max(t.y() - 30, z["rect"].y() + d.y())))
        return r

    def on_corner(self, pt):
        return self.mode is not None and W - 15 < pt.x() < W + 7 and self.H - 15 < pt.y() < self.H + 7

    # --- mode atur ---
    def set_edit(self, active):
        self.edit, self.held = active, None
        self.setCursor(Qt.ArrowCursor)
        self.layer()
        self.relayout()

    def store(self, **shown):
        ch = {("susunan", f"panel{i + 1}"): ", ".join(f"{k}:{self.size[k]}" + (f"x{self.tall[k]}" if k in self.tall else "") for k in o)
              for i, o in enumerate(self.order)}
        ch.update({("tampil", k): v for k, v in shown.items()})
        self.write(ch)
        if self.win and shown:
            self.win.sync_cards()

    def write(self, changes):
        save_cfg(changes)
        load_cfg()
        try:
            self.mtime = os.path.getmtime(CFG_PATH)
        except OSError:
            self.mtime = 0

    def long_press(self):
        if self.moved or self.drag is None:
            return
        pt, self.drag, self.pressed = self.press_pt, None, None
        self.set_edit(True)
        self.pick(pt)

    def pick(self, pt):
        k = next((k for k, r in self.cards.items() if r.contains(pt)), None)
        if k:
            self.held, self.grab_off = k, pt - self.cards[k].topLeft()
            self.setCursor(Qt.ClosedHandCursor)
        return k

    # --- alat gambar ---
    def c(self, name, alpha=None):
        q = QColor(self.T[name])
        if alpha is not None:
            q.setAlpha(alpha)
        return q

    def font(self, size, weight=QFont.Medium):
        f = QFont()
        f.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Inter", "DejaVu Sans"])
        f.setPixelSize(size)
        f.setWeight(weight)
        return f

    def text(self, x, y, s, size=F_NAME, color="fg", weight=QFont.Medium, align="l", maxw=None):
        """y = garis dasar huruf. Mengembalikan lebar teks."""
        f = self.font(size, weight)
        fm = QFontMetricsF(f)
        if maxw:
            s = fm.elidedText(s, Qt.ElideRight, maxw)
        w = fm.horizontalAdvance(s)
        self.p.setFont(f)
        self.p.setPen(self.c(color))
        self.p.drawText(QPointF(x - (w if align == "r" else w / 2 if align == "c" else 0), y), s)
        return w

    def inner(self, r):
        """Ruang isi kartu: tepi 16, atau 14 untuk kartu sempit. -> x, y, lebar"""
        pad = 16 if r.width() > 150 else 14
        return r.x() + pad, r.y(), r.width() - 2 * pad

    def big(self, x, y, value, unit, size=F_NUM):
        w = self.text(x, y, value, size, weight=QFont.DemiBold)
        self.text(x + w + 5, y, unit, round(size * .68), "sub")

    def rrect(self, r, rad, fill, edge=None):
        self.p.setPen(QPen(edge, 1) if edge else Qt.NoPen)
        self.p.setBrush(fill)
        self.p.drawRoundedRect(r, rad, rad)

    def bar(self, x, y, w, pct, color, h=4):
        self.rrect(QRectF(x, y, w, h), h / 2, self.c("track"))
        if pct > 0:
            self.rrect(QRectF(x, y, max(h, w * min(pct, 100) / 100), h), h / 2, self.c(color))

    def level(self, pct, base="green"):
        return base if pct < 60 else "orange" if pct < 85 else "red"

    def paintEvent(self, _):
        self.p = p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        p.scale(self.k, self.k)
        p.translate(M, M)
        self.hits, self.handles = {}, {}
        for i in range(M, 0, -2):       # bayangan lembut
            self.rrect(QRectF(-i, -i + 3, W + 2 * i, self.H + 2 * i - 3), 12 + i,
                       QColor(0, 0, 0, int(self.T["shadow"] * (1 - i / (M + 2)) / 4)))
        g = QLinearGradient(0, 0, 0, self.H)
        g.setColorAt(0, self.c("shell0"))
        g.setColorAt(.35, self.c("shell1"))
        self.rrect(QRectF(.5, .5, W - 1, self.H - 1), 12, g, self.c("edge"))
        self.draw_top()
        for name, r in self.panels:
            tab = QPainterPath()
            tab.setFillRule(Qt.WindingFill)
            w = QFontMetricsF(self.font(F_MIN, QFont.DemiBold)).horizontalAdvance(name) + 24
            tab.addRoundedRect(QRectF(r.x(), r.y() - 19, w, 38), 6, 6)
            tab.addRoundedRect(r, 10, 10)
            p.setPen(Qt.NoPen)
            p.setBrush(self.c("panel"))
            p.drawPath(tab.simplified())
            self.text(r.x() + 12, r.y() - 2, name, F_MIN, "sub", QFont.DemiBold)
        if self.edit:
            for k in sorted(self.cards, key=lambda k: k == self.held or bool(self.rz) and k == self.rz["k"]):
                self.draw_moving(k, self.cards[k])
            for k, r in self.tray:
                self.rrect(r, 15, self.c("chip"), self.c("cardedge"))
                self.text(r.center().x(), r.y() + 20, "+ " + tr(CARDS[k][0]), F_NAME, align="c")
                self.hits["add:" + k] = r
        else:
            for k, r in sorted(self.cards.items(), key=lambda c: bool(self.rz) and c[0] == self.rz["k"]):
                self.draw_card(k, r)
        hot = (self.rz["k"], self.rz["side"]) if self.rz else self.edge
        if hot and hot[0] in self.cards:        # sorot sisi yang bisa / sedang ditarik
            r = self.cards[hot[0]].adjusted(.5, .5, -.5, -.5)
            p.setPen(QPen(self.c("blue"), 2.4, Qt.SolidLine, Qt.RoundCap))
            for side, a, b in (("l", r.topLeft(), r.bottomLeft()), ("r", r.topRight(), r.bottomRight()),
                               ("t", r.topLeft(), r.topRight()), ("b", r.bottomLeft(), r.bottomRight())):
                if side in hot[1]:
                    v = (b - a) * (9 / max(1, math.hypot((b - a).x(), (b - a).y())))
                    p.drawLine(a + v, b - v)
        p.setPen(QPen(self.c("blue" if self.zoom or self.edge == "corner" else "sub"), 1.4, Qt.SolidLine, Qt.RoundCap))
        for i in (4, 8):                        # pegangan sudut widget
            p.drawLine(QPointF(W - 5 - i, self.H - 5), QPointF(W - 5, self.H - 5 - i))
        if not self.cards and not self.edit:
            self.text(W / 2, TOP + 2, tr("All cards are hidden. Press and hold to arrange."), F_NOTE, "sub", align="c")
        self.text(X0, self.H - 11, tr("Tap + to bring a card back") if self.edit and self.tray else
                  "" if self.edit else tr("AI limits updated {0}", self.ai_time) if self.ai_time else tr("Loading AI limits…"),
                  F_MIN, "sub")
        self.text(W - X0, self.H - 11, f"v{VERSION}", F_MIN, "sub", align="r")
        if self.mode is None:
            self.draw_choice()
        p.end()

    def draw_card(self, k, r):
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, self.c("card0"))
        g.setColorAt(1, self.c("card1"))
        self.rrect(r.adjusted(.5, .5, -.5, -.5), 7, g, self.c("cardedge"))
        getattr(self, "draw_" + k)(r)

    def snapshot(self, k, r):
        """Gambar kartu sekali ke pixmap, lalu pixmap itu yang digoyang. Jauh lebih ringan dan teksnya stabil."""
        key = (k, round(r.width()), round(r.height()))
        if key not in self.cache:
            s = self.k * self.devicePixelRatioF()
            pm = QPixmap(math.ceil((r.width() + 4) * s), math.ceil((r.height() + 4) * s))
            pm.fill(Qt.transparent)
            main, hits, self.p, self.hits = self.p, self.hits, QPainter(pm), {}
            self.p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            self.p.scale(s, s)
            self.draw_card(k, QRectF(2, 2, r.width(), r.height()))
            self.p.end()
            self.p, self.hits = main, hits
            self.cache[key] = pm
        return self.cache[key]

    def draw_moving(self, k, r):
        p, held = self.p, k == self.held
        p.save()
        c = r.center()
        p.translate(c)
        if held:
            p.scale(1.04, 1.04)
        elif self.jiggle and not self.rz:
            i = list(CARDS).index(k)
            t = (time.monotonic() - self.t0) * 2 * math.pi
            p.rotate(math.sin(t * (3.1 + i % 3 * .25) + i * 1.9) * min(1.1, 150 / r.width()))
        p.translate(-c)
        if held:
            for i in (9, 6, 3):
                self.rrect(r.adjusted(-i, -i + 4, i, i + 4), 7 + i, QColor(0, 0, 0, 28))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        pm = self.snapshot(k, r)
        p.drawPixmap(r.adjusted(-2, -2, 2, 2), pm, QRectF(pm.rect()))
        if not held:
            x, y = r.x() + 5, r.y() + 5
            pen = QPen(QColor("#ffffff"), 1.7, Qt.SolidLine, Qt.RoundCap)
            p.setPen(QPen(self.c("panel"), 1.5))
            p.setBrush(self.c("red"))
            p.drawEllipse(QPointF(x, y), 9, 9)
            p.setPen(pen)
            p.drawLine(QPointF(x - 3, y - 3), QPointF(x + 3, y + 3))
            p.drawLine(QPointF(x - 3, y + 3), QPointF(x + 3, y - 3))
            self.hits["hide:" + k] = QRectF(x - 13, y - 13, 26, 26)
            x, y = r.right() - 5, r.bottom() - 5
            p.setPen(QPen(self.c("panel"), 1.5))
            p.setBrush(self.c("blue"))
            p.drawEllipse(QPointF(x, y), 9, 9)
            p.setPen(pen)
            p.drawLine(QPointF(x - 3.4, y - 3.4), QPointF(x + 3.4, y + 3.4))
            for q in (-1, 1):
                p.drawPolyline([QPointF(x + q * 3.6, y + q * .2), QPointF(x + q * 3.6, y + q * 3.6), QPointF(x + q * .2, y + q * 3.6)])
            self.handles[k] = QRectF(x - 13, y - 13, 26, 26)
        p.restore()

    def draw_top(self):
        """Header ramping: logo PC, nama, dan versi Windows di kiri; tombol di kanan."""
        p, cy = self.p, 35
        line = lambda col, w=1.6: QPen(col, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        # monitor PC
        p.setPen(Qt.NoPen)
        p.setBrush(self.c("circle2"))
        cx = X0 + 21
        p.drawEllipse(QPointF(cx, cy), 21, 21)
        p.setBrush(Qt.NoBrush)
        p.setPen(line(QColor("#ffffff"), 1.7))
        p.drawRoundedRect(QRectF(cx - 10, cy - 8.5, 20, 12.5), 2, 2)
        p.drawLine(QPointF(cx, cy + 4), QPointF(cx, cy + 8))
        p.drawLine(QPointF(cx - 5, cy + 8.5), QPointF(cx + 5, cy + 8.5))
        x, room = X0 + 54, W - 2 * X0 - 54 - (180 if self.edit else 94)
        a, b = (tr("Drag cards to move"), tr("Pull edges to resize")) if self.edit else (self.host, self.osname)
        self.text(x, cy - 3, a, F_ROW if self.edit else 17, weight=QFont.DemiBold, maxw=room)
        self.text(x, cy + 16, b, F_NOTE, "sub", maxw=room)
        if not self.edit:
            for x, name in ((W - X0 - 61, "refresh"), (W - X0 - 17, "config")):
                p.setPen(Qt.NoPen)
                p.setBrush(self.c("circle"))
                p.drawEllipse(QPointF(x, cy), 17, 17)
                self.hits[name] = QRectF(x - 17, cy - 17, 34, 34)
                p.setPen(line(self.c("fg")))
                if name == "config":                    # slider
                    for dy, kx in ((-5, 3), (0, -3), (5, 2)):
                        p.drawLine(QPointF(x - 7, cy + dy), QPointF(x + 7, cy + dy))
                        p.drawEllipse(QPointF(x + kx, cy + dy), 2, 2)
                    continue
                p.setBrush(Qt.NoBrush)
                p.drawArc(QRectF(x - 7, cy - 7, 14, 14), 60 * 16, 290 * 16)
                ex, ey = x + 7 * math.cos(math.radians(60)), cy - 7 * math.sin(math.radians(60))
                p.drawPolyline([QPointF(ex - 1, ey - 4), QPointF(ex + .5, ey), QPointF(ex - 3.5, ey + 1.5)])
        if self.edit:
            for name, r, label, fill, col in (("done", QRectF(W - X0 - 78, cy - 15, 78, 30), tr("Done"), self.c("blue"), "#ffffff"),
                                              ("reset", QRectF(W - X0 - 164, cy - 15, 78, 30), tr("Reset"), self.c("chip"), None)):
                self.rrect(r, 15, fill)
                self.hits[name] = r
                self.text(r.center().x(), r.y() + 20, label, F_NAME, "onblue" if col else "fg", QFont.DemiBold, "c")

    def empty(self, r, title, msg):
        x, y, w = self.inner(r)
        self.text(x, y + 33, title, F_ROW, weight=QFont.DemiBold)
        self.p.setFont(self.font(F_NOTE))
        self.p.setPen(self.c("sub"))
        self.p.drawText(QRectF(x, y + 46, w, r.height() - 54), Qt.TextWordWrap, msg)

    def icon(self, key, x, y, size):
        self.icons[key].render(self.p, QRectF(x, y, size, size))

    def draw_disk(self, r):
        ds = self.pc.get("disk")
        if not ds:
            return self.empty(r, "Disk", tr("Not readable") if self.pc else tr("Loading…"))
        x, y, w = self.inner(r)
        val, unit = fmt_size(sum(d["free"] for d in ds))
        self.big(x, y + Y_NUM, val, unit)
        color = lambda d: "blue" if d["pct"] < 90 else "red"
        cols = drive_cols(len(ds), w)
        lines = math.ceil(len(ds) / cols)
        H = r.height()
        if len(ds) == 1 or 87 + 31 * (lines - 1) + 26 > H:      # satu drive, atau kartu terlalu pendek untuk semuanya
            d = ds[0]
            if len(ds) > 1:
                total = sum(d["total"] for d in ds)
                d = dict(pct=100 - 100 * sum(d["free"] for d in ds) / total, total=total, name=tr("Total"))
            self.text(x, y + Y_NAME, tr("Disk available") if len(ds) == 1 else tr("Free on {0} drives", len(ds)), maxw=w)
            if H >= 88:
                self.bar(x, y + Y_BAR, w, d["pct"], color(d))
            if H >= 108:
                self.text(x, y + Y_NOTE, tr("Used {0}%", round(d["pct"])), F_NOTE, "sub")
            if H < 142:
                return
            low = r.bottom() - 18
            self.text(x, low, d["name"], F_ROW)
            self.text(x + w, low, " ".join(fmt_size(d["total"])), F_ROW, align="r")
            return
        self.text(x, y + Y_NAME, tr("Free on {0} drives", len(ds)), maxw=w)
        cw = (w - 14 * (cols - 1)) / cols
        first = y + 87
        pitch = min(46, (r.bottom() - 28 - first) / max(1, lines - 1))
        for i, d in enumerate(ds):
            xx, yy = x + i % cols * (cw + 14), first + i // cols * pitch
            nw = self.text(xx, yy, d["name"], F_NOTE, weight=QFont.DemiBold, maxw=cw / 2)
            free = " ".join(fmt_size(d["free"]))
            self.text(xx + cw, yy, tr("{0} free", free) if cw > 120 else free, F_NOTE, "sub", align="r", maxw=cw - nw - 6)
            self.bar(xx, yy + 8, cw, d["pct"], color(d))

    def spare(self, k, r):
        """Sisa tinggi kartu yang dipanjangkan. -> (geser baris bawah, tinggi ruang grafik)"""
        e = max(0, r.height() - card_h(CARDS[k][1]))
        return (0, e) if e >= 48 else (e, 0)

    def dots(self, x, w, top, bottom, hist, color):
        cell = 5.6
        cols, rows = int((w + 1.6) / cell), int((bottom - top + 1.6) / cell)
        x += (w - (cols * cell - 1.6)) / 2
        for i, v in enumerate(list(hist)[-cols:]):
            lit = max(1, round(v / 100 * rows)) if v > 0 else 0
            for j in range(rows):
                self.rrect(QRectF(x + i * cell, bottom - 4 - j * cell, 4, 4), 1, self.c(color if j < lit else "dot"))

    def draw_gpu(self, r):
        d = self.pc.get("gpu")
        if not d:
            return self.empty(r, "GPU", tr("Not detected") if self.pc else tr("Loading…"))
        x, y, w = self.inner(r)
        self.big(x, y + Y_NUM, f"{d['load']:.0f}", "%")
        self.text(x, y + Y_NAME, tr("GPU load"), maxw=w)
        H = r.height()
        if H < 88:
            return
        col = self.level(d["load"])
        e, graph = self.spare("gpu", r)
        if graph:
            self.dots(x, w, y + 146, r.bottom() - 16, self.ghist, "green")
        y += e / 2
        self.bar(x, y + Y_BAR, w, d["load"], col)
        kx = x + min(w - 5, max(5, w * d["load"] / 100))
        self.p.setPen(QPen(self.c("card1"), 2))
        self.p.setBrush(self.c(col))
        self.p.drawEllipse(QPointF(kx, y + Y_BAR + 2), 6, 6)
        if H >= 108:
            self.text(x, y + Y_NOTE + 1, f"VRAM {d['used']:.1f} / {d['total']:.0f} GB", F_NOTE, "sub", maxw=w)
        if H < 142:
            return
        self.text(x, y + 128 + e / 2, tr("Temp"), F_ROW)
        self.text(x + w, y + 128 + e / 2, f"{d['temp']:.0f}°C", F_ROW, "fg" if d["temp"] < 83 else "red", align="r")

    def draw_ram(self, r):
        d = self.pc.get("ram")
        if not d:
            return self.empty(r, "RAM", tr("Loading…"))
        x, y, w = self.inner(r)
        self.big(x, y + Y_NUM, f"{d['free']:.1f}", "GB")
        self.text(x, y + Y_NAME, tr("RAM available"), maxw=w)
        if r.height() < 88:
            return
        e, graph = self.spare("ram", r)
        if graph:
            self.dots(x, w, y + 122, r.bottom() - 16, self.rhist, "orange")
        y += e / 2
        n = 26 if w > 150 else 15
        step = (w + 2.5) / n
        for i in range(n):
            lit = i < round(d["pct"] / 100 * n)
            self.rrect(QRectF(x + i * step, y + Y_BAR, step - 2.5, 4), 2,
                       self.c(("orange" if d["pct"] < 85 else "red") if lit else "track"))
        if r.height() < 108:
            return
        if w > 150:
            self.text(x, y + Y_NOTE + 2, tr("Used {0}%", round(d['pct'])), F_NOTE, "sub")
        self.text(x + w if w > 150 else x, y + Y_NOTE + 2, f"{d['used']:.1f} / {d['total']:.0f} GB", F_NOTE, align="r" if w > 150 else "l")

    def draw_cpu(self, r):
        x, y, w = self.inner(r)
        if "cpu" not in self.pc:
            return self.empty(r, "CPU", tr("Loading…"))
        self.big(x, y + Y_NUM, f"{self.pc['cpu']:.0f}", "%")
        self.text(x, y + Y_NAME, tr("CPU load"))
        if r.height() >= 108:
            self.dots(x, w, y + Y_BAR, r.bottom() - 16, self.hist, "cyan")

    def draw_jaringan(self, r):
        d = self.pc.get("net")
        up, down = (d["up"], d["down"]) if d else (0, 0)
        n = self.net or dict(kind="Loading…", name="", speed="")
        fmt = fmt_speed
        used = tr("{0} today", " ".join(fmt_data(sum(self.history.total(1)))))
        speeds = ((up, "↑ Mbps", "dial1"), (down, "↓ Mbps", "dial2"))
        H, cx = r.height(), r.center().x()
        if H < 286 and r.width() > 280:         # kartu lebar dan pendek: berjajar ke samping
            self.dial(r.x() + 60, r.center().y(), up, down)
            x, y = r.x() + 122, r.center().y()
            self.net_icon(x + 7, y - 21, n["kind"])
            self.text(x + 24, y - 16, tr(n["kind"]), F_ROW, weight=QFont.DemiBold)
            self.text(x, y + 6, n["name"], F_NOTE, maxw=r.right() - 98 - x)
            self.text(x, y + 25, used, F_MIN, "sub", maxw=r.right() - 98 - x)
            for (v, label, col), yy in zip(speeds, (y - 20, y + 24)):
                self.text(r.right() - 16, yy, fmt(v) if d else "–", 19, weight=QFont.DemiBold, align="r")
                self.text(r.right() - 16, yy + 16, label, F_MIN, col, align="r")
            return
        if H < 190:                             # kecil: jenis koneksi dan dua angka
            x, y, w = self.inner(r)
            extra = H >= 124
            y += (H - (116 if extra else 92)) / 2
            self.net_icon(x + 7, y + 20, n["kind"])
            self.text(x + 24, y + 25, tr(n["kind"]), F_ROW, weight=QFont.DemiBold, maxw=w - 24)
            if extra:
                self.text(x, y + 47, n["name"], F_NOTE, "sub", maxw=w)
                y += 24
            for (v, label, col), yy in zip(speeds, (y + 52, y + 76)):
                self.text(x, yy, label, F_NOTE, col)
                self.text(x + w, yy, fmt(v) if d else "–", 17, weight=QFont.DemiBold, align="r")
            return
        full = H >= 286
        e = max(0, H - card_h(CARDS["jaringan"][1])) / 4 if full else (H - 190) / 4     # sisa tinggi dibagi ke sela-sela
        r = r.adjusted(0, e, 0, 0)
        if full:
            self.dial(cx, r.y() + 58, up, down)
        else:                                   # tanpa jarum
            r = r.adjusted(0, -96, 0, 0)
        p = self.p
        r = r.adjusted(0, e / 2, 0, 0)
        f = QFontMetricsF(self.font(F_ROW, QFont.DemiBold)).horizontalAdvance(tr(n["kind"]))
        x = cx - (f + 24) / 2
        self.net_icon(x + 7, r.y() + 121, n["kind"])
        self.text(x + 24, r.y() + 126, tr(n["kind"]), F_ROW, weight=QFont.DemiBold)
        self.text(cx, r.y() + 146, n["name"], F_NOTE, align="c", maxw=r.width() - 16)
        self.text(cx, r.y() + 163, used, F_MIN, "sub", align="c", maxw=r.width() - 16)
        r = r.adjusted(0, e / 2, 0, 0)
        y = r.y() + 200
        for v, label, col in speeds:
            self.text(cx, y, fmt(v) if d else "–", 21, weight=QFont.DemiBold, align="c")
            self.text(cx, y + 17, label, F_NOTE, col, align="c")
            y += 54
        p.setPen(QPen(self.c("cardedge"), 1))
        for y in (175, 229):
            p.drawLine(QPointF(cx - 34, r.y() + y), QPointF(cx + 34, r.y() + y))

    def dial(self, cx, cy, up, down):
        p = self.p
        frac = lambda v: min(1, math.log10(1 + v * 10) / 4)     # skala log: 100% ~ 1000 Mbps
        for sign, v, col in ((1, up, "dial1"), (-1, down, "dial2")):
            n = 26
            for i in range(n):
                a = math.radians(180 - (i + .5) * 180 / n) * sign
                p.setPen(QPen(self.c(col if i < math.ceil(frac(v) * n) else "dialoff"), 2))
                p.drawLine(QPointF(cx + 32 * math.cos(a), cy - 32 * math.sin(a) - sign * 1.5),
                           QPointF(cx + 41 * math.cos(a), cy - 41 * math.sin(a) - sign * 1.5))
        # jarum menunjuk ke arah yang lebih sibuk: atas = unggah, bawah = unduh
        a = math.radians(90 * (frac(up) - frac(down)) * 1.6)
        a = max(-1.45, min(1.45, a))
        dx, dy = math.cos(a) * 24, -math.sin(a) * 24
        p.setPen(QPen(self.c("fg"), 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx - dx * .4, cy - dy * .4), QPointF(cx + dx, cy + dy))
        p.setBrush(self.c("card1"))
        p.setPen(QPen(self.c("fg"), 2))
        p.drawEllipse(QPointF(cx, cy), 3.5, 3.5)

    def net_icon(self, x, y, kind):
        p = self.p
        p.setPen(QPen(self.c("sub" if kind in ("Offline", "Loading…") else "cyan"), 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if kind == "Wi-Fi":
            for q in (3.2, 6.4, 9.6):
                p.drawArc(QRectF(x - q, y + 5 - q, 2 * q, 2 * q), 45 * 16, 90 * 16)
            p.drawPoint(QPointF(x, y + 5))
        elif kind == "Ethernet":            # colokan RJ45
            p.drawPolygon([QPointF(x + a, y + b) for a, b in
                           ((-6, -5), (6, -5), (6, 3), (3.5, 3), (3.5, 5.5), (-3.5, 5.5), (-3.5, 3), (-6, 3))])
            for a in (-2.6, 0, 2.6):
                p.drawLine(QPointF(x + a, y - 4.5), QPointF(x + a, y - 1.8))
        else:                               # bola dunia
            p.drawEllipse(QPointF(x, y), 6, 6)
            p.drawEllipse(QPointF(x, y), 2.6, 6)
            p.drawLine(QPointF(x - 6, y), QPointF(x + 6, y))

    def ai_parts(self, d, space=LEGA):
        """Semua potongan isi kartu limit, urut prioritas. -> [(nama, tinggi)]"""
        ws, (pace_h, week, model) = d["windows"], space
        parts = [("head", AI_HEAD), ("bar", AI_BAR)]
        if ws[0][2]:
            parts.append(("reset", AI_RESET))
        if len(ws) > 1:
            parts.append(("w1", week + 17))
        if ws[0][2]:
            parts.append(("pace", pace_h))
        if len(ws) > 1 and ws[1][2]:
            parts += [("w1reset", AI_WRESET), ("w1pace", pace_h)]
        return parts + [(f"w{i}", model + 13) for i in range(2, len(ws))]

    def ai_head(self, r, key, title, d, sub="", room=None):
        """Logo, nama, lalu keterangan dan chip paket selama masih muat."""
        x, y, w = self.inner(r)
        room = x + (room or w)
        self.icon(key, x, y + 15, 20)
        x += 28
        x += self.text(x, y + 30.5, title, F_ROW, weight=QFont.DemiBold, maxw=room - x) + 8
        wide = lambda s, *f: QFontMetricsF(self.font(*f)).horizontalAdvance(s)
        old = tr(" (old)").strip() if d["stale"] else ""
        for s in (f"{sub} {old}".strip(), old):
            if s and x + wide(s, F_NOTE) <= room:
                x += self.text(x, y + 30.5, s, F_NOTE, "sub") + 8
                break
        if d["plan"] and x + wide(d["plan"], F_MIN, QFont.DemiBold) + 14 <= room:
            b = QRectF(x + 1, y + 15.5, wide(d["plan"], F_MIN, QFont.DemiBold) + 14, 19)
            self.rrect(b, 5, self.c("chip"))
            self.text(b.center().x(), b.y() + 14, d["plan"], F_MIN, weight=QFont.DemiBold, align="c")

    def limit_row(self, x, y, w, i, window):
        """Judul, persen, dan bar satu limit. Ringkas: sisa waktunya ikut di baris judul, tanpa garis waktu."""
        kind, pct, reset = window
        fm = QFontMetricsF(self.font(F_NAME))
        name, room = window_label(kind), w - self.text(x + w, y, f"{pct:.0f}%", F_NAME, align="r") - 8
        base = "blue" if i else "green"
        if simple_ai():
            n = self.text(x, y, name, F_NAME, maxw=room) + 8
            if reset and QFontMetricsF(self.font(F_NOTE)).horizontalAdvance(fmt_until(reset)) <= room - n:
                self.text(x + n, y, fmt_until(reset), F_NOTE, "sub")
            return self.bar(x, y + 12, w, pct, self.level(pct, base))
        used = tr("Used, {0}", name.lower())
        if i == 0 and fm.horizontalAdvance(used) <= room:
            name = used
        elif i > 1 and fm.horizontalAdvance(name) > room:      # kartu sempit: cukup nama modelnya
            name = str(kind)[:1].upper() + str(kind)[1:]
        self.text(x, y, name, F_NAME, maxw=room)
        self.limit_bar(x, y + 12 if i < 2 else y + 9, w, kind, pct, reset, base)

    def rule(self, x1, y1, x2, y2):
        """Garis pemisah tipis, sama dengan yang di kartu jaringan."""
        self.p.setPen(QPen(self.c("cardedge"), 1))
        self.p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def draw_ai(self, r, key, title, sub=""):
        x, y, w = self.inner(r)
        d = self.ai.get(key)
        if not d or not d["windows"]:
            msg = tr(d["msg"]) if d else tr("Loading…")
            if r.height() < 62:                 # baris tipis, sama bentuknya dengan kartu Gemini
                y = r.center().y()
                self.icon(key, x, y - 10, 20)
                tw = self.text(x + 30, y + 5.5, title, F_ROW, weight=QFont.DemiBold)
                self.text(x + w, y + 5, msg, F_NOTE, "sub", align="r", maxw=w - tw - 42)
                return
            y += 2 if r.height() > 98 else 0    # kartu tinggi: sejajar dengan kepala kartu di sampingnya
            self.icon(key, x, y + 13, 20)
            self.text(x + 28, y + 28.5, title, F_ROW, weight=QFont.DemiBold, maxw=w - 28)
            self.text(x, y + 55, msg, F_NOTE, "sub", maxw=w)
            return
        self.ai_head(r, key, title, d, sub)
        top = y + max(52, min(Y_LIMIT, r.height() - 26))        # kartu sangat pendek: limit pertama naik supaya barnya tetap muat
        if simple_ai():
            for i, window in enumerate(d["windows"][:2]):
                if i == 0 or top + i * SIMPLE_STEP + 12 + AI_PAD <= r.bottom():
                    if i:
                        self.rule(x, top + SIMPLE_STEP - 24.5, x + w, top + SIMPLE_STEP - 24.5)
                    self.limit_row(x, top + i * SIMPLE_STEP, w, i, window)
            return
        def fitting(space):                 # ambil yang muat, mulai dari yang terpenting
            show, room = set(), r.height() - AI_PAD
            for name, h in self.ai_parts(d, space):
                if h > room:
                    break
                show.add(name)
                room -= h
            return show
        show, space = fitting(LEGA), LEGA
        if len(fitting(RAPAT)) > len(show):         # jarak dirapatkan hanya kalau itu membuat isinya lebih lengkap
            show, space = fitting(RAPAT), RAPAT
        kind, pct, reset = d["windows"][0]
        self.limit_row(x, top, w, 0, d["windows"][0])
        y = top + 17
        if "reset" in show:
            y += AI_RESET
            self.reset_text(x, y, reset, w)
        if "pace" in show:
            y += space[0]
            self.pace_text(x, y, w, kind, pct, reset)
        for i, (kind, pct, reset) in enumerate(d["windows"][1:], 1):
            if f"w{i}" not in show:
                continue
            step = space[1 if i == 1 else 2]
            line = round(y + (step - 7) / 2) + .5       # tengah antara huruf terbawah di atasnya dan puncak judul berikutnya
            self.rule(x, line, x + w, line)
            y += step                           # isi tetap rapat ke atas walaupun kartunya tinggi
            self.limit_row(x, y, w, i, d["windows"][i])
            y += 17 if i == 1 else 13
            if i == 1 and "w1reset" in show:
                y += 20
                self.reset_text(x, y, reset, w)
            if i == 1 and "w1pace" in show:
                y += space[0]
                self.pace_text(x, y, w, kind, pct, reset)

    def limit_bar(self, x, y, w, kind, pct, reset, base):
        """Bar pemakaian. Garis kecil = waktu yang sudah lewat; bar melewati garis berarti lebih boros dari waktunya."""
        self.bar(x, y, w, pct, self.level(pct, base))
        if reset:
            tx = x + max(1, min(w - 1, w * pace(kind, pct, reset)[0]))
            self.rrect(QRectF(tx - 2.5, y - 3, 5, 10), 2, self.c("card1"))
            self.rrect(QRectF(tx - 1, y - 3, 2, 10), 1, self.c("fg"))

    def pace_text(self, x, y, w, kind, pct, reset):
        _, col, s, short = pace(kind, pct, reset)
        if col:
            self.p.setPen(Qt.NoPen)
            self.p.setBrush(self.c(col))
            self.p.drawEllipse(QPointF(x + 3.5, y - 4.5), 3.5, 3.5)
        dx = 13 if col else 0
        if QFontMetricsF(self.font(F_NOTE)).horizontalAdvance(s) > w - dx:
            s = short
        self.text(x + dx, y, s, F_NOTE, "sub" if col in (None, "green") else "fg", maxw=w - dx)

    def ai_view(self, view):
        """Ganti tampilan kartu AI. Tinggi buatan sendiri dilepas, karena isinya jadi jauh lebih pendek atau panjang."""
        if (view == "ringkas") == simple_ai():
            return
        ch = {("susunan", f"panel{i + 1}"): ", ".join(f"{k}:{self.size[k]}" + (f"x{self.tall[k]}" if k in self.tall and k not in AI else "") for k in o)
              for i, o in enumerate(self.order)}
        self.apply({("tampilan", "kartu_ai"): view, **ch})

    def reset_text(self, x, y, at, w):
        clock, left = fmt_at(at), fmt_until(at)
        fm = QFontMetricsF(self.font(F_NOTE))
        for s in (tr("Resets {0}", clock) + f" · {left}", f"{clock} · {left}", tr("Resets {0}", clock), clock):
            if fm.horizontalAdvance(s) <= w:
                break
        self.text(x, y, s, F_NOTE, "sub", maxw=w)

    # --- notifikasi ---
    def alert(self):
        levels = [int(n) for n in opt("notifikasi", "batas", "75, 90").split(",") if n.strip().isdigit()]
        try:
            with open(ALERT_PATH, encoding="utf-8") as f:
                seen = json.load(f)
        except (OSError, ValueError):
            seen = {}
        before = json.dumps(seen)
        back = []
        new = new_alerts(self.ai, seen, levels, back)
        if json.dumps(seen) != before:
            try:
                with open(ALERT_PATH, "w", encoding="utf-8") as f:
                    json.dump(seen, f)
            except OSError:
                log.exception("status notifikasi tidak tersimpan")
        for title, new in (("{0} limit is back", back if opt("notifikasi", "pulih", "ya") == "ya" else []), ("{0} limit running low", new)):
            if not new:
                continue
            line = lambda a: (f"{limit_name(a[1])}: " + tr("{0}% used", round(a[2]))
                              + (" · " + tr("Resets {0}", fmt_at(a[3])) if a[3] else ""))
            names = list(dict.fromkeys(CARDS[a[0]][0] for a in new))
            body = "\n".join((CARDS[a[0]][0] + " · " if len(names) > 1 else "") + line(a) for a in new)
            self.notify(tr(title, " + ".join(names)), body)

    def notify(self, title, body):
        """Notifikasi Windows menempel ke ikon di dekat jam. Kalau angkanya dimatikan, ikon muncul sebentar saja."""
        self.show_tray()
        self.tray_icon.showMessage(title, body, QApplication.windowIcon(), 10000)
        self.tray_timer.start()

    # --- ikon angka di dekat jam ---
    def show_tray(self):
        if not self.tray_icon:
            self.tray_icon = QSystemTrayIcon(QApplication.windowIcon(), self)
            self.tray_menu = QMenu()
            self.tray_menu.aboutToShow.connect(lambda: self.fill_menu(self.tray_menu))
            self.fill_menu(self.tray_menu)
            self.tray_icon.setContextMenu(self.tray_menu)
            self.tray_icon.activated.connect(lambda why: why == QSystemTrayIcon.Trigger and self.tray_click())
            self.tray_timer = QTimer(self, singleShot=True, interval=20000, timeout=self.update_tray)
            self.tray_key = None
        self.tray_icon.show()

    def tray_click(self):
        self.call() if self.mode == "panggil" else self.open_history()

    def update_tray(self):
        what = opt("lainnya", "tray", "logo").lower()
        if what not in TRAY and self.mode == "panggil":     # tanpa ikon, widget yang di belakang susah dipanggil
            what = "logo"
        if what not in TRAY:
            if self.tray_icon and not self.tray_timer.isActive():
                self.tray_icon.hide()
            if self.tray_icon and self.tray_key != "app":
                self.tray_key = "app"
                self.tray_icon.setIcon(QApplication.windowIcon())
            return
        self.show_tray()
        self.tray_icon.setToolTip(tray_tip(self.pc, self.ai))
        gpu, ram, claude = self.pc.get("gpu"), self.pc.get("ram"), (self.ai.get("claude") or {}).get("windows")
        val = dict(cpu=self.pc.get("cpu"), gpu=gpu and gpu["load"], ram=ram and ram["pct"], claude=claude and claude[0][1]).get(what)
        key = (what, None if val is None else round(val))
        if key != self.tray_key:
            self.tray_key = key
            self.tray_icon.setIcon(QApplication.windowIcon() if what == "logo" else tray_number(val))

    def test_alert(self):
        self.notify(tr("Notifications are working"), tr("You will get one like this when a limit runs low."))

    def draw_claude(self, r):
        self.draw_ai(r, "claude", "Claude")

    def draw_codex(self, r):
        self.draw_ai(r, "codex", "Codex")

    def draw_gemini(self, r):
        d = self.ai.get("gemini")
        if d and d["windows"] and r.height() >= 98:
            if r.width() < 350:
                self.draw_ai(r, "gemini", "Gemini", "Antigravity")
                self.hits["gemini"] = r
                return
            x, y, w = self.inner(r)
            self.ai_head(r, "gemini", "Gemini", d, "Antigravity", w if simple_ai() else w - 142)
            if simple_ai():
                self.hits["gemini"] = r
            else:
                self.gemini_button(QRectF(x + w - 132, y + 11, 132, 28), tr("Open limits page"))
            n = min(2, len(d["windows"]))
            cw = (w - 28 * (n - 1)) / n
            if n == 2:                          # berdampingan: garisnya tegak
                self.rule(x + cw + 14, y + 55, x + cw + 14, y + min(r.height() - 16, 82 if simple_ai() else 126))
            for i, (kind, pct, reset) in enumerate(d["windows"][:2]):
                cx, cy = x + i * (cw + 28), y + Y_LIMIT
                self.limit_row(cx, cy, cw, i, (kind, pct, reset))
                if simple_ai():
                    continue
                if reset and r.height() >= 115:
                    self.reset_text(cx, cy + 37, reset, cw)
                if reset and r.height() >= 138:
                    self.pace_text(cx, cy + 37 + LEGA[0], cw, kind, pct, reset)
            return
        y = r.center().y()
        self.icon("gemini", r.x() + 16, y - 10, 20)
        tw = self.text(r.x() + 46, y + 5.5, "Gemini", F_ROW, weight=QFont.DemiBold)
        wide = r.width() > 250
        w = 150 if wide else 88
        if d and d["msg"] and r.width() > 350:
            self.text(r.x() + 56 + tw, y + 5, tr(d["msg"]), F_NOTE, "sub", maxw=r.width() - w - tw - 78)
        self.gemini_button(QRectF(r.right() - w - 11, y - 14, w, 28), tr("Open limits page") if wide else tr("Open"))

    def gemini_button(self, b, label):
        self.rrect(b, 5, self.c("chip"))
        self.text(b.center().x(), b.y() + 18.5, label, F_NOTE, align="c")
        self.hits["gemini"] = b

    # --- mouse ---
    def open_settings(self):
        if not self.win:
            self.win = SettingsWindow(self, sys.modules[__name__])
        elif not self.win.isVisible():
            self.win.build()
        if self.mode == "panggil" and not self.summoned:
            self.summon()                   # perubahan langsung terlihat di widget
        self.beside(self.win)
        self.win.showNormal()
        self.win.raise_()
        self.win.activateWindow()

    def beside(self, win):
        """Widget di depan bisa menutupi jendela ini: taruh di atas widget, dan di sebelahnya kalau muat."""
        if not self.front:
            return
        me, room = self.geometry(), self.screen().availableGeometry()
        if not win.isVisible() and me.intersects(win.frameGeometry()):
            spots = [x for x in (me.right() + 16, me.left() - 16 - win.width()) if room.left() <= x <= room.right() - win.width()]
            far = room.right() - win.width() if me.center().x() < room.center().x() else room.left()
            win.move(spots[0] if spots else far, win.y())
        place(int(win.winId()), True)

    def open_history(self):
        if not self.hwin:
            self.hwin = HistoryWindow(self, fmt_at)
        self.beside(self.hwin)
        self.hwin.showNormal()
        self.hwin.raise_()
        self.hwin.activateWindow()

    def apply(self, changes):
        """Simpan dari jendela pengaturan lalu terapkan saat itu juga."""
        save_cfg(changes)
        self.mtime = None
        self.check_settings()
        self.pc_wake.set()

    def point(self, e):
        return e.position() / self.k - QPointF(M, M)

    def hit(self, pt):
        return next((k for k, r in reversed(self.hits.items()) if r.contains(pt)), None)

    def act(self, name):
        cmd, _, k = (name or "").partition(":")
        if cmd == "refresh":
            _hold.pop("agy", None)
            self.ai_wake.set()
        elif cmd == "config":
            self.open_settings()
        elif cmd == "gemini":
            QDesktopServices.openUrl(QUrl(opt("lainnya", "gemini_url", "https://gemini.google.com/usage")))
        elif cmd == "mode":
            self.choose(k)
        elif cmd == "done":
            self.set_edit(False)
        elif cmd == "reset":
            self.order, self.size, self.tall = parse_order(["", ""])
            self.store(**{x: "ya" for x in CARDS})
            self.ai_wake.set()
            self.relayout()
        elif cmd == "hide":
            self.store(**{k: "tidak"})
            self.relayout()
        elif cmd == "add":
            self.store(**{k: "ya"})
            if k in AI and k not in self.ai:
                self.ai_wake.set()
            self.relayout()

    def rise(self):
        """Widget diklik: naik ke atas jendela lain, seperti jendela biasa. True kalau tadinya di belakang."""
        if self.front:
            if self.windowHandle():
                place(int(self.winId()), True)
            return False
        self.summon()
        return True

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.press_pt = self.point(e)
        self.pressed = self.hit(self.press_pt)
        self.moved, self.start = False, e.globalPosition().toPoint()
        if self.on_corner(self.press_pt):
            self.zoom = (self.k, self.start)
            return
        corner = self.handle_at(self.press_pt)
        edge = (corner, "rb") if corner else None if self.pressed else self.edge_at(self.press_pt)
        if edge:
            self.start_resize(*edge, self.press_pt)
            return
        if self.edit and not self.pressed and self.pick(self.press_pt):
            return
        self.drag = self.start - self.pos()
        if not self.edit and self.mode is not None:
            self.press_timer.start()

    def history_card(self, pt):
        return not self.edit and self.mode is not None and any(k in self.cards and self.cards[k].contains(pt) for k in ("cpu", "gpu", "ram", "jaringan"))

    def handle_at(self, pt):
        return next((k for k, r in reversed(self.handles.items()) if r.contains(pt)), None) if self.edit else None

    def hover(self, edge):
        if edge != self.edge:
            self.edge = edge
            self.update()

    def leaveEvent(self, _):
        self.hover(None)
        self.over, self.row = False, None
        self.fade_to()

    def mouseMoveEvent(self, e):
        if self.rz:
            self.drag_resize(self.point(e))
            return
        if self.zoom:
            k0, g0 = self.zoom
            d = e.globalPosition().toPoint() - g0
            full = QPointF(W + 2 * M, self.H + 2 * M)
            k = k0 + (d.x() * full.x() + d.y() * full.y()) / (full.x() ** 2 + full.y() ** 2)
            fit = self.screen().availableGeometry().height() / full.y()
            self.k = max(.6, min(2, fit, round(k * 20) / 20))
            self.resize_window()
            self.refresh()
            return
        if self.held:
            self.cards[self.held].moveTo(self.point(e) - self.grab_off)
            return
        if self.drag is None:
            pt = self.point(e)
            if self.mode is None and self.hit(pt) != self.row:
                self.row = self.hit(pt)
                self.update()
            handle = self.handle_at(pt)
            edge = ("corner" if self.on_corner(pt) else (handle, "rb") if handle else
                    None if self.hit(pt) else self.edge_at(pt))
            self.hover(edge)
            if edge:
                self.setCursor(self.edge_cursor("rb" if edge == "corner" else edge[1]))
                return
            card = self.edit and any(r.contains(pt) for r in self.cards.values())
            self.setCursor(Qt.PointingHandCursor if self.hit(pt) or self.history_card(pt) else Qt.OpenHandCursor if card else Qt.ArrowCursor)
            return
        g = e.globalPosition().toPoint()
        if self.moved or (g - self.start).manhattanLength() > 6:
            self.moved = True
            self.press_timer.stop()
            self.move(g - self.drag)

    def mouseReleaseEvent(self, e):
        self.rose = self.rise()             # bukan saat ditekan: mengubah lapisan jendela saat itu menghilangkan lepasan tombolnya
        if e.button() != Qt.LeftButton:
            return
        self.press_timer.stop()
        if self.rz:
            if self.rz["step"] == (0, 0):       # tidak jadi ditarik
                self.order, self.size, self.tall = self.rz["before"]
            else:
                self.store()
            self.rz = None
            self.relayout()
            return
        if self.zoom:
            self.zoom = None
            self.write({("tampilan", "ukuran"): round(self.k * 100)})
            if self.win:
                self.win.rebuild()
            return
        if self.held:
            self.held = None
            self.setCursor(Qt.OpenHandCursor)
            self.store()
            return
        if self.drag is None:
            return
        self.drag = None
        if self.moved:
            self.write({("tampilan", "x"): self.x(), ("tampilan", "y"): self.y()})
        elif self.pressed:
            if self.hit(self.point(e)) == self.pressed:
                self.act(self.pressed)
        elif self.edit:
            self.set_edit(False)            # ketuk area kosong = selesai, seperti di HP
        elif self.history_card(self.point(e)) and not self.rose:       # klik pertama hanya menaikkan widget
            self.open_history()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        self.fill_menu(m)
        m.exec(e.globalPos())

    def fill_menu(self, m):
        m.clear()
        m.addAction(tr("History"), self.open_history)
        m.addAction(tr("Settings"), self.open_settings)
        m.addAction(tr("Done") if self.edit else tr("Arrange cards"), lambda: self.set_edit(not self.edit))
        m.addAction(tr("Refresh AI limits"), lambda: self.act("refresh"))
        m.addSeparator()
        m.addAction(tr("Quit"), QApplication.quit)

def main():
    os.makedirs(DATA, exist_ok=True)
    if IS_WIN:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LimitDial")
    app = QApplication(sys.argv)
    app.setApplicationName("LimitDial")
    app.setWindowIcon(QIcon(os.path.join(DIR, "ikon", "app.png")))
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(os.path.join(DATA, "widget.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        open(WAKE_PATH, "w").close()        # minta widget yang sudah berjalan membuka pengaturan
        return
    logging.basicConfig(filename=os.path.join(DATA, "widget.log"), filemode="w", level=logging.WARNING,
                        format="%(asctime)s %(message)s", encoding="utf-8")
    sys.excepthook = lambda *a: log.error("error", exc_info=a)
    for path in (WAKE_PATH, QUIT_PATH):
        if os.path.exists(path):
            os.remove(path)
    w = Widget()
    w.show()
    app.aboutToQuit.connect(w.history.save)
    app.aboutToQuit.connect(w.overlay.meter.stop)
    app.commitDataRequest.connect(lambda _: w.history.save())     # Windows dimatikan atau keluar akun
    app.exec()

if __name__ == "__main__":
    main()
