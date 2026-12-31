# -*- coding: utf-8 -*-
import os
import sys
import json
import time
import uuid
import hashlib
import calendar
import traceback
import winreg
import subprocess
import threading
import urllib.request
from datetime import datetime, timedelta, timezone

import vdf
from PyQt6.QtCore import Qt, QSize, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QPixmap, QCursor, QFont, QFontDatabase, QIcon, QPainter, QColor,
    QPainterPath
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QScrollArea, QFrame, QProgressBar, QSizePolicy,
    QLineEdit, QDialog, QButtonGroup, QStackedWidget
)

API_STATS_URL = "http://oh2-2.uniplex.xyz:3006/api/stats/{steamid}"
API_TIMEOUT = 4.0
AVATAR_TIMEOUT = 3.0

CACHE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SSWITCH")
CACHE_FILE = os.path.join(CACHE_DIR, "profiles.json")
BANS_FILE = os.path.join(CACHE_DIR, "bans.json")
AVATAR_DIR = os.path.join(CACHE_DIR, "avatars")
LOG_FILE = os.path.join(CACHE_DIR, "sswitch.log")

FONT_FILE = "fa-solid-900.ttf"
ICON_FILE = "app.ico"

# Paleta: escala zinc neutra + acentos apagados de la misma luminosidad
COLOR_WHITE = "#FAFAFA"
COLOR_SILVER = "#A1A1AA"
COLOR_MUTED = "#71717A"
COLOR_RED = "#F08A8A"
COLOR_GREEN = "#8FD9A8"
COLOR_YELLOW = "#E5C07B"

BAN_FMT = "%Y-%m-%d %H:%M:%S"

# Font Awesome 6 Free (Solid) - códigos de glifos
FA_FAMILY = "Font Awesome 6 Free"
FA = {
    "shuffle": "\uf074",
    "users": "\uf0c0",
    "ban": "\uf05e",
    "flag": "\uf024",
    "gift": "\uf06b",
    "check": "\uf058",
    "xmark": "\uf057",
    "star": "\uf005",
    "search": "\uf002",
    "refresh": "\uf021",
    "play": "\uf04b",
    "clock": "\uf017",
    "lock": "\uf023",
    "user": "\uf007",
    "chevron": "\uf054",
    "circle": "\uf111",
    "copy": "\uf0c5",
    "check_simple": "\uf00c",
}

# ---------- algoritmo Friend Code CS2 ----------

_FC_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def steamid64_to_friend_code(steamid64: str) -> str:
    """Convierte un SteamID64 al código de amigo de CS2 (formato XXXXX-XXXX)."""
    try:
        sid = int(str(steamid64).strip())
        if sid < 76561197960265728:
            return "—"
        account_id = sid & 0xFFFFFFFF
        return _encode_csgo_friend_code(account_id)
    except Exception:
        return "—"


def _encode_csgo_friend_code(account_id: int) -> str:
    """Codificación exacta de CS:GO/CS2 Friend Code (AccountID uint32 -> XXXXX-XXXX)."""
    def _hash_steamid(acc_id: int) -> int:
        # Equivalent to Steam's C++ HashSteamID
        s = (acc_id | 0x0110000100000000).to_bytes(8, byteorder="little")
        h = hashlib.md5(b"CSGO" + s[:4]).digest()
        return int.from_bytes(h[:4], byteorder="little")

    alnum = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    s = account_id | 0x4353474F00000000  # "CSGO" prefix in LE
    digest = hashlib.md5(s.to_bytes(8, "little")).digest()
    h32 = int.from_bytes(digest[:4], "little")

    res = 0
    for i in range(8):
        id_nibble = (account_id >> (i * 4)) & 0xF
        h_nibble = (h32 >> i) & 0x1
        res = (res << 4) | id_nibble
        res = (res << 1) | h_nibble

    code = ""
    tmp = res
    for i in range(9):
        if i == 5:
            code += "-"
        code += alnum[tmp & 0x1F]
        tmp >>= 5
    return code


# ---------- log ----------

def log(msg: str):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def _excepthook(exc_type, exc, tb):
    log("EXCEPCIÓN NO CAPTURADA:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))


sys.excepthook = _excepthook


# ---------- recursos / iconos ----------

def resource_path(filename: str) -> str:
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, filename)


def app_icon() -> QIcon:
    """Carga el icono compartido que descarga el loader en la caché permanente."""
    candidates = (
        os.path.join(CACHE_DIR, ICON_FILE),
        resource_path(ICON_FILE),
    )
    for path in candidates:
        if os.path.isfile(path):
            icon = QIcon(path)
            if not icon.isNull():
                return icon
    log("Icono de aplicación no encontrado: " + " | ".join(candidates))
    return QIcon()


def load_fonts():
    path = resource_path(FONT_FILE)
    if not os.path.exists(path):
        log(f"Fuente Font Awesome no encontrada: {path}")
        return
    font_id = QFontDatabase.addApplicationFont(path)
    if font_id < 0:
        log(f"No se pudo cargar la fuente: {path}")


def fa_pixmap(char: str, color: str, size: int = 16) -> QPixmap:
    """Glifo Font Awesome nítido: se pinta al doble y se marca como 2x."""
    ratio = 2
    px = max(8, int(size)) * ratio
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    font = QFont(FA_FAMILY)
    font.setPixelSize(max(9, int(size * 1.84)))
    font.setWeight(QFont.Weight.Black)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, char)
    painter.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def fa_icon(char: str, color: str, size: int = 16) -> QIcon:
    return QIcon(fa_pixmap(char, color, size))


def app_logo_pixmap(size: int = 22, color: str = COLOR_WHITE) -> QPixmap:
    return fa_pixmap(FA["lock"], color, size)


RANKS_DIR = "ranks"
RANK_MIN = 1
RANK_MAX = 40


def rank_pixmap(level, size: int = 22) -> QPixmap:
    try:
        lvl = int(level)
    except (TypeError, ValueError):
        lvl = None

    if lvl is not None:
        lvl = max(RANK_MIN, min(RANK_MAX, lvl))
        path = resource_path(os.path.join(RANKS_DIR, "%d.png" % lvl))
        pm = QPixmap(path)
        if not pm.isNull():
            return pm.scaled(
                size, size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

    return fa_pixmap(FA["star"], COLOR_WHITE, size)


def rank_icon(level, size: int = 22) -> QIcon:
    return QIcon(rank_pixmap(level, size))


# ---------- fechas de baneo ----------

def _last_sunday(year: int, month: int) -> datetime:
    last_day = calendar.monthrange(year, month)[1]
    d = datetime(year, month, last_day, tzinfo=timezone.utc)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def madrid_offset_hours(dt_utc: datetime) -> int:
    start = _last_sunday(dt_utc.year, 3).replace(hour=1)
    end = _last_sunday(dt_utc.year, 10).replace(hour=1)
    return 2 if start <= dt_utc < end else 1


def to_madrid_str(dt_utc: datetime) -> str:
    offset = madrid_offset_hours(dt_utc)
    local = dt_utc + timedelta(hours=offset)
    zone = "CEST" if offset == 2 else "CET"
    return f"{local.strftime(BAN_FMT)} {zone}"


def parse_ban_date(text: str) -> datetime | None:
    if not text:
        return None
    s = text.strip().upper()
    for suffix in (" GMT", " UTC"):
        if s.endswith(suffix):
            s = s[: -len(suffix)].strip()
    s = s.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def format_remaining(total_seconds: float) -> str:
    secs = max(0, int(total_seconds))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    if days:
        return f"{days}d {hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


# ---------- Steam: rutas y cuentas ----------

def get_steam_path() -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            path, _ = winreg.QueryValueEx(key, "SteamPath")
            if path and os.path.exists(path):
                return os.path.normpath(path)
    except OSError:
        pass

    for candidate in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        if os.path.exists(candidate):
            return candidate
    return ""


def get_saved_accounts(steam_path: str) -> list[dict]:
    vdf_path = os.path.join(steam_path, "config", "loginusers.vdf")
    if not os.path.exists(vdf_path):
        return []

    try:
        with open(vdf_path, "r", encoding="utf-8", errors="ignore") as f:
            data = vdf.load(f)
    except Exception:
        return []

    users = data.get("users") or data.get("Users") or {}
    accounts = []

    for steamid, info in users.items():
        if not isinstance(info, dict):
            continue
        account_name = info.get("AccountName") or ""
        persona_name = info.get("PersonaName") or account_name or str(steamid)
        if account_name:
            accounts.append({
                "steamid": str(steamid),
                "account_name": account_name,
                "display_name": persona_name,
                "friend_code": steamid64_to_friend_code(str(steamid)),
            })

    return accounts


# ---------- caché ----------

def load_cache() -> dict:
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cache(cache: dict):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
        os.replace(tmp, CACHE_FILE)
    except Exception:
        pass


def load_bans() -> dict:
    try:
        with open(BANS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return {str(k): str(v) for k, v in data.items() if v}
    except Exception:
        return {}


def save_bans(bans: dict):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = BANS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(bans, f, ensure_ascii=False, indent=2)
        os.replace(tmp, BANS_FILE)
    except Exception:
        pass


def avatar_file(steamid: str) -> str:
    return os.path.join(AVATAR_DIR, f"{steamid}.img")


# ---------- red ----------

def _http_get_bytes(url: str, timeout: float) -> bytes | None:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "SSWITCH/1.0",
                "Accept": "image/*,*/*",
            }
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


def fetch_api_profile(steamid: str, known_avatar_url: str | None, attempts: int = 3) -> dict | None:
    url = API_STATS_URL.format(steamid=steamid)
    payload = None

    for i in range(1, attempts + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "SSWITCH/1.0",
                    "Accept": "application/json",
                }
            )
            with urllib.request.urlopen(req, timeout=API_TIMEOUT) as resp:
                status = resp.status
                raw = resp.read()

            payload = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(payload, dict):
                raise ValueError(f"la respuesta no es un objeto JSON (HTTP {status}): {raw[:200]!r}")
            break
        except Exception as e:
            log(f"[{steamid}] intento {i}/{attempts} falló: {type(e).__name__}: {e}")
            payload = None
            time.sleep(0.5 * i)

    if payload is None:
        log(f"[{steamid}] sin datos tras {attempts} intentos")
        return None

    avatar_url = payload.get("avatar")
    if isinstance(avatar_url, str) and avatar_url.startswith(("http://", "https://")):
        path = avatar_file(steamid)
        if avatar_url != known_avatar_url or not os.path.exists(path):
            img = _http_get_bytes(avatar_url, AVATAR_TIMEOUT)
            if img:
                try:
                    os.makedirs(AVATAR_DIR, exist_ok=True)
                    with open(path, "wb") as f:
                        f.write(img)
                except OSError as e:
                    log(f"[{steamid}] no se pudo guardar el avatar: {e}")
            else:
                log(f"[{steamid}] no se pudo descargar el avatar")

    return payload


