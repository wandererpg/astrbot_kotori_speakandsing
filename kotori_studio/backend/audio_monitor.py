"""Real-time TTS & RVC audio monitor, SQLite history store, and zero-rerun 48kHz cover re-mixer."""

import glob
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from typing import Any
import numpy as np
import soundfile as sf
import soxr
from scipy.signal import butter, fftconvolve, sosfiltfilt

from .paths import (
    BUNDLE_DIR,
    COVERS_DIR,
    HISTORY_DB,
    RVC_CACHE_ROOT,
    SCRIPTS_DIR,
    SONG_META_PATH,
    TTS_HISTORY_DIR,
)
from .ws_hub import ws_hub

for _sp in (SCRIPTS_DIR, os.path.join(BUNDLE_DIR, "scripts")):
    if os.path.isdir(_sp) and _sp not in sys.path:
        sys.path.insert(0, _sp)

from rvc_audio_source import beautify_local_filename, resolve_netease_batch, resolve_song_metadata

SR = 48000
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_RAW_ID_TITLE_RE = re.compile(r"^(?:歌曲\s*|网易云\s*#?)?(\d{4,}|BV[0-9A-Za-z]{10}|av\d+)(?:\s*(\(重混\)))?$", re.I)


def _needs_title_resolve(title: str, song_id: str) -> bool:
    t = (title or "").strip()
    if not t:
        return True
    if _RAW_ID_TITLE_RE.match(t):
        return True
    if t == song_id or t == f"歌曲 {song_id}":
        return True
    if t.startswith(("05_", "TodokanaiKoi_", "Algernon_")) or "_Cover" in t or "_index" in t:
        return True
    return False


class AudioMonitorStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.active_rvc_job: dict[str, Any] | None = None
        self._init_db()
        self._bootstrap_existing_outputs()
        threading.Thread(target=self.resolve_and_backfill_titles, daemon=True).start()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(HISTORY_DB, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS tts_records (
                    id TEXT PRIMARY KEY,
                    created_at REAL,
                    ts_str TEXT,
                    character TEXT,
                    emotion TEXT,
                    text_lang TEXT,
                    text TEXT,
                    file_path TEXT,
                    duration_sec REAL,
                    latency_sec REAL,
                    sample_rate INTEGER,
                    favorite INTEGER DEFAULT 0
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rvc_records (
                    id TEXT PRIMARY KEY,
                    created_at REAL,
                    ts_str TEXT,
                    song_id TEXT,
                    title TEXT,
                    model_name TEXT,
                    uvr_mode TEXT,
                    key_shift INTEGER,
                    vocal_vol REAL,
                    inst_vol REAL,
                    reverb REAL,
                    delay REAL,
                    file_path TEXT,
                    size_mb REAL,
                    duration_sec REAL,
                    elapsed_sec REAL,
                    max_peak REAL,
                    clip_samples INTEGER,
                    stem_dir TEXT,
                    rvc_vocal_path TEXT,
                    favorite INTEGER DEFAULT 0
                )
            """)
            conn.commit()

    def _bootstrap_existing_outputs(self) -> None:
        """Index existing MP3 covers from rvc_api_cache/outputs & covers/ on first launch."""
        with self._lock, self._conn() as conn:
            existing = {r["file_path"] for r in conn.execute("SELECT file_path FROM rvc_records").fetchall()}
            candidates: list[str] = []
            out_dir = os.path.join(RVC_CACHE_ROOT, "outputs")
            if os.path.isdir(out_dir):
                candidates.extend(sorted(glob.glob(os.path.join(out_dir, "*.mp3")), key=os.path.getmtime))
            if os.path.isdir(COVERS_DIR):
                candidates.extend(sorted(glob.glob(os.path.join(COVERS_DIR, "*", "*.mp3")), key=os.path.getmtime))

            for p in candidates:
                if p in existing or not os.path.isfile(p):
                    continue
                bn = os.path.basename(p)
                if bn.startswith("local_test_"):
                    continue
                try:
                    info = sf.info(p)
                    dur = round(info.duration, 1)
                except Exception:
                    dur = 0.0
                sz_mb = round(os.path.getsize(p) / (1024 * 1024), 2)
                mtime = os.path.getmtime(p)

                # Parse standard cache filename: <song>_<model>_k<shift>_<uvr>_v<v>_i<i>_r<r>_d<d>_...mp3
                m = re.match(
                    r"^([^_]+)_(.+?)_k(-?\d+)_(pro|hp5)_v([+-]?\d+(?:\.\d+)?)_i([+-]?\d+(?:\.\d+)?)_r(\d+(?:\.\d+)?)_d(\d+(?:\.\d+)?)",
                    bn,
                )
                if m:
                    song_id, model_tag, k_s, uvr_tag, v_v, i_v, r_v, d_v = m.groups()
                    uvr_mode = "MSST BS-Roformer" if uvr_tag == "pro" else "VR-HP5 (默认)"
                    mode_dir = "MSST-BS-RoFormer" if uvr_tag == "pro" else "VR-HP5"
                    stem_dir = os.path.join(RVC_CACHE_ROOT, "stems", mode_dir, song_id)
                    rvc_voc = os.path.join(stem_dir, f"kotori_{model_tag}_k{k_s}.wav")
                    title = song_id
                    model_name = f"{model_tag}.pth"
                    key_shift = int(k_s)
                    vocal_vol, inst_vol, reverb, delay = float(v_v), float(i_v), float(r_v), float(d_v)
                else:
                    song_id = os.path.splitext(bn)[0]
                    pretty_name, pretty_artist = beautify_local_filename(bn)
                    title = f"{pretty_name} - {pretty_artist}" if pretty_artist else pretty_name
                    model_name = "Kotori_V2_Pro.pth"
                    uvr_mode = "MSST BS-Roformer"
                    stem_dir = os.path.dirname(p)
                    rvc_voc = ""
                    key_shift, vocal_vol, inst_vol, reverb, delay = 0, 0.0, 0.0, 4.0, 0.0

                conn.execute(
                    """INSERT OR IGNORE INTO rvc_records
                       (id, created_at, ts_str, song_id, title, model_name, uvr_mode, key_shift,
                        vocal_vol, inst_vol, reverb, delay, file_path, size_mb, duration_sec,
                        elapsed_sec, max_peak, clip_samples, stem_dir, rvc_vocal_path, favorite)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)""",
                    (
                        uuid.uuid4().hex[:12],
                        mtime,
                        time.strftime("%m-%d %H:%M:%S", time.localtime(mtime)),
                        song_id,
                        title,
                        model_name,
                        uvr_mode,
                        key_shift,
                        vocal_vol,
                        inst_vol,
                        reverb,
                        delay,
                        p,
                        sz_mb,
                        dur,
                        0.0,
                        0.0,
                        0,
                        stem_dir if os.path.isdir(stem_dir) else "",
                        rvc_voc if os.path.isfile(rvc_voc) else "",
                    ),
                )
            conn.commit()

    def resolve_and_backfill_titles(self, force: bool = False) -> dict[str, Any]:
        """Resolve real human-readable song titles for all RVC records (no raw numeric IDs)."""
        with self._lock, self._conn() as conn:
            rows = [dict(r) for r in conn.execute("SELECT id, song_id, title, file_path FROM rvc_records").fetchall()]

        to_update = [r for r in rows if force or _needs_title_resolve(r.get("title", ""), r.get("song_id", ""))]
        if not to_update:
            return {"ok": True, "updated": 0}

        # Batch fetch NetEase IDs first for speed
        netease_ids = [
            str(r["song_id"]).strip()
            for r in to_update
            if str(r.get("song_id") or "").strip().isdigit()
        ]
        if netease_ids:
            try:
                resolve_netease_batch(netease_ids, cache_file=SONG_META_PATH)
            except Exception:
                pass

        updated = 0
        with self._lock, self._conn() as conn:
            for r in to_update:
                sid = str(r.get("song_id") or "").strip()
                old_title = str(r.get("title") or "").strip()
                is_remix = "(重混)" in old_title or "_remix_" in str(r.get("file_path") or "")
                meta = resolve_song_metadata(sid or str(r.get("file_path") or ""), cache_file=SONG_META_PATH)
                new_title = meta.get("display_title") or old_title
                if is_remix and "(重混)" not in new_title:
                    new_title = f"{new_title} (重混)"
                if new_title and new_title != old_title:
                    conn.execute("UPDATE rvc_records SET title=? WHERE id=?", (new_title, r["id"]))
                    updated += 1
            conn.commit()

        if updated > 0:
            ws_hub.broadcast_threadsafe("rvc_records_refreshed", self.list_rvc(80))
        return {"ok": True, "updated": updated}

    def rename_rvc_record(self, rec_id: str, new_title: str) -> dict[str, Any]:
        clean = (new_title or "").strip()
        if not clean:
            raise ValueError("歌名不能为空")
        with self._lock, self._conn() as conn:
            cur = conn.execute("UPDATE rvc_records SET title=? WHERE id=?", (clean, rec_id))
            if cur.rowcount == 0:
                raise KeyError("Record not found")
            conn.commit()
        ws_hub.broadcast_threadsafe("rvc_records_refreshed", self.list_rvc(80))
        return {"ok": True, "id": rec_id, "title": clean}

    # ---------- TTS live events ----------

    def record_tts(self, payload: dict[str, Any]) -> dict[str, Any]:
        rec_id = payload.get("id") or uuid.uuid4().hex[:12]
        now = time.time()
        item = {
            "id": rec_id,
            "created_at": now,
            "ts_str": time.strftime("%H:%M:%S", time.localtime(now)),
            "character": payload.get("character") or "神户小鸟",
            "emotion": payload.get("emotion") or "daily",
            "text_lang": payload.get("text_lang") or "ja",
            "text": payload.get("text") or "",
            "file_path": payload.get("file_path") or "",
            "duration_sec": round(float(payload.get("duration_sec") or 0.0), 2),
            "latency_sec": round(float(payload.get("latency_sec") or 0.0), 2),
            "sample_rate": int(payload.get("sample_rate") or 48000),
            "favorite": 0,
        }
        with self._lock, self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO tts_records
                   (id, created_at, ts_str, character, emotion, text_lang, text, file_path,
                    duration_sec, latency_sec, sample_rate, favorite)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item["id"], item["created_at"], item["ts_str"], item["character"],
                    item["emotion"], item["text_lang"], item["text"], item["file_path"],
                    item["duration_sec"], item["latency_sec"], item["sample_rate"], 0,
                ),
            )
            # Prune non-favorite TTS history beyond 200 items
            old_rows = conn.execute(
                "SELECT id, file_path FROM tts_records WHERE favorite=0 ORDER BY created_at DESC LIMIT -1 OFFSET 200"
            ).fetchall()
            for r in old_rows:
                conn.execute("DELETE FROM tts_records WHERE id=?", (r["id"],))
                if r["file_path"] and r["file_path"].startswith(TTS_HISTORY_DIR) and os.path.isfile(r["file_path"]):
                    try:
                        os.remove(r["file_path"])
                    except OSError:
                        pass
            conn.commit()
        ws_hub.broadcast_threadsafe("audio_tts", item)
        return item

    def list_tts(self, limit: int = 80, search: str = "") -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            if search.strip():
                q = f"%{search.strip()}%"
                rows = conn.execute(
                    "SELECT * FROM tts_records WHERE text LIKE ? OR emotion LIKE ? ORDER BY created_at DESC LIMIT ?",
                    (q, q, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tts_records ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(r) for r in rows]

    def get_tts_path(self, rec_id: str) -> str | None:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT file_path FROM tts_records WHERE id=?", (rec_id,)).fetchone()
            return row["file_path"] if row and os.path.isfile(row["file_path"]) else None

    def toggle_favorite(self, kind: str, rec_id: str) -> dict[str, Any]:
        table = "tts_records" if kind == "tts" else "rvc_records"
        with self._lock, self._conn() as conn:
            row = conn.execute(f"SELECT favorite FROM {table} WHERE id=?", (rec_id,)).fetchone()
            if not row:
                raise KeyError("Record not found")
            new_val = 0 if row["favorite"] else 1
            conn.execute(f"UPDATE {table} SET favorite=? WHERE id=?", (new_val, rec_id))
            conn.commit()
            return {"id": rec_id, "favorite": new_val}

    def delete_record(self, kind: str, rec_id: str, delete_file: bool = False) -> dict[str, Any]:
        table = "tts_records" if kind == "tts" else "rvc_records"
        with self._lock, self._conn() as conn:
            row = conn.execute(f"SELECT file_path FROM {table} WHERE id=?", (rec_id,)).fetchone()
            conn.execute(f"DELETE FROM {table} WHERE id=?", (rec_id,))
            conn.commit()
            if delete_file and row and row["file_path"] and os.path.isfile(row["file_path"]):
                try:
                    os.remove(row["file_path"])
                except OSError:
                    pass
        return {"ok": True, "id": rec_id}

    # ---------- RVC live events & zero-rerun re-mixer ----------

    def update_rvc_progress(self, payload: dict[str, Any]) -> dict[str, Any]:
        stage = payload.get("stage", "running")
        if stage in ("idle", "done", "error"):
            self.active_rvc_job = None if stage == "idle" else {**payload, "updated_at": time.time()}
        else:
            self.active_rvc_job = {**payload, "updated_at": time.time()}
        ws_hub.broadcast_threadsafe("audio_rvc_progress", self.active_rvc_job)
        return self.active_rvc_job or {}

    def record_rvc_done(self, payload: dict[str, Any]) -> dict[str, Any]:
        file_path = payload.get("file_path") or ""
        max_peak = float(payload.get("max_peak") or 0.0)
        clip_samples = int(payload.get("clip_samples") or 0)
        dur = float(payload.get("duration_sec") or 0.0)
        sz_mb = round(os.path.getsize(file_path) / (1024 * 1024), 2) if os.path.isfile(file_path) else 0.0

        # Compute exact decoded peak & clip count if not provided
        if os.path.isfile(file_path) and max_peak == 0.0:
            try:
                y, ysr = sf.read(file_path, dtype="float32")
                max_peak = round(float(np.max(np.abs(y))), 4)
                clip_samples = int(np.sum(np.abs(y) > 1.0))
                dur = round(len(y) / ysr, 1)
            except Exception:
                pass

        raw_title = str(payload.get("title") or "").strip()
        raw_sid = str(payload.get("song_id") or "").strip()
        if not raw_title or _needs_title_resolve(raw_title, raw_sid):
            meta = resolve_song_metadata(raw_sid or file_path, cache_file=SONG_META_PATH)
            resolved_title = meta.get("display_title") or raw_title or raw_sid
        else:
            resolved_title = raw_title

        now = time.time()
        item = {
            "id": payload.get("id") or uuid.uuid4().hex[:12],
            "created_at": now,
            "ts_str": time.strftime("%m-%d %H:%M:%S", time.localtime(now)),
            "song_id": raw_sid,
            "title": resolved_title,
            "model_name": str(payload.get("model_name") or "Kotori_V2_Pro.pth"),
            "uvr_mode": str(payload.get("uvr_mode") or "MSST BS-Roformer"),
            "key_shift": int(payload.get("key_shift") or 0),
            "vocal_vol": float(payload.get("vocal_vol") or 0.0),
            "inst_vol": float(payload.get("inst_vol") or 0.0),
            "reverb": float(payload.get("reverb") if payload.get("reverb") is not None else 4.0),
            "delay": float(payload.get("delay") or 0.0),
            "file_path": file_path,
            "size_mb": sz_mb,
            "duration_sec": dur,
            "elapsed_sec": round(float(payload.get("elapsed_sec") or 0.0), 1),
            "max_peak": max_peak,
            "clip_samples": clip_samples,
            "stem_dir": str(payload.get("stem_dir") or ""),
            "rvc_vocal_path": str(payload.get("rvc_vocal_path") or ""),
            "favorite": 0,
        }
        with self._lock, self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO rvc_records
                   (id, created_at, ts_str, song_id, title, model_name, uvr_mode, key_shift,
                    vocal_vol, inst_vol, reverb, delay, file_path, size_mb, duration_sec,
                    elapsed_sec, max_peak, clip_samples, stem_dir, rvc_vocal_path, favorite)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item["id"], item["created_at"], item["ts_str"], item["song_id"], item["title"],
                    item["model_name"], item["uvr_mode"], item["key_shift"], item["vocal_vol"],
                    item["inst_vol"], item["reverb"], item["delay"], item["file_path"],
                    item["size_mb"], item["duration_sec"], item["elapsed_sec"], item["max_peak"],
                    item["clip_samples"], item["stem_dir"], item["rvc_vocal_path"], 0,
                ),
            )
            conn.commit()
        self.active_rvc_job = None
        ws_hub.broadcast_threadsafe("audio_rvc_progress", None)
        ws_hub.broadcast_threadsafe("audio_rvc_done", item)
        return item

    def list_rvc(self, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM rvc_records ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        res = []
        for r in rows:
            d = dict(r)
            d["can_remix"] = bool(
                d.get("stem_dir")
                and d.get("rvc_vocal_path")
                and os.path.isfile(os.path.join(d["stem_dir"], "02_instrumental.wav"))
                and os.path.isfile(d["rvc_vocal_path"])
            )
            res.append(d)
        return res

    def get_rvc_record(self, rec_id: str) -> dict[str, Any] | None:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM rvc_records WHERE id=?", (rec_id,)).fetchone()
            return dict(row) if row else None

    def remix_rvc_record(
        self,
        rec_id: str,
        vocal_vol: float = 0.0,
        inst_vol: float = 0.0,
        reverb: float = 4.0,
        delay: float = 0.0,
        backing_ratio: float = 0.25,
    ) -> dict[str, Any]:
        """Zero-rerun 48kHz safe-headroom cover re-mixer using cached stems & RVC vocal."""
        rec = self.get_rvc_record(rec_id)
        if not rec:
            raise ValueError("翻唱记录不存在")
        stem_dir = rec.get("stem_dir") or ""
        kotori_wav = rec.get("rvc_vocal_path") or ""
        ins_path = os.path.join(stem_dir, "02_instrumental.wav")
        ref_path = os.path.join(stem_dir, "01a_original_vocals_wet.wav")
        if not (os.path.isfile(ins_path) and os.path.isfile(ref_path) and os.path.isfile(kotori_wav)):
            raise RuntimeError("该曲目缺少缓存分轨或干声文件，无法免重跑重混")

        t0 = time.perf_counter()

        def _load48(p: str, mono: bool = False) -> np.ndarray:
            x, sr = sf.read(p, dtype="float32")
            if mono and x.ndim > 1:
                x = np.mean(x, axis=1)
            if not mono and x.ndim == 1:
                x = np.stack([x, x], axis=1)
            if sr != SR:
                x = soxr.resample(x, sr, SR, quality="VHQ").astype(np.float32)
            return x

        ins = _load48(ins_path, mono=False)
        ref_voc = _load48(ref_path, mono=False)
        kot = _load48(kotori_wav, mono=True)
        back_path = os.path.join(stem_dir, "01c_original_backing_harmonies.wav")
        has_back = os.path.isfile(back_path)
        back = _load48(back_path, mono=False) if has_back else np.zeros_like(ins)

        n = ins.shape[0]
        kot = kot[:n] if len(kot) >= n else np.pad(kot, (0, n - len(kot)))
        back = back[:n] if back.shape[0] >= n else np.pad(back, ((0, n - back.shape[0]), (0, 0)))

        # Studio anti-electronic / anti-crack dual-band mastering
        top_hz = 10500.0 if "sora" in str(rec.get("model_name") or "").lower() else 12200.0
        sos_bp = butter(4, [85.0, top_hz], btype="bandpass", fs=SR, output="sos")
        kot_hp = sosfiltfilt(sos_bp, kot).astype(np.float32)

        win = int(SR * 0.015)
        k_win = np.ones(win, dtype=np.float32) / win
        sos_body = butter(2, [180.0, 1400.0], btype="bandpass", fs=SR, output="sos")
        body = sosfiltfilt(sos_body, kot_hp).astype(np.float32)
        e_b = np.sqrt(fftconvolve(body ** 2, k_win, mode="same").clip(1e-12))

        # Band 1: Dynamic De-Harsh / De-Crack (2.8-5.8 kHz)
        sos_b1 = butter(2, [2800.0, 5800.0], btype="bandpass", fs=SR, output="sos")
        b1 = sosfiltfilt(sos_b1, kot_hp).astype(np.float32)
        e_1 = np.sqrt(fftconvolve(b1 ** 2, k_win, mode="same").clip(1e-12))
        att1 = -np.minimum(5.2, np.maximum(0.0, (e_1 / (e_b + 1e-4)) - 0.18) * 10.0)
        kot_hp = kot_hp - b1 * (1.0 - (10.0 ** (att1 / 20.0)))

        # Band 2: Dynamic De-Metallic / De-Fizz (5.8-9.8 kHz)
        hi_cut = min(9800.0, top_hz - 400.0)
        if hi_cut > 6200.0:
            sos_b2 = butter(2, [5800.0, hi_cut], btype="bandpass", fs=SR, output="sos")
            b2 = sosfiltfilt(sos_b2, kot_hp).astype(np.float32)
            e_2 = np.sqrt(fftconvolve(b2 ** 2, k_win, mode="same").clip(1e-12))
            att2 = -np.minimum(6.0, np.maximum(0.0, (e_2 / (e_b + 1e-4)) - 0.08) * 16.0)
            kot_hp = kot_hp - b2 * (1.0 - (10.0 ** (att2 / 20.0)))

        # Warm chest body (+2.0 dB around 180-480 Hz)
        sos_warm = butter(2, [180.0, 480.0], btype="bandpass", fs=SR, output="sos")
        kot_hp = kot_hp + sosfiltfilt(sos_warm, kot_hp).astype(np.float32) * 0.24

        env = np.sqrt(fftconvolve(kot_hp ** 2, k_win, mode="same").clip(1e-12))
        env_db = 20.0 * np.log10(env + 1e-9)
        over_db = np.maximum(0.0, env_db - (-18.0))
        kot_comp = (kot_hp * (10.0 ** (-over_db * (1.0 - 1.0 / 2.4) / 20.0))).astype(np.float32)
        kot_comp = (np.tanh(kot_comp * 1.12) / 1.12).astype(np.float32)

        def _rms_act(x: np.ndarray) -> float:
            m = np.mean(x, axis=1) if x.ndim > 1 else x
            thr = (float(np.max(np.abs(m))) + 1e-9) * (10.0 ** (-35.0 / 20.0))
            mk = np.abs(m) > thr
            return float(np.sqrt(np.mean(m[mk] ** 2))) + 1e-9 if np.sum(mk) > 1000 else float(np.sqrt(np.mean(m ** 2))) + 1e-9

        v_db = max(-6.0, min(6.0, float(vocal_vol)))
        i_db = max(-6.0, min(6.0, float(inst_vol)))
        gain = (_rms_act(ref_voc) / _rms_act(kot_comp)) * (10.0 ** ((0.4 + v_db) / 20.0))
        kot_m = kot_comp * gain

        rev_val = max(0.0, min(10.0, float(reverb)))
        dly_val = max(0.0, min(10.0, float(delay)))
        if rev_val > 0.05:
            if rev_val <= 4.0:
                frac = rev_val / 4.0
                rt60, wet = 0.75 + 0.50 * frac, 0.14 * frac
            else:
                frac = (rev_val - 4.0) / 6.0
                rt60, wet = 1.25 + 1.15 * frac, 0.14 + 0.20 * frac
            rng = np.random.default_rng(42)
            rn = int(SR * rt60 * 1.3)
            t = np.arange(rn, dtype=np.float32) / SR
            r_env = np.exp(-6.907755 * t / max(rt60, 0.1)) * np.minimum(1.0, t / 0.012)
            sbp = butter(2, [220.0, 5800.0], btype="bandpass", fs=SR, output="sos")
            ir_l = sosfiltfilt(sbp, rng.standard_normal(rn).astype(np.float32)) * r_env
            ir_r = sosfiltfilt(sbp, rng.standard_normal(rn).astype(np.float32)) * r_env
            pd = int(SR * 0.02)
            ir = np.zeros((rn + pd, 2), dtype=np.float32)
            ir[pd:, 0] = ir_l
            ir[pd:, 1] = ir_r
            ir /= float(np.sqrt(np.mean(np.sum(ir ** 2, axis=0)))) + 1e-9
            kot_st = np.stack(
                [kot_m + wet * fftconvolve(kot_m, ir[:, 0], mode="full")[:n],
                 kot_m + wet * fftconvolve(kot_m, ir[:, 1], mode="full")[:n]],
                axis=1,
            ).astype(np.float32)
        else:
            kot_st = np.stack([kot_m, kot_m], axis=1).astype(np.float32)

        if dly_val > 0.05:
            sbp_d = butter(2, [380.0, 3600.0], btype="bandpass", fs=SR, output="sos")
            filt = sosfiltfilt(sbp_d, kot_m).astype(np.float32)
            d_mix = min(0.28, (dly_val / 10.0) * 0.24)
            d_out = np.zeros((n, 2), dtype=np.float32)
            for tap in range(1, 4):
                att = (0.48 ** (tap - 1)) * d_mix
                ol, or_ = int(SR * 0.30) * tap, int(SR * 0.45) * tap
                if ol < n:
                    d_out[ol:, 0] += filt[: n - ol] * att
                if or_ < n:
                    d_out[or_:, 1] += filt[: n - or_] * att
            kot_st = kot_st + d_out

        inst_gain = 10.0 ** (i_db / 20.0)
        b_rat = max(0.0, min(0.8, float(backing_ratio))) if has_back else 0.0
        raw_mix = ins * 0.88 * inst_gain + kot_st * 0.88 + back * b_rat * inst_gain
        ceiling = 0.78
        knee = ceiling * 0.80
        mag = np.max(np.abs(raw_mix), axis=1, keepdims=True)
        over = np.maximum(0.0, mag - knee)
        target = knee + (ceiling - knee) * np.tanh(over / (ceiling - knee + 1e-9))
        scale = np.where(mag > knee, target / (mag + 1e-9), 1.0)
        mixed = np.clip(raw_mix * scale, -ceiling, ceiling)

        out_dir = os.path.join(RVC_CACHE_ROOT, "outputs")
        os.makedirs(out_dir, exist_ok=True)
        tag = f"remix_{uuid.uuid4().hex[:6]}"
        mp3_out = os.path.join(
            out_dir,
            f"{rec['song_id']}_{os.path.splitext(rec['model_name'])[0]}_k{rec['key_shift']}_{tag}_192k_clean.mp3",
        )
        tmp_wav = mp3_out + ".tmp.wav"
        sf.write(tmp_wav, mixed, SR, subtype="PCM_16")
        try:
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", tmp_wav, "-ar", "48000", "-codec:a", "libmp3lame", "-b:a", "192k", "-q:a", "0", mp3_out],
                check=True,
                creationflags=CREATE_NO_WINDOW,
            )
        finally:
            if os.path.exists(tmp_wav):
                os.remove(tmp_wav)

        y, ysr = sf.read(mp3_out, dtype="float32")
        return self.record_rvc_done({
            "song_id": rec["song_id"],
            "title": f"{rec['title']} (重混)",
            "model_name": rec["model_name"],
            "uvr_mode": rec["uvr_mode"],
            "key_shift": rec["key_shift"],
            "vocal_vol": v_db,
            "inst_vol": i_db,
            "reverb": rev_val,
            "delay": dly_val,
            "file_path": mp3_out,
            "duration_sec": round(len(y) / ysr, 1),
            "elapsed_sec": round(time.perf_counter() - t0, 1),
            "max_peak": round(float(np.max(np.abs(y))), 4),
            "clip_samples": int(np.sum(np.abs(y) > 1.0)),
            "stem_dir": stem_dir,
            "rvc_vocal_path": kotori_wav,
        })


audio_monitor = AudioMonitorStore()
