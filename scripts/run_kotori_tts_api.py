import os
import sys
import time
import json
import uuid
import asyncio
import threading
import urllib.request
import io
import soundfile as sf

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPTS_DIR)
GSV_ROOT = os.path.join(ROOT_DIR, "GPT-SoVITS")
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

STUDIO_DATA_DIR = os.path.join(ROOT_DIR, "studio_data")
STUDIO_KANA_JSON = os.path.join(STUDIO_DATA_DIR, "kana_dict.json")
STUDIO_CHARS_JSON = os.path.join(STUDIO_DATA_DIR, "characters.json")
STUDIO_TTS_HIST_DIR = os.path.join(STUDIO_DATA_DIR, "tts_history")
STUDIO_WEBHOOK_TTS = "http://127.0.0.1:8860/api/internal/tts-event"

_kana_cache: dict = {"mtime": 0.0, "pairs": []}
_char_cache: dict = {"mtime": 0.0, "name": "神户小鸟", "emotions": {}}


def _get_live_kana_pairs() -> list[tuple[str, str]]:
    if os.path.isfile(STUDIO_KANA_JSON):
        try:
            mt = os.path.getmtime(STUDIO_KANA_JSON)
            if mt != _kana_cache["mtime"]:
                raw = json.load(open(STUDIO_KANA_JSON, "r", encoding="utf-8"))
                pairs = sorted(
                    [(e["source"], e["kana"]) for e in raw if e.get("source") and e.get("kana")],
                    key=lambda x: len(x[0]),
                    reverse=True,
                )
                _kana_cache["mtime"] = mt
                _kana_cache["pairs"] = pairs
            return _kana_cache["pairs"]
        except Exception:
            pass
    return []


def _get_live_character() -> tuple[str, dict[str, tuple[str, str, str]]]:
    if os.path.isfile(STUDIO_CHARS_JSON):
        try:
            mt = os.path.getmtime(STUDIO_CHARS_JSON)
            if mt != _char_cache["mtime"]:
                chars = json.load(open(STUDIO_CHARS_JSON, "r", encoding="utf-8"))
                active = next((c for c in chars if c.get("active")), chars[0] if chars else None)
                if active:
                    emos = {}
                    for k, v in (active.get("emotions") or {}).items():
                        if v.get("wav") and os.path.isfile(v["wav"]):
                            emos[k] = (v["wav"], v.get("prompt") or "", v.get("lang") or "all_ja")
                    _char_cache["mtime"] = mt
                    _char_cache["name"] = active.get("name") or "神户小鸟"
                    _char_cache["emotions"] = emos
                    _char_cache["cache_dit"] = active.get("cache_dit")
                    _char_cache["cfg_rate"] = active.get("cfg_rate")
                    _char_cache["sovits_weights"] = active.get("sovits_weights") or ""
            if _char_cache["emotions"]:
                return _char_cache["name"], _char_cache["emotions"]
        except Exception:
            pass
    return "神户小鸟", {k: (v[0], v[1], "all_ja") for k, v in EMOTION_REFS.items()}


def _report_tts_to_studio(body_bytes: bytes, character: str, emotion: str, text_lang: str, text: str, latency: float) -> None:
    try:
        os.makedirs(STUDIO_TTS_HIST_DIR, exist_ok=True)
        rec_id = f"tts_{uuid.uuid4().hex[:10]}"
        out_path = os.path.join(STUDIO_TTS_HIST_DIR, f"{rec_id}.wav")
        with open(out_path, "wb") as f:
            f.write(body_bytes)
        dur, sr = 0.0, 48000
        try:
            info = sf.info(io.BytesIO(body_bytes))
            dur, sr = info.duration, info.samplerate
        except Exception:
            pass
        payload = json.dumps({
            "id": rec_id,
            "character": character,
            "emotion": emotion,
            "text_lang": text_lang,
            "text": text,
            "file_path": out_path,
            "duration_sec": round(dur, 2),
            "latency_sec": round(latency, 2),
            "sample_rate": sr,
        }, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            STUDIO_WEBHOOK_TTS,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=0.5).close()
    except Exception:
        pass


