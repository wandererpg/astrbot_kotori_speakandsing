"""Phase 2 GPT-SoVITS v5 Speaking Model Training Studio Engine.

Full end-to-end native workflow with 8 GB VRAM guard:
  Step 1: Raw audio import + optional UVR5 vocal clean + 32kHz smart slicing (slice_audio.py)
  Step 2: ASR transcription (Faster-Whisper / FunASR) + interactive .list transcript table CRUD
  Step 3: 1a text + 1b HuBERT + 1c semantic feature extraction -> SoVITS v5 LoRA -> GPT S1 training
  Step 4: One-click register trained weights + clean reference clips into characters.json
"""

from collections import deque
import glob
import json
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any
import soundfile as sf
import yaml

from .characters import char_mgr
from .paths import (
    GSV_DIR,
    GSV_ENV_DIR,
    GSV_PYTHON,
    REFS_UPLOAD_DIR,
    SCRIPTS_DIR,
    STUDIO_DATA,
)
from .process_mgr import _kill_tree, proc_mgr
from .telemetry import query_local_gpu
from .ws_hub import ws_hub

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
GSV_PROJECTS_DIR = os.path.join(STUDIO_DATA, "gsv_projects")
os.makedirs(GSV_PROJECTS_DIR, exist_ok=True)

AUDIO_EXTS = (".wav", ".flac", ".mp3", ".ogg", ".m4a")

SOVITS_EPOCH_RE = re.compile(r"Train Epoch:\s*(\d+)\s*\[(\d+)%\]")
SOVITS_LOSS_LIST_RE = re.compile(r"\[\s*([0-9]+(?:\.[0-9]+)?)\s*,\s*(\d+)\s*,\s*([0-9.eE+-]+)\s*\]")
SOVITS_DONE_EPOCH_RE = re.compile(r"====>\s*Epoch:\s*(\d+)")
GPT_EPOCH_RE = re.compile(r"Epoch\s+(\d+)\s*[:/]")
GPT_LOSS_RE = re.compile(r"total_loss(?:_epoch|_step)?\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)")
GPT_ACC_RE = re.compile(r"top_3_acc(?:_epoch|_step)?\s*[=:]\s*([0-9]+(?:\.[0-9]+)?)")

PRETRAINED_SOVITS_MAP = {
    "v5dev": "GPT_SoVITS/pretrained_models/gsv-v5-pretrained/s2Gv5dev.pth",
    "v5turbo": "GPT_SoVITS/pretrained_models/gsv-v5-pretrained/s2Gv5turbo.pth",
}
PRETRAINED_GPT_PATH = "GPT_SoVITS/pretrained_models/s1v3.ckpt"
BERT_PRETRAINED_DIR = "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large"
SSL_PRETRAINED_DIR = "GPT_SoVITS/pretrained_models/chinese-hubert-base"
SV_PRETRAINED_PATH = "GPT_SoVITS/pretrained_models/sv/pretrained_eres2netv2w24s4ep4.ckpt"


def sanitize_exp_name(name: str) -> str:
    return re.sub(r"[^0-9A-Za-z_\-]+", "_", (name or "").strip()).strip("_")


def _gsv_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    env["KMP_DUPLICATE_LIB_OK"] = "TRUE"
    env["no_proxy"] = "localhost, 127.0.0.1, ::1"
    env["all_proxy"] = ""
    if os.name == "nt":
        env["PATH"] = f"{GSV_ENV_DIR};{GSV_ENV_DIR}\\Scripts;{GSV_ENV_DIR}\\Library\\bin;" + env.get("PATH", "")
    gsv_pp = [
        GSV_DIR,
        os.path.join(GSV_DIR, "GPT_SoVITS"),
        os.path.join(GSV_DIR, "tools"),
        os.path.join(GSV_DIR, "tools", "asr"),
    ]
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(gsv_pp + ([existing_pp] if existing_pp else []))
    if extra:
        env.update(extra)
    return env


def _folder_audio_stats(folder: str) -> dict[str, Any]:
    if not folder or not os.path.isdir(folder):
        return {"exists": False, "folder": folder, "file_count": 0, "total_sec": 0.0, "total_min": 0.0}
    files = sorted(
        os.path.join(dp, fn)
        for dp, _, fns in os.walk(folder)
        for fn in fns
        if fn.lower().endswith(AUDIO_EXTS)
    )
    total_sec = 0.0
    for p in files[:1000]:
        try:
            total_sec += sf.info(p).duration
        except Exception:
            pass
    return {
        "exists": True,
        "folder": folder,
        "file_count": len(files),
        "total_sec": round(total_sec, 1),
        "total_min": round(total_sec / 60.0, 2),
    }


def _project_paths(exp_name: str) -> dict[str, str]:
    safe = sanitize_exp_name(exp_name)
    root = os.path.join(GSV_PROJECTS_DIR, safe)
    return {
        "name": safe,
        "root": root,
        "raw_dir": os.path.join(root, "raw"),
        "clean_dir": os.path.join(root, "clean"),
        "sliced_dir": os.path.join(root, "sliced"),
        "asr_dir": os.path.join(root, "asr"),
        "list_path": os.path.join(root, "asr", f"{safe}.list"),
        "exp_log_dir": os.path.join(GSV_DIR, "logs", safe),
    }


def _find_exp_weights(exp_name: str, version: str = "v5dev") -> dict[str, Any]:
    safe = sanitize_exp_name(exp_name)
    sov_dir = os.path.join(GSV_DIR, f"SoVITS_weights_{version}")
    gpt_dir = os.path.join(GSV_DIR, f"GPT_weights_{version}")
    sov_files = sorted(
        glob.glob(os.path.join(sov_dir, f"{safe}*.pth")),
        key=os.path.getmtime,
        reverse=True,
    ) if os.path.isdir(sov_dir) else []
    gpt_files = sorted(
        glob.glob(os.path.join(gpt_dir, f"{safe}*.ckpt")),
        key=os.path.getmtime,
        reverse=True,
    ) if os.path.isdir(gpt_dir) else []
    latest_sov = f"SoVITS_weights_{version}/{os.path.basename(sov_files[0])}" if sov_files else ""
    latest_gpt = f"GPT_weights_{version}/{os.path.basename(gpt_files[0])}" if gpt_files else ""
    return {
        "version": version,
        "latest_sovits": latest_sov,
        "latest_gpt": latest_gpt,
        "sovits_count": len(sov_files),
        "gpt_count": len(gpt_files),
        "sovits_size_mb": round(os.path.getsize(sov_files[0]) / (1024 * 1024), 1) if sov_files else 0.0,
        "gpt_size_mb": round(os.path.getsize(gpt_files[0]) / (1024 * 1024), 1) if gpt_files else 0.0,
    }


