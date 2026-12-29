"""Kotori RVC v2 Singing Cover API Server (port 7860, Gradio 4.x).

100% protocol-compatible with CCYellowStar2/astrbot_plugin_rvc_svc:
- Exposes Radio component labeled '人声分离模型 (UVR)' with choices:
  ['VR-HP5 (默认)', 'MSST BS-Roformer']
- Exposes api_name='/show_model' returning list[str] of available RVC models
- Exposes api_name='/convert' taking:
  (song_name_src, key_shift, vocal_vol, inst_vol, model_dropdown,
   reverb_intensity, delay_intensity, uvr_choice)
  and returning a mixed 48 kHz stereo MP3 audio file path.

VRAM-safe architecture for 8 GB RTX 4060 running alongside port 9880 TTS:
- Server itself holds 0 MiB GPU VRAM at idle.
- UVR5 separation runs in a clean GPTSoVits subprocess (frees 100% VRAM on exit).
- RVC inference runs in a clean ApplioRVC subprocess (frees 100% VRAM on exit).
- Serialized by a single GPU lock so concurrent requests queue cleanly without OOM.
"""

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import numpy as np
import soundfile as sf
import soxr
from scipy.signal import butter, sosfiltfilt, fftconvolve
import gradio as gr

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from rvc_audio_source import (
    fetch_song_audio,
    normalize_song_id,
    normalize_title_key,
    resolve_song_metadata,
)

ROOT_DIR = os.path.dirname(SCRIPTS_DIR)
MODEL_DIR = os.path.join(ROOT_DIR, "Kotori_RVC_v2_Model")
APPLIO_DIR = os.path.join(ROOT_DIR, "Applio-RVC")
COVERS_DIR = os.path.join(ROOT_DIR, "covers")


def _find_env_python(env_var: str, names: tuple[str, ...], fallback_sys: bool = False) -> str:
    explicit = os.environ.get(env_var, "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit
    exe = "python.exe" if os.name == "nt" else "python"
    cur_env = os.path.dirname(sys.executable) if os.name == "nt" else os.path.dirname(os.path.dirname(sys.executable))
    roots = [
        os.path.dirname(cur_env),
        os.path.join(os.path.expanduser("~"), "anaconda3", "envs"),
        os.path.join(os.path.expanduser("~"), "miniconda3", "envs"),
        r"D:\Anaconda\envs",
        r"C:\Anaconda3\envs",
        r"C:\ProgramData\anaconda3\envs",
    ]
    for r in roots:
        if not r or not os.path.isdir(r):
            continue
        for n in names:
            cand = os.path.join(r, n, exe) if os.name == "nt" else os.path.join(r, n, "bin", exe)
            if os.path.isfile(cand):
                return cand
    return sys.executable if fallback_sys else (shutil.which("python") or sys.executable)


GSV_PYTHON = _find_env_python("STUDIO_GSV_PYTHON", ("GPTSoVits", "gpt-sovits", "gsv"), fallback_sys=True)
APPLIO_PYTHON = _find_env_python("STUDIO_APPLIO_PYTHON", ("ApplioRVC", "applio", "rvc"), fallback_sys=False)

CACHE_ROOT = os.path.join(ROOT_DIR, "rvc_api_cache")
DL_DIR = os.path.join(CACHE_ROOT, "downloads")
STEM_DIR = os.path.join(CACHE_ROOT, "stems")
OUT_DIR = os.path.join(CACHE_ROOT, "outputs")
META_JSON = os.path.join(CACHE_ROOT, "song_meta.json")
for _d in (DL_DIR, STEM_DIR, OUT_DIR):
    os.makedirs(_d, exist_ok=True)

UVR_FAST_LABEL = "VR-HP5 (默认)"
UVR_PRO_LABEL = "MSST BS-Roformer"
SR = 48000

KOTORI_PTH = os.path.join(MODEL_DIR, "Kotori_RVC_v2_48k_250e_9250s.pth")
KOTORI_INDEX = os.path.join(MODEL_DIR, "Kotori_RVC_v2_48k.index")

# Built-in Kotori presets (high-note anti-crack/anti-metallic vs high timbre fidelity vs natural ballad)
BUILTIN_PRESETS = {
    "Kotori_V2_HighNote.pth": {
        "pth": KOTORI_PTH,
        "index": KOTORI_INDEX,
        "index_rate": 0.34,
        "protect": 0.50,
        "volume_envelope": 0.45,
        "f0_method": "fcpe",
        "f0_autotune": False,
        "f0_autotune_strength": 0.0,
        "condition_input": True,
        "top_hz": 12200.0,
    },
    "Kotori_V2_Pro.pth": {
        "pth": KOTORI_PTH,
        "index": KOTORI_INDEX,
        "index_rate": 0.65,
        "protect": 0.44,
        "volume_envelope": 0.35,
        "f0_method": "fcpe",
        "f0_autotune": False,
        "f0_autotune_strength": 0.0,
        "condition_input": True,
        "top_hz": 12400.0,
    },
    "Kotori_V2_Soft.pth": {
        "pth": KOTORI_PTH,
        "index": KOTORI_INDEX,
        "index_rate": 0.46,
        "protect": 0.48,
        "volume_envelope": 0.40,
        "f0_method": "fcpe",
        "f0_autotune": False,
        "f0_autotune_strength": 0.0,
        "condition_input": True,
        "top_hz": 12200.0,
    },
}

_GPU_LOCK = threading.Lock()
STUDIO_WEBHOOK_BASE = "http://127.0.0.1:8860/api/internal"


def _post_studio_async(endpoint: str, payload: dict) -> None:
    def _send():
        try:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                f"{STUDIO_WEBHOOK_BASE}/{endpoint}",
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=0.6).close()
        except Exception:
            pass
    threading.Thread(target=_send, daemon=True).start()


