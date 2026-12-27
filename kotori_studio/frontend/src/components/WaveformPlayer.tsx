import React, { useEffect, useMemo, useRef, useState } from "react";
import { Download, Pause, Play } from "lucide-react";

interface Props {
  src: string;
  compact?: boolean;
  accent?: "forest" | "ribbon";
  downloadName?: string;
}

function formatTime(sec: number): string {
  if (!isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

export const WaveformPlayer: React.FC<Props> = ({
  src,
  compact = false,
  accent = "forest",
  downloadName,
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [current, setCurrent] = useState(0);
  const [duration, setDuration] = useState(0);
  const [peaks, setPeaks] = useState<number[]>([]);

  const barCount = compact ? 42 : 64;

  // Fallback deterministic organic waveform before/if AudioContext decode completes
  const fallbackPeaks = useMemo(() => {
    let seed = 0;
    for (let i = 0; i < src.length; i++) seed = (seed * 31 + src.charCodeAt(i)) % 9973;
    return Array.from({ length: barCount }, (_, idx) => {
      const v = Math.abs(Math.sin(seed + idx * 0.48) * 0.55 + Math.cos(idx * 0.19) * 0.25) + 0.18;
      return Math.min(1, v);
    });
  }, [src, barCount]);

  const [decodedForSrc, setDecodedForSrc] = useState("");

  useEffect(() => {
    setPlaying(false);
    setCurrent(0);
    setPeaks([]);
    setDecodedForSrc("");
  }, [src]);

  // Lazily decode true waveform only when user plays (eliminates 11x background fetches on mount!)
  useEffect(() => {
    if (!playing || decodedForSrc === src) return;
    let cancelled = false;
    const controller = new AbortController();
    fetch(src, { signal: controller.signal })
      .then((r) => {
        const len = Number(r.headers.get("content-length") || 0);
        if (len > 14 * 1024 * 1024) throw new Error("skip large decode");
        return r.arrayBuffer();
      })
      .then((buf) => {
        const AC = window.AudioContext || (window as any).webkitAudioContext;
        const ctx = new AC();
        return ctx.decodeAudioData(buf).finally(() => ctx.close());
      })
      .then((audioBuf) => {
        if (cancelled) return;
        const ch = audioBuf.getChannelData(0);
        const step = Math.max(1, Math.floor(ch.length / barCount));
        const arr: number[] = [];
        let maxV = 0.01;
        for (let i = 0; i < barCount; i++) {
          let sum = 0;
          const start = i * step;
          const end = Math.min(ch.length, start + step);
          for (let j = start; j < end; j += Math.max(1, Math.floor((end - start) / 40))) {
            const a = Math.abs(ch[j]);
            if (a > sum) sum = a;
          }
          if (sum > maxV) maxV = sum;
          arr.push(sum);
        }
        setPeaks(arr.map((v) => Math.max(0.12, v / maxV)));
        setDecodedForSrc(src);
      })
      .catch(() => {});

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [playing, src, barCount, decodedForSrc]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const bars = peaks.length ? peaks : fallbackPeaks;
    const progress = duration > 0 ? current / duration : 0;
    const gap = 2.5;
    const bw = Math.max(2, (w - gap * (bars.length - 1)) / bars.length);
    const activeColor = accent === "ribbon" ? "#e07a5f" : "#2f784c";
    const idleColor = accent === "ribbon" ? "rgba(224,122,95,0.24)" : "rgba(47,120,76,0.22)";

    bars.forEach((p, idx) => {
      const x = idx * (bw + gap);
      const bh = Math.max(4, p * (h - 4));
      const y = (h - bh) / 2;
      const frac = idx / bars.length;
      ctx.fillStyle = frac <= progress ? activeColor : idleColor;
      ctx.beginPath();
      ctx.roundRect(x, y, bw, bh, 2);
      ctx.fill();
    });
  }, [peaks, fallbackPeaks, current, duration, accent]);

  const togglePlay = () => {
    const el = audioRef.current;
    if (!el) return;
    if (playing) {
      el.pause();
    } else {
      el.play().catch(() => {});
    }
  };

  const handleSeek = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const el = audioRef.current;
    const canvas = canvasRef.current;
    if (!el || !canvas || !duration) return;
    const rect = canvas.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    el.currentTime = ratio * duration;
    setCurrent(el.currentTime);
  };

  return (
    <div className={`flex items-center gap-3 ${compact ? "py-1" : "py-1.5"}`}>
      <audio
        ref={audioRef}
        src={src}
        preload="metadata"
        onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)}
        onTimeUpdate={(e) => setCurrent(e.currentTarget.currentTime || 0)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => setPlaying(false)}
      />
      <button
        onClick={togglePlay}
        className={`flex-shrink-0 flex items-center justify-center rounded-full text-white shadow-sm transition-transform active:scale-95 ${
          compact ? "w-8 h-8" : "w-9 h-9"
        } ${accent === "ribbon" ? "bg-ribbon-500 hover:bg-ribbon-600" : "bg-forest-600 hover:bg-forest-700"}`}
        title={playing ? "暂停" : "播放"}
      >
        {playing ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4 ml-0.5" />}
      </button>

      <div className="flex-1 min-w-0">
        <canvas
          ref={canvasRef}
          onClick={handleSeek}
          className={`w-full cursor-pointer block ${compact ? "h-7" : "h-9"}`}
        />
      </div>

      <span className="font-mono text-xs text-forest-800/75 flex-shrink-0 whitespace-nowrap tabular-nums">
        {formatTime(current)} / {formatTime(duration)}
      </span>

      <a
        href={src}
        download={downloadName || true}
        className="p-1.5 rounded-lg text-forest-700/70 hover:text-forest-900 hover:bg-forest-100/80 transition-colors"
        title="下载音频"
      >
        <Download className="w-4 h-4" />
      </a>
    </div>
  );
};
