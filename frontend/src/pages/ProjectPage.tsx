import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  BookOpen,
  Clapperboard,
  Download,
  Eye,
  Loader2,
  Pause,
  Play,
  RotateCcw,
  Save,
  Settings2,
  Sparkles,
  Square,
  Trash2,
  TriangleAlert,
} from "lucide-react";

import { api } from "@/api/client";
import type {
  Asset,
  ProjectDetail,
  Validation,
  VoiceOption,
} from "@/api/types";
import { ContactSheetReview } from "@/components/ContactSheetReview";
import { DeliverablesPanel } from "@/components/DeliverablesPanel";
import { LogsPanel } from "@/components/LogsPanel";
import { NeuronQuotaBadge } from "@/components/NeuronQuotaBadge";
import { PageHeader } from "@/components/Layout";
import { ScriptEditor } from "@/components/ScriptEditor";
import {
  Alert,
  Button,
  Card,
  Field,
  Pill,
  ProgressBar,
  SectionTitle,
  Select,
  Spinner,
  TextArea,
  TextInput,
  Toggle,
  cx,
} from "@/components/ui";
import { formatDateTime, formatDuration, formatMinutes } from "@/lib/format";
import { canResume, isActive, projectStatus } from "@/lib/status";
import { useStudio } from "@/state/StudioContext";

type Tab = "script" | "production" | "review" | "deliverables";

const TABS: Array<{ id: Tab; label: string; icon: JSX.Element }> = [
  { id: "script", label: "Guion", icon: <BookOpen className="h-4 w-4" /> },
  { id: "production", label: "Producción", icon: <Settings2 className="h-4 w-4" /> },
  { id: "review", label: "Revisión visual", icon: <Eye className="h-4 w-4" /> },
  { id: "deliverables", label: "Entregables", icon: <Download className="h-4 w-4" /> },
];

const RATES = ["-12%", "-8%", "-4%", "+0%", "+4%", "+8%", "+12%"];