def _log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    text = f"[{ts}] [Kotori-RVC-API] {msg}"
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("gbk", "replace").decode("gbk", "replace"), flush=True)


def _find_matching_index(pth_path: str) -> str:
    stem = os.path.splitext(os.path.basename(pth_path))[0]
    base_no_steps = re.sub(r"_\d+e_\d+s$", "", stem)
    for pat in (f"{stem}*.index", f"{base_no_steps}*.index"):
        cands = sorted(glob.glob(os.path.join(MODEL_DIR, pat)), key=os.path.getmtime, reverse=True)
        if cands:
            return cands[0]
    return ""


def discover_models() -> dict[str, dict]:
    models = {}
    handled_pths: set[str] = set()
    if os.path.isfile(KOTORI_PTH):
        handled_pths.add(os.path.abspath(KOTORI_PTH))
        for name, cfg in BUILTIN_PRESETS.items():
            models[name] = dict(cfg)

    # Auto-expose HighNote & Pro presets for Shinkai Sora when its trained weights exist
    sora_pths = sorted(glob.glob(os.path.join(MODEL_DIR, "ShinkaiSora_RVC*.pth")), key=os.path.getmtime, reverse=True)
    if sora_pths:
        sora_pth = sora_pths[0]
        sora_idx = _find_matching_index(sora_pth)
        handled_pths.add(os.path.abspath(sora_pth))
        models["ShinkaiSora_HighNote.pth"] = {
            "pth": sora_pth,
            "index": sora_idx,
            "index_rate": 0.25,
            "protect": 0.50,
            "volume_envelope": 0.45,
            "f0_method": "fcpe",
            "f0_autotune": False,
            "f0_autotune_strength": 0.0,
            "condition_input": True,
            "top_hz": 10500.0,
        }
        models["ShinkaiSora_Pro.pth"] = {
            "pth": sora_pth,
            "index": sora_idx,
            "index_rate": 0.42,
            "protect": 0.48,
            "volume_envelope": 0.38,
            "f0_method": "fcpe",
            "f0_autotune": False,
            "f0_autotune_strength": 0.0,
            "condition_input": True,
            "top_hz": 10800.0,
        }

    if os.path.isdir(MODEL_DIR):
        for pth in sorted(glob.glob(os.path.join(MODEL_DIR, "*.pth"))):
            if os.path.abspath(pth) in handled_pths:
                continue
            bn = os.path.basename(pth)
            models[bn] = {
                "pth": pth,
                "index": _find_matching_index(pth),
                "index_rate": 0.58,
                "protect": 0.45,
                "volume_envelope": 0.40,
                "f0_method": "fcpe",
                "f0_autotune": False,
                "f0_autotune_strength": 0.0,
                "condition_input": True,
            }
    return models


def show_model() -> list[str]:
    names = list(discover_models().keys())
    _log(f"/show_model -> {names}")
    return names


def _safe_cache_key(song_id: str) -> str:
    if os.path.isfile(song_id):
        h = hashlib.md5(os.path.abspath(song_id).encode("utf-8")).hexdigest()[:10]
        base = re.sub(r"[^0-9A-Za-z_-]+", "_", os.path.splitext(os.path.basename(song_id))[0])[:24]
        return f"local_{base}_{h}"
    return re.sub(r"[^0-9A-Za-z_-]+", "_", song_id)


def _prune_old_outputs(max_files: int = 40) -> None:
    try:
        files = [
            os.path.join(OUT_DIR, f)
            for f in os.listdir(OUT_DIR)
            if f.endswith((".mp3", ".wav"))
        ]
        if len(files) <= max_files:
            return
        files.sort(key=lambda p: os.path.getmtime(p))
        for old in files[:-max_files]:
            try:
                os.remove(old)
            except OSError:
                pass
    except Exception:
        pass


def _ensure_audio_downloaded(song_id: str, cache_key: str) -> str:
    if os.path.isfile(song_id):
        return song_id
    cached = os.path.join(DL_DIR, f"{cache_key}.audio")
    if os.path.isfile(cached) and os.path.getsize(cached) > 64 * 1024:
        _log(f"Using cached download: {cached}")
        return cached
    content = fetch_song_audio(song_id)
    tmp = cached + ".tmp"
    with open(tmp, "wb") as f:
        f.write(content)
    os.replace(tmp, cached)
    _log(f"Downloaded & cached: {cached} ({len(content)/1024/1024:.2f} MB)")
    return cached


def _run_subprocess(cmd: list[str], cwd: str | None = None, step_name: str = "") -> None:
    _log(f"Running {step_name}: {' '.join(cmd[:4])} ...")
    t0 = time.perf_counter()
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    res = subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    dt = time.perf_counter() - t0
    if res.returncode != 0:
        tail = "\n".join((res.stdout + "\n" + res.stderr).splitlines()[-25:])
        raise RuntimeError(f"{step_name} failed (exit={res.returncode}, {dt:.1f}s):\n{tail}")
    _log(f"{step_name} finished in {dt:.1f}s")


