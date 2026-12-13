import { useMemo, useState } from "react";
import { CheckSquare, Layers3, ListChecks, RefreshCw, Square } from "lucide-react";

import { api } from "@/api/client";
import type { ProjectSummary } from "@/api/types";
import { Alert, Button, Card, SectionTitle, cx } from "@/components/ui";
import { formatDuration } from "@/lib/format";
import { isActive } from "@/lib/status";
import { useStudio } from "@/state/StudioContext";

const SELECTABLE = new Set(["draft", "paused", "error", "cancelled"]);

export function BatchQueue(): JSX.Element {
  const { projects, queue, refreshAll, refreshQueue } = useStudio();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const selectable = useMemo(
    () => projects.filter((project) => SELECTABLE.has(project.status)),
    [projects],
  );

  const toggle = (id: string): void => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = (): void => {
    setSelected((current) =>
      current.size === selectable.length
        ? new Set()
        : new Set(selectable.map((project) => project.id)),
    );
  };

  const enqueue = async (ids: string[]): Promise<void> => {
    if (ids.length === 0) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api.queueBatch(ids);
      setMessage(
        `${ids.length} ${ids.length === 1 ? "proyecto encolado" : "proyectos encolados"} en orden FIFO.`,
      );
      setSelected(new Set());
      await refreshAll();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo encolar el lote");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="p-5">
      <SectionTitle
        icon={<Layers3 className="h-5 w-5" />}
        title="Cola por lotes"
        subtitle="Seleccione borradores o proyectos pausados. El worker procesa uno a uno y guarda la caché."
        actions={
          <>
            <Button
              size="sm"
              variant="secondary"
              icon={<RefreshCw className="h-3.5 w-3.5" />}
              onClick={() => void refreshQueue()}
            >
              Actualizar
            </Button>
            <Button
              size="sm"
              variant="gold"
              icon={<ListChecks className="h-3.5 w-3.5" />}
              onClick={() => void enqueue([...selected])}
              loading={busy}
              disabled={selected.size === 0}
            >
              Encolar {selected.size > 0 ? `(${selected.size})` : ""}
            </Button>
          </>
        }
      />

      {error ? (
        <div className="mt-4">
          <Alert tone="error" onClose={() => setError(null)}>
            {error}
          </Alert>
        </div>
      ) : null}
      {message ? (
        <div className="mt-4">
          <Alert tone="success" onClose={() => setMessage(null)}>
            {message}
          </Alert>
        </div>
      ) : null}

      <div className="mt-4 grid gap-4 lg:grid-cols-[1.2fr_0.8fr]">
        <div>
          <div className="mb-2 flex items-center justify-between">
            <button
              type="button"
              onClick={toggleAll}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-600 hover:text-ink-900"
              disabled={selectable.length === 0}
            >
              {selected.size === selectable.length && selectable.length > 0 ? (
                <CheckSquare className="h-4 w-4 text-sacred-600" aria-hidden />
              ) : (
                <Square className="h-4 w-4" aria-hidden />
              )}
              {selected.size === selectable.length && selectable.length > 0
                ? "Quitar selección"
                : "Seleccionar todos"}
            </button>
            <span className="text-[11px] text-ink-400">
              {selectable.length} disponibles
            </span>
          </div>

          {selectable.length === 0 ? (
            <p className="rounded-xl border border-dashed border-ink-200 px-4 py-6 text-center text-sm text-ink-400">
              Cree o reanude un proyecto para añadirlo al lote.
            </p>
          ) : (
            <ul className="max-h-64 space-y-1.5 overflow-y-auto pr-1">
              {selectable.map((project) => (
                <BatchRow
                  key={project.id}
                  project={project}
                  checked={selected.has(project.id)}
                  onToggle={() => toggle(project.id)}
                />
              ))}
            </ul>
          )}
        </div>

        <div className="rounded-xl bg-ink-900 p-4 text-parchment-50">
          <p className="text-[11px] uppercase tracking-widest text-parchment-300/70">
            Trabajo actual
          </p>
          {queue?.active ? (
            <>
              <p className="mt-1 truncate font-display text-lg">
                {queue.current_project_title}
              </p>
              <p className="mt-1 text-xs text-parchment-300">
                Escena {queue.current_scene ?? 0} de {queue.total_scenes ?? 0}
              </p>
            </>
          ) : (
            <p className="mt-1 text-sm text-parchment-200">
              Sin trabajo activo. La cola arrancará en cuanto encole un proyecto.
            </p>
          )}
          <div className="mt-4 space-y-1.5">
            {(queue?.queued ?? []).slice(0, 4).map((item, index) => (
              <div
                key={`${item.project_id}-${index}`}
                className="flex items-center gap-2 rounded-lg bg-white/5 px-2.5 py-2 text-xs"
              >
                <span className="grid h-4 w-4 place-items-center rounded-full bg-gold-400 font-mono text-[9px] text-ink-900">
                  {index + 1}
                </span>
                <span className="truncate">{item.title}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Card>
  );
}

function BatchRow({
  project,
  checked,
  onToggle,
}: {
  project: ProjectSummary;
  checked: boolean;
  onToggle: () => void;
}): JSX.Element {
  const active = isActive(project.status);
  return (
    <li>
      <button
        type="button"
        onClick={onToggle}
        className={cx(
          "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm ring-1 ring-inset transition-colors",
          checked
            ? "bg-sacred-50 ring-sacred-300"
            : "bg-white ring-ink-100 hover:bg-parchment-50",
        )}
        aria-pressed={checked}
      >
        {checked ? (
          <CheckSquare className="h-4 w-4 flex-none text-sacred-600" aria-hidden />
        ) : (
          <Square className="h-4 w-4 flex-none text-ink-300" aria-hidden />
        )}
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium text-ink-800">
            {project.title}
          </span>
          <span className="block text-[11px] text-ink-400">
            {project.scene_count} escenas · {formatDuration(project.estimated_duration_seconds)}
          </span>
        </span>
        {active ? (
          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] text-amber-800">
            activo
          </span>
        ) : null}
      </button>
    </li>
  );
}
