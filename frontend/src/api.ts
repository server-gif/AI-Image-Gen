export type Hardware = {
  os: string; cpu: string; cores: number; threads: number; ram_gb: number; ram_free_gb: number;
  gpus: { vendor: string; name: string; vram_mb?: number; free_mb?: number; integrated?: boolean }[];
  igpu: { name: string; memory_mb: number; shared_mb: number } | null;
  cuda_driver: number | null; vram_mb: number; vram_free_mb: number;
  recommended_backend: string; backend: string;
};

export type SystemInfo = {
  app: string; version: string; hardware: Hardware;
  settings: { backend: string; llm_model: string | null; image_model: string | null; voice: string; video_quality?: string };
  ready: { llm: boolean; image: boolean; tts: boolean; ffmpeg: boolean };
  llm_loaded: string | null;
  video_ready: boolean;
};

export type DownloadTask = {
  id: string; status: "queued" | "downloading" | "extracting" | "done" | "error" | "cancelled";
  done: number; total: number; speed: number; file: string; error: string | null;
  stopping?: boolean;   // paused, but still finishing the current step (e.g. unpacking)
};

export type Component = {
  id: string; kind: "engine" | "model"; category: "llm" | "image" | "video" | "tts" | "music" | "tool";
  name: string; description: string; size_mb: number; download_mb: number; license: string; backend: string | null;
  installed: boolean; fit: string; reason: string; tags: string[]; studio: boolean; soon: boolean;
  custom: boolean; url: string | null; download: DownloadTask | null;
  i2v?: boolean;   // video models: can animate a picture (image-to-video)
};
export type Catalog = {
  components: Component[]; recommended: string[];
  active: { llm: string | null; image: string | null; video: string | null; stt: string | null }; custom_kinds: Record<string, string>;
};

export type Job = {
  id: string; kind: string; title: string; status: "queued" | "running" | "done" | "error" | "cancelled";
  progress: number; stage: string; error: string | null; result: any; created: number; ref?: string | null;
  info?: RenderInfo | Record<string, never>;
};
/** Live details of a Studio render: each scene's picture once painted, and time left (null = not known yet). */
export type RenderInfo = {
  project: string; scenes: { image: string | null; state: "waiting" | "painting" | "animating" | "done"; moving: boolean }[];
  eta_s: number | null; eta_at: number; picture_s: number | null;
};
/** Typical durations measured on this PC (null = never timed here). */
export type Estimates = {
  picture_s: number | null; picture_fast_s: number | null; clip_s: { fast: number | null; best: number | null };
  edit_still_s: number | null; edit_ai_s: number | null; assemble_s: number | null;
};
/** "about 40 s", "about 1½ min", "about 12 min", "about 1 h 5 min" */
export function fmtAbout(s: number): string {
  if (s < 60) return `about ${Math.max(5, Math.round(s / 5) * 5)} s`;
  if (s < 600) { const h = Math.round(s / 30) / 2; return `about ${Math.floor(h)}${h % 1 ? "½" : ""} min`; }
  const m = Math.round(s / 60);
  return m < 60 ? `about ${m} min` : `about ${Math.floor(m / 60)} h ${m % 60} min`;
}
/** Seconds for a whole render from this PC's timings, or null if any part was never timed (same rule as the backend). */
export function renderEstimate(e: Estimates | null, scenes: number, clips: number, quality: string): number | null {
  if (!e || e.picture_s == null || e.assemble_s == null) return null;
  const clip = quality === "best" ? e.clip_s.best : e.clip_s.fast;
  if (clips && (clip == null || e.edit_ai_s == null)) return null;
  if (scenes > clips && e.edit_still_s == null) return null;
  return scenes * e.picture_s + clips * (clip ?? 0) + clips * (e.edit_ai_s ?? 0) + (scenes - clips) * (e.edit_still_s ?? 0) + e.assemble_s;
}

export type Scene = { narration: string; image_prompt: string };
export type Script = {
  title: string; scenes: Scene[]; description: string; hashtags: string[];
  topic?: string; tone?: string; language?: string;
};

