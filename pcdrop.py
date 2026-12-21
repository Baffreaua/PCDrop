import ctypes
import hmac
import json
import locale
import os
import queue
import random
import re
import secrets
import shutil
import socket
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import uuid
import webbrowser

from ctypes import wintypes
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import filedialog
from urllib.parse import quote

import pystray
import qrcode
from PIL import Image, ImageDraw, ImageTk, ImageFilter
from qrcode.image.pil import PilImage
from tkinterdnd2 import DND_FILES, TkinterDnD


APP_NAME = "PCDrop"
SHORTCUT_NAME = "PCDrop"

CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.json"

BG = "#0f1115"
CARD = "#181b22"
FG = "#f2f4f8"
MUTED = "#8b93a1"
ACCENT = "#4c8dff"
ACCENT_HOVER = "#6aa0ff"
BTN = "#232733"
BTN_HOVER = "#2c3140"

TOP_MARGIN = 10

MAX_UPLOAD = 4 * 1024 ** 3  # 4 GiB per file
MIN_FREE_SPACE = 200 * 1024 ** 2  # keep 200 MiB free on the target disk

WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

SAVE_LOCK = threading.Lock()

# Files the iPhone shortcut saves to Photos (with their real MIME type,
# so Shortcuts sees an image/video); everything else goes to Files.
MEDIA_TYPES = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "gif": "image/gif", "heic": "image/heic", "heif": "image/heif",
    "webp": "image/webp", "bmp": "image/bmp", "tif": "image/tiff",
    "tiff": "image/tiff", "mp4": "video/mp4", "mov": "video/quicktime",
    "m4v": "video/x-m4v",
}

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

dwmapi = ctypes.WinDLL("dwmapi")

user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
dwmapi.DwmSetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
]
kernel32.CreateEventW.argtypes = [
    ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR
]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.OpenEventW.restype = wintypes.HANDLE
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

GWL_STYLE = -16
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
SWP_FRAME_ONLY = 0x0027  # NOSIZE | NOMOVE | NOZORDER | FRAMECHANGED
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36

# A second launch signals this event so the running instance shows its window.
SHOW_EVENT_NAME = "PCDropShowWindow"


# ---------- Translations ----------

TRANSLATIONS = {
    "fr": {
        "open": "Ouvrir PCDrop",
        "folder": "Ouvrir le dossier",
        "quit": "Quitter",
        "regenerate": "Régénérer",
        "change_folder": "Changer le dossier",
        "folder_title": "Dossier de réception",
        "received": "Fichier reçu",
        "port_changed": "Port modifié : rescannez le QR code depuis l'iPhone.",
        "drop_hint": "Glissez des fichiers sur la fenêtre\npour les envoyer à l'iPhone",
        "pending_none": "Aucun fichier prêt à l'envoi",
        "pending_count": "{n} fichier(s) prêt(s) à l'envoi",
        "all_sent": "✓ {n} fichier(s) envoyé(s) sur l'iPhone",
    },
    "en": {
        "open": "Open PCDrop",
        "folder": "Open folder",
        "quit": "Quit",
        "regenerate": "Regenerate",
        "change_folder": "Change folder",
        "folder_title": "Download folder",
        "received": "File received",
        "port_changed": "Port changed: scan the QR code again from your iPhone.",
        "drop_hint": "Drop files on the window\nto send them to your iPhone",
        "pending_none": "No file ready to send",
        "pending_count": "{n} file(s) ready to send",
        "all_sent": "✓ {n} file(s) sent to the iPhone",
    },
    "ko": {
        "open": "PCDrop 열기",
        "folder": "폴더 열기",
        "quit": "종료",
        "regenerate": "새로고침",
        "change_folder": "저장 폴더 변경",
        "folder_title": "저장 폴더",
        "received": "파일 수신 완료",
        "port_changed": "포트가 변경되었습니다. iPhone에서 QR 코드를 다시 스캔하세요.",
        "drop_hint": "창에 파일을 끌어다 놓으면\niPhone으로 보낼 수 있습니다",
        "pending_none": "보낼 파일 없음",
        "pending_count": "보낼 파일 {n}개",
        "all_sent": "✓ iPhone으로 파일 {n}개를 보냈습니다",
    },
}


