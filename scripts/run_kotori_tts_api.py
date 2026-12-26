import os
import sys
import time
import asyncio

GSV_ROOT = r"d:\Codex\teliboka\GPT-SoVITS"
os.chdir(GSV_ROOT)
sys.path.insert(0, GSV_ROOT)
sys.path.insert(0, os.path.join(GSV_ROOT, "GPT_SoVITS"))

# Ensure api_v2 loads our Kotori V2 v5dev config and binds 127.0.0.1:9880
if "-c" not in sys.argv and "--tts_config" not in sys.argv:
    sys.argv.extend(["-c", os.path.join(GSV_ROOT, "GPT_SoVITS", "configs", "tts_infer.yaml")])
if "-a" not in sys.argv and "--bind_addr" not in sys.argv:
    sys.argv.extend(["-a", "127.0.0.1"])
if "-p" not in sys.argv and "--port" not in sys.argv:
    sys.argv.extend(["-p", "9880"])

import uvicorn
from fastapi.responses import JSONResponse
import api_v2

REF_DIR = os.path.join(GSV_ROOT, "kotori_references")
EMOTION_REFS = {
    "daily": (
        os.path.join(REF_DIR, "KotoriV2_daily_202101431.wav"),
        "これでも情報収集力にかけては、市内随一なんだよ",
    ),
    "gentle": (
        os.path.join(REF_DIR, "KotoriV2_gentle_206208983.wav"),
        "宿り木の記録にも、そのことについては残されていないの",
    ),
    "playful": (
        os.path.join(REF_DIR, "KotoriV2_playful_101600694.wav"),
        "そうだね。ついでに初対面に対する態度でもないね",
    ),
    "tease": (
        os.path.join(REF_DIR, "KotoriV2_tease_201400374.wav"),
        "お脳によく効くチョメチョメ成分がね？",
    ),
}
FILENAME_TO_PROMPT = {os.path.basename(p).lower(): txt for p, txt in EMOTION_REFS.values()}

# Aliases for common Chinese emotion names used by AstrBot plugins (e.g. Zhalstar / dafeiyu)
EMOTION_ALIASES = {
    "平静": "daily",
    "日常": "daily",
    "默认": "daily",
    "default": "daily",
    "温柔": "gentle",
    "轻柔": "gentle",
    "害羞": "gentle",
    "难过": "gentle",
    "开心": "playful",
    "高兴": "playful",
    "元气": "playful",
    "兴奋": "playful",
    "生气": "playful",
    "调皮": "tease",
    "调侃": "tease",
    "傲娇": "tease",
}

_orig_tts_handle = api_v2.tts_handle


