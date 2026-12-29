"""Multi-character asset manager & one-click hot-switch for GPT-SoVITS v5 + RVC v2."""

import glob
import json
import os
import threading
import urllib.parse
import urllib.request
import uuid
from typing import Any
import yaml

from .paths import (
    CHARACTERS_PATH,
    GSV_DIR,
    RVC_MODEL_DIR,
    TTS_INFER_YAML,
    TTS_PORT,
)
from .ws_hub import ws_hub

_DEFAULT_KOTORI_REFS_DIR = os.path.join(GSV_DIR, "kotori_references")

DEFAULT_CHARACTERS: list[dict[str, Any]] = [
    {
        "id": "kotori_v2",
        "name": "神户小鸟 (V2)",
        "subtitle": "Rewrite · CV 斋藤千和 · 48kHz v5dev",
        "accent": "#2F855A",
        "active": True,
        "tts_version": "v5dev",
        "gpt_weights": "GPT_weights_v5dev/kotori_v2_v5-e15.ckpt",
        "sovits_weights": "SoVITS_weights_v5dev/kotori_v2_v5_e4_s152_l32.pth",
        "rvc_model": "Kotori_RVC_v2_48k_250e_9250s.pth",
        "rvc_index": "Kotori_RVC_v2_48k.index",
        "astrbot_persona": "神户小鸟",
        "emotions": {
            "daily": {
                "label": "日常",
                "wav": os.path.join(_DEFAULT_KOTORI_REFS_DIR, "KotoriV2_daily_202101431.wav"),
                "prompt": "これでも情報収集力にかけては、市内随一なんだよ",
                "lang": "all_ja",
            },
            "gentle": {
                "label": "温柔",
                "wav": os.path.join(_DEFAULT_KOTORI_REFS_DIR, "KotoriV2_gentle_206208983.wav"),
                "prompt": "宿り木の記録にも、そのことについては残されていないの",
                "lang": "all_ja",
            },
            "playful": {
                "label": "开心",
                "wav": os.path.join(_DEFAULT_KOTORI_REFS_DIR, "KotoriV2_playful_101600694.wav"),
                "prompt": "そうだね。ついでに初対面に対する態度でもないね",
                "lang": "all_ja",
            },
            "tease": {
                "label": "调皮",
                "wav": os.path.join(_DEFAULT_KOTORI_REFS_DIR, "KotoriV2_tease_201400374.wav"),
                "prompt": "お脳によく効くチョメチョメ成分がね？",
                "lang": "all_ja",
            },
        },
    }
]


class CharacterManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        if not os.path.isfile(CHARACTERS_PATH):
            self._save(DEFAULT_CHARACTERS)

    def _load(self) -> list[dict[str, Any]]:
        if not os.path.isfile(CHARACTERS_PATH):
            return list(DEFAULT_CHARACTERS)
        try:
            data = json.load(open(CHARACTERS_PATH, "r", encoding="utf-8"))
            if isinstance(data, list) and data:
                return data
        except Exception:
            pass
        return list(DEFAULT_CHARACTERS)

    def _save(self, chars: list[dict[str, Any]]) -> None:
        tmp = CHARACTERS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(chars, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CHARACTERS_PATH)

    def list_characters(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._load()

    def get_active(self) -> dict[str, Any]:
        chars = self.list_characters()
        for c in chars:
            if c.get("active"):
                return c
        return chars[0]

    def scan_local_weights(self) -> dict[str, list[str]]:
        def _rel_glob(sub: str, pattern: str) -> list[str]:
            base = os.path.join(GSV_DIR, sub)
            if not os.path.isdir(base):
                return []
            return [
                f"{sub}/{os.path.basename(p)}"
                for p in sorted(glob.glob(os.path.join(base, pattern)))
            ]

        gpt_list = _rel_glob("GPT_weights_v5dev", "*.ckpt") + _rel_glob("GPT_weights_v5turbo", "*.ckpt")
        sovits_list = _rel_glob("SoVITS_weights_v5dev", "*.pth") + _rel_glob("SoVITS_weights_v5turbo", "*.pth")
        for base_sov in (
            "GPT_SoVITS/pretrained_models/gsv-v5-pretrained/s2Gv5dev.pth",
            "GPT_SoVITS/pretrained_models/gsv-v5-pretrained/s2Gv5turbo.pth",
        ):
            if os.path.isfile(os.path.join(GSV_DIR, base_sov)) and base_sov not in sovits_list:
                sovits_list.append(base_sov)
        rvc_pths = [os.path.basename(p) for p in sorted(glob.glob(os.path.join(RVC_MODEL_DIR, "*.pth")))]
        rvc_idxs = [os.path.basename(p) for p in sorted(glob.glob(os.path.join(RVC_MODEL_DIR, "*.index")))]
        return {
            "gpt_weights": gpt_list,
            "sovits_weights": sovits_list,
            "rvc_models": rvc_pths,
            "rvc_indexes": rvc_idxs,
        }

    def save_character(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        name = (payload.get("name") or "").strip()
        if not name:
            raise ValueError("角色名称不能为空")
        with self._lock:
            chars = self._load()
            cid = payload.get("id")
            if cid:
                for c in chars:
                    if c["id"] == cid:
                        for k in ("name", "subtitle", "accent", "tts_version", "gpt_weights",
                                  "sovits_weights", "rvc_model", "rvc_index", "astrbot_persona", "emotions"):
                            if k in payload:
                                c[k] = payload[k]
                        break
            else:
                new_c = {
                    "id": uuid.uuid4().hex[:8],
                    "name": name,
                    "subtitle": payload.get("subtitle") or "自定义角色",
                    "accent": payload.get("accent") or "#2F855A",
                    "active": False,
                    "tts_version": payload.get("tts_version") or "v5dev",
                    "gpt_weights": payload.get("gpt_weights") or "",
                    "sovits_weights": payload.get("sovits_weights") or "",
                    "rvc_model": payload.get("rvc_model") or "",
                    "rvc_index": payload.get("rvc_index") or "",
                    "astrbot_persona": payload.get("astrbot_persona") or name,
                    "emotions": payload.get("emotions") or {},
                }
                chars.append(new_c)
            self._save(chars)
        ws_hub.broadcast_threadsafe("character_changed", chars)
        return chars

    def delete_character(self, char_id: str) -> list[dict[str, Any]]:
        with self._lock:
            chars = self._load()
            if len(chars) <= 1:
                raise ValueError("至少需要保留一个角色档案")
            target = next((c for c in chars if c["id"] == char_id), None)
            if target and target.get("active"):
                raise ValueError("不能删除当前正在激活的角色，请先切换到其他角色")
            chars = [c for c in chars if c["id"] != char_id]
            self._save(chars)
        ws_hub.broadcast_threadsafe("character_changed", chars)
        return chars

    def activate_character(self, char_id: str) -> dict[str, Any]:
        with self._lock:
            chars = self._load()
            target = next((c for c in chars if c["id"] == char_id), None)
            if not target:
                raise KeyError("角色不存在")
            for c in chars:
                c["active"] = (c["id"] == char_id)
            self._save(chars)

        # 1. Persist to tts_infer.yaml custom profile
        gpt_rel = target.get("gpt_weights") or ""
        sov_rel = target.get("sovits_weights") or ""
        if os.path.isfile(TTS_INFER_YAML) and gpt_rel and sov_rel:
            try:
                cfg = yaml.safe_load(open(TTS_INFER_YAML, "r", encoding="utf-8")) or {}
                if "custom" in cfg:
                    cfg["custom"]["t2s_weights_path"] = gpt_rel
                    cfg["custom"]["vits_weights_path"] = sov_rel
                    cfg["custom"]["version"] = target.get("tts_version") or "v5dev"
                    with open(TTS_INFER_YAML, "w", encoding="utf-8") as f:
                        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)
            except Exception:
                pass

        # 2. Live hot-swap weights if 9880 is currently running
        hot_swapped = False
        hot_msg = "配置已保存（下次启动 9880 时加载）"
        if gpt_rel and sov_rel:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{TTS_PORT}/health", timeout=1.5) as r:
                    if r.status == 200:
                        q_gpt = urllib.parse.urlencode({"weights_path": gpt_rel})
                        q_sov = urllib.parse.urlencode({"weights_path": sov_rel})
                        urllib.request.urlopen(f"http://127.0.0.1:{TTS_PORT}/set_gpt_weights?{q_gpt}", timeout=25)
                        urllib.request.urlopen(f"http://127.0.0.1:{TTS_PORT}/set_sovits_weights?{q_sov}", timeout=25)
                        hot_swapped = True
                        hot_msg = f"已热切换 9880 权重及参考音频为「{target['name']}」"
            except Exception as exc:
                hot_msg = f"已切换配置（9880 热加载提示: {exc}）"

        ws_hub.broadcast_threadsafe("character_changed", self.list_characters())
        return {"ok": True, "active": target, "hot_swapped": hot_swapped, "message": hot_msg}


char_mgr = CharacterManager()
