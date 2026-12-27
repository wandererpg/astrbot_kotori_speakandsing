"""Phase 1 RVC v2 Singing Model Training Studio engine with 8 GB VRAM guard & live Loss telemetry."""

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

from .paths import (
    APPLIO_DIR,
    APPLIO_PYTHON,
    DATASETS_DIR,
    GSV_PYTHON,
    RVC_MODEL_DIR,
    SCRIPTS_DIR,
)
from .process_mgr import _kill_tree, proc_mgr
from .server_config import server_cfg
from .telemetry import query_local_gpu, run_cloud_ssh, telemetry_svc
from .ws_hub import ws_hub

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

EPOCH_RE = re.compile(r"epoch=(\d+)\s*\|\s*step=(\d+)")
LOWEST_RE = re.compile(r"lowest_value=([\d.]+)")
DONE_LOSS_RE = re.compile(r"and\s+([\d.]+)\s+loss gen")


def inspect_dataset_folder(folder: str) -> dict[str, Any]:
    folder = (folder or "").strip().strip('"')
    if not folder or not os.path.isdir(folder):
        return {"exists": False, "folder": folder, "file_count": 0, "total_sec": 0.0, "sample_rates": []}
    exts = (".wav", ".flac", ".mp3", ".ogg", ".m4a")
    files = [
        os.path.join(dp, fn)
        for dp, _, fns in os.walk(folder)
        for fn in fns
        if fn.lower().endswith(exts)
    ]
    total_sec = 0.0
    srs: set[int] = set()
    for p in files[:500]:
        try:
            info = sf.info(p)
            total_sec += info.duration
            srs.add(info.samplerate)
        except Exception:
            pass
    return {
        "exists": True,
        "folder": folder,
        "file_count": len(files),
        "total_sec": round(total_sec, 1),
        "total_min": round(total_sec / 60.0, 2),
        "sample_rates": sorted(srs),
    }


def list_trained_rvc_experiments() -> list[dict[str, Any]]:
    logs_dir = os.path.join(APPLIO_DIR, "logs")
    if not os.path.isdir(logs_dir):
        return []
    out: list[dict[str, Any]] = []
    for name in sorted(os.listdir(logs_dir)):
        exp_dir = os.path.join(logs_dir, name)
        if not os.path.isdir(exp_dir):
            continue
        pths = sorted(
            [p for p in glob.glob(os.path.join(exp_dir, f"{name}_*e_*s.pth"))],
            key=os.path.getmtime,
            reverse=True,
        )
        idxs = sorted(glob.glob(os.path.join(exp_dir, "*.index")), key=os.path.getmtime, reverse=True)
        if not pths and not os.path.isfile(os.path.join(exp_dir, "config.json")):
            continue
        latest_pth = pths[0] if pths else ""
        latest_idx = idxs[0] if idxs else ""
        published = bool(
            latest_pth and os.path.isfile(os.path.join(RVC_MODEL_DIR, os.path.basename(latest_pth)))
        )
        out.append({
            "model_name": name,
            "exp_dir": exp_dir,
            "latest_pth": latest_pth,
            "latest_pth_name": os.path.basename(latest_pth) if latest_pth else "",
            "latest_index": latest_idx,
            "latest_index_name": os.path.basename(latest_idx) if latest_idx else "",
            "pth_size_mb": round(os.path.getsize(latest_pth) / (1024 * 1024), 2) if latest_pth else 0.0,
            "index_size_mb": round(os.path.getsize(latest_idx) / (1024 * 1024), 2) if latest_idx else 0.0,
            "published": published,
        })
    return out


class RVCTrainerManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._cancel = False
        self._paused_tts_by_guard = False
        self.logs: deque[dict[str, str]] = deque(maxlen=600)
        self.metrics: list[dict[str, Any]] = []
        self.state: dict[str, Any] = {
            "status": "idle",  # idle | running | completed | failed | canceled
            "stage": "idle",   # idle | vram_guard | tts_dataset | preprocess | extract | train | index | done
            "model_name": "",
            "current_epoch": 0,
            "total_epochs": 0,
            "current_step": 0,
            "lowest_loss": None,
            "message": "就绪",
            "started_at": None,
            "elapsed_sec": 0,
            "auto_pause_tts": True,
        }

    def _log(self, text: str, level: str = "info") -> None:
        entry = {"ts": time.strftime("%H:%M:%S"), "level": level, "text": text.rstrip("\r\n")}
        self.logs.append(entry)
        ws_hub.broadcast_threadsafe("train_rvc_log", entry)

    def _broadcast_state(self) -> None:
        if self.state.get("started_at") and self.state["status"] == "running":
            self.state["elapsed_sec"] = int(time.time() - self.state["started_at"])
        ws_hub.broadcast_threadsafe("train_rvc_status", dict(self.state))

    def _read_tb_latest_losses(self, exp_dir: str) -> dict[str, float]:
        """Try reading latest loss scalars from TensorBoard event files if tensorboard is available."""
        eval_dir = os.path.join(exp_dir, "eval")
        if not os.path.isdir(eval_dir):
            return {}
        try:
            from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
            ea = EventAccumulator(eval_dir)
            ea.Reload()
            tags = set(ea.Tags().get("scalars", []))
            res: dict[str, float] = {}
            for key, tag in (
                ("loss_g", "loss/g/total"),
                ("loss_d", "loss/d/adv"),
                ("loss_mel", "loss/g/mel"),
                ("loss_kl", "loss/g/kl"),
            ):
                if tag in tags:
                    evs = ea.Scalars(tag)
                    if evs:
                        res[key] = round(float(evs[-1].value), 3)
            return res
        except Exception:
            return {}

    def _run_step(self, stage: str, msg: str, cmd: list[str], cwd: str, exp_dir: str | None = None) -> None:
        if self._cancel:
            raise InterruptedError("训练已取消")
        self.state["stage"] = stage
        self.state["message"] = msg
        self._broadcast_state()
        self._log(f"=== [{stage}] {msg} ===")

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"

        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        with self._lock:
            self._proc = proc

        assert proc.stdout is not None
        for raw in proc.stdout:
            if self._cancel:
                break
            line = raw.rstrip("\r\n")
            if not line:
                continue
            self._log(line, "error" if ("Error" in line or "Traceback" in line) else "info")
            if stage == "train":
                m = EPOCH_RE.search(line)
                if m:
                    ep = int(m.group(1))
                    st = int(m.group(2))
                    self.state["current_epoch"] = ep
                    self.state["current_step"] = st
                    ml = LOWEST_RE.search(line)
                    lowest = float(ml.group(1)) if ml else self.state.get("lowest_loss")
                    if lowest is not None:
                        self.state["lowest_loss"] = lowest

                    tb_vals = self._read_tb_latest_losses(exp_dir) if exp_dir else {}
                    pt = {
                        "epoch": ep,
                        "step": st,
                        "lowest_loss": lowest,
                        "loss_g": tb_vals.get("loss_g", lowest),
                        "loss_d": tb_vals.get("loss_d"),
                        "loss_mel": tb_vals.get("loss_mel"),
                    }
                    self.metrics.append(pt)
                    ws_hub.broadcast_threadsafe("train_rvc_metric", pt)
                    self.state["message"] = f"训练中：Epoch {ep}/{self.state['total_epochs']} (Step {st})"
                    self._broadcast_state()
                md = DONE_LOSS_RE.search(line)
                if md:
                    self._log(f"最终 Generator Loss = {md.group(1)}")

        code = proc.wait()
        with self._lock:
            self._proc = None
        if self._cancel:
            raise InterruptedError("训练已手动取消")
        if code != 0:
            raise RuntimeError(f"阶段 [{stage}] 失败，退出码 {code}")

    def start_training(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self.state["status"] == "running":
                raise RuntimeError("当前已有 RVC 训练任务正在运行")
            model_name = re.sub(r"[^0-9A-Za-z_\-]+", "_", (cfg.get("model_name") or "").strip())
            if not model_name:
                raise ValueError("请填写合法的英文/数字模型名称（例如 Kotori_RVC_v3）")

            dataset_mode = cfg.get("dataset_mode") or "folder"  # folder | tts_auto
            dataset_path = (cfg.get("dataset_path") or "").strip().strip('"')
            if dataset_mode == "folder":
                info = inspect_dataset_folder(dataset_path)
                if not info["exists"] or info["file_count"] == 0:
                    raise ValueError(f"素材目录无效或未找到音频文件: {dataset_path}")
            else:
                dataset_path = os.path.join(DATASETS_DIR, model_name, "raw")
                os.makedirs(dataset_path, exist_ok=True)

            total_epochs = max(2, min(1000, int(cfg.get("total_epochs") or 200)))
            save_every = max(1, min(total_epochs, int(cfg.get("save_every_epoch") or 25)))
            batch_size = max(2, min(16, int(cfg.get("batch_size") or 8)))
            sample_rate = str(cfg.get("sample_rate") or "48000")
            f0_method = str(cfg.get("f0_method") or "rmvpe")
            auto_pause_tts = bool(cfg.get("auto_pause_tts", True))
            cleanup = bool(cfg.get("cleanup", False))

            self._cancel = False
            self._paused_tts_by_guard = False
            self.logs.clear()
            self.metrics.clear()
            self.state = {
                "status": "running",
                "stage": "vram_guard",
                "model_name": model_name,
                "dataset_mode": dataset_mode,
                "dataset_path": dataset_path,
                "current_epoch": 0,
                "total_epochs": total_epochs,
                "current_step": 0,
                "lowest_loss": None,
                "message": "正在初始化训练任务...",
                "started_at": time.time(),
                "elapsed_sec": 0,
                "auto_pause_tts": auto_pause_tts,
            }
            self._broadcast_state()

        def _worker():
            exp_dir = os.path.join(APPLIO_DIR, "logs", model_name)
            try:
                # Optional Stage 0: Auto-generate TTS dataset using Kotori v5dev
                if dataset_mode == "tts_auto":
                    self.state["stage"] = "tts_dataset"
                    self.state["message"] = "正在使用 GPT-SoVITS v5 自动合成 48kHz 干声训练集..."
                    self._broadcast_state()
                    # Ensure 9880 doesn't hold VRAM while standalone generator script loads v5dev
                    tts_st = proc_mgr.get_service_status("tts_9880")
                    if tts_st["state"] in ("running", "external", "starting") and auto_pause_tts:
                        self._log("[VRAM Guard] 暂停 9880 TTS 以释放显存给训练集生成器...")
                        proc_mgr.stop("tts_9880")
                        self._paused_tts_by_guard = True
                        time.sleep(2.5)
                    self._run_step(
                        "tts_dataset",
                        "GPT-SoVITS v5 自动合成多情绪 48kHz 训练集",
                        [GSV_PYTHON, os.path.join(SCRIPTS_DIR, "generate_kotori_rvc_dataset.py"), "--out-dir", dataset_path],
                        cwd=os.path.dirname(SCRIPTS_DIR),
                    )

                # VRAM Guard before Applio GPU stages
                tts_st = proc_mgr.get_service_status("tts_9880")
                if tts_st["state"] in ("running", "external", "starting"):
                    if auto_pause_tts:
                        self.state["stage"] = "vram_guard"
                        self.state["message"] = "显存守卫：正在暂停 9880 TTS 释放 4.4GB 显存..."
                        self._broadcast_state()
                        self._log("[VRAM Guard] 检测到 9880 TTS 占用显存，自动暂停以防止 8GB 4060 OOM")
                        proc_mgr.stop("tts_9880")
                        self._paused_tts_by_guard = True
                        for _ in range(15):
                            gpu = query_local_gpu()
                            if gpu["vram_free_mb"] >= 5200:
                                break
                            time.sleep(1.0)
                    else:
                        self._log("[警告] 9880 TTS 仍在运行，8GB 显卡可能出现显存不足", "warn")

                # Stage 1: Preprocess
                self._run_step(
                    "preprocess",
                    f"音频切片与预处理 ({sample_rate}Hz)",
                    [
                        APPLIO_PYTHON, "core.py", "preprocess",
                        "--model-name", model_name,
                        "--dataset-path", dataset_path,
                        "--sample-rate", sample_rate,
                        "--cpu-cores", "6",
                        "--cut-preprocess", "Automatic",
                        "--chunk-len", "3.0",
                        "--overlap-len", "0.3",
                        "--normalization-mode", "none",
                    ],
                    cwd=APPLIO_DIR,
                )

                # Stage 2: Extract F0 + ContentVec
                self._run_step(
                    "extract",
                    f"提取 {f0_method.upper()} 音高与 ContentVec 声学特征",
                    [
                        APPLIO_PYTHON, "core.py", "extract",
                        "--model-name", model_name,
                        "--f0-method", f0_method,
                        "--cpu-cores", "6",
                        "--gpu", "0",
                        "--sample-rate", sample_rate,
                        "--embedder-model", "contentvec",
                        "--include-mutes", "2",
                    ],
                    cwd=APPLIO_DIR,
                )

                # Stage 3: Train RVC v2 HiFi-GAN
                train_cmd = [
                    APPLIO_PYTHON, "core.py", "train",
                    "--model-name", model_name,
                    "--architecture", "RVC",
                    "--vocoder", "HiFi-GAN",
                    "--save-every-epoch", str(save_every),
                    "--save-only-latest",
                    "--save-every-weights",
                    "--total-epoch", str(total_epochs),
                    "--sample-rate", sample_rate,
                    "--batch-size", str(batch_size),
                    "--gpu", "0",
                    "--pretrained",
                    "--index-algorithm", "Faiss",
                ]
                if cleanup:
                    train_cmd.append("--cleanup")

                self._run_step(
                    "train",
                    f"训练 RVC v2 模型 ({total_epochs} Epochs, batch={batch_size})",
                    train_cmd,
                    cwd=APPLIO_DIR,
                    exp_dir=exp_dir,
                )

                # Stage 4: Build FAISS Index
                self._run_step(
                    "index",
                    "构建 FAISS 音色检索索引 (.index)",
                    [
                        APPLIO_PYTHON, "core.py", "index",
                        "--model-name", model_name,
                        "--index-algorithm", "Faiss",
                    ],
                    cwd=APPLIO_DIR,
                )

                self.state["status"] = "completed"
                self.state["stage"] = "done"
                self.state["message"] = f"训练完成！可在下方一键上架模型「{model_name}」到 7860 点歌服务"
                self._log(f"=== 训练全部完成: {model_name} ===")
            except InterruptedError:
                self.state["status"] = "canceled"
                self.state["stage"] = "idle"
                self.state["message"] = "训练已取消，显存已释放"
                self._log("训练任务已安全取消", "warn")
            except Exception as exc:
                self.state["status"] = "failed"
                self.state["message"] = f"训练失败: {exc}"
                self._log(f"训练异常: {exc}", "error")
            finally:
                if self._paused_tts_by_guard and auto_pause_tts:
                    self._log("[VRAM Guard] 训练结束，自动恢复 9880 语音服务...")
                    try:
                        proc_mgr.start("tts_9880")
                    except Exception as exc:
                        self._log(f"自动恢复 9880 失败: {exc}", "warn")
                    self._paused_tts_by_guard = False
                self._broadcast_state()

        threading.Thread(target=_worker, daemon=True).start()
        return dict(self.state)

    def stop_training(self) -> dict[str, Any]:
        with self._lock:
            self._cancel = True
            proc = self._proc
        if proc is not None and proc.poll() is None:
            self._log("正在安全终止 Applio 训练进程树并释放 GPU 显存...", "warn")
            _kill_tree(proc.pid)
        return dict(self.state)

    def publish_experiment(self, model_name: str, alias: str = "", sync_cloud: bool = False) -> dict[str, Any]:
        exps = list_trained_rvc_experiments()
        target = next((e for e in exps if e["model_name"] == model_name), None)
        if not target or not target.get("latest_pth"):
            raise ValueError(f"未在 Applio logs 中找到「{model_name}」的已导出 .pth 权重")

        os.makedirs(RVC_MODEL_DIR, exist_ok=True)
        dst_pth = os.path.join(RVC_MODEL_DIR, target["latest_pth_name"])
        shutil.copy2(target["latest_pth"], dst_pth)
        dst_idx = ""
        if target.get("latest_index") and os.path.isfile(target["latest_index"]):
            dst_idx = os.path.join(RVC_MODEL_DIR, f"{os.path.splitext(target['latest_pth_name'])[0]}.index")
            shutil.copy2(target["latest_index"], dst_idx)

        msg = f"已上架到 7860 模型库：{target['latest_pth_name']}"
        if sync_cloud:
            if not server_cfg.is_configured():
                msg += "（未绑定云服务器，已跳过云端别名同步）"
            else:
                astrbot_container = telemetry_svc._require_astrbot_container()
                data_dir = server_cfg.get().get("astrbot_data_dir") or "/AstrBot/data"
                display = alias.strip() or model_name
                entry_str = f"{target['latest_pth_name']}|||{display}"
                remote_py = (
                    "import json\n"
                    f"p={data_dir + '/config/astrbot_plugin_rvc_svc_config.json'!r}\n"
                    "cfg=json.load(open(p,encoding='utf-8-sig'))\n"
                    "lst=cfg.get('rvc_models_keywords',[])\n"
                    f"item={entry_str!r}\n"
                    f"key={target['latest_pth_name']!r}\n"
                    "lst=[x for x in lst if not str(x).startswith(key+'|||')]\n"
                    "lst.append(item)\n"
                    "cfg['rvc_models_keywords']=lst\n"
                    "json.dump(cfg,open(p,'w',encoding='utf-8'),ensure_ascii=False,indent=2)\n"
                    "print('OK')\n"
                )
                code, out, err = run_cloud_ssh(f"docker exec -i {astrbot_container} python3 -", stdin_text=remote_py, timeout=15)
                if code == 0:
                    msg += f"（已同步云端别名「{display}」）"
                else:
                    msg += f"（云端同步失败: {(err or out).strip()[:80]}）"

        return {"ok": True, "pth": dst_pth, "index": dst_idx, "message": msg}

    def get_full_state(self) -> dict[str, Any]:
        if self.state.get("started_at") and self.state["status"] == "running":
            self.state["elapsed_sec"] = int(time.time() - self.state["started_at"])
        return {
            "state": dict(self.state),
            "metrics": list(self.metrics),
            "logs": list(self.logs)[-150:],
            "experiments": list_trained_rvc_experiments(),
        }


rvc_trainer = RVCTrainerManager()
