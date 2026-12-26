@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=D:\Anaconda\envs\GPTSoVits;D:\Anaconda\envs\GPTSoVits\Scripts;D:\Anaconda\envs\GPTSoVits\Library\bin;%PATH%"
set "version=v5dev"
set "gpt_path=GPT_weights_v5dev/kotori_v2_v5-e15.ckpt"
set "sovits_path=SoVITS_weights_v5dev/kotori_v2_v5_e4_s152_l32.pth"
set "cnhubert_base_path=GPT_SoVITS/pretrained_models/chinese-hubert-base"
set "bert_path=GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large"
set "is_half=True"
echo [Kotori GPT-SoVITS v5] Starting Fast TTS WebUI (v5dev / Kotori V2, 48kHz vocoder + CUDA Graph + FlashAttention, port 9872)...
"D:\Anaconda\envs\GPTSoVits\python.exe" GPT_SoVITS/inference_webui_fast.py zh_CN
pause
