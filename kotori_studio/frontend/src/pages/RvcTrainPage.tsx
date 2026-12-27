import React, { useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FolderSearch,
  HelpCircle,
  Info,
  Mic2,
  Music2,
  Play,
  Rocket,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Square,
  Upload,
  Zap,
} from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiPost, CharacterProfile, LocalGPU, TrainRVCFullState } from "../api";

interface Props {
  trainRvc: TrainRVCFullState | null;
  gpu?: LocalGPU;
  activeChar?: CharacterProfile;
  onRefresh: () => void;
  onOpenPlayground: () => void;
  onSwitchToGsv?: () => void;
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

const PIPELINE_STAGES = [
  { key: "vram_guard", label: "显存守卫", tip: "自动暂停 9880 释放约 4.4GB 显存，防止 8GB 显卡爆显存" },
  { key: "tts_dataset", label: "自动建库", tip: "使用当前 TTS 声线自动合成多情绪 48kHz 纯净干声" },
  { key: "preprocess", label: "1. 音频切片", tip: "将干声按 3 秒自动切分并对齐采样率" },
  { key: "extract", label: "2. 音高/特征", tip: "用 RMVPE 提取音高曲线，并用 ContentVec 编码声学特征" },
  { key: "train", label: "3. 模型训练", tip: "HiFi-GAN 48kHz 迭代拟合目标声线，实时绘制 Loss 曲线" },
  { key: "index", label: "4. 音色索引", tip: "构建 FAISS 向量索引，让翻唱咬字和音色更贴合本人" },
  { key: "done", label: "完成上架", tip: "训练结束，可一键上架到本地 7860 与云端 QQ 点歌" },
];

type PresetKey = "quick" | "balanced" | "hifi";

const PRESETS: {
  key: PresetKey;
  title: string;
  badge: string;
  desc: string;
  epochs: number;
  saveEvery: number;
  batchSize: number;
  eta: string;
}[] = [
  {
    key: "quick",
    title: "快速试水",
    badge: "60 轮",
    desc: "验证素材是否干净、音色走向是否自然，几分钟见效",
    epochs: 60,
    saveEvery: 20,
    batchSize: 8,
    eta: "约 4~6 分钟",
  },
  {
    key: "balanced",
    title: "均衡推荐",
    badge: "200 轮 · 推荐",
    desc: "8GB 显卡最稳音质与自然度平衡，适合绝大多数角色",
    epochs: 200,
    saveEvery: 25,
    batchSize: 8,
    eta: "约 15~20 分钟",
  },
  {
    key: "hifi",
    title: "高保真精调",
    badge: "300 轮",
    desc: "高频齿音与转音细节更饱满（建议 8 分钟以上纯净干声）",
    epochs: 300,
    saveEvery: 30,
    batchSize: 8,
    eta: "约 25~32 分钟",
  },
];

export const RvcTrainPage: React.FC<Props> = ({
  trainRvc,
  gpu,
  activeChar,
  onRefresh,
  onOpenPlayground,
  onSwitchToGsv,
  onNotify,
}) => {
  const [modelName, setModelName] = useState("MyVoice_RVC_v2");
  const [datasetMode, setDatasetMode] = useState<"folder" | "tts_auto">("folder");
  const [datasetPath, setDatasetPath] = useState("");
  const [datasetInfo, setDatasetInfo] = useState<any>(null);
  const [preset, setPreset] = useState<PresetKey>("balanced");
  const [totalEpochs, setTotalEpochs] = useState(200);
  const [saveEvery, setSaveEvery] = useState(25);
  const [batchSize, setBatchSize] = useState(8);
  const [sampleRate, setSampleRate] = useState("48000");
  const [f0Method, setF0Method] = useState("rmvpe");
  const [autoPauseTts, setAutoPauseTts] = useState(true);
  const [cleanup, setCleanup] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [aliasMap, setAliasMap] = useState<Record<string, string>>({});

  const st = trainRvc?.state;
  const isRunning = st?.status === "running";
  const stageIdx = PIPELINE_STAGES.findIndex((s) => s.key === st?.stage);

  const applyPreset = (key: PresetKey) => {
    const p = PRESETS.find((x) => x.key === key);
    if (!p) return;
    setPreset(key);
    setTotalEpochs(p.epochs);
    setSaveEvery(p.saveEvery);
    setBatchSize(p.batchSize);
  };

  // Pre-flight validation
  const nameValid = /^[0-9A-Za-z_-]{2,48}$/.test(modelName.trim());
  const datasetReady =
    datasetMode === "tts_auto" || (datasetInfo?.exists && (datasetInfo?.file_count || 0) > 0);
  const canStart = !isRunning && !busy && nameValid && datasetReady;

  const datasetHealth = useMemo(() => {
    if (datasetMode === "tts_auto") {
      return {
        tone: "ok" as const,
        title: `已就绪 · 自动生成模式 (${activeChar?.name || "当前声线"})`,
        detail: "启动后将自动用当前 TTS 模型合成约 10 分钟 48kHz 多情绪纯净干声并衔接训练，零人工录音。",
      };
    }
    if (!datasetInfo || !datasetInfo.exists) {
      return {
        tone: "empty" as const,
        title: "待导入干声素材",
        detail: "请直接点击下方「批量上传干声」，或输入本地干声文件夹路径并点击「体检」。",
      };
    }
    const mins = Number(datasetInfo.total_min || 0);
    if (datasetInfo.file_count === 0) {
      return {
        tone: "err" as const,
        title: "目录中未找到音频文件",
        detail: "请确认文件夹内包含 .wav / .flac / .mp3 / .ogg 格式的纯净人声文件。",
      };
    }
    if (mins < 3) {
      return {
        tone: "warn" as const,
        title: `素材偏短 (${datasetInfo.file_count} 条 · ${mins} 分钟)`,
        detail: "不足 3 分钟容易过拟合电音；建议补充到 5~15 分钟，或先选择「快速试水 (60 轮)」。",
      };
    }
    return {
      tone: "ok" as const,
      title: `素材健康 (${datasetInfo.file_count} 条 · ${mins} 分钟 · ${(datasetInfo.sample_rates || []).join("/")} Hz)`,
      detail: mins >= 8 ? "时长与采样率非常理想，推荐「均衡推荐」或「高保真精调」。" : "时长适中，推荐「均衡推荐 (200 轮)」。",
    };
  }, [datasetMode, datasetInfo, activeChar]);

  // Overall progress percentage during active run
  const overallPct = useMemo(() => {
    if (!st || st.status === "idle") return 0;
    if (st.status === "completed" || st.stage === "done") return 100;
    switch (st.stage) {
      case "vram_guard":
        return 5;
      case "tts_dataset":
        return 12;
      case "preprocess":
        return 20;
      case "extract":
        return 32;
      case "train": {
        const ep = st.current_epoch || 0;
        const tot = Math.max(1, st.total_epochs || totalEpochs);
        return Math.min(92, Math.round(35 + (ep / tot) * 57));
      }
      case "index":
        return 95;
      default:
        return 8;
    }
  }, [st, totalEpochs]);

  const inspectFolder = async (overridePath?: string) => {
    const target = (overridePath ?? datasetPath).trim();
    if (!target) {
      onNotify("请先输入干声文件夹路径，或直接点击上传音频", "err");
      return;
    }
    try {
      const info = await apiPost("/api/train/rvc/inspect-dataset", { folder: target });
      setDatasetInfo(info);
      if (!info.exists) onNotify("目录不存在，请检查路径", "err");
      else onNotify(`素材体检完成：${info.file_count} 条音频，共 ${info.total_min} 分钟`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const handleUploadFiles = async (files: FileList | null) => {
    if (!files || !files.length) return;
    if (!nameValid) {
      onNotify("请先填写合法的英文/数字模型名称再上传素材", "err");
      return;
    }
    const fd = new FormData();
    fd.append("model_name", modelName.trim());
    Array.from(files).forEach((f) => fd.append("files", f));
    try {
      const r = await fetch("/api/train/rvc/upload-dataset", { method: "POST", body: fd });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "上传失败");
      setDatasetPath(data.dataset.folder);
      setDatasetInfo(data.dataset);
      onNotify(`已导入 ${data.saved} 条干声素材 (${data.dataset.total_min} 分钟)`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const startTrain = async () => {
    setBusy(true);
    try {
      await apiPost("/api/train/rvc/start", {
        model_name: modelName.trim(),
        dataset_mode: datasetMode,
        dataset_path: datasetPath.trim(),
        total_epochs: totalEpochs,
        save_every_epoch: saveEvery,
        batch_size: batchSize,
        sample_rate: sampleRate,
        f0_method: f0Method,
        auto_pause_tts: autoPauseTts,
        cleanup,
      });
      onNotify("RVC v2 训练流水线已启动！可在右侧实时观看进度与 Loss 曲线", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(false);
    }
  };

  const stopTrain = async () => {
    try {
      await apiPost("/api/train/rvc/stop");
      onNotify("正在安全终止训练并释放 GPU 显存...", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const publishModel = async (name: string, syncCloud: boolean) => {
    try {
      const res = await apiPost("/api/train/rvc/publish", {
        model_name: name,
        alias: aliasMap[name] || name,
        sync_cloud: syncCloud,
      });
      onNotify(res.message, "ok");
      onRefresh();
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const openGsvWebUI = async () => {
    try {
      await apiPost("/api/services/gsv_webui/start");
      onNotify("正在拉起 GPT-SoVITS 原生训练面板 (端口 9874)，3 秒后自动打开...", "ok");
      window.setTimeout(() => window.open("http://127.0.0.1:9874", "_blank"), 3500);
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const activeStageMeta = PIPELINE_STAGES.find((s) => s.key === st?.stage);

  return (
    <div className="space-y-5 animate-enter">
      {/* Top Guided 4-Step Workflow Overview */}
      <div className="glass-card rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-forest-950">RVC v2 歌唱模型向导式训练室</h2>
            <p className="text-xs text-forest-700/75 mt-0.5">
              按以下 4 步即可零门槛炼出专属 48kHz 翻唱模型，全程自动守卫显存防爆卡。
            </p>
          </div>
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-2xl bg-amber-50/90 border border-amber-200 text-xs text-amber-900">
            <ShieldAlert className="w-4 h-4 text-amber-600" />
            <span>
              当前空闲显存 <b className="font-mono">{gpu?.vram_free_mb ?? "-"} MiB</b>
            </span>
          </div>
        </div>

        {/* 4 User-Facing Wizard Steps */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[
            {
              num: "1",
              title: "准备干声素材",
              sub: datasetReady ? "素材已通过体检" : "上传音频或选自动生成",
              done: datasetReady,
              active: !datasetReady && !isRunning,
            },
            {
              num: "2",
              title: "选择训练方案",
              sub: `${PRESETS.find((p) => p.key === preset)?.title || "自定义"} · ${totalEpochs} 轮`,
              done: datasetReady && nameValid,
              active: datasetReady && !isRunning && st?.status !== "completed",
            },
            {
              num: "3",
              title: "启动与实时盯盘",
              sub: isRunning ? `进行中 (${overallPct}%)` : st?.status === "completed" ? "训练已完成" : "自动切分→特征→训练",
              done: st?.status === "completed",
              active: isRunning,
            },
            {
              num: "4",
              title: "一键上架试唱",
              sub: `已有 ${(trainRvc?.experiments || []).length} 个实验模型`,
              done: (trainRvc?.experiments || []).some((e) => e.published),
              active: st?.status === "completed",
            },
          ].map((step) => (
            <div
              key={step.num}
              className={`rounded-2xl p-3 border transition-all flex items-start gap-2.5 ${
                step.active
                  ? "bg-forest-600 text-white border-forest-600 shadow-sm"
                  : step.done
                  ? "bg-emerald-50/90 text-emerald-950 border-emerald-200"
                  : "bg-white/70 text-forest-800 border-forest-900/10"
              }`}
            >
              <div
                className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 ${
                  step.active
                    ? "bg-white text-forest-700"
                    : step.done
                    ? "bg-emerald-600 text-white"
                    : "bg-forest-100 text-forest-700"
                }`}
              >
                {step.done && !step.active ? "✓" : step.num}
              </div>
              <div className="min-w-0">
                <div className="text-xs font-bold leading-tight">{step.title}</div>
                <div className={`text-[11px] truncate mt-0.5 ${step.active ? "text-emerald-100" : "text-forest-700/70"}`}>
                  {step.sub}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Main Split: Left Guided Steps 1 & 2 vs Right Live Step 3 Monitor */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left: Guided Config Steps 1 & 2 */}
        <div className="lg:col-span-6 space-y-4">
          {/* STEP 1 CARD */}
          <div className="glass-card rounded-3xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="w-6 h-6 rounded-full bg-forest-600 text-white text-xs font-bold flex items-center justify-center">
                  1
                </span>
                <h3 className="text-sm font-bold text-forest-950">命名模型并准备干声素材</h3>
              </div>
              <span className="text-[11px] text-forest-700/70">推荐 5~15 分钟无伴奏人声</span>
            </div>

            {/* Golden Tips Strip */}
            <div className="rounded-2xl bg-forest-50/85 border border-forest-200/80 px-3.5 py-2.5 text-[11px] text-forest-800 flex items-start gap-2">
              <Info className="w-4 h-4 text-forest-600 flex-shrink-0 mt-0.5" />
              <span>
                <b>出好音色的 3 条秘诀：</b>① 音频尽量纯净无背景音乐与大混响；② 包含说话与不同音高咬字更自然；③ 如果手头没有录音，直接选右侧「用 TTS 自动生成」即可！
              </span>
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-forest-800">给新模型起个名字（英文 / 数字 / 下划线）</label>
                {!nameValid && <span className="text-[11px] text-rose-600">仅支持 2~48 位英文数字和下划线</span>}
              </div>
              <input
                value={modelName}
                onChange={(e) => setModelName(e.target.value)}
                disabled={isRunning}
                placeholder="例如 MyChar_RVC_v2"
                className="w-full rounded-xl px-3.5 py-2 text-sm font-mono bg-white/90 border border-forest-900/15"
              />
            </div>

            {/* Source Choice Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <button
                disabled={isRunning}
                onClick={() => setDatasetMode("folder")}
                className={`p-3 rounded-2xl text-left border transition-all ${
                  datasetMode === "folder"
                    ? "bg-forest-600 text-white border-forest-600 shadow-sm"
                    : "bg-white/80 text-forest-900 border-forest-900/10 hover:bg-forest-50"
                }`}
              >
                <div className="flex items-center gap-2 text-xs font-bold">
                  <Upload className="w-4 h-4" /> 方式 A：导入干声音频
                </div>
                <p className={`text-[11px] mt-1 ${datasetMode === "folder" ? "text-emerald-100" : "text-forest-700/70"}`}>
                  批量上传 WAV/FLAC/MP3，或指定本机干声文件夹
                </p>
              </button>
              <button
                disabled={isRunning}
                onClick={() => setDatasetMode("tts_auto")}
                className={`p-3 rounded-2xl text-left border transition-all ${
                  datasetMode === "tts_auto"
                    ? "bg-ribbon-500 text-white border-ribbon-500 shadow-sm"
                    : "bg-white/80 text-forest-900 border-forest-900/10 hover:bg-ribbon-50/50"
                }`}
              >
                <div className="flex items-center gap-2 text-xs font-bold">
                  <Sparkles className="w-4 h-4" /> 方式 B：TTS 自动造训练集
                </div>
                <p className={`text-[11px] mt-1 ${datasetMode === "tts_auto" ? "text-orange-100" : "text-forest-700/70"}`}>
                  用当前说话模型自动合成 ~10 分钟纯净 48kHz 干声
                </p>
              </button>
            </div>

            {datasetMode === "folder" && (
              <div className="space-y-2.5">
                <label className="flex flex-col items-center justify-center gap-1.5 py-4 px-3 rounded-2xl border-2 border-dashed border-forest-300 bg-white/70 hover:bg-forest-50 cursor-pointer transition-colors">
                  <Upload className="w-5 h-5 text-forest-600" />
                  <span className="text-xs font-semibold text-forest-900">点击批量选择并上传干声音频文件</span>
                  <span className="text-[11px] text-forest-700/65">支持多选 .wav / .flac / .mp3 / .ogg，自动归档并体检</span>
                  <input
                    type="file"
                    multiple
                    accept=".wav,.mp3,.flac,.ogg,.m4a"
                    className="hidden"
                    onChange={(e) => handleUploadFiles(e.target.files)}
                  />
                </label>

                <div className="flex gap-2">
                  <input
                    value={datasetPath}
                    onChange={(e) => setDatasetPath(e.target.value)}
                    disabled={isRunning}
                    placeholder="或粘贴本机已有干声文件夹绝对路径..."
                    className="flex-1 rounded-xl px-3 py-2 text-xs font-mono bg-white/85 border border-forest-900/15"
                  />
                  <button
                    onClick={() => inspectFolder()}
                    className="px-3.5 py-2 rounded-xl bg-forest-50 hover:bg-forest-100 text-forest-800 text-xs font-semibold border border-forest-200 flex items-center gap-1 whitespace-nowrap"
                  >
                    <FolderSearch className="w-3.5 h-3.5" /> 体检目录
                  </button>
                </div>
              </div>
            )}

            {/* Dataset Health Feedback Card */}
            <div
              className={`rounded-2xl p-3 text-xs border flex items-start gap-2.5 ${
                datasetHealth.tone === "ok"
                  ? "bg-emerald-50/90 border-emerald-200 text-emerald-900"
                  : datasetHealth.tone === "warn"
                  ? "bg-amber-50/90 border-amber-200 text-amber-900"
                  : datasetHealth.tone === "err"
                  ? "bg-rose-50/90 border-rose-200 text-rose-900"
                  : "bg-slate-50/80 border-slate-200 text-slate-700"
              }`}
            >
              {datasetHealth.tone === "ok" ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-600 flex-shrink-0 mt-0.5" />
              ) : (
                <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" />
              )}
              <div>
                <div className="font-bold">{datasetHealth.title}</div>
                <div className="opacity-85 mt-0.5">{datasetHealth.detail}</div>
              </div>
            </div>
          </div>

          {/* STEP 2 CARD */}
          <div className="glass-card rounded-3xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="w-6 h-6 rounded-full bg-forest-600 text-white text-xs font-bold flex items-center justify-center">
                  2
                </span>
                <h3 className="text-sm font-bold text-forest-950">选择训练方案</h3>
              </div>
              <button
                onClick={() => setShowAdvanced((v) => !v)}
                className="inline-flex items-center gap-1 text-xs text-forest-700 hover:text-forest-950 font-medium"
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                {showAdvanced ? "收起高级参数" : "高级微调参数"}
                {showAdvanced ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
              </button>
            </div>

            {/* 3 One-Click Scenario Presets */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              {PRESETS.map((p) => {
                const active = preset === p.key;
                return (
                  <button
                    key={p.key}
                    disabled={isRunning}
                    onClick={() => applyPreset(p.key)}
                    className={`p-3 rounded-2xl text-left border transition-all flex flex-col justify-between gap-2 ${
                      active
                        ? "bg-forest-50 border-forest-500 ring-2 ring-forest-500/20"
                        : "bg-white/80 border-forest-900/10 hover:bg-white"
                    }`}
                  >
                    <div>
                      <div className="flex items-center justify-between gap-1">
                        <span className="text-xs font-bold text-forest-950">{p.title}</span>
                        <span
                          className={`px-1.5 py-0.5 rounded-md text-[10px] font-mono font-semibold ${
                            active ? "bg-forest-600 text-white" : "bg-forest-100 text-forest-700"
                          }`}
                        >
                          {p.badge}
                        </span>
                      </div>
                      <p className="text-[11px] text-forest-700/75 mt-1 leading-relaxed">{p.desc}</p>
                    </div>
                    <div className="text-[10px] font-mono text-forest-700/80 pt-1 border-t border-forest-900/10">
                      预计耗时：{p.eta}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Collapsible Advanced Settings with Plain-Chinese Explanations */}
            {showAdvanced && (
              <div className="rounded-2xl bg-white/75 border border-forest-900/10 p-3.5 space-y-3">
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
                  <label className="space-y-1">
                    <span className="text-forest-900 font-semibold">总轮数 Epochs</span>
                    <input
                      type="number"
                      min={2}
                      max={1000}
                      value={totalEpochs}
                      onChange={(e) => setTotalEpochs(Number(e.target.value))}
                      className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                    />
                    <span className="text-[10px] text-forest-700/65 block">过高会电音过拟合</span>
                  </label>
                  <label className="space-y-1">
                    <span className="text-forest-900 font-semibold">检查点间隔</span>
                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={saveEvery}
                      onChange={(e) => setSaveEvery(Number(e.target.value))}
                      className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                    />
                    <span className="text-[10px] text-forest-700/65 block">每 N 轮存一次权重</span>
                  </label>
                  <label className="space-y-1">
                    <span className="text-forest-900 font-semibold">Batch Size</span>
                    <input
                      type="number"
                      min={2}
                      max={16}
                      value={batchSize}
                      onChange={(e) => setBatchSize(Number(e.target.value))}
                      className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                    />
                    <span className="text-[10px] text-forest-700/65 block">8GB 显卡建议 6~8</span>
                  </label>
                  <label className="space-y-1">
                    <span className="text-forest-900 font-semibold">目标采样率</span>
                    <select
                      value={sampleRate}
                      onChange={(e) => setSampleRate(e.target.value)}
                      className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                    >
                      <option value="48000">48000 Hz (歌唱最佳)</option>
                      <option value="40000">40000 Hz</option>
                      <option value="32000">32000 Hz</option>
                    </select>
                  </label>
                  <label className="space-y-1">
                    <span className="text-forest-900 font-semibold">音高提取算法</span>
                    <select
                      value={f0Method}
                      onChange={(e) => setF0Method(e.target.value)}
                      className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                    >
                      <option value="rmvpe">rmvpe (抗破音最佳)</option>
                      <option value="fcpe">fcpe (速度更快)</option>
                    </select>
                  </label>
                </div>

                <label className="flex items-center gap-2 cursor-pointer text-xs text-forest-700 pt-1">
                  <input
                    type="checkbox"
                    checked={cleanup}
                    onChange={(e) => setCleanup(e.target.checked)}
                    className="accent-ribbon-500 w-4 h-4"
                  />
                  若已有同名实验，清空旧检查点从第 1 轮重新训练 (--cleanup)
                </label>
              </div>
            )}

            <label className="flex items-center gap-2 cursor-pointer text-xs text-forest-900 font-medium bg-amber-50/70 border border-amber-200/80 rounded-xl px-3 py-2">
              <input
                type="checkbox"
                checked={autoPauseTts}
                onChange={(e) => setAutoPauseTts(e.target.checked)}
                className="accent-forest-600 w-4 h-4"
              />
              开启 8GB 显存守卫：训练前自动暂停 9880 语音释放显存，训完自动恢复（强烈推荐）
            </label>

            {/* Pre-Flight Checklist & Big Launch Button */}
            <div className="space-y-2.5 pt-1">
              <div className="flex flex-wrap gap-2 text-[11px]">
                <span className={`px-2 py-0.5 rounded-full font-medium ${nameValid ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-700"}`}>
                  {nameValid ? "✓" : "✗"} 模型名合法
                </span>
                <span className={`px-2 py-0.5 rounded-full font-medium ${datasetReady ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                  {datasetReady ? "✓" : "○"} 素材已就绪
                </span>
                <span className="px-2 py-0.5 rounded-full font-medium bg-emerald-100 text-emerald-800">
                  ✓ {sampleRate}Hz · {totalEpochs} 轮
                </span>
              </div>

              {!isRunning ? (
                <button
                  disabled={!canStart}
                  onClick={startTrain}
                  className="w-full py-3 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-sm font-semibold flex items-center justify-center gap-2 shadow-sm disabled:opacity-45 disabled:cursor-not-allowed transition-all"
                >
                  <Play className="w-4 h-4 fill-current" />
                  {datasetReady ? "开始全自动一键训练" : "请先在步骤 1 导入素材或选择自动生成"}
                </button>
              ) : (
                <button
                  onClick={stopTrain}
                  className="w-full py-3 rounded-2xl bg-rose-500 hover:bg-rose-600 text-white text-sm font-semibold flex items-center justify-center gap-2"
                >
                  <Square className="w-4 h-4 fill-current" /> 安全停止训练并立即释放显存
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Right: Step 3 Live Progress, Plain-Chinese Stage Guide & Loss Curve */}
        <div className="lg:col-span-6 glass-card rounded-3xl p-5 flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="w-6 h-6 rounded-full bg-forest-600 text-white text-xs font-bold flex items-center justify-center">
                3
              </span>
              <div>
                <h3 className="text-sm font-bold text-forest-950">实时训练进度与 Loss 监控</h3>
                <p className="text-xs text-forest-700/75">{st?.message || "配置好左侧步骤 1~2 后点击启动"}</p>
              </div>
            </div>
            <div className="flex gap-2 font-mono text-xs">
              <span className="px-2.5 py-1 rounded-xl bg-forest-100 text-forest-800">
                Epoch {st?.current_epoch || 0}/{st?.total_epochs || totalEpochs}
              </span>
              <span className="px-2.5 py-1 rounded-xl bg-ribbon-50 text-ribbon-600">
                最低 Loss: {st?.lowest_loss ?? "-"}
              </span>
            </div>
          </div>

          {/* Visual Overall Progress Bar + Stage Explanation */}
          <div className="rounded-2xl bg-white/75 border border-forest-900/10 p-3.5 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-bold text-forest-900">
                {isRunning
                  ? `正在执行：${activeStageMeta?.label || st?.stage}`
                  : st?.status === "completed"
                  ? "✅ 训练全部完成！请到下方步骤 4 一键上架"
                  : "等待开始"}
              </span>
              <span className="font-mono font-bold text-forest-700">{overallPct}%</span>
            </div>
            <div className="h-2.5 rounded-full bg-forest-100 overflow-hidden">
              <div
                className="h-full rounded-full bg-gradient-to-r from-forest-500 to-ribbon-500 transition-all duration-500"
                style={{ width: `${overallPct}%` }}
              />
            </div>
            <div className="grid grid-cols-4 sm:grid-cols-7 gap-1 pt-1">
              {PIPELINE_STAGES.map((s, idx) => {
                const active = st?.stage === s.key;
                const passed = st?.status === "completed" || (stageIdx >= 0 && idx < stageIdx);
                return (
                  <div
                    key={s.key}
                    title={s.tip}
                    className={`px-1.5 py-1 rounded-lg text-[10px] font-medium text-center truncate ${
                      active
                        ? "bg-forest-600 text-white"
                        : passed
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-forest-50/70 text-forest-700/60"
                    }`}
                  >
                    {s.label}
                  </div>
                );
              })}
            </div>
            {activeStageMeta && isRunning && (
              <div className="text-[11px] text-forest-700/85 bg-forest-50/80 rounded-xl px-2.5 py-1.5">
                💡 {activeStageMeta.tip}
              </div>
            )}
          </div>

          {/* Loss Curve */}
          <div className="h-52 w-full bg-white/60 rounded-2xl p-2 border border-forest-900/10">
            {(trainRvc?.metrics?.length || 0) === 0 ? (
              <div className="h-full flex flex-col items-center justify-center text-center px-6 gap-1.5 text-xs text-forest-700/65">
                <Zap className="w-5 h-5 text-forest-400" />
                <span>启动训练后，每个 Epoch 的 Generator Loss / Mel Loss 曲线将在此实时绘制</span>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={trainRvc?.metrics || []}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(47,120,76,0.12)" />
                  <XAxis dataKey="epoch" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Line type="monotone" dataKey="loss_g" name="Gen Loss" stroke="#2f784c" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="lowest_loss" name="Lowest Loss" stroke="#e07a5f" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="loss_mel" name="Mel Loss" stroke="#3b82f6" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            )}
          </div>

          {/* Plain-Chinese Loss Reading Guide */}
          <div className="rounded-xl bg-forest-50/80 border border-forest-200/80 px-3 py-2 text-[11px] text-forest-800 flex items-start gap-2">
            <HelpCircle className="w-3.5 h-3.5 text-forest-600 flex-shrink-0 mt-0.5" />
            <span>
              <b>怎么看曲线：</b>Loss 持续走低并在后期平缓波动代表模型已收敛；不必盲目追求超高轮数（过拟合会让高音发尖、发脆）。
            </span>
          </div>

          {/* Terminal Output */}
          <div className="h-44 overflow-y-auto rounded-2xl bg-[#16261d] text-[#d9f0e2] p-3 font-mono text-[11px] leading-relaxed">
            {(trainRvc?.logs?.length || 0) === 0 ? (
              <div className="text-forest-300/60 py-12 text-center">等待训练日志输出...</div>
            ) : (
              trainRvc?.logs.map((l, idx) => (
                <div key={idx} className="whitespace-pre-wrap break-all">
                  <span className="text-emerald-400/70 mr-2">[{l.ts}]</span>
                  <span className={l.level === "error" ? "text-rose-300" : "text-emerald-50/95"}>{l.text}</span>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* STEP 4: Trained Experiments & One-Click Publish */}
      <div className="glass-card rounded-3xl p-5 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="w-6 h-6 rounded-full bg-ribbon-500 text-white text-xs font-bold flex items-center justify-center">
              4
            </span>
            <h3 className="text-sm font-bold text-forest-950 flex items-center gap-1.5">
              <Rocket className="w-4 h-4 text-ribbon-500" />
              已训练 RVC 模型库 · 一键上架并试唱
            </h3>
          </div>
          <button
            onClick={onOpenPlayground}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-ribbon-50 hover:bg-ribbon-100 text-ribbon-600 border border-ribbon-200 text-xs font-semibold"
          >
            <Music2 className="w-3.5 h-3.5" /> 去试唱游乐场体验效果
          </button>
        </div>

        {(trainRvc?.experiments || []).length === 0 ? (
          <div className="py-8 text-center text-xs text-forest-700/65">
            完成训练后，导出的 .pth 模型和 .index 音色索引会自动出现在这里，支持一键发布到 7860 翻唱服务与云端 QQ Bot。
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {(trainRvc?.experiments || []).map((exp) => (
              <div key={exp.model_name} className="rounded-2xl bg-white/80 border border-forest-900/10 p-3.5 flex flex-col gap-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-bold text-sm text-forest-950 truncate">{exp.model_name}</div>
                    <div className="text-[11px] font-mono text-forest-700/70 truncate">
                      {exp.latest_pth_name || "未导出 .pth"} ({exp.pth_size_mb} MB) · index {exp.index_size_mb} MB
                    </div>
                  </div>
                  {exp.published && (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] bg-emerald-100 text-emerald-800 font-medium whitespace-nowrap">
                      <CheckCircle2 className="w-3 h-3" /> 已上架
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <input
                    value={aliasMap[exp.model_name] ?? exp.model_name}
                    onChange={(e) => setAliasMap((p) => ({ ...p, [exp.model_name]: e.target.value }))}
                    placeholder="QQ 点歌展示别名"
                    className="flex-1 rounded-xl px-2.5 py-1.5 text-xs bg-white border border-forest-900/15"
                  />
                  <button
                    disabled={!exp.latest_pth}
                    onClick={() => publishModel(exp.model_name, false)}
                    className="px-3 py-1.5 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-medium disabled:opacity-50 whitespace-nowrap"
                  >
                    上架本地 7860
                  </button>
                  <button
                    disabled={!exp.latest_pth}
                    onClick={() => publishModel(exp.model_name, true)}
                    className="px-3 py-1.5 rounded-xl bg-ribbon-500 hover:bg-ribbon-600 text-white text-xs font-medium disabled:opacity-50 whitespace-nowrap"
                  >
                    上架并同步云端
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* GPT-SoVITS v5 Speaking Model Guided Workflow Card */}
      <div className="glass-card rounded-3xl p-5 space-y-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-2xl bg-forest-100 text-forest-700">
              <Mic2 className="w-5 h-5" />
            </div>
            <div>
              <div className="text-sm font-bold text-forest-950">GPT-SoVITS v5 说话语音模型微调指南</div>
              <div className="text-xs text-forest-700/75">
                想让 Bot 学会一个全新角色的说话音色？按下面 4 步在 9874 面板微调后，回到「角色与词典」一键导入热切换即可。
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {onSwitchToGsv && (
              <button
                onClick={onSwitchToGsv}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold shadow-sm"
              >
                <Sparkles className="w-3.5 h-3.5" /> 切换到原生 GPT-SoVITS v5 训练室
              </button>
            )}
            <button
              onClick={openGsvWebUI}
              className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white hover:bg-forest-50 text-forest-800 border border-forest-200 text-xs font-semibold"
            >
              <ExternalLink className="w-3.5 h-3.5" /> 原版 9874 面板
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
          {[
            { n: "① 切片去伴奏", d: "准备 1~5 分钟清晰角色台词，在 0-前置工具中切片" },
            { n: "② ASR 自动打标", d: "自动识别每条干声文本，在打标工具中校正错别字" },
            { n: "③ 特征提取", d: "版本选 v5dev，一键执行 1a/1b/1c 提取语音特征" },
            { n: "④ LoRA 微调上架", d: "训练 SoVITS LoRA + GPT 后，在「角色与词典」新建档案启用" },
          ].map((x) => (
            <div key={x.n} className="rounded-2xl bg-white/75 border border-forest-900/10 p-3">
              <div className="font-bold text-forest-900">{x.n}</div>
              <div className="text-[11px] text-forest-700/75 mt-1 leading-relaxed">{x.d}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
