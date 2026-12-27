import React, { useMemo, useState } from "react";
import { Disc3, Mic2, Music2, Sparkles, Upload } from "lucide-react";
import { apiPost, CharacterProfile } from "../api";
import { WaveformPlayer } from "../components/WaveformPlayer";

interface Props {
  activeChar?: CharacterProfile;
  rvcModels: string[];
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

const DEFAULT_EMOTIONS = [
  { key: "daily", label: "日常 · 亲切" },
  { key: "gentle", label: "温柔 · 安慰" },
  { key: "playful", label: "开心 · 元气" },
  { key: "tease", label: "调皮 · 吐槽" },
];

export const PlaygroundPage: React.FC<Props> = ({ activeChar, rvcModels, onNotify }) => {
  const voiceLabel = activeChar?.name || "当前角色";
  const emotionButtons = useMemo(() => {
    const emos = activeChar?.emotions;
    if (emos && Object.keys(emos).length > 0) {
      return Object.entries(emos).map(([key, ref]) => ({
        key,
        label: ref.label || key,
      }));
    }
    return DEFAULT_EMOTIONS;
  }, [activeChar]);

  // TTS state
  const [text, setText] = useState("おはよう！きょうもいっしょにがんばろうね。");
  const [textLang, setTextLang] = useState<"ja" | "zh">("ja");
  const [emotion, setEmotion] = useState("daily");
  const [cfgRate, setCfgRate] = useState(0.85);
  const [temperature, setTemperature] = useState(0.72);
  const [topP, setTopP] = useState(0.82);
  const [ttsBusy, setTtsBusy] = useState(false);
  const [ttsResult, setTtsResult] = useState<{ url: string; latency: number; dur: number } | null>(null);

  // RVC state
  const [songSrc, setSongSrc] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [modelName, setModelName] = useState(rvcModels[0] || "Kotori_V2_Pro.pth");
  const [uvrChoice, setUvrChoice] = useState("MSST BS-Roformer");
  const [keyShift, setKeyShift] = useState(0);
  const [reverb, setReverb] = useState(4.0);
  const [delay, setDelay] = useState(0.0);
  const [rvcBusy, setRvcBusy] = useState(false);

  const runTTS = async () => {
    setTtsBusy(true);
    try {
      const res = await apiPost("/api/playground/tts", {
        text,
        text_lang: textLang,
        emotion,
        cfg_rate: cfgRate,
        temperature,
        top_p: topP,
        sample_steps: 32,
      });
      setTtsResult({ url: res.audio_url, latency: res.latency_sec, dur: res.duration_sec });
      onNotify(`语音合成完成 (${res.latency_sec}s)`, "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setTtsBusy(false);
    }
  };

  const runRVC = async () => {
    setRvcBusy(true);
    try {
      const fd = new FormData();
      fd.append("song_source", songSrc);
      fd.append("key_shift", String(keyShift));
      fd.append("model_name", modelName);
      fd.append("uvr_choice", uvrChoice);
      fd.append("reverb", String(reverb));
      fd.append("delay", String(delay));
      if (uploadFile) fd.append("audio_file", uploadFile);

      const resp = await fetch("/api/playground/rvc", { method: "POST", body: fd });
      if (!resp.ok) {
        const d = await resp.json().catch(() => ({}));
        throw new Error(d.detail || `HTTP ${resp.status}`);
      }
      onNotify("已提交翻唱任务！请切到「实时音频监控」观看进度与试听", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    } finally {
      setRvcBusy(false);
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 animate-enter">
      {/* TTS Playground */}
      <div className="glass-card rounded-3xl p-6 space-y-5">
        <div className="flex items-center gap-2.5">
          <div className="p-2.5 rounded-2xl bg-forest-100 text-forest-700">
            <Mic2 className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-forest-900">本地试说游乐场 (GPT-SoVITS v5)</h2>
            <p className="text-xs text-forest-700/70">
              当前声线：<b className="text-forest-900">{voiceLabel}</b> · 免发 QQ 即时试听情绪与假名词典
            </p>
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-forest-800">台词文本</span>
            <div className="flex gap-1.5">
              {(["ja", "zh"] as const).map((lg) => (
                <button
                  key={lg}
                  onClick={() => {
                    setTextLang(lg);
                    setCfgRate(lg === "ja" ? 0.85 : 0.78);
                  }}
                  className={`px-2.5 py-0.5 rounded-lg text-xs font-medium ${
                    textLang === lg ? "bg-forest-600 text-white" : "bg-forest-50 text-forest-700"
                  }`}
                >
                  {lg === "ja" ? "日文 (JA)" : "中文 (ZH)"}
                </button>
              ))}
            </div>
          </div>
          <textarea
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="w-full rounded-2xl p-3.5 text-sm bg-white/85 border border-forest-900/15 focus:outline-none focus:border-forest-500 resize-none"
            placeholder={`输入想让 ${voiceLabel} 说的话（支持纯假名日文或中文）...`}
          />
        </div>

        <div className="space-y-2">
          <span className="text-xs font-semibold text-forest-800">选择情绪参考干声</span>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {emotionButtons.map((e) => (
              <button
                key={e.key}
                onClick={() => setEmotion(e.key)}
                className={`px-3 py-2 rounded-xl text-xs font-medium border transition-all ${
                  emotion === e.key
                    ? "bg-forest-600 text-white border-forest-600 shadow-sm"
                    : "bg-white/80 text-forest-800 border-forest-900/10 hover:bg-forest-50"
                }`}
              >
                {e.label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-3 gap-3">
          {[
            { label: "CFG 贴合度", val: cfgRate, set: setCfgRate, min: 0.4, max: 1.0, step: 0.02 },
            { label: "Temperature", val: temperature, set: setTemperature, min: 0.3, max: 1.0, step: 0.02 },
            { label: "Top-P", val: topP, set: setTopP, min: 0.5, max: 1.0, step: 0.02 },
          ].map((s) => (
            <label key={s.label} className="space-y-1 block">
              <div className="flex justify-between text-[11px] font-mono">
                <span className="text-forest-800">{s.label}</span>
                <span className="font-semibold">{s.val.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={s.min}
                max={s.max}
                step={s.step}
                value={s.val}
                onChange={(e) => s.set(parseFloat(e.target.value))}
                className="w-full kotori-slider"
              />
            </label>
          ))}
        </div>

        <button
          disabled={ttsBusy}
          onClick={runTTS}
          className="w-full py-3 rounded-2xl bg-forest-600 hover:bg-forest-700 text-white text-sm font-semibold flex items-center justify-center gap-2 shadow-sm transition-all active:scale-[0.99] disabled:opacity-60"
        >
          <Sparkles className="w-4 h-4" />
          {ttsBusy ? "正在 48kHz 推理合成..." : `立即合成语音 (${voiceLabel})`}
        </button>

        {ttsResult && (
          <div className="rounded-2xl bg-forest-50/90 border border-forest-200 p-3.5 space-y-1">
            <div className="text-xs font-mono text-forest-700">
              合成完毕 · 音频时长 {ttsResult.dur}s · 推理耗时 {ttsResult.latency}s
            </div>
            <WaveformPlayer src={ttsResult.url} accent="forest" downloadName={`${voiceLabel}_playground.wav`} />
          </div>
        )}
      </div>

      {/* RVC Singing Playground */}
      <div className="glass-card rounded-3xl p-6 space-y-5">
        <div className="flex items-center gap-2.5">
          <div className="p-2.5 rounded-2xl bg-ribbon-100 text-ribbon-600">
            <Music2 className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-forest-900">本地试唱游乐场 (RVC v2 48kHz)</h2>
            <p className="text-xs text-forest-700/70">支持贴网易云 ID / B站 BV 号或拖入本地音频；已有成品自动秒传</p>
          </div>
        </div>

        <div className="space-y-3">
          <div>
            <label className="text-xs font-semibold text-forest-800 block mb-1.5">
              歌曲来源（网易云 ID / 链接 / B站 BV 号）
            </label>
            <input
              value={songSrc}
              onChange={(e) => setSongSrc(e.target.value)}
              placeholder="例如 1357953768 或 BV1xxxxxxxxx"
              className="w-full rounded-2xl px-3.5 py-2.5 text-sm bg-white/85 border border-forest-900/15 focus:outline-none focus:border-ribbon-400"
            />
          </div>

          <label className="flex items-center justify-center gap-2 p-3.5 rounded-2xl border-2 border-dashed border-forest-300 bg-white/60 hover:bg-forest-50/70 cursor-pointer transition-colors text-xs text-forest-800">
            <Upload className="w-4 h-4 text-forest-600" />
            <span>{uploadFile ? `已选本地文件：${uploadFile.name}` : "或点击上传本地音频文件 (.mp3 / .flac / .wav)"}</span>
            <input
              type="file"
              accept=".mp3,.wav,.flac,.ogg,.m4a"
              className="hidden"
              onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
            />
          </label>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="text-xs font-semibold text-forest-800 block mb-1">翻唱音色模型</label>
            <select
              value={modelName}
              onChange={(e) => setModelName(e.target.value)}
              className="w-full rounded-xl px-3 py-2 text-xs bg-white/90 border border-forest-900/15"
            >
              {(rvcModels.length ? rvcModels : ["Kotori_V2_Pro.pth", "Kotori_V2_Soft.pth"]).map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-xs font-semibold text-forest-800 block mb-1">人声分离引擎</label>
            <select
              value={uvrChoice}
              onChange={(e) => setUvrChoice(e.target.value)}
              className="w-full rounded-xl px-3 py-2 text-xs bg-white/90 border border-forest-900/15"
            >
              <option value="MSST BS-Roformer">MSST BS-Roformer (3-Pass 无噪推荐)</option>
              <option value="VR-HP5 (默认)">VR-HP5 (快速草稿)</option>
            </select>
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-forest-800">升降调 ({keyShift >= 0 ? `+${keyShift}` : keyShift} 半音)</span>
            <div className="flex gap-1.5">
              {[
                { label: "女声原调 0", v: 0 },
                { label: "男高音 +5", v: 5 },
                { label: "男中音 +10", v: 10 },
              ].map((p) => (
                <button
                  key={p.v}
                  onClick={() => setKeyShift(p.v)}
                  className={`px-2 py-0.5 rounded-lg text-[11px] ${
                    keyShift === p.v ? "bg-ribbon-500 text-white" : "bg-ribbon-50 text-ribbon-600"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
          <input
            type="range"
            min={-12}
            max={12}
            step={1}
            value={keyShift}
            onChange={(e) => setKeyShift(parseInt(e.target.value, 10))}
            className="w-full kotori-slider"
          />
        </div>

        <div className="grid grid-cols-2 gap-3">
          <label className="space-y-1 block">
            <div className="flex justify-between text-[11px] font-mono">
              <span>混响强度</span>
              <span className="font-semibold">{reverb}</span>
            </div>
            <input type="range" min={0} max={10} step={0.5} value={reverb} onChange={(e) => setReverb(parseFloat(e.target.value))} className="w-full kotori-slider" />
          </label>
          <label className="space-y-1 block">
            <div className="flex justify-between text-[11px] font-mono">
              <span>回声延迟</span>
              <span className="font-semibold">{delay}</span>
            </div>
            <input type="range" min={0} max={10} step={0.5} value={delay} onChange={(e) => setDelay(parseFloat(e.target.value))} className="w-full kotori-slider" />
          </label>
        </div>

        <button
          disabled={rvcBusy}
          onClick={runRVC}
          className="w-full py-3 rounded-2xl bg-ribbon-500 hover:bg-ribbon-600 text-white text-sm font-semibold flex items-center justify-center gap-2 shadow-sm transition-all active:scale-[0.99] disabled:opacity-60"
        >
          <Disc3 className="w-4 h-4" />
          {rvcBusy ? "正在提交任务..." : "提交 7860 开始翻唱"}
        </button>
      </div>
    </div>
  );
};
