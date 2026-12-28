"""Centralized dynamic paths and constants for Voice Studio (source & PyInstaller frozen EXE compatible)."""

import os
import shutil
import sys

IS_FROZEN = bool(getattr(sys, "frozen", False))


def _resolve_roots() -> tuple[str, str, str]:
    """Return (ROOT_DIR, STUDIO_DIR, FRONTEND_DIST) cleanly in both source and frozen EXE modes."""
    if IS_FROZEN:
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        bundle_dir = getattr(sys, "_MEIPASS", exe_dir)

        # Auto-detect workspace root: check exe_dir, parent, and grandparent for GPT-SoVITS / studio_data / scripts
        root_dir = exe_dir
        markers = ("GPT-SoVITS", "Applio-RVC", "tunnel_config.ini", "studio_data")
        for cand in (exe_dir, os.path.dirname(exe_dir), os.path.dirname(os.path.dirname(exe_dir))):
            if cand and os.path.isdir(cand) and any(os.path.exists(os.path.join(cand, m)) for m in markers):
                root_dir = cand
                break

        # Prefer bundled frontend_dist inside _MEIPASS, fallback to sibling folders
        fe_dist = os.path.join(bundle_dir, "frontend_dist")
        if not os.path.isdir(fe_dist):
            for cand in (
                os.path.join(exe_dir, "frontend_dist"),
                os.path.join(root_dir, "kotori_studio", "frontend", "dist"),
            ):
                if os.path.isdir(cand):
                    fe_dist = cand
                    break
        return root_dir, bundle_dir, fe_dist

    backend_dir = os.path.dirname(os.path.abspath(__file__))
    studio_dir = os.path.dirname(backend_dir)
    root_dir = os.path.dirname(studio_dir)
    fe_dist = os.path.join(studio_dir, "frontend", "dist")
    return root_dir, studio_dir, fe_dist


ROOT_DIR, STUDIO_DIR, FRONTEND_DIST = _resolve_roots()
BUNDLE_DIR = getattr(sys, "_MEIPASS", STUDIO_DIR)

STUDIO_DATA = os.path.join(ROOT_DIR, "studio_data")
TTS_HISTORY_DIR = os.path.join(STUDIO_DATA, "tts_history")
DATASETS_DIR = os.path.join(STUDIO_DATA, "datasets")
REFS_UPLOAD_DIR = os.path.join(STUDIO_DATA, "character_refs")
HISTORY_DB = os.path.join(STUDIO_DATA, "history.db")
KANA_DICT_PATH = os.path.join(STUDIO_DATA, "kana_dict.json")
CHARACTERS_PATH = os.path.join(STUDIO_DATA, "characters.json")
SERVER_CONFIG_PATH = os.path.join(STUDIO_DATA, "server_config.json")

SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
if not os.path.isdir(SCRIPTS_DIR) and os.path.isdir(os.path.join(BUNDLE_DIR, "scripts")):
    SCRIPTS_DIR = os.path.join(BUNDLE_DIR, "scripts")

GSV_DIR = os.path.join(ROOT_DIR, "GPT-SoVITS")
APPLIO_DIR = os.path.join(ROOT_DIR, "Applio-RVC")
RVC_MODEL_DIR = os.path.join(ROOT_DIR, "Kotori_RVC_v2_Model")
RVC_CACHE_ROOT = os.path.join(ROOT_DIR, "rvc_api_cache")
SONG_META_PATH = os.path.join(RVC_CACHE_ROOT, "song_meta.json")
COVERS_DIR = os.path.join(ROOT_DIR, "covers")
TUNNEL_CFG_PATH = os.path.join(ROOT_DIR, "tunnel_config.ini")
TTS_INFER_YAML = os.path.join(GSV_DIR, "GPT_SoVITS", "configs", "tts_infer.yaml")


def _find_conda_python(env_var: str, env_names: tuple[str, ...], fallback_sys: bool = False) -> str:
    explicit = os.environ.get(env_var, "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit

    exe_name = "python.exe" if os.name == "nt" else "python"
    sub_dir = "" if os.name == "nt" else "bin"

    candidate_roots: list[str] = []
    if not IS_FROZEN:
        cur_env = os.path.dirname(sys.executable) if os.name == "nt" else os.path.dirname(os.path.dirname(sys.executable))
        candidate_roots.append(os.path.dirname(cur_env))

    conda_exe = os.environ.get("CONDA_EXE", "").strip()
    if conda_exe and os.path.isfile(conda_exe):
        candidate_roots.append(os.path.join(os.path.dirname(os.path.dirname(conda_exe)), "envs"))

    candidate_roots.extend([
        os.path.join(os.path.expanduser("~"), "anaconda3", "envs"),
        os.path.join(os.path.expanduser("~"), "miniconda3", "envs"),
        os.path.join(os.path.expanduser("~"), "miniforge3", "envs"),
        r"D:\Anaconda\envs",
        r"D:\Anaconda3\envs",
        r"D:\Miniconda3\envs",
        r"C:\Anaconda3\envs",
        r"C:\ProgramData\anaconda3\envs",
        r"C:\ProgramData\miniconda3\envs",
    ])
    for root in candidate_roots:
        if not root or not os.path.isdir(root):
            continue
        for name in env_names:
            cand = os.path.join(root, name, sub_dir, exe_name) if sub_dir else os.path.join(root, name, exe_name)
            if os.path.isfile(cand):
                return cand

    if fallback_sys and not IS_FROZEN and os.path.isfile(sys.executable):
        return sys.executable
    return shutil.which("python") or ("" if IS_FROZEN else sys.executable)


GSV_PYTHON = _find_conda_python("STUDIO_GSV_PYTHON", ("GPTSoVits", "gpt-sovits", "gsv"), fallback_sys=True)
APPLIO_PYTHON = _find_conda_python("STUDIO_APPLIO_PYTHON", ("ApplioRVC", "applio", "rvc"), fallback_sys=False)
GSV_ENV_DIR = (
    (os.path.dirname(GSV_PYTHON) if os.name == "nt" else os.path.dirname(os.path.dirname(GSV_PYTHON)))
    if GSV_PYTHON
    else ""
)

STUDIO_HOST = "127.0.0.1"
STUDIO_PORT = 8860
TTS_PORT = 9880
RVC_PORT = 7860

for _d in (STUDIO_DATA, TTS_HISTORY_DIR, DATASETS_DIR, REFS_UPLOAD_DIR, RVC_CACHE_ROOT):
    os.makedirs(_d, exist_ok=True)