# ---------- Language ----------

def detect_system_language():
    """Detect the Windows display language."""
    try:
        lang_id = kernel32.GetUserDefaultUILanguage()
        lang_code = locale.windows_locale.get(lang_id, "").lower()

        if lang_code.startswith("fr"):
            return "fr"

        if lang_code.startswith("ko"):
            return "ko"

    except Exception:
        pass

    try:
        lang = (locale.getlocale()[0] or "").lower()

        if lang.startswith("fr"):
            return "fr"

        if lang.startswith("ko"):
            return "ko"

    except Exception:
        pass

    return "en"


def get_text(language, key):
    """Return a translated string."""
    return TRANSLATIONS.get(language, TRANSLATIONS["en"]).get(
        key, TRANSLATIONS["en"].get(key, key)
    )


# ---------- Paths and logo ----------

def desktop_dir():
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0, None, 0, buf)

        if buf.value:
            return Path(buf.value)

    except Exception:
        pass

    return Path.home() / "Desktop"


def default_save_dir():
    return desktop_dir() / APP_NAME


def find_logo():
    """Load the application PNG logo from the logo folder."""
    bases = []

    if getattr(sys, "_MEIPASS", None):
        bases.append(Path(sys._MEIPASS))

    if getattr(sys, "frozen", False):
        bases.append(Path(sys.executable).parent)

    bases.append(Path(__file__).resolve().parent)

    for base in bases:
        path = base / "logo" / "logo.png"

        if path.exists():
            try:
                return Image.open(path).convert("RGBA")
            except Exception:
                pass

    return None


# ---------- Configuration ----------

def new_config():
    return {
        "port": random.randint(49152, 65000),
        "token": secrets.token_urlsafe(12),
    }


def load_config():
    try:
        cfg = json.loads(CONFIG_FILE.read_text("utf-8"))

        if "port" in cfg and "token" in cfg:
            if not cfg.get("save_dir"):
                cfg["save_dir"] = str(default_save_dir())
                save_config(cfg)

            return cfg

    except Exception:
        pass

    cfg = new_config()
    cfg["save_dir"] = str(default_save_dir())

    save_config(cfg)
    return cfg


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg), "utf-8")


def host_name():
    return re.sub(r"\s+", "-", socket.gethostname()) + ".local"


def setup_link(cfg):
    payload = json.dumps(
        {
            "pcdrop": 1,
            "h": host_name(),
            "p": str(cfg["port"]),
            "t": cfg["token"],
        },
        separators=(",", ":"),
    )

    return (
        "shortcuts://run-shortcut?name="
        + quote(SHORTCUT_NAME, safe="")
        + "&input=text&text="
        + quote(payload, safe="")
    )


# ---------- Server ----------

def safe_filename(name):
    try:
        name = name.encode("latin-1").decode("utf-8")
    except Exception:
        pass

    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")

    if name.split(".")[0].strip().upper() in WINDOWS_RESERVED:
        name = "_" + name

    return name or "file"


def add_missing_extension(name, ext):
    """Append the extension sent by the shortcut if the name lacks it."""
    ext = re.sub(r"[^A-Za-z0-9]", "", ext or "").lower()
    current = Path(name).suffix.lower().lstrip(".")

    if not ext or current == ext:
        return name

    if {current, ext} == {"jpg", "jpeg"}:
        return name

    return f"{name}.{ext}"


