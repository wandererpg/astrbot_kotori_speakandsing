import React, { useMemo, useState } from "react";
import {
  Activity,
  BookOpen,
  Bot,
  Cpu,
  Disc3,
  Feather,
  Flame,
  LayoutDashboard,
  Link2,
  Power,
  Radio,
  Sparkles,
} from "lucide-react";
import { apiFetch, apiPost } from "./api";
import { useStudioWS } from "./hooks/useStudioWS";
import { DashboardPage } from "./pages/DashboardPage";
import { MonitorPage } from "./pages/MonitorPage";
import { PlaygroundPage } from "./pages/PlaygroundPage";
import { RvcTrainPage } from "./pages/RvcTrainPage";
import { GsvTrainPage } from "./pages/GsvTrainPage";
import { AssetsPage } from "./pages/AssetsPage";
import { BotHubPage, BotHubSubTab } from "./pages/BotHubPage";

type TabKey = "dashboard" | "monitor" | "playground" | "train" | "assets" | "cloud";

const NAV_ITEMS: { key: TabKey; label: string; sub: string; icon: React.FC<any> }[] = [
  { key: "dashboard", label: "服务总控台", sub: "9880 · 7860 · 硬件遥测", icon: LayoutDashboard },
  { key: "monitor", label: "实时音频监控", sub: "语音流 · 歌名曲库重混", icon: Radio },
  { key: "playground", label: "试说与试唱", sub: "本地免 QQ 即时调试", icon: Sparkles },
  { key: "train", label: "模型训练室", sub: "分步引导 · 显存守卫", icon: Flame },
  { key: "assets", label: "角色与词典", sub: "声线热切 · 纯假名表", icon: BookOpen },
  { key: "cloud", label: "Bot 面板与云端", sub: "AstrBot · NapCat · 清理", icon: Bot },
];