def _ensure_stems(raw_audio_path: str, cache_key: str, uvr_choice: str) -> str:
    use_pro = (uvr_choice or "").strip() == UVR_PRO_LABEL or "roformer" in (uvr_choice or "").lower()
    mode_dir = "MSST-BS-RoFormer" if use_pro else "VR-HP5"
    stem_dir = os.path.join(STEM_DIR, mode_dir, cache_key)
    lead_wav = os.path.join(stem_dir, "01_original_lead_dry.wav")
    wet_wav = os.path.join(stem_dir, "01a_original_vocals_wet.wav")
    ins_wav = os.path.join(stem_dir, "02_instrumental.wav")

    if all(os.path.isfile(p) for p in (lead_wav, wet_wav, ins_wav)):
        _log(f"Using cached stems ({mode_dir}): {stem_dir}")
        return stem_dir

    os.makedirs(stem_dir, exist_ok=True)
    if use_pro:
        script = os.path.join(SCRIPTS_DIR, "separate_song_pro.py")
        try:
            _run_subprocess([GSV_PYTHON, script, raw_audio_path, stem_dir], step_name="UVR5-Pro(BS-RoFormer)")
            return stem_dir
        except Exception as err:
            if "out of memory" in str(err).lower() or "cuda" in str(err).lower():
                _log(f"BS-RoFormer CUDA OOM while TTS active; falling back to fast VR-HP5: {err}")
                shutil.rmtree(stem_dir, ignore_errors=True)
                return _ensure_stems(raw_audio_path, cache_key, UVR_FAST_LABEL)
            raise
    else:
        script = os.path.join(SCRIPTS_DIR, "separate_song_fast.py")
        _run_subprocess([GSV_PYTHON, script, raw_audio_path, stem_dir], step_name="UVR5-Fast(HP5+DeEcho)")
        return stem_dir


def _condition_lead_for_rvc(src_wav: str, dst_wav: str) -> None:
    """Pre-RVC vocal conditioning: clean 75Hz-11.5kHz BP, -54dB soft gate, gentle leveling.

    Removes residual high-frequency cymbal/separation hiss and tames sudden belting spikes
    before ContentVec/FCPE sees the vocal, preventing high-note crack and robotic buzz.
    """
    x, sr = sf.read(src_wav, dtype="float32")
    if x.ndim > 1:
        x = np.mean(x, axis=1)
    sos = butter(4, [75.0, 11500.0], btype="bandpass", fs=sr, output="sos")
    x = sosfiltfilt(sos, x).astype(np.float32)
    win = max(64, int(sr * 0.020))
    k = np.ones(win, dtype=np.float32) / win
    env = np.sqrt(fftconvolve(x ** 2, k, mode="same").clip(1e-12))
    env_db = 20.0 * np.log10(env + 1e-9)
    gate = np.clip((env_db - (-54.0)) / 8.0, 0.0, 1.0)
    over = np.maximum(0.0, env_db - (-16.0))
    comp_db = -over * (1.0 - 1.0 / 2.2)
    y = x * gate * (10.0 ** (comp_db / 20.0))
    peak = float(np.max(np.abs(y))) + 1e-9
    if peak > 0.85:
        y = y * (0.85 / peak)
    sf.write(dst_wav, y.astype(np.float32), sr, subtype="PCM_16")


def _run_rvc_infer(lead_wav: str, out_wav: str, model_cfg: dict, key_shift: int) -> None:
    actual_in = lead_wav
    tmp_cond = ""
    if model_cfg.get("condition_input", True):
        tmp_cond = out_wav + ".cond_in.wav"
        try:
            _condition_lead_for_rvc(lead_wav, tmp_cond)
            actual_in = tmp_cond
        except Exception as exc:
            _log(f"Warning: pre-RVC conditioning skipped ({exc})")
            actual_in = lead_wav

    cmd = [
        APPLIO_PYTHON,
        os.path.join(APPLIO_DIR, "core.py"),
        "infer",
        "--input-path", actual_in,
        "--output-path", out_wav,
        "--pth-path", model_cfg["pth"],
        "--pitch", str(int(key_shift)),
        "--index-rate", str(float(model_cfg["index_rate"])),
        "--volume-envelope", str(float(model_cfg["volume_envelope"])),
        "--protect", str(float(model_cfg["protect"])),
        "--f0-method", str(model_cfg["f0_method"]),
        "--export-format", "WAV",
        "--embedder-model", "contentvec",
    ]
    if model_cfg.get("f0_autotune"):
        cmd.extend(["--f0-autotune", "--f0-autotune-strength", str(float(model_cfg.get("f0_autotune_strength", 0.15)))])
    if model_cfg.get("index") and os.path.isfile(model_cfg["index"]):
        cmd.extend(["--index-path", model_cfg["index"]])
    try:
        _run_subprocess(cmd, cwd=APPLIO_DIR, step_name="Applio-RVC-Infer")
    finally:
        if tmp_cond and os.path.exists(tmp_cond):
            try:
                os.remove(tmp_cond)
            except OSError:
                pass


# ==================== Studio 48 kHz Mixing ====================