def sniff_ext(path):
    """Fallback: detect the file extension from its content."""
    try:
        with open(path, "rb") as f:
            h = f.read(32)
    except Exception:
        return ""

    if h.startswith(b"\xff\xd8\xff"):
        return ".jpg"

    if h.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"

    if h.startswith(b"GIF8"):
        return ".gif"

    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return ".webp"

    if h[:4] == b"RIFF" and h[8:12] == b"WAVE":
        return ".wav"

    if h[4:8] == b"ftyp":
        brand = h[8:12]

        if brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"):
            return ".heic"

        if brand == b"avif":
            return ".avif"

        if brand == b"qt  ":
            return ".mov"

        if brand == b"M4A ":
            return ".m4a"

        return ".mp4"

    if h.startswith(b"%PDF"):
        return ".pdf"

    if h.startswith(b"BM"):
        return ".bmp"

    if h[:4] in (b"II*\x00", b"MM\x00*"):
        return ".tiff"

    if h.startswith(b"PK\x03\x04"):
        return ".zip"

    if h.startswith(b"AEA1"):
        return ".shortcut"

    if h.startswith(b"ID3") or h[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return ".mp3"

    if h.startswith(b"fLaC"):
        return ".flac"

    if h.startswith(b"OggS"):
        return ".ogg"

    return ""


def unique_path(directory, name):
    path = directory / name
    stem, suffix = path.stem, path.suffix
    i = 1

    while path.exists():
        path = directory / f"{stem} ({i}){suffix}"
        i += 1

    return path

def strip_multipart(path, content_type):
    """Remove the multipart wrapper in place, keep only the file bytes."""
    m = re.search(r'boundary="?([^";]+)"?', content_type or "", re.I)

    if not m:
        return path

    boundary = b"--" + m.group(1).encode()
    size = path.stat().st_size

    with open(path, "rb") as f:
        head = f.read(8192)

        if not head.startswith(boundary):
            return path

        sep = head.find(b"\r\n\r\n")

        if sep == -1:
            return path

        tail_size = min(size, 512)
        f.seek(size - tail_size)
        tail = f.read(tail_size)

    idx = tail.rfind(b"\r\n" + boundary)

    if idx == -1:
        return path

    start = sep + 4
    end = size - tail_size + idx
    dst = path.with_name(path.name + ".x")

    with open(path, "rb") as fi, open(dst, "wb") as fo:
        fi.seek(start)
        remaining = end - start

        while remaining > 0:
            chunk = fi.read(min(65536, remaining))

            if not chunk:
                break

            fo.write(chunk)
            remaining -= len(chunk)

    path.unlink()
    return dst


class Outbox:
    """Files waiting to be fetched by the iPhone shortcut."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def add(self, paths):
        files = []

        for p in map(Path, paths):
            if p.is_dir():
                files.extend(f for f in sorted(p.rglob("*")) if f.is_file())
            elif p.is_file():
                files.append(p)

        added = 0

        with self.lock:
            queued = {item["path"] for item in self.items.values()}

            for f in files:
                path = str(f.resolve())

                if path in queued:
                    continue

                file_id = secrets.token_hex(6)
                ext = f.suffix.lower().lstrip(".")

                self.items[file_id] = {
                    "id": file_id,
                    "name": f.name,
                    "kind": "media" if ext in MEDIA_TYPES else "file",
                    "mime": MEDIA_TYPES.get(ext, "application/octet-stream"),
                    "path": path,
                }
                queued.add(path)
                added += 1

        return added

    def list(self):
        with self.lock:
            return [
                {"id": i["id"], "name": i["name"], "kind": i["kind"]}
                for i in self.items.values()
            ]

    def get(self, file_id):
        with self.lock:
            return self.items.get(file_id)

    def remove(self, file_id):
        with self.lock:
            self.items.pop(file_id, None)

    def clear(self):
        with self.lock:
            self.items.clear()

    def __len__(self):
        with self.lock:
            return len(self.items)


class Handler(BaseHTTPRequestHandler):
    timeout = 60

    def log_message(self, *args):
        pass

    def _reply(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def _copy_body(self, out):
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            total = 0

            while True:
                size = int(
                    self.rfile.readline().split(b";")[0].strip() or b"0",
                    16,
                )

                if size == 0:
                    self.rfile.readline()
                    break

                total += size

                if total > MAX_UPLOAD:
                    raise ValueError("Upload too large")

                self._copy_n(out, size)
                self.rfile.readline()

        else:
            self._copy_n(out, int(self.headers.get("Content-Length", 0)))

    def _copy_n(self, out, remaining):
        while remaining > 0:
            chunk = self.rfile.read(min(65536, remaining))

            if not chunk:
                raise ConnectionError("Connection interrupted")

            out.write(chunk)
            remaining -= len(chunk)

    def _handle_open(self):
        try:
            length = int(self.headers.get("Content-Length", 0))

            if length > 8192:
                return self._reply(413)

            url = json.loads(self.rfile.read(length)).get("url", "")
        except Exception:
            return self._reply(400)

        if not isinstance(url, str) or not re.match(r"^https?://", url, re.I):
            return self._reply(400)

        webbrowser.open(url)
        self._reply(200)

    def _handle_upload(self):
        raw_name = self.headers.get("X-Filename", "").strip()

        if raw_name:
            name = safe_filename(raw_name)
        else:
            name = datetime.now().strftime("PCDrop %Y-%m-%d %H.%M.%S")

        name = add_missing_extension(name, self.headers.get("X-Ext", ""))
        save_dir = Path(self.server.cfg["save_dir"])

        try:
            save_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            return self._reply(500)

        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            return self._reply(400)

        if length > MAX_UPLOAD:
            return self._reply(413)

        try:
            free = shutil.disk_usage(save_dir).free
        except Exception:
            free = None

        if free is not None and free - length < MIN_FREE_SPACE:
            return self._reply(507)

        tmp = save_dir / f".part-{uuid.uuid4().hex}"

        try:
            with open(tmp, "wb") as f:
                self._copy_body(f)

            ctype = self.headers.get("Content-Type", "")

            if ctype.lower().startswith("multipart/form-data"):
                tmp = strip_multipart(tmp, ctype)

            if not Path(name).suffix:
                name += sniff_ext(tmp)

            with SAVE_LOCK:
                final = unique_path(save_dir, name)
                os.replace(tmp, final)

        except Exception:
            try:
                tmp.unlink()
            except Exception:
                pass

            return self._reply(500)

        self.server.on_receive(final.name)
        self._reply(200)

    def _handle_pending(self):
        photos, documents = [], []

        for item in self.server.outbox.list():
            path = f"/file/{item['id']}/{quote(item['name'])}"
            (photos if item["kind"] == "media" else documents).append(path)

        body = json.dumps(
            {"files": photos + documents, "photos": photos, "documents": documents}
        ).encode()

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _handle_download(self, file_id):
        outbox = self.server.outbox
        item = outbox.get(file_id)

        if not item:
            return self._reply(404)

        try:
            f = open(item["path"], "rb")
            size = os.fstat(f.fileno()).st_size
        except OSError:
            # The file was moved or deleted since it was queued.
            outbox.remove(file_id)
            self.server.on_sent(None)
            return self._reply(404)

        with f:
            # Non-media files go as octet-stream: otherwise Shortcuts turns
            # .json/.txt into a dictionary or plain text instead of a file.
            self.send_response(200)
            self.send_header("Content-Type", item["mime"])
            self.send_header("Content-Length", str(size))
            self.send_header("Connection", "close")
            self.end_headers()

            try:
                shutil.copyfileobj(f, self.wfile, 65536)
                self.wfile.flush()
            except OSError:
                return  # Interrupted: keep the file in the queue.

        outbox.remove(file_id)
        self.server.on_sent(item["name"])

    def _authorized(self):
        return hmac.compare_digest(
            self.headers.get("X-Token", "").encode(),
            self.server.token.encode(),
        )

    def do_GET(self):
        path = self.path.split("?")[0]

        if path != "/pending" and not path.startswith("/file/"):
            return self._reply(404)

        if not self._authorized():
            return self._reply(401)

        if path == "/pending":
            return self._handle_pending()

        # /file/<id>/<name>: the name is only there for Shortcuts.
        return self._handle_download(path[len("/file/"):].split("/")[0])

    def do_POST(self):
        if self.path not in ("/upload", "/open"):
            return self._reply(404)

        if not self._authorized():
            return self._reply(401)

        if self.path == "/open":
            return self._handle_open()

        return self._handle_upload()


class ReceiverServer:
    def __init__(self, cfg, on_receive, on_port_change=None, outbox=None, on_sent=None):
        self.cfg = cfg
        self.on_receive = on_receive
        self.on_port_change = on_port_change
        self.outbox = outbox if outbox is not None else Outbox()
        self.on_sent = on_sent or (lambda name: None)
        self.httpd = None

    def _bind(self):
        return ThreadingHTTPServer(("0.0.0.0", self.cfg["port"]), Handler)

    def start(self):
        # The saved port is what the iPhone shortcut knows: retry it first
        # (it may still be held for a few seconds after a restart).
        for _ in range(5):
            try:
                self.httpd = self._bind()
                break
            except OSError:
                time.sleep(1)

        while self.httpd is None:
            self.cfg["port"] = random.randint(49152, 65000)

            try:
                self.httpd = self._bind()
            except OSError:
                continue

            save_config(self.cfg)

            if self.on_port_change:
                self.on_port_change()

        self.httpd.daemon_threads = True
        self.httpd.token = self.cfg["token"]
        self.httpd.cfg = self.cfg
        self.httpd.on_receive = self.on_receive
        self.httpd.outbox = self.outbox
        self.httpd.on_sent = self.on_sent

        threading.Thread(
            target=self.httpd.serve_forever,
            daemon=True,
        ).start()

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


# ---------- Interface ----------

def make_tray_image(logo):
    if logo is not None:
        return logo.resize((64, 64), Image.LANCZOS)

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    d.rounded_rectangle((2, 2, 62, 62), radius=16, fill=ACCENT)
    d.rectangle((28, 14, 36, 34), fill="white")
    d.polygon([(18, 32), (46, 32), (32, 48)], fill="white")
    d.rectangle((18, 51, 46, 55), fill="white")

    return img


def flat_button(parent, text, command, primary=False):
    bg, hover = (ACCENT, ACCENT_HOVER) if primary else (BTN, BTN_HOVER)

    b = tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg="white",
        activebackground=hover,
        activeforeground="white",
        relief="flat",
        bd=0,
        cursor="hand2",
        font=("Segoe UI", 10, "bold" if primary else "normal"),
        pady=10,
    )

    b.bind("<Enter>", lambda e: b.config(bg=hover))
    b.bind("<Leave>", lambda e: b.config(bg=bg))

    return b


class App:
    def __init__(self):
        self.cfg = load_config()
        self.logo = find_logo()
        self.events = queue.Queue()

        self.language = self.cfg.get("language")

        if self.language not in TRANSLATIONS:
            self.language = detect_system_language()

        self.outbox = Outbox()

        self.server = ReceiverServer(
            self.cfg,
            lambda n: self.events.put(("received", n)),
            lambda: self.events.put(("port_changed", None)),
            self.outbox,
            lambda n: self.events.put(("sent", n)),
        )
        self.server.start()

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "PCDrop.PCDrop"
            )
        except Exception:
            pass

        self.root = TkinterDnD.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        # The border turns blue while files are dragged over the window.
        self.root.configure(
            bg=BG,
            highlightthickness=3,
            highlightbackground=BG,
            highlightcolor=BG,
        )
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)

        self._build_ui()

        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<DropEnter>>", lambda e: self._set_drop_border(True))
        self.root.dnd_bind("<<DropLeave>>", lambda e: self._set_drop_border(False))
        self.root.dnd_bind("<<Drop>>", self._on_drop)

        self._listen_show_requests()

        self.tray = pystray.Icon(
            APP_NAME,
            make_tray_image(self.logo),
            APP_NAME,
            self._tray_menu(),
        )

        self.tray.run_detached()
        self.root.after(150, self._poll)

    def t(self, key):
        return get_text(self.language, key)

    def _tray_menu(self):
        return pystray.Menu(
            pystray.MenuItem(
                self.t("open"),
                lambda i, m: self.events.put(("show", None)),
                default=True,
            ),
            pystray.MenuItem(
                self.t("folder"),
                lambda i, m: self.events.put(("folder", None)),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                self.t("quit"),
                lambda i, m: self.events.put(("quit", None)),
            ),
        )

    def _build_ui(self):

        if self.logo is not None:
            self.icon_photo = ImageTk.PhotoImage(
                self.logo.resize((64, 64), Image.LANCZOS)
            )
            self.root.iconphoto(True, self.icon_photo)

            self.header_photo = ImageTk.PhotoImage(
                self.logo.resize((76, 76), Image.LANCZOS)
            )

        left = tk.Frame(self.root, bg=BG)
        left.pack(side="left", fill="y", pady=(TOP_MARGIN, 24))

        right = tk.Frame(self.root, bg=BG)
        right.pack(
            side="left", fill="both", expand=True, padx=(0, 24), pady=(TOP_MARGIN, 24)
        )

        self._build_receive_column(left)
        self._build_send_column(right)

        self.language_button = tk.Button(
            self.root,
            text=self.get_language_label(),
            command=self.change_language,
            bg=BTN,
            fg="white",
            activebackground=BTN_HOVER,
            activeforeground="white",
            relief="flat",
            bd=0,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=6,
        )
        self.refresh_qr()

        # Size the window to its content.
        self.root.update_idletasks()

        w = 640
        h = self.root.winfo_reqheight()
        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2

        self.root.geometry(f"{w}x{h}+{x}+{y}")

        # Same top as the QR card and the logo.
        self.language_button.place(relx=1.0, x=-24, y=TOP_MARGIN, anchor="ne")

    def _build_receive_column(self, parent):
        card = tk.Frame(parent, bg=CARD)
        card.pack(pady=(0, 12), padx=24)

        self.qr_label = tk.Label(card, bg="white", bd=0, cursor="hand2")
        self.qr_label.pack(padx=14, pady=14)

        self.qr_visible = False
        self.qr_timer = None

        # Clicking the QR code toggles its visibility.
        self.qr_label.bind("<Button-1>", lambda event: self.toggle_qr())

        self.folder_label = tk.Label(
            parent,
            text="",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            wraplength=292,
            justify="center",
        )
        self.folder_label.pack(pady=(0, 10))

        self.regenerate_button = flat_button(
            parent,
            self.t("regenerate"),
            self.regenerate,
            primary=True,
        )
        self.regenerate_button.pack(fill="x", padx=24, pady=(0, 7))

        self.change_folder_button = flat_button(
            parent,
            self.t("change_folder"),
            self.choose_folder,
        )
        self.change_folder_button.pack(fill="x", padx=24, pady=(0, 7))

        self.open_folder_button = flat_button(
            parent,
            self.t("folder"),
            self.open_folder,
        )
        self.open_folder_button.pack(fill="x", padx=24)

    def _build_send_column(self, parent):
        if self.logo is not None:
            tk.Label(parent, image=self.header_photo, bg=BG, bd=0).pack()

        tk.Label(
            parent,
            text="PCDrop",
            bg=BG,
            fg=FG,
            font=("Segoe UI", 20, "bold"),
        ).pack(pady=(2, 0))

        self.pending_label = tk.Label(
            parent,
            text="",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.pending_label.pack(fill="x", pady=(10, 4))

        box = self.list_box = tk.Frame(parent, bg=CARD)
        box.pack(fill="both", expand=True)
        self.toast = None
        self.sent_count = 0
        self.sent_timer = None

        self.list_canvas = tk.Canvas(
            box,
            bg=CARD,
            bd=0,
            highlightthickness=0,
            yscrollincrement=20,
            height=1,  # the left column sets the window height
        )
        self.list_canvas.pack(fill="both", expand=True, padx=6, pady=6)

        self.list_frame = tk.Frame(self.list_canvas, bg=CARD)
        self.list_window = self.list_canvas.create_window(
            0, 0, window=self.list_frame, anchor="nw"
        )

        self.list_frame.bind(
            "<Configure>",
            lambda e: self.list_canvas.configure(
                scrollregion=self.list_canvas.bbox("all")
            ),
        )
        self.list_canvas.bind(
            "<Configure>",
            lambda e: self.list_canvas.itemconfigure(self.list_window, width=e.width),
        )
        self.root.bind_all("<MouseWheel>", self._on_list_wheel)

        self.empty_label = tk.Label(
            box,
            text=self.t("drop_hint"),
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 10),
            justify="center",
        )

        self.list_font = tkfont.Font(family="Segoe UI", size=9)
        self.refresh_outbox()

    def _on_list_wheel(self, event):
        if self.list_frame.winfo_height() > self.list_canvas.winfo_height():
            self.list_canvas.yview_scroll(int(-event.delta / 120), "units")

    def _ellipsize(self, text, max_px):
        """Shorten a file name in the middle, keeping its extension."""
        if self.list_font.measure(text) <= max_px:
            return text

        stem, ext = os.path.splitext(text)

        while stem and self.list_font.measure(stem + "…" + ext) > max_px:
            stem = stem[:-1]

        return stem + "…" + ext

    def get_language_label(self):
        labels = {"fr": "FR", "en": "ENG", "ko": "KR"}
        return labels.get(self.language, "ENG")

    def change_language(self):
        """Cycle through French, English and Korean."""
        languages = ["fr", "en", "ko"]
        current_index = languages.index(self.language)
        self.language = languages[(current_index + 1) % len(languages)]
        self.cfg["language"] = self.language
        save_config(self.cfg)

        self.update_ui_language()

    def update_ui_language(self):
        self.regenerate_button.config(text=self.t("regenerate"))
        self.change_folder_button.config(text=self.t("change_folder"))
        self.open_folder_button.config(text=self.t("folder"))
        self.empty_label.config(text=self.t("drop_hint"))
        self.refresh_outbox()
        self.language_button.config(text=self.get_language_label())

        self.tray.menu = self._tray_menu()

        try:
            self.tray.update_menu()
        except Exception:
            pass

    def refresh_qr(self):
        qr = qrcode.QRCode(
            border=1,
            box_size=8,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
        )

        qr.add_data(setup_link(self.cfg))
        qr.make(fit=True)

        img = qr.make_image(
            image_factory=PilImage,
            fill_color="#0f1115",
            back_color="white",
        )

        self.qr_original = img.get_image().convert("RGB").resize(
            (260, 260),
            Image.NEAREST,
        )

        self.hide_qr()
        self.folder_label.config(text=self.cfg["save_dir"])

    def display_qr(self):
        img = self.qr_original.copy()

        if not self.qr_visible:
            img = img.filter(ImageFilter.GaussianBlur(radius=10))

        self.qr_photo = ImageTk.PhotoImage(img)
        self.qr_label.config(image=self.qr_photo)

    def toggle_qr(self):
        if self.qr_visible:
            self.hide_qr()
            return

        self.qr_visible = True
        self.display_qr()

        # Automatically hide the QR code after 5 seconds.
        if self.qr_timer is not None:
            self.root.after_cancel(self.qr_timer)

        self.qr_timer = self.root.after(5000, self.hide_qr)

    def hide_qr(self):
        self.qr_visible = False

        if self.qr_timer is not None:
            self.root.after_cancel(self.qr_timer)
            self.qr_timer = None

        self.display_qr()

    def _set_drop_border(self, active):
        color = ACCENT if active else BG
        self.root.configure(highlightbackground=color, highlightcolor=color)
        return "copy"

    def _on_drop(self, event):
        self._set_drop_border(False)
        self.add_files(self.root.tk.splitlist(event.data))
        return "copy"

    def _style_title_bar(self):
        """Dark title bar blended with the window, with only the close button."""
        hwnd = user32.GetParent(self.root.winfo_id())

        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        user32.SetWindowLongPtrW(
            hwnd, GWL_STYLE, style & ~(WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        )

        bg = int(BG[5:7] + BG[3:5] + BG[1:3], 16)  # COLORREF is 0x00BBGGRR

        for attr, value in (
            (DWMWA_USE_IMMERSIVE_DARK_MODE, 1),
            (DWMWA_CAPTION_COLOR, bg),
            (DWMWA_TEXT_COLOR, bg),  # hide the title text
        ):
            v = ctypes.c_int(value)
            dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)

        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAME_ONLY)

    def _listen_show_requests(self):
        event = kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)

        def wait():
            while kernel32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
                self.events.put(("show", None))

        threading.Thread(target=wait, daemon=True).start()

    def show(self):
        self.refresh_qr()
        self.root.deiconify()
        self.root.update_idletasks()
        self._style_title_bar()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def regenerate(self):
        self.server.stop()
        self.cfg.update(new_config())
        save_config(self.cfg)
        self.server.start()
        self.refresh_qr()

    def choose_folder(self):
        initial = (
            self.cfg["save_dir"]
            if Path(self.cfg["save_dir"]).exists()
            else str(desktop_dir())
        )

        chosen = filedialog.askdirectory(
            parent=self.root,
            initialdir=initial,
            title=self.t("folder_title"),
            mustexist=False,
        )

        if chosen:
            self.cfg["save_dir"] = str(Path(chosen))
            save_config(self.cfg)
            self.folder_label.config(text=self.cfg["save_dir"])

    def _report_sent(self):
        self.sent_timer = None

        if not self.sent_count or len(self.outbox):
            return

        message = self.t("all_sent").format(n=self.sent_count)
        self.sent_count = 0

        if self.root.state() == "normal":
            self.show_toast(message)
        else:
            try:
                self.tray.notify(message, APP_NAME)
            except Exception:
                pass

    def show_toast(self, message, duration=2000):
        """Small popup at the bottom of the file list, gone after `duration` ms."""
        if self.toast is not None:
            self.toast.destroy()

        self.toast = tk.Label(
            self.list_box,
            text=message,
            bg=ACCENT,
            fg="white",
            font=("Segoe UI", 9, "bold"),
            padx=14,
            pady=7,
        )
        self.toast.place(relx=0.5, rely=1.0, y=-12, anchor="s")

        toast = self.toast
        self.root.after(duration, lambda: toast.destroy())

    def add_files(self, paths):
        self.outbox.add(paths)
        self.refresh_outbox()

    def remove_file(self, file_id):
        self.outbox.remove(file_id)
        self.refresh_outbox()

    def refresh_outbox(self):
        items = self.outbox.list()

        for child in self.list_frame.winfo_children():
            child.destroy()

        for item in items:
            row = tk.Frame(self.list_frame, bg=CARD)
            row.pack(fill="x", pady=1)

            close = tk.Label(
                row,
                text="✕",
                bg=CARD,
                fg=MUTED,
                font=("Segoe UI", 9),
                cursor="hand2",
                padx=6,
            )
            close.pack(side="right")
            close.bind("<Button-1>", lambda e, i=item["id"]: self.remove_file(i))
            close.bind("<Enter>", lambda e, c=close: c.config(fg="#ff6b6b"))
            close.bind("<Leave>", lambda e, c=close: c.config(fg=MUTED))

            tk.Label(
                row,
                text=self._ellipsize(item["name"], 220),
                bg=CARD,
                fg=FG,
                font=self.list_font,
                anchor="w",
            ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        if items:
            self.empty_label.place_forget()
        else:
            self.list_canvas.yview_moveto(0)
            self.empty_label.place(relx=0.5, rely=0.5, anchor="center")

        self.pending_label.config(
            text=self.t("pending_count").format(n=len(items))
            if items
            else self.t("pending_none")
        )

    def open_folder(self):
        d = Path(self.cfg["save_dir"])
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(d)

    def quit(self):
        self.server.stop()
        self.tray.stop()
        self.root.destroy()

    def _poll(self):
        try:
            while True:
                kind, data = self.events.get_nowait()

                if kind == "show":
                    self.show()

                elif kind == "folder":
                    self.open_folder()

                elif kind == "received":
                    try:
                        self.tray.notify(data, self.t("received"))
                    except Exception:
                        pass

                elif kind == "port_changed":
                    try:
                        self.tray.notify(self.t("port_changed"), APP_NAME)
                    except Exception:
                        pass

                    self.show()

                elif kind == "add_files":
                    self.add_files(data)

                elif kind == "sent":
                    self.refresh_outbox()

                    if data:
                        self.sent_count += 1

                    # Wait a moment so files fetched in a row give one message.
                    if self.sent_timer is not None:
                        self.root.after_cancel(self.sent_timer)

                    self.sent_timer = self.root.after(800, self._report_sent)

                elif kind == "quit":
                    return self.quit()

        except queue.Empty:
            pass

        self.root.after(150, self._poll)

    def run(self):
        self.root.mainloop()


# ---------- Application entry point ----------

def already_running():
    global _instance_mutex
    _instance_mutex = kernel32.CreateMutexW(None, False, "PCDropSingleInstance")
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def show_running_instance():
    event = kernel32.OpenEventW(0x0002, False, SHOW_EVENT_NAME)  # EVENT_MODIFY_STATE

    if event:
        kernel32.SetEvent(event)
        kernel32.CloseHandle(event)


if __name__ == "__main__":
    if already_running():
        show_running_instance()
        sys.exit(0)

    App().run()