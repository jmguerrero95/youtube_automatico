import { Activity, Layers, ListOrdered, PauseCircle, PlayCircle } from "lucide-react";

import type { QueueStatus } from "@/api/types";
import { Card, Pill, ProgressBar } from "@/components/ui";
import { projectStatus } from "@/lib/status";

export function WorkerStatus({ queue }: { queue: QueueStatus | null }): JSX.Element {
  const active = queue?.active ?? false;
  const current = queue?.current_project_title;
  const sceneProgress =
    queue?.current_scene && queue?.total_scenes
      ? (queue.current_scene / queue.total_scenes) * 100
      : 0;

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-parchment-200 bg-gradient-to-r from-ink-900 to-sacred-800 px-5 py-4 text-parchment-50">
        <div className="flex items-center gap-3">
          <span className="grid h-10 w-10 place-items-center rounded-xl bg-white/10">
            {active ? (
              <Activity className="h-5 w-5 animate-pulse" aria-hidden />
            ) : (
              <PauseCircle className="h-5 w-5" aria-hidden />
            )}
          </span>
          <div>
            <p className="text-[11px] uppercase tracking-widest text-parchment-300/80">
              Worker secuencial
            </p>
            <p className="font-display text-lg">
              {queue?.worker_enabled === false
                ? "Desactivado"
                : active
                  ? "Procesando"
                  : "Inactivo"}
            </p>
          </div>
        </div>
        <Pill
          className={
            active
              ? "bg-emerald-400/15 text-emerald-200 ring-emerald-400/30"
              : "bg-white/10 text-parchment-100 ring-white/15"
          }
          dot={active ? "bg-emerald-400" : "bg-parchment-300"}
        >
          {queue?.worker_state ?? "sin datos"}
        </Pill>
      </div>

      <div className="space-y-4 p-5">
        {active ? (
          <div>
            <div className="mb-1 flex items-start justify-between gap-3">
              <p className="text-sm font-medium text-ink-800">{current}</p>
              {queue?.total_scenes ? (
                <span className="whitespace-nowrap font-mono text-xs text-ink-500">
                  Escena {queue.current_scene ?? 0}/{queue.total_scenes}
                </span>
              ) : null}
            </div>
            <ProgressBar value={sceneProgress} tone="gold" />
          </div>
        ) : (
          <p className="text-sm text-ink-500">
            El primer proyecto de la cola comenzará automáticamente. Solo se ejecuta
            un trabajo pesado a la vez para proteger la RAM.
          </p>
        )}

        <div>
          <div className="mb-2 flex items-center justify-between">
            <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-ink-500">
              <ListOrdered className="h-3.5 w-3.5" aria-hidden /> Cola FIFO
            </p>
            <span className="text-xs text-ink-400">
              {queue?.queued.length ?? 0} en espera
            </span>
          </div>
          {queue && queue.queued.length > 0 ? (
            <ol className="space-y-1.5">
              {queue.queued.slice(0, 6).map((item, index) => (
                <li
                  key={`${item.project_id}-${index}`}
                  className="flex items-center justify-between gap-2 rounded-lg bg-parchment-50 px-3 py-2 text-sm ring-1 ring-parchment-200"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="grid h-5 w-5 flex-none place-items-center rounded-full bg-ink-800 font-mono text-[10px] text-parchment-50">
                      {index + 1}
                    </span>
                    <span className="truncate text-ink-700">{item.title}</span>
                  </span>
                  <span className="flex-none text-[11px] text-ink-400">
                    {projectStatus(item.status).label}
                  </span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="rounded-lg border border-dashed border-ink-200 px-3 py-3 text-xs text-ink-400">
              No hay proyectos en espera.
            </p>
          )}
        </div>

        <div className="flex items-center gap-2 rounded-lg bg-ink-50 px-3 py-2 text-[11px] text-ink-500">
          <Layers className="h-3.5 w-3.5" aria-hidden />
          Reanudación automática desde caché tras un reinicio.
          <PlayCircle className="ml-auto h-3.5 w-3.5 text-sacred-600" aria-hidden />
        </div>
      </div>
    </Card>
  );
}
