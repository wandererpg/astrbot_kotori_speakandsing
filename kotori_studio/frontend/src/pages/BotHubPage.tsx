import React, { useEffect, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Copy,
  ExternalLink,
  HardDrive,
  KeyRound,
  Link2,
  Play,
  RefreshCw,
  RotateCcw,
  Server,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
} from "lucide-react";
import {
  apiFetch,
  apiPost,
  CloudStorageReport,
  CloudTelemetry,
  ServerConfig,
  ServiceStatus,
} from "../api";

export type BotHubSubTab = "astrbot" | "napcat" | "cleanup" | "server";

interface Props {
  initialSubTab?: BotHubSubTab;
  serverConfig: ServerConfig | null;
  cloudTel: CloudTelemetry | null;
  sshService?: ServiceStatus;
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

export const BotHubPage: React.FC<Props> = ({
  initialSubTab = "astrbot",
  serverConfig,
  cloudTel,
  sshService,
  onNotify,
}) => {
  const [subTab, setSubTab] = useState<BotHubSubTab>(initialSubTab);
  const [iframeKey, setIframeKey] = useState(0);
  const [portalMode, setPortalMode] = useState<"tunnel" | "direct">(
    serverConfig?.webui_mode || "tunnel"
  );
  const [busy, setBusy] = useState<string | null>(null);

  // Storage & Logs state
  const [storage, setStorage] = useState<CloudStorageReport | null>(null);
  const [selectedClean, setSelectedClean] = useState<Record<string, boolean>>({});
  const [logTarget, setLogTarget] = useState<"astrbot" | "napcat">("astrbot");
  const [cloudLogs, setCloudLogs] = useState<string[]>([]);
  const [logsLoading, setLogsLoading] = useState(false);

  // Server binding form state
  const [form, setForm] = useState<Partial<ServerConfig>>({});
  const [genKeyInfo, setGenKeyInfo] = useState<{
    key_path: string;
    pub_key: string;
    install_cmd: string;
  } | null>(null);
  const [discoverRes, setDiscoverRes] = useState<any>(null);

  useEffect(() => {
    setSubTab(initialSubTab);
  }, [initialSubTab]);

  useEffect(() => {
    if (serverConfig) {
      setPortalMode(serverConfig.webui_mode || "tunnel");
      setForm({
        server_name: serverConfig.server_name,
        ssh_host: serverConfig.ssh_host,
        ssh_alias: serverConfig.ssh_alias,
        ssh_user: serverConfig.ssh_user,
        ssh_port: serverConfig.ssh_port,
        ssh_key_path: serverConfig.ssh_key_path,
        remote_bind: serverConfig.remote_bind,
        astrbot_container: serverConfig.astrbot_container,
        napcat_container: serverConfig.napcat_container,
        astrbot_remote_port: serverConfig.astrbot_remote_port,
        napcat_remote_port: serverConfig.napcat_remote_port,
        astrbot_local_port: serverConfig.astrbot_local_port,
        napcat_local_port: serverConfig.napcat_local_port,
        forward_webuis: serverConfig.forward_webuis,
        webui_mode: serverConfig.webui_mode,
        astrbot_direct_url: serverConfig.astrbot_direct_url,
        napcat_direct_url: serverConfig.napcat_direct_url,
        astrbot_data_dir: serverConfig.astrbot_data_dir,
      });
      if (!serverConfig.is_configured && subTab !== "server") {
        setSubTab("server");
      }
    }
  }, [serverConfig]);

  const isConfigured = !!serverConfig?.is_configured;
  const tunnelUp = !!sshService?.healthy;
  const astrbotTunnelUp = !!sshService?.astrbot_tunnel_up;
  const napcatTunnelUp = !!sshService?.napcat_tunnel_up;

  const astrbotUrl =
    portalMode === "direct"
      ? serverConfig?.astrbot_direct_url ||
        (serverConfig?.ssh_host
          ? `http://${serverConfig.ssh_host}:${serverConfig.astrbot_remote_port || 6185}/`
          : "")
      : `http://127.0.0.1:${serverConfig?.astrbot_local_port || 16185}/`;

  const napcatUrl =
    portalMode === "direct"
      ? serverConfig?.napcat_direct_url ||
        (serverConfig?.ssh_host
          ? `http://${serverConfig.ssh_host}:${serverConfig.napcat_remote_port || 6099}/webui/`
          : "")
      : `http://127.0.0.1:${serverConfig?.napcat_local_port || 16099}/webui/`;

  const copyText = async (txt: string, label: string) => {
    try {
      await navigator.clipboard.writeText(txt);
      onNotify(`已复制${label}`, "ok");
    } catch {
      onNotify("复制失败，请手动选中复制", "err");
    }
  };

  const scanStorage = async () => {
    setBusy("scan");
    try {
      const rep: CloudStorageReport = await apiFetch("/api/cloud/storage");
      setStorage(rep);
      const initSel: Record<string, boolean> = {};
      for (const it of rep.items) {
        initSel[it.id] = it.default_checked && it.size_mb > 0;
      }
      setSelectedClean(initSel);
      onNotify(`扫描完成：共发现 ${rep.total_cleanable_mb} MB 可安全清理内容`, "ok");
    } catch (e: any) {
      onNotify(`扫描云端存储失败: ${e.message}`, "err");
    } finally {
      setBusy(null);
    }
  };

  const runCleanup = async () => {
    const targets = Object.entries(selectedClean)
      .filter(([, v]) => v)
      .map(([k]) => k);
    if (!targets.length) {
      onNotify("请先勾选需要清理的条目", "err");
      return;
    }
    setBusy("clean");
    try {
      const res = await apiPost("/api/cloud/cleanup", { targets });
      if (res.storage) setStorage(res.storage);
      onNotify(res.message || "云端清理完成", "ok");
    } catch (e: any) {
      onNotify(`清理失败: ${e.message}`, "err");
    } finally {
      setBusy(null);
    }
  };

  const fetchCloudLogs = async (target: "astrbot" | "napcat") => {
    setLogTarget(target);
    setLogsLoading(true);
    try {
      const res = await apiFetch(`/api/cloud/logs?target=${target}&tail=120`);
      setCloudLogs(res.lines || []);
    } catch (e: any) {
      onNotify(`读取容器日志失败: ${e.message}`, "err");
    } finally {
      setLogsLoading(false);
    }
  };

  useEffect(() => {
    if (subTab === "cleanup" && isConfigured && !storage) {
      scanStorage();
    }
  }, [subTab, isConfigured]);

  const restartContainer = async (kind: "restart_astrbot" | "restart_napcat") => {
    setBusy(kind);
    try {
      const res = await apiPost("/api/telemetry/cloud/action", { action: kind });
      onNotify(res.message, "ok");
      window.setTimeout(() => setIframeKey((k) => k + 1), 3500);
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const startTunnel = async () => {
    setBusy("tunnel");
    try {
      await apiPost("/api/services/ssh_tunnel/restart");
      onNotify("正在建立 SSH 双向隧道（含 WebUI 安全通道），2 秒后自动刷新画面", "ok");
      window.setTimeout(() => setIframeKey((k) => k + 1), 2200);
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const fetchNapcatToken = async () => {
    setBusy("token");
    try {
      const res = await apiFetch("/api/cloud/napcat-token");
      if (res.ok && res.token) {
        await copyText(res.token, " NapCat WebUI 登录 Token");
      } else {
        onNotify("未读取到 NapCat Token，请检查 NapCat 容器配置", "err");
      }
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleGenerateKey = async () => {
    setBusy("genkey");
    try {
      const res = await apiPost("/api/server/generate-key", {
        key_name: "voice_studio_ed25519",
      });
      setGenKeyInfo(res);
      setForm((p) => ({ ...p, ssh_key_path: res.key_path }));
      onNotify(
        res.created ? "已生成全新免密 SSH 密钥对，请把下方命令粘贴到云端终端执行" : "已加载现有免密 SSH 密钥对",
        "ok"
      );
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleTestServer = async () => {
    setBusy("test");
    try {
      const res = await apiPost("/api/server/test", form);
      setDiscoverRes(res);
      setForm((p) => ({
        ...p,
        remote_bind: res.docker0_ip || p.remote_bind || "172.17.0.1",
        astrbot_container: res.astrbot_guess || p.astrbot_container || "",
        napcat_container: res.napcat_guess || p.napcat_container || "napcat",
      }));
      onNotify(
        `SSH 连接成功！探测到 ${res.containers?.length || 0} 个容器 (${res.astrbot_guess || "未匹配 AstrBot"})`,
        "ok"
      );
    } catch (e: any) {
      onNotify(`连接失败：${e.message}`, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleSaveServer = async () => {
    setBusy("save");
    try {
      await apiPost("/api/server/config", { ...form, configured: true, skipped_setup: false });
      onNotify("服务器绑定配置已保存，已同步更新 tunnel_config.ini！", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const ufwCmd = `sudo grep -q "^GatewayPorts clientspecified" /etc/ssh/sshd_config || echo "GatewayPorts clientspecified" | sudo tee -a /etc/ssh/sshd_config
sudo systemctl reload sshd || sudo systemctl reload ssh
sudo ufw allow from 172.16.0.0/12 to any port ${form.tts_port || 9880} proto tcp
sudo ufw allow from 172.16.0.0/12 to any port ${form.rvc_port || 7860} proto tcp`;

  const renderPortalFrame = (
    kind: "astrbot" | "napcat",
    title: string,
    url: string,
    running?: boolean,
    localTunnelReady?: boolean
  ) => {
    const needsTunnel = portalMode === "tunnel" && (!tunnelUp || !localTunnelReady);
    return (
      <div className="glass-card rounded-3xl overflow-hidden flex flex-col h-[calc(100vh-195px)] min-h-[560px]">
        {/* Integrated Portal Toolbar */}
        <div className="px-4 py-3 bg-white/80 border-b border-forest-900/10 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5 flex-wrap">
            <span
              className={`w-2.5 h-2.5 rounded-full ${
                running ? "bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.7)]" : "bg-slate-300"
              }`}
            />
            <span className="font-bold text-sm text-forest-950">{title}</span>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded-lg bg-forest-50 text-forest-700 border border-forest-200/80">
              {url || "未配置地址"}
            </span>
          </div>

          <div className="flex items-center gap-1.5 flex-wrap text-xs">
            <div className="inline-flex rounded-xl bg-forest-50 p-0.5 border border-forest-200/80">
              <button
                onClick={() => {
                  setPortalMode("tunnel");
                  setIframeKey((k) => k + 1);
                }}
                className={`px-2.5 py-1 rounded-lg font-medium transition-colors ${
                  portalMode === "tunnel" ? "bg-forest-600 text-white" : "text-forest-800"
                }`}
              >
                安全隧道
              </button>
              <button
                onClick={() => {
                  setPortalMode("direct");
                  setIframeKey((k) => k + 1);
                }}
                className={`px-2.5 py-1 rounded-lg font-medium transition-colors ${
                  portalMode === "direct" ? "bg-forest-600 text-white" : "text-forest-800"
                }`}
              >
                公网直连
              </button>
            </div>

            {kind === "napcat" && (
              <button
                disabled={busy !== null}
                onClick={fetchNapcatToken}
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-medium"
                title="自动从云端 NapCat 读取并复制 WebUI 登录 Token"
              >
                <KeyRound className="w-3.5 h-3.5" /> 复制登录 Token
              </button>
            )}

            <button
              onClick={() => setIframeKey((k) => k + 1)}
              className="p-1.5 rounded-xl bg-white hover:bg-forest-50 text-forest-700 border border-forest-900/10"
              title="刷新面板"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
            <button
              disabled={busy !== null}
              onClick={() => restartContainer(kind === "astrbot" ? "restart_astrbot" : "restart_napcat")}
              className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-white hover:bg-ribbon-50 text-ribbon-600 border border-ribbon-200 font-medium"
            >
              <RotateCcw className="w-3.5 h-3.5" /> 重启容器
            </button>
            {url && (
              <a
                href={url}
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-forest-600 hover:bg-forest-700 text-white font-medium"
              >
                <ExternalLink className="w-3.5 h-3.5" /> 新窗口
              </a>
            )}
          </div>
        </div>

        {/* Portal Canvas */}
        {!isConfigured ? (
          <div className="flex-1 flex flex-col items-center justify-center p-8 text-center gap-3">
            <Server className="w-10 h-10 text-forest-400" />
            <div className="text-base font-bold text-forest-900">尚未绑定云端 Bot 服务器</div>
            <p className="text-xs text-forest-700/75 max-w-md">
              完成服务器 SSH 绑定后，即可直接在此处内嵌管理您的 AstrBot 与 NapCat 控制台。
            </p>
            <button
              onClick={() => setSubTab("server")}
              className="px-4 py-2 rounded-xl bg-forest-600 text-white text-xs font-semibold"
            >
              前往绑定服务器
            </button>
          </div>
        ) : needsTunnel ? (
          <div className="flex-1 flex flex-col items-center justify-center p-8 text-center gap-3 bg-white/50">
            <Link2 className="w-10 h-10 text-forest-500" />
            <div className="text-base font-bold text-forest-900">安全隧道尚未转发 {title} 端口</div>
            <p className="text-xs text-forest-700/75 max-w-md">
              当前处于「安全隧道」模式（无需服务器公网放行 6185/6099 端口）。请点击下方一键拉起/重启 SSH 双向隧道，或切换为「公网直连」模式。
            </p>
            <div className="flex gap-2.5 pt-1">
              <button
                disabled={busy === "tunnel"}
                onClick={startTunnel}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold"
              >
                <Play className="w-3.5 h-3.5 fill-current" />
                {busy === "tunnel" ? "正在建立隧道..." : "一键启动双向隧道"}
              </button>
              <button
                onClick={() => {
                  setPortalMode("direct");
                  setIframeKey((k) => k + 1);
                }}
                className="px-4 py-2 rounded-xl bg-white hover:bg-forest-50 text-forest-800 border border-forest-200 text-xs font-semibold"
              >
                改用公网直连打开
              </button>
            </div>
          </div>
        ) : (
          <iframe
            key={`${kind}-${portalMode}-${iframeKey}`}
            src={url}
            title={title}
            className="w-full flex-1 border-0 bg-white"
            allow="clipboard-read; clipboard-write"
          />
        )}
      </div>
    );
  };

  return (
    <div className="space-y-4 animate-enter">
      {/* Sub-navigation Pill Bar */}
      <div className="glass-card rounded-2xl p-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {[
            { key: "astrbot" as const, label: "AstrBot 控制台", icon: Bot, badge: cloudTel?.astrbot?.running ? "在线" : "" },
            { key: "napcat" as const, label: "NapCat 面板", icon: Sparkles, badge: cloudTel?.napcat?.running ? "在线" : "" },
            { key: "cleanup" as const, label: "云端存储与日志清理", icon: Trash2, badge: storage ? `${storage.total_cleanable_mb}M` : "" },
            { key: "server" as const, label: "服务器绑定设置", icon: Link2, badge: isConfigured ? "已绑定" : "待配置" },
          ].map((item) => {
            const Icon = item.icon;
            const active = subTab === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setSubTab(item.key)}
                className={`flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold transition-all ${
                  active
                    ? "bg-forest-600 text-white shadow-sm"
                    : "text-forest-800 hover:bg-white/80"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{item.label}</span>
                {item.badge && (
                  <span
                    className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono ${
                      active
                        ? "bg-white/20 text-white"
                        : item.badge === "待配置"
                        ? "bg-ribbon-100 text-ribbon-600"
                        : "bg-forest-100 text-forest-700"
                    }`}
                  >
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </div>
        {isConfigured && (
          <div className="px-3 text-[11px] font-mono text-forest-700/75 hidden sm:block">
            目标容器：{serverConfig?.astrbot_container || "自动匹配"} / {serverConfig?.napcat_container || "napcat"}
          </div>
        )}
      </div>

      {/* SubTab 1: Integrated AstrBot WebUI */}
      {subTab === "astrbot" &&
        renderPortalFrame("astrbot", "AstrBot 管理后台", astrbotUrl, cloudTel?.astrbot?.running, astrbotTunnelUp)}

      {/* SubTab 2: Integrated NapCat WebUI */}
      {subTab === "napcat" &&
        renderPortalFrame("napcat", "NapCat QQ 协议面板", napcatUrl, cloudTel?.napcat?.running, napcatTunnelUp)}

      {/* SubTab 3: Cloud Storage & Logs Cleaner */}
      {subTab === "cleanup" && (
        <div className="space-y-5">
          {!isConfigured ? (
            <div className="glass-card rounded-3xl p-10 text-center space-y-3">
              <HardDrive className="w-10 h-10 mx-auto text-forest-400" />
              <div className="text-sm font-bold text-forest-900">请先绑定云服务器以扫描存储与日志</div>
              <button
                onClick={() => setSubTab("server")}
                className="px-4 py-2 rounded-xl bg-forest-600 text-white text-xs font-semibold"
              >
                前往绑定服务器
              </button>
            </div>
          ) : (
            <>
              {/* Disk Overview & Action Header */}
              <div className="glass-card rounded-3xl p-5 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="p-2.5 rounded-2xl bg-forest-100 text-forest-700">
                      <HardDrive className="w-5 h-5" />
                    </div>
                    <div>
                      <h3 className="text-base font-bold text-forest-900">云服务器磁盘空间与日志安全清理</h3>
                      <p className="text-xs text-forest-700/75">
                        每次语音/翻唱上传成功后已自动清理云端副本；此处可一键清扫历史缓存、Docker 超大日志与系统归档日志。
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      disabled={busy !== null}
                      onClick={scanStorage}
                      className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white hover:bg-forest-50 text-forest-800 border border-forest-200 text-xs font-semibold"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${busy === "scan" ? "animate-spin" : ""}`} />
                      {busy === "scan" ? "扫描中..." : "重新扫描"}
                    </button>
                    <button
                      disabled={busy !== null || !storage}
                      onClick={runCleanup}
                      className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-ribbon-500 hover:bg-ribbon-600 text-white text-xs font-semibold shadow-sm disabled:opacity-50"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      {busy === "clean" ? "正在安全清理..." : "一键安全清理选中项"}
                    </button>
                  </div>
                </div>

                {storage && (
                  <div className="space-y-2 pt-1">
                    <div className="flex justify-between text-xs font-mono">
                      <span className="text-forest-800 font-medium">
                        云端系统盘占用（可用 {storage.disk.avail_gb} GB）
                      </span>
                      <span className="font-semibold text-forest-950">
                        {storage.disk.used_gb} / {storage.disk.total_gb} GB ({storage.disk.use_pct}%) · 可安全释放约{" "}
                        <b className="text-ribbon-600">{storage.total_cleanable_mb} MB</b>
                      </span>
                    </div>
                    <div className="h-2.5 rounded-full bg-forest-100 overflow-hidden">
                      <div
                        className={`h-full rounded-full ${
                          storage.disk.use_pct > 85 ? "bg-rose-500" : "bg-gradient-to-r from-forest-400 to-forest-600"
                        }`}
                        style={{ width: `${Math.min(100, storage.disk.use_pct)}%` }}
                      />
                    </div>
                  </div>
                )}

                <div className="flex items-center gap-2 text-xs text-emerald-800 bg-emerald-50/90 border border-emerald-200 px-3.5 py-2 rounded-xl">
                  <ShieldCheck className="w-4 h-4 text-emerald-600 flex-shrink-0" />
                  <span>安全承诺：所有清理项均仅针对临时音频副本、图片缓存与滚动日志，绝不触碰 AstrBot 配置、数据库、插件代码或 NapCat QQ 登录态。</span>
                </div>

                {/* Cleanable Categories Checklist */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {(storage?.items || []).map((it) => {
                    const checked = !!selectedClean[it.id];
                    return (
                      <label
                        key={it.id}
                        className={`rounded-2xl p-3.5 border cursor-pointer transition-all flex items-start gap-3 ${
                          checked
                            ? "bg-forest-50/85 border-forest-400"
                            : "bg-white/75 border-forest-900/10 hover:bg-white"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={(e) =>
                            setSelectedClean((p) => ({ ...p, [it.id]: e.target.checked }))
                          }
                          className="mt-1 accent-forest-600 w-4 h-4"
                        />
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-bold text-forest-950">{it.label}</span>
                            <span className="font-mono text-xs font-semibold px-2 py-0.5 rounded-lg bg-white border border-forest-200 text-forest-800 whitespace-nowrap">
                              {it.size_mb >= 1 ? `${it.size_mb} MB` : `${Math.round(it.size_mb * 1024)} KB`}
                            </span>
                          </div>
                          <p className="text-[11px] text-forest-700/75 mt-1 leading-relaxed">{it.desc}</p>
                        </div>
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* Remote Container Logs Viewer */}
              <div className="glass-card rounded-3xl p-5 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Terminal className="w-4 h-4 text-forest-700" />
                    <h3 className="text-sm font-bold text-forest-900">云端容器实时日志查看</h3>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <button
                      onClick={() => fetchCloudLogs("astrbot")}
                      className={`px-3 py-1.5 rounded-xl font-medium ${
                        logTarget === "astrbot" && cloudLogs.length
                          ? "bg-forest-600 text-white"
                          : "bg-white text-forest-800 border border-forest-200"
                      }`}
                    >
                      拉取 AstrBot 日志
                    </button>
                    <button
                      onClick={() => fetchCloudLogs("napcat")}
                      className={`px-3 py-1.5 rounded-xl font-medium ${
                        logTarget === "napcat" && cloudLogs.length
                          ? "bg-forest-600 text-white"
                          : "bg-white text-forest-800 border border-forest-200"
                      }`}
                    >
                      拉取 NapCat 日志
                    </button>
                  </div>
                </div>
                <div className="h-64 overflow-y-auto rounded-2xl bg-[#16261d] text-[#d9f0e2] p-3.5 font-mono text-[11px] leading-relaxed">
                  {logsLoading ? (
                    <div className="py-16 text-center text-emerald-300/80">正在通过 SSH 拉取容器末尾 120 行日志...</div>
                  ) : cloudLogs.length === 0 ? (
                    <div className="py-16 text-center text-forest-300/60">
                      点击上方按钮即时查看 AstrBot 或 NapCat 容器运行日志
                    </div>
                  ) : (
                    cloudLogs.map((ln, idx) => (
                      <div key={idx} className="whitespace-pre-wrap break-all">
                        {ln}
                      </div>
                    ))
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* SubTab 4: Self-Service Server Binding & First-Run Onboarding */}
      {subTab === "server" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 glass-card rounded-3xl p-5 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h3 className="text-base font-bold text-forest-900">绑定您自己的 AstrBot + NapCat 云服务器</h3>
                <p className="text-xs text-forest-700/75 mt-0.5">
                  配置仅保存在本机 <span className="font-mono">studio_data/server_config.json</span>（绝不上传 GitHub），任何新用户均可按此绑定自己的服务器。
                </p>
              </div>
              {isConfigured && (
                <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs bg-emerald-100 text-emerald-800 font-semibold">
                  <CheckCircle2 className="w-3.5 h-3.5" /> 已绑定
                </span>
              )}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <label className="space-y-1">
                <span className="font-semibold text-forest-800">服务器 IP / 域名 *</span>
                <input
                  value={form.ssh_host || ""}
                  onChange={(e) => setForm((p) => ({ ...p, ssh_host: e.target.value, ssh_alias: "" }))}
                  placeholder="例如 1.2.3.4 或 bot.example.com"
                  className="w-full rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                />
              </label>
              <div className="grid grid-cols-2 gap-2">
                <label className="space-y-1">
                  <span className="font-semibold text-forest-800">SSH 用户名</span>
                  <input
                    value={form.ssh_user || "root"}
                    onChange={(e) => setForm((p) => ({ ...p, ssh_user: e.target.value }))}
                    className="w-full rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                  />
                </label>
                <label className="space-y-1">
                  <span className="font-semibold text-forest-800">SSH 端口</span>
                  <input
                    type="number"
                    value={form.ssh_port || 22}
                    onChange={(e) => setForm((p) => ({ ...p, ssh_port: Number(e.target.value) }))}
                    className="w-full rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                  />
                </label>
              </div>

              <label className="space-y-1 sm:col-span-2">
                <span className="font-semibold text-forest-800">本机免密 SSH 私钥路径（留空则使用系统默认密钥）</span>
                <div className="flex gap-2">
                  <input
                    value={form.ssh_key_path || ""}
                    onChange={(e) => setForm((p) => ({ ...p, ssh_key_path: e.target.value }))}
                    placeholder="例如 C:\Users\你的用户名\.ssh\voice_studio_ed25519"
                    className="flex-1 rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                  />
                  <button
                    disabled={busy !== null}
                    onClick={handleGenerateKey}
                    className="px-3 py-2 rounded-xl bg-forest-50 hover:bg-forest-100 text-forest-800 border border-forest-200 font-semibold whitespace-nowrap"
                  >
                    <KeyRound className="w-3.5 h-3.5 inline mr-1" />
                    一键生成免密密钥
                  </button>
                </div>
              </label>

              <label className="space-y-1">
                <span className="font-semibold text-forest-800">AstrBot Docker 容器名（测试可自动探测）</span>
                <input
                  value={form.astrbot_container || ""}
                  onChange={(e) => setForm((p) => ({ ...p, astrbot_container: e.target.value }))}
                  placeholder="点击下方测试按钮自动识别"
                  className="w-full rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-forest-800">NapCat Docker 容器名</span>
                <input
                  value={form.napcat_container || "napcat"}
                  onChange={(e) => setForm((p) => ({ ...p, napcat_container: e.target.value }))}
                  className="w-full rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                />
              </label>

              <label className="space-y-1">
                <span className="font-semibold text-forest-800">云端 Docker 网桥地址 (REMOTE_BIND)</span>
                <input
                  value={form.remote_bind || "172.17.0.1"}
                  onChange={(e) => setForm((p) => ({ ...p, remote_bind: e.target.value }))}
                  className="w-full rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-forest-800">AstrBot & NapCat 远端端口</span>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="number"
                    value={form.astrbot_remote_port || 6185}
                    onChange={(e) => setForm((p) => ({ ...p, astrbot_remote_port: Number(e.target.value) }))}
                    placeholder="AstrBot 6185"
                    className="rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                  />
                  <input
                    type="number"
                    value={form.napcat_remote_port || 6099}
                    onChange={(e) => setForm((p) => ({ ...p, napcat_remote_port: Number(e.target.value) }))}
                    placeholder="NapCat 6099"
                    className="rounded-xl px-3 py-2 font-mono bg-white/90 border border-forest-900/15"
                  />
                </div>
              </label>
            </div>

            <div className="flex flex-wrap gap-2.5 pt-2">
              <button
                disabled={busy !== null || !form.ssh_host}
                onClick={handleTestServer}
                className="px-4 py-2.5 rounded-2xl bg-white hover:bg-forest-50 text-forest-800 border border-forest-300 text-xs font-semibold disabled:opacity-50"
              >
                {busy === "test" ? "正在连接并探测容器..." : "1. 测试免密连接并自动探测容器"}
              </button>
              <button
                disabled={busy !== null || !form.ssh_host}
                onClick={handleSaveServer}
                className="flex-1 px-4 py-2.5 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold shadow-sm disabled:opacity-50"
              >
                {busy === "save" ? "正在保存..." : "2. 保存服务器绑定并生效"}
              </button>
            </div>

            {discoverRes && (
              <div className="rounded-2xl bg-emerald-50/90 border border-emerald-200 p-3.5 text-xs space-y-1.5">
                <div className="font-bold text-emerald-900">
                  ✓ 已连上主机 {discoverRes.hostname} · docker0 = {discoverRes.docker0_ip}
                </div>
                <div className="text-emerald-800/85">GatewayPorts: {discoverRes.gateway_ports}</div>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {(discoverRes.containers || []).map((c: any) => (
                    <span
                      key={c.name}
                      className={`px-2 py-0.5 rounded-lg font-mono text-[11px] ${
                        c.running ? "bg-white text-emerald-800 border border-emerald-200" : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {c.name} ({c.running ? "Up" : "Stopped"})
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* Right: First-Time User Quick Setup Guide */}
          <div className="lg:col-span-5 glass-card rounded-3xl p-5 space-y-4">
            <h3 className="text-sm font-bold text-forest-900">新用户 3 分钟绑定指南</h3>

            {genKeyInfo && (
              <div className="rounded-2xl bg-amber-50/90 border border-amber-200 p-3.5 space-y-2 text-xs">
                <div className="font-bold text-amber-900">步骤 A：把下面这行命令粘贴到云服务器 SSH 终端执行（开通免密）</div>
                <pre className="p-2.5 rounded-xl bg-[#16261d] text-[#d9f0e2] font-mono text-[10px] overflow-x-auto whitespace-pre-wrap break-all">
                  {genKeyInfo.install_cmd}
                </pre>
                <button
                  onClick={() => copyText(genKeyInfo.install_cmd, "免密安装命令")}
                  className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-amber-600 text-white font-medium"
                >
                  <Copy className="w-3 h-3" /> 复制免密命令
                </button>
              </div>
            )}

            <div className="rounded-2xl bg-white/80 border border-forest-900/10 p-3.5 space-y-2 text-xs">
              <div className="font-bold text-forest-900">步骤 B：云服务器开启 Docker 网桥转发权限（仅需执行一次）</div>
              <pre className="p-2.5 rounded-xl bg-[#16261d] text-[#d9f0e2] font-mono text-[10px] overflow-x-auto whitespace-pre-wrap">
                {ufwCmd}
              </pre>
              <button
                onClick={() => copyText(ufwCmd, "云端配置命令")}
                className="inline-flex items-center gap-1 px-3 py-1 rounded-lg bg-forest-600 text-white font-medium"
              >
                <Copy className="w-3 h-3" /> 复制云端配置命令
              </button>
            </div>

            <div className="rounded-2xl bg-forest-50/80 border border-forest-200 p-3.5 text-xs text-forest-800 space-y-1.5 leading-relaxed">
              <div className="font-bold text-forest-900">说明</div>
              <p>• 仅允许云端内网网段 <span className="font-mono">172.16.0.0/12</span> 访问 9880/7860，公网无法扫描或盗刷您的本地显卡。</p>
              <p>• 绑定并启动「SSH 双向隧道」后，无需在公网暴露 6185/6099，也能在本软件内直接操作 AstrBot 与 NapCat 面板。</p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
