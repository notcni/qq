# -*- coding: utf-8 -*-
"""
SSWITCHER · Loader
Muestra la pantalla de carga, instala las dependencias que falten,
descarga app.py desde el enlace raw y lo ejecuta.
"""
import os
import sys
import time
import random
import subprocess
import importlib.util
import urllib.request

RAW_URL = "https://raw.githubusercontent.com/notcni/qq/refs/heads/main/app.py"

CACHE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "SSWITCH")
CACHE_APP = os.path.join(CACHE_DIR, "app.py")
LOG_FILE = os.path.join(CACHE_DIR, "loader.log")

# nombre de importación -> paquete de pip
DEPENDENCIES = {
    "PyQt6": "PyQt6",
    "vdf": "vdf",
}

LOAD_MIN_SECONDS = 3.0
LOAD_MAX_SECONDS = 5.0

# Recursos que la app necesita junto a app.py (se descargan si faltan)
REPO_RAW = "https://raw.githubusercontent.com/notcni/qq/main"
RANK_COUNT = 40

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

COLOR_RED = "#F08A8A"
COLOR_ORANGE = "#F2A254"


def log(msg: str):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


# ---------- dependencias ----------

def missing_deps() -> list[str]:
    return [pip for mod, pip in DEPENDENCIES.items() if importlib.util.find_spec(mod) is None]


def pip_install(package: str) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", package],
            capture_output=True,
            text=True,
            creationflags=NO_WINDOW,
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        log(f"[pip {package}] código {proc.returncode}\n{out[-1500:]}")
        return proc.returncode == 0, out
    except Exception as e:
        log(f"[pip {package}] error: {type(e).__name__}: {e}")
        return False, str(e)


# ---------- código remoto ----------

