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
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import numpy as np
import soundfile as sf
import soxr
from scipy.signal import butter, sosfiltfilt, fftconvolve
import gradio as gr

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from rvc_audio_source import fetch_song_audio, normalize_song_id

ROOT_DIR = r"d:\Codex\teliboka"
MODEL_DIR = os.path.join(ROOT_DIR, "Kotori_RVC_v2_Model")
APPLIO_DIR = os.path.join(ROOT_DIR, "Applio-RVC")
GSV_PYTHON = r"D:\Anaconda\envs\GPTSoVits\python.exe"
APPLIO_PYTHON = r"D:\Anaconda\envs\ApplioRVC\python.exe"

CACHE_ROOT = os.path.join(ROOT_DIR, "rvc_api_cache")
DL_DIR = os.path.join(CACHE_ROOT, "downloads")
STEM_DIR = os.path.join(CACHE_ROOT, "stems")
OUT_DIR = os.path.join(CACHE_ROOT, "outputs")
for _d in (DL_DIR, STEM_DIR, OUT_DIR):
    os.makedirs(_d, exist_ok=True)

UVR_FAST_LABEL = "VR-HP5 (默认)"
UVR_PRO_LABEL = "MSST BS-Roformer"
SR = 48000

KOTORI_PTH = os.path.join(MODEL_DIR, "Kotori_RVC_v2_48k_250e_9250s.pth")
KOTORI_INDEX = os.path.join(MODEL_DIR, "Kotori_RVC_v2_48k.index")

# Built-in Kotori presets (high timbre fidelity vs natural emotional ballad)
BUILTIN_PRESETS = {
    "Kotori_V2_Pro.pth": {
        "pth": KOTORI_PTH,
        "index": KOTORI_INDEX,
        "index_rate": 0.70,
        "protect": 0.38,
        "volume_envelope": 0.25,
        "f0_method": "rmvpe",
    },
    "Kotori_V2_Soft.pth": {
        "pth": KOTORI_PTH,
        "index": KOTORI_INDEX,
        "index_rate": 0.55,
        "protect": 0.42,
        "volume_envelope": 0.25,
        "f0_method": "rmvpe",
    },
}

_GPU_LOCK = threading.Lock()


def _log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    text = f"[{ts}] [Kotori-RVC-API] {msg}"
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("gbk", "replace").decode("gbk", "replace"), flush=True)


def discover_models() -> dict[str, dict]:
    models = {}
    if os.path.isfile(KOTORI_PTH):
        for name, cfg in BUILTIN_PRESETS.items():
            models[name] = dict(cfg)
    if os.path.isdir(MODEL_DIR):
        for pth in sorted(glob.glob(os.path.join(MODEL_DIR, "*.pth"))):
            bn = os.path.basename(pth)
            if os.path.abspath(pth) == os.path.abspath(KOTORI_PTH):
                continue
            stem = os.path.splitext(bn)[0]
            idx_cands = glob.glob(os.path.join(MODEL_DIR, f"{stem}*.index"))
            models[bn] = {
                "pth": pth,
                "index": idx_cands[0] if idx_cands else "",
                "index_rate": 0.72,
                "protect": 0.33,
                "volume_envelope": 0.25,
                "f0_method": "rmvpe",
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


def _run_rvc_infer(lead_wav: str, out_wav: str, model_cfg: dict, key_shift: int) -> None:
    cmd = [
        APPLIO_PYTHON,
        os.path.join(APPLIO_DIR, "core.py"),
        "infer",
        "--input-path", lead_wav,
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
    if model_cfg.get("index") and os.path.isfile(model_cfg["index"]):
        cmd.extend(["--index-path", model_cfg["index"]])
    _run_subprocess(cmd, cwd=APPLIO_DIR, step_name="Applio-RVC-Infer")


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


def _mix_to_mp3(
    stem_dir: str,
    kotori_wav: str,
    mp3_out: str,
    vocal_vol_db: float = 0.0,
    inst_vol_db: float = 0.0,
    reverb_intensity: float = 4.0,
    delay_intensity: float = 0.0,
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

    # Bandpass Kotori vocal (85 Hz - 14.5 kHz): removes sub-rumble and ultrasonic RVC fizz
    sos_bp = butter(4, [85.0, 14500.0], btype="bandpass", fs=SR, output="sos")
    kot_hp = sosfiltfilt(sos_bp, kot).astype(np.float32)
    kot_comp = _soft_compress(kot_hp, SR, threshold_db=-18.0, ratio=2.0).astype(np.float32)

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

    if os.path.isfile(mp3_out) and os.path.getsize(mp3_out) > 64 * 1024:
        _log(f"/convert CACHE HIT in {time.perf_counter()-t_total:.2f}s -> {mp3_out}")
        return mp3_out

    _log(
        f"/convert start: song={song_id} model={chosen_name} key={key_shift_int} "
        f"uvr={uvr_choice} v={vocal_vol} i={inst_vol} rev={reverb_intensity} dly={delay_intensity}"
    )

    with _GPU_LOCK:
        raw_audio = _ensure_audio_downloaded(song_id, cache_key)
        stem_dir = _ensure_stems(raw_audio, cache_key, uvr_choice)
        lead_wav = os.path.join(stem_dir, "01_original_lead_dry.wav")

        rvc_vocal_wav = os.path.join(stem_dir, f"kotori_{model_tag}_k{key_shift_int}.wav")
        if not (os.path.isfile(rvc_vocal_wav) and os.path.getsize(rvc_vocal_wav) > 1024):
            _run_rvc_infer(lead_wav, rvc_vocal_wav, model_cfg, key_shift_int)
        else:
            _log(f"Using cached RVC vocal: {rvc_vocal_wav}")

        _mix_to_mp3(
            stem_dir=stem_dir,
            kotori_wav=rvc_vocal_wav,
            mp3_out=mp3_out,
            vocal_vol_db=float(vocal_vol or 0.0),
            inst_vol_db=float(inst_vol or 0.0),
            reverb_intensity=float(reverb_intensity if reverb_intensity is not None else 4.0),
            delay_intensity=float(delay_intensity or 0.0),
        )
        _prune_old_outputs()

    _log(f"/convert COMPLETE in {time.perf_counter()-t_total:.1f}s -> {mp3_out}")
    return mp3_out


def build_app() -> gr.Blocks:
    initial_models = show_model()
    default_model = initial_models[0] if initial_models else None

    with gr.Blocks(title="神户小鸟 RVC v2 点歌翻唱后端 (7860)") as app:
        gr.Markdown("# 神户小鸟 (Kotori) RVC v2 翻唱 API 后端")
        gr.Markdown("支持网易云歌曲 ID / B 站 BV 号自动下载、人声分离、神户小鸟 48kHz RVC v2 翻唱与混音。")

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