def _rms_active(x: np.ndarray, thresh_db: float = -35.0) -> float:
    mono = np.mean(x, axis=1) if x.ndim > 1 else x
    peak = float(np.max(np.abs(mono))) + 1e-9
    thr = peak * (10.0 ** (thresh_db / 20.0))
    mask = np.abs(mono) > thr
    if np.sum(mask) < 1000:
        return float(np.sqrt(np.mean(mono ** 2))) + 1e-9
    return float(np.sqrt(np.mean(mono[mask] ** 2))) + 1e-9


def _make_stereo_plate_ir(sr: int = SR, rt60: float = 1.25, predelay_ms: float = 20.0) -> np.ndarray:
    rng = np.random.default_rng(42)
    n = int(sr * rt60 * 1.3)
    t = np.arange(n, dtype=np.float32) / sr
    decay = np.exp(-6.907755 * t / max(rt60, 0.1))
    attack = np.minimum(1.0, t / 0.012)
    env = decay * attack
    sos_bp = butter(2, [220.0, 5800.0], btype="bandpass", fs=sr, output="sos")
    ir_l = sosfiltfilt(sos_bp, rng.standard_normal(n).astype(np.float32)) * env
    ir_r = sosfiltfilt(sos_bp, rng.standard_normal(n).astype(np.float32)) * env
    pd = int(sr * predelay_ms / 1000.0)
    ir = np.zeros((n + pd, 2), dtype=np.float32)
    ir[pd:, 0] = ir_l
    ir[pd:, 1] = ir_r
    energy = float(np.sqrt(np.mean(np.sum(ir ** 2, axis=0)))) + 1e-9
    ir /= energy
    return ir


def _soft_compress(x: np.ndarray, sr: int, threshold_db: float = -18.0, ratio: float = 2.2) -> np.ndarray:
    env_win = int(sr * 0.015)
    kernel = np.ones(env_win, dtype=np.float32) / env_win
    env = np.sqrt(fftconvolve(x ** 2, kernel, mode="same").clip(1e-12))
    env_db = 20.0 * np.log10(env + 1e-9)
    over = np.maximum(0.0, env_db - threshold_db)
    gain_db = -over * (1.0 - 1.0 / ratio)
    return x * (10.0 ** (gain_db / 20.0))


def _soft_limit(stereo: np.ndarray, ceiling: float = 0.912) -> np.ndarray:
    knee = ceiling * 0.85
    mag = np.max(np.abs(stereo), axis=1, keepdims=True)
    over = np.maximum(0.0, mag - knee)
    target = knee + (ceiling - knee) * np.tanh(over / (ceiling - knee + 1e-9))
    scale = np.where(mag > knee, target / (mag + 1e-9), 1.0)
    return np.clip(stereo * scale, -ceiling, ceiling)


def _apply_stereo_delay(mono: np.ndarray, sr: int, delay_intensity: float) -> np.ndarray:
    """Subtle filtered stereo ping-pong echo for 大混响 mode."""
    n = len(mono)
    out = np.zeros((n, 2), dtype=np.float32)
    if delay_intensity <= 0.0:
        return out
    sos_bp = butter(2, [380.0, 3600.0], btype="bandpass", fs=sr, output="sos")
    filt = sosfiltfilt(sos_bp, mono).astype(np.float32)
    mix = min(0.28, (delay_intensity / 10.0) * 0.24)
    d_l = int(sr * 0.30)
    d_r = int(sr * 0.45)
    for tap in range(1, 4):
        att = (0.48 ** (tap - 1)) * mix
        off_l = d_l * tap
        off_r = d_r * tap
        if off_l < n:
            out[off_l:, 0] += filt[: n - off_l] * att
        if off_r < n:
            out[off_r:, 1] += filt[: n - off_r] * att
    return out


def _load_48k(path: str, mono: bool = False) -> np.ndarray:
    x, sr = sf.read(path, dtype="float32")
    if mono and x.ndim > 1:
        x = np.mean(x, axis=1)
    if not mono and x.ndim == 1:
        x = np.stack([x, x], axis=1)
    if sr != SR:
        x = soxr.resample(x, sr, SR, quality="VHQ").astype(np.float32)
    return x


