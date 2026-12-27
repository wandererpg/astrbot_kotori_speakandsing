"""Live-reloading TTS Kana pronunciation dictionary with cloud AstrBot sync."""

import json
import os
import threading
import uuid
from typing import Any

from .paths import KANA_DICT_PATH
from .server_config import server_cfg
from .telemetry import run_cloud_ssh, telemetry_svc
from .ws_hub import ws_hub

DEFAULT_KANA_ENTRIES: list[dict[str, str]] = [
    {"id": "k01", "source": "神戸小鳥", "kana": "かんべことり", "note": "日文全名（避免误读こうべ）"},
    {"id": "k02", "source": "神户小鸟", "kana": "かんべことり", "note": "中文全名"},
    {"id": "k03", "source": "神戸", "kana": "かんべ", "note": "姓氏读音"},
    {"id": "k04", "source": "神户", "kana": "かんべ", "note": "姓氏中文"},
    {"id": "k05", "source": "小鳥", "kana": "ことり", "note": "日文名"},
    {"id": "k06", "source": "小鸟", "kana": "ことり", "note": "中文名"},
    {"id": "k07", "source": "天王寺瑚太朗", "kana": "てんのうじこたろう", "note": "男主全名"},
    {"id": "k08", "source": "瑚太朗", "kana": "こたろう", "note": "避免 Open JTalk 错读"},
    {"id": "k09", "source": "天王寺", "kana": "てんのうじ", "note": "姓氏"},
    {"id": "k10", "source": "風祭", "kana": "かざまつり", "note": "风祭市"},
    {"id": "k11", "source": "风祭", "kana": "かざまつり", "note": "风祭市中文"},
    {"id": "k12", "source": "宿木", "kana": "やどりぎ", "note": "宿木"},
    {"id": "k13", "source": "篝", "kana": "かがり", "note": "键/篝"},
    {"id": "k14", "source": "千里朱音", "kana": "せんりあかね", "note": "超自研部长"},
    {"id": "k15", "source": "朱音", "kana": "あかね", "note": "简称"},
    {"id": "k16", "source": "鳳ちはや", "kana": "おおとりちはや", "note": "凤千早"},
    {"id": "k17", "source": "凤千早", "kana": "おおとりちはや", "note": "凤千早中文"},
    {"id": "k18", "source": "千早", "kana": "ちはや", "note": "简称"},
    {"id": "k19", "source": "中津静流", "kana": "なかつしずる", "note": "中津静流"},
    {"id": "k20", "source": "静流", "kana": "しずる", "note": "简称"},
    {"id": "k21", "source": "此花ルチア", "kana": "このはなるちあ", "note": "此花露西娅"},
    {"id": "k22", "source": "露西娅", "kana": "るちあ", "note": "简称"},
    {"id": "k23", "source": "吉野晴彦", "kana": "よしのはるひこ", "note": "吉野晴彦"},
    {"id": "k24", "source": "琪比摩斯", "kana": "ちびもす", "note": "使魔 Chibimoth"},
    {"id": "k25", "source": "超自研", "kana": "おかけん", "note": "超自然现象研究会"},
    {"id": "k26", "source": "特莉波卡", "kana": "トリボカ", "note": "Bot 昵称"},
]


class KanaDictManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        if not os.path.isfile(KANA_DICT_PATH):
            self._save(DEFAULT_KANA_ENTRIES)

    def _load(self) -> list[dict[str, str]]:
        if not os.path.isfile(KANA_DICT_PATH):
            return list(DEFAULT_KANA_ENTRIES)
        try:
            data = json.load(open(KANA_DICT_PATH, "r", encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return list(DEFAULT_KANA_ENTRIES)

    def _save(self, entries: list[dict[str, str]]) -> None:
        tmp = KANA_DICT_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        os.replace(tmp, KANA_DICT_PATH)

    def list_entries(self) -> list[dict[str, str]]:
        with self._lock:
            return self._load()

    def upsert_entry(self, source: str, kana: str, note: str = "", entry_id: str | None = None) -> list[dict[str, str]]:
        source = source.strip()
        kana = kana.strip()
        if not source or not kana:
            raise ValueError("原文和假名读音均不能为空")
        with self._lock:
            entries = self._load()
            if entry_id:
                for e in entries:
                    if e.get("id") == entry_id:
                        e["source"] = source
                        e["kana"] = kana
                        e["note"] = note.strip()
                        break
            else:
                # Replace if same source already exists
                found = False
                for e in entries:
                    if e.get("source") == source:
                        e["kana"] = kana
                        e["note"] = note.strip()
                        found = True
                        break
                if not found:
                    entries.insert(0, {
                        "id": uuid.uuid4().hex[:8],
                        "source": source,
                        "kana": kana,
                        "note": note.strip(),
                    })
            self._save(entries)
        ws_hub.broadcast_threadsafe("kana_updated", entries)
        return entries

    def delete_entry(self, entry_id: str) -> list[dict[str, str]]:
        with self._lock:
            entries = [e for e in self._load() if e.get("id") != entry_id]
            self._save(entries)
        ws_hub.broadcast_threadsafe("kana_updated", entries)
        return entries

    def preview(self, text: str) -> str:
        entries = sorted(self.list_entries(), key=lambda x: len(x.get("source", "")), reverse=True)
        out = text
        for e in entries:
            s = e.get("source", "")
            k = e.get("kana", "")
            if s and k:
                out = out.replace(s, k)
        return out

    def sync_to_cloud(self, restart_astrbot: bool = True) -> dict[str, Any]:
        if not server_cfg.is_configured():
            raise RuntimeError("请先在「Bot 面板与云端 → 服务器绑定」中绑定云服务器")
        astrbot_container = telemetry_svc._require_astrbot_container()
        data_dir = server_cfg.get().get("astrbot_data_dir") or "/AstrBot/data"
        entries = sorted(self.list_entries(), key=lambda x: len(x.get("source", "")), reverse=True)
        pairs = [(e["source"], e["kana"]) for e in entries if e.get("source") and e.get("kana")]
        pairs_json = json.dumps(pairs, ensure_ascii=False)
        remote_py = f"""
import json, re, py_compile
p = {data_dir + "/plugins/astrbot_plugin_GPT_SoVITS/main.py"!r}
src = open(p, encoding="utf-8").read()
pairs = json.loads({pairs_json!r})
lines = ["JA_KANA_FIX = ("]
for s, k in pairs:
    lines.append(f"    ({{s!r}}, {{k!r}}),")
lines.append(")")
new_block = "\\n".join(lines)
pat = re.compile(r"JA_KANA_FIX\\s*=\\s*\\([\\s\\S]*?\\n\\)", re.M)
assert pat.search(src), "JA_KANA_FIX block not found in cloud main.py"
new_src = pat.sub(lambda _m: new_block, src, count=1)
open(p, "w", encoding="utf-8").write(new_src)
py_compile.compile(p, doraise=True)
print("SYNC_OK", len(pairs))
"""
        cmd = f"docker exec -i {astrbot_container} python3 -"
        if restart_astrbot:
            cmd += f" && docker restart {astrbot_container}"
        code, out, err = run_cloud_ssh(cmd, stdin_text=remote_py, timeout=35)
        if code != 0:
            raise RuntimeError((err or out or f"exit={code}").strip())
        return {
            "ok": True,
            "synced_count": len(pairs),
            "restarted": restart_astrbot,
            "message": f"已同步 {len(pairs)} 条假名规则到云端 AstrBot" + ("并重启生效" if restart_astrbot else ""),
        }


kana_mgr = KanaDictManager()
