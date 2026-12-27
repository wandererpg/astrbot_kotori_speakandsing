"""Centralized dynamic paths and constants for Voice Studio (zero hardcoded personal paths)."""

import os
import shutil
import sys

# Derive repository / workspace root dynamically from this file:
# <ROOT_DIR>/kotori_studio/backend/paths.py
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
STUDIO_DIR = os.path.dirname(BACKEND_DIR)
ROOT_DIR = os.path.dirname(STUDIO_DIR)
FRONTEND_DIST = os.path.join(STUDIO_DIR, "frontend", "dist")

STUDIO_DATA = os.path.join(ROOT_DIR, "studio_data")
TTS_HISTORY_DIR = os.path.join(STUDIO_DATA, "tts_history")
DATASETS_DIR = os.path.join(STUDIO_DATA, "datasets")
REFS_UPLOAD_DIR = os.path.join(STUDIO_DATA, "character_refs")
HISTORY_DB = os.path.join(STUDIO_DATA, "history.db")
KANA_DICT_PATH = os.path.join(STUDIO_DATA, "kana_dict.json")
CHARACTERS_PATH = os.path.join(STUDIO_DATA, "characters.json")
SERVER_CONFIG_PATH = os.path.join(STUDIO_DATA, "server_config.json")

SCRIPTS_DIR = os.path.join(ROOT_DIR, "scripts")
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

    # Check relative to current interpreter's envs directory first (e.g., <CondaRoot>/envs/<Name>)
    cur_env = os.path.dirname(sys.executable) if os.name == "nt" else os.path.dirname(os.path.dirname(sys.executable))
    envs_parent = os.path.dirname(cur_env)
    candidate_roots = [
        envs_parent,
        os.path.join(os.path.expanduser("~"), "anaconda3", "envs"),
        os.path.join(os.path.expanduser("~"), "miniconda3", "envs"),
        os.path.join(os.path.expanduser("~"), "miniforge3", "envs"),
        r"D:\Anaconda\envs",
        r"C:\Anaconda3\envs",
        r"C:\ProgramData\anaconda3\envs",
        r"C:\ProgramData\miniconda3\envs",
    ]
    for root in candidate_roots:
        if not root or not os.path.isdir(root):
            continue
        for name in env_names:
            cand = os.path.join(root, name, sub_dir, exe_name) if sub_dir else os.path.join(root, name, exe_name)
            if os.path.isfile(cand):
                return cand

    if fallback_sys and os.path.isfile(sys.executable):
        return sys.executable
    return shutil.which("python") or sys.executable


GSV_PYTHON = _find_conda_python("STUDIO_GSV_PYTHON", ("GPTSoVits", "gpt-sovits", "gsv"), fallback_sys=True)
APPLIO_PYTHON = _find_conda_python("STUDIO_APPLIO_PYTHON", ("ApplioRVC", "applio", "rvc"), fallback_sys=False)
GSV_ENV_DIR = os.path.dirname(GSV_PYTHON) if os.name == "nt" else os.path.dirname(os.path.dirname(GSV_PYTHON))

STUDIO_HOST = "127.0.0.1"
STUDIO_PORT = 8860
TTS_PORT = 9880
RVC_PORT = 7860

for _d in (STUDIO_DATA, TTS_HISTORY_DIR, DATASETS_DIR, REFS_UPLOAD_DIR, RVC_CACHE_ROOT):
    os.makedirs(_d, exist_ok=True)
