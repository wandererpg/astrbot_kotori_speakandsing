export interface ServiceStatus {
  key: string;
  label: string;
  port: number | null;
  state: "stopped" | "starting" | "running" | "external";
  healthy: boolean;
  managed: boolean;
  external: boolean;
  pid: number | null;
  uptime_sec: number | null;
  astrbot_tunnel_up?: boolean;
  napcat_tunnel_up?: boolean;
}

export interface ServerConfig {
  configured: boolean;
  is_configured: boolean;
  skipped_setup: boolean;
  server_name: string;
  ssh_host: string;
  ssh_alias: string;
  ssh_user: string;
  ssh_port: number;
  ssh_key_path: string;
  remote_bind: string;
  tts_port: number;
  rvc_port: number;
  astrbot_container: string;
  napcat_container: string;
  astrbot_remote_port: number;
  napcat_remote_port: number;
  astrbot_local_port: number;
  napcat_local_port: number;
  forward_webuis: boolean;
  webui_mode: "tunnel" | "direct";
  astrbot_direct_url: string;
  napcat_direct_url: string;
  astrbot_data_dir: string;
  effective_astrbot_url: string;
  effective_napcat_url: string;
}

export interface CloudStorageItem {
  id: string;
  label: string;
  desc: string;
  size_mb: number;
  file_count: number;
  default_checked: boolean;
}

export interface CloudStorageReport {
  ok: boolean;
  disk: {
    total_gb: number;
    used_gb: number;
    avail_gb: number;
    use_pct: number;
  };
  items: CloudStorageItem[];
  total_cleanable_mb: number;
}

export interface LogEntry {
  ts: string;
  service?: string;
  level: string;
  text: string;
}

export interface LocalGPU {
  available: boolean;
  name: string;
  vram_used_mb: number;
  vram_free_mb: number;
  vram_total_mb: number;
  vram_pct: number;
  gpu_util_pct: number;
  temp_c: number;
  power_w: number | null;
}

export interface LocalTelemetry {
  ts: string;
  cpu_pct: number;
  ram_used_gb: number;
  ram_total_gb: number;
  ram_pct: number;
  disk_label?: string;
  disk_d_free_gb: number;
  disk_d_total_gb: number;
  gpu: LocalGPU;
}

export interface CloudTelemetry {
  online: boolean;
  configured?: boolean;
  checked_at?: string;
  status_text?: string;
  error?: string;
  mem_total_mb?: number;
  mem_used_mb?: number;
  mem_avail_mb?: number;
  swap_total_mb?: number;
  swap_used_mb?: number;
  disk_total_gb?: number;
  disk_used_gb?: number;
  disk_avail_gb?: number;
  disk_use_pct?: number;
  load_avg?: string;
  tunnel_9880?: boolean;
  tunnel_7860?: boolean;
  astrbot_container?: string;
  napcat_container?: string;
  astrbot?: { running: boolean; status: string };
  napcat?: { running: boolean; status: string };
  rvc_separator?: string;
  rvc_default_api?: string;
  tts_enabled?: boolean;
}

export interface TTSRecord {
  id: string;
  created_at: number;
  ts_str: string;
  character: string;
  emotion: string;
  text_lang: string;
  text: string;
  file_path: string;
  duration_sec: number;
  latency_sec: number;
  sample_rate: number;
  favorite: number;
}

export interface RVCRecord {
  id: string;
  created_at: number;
  ts_str: string;
  song_id: string;
  title: string;
  model_name: string;
  uvr_mode: string;
  key_shift: number;
  vocal_vol: number;
  inst_vol: number;
  reverb: number;
  delay: number;
  file_path: string;
  size_mb: number;
  duration_sec: number;
  elapsed_sec: number;
  max_peak: number;
  clip_samples: number;
  stem_dir: string;
  rvc_vocal_path: string;
  favorite: number;
  can_remix?: boolean;
}

