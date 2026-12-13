import type { ProjectStatus, SceneStatus } from "@/api/types";

export interface StatusStyle {
  label: string;
  className: string;
  dot: string;
  description: string;
}

const PROJECT_STATUS: Record<ProjectStatus, StatusStyle> = {
  draft: {
    label: "Borrador",
    className: "bg-ink-100 text-ink-700 ring-ink-200",
    dot: "bg-ink-400",
    description: "Guion en preparación",
  },
  queued: {
    label: "En cola",
    className: "bg-amber-50 text-amber-800 ring-amber-200",
    dot: "bg-amber-500",
    description: "Esperando al worker",
  },
  generating_audio: {
    label: "Generando voz",
    className: "bg-sky-50 text-sky-800 ring-sky-200",
    dot: "bg-sky-500",
    description: "Sintetizando narración y subtítulos",
  },
  generating_images: {
    label: "Generando imágenes",
    className: "bg-violet-50 text-violet-800 ring-violet-200",
    dot: "bg-violet-500",
    description: "Creando ilustraciones FLUX",
  },
  awaiting_review: {
    label: "Revisión visual",
    className: "bg-gold-300/20 text-parchment-800 ring-gold-400",
    dot: "bg-gold-500",
    description: "La hoja de contacto espera aprobación",
  },
  rendering: {
    label: "Renderizando",
    className: "bg-sacred-100 text-sacred-800 ring-sacred-300",
    dot: "bg-sacred-500",
    description: "Animando, musicalizando y concatenando",
  },
  completed: {
    label: "Completado",
    className: "bg-emerald-50 text-emerald-800 ring-emerald-200",
    dot: "bg-emerald-500",
    description: "Entregables disponibles",
  },
  paused: {
    label: "Pausado",
    className: "bg-orange-50 text-orange-800 ring-orange-200",
    dot: "bg-orange-500",
    description: "Se reanudará desde la caché",
  },
  cancelled: {
    label: "Cancelado",
    className: "bg-rose-50 text-rose-800 ring-rose-200",
    dot: "bg-rose-500",
    description: "Trabajo detenido por el usuario",
  },
  error: {
    label: "Error",
    className: "bg-red-50 text-red-800 ring-red-200",
    dot: "bg-red-500",
    description: "Revise el log y reintente",
  },
};

const SCENE_STATUS: Record<SceneStatus, StatusStyle> = {
  pending: {
    label: "Pendiente",
    className: "bg-ink-100 text-ink-600 ring-ink-200",
    dot: "bg-ink-300",
    description: "Sin medios generados",
  },
  audio_ready: {
    label: "Voz lista",
    className: "bg-sky-50 text-sky-800 ring-sky-200",
    dot: "bg-sky-500",
    description: "Audio y subtítulos listos",
  },
  image_ready: {
    label: "Imagen lista",
    className: "bg-violet-50 text-violet-800 ring-violet-200",
    dot: "bg-violet-500",
    description: "Ilustración procesada",
  },
  animated: {
    label: "Animada",
    className: "bg-gold-300/20 text-parchment-800 ring-gold-400",
    dot: "bg-gold-500",
    description: "Clip whiteboard generado",
  },
  rendered: {
    label: "Renderizada",
    className: "bg-emerald-50 text-emerald-800 ring-emerald-200",
    dot: "bg-emerald-500",
    description: "Incluida en el vídeo final",
  },
  error: {
    label: "Error",
    className: "bg-red-50 text-red-800 ring-red-200",
    dot: "bg-red-500",
    description: "Requiere reintento",
  },
};

export function projectStatus(status: ProjectStatus): StatusStyle {
  return PROJECT_STATUS[status] ?? PROJECT_STATUS.draft;
}

export function sceneStatus(status: SceneStatus): StatusStyle {
  return SCENE_STATUS[status] ?? SCENE_STATUS.pending;
}

export const ACTIVE_STATUSES: ProjectStatus[] = [
  "queued",
  "generating_audio",
  "generating_images",
  "rendering",
];

export function isActive(status: ProjectStatus): boolean {
  return ACTIVE_STATUSES.includes(status);
}

export function canResume(status: ProjectStatus): boolean {
  return status === "paused" || status === "error";
}
