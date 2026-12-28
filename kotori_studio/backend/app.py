"""Voice Studio — FastAPI Control Plane & WebSocket Server (127.0.0.1:8860)."""

import asyncio
import json
import os
import re
import shutil
import threading
import time
import urllib.request
import uuid
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from .audio_monitor import audio_monitor
from .characters import char_mgr
from .kana_dict import kana_mgr
from .paths import (
    DATASETS_DIR,
    FRONTEND_DIST,
    REFS_UPLOAD_DIR,
    RVC_PORT,
    STUDIO_HOST,
    STUDIO_PORT,
    TTS_HISTORY_DIR,
    TTS_PORT,
)
from .process_mgr import proc_mgr
from .server_config import server_cfg
from .telemetry import telemetry_svc
from .trainer_gsv import gsv_trainer, inspect_gsv_project, sanitize_exp_name, _project_paths
from .trainer_rvc import inspect_dataset_folder, rvc_trainer
from .ws_hub import ws_hub

app = FastAPI(title="Voice Studio", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def _on_startup() -> None:
    ws_hub.set_loop(asyncio.get_running_loop())
    telemetry_svc.start()


@app.on_event("shutdown")
async def _on_shutdown() -> None:
    telemetry_svc.stop()


# ==================== Health & WebSocket ====================

_shutdown_callback = None


def set_shutdown_callback(cb) -> None:
    global _shutdown_callback
    _shutdown_callback = cb


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": "Voice Studio", "version": "2.0.0"}


class ShutdownBody(BaseModel):
    stop_services: bool = False


@app.post("/api/app/shutdown")
async def app_shutdown(body: ShutdownBody):
    def _do_exit():
        time.sleep(0.35)
        if body.stop_services:
            try:
                proc_mgr.stop_core_all()
            except Exception:
                pass
        telemetry_svc.stop()
        if callable(_shutdown_callback):
            try:
                _shutdown_callback()
            except Exception:
                pass
        os._exit(0)

    threading.Thread(target=_do_exit, daemon=True).start()
    return {"ok": True, "message": "Voice Studio 后台正在安全退出..."}


@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    await ws_hub.connect(ws)
    try:
        # Push initial snapshot immediately upon connect
        await ws.send_text(json.dumps({
            "type": "snapshot",
            "data": {
                "services": proc_mgr.get_all_status(),
                "server_config": server_cfg.get_public(),
                "telemetry": telemetry_svc.get_snapshot(),
                "tts_records": audio_monitor.list_tts(50),
                "rvc_records": audio_monitor.list_rvc(50),
                "active_rvc_job": audio_monitor.active_rvc_job,
                "train_rvc": rvc_trainer.get_full_state(),
                "train_gsv": gsv_trainer.get_full_state(),
                "characters": char_mgr.list_characters(),
                "kana_dict": kana_mgr.list_entries(),
            },
        }, ensure_ascii=False))
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        await ws_hub.disconnect(ws)
    except Exception:
        await ws_hub.disconnect(ws)


# ==================== Service Supervisor ====================

@app.get("/api/services/status")
async def services_status():
    return proc_mgr.get_all_status()


@app.post("/api/services/start_all")
async def services_start_all():
    return await asyncio.to_thread(proc_mgr.start_core_all)


@app.post("/api/services/stop_all")
async def services_stop_all():
    return await asyncio.to_thread(proc_mgr.stop_core_all)


@app.post("/api/services/{key}/{action}")
async def service_control(key: str, action: str):
    if key not in proc_mgr.services:
        raise HTTPException(404, f"Unknown service: {key}")
    if action == "start":
        return await asyncio.to_thread(proc_mgr.start, key)
    if action == "stop":
        return await asyncio.to_thread(proc_mgr.stop, key)
    if action == "restart":
        return await asyncio.to_thread(proc_mgr.restart, key)
    raise HTTPException(400, f"Invalid action: {action}")


@app.get("/api/logs")
async def get_logs(service: str | None = None, limit: int = 200):
    return {"logs": proc_mgr.get_logs(service, limit=limit)}


# ==================== Telemetry & Cloud Remote Control ====================

@app.get("/api/telemetry/snapshot")
async def telemetry_snapshot():
    return telemetry_svc.get_snapshot()


@app.post("/api/telemetry/cloud/poll")
async def telemetry_cloud_poll():
    return await asyncio.to_thread(telemetry_svc.poll_cloud_once)


class ToggleBody(BaseModel):
    enabled: bool


@app.post("/api/telemetry/cloud/toggle")
async def telemetry_cloud_toggle(body: ToggleBody):
    telemetry_svc.cloud_poll_enabled = body.enabled
    return {"cloud_poll_enabled": telemetry_svc.cloud_poll_enabled}


class CloudActionBody(BaseModel):
    action: str
    value: Any = None


@app.post("/api/telemetry/cloud/action")
async def telemetry_cloud_action(body: CloudActionBody):
    try:
        return await asyncio.to_thread(telemetry_svc.cloud_action, body.action, body.value)
    except Exception as exc:
        raise HTTPException(500, str(exc))


# ==================== Server Binding & First-Run Onboarding ====================

@app.get("/api/server/config")
async def get_server_config():
    return server_cfg.get_public()


@app.post("/api/server/config")
async def save_server_config(payload: dict[str, Any]):
    try:
        saved = server_cfg.save(payload)
        if saved.get("is_configured"):
            threading.Thread(target=telemetry_svc.poll_cloud_once, daemon=True).start()
        return {"ok": True, "config": saved}
    except Exception as exc:
        raise HTTPException(400, str(exc))


class GenerateKeyBody(BaseModel):
    key_name: str = "voice_studio_ed25519"


@app.post("/api/server/generate-key")
async def generate_ssh_key(body: GenerateKeyBody):
    try:
        return await asyncio.to_thread(server_cfg.generate_ssh_key, body.key_name)
    except Exception as exc:
        raise HTTPException(500, str(exc))


@app.post("/api/server/test")
async def test_server_connection(payload: dict[str, Any] | None = None):
    try:
        override = payload if (payload and any(payload.values())) else None
        return await asyncio.to_thread(server_cfg.test_and_discover, override)
    except Exception as exc:
        raise HTTPException(400, str(exc))


# ==================== Cloud Storage Cleanup, Logs & Bot Portals ====================

@app.get("/api/cloud/storage")
async def cloud_storage_inspect():
    try:
        return await asyncio.to_thread(telemetry_svc.inspect_cloud_storage)
    except Exception as exc:
        raise HTTPException(500, str(exc))


class CloudCleanupBody(BaseModel):
    targets: list[str]


@app.post("/api/cloud/cleanup")
async def cloud_storage_cleanup(body: CloudCleanupBody):
    try:
        return await asyncio.to_thread(telemetry_svc.cleanup_cloud_storage, body.targets)
    except Exception as exc:
        raise HTTPException(500, str(exc))


@app.get("/api/cloud/logs")
async def cloud_container_logs(target: str = "astrbot", tail: int = 120):
    try:
        return await asyncio.to_thread(telemetry_svc.get_container_logs, target, tail)
    except Exception as exc:
        raise HTTPException(500, str(exc))


@app.get("/api/cloud/napcat-token")
async def cloud_napcat_token():
    try:
        return await asyncio.to_thread(telemetry_svc.get_napcat_webui_token)
    except Exception as exc:
        raise HTTPException(500, str(exc))


# ==================== Internal Non-Blocking Webhooks ====================

@app.post("/api/internal/tts-event")
async def internal_tts_event(payload: dict[str, Any]):
    return audio_monitor.record_tts(payload)


@app.post("/api/internal/rvc-progress")
async def internal_rvc_progress(payload: dict[str, Any]):
    return audio_monitor.update_rvc_progress(payload)


@app.post("/api/internal/rvc-done")
async def internal_rvc_done(payload: dict[str, Any]):
    return audio_monitor.record_rvc_done(payload)


# ==================== Audio Monitor, Playback & Zero-Rerun Re-Mixer ====================

@app.get("/api/audio/tts")
async def list_tts(limit: int = 80, search: str = ""):
    return {"items": audio_monitor.list_tts(limit=limit, search=search)}


@app.get("/api/audio/rvc")
async def list_rvc(limit: int = 80):
    return {"items": audio_monitor.list_rvc(limit=limit), "active_job": audio_monitor.active_rvc_job}


@app.get("/api/audio/file/tts/{rec_id}")
async def serve_tts_file(rec_id: str):
    path = audio_monitor.get_tts_path(rec_id)
    if not path:
        raise HTTPException(404, "音频文件不存在")
    return FileResponse(path, media_type="audio/wav", filename=os.path.basename(path))


@app.get("/api/audio/file/rvc/{rec_id}")
async def serve_rvc_file(rec_id: str):
    rec = audio_monitor.get_rvc_record(rec_id)
    if not rec or not rec.get("file_path") or not os.path.isfile(rec["file_path"]):
        raise HTTPException(404, "翻唱文件不存在")
    path = rec["file_path"]
    ext = os.path.splitext(path)[1] or ".mp3"
    mtype = "audio/mpeg" if ext.lower() == ".mp3" else "audio/wav"
    safe_title = re.sub(r'[\\/:*?"<>|\r\n]+', "_", str(rec.get("title") or os.path.splitext(os.path.basename(path))[0])).strip(" ._")
    dl_name = f"{safe_title}{ext}" if safe_title else os.path.basename(path)
    return FileResponse(path, media_type=mtype, filename=dl_name)


@app.post("/api/audio/rvc/refresh-titles")
async def refresh_rvc_titles(force: bool = False):
    res = await asyncio.to_thread(audio_monitor.resolve_and_backfill_titles, force)
    return {**res, "items": audio_monitor.list_rvc(80)}


class RenameRVCBody(BaseModel):
    title: str


@app.patch("/api/audio/rvc/{rec_id}")
async def rename_rvc(rec_id: str, body: RenameRVCBody):
    try:
        return audio_monitor.rename_rvc_record(rec_id, body.title)
    except KeyError:
        raise HTTPException(404, "翻唱记录不存在")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/audio/{kind}/{rec_id}/favorite")
async def toggle_audio_favorite(kind: str, rec_id: str):
    if kind not in ("tts", "rvc"):
        raise HTTPException(400, "Invalid kind")
    try:
        return audio_monitor.toggle_favorite(kind, rec_id)
    except KeyError:
        raise HTTPException(404, "Record not found")


@app.delete("/api/audio/{kind}/{rec_id}")
async def delete_audio_record(kind: str, rec_id: str, delete_file: bool = False):
    if kind not in ("tts", "rvc"):
        raise HTTPException(400, "Invalid kind")
    return audio_monitor.delete_record(kind, rec_id, delete_file=delete_file)


class RemixBody(BaseModel):
    record_id: str
    vocal_vol: float = 0.0
    inst_vol: float = 0.0
    reverb: float = 4.0
    delay: float = 0.0
    backing_ratio: float = 0.25


@app.post("/api/rvc/remix")
async def remix_cover(body: RemixBody):
    try:
        item = await asyncio.to_thread(
            audio_monitor.remix_rvc_record,
            body.record_id,
            body.vocal_vol,
            body.inst_vol,
            body.reverb,
            body.delay,
            body.backing_ratio,
        )
        return {"ok": True, "item": item}
    except Exception as exc:
        raise HTTPException(400, str(exc))


# ==================== Local Playground (Speak & Sing) ====================

class PlaygroundTTSBody(BaseModel):
    text: str
    text_lang: str = "ja"
    emotion: str = "daily"
    cfg_rate: float | None = None
    top_p: float = 0.82
    temperature: float = 0.72
    sample_steps: int = 32


@app.post("/api/playground/tts")
async def playground_tts(body: PlaygroundTTSBody):
    if not body.text.strip():
        raise HTTPException(400, "请输入要合成的文本")
    payload: dict[str, Any] = {
        "text": body.text.strip(),
        "text_lang": body.text_lang,
        "ref_audio_path": body.emotion,
        "top_p": body.top_p,
        "temperature": body.temperature,
        "sample_steps": body.sample_steps,
        "media_type": "wav",
    }
    if body.cfg_rate is not None:
        payload["cfg_rate"] = body.cfg_rate

    def _call():
        t0 = time.perf_counter()
        req = urllib.request.Request(
            f"http://127.0.0.1:{TTS_PORT}/tts",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=90) as r:
            wav_bytes = r.read()
        dt = time.perf_counter() - t0
        rec_id = f"pg_{uuid.uuid4().hex[:8]}"
        out_path = os.path.join(TTS_HISTORY_DIR, f"{rec_id}.wav")
        with open(out_path, "wb") as f:
            f.write(wav_bytes)
        return rec_id, out_path, dt

    try:
        rec_id, out_path, dt = await asyncio.to_thread(_call)
    except Exception as exc:
        raise HTTPException(502, f"请先启动 9880 角色语音 TTS 服务 ({exc})")

    import soundfile as sf
    try:
        info = sf.info(out_path)
        dur, sr = info.duration, info.samplerate
    except Exception:
        dur, sr = 0.0, 48000

    # Wait briefly to avoid duplicate if 9880 webhook already logged it; return direct playable URL
    return {
        "ok": True,
        "id": rec_id,
        "audio_url": f"/api/playground/file/{rec_id}",
        "duration_sec": round(dur, 2),
        "latency_sec": round(dt, 2),
        "sample_rate": sr,
    }


@app.get("/api/playground/file/{rec_id}")
async def serve_playground_file(rec_id: str):
    safe = re.sub(r"[^0-9A-Za-z_\-]+", "", rec_id)
    p = os.path.join(TTS_HISTORY_DIR, f"{safe}.wav")
    if not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    return FileResponse(p, media_type="audio/wav", filename=f"{safe}.wav")


@app.post("/api/playground/rvc")
async def playground_rvc(
    song_source: str = Form(""),
    key_shift: int = Form(0),
    model_name: str = Form("Kotori_V2_Pro.pth"),
    uvr_choice: str = Form("MSST BS-Roformer"),
    vocal_vol: float = Form(0.0),
    inst_vol: float = Form(0.0),
    reverb: float = Form(4.0),
    delay: float = Form(0.0),
    audio_file: UploadFile | None = File(None),
):
    src = song_source.strip()
    if audio_file is not None and audio_file.filename:
        ext = os.path.splitext(audio_file.filename)[1] or ".mp3"
        up_dir = os.path.join(DATASETS_DIR, "_playground_uploads")
        os.makedirs(up_dir, exist_ok=True)
        saved = os.path.join(up_dir, f"{uuid.uuid4().hex[:8]}{ext}")
        with open(saved, "wb") as f:
            shutil.copyfileobj(audio_file.file, f)
        src = saved

    if not src:
        raise HTTPException(400, "请输入网易云歌曲 ID / B 站 BV 号，或上传本地音频文件")

    def _run_bg():
        try:
            from gradio_client import Client
            client = Client(f"http://127.0.0.1:{RVC_PORT}/", verbose=False)
            client.submit(
                song_name_src=src,
                key_shift=key_shift,
                vocal_vol=vocal_vol,
                inst_vol=inst_vol,
                model_dropdown=model_name,
                reverb_intensity=reverb,
                delay_intensity=delay,
                uvr_choice=uvr_choice,
                api_name="/convert",
            ).result(timeout=480)
        except Exception as exc:
            audio_monitor.update_rvc_progress({
                "stage": "error",
                "song_id": os.path.basename(src),
                "message": f"翻唱失败：{exc}",
                "percent": 0,
            })

    threading.Thread(target=_run_bg, daemon=True).start()
    return {"ok": True, "message": "已提交到 7860 翻唱队列，请查看实时进度条"}


# ==================== Kana Dictionary ====================

@app.get("/api/kana")
async def kana_list():
    return {"entries": kana_mgr.list_entries()}


class KanaUpsertBody(BaseModel):
    id: str | None = None
    source: str
    kana: str
    note: str = ""


@app.post("/api/kana")
async def kana_upsert(body: KanaUpsertBody):
    try:
        return {"entries": kana_mgr.upsert_entry(body.source, body.kana, body.note, body.id)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/kana/{entry_id}")
async def kana_delete(entry_id: str):
    return {"entries": kana_mgr.delete_entry(entry_id)}


class KanaPreviewBody(BaseModel):
    text: str


@app.post("/api/kana/preview")
async def kana_preview(body: KanaPreviewBody):
    return {"result": kana_mgr.preview(body.text)}


class SyncCloudBody(BaseModel):
    restart_astrbot: bool = True


@app.post("/api/kana/sync-cloud")
async def kana_sync_cloud(body: SyncCloudBody):
    try:
        return await asyncio.to_thread(kana_mgr.sync_to_cloud, body.restart_astrbot)
    except Exception as exc:
        raise HTTPException(500, str(exc))


# ==================== Characters ====================

@app.get("/api/characters")
async def characters_list():
    return {"characters": char_mgr.list_characters(), "weights": char_mgr.scan_local_weights()}


@app.post("/api/characters")
async def characters_save(payload: dict[str, Any]):
    try:
        return {"characters": char_mgr.save_character(payload)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/characters/{char_id}")
async def characters_delete(char_id: str):
    try:
        return {"characters": char_mgr.delete_character(char_id)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/characters/{char_id}/activate")
async def characters_activate(char_id: str):
    try:
        return await asyncio.to_thread(char_mgr.activate_character, char_id)
    except KeyError:
        raise HTTPException(404, "角色不存在")


@app.post("/api/characters/{char_id}/emotion/{emo}/upload")
async def upload_character_emotion(
    char_id: str,
    emo: str,
    prompt: str = Form(...),
    label: str = Form(""),
    lang: str = Form("all_ja"),
    file: UploadFile = File(...),
):
    chars = char_mgr.list_characters()
    target = next((c for c in chars if c["id"] == char_id), None)
    if not target:
        raise HTTPException(404, "角色不存在")
    safe_dir = os.path.join(REFS_UPLOAD_DIR, char_id)
    os.makedirs(safe_dir, exist_ok=True)
    ext = os.path.splitext(file.filename or ".wav")[1] or ".wav"
    dst = os.path.join(safe_dir, f"{emo}{ext}")
    with open(dst, "wb") as f:
        shutil.copyfileobj(file.file, f)
    emotions = dict(target.get("emotions") or {})
    emotions[emo] = {
        "label": label or emotions.get(emo, {}).get("label") or emo,
        "wav": dst,
        "prompt": prompt.strip(),
        "lang": lang,
    }
    target["emotions"] = emotions
    return {"characters": char_mgr.save_character(target)}


@app.get("/api/characters/{char_id}/emotion/{emo}/audio")
async def serve_character_emotion_audio(char_id: str, emo: str):
    chars = char_mgr.list_characters()
    target = next((c for c in chars if c["id"] == char_id), None)
    if not target:
        raise HTTPException(404, "角色不存在")
    wav = (target.get("emotions") or {}).get(emo, {}).get("wav")
    if not wav or not os.path.isfile(wav):
        raise HTTPException(404, "参考音频不存在")
    return FileResponse(wav, media_type="audio/wav", filename=os.path.basename(wav))


# ==================== RVC v2 Training Studio ====================

@app.get("/api/train/rvc/state")
async def train_rvc_state():
    return rvc_trainer.get_full_state()


class InspectDatasetBody(BaseModel):
    folder: str


@app.post("/api/train/rvc/inspect-dataset")
async def train_rvc_inspect(body: InspectDatasetBody):
    return await asyncio.to_thread(inspect_dataset_folder, body.folder)


@app.post("/api/train/rvc/upload-dataset")
async def train_rvc_upload(
    model_name: str = Form(...),
    files: list[UploadFile] = File(...),
):
    safe_name = re.sub(r"[^0-9A-Za-z_\-]+", "_", model_name.strip()) or "custom_rvc"
    dst_dir = os.path.join(DATASETS_DIR, safe_name, "raw")
    os.makedirs(dst_dir, exist_ok=True)
    saved = 0
    for f in files:
        if not f.filename:
            continue
        out_p = os.path.join(dst_dir, os.path.basename(f.filename))
        with open(out_p, "wb") as out:
            shutil.copyfileobj(f.file, out)
        saved += 1
    info = await asyncio.to_thread(inspect_dataset_folder, dst_dir)
    return {"ok": True, "saved": saved, "dataset": info}


@app.post("/api/train/rvc/start")
async def train_rvc_start(payload: dict[str, Any]):
    try:
        return rvc_trainer.start_training(payload)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/train/rvc/stop")
async def train_rvc_stop():
    return await asyncio.to_thread(rvc_trainer.stop_training)


class PublishRVCBody(BaseModel):
    model_name: str
    alias: str = ""
    sync_cloud: bool = False


@app.post("/api/train/rvc/publish")
async def train_rvc_publish(body: PublishRVCBody):
    try:
        return await asyncio.to_thread(rvc_trainer.publish_experiment, body.model_name, body.alias, body.sync_cloud)
    except Exception as exc:
        raise HTTPException(400, str(exc))


# ==================== Phase 2: GPT-SoVITS v5 Speaking Training Studio ====================

@app.get("/api/train/gsv/state")
async def train_gsv_state():
    return gsv_trainer.get_full_state()


@app.get("/api/train/gsv/project/{exp_name}")
async def train_gsv_project(exp_name: str, version: str = "v5dev"):
    try:
        return await asyncio.to_thread(inspect_gsv_project, exp_name, version)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/train/gsv/upload-raw")
async def train_gsv_upload_raw(
    exp_name: str = Form(...),
    files: list[UploadFile] = File(...),
):
    safe = sanitize_exp_name(exp_name)
    if not safe:
        raise HTTPException(400, "项目名仅支持英文、数字、下划线和连字符")
    p = _project_paths(safe)
    os.makedirs(p["raw_dir"], exist_ok=True)
    saved = 0
    for f in files:
        if not f.filename:
            continue
        out_p = os.path.join(p["raw_dir"], os.path.basename(f.filename))
        with open(out_p, "wb") as out:
            shutil.copyfileobj(f.file, out)
        saved += 1
    proj = await asyncio.to_thread(inspect_gsv_project, safe)
    return {"ok": True, "saved": saved, "project": proj}


class GSVImportFolderBody(BaseModel):
    exp_name: str
    folder: str


@app.post("/api/train/gsv/import-folder")
async def train_gsv_import_folder(body: GSVImportFolderBody):
    try:
        return await asyncio.to_thread(gsv_trainer.import_folder_to_raw, body.exp_name, body.folder)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/train/gsv/preprocess-audio")
async def train_gsv_preprocess_audio(payload: dict[str, Any]):
    try:
        return gsv_trainer.start_preprocess_audio(payload)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/train/gsv/asr")
async def train_gsv_asr(payload: dict[str, Any]):
    try:
        return gsv_trainer.start_asr(payload)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/train/gsv/annotations/{exp_name}")
async def train_gsv_get_annotations(exp_name: str):
    try:
        return await asyncio.to_thread(gsv_trainer.get_annotations, exp_name)
    except Exception as exc:
        raise HTTPException(400, str(exc))


class GSVSaveAnnotationsBody(BaseModel):
    rows: list[dict[str, Any]]
    delete_removed_files: bool = False


@app.post("/api/train/gsv/annotations/{exp_name}")
async def train_gsv_save_annotations(exp_name: str, body: GSVSaveAnnotationsBody):
    try:
        return await asyncio.to_thread(
            gsv_trainer.save_annotations, exp_name, body.rows, body.delete_removed_files
        )
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/train/gsv/upload-list")
async def train_gsv_upload_list(
    exp_name: str = Form(...),
    file: UploadFile = File(...),
):
    safe = sanitize_exp_name(exp_name)
    if not safe:
        raise HTTPException(400, "无效的项目名")
    p = _project_paths(safe)
    os.makedirs(p["asr_dir"], exist_ok=True)
    raw = (await file.read()).decode("utf-8", errors="replace")
    with open(p["list_path"], "w", encoding="utf-8") as f:
        f.write(raw)
    ann = await asyncio.to_thread(gsv_trainer.get_annotations, safe)
    return {"ok": True, "count": len(ann["rows"]), "annotations": ann}


@app.get("/api/train/gsv/clip/{exp_name}/{filename}")
async def train_gsv_serve_clip(exp_name: str, filename: str):
    path = gsv_trainer.resolve_clip_path(exp_name, filename)
    if not path or not os.path.isfile(path):
        raise HTTPException(404, "音频切片不存在")
    ext = os.path.splitext(path)[1].lower()
    mtype = "audio/wav" if ext == ".wav" else "audio/mpeg"
    return FileResponse(path, media_type=mtype, filename=os.path.basename(path))


@app.post("/api/train/gsv/start")
async def train_gsv_start(payload: dict[str, Any]):
    try:
        return gsv_trainer.start_training(payload)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/train/gsv/stop")
async def train_gsv_stop():
    return await asyncio.to_thread(gsv_trainer.stop_training)


class GSVRegisterCharBody(BaseModel):
    exp_name: str
    display_name: str
    subtitle: str = ""
    version: str = "v5dev"
    activate_now: bool = False
    ref_filenames: list[str] | None = None


@app.post("/api/train/gsv/register-character")
async def train_gsv_register_char(body: GSVRegisterCharBody):
    try:
        return await asyncio.to_thread(
            gsv_trainer.register_as_character,
            body.exp_name,
            body.display_name,
            body.subtitle,
            body.version,
            body.activate_now,
            body.ref_filenames,
        )
    except Exception as exc:
        raise HTTPException(400, str(exc))


# ==================== Serve Built React Frontend ====================

if os.path.isdir(FRONTEND_DIST):
    assets_dir = os.path.join(FRONTEND_DIST, "assets")
    if os.path.isdir(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            raise HTTPException(404)
        cand = os.path.join(FRONTEND_DIST, full_path)
        if full_path and os.path.isfile(cand):
            return FileResponse(cand)
        return FileResponse(os.path.join(FRONTEND_DIST, "index.html"))


def run_server() -> None:
    # log_config=None avoids Uvicorn isatty() crashes in PyInstaller --noconsole GUI executables
    uvicorn.run(app, host=STUDIO_HOST, port=STUDIO_PORT, workers=1, log_config=None)


if __name__ == "__main__":
    run_server()