def _polish_rvc_vocal(kot: np.ndarray, sr: int = SR, top_hz: float = 12200.0) -> np.ndarray:
    """Studio anti-electronic / anti-crack vocal mastering:
    - Silky top rolloff (10.5kHz for 22k-VITS-sourced models, 12.2kHz for native 48k models)
    - Dual-band dynamic de-harsh (2.8-5.8kHz) + de-metallic/de-fizz (5.8-9.8kHz)
    - Warm chest body (+2.0 dB around 180-480 Hz) + smooth leveling comp + warm analog glue
    """
    top_hz = max(8500.0, min(14000.0, float(top_hz)))
    sos_bp = butter(4, [85.0, top_hz], btype="bandpass", fs=sr, output="sos")
    x = sosfiltfilt(sos_bp, kot).astype(np.float32)

    win = int(sr * 0.015)
    k = np.ones(win, dtype=np.float32) / win
    sos_body = butter(2, [180.0, 1400.0], btype="bandpass", fs=sr, output="sos")
    body = sosfiltfilt(sos_body, x).astype(np.float32)
    e_b = np.sqrt(fftconvolve(body ** 2, k, mode="same").clip(1e-12))

    # Band 1: Dynamic De-Harsh / De-Crack (2.8-5.8 kHz)
    sos_b1 = butter(2, [2800.0, 5800.0], btype="bandpass", fs=sr, output="sos")
    b1 = sosfiltfilt(sos_b1, x).astype(np.float32)
    e_1 = np.sqrt(fftconvolve(b1 ** 2, k, mode="same").clip(1e-12))
    att1 = -np.minimum(5.2, np.maximum(0.0, (e_1 / (e_b + 1e-4)) - 0.18) * 10.0)
    x = x - b1 * (1.0 - (10.0 ** (att1 / 20.0)))

    # Band 2: Dynamic De-Metallic / De-Fizz (5.8-9.8 kHz — eliminates robotic/VITS fizz!)
    hi_cut = min(9800.0, top_hz - 400.0)
    if hi_cut > 6200.0:
        sos_b2 = butter(2, [5800.0, hi_cut], btype="bandpass", fs=sr, output="sos")
        b2 = sosfiltfilt(sos_b2, x).astype(np.float32)
        e_2 = np.sqrt(fftconvolve(b2 ** 2, k, mode="same").clip(1e-12))
        att2 = -np.minimum(6.0, np.maximum(0.0, (e_2 / (e_b + 1e-4)) - 0.08) * 16.0)
        x = x - b2 * (1.0 - (10.0 ** (att2 / 20.0)))

    # Warm organic chest-body fullness (+2.0 dB around 180-480 Hz)
    sos_warm = butter(2, [180.0, 480.0], btype="bandpass", fs=sr, output="sos")
    x = x + sosfiltfilt(sos_warm, x).astype(np.float32) * 0.24

    # Smooth leveling compression + subtle analog warmth glue
    x = _soft_compress(x, sr, threshold_db=-18.0, ratio=2.4).astype(np.float32)
    x = (np.tanh(x * 1.12) / 1.12).astype(np.float32)
    return x


def _mix_to_mp3(
    stem_dir: str,
    kotori_wav: str,
    mp3_out: str,
    vocal_vol_db: float = 0.0,
    inst_vol_db: float = 0.0,
    reverb_intensity: float = 4.0,
    delay_intensity: float = 0.0,
    top_hz: float = 12200.0,
) -> str:
    t0 = time.perf_counter()
    ins = _load_48k(os.path.join(stem_dir, "02_instrumental.wav"), mono=False)
    ref_voc = _load_48k(os.path.join(stem_dir, "01a_original_vocals_wet.wav"), mono=False)
    kot = _load_48k(kotori_wav, mono=True)
    back_path = os.path.join(stem_dir, "01c_original_backing_harmonies.wav")
    back = _load_48k(back_path, mono=False) if os.path.isfile(back_path) else np.zeros_like(ins)

    n = ins.shape[0]
    kot = kot[:n] if len(kot) >= n else np.pad(kot, (0, n - len(kot)))
    back = back[:n] if back.shape[0] >= n else np.pad(back, ((0, n - back.shape[0]), (0, 0)))

    kot_comp = _polish_rvc_vocal(kot, SR, top_hz=top_hz)

    ref_rms = _rms_active(ref_voc)
    kot_rms = _rms_active(kot_comp)
    v_db = max(-6.0, min(6.0, float(vocal_vol_db)))
    i_db = max(-6.0, min(6.0, float(inst_vol_db)))
    gain = (ref_rms / kot_rms) * (10.0 ** ((0.4 + v_db) / 20.0))
    kot_matched = kot_comp * gain

    rev_val = max(0.0, min(10.0, float(reverb_intensity)))
    dly_val = max(0.0, min(10.0, float(delay_intensity)))
    if rev_val > 0.05:
        if rev_val <= 4.0:
            frac = rev_val / 4.0
            rt60 = 0.75 + 0.50 * frac
            wet = 0.14 * frac
        else:
            frac = (rev_val - 4.0) / 6.0
            rt60 = 1.25 + 1.15 * frac
            wet = 0.14 + 0.20 * frac
        ir = _make_stereo_plate_ir(sr=SR, rt60=rt60, predelay_ms=20.0)
        rev_l = fftconvolve(kot_matched, ir[:, 0], mode="full")[:n]
        rev_r = fftconvolve(kot_matched, ir[:, 1], mode="full")[:n]
        kot_stereo = np.stack([kot_matched + wet * rev_l, kot_matched + wet * rev_r], axis=1).astype(np.float32)
    else:
        kot_stereo = np.stack([kot_matched, kot_matched], axis=1).astype(np.float32)

    if dly_val > 0.05:
        kot_stereo = kot_stereo + _apply_stereo_delay(kot_matched, SR, dly_val)

    inst_gain = 10.0 ** (i_db / 20.0)
    backing_ratio = 0.25 if os.path.isfile(back_path) else 0.0
    # Safe bus headroom (-2.16 dBFS ceiling=0.78) prevents inter-sample clipping (>1.0) after MP3 encoding
    raw_mix = ins * 0.88 * inst_gain + kot_stereo * 0.88 + back * backing_ratio * inst_gain
    mixed = _soft_limit(raw_mix, ceiling=0.78)

    tmp_wav = mp3_out + ".tmp.wav"
    sf.write(tmp_wav, mixed, SR, subtype="PCM_16")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                tmp_wav,
                "-ar",
                "48000",
                "-codec:a",
                "libmp3lame",
                "-b:a",
                "192k",
                "-q:a",
                "0",
                mp3_out,
            ],
            check=True,
        )
    finally:
        if os.path.exists(tmp_wav):
            os.remove(tmp_wav)

    _log(f"Mixed 48kHz cover -> {mp3_out} ({n/SR:.1f}s, rev={rev_val}, dly={dly_val}) in {time.perf_counter()-t0:.1f}s")
    return mp3_out


