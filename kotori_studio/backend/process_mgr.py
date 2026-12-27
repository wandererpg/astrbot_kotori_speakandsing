"""Unified local process supervisor for TTS (9880), RVC (7860), Bidirectional SSH Tunnel, and optional WebUIs."""

from collections import deque
import os
import socket
import subprocess
import threading
import time
import urllib.request
from typing import Any
import psutil

from .paths import (
    GSV_DIR,
    GSV_ENV_DIR,
    GSV_PYTHON,
    ROOT_DIR,
    RVC_PORT,
    SCRIPTS_DIR,
    TTS_PORT,
)
from .server_config import server_cfg
from .ws_hub import ws_hub

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _find_listening_pid(port: int) -> int | None:
    try:
        for conn in psutil.net_connections(kind="tcp"):
            if conn.status == psutil.CONN_LISTEN and conn.laddr and conn.laddr.port == port:
                return conn.pid
    except Exception:
        pass
    return None


def _is_local_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _find_external_tunnel_pid(host: str, alias: str = "") -> int | None:
    targets = [t for t in (host, alias) if t]
    if not targets:
        return None
    try:
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            name = (proc.info.get("name") or "").lower()
            if "ssh" not in name:
                continue
            cmd = " ".join(proc.info.get("cmdline") or [])
            if any(t in cmd for t in targets) and ("9880" in cmd or "7860" in cmd):
                return proc.info["pid"]
    except Exception:
        pass
    return None


def _kill_tree(pid: int) -> None:
    try:
        parent = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return
    children = parent.children(recursive=True)
    for ch in children:
        try:
            ch.terminate()
        except Exception:
            pass
    try:
        parent.terminate()
    except Exception:
        pass
    _, alive = psutil.wait_procs(children + [parent], timeout=4)
    for p in alive:
        try:
            p.kill()
        except Exception:
            pass


def _http_probe(url: str, timeout: float = 1.8) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


class ManagedService:
    def __init__(self, key: str, label: str, port: int | None, health_url: str | None) -> None:
        self.key = key
        self.label = label
        self.port = port
        self.health_url = health_url
        self.proc: subprocess.Popen | None = None
        self.logs: deque[dict[str, Any]] = deque(maxlen=1000)
        self.started_at: float | None = None
        self.stop_requested = False
        self.watchdog_thread: threading.Thread | None = None
        self.lock = threading.RLock()

    def append_log(self, line: str, level: str = "info") -> None:
        entry = {
            "ts": time.strftime("%H:%M:%S"),
            "service": self.key,
            "level": level,
            "text": line.rstrip("\r\n"),
        }
        self.logs.append(entry)
        ws_hub.broadcast_threadsafe("log", entry)


