"""Dynamic cloud server binding & first-run onboarding configuration manager.

- Stores user-specific server credentials/endpoints strictly in `studio_data/server_config.json` (gitignored).
- Zero personal IP, SSH alias, or Docker container names are hardcoded in source code.
- Local existing installations with `tunnel_config.ini` are auto-imported seamlessly (no re-initialization needed).
- Fresh clones start unconfigured (`configured: false`) and guide users through binding their own server in UI.
"""

import json
import os
import re
import subprocess
import threading
from typing import Any

from .paths import ROOT_DIR, RVC_PORT, SERVER_CONFIG_PATH, TTS_PORT, TUNNEL_CFG_PATH
from .ws_hub import ws_hub

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_PLACEHOLDER_HOSTS = {"", "your_server_ip", "your-server-ip", "1.2.3.4", "example.com", "server_ip"}

DEFAULT_SERVER_CONFIG: dict[str, Any] = {
    "configured": False,
    "skipped_setup": False,
    "server_name": "云端 Bot 服务器",
    "ssh_host": "",
    "ssh_alias": "",
    "ssh_user": "root",
    "ssh_port": 22,
    "ssh_key_path": "",
    "remote_bind": "172.17.0.1",
    "tts_port": TTS_PORT,
    "rvc_port": RVC_PORT,
    "astrbot_container": "",
    "napcat_container": "napcat",
    "astrbot_remote_port": 6185,
    "napcat_remote_port": 6099,
    "astrbot_local_port": 16185,
    "napcat_local_port": 16099,
    "forward_webuis": True,
    "webui_mode": "tunnel",  # "tunnel" (127.0.0.1:16185/16099) or "direct" (http://<host>:6185/6099)
    "astrbot_direct_url": "",
    "napcat_direct_url": "",
    "astrbot_data_dir": "/AstrBot/data",
}


def _read_tunnel_ini(path: str = TUNNEL_CFG_PATH) -> dict[str, str]:
    cfg: dict[str, str] = {}
    if not os.path.isfile(path):
        return cfg
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for line in f:
                t = line.strip()
                if not t or t.startswith("#") or "=" not in t:
                    continue
                k, v = t.split("=", 1)
                cfg[k.strip()] = v.strip()
    except Exception:
        pass
    return cfg


def _find_matching_ssh_alias(host: str) -> str:
    """Scan user's ~/.ssh/config for a Host alias matching HostName == host."""
    if not host:
        return ""
    ssh_cfg = os.path.expanduser(r"~\.ssh\config")
    if not os.path.isfile(ssh_cfg):
        return ""
    try:
        cur_hosts: list[str] = []
        for raw in open(ssh_cfg, "r", encoding="utf-8", errors="ignore"):
            ln = raw.strip()
            if not ln or ln.startswith("#"):
                continue
            low = ln.lower()
            if low.startswith("host "):
                cur_hosts = [h for h in ln.split()[1:] if "*" not in h and "?" not in h]
            elif low.startswith("hostname "):
                hn = ln.split(None, 1)[1].strip()
                if hn == host and cur_hosts:
                    # Prefer a non-IP alias if present
                    for h in cur_hosts:
                        if h != host:
                            return h
                    return cur_hosts[0]
    except Exception:
        pass
    return ""


def _parse_int(val: Any, default: int) -> int:
    try:
        return int(str(val).strip())
    except Exception:
        return default


class ServerConfigManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cfg = self._load_or_bootstrap()

    def _load_or_bootstrap(self) -> dict[str, Any]:
        if os.path.isfile(SERVER_CONFIG_PATH):
            try:
                raw = json.load(open(SERVER_CONFIG_PATH, "r", encoding="utf-8"))
                if isinstance(raw, dict):
                    merged = dict(DEFAULT_SERVER_CONFIG)
                    merged.update(raw)
                    return merged
            except Exception:
                pass

        # Auto-bootstrap seamlessly from existing local tunnel_config.ini (no re-init for existing setups)
        merged = dict(DEFAULT_SERVER_CONFIG)
        ini = _read_tunnel_ini(TUNNEL_CFG_PATH)
        host = (ini.get("SERVER_HOST") or "").strip()
        if host and host.lower() not in _PLACEHOLDER_HOSTS:
            merged["configured"] = True
            merged["ssh_host"] = host
            merged["ssh_user"] = (ini.get("SERVER_USER") or "root").strip() or "root"
            merged["ssh_port"] = _parse_int(ini.get("SERVER_PORT"), 22)
            merged["remote_bind"] = (ini.get("REMOTE_BIND") or "172.17.0.1").strip() or "172.17.0.1"
            merged["tts_port"] = _parse_int(ini.get("TTS_PORT"), TTS_PORT)
            merged["rvc_port"] = _parse_int(ini.get("RVC_PORT"), RVC_PORT)
            key_path = (ini.get("SSH_KEY") or "").strip()
            if not key_path:
                # Check common local keys if SSH_KEY not explicitly set
                ssh_dir = os.path.expanduser(r"~\.ssh")
                if os.path.isdir(ssh_dir):
                    for cand in ("voice_studio_ed25519", "id_ed25519", "id_rsa"):
                        p = os.path.join(ssh_dir, cand)
                        if os.path.isfile(p):
                            key_path = p
                            break
            merged["ssh_key_path"] = key_path
            merged["ssh_alias"] = _find_matching_ssh_alias(host)
            merged["astrbot_direct_url"] = f"http://{host}:6185"
            merged["napcat_direct_url"] = f"http://{host}:6099/webui/"
            self._save_file(merged)
        return merged

    def _save_file(self, cfg: dict[str, Any]) -> None:
        os.makedirs(os.path.dirname(SERVER_CONFIG_PATH), exist_ok=True)
        tmp = SERVER_CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SERVER_CONFIG_PATH)

    def _sync_tunnel_ini(self, cfg: dict[str, Any]) -> None:
        host = (cfg.get("ssh_host") or "").strip()
        if not host:
            return
        lines = [
            "# Auto-managed by Voice Studio Server Binding",
            f"SERVER_HOST={host}",
            f"SERVER_USER={cfg.get('ssh_user') or 'root'}",
            f"SERVER_PORT={cfg.get('ssh_port') or 22}",
            f"REMOTE_BIND={cfg.get('remote_bind') or '172.17.0.1'}",
            f"TTS_PORT={cfg.get('tts_port') or TTS_PORT}",
            f"RVC_PORT={cfg.get('rvc_port') or RVC_PORT}",
        ]
        key_p = (cfg.get("ssh_key_path") or "").strip()
        if key_p:
            lines.append(f"SSH_KEY={key_p}")
        tmp = TUNNEL_CFG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, TUNNEL_CFG_PATH)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._cfg)

    def is_configured(self) -> bool:
        with self._lock:
            host = (self._cfg.get("ssh_host") or "").strip()
            alias = (self._cfg.get("ssh_alias") or "").strip()
            return bool(self._cfg.get("configured") and (host or alias) and host.lower() not in _PLACEHOLDER_HOSTS)

    def save(self, updates: dict[str, Any], sync_ini: bool = True) -> dict[str, Any]:
        with self._lock:
            merged = dict(self._cfg)
            for k in DEFAULT_SERVER_CONFIG:
                if k in updates and updates[k] is not None:
                    merged[k] = updates[k]
            merged["ssh_host"] = str(merged.get("ssh_host") or "").strip()
            merged["ssh_alias"] = str(merged.get("ssh_alias") or "").strip()
            merged["ssh_user"] = str(merged.get("ssh_user") or "root").strip() or "root"
            merged["ssh_port"] = _parse_int(merged.get("ssh_port"), 22)
            merged["tts_port"] = _parse_int(merged.get("tts_port"), TTS_PORT)
            merged["rvc_port"] = _parse_int(merged.get("rvc_port"), RVC_PORT)
            merged["astrbot_remote_port"] = _parse_int(merged.get("astrbot_remote_port"), 6185)
            merged["napcat_remote_port"] = _parse_int(merged.get("napcat_remote_port"), 6099)
            merged["astrbot_local_port"] = _parse_int(merged.get("astrbot_local_port"), 16185)
            merged["napcat_local_port"] = _parse_int(merged.get("napcat_local_port"), 16099)
            if merged["ssh_host"] and merged["ssh_host"].lower() not in _PLACEHOLDER_HOSTS:
                merged["configured"] = True
                if not merged.get("astrbot_direct_url"):
                    merged["astrbot_direct_url"] = f"http://{merged['ssh_host']}:{merged['astrbot_remote_port']}"
                if not merged.get("napcat_direct_url"):
                    merged["napcat_direct_url"] = f"http://{merged['ssh_host']}:{merged['napcat_remote_port']}/webui/"
            elif updates.get("configured") is False:
                merged["configured"] = False
            self._cfg = merged
            self._save_file(merged)
            if sync_ini and merged.get("configured"):
                try:
                    self._sync_tunnel_ini(merged)
                except Exception:
                    pass
        ws_hub.broadcast_threadsafe("server_config", self.get_public())
        return self.get_public()

    def get_public(self) -> dict[str, Any]:
        cfg = self.get()
        cfg["is_configured"] = self.is_configured()
        # Resolve effective URLs for AstrBot & NapCat portals
        if cfg.get("webui_mode") == "direct":
            a_url = cfg.get("astrbot_direct_url") or (
                f"http://{cfg['ssh_host']}:{cfg['astrbot_remote_port']}" if cfg.get("ssh_host") else ""
            )
            n_url = cfg.get("napcat_direct_url") or (
                f"http://{cfg['ssh_host']}:{cfg['napcat_remote_port']}/webui/" if cfg.get("ssh_host") else ""
            )
        else:
            a_url = f"http://127.0.0.1:{cfg.get('astrbot_local_port', 16185)}/"
            n_url = f"http://127.0.0.1:{cfg.get('napcat_local_port', 16099)}/webui/"
        cfg["effective_astrbot_url"] = a_url
        cfg["effective_napcat_url"] = n_url
        return cfg

    def build_ssh_base_cmd(self, timeout: int = 6, override: dict[str, Any] | None = None) -> list[str]:
        cfg = dict(self.get())
        if override:
            cfg.update({k: v for k, v in override.items() if v is not None})
        host = (cfg.get("ssh_host") or "").strip()
        alias = (cfg.get("ssh_alias") or "").strip()
        user = (cfg.get("ssh_user") or "root").strip() or "root"
        port = str(_parse_int(cfg.get("ssh_port"), 22))
        key = (cfg.get("ssh_key_path") or "").strip()

        if not host and not alias:
            raise RuntimeError("尚未绑定云服务器，请先在「Bot 面板与云端 → 服务器绑定」中配置 SSH 信息")

        # Use ~/.ssh/config alias when configured and no explicit override host differs
        if alias and (not override or not override.get("ssh_host")):
            return [
                "ssh",
                "-o", "BatchMode=yes",
                "-o", f"ConnectTimeout={timeout}",
                "-o", "StrictHostKeyChecking=accept-new",
                alias,
            ]

        cmd = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", f"ConnectTimeout={timeout}",
            "-o", "StrictHostKeyChecking=accept-new",
            "-p", port,
        ]
        if key and os.path.isfile(key):
            cmd.extend(["-i", key, "-o", "IdentitiesOnly=yes"])
        cmd.append(f"{user}@{host}")
        return cmd

    def run_ssh(
        self,
        remote_cmd: str,
        stdin_text: str | None = None,
        timeout: int = 18,
        override: dict[str, Any] | None = None,
    ) -> tuple[int, str, str]:
        cmd = self.build_ssh_base_cmd(timeout=min(timeout, 8), override=override) + [remote_cmd]
        res = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return res.returncode, res.stdout, res.stderr

    def generate_ssh_key(self, key_name: str = "voice_studio_ed25519") -> dict[str, Any]:
        safe_name = re.sub(r"[^0-9A-Za-z_\-]+", "_", key_name).strip("_") or "voice_studio_ed25519"
        ssh_dir = os.path.expanduser(r"~\.ssh")
        os.makedirs(ssh_dir, exist_ok=True)
        priv_path = os.path.join(ssh_dir, safe_name)
        pub_path = priv_path + ".pub"
        created = False
        if not os.path.isfile(priv_path):
            res = subprocess.run(
                ["ssh-keygen", "-t", "ed25519", "-f", priv_path, "-N", "", "-C", "voice-studio-bot"],
                capture_output=True,
                text=True,
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
            )
            if res.returncode != 0:
                raise RuntimeError(res.stderr or res.stdout or "ssh-keygen 失败")
            created = True
        pub_key = open(pub_path, "r", encoding="utf-8").read().strip() if os.path.isfile(pub_path) else ""
        install_cmd = (
            f'mkdir -p ~/.ssh && chmod 700 ~/.ssh && '
            f'grep -qF "{pub_key}" ~/.ssh/authorized_keys 2>/dev/null || '
            f'echo "{pub_key}" >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys'
        )
        return {
            "ok": True,
            "created": created,
            "key_path": priv_path,
            "pub_key": pub_key,
            "install_cmd": install_cmd,
        }

    def test_and_discover(self, override: dict[str, Any] | None = None) -> dict[str, Any]:
        probe = r"""
import json, re, subprocess
def sh(c):
    return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=8).stdout.strip()
out = {"ok": True}
out["hostname"] = sh("hostname")
# docker0 IP
ip_out = sh("ip -4 addr show docker0 2>/dev/null")
m = re.search(r"inet\s+([0-9.]+)", ip_out)
out["docker0_ip"] = m.group(1) if m else "172.17.0.1"
# containers
ps = sh("docker ps -a --format '{{.Names}}||{{.Status}}||{{.Ports}}'")
containers = []
astrbot_guess, napcat_guess = "", ""
for ln in ps.splitlines():
    if "||" not in ln:
        continue
    parts = ln.split("||")
    name = parts[0].strip()
    status = parts[1].strip() if len(parts) > 1 else ""
    ports = parts[2].strip() if len(parts) > 2 else ""
    containers.append({"name": name, "running": status.startswith("Up"), "status": status, "ports": ports})
    low = name.lower()
    if not astrbot_guess and "astrbot" in low:
        astrbot_guess = name
    if not napcat_guess and "napcat" in low:
        napcat_guess = name
out["containers"] = containers
out["astrbot_guess"] = astrbot_guess
out["napcat_guess"] = napcat_guess
# Check GatewayPorts
sshd = sh("grep -E '^GatewayPorts' /etc/ssh/sshd_config 2>/dev/null | tail -n 1")
out["gateway_ports"] = sshd or "未配置（建议开启 GatewayPorts clientspecified）"
print(json.dumps(out, ensure_ascii=False))
"""
        code, out, err = self.run_ssh("python3 -", stdin_text=probe, timeout=14, override=override)
        if code != 0:
            raise RuntimeError((err or out or f"SSH 连接失败 (exit={code})").strip())
        data = json.loads(out.strip().splitlines()[-1])
        # Auto-save detected container names if current config has empty container name
        if not override:
            cur = self.get()
            updates: dict[str, Any] = {}
            if not cur.get("astrbot_container") and data.get("astrbot_guess"):
                updates["astrbot_container"] = data["astrbot_guess"]
            if not cur.get("napcat_container") and data.get("napcat_guess"):
                updates["napcat_container"] = data["napcat_guess"]
            if updates:
                self.save(updates, sync_ini=False)
        return data

    def get_astrbot_container(self) -> str:
        return (self.get().get("astrbot_container") or "").strip()

    def get_napcat_container(self) -> str:
        return (self.get().get("napcat_container") or "napcat").strip()


server_cfg = ServerConfigManager()
