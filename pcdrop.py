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
import uuid
import webbrowser

from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import filedialog
from urllib.parse import quote

import pystray
import qrcode
from PIL import Image, ImageDraw, ImageTk, ImageFilter
from qrcode.image.pil import PilImage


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

MAX_UPLOAD = 4 * 1024 ** 3  # 4 GiB per file
MIN_FREE_SPACE = 200 * 1024 ** 2  # keep 200 MiB free on the target disk

WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

SAVE_LOCK = threading.Lock()

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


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

    def do_POST(self):
        if self.path not in ("/upload", "/open"):
            return self._reply(404)

        token = self.headers.get("X-Token", "")

        if not hmac.compare_digest(
            token.encode(),
            self.server.token.encode(),
        ):
            return self._reply(401)

        if self.path == "/open":
            return self._handle_open()

        return self._handle_upload()


class ReceiverServer:
    def __init__(self, cfg, on_receive, on_port_change=None):
        self.cfg = cfg
        self.on_receive = on_receive
        self.on_port_change = on_port_change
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

        self.server = ReceiverServer(
            self.cfg,
            lambda n: self.events.put(("received", n)),
            lambda: self.events.put(("port_changed", None)),
        )
        self.server.start()

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "PCDrop.PCDrop"
            )
        except Exception:
            pass

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.root.withdraw)

        self._build_ui()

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
        w, h = 340, 655

        x = (self.root.winfo_screenwidth() - w) // 2
        y = (self.root.winfo_screenheight() - h) // 2

        self.root.geometry(f"{w}x{h}+{x}+{y}")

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
        self.language_button.place(x=12, y=17)

        if self.logo is not None:
            self.icon_photo = ImageTk.PhotoImage(
                self.logo.resize((64, 64), Image.LANCZOS)
            )
            self.root.iconphoto(True, self.icon_photo)

            self.header_photo = ImageTk.PhotoImage(
                self.logo.resize((76, 76), Image.LANCZOS)
            )

            tk.Label(
                self.root,
                image=self.header_photo,
                bg=BG,
                bd=0,
            ).pack(pady=(19, 0))

            title_pad = (6, 2)
        else:
            title_pad = (65, 2)

        tk.Label(
            self.root,
            text="PCDrop",
            bg=BG,
            fg=FG,
            font=("Segoe UI", 20, "bold"),
        ).pack(pady=title_pad)

        card = tk.Frame(self.root, bg=CARD)
        card.pack(pady=12, padx=24)

        self.qr_label = tk.Label(card, bg="white", bd=0, cursor="hand2")
        self.qr_label.pack(padx=14, pady=14)

        self.qr_visible = False
        self.qr_timer = None

        # Clicking the QR code toggles its visibility.
        self.qr_label.bind("<Button-1>", lambda event: self.toggle_qr())

        self.folder_label = tk.Label(
            self.root,
            text="",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
            wraplength=292,
            justify="center",
        )
        self.folder_label.pack(pady=(0, 10))

        self.regenerate_button = flat_button(
            self.root,
            self.t("regenerate"),
            self.regenerate,
            primary=True,
        )
        self.regenerate_button.pack(fill="x", padx=24, pady=(0, 7))

        self.change_folder_button = flat_button(
            self.root,
            self.t("change_folder"),
            self.choose_folder,
        )
        self.change_folder_button.pack(fill="x", padx=24, pady=(0, 7))

        self.open_folder_button = flat_button(
            self.root,
            self.t("folder"),
            self.open_folder,
        )
        self.open_folder_button.pack(fill="x", padx=24)

        self.refresh_qr()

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

    def show(self):
        self.refresh_qr()
        self.root.deiconify()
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


if __name__ == "__main__":
    if already_running():
        sys.exit(0)

    App().run()