async def kotori_tts_handle(req: dict, raw_streaming_mode=None):
    # 1. Resolve reference audio & prompt_text (v5 REQUIRES exact matching prompt_text!)
    # Handle bare aliases ('daily'), Chinese names ('温柔'), AND AstrBot-normalized paths ('/AstrBot/daily', '/AstrBot/gentle', etc.)
    ref_raw = (req.get("ref_audio_path") or "").strip().replace("\\", "/")
    ref_base = os.path.basename(ref_raw).strip()
    ref_stem = os.path.splitext(ref_base)[0].strip()
    alias_key = None
    for cand in (ref_raw, ref_raw.lower(), ref_base, ref_base.lower(), ref_stem, ref_stem.lower()):
        mapped = EMOTION_ALIASES.get(cand, cand)
        if mapped in EMOTION_REFS:
            alias_key = mapped
            break

    if alias_key in EMOTION_REFS:
        ref_path, exact_prompt = EMOTION_REFS[alias_key]
        req["ref_audio_path"] = ref_path
        # Always enforce the authentic Japanese prompt matching this Kotori V2 reference audio
        # (prevents AstrBot emotion presets' leftover Chinese prompt_text from corrupting v5 inference!)
        req["prompt_text"] = exact_prompt
        req["prompt_lang"] = "all_ja"
    elif not ref_raw or not os.path.exists(ref_raw):
        # Fallback cleanly to Kotori V2 daily studio reference if caller passes invalid/placeholder path
        ref_path, exact_prompt = EMOTION_REFS["daily"]
        req["ref_audio_path"] = ref_path
        req["prompt_text"] = exact_prompt
        req["prompt_lang"] = "all_ja"
    else:
        bn = os.path.basename(ref_raw).lower()
        if bn in FILENAME_TO_PROMPT:
            req["prompt_text"] = FILENAME_TO_PROMPT[bn]
            req["prompt_lang"] = "all_ja"

    # Normalize language aliases
    text_lang = (req.get("text_lang") or "zh").strip().lower()
    if text_lang in ("cn", "chinese"):
        text_lang = "zh"
    elif text_lang in ("jp", "japanese"):
        text_lang = "ja"
    req["text_lang"] = text_lang

    prompt_lang = (req.get("prompt_lang") or "all_ja").strip().lower()
    if prompt_lang in ("jp", "japanese", "ja"):
        prompt_lang = "all_ja"
    req["prompt_lang"] = prompt_lang

    # 2. Prevent Japanese dictionary misreading of Rewrite proper nouns
    text = req.get("text") or ""
    if "ja" in text_lang or text_lang == "auto":
        for src_w, kana_w in (
            ("神戸小鳥", "かんべことり"),
            ("神户小鸟", "かんべことり"),
            ("神戸", "かんべ"),
            ("小鳥", "ことり"),
            ("天王寺瑚太朗", "てんのうじこたろう"),
            ("瑚太朗", "こたろう"),
            ("天王寺", "てんのうじ"),
            ("風祭", "かざまつり"),
            ("宿木", "やどりぎ"),
            ("篝", "かがり"),
            ("千里朱音", "せんりあかね"),
            ("鳳ちはや", "おおとりちはや"),
            ("中津静流", "なかつしずる"),
            ("此花ルチア", "このはなるちあ"),
            ("吉野晴彦", "よしのはるひこ"),
            ("特莉波卡", "トリボカ"),
        ):
            text = text.replace(src_w, kana_w)
    req["text"] = text

    # 3. Apply Kotori V2 v5dev optimal defaults when caller omits v5 parameters
    # Avoid cut5 splitting short QQ replies on commas (2x faster + no 2-char fragment glitches)
    if req.get("text_split_method") in (None, "", "cut5"):
        req["text_split_method"] = "cut2"
    if req.get("sample_steps") is None:
        req["sample_steps"] = 32
    if req.get("cfg_rate") is None:
        req["cfg_rate"] = 0.85 if "ja" in text_lang else 0.78
    # Keep Kotori V2 speed_factor locked at 1.0 to avoid metallic interpolation artifacts (e.g. from emotion presets)
    req["speed_factor"] = 1.0
    # Enable cache-dit DBCache auto speedup on 32-step v5dev unless caller explicitly set a mode
    if req.get("cache_dit") in (None, "", "off"):
        req["cache_dit"] = "auto"
    # Keep Kotori V2 clean sampling if caller left generic API defaults (top_k=15, top_p=1, temp=1)
    if req.get("top_k") == 15 and req.get("top_p") == 1 and req.get("temperature") == 1:
        req["top_k"] = 10
        req["top_p"] = 0.82
        req["temperature"] = 0.72
    req["use_cuda_graph"] = True
    req["use_flash_attention"] = True
    if not req.get("repetition_penalty"):
        req["repetition_penalty"] = 1.35

    return await _orig_tts_handle(req, raw_streaming_mode=raw_streaming_mode)


api_v2.tts_handle = kotori_tts_handle


@api_v2.APP.get("/health")
async def health():
    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "model": "Kotori_V2_v5dev",
            "version": getattr(api_v2.tts_pipeline.configs, "version", "v5dev"),
            "emotions": list(EMOTION_REFS.keys()),
        },
    )


def warmup_cuda_graph():
    print("[Kotori API] Pre-warming CUDA Graph + FlashAttention (first-run compile)...", flush=True)
    t0 = time.perf_counter()
    ref_wav, ref_txt = EMOTION_REFS["daily"]
    warm_req = {
        "text": "你好，小鸟语音服务已启动。",
        "text_lang": "zh",
        "ref_audio_path": ref_wav,
        "prompt_text": ref_txt,
        "prompt_lang": "all_ja",
        "top_k": 10,
        "top_p": 0.82,
        "temperature": 0.72,
        "text_split_method": "cut5",
        "batch_size": 1,
        "speed_factor": 1.0,
        "seed": 42,
        "sample_steps": 32,
        "cfg_rate": 0.78,
        "cache_dit": "auto",
        "use_cuda_graph": True,
        "use_flash_attention": True,
        "parallel_infer": True,
        "repetition_penalty": 1.35,
    }
    try:
        sr, audio = next(api_v2.tts_pipeline.run(warm_req))
        dt = time.perf_counter() - t0
        print(f"[Kotori API] Warmup OK in {dt:.1f}s (sr={sr}Hz, len={len(audio)/sr:.2f}s)! Ready for fast QQ replies!", flush=True)
    except Exception as e:
        print(f"[Kotori API] Warmup warning (will warm on first request): {e}", flush=True)


if __name__ == "__main__":
    if os.environ.get("KOTORI_SKIP_WARMUP", "0") != "1":
        warmup_cuda_graph()
    print(f"[Kotori API] Serving Kotori V2 (v5dev + cache_dit=auto + CUDA Graph) at http://{api_v2.host}:{api_v2.port}", flush=True)
    uvicorn.run(app=api_v2.APP, host=api_v2.host, port=api_v2.port, workers=1)
