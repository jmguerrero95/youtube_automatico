import { useEffect, useState } from "react";
import {
  Captions,
  ClipboardCheck,
  FileText,
  Film,
  Image as ImageIcon,
  Layers,
  ListVideo,
  Trash2,
  Video,
} from "lucide-react";

import { api } from "@/api/client";
import type { ProjectDetail } from "@/api/types";
import {
  Alert,
  Button,
  Card,
  Pill,
  SectionTitle,
  cx,
} from "@/components/ui";
import { formatBytes } from "@/lib/format";
import { projectStatus } from "@/lib/status";

const ICONS: Record<string, JSX.Element> = {
  video_final: <Film className="h-5 w-5" />,
  short: <ListVideo className="h-5 w-5" />,
  subtitles: <Captions className="h-5 w-5" />,
  timestamps: <FileText className="h-5 w-5" />,
  contact_sheet: <ImageIcon className="h-5 w-5" />,
};

export function DeliverablesPanel({
  project,
  onCleanup,
}: {
  project: ProjectDetail;
  onCleanup: () => Promise<void>;
}): JSX.Element {
  const [timestamps, setTimestamps] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const style = projectStatus(project.status);

  useEffect(() => {
    let cancelled = false;
    if (!project.has_timestamps) {
      setTimestamps(null);
      return;
    }
    fetch(`/api/projects/${project.id}/file/timestamps`)
      .then((response) => (response.ok ? response.text() : null))
      .then((text) => {
        if (!cancelled) setTimestamps(text);
      })
      .catch(() => {
        if (!cancelled) setTimestamps(null);
      });
    return () => {
      cancelled = true;
    };
  }, [project.has_timestamps, project.id, project.updated_at]);

  const cleanup = async (): Promise<void> => {
    if (
      !window.confirm(
        "Se eliminarán clips, animaciones e imágenes temporales. Los MP4, SRT y capítulos finales se conservan. ¿Continuar?",
      )
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api.cleanupProject(project.id);
      setMessage(result.message);
      await onCleanup();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo limpiar");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <SectionTitle
          icon={<Layers className="h-5 w-5" />}
          title="Entregables"
          subtitle="Descargue el vídeo largo, el Short, los subtítulos SRT y los capítulos listos para YouTube."
          actions={
            <Pill className={style.className} dot={style.dot}>
              {style.label}
            </Pill>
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

        <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {project.deliverables.map((deliverable) => (
            <article
              key={deliverable.key}
              className={cx(
                "rounded-xl p-4 ring-1 transition-colors",
                deliverable.available
                  ? "bg-white ring-parchment-200 hover:bg-parchment-50"
                  : "bg-ink-50/60 ring-ink-100",
              )}
            >
              <div className="flex items-start justify-between gap-2">
                <span
                  className={cx(
                    "grid h-10 w-10 place-items-center rounded-xl",
                    deliverable.available
                      ? "bg-sacred-100 text-sacred-700"
                      : "bg-ink-100 text-ink-400",
                  )}
                >
                  {ICONS[deliverable.key] ?? <Film className="h-5 w-5" />}
                </span>
                <span
                  className={cx(
                    "rounded-full px-2 py-0.5 text-[10px] font-medium",
                    deliverable.available
                      ? "bg-emerald-100 text-emerald-700"
                      : "bg-ink-100 text-ink-400",
                  )}
                >
                  {deliverable.available ? "Listo" : "Pendiente"}
                </span>
              </div>
              <h3 className="mt-2 text-sm font-semibold text-ink-800">
                {deliverable.label}
              </h3>
              <p className="mt-0.5 truncate font-mono text-[11px] text-ink-400">
                {deliverable.filename}
                {deliverable.available ? ` · ${formatBytes(deliverable.size_bytes)}` : ""}
              </p>
              <div className="mt-3">
                {deliverable.available ? (
                  <a
                    href={deliverable.url}
                    download={deliverable.filename}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-ink-800 px-2.5 text-xs font-medium text-parchment-50 hover:bg-ink-700"
                  >
                    <Video className="h-3.5 w-3.5" aria-hidden /> Descargar
                  </a>
                ) : (
                  <span className="text-[11px] text-ink-400">
                    Se habilitará al completar el render.
                  </span>
                )}
              </div>
            </article>
          ))}
        </div>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <SectionTitle
            icon={<ClipboardCheck className="h-5 w-5" />}
            title="Capítulos para YouTube"
            subtitle="Pegue esta lista en la descripción del vídeo."
          />
          {timestamps ? (
            <pre className="mt-4 max-h-72 overflow-auto whitespace-pre-wrap rounded-xl bg-ink-900 p-4 font-mono text-xs leading-6 text-parchment-100">
              {timestamps}
            </pre>
          ) : (
            <p className="mt-4 rounded-xl border border-dashed border-ink-200 px-4 py-8 text-center text-sm text-ink-400">
              Los capítulos aparecerán cuando finalice la generación de audio.
            </p>
          )}
        </Card>

        <Card className="p-5">
          <SectionTitle
            icon={<Trash2 className="h-5 w-5" />}
            title="Limpieza de intermedios"
            subtitle="Libere espacio conservando los entregables finales y la caché de audio."
          />
          <div className="mt-4 rounded-xl bg-parchment-50 p-4 text-xs leading-relaxed text-ink-500 ring-1 ring-parchment-200">
            <p className="font-medium text-ink-700">Se eliminarán:</p>
            <ul className="mt-1 list-inside list-disc space-y-0.5">
              <li>Clips MP4 por escena y animaciones whiteboard.</li>
              <li>Imágenes generadas en bruto y canvas temporales.</li>
            </ul>
            <p className="mt-2 font-medium text-ink-700">Se conservarán:</p>
            <ul className="mt-1 list-inside list-disc space-y-0.5">
              <li>Vídeo final, Short, SRT, capítulos y hoja de contacto.</li>
              <li>La caché de voz para reanudar sin volver a sintetizar.</li>
            </ul>
          </div>
          <div className="mt-4 flex justify-end">
            <Button
              variant="secondary"
              icon={<Trash2 className="h-4 w-4" />}
              onClick={() => void cleanup()}
              loading={busy}
              disabled={project.status === "rendering" || project.status === "generating_images"}
            >
              Limpiar temporales
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}