def ensure_app_file() -> bool:
    """Descarga app.py. Si no hay conexión, usa la copia en caché."""
    try:
        req = urllib.request.Request(RAW_URL, headers={"User-Agent": "SSWITCHER-Loader/1.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            code = resp.read().decode("utf-8")
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(CACHE_APP, "w", encoding="utf-8") as f:
            f.write(code)
        log("[fetch] app.py descargado")
        return True
    except Exception as e:
        log(f"[fetch] error: {type(e).__name__}: {e}")
        return os.path.exists(CACHE_APP)


SIGNATURES = {
    ".ttf": (b"\x00\x01\x00\x00", b"OTTO", b"true"),
    ".png": (b"\x89PNG",),
    ".ico": (b"\x00\x00\x01\x00",),
}


def _sig_ok(path: str, data: bytes | None = None) -> bool:
    """Comprueba la cabecera del archivo para descartar páginas de error o archivos vacíos."""
    sigs = SIGNATURES.get(os.path.splitext(path)[1].lower())
    if not sigs:
        return True
    if data is None:
        try:
            with open(path, "rb") as f:
                head = f.read(4)
        except OSError:
            return False
    else:
        head = data[:4]
    return any(head.startswith(s) for s in sigs)


def ensure_assets() -> int:
    """Descarga iconos de rango (rank/1..40.png), app.ico y la fuente de iconos
    si no están ya en la caché. Devuelve cuántos no se pudieron descargar."""
    from concurrent.futures import ThreadPoolExecutor

    jobs = [(f"{REPO_RAW}/rank/{n}.png", os.path.join(CACHE_DIR, "ranks", f"{n}.png"))
            for n in range(1, RANK_COUNT + 1)]
    jobs.append((f"{REPO_RAW}/app.ico", os.path.join(CACHE_DIR, "app.ico")))
    jobs.append((f"{REPO_RAW}/fa-solid-900.ttf", os.path.join(CACHE_DIR, "fa-solid-900.ttf")))

    def _get(job) -> bool:
        url, path = job
        if os.path.exists(path) and os.path.getsize(path) > 0 and _sig_ok(path):
            return True
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "SSWITCHER-Loader/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
            if not _sig_ok(path, data):
                log(f"[asset] contenido no válido (no es el archivo esperado): {url}")
                return False
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
            return True
        except Exception as e:
            log(f"[asset] {url}: {type(e).__name__}: {e}")
            return False

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(_get, jobs))
    failed = results.count(False)
    log(f"[assets] {len(jobs) - failed}/{len(jobs)} disponibles")
    return failed


def start_app():
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.name == "nt" and os.path.exists(pyw):
        exe = pyw
    subprocess.Popen([exe, CACHE_APP], cwd=CACHE_DIR, creationflags=NO_WINDOW)
    log("[launch] app.py lanzada")


# ---------- pantalla de carga ----------

def run_loader_window(packages: list[str]) -> bool:
    from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
    from PyQt6.QtWidgets import (
        QApplication, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QWidget, QFrame,
    )

    class WorkThread(QThread):
        step = pyqtSignal(str)
        done = pyqtSignal(bool, str)

        def __init__(self, pkgs):
            super().__init__()
            self.pkgs = pkgs

        def run(self):
            for pkg in self.pkgs:
                self.step.emit(f"Instalando {pkg}…")
                ok, _ = pip_install(pkg)
                if not ok:
                    self.done.emit(False, f"No se pudo instalar {pkg}")
                    return
            self.step.emit("Descargando recursos…")
            ensure_assets()
            self.step.emit("Descargando SSWITCH…")
            if not ensure_app_file():
                self.done.emit(False, "Sin conexión y sin copia local")
                return
            self.done.emit(True, "")

    class LoaderWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("SSWITCHER")
            self.setFixedSize(380, 200)
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setObjectName("root")

            self.setStyleSheet("""
                QWidget#root { background-color: #070707; border-radius: 22px; }
                QFrame#card {
                    background-color: #0E0E0E;
                    border: 1px solid #1F1F1F;
                    border-radius: 16px;
                }
                QLabel { background: transparent; color: #F4F4F5; font-family: 'Segoe UI'; }
                QLabel#brand {
                    color: #FAFAFA; font-size: 15pt; font-weight: 800; letter-spacing: 0.5px;
                }
                QLabel#by { font-size: 8pt; }
                QLabel#status { color: #E4E4E7; font-size: 8.6pt; font-weight: 600; }
                QLabel#pct { color: #A1A1AA; font-size: 8.6pt; font-weight: 700; }
                QLabel#hint { color: #52525B; font-size: 7.2pt; }
                QProgressBar {
                    background: #1F1F1F;
                    border: none;
                    border-radius: 4px;
                }
                QProgressBar::chunk {
                    background: #FAFAFA;
                    border-radius: 4px;
                }
            """)

            root = QVBoxLayout(self)
            root.setContentsMargins(10, 10, 10, 10)
            card = QFrame()
            card.setObjectName("card")
            root.addWidget(card)

            lay = QVBoxLayout(card)
            lay.setContentsMargins(24, 22, 24, 18)
            lay.setSpacing(4)

            brand = QLabel("SSWITCH")
            brand.setObjectName("brand")
            lay.addWidget(brand)

            by = QLabel(
                '<span style="color:#71717A;">by </span>'
                f'<span style="color:{COLOR_ORANGE};">@toolip</span>'
            )
            by.setTextFormat(Qt.TextFormat.RichText)
            by.setObjectName("by")
            lay.addWidget(by)

            lay.addStretch(1)

            status_row = QHBoxLayout()
            status_row.setContentsMargins(0, 0, 0, 0)
            self.status = QLabel("Preparando…")
            self.status.setObjectName("status")
            self.pct = QLabel("0%")
            self.pct.setObjectName("pct")
            status_row.addWidget(self.status, 1)
            status_row.addWidget(self.pct)
            lay.addLayout(status_row)

            self.bar = QProgressBar()
            self.bar.setRange(0, 1000)
            self.bar.setValue(0)
            self.bar.setTextVisible(False)
            self.bar.setFixedHeight(8)
            lay.addWidget(self.bar)

            self.hint = QLabel("")
            self.hint.setObjectName("hint")
            lay.addWidget(self.hint)

            self.duration = random.uniform(LOAD_MIN_SECONDS, LOAD_MAX_SECONDS)
            self.started_at = 0.0
            self.anim_done = False
            self.work_ok = None
            self.failed = False

            self.thread_ = WorkThread(packages)
            self.thread_.step.connect(self._on_step)
            self.thread_.done.connect(self._on_done)

            self.timer = QTimer(self)
            self.timer.setInterval(30)
            self.timer.timeout.connect(self._tick)

        def begin(self):
            self.started_at = time.monotonic()
            self.timer.start()
            self.thread_.start()

        def _on_step(self, text: str):
            self.status.setText(text)

        def _tick(self):
            elapsed = time.monotonic() - self.started_at
            frac = min(1.0, elapsed / self.duration)
            if frac >= 1.0:
                self.anim_done = True
            # mientras el trabajo no termine, la barra no pasa del 99 %
            if self.work_ok is None and frac >= 0.99:
                frac = 0.99
            self.bar.setValue(int(frac * 1000))
            self.pct.setText(f"{int(frac * 100)}%")
            if self.failed:
                self.timer.stop()
                return
            self._maybe_finish()

        def _on_done(self, ok: bool, msg: str):
            self.work_ok = ok
            if not ok:
                self.failed = True
                self.status.setStyleSheet(
                    f"color: {COLOR_RED}; font-size: 8.6pt; font-weight: 600;"
                )
                self.status.setText(msg)
                self.hint.setText(f"Revisa el log: {LOG_FILE}")
                QTimer.singleShot(3000, QApplication.instance().quit)
                return
            self._maybe_finish()

        def _maybe_finish(self):
            if self.anim_done and self.work_ok:
                self.timer.stop()
                self.bar.setValue(1000)
                self.pct.setText("100%")
                self.status.setText("Iniciando SSWITCH…")
                QTimer.singleShot(300, self._launch_and_quit)

        def _launch_and_quit(self):
            try:
                start_app()
            except Exception as e:
                log(f"[launch] error: {type(e).__name__}: {e}")
            QApplication.instance().quit()

    app = QApplication(sys.argv)
    win = LoaderWindow()
    win.show()

    screen = app.primaryScreen().availableGeometry()
    win.move(screen.center().x() - win.width() // 2, screen.center().y() - win.height() // 2)

    win.begin()
    app.exec()
    win.thread_.wait(3000)
    return bool(win.work_ok)


# ---------- arranque ----------

def main():
    packages = missing_deps()

    # PyQt6 hace falta para dibujar la ventana; si no está, se instala primero sin interfaz
    if "PyQt6" in packages:
        ok, _ = pip_install("PyQt6")
        if not ok:
            print("No se pudo instalar PyQt6. Revisa:", LOG_FILE)
            sys.exit(1)
        packages = [p for p in packages if p != "PyQt6"]

    if not run_loader_window(packages):
        sys.exit(1)


if __name__ == "__main__":
    main()
