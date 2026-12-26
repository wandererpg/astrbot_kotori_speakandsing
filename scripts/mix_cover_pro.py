import os
import sys
import subprocess
import numpy as np
import soundfile as sf
import soxr
from scipy.signal import butter, sosfiltfilt, fftconvolve

SR = 48000


def rms_active(x: np.ndarray, thresh_db: float = -35.0) -> float:
    mono = np.mean(x, axis=1) if x.ndim > 1 else x
    peak = float(np.max(np.abs(mono))) + 1e-9
    thr = peak * (10.0 ** (thresh_db / 20.0))
    mask = np.abs(mono) > thr
    if np.sum(mask) < 1000:
        return float(np.sqrt(np.mean(mono ** 2))) + 1e-9
    return float(np.sqrt(np.mean(mono[mask] ** 2))) + 1e-9


def make_stereo_plate_ir(sr: int = 48000, rt60: float = 1.25, predelay_ms: float = 20.0) -> np.ndarray:
    rng = np.random.default_rng(42)
    n = int(sr * rt60 * 1.3)
    t = np.arange(n, dtype=np.float32) / sr
    decay = np.exp(-6.907755 * t / rt60)
    attack = np.minimum(1.0, t / 0.012)
    env = decay * attack
    sos_bp = butter(2, [220.0, 6800.0], btype="bandpass", fs=sr, output="sos")
    ir_l = sosfiltfilt(sos_bp, rng.standard_normal(n).astype(np.float32)) * env
    ir_r = sosfiltfilt(sos_bp, rng.standard_normal(n).astype(np.float32)) * env
    pd = int(sr * predelay_ms / 1000.0)
    ir = np.zeros((n + pd, 2), dtype=np.float32)
    ir[pd:, 0] = ir_l
    ir[pd:, 1] = ir_r
    energy = float(np.sqrt(np.mean(np.sum(ir ** 2, axis=0)))) + 1e-9
    ir /= energy
    return ir


def soft_compress(x: np.ndarray, sr: int, threshold_db: float = -18.0, ratio: float = 2.2) -> np.ndarray:
    env_win = int(sr * 0.015)
    kernel = np.ones(env_win, dtype=np.float32) / env_win
    env = np.sqrt(fftconvolve(x ** 2, kernel, mode="same").clip(1e-12))
    env_db = 20.0 * np.log10(env + 1e-9)
    over = np.maximum(0.0, env_db - threshold_db)
    gain_db = -over * (1.0 - 1.0 / ratio)
    return x * (10.0 ** (gain_db / 20.0))


def soft_limit(stereo: np.ndarray, ceiling: float = 0.912) -> np.ndarray:
    knee = ceiling * 0.85
    mag = np.max(np.abs(stereo), axis=1, keepdims=True)
    over = np.maximum(0.0, mag - knee)
    target = knee + (ceiling - knee) * np.tanh(over / (ceiling - knee + 1e-9))
    scale = np.where(mag > knee, target / (mag + 1e-9), 1.0)
    return np.clip(stereo * scale, -ceiling, ceiling)


def load_48k(path: str, mono: bool = False) -> np.ndarray:
    x, sr = sf.read(path, dtype="float32")
    if mono and x.ndim > 1:
        x = np.mean(x, axis=1)
    if not mono and x.ndim == 1:
        x = np.stack([x, x], axis=1)
    if sr != SR:
        x = soxr.resample(x, sr, SR, quality="VHQ").astype(np.float32)
    return x


def main():
    cover_dir = sys.argv[1]
    title = sys.argv[2]
    tag = sys.argv[3]
    kotori_wav = sys.argv[4]
    backing_ratio = float(sys.argv[5]) if len(sys.argv) > 5 else 0.30

    ins = load_48k(os.path.join(cover_dir, "02_instrumental.wav"), mono=False)
    ref_voc = load_48k(os.path.join(cover_dir, "01a_original_vocals_wet.wav"), mono=False)
    kot = load_48k(kotori_wav, mono=True)
    back_path = os.path.join(cover_dir, "01c_original_backing_harmonies.wav")
    back = load_48k(back_path, mono=False) if os.path.exists(back_path) else np.zeros_like(ins)

    n = ins.shape[0]
    kot = kot[:n] if len(kot) >= n else np.pad(kot, (0, n - len(kot)))
    back = back[:n] if back.shape[0] >= n else np.pad(back, ((0, n - back.shape[0]), (0, 0)))

    sos_hp = butter(4, 85.0, btype="highpass", fs=SR, output="sos")
    kot_hp = sosfiltfilt(sos_hp, kot).astype(np.float32)
    kot_comp = soft_compress(kot_hp, SR, threshold_db=-18.0, ratio=2.2).astype(np.float32)

    ref_rms = rms_active(ref_voc)
    kot_rms = rms_active(kot_comp)
    gain = (ref_rms / kot_rms) * (10.0 ** (0.6 / 20.0))
    kot_matched = kot_comp * gain

    ir = make_stereo_plate_ir(sr=SR, rt60=1.25, predelay_ms=20.0)
    rev_l = fftconvolve(kot_matched, ir[:, 0], mode="full")[:n]
    rev_r = fftconvolve(kot_matched, ir[:, 1], mode="full")[:n]
    kot_stereo = np.stack([kot_matched + 0.15 * rev_l, kot_matched + 0.15 * rev_r], axis=1).astype(np.float32)

    mixed = soft_limit(ins + kot_stereo + back * backing_ratio, ceiling=0.912)

    wav_out = os.path.join(cover_dir, f"{title}_Kotori_Cover_{tag}.wav")
    mp3_out = os.path.join(cover_dir, f"{title}_Kotori_Cover_{tag}.mp3")
    sf.write(wav_out, mixed, SR, subtype="PCM_16")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", wav_out, "-codec:a", "libmp3lame", "-b:a", "320k", mp3_out],
        check=True,
    )
    peak = float(np.max(np.abs(mixed)))
    rms_out = float(np.sqrt(np.mean(mixed ** 2)))
    print(f"DONE [{tag}]: wav={wav_out} | mp3={mp3_out} | dur={n/SR:.2f}s | rms={rms_out:.4f} | peak={peak:.4f} | gain={gain:.3f}x", flush=True)


if __name__ == "__main__":
    main()