async def kotori_tts_handle(req: dict, raw_streaming_mode=None):
    t_start = time.perf_counter()
    active_char_name, live_emos = _get_live_character()
    # 1. Resolve reference audio & prompt_text (v5 REQUIRES exact matching prompt_text!)
    # Handle bare aliases ('daily'), Chinese names ('温柔'), AND AstrBot-normalized paths ('/AstrBot/daily', '/AstrBot/gentle', etc.)
    ref_raw = (req.get("ref_audio_path") or "").strip().replace("\\", "/")
    ref_base = os.path.basename(ref_raw).strip()
    ref_stem = os.path.splitext(ref_base)[0].strip()
    alias_key = None
    for cand in (ref_raw, ref_raw.lower(), ref_base, ref_base.lower(), ref_stem, ref_stem.lower()):
        mapped = EMOTION_ALIASES.get(cand, cand)
        if mapped in live_emos:
            alias_key = mapped
            break

    if alias_key in live_emos:
        ref_path, exact_prompt, exact_lang = live_emos[alias_key]
        req["ref_audio_path"] = ref_path
        req["prompt_text"] = exact_prompt
        req["prompt_lang"] = exact_lang
    elif not ref_raw or not os.path.exists(ref_raw):
        fallback_key = "daily" if "daily" in live_emos else next(iter(live_emos.keys()))
        alias_key = fallback_key
        ref_path, exact_prompt, exact_lang = live_emos[fallback_key]
        req["ref_audio_path"] = ref_path
        req["prompt_text"] = exact_prompt
        req["prompt_lang"] = exact_lang
    else:
        bn = os.path.basename(ref_raw).lower()
        if bn in FILENAME_TO_PROMPT:
            req["prompt_text"] = FILENAME_TO_PROMPT[bn]
            req["prompt_lang"] = "all_ja"
        alias_key = ref_stem or "custom"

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

    # 2. Prevent Japanese dictionary misreading of Rewrite proper nouns (hot-reloaded from Studio kana_dict.json)
    text = req.get("text") or ""
    if "ja" in text_lang or text_lang == "auto":
        live_pairs = _get_live_kana_pairs()
        pairs_to_use = live_pairs if live_pairs else (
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
        )
        for src_w, kana_w in pairs_to_use:
            text = text.replace(src_w, kana_w)
    req["text"] = text

    # 3. Apply per-character & v5dev optimal defaults when caller omits v5 parameters
    # Avoid cut5 splitting short QQ replies on commas (2x faster + no 2-char fragment glitches)
    char_cache_dit = _char_cache.get("cache_dit")
    char_cfg_rate = _char_cache.get("cfg_rate")
    using_base_sovits = "pretrained_models" in str(_char_cache.get("sovits_weights") or "")
    if req.get("text_split_method") in (None, "", "cut5"):
        req["text_split_method"] = "cut2"
    if req.get("sample_steps") is None:
        req["sample_steps"] = 32
    if req.get("cfg_rate") is None:
        if char_cfg_rate is not None:
            req["cfg_rate"] = float(char_cfg_rate)
        else:
            req["cfg_rate"] = 0.85 if "ja" in text_lang else 0.78
    # Keep speed_factor locked at 1.0 to avoid metallic interpolation artifacts (e.g. from emotion presets)
    req["speed_factor"] = 1.0
    # Use full 32-step CFM (cache_dit="off") when character configures it or uses zero-shot base SoVITS
    if req.get("cache_dit") in (None, ""):
        if char_cache_dit:
            req["cache_dit"] = str(char_cache_dit)
        elif using_base_sovits:
            req["cache_dit"] = "off"
        else:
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

    resp = await _orig_tts_handle(req, raw_streaming_mode=raw_streaming_mode)
    # Non-blocking Studio live audio monitor webhook (silently ignored when Studio is closed)
    try:
        body = getattr(resp, "body", None)
        if body and isinstance(body, (bytes, bytearray)) and getattr(resp, "status_code", 200) == 200 and len(body) > 1000:
            latency = time.perf_counter() - t_start
            threading.Thread(
                target=_report_tts_to_studio,
                args=(bytes(body), active_char_name, alias_key or "daily", text_lang, text, latency),
                daemon=True,
            ).start()
    except Exception:
        pass
    return resp


api_v2.tts_handle = kotori_tts_handle


@api_v2.APP.get("/health")
async def health():
    active_name, live_emos = _get_live_character()
    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "model": active_name,
            "version": getattr(api_v2.tts_pipeline.configs, "version", "v5dev"),
            "emotions": list(live_emos.keys()),
        },
    )


def warmup_cuda_graph():
    active_name, live_emos = _get_live_character()
    print(f"[Voice API] Pre-warming CUDA Graph + FlashAttention ({active_name})...", flush=True)
    t0 = time.perf_counter()
    first_key = "daily" if "daily" in live_emos else next(iter(live_emos.keys()))
    ref_wav, ref_txt, ref_lang = live_emos[first_key]
    warm_req = {
        "text": "你好，语音服务已启动。",
        "text_lang": "zh",
        "ref_audio_path": ref_wav,
        "prompt_text": ref_txt,
        "prompt_lang": ref_lang,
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