def _find_local_repo_hit(
    song_id: str,
    cache_key: str,
    meta: dict,
    chosen_name: str,
    model_tag: str,
    key_shift_int: int,
    uvr_tag: str,
    vocal_vol: float,
    inst_vol: float,
    reverb_intensity: float,
    delay_intensity: float,
    exact_mp3: str,
) -> tuple[str | None, str]:
    """Check local finished cover repository before downloading/separating/inferring.

    Tier 1: Exact parameter match in OUT_DIR.
    Tier 2: Same song_id + same model + same key_shift clean 192k cover in OUT_DIR (when default mix params).
    Tier 3: Cross-source title match against local covers/ or OUT_DIR clean covers (e.g. different NetEase ID
            for the same song, or hand-crafted covers in covers/).
    """
    if os.path.isfile(exact_mp3) and os.path.getsize(exact_mp3) > 64 * 1024:
        return exact_mp3, "exact_cache"

    is_default_mix = (
        abs(float(vocal_vol or 0.0)) < 0.05
        and abs(float(inst_vol or 0.0)) < 0.05
        and abs(float(reverb_intensity if reverb_intensity is not None else 4.0) - 4.0) < 0.1
        and abs(float(delay_intensity or 0.0)) < 0.05
    )
    if not is_default_mix:
        return None, ""

    # Tier 2: Same song_id + same model + same key_shift, prefer BS-RoFormer clean 192k
    prefix = f"{cache_key}_{model_tag}_k{key_shift_int}_"
    tier2_cands: list[str] = []
    if os.path.isdir(OUT_DIR):
        for fn in os.listdir(OUT_DIR):
            if fn.startswith(prefix) and fn.endswith("_192k_clean.mp3"):
                fp = os.path.join(OUT_DIR, fn)
                if os.path.isfile(fp) and os.path.getsize(fp) > 64 * 1024:
                    tier2_cands.append(fp)
    if tier2_cands:
        tier2_cands.sort(key=lambda p: ("_pro_" in os.path.basename(p), os.path.getmtime(p)), reverse=True)
        return tier2_cands[0], "same_song_clean_repo"

    # Tier 3: Cross-source normalized title match (only for key_shift == 0)
    target_norm = normalize_title_key(meta.get("name") or "")
    if not target_norm or len(target_norm) < 2:
        return None, ""

    model_family = model_tag.split("_")[0].lower()

    # 3a) Check curated local covers/ directory (skip when user explicitly picked HighNote anti-crack preset)
    if key_shift_int == 0 and "highnote" not in model_tag.lower() and os.path.isdir(COVERS_DIR):
        cover_hits: list[str] = []
        for fp in glob.glob(os.path.join(COVERS_DIR, "*", "*.mp3")):
            if not os.path.isfile(fp) or os.path.getsize(fp) < 64 * 1024:
                continue
            bn_low = os.path.basename(fp).lower()
            dir_low = os.path.basename(os.path.dirname(fp)).lower()
            if model_family and model_family not in bn_low and model_family not in dir_low:
                continue
            if normalize_title_key(os.path.splitext(os.path.basename(fp))[0]) == target_norm:
                cover_hits.append(fp)
        if cover_hits:
            # Prefer vA over vB, then newest
            cover_hits.sort(key=lambda p: ("_va_" in os.path.basename(p).lower(), os.path.getmtime(p)), reverse=True)
            return cover_hits[0], "curated_covers_repo"

    # 3b) Check OUT_DIR for another song_id with identical resolved song title & same model/key
    if os.path.isfile(META_JSON) and os.path.isdir(OUT_DIR):
        try:
            meta_map = json.load(open(META_JSON, "r", encoding="utf-8"))
        except Exception:
            meta_map = {}
        matching_ids = {
            sid for sid, m in meta_map.items()
            if isinstance(m, dict) and normalize_title_key(m.get("name") or "") == target_norm
        }
        title_cands: list[str] = []
        for sid in matching_ids:
            p2 = f"{sid}_{model_tag}_k{key_shift_int}_"
            for fn in os.listdir(OUT_DIR):
                if fn.startswith(p2) and fn.endswith("_192k_clean.mp3"):
                    fp = os.path.join(OUT_DIR, fn)
                    if os.path.isfile(fp) and os.path.getsize(fp) > 64 * 1024:
                        title_cands.append(fp)
        if title_cands:
            title_cands.sort(key=lambda p: ("_pro_" in os.path.basename(p), os.path.getmtime(p)), reverse=True)
            return title_cands[0], "title_match_repo"

    return None, ""


# ==================== Gradio /convert Handler ====================