class ProcessManager:
    def __init__(self) -> None:
        self.services: dict[str, ManagedService] = {
            "tts_9880": ManagedService("tts_9880", "角色语音 TTS (9880)", TTS_PORT, f"http://127.0.0.1:{TTS_PORT}/health"),
            "rvc_7860": ManagedService("rvc_7860", "翻唱引擎 RVC (7860)", RVC_PORT, f"http://127.0.0.1:{RVC_PORT}/config"),
            "ssh_tunnel": ManagedService("ssh_tunnel", "免密 SSH 双向隧道", None, None),
            "gsv_webui": ManagedService("gsv_webui", "GPT-SoVITS 训练 WebUI (9874)", 9874, "http://127.0.0.1:9874/"),
        }

    def _build_launch_spec(self, key: str) -> tuple[list[str], str, dict[str, str]]:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        gsv_path = f"{GSV_ENV_DIR};{GSV_ENV_DIR}\\Scripts;{GSV_ENV_DIR}\\Library\\bin;" + env.get("PATH", "")

        if key == "tts_9880":
            env["PATH"] = gsv_path
            cmd = [
                GSV_PYTHON,
                os.path.join(SCRIPTS_DIR, "run_kotori_tts_api.py"),
                "-a", "127.0.0.1",
                "-p", str(TTS_PORT),
            ]
            return cmd, GSV_DIR, env

        if key == "rvc_7860":
            env["PATH"] = gsv_path
            cmd = [GSV_PYTHON, os.path.join(SCRIPTS_DIR, "run_kotori_rvc_api.py")]
            return cmd, ROOT_DIR, env

        if key == "gsv_webui":
            env["PATH"] = gsv_path
            cmd = [GSV_PYTHON, os.path.join(GSV_DIR, "webui.py"), "zh_CN"]
            return cmd, GSV_DIR, env

        if key == "ssh_tunnel":
            cfg = server_cfg.get()
            if not server_cfg.is_configured():
                raise RuntimeError("尚未绑定云服务器，请先到「Bot 面板与云端 → 服务器绑定」完成配置")
            host = (cfg.get("ssh_host") or "").strip()
            alias = (cfg.get("ssh_alias") or "").strip()
            user = (cfg.get("ssh_user") or "root").strip() or "root"
            port = str(cfg.get("ssh_port") or 22)
            bind = (cfg.get("remote_bind") or "172.17.0.1").strip() or "172.17.0.1"
            tts_p = str(cfg.get("tts_port") or TTS_PORT)
            rvc_p = str(cfg.get("rvc_port") or RVC_PORT)
            ssh_key = (cfg.get("ssh_key_path") or "").strip()

            cmd = [
                "ssh",
                "-N",
                "-o", "BatchMode=yes",
                "-o", "ServerAliveInterval=20",
                "-o", "ServerAliveCountMax=3",
                "-o", "ExitOnForwardFailure=yes",
                "-o", "TCPKeepAlive=yes",
                "-o", "StrictHostKeyChecking=accept-new",
                "-R", f"{bind}:{tts_p}:127.0.0.1:{tts_p}",
                "-R", f"{bind}:{rvc_p}:127.0.0.1:{rvc_p}",
            ]

            # Local-forward AstrBot & NapCat WebUIs securely through the encrypted SSH tunnel
            if cfg.get("forward_webuis", True):
                a_loc = int(cfg.get("astrbot_local_port") or 16185)
                a_rem = int(cfg.get("astrbot_remote_port") or 6185)
                n_loc = int(cfg.get("napcat_local_port") or 16099)
                n_rem = int(cfg.get("napcat_remote_port") or 6099)
                if _is_local_port_free(a_loc):
                    cmd.extend(["-L", f"127.0.0.1:{a_loc}:127.0.0.1:{a_rem}"])
                if _is_local_port_free(n_loc):
                    cmd.extend(["-L", f"127.0.0.1:{n_loc}:127.0.0.1:{n_rem}"])

            if alias and not host:
                cmd.append(alias)
            else:
                cmd.extend(["-p", port])
                if ssh_key and os.path.isfile(ssh_key):
                    cmd.extend(["-i", ssh_key, "-o", "IdentitiesOnly=yes"])
                cmd.append(f"{user}@{host}")
            return cmd, ROOT_DIR, env

        raise ValueError(f"Unknown service: {key}")

    def _pipe_reader(self, svc: ManagedService, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.rstrip("\r\n")
                if not line:
                    continue
                low = line.lower()
                lvl = "error" if ("error" in low or "traceback" in low or "failed" in low) else (
                    "warn" if "warning" in low else "info"
                )
                svc.append_log(line, lvl)
        except Exception:
            pass
        code = proc.wait()
        svc.append_log(f"进程已退出 (exit_code={code})", "warn" if code != 0 else "info")
        self.broadcast_status()

    def _run_ssh_watchdog(self, svc: ManagedService) -> None:
        while not svc.stop_requested:
            try:
                cmd, cwd, env = self._build_launch_spec("ssh_tunnel")
                svc.append_log(f"正在建立免密 SSH 双向隧道 (TTS/RVC + WebUI) -> {cmd[-1]} ...")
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
                with svc.lock:
                    svc.proc = proc
                    svc.started_at = time.time()
                self.broadcast_status()
                assert proc.stdout is not None
                for line in proc.stdout:
                    if line.strip():
                        svc.append_log(line.strip(), "warn")
                code = proc.wait()
                if svc.stop_requested:
                    svc.append_log("SSH 隧道已手动停止")
                    break
                svc.append_log(f"SSH 隧道断开 (code={code})，5 秒后自动免密重连...", "warn")
                self.broadcast_status()
                for _ in range(10):
                    if svc.stop_requested:
                        break
                    time.sleep(0.5)
            except Exception as exc:
                svc.append_log(f"SSH 隧道启动失败: {exc}", "error")
                break
        with svc.lock:
            svc.proc = None
            svc.started_at = None
        self.broadcast_status()

    def start(self, key: str) -> dict[str, Any]:
        svc = self.services[key]
        with svc.lock:
            st = self.get_service_status(key)
            if st["state"] in ("running", "starting", "external"):
                return st

            svc.stop_requested = False
            if key == "ssh_tunnel":
                t = threading.Thread(target=self._run_ssh_watchdog, args=(svc,), daemon=True)
                svc.watchdog_thread = t
                t.start()
                time.sleep(0.4)
                return self.get_service_status(key)

            cmd, cwd, env = self._build_launch_spec(key)
            svc.append_log(f"正在启动 {svc.label} ...")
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
            svc.proc = proc
            svc.started_at = time.time()
            threading.Thread(target=self._pipe_reader, args=(svc, proc), daemon=True).start()
        self.broadcast_status()
        return self.get_service_status(key)

    def stop(self, key: str) -> dict[str, Any]:
        svc = self.services[key]
        with svc.lock:
            svc.stop_requested = True
            pid_to_kill: int | None = None
            if svc.proc is not None and svc.proc.poll() is None:
                pid_to_kill = svc.proc.pid
            elif svc.port is not None:
                pid_to_kill = _find_listening_pid(svc.port)
            elif key == "ssh_tunnel":
                cfg = server_cfg.get()
                pid_to_kill = _find_external_tunnel_pid(cfg.get("ssh_host", ""), cfg.get("ssh_alias", ""))

            if pid_to_kill:
                svc.append_log(f"正在停止 {svc.label} (PID={pid_to_kill}) ...")
                _kill_tree(pid_to_kill)
            svc.proc = None
            svc.started_at = None
        self.broadcast_status()
        return self.get_service_status(key)

    def restart(self, key: str) -> dict[str, Any]:
        self.stop(key)
        time.sleep(0.8)
        return self.start(key)

    def start_core_all(self) -> dict[str, Any]:
        keys = ["tts_9880", "rvc_7860"]
        if server_cfg.is_configured():
            keys.append("ssh_tunnel")
        for k in keys:
            try:
                self.start(k)
            except Exception as exc:
                self.services[k].append_log(f"启动异常: {exc}", "error")
        return self.get_all_status()

    def stop_core_all(self) -> dict[str, Any]:
        for k in ("ssh_tunnel", "rvc_7860", "tts_9880"):
            self.stop(k)
        return self.get_all_status()

    def get_service_status(self, key: str) -> dict[str, Any]:
        svc = self.services[key]
        managed_alive = svc.proc is not None and svc.proc.poll() is None
        pid: int | None = svc.proc.pid if managed_alive else None
        external = False

        if not managed_alive:
            if svc.port is not None:
                ext_pid = _find_listening_pid(svc.port)
                if ext_pid:
                    pid = ext_pid
                    external = True
            elif key == "ssh_tunnel":
                cfg = server_cfg.get()
                ext_pid = _find_external_tunnel_pid(cfg.get("ssh_host", ""), cfg.get("ssh_alias", ""))
                if ext_pid:
                    pid = ext_pid
                    external = True

        healthy = False
        if pid is not None:
            if svc.health_url:
                healthy = _http_probe(svc.health_url, timeout=1.2)
            else:
                healthy = True

        if pid is None:
            state = "stopped"
        elif external:
            state = "external" if healthy else "starting"
        else:
            state = "running" if healthy else "starting"

        uptime = int(time.time() - svc.started_at) if (managed_alive and svc.started_at) else None
        extra: dict[str, Any] = {}
        if key == "ssh_tunnel":
            cfg = server_cfg.get()
            extra["astrbot_tunnel_up"] = _find_listening_pid(int(cfg.get("astrbot_local_port") or 16185)) is not None
            extra["napcat_tunnel_up"] = _find_listening_pid(int(cfg.get("napcat_local_port") or 16099)) is not None

        return {
            "key": svc.key,
            "label": svc.label,
            "port": svc.port,
            "state": state,
            "healthy": healthy,
            "managed": managed_alive,
            "external": external,
            "pid": pid,
            "uptime_sec": uptime,
            **extra,
        }

    def get_all_status(self) -> dict[str, dict[str, Any]]:
        return {k: self.get_service_status(k) for k in self.services}

    def get_logs(self, key: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if key and key in self.services:
            return list(self.services[key].logs)[-limit:]
        merged: list[dict[str, Any]] = []
        for svc in self.services.values():
            merged.extend(svc.logs)
        merged.sort(key=lambda x: x["ts"])
        return merged[-limit:]

    def broadcast_status(self) -> None:
        ws_hub.broadcast_threadsafe("service_status", self.get_all_status())


proc_mgr = ProcessManager()