def inspect_gsv_project(exp_name: str, version: str = "v5dev") -> dict[str, Any]:
    safe = sanitize_exp_name(exp_name)
    if not safe:
        raise ValueError("项目名称仅支持英文、数字、下划线和连字符")
    p = _project_paths(safe)
    raw_st = _folder_audio_stats(p["raw_dir"])
    clean_st = _folder_audio_stats(p["clean_dir"])
    sliced_st = _folder_audio_stats(p["sliced_dir"])

    # Locate canonical .list file (check both canonical name and any .list inside asr_dir)
    list_path = p["list_path"]
    if not os.path.isfile(list_path) and os.path.isdir(p["asr_dir"]):
        cands = sorted(glob.glob(os.path.join(p["asr_dir"], "*.list")), key=os.path.getmtime, reverse=True)
        if cands:
            list_path = cands[0]

    ann_count = 0
    ann_valid = 0
    if os.path.isfile(list_path):
        for raw_ln in open(list_path, "r", encoding="utf-8", errors="ignore"):
            ln = raw_ln.strip()
            if not ln:
                continue
            parts = ln.split("|")
            if len(parts) >= 4:
                ann_count += 1
                if parts[3].strip() and os.path.isfile(parts[0].strip()):
                    ann_valid += 1

    exp_log = p["exp_log_dir"]
    has_1a = os.path.isfile(os.path.join(exp_log, "2-name2text.txt"))
    has_1b = os.path.isdir(os.path.join(exp_log, "4-cnhubert")) and bool(
        os.listdir(os.path.join(exp_log, "4-cnhubert"))
    )
    has_1c = os.path.isfile(os.path.join(exp_log, "6-name2semantic.tsv"))

    weights = _find_exp_weights(safe, version)
    # Also check alternate v5 version if primary has none
    if not weights["latest_sovits"] and not weights["latest_gpt"]:
        alt = "v5turbo" if version == "v5dev" else "v5dev"
        alt_w = _find_exp_weights(safe, alt)
        if alt_w["latest_sovits"] or alt_w["latest_gpt"]:
            weights = alt_w

    return {
        "exp_name": safe,
        "paths": {**p, "list_path": list_path},
        "raw": raw_st,
        "clean": clean_st,
        "sliced": sliced_st,
        "annotations": {
            "exists": os.path.isfile(list_path),
            "path": list_path,
            "total": ann_count,
            "valid": ann_valid,
        },
        "features": {
            "done_1a": has_1a,
            "done_1b": has_1b,
            "done_1c": has_1c,
            "all_ready": has_1a and has_1b and has_1c,
        },
        "weights": weights,
    }


def list_gsv_projects() -> list[dict[str, Any]]:
    names: set[str] = set()
    if os.path.isdir(GSV_PROJECTS_DIR):
        for fn in os.listdir(GSV_PROJECTS_DIR):
            if os.path.isdir(os.path.join(GSV_PROJECTS_DIR, fn)):
                names.add(fn)
    # Also discover already-trained v5 weights (e.g. kotori_v2_v5)
    for ver in ("v5dev", "v5turbo"):
        for sub, pat in (
            (f"SoVITS_weights_{ver}", r"^(.+?)_e\d+_s\d+.*\.pth$"),
            (f"GPT_weights_{ver}", r"^(.+?)-e\d+\.ckpt$"),
        ):
            d = os.path.join(GSV_DIR, sub)
            if not os.path.isdir(d):
                continue
            for fn in os.listdir(d):
                m = re.match(pat, fn)
                if m:
                    names.add(m.group(1))
    out = []
    for n in sorted(names):
        try:
            out.append(inspect_gsv_project(n))
        except Exception:
            pass
    return out


def check_gsv_pretrained(version: str = "v5dev") -> dict[str, Any]:
    s2 = PRETRAINED_SOVITS_MAP.get(version, PRETRAINED_SOVITS_MAP["v5dev"])
    checks = {
        "sovits_base": os.path.isfile(os.path.join(GSV_DIR, s2)),
        "gpt_base": os.path.isfile(os.path.join(GSV_DIR, PRETRAINED_GPT_PATH)),
        "bert_base": os.path.isdir(os.path.join(GSV_DIR, BERT_PRETRAINED_DIR)),
        "hubert_base": os.path.isdir(os.path.join(GSV_DIR, SSL_PRETRAINED_DIR)),
    }
    return {"version": version, "ready": all(checks.values()), "checks": checks}


class GSVTrainerManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._cancel = False
        self._paused_tts_by_guard = False
        self.logs: deque[dict[str, str]] = deque(maxlen=600)
        self.metrics: list[dict[str, Any]] = []
        self.state: dict[str, Any] = {
            "status": "idle",   # idle | running | completed | failed | canceled
            "stage": "idle",    # idle | vram_guard | uvr | slice | asr | 1a | 1b | 1c | sovits | gpt | done
            "exp_name": "",
            "version": "v5dev",
            "current_epoch": 0,
            "total_epochs": 0,
            "current_step": 0,
            "latest_loss": None,
            "latest_acc": None,
            "message": "就绪：新建或选择一个说话角色项目，按 4 步引导完成微调",
            "started_at": None,
            "elapsed_sec": 0,
            "auto_pause_tts": True,
        }

    def _log(self, text: str, level: str = "info") -> None:
        entry = {"ts": time.strftime("%H:%M:%S"), "level": level, "text": text.rstrip("\r\n")}
        self.logs.append(entry)
        ws_hub.broadcast_threadsafe("train_gsv_log", entry)

    def _broadcast_state(self) -> None:
        if self.state.get("started_at") and self.state["status"] == "running":
            self.state["elapsed_sec"] = int(time.time() - self.state["started_at"])
        ws_hub.broadcast_threadsafe("train_gsv_status", dict(self.state))

    def _ensure_not_busy(self) -> None:
        if self.state["status"] == "running":
            raise RuntimeError("当前已有 GPT-SoVITS 任务正在执行，请等待完成或先点击停止")

    def _acquire_vram_guard(self, auto_pause_tts: bool) -> None:
        tts_st = proc_mgr.get_service_status("tts_9880")
        if tts_st["state"] in ("running", "external", "starting"):
            if auto_pause_tts:
                self.state["stage"] = "vram_guard"
                self.state["message"] = "显存守卫：正在暂停 9880 语音服务以释放约 4.4 GB 显存..."
                self._broadcast_state()
                self._log("[VRAM Guard] 检测到 9880 正在占用显存，自动暂停防止 8GB 显卡爆显存")
                proc_mgr.stop("tts_9880")
                self._paused_tts_by_guard = True
                for _ in range(15):
                    if self._cancel:
                        raise InterruptedError("任务已取消")
                    gpu = query_local_gpu()
                    if gpu["vram_free_mb"] >= 4800:
                        break
                    time.sleep(1.0)
            else:
                self._log("[警告] 未开启显存守卫且 9880 仍在运行，8GB 显卡可能出现显存不足", "warn")

    def _release_vram_guard(self, auto_pause_tts: bool) -> None:
        if self._paused_tts_by_guard and auto_pause_tts:
            self._log("[VRAM Guard] 任务结束，自动恢复 9880 语音服务...")
            try:
                proc_mgr.start("tts_9880")
            except Exception as exc:
                self._log(f"自动恢复 9880 失败: {exc}", "warn")
            self._paused_tts_by_guard = False

    def _run_subprocess(
        self,
        stage: str,
        msg: str,
        cmd: list[str],
        cwd: str = GSV_DIR,
        extra_env: dict[str, str] | None = None,
    ) -> None:
        if self._cancel:
            raise InterruptedError("任务已取消")
        self.state["stage"] = stage
        self.state["message"] = msg
        self._broadcast_state()
        self._log(f"=== [{stage}] {msg} ===")

        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=_gsv_env(extra_env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        with self._lock:
            self._proc = proc

        pending_sovits_ep: int | None = None
        pending_sovits_pct: int = 0
        gpt_ep = 0
        prev_gpt_line = ""

        assert proc.stdout is not None
        for raw in proc.stdout:
            if self._cancel:
                break
            line = raw.rstrip("\r\n")
            if not line:
                continue
            low = line.lower()
            lvl = "error" if ("error:" in low or "traceback" in low or "out of memory" in low) else "info"
            self._log(line, lvl)

            if stage == "sovits":
                m_ep = SOVITS_EPOCH_RE.search(line)
                if m_ep:
                    pending_sovits_ep = int(m_ep.group(1))
                    pending_sovits_pct = int(m_ep.group(2))
                    self.state["current_epoch"] = pending_sovits_ep
                    self.state["message"] = f"SoVITS v5 LoRA 训练中：Epoch {pending_sovits_ep}/{self.state['total_epochs']} ({pending_sovits_pct}%)"
                    self._broadcast_state()
                m_loss = SOVITS_LOSS_LIST_RE.search(line)
                if m_loss and pending_sovits_ep is not None:
                    cfm_loss = round(float(m_loss.group(1)), 4)
                    gstep = int(m_loss.group(2))
                    self.state["current_step"] = gstep
                    self.state["latest_loss"] = cfm_loss
                    pt = {
                        "phase": "sovits",
                        "label": f"S2-e{pending_sovits_ep}#{gstep}",
                        "epoch": pending_sovits_ep,
                        "step": gstep,
                        "loss": cfm_loss,
                        "acc": None,
                    }
                    self.metrics.append(pt)
                    ws_hub.broadcast_threadsafe("train_gsv_metric", pt)
                    self._broadcast_state()
                m_done = SOVITS_DONE_EPOCH_RE.search(line)
                if m_done:
                    self.state["current_epoch"] = int(m_done.group(1))
                    self._broadcast_state()

            elif stage == "gpt":
                combined = (prev_gpt_line + " " + line.strip()).strip()
                prev_gpt_line = line.strip()
                m_ge = GPT_EPOCH_RE.search(line)
                if m_ge:
                    gpt_ep = int(m_ge.group(1)) + 1
                    self.state["current_epoch"] = gpt_ep
                m_gl = GPT_LOSS_RE.search(combined)
                m_ga = GPT_ACC_RE.search(combined)
                if m_gl or m_ga:
                    lv = round(float(m_gl.group(1)), 4) if m_gl else self.state.get("latest_loss")
                    av = round(float(m_ga.group(1)), 4) if m_ga else self.state.get("latest_acc")
                    if m_gl:
                        self.state["latest_loss"] = lv
                    if m_ga:
                        self.state["latest_acc"] = av
                    self.state["current_step"] = self.state.get("current_step", 0) + 1
                    pt = {
                        "phase": "gpt",
                        "label": f"S1-e{max(1, gpt_ep)}#{self.state['current_step']}",
                        "epoch": max(1, gpt_ep),
                        "step": self.state["current_step"],
                        "loss": lv,
                        "acc": av,
                    }
                    self.metrics.append(pt)
                    ws_hub.broadcast_threadsafe("train_gsv_metric", pt)
                    self.state["message"] = (
                        f"GPT S1 训练中：Epoch {max(1, gpt_ep)}/{self.state['total_epochs']}"
                        + (f" · loss={lv}" if lv is not None else "")
                        + (f" · top3_acc={av:.3f}" if av is not None else "")
                    )
                    self._broadcast_state()
                    prev_gpt_line = ""

        code = proc.wait()
        with self._lock:
            self._proc = None
        if self._cancel:
            raise InterruptedError("任务已手动取消")
        if code != 0:
            raise RuntimeError(f"阶段 [{stage}] 失败（退出码 {code}），请查看下方实时日志")

    # ---------- Step 1: Import / UVR Clean / Slice ----------

    def import_folder_to_raw(self, exp_name: str, source_folder: str) -> dict[str, Any]:
        safe = sanitize_exp_name(exp_name)
        if not safe:
            raise ValueError("请输入合法的英文/数字项目名")
        src = (source_folder or "").strip().strip('"')
        if not src or not os.path.isdir(src):
            raise ValueError(f"源目录不存在: {src}")
        p = _project_paths(safe)
        os.makedirs(p["raw_dir"], exist_ok=True)
        copied = 0
        for dp, _, fns in os.walk(src):
            for fn in sorted(fns):
                if fn.lower().endswith(AUDIO_EXTS):
                    shutil.copy2(os.path.join(dp, fn), os.path.join(p["raw_dir"], fn))
                    copied += 1
        if copied == 0:
            raise ValueError("指定目录中未找到音频文件 (.wav/.flac/.mp3/.ogg/.m4a)")
        return {"ok": True, "copied": copied, "project": inspect_gsv_project(safe)}

    def start_preprocess_audio(self, cfg: dict[str, Any]) -> dict[str, Any]:
        """Run optional UVR5 vocal clean + 32kHz smart slicing."""
        with self._lock:
            self._ensure_not_busy()
            safe = sanitize_exp_name(cfg.get("exp_name") or "")
            if not safe:
                raise ValueError("请输入合法的英文/数字项目名")
            p = _project_paths(safe)
            raw_st = _folder_audio_stats(p["raw_dir"])
            if not raw_st["exists"] or raw_st["file_count"] == 0:
                raise ValueError("请先上传音频素材或导入本地音频文件夹")

            use_uvr = bool(cfg.get("use_uvr", False))
            uvr_pro = bool(cfg.get("uvr_pro", False))
            skip_slice = bool(cfg.get("skip_slice", False))
            threshold = int(cfg.get("threshold", -34))
            min_length = int(cfg.get("min_length", 4000))
            min_interval = int(cfg.get("min_interval", 300))
            max_sil_kept = int(cfg.get("max_sil_kept", 500))
            auto_pause_tts = bool(cfg.get("auto_pause_tts", True))

            self._cancel = False
            self._paused_tts_by_guard = False
            self.logs.clear()
            self.state.update({
                "status": "running",
                "stage": "uvr" if use_uvr else "slice",
                "exp_name": safe,
                "current_epoch": 0,
                "total_epochs": 0,
                "current_step": 0,
                "message": "正在准备音频预处理...",
                "started_at": time.time(),
                "elapsed_sec": 0,
                "auto_pause_tts": auto_pause_tts,
            })
            self._broadcast_state()

        def _worker():
            try:
                inp_for_slice = p["raw_dir"]
                if use_uvr:
                    self._acquire_vram_guard(auto_pause_tts)
                    shutil.rmtree(p["clean_dir"], ignore_errors=True)
                    os.makedirs(p["clean_dir"], exist_ok=True)
                    raw_files = sorted(
                        os.path.join(p["raw_dir"], fn)
                        for fn in os.listdir(p["raw_dir"])
                        if fn.lower().endswith(AUDIO_EXTS)
                    )
                    script = os.path.join(SCRIPTS_DIR, "separate_song_pro.py" if uvr_pro else "separate_song_fast.py")
                    for idx, rf in enumerate(raw_files, 1):
                        tmp_out = os.path.join(p["clean_dir"], f"_tmp_{idx}")
                        self._run_subprocess(
                            "uvr",
                            f"UVR5 人声提纯去噪 ({idx}/{len(raw_files)}): {os.path.basename(rf)}",
                            [GSV_PYTHON, script, rf, tmp_out],
                            cwd=os.path.dirname(SCRIPTS_DIR),
                        )
                        lead = os.path.join(tmp_out, "01_original_lead_dry.wav")
                        if os.path.isfile(lead):
                            stem = os.path.splitext(os.path.basename(rf))[0]
                            shutil.move(lead, os.path.join(p["clean_dir"], f"{stem}_clean.wav"))
                        shutil.rmtree(tmp_out, ignore_errors=True)
                    inp_for_slice = p["clean_dir"]

                shutil.rmtree(p["sliced_dir"], ignore_errors=True)
                os.makedirs(p["sliced_dir"], exist_ok=True)
                if skip_slice:
                    self.state["stage"] = "slice"
                    self.state["message"] = "跳过自动切片：直接转换素材为标准 32kHz WAV..."
                    self._broadcast_state()
                    for fn in sorted(os.listdir(inp_for_slice)):
                        if not fn.lower().endswith(AUDIO_EXTS):
                            continue
                        src_f = os.path.join(inp_for_slice, fn)
                        dst_f = os.path.join(p["sliced_dir"], os.path.splitext(fn)[0] + ".wav")
                        subprocess.run(
                            ["ffmpeg", "-y", "-v", "error", "-i", src_f, "-ar", "32000", "-ac", "1", "-c:a", "pcm_s16le", dst_f],
                            check=True,
                            creationflags=CREATE_NO_WINDOW,
                        )
                    self._log("已跳过切片，全部转为 32kHz 单声道 WAV")
                else:
                    self._run_subprocess(
                        "slice",
                        f"自动静音切片为 32kHz 训练片段 (阈值 {threshold}dB, 最短 {min_length}ms)...",
                        [
                            GSV_PYTHON, "-s", "tools/slice_audio.py",
                            inp_for_slice, p["sliced_dir"],
                            str(threshold), str(min_length), str(min_interval),
                            "10", str(max_sil_kept), "0.9", "0.25", "0", "1",
                        ],
                        cwd=GSV_DIR,
                    )

                sl = _folder_audio_stats(p["sliced_dir"])
                self.state["status"] = "completed"
                self.state["stage"] = "done"
                self.state["message"] = f"音频预处理完成：共切出 {sl['file_count']} 条片段 ({sl['total_min']} 分钟)，可进入第 2 步 ASR 打标"
                ws_hub.broadcast_threadsafe("train_gsv_projects", list_gsv_projects())
            except InterruptedError:
                self.state["status"] = "canceled"
                self.state["stage"] = "idle"
                self.state["message"] = "音频预处理已取消"
            except Exception as exc:
                self.state["status"] = "failed"
                self.state["message"] = f"音频预处理失败: {exc}"
                self._log(f"预处理异常: {exc}", "error")
            finally:
                self._release_vram_guard(auto_pause_tts)
                self._broadcast_state()

        threading.Thread(target=_worker, daemon=True).start()
        return dict(self.state)

    # ---------- Step 2: ASR Auto-Labeling + Interactive Table CRUD ----------

    def start_asr(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._ensure_not_busy()
            safe = sanitize_exp_name(cfg.get("exp_name") or "")
            if not safe:
                raise ValueError("请输入合法项目名")
            p = _project_paths(safe)
            sl = _folder_audio_stats(p["sliced_dir"])
            if not sl["exists"] or sl["file_count"] == 0:
                raise ValueError("请先在第 1 步完成音频切片（未在 sliced/ 中找到音频）")

            engine = (cfg.get("engine") or "fasterwhisper").strip().lower()
            language = (cfg.get("language") or "ja").strip().lower()
            model_size = (cfg.get("model_size") or "medium").strip()
            precision = (cfg.get("precision") or "float16").strip()
            auto_pause_tts = bool(cfg.get("auto_pause_tts", True))

            self._cancel = False
            self._paused_tts_by_guard = False
            self.logs.clear()
            self.state.update({
                "status": "running",
                "stage": "asr",
                "exp_name": safe,
                "current_epoch": 0,
                "total_epochs": 0,
                "message": f"正在启动 {engine} ASR 自动语音识别 ({language})...",
                "started_at": time.time(),
                "elapsed_sec": 0,
                "auto_pause_tts": auto_pause_tts,
            })
            self._broadcast_state()

        def _worker():
            try:
                self._acquire_vram_guard(auto_pause_tts)
                os.makedirs(p["asr_dir"], exist_ok=True)
                if engine == "funasr":
                    cmd = [
                        GSV_PYTHON, "-s", "tools/asr/funasr_asr.py",
                        "-i", p["sliced_dir"],
                        "-o", p["asr_dir"],
                        "-l", "yue" if language == "yue" else "zh",
                    ]
                else:
                    cmd = [
                        GSV_PYTHON, "-s", "tools/asr/fasterwhisper_asr.py",
                        "-i", p["sliced_dir"],
                        "-o", p["asr_dir"],
                        "-s", model_size,
                        "-l", language,
                        "-p", precision,
                    ]
                self._run_subprocess(
                    "asr",
                    f"正在用 {engine} ({model_size if engine != 'funasr' else 'FunASR'}) 识别 {sl['file_count']} 条语音台词...",
                    cmd,
                    cwd=GSV_DIR,
                )
                # Normalize output file to canonical <exp_name>.list with speaker_name = exp_name
                raw_list = os.path.join(p["asr_dir"], "sliced.list")
                if not os.path.isfile(raw_list):
                    cands = sorted(glob.glob(os.path.join(p["asr_dir"], "*.list")), key=os.path.getmtime, reverse=True)
                    raw_list = cands[0] if cands else ""
                if raw_list and os.path.isfile(raw_list):
                    norm_lines = []
                    for ln in open(raw_list, "r", encoding="utf-8", errors="ignore"):
                        parts = ln.strip().split("|")
                        if len(parts) >= 4:
                            norm_lines.append(f"{parts[0]}|{safe}|{parts[2].upper()}|{'|'.join(parts[3:]).strip()}")
                    with open(p["list_path"], "w", encoding="utf-8") as f:
                        f.write("\n".join(norm_lines) + ("\n" if norm_lines else ""))
                    if os.path.abspath(raw_list) != os.path.abspath(p["list_path"]):
                        try:
                            os.remove(raw_list)
                        except OSError:
                            pass

                self.state["status"] = "completed"
                self.state["stage"] = "done"
                self.state["message"] = "ASR 识别完成！请在下方表格中边试听边校对台词，然后进入第 3 步训练"
                ws_hub.broadcast_threadsafe("train_gsv_projects", list_gsv_projects())
            except InterruptedError:
                self.state["status"] = "canceled"
                self.state["stage"] = "idle"
                self.state["message"] = "ASR 识别已取消"
            except Exception as exc:
                self.state["status"] = "failed"
                self.state["message"] = f"ASR 识别失败: {exc}"
                self._log(f"ASR 异常: {exc}", "error")
            finally:
                self._release_vram_guard(auto_pause_tts)
                self._broadcast_state()

        threading.Thread(target=_worker, daemon=True).start()
        return dict(self.state)

    def get_annotations(self, exp_name: str) -> dict[str, Any]:
        safe = sanitize_exp_name(exp_name)
        p = _project_paths(safe)
        list_path = p["list_path"]
        rows: list[dict[str, Any]] = []
        if os.path.isfile(list_path):
            for idx, raw_ln in enumerate(open(list_path, "r", encoding="utf-8", errors="ignore")):
                ln = raw_ln.strip()
                if not ln:
                    continue
                parts = ln.split("|")
                if len(parts) < 4:
                    continue
                wav_p = parts[0].strip()
                spk = parts[1].strip() or safe
                lang = (parts[2].strip() or "JA").upper()
                text = "|".join(parts[3:]).strip()
                dur = 0.0
                exists = os.path.isfile(wav_p)
                if exists:
                    try:
                        dur = round(sf.info(wav_p).duration, 2)
                    except Exception:
                        pass
                rows.append({
                    "idx": idx,
                    "wav_path": wav_p,
                    "filename": os.path.basename(wav_p),
                    "speaker": spk,
                    "lang": lang,
                    "text": text,
                    "duration_sec": dur,
                    "exists": exists,
                })
        elif os.path.isdir(p["sliced_dir"]):
            # Allow manual transcription directly even before ASR
            for idx, fn in enumerate(sorted(os.listdir(p["sliced_dir"]))):
                if not fn.lower().endswith(".wav"):
                    continue
                wav_p = os.path.join(p["sliced_dir"], fn)
                try:
                    dur = round(sf.info(wav_p).duration, 2)
                except Exception:
                    dur = 0.0
                rows.append({
                    "idx": idx,
                    "wav_path": wav_p,
                    "filename": fn,
                    "speaker": safe,
                    "lang": "JA",
                    "text": "",
                    "duration_sec": dur,
                    "exists": True,
                })
        return {"ok": True, "exp_name": safe, "list_path": list_path, "rows": rows}

    def save_annotations(self, exp_name: str, rows: list[dict[str, Any]], delete_removed_files: bool = False) -> dict[str, Any]:
        safe = sanitize_exp_name(exp_name)
        p = _project_paths(safe)
        os.makedirs(p["asr_dir"], exist_ok=True)
        keep_paths = set()
        lines = []
        for r in rows:
            wp = str(r.get("wav_path") or "").strip()
            txt = str(r.get("text") or "").replace("\r", " ").replace("\n", " ").strip()
            lang = str(r.get("lang") or "JA").strip().upper()
            spk = str(r.get("speaker") or safe).strip() or safe
            if not wp:
                continue
            keep_paths.add(os.path.abspath(wp))
            if txt:
                lines.append(f"{wp}|{spk}|{lang}|{txt}")

        if delete_removed_files and os.path.isdir(p["sliced_dir"]):
            for fn in os.listdir(p["sliced_dir"]):
                fp = os.path.abspath(os.path.join(p["sliced_dir"], fn))
                if fp not in keep_paths and fn.lower().endswith(".wav"):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass

        tmp = p["list_path"] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
        os.replace(tmp, p["list_path"])
        return {"ok": True, "saved_count": len(lines), "list_path": p["list_path"]}

    def resolve_clip_path(self, exp_name: str, filename: str) -> str | None:
        safe = sanitize_exp_name(exp_name)
        p = _project_paths(safe)
        bn = os.path.basename(filename)
        for d in (p["sliced_dir"], p["clean_dir"], p["raw_dir"]):
            cand = os.path.join(d, bn)
            if os.path.isfile(cand):
                return cand
        # Fallback: look up exact filename inside .list
        if os.path.isfile(p["list_path"]):
            for ln in open(p["list_path"], "r", encoding="utf-8", errors="ignore"):
                parts = ln.strip().split("|")
                if parts and os.path.basename(parts[0].strip()) == bn and os.path.isfile(parts[0].strip()):
                    return parts[0].strip()
        return None

    # ---------- Step 3: 1a/1b/1c Feature Extraction + SoVITS v5 LoRA + GPT S1 ----------

    def start_training(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._ensure_not_busy()
            safe = sanitize_exp_name(cfg.get("exp_name") or "")
            if not safe:
                raise ValueError("请输入合法的英文/数字项目名")

            version = (cfg.get("version") or "v5dev").strip()
            if version not in PRETRAINED_SOVITS_MAP:
                version = "v5dev"

            pre = check_gsv_pretrained(version)
            if not pre["ready"]:
                missing = [k for k, v in pre["checks"].items() if not v]
                raise ValueError(f"缺少预训练底模，请先检查 GPT_SoVITS/pretrained_models: {', '.join(missing)}")

            p = _project_paths(safe)
            ann = self.get_annotations(safe)
            valid_rows = [r for r in ann["rows"] if r["exists"] and r["text"].strip()]
            if not os.path.isfile(p["list_path"]) or len(valid_rows) < 2:
                raise ValueError("有效标注音频不足（至少需要 2 条含台词的已保存标注），请先完成第 2 步并保存标注表")

            run_mode = (cfg.get("run_mode") or "full").strip()  # full | features_only | sovits_only | gpt_only
            sovits_epochs = max(1, min(16, int(cfg.get("sovits_epochs") or 4)))
            sovits_batch = max(1, min(8, int(cfg.get("sovits_batch") or 2)))
            sovits_save_every = max(1, min(sovits_epochs, int(cfg.get("sovits_save_every") or 2)))
            lora_rank = int(cfg.get("lora_rank") or 32)
            if lora_rank not in (16, 32, 64):
                lora_rank = 32
            grad_ckpt = bool(cfg.get("grad_ckpt", True))

            gpt_epochs = max(1, min(50, int(cfg.get("gpt_epochs") or 15)))
            gpt_batch = max(1, min(16, int(cfg.get("gpt_batch") or 4)))
            gpt_save_every = max(1, min(gpt_epochs, int(cfg.get("gpt_save_every") or 5)))
            if_dpo = bool(cfg.get("if_dpo", False))
            auto_pause_tts = bool(cfg.get("auto_pause_tts", True))
            force_reextract = bool(cfg.get("force_reextract", False))

            self._cancel = False
            self._paused_tts_by_guard = False
            self.logs.clear()
            self.metrics.clear()
            self.state = {
                "status": "running",
                "stage": "vram_guard",
                "exp_name": safe,
                "version": version,
                "run_mode": run_mode,
                "current_epoch": 0,
                "total_epochs": sovits_epochs if run_mode != "gpt_only" else gpt_epochs,
                "current_step": 0,
                "latest_loss": None,
                "latest_acc": None,
                "message": "正在初始化 GPT-SoVITS v5 训练任务...",
                "started_at": time.time(),
                "elapsed_sec": 0,
                "auto_pause_tts": auto_pause_tts,
            }
            self._broadcast_state()

        def _worker():
            exp_log = p["exp_log_dir"]
            os.makedirs(exp_log, exist_ok=True)
            tmp_dir = os.path.join(GSV_DIR, "TEMP")
            os.makedirs(tmp_dir, exist_ok=True)
            s2_pretrained = PRETRAINED_SOVITS_MAP[version]
            inp_wav_dir = p["sliced_dir"] if os.path.isdir(p["sliced_dir"]) and os.listdir(p["sliced_dir"]) else p["raw_dir"]

            try:
                self._acquire_vram_guard(auto_pause_tts)

                # ---- Feature Extraction 1a / 1b / 1c ----
                if run_mode in ("full", "features_only"):
                    path_text = os.path.join(exp_log, "2-name2text.txt")
                    if force_reextract or not (os.path.isfile(path_text) and os.path.getsize(path_text) > 10):
                        self._run_subprocess(
                            "1a",
                            "1a 文本音素与 RoBERTa 语义特征提取...",
                            [GSV_PYTHON, "-s", "GPT_SoVITS/prepare_datasets/1-get-text.py"],
                            cwd=GSV_DIR,
                            extra_env={
                                "inp_text": p["list_path"],
                                "inp_wav_dir": inp_wav_dir,
                                "exp_name": safe,
                                "opt_dir": exp_log,
                                "bert_pretrained_dir": BERT_PRETRAINED_DIR,
                                "i_part": "0",
                                "all_parts": "1",
                                "_CUDA_VISIBLE_DEVICES": "0",
                                "is_half": "True",
                                "version": version,
                            },
                        )
                        part_txt = os.path.join(exp_log, "2-name2text-0.txt")
                        if not os.path.isfile(part_txt):
                            raise RuntimeError("1a 未产出 2-name2text-0.txt，请检查标注文本格式")
                        lines_1a = [ln for ln in open(part_txt, "r", encoding="utf-8").read().strip("\n").split("\n") if ln.strip()]
                        os.remove(part_txt)
                        if not lines_1a:
                            raise RuntimeError("1a 提取结果为空，请检查音频路径与语种标记")
                        with open(path_text, "w", encoding="utf-8") as f:
                            f.write("\n".join(lines_1a) + "\n")
                    else:
                        self._log("[1a] 复用已提取的 2-name2text.txt")

                    hubert_dir = os.path.join(exp_log, "4-cnhubert")
                    if force_reextract or not (os.path.isdir(hubert_dir) and os.listdir(hubert_dir)):
                        self._run_subprocess(
                            "1b",
                            "1b 提取 Chinese-HuBERT 自监督语音特征与 32kHz 音频...",
                            [GSV_PYTHON, "-s", "GPT_SoVITS/prepare_datasets/2-get-hubert-wav32k.py"],
                            cwd=GSV_DIR,
                            extra_env={
                                "inp_text": p["list_path"],
                                "inp_wav_dir": inp_wav_dir,
                                "exp_name": safe,
                                "opt_dir": exp_log,
                                "cnhubert_base_dir": SSL_PRETRAINED_DIR,
                                "sv_path": SV_PRETRAINED_PATH,
                                "i_part": "0",
                                "all_parts": "1",
                                "_CUDA_VISIBLE_DEVICES": "0",
                                "is_half": "True",
                                "version": version,
                            },
                        )
                    else:
                        self._log("[1b] 复用已提取的 4-cnhubert 特征")

                    sem_path = os.path.join(exp_log, "6-name2semantic.tsv")
                    if force_reextract or not (os.path.isfile(sem_path) and os.path.getsize(sem_path) > 30):
                        self._run_subprocess(
                            "1c",
                            "1c 提取 25Hz 语义 Token (6-name2semantic.tsv)...",
                            [GSV_PYTHON, "-s", "GPT_SoVITS/prepare_datasets/3-get-semantic.py"],
                            cwd=GSV_DIR,
                            extra_env={
                                "inp_text": p["list_path"],
                                "exp_name": safe,
                                "opt_dir": exp_log,
                                "pretrained_s2G": s2_pretrained,
                                "s2config_path": "GPT_SoVITS/configs/s2.json",
                                "i_part": "0",
                                "all_parts": "1",
                                "_CUDA_VISIBLE_DEVICES": "0",
                                "is_half": "True",
                                "version": version,
                            },
                        )
                        part_sem = os.path.join(exp_log, "6-name2semantic-0.tsv")
                        if not os.path.isfile(part_sem):
                            raise RuntimeError("1c 未产出 6-name2semantic-0.tsv")
                        sem_lines = ["item_name\tsemantic_audio"] + [
                            ln for ln in open(part_sem, "r", encoding="utf-8").read().strip("\n").split("\n") if ln.strip()
                        ]
                        os.remove(part_sem)
                        with open(sem_path, "w", encoding="utf-8") as f:
                            f.write("\n".join(sem_lines) + "\n")
                    else:
                        self._log("[1c] 复用已提取的 6-name2semantic.tsv")

                # ---- Stage 1Ba: SoVITS v5 LoRA Fine-Tuning ----
                if run_mode in ("full", "sovits_only"):
                    sov_out_dir = f"SoVITS_weights_{version}"
                    os.makedirs(os.path.join(GSV_DIR, sov_out_dir), exist_ok=True)
                    os.makedirs(os.path.join(exp_log, f"logs_s2_{version}"), exist_ok=True)
                    s2_cfg = json.load(open(os.path.join(GSV_DIR, "GPT_SoVITS", "configs", "s2.json"), "r", encoding="utf-8"))
                    s2_cfg["train"]["batch_size"] = sovits_batch
                    s2_cfg["train"]["epochs"] = sovits_epochs
                    s2_cfg["train"]["text_low_lr_rate"] = 0.4
                    s2_cfg["train"]["pretrained_s2G"] = s2_pretrained
                    s2_cfg["train"]["pretrained_s2D"] = ""
                    s2_cfg["train"]["if_save_latest"] = True
                    s2_cfg["train"]["if_save_every_weights"] = True
                    s2_cfg["train"]["save_every_epoch"] = sovits_save_every
                    s2_cfg["train"]["gpu_numbers"] = "0"
                    s2_cfg["train"]["grad_ckpt"] = grad_ckpt
                    s2_cfg["train"]["lora_rank"] = lora_rank
                    s2_cfg["model"]["version"] = version
                    s2_cfg["data"]["exp_dir"] = s2_cfg["s2_ckpt_dir"] = exp_log
                    s2_cfg["save_weight_dir"] = sov_out_dir
                    s2_cfg["name"] = safe
                    s2_cfg["version"] = version

                    tmp_s2 = os.path.join(tmp_dir, f"studio_s2_{safe}.json")
                    with open(tmp_s2, "w", encoding="utf-8") as f:
                        json.dump(s2_cfg, f, ensure_ascii=False, indent=2)

                    self.state["current_epoch"] = 0
                    self.state["total_epochs"] = sovits_epochs
                    self._run_subprocess(
                        "sovits",
                        f"SoVITS {version} LoRA 微调 ({sovits_epochs} Epochs, batch={sovits_batch}, rank={lora_rank})...",
                        [GSV_PYTHON, "-s", "GPT_SoVITS/s2_train_v3_lora.py", "--config", tmp_s2],
                        cwd=GSV_DIR,
                        extra_env={"version": version, "_CUDA_VISIBLE_DEVICES": "0"},
                    )

                # ---- Stage 1Bb: GPT S1 Fine-Tuning ----
                if run_mode in ("full", "gpt_only"):
                    gpt_out_dir = f"GPT_weights_{version}"
                    os.makedirs(os.path.join(GSV_DIR, gpt_out_dir), exist_ok=True)
                    os.makedirs(os.path.join(exp_log, f"logs_s1_{version}"), exist_ok=True)
                    s1_cfg = yaml.safe_load(
                        open(os.path.join(GSV_DIR, "GPT_SoVITS", "configs", "s1longer-v2.yaml"), "r", encoding="utf-8")
                    )
                    s1_cfg["train"]["batch_size"] = gpt_batch
                    s1_cfg["train"]["epochs"] = gpt_epochs
                    s1_cfg["pretrained_s1"] = PRETRAINED_GPT_PATH
                    s1_cfg["train"]["save_every_n_epoch"] = gpt_save_every
                    s1_cfg["train"]["if_save_every_weights"] = True
                    s1_cfg["train"]["if_save_latest"] = True
                    s1_cfg["train"]["if_dpo"] = if_dpo
                    s1_cfg["train"]["half_weights_save_dir"] = gpt_out_dir
                    s1_cfg["train"]["exp_name"] = safe
                    s1_cfg["train_semantic_path"] = os.path.join(exp_log, "6-name2semantic.tsv")
                    s1_cfg["train_phoneme_path"] = os.path.join(exp_log, "2-name2text.txt")
                    s1_cfg["output_dir"] = os.path.join(exp_log, f"logs_s1_{version}")

                    tmp_s1 = os.path.join(tmp_dir, f"studio_s1_{safe}.yaml")
                    with open(tmp_s1, "w", encoding="utf-8") as f:
                        yaml.safe_dump(s1_cfg, f, allow_unicode=True, sort_keys=False)

                    self.state["current_epoch"] = 0
                    self.state["total_epochs"] = gpt_epochs
                    self.state["current_step"] = 0
                    self._run_subprocess(
                        "gpt",
                        f"GPT S1 语调与韵律微调 ({gpt_epochs} Epochs, batch={gpt_batch})...",
                        [GSV_PYTHON, "-s", "GPT_SoVITS/s1_train.py", "--config_file", tmp_s1],
                        cwd=GSV_DIR,
                        extra_env={"version": version, "_CUDA_VISIBLE_DEVICES": "0", "hz": "25hz"},
                    )

                self.state["status"] = "completed"
                self.state["stage"] = "done"
                self.state["message"] = f"全部训练完成！可在第 4 步一键注册「{safe}」为新角色声线"
                ws_hub.broadcast_threadsafe("train_gsv_projects", list_gsv_projects())
            except InterruptedError:
                self.state["status"] = "canceled"
                self.state["stage"] = "idle"
                self.state["message"] = "训练已安全取消，显存已释放"
                self._log("GPT-SoVITS 训练已取消", "warn")
            except Exception as exc:
                self.state["status"] = "failed"
                self.state["message"] = f"训练失败: {exc}"
                self._log(f"训练异常: {exc}", "error")
            finally:
                self._release_vram_guard(auto_pause_tts)
                self._broadcast_state()

        threading.Thread(target=_worker, daemon=True).start()
        return dict(self.state)

    def stop_training(self) -> dict[str, Any]:
        with self._lock:
            self._cancel = True
            proc = self._proc
        if proc is not None and proc.poll() is None:
            self._log("正在安全终止 GPT-SoVITS 子进程树并释放显存...", "warn")
            _kill_tree(proc.pid)
        return dict(self.state)

    # ---------- Step 4: One-Click Register as New Character Profile ----------

    def register_as_character(
        self,
        exp_name: str,
        display_name: str,
        subtitle: str = "",
        version: str = "v5dev",
        activate_now: bool = False,
        ref_filenames: list[str] | None = None,
    ) -> dict[str, Any]:
        safe = sanitize_exp_name(exp_name)
        if not safe:
            raise ValueError("无效的项目名称")
        info = inspect_gsv_project(safe, version=version)
        w = info["weights"]
        if not w["latest_sovits"] or not w["latest_gpt"]:
            raise ValueError(f"尚未检测到「{safe}」完整的 GPT (.ckpt) 与 SoVITS (.pth) 权重，请先完成第 3 步训练")

        # Select clean reference clips (3.0~9.0s preferred) for the 4 emotion slots
        ann = self.get_annotations(safe)["rows"]
        valid = [r for r in ann if r["exists"] and r["text"].strip()]
        chosen: list[dict[str, Any]] = []
        if ref_filenames:
            wanted = set(ref_filenames)
            chosen = [r for r in valid if r["filename"] in wanted]
        if not chosen:
            ideal = [r for r in valid if 3.0 <= r["duration_sec"] <= 9.0]
            pool = ideal if ideal else valid
            pool.sort(key=lambda r: abs(r["duration_sec"] - 5.5))
            chosen = pool[:4]

        ref_dir = os.path.join(REFS_UPLOAD_DIR, f"gsv_{safe}")
        os.makedirs(ref_dir, exist_ok=True)
        slots = [("daily", "日常"), ("gentle", "温柔"), ("playful", "开心"), ("tease", "调皮")]
        emotions: dict[str, dict[str, str]] = {}
        for idx, (slot_k, slot_label) in enumerate(slots):
            if not chosen:
                break
            row = chosen[idx % len(chosen)]
            dst_wav = os.path.join(ref_dir, f"{slot_k}_{row['filename']}")
            try:
                shutil.copy2(row["wav_path"], dst_wav)
            except Exception:
                dst_wav = row["wav_path"]
            lang_raw = (row.get("lang") or "JA").upper()
            prompt_lang = "all_ja" if lang_raw == "JA" else ("all_zh" if lang_raw == "ZH" else "auto")
            emotions[slot_k] = {
                "label": slot_label,
                "wav": dst_wav,
                "prompt": row["text"],
                "lang": prompt_lang,
            }

        cname = (display_name or safe).strip()
        chars = char_mgr.save_character({
            "name": cname,
            "subtitle": (subtitle or f"GPT-SoVITS {w['version']} · 自训练说话模型").strip(),
            "tts_version": w["version"],
            "gpt_weights": w["latest_gpt"],
            "sovits_weights": w["latest_sovits"],
            "astrbot_persona": cname,
            "emotions": emotions,
        })
        new_char = next((c for c in reversed(chars) if c["name"] == cname), chars[-1])
        act_msg = ""
        if activate_now:
            act = char_mgr.activate_character(new_char["id"])
            act_msg = f"；{act.get('message', '')}"

        return {
            "ok": True,
            "character": new_char,
            "message": f"已将「{cname}」注册到角色资产库（绑定 {len(emotions)} 条参考干声）{act_msg}",
        }

    def get_full_state(self) -> dict[str, Any]:
        if self.state.get("started_at") and self.state["status"] == "running":
            self.state["elapsed_sec"] = int(time.time() - self.state["started_at"])
        return {
            "state": dict(self.state),
            "metrics": list(self.metrics),
            "logs": list(self.logs)[-180:],
            "projects": list_gsv_projects(),
            "pretrained_v5dev": check_gsv_pretrained("v5dev"),
            "pretrained_v5turbo": check_gsv_pretrained("v5turbo"),
        }


gsv_trainer = GSVTrainerManager()