def convert(
    song_name_src: str,
    key_shift: int = 0,
    vocal_vol: float = 0.0,
    inst_vol: float = 0.0,
    model_dropdown: str = "Kotori_V2_Pro.pth",
    reverb_intensity: float = 4.0,
    delay_intensity: float = 0.0,
    uvr_choice: str = UVR_PRO_LABEL,
) -> str:
    t_total = time.perf_counter()
    if not song_name_src or not str(song_name_src).strip():
        raise gr.Error("请输入网易云歌曲 ID / 链接，或 B 站 BV 号 / 链接！")

    song_id = normalize_song_id(str(song_name_src))
    cache_key = _safe_cache_key(song_id)
    meta = resolve_song_metadata(song_id, cache_file=META_JSON)
    display_title = meta.get("display_title") or song_id

    models = discover_models()
    if not models:
        raise gr.Error(f"未在 {MODEL_DIR} 找到可用的 RVC 模型！")

    chosen_name = (model_dropdown or "").strip()
    if chosen_name not in models:
        chosen_name = next(iter(models.keys()))
    model_cfg = models[chosen_name]

    key_shift_int = max(-12, min(12, int(round(float(key_shift or 0)))))
    uvr_tag = "pro" if ("roformer" in (uvr_choice or "").lower() or uvr_choice == UVR_PRO_LABEL) else "hp5"
    model_tag = re.sub(r"[^0-9A-Za-z_-]+", "_", os.path.splitext(chosen_name)[0])
    out_name = (
        f"{cache_key}_{model_tag}_k{key_shift_int}_{uvr_tag}"
        f"_v{float(vocal_vol):+.1f}_i{float(inst_vol):+.1f}"
        f"_r{float(reverb_intensity):.1f}_d{float(delay_intensity):.1f}_192k_clean.mp3"
    )
    mp3_out = os.path.join(OUT_DIR, out_name)

    repo_hit, hit_reason = _find_local_repo_hit(
        song_id=song_id,
        cache_key=cache_key,
        meta=meta,
        chosen_name=chosen_name,
        model_tag=model_tag,
        key_shift_int=key_shift_int,
        uvr_tag=uvr_tag,
        vocal_vol=vocal_vol,
        inst_vol=inst_vol,
        reverb_intensity=reverb_intensity,
        delay_intensity=delay_intensity,
        exact_mp3=mp3_out,
    )
    if repo_hit:
        _log(f"/convert [LOCAL REPO HIT:{hit_reason}] in {time.perf_counter()-t_total:.2f}s -> {display_title} ({repo_hit})")
        _post_studio_async("rvc-progress", {
            "stage": "cache_hit",
            "percent": 95,
            "song_id": song_id,
            "title": display_title,
            "model_name": chosen_name,
            "uvr_mode": uvr_choice,
            "key_shift": key_shift_int,
            "message": f"命中本地曲库「{display_title}」，跳过推理直接上传云端！",
            "elapsed_sec": round(time.perf_counter() - t_total, 1),
        })
        mode_dir = "MSST-BS-RoFormer" if uvr_tag == "pro" else "VR-HP5"
        stem_dir_c = os.path.join(STEM_DIR, mode_dir, cache_key)
        _post_studio_async("rvc-done", {
            "song_id": song_id,
            "title": display_title,
            "model_name": chosen_name,
            "uvr_mode": uvr_choice,
            "key_shift": key_shift_int,
            "vocal_vol": float(vocal_vol or 0.0),
            "inst_vol": float(inst_vol or 0.0),
            "reverb": float(reverb_intensity if reverb_intensity is not None else 4.0),
            "delay": float(delay_intensity or 0.0),
            "file_path": repo_hit,
            "elapsed_sec": round(time.perf_counter() - t_total, 1),
            "stem_dir": stem_dir_c if os.path.isdir(stem_dir_c) else "",
            "rvc_vocal_path": os.path.join(stem_dir_c, f"kotori_{model_tag}_k{key_shift_int}.wav"),
            "cache_hit": True,
        })
        return repo_hit

    _log(
        f"/convert start: song={display_title} ({song_id}) model={chosen_name} key={key_shift_int} "
        f"uvr={uvr_choice} v={vocal_vol} i={inst_vol} rev={reverb_intensity} dly={delay_intensity}"
    )

    def _emit_stage(stage: str, percent: int, msg: str) -> None:
        _post_studio_async("rvc-progress", {
            "stage": stage,
            "percent": percent,
            "song_id": song_id,
            "title": display_title,
            "model_name": chosen_name,
            "uvr_mode": uvr_choice,
            "key_shift": key_shift_int,
            "message": msg,
            "elapsed_sec": round(time.perf_counter() - t_total, 1),
        })

    try:
        with _GPU_LOCK:
            _emit_stage("downloading", 12, f"正在下载音频：{display_title}")
            raw_audio = _ensure_audio_downloaded(song_id, cache_key)
            _emit_stage("separating", 35, f"正在执行人声分离 ({uvr_choice})：{display_title}")
            stem_dir = _ensure_stems(raw_audio, cache_key, uvr_choice)
            lead_wav = os.path.join(stem_dir, "01_original_lead_dry.wav")

            rvc_vocal_wav = os.path.join(stem_dir, f"kotori_{model_tag}_k{key_shift_int}.wav")
            if not (os.path.isfile(rvc_vocal_wav) and os.path.getsize(rvc_vocal_wav) > 1024):
                _emit_stage("rvc_infer", 72, f"正在用 {chosen_name} 进行 48kHz RVC 变声 (升调 {key_shift_int:+d})...")
                _run_rvc_infer(lead_wav, rvc_vocal_wav, model_cfg, key_shift_int)
            else:
                _log(f"Using cached RVC vocal: {rvc_vocal_wav}")

            _emit_stage("mixing", 90, f"正在执行 48kHz 防削波混音与 192k 压制：{display_title}")
            _mix_to_mp3(
                stem_dir=stem_dir,
                kotori_wav=rvc_vocal_wav,
                mp3_out=mp3_out,
                vocal_vol_db=float(vocal_vol or 0.0),
                inst_vol_db=float(inst_vol or 0.0),
                reverb_intensity=float(reverb_intensity if reverb_intensity is not None else 4.0),
                delay_intensity=float(delay_intensity or 0.0),
                top_hz=float(model_cfg.get("top_hz", 12200.0)),
            )
            _prune_old_outputs()
    except Exception as exc:
        _emit_stage("error", 0, f"翻唱失败：{exc}")
        raise

    total_dt = round(time.perf_counter() - t_total, 1)
    _log(f"/convert COMPLETE in {total_dt:.1f}s -> {display_title} ({mp3_out})")
    _post_studio_async("rvc-done", {
        "song_id": song_id,
        "title": display_title,
        "model_name": chosen_name,
        "uvr_mode": uvr_choice,
        "key_shift": key_shift_int,
        "vocal_vol": float(vocal_vol or 0.0),
        "inst_vol": float(inst_vol or 0.0),
        "reverb": float(reverb_intensity if reverb_intensity is not None else 4.0),
        "delay": float(delay_intensity or 0.0),
        "file_path": mp3_out,
        "elapsed_sec": total_dt,
        "stem_dir": stem_dir,
        "rvc_vocal_path": rvc_vocal_wav,
    })
    return mp3_out


