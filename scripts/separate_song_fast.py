"""Fast 2-pass vocal separation (VR-HP5_only_main_vocal + VR-DeEchoDeReverb).
Low VRAM (~0.6 GB) and fast (~12-20s), safe to run concurrently with Kotori TTS on 8 GB RTX 4060.
"""

import glob
import os
import shutil
import subprocess
import sys
import numpy as np
import soundfile as sf
import torch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UVR_DIR = os.path.join(ROOT_DIR, "GPT-SoVITS", "tools", "uvr5")
WEIGHT_DIR = os.path.join(UVR_DIR, "uvr5_weights")
sys.path.insert(0, UVR_DIR)

from vr import AudioPre, AudioPreDeEcho


def main():
    inp_audio = sys.argv[1]
    out_dir = sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    tmp_dir = os.path.join(out_dir, "_uvr_fast_tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    is_half = device == "cuda"

    # 1. Decode to 44.1kHz stereo WAV
    src_wav = os.path.join(tmp_dir, "source_44k.wav")
    print("=== [1/3] Decoding input audio to 44.1kHz stereo WAV ===", flush=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            inp_audio,
            "-vn",
            "-acodec",
            "pcm_s16le",
            "-ac",
            "2",
            "-ar",
            "44100",
            src_wav,
        ],
        check=True,
    )
    info = sf.info(src_wav)
    print(f"Decoded: {info.duration:.2f}s, {info.samplerate}Hz, {info.channels}ch", flush=True)

    # 2. HP5_only_main_vocal (separates lead vocal cleanly while keeping backing harmonies inside instrumental)
    print("=== [2/3] VR-HP5_only_main_vocal (lead vocal + instrumental) ===", flush=True)
    hp5_pth = os.path.join(WEIGHT_DIR, "HP5_only_main_vocal.pth")
    hp5_voc_dir = os.path.join(tmp_dir, "hp5_voc")
    hp5_ins_dir = os.path.join(tmp_dir, "hp5_ins")
    hp5 = AudioPre(agg=10, model_path=hp5_pth, device=device, is_half=is_half)
    hp5._path_audio_(src_wav, hp5_ins_dir, hp5_voc_dir, "wav")
    del hp5.model, hp5
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    wet_vocal_dst = os.path.join(out_dir, "01a_original_vocals_wet.wav")
    ins_dst = os.path.join(out_dir, "02_instrumental.wav")
    shutil.copy2(glob.glob(os.path.join(hp5_voc_dir, "*.wav"))[0], wet_vocal_dst)
    shutil.copy2(glob.glob(os.path.join(hp5_ins_dir, "*.wav"))[0], ins_dst)

    # 3. VR-DeEchoDeReverb (strip reverb/echo from lead vocal for crisp RVC conversion)
    print("=== [3/3] VR-DeEchoDeReverb (dry lead vocal) ===", flush=True)
    deecho_pth = os.path.join(WEIGHT_DIR, "VR-DeEchoDeReverb.pth")
    de_voc_dir = os.path.join(tmp_dir, "de_voc")
    de_echo_dir = os.path.join(tmp_dir, "de_echo")
    deecho = AudioPreDeEcho(agg=10, model_path=deecho_pth, device=device, is_half=is_half)
    deecho._path_audio_(wet_vocal_dst, de_echo_dir, de_voc_dir, "wav")
    del deecho.model, deecho
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    all_de = glob.glob(os.path.join(de_voc_dir, "*.wav")) + glob.glob(os.path.join(de_echo_dir, "*.wav"))
    best_dry = max(all_de, key=lambda p: float(np.sqrt(np.mean(sf.read(p, dtype="float32")[0] ** 2))))
    lead_dst = os.path.join(out_dir, "01_original_lead_dry.wav")
    shutil.copy2(best_dry, lead_dst)

    shutil.rmtree(tmp_dir, ignore_errors=True)
    print("=== FAST VR-HP5 SEPARATION COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