# ---------- Steam: procesos y lanzamiento ----------

def _is_process_running(name: str) -> bool:
    if os.name != "nt":
        return False
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"],
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).decode("utf-8", errors="ignore").lower()
        return name.lower() in out
    except Exception:
        return False


def _wait_steam_exit(timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not (_is_process_running("steam.exe") or _is_process_running("steamwebhelper.exe")):
            return True
        time.sleep(0.25)
    return False


def launch_steam_account(steam_path: str, account_name: str):
    if not steam_path or not account_name:
        return

    steam_exe = os.path.join(steam_path, "steam.exe")
    if not os.path.exists(steam_exe):
        return

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    try:
        for proc_name in ("steamwebhelper.exe", "steam.exe"):
            subprocess.run(
                ["taskkill", "/F", "/T", "/IM", proc_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )

        if not _wait_steam_exit():
            log("[launch] Steam no terminó tras 15 s; se lanza igualmente")

        time.sleep(1.0)

        subprocess.Popen(
            [steam_exe, "-login", account_name],
            cwd=steam_path,
            creationflags=creationflags,
        )
        log(f"[launch] lanzado {account_name}")
    except Exception as e:
        log(f"[launch] error: {type(e).__name__}: {e}")


# ---------- sincronización ----------

class ProfileSyncThread(QThread):
    profile_loaded = pyqtSignal(int, str, object)
    sync_finished = pyqtSignal(int)

    def __init__(self, generation: int, jobs: list[tuple[str, str | None]]):
        super().__init__()
        self.generation = generation
        self.jobs = jobs

    def run(self):
        for sid, known in self.jobs:
            if self.isInterruptionRequested():
                break
            payload = fetch_api_profile(sid, known)
            self.profile_loaded.emit(self.generation, sid, payload)

        self.sync_finished.emit(self.generation)


# ---------- diálogo etiqueta VAC LIVE ----------

class BanDialog(QDialog):
    def __init__(self, parent, current_value: str = ""):
        super().__init__(parent)
        self.value: str | None = None
        self.cleared = False

        self.setWindowTitle("SSWITCH")
        icon = app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.setModal(True)
        self.setFixedWidth(360)

        self.setStyleSheet("""
            QDialog {
                background-color: #111111;
                border: 1px solid #262626;
                border-radius: 14px;
            }
            QLabel {
                color: #F4F4F5;
                font-family: 'Segoe UI';
                font-size: 9pt;
            }
            QLabel#dlgTitle {
                font-size: 11.5pt;
                font-weight: 700;
                color: #FFFFFF;
            }
            QLabel#hint {
                color: #71717A;
                font-size: 8pt;
            }
            QLabel#example {
                color: #E4E4E7;
                font-family: Consolas, 'Courier New';
                font-size: 8.6pt;
            }
            QLabel#error {
                color: #F08A8A;
                font-size: 8pt;
            }
            QLineEdit {
                background-color: #0A0A0A;
                border: 1px solid #2E2E2E;
                border-radius: 10px;
                color: #FFFFFF;
                padding: 6px 10px;
                font-family: Consolas, 'Courier New';
                font-size: 9pt;
                selection-background-color: #FFFFFF;
                selection-color: #0A0A0A;
            }
            QLineEdit:focus {
                border: 1px solid #FFFFFF;
            }
            QPushButton {
                font-family: 'Segoe UI';
                font-size: 8.6pt;
                font-weight: 600;
                padding: 6px 14px;
                border-radius: 9px;
            }
            QPushButton#primary {
                background-color: #FFFFFF;
                color: #0A0A0A;
                border: none;
            }
            QPushButton#primary:hover {
                background-color: #E4E4E7;
            }
            QPushButton#ghost {
                background-color: #1D1D1D;
                color: #E4E4E7;
                border: 1px solid #2E2E2E;
            }
            QPushButton#ghost:hover {
                border: 1px solid #FFFFFF;
                color: #FFFFFF;
            }
            QPushButton#danger {
                background-color: transparent;
                color: #F08A8A;
                border: 1px solid #4A2A2A;
            }
            QPushButton#danger:hover {
                border: 1px solid #F08A8A;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(8)

        title = QLabel("Etiqueta VAC LIVE")
        title.setObjectName("dlgTitle")
        layout.addWidget(title)

        hint = QLabel(
            "Indica hasta cuándo dura la etiqueta en GMT. "
            "La cuenta atrás se muestra en hora de España."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addSpacing(2)

        example = QLabel("Ejemplo: 2027-04-21 20:25:40 GMT")
        example.setObjectName("example")
        layout.addWidget(example)

        self.input = QLineEdit()
        self.input.setPlaceholderText("YYYY-MM-DD HH:MM:SS GMT")
        self.input.setText(current_value or "")
        layout.addWidget(self.input)

        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.hide()
        layout.addWidget(self.error)

        layout.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(6)

        if current_value:
            btn_clear = QPushButton("Quitar")
            btn_clear.setObjectName("danger")
            btn_clear.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
            btn_clear.clicked.connect(self._on_clear)
            buttons.addWidget(btn_clear)

        buttons.addStretch()

        btn_cancel = QPushButton("Cancelar")
        btn_cancel.setObjectName("ghost")
        btn_cancel.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_cancel.clicked.connect(self.reject)
        buttons.addWidget(btn_cancel)

        btn_ok = QPushButton("Guardar")
        btn_ok.setObjectName("primary")
        btn_ok.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self._on_accept)
        buttons.addWidget(btn_ok)

        layout.addLayout(buttons)

        self.input.setFocus()
        self.input.selectAll()
        self.input.returnPressed.connect(self._on_accept)

    def _on_accept(self):
        text = self.input.text().strip()
        if not text:
            self.cleared = True
            self.accept()
            return

        dt = parse_ban_date(text)
        if dt is None:
            self.error.setText("Formato no válido. Usa: 2027-04-21 20:25:40 GMT")
            self.error.show()
            return

        self.value = dt.strftime(BAN_FMT)
        self.accept()

    def _on_clear(self):
        self.cleared = True
        self.accept()


# ---------- utilidades de interfaz ----------

def random_run_name() -> str:
    return uuid.uuid4().hex[:10]


def repolish(widget: QWidget):
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def copy_to_clipboard(text: str):
    if not text or text == "—":
        return
    cb = QApplication.clipboard()
    if cb is not None:
        cb.setText(text)


def circular_avatar(path: str, size: int) -> QPixmap:
    ratio = 2
    px = size * ratio
    out = QPixmap(px, px)
    out.fill(Qt.GlobalColor.transparent)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    clip = QPainterPath()
    clip.addEllipse(0.0, 0.0, float(px), float(px))
    painter.setClipPath(clip)

    pm = QPixmap(path) if path and os.path.exists(path) else QPixmap()
    if not pm.isNull():
        scaled = pm.scaled(
            px, px,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        sx = max(0, (scaled.width() - px) // 2)
        sy = max(0, (scaled.height() - px) // 2)
        painter.drawPixmap(0, 0, scaled.copy(sx, sy, px, px))
    else:
        painter.fillRect(0, 0, px, px, QColor("#1F1F1F"))
        font = QFont(FA_FAMILY)
        font.setPixelSize(int(px * 0.42))
        font.setWeight(QFont.Weight.Black)
        painter.setFont(font)
        painter.setPen(QColor("#52525B"))
        painter.drawText(0, 0, px, px, Qt.AlignmentFlag.AlignCenter, FA["user"])

    painter.end()
    out.setDevicePixelRatio(ratio)
    return out


class ElidedLabel(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full_text = text or ""
        super().setText(self._full_text)

    def set_full_text(self, text: str):
        self._full_text = text or ""
        self._apply_elide()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self):
        fm = self.fontMetrics()
        width = max(20, self.width())
        super().setText(fm.elidedText(self._full_text, Qt.TextElideMode.ElideRight, width))


class CopyableValue(QFrame):
    """Muestra un valor y permite copiarlo con 1 clic, con feedback visual."""
    def __init__(self, mono: bool = False, parent=None):
        super().__init__(parent)
        self._raw_value = ""
        self.setObjectName("copyChip")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setToolTip("Clic para copiar")
        self.setFixedHeight(26)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 9, 0)
        lay.setSpacing(6)

        self.lbl = QLabel("—")
        font_family = "Consolas, 'Courier New'" if mono else "'Segoe UI'"
        self.lbl.setStyleSheet(
            f"color: #F4F4F5; font-size: 8.6pt; font-weight: 600; "
            f"font-family: {font_family}; background: transparent; border: none;"
        )
        self.icon = QLabel()
        self.icon.setFixedSize(10, 10)
        self.icon.setPixmap(fa_pixmap(FA["copy"], "#71717A", 10))
        self.icon.setStyleSheet("background: transparent; border: none;")

        lay.addWidget(self.lbl)
        lay.addWidget(self.icon)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._reset_icon)

        self.setStyleSheet("""
            QFrame#copyChip {
                background: #181818;
                border: 1px solid #2A2A2A;
                border-radius: 11px;
            }
            QFrame#copyChip:hover {
                background: #222222;
                border: 1px solid #52525B;
            }
        """)

    def set_text(self, display: str, raw: str | None = None):
        self.lbl.setText(display)
        self._raw_value = raw if raw is not None else display
        enabled = bool(self._raw_value and self._raw_value != "—")
        self.icon.setVisible(enabled)
        self.setCursor(
            QCursor(Qt.CursorShape.PointingHandCursor)
            if enabled else QCursor(Qt.CursorShape.ArrowCursor)
        )
        self.setToolTip("Clic para copiar" if enabled else "")

    def _reset_icon(self):
        self.icon.setPixmap(fa_pixmap(FA["copy"], "#71717A", 10))
        self.lbl.setStyleSheet(self.lbl.styleSheet().replace(COLOR_GREEN, "#F4F4F5"))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._raw_value and self._raw_value != "—":
            copy_to_clipboard(self._raw_value)
            self.icon.setPixmap(fa_pixmap(FA["check_simple"], COLOR_GREEN, 10))
            self.lbl.setStyleSheet(self.lbl.styleSheet().replace("#F4F4F5", COLOR_GREEN))
            self._reset_timer.start(1100)
        super().mousePressEvent(event)


class StatusPill(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("statusPill")
        self.setFixedHeight(26)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 0, 10, 0)
        lay.setSpacing(5)

        self.icon = QLabel()
        self.icon.setFixedSize(10, 10)
        self.icon.setStyleSheet("background: transparent; border: none;")
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text_lbl = QLabel("")
        self.text_lbl.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(self.icon)
        lay.addWidget(self.text_lbl)
        self.hide()

    def set_status(self, icon_char: str, text: str, color: str, pixmap=None):
        if pixmap is not None:
            size = pixmap.deviceIndependentSize().toSize()
            self.icon.setFixedSize(size)
            self.icon.setPixmap(pixmap)
            self.icon.show()
        elif icon_char:
            self.icon.setFixedSize(10, 10)
            self.icon.setPixmap(fa_pixmap(icon_char, color, 10))
            self.icon.show()
        else:
            self.icon.clear()
            self.icon.hide()

        self.text_lbl.setText(text)
        self.text_lbl.setStyleSheet(
            "background: transparent; border: none; color: %s; "
            "font-size: 8.2pt; font-weight: 600;" % color
        )
        c = QColor(color)
        self.setStyleSheet(
            "QFrame#statusPill { background: rgba(%d,%d,%d,26); "
            "border: 1px solid rgba(%d,%d,%d,80); border-radius: 10px; }"
            % (c.red(), c.green(), c.blue(), c.red(), c.green(), c.blue())
        )
        self.show()


class AccountCard(QFrame):
    clicked = pyqtSignal(str)
    double_clicked = pyqtSignal(str)

    def __init__(self, sid: str, parent=None):
        super().__init__(parent)
        self.sid = sid
        self.setObjectName("accountCard")
        self.setProperty("selected", "false")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedHeight(62)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 6, 10, 6)
        lay.setSpacing(10)

        self.avatar = QLabel()
        self.avatar.setFixedSize(46, 46)
        self.avatar.setStyleSheet("background: transparent; border: none;")
        self.avatar.setPixmap(circular_avatar("", 46))
        lay.addWidget(self.avatar)

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(0)

        self.name = ElidedLabel("")
        self.name.setStyleSheet(
            "color: #FAFAFA; font-size: 9.6pt; font-weight: 600; "
            "background: transparent; border: none;"
        )
        self.sub = QLabel("")
        self.sub.setStyleSheet(
            "color: #A1A1AA; font-size: 8pt; background: transparent; border: none;"
        )
        text_box.addWidget(self.name)
        text_box.addWidget(self.sub)
        lay.addLayout(text_box, 1)

        self.level_pill = QFrame()
        self.level_pill.setObjectName("levelPill")
        self.level_pill.setFixedHeight(28)
        lp = QHBoxLayout(self.level_pill)
        lp.setContentsMargins(6, 0, 9, 0)
        lp.setSpacing(5)

        self.level_icon = QLabel()
        self.level_icon.setFixedSize(22, 22)
        self.level_icon.setStyleSheet("background: transparent; border: none;")
        self.level_icon.setPixmap(rank_pixmap(None, 22))

        self.level_lbl = QLabel("–")
        self.level_lbl.setStyleSheet(
            "color: #FAFAFA; font-size: 8.6pt; font-weight: 700; "
            "background: transparent; border: none;"
        )
        lp.addWidget(self.level_icon)
        lp.addWidget(self.level_lbl)
        lay.addWidget(self.level_pill)

        self.flag = QLabel()
        self.flag.setFixedSize(11, 11)
        self.flag.setStyleSheet("background: transparent; border: none;")
        self.flag.hide()
        lay.addWidget(self.flag)

        self.drop = QLabel()
        self.drop.setFixedSize(12, 12)
        self.drop.setStyleSheet("background: transparent; border: none;")
        self.drop.hide()
        lay.addWidget(self.drop)

        chevron = QLabel()
        chevron.setFixedSize(7, 7)
        chevron.setPixmap(fa_pixmap(FA["chevron"], "#52525B", 7))
        chevron.setStyleSheet("background: transparent; border: none;")
        lay.addWidget(chevron)

    def set_selected(self, selected: bool):
        self.setProperty("selected", "true" if selected else "false")
        repolish(self)

    def set_avatar(self, path: str):
        self.avatar.setPixmap(circular_avatar(path, 46))

    def set_level(self, level):
        self.level_lbl.setText(str(level) if level is not None else "–")
        self.level_icon.setPixmap(rank_pixmap(level, 22))

    def set_drop(self, drop):
        if drop is True:
            self.drop.setPixmap(fa_pixmap(FA["check"], COLOR_GREEN, 12))
            self.drop.setToolTip("Drop reclamado")
            self.drop.show()
        elif drop is False:
            self.drop.setPixmap(fa_pixmap(FA["xmark"], COLOR_RED, 12))
            self.drop.setToolTip("Drop pendiente de reclamar")
            self.drop.show()
        else:
            self.drop.clear()
            self.drop.hide()

    def set_ban(self, ban_dt):
        if ban_dt is None:
            self.flag.clear()
            self.flag.hide()
            return
        remaining = (ban_dt - datetime.now(timezone.utc)).total_seconds()
        color = COLOR_YELLOW if remaining > 0 else COLOR_MUTED
        self.flag.setPixmap(fa_pixmap(FA["flag"], color, 11))
        self.flag.show()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.sid)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.double_clicked.emit(self.sid)
        event.accept()


class NavItem(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, key: str, icon_char: str, label: str,
                 icon_color: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.label = label
        self.setObjectName("navItem")
        self.setProperty("active", "false")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedHeight(31)
        self.setToolTip(label)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 0, 8, 0)
        lay.setSpacing(8)

        self.icon = QLabel()
        self.icon.setFixedSize(12, 12)
        self.icon.setPixmap(fa_pixmap(icon_char, icon_color, 12))
        self.icon.setStyleSheet("background: transparent; border: none;")

        self.text = QLabel(label)
        self.text.setStyleSheet("background: transparent; border: none;")

        self.count = QLabel("0")
        self.count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.count.setFixedHeight(16)
        self.count.setMinimumWidth(20)

        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.count)
        self._apply_styles(False)

    def _apply_styles(self, active: bool):
        self.text.setStyleSheet(
            "color: %s; font-size: 8pt; font-weight: %s; "
            "background: transparent; border: none;"
            % ("#FAFAFA" if active else "#A1A1AA", "700" if active else "500")
        )
        self.count.setStyleSheet(
            "color: %s; background: %s; border: 1px solid %s; "
            "border-radius: 8px; padding: 0 5px; "
            "font-size: 6.6pt; font-weight: 700;"
            % ("#0A0A0A" if active else "#A1A1AA",
               "#FAFAFA" if active else "#1A1A1A",
               "#FAFAFA" if active else "#2A2A2A")
        )

    def set_active(self, active: bool):
        self.setProperty("active", "true" if active else "false")
        repolish(self)
        self._apply_styles(active)

    def set_count(self, count: int):
        self.count.setText(str(count))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.key)
        super().mousePressEvent(event)


class RankCell(QFrame):
    clicked = pyqtSignal(int)

    def __init__(self, level: int, used: bool, count: int,
                 names: list[str], parent=None):
        super().__init__(parent)
        self.level = level
        self.setObjectName("rankCell")
        self.setProperty("used", "true" if used else "false")
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setMinimumHeight(74)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)

        tip = "RANK %d" % level
        if used:
            tip += "\n" + ", ".join(names)
        tip += "\nPulsa para ver las cuentas con este rango."
        self.setToolTip(tip)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(5)

        icon = QLabel()
        icon.setFixedSize(34, 34)
        icon.setPixmap(rank_pixmap(level, 34))
        icon.setStyleSheet("background: transparent; border: none;")

        name = QLabel("RANK %d" % level)
        name.setStyleSheet(
            "color: %s; font-size: 8.4pt; font-weight: 700; "
            "background: transparent; border: none;"
            % ("#FAFAFA" if used else "#52525B")
        )

        top.addWidget(icon)
        top.addWidget(name)
        top.addStretch()

        if used:
            badge = QLabel("%d" % count)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedHeight(18)
            badge.setMinimumWidth(18)
            badge.setStyleSheet(
                "color: #0A0A0A; font-size: 7pt; font-weight: 800; "
                "background: #FAFAFA; border: none; border-radius: 9px; padding: 0 5px;"
            )
            top.addWidget(badge)
        lay.addLayout(top)

        bar = QProgressBar()
        bar.setRange(RANK_MIN, RANK_MAX)
        bar.setValue(level)
        bar.setTextVisible(False)
        bar.setFixedHeight(3)
        if used:
            bar.setStyleSheet(
                "QProgressBar { border: none; background: #2E2E2E; border-radius: 1px; }"
                "QProgressBar::chunk { background: #FAFAFA; border-radius: 1px; }"
            )
        else:
            bar.setStyleSheet(
                "QProgressBar { border: none; background: #1E1E1E; border-radius: 1px; }"
                "QProgressBar::chunk { background: #333333; border-radius: 1px; }"
            )
        lay.addWidget(bar)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.level)
        super().mousePressEvent(event)


class TabButton(QPushButton):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("tabBtn")
        self.setCheckable(True)
        self.setFixedHeight(24)
        self.setMinimumWidth(98)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))


# ---------- ventana ----------

class SSwitchWindow(QWidget):
    load_finished = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("SSWITCH")
        icon = app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(1040, 610)
        self.setMinimumSize(920, 580)
        self.steam_path = get_steam_path()

        self.cache: dict = load_cache()
        self.bans: dict = load_bans()
        self.sync_generation = 0
        self.filter_mode = "all"
        self.view_mode = "accounts"
        self.selected_sid: str | None = None
        self._syncing = False
        self._counts = {"total": 0, "banned": 0, "pending": 0, "claimed": 0}

        self.account_names: dict[str, str] = {}
        self.account_meta: dict[str, dict] = {}
        self.search_text: dict[str, str] = {}
        self.drop_status: dict[str, bool | None] = {}
        self.card_widgets: dict[str, AccountCard] = {}
        self.load_buttons: list[QPushButton] = []

        self.sync_thread: ProfileSyncThread | None = None
        self._zombie_threads: list = []

        self.load_finished.connect(self._on_load_finished)

        self._init_ui()
        self.refresh_list()

        self.countdown_timer = QTimer(self)
        self.countdown_timer.setInterval(1000)
        self.countdown_timer.timeout.connect(self._tick_bans)
        self.countdown_timer.start()

    # ----- hoja de estilos -----

    def _init_ui(self):
        self.setObjectName("root")
        self.setStyleSheet("""
            QWidget#root {
                background-color: #070707;
            }
            QWidget {
                color: #F4F4F5;
                font-family: 'Segoe UI';
                font-size: 8.2pt;
            }
            QFrame#shell {
                background-color: #0E0E0E;
                border: 1px solid #1F1F1F;
                border-radius: 16px;
            }
            QWidget#sidebar {
                background-color: #0B0B0B;
                border-right: 1px solid #1A1A1A;
                border-top-left-radius: 16px;
                border-bottom-left-radius: 16px;
            }
            QWidget#content {
                background-color: transparent;
            }
            QLabel {
                background: transparent;
            }
            QLabel#brandName {
                color: #FAFAFA;
                font-size: 10.5pt;
                font-weight: 800;
                letter-spacing: 0.5px;
            }
            QLabel#brandSub {
                color: #52525B;
                font-size: 6pt;
                font-weight: 700;
                letter-spacing: 1.2px;
            }
            QLabel#sectionLbl {
                color: #52525B;
                font-size: 6.4pt;
                font-weight: 700;
                letter-spacing: 1.1px;
            }
            QLabel#pageTitle {
                color: #FAFAFA;
                font-size: 13.5pt;
                font-weight: 800;
            }
            QLabel#pageSub {
                color: #71717A;
                font-size: 7.8pt;
            }
            QLabel#hintLbl {
                color: #52525B;
                font-size: 7.1pt;
            }
            QLabel#statusLbl {
                color: #A1A1AA;
                font-size: 7.2pt;
            }
            QLabel#emptyTitle {
                color: #FAFAFA;
                font-size: 9pt;
                font-weight: 600;
            }
            QLabel#emptySub {
                color: #52525B;
                font-size: 7.5pt;
            }
            QLabel#countPill {
                color: #E4E4E7;
                background: #1A1A1A;
                border: 1px solid #2A2A2A;
                border-radius: 9px;
                padding: 0 7px;
                font-size: 6.6pt;
                font-weight: 700;
            }
            QLineEdit#searchBox {
                background: #121212;
                border: 1px solid #242424;
                border-radius: 9px;
                padding: 2px 9px;
                color: #FAFAFA;
                font-size: 8pt;
                selection-background-color: #FAFAFA;
                selection-color: #0A0A0A;
            }
            QLineEdit#searchBox:focus {
                border: 1px solid #FAFAFA;
                background: #161616;
            }
            QFrame#navItem {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 9px;
            }
            QFrame#navItem:hover {
                background: #161616;
            }
            QFrame#navItem[active="true"] {
                background: #1A1A1A;
                border: 1px solid #2E2E2E;
            }
            QFrame#sideFooter, QFrame#sideCard {
                background: #111111;
                border: 1px solid #1C1C1C;
                border-radius: 11px;
            }
            QFrame#panel {
                background: #121212;
                border: 1px solid #1E1E1E;
                border-radius: 13px;
            }
            QFrame#card {
                background: #161616;
                border: 1px solid #222222;
                border-radius: 11px;
            }
            QFrame#accountCard {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 10px;
            }
            QFrame#accountCard:hover {
                background: #181818;
            }
            QFrame#accountCard[selected="true"] {
                background: #1C1C1C;
                border: 1px solid #333333;
            }
            QFrame#levelPill {
                background: #171717;
                border: 1px solid #262626;
                border-radius: 10px;
            }
            QFrame#detailFooter {
                background: #131313;
                border: 1px solid #1F1F1F;
                border-radius: 11px;
            }
            QFrame#rankCell {
                background: #131313;
                border: 1px solid #1E1E1E;
                border-radius: 10px;
            }
            QFrame#rankCell:hover {
                background: #1A1A1A;
                border: 1px solid #333333;
            }
            QFrame#rankCell[used="true"] {
                background: #181818;
                border: 1px solid #3F3F46;
            }
            QFrame#rankCell[used="true"]:hover {
                border: 1px solid #FAFAFA;
            }
            QFrame#segTabs {
                background: #0B0B0B;
                border: 1px solid #1F1F1F;
                border-radius: 10px;
            }
            QPushButton#softBtn, QPushButton#ghost {
                background: #1A1A1A;
                color: #F4F4F5;
                border: 1px solid #2C2C2C;
                border-radius: 9px;
                padding: 0 12px;
                font-size: 8pt;
                font-weight: 600;
            }
            QPushButton#softBtn:hover, QPushButton#ghost:hover {
                border: 1px solid #FAFAFA;
                color: #FAFAFA;
                background: #212121;
            }
            QPushButton#softBtn:disabled, QPushButton#ghost:disabled {
                color: #52525B;
                border: 1px solid #1E1E1E;
            }
            QPushButton#tabBtn {
                background: transparent;
                color: #71717A;
                border: none;
                border-radius: 8px;
                padding: 0 13px;
                font-size: 8pt;
                font-weight: 600;
            }
            QPushButton#tabBtn:hover {
                color: #E4E4E7;
                background: #171717;
            }
            QPushButton#tabBtn:checked {
                background: #FAFAFA;
                color: #0A0A0A;
                font-weight: 600;
            }
            QPushButton#primary {
                background: #FAFAFA;
                color: #0A0A0A;
                border: none;
                border-radius: 9px;
                padding: 0 15px;
                font-size: 8pt;
                font-weight: 700;
            }
            QPushButton#primary:hover {
                background: #E4E4E7;
            }
            QPushButton#primary:disabled {
                background: #2A2A2A;
                color: #71717A;
            }
            QScrollArea {
                background: transparent;
                border: none;
            }
            QWidget#scrollBody {
                background: transparent;
            }
            QScrollBar:vertical {
                border: none;
                background: transparent;
                width: 4px;
                margin: 2px;
            }
            QScrollBar::handle:vertical {
                background: #2E2E2E;
                border-radius: 2px;
                min-height: 22px;
            }
            QScrollBar::handle:vertical:hover {
                background: #FAFAFA;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: transparent;
            }
            QProgressBar#xpBar {
                border: none;
                background: #1F1F1F;
                border-radius: 4px;
            }
            QProgressBar#xpBar::chunk {
                background: #FAFAFA;
                border-radius: 4px;
            }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(0)

        shell = QFrame()
        shell.setObjectName("shell")
        root.addWidget(shell)

        shell_lay = QHBoxLayout(shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(188)
        shell_lay.addWidget(sidebar)

        sv = QVBoxLayout(sidebar)
        sv.setContentsMargins(11, 13, 11, 11)
        sv.setSpacing(6)

        brand = QHBoxLayout()
        brand.setContentsMargins(0, 0, 0, 0)
        brand.setSpacing(8)

        logo = QLabel()
        logo.setFixedSize(26, 26)
        logo.setPixmap(app_logo_pixmap(22, COLOR_WHITE))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet(
            "background: #1A1A1A; border: 1px solid #2A2A2A; border-radius: 8px;"
        )

        brand_text = QVBoxLayout()
        brand_text.setContentsMargins(0, 0, 0, 0)
        brand_text.setSpacing(0)

        brand_name = QLabel("SSWITCH")
        brand_name.setObjectName("brandName")
        brand_sub = QLabel(
            '<span style="color:#71717A;">by </span>'
            '<span style="color:#F2A254;">@toolip</span>'
        )
        brand_sub.setTextFormat(Qt.TextFormat.RichText)
        brand_sub.setObjectName("brandSub")
        brand_text.addWidget(brand_name)
        brand_text.addWidget(brand_sub)

        brand.addWidget(logo)
        brand.addLayout(brand_text, 1)
        sv.addLayout(brand)
        sv.addSpacing(4)

        self.search = QLineEdit()
        self.search.setObjectName("searchBox")
        self.search.setPlaceholderText("Buscar cuenta, ID o code")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(30)
        self.search.addAction(
            fa_icon(FA["search"], COLOR_MUTED, 11),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search.textChanged.connect(self._apply_filters)
        sv.addWidget(self.search)

        sv.addSpacing(6)
        filters_lbl = QLabel("FILTROS")
        filters_lbl.setObjectName("sectionLbl")
        filters_lbl.setContentsMargins(2, 0, 0, 0)
        sv.addWidget(filters_lbl)

        self.nav_all = NavItem("all", FA["users"], "Todas", COLOR_SILVER)
        self.nav_banned = NavItem("banned", FA["flag"], "VAC LIVE", COLOR_YELLOW)
        self.nav_drop = NavItem("drop", FA["xmark"], "Drops pendientes", COLOR_RED)
        self.nav_claimed = NavItem("claimed", FA["check"], "Drops reclamados", COLOR_GREEN)

        self.nav_items = (self.nav_all, self.nav_banned, self.nav_drop, self.nav_claimed)
        for item in self.nav_items:
            item.clicked.connect(self._on_nav_clicked)
            sv.addWidget(item)
        self.nav_all.set_active(True)
        sv.addSpacing(6)

        drop_card = QFrame()
        drop_card.setObjectName("sideCard")
        dc = QVBoxLayout(drop_card)
        dc.setContentsMargins(9, 7, 9, 8)
        dc.setSpacing(4)

        drop_title = QLabel("DROPS SEMANALES")
        drop_title.setObjectName("sectionLbl")
        dc.addWidget(drop_title)

        self.side_pending = QLabel("—")
        self.side_pending.setStyleSheet(
            "color: %s; font-size: 7.2pt; font-weight: 600; background: transparent;" % COLOR_RED
        )
        self.side_claimed = QLabel("—")
        self.side_claimed.setStyleSheet(
            "color: %s; font-size: 7.2pt; font-weight: 600; background: transparent;" % COLOR_GREEN
        )
        dc.addWidget(self.side_pending)
        dc.addWidget(self.side_claimed)

        self.side_drop_bar = QProgressBar()
        self.side_drop_bar.setRange(0, 100)
        self.side_drop_bar.setValue(0)
        self.side_drop_bar.setTextVisible(False)
        self.side_drop_bar.setFixedHeight(3)
        self.side_drop_bar.setStyleSheet(
            "QProgressBar { border: none; background: #242424; border-radius: 1px; }"
            "QProgressBar::chunk { background: #FAFAFA; border-radius: 1px; }"
        )
        dc.addWidget(self.side_drop_bar)

        self.side_drop_cap = QLabel("Sin datos de drops")
        self.side_drop_cap.setObjectName("hintLbl")
        self.side_drop_cap.setWordWrap(True)
        dc.addWidget(self.side_drop_cap)
        sv.addWidget(drop_card)

        vac_card = QFrame()
        vac_card.setObjectName("sideCard")
        vc = QVBoxLayout(vac_card)
        vc.setContentsMargins(9, 7, 9, 8)
        vc.setSpacing(2)

        vac_title = QLabel("VAC LIVE")
        vac_title.setObjectName("sectionLbl")
        vc.addWidget(vac_title)

        self.side_vac = QLabel("Sin etiquetas")
        self.side_vac.setStyleSheet(
            "color: %s; font-size: 7.4pt; font-weight: 600; background: transparent;" % COLOR_YELLOW
        )
        self.side_vac.setWordWrap(True)
        vc.addWidget(self.side_vac)
        sv.addWidget(vac_card)

        sv.addStretch(1)

        side_footer = QFrame()
        side_footer.setObjectName("sideFooter")
        sf = QVBoxLayout(side_footer)
        sf.setContentsMargins(9, 7, 9, 7)
        sf.setSpacing(3)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)

        self.status_icon = QLabel()
        self.status_icon.setFixedSize(7, 7)
        self.status_icon.setPixmap(fa_pixmap(FA["circle"], COLOR_GREEN, 7))
        self.status_text = QLabel("Listo")
        self.status_text.setObjectName("statusLbl")
        status_row.addWidget(self.status_icon)
        status_row.addWidget(self.status_text, 1)
        sf.addLayout(status_row)

        side_hint = QLabel("Doble clic para VAC LIVE.")
        side_hint.setObjectName("hintLbl")
        sf.addWidget(side_hint)
        sv.addWidget(side_footer)

        content = QWidget()
        content.setObjectName("content")
        shell_lay.addWidget(content, 1)

        cv = QVBoxLayout(content)
        cv.setContentsMargins(14, 12, 14, 12)
        cv.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)

        head_left = QVBoxLayout()
        head_left.setContentsMargins(0, 0, 0, 0)
        head_left.setSpacing(1)

        self.title_lbl = QLabel("Todas las cuentas")
        self.title_lbl.setObjectName("pageTitle")
        self.subtitle_lbl = QLabel("")
        self.subtitle_lbl.setObjectName("pageSub")
        head_left.addWidget(self.title_lbl)
        head_left.addWidget(self.subtitle_lbl)

        self.btn_refresh = QPushButton(" Actualizar")
        self.btn_refresh.setObjectName("softBtn")
        self.btn_refresh.setIcon(fa_icon(FA["refresh"], COLOR_WHITE, 11))
        self.btn_refresh.setIconSize(QSize(11, 11))
        self.btn_refresh.setFixedHeight(28)
        self.btn_refresh.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_refresh.setToolTip("Volver a leer las cuentas y actualizar sus datos")
        self.btn_refresh.clicked.connect(self.refresh_list)

        header.addLayout(head_left)
        header.addStretch()

        tabs_wrap = QFrame()
        tabs_wrap.setObjectName("segTabs")
        tabs_wrap.setFixedHeight(30)

        tabs = QHBoxLayout(tabs_wrap)
        tabs.setContentsMargins(3, 3, 3, 3)
        tabs.setSpacing(2)

        self.tab_accounts = TabButton("Cuentas")
        self.tab_ranks = TabButton("Niveles 1–40")
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_group.addButton(self.tab_accounts)
        self.tab_group.addButton(self.tab_ranks)
        self.tab_accounts.setChecked(True)
        self.tab_accounts.clicked.connect(self._on_accounts_tab)
        self.tab_ranks.clicked.connect(lambda: self._set_view("ranks"))

        tabs.addWidget(self.tab_accounts)
        tabs.addWidget(self.tab_ranks)

        header.addWidget(tabs_wrap, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.btn_refresh, 0, Qt.AlignmentFlag.AlignVCenter)
        cv.addLayout(header)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_accounts_page())
        self.stack.addWidget(self._build_ranks_page())
        cv.addWidget(self.stack, 1)

    # ----- página de cuentas -----

    def _build_accounts_page(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        list_panel = QFrame()
        list_panel.setObjectName("panel")
        list_panel.setFixedWidth(348)

        lv = QVBoxLayout(list_panel)
        lv.setContentsMargins(7, 7, 7, 7)
        lv.setSpacing(4)

        head = QHBoxLayout()
        head.setContentsMargins(5, 2, 5, 2)
        head.setSpacing(6)

        list_title = QLabel("CUENTAS")
        list_title.setObjectName("sectionLbl")
        self.list_count = QLabel("0")
        self.list_count.setObjectName("countPill")
        self.list_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.list_count.setFixedHeight(18)
        self.list_count.setMinimumWidth(26)
        head.addWidget(list_title)
        head.addStretch()
        head.addWidget(self.list_count)
        lv.addLayout(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.container = QWidget()
        self.container.setObjectName("scrollBody")
        self.rows_layout = QVBoxLayout(self.container)
        self.rows_layout.setContentsMargins(1, 1, 1, 1)
        self.rows_layout.setSpacing(5)
        self.rows_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(self.container)
        lv.addWidget(self.scroll, 1)

        self.empty_state = QWidget()
        ev = QVBoxLayout(self.empty_state)
        ev.setContentsMargins(18, 18, 18, 18)
        ev.setSpacing(6)
        ev.addStretch()

        empty_icon = QLabel()
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_icon.setPixmap(fa_pixmap(FA["user"], "#52525B", 22))
        ev.addWidget(empty_icon)

        self.empty_title = QLabel("No hay sesiones de Steam guardadas")
        self.empty_title.setObjectName("emptyTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_title.setWordWrap(True)
        ev.addWidget(self.empty_title)

        self.empty_sub = QLabel("Inicia sesión en Steam y pulsa Actualizar.")
        self.empty_sub.setObjectName("emptySub")
        self.empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_sub.setWordWrap(True)
        ev.addWidget(self.empty_sub)
        ev.addStretch()

        self.empty_state.hide()
        lv.addWidget(self.empty_state, 1)

        lay.addWidget(list_panel, 0)
        lay.addWidget(self._build_detail_panel(), 1)
        return page

    def _build_detail_panel(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("panel")
        panel.setMinimumWidth(320)

        pv = QVBoxLayout(panel)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(0)

        self.detail_stack = QStackedWidget()
        pv.addWidget(self.detail_stack)

        empty = QWidget()
        ev = QVBoxLayout(empty)
        ev.setContentsMargins(24, 24, 24, 24)
        ev.setSpacing(6)
        ev.addStretch()

        empty_icon = QLabel()
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_icon.setPixmap(fa_pixmap(FA["users"], "#52525B", 26))
        ev.addWidget(empty_icon)

        empty_title = QLabel("Selecciona una cuenta")
        empty_title.setObjectName("emptyTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ev.addWidget(empty_title)

        empty_sub = QLabel("Elige una cuenta para ver su progreso, friend code y estado.")
        empty_sub.setObjectName("emptySub")
        empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_sub.setWordWrap(True)
        ev.addWidget(empty_sub)
        ev.addStretch()
        self.detail_stack.addWidget(empty)

        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(14, 13, 14, 12)
        cv.setSpacing(8)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)

        self.d_avatar = QLabel()
        self.d_avatar.setFixedSize(76, 76)
        self.d_avatar.setPixmap(circular_avatar("", 76))
        top.addWidget(self.d_avatar)

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 1, 0, 0)
        text_box.setSpacing(1)

        self.d_name = ElidedLabel("")
        self.d_name.setStyleSheet(
            "color: #FAFAFA; font-size: 16pt; font-weight: 700; background: transparent;"
        )
        self.d_account = QLabel("")
        self.d_account.setStyleSheet(
            "color: #A1A1AA; font-size: 9.5pt; background: transparent;"
        )
        text_box.addWidget(self.d_name)
        text_box.addWidget(self.d_account)

        top.addLayout(text_box, 1)

        cv.addLayout(top)

        badges = QHBoxLayout()
        badges.setContentsMargins(0, 0, 0, 0)
        badges.setSpacing(5)
        self.pill_drop = StatusPill()
        self.pill_level = StatusPill()
        self.pill_vac = StatusPill()
        badges.addWidget(self.pill_drop)
        badges.addWidget(self.pill_level)
        badges.addWidget(self.pill_vac)
        badges.addStretch()
        cv.addLayout(badges)

        cv.addWidget(self._divider())

        prog_card = QFrame()
        prog_card.setObjectName("card")
        pl = QVBoxLayout(prog_card)
        pl.setContentsMargins(11, 9, 11, 9)
        pl.setSpacing(6)

        prog_title = QLabel("PROGRESO CS2")
        prog_title.setObjectName("sectionLbl")
        pl.addWidget(prog_title)

        prog_row = QHBoxLayout()
        prog_row.setContentsMargins(0, 0, 0, 0)
        prog_row.setSpacing(6)

        self.d_level_icon = QLabel()
        self.d_level_icon.setFixedSize(26, 26)
        self.d_level_icon.setStyleSheet("background: transparent; border: none;")
        self.d_level_icon.setPixmap(rank_pixmap(None, 26))

        self.d_level = QLabel("NIVEL —")
        self.d_level.setStyleSheet(
            "color: #FAFAFA; font-size: 13pt; font-weight: 700; background: transparent;"
        )
        self.d_pct = QLabel("")
        self.d_pct.setStyleSheet(
            "color: #FAFAFA; font-size: 11pt; font-weight: 700; background: transparent;"
        )
        prog_row.addWidget(self.d_level_icon)
        prog_row.addWidget(self.d_level)
        prog_row.addStretch()
        prog_row.addWidget(self.d_pct)
        pl.addLayout(prog_row)

        bar_row = QHBoxLayout()
        bar_row.setContentsMargins(0, 2, 0, 0)
        bar_row.setSpacing(8)

        self.d_bar = QProgressBar()
        self.d_bar.setObjectName("xpBar")
        self.d_bar.setRange(0, 100)
        self.d_bar.setValue(0)
        self.d_bar.setTextVisible(False)
        self.d_bar.setFixedHeight(8)
        bar_row.addWidget(self.d_bar, 1)

        self.d_next_icon = QLabel()
        self.d_next_icon.setFixedSize(24, 24)
        self.d_next_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.d_next_icon.setStyleSheet("background: transparent; border: none;")
        bar_row.addWidget(self.d_next_icon)
        pl.addLayout(bar_row)

        xp_row = QHBoxLayout()
        xp_row.setContentsMargins(0, 2, 0, 0)
        xp_row.setSpacing(6)

        self.d_xp_left = QLabel("Sin datos de progreso")
        self.d_xp_left.setStyleSheet(
            "color: #F4F4F5; font-size: 9pt; font-weight: 700; "
            "font-family: Consolas, 'Courier New'; background: transparent;"
        )
        self.d_xp_right = QLabel("")
        self.d_xp_right.setStyleSheet(
            "color: #A1A1AA; font-size: 8.4pt; font-weight: 600; background: transparent;"
        )
        xp_row.addWidget(self.d_xp_left)
        xp_row.addStretch()
        xp_row.addWidget(self.d_xp_right)
        pl.addLayout(xp_row)
        cv.addWidget(prog_card)

        det_card = QFrame()
        det_card.setObjectName("card")
        dl = QVBoxLayout(det_card)
        dl.setContentsMargins(11, 9, 11, 9)
        dl.setSpacing(6)

        det_head = QHBoxLayout()
        det_title = QLabel("DETALLES (CLIC PARA COPIAR)")
        det_title.setObjectName("sectionLbl")
        det_head.addWidget(det_title)
        det_head.addStretch()
        dl.addLayout(det_head)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)

        self.d_row_account = self._copy_detail_row(grid, 0, "Usuario", mono=False)
        self.d_row_fc = self._copy_detail_row(grid, 1, "Friend Code", mono=True)
        self.d_row_sid = self._copy_detail_row(grid, 2, "SteamID64", mono=True)
        self.d_row_drop = self._detail_row(grid, 3, "Drop semanal")
        self.d_row_vac = self._detail_row(grid, 4, "VAC LIVE")
        dl.addLayout(grid)
        cv.addWidget(det_card)

        cv.addStretch(1)

        footer = QFrame()
        footer.setObjectName("detailFooter")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(10, 8, 10, 8)
        fl.setSpacing(7)

        self.btn_load = QPushButton(" Cargar cuenta")
        self.btn_load.setObjectName("primary")
        self.btn_load.setIcon(fa_icon(FA["play"], "#0A0A0A", 10))
        self.btn_load.setIconSize(QSize(10, 10))
        self.btn_load.setFixedHeight(29)
        self.btn_load.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_load.clicked.connect(self._on_load_selected)

        self.btn_vac = QPushButton(" Etiqueta VAC LIVE")
        self.btn_vac.setObjectName("ghost")
        self.btn_vac.setIcon(fa_icon(FA["flag"], COLOR_YELLOW, 10))
        self.btn_vac.setIconSize(QSize(10, 10))
        self.btn_vac.setFixedHeight(29)
        self.btn_vac.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_vac.clicked.connect(self._on_edit_selected)

        self.load_buttons = [self.btn_load]
        fl.addWidget(self.btn_load)
        fl.addWidget(self.btn_vac)
        fl.addStretch()

        cv.addWidget(footer)

        self.detail_stack.addWidget(content)
        return panel

    @staticmethod
    def _fmt_num(n: int) -> str:
        return f"{int(n):,}".replace(",", ".")

    @staticmethod
    def _divider() -> QFrame:
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #1F1F1F; border: none;")
        return line

    @staticmethod
    def _detail_row(grid: QGridLayout, row: int, label: str) -> QLabel:
        key = QLabel(label)
        key.setStyleSheet("color: #71717A; font-size: 7.4pt; background: transparent;")
        value = QLabel("—")
        value.setStyleSheet(
            "color: #F4F4F5; font-size: 7.8pt; font-weight: 500; background: transparent;"
        )
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(key, row, 0)
        grid.addWidget(value, row, 1)
        return value

    @staticmethod
    def _copy_detail_row(grid: QGridLayout, row: int, label: str, mono: bool = False) -> CopyableValue:
        key = QLabel(label)
        key.setStyleSheet("color: #71717A; font-size: 7.4pt; background: transparent;")
        chip = CopyableValue(mono=mono)
        wrap = QHBoxLayout()
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.addStretch()
        wrap.addWidget(chip)
        grid.addWidget(key, row, 0)
        grid.addLayout(wrap, row, 1)
        return chip

    # ----- página de niveles -----

    def _build_ranks_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        panel = QFrame()
        panel.setObjectName("panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(9, 9, 9, 9)
        pv.setSpacing(0)

        self.ranks_scroll = QScrollArea()
        self.ranks_scroll.setWidgetResizable(True)
        self.ranks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.ranks_container = QWidget()
        self.ranks_container.setObjectName("scrollBody")
        self.ranks_grid = QGridLayout(self.ranks_container)
        self.ranks_grid.setContentsMargins(1, 1, 3, 1)
        self.ranks_grid.setHorizontalSpacing(6)
        self.ranks_grid.setVerticalSpacing(6)
        self.ranks_scroll.setWidget(self.ranks_container)
        pv.addWidget(self.ranks_scroll, 1)

        v.addWidget(panel, 1)
        self._refresh_ranks()
        return page

    def _refresh_ranks(self):
        if not hasattr(self, "ranks_grid"):
            return

        self._clear_layout(self.ranks_grid)

        counts: dict[int, list[str]] = {}
        for sid in self.account_names:
            lvl = self._level_of(sid)
            if lvl is None or not (RANK_MIN <= lvl <= RANK_MAX):
                continue
            counts.setdefault(lvl, []).append(self._view_data(sid)["name"])

        columns = 5
        for lvl in range(RANK_MIN, RANK_MAX + 1):
            names = counts.get(lvl, [])
            cell = RankCell(lvl, bool(names), len(names), names)
            cell.clicked.connect(self._on_rank_clicked)
            row = (lvl - RANK_MIN) // columns
            col = (lvl - RANK_MIN) % columns
            self.ranks_grid.addWidget(cell, row, col)

        for col in range(columns):
            self.ranks_grid.setColumnStretch(col, 1)
        for row in range((RANK_MAX - RANK_MIN + 1 + columns - 1) // columns):
            self.ranks_grid.setRowStretch(row, 1)

    def _on_rank_clicked(self, level: int):
        self.filter_mode = "level:%d" % level
        for item in self.nav_items:
            item.set_active(False)
        if self.search.text():
            self.search.clear()
        self.tab_accounts.setChecked(True)
        self._set_view("accounts")
        self._apply_filters()

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            else:
                child = item.layout()
                if child is not None:
                    SSwitchWindow._clear_layout(child)

    # ----- vistas y filtros -----

    def _set_view(self, mode: str):
        self.view_mode = mode
        if mode == "ranks":
            self.stack.setCurrentIndex(1)
            self._refresh_ranks()
        else:
            self.stack.setCurrentIndex(0)
        self.tab_accounts.setChecked(mode != "ranks")
        self.tab_ranks.setChecked(mode == "ranks")
        self._update_header()

    def _on_accounts_tab(self):
        if self.filter_mode.startswith("level:"):
            self.filter_mode = "all"
            for item in self.nav_items:
                item.set_active(item.key == "all")
        self._set_view("accounts")
        self._apply_filters()

    def _on_nav_clicked(self, key: str):
        self.filter_mode = key
        for item in self.nav_items:
            item.set_active(item.key == key)
        self._set_view("accounts")
        self._apply_filters()

    def _update_header(self):
        total = self._counts["total"]
        banned = self._counts["banned"]
        pending = self._counts["pending"]
        claimed = self._counts["claimed"]

        if self.view_mode == "ranks":
            self.title_lbl.setText("Niveles 1–40")
            self.subtitle_lbl.setVisible(False)
            return

        self.subtitle_lbl.setVisible(True)

        if self.filter_mode.startswith("level:"):
            try:
                lvl = int(self.filter_mode.split(":", 1)[1])
            except (TypeError, ValueError):
                lvl = None
            if lvl is not None:
                n = sum(1 for sid in self.account_names if self._level_of(sid) == lvl)
                self.title_lbl.setText("RANK %d" % lvl)
                self.subtitle_lbl.setText(self._plural(n, "cuenta", "cuentas"))
                return

        if self.filter_mode == "banned":
            title = "VAC LIVE"
            sub = self._plural(banned, "cuenta etiquetada", "cuentas etiquetadas")
        elif self.filter_mode == "drop":
            title = "Drops pendientes"
            sub = self._plural(pending, "cuenta por reclamar", "cuentas por reclamar")
        elif self.filter_mode == "claimed":
            title = "Drops reclamados"
            sub = self._plural(claimed, "cuenta reclamada", "cuentas reclamadas")
        else:
            title = "Todas las cuentas"
            sub = self._plural(total, "cuenta guardada", "cuentas guardadas")

        if total == 0:
            sub = "No hay sesiones de Steam guardadas."

        self.title_lbl.setText(title)
        self.subtitle_lbl.setText(sub)

    @staticmethod
    def _plural(count: int, singular: str, plural: str) -> str:
        return "%d %s" % (count, singular if count == 1 else plural)

    # ----- sincronización -----

    def _thread_running(self) -> bool:
        try:
            return bool(self.sync_thread and self.sync_thread.isRunning())
        except RuntimeError:
            return False

    def _cleanup_thread(self, worker):
        try:
            if worker in self._zombie_threads:
                self._zombie_threads.remove(worker)
        except Exception:
            pass
        if self.sync_thread is worker:
            self.sync_thread = None
        worker.deleteLater()

    def _set_status(self, text: str, color: str):
        self.status_icon.setPixmap(fa_pixmap(FA["circle"], color, 7))
        self.status_text.setText(text)

    def _start_sync(self):
        jobs: list[tuple[str, str | None]] = []
        for sid in list(self.card_widgets.keys()):
            cached = self.cache.get(sid)
            known_avatar_url = cached.get("avatar") if isinstance(cached, dict) else None
            jobs.append((sid, known_avatar_url))

        if not jobs:
            self._syncing = False
            self._set_status("Sin cuentas", COLOR_MUTED)
            return

        self._syncing = True
        self._set_status("Sincronizando…", COLOR_YELLOW)
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText(" Actualizando")
        self.btn_refresh.setIcon(fa_icon(FA["refresh"], COLOR_MUTED, 11))

        worker = ProfileSyncThread(self.sync_generation, jobs)
        worker.profile_loaded.connect(self._on_profile_loaded)
        worker.sync_finished.connect(self._on_sync_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_thread(w))
        self.sync_thread = worker
        worker.start()

    def refresh_list(self):
        self.sync_generation += 1

        if self._thread_running():
            try:
                self.sync_thread.requestInterruption()
                self._zombie_threads.append(self.sync_thread)
            except RuntimeError:
                pass
            self.sync_thread = None

        if not self.steam_path or not os.path.exists(self.steam_path):
            self.steam_path = get_steam_path()

        previous = self.selected_sid
        self._clear_layout(self.rows_layout)
        self.account_names.clear()
        self.account_meta.clear()
        self.search_text.clear()
        self.drop_status.clear()
        self.card_widgets.clear()
        self.load_buttons = [self.btn_load]

        accounts = get_saved_accounts(self.steam_path) if self.steam_path else []

        if not accounts:
            self.selected_sid = None
            self._update_counts()
            self._apply_filters()
            self._show_empty_detail()
            self.btn_refresh.setEnabled(True)
            self.btn_refresh.setText(" Actualizar")
            self.btn_refresh.setIcon(fa_icon(FA["refresh"], COLOR_WHITE, 11))
            self._set_status("Sin cuentas", COLOR_MUTED)
            return

        for acc in accounts:
            sid = acc["steamid"]
            acc_name = acc["account_name"]
            fallback_name = acc["display_name"]
            fc = acc["friend_code"]
            self.account_names[sid] = acc_name
            self.account_meta[sid] = acc
            self.search_text[sid] = f"{fallback_name} {acc_name} {sid} {fc}"

            cached = self.cache.get(sid)
            self.drop_status[sid] = (
                self._extract_weekly_drop(cached) if isinstance(cached, dict) else None
            )

            card = AccountCard(sid)
            card.clicked.connect(self._on_card_clicked)
            card.double_clicked.connect(self._on_card_double_clicked)
            self.card_widgets[sid] = card
            self.rows_layout.addWidget(card)
            self._refresh_card(sid)

        self.selected_sid = previous if previous in self.card_widgets else None
        self._update_counts()
        self._apply_filters()
        self._start_sync()

    def _on_profile_loaded(self, gen: int, steamid: str, payload):
        if gen != self.sync_generation or not isinstance(payload, dict):
            return
        self.cache[steamid] = payload
        self._apply_profile(steamid, payload)
        self._update_counts()
        self._apply_filters()

    def _on_sync_finished(self, gen: int):
        if gen != self.sync_generation:
            return
        self._syncing = False
        save_cache(self.cache)
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText(" Actualizar")
        self.btn_refresh.setIcon(fa_icon(FA["refresh"], COLOR_WHITE, 11))
        self._set_status("Actualizado " + time.strftime("%H:%M"), COLOR_GREEN)
        self._update_counts()
        self._apply_filters()

    # ----- datos de una cuenta -----

    def _level_of(self, sid: str):
        try:
            return int(self._view_data(sid).get("level"))
        except (TypeError, ValueError):
            return None

    def _view_data(self, sid: str) -> dict:
        meta = self.account_meta.get(sid, {})
        cached = self.cache.get(sid)
        if not isinstance(cached, dict):
            cached = {}

        name = str(cached.get("username") or meta.get("display_name") or sid).strip()
        account = meta.get("account_name") or self.account_names.get(sid, "")
        friend_code = meta.get("friend_code") or steamid64_to_friend_code(sid)

        cs2 = cached.get("cs2") if isinstance(cached.get("cs2"), dict) else {}
        level = cs2.get("level")
        xp_percent = cs2.get("xpPercent")
        xp_progress = cs2.get("xpProgress")
        xp_to_next = cs2.get("xpToNext")

        drop = self.drop_status.get(sid)

        ban_raw = self.bans.get(sid)
        ban_dt = parse_ban_date(ban_raw) if ban_raw else None
        remaining = None
        if ban_dt is not None:
            remaining = (ban_dt - datetime.now(timezone.utc)).total_seconds()

        return {
            "sid": sid,
            "name": name,
            "account": account,
            "friend_code": friend_code,
            "avatar": avatar_file(sid),
            "level": level,
            "xp_percent": xp_percent,
            "xp_progress": xp_progress,
            "xp_to_next": xp_to_next,
            "drop": drop,
            "ban_dt": ban_dt,
            "ban_remaining": remaining,
        }

    @staticmethod
    def _subtitle_for(data: dict) -> str:
        account = data["account"]
        if account:
            return "@" + account
        return "ID ···" + data["sid"][-6:]

    def _card_tooltip(self, sid: str, data: dict | None = None) -> str:
        data = data or self._view_data(sid)
        lines = [data["name"]]
        if data["account"]:
            lines.append("@" + data["account"])
        if data["friend_code"] and data["friend_code"] != "—":
            lines.append("Friend Code: " + data["friend_code"])
        lines.append("SteamID: " + data["sid"])

        if data["drop"] is True:
            lines.append("Drop semanal reclamado")
        elif data["drop"] is False:
            lines.append("Drop semanal pendiente")

        if data["ban_dt"] is not None:
            if data["ban_remaining"] and data["ban_remaining"] > 0:
                lines.append("VAC LIVE hasta " + to_madrid_str(data["ban_dt"]))
            else:
                lines.append("VAC LIVE caducado: " + to_madrid_str(data["ban_dt"]))

        lines.append("Doble clic para editar VAC LIVE")
        return "\n".join(lines)

    def _refresh_card(self, sid: str):
        card = self.card_widgets.get(sid)
        if card is None:
            return

        data = self._view_data(sid)
        card.set_avatar(data["avatar"])
        card.name.set_full_text(data["name"])
        card.name.setToolTip(data["name"])
        card.sub.setText(self._subtitle_for(data))
        card.set_level(data["level"])
        card.set_drop(data["drop"])
        card.set_ban(data["ban_dt"])
        card.setToolTip(self._card_tooltip(sid, data))

    def _apply_profile(self, steamid: str, payload: dict):
        acc_name = self.account_names.get(steamid, "")
        fc = self.account_meta.get(steamid, {}).get("friend_code", "")

        username = payload.get("username")
        if username:
            username = str(username).strip()
            self.search_text[steamid] = f"{username} {acc_name} {steamid} {fc}"

        self.drop_status[steamid] = self._extract_weekly_drop(payload)
        self._refresh_card(steamid)

        if steamid == self.selected_sid:
            self._populate_detail(steamid)

    @staticmethod
    def _extract_weekly_drop(payload: dict) -> bool | None:
        if not isinstance(payload, dict):
            return None
        if "weekly_drop" in payload:
            val = payload["weekly_drop"]
        elif isinstance(payload.get("cs2"), dict) and "weekly_drop" in payload["cs2"]:
            val = payload["cs2"]["weekly_drop"]
        else:
            return None

        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            low = val.strip().lower()
            if low == "true":
                return True
            if low == "false":
                return False
        return None

    # ----- detalle -----

    def _on_card_clicked(self, sid: str):
        self._select_account(sid)

    def _on_card_double_clicked(self, sid: str):
        self._select_account(sid)
        self._edit_ban(sid)

    def _select_account(self, sid: str):
        self.selected_sid = sid
        for card_sid, card in self.card_widgets.items():
            card.set_selected(card_sid == sid)
        self._populate_detail(sid)

    def _show_empty_detail(self):
        self.selected_sid = None
        self.detail_stack.setCurrentIndex(0)

    def _populate_detail(self, sid: str):
        data = self._view_data(sid)
        self.selected_sid = sid

        self.d_avatar.setPixmap(circular_avatar(data["avatar"], 76))
        self.d_name.set_full_text(data["name"])
        self.d_name.setToolTip(data["name"])
        self.d_account.setText("@" + data["account"] if data["account"] else "—")

        drop = data["drop"]
        if drop is True:
            self.pill_drop.set_status(FA["check"], "Drop reclamado", COLOR_GREEN)
        elif drop is False:
            self.pill_drop.set_status(FA["xmark"], "Drop pendiente", COLOR_RED)
        else:
            self.pill_drop.set_status(FA["gift"], "Drop sin datos", COLOR_SILVER)

        level = data["level"]
        if level is not None:
            self.pill_level.set_status(
                "", "Nivel %s" % level, COLOR_WHITE,
                pixmap=rank_pixmap(level, 16),
            )
            self.d_level_icon.setPixmap(rank_pixmap(level, 26))
            self.d_level.setText("NIVEL %s" % level)
            lvl_num = int(level)
            if lvl_num < RANK_MAX:
                self.d_next_icon.setPixmap(rank_pixmap(lvl_num + 1, 24))
                self.d_next_icon.setToolTip("Siguiente: RANK %d" % (lvl_num + 1))
            else:
                self.d_next_icon.clear()
                self.d_next_icon.setToolTip("")
        else:
            self.pill_level.set_status(
                "", "Nivel —", COLOR_MUTED, pixmap=rank_pixmap(None, 16)
            )
            self.d_level_icon.setPixmap(rank_pixmap(None, 26))
            self.d_level.setText("NIVEL —")
            self.d_next_icon.clear()
            self.d_next_icon.setToolTip("")

        self._set_detail_vac(data)

        xp_percent = data["xp_percent"]
        try:
            pct_val = max(0, min(100, int(xp_percent)))
        except (TypeError, ValueError):
            pct_val = 0
        self.d_bar.setValue(pct_val)
        self.d_pct.setText("%d%%" % pct_val if xp_percent is not None else "")

        progress = data["xp_progress"]
        to_next = data["xp_to_next"]
        try:
            p_val = int(progress)
            n_val = int(to_next)
        except (TypeError, ValueError):
            self.d_xp_left.setText("Sin datos de progreso")
            self.d_xp_right.setText("")
        else:
            remaining = max(0, n_val - p_val)
            self.d_xp_left.setText("%s / %s XP" % (self._fmt_num(p_val), self._fmt_num(n_val)))
            self.d_xp_right.setText("faltan %s XP" % self._fmt_num(remaining))

        acc_disp = "@" + data["account"] if data["account"] else "—"
        self.d_row_account.set_text(acc_disp, data["account"])
        self.d_row_fc.set_text(data["friend_code"], data["friend_code"])
        self.d_row_sid.set_text(data["sid"], data["sid"])

        if drop is True:
            self.d_row_drop.setText("Reclamado")
        elif drop is False:
            self.d_row_drop.setText("Pendiente")
        else:
            self.d_row_drop.setText("Sin datos")

        if data["ban_dt"] is not None:
            self.d_row_vac.setText(to_madrid_str(data["ban_dt"]))
        else:
            self.d_row_vac.setText("—")

        has_ban = data["ban_dt"] is not None
        self.btn_vac.setText(" Editar etiqueta" if has_ban else " Etiqueta VAC LIVE")
        self.btn_load.setEnabled(bool(data["account"]))

        self.detail_stack.setCurrentIndex(1)

    def _set_detail_vac(self, data: dict):
        ban_dt = data["ban_dt"]
        remaining = data["ban_remaining"]

        if ban_dt is None:
            self.pill_vac.hide()
            return

        if remaining is not None and remaining > 0:
            self.pill_vac.set_status(
                FA["flag"], "VAC LIVE · " + format_remaining(remaining), COLOR_YELLOW
            )
            tooltip = "VAC LIVE hasta %s (hora de España)" % to_madrid_str(ban_dt)
        else:
            self.pill_vac.set_status(FA["flag"], "VAC LIVE · expirado", COLOR_MUTED)
            tooltip = "VAC LIVE caducado: %s (hora de España)" % to_madrid_str(ban_dt)

        self.pill_vac.setToolTip(tooltip)

    # ----- etiqueta VAC LIVE -----

    def _on_edit_selected(self):
        if self.selected_sid:
            self._edit_ban(self.selected_sid)

    def _edit_ban(self, sid: str):
        dialog = BanDialog(self, self.bans.get(sid, ""))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        if dialog.cleared:
            self.bans.pop(sid, None)
        else:
            self.bans[sid] = dialog.value

        save_bans(self.bans)
        self._update_ban_label(sid)
        self._update_counts()
        self._apply_filters()

    def _update_ban_label(self, sid: str):
        data = self._view_data(sid)
        card = self.card_widgets.get(sid)
        if card is not None:
            card.set_ban(data["ban_dt"])
            card.setToolTip(self._card_tooltip(sid, data))

        if sid == self.selected_sid:
            self._set_detail_vac(data)
            if data["ban_dt"] is not None:
                self.d_row_vac.setText(to_madrid_str(data["ban_dt"]))
            else:
                self.d_row_vac.setText("—")
            self.btn_vac.setText(
                " Editar etiqueta" if data["ban_dt"] is not None else " Etiqueta VAC LIVE"
            )

    def _tick_bans(self):
        for sid in list(self.bans.keys()):
            self._update_ban_label(sid)

    # ----- contadores y filtros -----

    def _update_counts(self):
        total = len(self.account_names)
        banned = sum(1 for sid in self.account_names if sid in self.bans)
        pending = sum(1 for sid in self.account_names if self.drop_status.get(sid) is False)
        claimed = sum(1 for sid in self.account_names if self.drop_status.get(sid) is True)

        self._counts = {
            "total": total,
            "banned": banned,
            "pending": pending,
            "claimed": claimed,
        }

        self.nav_all.set_count(total)
        self.nav_banned.set_count(banned)
        self.nav_drop.set_count(pending)
        self.nav_claimed.set_count(claimed)

        self.side_pending.setText("%d pendientes" % pending if pending else "Ninguno pendiente")
        self.side_claimed.setText("%d reclamados" % claimed if claimed else "Ninguno reclamado")
        self.side_vac.setText(
            self._plural(banned, "cuenta etiquetada", "cuentas etiquetadas")
            if banned else "Ninguna etiquetada"
        )
        with_data = pending + claimed
        pct = int(round(100.0 * claimed / with_data)) if with_data else 0
        self.side_drop_bar.setValue(pct)
        self.side_drop_cap.setText(
            "%d de %d reclamados" % (claimed, with_data) if with_data else "Sin datos"
        )

        self._update_header()
        if self.view_mode == "ranks" and not self._syncing:
            self._refresh_ranks()

    def _matches_filter(self, sid: str) -> bool:
        if self.filter_mode.startswith("level:"):
            try:
                lvl = int(self.filter_mode.split(":", 1)[1])
            except (TypeError, ValueError):
                return True
            return self._level_of(sid) == lvl
        if self.filter_mode == "banned":
            return sid in self.bans
        if self.filter_mode == "drop":
            return self.drop_status.get(sid) is False
        if self.filter_mode == "claimed":
            return self.drop_status.get(sid) is True
        return True

    def _apply_filters(self):
        query = self.search.text().strip().lower()
        visible = []

        for sid, card in self.card_widgets.items():
            ok_mode = self._matches_filter(sid)
            ok_query = not query or query in self.search_text.get(sid, "").lower()
            show = ok_mode and ok_query
            card.setVisible(show)
            if show:
                visible.append(sid)

        self.list_count.setText(str(len(visible)))

        if not self.account_names:
            self.empty_title.setText("No hay sesiones de Steam guardadas")
            self.empty_sub.setText("Inicia sesión en Steam y pulsa Actualizar.")
            self.scroll.hide()
            self.empty_state.show()
        elif not visible:
            self.empty_title.setText("Ninguna cuenta coincide")
            self.empty_sub.setText("Cambia el filtro o la búsqueda.")
            self.scroll.hide()
            self.empty_state.show()
        else:
            self.scroll.show()
            self.empty_state.hide()

        if visible:
            if self.selected_sid not in visible:
                self._select_account(visible[0])
            else:
                self.card_widgets[self.selected_sid].set_selected(True)
        else:
            self._show_empty_detail()

        self._update_header()

    # ----- carga de cuentas -----

    def _on_load_selected(self):
        sid = self.selected_sid
        if not sid:
            return
        account_name = self.account_names.get(sid, "")
        if not account_name:
            return
        self._on_load(account_name)

    def _set_load_buttons_enabled(self, enabled: bool):
        for btn in self.load_buttons:
            btn.setEnabled(enabled)

    def _on_load_finished(self):
        self.btn_load.setEnabled(True)
        self.btn_load.setText(" Cargar cuenta")
        self.btn_load.setIcon(fa_icon(FA["play"], "#0A0A0A", 10))

    def _on_load(self, account_name: str):
        self.btn_load.setEnabled(False)
        self.btn_load.setText(" Cargando…")

        def _worker():
            try:
                launch_steam_account(self.steam_path, account_name)
            finally:
                self.load_finished.emit()

        threading.Thread(target=_worker, daemon=True).start()

    def closeEvent(self, event):
        try:
            self.countdown_timer.stop()
        except Exception:
            pass

        threads = list(self._zombie_threads)
        if self.sync_thread is not None:
            threads.append(self.sync_thread)
        for thread in threads:
            try:
                if thread.isRunning():
                    thread.requestInterruption()
                    thread.wait(500)
            except RuntimeError:
                pass

        save_cache(self.cache)
        save_bans(self.bans)
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("SSWITCH")

    run_name = random_run_name()
    app.setApplicationDisplayName(run_name)

    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    load_fonts()
    win = SSwitchWindow()
    win.setWindowTitle(run_name)
    win.show()
    sys.exit(app.exec())