def build_app() -> gr.Blocks:
    initial_models = show_model()
    default_model = initial_models[0] if initial_models else None

    with gr.Blocks(title="AI 角色 RVC v2 点歌翻唱后端 (7860)") as app:
        gr.Markdown("# AI 角色 RVC v2 翻唱 API 后端")
        gr.Markdown("支持网易云歌曲 ID / B 站 BV 号自动下载、本地曲库秒传、人声分离与 48kHz 防削波混音。")

        with gr.Row():
            with gr.Column():
                model_dropdown = gr.Dropdown(
                    label="选择AI模型",
                    choices=initial_models,
                    value=default_model,
                )
                refresh_btn = gr.Button("刷新模型列表", size="sm")

                # Hidden /show_model endpoint required by astrbot_plugin_rvc_svc
                with gr.Row(visible=False):
                    models_json = gr.JSON()
                    get_models_btn = gr.Button("获取模型列表", visible=False)
                    get_models_btn.click(show_model, outputs=models_json, api_name="show_model")

                inp1 = gr.Textbox(
                    label="请填写网易云 id / 链接，或 B 站 BV 号 / 视频链接",
                    placeholder="例如 1788664970 或 BV1...",
                )
                uvr_model_choice = gr.Radio(
                    label="人声分离模型 (UVR)",
                    choices=[UVR_PRO_LABEL, UVR_FAST_LABEL],
                    value=UVR_PRO_LABEL,
                    info="MSST BS-Roformer：3-pass 录音室级无噪分离（默认推荐）；VR-HP5：快速草稿模式",
                )
                with gr.Row():
                    inp5 = gr.Slider(minimum=-12, maximum=12, value=0, step=1, label="歌曲人声升降调")
                    inp6 = gr.Slider(minimum=-3, maximum=3, value=0, step=0.5, label="调节人声音量，默认为0")
                    inp7 = gr.Slider(minimum=-3, maximum=3, value=0, step=0.5, label="调节伴奏音量，默认为0")
                with gr.Row():
                    inp_reverb = gr.Slider(minimum=0, maximum=10, value=4, step=0.5, label="混响强度")
                    inp_delay = gr.Slider(minimum=0, maximum=10, value=0, step=0.5, label="回声(延迟)效果")

                btn = gr.Button("开始小鸟翻唱", variant="primary")

            with gr.Column():
                out = gr.Audio(label="神户小鸟 AI 翻唱成品", type="filepath", interactive=False)

        refresh_btn.click(
            lambda: gr.Dropdown(choices=show_model(), value=(show_model()[0] if show_model() else None)),
            outputs=model_dropdown,
            api_name=None,
        )
        btn.click(
            convert,
            inputs=[inp1, inp5, inp6, inp7, model_dropdown, inp_reverb, inp_delay, uvr_model_choice],
            outputs=[out],
            api_name=None,
        )

        # Dedicated /convert API endpoint matching astrbot_plugin_rvc_svc keyword arguments exactly
        api_model_name = gr.Textbox(visible=False, value=default_model or "")
        api_output = gr.Audio(visible=False, type="filepath")
        gr.Button("API Convert", visible=False).click(
            convert,
            inputs=[inp1, inp5, inp6, inp7, api_model_name, inp_reverb, inp_delay, uvr_model_choice],
            outputs=[api_output],
            api_name="convert",
        )

    return app


if __name__ == "__main__":
    host = os.environ.get("KOTORI_RVC_HOST", "127.0.0.1")
    port = int(os.environ.get("KOTORI_RVC_PORT", "7860"))
    _log(f"Starting Kotori RVC v2 API on http://{host}:{port}/ ...")
    app = build_app()
    app.queue(max_size=20)
    app.launch(
        server_name=host,
        server_port=port,
        share=False,
        show_error=True,
        allowed_paths=[CACHE_ROOT, OUT_DIR],
    )
