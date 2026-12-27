import { useEffect, useRef, useState } from "react";
import {
  ActiveRVCJob,
  CharacterProfile,
  CloudTelemetry,
  KanaEntry,
  LocalTelemetry,
  LogEntry,
  RVCRecord,
  ServerConfig,
  ServiceStatus,
  TrainGSVFullState,
  TrainRVCFullState,
  TTSRecord,
} from "../api";

export interface TelemetryHistoryPoint {
  ts: string;
  vram_used_mb: number;
  gpu_util_pct: number;
  temp_c: number;
  cpu_pct: number;
}

export interface StudioLiveState {
  connected: boolean;
  services: Record<string, ServiceStatus>;
  serverConfig: ServerConfig | null;
  localTel: LocalTelemetry | null;
  localHistory: TelemetryHistoryPoint[];
  cloudTel: CloudTelemetry | null;
  cloudPollEnabled: boolean;
  logs: LogEntry[];
  ttsRecords: TTSRecord[];
  rvcRecords: RVCRecord[];
  activeRvcJob: ActiveRVCJob | null;
  trainRvc: TrainRVCFullState | null;
  trainGsv: TrainGSVFullState | null;
  characters: CharacterProfile[];
  kanaDict: KanaEntry[];
}

export function useStudioWS() {
  const [state, setState] = useState<StudioLiveState>({
    connected: false,
    services: {},
    serverConfig: null,
    localTel: null,
    localHistory: [],
    cloudTel: null,
    cloudPollEnabled: true,
    logs: [],
    ttsRecords: [],
    rvcRecords: [],
    activeRvcJob: null,
    trainRvc: null,
    trainGsv: null,
    characters: [],
    kanaDict: [],
  });

  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;

    const connect = () => {
      if (!alive) return;
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${window.location.host}/ws/live`);
      wsRef.current = ws;

      ws.onopen = () => {
        setState((prev) => ({ ...prev, connected: true }));
      };

      ws.onclose = () => {
        setState((prev) => ({ ...prev, connected: false }));
        if (alive) {
          timer = window.setTimeout(connect, 2200);
        }
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          const { type, data } = msg;

          if (type === "snapshot") {
            setState((prev) => ({
              ...prev,
              services: data.services || {},
              serverConfig: data.server_config || prev.serverConfig,
              localTel: data.telemetry?.local || null,
              localHistory: data.telemetry?.local_history || [],
              cloudTel: data.telemetry?.cloud || null,
              cloudPollEnabled: data.telemetry?.cloud_poll_enabled ?? true,
              ttsRecords: data.tts_records || [],
              rvcRecords: data.rvc_records || [],
              activeRvcJob: data.active_rvc_job || null,
              trainRvc: data.train_rvc || null,
              trainGsv: data.train_gsv || null,
              characters: data.characters || [],
              kanaDict: data.kana_dict || [],
            }));
          } else if (type === "server_config") {
            setState((prev) => ({ ...prev, serverConfig: data || prev.serverConfig }));
          } else if (type === "service_status") {
            setState((prev) => ({ ...prev, services: data || prev.services }));
          } else if (type === "telemetry") {
            setState((prev) => {
              const loc = data.local || prev.localTel;
              const nextHist = loc
                ? [
                    ...prev.localHistory.slice(-59),
                    {
                      ts: loc.ts,
                      vram_used_mb: loc.gpu?.vram_used_mb ?? 0,
                      gpu_util_pct: loc.gpu?.gpu_util_pct ?? 0,
                      temp_c: loc.gpu?.temp_c ?? 0,
                      cpu_pct: loc.cpu_pct ?? 0,
                    },
                  ]
                : prev.localHistory;
              return {
                ...prev,
                localTel: loc,
                localHistory: nextHist,
                cloudTel: data.cloud || prev.cloudTel,
              };
            });
          } else if (type === "log") {
            setState((prev) => ({
              ...prev,
              logs: [...prev.logs.slice(-399), data],
            }));
          } else if (type === "audio_tts") {
            setState((prev) => ({
              ...prev,
              ttsRecords: [data, ...prev.ttsRecords.filter((x) => x.id !== data.id)].slice(0, 100),
            }));
          } else if (type === "audio_rvc_progress") {
            setState((prev) => ({ ...prev, activeRvcJob: data }));
          } else if (type === "audio_rvc_done") {
            setState((prev) => ({
              ...prev,
              activeRvcJob: null,
              rvcRecords: [{ ...data, can_remix: true }, ...prev.rvcRecords.filter((x) => x.id !== data.id)].slice(0, 100),
            }));
          } else if (type === "rvc_records_refreshed") {
            setState((prev) => ({
              ...prev,
              rvcRecords: Array.isArray(data) ? data : prev.rvcRecords,
            }));
          } else if (type === "train_rvc_status") {
            setState((prev) => ({
              ...prev,
              trainRvc: prev.trainRvc ? { ...prev.trainRvc, state: data } : prev.trainRvc,
            }));
          } else if (type === "train_rvc_metric") {
            setState((prev) => ({
              ...prev,
              trainRvc: prev.trainRvc
                ? { ...prev.trainRvc, metrics: [...prev.trainRvc.metrics, data] }
                : prev.trainRvc,
            }));
          } else if (type === "train_rvc_log") {
            setState((prev) => ({
              ...prev,
              trainRvc: prev.trainRvc
                ? { ...prev.trainRvc, logs: [...prev.trainRvc.logs.slice(-249), data] }
                : prev.trainRvc,
            }));
          } else if (type === "train_gsv_status") {
            setState((prev) => ({
              ...prev,
              trainGsv: prev.trainGsv ? { ...prev.trainGsv, state: data } : prev.trainGsv,
            }));
          } else if (type === "train_gsv_metric") {
            setState((prev) => ({
              ...prev,
              trainGsv: prev.trainGsv
                ? { ...prev.trainGsv, metrics: [...prev.trainGsv.metrics, data] }
                : prev.trainGsv,
            }));
          } else if (type === "train_gsv_log") {
            setState((prev) => ({
              ...prev,
              trainGsv: prev.trainGsv
                ? { ...prev.trainGsv, logs: [...prev.trainGsv.logs.slice(-249), data] }
                : prev.trainGsv,
            }));
          } else if (type === "train_gsv_projects") {
            setState((prev) => ({
              ...prev,
              trainGsv: prev.trainGsv ? { ...prev.trainGsv, projects: data || [] } : prev.trainGsv,
            }));
          } else if (type === "kana_updated") {
            setState((prev) => ({ ...prev, kanaDict: data || [] }));
          } else if (type === "character_changed") {
            setState((prev) => ({ ...prev, characters: data || [] }));
          }
        } catch {
          // ignore malformed ws frame
        }
      };
    };

    connect();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
      wsRef.current?.close();
    };
  }, []);

  return { state, setState };
}
