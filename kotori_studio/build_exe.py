"""Reproducible PyInstaller build script for VoiceStudio.exe (Windows x64).

Usage:
    python kotori_studio/build_exe.py

Requires a lean Python 3.11/3.12 virtual environment with:
    pip install fastapi uvicorn[standard] websockets python-multipart psutil pyyaml
                requests numpy scipy soundfile soxr gradio_client pillow pystray pyinstaller
"""

import os
import shutil
import subprocess
import sys

STUDIO_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(STUDIO_DIR)
FRONTEND_DIST = os.path.join(STUDIO_DIR, "frontend", "dist")
ICON_PATH = os.path.join(STUDIO_DIR, "assets", "voice_studio.ico")
AUDIO_SRC_PY = os.path.join(ROOT_DIR, "scripts", "rvc_audio_source.py")
ENTRY_PY = os.path.join(STUDIO_DIR, "desktop_entry.py")

BUILD_WORK = os.path.join(ROOT_DIR, ".pyinstaller_build")
DIST_DIR = os.path.join(ROOT_DIR, "dist_exe")


def main() -> None:
    if not os.path.isdir(FRONTEND_DIST) or not os.path.isfile(os.path.join(FRONTEND_DIST, "index.html")):
        raise SystemExit(f"Frontend dist not found at {FRONTEND_DIST}. Run `npm run build` inside kotori_studio/frontend first.")
    if not os.path.isfile(AUDIO_SRC_PY):
        raise SystemExit(f"Missing {AUDIO_SRC_PY}")

    shutil.rmtree(BUILD_WORK, ignore_errors=True)
    shutil.rmtree(DIST_DIR, ignore_errors=True)

    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable,
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", "VoiceStudio",
        "--distpath", DIST_DIR,
        "--workpath", BUILD_WORK,
        "--specpath", BUILD_WORK,
        "--paths", ROOT_DIR,
        "--paths", os.path.join(ROOT_DIR, "scripts"),
        "--add-data", f"{FRONTEND_DIST}{sep}frontend_dist",
        "--add-data", f"{AUDIO_SRC_PY}{sep}scripts",
        "--add-data", f"{os.path.join(STUDIO_DIR, 'assets')}{sep}assets",
        # FastAPI / Uvicorn / Starlette / WebSockets hidden imports
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols",
        "--hidden-import", "uvicorn.protocols.http",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.http.h11_impl",
        "--hidden-import", "uvicorn.protocols.websockets",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.protocols.websockets.websockets_impl",
        "--hidden-import", "uvicorn.lifespan",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "multipart",
        "--hidden-import", "python_multipart",
        "--hidden-import", "pystray._win32",
        "--hidden-import", "rvc_audio_source",
        "--collect-all", "_soundfile_data",
        "--collect-binaries", "soxr",
        "--collect-data", "gradio_client",
        # Exclude heavy ML/GUI modules if ever present in environment
        "--exclude-module", "torch",
        "--exclude-module", "torchaudio",
        "--exclude-module", "torchvision",
        "--exclude-module", "transformers",
        "--exclude-module", "gradio",
        "--exclude-module", "matplotlib",
        "--exclude-module", "tkinter",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PySide6",
        "--exclude-module", "IPython",
        "--exclude-module", "jupyter",
        "--exclude-module", "pytest",
    ]
    if os.path.isfile(ICON_PATH):
        cmd.extend(["--icon", ICON_PATH])

    # When building from a venv derived from Conda Python on Windows, Conda stores
    # OpenSSL/SQLite/Expat/FFI DLLs in <base_prefix>/Library/bin rather than <venv>.
    # Prepend base_prefix Library\bin to PATH so PyInstaller resolves the exact matching DLLs
    # instead of picking up stale OpenSSL DLLs from system PATH.
    build_env = os.environ.copy()
    conda_lib_bin = os.path.join(sys.base_prefix, "Library", "bin")
    conda_dlls = os.path.join(sys.base_prefix, "DLLs")
    extra_bins = [p for p in (conda_lib_bin, conda_dlls, sys.base_prefix) if os.path.isdir(p)]
    if extra_bins:
        build_env["PATH"] = os.pathsep.join(extra_bins) + os.pathsep + build_env.get("PATH", "")
        if os.path.isdir(conda_lib_bin):
            for dll_name in (
                "libssl-3-x64.dll",
                "libcrypto-3-x64.dll",
                "ffi.dll",
                "ffi-8.dll",
                "sqlite3.dll",
                "libexpat.dll",
                "liblzma.dll",
                "libbz2.dll",
                "zlib.dll",
            ):
                dll_path = os.path.join(conda_lib_bin, dll_name)
                if os.path.isfile(dll_path):
                    cmd.extend(["--add-binary", f"{dll_path}{sep}."])

    cmd.append(ENTRY_PY)

    print("Running PyInstaller build:", " ".join(cmd[:12]), "...", flush=True)
    subprocess.run(cmd, cwd=ROOT_DIR, env=build_env, check=True)
    exe_out = os.path.join(DIST_DIR, "VoiceStudio", "VoiceStudio.exe")
    if not os.path.isfile(exe_out):
        raise SystemExit(f"Build succeeded but {exe_out} not found!")
    print(f"BUILD_EXE_OK: {exe_out}", flush=True)


if __name__ == "__main__":
    main()
