"""Local GPU hardware telemetry + Dynamic Cloud ECS/AstrBot/NapCat monitor, storage & log cleanup."""

from collections import deque
import json
import os
import subprocess
import threading
import time
from typing import Any
import psutil

from .paths import ROOT_DIR
from .server_config import server_cfg
from .ws_hub import ws_hub

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def run_cloud_ssh(remote_cmd: str, stdin_text: str | None = None, timeout: int = 18) -> tuple[int, str, str]:
    return server_cfg.run_ssh(remote_cmd, stdin_text=stdin_text, timeout=timeout)


def query_local_gpu() -> dict[str, Any]:
    try:
        res = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.free,memory.total,utilization.gpu,temperature.gpu,power.draw",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode == 0 and res.stdout.strip():
            parts = [p.strip() for p in res.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 7:
                used = int(float(parts[1]))
                free = int(float(parts[2]))
                total = int(float(parts[3]))
                return {
                    "available": True,
                    "name": parts[0],
                    "vram_used_mb": used,
                    "vram_free_mb": free,
                    "vram_total_mb": total,
                    "vram_pct": round(used / max(total, 1) * 100, 1),
                    "gpu_util_pct": int(float(parts[4])),
                    "temp_c": int(float(parts[5])),
                    "power_w": round(float(parts[6]), 1) if parts[6] not in ("", "[N/A]", "N/A") else None,
                }
    except Exception:
        pass
    return {
        "available": False,
        "name": "Unavailable",
        "vram_used_mb": 0,
        "vram_free_mb": 0,
        "vram_total_mb": 0,
        "vram_pct": 0.0,
        "gpu_util_pct": 0,
        "temp_c": 0,
        "power_w": None,
    }


def query_local_system() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    disk = psutil.disk_usage(ROOT_DIR)
    drive_label = os.path.splitdrive(ROOT_DIR)[0] or "/"
    return {
        "ts": time.strftime("%H:%M:%S"),
        "cpu_pct": round(psutil.cpu_percent(interval=None), 1),
        "ram_used_gb": round(vm.used / (1024 ** 3), 2),
        "ram_total_gb": round(vm.total / (1024 ** 3), 2),
        "ram_pct": round(vm.percent, 1),
        "disk_label": drive_label,
        "disk_d_free_gb": round(disk.free / (1024 ** 3), 1),
        "disk_d_total_gb": round(disk.total / (1024 ** 3), 1),
        "gpu": query_local_gpu(),
    }


def _build_cloud_probe_script(astrbot_c: str, napcat_c: str, data_dir: str, tts_p: int, rvc_p: int) -> str:
    return f"""
import json, subprocess

ASTRBOT_CFG = {astrbot_c!r}
NAPCAT_CFG = {napcat_c!r}
DATA_DIR = {data_dir!r}
TTS_PORT = {int(tts_p)}
RVC_PORT = {int(rvc_p)}

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=8)
    return r.stdout.strip()

out = {{"online": True, "configured": True}}

# Memory & Swap
for ln in sh("free -m").splitlines():
    parts = ln.split()
    if parts and parts[0].startswith("Mem:"):
        out["mem_total_mb"] = int(parts[1])
        out["mem_used_mb"] = int(parts[2])
        out["mem_avail_mb"] = int(parts[-1])
    elif parts and parts[0].startswith("Swap:"):
        out["swap_total_mb"] = int(parts[1])
        out["swap_used_mb"] = int(parts[2])

# Root disk overview
df_ln = sh("df -BM --output=size,used,avail,pcent / | tail -n 1").split()
if len(df_ln) >= 4:
    try:
        out["disk_total_gb"] = round(int(df_ln[0].rstrip("M")) / 1024.0, 1)
        out["disk_used_gb"] = round(int(df_ln[1].rstrip("M")) / 1024.0, 1)
        out["disk_avail_gb"] = round(int(df_ln[2].rstrip("M")) / 1024.0, 1)
        out["disk_use_pct"] = int(df_ln[3].rstrip("%"))
    except Exception:
        pass

# Load avg
try:
    la = open("/proc/loadavg").read().split()[:3]
    out["load_avg"] = " / ".join(la)
except Exception:
    out["load_avg"] = "-"

# Tunnel listeners
ss_out = sh("ss -tln 2>/dev/null || netstat -tln 2>/dev/null")
out["tunnel_9880"] = f":{{TTS_PORT}}" in ss_out
out["tunnel_7860"] = f":{{RVC_PORT}}" in ss_out

# Containers status (auto-match if name not set)
ps_out = sh("docker ps -a --format '{{{{.Names}}}}||{{{{.Status}}}}'")
containers = {{}}
astrbot_name = ASTRBOT_CFG
napcat_name = NAPCAT_CFG
for ln in ps_out.splitlines():
    if "||" in ln:
        name, st = ln.split("||", 1)
        containers[name] = {{"running": st.startswith("Up"), "status": st}}
        if not astrbot_name and "astrbot" in name.lower():
            astrbot_name = name
        if not napcat_name and "napcat" in name.lower():
            napcat_name = name

out["astrbot_container"] = astrbot_name
out["napcat_container"] = napcat_name
out["astrbot"] = containers.get(astrbot_name, {{"running": False, "status": "not found"}})
out["napcat"] = containers.get(napcat_name, {{"running": False, "status": "not found"}})

if astrbot_name and out["astrbot"].get("running"):
    try:
        rvc_raw = sh(f"docker exec {{astrbot_name}} cat {{DATA_DIR}}/config/astrbot_plugin_rvc_svc_config.json 2>/dev/null")
        rvc_cfg = json.loads(rvc_raw.lstrip("\\ufeff")) if rvc_raw else {{}}
        out["rvc_separator"] = rvc_cfg.get("separator_model", "")
        out["rvc_default_api"] = rvc_cfg.get("default_api", "")
    except Exception:
        out["rvc_separator"] = ""

    try:
        gsv_raw = sh(f"docker exec {{astrbot_name}} cat {{DATA_DIR}}/config/astrbot_plugin_GPT_SoVITS_config.json 2>/dev/null")
        gsv_cfg = json.loads(gsv_raw.lstrip("\\ufeff")) if gsv_raw else {{}}
        out["tts_enabled"] = bool(gsv_cfg.get("enabled", True))
    except Exception:
        out["tts_enabled"] = True

print(json.dumps(out, ensure_ascii=False))
"""


class TelemetryService:
    def __init__(self) -> None:
        self.local_history: deque[dict[str, Any]] = deque(maxlen=60)
        self.latest_local: dict[str, Any] = {}
        self.latest_cloud: dict[str, Any] = {"online": False, "configured": server_cfg.is_configured(), "status_text": "等待检测..."}
        self.cloud_poll_enabled = True
        self._running = False
        self._cloud_lock = threading.Lock()
        self._last_cloud_ts = 0.0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        threading.Thread(target=self._local_loop, daemon=True).start()
        threading.Thread(target=self._cloud_loop, daemon=True).start()

    def stop(self) -> None:
        self._running = False

    def _local_loop(self) -> None:
        psutil.cpu_percent(interval=None)
        while self._running:
            try:
                snap = query_local_system()
                self.latest_local = snap
                self.local_history.append({
                    "ts": snap["ts"],
                    "vram_used_mb": snap["gpu"]["vram_used_mb"],
                    "gpu_util_pct": snap["gpu"]["gpu_util_pct"],
                    "temp_c": snap["gpu"]["temp_c"],
                    "cpu_pct": snap["cpu_pct"],
                })
                ws_hub.broadcast_threadsafe("telemetry", {
                    "local": snap,
                    "cloud": self.latest_cloud,
                })
            except Exception:
                pass
            time.sleep(2.5)

    def poll_cloud_once(self) -> dict[str, Any]:
        with self._cloud_lock:
            if not server_cfg.is_configured():
                self.latest_cloud = {
                    "online": False,
                    "configured": False,
                    "checked_at": time.strftime("%H:%M:%S"),
                    "status_text": "未绑定云服务器（纯本地模式）",
                }
                ws_hub.broadcast_threadsafe("telemetry", {"local": self.latest_local, "cloud": self.latest_cloud})
                return self.latest_cloud

            cfg = server_cfg.get()
            probe_py = _build_cloud_probe_script(
                cfg.get("astrbot_container", ""),
                cfg.get("napcat_container", "napcat"),
                cfg.get("astrbot_data_dir", "/AstrBot/data"),
                int(cfg.get("tts_port") or 9880),
                int(cfg.get("rvc_port") or 7860),
            )
            try:
                code, out, err = run_cloud_ssh("python3 -", stdin_text=probe_py, timeout=12)
                if code == 0 and out.strip():
                    data = json.loads(out.strip().splitlines()[-1])
                    data["checked_at"] = time.strftime("%H:%M:%S")
                    self.latest_cloud = data
                    # Auto-fill discovered container names silently on first successful poll
                    updates: dict[str, Any] = {}
                    if not cfg.get("astrbot_container") and data.get("astrbot_container"):
                        updates["astrbot_container"] = data["astrbot_container"]
                    if not cfg.get("napcat_container") and data.get("napcat_container"):
                        updates["napcat_container"] = data["napcat_container"]
                    if updates:
                        server_cfg.save(updates, sync_ini=False)
                else:
                    self.latest_cloud = {
                        "online": False,
                        "configured": True,
                        "checked_at": time.strftime("%H:%M:%S"),
                        "error": (err or out or f"exit={code}").strip()[:200],
                    }
            except Exception as exc:
                self.latest_cloud = {
                    "online": False,
                    "configured": True,
                    "checked_at": time.strftime("%H:%M:%S"),
                    "error": str(exc)[:200],
                }
            self._last_cloud_ts = time.time()
            ws_hub.broadcast_threadsafe("telemetry", {
                "local": self.latest_local,
                "cloud": self.latest_cloud,
            })
            return self.latest_cloud

    def _cloud_loop(self) -> None:
        time.sleep(1.0)
        while self._running:
            if self.cloud_poll_enabled and server_cfg.is_configured():
                self.poll_cloud_once()
            for _ in range(25):
                if not self._running:
                    break
                time.sleep(1.0)

    def get_snapshot(self) -> dict[str, Any]:
        if not self.latest_local:
            self.latest_local = query_local_system()
        return {
            "local": self.latest_local,
            "local_history": list(self.local_history),
            "cloud": self.latest_cloud,
            "cloud_poll_enabled": self.cloud_poll_enabled,
        }

    def _require_astrbot_container(self) -> str:
        c = server_cfg.get_astrbot_container() or (self.latest_cloud.get("astrbot_container") or "")
        if not c:
            self.poll_cloud_once()
            c = server_cfg.get_astrbot_container() or (self.latest_cloud.get("astrbot_container") or "")
        if not c:
            raise RuntimeError("未检测到 AstrBot 容器名，请先在「服务器绑定」中测试并探测容器")
        return c

    # ---------- Cloud remote actions ----------

    def cloud_action(self, action: str, value: Any = None) -> dict[str, Any]:
        if not server_cfg.is_configured():
            raise RuntimeError("请先绑定云服务器")

        cfg = server_cfg.get()
        data_dir = cfg.get("astrbot_data_dir") or "/AstrBot/data"

        if action == "restart_astrbot":
            astrbot_c = self._require_astrbot_container()
            code, out, err = run_cloud_ssh(f"docker restart {astrbot_c}", timeout=30)
            if code != 0:
                raise RuntimeError(err or out or "restart_astrbot failed")
            self.poll_cloud_once()
            return {"ok": True, "message": f"AstrBot 容器 ({astrbot_c}) 已重启"}

        if action == "restart_napcat":
            napcat_c = server_cfg.get_napcat_container()
            code, out, err = run_cloud_ssh(f"docker restart {napcat_c}", timeout=30)
            if code != 0:
                raise RuntimeError(err or out or "restart_napcat failed")
            self.poll_cloud_once()
            return {"ok": True, "message": f"NapCat 容器 ({napcat_c}) 已重启"}

        if action == "set_rvc_separator":
            astrbot_c = self._require_astrbot_container()
            mode = str(value or "MSST BS-Roformer")
            script = (
                "import json\n"
                f"p={data_dir + '/config/astrbot_plugin_rvc_svc_config.json'!r}\n"
                "cfg=json.load(open(p,encoding='utf-8-sig'))\n"
                f"cfg['separator_model']={mode!r}\n"
                "json.dump(cfg,open(p,'w',encoding='utf-8'),ensure_ascii=False,indent=2)\n"
                "print('OK')\n"
            )
            code, out, err = run_cloud_ssh(f"docker exec -i {astrbot_c} python3 -", stdin_text=script, timeout=15)
            if code != 0:
                raise RuntimeError(err or out)
            self.poll_cloud_once()
            return {"ok": True, "message": f"云端默认分离模型已切换为 {mode}（即时生效）"}

        if action == "set_tts_enabled":
            astrbot_c = self._require_astrbot_container()
            enabled = bool(value)
            script = (
                "import json\n"
                f"p={data_dir + '/config/astrbot_plugin_GPT_SoVITS_config.json'!r}\n"
                "cfg=json.load(open(p,encoding='utf-8-sig'))\n"
                f"cfg['enabled']={enabled!r}\n"
                "json.dump(cfg,open(p,'w',encoding='utf-8'),ensure_ascii=False,indent=2)\n"
                "print('OK')\n"
            )
            code, out, err = run_cloud_ssh(
                f"docker exec -i {astrbot_c} python3 - && docker restart {astrbot_c}",
                stdin_text=script,
                timeout=35,
            )
            if code != 0:
                raise RuntimeError(err or out)
            self.poll_cloud_once()
            return {"ok": True, "message": f"云端语音开关已设为 {'开启' if enabled else '关闭'} 并重启生效"}

        raise ValueError(f"Unsupported cloud action: {action}")

    # ---------- Cloud storage & log inspector + safe cleaner ----------

    def inspect_cloud_storage(self) -> dict[str, Any]:
        if not server_cfg.is_configured():
            raise RuntimeError("请先绑定云服务器")
        astrbot_c = self._require_astrbot_container()
        napcat_c = server_cfg.get_napcat_container()
        data_dir = server_cfg.get().get("astrbot_data_dir") or "/AstrBot/data"

        remote_py = f"""
import glob, json, os, subprocess

ASTRBOT = {astrbot_c!r}
NAPCAT = {napcat_c!r}
DATA_DIR = {data_dir!r}

def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=12).stdout.strip()

def d_exec(container, shell_cmd):
    if not container:
        return ""
    r = subprocess.run(["docker", "exec", container, "sh", "-c", shell_cmd], capture_output=True, text=True, timeout=12)
    return r.stdout.strip()

def parse_bytes(s):
    try:
        return int(s.strip().split()[0])
    except Exception:
        return 0

def container_dir_stats(container, path):
    if not container:
        return 0, 0
    script = 'if [ -d "$1" ]; then du -sb "$1" 2>/dev/null | cut -f1; find "$1" -mindepth 1 2>/dev/null | wc -l; else echo 0; echo 0; fi'
    r = subprocess.run(["docker", "exec", container, "sh", "-c", script, "_", path], capture_output=True, text=True, timeout=12)
    lines = r.stdout.strip().splitlines()
    b = parse_bytes(lines[0]) if len(lines) >= 1 else 0
    cnt = parse_bytes(lines[1]) if len(lines) >= 2 else 0
    return b, cnt

# Disk overview
df_parts = sh("df -B1 / | tail -n 1").split()
disk = {{"total_gb": 0.0, "used_gb": 0.0, "avail_gb": 0.0, "use_pct": 0}}
if len(df_parts) >= 5:
    disk["total_gb"] = round(int(df_parts[1]) / (1024**3), 2)
    disk["used_gb"] = round(int(df_parts[2]) / (1024**3), 2)
    disk["avail_gb"] = round(int(df_parts[3]) / (1024**3), 2)
    disk["use_pct"] = int(df_parts[4].rstrip("%"))

items = []
def add_item(tid, label, desc, size_b, count, default_checked=True):
    items.append({{
        "id": tid,
        "label": label,
        "desc": desc,
        "size_mb": round(size_b / (1024 * 1024), 2),
        "file_count": int(count),
        "default_checked": default_checked,
    }})

b, c = container_dir_stats(ASTRBOT, "/tmp/gradio")
add_item("gradio_tmp", "RVC 翻唱临时副本", "Gradio 接收并转传完 MP3 后残留的 /tmp/gradio 缓存目录", b, c, True)

b, c = container_dir_stats(ASTRBOT, DATA_DIR + "/plugin_data/astrbot_plugin_GPT_SoVITS/audio")
add_item("tts_audio_cache", "TTS 云端语音副本", "历史聊天合成的 WAV 缓存（清理后不影响正常说话，本地仍有记录）", b, c, True)

b, c = container_dir_stats(ASTRBOT, DATA_DIR + "/temp")
add_item("astrbot_temp", "AstrBot 临时文件与图片缓存", DATA_DIR + "/temp 下的历史消息图片和工具临时文件", b, c, True)

b, c = container_dir_stats(ASTRBOT, DATA_DIR + "/logs")
add_item("astrbot_logs", "AstrBot 运行日志文件", "插件与主程序的历史文本日志", b, c, True)

# NapCat logs + QQ log-cache (strictly skips login token / config / DB!)
nc_script = 'tot=0; cnt=0; for p in /app/napcat/logs /app/napcat/temp /app/napcat/cache /app/.config/QQ/nt_qq_*/nt_data/log-cache; do if [ -d "$p" ]; then sz=$(du -sb "$p" 2>/dev/null | cut -f1); n=$(find "$p" -mindepth 1 2>/dev/null | wc -l); tot=$((tot + ${{sz:-0}})); cnt=$((cnt + ${{n:-0}})); fi; done; echo $tot; echo $cnt'
nc_lines = d_exec(NAPCAT, nc_script).splitlines()
add_item(
    "napcat_logs",
    "NapCat 日志与 QQ 日志缓存",
    "安全清理 NapCat 日志、临时缓存与 QQ log-cache（绝不删除 QQ 登录态与配置）",
    parse_bytes(nc_lines[0]) if len(nc_lines) >= 1 else 0,
    parse_bytes(nc_lines[1]) if len(nc_lines) >= 2 else 0,
    True,
)

# Docker container json logs
dl_files = [f for f in glob.glob("/var/lib/docker/containers/*/*-json.log") if os.path.isfile(f)]
dl_bytes = sum(os.path.getsize(f) for f in dl_files)
add_item(
    "docker_json_logs",
    "Docker 容器控制台大日志",
    "安全截断 AstrBot / NapCat 等容器累积的 *-json.log（无需重启容器）",
    dl_bytes,
    len(dl_files),
    True,
)

# Systemd journal logs
j_out = sh("du -sb /var/log/journal 2>/dev/null | cut -f1")
add_item(
    "system_journal",
    "Linux 系统归档日志 (journal)",
    "将 systemd journal 压缩保留最近 20MB，释放陈旧系统日志空间",
    parse_bytes(j_out),
    1 if parse_bytes(j_out) > 0 else 0,
    True,
)

total_cleanable = round(sum(x["size_mb"] for x in items), 2)
print(json.dumps({{"ok": True, "disk": disk, "items": items, "total_cleanable_mb": total_cleanable}}, ensure_ascii=False))
"""
        code, out, err = run_cloud_ssh("python3 -", stdin_text=remote_py, timeout=22)
        if code != 0:
            raise RuntimeError((err or out or f"扫描云端存储失败 (exit={code})").strip())
        return json.loads(out.strip().splitlines()[-1])

    def cleanup_cloud_storage(self, targets: list[str]) -> dict[str, Any]:
        if not server_cfg.is_configured():
            raise RuntimeError("请先绑定云服务器")
        if not targets:
            raise ValueError("请至少勾选一项要清理的内容")
        astrbot_c = self._require_astrbot_container()
        napcat_c = server_cfg.get_napcat_container()
        data_dir = server_cfg.get().get("astrbot_data_dir") or "/AstrBot/data"
        allowed = {"gradio_tmp", "tts_audio_cache", "astrbot_temp", "astrbot_logs", "napcat_logs", "docker_json_logs", "system_journal"}
        selected = [t for t in targets if t in allowed]
        if not selected:
            raise ValueError("没有合法的清理目标")

        before = self.inspect_cloud_storage()
        before_avail_mb = round(before["disk"]["avail_gb"] * 1024, 1)

        remote_py = f"""
import glob, json, os, subprocess

ASTRBOT = {astrbot_c!r}
NAPCAT = {napcat_c!r}
DATA_DIR = {data_dir!r}
TARGETS = {selected!r}

def run_exec(container, shell_cmd, *args):
    r = subprocess.run(["docker", "exec", container, "sh", "-c", shell_cmd, "_", *args], capture_output=True, text=True, timeout=25)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[:160]

results = []
for t in TARGETS:
    if t == "gradio_tmp":
        ok, msg = run_exec(ASTRBOT, "rm -rf /tmp/gradio/* 2>/dev/null || true")
    elif t == "tts_audio_cache":
        ok, msg = run_exec(ASTRBOT, 'rm -rf "$1"/* 2>/dev/null || true', DATA_DIR + "/plugin_data/astrbot_plugin_GPT_SoVITS/audio")
    elif t == "astrbot_temp":
        ok, msg = run_exec(ASTRBOT, 'find "$1" -mindepth 1 -mmin +1 -delete 2>/dev/null || true', DATA_DIR + "/temp")
    elif t == "astrbot_logs":
        ok, msg = run_exec(ASTRBOT, 'find "$1" -type f -name "*.log*" -exec truncate -s 0 {{}} + 2>/dev/null || true', DATA_DIR + "/logs")
    elif t == "napcat_logs":
        ok, msg = run_exec(NAPCAT, "rm -rf /app/napcat/logs/* /app/napcat/temp/* /app/napcat/cache/* /app/.config/QQ/nt_qq_*/nt_data/log-cache/* 2>/dev/null || true")
    elif t == "docker_json_logs":
        cnt = 0
        for f in glob.glob("/var/lib/docker/containers/*/*-json.log"):
            if os.path.isfile(f):
                try:
                    os.truncate(f, 0)
                    cnt += 1
                except Exception:
                    pass
        ok, msg = True, f"truncated {{cnt}} logs"
    elif t == "system_journal":
        r = subprocess.run(["journalctl", "--vacuum-size=20M"], capture_output=True, text=True, timeout=25)
        ok, msg = True, (r.stdout + r.stderr).strip()[:160]
    else:
        continue
    results.append({{"id": t, "ok": ok, "detail": msg}})

print(json.dumps({{"ok": True, "results": results}}, ensure_ascii=False))
"""
        code, out, err = run_cloud_ssh("python3 -", stdin_text=remote_py, timeout=35)
        if code != 0:
            raise RuntimeError((err or out or f"云端清理失败 (exit={code})").strip())
        clean_res = json.loads(out.strip().splitlines()[-1])
        after = self.inspect_cloud_storage()
        after_avail_mb = round(after["disk"]["avail_gb"] * 1024, 1)
        freed_mb = max(0.0, round(before["total_cleanable_mb"] - after["total_cleanable_mb"], 2))
        disk_delta_mb = max(0.0, round(after_avail_mb - before_avail_mb, 1))
        self.poll_cloud_once()
        return {
            "ok": True,
            "freed_mb": max(freed_mb, disk_delta_mb),
            "results": clean_res.get("results", []),
            "storage": after,
            "message": f"安全清理完成，释放约 {max(freed_mb, disk_delta_mb):.1f} MB 云端空间",
        }

    def get_container_logs(self, target: str = "astrbot", tail: int = 120) -> dict[str, Any]:
        if not server_cfg.is_configured():
            raise RuntimeError("请先绑定云服务器")
        tail = max(20, min(500, int(tail)))
        container = self._require_astrbot_container() if target == "astrbot" else server_cfg.get_napcat_container()
        code, out, err = run_cloud_ssh(f"docker logs --tail {tail} {container} 2>&1", timeout=15)
        if code != 0:
            raise RuntimeError((err or out or f"拉取日志失败 (exit={code})").strip())
        return {"ok": True, "container": container, "lines": out.splitlines()[-tail:]}

    def get_napcat_webui_token(self) -> dict[str, Any]:
        if not server_cfg.is_configured():
            raise RuntimeError("请先绑定云服务器")
        napcat_c = server_cfg.get_napcat_container()
        remote_py = f"""
import json, subprocess
out = subprocess.run("docker exec {napcat_c} cat /app/napcat/config/webui.json 2>/dev/null", shell=True, capture_output=True, text=True).stdout.strip()
if out:
    d = json.loads(out)
    print(json.dumps({{"ok": True, "token": d.get("token", ""), "port": d.get("port", 6099)}}, ensure_ascii=False))
else:
    print(json.dumps({{"ok": False, "token": "", "port": 6099}}))
"""
        code, out, err = run_cloud_ssh("python3 -", stdin_text=remote_py, timeout=12)
        if code != 0:
            raise RuntimeError((err or out or "读取 NapCat Token 失败").strip())
        return json.loads(out.strip().splitlines()[-1])


telemetry_svc = TelemetryService()
