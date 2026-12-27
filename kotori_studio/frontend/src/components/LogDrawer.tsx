import React, { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronUp, Search, Terminal, Trash2 } from "lucide-react";
import { LogEntry } from "../api";

interface Props {
  logs: LogEntry[];
  onClear: () => void;
}

const SERVICE_TABS = [
  { key: "all", label: "全部" },
  { key: "tts_9880", label: "TTS 9880" },
  { key: "rvc_7860", label: "RVC 7860" },
  { key: "ssh_tunnel", label: "SSH 隧道" },
  { key: "gsv_webui", label: "GSV WebUI" },
];

export const LogDrawer: React.FC<Props> = ({ logs, onClear }) => {
  const [open, setOpen] = useState(false);
  const [filterSvc, setFilterSvc] = useState("all");
  const [q, setQ] = useState("");
  const endRef = useRef<HTMLDivElement | null>(null);

  const filtered = useMemo(() => {
    return logs.filter((l) => {
      if (filterSvc !== "all" && l.service !== filterSvc) return false;
      if (q.trim() && !l.text.toLowerCase().includes(q.trim().toLowerCase())) return false;
      return true;
    });
  }, [logs, filterSvc, q]);

  useEffect(() => {
    if (open) endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [filtered.length, open]);

  return (
    <div className="glass-card rounded-2xl overflow-hidden">
      <div
        className="flex items-center justify-between px-4 py-2.5 cursor-pointer hover:bg-white/40 transition-colors"
        onClick={() => setOpen((v) => !v)}
      >
        <div className="flex items-center gap-2.5">
          <Terminal className="w-4 h-4 text-forest-600" />
          <span className="text-sm font-semibold text-forest-900">实时运行日志终端</span>
          <span className="px-2 py-0.5 text-xs font-mono rounded-full bg-forest-100 text-forest-700">
            {filtered.length} 条
          </span>
        </div>
        <button className="p-1 text-forest-700">
          {open ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
        </button>
      </div>

      {open && (
        <div className="border-t border-forest-900/10 p-3 space-y-2.5 bg-white/50">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 flex-wrap">
              {SERVICE_TABS.map((t) => (
                <button
                  key={t.key}
                  onClick={() => setFilterSvc(t.key)}
                  className={`px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                    filterSvc === t.key
                      ? "bg-forest-600 text-white shadow-sm"
                      : "bg-forest-50/90 text-forest-800 hover:bg-forest-100"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-forest-600/60 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="搜索日志关键字..."
                  className="pl-7 pr-2.5 py-1 text-xs rounded-lg border border-forest-900/15 bg-white/85 focus:outline-none focus:border-forest-500 w-44"
                />
              </div>
              <button
                onClick={onClear}
                className="flex items-center gap-1 px-2.5 py-1 text-xs rounded-lg bg-white/80 border border-forest-900/10 text-forest-700 hover:text-ribbon-600"
              >
                <Trash2 className="w-3.5 h-3.5" /> 清空
              </button>
            </div>
          </div>

          <div className="h-56 overflow-y-auto rounded-xl bg-[#16261d] text-[#d9f0e2] p-3 font-mono text-xs leading-relaxed">
            {filtered.length === 0 ? (
              <div className="text-forest-300/60 py-10 text-center">暂无日志输出，启动任意服务后将实时显示在这里</div>
            ) : (
              filtered.map((l, i) => (
                <div key={i} className="whitespace-pre-wrap break-all">
                  <span className="text-emerald-400/70 mr-2">[{l.ts}]</span>
                  {l.service && <span className="text-amber-300/80 mr-2">[{l.service}]</span>}
                  <span
                    className={
                      l.level === "error"
                        ? "text-rose-300"
                        : l.level === "warn"
                        ? "text-amber-200"
                        : "text-emerald-50/95"
                    }
                  >
                    {l.text}
                  </span>
                </div>
              ))
            )}
            <div ref={endRef} />
          </div>
        </div>
      )}
    </div>
  );
};