export type Project = {
  id: string; title: string; status: string; duration: number | null; created: number;
  style: string; description: string; hashtags: string[]; video: string | null; thumb: string | null;
};

export type Voice = { id: string; label: string; lang: string };

export type SceneDetail = {
  index: number; narration: string; image_prompt: string; image: string; audio: string; duration: number; rev: number;
  motion: "ai" | "still"; clip: string | null;
};
export type ProjectDetail = {
  id: string; script: Script; voice: string; style: string; speed: number; captions: boolean;
  music: string; music_volume: number; motion: string; can_animate: boolean; status: string; scenes: SceneDetail[];
  project: string; video: string; thumb: string; duration: number | null;
};
export type MusicOption = { id: string; label: string };
export type Creation = {
  id: string; kind: "image" | "video" | "voice" | "transcript"; url: string; thumb?: string; created: number; seconds?: number;
  prompt?: string; negative?: string; style?: string; aspect?: string; model?: string; model_name?: string;
  seed?: number | null; width?: number; height?: number; image?: string | null; duration?: number; quality?: string; real?: boolean;
  text?: string; voice?: string; voice_name?: string; speed?: number;
  title?: string; segments?: Segment[]; language?: string; spoken?: string; language_name?: string; translate?: boolean;
  words?: number; audio?: string; srt?: string; vtt?: string;
};
export type Segment = { start: number; end: number; text: string };
export type TranscribeOptions = {
  engine: boolean; ffmpeg: boolean; models: { id: string; name: string; translates: boolean; rtf: number | null }[];
  active: string | null; languages: Record<string, string>; setup: string[]; gpu: boolean; gpu_engine_available: boolean;
};
export type ToolModel = { id: string; name: string; i2v: boolean; arch: string | null };
/** An image model that runs on Google's or Meta's servers with the user's own API key (backend online.py). */
export type OnlineModel = {
  id: string; name: string; online: true; provider: "google" | "meta"; provider_name: string; price: string;
  ready: boolean; key_url: string; key_help: string;
};
export type ToolOptions = {
  image_models: ToolModel[]; online_image_models?: OnlineModel[]; video_models: ToolModel[]; active: { image: string | null; video: string | null };
  styles: string[]; video_quality: string;
};
export type MusicOptions = { moods: MusicOption[]; tracks: MusicOption[]; tone_mood: Record<string, string> };

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers || {}) } });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const body = await r.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch { /* not json */ }
    throw new Error(msg || `Request failed (${r.status})`);
  }
  const type = r.headers.get("content-type") || "";
  return (type.includes("json") ? r.json() : r.text()) as Promise<T>;
}

export const post = <T = any>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

/** Thrown by waitForJob when the page that was watching the job is closed (the job itself keeps running). */
export class Detached extends Error {
  constructor() { super("Detached"); this.name = "Detached"; }
}

/** Follow a job until it finishes. `watching` returning false (page left) stops following, not the job. */
export async function waitForJob(id: string, onUpdate: (j: Job) => void, watching: () => boolean = () => true): Promise<Job> {
  for (;;) {
    if (!watching()) throw new Detached();
    const j = await api<Job>(`/api/jobs/${id}`);
    onUpdate(j);
    if (j.status === "done" || j.status === "error" || j.status === "cancelled") return j;
    await new Promise((r) => setTimeout(r, 800));
  }
}

/** A job of these kinds that is still waiting or running, e.g. one started before you switched pages. */
export async function activeJob(kinds: string[], match: (j: Job) => boolean = () => true): Promise<Job | null> {
  const list = await api<Job[]>("/api/jobs").catch(() => [] as Job[]);
  return list.find((j) => kinds.includes(j.kind) && (j.status === "queued" || j.status === "running") && match(j)) ?? null;
}

export const fmtMB = (bytes: number) =>
  bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(2)} GB` : `${Math.round(bytes / 1024 ** 2)} MB`;

export const fmtSize = (mb: number) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

export function store<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

export function save(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ }
}
