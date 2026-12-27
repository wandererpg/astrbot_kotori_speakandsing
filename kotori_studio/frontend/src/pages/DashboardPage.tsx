import React, { useState } from "react";
import {
  Bot,
  Cloud,
  Cpu,
  HardDrive,
  Link2,
  Play,
  Power,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Square,
  Thermometer,
  Trash2,
  Wifi,
} from "lucide-react";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  apiPost,
  CharacterProfile,
  CloudTelemetry,
  LocalTelemetry,
  LogEntry,
  ServerConfig,
  ServiceStatus,
} from "../api";
import { TelemetryHistoryPoint } from "../hooks/useStudioWS";
import { LogDrawer } from "../components/LogDrawer";
import { BotHubSubTab } from "./BotHubPage";

interface Props {
  services: Record<string, ServiceStatus>;
  serverConfig: ServerConfig | null;
  localTel: LocalTelemetry | null;
  localHistory: TelemetryHistoryPoint[];
  cloudTel: CloudTelemetry | null;
  logs: LogEntry[];
  activeChar?: CharacterProfile;
  onOpenBotHub: (sub: BotHubSubTab) => void;
  onClearLogs: () => void;
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

function fmtUptime(sec: number | null): string {
  if (sec === null) return "-";
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  if (m < 60) return `${m}m ${sec % 60}s`;
  return `${Math.floor(m / 60)}h ${m % 60}m`;
}

export const DashboardPage: React.FC<Props> = ({
  services,
  serverConfig,
  localTel,
  localHistory,
  cloudTel,
  logs,
  activeChar,
  onOpenBotHub,
  onClearLogs,
  onNotify,
}) => {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [cloudBusy, setCloudBusy] = useState<string | null>(null);

  const runSvc = async (path: string, key: string, okMsg: string) => {
    setBusyKey(key);
    try {
      await apiPost(path);
      onNotify(okMsg, "ok");
    } catch (e: any) {
      onNotify(e.message || "操作失败", "err");
    } finally {
      setBusyKey(null);
    }
  };

  const runCloud = async (action: string, value?: any) => {
    setCloudBusy(action);
    try {
      const res = await apiPost("/api/telemetry/cloud/action", { action, value });
      onNotify(res.message || "云端操作成功", "ok");
    } catch (e: any) {
      onNotify(`云端操作失败: ${e.message}`, "err");
    } finally {
      setCloudBusy(null);
    }
  };

  const coreKeys = ["tts_9880", "rvc_7860", "ssh_tunnel"];
  const gpu = localTel?.gpu;
  const isConfigured = !!serverConfig?.is_configured;
  const memPct = cloudTel?.mem_total_mb
    ? Math.round(((cloudTel.mem_used_mb || 0) / cloudTel.mem_total_mb) * 100)
    : 0;
  const swapPct = cloudTel?.swap_total_mb
    ? Math.round(((cloudTel.swap_used_mb || 0) / cloudTel.swap_total_mb) * 100)
    : 0;
  const remoteBind = serverConfig?.remote_bind || "172.17.0.1";

  return (
    <div className="space-y-5 animate-enter">
      {/* Hero Banner */}
      <div className="glass-card rounded-3xl p-5 flex flex-wrap items-center justify-between gap-4 relative overflow-hidden">
        <div className="absolute -right-12 -top-12 w-48 h-48 rounded-full bg-forest-200/35 blur-2xl pointer-events-none" />
        <div className="absolute right-28 -bottom-14 w-36 h-36 rounded-full bg-ribbon-200/35 blur-2xl pointer-events-none" />

        <div className="relative z-10 space-y-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium bg-forest-100 text-forest-700 border border-forest-200">
              <Sparkles className="w-3.5 h-3.5 text-ribbon-500" />
              当前激活声线：{activeChar?.name || "未设置"}
            </span>
            <span className="text-xs font-mono text-forest-700/70">
              {gpu?.available ? `${gpu.name} · ${(gpu.vram_total_mb / 1024).toFixed(0)}GB` : "0 VRAM 控台"}
            </span>
          </div>
          <h2 className="text-xl font-bold text-forest-900 tracking-tight">
            本地算力与云端 QQ Bot 一体化总控台
          </h2>
          <p className="text-xs text-forest-800/70">
            统一管理 9880 角色语音、7860 翻唱引擎、免密双向隧道及内嵌 AstrBot / NapCat 面板。
          </p>
        </div>

        <div className="relative z-10 flex items-center gap-2.5">
          <button
            disabled={busyKey !== null}
            onClick={() => runSvc("/api/services/start_all", "all_start", "已一键拉起本地核心服务与隧道")}
            className="flex items-center gap-2 px-4 py-2.5 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-sm font-semibold shadow-sm transition-all active:scale-95 disabled:opacity-60"
          >
            <Play className="w-4 h-4 fill-current" />
            {busyKey === "all_start" ? "正在启动..." : "一键全启"}
          </button>
          <button
            disabled={busyKey !== null}
            onClick={() => runSvc("/api/services/stop_all", "all_stop", "已停止全部核心服务")}
            className="flex items-center gap-2 px-4 py-2.5 rounded-2xl bg-white/85 hover:bg-ribbon-50 text-ribbon-600 border border-ribbon-200 text-sm font-semibold transition-all active:scale-95 disabled:opacity-60"
          >
            <Power className="w-4 h-4" />
            全部停止
          </button>
        </div>
      </div>

      {/* 3 Managed Core Service Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {coreKeys.map((key) => {
          const svc = services[key];
          const state = svc?.state || "stopped";
          const isOnline = state === "running" || state === "external";
          const isStarting = state === "starting";
          const tunnelUnconfigured = key === "ssh_tunnel" && !isConfigured;
          return (
            <div key={key} className="glass-card glass-card-hover rounded-2xl p-4 flex flex-col justify-between gap-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`w-2.5 h-2.5 rounded-full ${
                        isOnline
                          ? "bg-emerald-500 shadow-[0_0_10px_rgba(16,185,129,0.75)]"
                          : isStarting
                          ? "bg-amber-400 animate-pulse"
                          : "bg-slate-300"
                      }`}
                    />
                    <h3 className="font-semibold text-sm text-forest-900">{svc?.label || key}</h3>
                  </div>
                  <div className="mt-1.5 flex items-center gap-2 text-xs font-mono text-forest-700/75">
                    <span>
                      {svc?.port
                        ? `127.0.0.1:${svc.port}`
                        : isConfigured
                        ? `${remoteBind}:9880/7860 + WebUI`
                        : "未绑定云服务器"}
                    </span>
                    {svc?.pid && <span>· PID {svc.pid}</span>}
                  </div>
                </div>
                <span
                  className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                    isOnline
                      ? "bg-emerald-100/90 text-emerald-800"
                      : isStarting
                      ? "bg-amber-100 text-amber-800"
                      : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {state === "running"
                    ? "运行中"
                    : state === "external"
                    ? "外部在线"
                    : state === "starting"
                    ? "预热中"
                    : tunnelUnconfigured
                    ? "待绑定"
                    : "已停止"}
                </span>
              </div>

              <div className="flex items-center justify-between pt-2 border-t border-forest-900/10">
                <span className="text-[11px] font-mono text-forest-700/65">
                  运行时长: {fmtUptime(svc?.uptime_sec ?? null)}
                </span>
                <div className="flex items-center gap-1.5">
                  {tunnelUnconfigured ? (
                    <button
                      onClick={() => onOpenBotHub("server")}
                      className="flex items-center gap-1 px-3 py-1.5 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-medium"
                    >
                      <Link2 className="w-3.5 h-3.5" /> 绑定服务器
                    </button>
                  ) : !isOnline && !isStarting ? (
                    <button
                      disabled={busyKey !== null}
                      onClick={() => runSvc(`/api/services/${key}/start`, key, `已启动 ${svc?.label}`)}
                      className="flex items-center gap-1 px-3 py-1.5 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-medium transition-colors"
                    >
                      <Play className="w-3.5 h-3.5" /> 启动
                    </button>
                  ) : (
                    <>
                      <button
                        disabled={busyKey !== null}
                        onClick={() => runSvc(`/api/services/${key}/restart`, key, `已重启 ${svc?.label}`)}
                        className="p-1.5 rounded-xl bg-forest-50 hover:bg-forest-100 text-forest-700"
                        title="重启"
                      >
                        <RotateCcw className="w-3.5 h-3.5" />
                      </button>
                      <button
                        disabled={busyKey !== null}
                        onClick={() => runSvc(`/api/services/${key}/stop`, key, `已停止 ${svc?.label}`)}
                        className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-ribbon-50 hover:bg-ribbon-100 text-ribbon-600 text-xs font-medium"
                      >
                        <Square className="w-3 h-3 fill-current" /> 停止
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Dual Telemetry Grid: Local GPU + Cloud Bot ECS */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Local GPU Panel */}
        <div className="glass-card rounded-2xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <div className="p-2 rounded-xl bg-forest-100 text-forest-700">
                <Cpu className="w-4 h-4" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-forest-900">本机 GPU 与硬件遥测</h3>
                <p className="text-xs text-forest-700/70">{gpu?.name || "正在读取显卡..."}</p>
              </div>
            </div>
            <div className="flex items-center gap-3 text-xs font-mono text-forest-800">
              <span className="inline-flex items-center gap-1">
                <Thermometer className="w-3.5 h-3.5 text-ribbon-500" />
                {gpu?.temp_c ?? 0}°C
              </span>
              <span className="inline-flex items-center gap-1">
                <HardDrive className="w-3.5 h-3.5 text-forest-600" />
                {localTel?.disk_label || "磁盘"} 余 {localTel?.disk_d_free_gb ?? "-"} GB
              </span>
            </div>
          </div>

          <div className="space-y-1.5">
            <div className="flex justify-between text-xs font-mono">
              <span className="text-forest-800 font-medium">显存占用 (VRAM)</span>
              <span className="text-forest-900 font-semibold">
                {gpu?.vram_used_mb ?? 0} / {gpu?.vram_total_mb ?? 8188} MiB ({gpu?.vram_pct ?? 0}%)
              </span>
            </div>
            <div className="h-2.5 rounded-full bg-forest-100 overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ${
                  (gpu?.vram_pct ?? 0) > 85
                    ? "bg-gradient-to-r from-ribbon-400 to-rose-500"
                    : "bg-gradient-to-r from-forest-400 to-forest-600"
                }`}
                style={{ width: `${Math.min(100, gpu?.vram_pct ?? 0)}%` }}
              />
            </div>
            <div className="flex justify-between text-[11px] font-mono text-forest-700/70">
              <span>GPU 算力: {gpu?.gpu_util_pct ?? 0}% · 功耗: {gpu?.power_w ?? "-"} W</span>
              <span>CPU: {localTel?.cpu_pct ?? 0}% · 内存: {localTel?.ram_used_gb ?? 0}/{localTel?.ram_total_gb ?? 0} GB</span>
            </div>
          </div>

          <div className="h-32 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={localHistory}>
                <defs>
                  <linearGradient id="vramGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#2f784c" stopOpacity={0.35} />
                    <stop offset="95%" stopColor="#2f784c" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <XAxis dataKey="ts" hide />
                <YAxis domain={[0, gpu?.vram_total_mb || 8188]} hide />
                <Tooltip
                  contentStyle={{
                    background: "rgba(255,255,255,0.92)",
                    border: "1px solid rgba(47,120,76,0.18)",
                    borderRadius: "12px",
                    fontSize: "12px",
                  }}
                />
                <Area
                  type="monotone"
                  dataKey="vram_used_mb"
                  name="显存 (MiB)"
                  stroke="#2f784c"
                  strokeWidth={2}
                  fill="url(#vramGrad)"
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Cloud ECS & Integrated Bot Entry Panel */}
        <div className="glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
          {!isConfigured ? (
            <div className="flex-1 flex flex-col items-center justify-center text-center py-8 gap-3">
              <div className="p-3 rounded-2xl bg-sky-50 text-sky-600">
                <Cloud className="w-7 h-7" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-forest-900">尚未绑定云端 QQ Bot 服务器</h3>
                <p className="text-xs text-forest-700/75 mt-1 max-w-sm">
                  绑定您自己的服务器后，可实时监控云端内存/磁盘、内嵌打开 AstrBot 与 NapCat 面板，并一键清理日志与临时音频副本。
                </p>
              </div>
              <button
                onClick={() => onOpenBotHub("server")}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold"
              >
                <Link2 className="w-3.5 h-3.5" /> 立即绑定云服务器
              </button>
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <div className="p-2 rounded-xl bg-sky-100/80 text-sky-700">
                    <Cloud className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-sm font-bold text-forest-900">云端 ECS & Bot 集成入口</h3>
                    <p className="text-xs font-mono text-forest-700/70">
                      {cloudTel?.online
                        ? `在线 · 负载 ${cloudTel.load_avg} · ${cloudTel.checked_at}`
                        : `离线 / 检测中 ${cloudTel?.error ? `(${cloudTel.error.slice(0, 28)})` : ""}`}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => onOpenBotHub("cleanup")}
                    className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-ribbon-50 hover:bg-ribbon-100 text-ribbon-600 border border-ribbon-200 text-xs font-medium"
                    title="扫描并安全清理云端存储与日志"
                  >
                    <Trash2 className="w-3.5 h-3.5" /> 清理日志
                  </button>
                  <button
                    onClick={() => apiPost("/api/telemetry/cloud/poll").then(() => onNotify("已刷新云端状态", "ok"))}
                    className="p-2 rounded-xl bg-white/80 hover:bg-forest-50 text-forest-700 border border-forest-900/10"
                    title="立即探测云端"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {/* Cloud RAM, Swap & Disk */}
              <div className="space-y-2">
                <div className="space-y-1">
                  <div className="flex justify-between text-xs font-mono">
                    <span className="text-forest-800">物理内存 (可用 {cloudTel?.mem_avail_mb ?? "-"} MB)</span>
                    <span className="font-semibold text-forest-900">
                      {cloudTel?.mem_used_mb ?? 0} / {cloudTel?.mem_total_mb ?? "-"} MB ({memPct}%)
                    </span>
                  </div>
                  <div className="h-1.5 rounded-full bg-forest-100 overflow-hidden">
                    <div
                      className={`h-full rounded-full ${memPct > 85 ? "bg-ribbon-500" : "bg-sky-500"}`}
                      style={{ width: `${Math.min(100, memPct)}%` }}
                    />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-3 text-[11px] font-mono">
                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <span className="text-forest-700">Swap</span>
                      <span className="font-semibold text-forest-900">
                        {cloudTel?.swap_used_mb ?? 0}/{cloudTel?.swap_total_mb ?? "-"}M
                      </span>
                    </div>
                    <div className="h-1.5 rounded-full bg-forest-100 overflow-hidden">
                      <div className="h-full rounded-full bg-amber-400" style={{ width: `${Math.min(100, swapPct)}%` }} />
                    </div>
                  </div>
                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <span className="text-forest-700">云盘 ({cloudTel?.disk_avail_gb ?? "-"}G 余)</span>
                      <span className="font-semibold text-forest-900">{cloudTel?.disk_use_pct ?? 0}%</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-forest-100 overflow-hidden">
                      <div
                        className={`h-full rounded-full ${(cloudTel?.disk_use_pct || 0) > 85 ? "bg-rose-500" : "bg-forest-500"}`}
                        style={{ width: `${Math.min(100, cloudTel?.disk_use_pct ?? 0)}%` }}
                      />
                    </div>
                  </div>
                </div>
              </div>

              {/* Clickable Bot Portals & Tunnel Badges */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                <button
                  onClick={() => onOpenBotHub("astrbot")}
                  className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl border font-semibold transition-all hover:scale-[1.02] ${
                    cloudTel?.astrbot?.running
                      ? "bg-emerald-50/90 border-emerald-300 text-emerald-800 hover:bg-emerald-100"
                      : "bg-slate-50 border-slate-200 text-slate-600"
                  }`}
                >
                  <Bot className="w-3.5 h-3.5" /> AstrBot ↗
                </button>
                <button
                  onClick={() => onOpenBotHub("napcat")}
                  className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl border font-semibold transition-all hover:scale-[1.02] ${
                    cloudTel?.napcat?.running
                      ? "bg-emerald-50/90 border-emerald-300 text-emerald-800 hover:bg-emerald-100"
                      : "bg-slate-50 border-slate-200 text-slate-600"
                  }`}
                >
                  <Sparkles className="w-3.5 h-3.5" /> NapCat ↗
                </button>
                {[
                  { label: "隧道 9880", ok: cloudTel?.tunnel_9880 },
                  { label: "隧道 7860", ok: cloudTel?.tunnel_7860 },
                ].map((b) => (
                  <div
                    key={b.label}
                    className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl border font-medium ${
                      b.ok
                        ? "bg-emerald-50/85 border-emerald-200 text-emerald-800"
                        : "bg-slate-50/80 border-slate-200 text-slate-500"
                    }`}
                  >
                    <Wifi className="w-3.5 h-3.5" />
                    <span>{b.label}</span>
                  </div>
                ))}
              </div>

              {/* Quick Cloud Remote Controls */}
              <div className="pt-2 border-t border-forest-900/10 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5 text-forest-600" />
                  <span className="text-forest-800 font-medium">云端分离:</span>
                  <button
                    disabled={cloudBusy !== null}
                    onClick={() =>
                      runCloud(
                        "set_rvc_separator",
                        cloudTel?.rvc_separator === "MSST BS-Roformer" ? "VR-HP5 (默认)" : "MSST BS-Roformer"
                      )
                    }
                    className="px-2.5 py-1 rounded-lg bg-forest-50 hover:bg-forest-100 text-forest-800 font-mono border border-forest-200"
                  >
                    {cloudTel?.rvc_separator === "MSST BS-Roformer" ? "BS-RoFormer 无噪" : cloudTel?.rvc_separator || "BS-RoFormer"}
                  </button>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    disabled={cloudBusy !== null}
                    onClick={() => runCloud("restart_astrbot")}
                    className="px-2.5 py-1 rounded-lg bg-white hover:bg-forest-50 text-forest-800 border border-forest-900/15"
                  >
                    重启 AstrBot
                  </button>
                  <button
                    disabled={cloudBusy !== null}
                    onClick={() => runCloud("restart_napcat")}
                    className="px-2.5 py-1 rounded-lg bg-white hover:bg-forest-50 text-forest-800 border border-forest-900/15"
                  >
                    重启 NapCat
                  </button>
                </div>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Live Multi-Service Log Drawer */}
      <LogDrawer logs={logs} onClear={onClearLogs} />
    </div>
  );
};
