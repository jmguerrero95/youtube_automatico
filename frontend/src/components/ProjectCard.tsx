import { ArrowRight, Clock3, Film, Image, Play, Video } from "lucide-react";
import { Link } from "react-router-dom";

import type { ProjectSummary } from "@/api/types";
import { Button, Card, Pill, ProgressBar, cx } from "@/components/ui";
import { formatDuration, formatMinutes, formatRelative } from "@/lib/format";
import { canResume, isActive, projectStatus } from "@/lib/status";

export function ProjectCard({
  project,
  onResume,
  onStart,
  busy,
}: {
  project: ProjectSummary;
  onResume?: (id: string) => void;
  onStart?: (id: string) => void;
  busy?: boolean;
}): JSX.Element {
  const style = projectStatus(project.status);
  const active = isActive(project.status);
  return (
    <Card className="flex flex-col overflow-hidden transition-shadow hover:shadow-glow">
      <div className="h-1.5 w-full bg-gradient-to-r from-parchment-300 via-gold-400 to-sacred-500" />
      <div className="flex flex-1 flex-col p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h3 className="truncate font-display text-lg font-semibold text-ink-900">
              {project.title}
            </h3>
            <p className="mt-0.5 text-xs text-ink-400">
              Actualizado {formatRelative(project.updated_at)}
            </p>
          </div>
          <Pill className={style.className} dot={style.dot}>
            {style.label}
          </Pill>
        </div>

        <div className="mt-3">
          <p className="mb-1 flex items-center justify-between text-xs text-ink-500">
            <span>{project.current_stage}</span>
            <span className="font-mono tabular-nums">{Math.round(project.progress)}%</span>
          </p>
          <ProgressBar
            value={project.progress}
            tone={
              project.status === "error"
                ? "red"
                : project.status === "completed"
                  ? "green"
                  : "gold"
            }
          />
        </div>

        <dl className="mt-4 grid grid-cols-3 gap-2 text-xs">
          <div className="rounded-lg bg-parchment-50 p-2 ring-1 ring-parchment-200">
            <dt className="flex items-center gap-1 text-[10px] uppercase tracking-wide text-ink-400">
              <Clock3 className="h-3 w-3" aria-hidden /> Duración
            </dt>
            <dd className="mt-0.5 font-mono text-sm text-ink-700">
              {project.duration_seconds
                ? formatDuration(project.duration_seconds)
                : formatMinutes(project.estimated_duration_seconds)}
            </dd>
          </div>
          <div className="rounded-lg bg-parchment-50 p-2 ring-1 ring-parchment-200">
            <dt className="flex items-center gap-1 text-[10px] uppercase tracking-wide text-ink-400">
              <Image className="h-3 w-3" aria-hidden /> Escenas
            </dt>
            <dd className="mt-0.5 font-mono text-sm text-ink-700">
              {project.scene_count}
            </dd>
          </div>
          <div className="rounded-lg bg-parchment-50 p-2 ring-1 ring-parchment-200">
            <dt className="flex items-center gap-1 text-[10px] uppercase tracking-wide text-ink-400">
              <Film className="h-3 w-3" aria-hidden /> Short
            </dt>
            <dd className="mt-0.5 font-mono text-sm text-ink-700">
              {project.short_scene_count > 0 ? project.short_scene_count : "—"}
            </dd>
          </div>
        </dl>

        {project.error_message ? (
          <p className="mt-3 line-clamp-2 rounded-lg bg-red-50 px-2.5 py-2 text-xs text-red-700 ring-1 ring-red-100">
            {project.error_message}
          </p>
        ) : null}

        <div className="mt-4 flex flex-wrap items-center gap-2 pt-1">
          <Link
            to={`/projects/${project.id}`}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-ink-800 px-3 text-xs font-medium text-parchment-50 transition-colors hover:bg-ink-700"
          >
            Abrir proyecto <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
          {project.status === "draft" && onStart ? (
            <Button
              size="sm"
              variant="secondary"
              icon={<Play className="h-3.5 w-3.5" />}
              onClick={() => onStart(project.id)}
              disabled={busy}
            >
              Iniciar
            </Button>
          ) : null}
          {canResume(project.status) && onResume ? (
            <Button
              size="sm"
              variant="secondary"
              icon={<Play className="h-3.5 w-3.5" />}
              onClick={() => onResume(project.id)}
              disabled={busy}
            >
              Reanudar
            </Button>
          ) : null}
          {project.has_video ? (
            <span className="ml-auto inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700">
              <Video className="h-3.5 w-3.5" aria-hidden /> MP4 listo
            </span>
          ) : null}
        </div>
      </div>
      <div
        className={cx(
          "border-t px-5 py-2 text-[11px]",
          active ? "border-gold-200 bg-gold-300/10 text-parchment-800" : "border-ink-100 text-ink-400",
        )}
      >
        {style.description}
      </div>
    </Card>
  );
}
