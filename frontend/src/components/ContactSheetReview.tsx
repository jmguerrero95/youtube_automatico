import { useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckCircle2,
  Eye,
  Image as ImageIcon,
  Loader2,
  Maximize2,
  Pencil,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import type { ProjectDetail, Scene } from "@/api/types";
import {
  Alert,
  Button,
  Card,
  Pill,
  SectionTitle,
  TextArea,
  cx,
} from "@/components/ui";
import { formatDuration } from "@/lib/format";
import { projectStatus, sceneStatus } from "@/lib/status";

export interface ContactSheetReviewProps {
  project: ProjectDetail;
  onRegenerate: (sceneId: number, prompt?: string) => Promise<void>;
  onSaveScene: (
    sceneId: number,
    payload: { prompt?: string; text?: string },
  ) => Promise<void>;
  onApprove: () => Promise<void>;
  busy?: boolean;
}

export function ContactSheetReview({
  project,
  onRegenerate,
  onSaveScene,
  onApprove,
  busy = false,
}: ContactSheetReviewProps): JSX.Element {
  const [expanded, setExpanded] = useState<number | null>(
    project.scenes[0]?.id ?? null,
  );
  const [drafts, setDrafts] = useState<Record<number, { prompt: string; text: string }>>(
    {},
  );
  const [working, setWorking] = useState<number | "approve" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const status = projectStatus(project.status);

  useEffect(() => {
    const next: Record<number, { prompt: string; text: string }> = {};
    for (const scene of project.scenes) {
      next[scene.id] = { prompt: scene.prompt, text: scene.text };
    }
    setDrafts(next);
  }, [project.scenes]);

  const contactSheetUrl = useMemo(
    () =>
      project.has_contact_sheet
        ? `/api/projects/${project.id}/file/contact_sheet?v=${encodeURIComponent(project.updated_at)}`
        : null,
    [project.has_contact_sheet, project.id, project.updated_at],
  );

  const draftFor = (scene: Scene) =>
    drafts[scene.id] ?? { prompt: scene.prompt, text: scene.text };

  const updateDraft = (
    scene: Scene,
    field: "prompt" | "text",
    value: string,
  ): void => {
    setDrafts((current) => ({
      ...current,
      [scene.id]: { ...draftFor(scene), ...current[scene.id], [field]: value },
    }));
  };

  const save = async (scene: Scene): Promise<void> => {
    const draft = draftFor(scene);
    setWorking(scene.id);
    setError(null);
    setMessage(null);
    try {
      await onSaveScene(scene.id, draft);
      setMessage(`Escena ${scene.index.toString().padStart(2, "0")} guardada.`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo guardar la escena");
    } finally {
      setWorking(null);
    }
  };

  const regenerate = async (scene: Scene): Promise<void> => {
    const draft = draftFor(scene);
    setWorking(scene.id);
    setError(null);
    setMessage(null);
    try {
      await onRegenerate(scene.id, draft.prompt);
      setMessage(
        `Escena ${scene.index.toString().padStart(2, "0")} regenerada con una nueva imagen.`,
      );
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "No se pudo regenerar la escena",
      );
    } finally {
      setWorking(null);
    }
  };

  const approve = async (): Promise<void> => {
    setWorking("approve");
    setError(null);
    setMessage(null);
    try {
      await onApprove();
      setMessage("Revisión aprobada. El render final está en cola.");
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "No se pudo aprobar el proyecto",
      );
    } finally {
      setWorking(null);
    }
  };

  const pendingImages = project.scenes.filter((scene) => !scene.has_image).length;

  return (
    <div className="space-y-4">
      <Card className="p-5">
        <SectionTitle
          icon={<Eye className="h-5 w-5" />}
          title="Revisión visual"
          subtitle="Revise la hoja de contacto, edite prompts o narración y apruebe el render final."
          actions={
            <Pill className={status.className} dot={status.dot}>
              {status.label}
            </Pill>
          }
        />

        {error ? (
          <div className="mt-4">
            <Alert tone="error" title="No se pudo completar la acción" onClose={() => setError(null)}>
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

        <div className="mt-4 grid gap-4 lg:grid-cols-[1.35fr_0.65fr]">
          <div className="overflow-hidden rounded-xl border border-parchment-200 bg-parchment-100">
            {contactSheetUrl ? (
              <a
                href={contactSheetUrl}
                target="_blank"
                rel="noreferrer"
                className="group relative block"
                aria-label="Abrir hoja de contacto en tamaño completo"
              >
                <img
                  src={contactSheetUrl}
                  alt="Hoja de contacto con las miniaturas numeradas de las escenas"
                  className="h-full max-h-[430px] w-full object-contain"
                />
                <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-lg bg-ink-900/75 px-2 py-1 text-[11px] text-white opacity-0 transition-opacity group-hover:opacity-100">
                  <Maximize2 className="h-3.5 w-3.5" aria-hidden /> Ampliar
                </span>
              </a>
            ) : (
              <div className="flex min-h-[240px] flex-col items-center justify-center gap-2 p-8 text-center text-sm text-ink-500">
                <ImageIcon className="h-8 w-8 text-parchment-500" aria-hidden />
                La hoja de contacto aparecerá cuando termine la generación de imágenes.
              </div>
            )}
          </div>

          <div className="space-y-3">
            <div className="rounded-xl bg-gradient-to-br from-parchment-50 to-white p-4 ring-1 ring-parchment-200">
              <p className="text-[11px] uppercase tracking-widest text-ink-400">
                Resumen del lote
              </p>
              <dl className="mt-2 space-y-2 text-sm">
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Escenas</dt>
                  <dd className="font-mono text-ink-800">{project.scenes.length}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Con imagen</dt>
                  <dd className="font-mono text-ink-800">
                    {project.scenes.length - pendingImages}/{project.scenes.length}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Escenas Short</dt>
                  <dd className="font-mono text-ink-800">{project.short_scene_count}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Duración estimada</dt>
                  <dd className="font-mono text-ink-800">
                    {formatDuration(project.estimated_duration_seconds)}
                  </dd>
                </div>
              </dl>
            </div>

            {project.status === "awaiting_review" ? (
              <Alert tone="info" title="Aprobación requerida">
                El vídeo final no se renderizará hasta que apruebe esta hoja de contacto.
              </Alert>
            ) : null}
            {pendingImages > 0 ? (
              <Alert tone="warning">
                Quedan {pendingImages} escenas sin imagen. Regenere las que falten antes de
                aprobar.
              </Alert>
            ) : null}

            <Button
              variant="gold"
              size="lg"
              className="w-full"
              icon={
                working === "approve" ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <ShieldCheck className="h-4 w-4" />
                )
              }
              onClick={() => void approve()}
              loading={working === "approve"}
              disabled={
                busy ||
                working !== null ||
                project.status !== "awaiting_review" ||
                pendingImages > 0
              }
            >
              {project.status === "completed"
                ? "Proyecto ya completado"
                : project.review_approved
                  ? "Reaprobado"
                  : "Aprobar y renderizar"}
            </Button>
            {project.status !== "awaiting_review" ? (
              <p className="text-center text-[11px] text-ink-400">
                {project.status === "draft"
                  ? "Genere las imágenes para habilitar la aprobación."
                  : "La aprobación se habilita al llegar a revisión visual."}
              </p>
            ) : null}
          </div>
        </div>
      </Card>

      <Card className="p-5">
        <SectionTitle
          icon={<Sparkles className="h-5 w-5" />}
          title="Escenas del guion"
          subtitle="Cada tarjeta permite ajustar el prompt visual y la narración antes del render."
        />
        <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {project.scenes.map((scene) => {
            const style = sceneStatus(scene.status);
            const draft = draftFor(scene);
            const isOpen = expanded === scene.id;
            const isWorking = working === scene.id;
            return (
              <article
                key={scene.id}
                className={cx(
                  "overflow-hidden rounded-xl bg-white ring-1 transition-shadow",
                  isOpen ? "ring-gold-400 shadow-glow" : "ring-ink-100 hover:ring-parchment-300",
                )}
              >
                <button
                  type="button"
                  className="block w-full text-left"
                  onClick={() => setExpanded(isOpen ? null : scene.id)}
                  aria-expanded={isOpen}
                  aria-label={`Expandir escena ${scene.index}`}
                >
                  <div className="relative aspect-video bg-gradient-to-br from-parchment-100 to-parchment-200">
                    {scene.image_url ? (
                      <img
                        src={scene.image_url}
                        alt={`Miniatura de la escena ${scene.index}`}
                        className="h-full w-full object-contain"
                        loading="lazy"
                      />
                    ) : (
                      <div className="grid h-full place-items-center text-parchment-500">
                        <ImageIcon className="h-7 w-7" aria-hidden />
                      </div>
                    )}
                    <span className="absolute left-2 top-2 rounded-md bg-ink-900/80 px-1.5 py-0.5 font-mono text-[10px] text-white">
                      {String(scene.index).padStart(2, "0")}
                    </span>
                    <span className="absolute right-2 top-2">
                      <Pill className={style.className} dot={style.dot}>
                        {style.label}
                      </Pill>
                    </span>
                    {scene.is_short ? (
                      <span className="absolute bottom-2 left-2 rounded-md bg-gold-500 px-1.5 py-0.5 text-[10px] font-semibold text-ink-900">
                        SHORT
                      </span>
                    ) : null}
                  </div>
                  <div className="px-3 py-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="truncate text-xs font-medium text-ink-700">
                        {scene.chapter_title ?? (scene.kind === "quote" ? "Cita bíblica" : "Escena")}
                      </p>
                      <span className="font-mono text-[10px] text-ink-400">
                        {formatDuration(scene.duration_seconds)}
                      </span>
                    </div>
                    <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-ink-500">
                      {scene.kind === "quote"
                        ? scene.quote_text
                        : scene.text || "Sin narración"}
                    </p>
                  </div>
                </button>

                {isOpen ? (
                  <div className="space-y-2.5 border-t border-parchment-200 bg-parchment-50/70 p-3">
                    {scene.kind === "normal" ? (
                      <label className="block">
                        <span className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink-500">
                          <Pencil className="h-3 w-3" aria-hidden /> Prompt visual
                        </span>
                        <TextArea
                          value={draft.prompt}
                          onChange={(event) => updateDraft(scene, "prompt", event.target.value)}
                          rows={3}
                          disabled={busy || isWorking || project.status === "rendering"}
                          className="text-xs"
                          aria-label={`Prompt de la escena ${scene.index}`}
                        />
                      </label>
                    ) : (
                      <div className="rounded-lg bg-parchment-100 px-2.5 py-2 text-xs text-parchment-900 ring-1 ring-parchment-200">
                        <p className="font-display italic">“{scene.quote_text}”</p>
                        <p className="mt-0.5 text-[10px] text-parchment-700">
                          {scene.quote_reference}
                        </p>
                      </div>
                    )}

                    <label className="block">
                      <span className="mb-1 flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wide text-ink-500">
                        <Pencil className="h-3 w-3" aria-hidden /> Narración
                      </span>
                      <TextArea
                        value={draft.text}
                        onChange={(event) => updateDraft(scene, "text", event.target.value)}
                        rows={3}
                        disabled={busy || isWorking || project.status === "rendering"}
                        className="text-xs"
                        placeholder="Texto leído por la voz neuronal"
                        aria-label={`Narración de la escena ${scene.index}`}
                      />
                    </label>

                    {scene.error_message ? (
                      <p className="rounded bg-red-50 px-2 py-1 text-[11px] text-red-700">
                        {scene.error_message}
                      </p>
                    ) : null}

                    <div className="flex flex-wrap gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        icon={<Save className="h-3.5 w-3.5" />}
                        onClick={() => void save(scene)}
                        loading={isWorking}
                        disabled={busy || isWorking}
                      >
                        Guardar
                      </Button>
                      {scene.kind === "normal" ? (
                        <Button
                          size="sm"
                          variant="gold"
                          icon={<RefreshCw className="h-3.5 w-3.5" />}
                          onClick={() => void regenerate(scene)}
                          loading={isWorking}
                          disabled={busy || isWorking}
                          aria-label={`Regenerar escena ${scene.index}`}
                        >
                          Regenerar
                        </Button>
                      ) : null}
                      {scene.audio_url ? (
                        <a
                          href={scene.audio_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex h-8 items-center gap-1 rounded-lg px-2.5 text-xs text-sky-700 ring-1 ring-inset ring-sky-200 hover:bg-sky-50"
                        >
                          Escuchar voz
                        </a>
                      ) : null}
                    </div>
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>

        {project.review_approved ? (
          <div className="mt-4 flex items-center gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800 ring-1 ring-emerald-200">
            <CheckCircle2 className="h-4 w-4" aria-hidden />
            Revisión aprobada por el usuario.
            <Check className="ml-auto h-4 w-4" aria-hidden />
          </div>
        ) : null}
      </Card>
    </div>
  );
}
