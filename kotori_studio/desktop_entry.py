"""Native Windows Desktop Executable Entrypoint for Voice Studio (VoiceStudio.exe).

Features:
- Safe stdout/stderr redirection to studio_data/studio_runtime.log when built with --noconsole
- Single-instance detection: if 127.0.0.1:8860 is already healthy, immediately opens the UI window
- Launches FastAPI + Uvicorn in a background daemon thread (0 VRAM)
- Opens borderless native desktop window via Edge --app (fallback Chrome --app / default browser)
- Runs a clean Windows System Tray icon (pystray) for reopening window or cleanly exiting
"""

import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

# Ensure project root / bundle dir is importable
if getattr(sys, "frozen", False):
    _BASE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    if _BASE not in sys.path:
        sys.path.insert(0, _BASE)
    _SCRIPTS = os.path.join(_BASE, "scripts")
    if os.path.isdir(_SCRIPTS) and _SCRIPTS not in sys.path:
        sys.path.insert(0, _SCRIPTS)
else:
    _ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)

from kotori_studio.backend.paths import BUNDLE_DIR, ROOT_DIR, STUDIO_DATA, STUDIO_HOST, STUDIO_PORT


def _setup_gui_stdio() -> str:
    """Prevent crashes in --noconsole executables when libraries write to stdout/stderr."""
    os.makedirs(STUDIO_DATA, exist_ok=True)
    log_path = os.path.join(STUDIO_DATA, "studio_runtime.log")
    if sys.stdout is None or sys.stderr is None:
        log_fh = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_fh
        if sys.stderr is None:
            sys.stderr = log_fh
    try:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] VoiceStudio starting (frozen={getattr(sys, 'frozen', False)}, root={ROOT_DIR})\n")
    except Exception:
        pass
    return log_path


def _health_ok(timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(f"http://{STUDIO_HOST}:{STUDIO_PORT}/api/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def _open_desktop_window(force_browser: bool = False) -> None:
    url = f"http://{STUDIO_HOST}:{STUDIO_PORT}"
    if force_browser:
        webbrowser.open(url)
        return

    candidates = [
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LocalAppData", ""), "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for browser in candidates:
        if browser and os.path.isfile(browser):
            try:
                subprocess.Popen(
                    [browser, f"--app={url}", "--window-size=1440,920"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return
            except Exception:
                pass
    webbrowser.open(url)


def _load_tray_image():
    from PIL import Image, ImageDraw

    ico_cands = [
        os.path.join(BUNDLE_DIR, "assets", "voice_studio.ico"),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "voice_studio.ico"),
    ]
    for p in ico_cands:
        if os.path.isfile(p):
            try:
                return Image.open(p)
            except Exception:
                pass

    # Fallback generated botanical emerald badge
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([4, 4, 60, 60], radius=16, fill=(47, 120, 76, 255))
    draw.ellipse([40, 8, 56, 24], fill=(224, 122, 95, 255))
    draw.polygon([(20, 44), (36, 18), (44, 24), (28, 48)], fill=(255, 255, 255, 255))
    return img


def main() -> None:
    _setup_gui_stdio()
    os.chdir(ROOT_DIR)

    # Single-instance behavior: if already running, just pop open the UI window and exit!
    if _health_ok(timeout=0.7):
        _open_desktop_window(force_browser=False)
        return

    from kotori_studio.backend.app import run_server, set_shutdown_callback
    from kotori_studio.backend.process_mgr import proc_mgr
    from kotori_studio.backend.telemetry import telemetry_svc

    # Start FastAPI/Uvicorn server in background thread
    srv_thread = threading.Thread(target=run_server, daemon=True)
    srv_thread.start()

    # Wait until HTTP server is ready (typically < 1.5s)
    for _ in range(40):
        if _health_ok(timeout=0.5):
            break
        time.sleep(0.25)

    # Open desktop app window unless started with --headless
    if "--headless" not in sys.argv:
        _open_desktop_window(force_browser=False)

    # Run Windows System Tray icon (blocking main thread cleanly until quit)
    try:
        import pystray

        def _quit_keep(icon, _item):
            telemetry_svc.stop()
            icon.stop()
            os._exit(0)

        def _quit_stop_all(icon, _item):
            try:
                proc_mgr.stop_core_all()
            except Exception:
                pass
            telemetry_svc.stop()
            icon.stop()
            os._exit(0)

        menu = pystray.Menu(
            pystray.MenuItem("打开 Voice Studio 桌面窗口", lambda _i, _m: _open_desktop_window(False), default=True),
            pystray.MenuItem("在默认浏览器中打开", lambda _i, _m: _open_desktop_window(True)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出中控台（保留 9880/7860 运行）", _quit_keep),
            pystray.MenuItem("退出并停止全部核心服务", _quit_stop_all),
        )
        tray = pystray.Icon("VoiceStudio", _load_tray_image(), "Voice Studio (127.0.0.1:8860)", menu)
        set_shutdown_callback(lambda: tray.stop())
        tray.run()
    except Exception:
        # Headless / tray fallback: keep alive until server thread exits or /api/app/shutdown calls os._exit
        while srv_thread.is_alive():
            time.sleep(1.0)


if __name__ == "__main__":
    main()
