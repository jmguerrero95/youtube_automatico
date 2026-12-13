import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Activity,
  BookOpen,
  CheckCircle2,
  Clock3,
  Film,
  FolderPlus,
  RefreshCw,
  Search,
  Sparkles,
  Video,
} from "lucide-react";

import { api } from "@/api/client";
import { BatchQueue } from "@/components/BatchQueue";
import { NeuronQuotaBadge } from "@/components/NeuronQuotaBadge";
import { PageHeader } from "@/components/Layout";
import { ProjectCard } from "@/components/ProjectCard";
import { WorkerStatus } from "@/components/WorkerStatus";
import {
  Alert,
  Button,
  Card,
  EmptyState,
  Field,
  Modal,
  SectionTitle,
  Select,
  TextArea,
  TextInput,
  cx,
} from "@/components/ui";
import { PILOT_SCRIPT } from "@/data/pilot";
import { formatDuration, formatRelative } from "@/lib/format";
import { isActive } from "@/lib/status";
import { useStudio } from "@/state/StudioContext";

type Filter = "all" | "active" | "completed" | "draft";

export function DashboardPage(): JSX.Element {
  const navigate = useNavigate();
  const {
    projects,
    usage,
    queue,
    activity,
    loading,
    error,
    refreshAll,
    refreshProjects,
  } = useStudio();
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newVoice, setNewVoice] = useState("");
  const [newScript, setNewScript] = useState("");
  const [creating, setCreating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyProject, setBusyProject] = useState<string | null>(null);

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    return projects.filter((project) => {
      if (term && !project.title.toLowerCase().includes(term)) return false;
      if (filter === "active") return isActive(project.status);
      if (filter === "completed") return project.status === "completed";
      if (filter === "draft") return project.status === "draft";
      return true;
    });
  }, [projects, filter, search]);

  const stats = useMemo(() => {
    const active = projects.filter((project) => isActive(project.status)).length;
    const completed = projects.filter((project) => project.status === "completed");
    const minutes = completed.reduce(
      (total, project) => total + (project.duration_seconds ?? 0) / 60,
      0,
    );
    const scenes = projects.reduce((total, project) => total + project.scene_count, 0);
    return { active, completed: completed.length, minutes, scenes };
  }, [projects]);

  const create = async (): Promise<void> => {
    if (!newTitle.trim()) return;
    setCreating(true);
    setActionError(null);
    try {
      const project = await api.createProject({
        title: newTitle.trim(),
        script_text: newScript,
        voice: newVoice || undefined,
      });
      setCreateOpen(false);
      setNewTitle("");
      setNewScript("");
      await refreshProjects();
      navigate(`/projects/${project.id}`);
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "No se pudo crear el proyecto");
    } finally {
      setCreating(false);
    }
  };

  const runAction = async (
    id: string,
    action: "start" | "resume",
  ): Promise<void> => {
    setBusyProject(id);
    setActionError(null);
    try {
      if (action === "start") await api.startProject(id);
      else await api.resumeProject(id);
      await refreshAll();
    } catch (caught) {
      setActionError(caught instanceof Error ? caught.message : "No se pudo ejecutar la acción");
    } finally {
      setBusyProject(null);
    }
  };

  const projectTitles = useMemo(
    () => new Map(projects.map((project) => [project.id, project.title])),
    [projects],
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Estudio de producción"
        title="Panel de control"
        description="Convierta guiones devocionales en vídeos whiteboard de 10+ minutos, capítulos y Shorts verticales, con voz neuronal y pergamino cálido."
        actions={
          <>
            <Button
              variant="secondary"
              icon={<RefreshCw className="h-4 w-4" />}
              onClick={() => void refreshAll()}
              loading={loading}
            >
              Actualizar
            </Button>
            <Button
              variant="gold"
              icon={<FolderPlus className="h-4 w-4" />}
              onClick={() => setCreateOpen(true)}
            >
              Nuevo proyecto
            </Button>
          </>
        }
      />

      {error ? <Alert tone="error">{error}</Alert> : null}
      {actionError ? (
        <Alert tone="error" onClose={() => setActionError(null)}>
          {actionError}
        </Alert>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          icon={<BookOpen className="h-5 w-5" />}
          label="Proyectos"
          value={String(projects.length)}
          hint={`${stats.scenes} escenas en total`}
        />
        <Metric
          icon={<Activity className="h-5 w-5" />}
          label="En producción"
          value={String(stats.active)}
          hint={queue?.active ? "Worker ocupado" : "Worker disponible"}
          tone="gold"
        />
        <Metric
          icon={<CheckCircle2 className="h-5 w-5" />}
          label="Completados"
          value={String(stats.completed)}
          hint={`${Math.round(stats.minutes)} min publicados`}
          tone="green"
        />
        <Metric
          icon={<Clock3 className="h-5 w-5" />}
          label="Duración media"
          value={
            stats.completed
              ? formatDuration((stats.minutes * 60) / stats.completed)
              : "—"
          }
          hint="Por vídeo completado"
        />
      </div>

      <div className="grid gap-5 xl:grid-cols-[1.2fr_0.8fr]">
        <WorkerStatus queue={queue} />
        <div className="space-y-4">
          <NeuronQuotaBadge usage={usage} />
          <Card className="p-4">
            <SectionTitle
              icon={<Sparkles className="h-5 w-5" />}
              title="Actividad reciente"
              subtitle="Eventos en tiempo real del pipeline."
            />
            <div className="mt-3 max-h-56 space-y-1.5 overflow-y-auto pr-1">
              {activity.length === 0 ? (
                <p className="rounded-lg border border-dashed border-ink-200 px-3 py-6 text-center text-xs text-ink-400">
                  Sin actividad todavía.
                </p>
              ) : (
                activity.slice(0, 10).map((entry) => (
                  <div
                    key={entry.id}
                    className={cx(
                      "rounded-lg px-2.5 py-1.5 text-[11px] ring-1 ring-inset",
                      entry.level === "error"
                        ? "bg-red-50 text-red-800 ring-red-100"
                        : entry.level === "warning"
                          ? "bg-amber-50 text-amber-800 ring-amber-100"
                          : "bg-parchment-50 text-ink-600 ring-parchment-200",
                    )}
                  >
                    <p className="line-clamp-2">{entry.message}</p>
                    <p className="mt-0.5 text-[10px] opacity-70">
                      {projectTitles.get(entry.projectId) ?? "Proyecto"} ·{" "}
                      {formatRelative(entry.timestamp)}
                    </p>
                  </div>
                ))
              )}
            </div>
          </Card>
        </div>
      </div>

      <BatchQueue />

      <section>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-display text-2xl font-semibold text-ink-900">
              Proyectos
            </h2>
            <p className="text-sm text-ink-500">
              {filtered.length} de {projects.length} proyectos visibles.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-400" />
              <TextInput
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Buscar proyecto…"
                className="h-9 w-52 pl-8 text-xs"
                aria-label="Buscar proyectos"
              />
            </div>
            <Select
              value={filter}
              onChange={(event) => setFilter(event.target.value as Filter)}
              className="h-9 w-40 text-xs"
              aria-label="Filtrar proyectos"
            >
              <option value="all">Todos</option>
              <option value="active">En producción</option>
              <option value="completed">Completados</option>
              <option value="draft">Borradores</option>
            </Select>
          </div>
        </div>

        {filtered.length === 0 ? (
          <EmptyState
            icon={<Film className="h-6 w-6" />}
            title={projects.length === 0 ? "Cree su primer vídeo" : "Sin resultados"}
            description={
              projects.length === 0
                ? "Empiece con un guion de 4 escenas y 1.600 palabras. El estudio estima la duración, valida el formato y prepara la cola."
                : "Ajuste la búsqueda o el filtro para encontrar el proyecto."
            }
            action={
              projects.length === 0 ? (
                <Button
                  variant="gold"
                  icon={<FolderPlus className="h-4 w-4" />}
                  onClick={() => setCreateOpen(true)}
                >
                  Crear proyecto piloto
                </Button>
              ) : null
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {filtered.map((project) => (
              <ProjectCard
                key={project.id}
                project={project}
                onStart={(id) => void runAction(id, "start")}
                onResume={(id) => void runAction(id, "resume")}
                busy={busyProject === project.id}
              />
            ))}
          </div>
        )}
      </section>

      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Nuevo proyecto"
        subtitle="Puede empezar vacío o cargar el piloto de 4 escenas y 1.600 palabras."
        wide
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)}>
              Cancelar
            </Button>
            <Button
              variant="gold"
              onClick={() => void create()}
              loading={creating}
              disabled={!newTitle.trim()}
              icon={<FolderPlus className="h-4 w-4" />}
            >
              Crear proyecto
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          {actionError ? <Alert tone="error">{actionError}</Alert> : null}
          <Field label="Título del vídeo" htmlFor="new-title" required>
            <TextInput
              id="new-title"
              value={newTitle}
              onChange={(event) => setNewTitle(event.target.value)}
              placeholder="La promesa que atraviesa los siglos"
              maxLength={240}
              autoFocus
            />
          </Field>
          <Field
            label="Voz inicial"
            htmlFor="new-voice"
            hint="Podrá cambiarla antes de generar el audio."
          >
            <Select
              id="new-voice"
              value={newVoice}
              onChange={(event) => setNewVoice(event.target.value)}
            >
              <option value="">Voz predeterminada del estudio</option>
              <option value="es-CO-GonzaloNeural">Gonzalo (Colombia)</option>
              <option value="es-MX-JorgeNeural">Jorge (México)</option>
              <option value="es-ES-AlvaroNeural">Álvaro (España)</option>
              <option value="es-CO-SalomeNeural">Salomé (Colombia)</option>
              <option value="es-ES-ElviraNeural">Elvira (España)</option>
            </Select>
          </Field>
          <Field
            label="Guion inicial"
            htmlFor="new-script"
            hint="Opcional. El editor valida etiquetas y duración en vivo."
          >
            <TextArea
              id="new-script"
              value={newScript}
              onChange={(event) => setNewScript(event.target.value)}
              rows={8}
              className="font-mono text-xs"
              placeholder="[CAPITULO: Introducción]&#10;&#10;PROMPT: …&#10;TEXTO: …"
            />
          </Field>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-ink-400">
              El piloto incluye capítulos, una cita y un bloque Short.
            </p>
            <Button
              size="sm"
              variant="secondary"
              icon={<Video className="h-3.5 w-3.5" />}
              onClick={() => {
                setNewScript(PILOT_SCRIPT);
                if (!newTitle.trim()) setNewTitle("La promesa que atraviesa los siglos");
              }}
            >
              Cargar guion piloto
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function Metric({
  icon,
  label,
  value,
  hint,
  tone = "default",
}: {
  icon: JSX.Element;
  label: string;
  value: string;
  hint: string;
  tone?: "default" | "gold" | "green";
}): JSX.Element {
  return (
    <Card
      className={cx(
        "flex items-center gap-3 p-4",
        tone === "gold"
          ? "bg-gradient-to-br from-parchment-50 to-gold-300/20"
          : tone === "green"
            ? "bg-gradient-to-br from-white to-emerald-50"
            : "",
      )}
    >
      <span
        className={cx(
          "grid h-11 w-11 flex-none place-items-center rounded-xl ring-1",
          tone === "gold"
            ? "bg-gold-300/30 text-parchment-800 ring-gold-300"
            : tone === "green"
              ? "bg-emerald-100 text-emerald-700 ring-emerald-200"
              : "bg-ink-50 text-ink-600 ring-ink-100",
        )}
      >
        {icon}
      </span>
      <div className="min-w-0">
        <p className="text-[11px] uppercase tracking-wide text-ink-400">{label}</p>
        <p className="font-display text-xl font-semibold text-ink-900">{value}</p>
        <p className="truncate text-[11px] text-ink-400">{hint}</p>
      </div>
    </Card>
  );
}

