import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Disc3,
  Heart,
  Mic2,
  Pencil,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { ActiveRVCJob, apiFetch, apiPatch, apiPost, RVCRecord, TTSRecord } from "../api";
import { WaveformPlayer } from "../components/WaveformPlayer";

interface Props {
  ttsRecords: TTSRecord[];
  rvcRecords: RVCRecord[];
  activeRvcJob: ActiveRVCJob | null;
  onRefresh: () => void;
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

const EMOTION_BADGE: Record<string, { label: string; cls: string }> = {
  daily: { label: "日常", cls: "bg-forest-100 text-forest-700" },
  gentle: { label: "温柔", cls: "bg-rose-100 text-rose-700" },
  playful: { label: "开心", cls: "bg-amber-100 text-amber-800" },
  tease: { label: "调皮", cls: "bg-ribbon-100 text-ribbon-600" },
};

export const MonitorPage: React.FC<Props> = ({
  ttsRecords,
  rvcRecords,
  activeRvcJob,
  onRefresh,
  onNotify,
}) => {
  const [search, setSearch] = useState("");
  const [rvcSearch, setRvcSearch] = useState("");
  const [remixOpenId, setRemixOpenId] = useState<string | null>(null);
  const [remixBusy, setRemixBusy] = useState(false);
  const [refreshingTitles, setRefreshingTitles] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [remixParams, setRemixParams] = useState({
    vocal_vol: 0,
    inst_vol: 0,
    reverb: 4,
    delay: 0,
    backing_ratio: 0.25,
  });

  const filteredTts = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return ttsRecords;
    return ttsRecords.filter(
      (r) =>
        r.text.toLowerCase().includes(q) ||
        r.emotion.toLowerCase().includes(q) ||
        r.character.toLowerCase().includes(q)
    );
  }, [ttsRecords, search]);

  const filteredRvc = useMemo(() => {
    const q = rvcSearch.trim().toLowerCase();
    if (!q) return rvcRecords;
    return rvcRecords.filter(
      (r) =>
        r.title.toLowerCase().includes(q) ||
        r.model_name.toLowerCase().includes(q)
    );
  }, [rvcRecords, rvcSearch]);

  const toggleFav = async (kind: "tts" | "rvc", id: string) => {
    try {
      await apiPost(`/api/audio/${kind}/${id}/favorite`);
      onRefresh();
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const removeRec = async (kind: "tts" | "rvc", id: string) => {
    try {
      await apiFetch(`/api/audio/${kind}/${id}`, { method: "DELETE" });
      onRefresh();
      onNotify("已移除记录", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const refreshSongTitles = async () => {
    setRefreshingTitles(true);
    try {
      const res = await apiPost("/api/audio/rvc/refresh-titles?force=true");
      onRefresh();
      onNotify(
        res.updated > 0 ? `已自动解析并更新 ${res.updated} 首真实歌名` : "全部曲目已是最新真实歌名",
        "ok"
      );
    } catch (e: any) {
      onNotify(`刷新歌名失败: ${e.message}`, "err");
    } finally {
      setRefreshingTitles(false);
    }
  };

  const saveRename = async (id: string) => {
    try {
      await apiPatch(`/api/audio/rvc/${id}`, { title: editTitle });
      setEditingId(null);
      onRefresh();
      onNotify("歌名已更新", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const openRemix = (r: RVCRecord) => {
    if (remixOpenId === r.id) {
      setRemixOpenId(null);
      return;
    }
    setRemixParams({
      vocal_vol: r.vocal_vol ?? 0,
      inst_vol: r.inst_vol ?? 0,
      reverb: r.reverb ?? 4,
      delay: r.delay ?? 0,
      backing_ratio: 0.25,
    });
    setRemixOpenId(r.id);
  };

  const submitRemix = async (recordId: string) => {
    setRemixBusy(true);
    try {
      await apiPost("/api/rvc/remix", { record_id: recordId, ...remixParams });
      onNotify("免重跑 48kHz 零削波重混完成！", "ok");
      setRemixOpenId(null);
    } catch (e: any) {
      onNotify(`重混失败: ${e.message}`, "err");
    } finally {
      setRemixBusy(false);
    }
  };

  return (
    <div className="space-y-5 animate-enter">
      {/* Live RVC Active Job Progress Banner */}
      {activeRvcJob && activeRvcJob.stage !== "idle" && (
        <div className="glass-card rounded-2xl p-4 border-l-4 border-l-ribbon-500">
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              {activeRvcJob.stage === "cache_hit" ? (
                <Zap className="w-6 h-6 text-emerald-600" />
              ) : (
                <Disc3 className="w-6 h-6 text-ribbon-500 animate-spin" />
              )}
              <div>
                <div className="text-sm font-bold text-forest-900 flex items-center gap-2">
                  <span>
                    {activeRvcJob.stage === "cache_hit" ? "命中本地曲库直传：" : "正在执行翻唱："}
                    {activeRvcJob.title || activeRvcJob.song_id}
                  </span>
                  {activeRvcJob.model_name && (
                    <span className="text-xs font-normal text-forest-700/80">
                      · {activeRvcJob.model_name.replace(".pth", "")}
                    </span>
                  )}
                </div>
                <div className="text-xs text-forest-700/80">{activeRvcJob.message}</div>
              </div>
            </div>
            <div className="text-right font-mono text-xs text-forest-800">
              <div className="font-bold text-ribbon-600">{activeRvcJob.percent ?? 0}%</div>
              <div>{activeRvcJob.elapsed_sec ?? 0}s</div>
            </div>
          </div>
          <div className="mt-3 h-2 rounded-full bg-forest-100 overflow-hidden">
            <div
              className="h-full rounded-full bg-gradient-to-r from-forest-500 to-ribbon-500 transition-all duration-500"
              style={{ width: `${Math.max(5, activeRvcJob.percent || 10)}%` }}
            />
          </div>
        </div>
      )}

      {/* Dual Feed Columns */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        {/* Left: Real-time TTS Voice Stream */}
        <section className="glass-card rounded-3xl p-5 flex flex-col gap-4">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="p-2 rounded-xl bg-forest-100 text-forest-700">
                <Mic2 className="w-4 h-4" />
              </div>
              <div>
                <h2 className="text-base font-bold text-forest-900">实时语音监控 (TTS 9880)</h2>
                <p className="text-xs text-forest-700/70">QQ 聊天与本地合成的每一句角色语音即时入列</p>
              </div>
            </div>
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-forest-600/60 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="搜台词 / 声线..."
                className="pl-7 pr-3 py-1.5 text-xs rounded-xl bg-white/85 border border-forest-900/15 focus:outline-none focus:border-forest-500 w-36 sm:w-40"
              />
            </div>
          </div>

          <div className="space-y-3 max-h-[68vh] overflow-y-auto pr-1">
            {filteredTts.length === 0 ? (
              <div className="py-16 text-center text-sm text-forest-700/60">
                暂无实时语音记录；启动 9880 并在 QQ 聊天或「试说与试唱」合成后会自动弹出
              </div>
            ) : (
              filteredTts.map((r) => {
                const emo = EMOTION_BADGE[r.emotion] || { label: r.emotion, cls: "bg-slate-100 text-slate-700" };
                return (
                  <div
                    key={r.id}
                    className="rounded-2xl bg-white/75 border border-forest-900/10 p-3.5 space-y-2 hover:border-forest-300 transition-colors"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${emo.cls}`}>
                          {emo.label}
                        </span>
                        <span className="text-xs font-medium text-forest-900">{r.character}</span>
                        <span className="text-[11px] font-mono text-forest-700/65">
                          {r.ts_str} · 耗时 {r.latency_sec}s · {r.text_lang}
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          onClick={() => toggleFav("tts", r.id)}
                          className={`p-1 rounded-lg transition-colors ${
                            r.favorite ? "text-ribbon-500" : "text-forest-700/40 hover:text-ribbon-500"
                          }`}
                          title="收藏保留"
                        >
                          <Heart className={`w-4 h-4 ${r.favorite ? "fill-current" : ""}`} />
                        </button>
                        <button
                          onClick={() => removeRec("tts", r.id)}
                          className="p-1 rounded-lg text-forest-700/40 hover:text-rose-500"
                          title="移除记录"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                    <p className="text-sm text-forest-950 leading-relaxed break-words">{r.text}</p>
                    <WaveformPlayer
                      src={`/api/audio/file/tts/${r.id}`}
                      compact
                      accent="forest"
                      downloadName={`${r.character}_${r.emotion}_${r.id}.wav`}
                    />
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* Right: RVC Singing Covers & Zero-Rerun Re-Mixer */}
        <section className="glass-card rounded-3xl p-5 flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex items-center gap-2.5">
              <div className="p-2 rounded-xl bg-ribbon-100 text-ribbon-600">
                <Disc3 className="w-4 h-4" />
              </div>
              <div>
                <h2 className="text-base font-bold text-forest-900">翻唱成品库 & 免重跑重混</h2>
                <p className="text-xs text-forest-700/70">相同曲目点歌优先命中本库秒传，云端发送后自动清副本</p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-forest-600/60 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  value={rvcSearch}
                  onChange={(e) => setRvcSearch(e.target.value)}
                  placeholder="搜歌名..."
                  className="pl-7 pr-2.5 py-1 text-xs rounded-xl bg-white/85 border border-forest-900/15 w-28 sm:w-32"
                />
              </div>
              <button
                disabled={refreshingTitles}
                onClick={refreshSongTitles}
                className="flex items-center gap-1 px-2.5 py-1 rounded-xl text-xs font-medium bg-forest-50 hover:bg-forest-100 text-forest-800 border border-forest-200"
                title="自动把歌曲编号解析为真实歌名与歌手"
              >
                <RefreshCw className={`w-3 h-3 ${refreshingTitles ? "animate-spin" : ""}`} />
                刷新歌名
              </button>
              <span className="px-2 py-1 rounded-full text-xs font-mono bg-ribbon-50 text-ribbon-600 border border-ribbon-200">
                {filteredRvc.length} 首
              </span>
            </div>
          </div>

          <div className="space-y-3 max-h-[68vh] overflow-y-auto pr-1">
            {filteredRvc.length === 0 ? (
              <div className="py-16 text-center text-sm text-forest-700/60">暂无翻唱成品</div>
            ) : (
              filteredRvc.map((r) => {
                const isClipped = r.clip_samples > 0 || r.max_peak > 1.0;
                const isOpen = remixOpenId === r.id;
                const isEditing = editingId === r.id;
                return (
                  <div
                    key={r.id}
                    className="rounded-2xl bg-white/78 border border-forest-900/10 p-3.5 space-y-2.5 hover:border-ribbon-300 transition-colors"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          {isEditing ? (
                            <div className="flex items-center gap-1.5 flex-1">
                              <input
                                value={editTitle}
                                onChange={(e) => setEditTitle(e.target.value)}
                                onKeyDown={(e) => e.key === "Enter" && saveRename(r.id)}
                                autoFocus
                                className="flex-1 min-w-0 px-2.5 py-1 text-xs rounded-lg bg-white border border-forest-400"
                              />
                              <button
                                onClick={() => saveRename(r.id)}
                                className="p-1 rounded-lg bg-forest-600 text-white"
                              >
                                <Check className="w-3.5 h-3.5" />
                              </button>
                              <button
                                onClick={() => setEditingId(null)}
                                className="p-1 rounded-lg bg-slate-100 text-slate-600"
                              >
                                <X className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ) : (
                            <>
                              <h3 className="text-sm font-bold text-forest-950 truncate" title={r.title}>
                                {r.title}
                              </h3>
                              <button
                                onClick={() => {
                                  setEditingId(r.id);
                                  setEditTitle(r.title);
                                }}
                                className="p-1 rounded-md text-forest-700/40 hover:text-forest-800 hover:bg-forest-50"
                                title="修改歌曲名称"
                              >
                                <Pencil className="w-3 h-3" />
                              </button>
                            </>
                          )}
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-medium bg-forest-100 text-forest-800">
                            {r.model_name.replace(".pth", "")}
                          </span>
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-mono bg-slate-100 text-slate-700">
                            {r.uvr_mode.includes("Roformer") ? "BS-RoFormer" : "VR-HP5"} · key{" "}
                            {r.key_shift >= 0 ? `+${r.key_shift}` : r.key_shift}
                          </span>
                        </div>
                        <div className="mt-1 flex items-center gap-2.5 text-[11px] font-mono text-forest-700/70 flex-wrap">
                          <span>{r.ts_str}</span>
                          <span>{r.size_mb} MB</span>
                          {r.max_peak > 0 && (
                            <span
                              className={`inline-flex items-center gap-1 font-semibold ${
                                isClipped ? "text-rose-600" : "text-emerald-700"
                              }`}
                            >
                              {isClipped ? (
                                <>
                                  <AlertTriangle className="w-3 h-3" /> 峰值 {r.max_peak} (削波 {r.clip_samples})
                                </>
                              ) : (
                                <>
                                  <CheckCircle2 className="w-3 h-3" /> 零削波 (peak {r.max_peak})
                                </>
                              )}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-1 flex-shrink-0">
                        {r.can_remix && (
                          <button
                            onClick={() => openRemix(r)}
                            className={`flex items-center gap-1 px-2.5 py-1 rounded-xl text-xs font-medium transition-colors ${
                              isOpen
                                ? "bg-ribbon-500 text-white"
                                : "bg-ribbon-50 text-ribbon-600 hover:bg-ribbon-100 border border-ribbon-200"
                            }`}
                          >
                            <SlidersHorizontal className="w-3.5 h-3.5" /> 重混
                          </button>
                        )}
                        <button
                          onClick={() => toggleFav("rvc", r.id)}
                          className={`p-1 rounded-lg ${r.favorite ? "text-ribbon-500" : "text-forest-700/40 hover:text-ribbon-500"}`}
                        >
                          <Heart className={`w-4 h-4 ${r.favorite ? "fill-current" : ""}`} />
                        </button>
                        <button
                          onClick={() => removeRec("rvc", r.id)}
                          className="p-1 rounded-lg text-forest-700/40 hover:text-rose-500"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>

                    <WaveformPlayer
                      src={`/api/audio/file/rvc/${r.id}`}
                      accent="ribbon"
                      downloadName={`${r.title}.mp3`}
                    />

                    {/* Zero-Rerun Re-Mix Drawer */}
                    {isOpen && (
                      <div className="mt-2 p-3.5 rounded-xl bg-forest-50/85 border border-forest-200 space-y-3">
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-bold text-forest-900 flex items-center gap-1.5">
                            <Sparkles className="w-3.5 h-3.5 text-ribbon-500" />
                            免重跑 RVC · 48kHz 零削波实时重混
                          </span>
                          <span className="text-[11px] text-forest-700/70">直接复用已缓存干声，约 5 秒出新成品</span>
                        </div>
                        <div className="grid grid-cols-2 gap-3 text-xs">
                          {[
                            { k: "vocal_vol", label: "人声音量 (dB)", min: -4, max: 4, step: 0.5 },
                            { k: "inst_vol", label: "伴奏音量 (dB)", min: -4, max: 4, step: 0.5 },
                            { k: "reverb", label: "混响强度", min: 0, max: 10, step: 0.5 },
                            { k: "delay", label: "回声延迟", min: 0, max: 10, step: 0.5 },
                            { k: "backing_ratio", label: "原唱和声比例", min: 0, max: 0.6, step: 0.05 },
                          ].map((sl) => (
                            <label key={sl.k} className="space-y-1 block">
                              <div className="flex justify-between font-mono text-[11px]">
                                <span className="text-forest-800">{sl.label}</span>
                                <span className="font-semibold text-forest-950">{(remixParams as any)[sl.k]}</span>
                              </div>
                              <input
                                type="range"
                                min={sl.min}
                                max={sl.max}
                                step={sl.step}
                                value={(remixParams as any)[sl.k]}
                                onChange={(e) =>
                                  setRemixParams((prev) => ({ ...prev, [sl.k]: parseFloat(e.target.value) }))
                                }
                                className="w-full kotori-slider"
                              />
                            </label>
                          ))}
                        </div>
                        <div className="flex justify-end gap-2">
                          <button
                            onClick={() => setRemixOpenId(null)}
                            className="px-3 py-1.5 rounded-xl text-xs bg-white text-forest-700 border border-forest-200"
                          >
                            取消
                          </button>
                          <button
                            disabled={remixBusy}
                            onClick={() => submitRemix(r.id)}
                            className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-forest-600 hover:bg-forest-700 text-white disabled:opacity-60"
                          >
                            {remixBusy ? "重混压制中..." : "立即生成新混音"}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </section>
      </div>
    </div>
  );
};
