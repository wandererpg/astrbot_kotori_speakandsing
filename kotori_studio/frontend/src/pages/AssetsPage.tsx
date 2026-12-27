import React, { useEffect, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  CloudUpload,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  UserCheck,
  Users,
} from "lucide-react";
import { apiFetch, apiPost, CharacterProfile, KanaEntry } from "../api";
import { WaveformPlayer } from "../components/WaveformPlayer";

interface Props {
  characters: CharacterProfile[];
  kanaDict: KanaEntry[];
  onRefresh: () => void;
  onNotify: (msg: string, kind?: "ok" | "err") => void;
}

export const AssetsPage: React.FC<Props> = ({ characters, kanaDict, onRefresh, onNotify }) => {
  const [weights, setWeights] = useState<{
    gpt_weights: string[];
    sovits_weights: string[];
    rvc_models: string[];
    rvc_indexes: string[];
  }>({ gpt_weights: [], sovits_weights: [], rvc_models: [], rvc_indexes: [] });

  // New character form
  const [showNewChar, setShowNewChar] = useState(false);
  const [newChar, setNewChar] = useState({
    name: "",
    subtitle: "",
    gpt_weights: "",
    sovits_weights: "",
    rvc_model: "",
    rvc_index: "",
    astrbot_persona: "",
  });

  // Kana dict state
  const [newSrc, setNewSrc] = useState("");
  const [newKana, setNewKana] = useState("");
  const [newNote, setNewNote] = useState("");
  const [testText, setTestText] = useState("在这里输入包含专有名词的句子，实时测试假名替换效果。");
  const [previewOut, setPreviewOut] = useState("");
  const [syncBusy, setSyncBusy] = useState(false);
  const [kanaSearch, setKanaSearch] = useState("");

  useEffect(() => {
    apiFetch("/api/characters")
      .then((d) => {
        if (d.weights) setWeights(d.weights);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    apiPost("/api/kana/preview", { text: testText })
      .then((r) => setPreviewOut(r.result))
      .catch(() => {});
  }, [testText, kanaDict]);

  const activateChar = async (id: string) => {
    try {
      const res = await apiPost(`/api/characters/${id}/activate`);
      onNotify(res.message, "ok");
      onRefresh();
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const createCharacter = async () => {
    try {
      await apiPost("/api/characters", newChar);
      setShowNewChar(false);
      setNewChar({
        name: "",
        subtitle: "",
        gpt_weights: "",
        sovits_weights: "",
        rvc_model: "",
        rvc_index: "",
        astrbot_persona: "",
      });
      onNotify("已添加新角色档案", "ok");
      onRefresh();
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const uploadEmotion = async (charId: string, emo: string, prompt: string, file: File | null) => {
    if (!file) return;
    const fd = new FormData();
    fd.append("prompt", prompt);
    fd.append("file", file);
    try {
      const r = await fetch(`/api/characters/${charId}/emotion/${emo}/upload`, {
        method: "POST",
        body: fd,
      });
      if (!r.ok) throw new Error("上传参考音频失败");
      onNotify(`已更新 ${emo} 参考音频（9880 自动热加载）`, "ok");
      onRefresh();
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const addKana = async () => {
    try {
      await apiPost("/api/kana", { source: newSrc, kana: newKana, note: newNote });
      setNewSrc("");
      setNewKana("");
      setNewNote("");
      onNotify("假名规则已保存，9880 本地服务即时热生效！", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const delKana = async (id: string) => {
    try {
      await apiFetch(`/api/kana/${id}`, { method: "DELETE" });
      onNotify("已删除规则", "ok");
    } catch (e: any) {
      onNotify(e.message, "err");
    }
  };

  const syncKanaCloud = async () => {
    setSyncBusy(true);
    try {
      const res = await apiPost("/api/kana/sync-cloud", { restart_astrbot: true });
      onNotify(res.message, "ok");
    } catch (e: any) {
      onNotify(`同步云端失败: ${e.message}`, "err");
    } finally {
      setSyncBusy(false);
    }
  };

  const filteredKana = kanaDict.filter(
    (k) =>
      !kanaSearch.trim() ||
      k.source.includes(kanaSearch.trim()) ||
      k.kana.includes(kanaSearch.trim()) ||
      (k.note || "").includes(kanaSearch.trim())
  );

  return (
    <div className="space-y-6 animate-enter">
      {/* Section 1: Multi-Character Manager */}
      <section className="glass-card rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-forest-100 text-forest-700">
              <Users className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-forest-900">多角色声线资产 & 一键热切换</h2>
              <p className="text-xs text-forest-700/75">
                统一管理每个角色的 GPT-SoVITS v5 权重、4 情绪参考干声与 RVC 歌唱模型
              </p>
            </div>
          </div>
          <button
            onClick={() => setShowNewChar((v) => !v)}
            className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold"
          >
            <Plus className="w-4 h-4" /> 新建角色档案
          </button>
        </div>

        {showNewChar && (
          <div className="rounded-2xl bg-forest-50/85 border border-forest-200 p-4 space-y-3">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
              <input
                value={newChar.name}
                onChange={(e) => setNewChar((p) => ({ ...p, name: e.target.value }))}
                placeholder="角色名称（如：新角色 V1）"
                className="rounded-xl px-3 py-2 bg-white border border-forest-900/15"
              />
              <input
                value={newChar.subtitle}
                onChange={(e) => setNewChar((p) => ({ ...p, subtitle: e.target.value }))}
                placeholder="简介标签（如：48kHz · v5dev）"
                className="rounded-xl px-3 py-2 bg-white border border-forest-900/15"
              />
              <input
                value={newChar.astrbot_persona}
                onChange={(e) => setNewChar((p) => ({ ...p, astrbot_persona: e.target.value }))}
                placeholder="关联 AstrBot 人设名"
                className="rounded-xl px-3 py-2 bg-white border border-forest-900/15"
              />
              <select
                value={newChar.gpt_weights}
                onChange={(e) => setNewChar((p) => ({ ...p, gpt_weights: e.target.value }))}
                className="rounded-xl px-3 py-2 bg-white border border-forest-900/15 font-mono"
              >
                <option value="">选择 GPT 权重 (.ckpt)</option>
                {weights.gpt_weights.map((w) => <option key={w} value={w}>{w}</option>)}
              </select>
              <select
                value={newChar.sovits_weights}
                onChange={(e) => setNewChar((p) => ({ ...p, sovits_weights: e.target.value }))}
                className="rounded-xl px-3 py-2 bg-white border border-forest-900/15 font-mono"
              >
                <option value="">选择 SoVITS 权重 (.pth)</option>
                {weights.sovits_weights.map((w) => <option key={w} value={w}>{w}</option>)}
              </select>
              <select
                value={newChar.rvc_model}
                onChange={(e) => setNewChar((p) => ({ ...p, rvc_model: e.target.value }))}
                className="rounded-xl px-3 py-2 bg-white border border-forest-900/15 font-mono"
              >
                <option value="">关联 RVC 歌唱模型 (.pth)</option>
                {weights.rvc_models.map((w) => <option key={w} value={w}>{w}</option>)}
              </select>
            </div>
            <div className="flex justify-end gap-2">
              <button onClick={() => setShowNewChar(false)} className="px-3 py-1.5 rounded-xl text-xs bg-white border border-forest-200">
                取消
              </button>
              <button onClick={createCharacter} className="px-4 py-1.5 rounded-xl text-xs font-semibold bg-forest-600 text-white">
                保存角色
              </button>
            </div>
          </div>
        )}

        <div className="space-y-4">
          {characters.map((c) => (
            <div
              key={c.id}
              className={`rounded-2xl p-4 border transition-all ${
                c.active
                  ? "bg-white/90 border-forest-400 shadow-sm"
                  : "bg-white/65 border-forest-900/10"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-forest-950">{c.name}</h3>
                    {c.active && (
                      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800">
                        <CheckCircle2 className="w-3.5 h-3.5" /> 当前生效
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-forest-700/75 mt-0.5">{c.subtitle}</p>
                  <div className="text-[11px] font-mono text-forest-700/65 mt-1 flex flex-wrap gap-3">
                    <span>GPT: {c.gpt_weights || "-"}</span>
                    <span>SoVITS: {c.sovits_weights || "-"}</span>
                    <span>RVC: {c.rvc_model || "-"}</span>
                  </div>
                </div>
                {!c.active && (
                  <button
                    onClick={() => activateChar(c.id)}
                    className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold"
                  >
                    <UserCheck className="w-4 h-4" /> 一键热切换为此角色
                  </button>
                )}
              </div>

              {/* 4 Emotion Reference Clips */}
              {c.emotions && Object.keys(c.emotions).length > 0 && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-2 border-t border-forest-900/10">
                  {Object.entries(c.emotions).map(([emoKey, emoVal]) => (
                    <div key={emoKey} className="rounded-xl bg-forest-50/70 border border-forest-200/70 p-2.5 space-y-1">
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-semibold text-forest-900">
                          {emoVal.label} <span className="font-mono text-forest-600">({emoKey})</span>
                        </span>
                        <label className="inline-flex items-center gap-1 text-[11px] text-forest-700 hover:text-ribbon-600 cursor-pointer">
                          <Upload className="w-3 h-3" /> 替换音频
                          <input
                            type="file"
                            accept=".wav"
                            className="hidden"
                            onChange={(e) =>
                              uploadEmotion(c.id, emoKey, emoVal.prompt, e.target.files?.[0] || null)
                            }
                          />
                        </label>
                      </div>
                      <div className="text-[11px] text-forest-800/80 truncate" title={emoVal.prompt}>
                        「{emoVal.prompt}」
                      </div>
                      <WaveformPlayer
                        src={`/api/characters/${c.id}/emotion/${emoKey}/audio`}
                        compact
                        accent="forest"
                      />
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Section 2: TTS Kana Pronunciation Dictionary */}
      <section className="glass-card rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-ribbon-100 text-ribbon-600">
              <BookOpen className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-forest-900">TTS 日语假名发音词典（热加载）</h2>
              <p className="text-xs text-forest-700/75">
                本地修改后 9880 即刻生效；可一键同步到云端 AstrBot 纯假名翻译表
              </p>
            </div>
          </div>
          <button
            disabled={syncBusy}
            onClick={syncKanaCloud}
            className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-ribbon-500 hover:bg-ribbon-600 text-white text-xs font-semibold shadow-sm disabled:opacity-60"
          >
            <CloudUpload className="w-4 h-4" />
            {syncBusy ? "同步云端中..." : "一键同步到云端 AstrBot"}
          </button>
        </div>

        {/* Live Preview Tester */}
        <div className="rounded-2xl bg-forest-50/80 border border-forest-200 p-3.5 space-y-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-forest-900">
            <Sparkles className="w-3.5 h-3.5 text-ribbon-500" /> 实时替换测试预览
          </div>
          <input
            value={testText}
            onChange={(e) => setTestText(e.target.value)}
            className="w-full rounded-xl px-3 py-1.5 text-xs bg-white border border-forest-900/15"
          />
          <div className="text-xs font-mono text-forest-800 bg-white/75 rounded-xl px-3 py-2 border border-forest-900/10">
            输出预览：{previewOut}
          </div>
        </div>

        {/* Add Rule Row */}
        <div className="grid grid-cols-1 sm:grid-cols-12 gap-2">
          <input
            value={newSrc}
            onChange={(e) => setNewSrc(e.target.value)}
            placeholder="原文词（如：专有名词 / 角色名）"
            className="sm:col-span-3 rounded-xl px-3 py-2 text-xs bg-white/90 border border-forest-900/15"
          />
          <input
            value={newKana}
            onChange={(e) => setNewKana(e.target.value)}
            placeholder="准确平/片假名（如：ことり）"
            className="sm:col-span-4 rounded-xl px-3 py-2 text-xs bg-white/90 border border-forest-900/15"
          />
          <input
            value={newNote}
            onChange={(e) => setNewNote(e.target.value)}
            placeholder="备注（可选）"
            className="sm:col-span-3 rounded-xl px-3 py-2 text-xs bg-white/90 border border-forest-900/15"
          />
          <button
            onClick={addKana}
            className="sm:col-span-2 rounded-xl bg-forest-600 hover:bg-forest-700 text-white text-xs font-semibold py-2"
          >
            + 添加规则
          </button>
        </div>

        <div className="flex justify-end">
          <input
            value={kanaSearch}
            onChange={(e) => setKanaSearch(e.target.value)}
            placeholder="筛选词条..."
            className="rounded-xl px-3 py-1.5 text-xs bg-white/85 border border-forest-900/15 w-48"
          />
        </div>

        <div className="max-h-72 overflow-y-auto rounded-2xl border border-forest-900/10 bg-white/75">
          <table className="w-full text-left text-xs">
            <thead className="bg-forest-50/90 text-forest-800 sticky top-0">
              <tr>
                <th className="py-2.5 px-3 font-semibold">原文词</th>
                <th className="py-2.5 px-3 font-semibold">强制假名读音</th>
                <th className="py-2.5 px-3 font-semibold">备注</th>
                <th className="py-2.5 px-3 font-semibold w-16 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-forest-900/5">
              {filteredKana.map((k) => (
                <tr key={k.id} className="hover:bg-forest-50/50">
                  <td className="py-2 px-3 font-medium text-forest-950">{k.source}</td>
                  <td className="py-2 px-3 font-mono text-forest-700">{k.kana}</td>
                  <td className="py-2 px-3 text-forest-700/70">{k.note}</td>
                  <td className="py-2 px-3 text-right">
                    <button
                      onClick={() => delKana(k.id)}
                      className="p-1 rounded-lg text-forest-700/45 hover:text-rose-500"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
};