export function ProjectPage(): JSX.Element {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const { usage, projectEvents, refreshProjects, refreshQueue } = useStudio();
  const [project, setProject] = useState<ProjectDetail | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [tab, setTab] = useState<Tab>("script");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [validation, setValidation] = useState<Validation | null>(null);

  const [title, setTitle] = useState("");
  const [script, setScript] = useState("");
  const [voice, setVoice] = useState("");
  const [rate, setRate] = useState("-4%");
  const [style, setStyle] = useState("");
  const [persona, setPersona] = useState("");
  const [pauseForReview, setPauseForReview] = useState(true);
  const [generateShort, setGenerateShort] = useState(true);
  const [musicId, setMusicId] = useState("");
  const [parchmentId, setParchmentId] = useState("");
  const [sealId, setSealId] = useState("");

  const applyProject = useCallback((value: ProjectDetail): void => {
    setProject(value);
    setTitle(value.title);
    setScript(value.script_text);
    setVoice(value.voice);
    setRate(value.voice_rate);
    setStyle(value.visual_style);
    setPersona(value.persona);
    setPauseForReview(value.pause_for_review);
    setGenerateShort(value.generate_short);
    setMusicId(value.music_asset_id ?? "");
    setParchmentId(value.parchment_asset_id ?? "");
    setSealId(value.seal_asset_id ?? "");
  }, []);

  const load = useCallback(
    async (showSpinner = true): Promise<void> => {
      if (!projectId) return;
      if (showSpinner) setLoading(true);
      try {
        const loaded = await api.getProject(projectId);
        applyProject(loaded);
        setError(null);
        try {
          setValidation(await api.validateProject(projectId));
        } catch {
          setValidation(null);
        }
      } catch (caught) {
        setError(
          caught instanceof Error ? caught.message : "No se pudo cargar el proyecto",
        );
      } finally {
        if (showSpinner) setLoading(false);
      }
    },
    [projectId, applyProject],
  );

  useEffect(() => {
    void load(true);
  }, [load]);

  useEffect(() => {
    let cancelled = false;
    void api
      .getVoices()
      .then((loaded) => {
        if (!cancelled) setVoices(loaded);
      })
      .catch(() => undefined);
    void api
      .listAssets()
      .then((loaded) => {
        if (!cancelled) setAssets(loaded);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const realtime = projectId ? projectEvents[projectId] : undefined;

  useEffect(() => {
    if (!realtime) return;
    setProject((current) =>
      current
        ? {
            ...current,
            status: realtime.status,
            progress: realtime.progress,
            current_stage: realtime.current_stage,
            error_message: realtime.error_message,
            duration_seconds: realtime.duration_seconds,
          }
        : current,
    );
    if (
      ["awaiting_review", "completed", "error", "paused", "cancelled"].includes(
        realtime.status,
      )
    ) {
      void load(false);
      void refreshProjects();
      void refreshQueue();
    }
  }, [realtime, load, refreshProjects, refreshQueue]);

  const dirty = useMemo(() => {
    if (!project) return false;
    return (
      title !== project.title ||
      script !== project.script_text ||
      voice !== project.voice ||
      rate !== project.voice_rate ||
      style !== project.visual_style ||
      persona !== project.persona ||
      pauseForReview !== project.pause_for_review ||
      generateShort !== project.generate_short ||
      (musicId || null) !== project.music_asset_id ||
      (parchmentId || null) !== project.parchment_asset_id ||
      (sealId || null) !== project.seal_asset_id
    );
  }, [
    project,
    title,
    script,
    voice,
    rate,
    style,
    persona,
    pauseForReview,
    generateShort,
    musicId,
    parchmentId,
    sealId,
  ]);

  const payload = useMemo(
    () => ({
      title: title.trim() || project?.title || "Proyecto sin título",
      script_text: script,
      voice,
      voice_rate: rate,
      visual_style: style,
      persona,
      pause_for_review: pauseForReview,
      generate_short: generateShort,
      music_asset_id: musicId || null,
      parchment_asset_id: parchmentId || null,
      seal_asset_id: sealId || null,
    }),
    [
      title,
      project?.title,
      script,
      voice,
      rate,
      style,
      persona,
      pauseForReview,
      generateShort,
      musicId,
      parchmentId,
      sealId,
    ],
  );

  const save = useCallback(async (): Promise<ProjectDetail | null> => {
    if (!projectId) return null;
    setActionBusy("save");
    setError(null);
    setMessage(null);
    try {
      const updated = await api.updateProject(projectId, payload);
      applyProject(updated);
      setMessage("Cambios guardados.");
      await refreshProjects();
      try {
        setValidation(await api.validateProject(projectId));
      } catch {
        // La validación en vivo del editor sigue funcionando.
      }
      return updated;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo guardar");
      return null;
    } finally {
      setActionBusy(null);
    }
  }, [projectId, payload, applyProject, refreshProjects]);

  const runAction = async (
    action: "start" | "pause" | "resume" | "cancel" | "retry" | "approve",
  ): Promise<void> => {
    if (!projectId) return;
    setActionBusy(action);
    setError(null);
    setMessage(null);
    try {
      if (action === "start") {
        if (dirty) {
          const saved = await save();
          if (!saved) return;
        }
        await api.startProject(projectId);
        setMessage("Proyecto encolado. El worker comenzará en orden FIFO.");
      } else if (action === "pause") {
        await api.pauseProject(projectId);
        setMessage("Pausa solicitada; se detendrá en el siguiente punto seguro.");
      } else if (action === "resume") {
        await api.resumeProject(projectId);
        setMessage("Proyecto reanudado desde la caché.");
      } else if (action === "cancel") {
        await api.cancelProject(projectId);
        setMessage("Proyecto cancelado.");
      } else if (action === "retry") {
        await api.retryProject(projectId);
        setMessage("Reintento encolado conservando lo generado.");
      } else {
        await api.approveProject(projectId);
        setMessage("Revisión aprobada. Render final en cola.");
      }
      await load(false);
      await refreshProjects();
      await refreshQueue();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo completar la acción");
    } finally {
      setActionBusy(null);
    }
  };

  const removeProject = async (): Promise<void> => {
    if (!project || !projectId) return;
    if (!window.confirm(`¿Eliminar el proyecto “${project.title}” y todos sus archivos?`)) {
      return;
    }
    setActionBusy("delete");
    setError(null);
    try {
      await api.deleteProject(projectId);
      await refreshProjects();
      navigate("/");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo eliminar");
      setActionBusy(null);
    }
  };

  if (loading) {
    return (
      <Card className="flex items-center justify-center gap-2 p-16 text-sm text-ink-500">
        <Loader2 className="h-5 w-5 animate-spin" /> Cargando proyecto…
      </Card>
    );
  }

  if (!project) {
    return (
      <div className="space-y-4">
        <Alert tone="error" title="Proyecto no disponible">
          {error ?? "No se encontró el proyecto solicitado."}
        </Alert>
        <Link to="/" className="text-sm font-medium text-sacred-700 hover:underline">
          Volver al panel
        </Link>
      </div>
    );
  }

  const status = projectStatus(project.status);
  const active = isActive(project.status);
  const music = assets.filter((asset) => asset.kind === "music");
  const parchments = assets.filter((asset) => asset.kind === "parchment");
  const seals = assets.filter((asset) => asset.kind === "seal");

  return (
    <div className="space-y-5">
      <div>
        <Link
          to="/"
          className="inline-flex items-center gap-1 text-xs font-medium text-ink-500 hover:text-ink-800"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Volver al panel
        </Link>
      </div>

      <PageHeader
        eyebrow={project.chapters[0]?.title ?? "Proyecto"}
        title={project.title}
        description={status.description}
        actions={
          <>
            <Pill className={status.className} dot={status.dot}>
              {status.label}
            </Pill>
            {(project.status === "draft" || project.status === "cancelled") && (
              <Button
                variant="gold"
                icon={<Play className="h-4 w-4" />}
                onClick={() => void runAction("start")}
                loading={actionBusy === "start"}
                disabled={actionBusy !== null}
              >
                Iniciar producción
              </Button>
            )}
            {active && project.status !== "queued" ? (
              <Button
                variant="secondary"
                icon={<Pause className="h-4 w-4" />}
                onClick={() => void runAction("pause")}
                loading={actionBusy === "pause"}
                disabled={actionBusy !== null}
              >
                Pausar
              </Button>
            ) : null}
            {canResume(project.status) ? (
              <Button
                variant="gold"
                icon={<Play className="h-4 w-4" />}
                onClick={() => void runAction(project.status === "error" ? "retry" : "resume")}
                loading={actionBusy === "resume" || actionBusy === "retry"}
                disabled={actionBusy !== null}
              >
                {project.status === "error" ? "Reintentar" : "Reanudar"}
              </Button>
            ) : null}
            {project.status === "queued" ? (
              <Button
                variant="secondary"
                icon={<Square className="h-4 w-4" />}
                onClick={() => void runAction("cancel")}
                loading={actionBusy === "cancel"}
                disabled={actionBusy !== null}
              >
                Cancelar
              </Button>
            ) : null}
            <Button
              variant="secondary"
              icon={<Save className="h-4 w-4" />}
              onClick={() => void save()}
              loading={actionBusy === "save"}
              disabled={!dirty || actionBusy !== null}
            >
              {dirty ? "Guardar cambios" : "Guardado"}
            </Button>
            <Button
              variant="ghost"
              icon={<Trash2 className="h-4 w-4" />}
              onClick={() => void removeProject()}
              loading={actionBusy === "delete"}
              disabled={actionBusy !== null || active}
              aria-label="Eliminar proyecto"
            />
          </>
        }
      />

      {error ? (
        <Alert tone="error" onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}
      {message ? (
        <Alert tone="success" onClose={() => setMessage(null)}>
          {message}
        </Alert>
      ) : null}
      {project.error_message ? (
        <Alert tone="error" title="El pipeline se detuvo">
          {project.error_message}
        </Alert>
      ) : null}

      <Card className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-ink-500">
            <span>
              Etapa: <strong className="text-ink-800">{project.current_stage}</strong>
            </span>
            <span>
              Escenas: <strong className="text-ink-800">{project.scene_count}</strong>
            </span>
            <span>
              Duración:{" "}
              <strong className="text-ink-800">
                {project.duration_seconds
                  ? formatDuration(project.duration_seconds)
                  : formatMinutes(project.estimated_duration_seconds)}
              </strong>
            </span>
            <span>
              Shorts: <strong className="text-ink-800">{project.short_scene_count}</strong>
            </span>
            <span className="hidden sm:inline">Actualizado {formatDateTime(project.updated_at)}</span>
          </div>
          <div className="w-full max-w-md">
            <ProgressBar
              value={project.progress}
              tone={project.status === "error" ? "red" : "gold"}
              label="Progreso del pipeline"
            />
          </div>
        </div>
      </Card>

      <div className="flex gap-1 overflow-x-auto rounded-xl bg-parchment-100 p-1 ring-1 ring-parchment-200">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => setTab(item.id)}
            className={cx(
              "inline-flex flex-none items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition-colors",
              tab === item.id
                ? "bg-white text-ink-900 shadow-sm"
                : "text-ink-500 hover:text-ink-800",
            )}
            aria-current={tab === item.id ? "page" : undefined}
          >
            {item.icon}
            {item.label}
            {item.id === "review" && project.scenes.length > 0 ? (
              <span className="rounded-full bg-parchment-200 px-1.5 text-[10px] text-ink-600">
                {project.scenes.filter((scene) => scene.has_image).length}/{project.scenes.length}
              </span>
            ) : null}
          </button>
        ))}
      </div>

      {tab === "script" ? (
        <div className="space-y-4">
          <ScriptEditor
            value={script}
            onChange={setScript}
            validation={validation}
            onValidation={setValidation}
            disabled={project.status === "rendering"}
          />
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-white/80 px-4 py-3 ring-1 ring-parchment-200">
            <p className="text-xs text-ink-500">
              {validation
                ? `${validation.scenes} escenas · ${validation.normal_scenes} ilustradas · ${validation.quote_scenes} citas`
                : "Guarde el guion para validarlo en el servidor."}
            </p>
            <Button
              variant="primary"
              icon={<Save className="h-4 w-4" />}
              onClick={() => void save()}
              loading={actionBusy === "save"}
              disabled={!dirty || actionBusy !== null}
            >
              Guardar guion
            </Button>
          </div>
          {project.chapters.length > 0 ? (
            <Card className="p-5">
              <SectionTitle
                icon={<BookOpen className="h-5 w-5" />}
                title="Capítulos del proyecto"
                subtitle="Se recalculan con las duraciones reales al generar el audio."
              />
              <ol className="mt-3 grid gap-2 sm:grid-cols-2">
                {project.chapters.map((chapter, index) => (
                  <li
                    key={`${chapter.scene_index}-${chapter.title}`}
                    className="flex items-center justify-between gap-2 rounded-lg bg-parchment-50 px-3 py-2 text-sm ring-1 ring-parchment-200"
                  >
                    <span className="flex items-center gap-2">
                      <span className="grid h-5 w-5 place-items-center rounded-full bg-ink-800 font-mono text-[10px] text-parchment-50">
                        {index + 1}
                      </span>
                      {chapter.title}
                    </span>
                    <span className="font-mono text-xs text-ink-400">
                      Escena {chapter.scene_index}
                    </span>
                  </li>
                ))}
              </ol>
            </Card>
          ) : null}
        </div>
      ) : null}

      {tab === "production" ? (
        <div className="grid gap-4 xl:grid-cols-[1.2fr_0.8fr]">
          <div className="space-y-4">
            <Card className="p-5">
              <SectionTitle
                icon={<Clapperboard className="h-5 w-5" />}
                title="Voz y estilo"
                subtitle="Los cambios se aplican a las escenas que aún no tengan audio o imagen en caché."
              />
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <Field label="Título" htmlFor="project-title">
                  <TextInput
                    id="project-title"
                    value={title}
                    onChange={(event) => setTitle(event.target.value)}
                    maxLength={240}
                  />
                </Field>
                <Field label="Voz" htmlFor="project-voice">
                  <Select
                    id="project-voice"
                    value={voice}
                    onChange={(event) => setVoice(event.target.value)}
                  >
                    {voices.length === 0 ? (
                      <option value={voice}>{voice}</option>
                    ) : (
                      voices.map((option) => (
                        <option key={option.short_name} value={option.short_name}>
                          {option.display_name} · {option.locale}
                        </option>
                      ))
                    )}
                  </Select>
                </Field>
                <Field label="Velocidad" htmlFor="project-rate">
                  <Select
                    id="project-rate"
                    value={rate}
                    onChange={(event) => setRate(event.target.value)}
                  >
                    {RATES.map((option) => (
                      <option key={option} value={option}>
                        {option}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field
                  label="Persona / matices"
                  htmlFor="project-persona"
                  hint="Instrucciones opcionales para el narrador."
                >
                  <TextInput
                    id="project-persona"
                    value={persona}
                    onChange={(event) => setPersona(event.target.value)}
                    placeholder="Narrador cercano, pausado y esperanzador"
                  />
                </Field>
              </div>
              <div className="mt-4">
                <Field
                  label="Estilo visual"
                  htmlFor="project-style"
                  hint="Sufijo que se añade a cada prompt visual."
                >
                  <TextArea
                    id="project-style"
                    value={style}
                    onChange={(event) => setStyle(event.target.value)}
                    rows={4}
                    className="text-xs"
                  />
                </Field>
              </div>
            </Card>

            <Card className="p-5">
              <SectionTitle
                icon={<Sparkles className="h-5 w-5" />}
                title="Activos del proyecto"
                subtitle="Música, pergamino y sello propios. Si no selecciona ninguno, se usan los integrados."
                actions={
                  <Link
                    to="/assets"
                    className="text-xs font-medium text-sacred-700 hover:underline"
                  >
                    Gestionar activos
                  </Link>
                }
              />
              <div className="mt-4 grid gap-4 sm:grid-cols-3">
                <Field label="Música" htmlFor="project-music">
                  <Select
                    id="project-music"
                    value={musicId}
                    onChange={(event) => setMusicId(event.target.value)}
                  >
                    <option value="">Sin música</option>
                    {music.map((asset) => (
                      <option key={asset.id} value={asset.id}>
                        {asset.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Pergamino" htmlFor="project-parchment">
                  <Select
                    id="project-parchment"
                    value={parchmentId}
                    onChange={(event) => setParchmentId(event.target.value)}
                  >
                    <option value="">Pergamino integrado</option>
                    {parchments.map((asset) => (
                      <option key={asset.id} value={asset.id}>
                        {asset.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Sello" htmlFor="project-seal">
                  <Select
                    id="project-seal"
                    value={sealId}
                    onChange={(event) => setSealId(event.target.value)}
                  >
                    <option value="">Sin sello</option>
                    {seals.map((asset) => (
                      <option key={asset.id} value={asset.id}>
                        {asset.name}
                      </option>
                    ))}
                  </Select>
                </Field>
              </div>
            </Card>
          </div>

          <div className="space-y-4">
            <Card className="p-5">
              <SectionTitle
                icon={<Settings2 className="h-5 w-5" />}
                title="Opciones de render"
                subtitle="Defina el flujo antes de iniciar."
              />
              <div className="mt-4 space-y-4">
                <Toggle
                  checked={pauseForReview}
                  onChange={setPauseForReview}
                  label="Pausar para revisión visual"
                  description="Detiene el pipeline tras generar la hoja de contacto."
                  disabled={active}
                />
                <Toggle
                  checked={generateShort}
                  onChange={setGenerateShort}
                  label="Generar Short 9:16"
                  description="Compila las escenas [SHORT] con subtítulos quemados."
                  disabled={active}
                />
              </div>

              <dl className="mt-5 space-y-2 border-t border-parchment-200 pt-4 text-sm">
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Duración estimada</dt>
                  <dd className="font-mono text-ink-800">
                    {formatDuration(validation?.estimated_duration_seconds ?? project.estimated_duration_seconds)}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Imágenes previstas</dt>
                  <dd className="font-mono text-ink-800">
                    {validation?.normal_scenes ?? "—"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Neuronas estimadas</dt>
                  <dd className="font-mono text-ink-800">
                    {validation?.estimated_neurons ?? "—"}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-ink-500">Caché</dt>
                  <dd className="text-ink-800">Audio e imagen reutilizables</dd>
                </div>
              </dl>

              {validation && validation.estimated_duration_seconds < 570 ? (
                <div className="mt-4 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 ring-1 ring-amber-200">
                  <TriangleAlert className="mt-0.5 h-3.5 w-3.5 flex-none" aria-hidden />
                  El guion no llega a 9.5 minutos. Añada narración para un vídeo largo.
                </div>
              ) : null}

              <div className="mt-4 flex flex-col gap-2">
                <Button
                  variant="gold"
                  icon={<Play className="h-4 w-4" />}
                  onClick={() => void runAction("start")}
                  loading={actionBusy === "start"}
                  disabled={active || actionBusy !== null || (validation?.errors.length ?? 0) > 0}
                >
                  Iniciar producción
                </Button>
                <Button
                  variant="secondary"
                  icon={<Save className="h-4 w-4" />}
                  onClick={() => void save()}
                  loading={actionBusy === "save"}
                  disabled={!dirty || actionBusy !== null}
                >
                  Guardar configuración
                </Button>
              </div>
            </Card>
            <NeuronQuotaBadge usage={usage} />
          </div>
        </div>
      ) : null}

      {tab === "review" ? (
        project.scenes.length === 0 ? (
          <Card className="p-10 text-center">
            <Eye className="mx-auto h-10 w-10 text-parchment-500" aria-hidden />
            <h3 className="mt-3 font-display text-xl font-semibold text-ink-800">
              Aún no hay escenas generadas
            </h3>
            <p className="mx-auto mt-1 max-w-lg text-sm text-ink-500">
              Inicie la producción para sintetizar la voz y generar las ilustraciones.
              Al terminar, aquí aparecerá la hoja de contacto para su aprobación.
            </p>
            <div className="mt-4">
              <Button
                variant="gold"
                icon={<Play className="h-4 w-4" />}
                onClick={() => void runAction("start")}
                loading={actionBusy === "start"}
              >
                Iniciar producción
              </Button>
            </div>
          </Card>
        ) : (
          <ContactSheetReview
            project={project}
            busy={active || actionBusy !== null}
            onRegenerate={async (sceneId, prompt) => {
              await api.regenerateScene(sceneId, prompt);
              await load(false);
            }}
            onSaveScene={async (sceneId, changes) => {
              await api.updateScene(sceneId, changes);
              await load(false);
            }}
            onApprove={async () => {
              await api.approveProject(project.id);
              await load(false);
              await refreshProjects();
              await refreshQueue();
            }}
          />
        )
      ) : null}

      {tab === "deliverables" ? (
        <div className="space-y-4">
          <DeliverablesPanel project={project} onCleanup={() => load(false)} />
          <LogsPanel projectId={project.id} status={project.status} />
          <Card className="flex flex-wrap items-center justify-between gap-3 p-4">
            <p className="text-xs text-ink-500">
              Si un render se interrumpe, el proyecto puede reanudarse desde la caché sin
              volver a generar la voz ni las imágenes ya listas.
            </p>
            <Button
              variant="secondary"
              icon={<RotateCcw className="h-4 w-4" />}
              onClick={() => void runAction("retry")}
              loading={actionBusy === "retry"}
              disabled={active || actionBusy !== null}
            >
              Reprocesar desde caché
            </Button>
          </Card>
        </div>
      ) : null}

      {active && project.status !== "queued" ? (
        <div className="fixed bottom-4 left-1/2 z-10 flex -translate-x-1/2 items-center gap-2 rounded-full bg-ink-900 px-4 py-2 text-xs text-parchment-50 shadow-glow">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden />
          {project.current_stage} · {Math.round(project.progress)}%
        </div>
      ) : null}

      <div className="flex items-center justify-between gap-3 border-t border-parchment-200 pt-4 text-[11px] text-ink-400">
        <span>ID: {project.id}</span>
        <span>
          Creado {formatDateTime(project.created_at)} · Actualizado{" "}
          {formatDateTime(project.updated_at)}
        </span>
      </div>
      {loading ? <Spinner label="Actualizando proyecto…" /> : null}
    </div>
  );
}
