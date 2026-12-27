import os
import sys
import glob
import shutil
import subprocess
import numpy as np
import soundfile as sf
import torch

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UVR_DIR = os.path.join(ROOT_DIR, "GPT-SoVITS", "tools", "uvr5")
WEIGHT_DIR = os.path.join(UVR_DIR, "uvr5_weights")
sys.path.insert(0, UVR_DIR)

from bsroformer import Roformer_Loader
from vr import AudioPre, AudioPreDeEcho


def main():
    inp_audio = sys.argv[1]
    out_dir = sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    tmp_dir = os.path.join(out_dir, "_uvr_tmp")
    os.makedirs(tmp_dir, exist_ok=True)

    # 1. Decode to 44.1kHz stereo WAV via ffmpeg
    src_wav = os.path.join(tmp_dir, "source_44k.wav")
    print("=== [1/4] Decoding input audio to 44.1kHz stereo WAV ===", flush=True)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", inp_audio, "-vn", "-acodec", "pcm_s16le", "-ac", "2", "-ar", "44100", src_wav],
        check=True,
    )
    info = sf.info(src_wav)
    print(f"Decoded: {info.duration:.2f}s, {info.samplerate}Hz, {info.channels}ch", flush=True)

    # 2. BS-RoFormer Viperx 1297 (vocals vs instrumental)
    print("=== [2/4] BS-RoFormer Viperx 1297 (vocals + instrumental) ===", flush=True)
    bsr_ckpt = os.path.join(WEIGHT_DIR, "model_bs_roformer_ep_317_sdr_12.9755.ckpt")
    bsr_yaml = os.path.join(WEIGHT_DIR, "model_bs_roformer_ep_317_sdr_12.9755.yaml")
    bsr_voc_dir = os.path.join(tmp_dir, "bsr_voc")
    bsr_ins_dir = os.path.join(tmp_dir, "bsr_ins")
    loader = Roformer_Loader(model_path=bsr_ckpt, config_path=bsr_yaml, device="cuda", is_half=True)
    loader._path_audio_(src_wav, bsr_ins_dir, bsr_voc_dir, "wav")
    del loader.model, loader
    torch.cuda.empty_cache()

    wet_vocal_dst = os.path.join(out_dir, "01a_original_vocals_wet.wav")
    ins_dst = os.path.join(out_dir, "02_instrumental.wav")
    shutil.copy2(glob.glob(os.path.join(bsr_voc_dir, "*.wav"))[0], wet_vocal_dst)
    shutil.copy2(glob.glob(os.path.join(bsr_ins_dir, "*.wav"))[0], ins_dst)

    # 3. VR-DeEchoDeReverb (strip reverb/echo)
    print("=== [3/4] VR-DeEchoDeReverb (dry vocals) ===", flush=True)
    deecho_pth = os.path.join(WEIGHT_DIR, "VR-DeEchoDeReverb.pth")
    de_voc_dir = os.path.join(tmp_dir, "de_voc")
    de_echo_dir = os.path.join(tmp_dir, "de_echo")
    deecho = AudioPreDeEcho(agg=10, model_path=deecho_pth, device="cuda", is_half=True)
    deecho._path_audio_(wet_vocal_dst, de_echo_dir, de_voc_dir, "wav")
    del deecho.model, deecho
    torch.cuda.empty_cache()

    all_de = glob.glob(os.path.join(de_voc_dir, "*.wav")) + glob.glob(os.path.join(de_echo_dir, "*.wav"))
    best_dry = max(all_de, key=lambda p: float(np.sqrt(np.mean(sf.read(p, dtype="float32")[0] ** 2))))
    dry_vocal_dst = os.path.join(out_dir, "01b_original_vocals_dry_all.wav")
    shutil.copy2(best_dry, dry_vocal_dst)

    # 4. HP5_only_main_vocal (separate clean single-voice lead vocal from backing harmonies)
    print("=== [4/4] HP5_only_main_vocal (lead vs backing harmonies) ===", flush=True)
    hp5_pth = os.path.join(WEIGHT_DIR, "HP5_only_main_vocal.pth")
    hp5_lead_dir = os.path.join(tmp_dir, "hp5_lead")
    hp5_back_dir = os.path.join(tmp_dir, "hp5_back")
    hp5 = AudioPre(agg=10, model_path=hp5_pth, device="cuda", is_half=True)
    hp5._path_audio_(dry_vocal_dst, hp5_back_dir, hp5_lead_dir, "wav")
    del hp5.model, hp5
    torch.cuda.empty_cache()

    lead_src = glob.glob(os.path.join(hp5_lead_dir, "*.wav"))[0]
    back_src = glob.glob(os.path.join(hp5_back_dir, "*.wav"))[0]
    lead_dst = os.path.join(out_dir, "01_original_lead_dry.wav")
    back_dst = os.path.join(out_dir, "01c_original_backing_harmonies.wav")
    shutil.copy2(lead_src, lead_dst)
    shutil.copy2(back_src, back_dst)

    l_rms = float(np.sqrt(np.mean(sf.read(lead_dst, dtype="float32")[0] ** 2)))
    b_rms = float(np.sqrt(np.mean(sf.read(back_dst, dtype="float32")[0] ** 2)))
    print(f"Lead dry RMS={l_rms:.5f} | Backing harmonies RMS={b_rms:.5f}", flush=True)

    shutil.rmtree(tmp_dir, ignore_errors=True)
    print("=== 3-PASS SEPARATION COMPLETE ===", flush=True)


if __name__ == "__main__":
    main()