export default function App() {
  const { state, setState } = useStudioWS();
  const [tab, setTab] = useState<TabKey>("dashboard");
  const [trainMode, setTrainMode] = useState<"gsv" | "rvc">("gsv");
  const [botHubSub, setBotHubSub] = useState<BotHubSubTab>("astrbot");
  const [toast, setToast] = useState<{ msg: string; kind: "ok" | "err" } | null>(null);

  const notify = (msg: string, kind: "ok" | "err" = "ok") => {
    setToast({ msg, kind });
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur));
    }, 4200);
  };

  const openBotHub = (sub: BotHubSubTab) => {
    setBotHubSub(sub);
    setTab("cloud");
  };

  const refreshAll = async () => {
    try {
      const [tts, rvc, chars, kana, tr, tg, srv] = await Promise.all([
        apiFetch("/api/audio/tts"),
        apiFetch("/api/audio/rvc"),
        apiFetch("/api/characters"),
        apiFetch("/api/kana"),
        apiFetch("/api/train/rvc/state"),
        apiFetch("/api/train/gsv/state"),
        apiFetch("/api/server/config"),
      ]);
      setState((prev) => ({
        ...prev,
        ttsRecords: tts.items || prev.ttsRecords,
        rvcRecords: rvc.items || prev.rvcRecords,
        characters: chars.characters || prev.characters,
        kanaDict: kana.entries || prev.kanaDict,
        trainRvc: tr || prev.trainRvc,
        trainGsv: tg || prev.trainGsv,
        serverConfig: srv || prev.serverConfig,
      }));
    } catch {
      // ignore transient error
    }
  };

  const skipFirstRun = async () => {
    try {
      await apiPost("/api/server/config", { skipped_setup: true });
      notify("已切换为纯本地模式，随时可在「Bot 面板与云端 → 服务器绑定设置」中接入云服务器", "ok");
    } catch {
      // ignore
    }
  };

  const activeChar = useMemo(
    () => state.characters.find((c) => c.active) || state.characters[0],
    [state.characters]
  );

  const rvcModelNames = useMemo(() => {
    const base: string[] = [];
    if (activeChar?.rvc_model) base.push(activeChar.rvc_model);
    for (const def of ["Kotori_V2_Pro.pth", "Kotori_V2_Soft.pth"]) {
      if (!base.includes(def)) base.push(def);
    }
    const extra = (state.trainRvc?.experiments || [])
      .filter((e) => e.published && e.latest_pth_name && !base.includes(e.latest_pth_name))
      .map((e) => e.latest_pth_name);
    return [...base, ...extra];
  }, [state.trainRvc, activeChar]);

  const gpu = state.localTel?.gpu;
  const ttsUp = state.services.tts_9880?.healthy;
  const rvcUp = state.services.rvc_7860?.healthy;
  const tunUp = state.services.ssh_tunnel?.healthy;
  const showSetupBanner =
    state.serverConfig !== null &&
    !state.serverConfig.is_configured &&
    !state.serverConfig.skipped_setup;

  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      {/* Left Botanical Glass Sidebar */}
      <aside className="glass-sidebar md:w-64 md:h-screen md:sticky md:top-0 flex-shrink-0 p-4 flex flex-col justify-between gap-5">
        <div className="space-y-5">
          {/* Neutral Botanical Crest */}
          <div className="flex items-center gap-3 px-2 pt-1">
            <div className="w-10 h-10 rounded-2xl bg-gradient-to-br from-forest-500 to-forest-700 text-white flex items-center justify-center shadow-md relative">
              <Feather className="w-5 h-5" />
              <span className="w-2.5 h-2.5 rounded-full bg-ribbon-400 border-2 border-white absolute -top-0.5 -right-0.5" />
            </div>
            <div className="min-w-0">
              <h1 className="font-display text-lg font-bold text-forest-950 leading-tight">
                Voice Studio
              </h1>
              <p className="text-[11px] text-forest-700/75 truncate">
                {activeChar ? `当前声线 · ${activeChar.name}` : "AI 语音与翻唱中控台"}
              </p>
            </div>
          </div>

          {/* Nav Links */}
          <nav className="space-y-1.5">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = tab === item.key;
              return (
                <button
                  key={item.key}
                  onClick={() => setTab(item.key)}
                  className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-2xl text-left transition-all ${
                    active
                      ? "bg-forest-600 text-white shadow-md shadow-forest-600/20"
                      : "text-forest-900 hover:bg-white/75"
                  }`}
                >
                  <Icon className={`w-4 h-4 flex-shrink-0 ${active ? "text-emerald-100" : "text-forest-600"}`} />
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-semibold leading-tight flex items-center justify-between">
                      <span>{item.label}</span>
                      {item.key === "monitor" && state.activeRvcJob && (
                        <Disc3 className="w-3.5 h-3.5 text-ribbon-300 animate-spin" />
                      )}
                      {item.key === "train" &&
                        (state.trainRvc?.state?.status === "running" ||
                          state.trainGsv?.state?.status === "running") && (
                        <span className="w-2 h-2 rounded-full bg-ribbon-400 animate-ping" />
                      )}
                      {item.key === "cloud" && state.serverConfig && !state.serverConfig.is_configured && (
                        <span className="w-2 h-2 rounded-full bg-ribbon-400" />
                      )}
                    </div>
                    <div className={`text-[10px] truncate mt-0.5 ${active ? "text-emerald-100/80" : "text-forest-700/60"}`}>
                      {item.sub}
                    </div>
                  </div>
                </button>
              );
            })}
          </nav>
        </div>

        {/* Bottom Live Status Capsule */}
        <div className="rounded-2xl bg-white/70 border border-forest-900/10 p-3 space-y-2 text-[11px] font-mono">
          <div className="flex items-center justify-between">
            <span className="text-forest-700">控台链路</span>
            <span className={state.connected ? "text-emerald-700 font-semibold" : "text-rose-500"}>
              {state.connected ? "● LIVE" : "○ 重连中"}
            </span>
          </div>
          <div className="flex items-center justify-between text-forest-800">
            <span className="inline-flex items-center gap-1"><Cpu className="w-3 h-3 text-forest-600" /> VRAM</span>
            <span>{gpu ? `${(gpu.vram_used_mb / 1024).toFixed(1)}/${(gpu.vram_total_mb / 1024).toFixed(0)}G` : "-"}</span>
          </div>
          <div className="flex items-center gap-1.5 pt-1">
            {[
              { l: "9880", ok: ttsUp },
              { l: "7860", ok: rvcUp },
              { l: "SSH", ok: tunUp },
            ].map((p) => (
              <span
                key={p.l}
                className={`flex-1 text-center py-0.5 rounded-lg text-[10px] font-semibold ${
                  p.ok ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-500"
                }`}
              >
                {p.l}
              </span>
            ))}
          </div>
          <button
            onClick={async () => {
              const stopCore = window.confirm(
                "确认关闭 Voice Studio 后台？\n\n点击「确定」：关闭中控台（并停止 9880 / 7860 / SSH 隧道）\n点击「取消」：暂不退出"
              );
              if (!stopCore) return;
              try {
                await apiPost("/api/app/shutdown", { stop_services: true });
                notify("Voice Studio 正在安全退出...", "ok");
                window.setTimeout(() => window.close(), 700);
              } catch {
                // ignore
              }
            }}
            className="w-full mt-1 py-1.5 rounded-xl bg-white/80 hover:bg-rose-50 text-forest-700 hover:text-rose-600 border border-forest-900/10 flex items-center justify-center gap-1.5 text-[11px] font-sans font-medium transition-colors"
            title="安全退出 Voice Studio 后台进程"
          >
            <Power className="w-3 h-3" /> 安全退出中控台
          </button>
        </div>
      </aside>

      {/* Main Content Workspace */}
      <main className="flex-1 min-w-0 p-4 md:p-6 overflow-y-auto">
        {/* First-Run Onboarding Banner (ONLY for unconfigured fresh installs) */}
        {showSetupBanner && tab !== "cloud" && (
          <div className="mb-4 glass-card rounded-2xl p-4 border-l-4 border-l-forest-600 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-xl bg-forest-100 text-forest-700">
                <Link2 className="w-4 h-4" />
              </div>
              <div>
                <div className="text-sm font-bold text-forest-950">欢迎使用 Voice Studio！尚未检测到已绑定的云端 Bot 服务器</div>
                <div className="text-xs text-forest-700/80">
                  绑定您自己的 AstrBot + NapCat 服务器即可开启 QQ 语音/点歌翻唱与内嵌管理面板；也可以先在本地离线使用配音、翻唱与模型训练。
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={() => openBotHub("server")}
                className="px-3.5 py-1.5 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold"
              >
                立即绑定我的服务器
              </button>
              <button
                onClick={skipFirstRun}
                className="px-3 py-1.5 rounded-xl bg-white hover:bg-forest-50 text-forest-700 border border-forest-200 text-xs"
              >
                暂不绑定（仅本地）
              </button>
            </div>
          </div>
        )}

        {/* Top Floating Status Strip */}
        <header className="flex flex-wrap items-center justify-between gap-3 mb-5">
          <div>
            <h2 className="text-lg font-bold text-forest-950">
              {NAV_ITEMS.find((n) => n.key === tab)?.label}
            </h2>
            <p className="text-xs text-forest-700/70">
              {NAV_ITEMS.find((n) => n.key === tab)?.sub}
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs font-mono flex-wrap">
            {state.serverConfig?.is_configured && tab !== "cloud" && (
              <>
                <button
                  onClick={() => openBotHub("astrbot")}
                  className="glass-card px-3 py-1.5 rounded-full text-forest-800 hover:bg-forest-50 transition-colors font-sans font-medium"
                >
                  AstrBot 面板
                </button>
                <button
                  onClick={() => openBotHub("napcat")}
                  className="glass-card px-3 py-1.5 rounded-full text-forest-800 hover:bg-forest-50 transition-colors font-sans font-medium"
                >
                  NapCat 面板
                </button>
              </>
            )}
            <span className="glass-card px-3 py-1.5 rounded-full flex items-center gap-1.5 text-forest-800">
              <Activity className="w-3.5 h-3.5 text-forest-600" />
              GPU {gpu?.gpu_util_pct ?? 0}% · {gpu?.temp_c ?? 0}°C
            </span>
            {state.serverConfig?.is_configured && (
              <span className="glass-card px-3 py-1.5 rounded-full text-forest-800">
                云端内存余 {state.cloudTel?.mem_avail_mb ?? "-"} MB
              </span>
            )}
          </div>
        </header>

        {tab === "dashboard" && (
          <DashboardPage
            services={state.services}
            serverConfig={state.serverConfig}
            localTel={state.localTel}
            localHistory={state.localHistory}
            cloudTel={state.cloudTel}
            logs={state.logs}
            activeChar={activeChar}
            onOpenBotHub={openBotHub}
            onClearLogs={() => setState((p) => ({ ...p, logs: [] }))}
            onNotify={notify}
          />
        )}

        {tab === "monitor" && (
          <MonitorPage
            ttsRecords={state.ttsRecords}
            rvcRecords={state.rvcRecords}
            activeRvcJob={state.activeRvcJob}
            onRefresh={refreshAll}
            onNotify={notify}
          />
        )}

        {tab === "playground" && (
          <PlaygroundPage
            activeChar={activeChar}
            rvcModels={rvcModelNames}
            onNotify={notify}
          />
        )}

        {tab === "train" && (
          <div className="space-y-4">
            {/* Dual-Mode Training Studio Switcher */}
            <div className="glass-card rounded-2xl p-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex gap-1.5 flex-wrap">
                <button
                  onClick={() => setTrainMode("gsv")}
                  className={`px-4 py-2 rounded-xl text-xs font-semibold transition-all flex items-center gap-2 ${
                    trainMode === "gsv"
                      ? "bg-forest-600 text-white shadow-sm"
                      : "text-forest-800 hover:bg-white/80"
                  }`}
                >
                  <span>说话声音微调 (GPT-SoVITS v5)</span>
                  {state.trainGsv?.state?.status === "running" && (
                    <span className="w-2 h-2 rounded-full bg-ribbon-300 animate-ping" />
                  )}
                </button>
                <button
                  onClick={() => setTrainMode("rvc")}
                  className={`px-4 py-2 rounded-xl text-xs font-semibold transition-all flex items-center gap-2 ${
                    trainMode === "rvc"
                      ? "bg-ribbon-500 text-white shadow-sm"
                      : "text-forest-800 hover:bg-white/80"
                  }`}
                >
                  <span>歌唱音色训练 (RVC v2 48kHz)</span>
                  {state.trainRvc?.state?.status === "running" && (
                    <span className="w-2 h-2 rounded-full bg-white animate-ping" />
                  )}
                </button>
              </div>
              <span className="text-[11px] text-forest-700/75 px-2 hidden sm:inline">
                说话模型与翻唱模型共用 8GB 显存守卫，全流程可视化引导
              </span>
            </div>

            {trainMode === "gsv" ? (
              <GsvTrainPage
                trainGsv={state.trainGsv}
                gpu={gpu}
                onRefresh={refreshAll}
                onOpenPlayground={() => setTab("playground")}
                onOpenAssets={() => setTab("assets")}
                onNotify={notify}
              />
            ) : (
              <RvcTrainPage
                trainRvc={state.trainRvc}
                gpu={gpu}
                activeChar={activeChar}
                onRefresh={refreshAll}
                onOpenPlayground={() => setTab("playground")}
                onSwitchToGsv={() => setTrainMode("gsv")}
                onNotify={notify}
              />
            )}
          </div>
        )}

        {tab === "assets" && (
          <AssetsPage
            characters={state.characters}
            kanaDict={state.kanaDict}
            onRefresh={refreshAll}
            onNotify={notify}
          />
        )}

        {tab === "cloud" && (
          <BotHubPage
            initialSubTab={botHubSub}
            serverConfig={state.serverConfig}
            cloudTel={state.cloudTel}
            sshService={state.services.ssh_tunnel}
            onNotify={notify}
          />
        )}
      </main>

      {/* Floating Notification Toast */}
      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 px-4 py-3 rounded-2xl shadow-lg text-sm font-medium border backdrop-blur-md transition-all ${
            toast.kind === "err"
              ? "bg-rose-50/95 text-rose-800 border-rose-200"
              : "bg-forest-900/92 text-white border-forest-700"
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  );
}
