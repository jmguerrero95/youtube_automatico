import type {
  AppSettings,
  Asset,
  AssetKind,
  LogsResponse,
  ProjectDetail,
  ProjectSummary,
  QueueStatus,
  SettingsUpdate,
  TestConnection,
  Usage,
  Validation,
  VoiceOption,
} from "./types";

/** Error HTTP con el detalle devuelto por FastAPI. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (!(init?.body instanceof FormData) && init?.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers });
  } catch (error) {
    throw new ApiError(
      0,
      error instanceof Error
        ? `No se pudo conectar con el servidor: ${error.message}`
        : "No se pudo conectar con el servidor",
    );
  }
  if (!response.ok) {
    let detail = `Error HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === "string") {
        detail = payload.detail;
      } else if (Array.isArray(payload.detail)) {
        detail = payload.detail
          .map((item) =>
            typeof item === "object" && item && "msg" in item
              ? String((item as { msg: unknown }).msg)
              : String(item),
          )
          .join("; ");
      }
    } catch {
      // La respuesta no era JSON; se conserva el mensaje genérico.
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export const api = {
  listProjects: () => apiFetch<ProjectSummary[]>("/api/projects"),

  createProject: (payload: {
    title: string;
    script_text?: string;
    voice?: string;
    voice_rate?: string;
    visual_style?: string;
    persona?: string;
    pause_for_review?: boolean;
    generate_short?: boolean;
  }) =>
    apiFetch<ProjectDetail>("/api/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getProject: (id: string) => apiFetch<ProjectDetail>(`/api/projects/${id}`),

  updateProject: (
    id: string,
    payload: Partial<{
      title: string;
      script_text: string;
      voice: string;
      voice_rate: string;
      visual_style: string;
      persona: string;
      pause_for_review: boolean;
      generate_short: boolean;
      music_asset_id: string | null;
      parchment_asset_id: string | null;
      seal_asset_id: string | null;
    }>,
  ) =>
    apiFetch<ProjectDetail>(`/api/projects/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteProject: (id: string) =>
    apiFetch<{ ok: boolean; message: string }>(`/api/projects/${id}`, {
      method: "DELETE",
    }),

  validateScript: (scriptText: string) =>
    apiFetch<Validation>("/api/projects/validate", {
      method: "POST",
      body: JSON.stringify({ script_text: scriptText }),
    }),

  validateProject: (id: string) =>
    apiFetch<Validation>(`/api/projects/${id}/validate`, { method: "POST" }),

  startProject: (id: string, force = false) =>
    apiFetch<ProjectSummary>(`/api/projects/${id}/start`, {
      method: "POST",
      body: JSON.stringify({ force }),
    }),

  pauseProject: (id: string) =>
    apiFetch<ProjectSummary>(`/api/projects/${id}/pause`, { method: "POST" }),

  resumeProject: (id: string) =>
    apiFetch<ProjectSummary>(`/api/projects/${id}/resume`, { method: "POST" }),

  cancelProject: (id: string) =>
    apiFetch<ProjectSummary>(`/api/projects/${id}/cancel`, { method: "POST" }),

  retryProject: (id: string) =>
    apiFetch<ProjectSummary>(`/api/projects/${id}/retry`, { method: "POST" }),

  approveProject: (id: string) =>
    apiFetch<ProjectSummary>(`/api/projects/${id}/approve`, { method: "POST" }),

  cleanupProject: (id: string) =>
    apiFetch<{ ok: boolean; message: string }>(
      `/api/projects/${id}/cleanup`,
      { method: "POST" },
    ),

  queueBatch: (projectIds: string[]) =>
    apiFetch<ProjectSummary[]>("/api/projects/batch/queue", {
      method: "POST",
      body: JSON.stringify({ project_ids: projectIds }),
    }),

  getLogs: (id: string, limit = 400) =>
    apiFetch<LogsResponse>(`/api/projects/${id}/logs?limit=${limit}`),

  updateScene: (sceneId: number, payload: { prompt?: string; text?: string }) =>
    apiFetch<import("./types").Scene>(`/api/scenes/${sceneId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  regenerateScene: (sceneId: number, prompt?: string) =>
    apiFetch<import("./types").Scene>(`/api/scenes/${sceneId}/regenerate`, {
      method: "POST",
      body: JSON.stringify({ prompt: prompt ?? null }),
    }),

  listAssets: (kind?: AssetKind) =>
    apiFetch<Asset[]>(`/api/assets${kind ? `?kind=${kind}` : ""}`),

  uploadAsset: (file: File, kind: AssetKind, name: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("kind", kind);
    form.append("name", name);
    return apiFetch<Asset>("/api/assets", { method: "POST", body: form });
  },

  deleteAsset: (id: string) =>
    apiFetch<{ ok: boolean }>(`/api/assets/${id}`, { method: "DELETE" }),

  createDefaultParchment: () =>
    apiFetch<Asset>("/api/assets/parchment/default", { method: "POST" }),

  getSettings: () => apiFetch<AppSettings>("/api/settings"),

  updateSettings: (payload: SettingsUpdate) =>
    apiFetch<AppSettings>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  getVoices: () => apiFetch<VoiceOption[]>("/api/settings/voices"),

  getUsage: () => apiFetch<Usage>("/api/settings/usage"),

  testProvider: (provider: "cloudflare" | "pollinations" | "edge-tts") =>
    apiFetch<TestConnection>(`/api/settings/test/${provider}`, {
      method: "POST",
    }),

  getQueue: () => apiFetch<QueueStatus>("/api/queue"),
};
