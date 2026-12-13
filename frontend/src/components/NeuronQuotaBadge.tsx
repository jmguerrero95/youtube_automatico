import { AlertTriangle, CalendarClock, Images, Zap } from "lucide-react";

import type { Usage } from "@/api/types";
import { cx, ProgressBar } from "@/components/ui";
import { formatReset } from "@/lib/format";

export function NeuronQuotaBadge({
  usage,
  compact = false,
}: {
  usage: Usage | null;
  compact?: boolean;
}): JSX.Element {
  if (!usage) {
    return (
      <div className="rounded-xl border border-ink-200 bg-white/80 px-3 py-2 text-xs text-ink-500">
        Cuota FLUX sin datos
      </div>
    );
  }

  const low = usage.percent_used >= 80 || usage.images_remaining <= 10;
  const medium = usage.percent_used >= 60;
  const tone = low ? "red" : medium ? "gold" : "green";

  if (compact) {
    return (
      <div
        className={cx(
          "flex items-center gap-2 rounded-xl border px-3 py-2",
          low
            ? "border-red-200 bg-red-50 text-red-800"
            : "border-parchment-200 bg-white/80 text-ink-700",
        )}
        title={`Se reinicia el ${formatReset(usage.resets_at_utc)}`}
      >
        {low ? (
          <AlertTriangle className="h-4 w-4" aria-hidden />
        ) : (
          <Images className="h-4 w-4 text-parchment-600" aria-hidden />
        )}
        <div className="leading-tight">
          <p className="text-[10px] uppercase tracking-wide text-ink-400">
            Cuota FLUX
          </p>
          <p className="font-mono text-sm font-semibold tabular-nums">
            {usage.images_remaining.toLocaleString("es-ES")} imágenes
          </p>
        </div>
      </div>
    );
  }

  return (
    <section
      className={cx(
        "rounded-2xl border p-4 shadow-card",
        low
          ? "border-red-200 bg-gradient-to-br from-red-50 to-white"
          : "border-parchment-200 bg-gradient-to-br from-parchment-50 to-white",
      )}
      aria-label="Cuota diaria de Cloudflare"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span
            className={cx(
              "grid h-10 w-10 place-items-center rounded-xl ring-1",
              low
                ? "bg-red-100 text-red-700 ring-red-200"
                : "bg-parchment-100 text-parchment-700 ring-parchment-200",
            )}
          >
            {low ? (
              <AlertTriangle className="h-5 w-5" aria-hidden />
            ) : (
              <Zap className="h-5 w-5" aria-hidden />
            )}
          </span>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-ink-400">
              Cuota FLUX
            </p>
            <p className="font-display text-2xl font-semibold text-ink-800">
              {usage.images_remaining.toLocaleString("es-ES")}{" "}
              <span className="text-sm font-normal text-ink-500">imágenes restantes</span>
            </p>
          </div>
        </div>
        <span
          className={cx(
            "rounded-full px-2 py-1 text-[11px] font-medium ring-1 ring-inset",
            low
              ? "bg-red-100 text-red-700 ring-red-200"
              : "bg-emerald-50 text-emerald-700 ring-emerald-200",
          )}
        >
          {low ? "Cuota baja" : "Operativa"}
        </span>
      </div>

      <ProgressBar
        value={usage.percent_used}
        tone={tone}
        label={`${usage.neurons_used.toLocaleString("es-ES")} / ${usage.neuron_limit.toLocaleString("es-ES")} neuronas`}
        className="mt-4"
      />

      <div className="mt-3 grid grid-cols-2 gap-2 text-xs text-ink-500">
        <div className="rounded-lg bg-white/70 px-2.5 py-2 ring-1 ring-ink-100">
          <p className="text-[10px] uppercase tracking-wide text-ink-400">
            Imágenes hoy
          </p>
          <p className="font-mono text-sm text-ink-700">{usage.images_generated}</p>
        </div>
        <div className="rounded-lg bg-white/70 px-2.5 py-2 ring-1 ring-ink-100">
          <p className="text-[10px] uppercase tracking-wide text-ink-400">
            Coste por imagen
          </p>
          <p className="font-mono text-sm text-ink-700">{usage.neurons_per_image}</p>
        </div>
      </div>

      <p className="mt-3 flex items-center gap-1.5 text-[11px] text-ink-400">
        <CalendarClock className="h-3.5 w-3.5" aria-hidden />
        Se reinicia el {formatReset(usage.resets_at_utc)} (UTC)
      </p>
    </section>
  );
}