export interface ActiveRVCJob {
  stage: string;
  percent: number;
  song_id: string;
  title?: string;
  model_name?: string;
  uvr_mode?: string;
  key_shift?: number;
  message: string;
  elapsed_sec?: number;
}

export interface KanaEntry {
  id: string;
  source: string;
  kana: string;
  note: string;
}

export interface EmotionRef {
  label: string;
  wav: string;
  prompt: string;
  lang: string;
}

export interface CharacterProfile {
  id: string;
  name: string;
  subtitle: string;
  accent: string;
  active: boolean;
  tts_version: string;
  gpt_weights: string;
  sovits_weights: string;
  rvc_model: string;
  rvc_index: string;
  astrbot_persona: string;
  emotions: Record<string, EmotionRef>;
}

export interface TrainMetricPoint {
  epoch: number;
  step: number;
  lowest_loss: number | null;
  loss_g: number | null;
  loss_d: number | null;
  loss_mel: number | null;
}

export interface RVCExperiment {
  model_name: string;
  exp_dir: string;
  latest_pth: string;
  latest_pth_name: string;
  latest_index: string;
  latest_index_name: string;
  pth_size_mb: number;
  index_size_mb: number;
  published: boolean;
}

export interface TrainRVCFullState {
  state: {
    status: string;
    stage: string;
    model_name: string;
    current_epoch: number;
    total_epochs: number;
    current_step: number;
    lowest_loss: number | null;
    message: string;
    elapsed_sec: number;
    auto_pause_tts: boolean;
  };
  metrics: TrainMetricPoint[];
  logs: LogEntry[];
  experiments: RVCExperiment[];
}

export interface GSVAnnotationRow {
  idx: number;
  wav_path: string;
  filename: string;
  speaker: string;
  lang: string;
  text: string;
  duration_sec: number;
  exists: boolean;
}

export interface GSVProjectInfo {
  exp_name: string;
  paths: {
    name: string;
    root: string;
    raw_dir: string;
    clean_dir: string;
    sliced_dir: string;
    asr_dir: string;
    list_path: string;
    exp_log_dir: string;
  };
  raw: { exists: boolean; file_count: number; total_sec: number; total_min: number };
  clean: { exists: boolean; file_count: number; total_sec: number; total_min: number };
  sliced: { exists: boolean; file_count: number; total_sec: number; total_min: number };
  annotations: { exists: boolean; path: string; total: number; valid: number };
  features: { done_1a: boolean; done_1b: boolean; done_1c: boolean; all_ready: boolean };
  weights: {
    version: string;
    latest_sovits: string;
    latest_gpt: string;
    sovits_count: number;
    gpt_count: number;
    sovits_size_mb: number;
    gpt_size_mb: number;
  };
}

export interface GSVMetricPoint {
  phase: "sovits" | "gpt";
  label: string;
  epoch: number;
  step: number;
  loss: number | null;
  acc: number | null;
}

export interface TrainGSVFullState {
  state: {
    status: string;
    stage: string;
    exp_name: string;
    version: string;
    run_mode?: string;
    current_epoch: number;
    total_epochs: number;
    current_step: number;
    latest_loss: number | null;
    latest_acc: number | null;
    message: string;
    elapsed_sec: number;
    auto_pause_tts: boolean;
  };
  metrics: GSVMetricPoint[];
  logs: LogEntry[];
  projects: GSVProjectInfo[];
  pretrained_v5dev: { version: string; ready: boolean; checks: Record<string, boolean> };
  pretrained_v5turbo: { version: string; ready: boolean; checks: Record<string, boolean> };
}

export async function apiFetch<T = any>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || data.message || msg;
    } catch {
      const txt = await res.text();
      if (txt) msg = txt;
    }
    throw new Error(msg);
  }
  return res.json();
}

export async function apiPost<T = any>(url: string, body?: any): Promise<T> {
  return apiFetch<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

export async function apiPatch<T = any>(url: string, body?: any): Promise<T> {
  return apiFetch<T>(url, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}
