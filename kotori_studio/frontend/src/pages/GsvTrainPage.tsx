import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FileText,
  Filter,
  FolderInput,
  HelpCircle,
  Info,
  Mic2,
  Pause,
  Play,
  RefreshCw,
  Save,
  Scissors,
  Search,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Square,
  Star,
  Trash2,
  Upload,
  UserPlus,
  Wand2,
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
import {
  apiFetch,
  apiPost,
  GSVAnnotationRow,
  GSVProjectInfo,
  LocalGPU,
  TrainGSVFullState,
} from "../api";

interface Props {
  trainGsv: TrainGSVFullState | null;
  gpu?: LocalGPU;
  onRefresh: () => void;
  onOpenPlayground: () => void;
  onOpenAssets: () => void;
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

const GSV_STAGES = [
  { key: "vram_guard", label: "显存守卫", tip: "自动暂停 9880 释放约 4.4GB 显存，保障 8GB 显卡稳定训练" },
  { key: "uvr", label: "UVR 提纯", tip: "分离去除背景音乐和混响，提取干净干声" },
  { key: "slice", label: "智能切片", tip: "按静音间隔切分成 3~10 秒标准 32kHz 语音片段" },
  { key: "asr", label: "ASR 识别", tip: "自动识别每段语音台词并生成标准 .list 标注文件" },
  { key: "1a", label: "1a 文本", tip: "提取音素序列与中文/日文 RoBERTa 语义特征" },
  { key: "1b", label: "1b 声学", tip: "提取 Chinese-HuBERT 自监督语音表征" },
  { key: "1c", label: "1c 语义", tip: "提取 25Hz 离散语义 Token 供 GPT 建模" },
  { key: "sovits", label: "SoVITS LoRA", tip: "微调 v5 声码器/音色解码器 LoRA 权重" },
  { key: "gpt", label: "GPT S1", tip: "微调说话语调、停顿与语气韵律模型" },
  { key: "done", label: "完成", tip: "全部任务完成，可一键注册为新角色档案" },
];

type GsvPresetKey = "quick" | "standard" | "fine";

const GSV_PRESETS: {
  key: GsvPresetKey;
  title: string;
  badge: string;
  desc: string;
  sovitsEpochs: number;
  sovitsSave: number;
  gptEpochs: number;
  gptSave: number;
  loraRank: number;
  eta: string;
}[] = [
  {
    key: "quick",
    title: "快速试炼",
    badge: "S2:2轮 · GPT:8轮",
    desc: "快速验证标注质量与声线方向，适合 1~2 分钟小素材",
    sovitsEpochs: 2,
    sovitsSave: 1,
    gptEpochs: 8,
    gptSave: 4,
    loraRank: 32,
    eta: "约 5~8 分钟",
  },
  {
    key: "standard",
    title: "标准推荐",
    badge: "S2:4轮 · GPT:15轮",
    desc: "v5dev 黄金甜点配置，自然度与像真度最均衡",
    sovitsEpochs: 4,
    sovitsSave: 2,
    gptEpochs: 15,
    gptSave: 5,
    loraRank: 32,
    eta: "约 10~15 分钟",
  },
  {
    key: "fine",
    title: "细节精调",
    badge: "S2:6轮 · GPT:20轮",
    desc: "更高 LoRA 秩捕捉尾音语气（建议 5 分钟以上干净素材）",
    sovitsEpochs: 6,
    sovitsSave: 2,
    gptEpochs: 20,
    gptSave: 5,
    loraRank: 64,
    eta: "约 18~24 分钟",
  },
];

export const GsvTrainPage: React.FC<Props> = ({
  trainGsv,
  gpu,
  onRefresh,
  onOpenPlayground,
  onOpenAssets,
  onNotify,
}) => {
  const [expName, setExpName] = useState("MyChar_v5");
  const [version, setVersion] = useState<"v5dev" | "v5turbo">("v5dev");
  const [activeStep, setActiveStep] = useState<1 | 2 | 3 | 4>(1);
  const [project, setProject] = useState<GSVProjectInfo | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // Step 1: Import & Slice config
  const [importFolder, setImportFolder] = useState("");
  const [useUvr, setUseUvr] = useState(false);
  const [uvrPro, setUvrPro] = useState(false);
  const [skipSlice, setSkipSlice] = useState(false);
  const [sliceThreshold, setSliceThreshold] = useState(-34);
  const [sliceMinLen, setSliceMinLen] = useState(4000);
  const [showSliceAdv, setShowSliceAdv] = useState(false);

  // Step 2: ASR & Table Editor
  const [asrEngine, setAsrEngine] = useState<"fasterwhisper" | "funasr">("fasterwhisper");
  const [asrLang, setAsrLang] = useState("ja");
  const [asrModelSize, setAsrModelSize] = useState("medium");
  const [rows, setRows] = useState<GSVAnnotationRow[]>([]);
  const [dirty, setDirty] = useState(false);
  const [rowSearch, setRowSearch] = useState("");
  const [rowFilter, setRowFilter] = useState<"all" | "warn" | "empty" | "starred">("all");
  const [starredRefs, setStarredRefs] = useState<Record<string, boolean>>({});
  const [playingFile, setPlayingFile] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  // Step 3: Training config
  const [preset, setPreset] = useState<GsvPresetKey>("standard");
  const [runMode, setRunMode] = useState<"full" | "features_only" | "sovits_only" | "gpt_only">("full");
  const [sovitsEpochs, setSovitsEpochs] = useState(4);
  const [sovitsBatch, setSovitsBatch] = useState(2);
  const [sovitsSaveEvery, setSovitsSaveEvery] = useState(2);
  const [loraRank, setLoraRank] = useState(32);
  const [gradCkpt, setGradCkpt] = useState(true);
  const [gptEpochs, setGptEpochs] = useState(15);
  const [gptBatch, setGptBatch] = useState(4);
  const [gptSaveEvery, setGptSaveEvery] = useState(5);
  const [autoPauseTts, setAutoPauseTts] = useState(true);
  const [forceReextract, setForceReextract] = useState(false);
  const [showTrainAdv, setShowTrainAdv] = useState(false);

  // Step 4: Register character
  const [charDisplayName, setCharDisplayName] = useState("");
  const [charSubtitle, setCharSubtitle] = useState("");
  const [activateNow, setActivateNow] = useState(true);

  const st = trainGsv?.state;
  const isRunning = st?.status === "running";
  const nameValid = /^[0-9A-Za-z_-]{2,48}$/.test(expName.trim());
  const pretrainedOk =
    version === "v5turbo"
      ? trainGsv?.pretrained_v5turbo?.ready ?? true
      : trainGsv?.pretrained_v5dev?.ready ?? true;

  const loadProject = async (name: string, ver: string = version) => {
    const clean = name.trim();
    if (!/^[0-9A-Za-z_-]{2,48}$/.test(clean)) return;
    try {
      const [proj, ann] = await Promise.all([
        apiFetch<GSVProjectInfo>(`/api/train/gsv/project/${encodeURIComponent(clean)}?version=${ver}`),
        apiFetch<{ rows: GSVAnnotationRow[] }>(`/api/train/gsv/annotations/${encodeURIComponent(clean)}`),
      ]);
      setProject(proj);
      setRows(ann.rows || []);
      setDirty(false);
    } catch {
      // ignore if project doesn't exist yet
    }
  };

  useEffect(() => {
    loadProject(expName, version);
  }, [expName, version]);

  // Reload project automatically whenever a background stage finishes
  useEffect(() => {
    if (st?.status === "completed" && st.exp_name) {
      if (st.exp_name === expName.trim()) {
        loadProject(st.exp_name, version);
      }
      onRefresh();
    }
  }, [st?.status, st?.stage]);

  useEffect(() => {
    return () => {
      audioRef.current?.pause();
    };
  }, []);

  const applyPreset = (key: GsvPresetKey) => {
    const p = GSV_PRESETS.find((x) => x.key === key);
    if (!p) return;
    setPreset(key);
    setSovitsEpochs(p.sovitsEpochs);
    setSovitsSaveEvery(p.sovitsSave);
    setGptEpochs(p.gptEpochs);
    setGptSaveEvery(p.gptSave);
    setLoraRank(p.loraRank);
  };

  const togglePlayClip = (filename: string) => {
    if (playingFile === filename) {
      audioRef.current?.pause();
      setPlayingFile(null);
      return;
    }
    audioRef.current?.pause();
    const url = `/api/train/gsv/clip/${encodeURIComponent(expName.trim())}/${encodeURIComponent(filename)}`;
    const a = new Audio(url);
    audioRef.current = a;
    setPlayingFile(filename);
    a.onended = () => setPlayingFile(null);
    a.onerror = () => {
      setPlayingFile(null);
      onNotify("无法播放该音频切片", "err");
    };
    a.play().catch(() => setPlayingFile(null));
  };

  const handleUploadRaw = async (files: FileList | null) => {
    if (!files || !files.length) return;
    if (!nameValid) {
      onNotify("请先输入合法的英文/数字项目名", "err");
      return;
    }
    setBusy("upload");
    try {
      const fd = new FormData();
      fd.append("exp_name", expName.trim());
      Array.from(files).forEach((f) => fd.append("files", f));
      const r = await fetch("/api/train/gsv/upload-raw", { method: "POST", body: fd });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "上传失败");
      setProject(data.project);
      onNotify(`已上传 ${data.saved} 条原始音频 (${data.project.raw.total_min} 分钟)`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleImportFolder = async () => {
    if (!importFolder.trim()) {
      onNotify("请输入本地音频文件夹路径", "err");
      return;
    }
    setBusy("import");
    try {
      const res = await apiPost("/api/train/gsv/import-folder", {
        exp_name: expName.trim(),
        folder: importFolder.trim(),
      });
      setProject(res.project);
      onNotify(`已导入 ${res.copied} 条音频素材 (${res.project.raw.total_min} 分钟)`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handlePreprocessAudio = async () => {
    setBusy("slice");
    try {
      await apiPost("/api/train/gsv/preprocess-audio", {
        exp_name: expName.trim(),
        use_uvr: useUvr,
        uvr_pro: uvrPro,
        skip_slice: skipSlice,
        threshold: sliceThreshold,
        min_length: sliceMinLen,
        auto_pause_tts: autoPauseTts,
      });
      onNotify("已启动音频预处理与 32kHz 切片！请留意下方实时进度", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleRunAsr = async () => {
    setBusy("asr");
    try {
      await apiPost("/api/train/gsv/asr", {
        exp_name: expName.trim(),
        engine: asrEngine,
        language: asrLang,
        model_size: asrModelSize,
        precision: "float16",
        auto_pause_tts: autoPauseTts,
      });
      onNotify("已启动 ASR 自动语音识别！首次运行会自动下载所选识别模型", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const handleUploadList = async (file: File | null) => {
    if (!file) return;
    setBusy("list_up");
    try {
      const fd = new FormData();
      fd.append("exp_name", expName.trim());
      fd.append("file", file);
      const r = await fetch("/api/train/gsv/upload-list", { method: "POST", body: fd });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "导入标注文件失败");
      setRows(data.annotations?.rows || []);
      setDirty(false);
      await loadProject(expName, version);
      onNotify(`已导入 ${data.count} 条 .list 标注记录`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const saveAnnotations = async (deleteRemoved = false) => {
    setBusy("save_ann");
    try {
      const res = await apiPost(`/api/train/gsv/annotations/${encodeURIComponent(expName.trim())}`, {
        rows,
        delete_removed_files: deleteRemoved,
      });
      setDirty(false);
      await loadProject(expName, version);
      onNotify(`已保存 ${res.saved_count} 条有效台词标注到 .list`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const pruneBadRows = () => {
    const before = rows.length;
    const kept = rows.filter(
      (r) => r.exists && r.text.trim().length > 0 && r.duration_sec >= 1.2 && r.duration_sec <= 14.0
    );
    setRows(kept);
    setDirty(true);
    onNotify(`已过滤 ${before - kept.length} 条空白或过短/过长片段，记得点击「保存标注表」`, "ok");
  };

  const startTraining = async () => {
    if (dirty) {
      await saveAnnotations(false);
    }
    setBusy("train");
    try {
      await apiPost("/api/train/gsv/start", {
        exp_name: expName.trim(),
        version,
        run_mode: runMode,
        sovits_epochs: sovitsEpochs,
        sovits_batch: sovitsBatch,
        sovits_save_every: sovitsSaveEvery,
        lora_rank: loraRank,
        grad_ckpt: gradCkpt,
        gpt_epochs: gptEpochs,
        gpt_batch: gptBatch,
        gpt_save_every: gptSaveEvery,
        auto_pause_tts: autoPauseTts,
        force_reextract: forceReextract,
      });
      onNotify("GPT-SoVITS v5 训练流水线已启动！", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const stopTask = async () => {
    try {
      await apiPost("/api/train/gsv/stop");
      onNotify("正在安全停止训练进程并释放显存...", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const registerCharacter = async () => {
    setBusy("register");
    try {
      const starred = Object.entries(starredRefs)
        .filter(([, v]) => v)
        .map(([k]) => k);
      const res = await apiPost("/api/train/gsv/register-character", {
        exp_name: expName.trim(),
        display_name: charDisplayName.trim() || expName.trim(),
        subtitle: charSubtitle.trim(),
        version,
        activate_now: activateNow,
        ref_filenames: starred.length ? starred : null,
      });
      onNotify(res.message, "ok");
      onRefresh();
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setBusy(null);
    }
  };

  const openNativeWebUI = async () => {
    try {
      await apiPost("/api/services/gsv_webui/start");
      onNotify("正在启动原版 9874 WebUI，3 秒后打开...", "ok");
      window.setTimeout(() => window.open("http://127.0.0.1:9874", "_blank"), 3500);
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const filteredRows = useMemo(() => {
    const q = rowSearch.trim().toLowerCase();
    return rows.filter((r) => {
      if (rowFilter === "warn" && r.duration_sec >= 1.5 && r.duration_sec <= 12.0 && r.exists) return false;
      if (rowFilter === "empty" && r.text.trim().length > 0) return false;
      if (rowFilter === "starred" && !starredRefs[r.filename]) return false;
      if (!q) return true;
      return r.text.toLowerCase().includes(q) || r.filename.toLowerCase().includes(q);
    });
  }, [rows, rowSearch, rowFilter, starredRefs]);

  const validAnnCount = useMemo(
    () => rows.filter((r) => r.exists && r.text.trim().length > 0).length,
    [rows]
  );

  const step1Done = (project?.sliced?.file_count || 0) > 0;
  const step2Done = (project?.annotations?.valid || 0) >= 2;
  const step3Done = Boolean(project?.weights?.latest_sovits && project?.weights?.latest_gpt);
  const activeStageMeta = GSV_STAGES.find((s) => s.key === st?.stage);

  return (
    <div className="space-y-5 animate-enter">
      {/* Top Project Selector + 4-Step Wizard Header */}
      <div className="glass-card rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-forest-950 flex items-center gap-2">
              <Mic2 className="w-4 h-4 text-forest-600" />
              GPT-SoVITS v5 说话语音模型原生训练室
            </h2>
            <p className="text-xs text-forest-700/75 mt-0.5">
              1~5 分钟角色干声即可练出 48kHz 高保真说话声线：切片提纯 → 表格校对 → 1a/1b/1c + v5 LoRA/GPT → 一键上架。
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <span
              className={`px-2.5 py-1 rounded-xl text-xs font-medium border ${
                pretrainedOk
                  ? "bg-emerald-50 text-emerald-800 border-emerald-200"
                  : "bg-rose-50 text-rose-700 border-rose-200"
              }`}
            >
              {pretrainedOk ? `✓ ${version} 预训练底模就绪` : `✗ 缺少 ${version} 底模`}
            </span>
            <div className="flex items-center gap-1.5 px-3 py-1 rounded-xl bg-amber-50/90 border border-amber-200 text-xs text-amber-900">
              <ShieldAlert className="w-3.5 h-3.5 text-amber-600" />
              <span>
                空闲显存 <b className="font-mono">{gpu?.vram_free_mb ?? "-"} MiB</b>
              </span>
            </div>
            <button
              onClick={openNativeWebUI}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-xl bg-white hover:bg-forest-50 text-forest-700 border border-forest-200 text-xs"
              title="如需使用原版 Gradio 高级面板可一键拉起"
            >
              <ExternalLink className="w-3 h-3" /> 原版 9874
            </button>
          </div>
        </div>

        {/* Project Switcher Row */}
        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 text-xs bg-white/65 rounded-2xl p-3 border border-forest-900/10">
          <div className="md:col-span-5 space-y-1">
            <span className="font-semibold text-forest-800">新建或输入项目名（英文/数字/下划线）</span>
            <div className="flex gap-2">
              <input
                value={expName}
                onChange={(e) => setExpName(e.target.value)}
                disabled={isRunning}
                placeholder="例如 MyChar_v5"
                className="flex-1 rounded-xl px-3 py-1.5 font-mono bg-white border border-forest-900/15"
              />
              <button
                onClick={() => loadProject(expName, version)}
                className="px-2.5 py-1.5 rounded-xl bg-forest-50 hover:bg-forest-100 text-forest-800 border border-forest-200"
                title="刷新项目状态"
              >
                <RefreshCw className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="md:col-span-4 space-y-1">
            <span className="font-semibold text-forest-800">快速切换已有项目 / 已训模型</span>
            <select
              disabled={isRunning}
              value={(trainGsv?.projects || []).some((p) => p.exp_name === expName) ? expName : ""}
              onChange={(e) => e.target.value && setExpName(e.target.value)}
              className="w-full rounded-xl px-3 py-1.5 font-mono bg-white border border-forest-900/15"
            >
              <option value="">-- 选择已有项目 ({(trainGsv?.projects || []).length}) --</option>
              {(trainGsv?.projects || []).map((pr) => (
                <option key={pr.exp_name} value={pr.exp_name}>
                  {pr.exp_name} ({pr.weights.latest_sovits ? "已出权重" : `${pr.sliced.file_count}切片`})
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-3 space-y-1">
            <span className="font-semibold text-forest-800">模型版本</span>
            <div className="grid grid-cols-2 gap-1.5">
              {(["v5dev", "v5turbo"] as const).map((v) => (
                <button
                  key={v}
                  disabled={isRunning}
                  onClick={() => setVersion(v)}
                  className={`py-1.5 rounded-xl font-mono font-semibold border transition-colors ${
                    version === v
                      ? "bg-forest-600 text-white border-forest-600"
                      : "bg-white text-forest-800 border-forest-900/10"
                  }`}
                >
                  {v}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Clickable 4-Step Interactive Wizard Tabs */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {[
            {
              step: 1 as const,
              title: "① 素材导入与切片",
              sub: step1Done
                ? `已切出 ${project?.sliced.file_count} 条 (${project?.sliced.total_min}m)`
                : project?.raw.file_count
                ? `已传 ${project.raw.file_count} 条待切片`
                : "上传音频 / 可选去伴奏",
              done: step1Done,
            },
            {
              step: 2 as const,
              title: "② ASR 打标与校对表",
              sub: step2Done
                ? `已标注 ${project?.annotations.valid} 条有效台词`
                : "自动识别 + 试听改字",
              done: step2Done,
            },
            {
              step: 3 as const,
              title: "③ 特征提取与 v5 训练",
              sub:
                isRunning && st?.exp_name === expName.trim()
                  ? `执行中：${activeStageMeta?.label || st.stage}`
                  : step3Done
                  ? "SoVITS + GPT 权重已生成"
                  : "1a/1b/1c → LoRA → GPT",
              done: step3Done,
            },
            {
              step: 4 as const,
              title: "④ 注册新声线并启用",
              sub: step3Done ? "可一键加入角色资产库" : "训完后绑定参考干声",
              done: false,
            },
          ].map((item) => {
            const active = activeStep === item.step;
            return (
              <button
                key={item.step}
                onClick={() => setActiveStep(item.step)}
                className={`rounded-2xl p-3 border text-left transition-all flex items-start gap-2.5 ${
                  active
                    ? "bg-forest-600 text-white border-forest-600 shadow-sm"
                    : item.done
                    ? "bg-emerald-50/90 text-emerald-950 border-emerald-200 hover:bg-emerald-100/70"
                    : "bg-white/75 text-forest-900 border-forest-900/10 hover:bg-white"
                }`}
              >
                <div
                  className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 ${
                    active
                      ? "bg-white text-forest-700"
                      : item.done
                      ? "bg-emerald-600 text-white"
                      : "bg-forest-100 text-forest-700"
                  }`}
                >
                  {item.done && !active ? "✓" : item.step}
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-bold leading-tight">{item.title}</div>
                  <div className={`text-[11px] truncate mt-0.5 ${active ? "text-emerald-100" : "text-forest-700/70"}`}>
                    {item.sub}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Global Live Status Strip when a GSV task is active */}
      {isRunning && (
        <div className="glass-card rounded-2xl p-4 border-l-4 border-l-ribbon-500 flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-0.5">
            <div className="text-sm font-bold text-forest-950 flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-ribbon-500 animate-ping" />
              正在运行 [{st?.exp_name}] · {activeStageMeta?.label || st?.stage}
            </div>
            <div className="text-xs text-forest-700/85">{st?.message}</div>
          </div>
          <button
            onClick={stopTask}
            className="px-3.5 py-2 rounded-xl bg-rose-500 hover:bg-rose-600 text-white text-xs font-semibold flex items-center gap-1.5"
          >
            <Square className="w-3.5 h-3.5 fill-current" /> 安全停止并释放显存
          </button>
        </div>
      )}

      {/* ==================== STEP 1: Raw Audio Import & Smart Slicing ==================== */}
      {activeStep === 1 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 glass-card rounded-3xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-forest-950 flex items-center gap-2">
                <Scissors className="w-4 h-4 text-forest-600" />
                步骤 1：导入角色干声并自动切片
              </h3>
              <span className="text-[11px] font-mono text-forest-700/75">
                原始素材：{project?.raw.file_count || 0} 条 ({project?.raw.total_min || 0} 分钟)
              </span>
            </div>

            <div className="rounded-2xl bg-forest-50/85 border border-forest-200/80 px-3.5 py-2.5 text-[11px] text-forest-800 flex items-start gap-2">
              <Info className="w-4 h-4 text-forest-600 flex-shrink-0 mt-0.5" />
              <span>
                <b>GPT-SoVITS v5 小样本优势：</b>只需 <b>1~5 分钟</b>清晰的角色台词（无背景音乐、单人说话）就能微调出极高还原度；如果原视频/录音带伴奏或混响，勾上下方的 UVR5 提纯即可。
              </span>
            </div>

            <label className="flex flex-col items-center justify-center gap-1.5 py-5 px-4 rounded-2xl border-2 border-dashed border-forest-300 bg-white/75 hover:bg-forest-50 cursor-pointer transition-colors">
              <Upload className="w-5 h-5 text-forest-600" />
              <span className="text-xs font-semibold text-forest-900">点击批量上传角色语音文件到项目 [{expName}]</span>
              <span className="text-[11px] text-forest-700/65">支持多选 .wav / .flac / .mp3 / .ogg / .m4a</span>
              <input
                type="file"
                multiple
                accept=".wav,.mp3,.flac,.ogg,.m4a"
                className="hidden"
                onChange={(e) => handleUploadRaw(e.target.files)}
              />
            </label>

            <div className="flex gap-2">
              <input
                value={importFolder}
                onChange={(e) => setImportFolder(e.target.value)}
                placeholder="或输入本机干声文件夹路径一键批量导入..."
                className="flex-1 rounded-xl px-3 py-2 text-xs font-mono bg-white/90 border border-forest-900/15"
              />
              <button
                disabled={busy !== null}
                onClick={handleImportFolder}
                className="px-3.5 py-2 rounded-xl bg-forest-50 hover:bg-forest-100 text-forest-800 border border-forest-200 text-xs font-semibold flex items-center gap-1.5 whitespace-nowrap"
              >
                <FolderInput className="w-3.5 h-3.5" /> 导入目录
              </button>
            </div>

            <div className="space-y-2 pt-1 text-xs">
              <label className="flex items-center gap-2 cursor-pointer text-forest-900 font-medium">
                <input
                  type="checkbox"
                  checked={useUvr}
                  onChange={(e) => setUseUvr(e.target.checked)}
                  className="accent-forest-600 w-4 h-4"
                />
                音频带背景音乐或混响？切片前先用 UVR5 提纯干净人声
              </label>
              {useUvr && (
                <label className="flex items-center gap-2 cursor-pointer text-forest-700 pl-6">
                  <input
                    type="checkbox"
                    checked={uvrPro}
                    onChange={(e) => setUvrPro(e.target.checked)}
                    className="accent-ribbon-500 w-4 h-4"
                  />
                  使用 3-Pass BS-RoFormer 高精度提纯（更干净，速度较慢）
                </label>
              )}
              <label className="flex items-center gap-2 cursor-pointer text-forest-800">
                <input
                  type="checkbox"
                  checked={skipSlice}
                  onChange={(e) => setSkipSlice(e.target.checked)}
                  className="accent-forest-600 w-4 h-4"
                />
                我的素材已经是 3~10 秒单句短音频，跳过静音切片（仅统一转 32kHz WAV）
              </label>
            </div>

            {!skipSlice && (
              <div>
                <button
                  onClick={() => setShowSliceAdv((v) => !v)}
                  className="text-xs text-forest-700 hover:text-forest-950 inline-flex items-center gap-1 font-medium"
                >
                  <SlidersHorizontal className="w-3.5 h-3.5" />
                  {showSliceAdv ? "收起切片参数" : "调整静音切片阈值"}
                  {showSliceAdv ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                </button>
                {showSliceAdv && (
                  <div className="grid grid-cols-2 gap-3 mt-2 p-3 rounded-2xl bg-white/75 border border-forest-900/10 text-xs">
                    <label className="space-y-1">
                      <span className="font-semibold text-forest-800">静音音量阈值 (dB)</span>
                      <input
                        type="number"
                        value={sliceThreshold}
                        onChange={(e) => setSliceThreshold(Number(e.target.value))}
                        className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                      />
                      <span className="text-[10px] text-forest-700/65">默认 -34，底噪大可调到 -28</span>
                    </label>
                    <label className="space-y-1">
                      <span className="font-semibold text-forest-800">每段最短时长 (ms)</span>
                      <input
                        type="number"
                        value={sliceMinLen}
                        onChange={(e) => setSliceMinLen(Number(e.target.value))}
                        className="w-full rounded-xl px-2.5 py-1.5 font-mono bg-white border border-forest-900/15"
                      />
                      <span className="text-[10px] text-forest-700/65">默认 4000ms (4秒)</span>
                    </label>
                  </div>
                )}
              </div>
            )}

            <div className="flex gap-2.5 pt-2">
              <button
                disabled={isRunning || busy !== null || !(project?.raw.file_count)}
                onClick={handlePreprocessAudio}
                className="flex-1 py-2.5 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-sm font-semibold flex items-center justify-center gap-2 shadow-sm disabled:opacity-45"
              >
                <Scissors className="w-4 h-4" />
                {skipSlice ? "转换为标准 32kHz 片段" : "开始自动切片预处理"}
              </button>
              {step1Done && (
                <button
                  onClick={() => setActiveStep(2)}
                  className="px-4 py-2.5 rounded-2xl bg-ribbon-500 hover:bg-ribbon-600 text-white text-sm font-semibold"
                >
                  下一步：ASR 打标 →
                </button>
              )}
            </div>
          </div>

          {/* Right: Project Data Overview + Live Logs */}
          <div className="lg:col-span-5 glass-card rounded-3xl p-5 flex flex-col gap-4">
            <h3 className="text-sm font-bold text-forest-950">当前项目资产状态</h3>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="rounded-2xl bg-white/80 border border-forest-900/10 p-3">
                <div className="text-forest-700/70">原始音频</div>
                <div className="text-lg font-bold font-mono text-forest-950 mt-0.5">
                  {project?.raw.file_count || 0} <span className="text-xs font-normal">条</span>
                </div>
                <div className="text-[11px] font-mono text-forest-700/70">{project?.raw.total_min || 0} 分钟</div>
              </div>
              <div className="rounded-2xl bg-white/80 border border-forest-900/10 p-3">
                <div className="text-forest-700/70">32kHz 切片结果</div>
                <div className="text-lg font-bold font-mono text-emerald-700 mt-0.5">
                  {project?.sliced.file_count || 0} <span className="text-xs font-normal">条</span>
                </div>
                <div className="text-[11px] font-mono text-forest-700/70">{project?.sliced.total_min || 0} 分钟</div>
              </div>
            </div>

            <div className="flex-1 min-h-[210px] max-h-64 overflow-y-auto rounded-2xl bg-[#16261d] text-[#d9f0e2] p-3 font-mono text-[11px] leading-relaxed">
              {(trainGsv?.logs?.length || 0) === 0 ? (
                <div className="text-forest-300/60 py-14 text-center">上传音频并点击切片后，实时日志将在此显示</div>
              ) : (
                trainGsv?.logs.map((l, idx) => (
                  <div key={idx} className="whitespace-pre-wrap break-all">
                    <span className="text-emerald-400/70 mr-2">[{l.ts}]</span>
                    <span className={l.level === "error" ? "text-rose-300" : "text-emerald-50/95"}>{l.text}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* ==================== STEP 2: ASR Auto-Label & Interactive Table Editor ==================== */}
      {activeStep === 2 && (
        <div className="space-y-4">
          {/* ASR Control Bar */}
          <div className="glass-card rounded-3xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-forest-950 flex items-center gap-2">
                  <Wand2 className="w-4 h-4 text-forest-600" />
                  步骤 2：ASR 自动打标 & 交互式台词校对表
                </h3>
                <p className="text-xs text-forest-700/75 mt-0.5">
                  逐条试听切片、修改错别字、剔除杂音/过短片段，并可给最干净的 4 条打星标作为角色参考干声。
                </p>
              </div>
              <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white hover:bg-forest-50 text-forest-800 border border-forest-200 text-xs font-medium cursor-pointer">
                <FileText className="w-3.5 h-3.5" /> 导入已有 .list 文件
                <input
                  type="file"
                  accept=".list,.txt"
                  className="hidden"
                  onChange={(e) => handleUploadList(e.target.files?.[0] || null)}
                />
              </label>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 text-xs items-end">
              <label className="sm:col-span-3 space-y-1">
                <span className="font-semibold text-forest-800">识别引擎</span>
                <select
                  value={asrEngine}
                  onChange={(e) => setAsrEngine(e.target.value as any)}
                  className="w-full rounded-xl px-3 py-2 bg-white border border-forest-900/15"
                >
                  <option value="fasterwhisper">Faster-Whisper (日/英/多语推荐)</option>
                  <option value="funasr">FunASR 达摩院 (纯中文极速)</option>
                </select>
              </label>
              <label className="sm:col-span-2 space-y-1">
                <span className="font-semibold text-forest-800">语种</span>
                <select
                  value={asrLang}
                  onChange={(e) => setAsrLang(e.target.value)}
                  className="w-full rounded-xl px-3 py-2 bg-white border border-forest-900/15"
                >
                  <option value="ja">日语 (JA)</option>
                  <option value="zh">中文 (ZH)</option>
                  <option value="en">英语 (EN)</option>
                  <option value="auto">自动检测</option>
                </select>
              </label>
              {asrEngine === "fasterwhisper" && (
                <label className="sm:col-span-3 space-y-1">
                  <span className="font-semibold text-forest-800">Whisper 模型精度</span>
                  <select
                    value={asrModelSize}
                    onChange={(e) => setAsrModelSize(e.target.value)}
                    className="w-full rounded-xl px-3 py-2 bg-white border border-forest-900/15"
                  >
                    <option value="medium">medium (快 · 显存省)</option>
                    <option value="large-v3-turbo">large-v3-turbo (推荐 · 准且快)</option>
                    <option value="large-v3">large-v3 (最高精度)</option>
                  </select>
                </label>
              )}
              <div className={asrEngine === "fasterwhisper" ? "sm:col-span-4" : "sm:col-span-7"}>
                <button
                  disabled={isRunning || busy !== null || !step1Done}
                  onClick={handleRunAsr}
                  className="w-full py-2 px-4 rounded-xl bg-forest-600 hover:bg-forest-700 text-white font-semibold flex items-center justify-center gap-1.5 disabled:opacity-45"
                >
                  <Sparkles className="w-4 h-4" />
                  {step1Done ? "一键执行 ASR 自动识别" : "请先完成步骤 1 切片"}
                </button>
              </div>
            </div>
          </div>

          {/* Interactive Transcript Table */}
          <div className="glass-card rounded-3xl p-5 space-y-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex items-center gap-2 flex-wrap">
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-forest-600/60 absolute left-2.5 top-1/2 -translate-y-1/2" />
                  <input
                    value={rowSearch}
                    onChange={(e) => setRowSearch(e.target.value)}
                    placeholder="搜索台词或文件名..."
                    className="pl-7 pr-3 py-1.5 text-xs rounded-xl bg-white border border-forest-900/15 w-44"
                  />
                </div>
                <div className="inline-flex items-center gap-1 bg-white/80 p-0.5 rounded-xl border border-forest-900/10 text-[11px]">
                  <Filter className="w-3 h-3 text-forest-600 ml-1.5" />
                  {[
                    { k: "all" as const, l: `全部 (${rows.length})` },
                    { k: "warn" as const, l: "异常时长" },
                    { k: "empty" as const, l: "空白台词" },
                    { k: "starred" as const, l: `⭐ 参考音 (${Object.values(starredRefs).filter(Boolean).length})` },
                  ].map((f) => (
                    <button
                      key={f.k}
                      onClick={() => setRowFilter(f.k)}
                      className={`px-2 py-1 rounded-lg font-medium ${
                        rowFilter === f.k ? "bg-forest-600 text-white" : "text-forest-800 hover:bg-forest-50"
                      }`}
                    >
                      {f.l}
                    </button>
                  ))}
                </div>
              </div>

              <div className="flex items-center gap-2 text-xs">
                <button
                  onClick={pruneBadRows}
                  disabled={rows.length === 0}
                  className="px-3 py-1.5 rounded-xl bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-medium disabled:opacity-45"
                >
                  一键剔除空白/异常
                </button>
                <button
                  disabled={busy === "save_ann"}
                  onClick={() => saveAnnotations(false)}
                  className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl font-semibold text-white ${
                    dirty ? "bg-ribbon-500 hover:bg-ribbon-600 shadow-sm" : "bg-forest-600 hover:bg-forest-700"
                  }`}
                >
                  <Save className="w-3.5 h-3.5" />
                  {dirty ? "保存修改 (.list) *" : `已保存 (${validAnnCount} 条)`}
                </button>
                {validAnnCount >= 2 && (
                  <button
                    onClick={async () => {
                      if (dirty) await saveAnnotations(false);
                      setActiveStep(3);
                    }}
                    className="px-3.5 py-1.5 rounded-xl bg-forest-800 hover:bg-forest-900 text-white font-semibold"
                  >
                    下一步：开始训练 →
                  </button>
                )}
              </div>
            </div>

            <div className="max-h-[52vh] overflow-y-auto rounded-2xl border border-forest-900/10 bg-white/80">
              {filteredRows.length === 0 ? (
                <div className="py-14 text-center text-xs text-forest-700/65">
                  {rows.length === 0
                    ? "尚无切片标注；完成步骤 1 切片后点击上方「一键执行 ASR 自动识别」，或直接导入 .list 文件"
                    : "当前筛选条件下没有匹配的条目"}
                </div>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="bg-forest-50/95 text-forest-900 sticky top-0 z-10">
                    <tr>
                      <th className="py-2.5 px-2.5 w-11 text-center">试听</th>
                      <th className="py-2.5 px-2 w-24">时长 / 文件</th>
                      <th className="py-2.5 px-2 w-20">语种</th>
                      <th className="py-2.5 px-2">台词文本（可直接点击修改）</th>
                      <th className="py-2.5 px-2.5 w-20 text-right">参考 / 删</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-forest-900/5">
                    {filteredRows.map((r) => {
                      const isPlaying = playingFile === r.filename;
                      const durWarn = r.duration_sec < 1.5 || r.duration_sec > 12.0;
                      const isStar = !!starredRefs[r.filename];
                      return (
                        <tr key={r.wav_path} className="hover:bg-forest-50/50">
                          <td className="py-2 px-2 text-center">
                            <button
                              onClick={() => togglePlayClip(r.filename)}
                              className={`w-7 h-7 rounded-full inline-flex items-center justify-center transition-colors ${
                                isPlaying
                                  ? "bg-ribbon-500 text-white"
                                  : "bg-forest-100 hover:bg-forest-600 text-forest-700 hover:text-white"
                              }`}
                            >
                              {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5 ml-0.5" />}
                            </button>
                          </td>
                          <td className="py-2 px-2 font-mono">
                            <span
                              className={`inline-block px-1.5 py-0.5 rounded-md text-[10px] font-semibold ${
                                durWarn ? "bg-amber-100 text-amber-800" : "bg-emerald-50 text-emerald-700"
                              }`}
                            >
                              {r.duration_sec.toFixed(1)}s
                            </span>
                            <div className="text-[10px] text-forest-700/60 truncate max-w-[96px]" title={r.filename}>
                              {r.filename}
                            </div>
                          </td>
                          <td className="py-2 px-2">
                            <select
                              value={r.lang}
                              onChange={(e) => {
                                const val = e.target.value;
                                setRows((prev) =>
                                  prev.map((x) => (x.wav_path === r.wav_path ? { ...x, lang: val } : x))
                                );
                                setDirty(true);
                              }}
                              className="rounded-lg px-1.5 py-1 bg-white border border-forest-900/15 font-mono text-[11px]"
                            >
                              <option value="JA">JA</option>
                              <option value="ZH">ZH</option>
                              <option value="EN">EN</option>
                              <option value="YUE">YUE</option>
                            </select>
                          </td>
                          <td className="py-2 px-2">
                            <input
                              value={r.text}
                              onChange={(e) => {
                                const val = e.target.value;
                                setRows((prev) =>
                                  prev.map((x) => (x.wav_path === r.wav_path ? { ...x, text: val } : x))
                                );
                                setDirty(true);
                              }}
                              placeholder="输入准确台词文本..."
                              className="w-full rounded-lg px-2.5 py-1.5 bg-white/90 border border-forest-900/10 focus:border-forest-500 focus:outline-none text-forest-950"
                            />
                          </td>
                          <td className="py-2 px-2.5 text-right whitespace-nowrap">
                            <button
                              onClick={() =>
                                setStarredRefs((prev) => ({ ...prev, [r.filename]: !prev[r.filename] }))
                              }
                              className={`p-1 rounded-lg mr-1 ${
                                isStar ? "text-amber-500" : "text-forest-700/35 hover:text-amber-500"
                              }`}
                              title="标记为第 4 步自动绑定的角色参考干声（建议挑 1~4 条 4~7 秒情绪清晰的句子）"
                            >
                              <Star className={`w-3.5 h-3.5 ${isStar ? "fill-current" : ""}`} />
                            </button>
                            <button
                              onClick={() => {
                                setRows((prev) => prev.filter((x) => x.wav_path !== r.wav_path));
                                setDirty(true);
                              }}
                              className="p-1 rounded-lg text-forest-700/35 hover:text-rose-500"
                              title="剔除此条脏数据"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      )}

      {/* ==================== STEP 3: Feature Extraction (1a/1b/1c) + SoVITS LoRA & GPT S1 ==================== */}
      {activeStep === 3 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left: Preset & Controls */}
          <div className="lg:col-span-5 glass-card rounded-3xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-forest-950">步骤 3：选择 v5 微调方案并启动</h3>
              <button
                onClick={() => setShowTrainAdv((v) => !v)}
                className="inline-flex items-center gap-1 text-xs text-forest-700 hover:text-forest-950 font-medium"
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                {showTrainAdv ? "收起高级参数" : "高级微调参数"}
              </button>
            </div>

            {/* 3 Presets */}
            <div className="space-y-2">
              {GSV_PRESETS.map((p) => {
                const active = preset === p.key;
                return (
                  <button
                    key={p.key}
                    disabled={isRunning}
                    onClick={() => applyPreset(p.key)}
                    className={`w-full p-3 rounded-2xl text-left border transition-all ${
                      active
                        ? "bg-forest-50 border-forest-500 ring-2 ring-forest-500/20"
                        : "bg-white/80 border-forest-900/10 hover:bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-forest-950">{p.title}</span>
                      <div className="flex items-center gap-1.5">
                        <span className="text-[10px] font-mono text-forest-700/75">{p.eta}</span>
                        <span
                          className={`px-2 py-0.5 rounded-md text-[10px] font-mono font-semibold ${
                            active ? "bg-forest-600 text-white" : "bg-forest-100 text-forest-700"
                          }`}
                        >
                          {p.badge}
                        </span>
                      </div>
                    </div>
                    <p className="text-[11px] text-forest-700/75 mt-1">{p.desc}</p>
                  </button>
                );
              })}
            </div>

            {/* Advanced Settings */}
            {showTrainAdv && (
              <div className="rounded-2xl bg-white/80 border border-forest-900/10 p-3.5 space-y-3 text-xs">
                <label className="space-y-1 block">
                  <span className="font-semibold text-forest-900">执行范围</span>
                  <select
                    value={runMode}
                    onChange={(e) => setRunMode(e.target.value as any)}
                    className="w-full rounded-xl px-2.5 py-1.5 bg-white border border-forest-900/15"
                  >
                    <option value="full">全流程一键跑（1a/1b/1c → SoVITS LoRA → GPT S1）</option>
                    <option value="features_only">仅执行特征提取（1a + 1b + 1c）</option>
                    <option value="sovits_only">仅训练 SoVITS v5 LoRA（需已有特征）</option>
                    <option value="gpt_only">仅训练 GPT S1（需已有特征）</option>
                  </select>
                </label>

                <div className="grid grid-cols-3 gap-2">
                  <label className="space-y-1">
                    <span className="font-semibold text-forest-800">SoVITS 轮数</span>
                    <input type="number" min={1} max={16} value={sovitsEpochs} onChange={(e) => setSovitsEpochs(Number(e.target.value))} className="w-full rounded-xl px-2 py-1 font-mono bg-white border border-forest-900/15" />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-forest-800">SoVITS Batch</span>
                    <input type="number" min={1} max={8} value={sovitsBatch} onChange={(e) => setSovitsBatch(Number(e.target.value))} className="w-full rounded-xl px-2 py-1 font-mono bg-white border border-forest-900/15" />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-forest-800">LoRA Rank</span>
                    <select value={loraRank} onChange={(e) => setLoraRank(Number(e.target.value))} className="w-full rounded-xl px-2 py-1 font-mono bg-white border border-forest-900/15">
                      <option value={16}>16</option>
                      <option value={32}>32 (推荐)</option>
                      <option value={64}>64</option>
                    </select>
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-forest-800">GPT 轮数</span>
                    <input type="number" min={1} max={50} value={gptEpochs} onChange={(e) => setGptEpochs(Number(e.target.value))} className="w-full rounded-xl px-2 py-1 font-mono bg-white border border-forest-900/15" />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-forest-800">GPT Batch</span>
                    <input type="number" min={1} max={16} value={gptBatch} onChange={(e) => setGptBatch(Number(e.target.value))} className="w-full rounded-xl px-2 py-1 font-mono bg-white border border-forest-900/15" />
                  </label>
                  <label className="space-y-1">
                    <span className="font-semibold text-forest-800">GPT 存盘间隔</span>
                    <input type="number" min={1} max={20} value={gptSaveEvery} onChange={(e) => setGptSaveEvery(Number(e.target.value))} className="w-full rounded-xl px-2 py-1 font-mono bg-white border border-forest-900/15" />
                  </label>
                </div>

                <label className="flex items-center gap-2 cursor-pointer text-forest-800">
                  <input type="checkbox" checked={gradCkpt} onChange={(e) => setGradCkpt(e.target.checked)} className="accent-forest-600 w-4 h-4" />
                  开启梯度检查点 (grad_ckpt)，显著降低 8GB 显卡峰值显存
                </label>
                <label className="flex items-center gap-2 cursor-pointer text-forest-700">
                  <input type="checkbox" checked={forceReextract} onChange={(e) => setForceReextract(e.target.checked)} className="accent-ribbon-500 w-4 h-4" />
                  强制重新提取 1a/1b/1c 特征（修改了标注后建议勾选）
                </label>
              </div>
            )}

            <label className="flex items-center gap-2 cursor-pointer text-xs text-forest-900 font-medium bg-amber-50/75 border border-amber-200 rounded-xl px-3 py-2">
              <input
                type="checkbox"
                checked={autoPauseTts}
                onChange={(e) => setAutoPauseTts(e.target.checked)}
                className="accent-forest-600 w-4 h-4"
              />
              8GB 显存守卫：训练前自动暂停 9880，训完后自动恢复
            </label>

            {/* Pre-Flight Checklist */}
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              <span className={`px-2 py-0.5 rounded-full font-medium ${pretrainedOk ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-700"}`}>
                {pretrainedOk ? "✓" : "✗"} {version} 底模
              </span>
              <span className={`px-2 py-0.5 rounded-full font-medium ${validAnnCount >= 2 ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                {validAnnCount >= 2 ? "✓" : "○"} 标注 {validAnnCount} 条
              </span>
              <span className="px-2 py-0.5 rounded-full font-medium bg-forest-100 text-forest-800">
                特征 {project?.features.all_ready ? "已就绪" : "自动提取"}
              </span>
            </div>

            {!isRunning ? (
              <button
                disabled={busy !== null || !pretrainedOk || validAnnCount < 2}
                onClick={startTraining}
                className="w-full py-3 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-sm font-semibold flex items-center justify-center gap-2 shadow-sm disabled:opacity-45"
              >
                <Play className="w-4 h-4 fill-current" />
                {validAnnCount >= 2 ? "一键启动 GPT-SoVITS v5 训练" : "请先在第 2 步完成至少 2 条标注"}
              </button>
            ) : (
              <button
                onClick={stopTask}
                className="w-full py-3 rounded-2xl bg-rose-500 hover:bg-rose-600 text-white text-sm font-semibold flex items-center justify-center gap-2"
              >
                <Square className="w-4 h-4 fill-current" /> 安全停止训练并释放显存
              </button>
            )}
          </div>

          {/* Right: Live Loss Curve, Pipeline Stage Pills & Logs */}
          <div className="lg:col-span-7 glass-card rounded-3xl p-5 flex flex-col gap-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-forest-950">实时训练曲线与阶段状态</h3>
                <p className="text-xs text-forest-700/75">{st?.message || "就绪"}</p>
              </div>
              <div className="flex gap-2 font-mono text-xs">
                <span className="px-2.5 py-1 rounded-xl bg-forest-100 text-forest-800">
                  Epoch {st?.current_epoch || 0}/{st?.total_epochs || 0}
                </span>
                <span className="px-2.5 py-1 rounded-xl bg-ribbon-50 text-ribbon-600">
                  Loss: {st?.latest_loss ?? "-"}
                </span>
                {st?.latest_acc !== null && st?.latest_acc !== undefined && (
                  <span className="px-2.5 py-1 rounded-xl bg-sky-50 text-sky-700">
                    Acc: {(st.latest_acc * 100).toFixed(1)}%
                  </span>
                )}
              </div>
            </div>

            {/* Stage Chips */}
            <div className="grid grid-cols-5 gap-1.5">
              {GSV_STAGES.filter((s) => !["uvr", "slice", "asr"].includes(s.key)).map((s) => {
                const active = st?.stage === s.key;
                return (
                  <div
                    key={s.key}
                    title={s.tip}
                    className={`px-2 py-1.5 rounded-xl text-[11px] font-medium text-center border truncate ${
                      active
                        ? "bg-forest-600 text-white border-forest-600 shadow-sm"
                        : "bg-white/70 text-forest-800/75 border-forest-900/10"
                    }`}
                  >
                    {s.label}
                  </div>
                );
              })}
            </div>

            {/* Loss Chart */}
            <div className="h-52 w-full bg-white/60 rounded-2xl p-2 border border-forest-900/10">
              {(trainGsv?.metrics?.length || 0) === 0 ? (
                <div className="h-full flex items-center justify-center text-xs text-forest-700/60">
                  启动训练后，SoVITS CFM Loss 与 GPT Loss / Top-3 准确率曲线将在此实时绘制
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={trainGsv?.metrics || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(47,120,76,0.12)" />
                    <XAxis dataKey="label" tick={{ fontSize: 10 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Line type="monotone" dataKey="loss" name="Loss" stroke="#2f784c" strokeWidth={2} dot={false} />
                    <Line type="monotone" dataKey="acc" name="GPT Top3 Acc" stroke="#e07a5f" strokeWidth={2} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              )}
            </div>

            <div className="rounded-xl bg-forest-50/80 border border-forest-200/80 px-3 py-2 text-[11px] text-forest-800 flex items-start gap-2">
              <HelpCircle className="w-3.5 h-3.5 text-forest-600 flex-shrink-0 mt-0.5" />
              <span>
                <b>调优提示：</b>v5 LoRA 并非轮数越多越好，通常 <b>2~6 轮</b>音色最自然；GPT S1 约 <b>10~15 轮</b>语调就会贴合角色，训完后可直接跳到第 4 步注册试用！
              </span>
            </div>

            {/* Live Console */}
            <div className="h-44 overflow-y-auto rounded-2xl bg-[#16261d] text-[#d9f0e2] p-3 font-mono text-[11px] leading-relaxed">
              {(trainGsv?.logs?.length || 0) === 0 ? (
                <div className="text-forest-300/60 py-12 text-center">等待训练日志输出...</div>
              ) : (
                trainGsv?.logs.map((l, idx) => (
                  <div key={idx} className="whitespace-pre-wrap break-all">
                    <span className="text-emerald-400/70 mr-2">[{l.ts}]</span>
                    <span className={l.level === "error" ? "text-rose-300" : "text-emerald-50/95"}>{l.text}</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* ==================== STEP 4: One-Click Register as New Character Profile ==================== */}
      {activeStep === 4 && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          <div className="lg:col-span-7 glass-card rounded-3xl p-5 space-y-4">
            <h3 className="text-sm font-bold text-forest-950 flex items-center gap-2">
              <UserPlus className="w-4 h-4 text-ribbon-500" />
              步骤 4：一键将训练成品注册为新角色声线
            </h3>

            {step3Done ? (
              <div className="rounded-2xl bg-emerald-50/90 border border-emerald-200 p-3.5 text-xs space-y-1 font-mono text-emerald-900">
                <div className="font-bold font-sans flex items-center gap-1.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" /> 已检测到完整 {project?.weights.version} 成品权重
                </div>
                <div>SoVITS: {project?.weights.latest_sovits} ({project?.weights.sovits_size_mb} MB)</div>
                <div>GPT S1: {project?.weights.latest_gpt} ({project?.weights.gpt_size_mb} MB)</div>
              </div>
            ) : (
              <div className="rounded-2xl bg-amber-50/90 border border-amber-200 p-3.5 text-xs flex items-start gap-2 text-amber-900">
                <AlertCircle className="w-4 h-4 text-amber-600 flex-shrink-0 mt-0.5" />
                <span>
                  当前项目 [{expName}] 尚未检测到完整的 GPT (.ckpt) 与 SoVITS (.pth) 权重；请先完成步骤 3 训练，或在上方下拉框选择一个已训好的模型。
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <label className="space-y-1">
                <span className="font-semibold text-forest-800">角色展示名称</span>
                <input
                  value={charDisplayName}
                  onChange={(e) => setCharDisplayName(e.target.value)}
                  placeholder={`例如 ${expName} 角色名`}
                  className="w-full rounded-xl px-3 py-2 bg-white border border-forest-900/15"
                />
              </label>
              <label className="space-y-1">
                <span className="font-semibold text-forest-800">简介标签</span>
                <input
                  value={charSubtitle}
                  onChange={(e) => setCharSubtitle(e.target.value)}
                  placeholder={`GPT-SoVITS ${version} · 自训练声线`}
                  className="w-full rounded-xl px-3 py-2 bg-white border border-forest-900/15"
                />
              </label>
            </div>

            <div className="rounded-2xl bg-forest-50/80 border border-forest-200 p-3 text-xs text-forest-800">
              参考干声绑定策略：
              {Object.values(starredRefs).filter(Boolean).length > 0
                ? `将自动绑定你在第 2 步星标的 ${Object.values(starredRefs).filter(Boolean).length} 条音频作为情绪参考干声。`
                : "未手动星标时，系统会自动从已标注素材中挑选时长最理想（4~7 秒）的 4 条干净干声填入 daily/gentle/playful/tease 槽位。"}
            </div>

            <label className="flex items-center gap-2 cursor-pointer text-xs font-medium text-forest-900">
              <input
                type="checkbox"
                checked={activateNow}
                onChange={(e) => setActivateNow(e.target.checked)}
                className="accent-forest-600 w-4 h-4"
              />
              注册后立即热切换为当前生效声线（同步写入 tts_infer.yaml 并热加载 9880）
            </label>

            <div className="flex flex-wrap gap-2.5 pt-1">
              <button
                disabled={!step3Done || busy === "register"}
                onClick={registerCharacter}
                className="flex-1 py-3 rounded-2xl bg-ribbon-500 hover:bg-ribbon-600 text-white text-sm font-semibold flex items-center justify-center gap-2 shadow-sm disabled:opacity-45"
              >
                <UserPlus className="w-4 h-4" />
                {busy === "register" ? "正在注册角色..." : "一键注册为新角色声线"}
              </button>
              <button
                onClick={onOpenPlayground}
                className="px-4 py-3 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold"
              >
                去试说游乐场试听
              </button>
              <button
                onClick={onOpenAssets}
                className="px-4 py-3 rounded-2xl bg-white hover:bg-forest-50 text-forest-800 border border-forest-200 text-xs font-semibold"
              >
                管理角色库
              </button>
            </div>
          </div>

          {/* Right: Discovered v5 Projects & Weights */}
          <div className="lg:col-span-5 glass-card rounded-3xl p-5 space-y-3">
            <h3 className="text-sm font-bold text-forest-950">本机已发现的 GPT-SoVITS v5 项目与成品</h3>
            <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
              {(trainGsv?.projects || []).map((pr) => (
                <div
                  key={pr.exp_name}
                  onClick={() => setExpName(pr.exp_name)}
                  className={`rounded-2xl p-3 border cursor-pointer transition-all text-xs ${
                    pr.exp_name === expName
                      ? "bg-forest-50/90 border-forest-500"
                      : "bg-white/75 border-forest-900/10 hover:bg-white"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-forest-950 font-mono">{pr.exp_name}</span>
                    {pr.weights.latest_sovits && pr.weights.latest_gpt ? (
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-100 text-emerald-800">
                        {pr.weights.version} 成品齐全
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded-full text-[10px] bg-slate-100 text-slate-600">
                        {pr.sliced.file_count} 切片 · {pr.annotations.valid} 标注
                      </span>
                    )}
                  </div>
                  {pr.weights.latest_sovits && (
                    <div className="mt-1 text-[10px] font-mono text-forest-700/75 truncate">
                      {pr.weights.latest_sovits} · {pr.weights.latest_gpt}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
