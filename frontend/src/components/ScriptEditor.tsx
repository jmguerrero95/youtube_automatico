import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  Clock3,
  Hash,
  Image as ImageIcon,
  ListTree,
  Quote,
  Scissors,
  Sparkles,
  Type,
} from "lucide-react";

import { api } from "@/api/client";
import type { Validation } from "@/api/types";
import {
  Alert,
  Button,
  Card,
  SectionTitle,
  TextArea,
  cx,
} from "@/components/ui";
import { formatDuration, formatMinutes } from "@/lib/format";

export interface ScriptEditorProps {
  value: string;
  onChange: (value: string) => void;
  validation?: Validation | null;
  onValidation?: (validation: Validation | null) => void;
  disabled?: boolean;
  minHeight?: string;
}

const SNIPPETS = {
  chapter: "\n[CAPITULO: Nuevo capítulo]\n",
  quote: '\n[CITA: "Texto de la cita" — Libro 1:1]\n',
  shortStart: "\n[SHORT]\nTEXTO: Gancho inicial para el Short.\n[/SHORT]\n",
  prompt: "\nPROMPT: Wide-angle medium shot inside a bright Catholic church, a priest at the altar facing the congregation, simple uncluttered composition\nTEXTO: Narración de la escena.\n",
};

const TEMPLATE = `[CAPITULO: Introducción]

PROMPT: Un pergamino abierto con una cruz dibujada a tinta, fondo blanco
TEXTO: En el silencio de la mañana, una historia antigua vuelve a nosotros.

TEXTO: No se trata de un relato cualquiera, sino de una promesa que atraviesa los siglos.

[CAPITULO: La promesa]

PROMPT: Un pastor anciano contemplando un cielo estrellado, dibujo a tinta
TEXTO: Abrahán miró las estrellas y creyó. Su fe se convirtió en el comienzo de un pueblo.

[CITA: "Yo estoy con vosotros todos los días" — Mateo 28:20]

[SHORT]
PROMPT: Una lámpara encendida en la oscuridad, ilustración a tinta
TEXTO: Hay una luz que ninguna noche puede apagar.
[/SHORT]
`;

export function ScriptEditor({
  value,
  onChange,
  validation,
  onValidation,
  disabled = false,
  minHeight = "460px",
}: ScriptEditorProps): JSX.Element {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [localValidation, setLocalValidation] = useState<Validation | null>(
    validation ?? null,
  );
  const [validating, setValidating] = useState(false);
  const [validateError, setValidateError] = useState<string | null>(null);
  const debounceRef = useRef<number | null>(null);
  const latestRef = useRef(value);

  useEffect(() => {
    if (validation !== undefined) {
      setLocalValidation(validation);
    }
  }, [validation]);

  useEffect(() => {
    latestRef.current = value;
    if (!onValidation) return;
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
    }
    if (!value.trim()) {
      setLocalValidation(null);
      onValidation(null);
      return;
    }
    debounceRef.current = window.setTimeout(() => {
      const snapshot = latestRef.current;
      setValidating(true);
      api
        .validateScript(snapshot)
        .then((result) => {
          if (latestRef.current !== snapshot) return;
          setLocalValidation(result);
          setValidateError(null);
          onValidation(result);
        })
        .catch((caught: unknown) => {
          if (latestRef.current !== snapshot) return;
          setValidateError(
            caught instanceof Error ? caught.message : "No se pudo validar el guion",
          );
        })
        .finally(() => {
          if (latestRef.current === snapshot) setValidating(false);
        });
    }, 550);
    return () => {
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
        debounceRef.current = null;
      }
    };
  }, [value, onValidation]);

  const insert = (snippet: string): void => {
    const textarea = textareaRef.current;
    if (!textarea) {
      onChange(`${value}${snippet}`);
      return;
    }
    const start = textarea.selectionStart;
    const end = textarea.selectionEnd;
    const next = `${value.slice(0, start)}${snippet}${value.slice(end)}`;
    onChange(next);
    requestAnimationFrame(() => {
      const caret = start + snippet.length;
      textarea.focus();
      textarea.setSelectionRange(caret, caret);
    });
  };

  const effective = validation ?? localValidation;
  const words = effective?.words ?? value.trim().split(/\s+/).filter(Boolean).length;
  const scenes = effective?.scenes ?? 0;
  const durationSeconds = effective?.estimated_duration_seconds ?? 0;
  const durationOk = durationSeconds >= 570;
  const warnings = effective?.warnings ?? [];
  const errors = effective?.errors ?? [];

  return (
    <Card className="p-5">
      <SectionTitle
        icon={<BookOpen className="h-5 w-5" />}
        title="Guion de producción"
        subtitle={'Etiquetas: [CAPITULO: …], [CITA: "…" — Ref], [SHORT]…[/SHORT], PROMPT: y TEXTO:.'}
        actions={
          <span
            className={cx(
              "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset",
              validating
                ? "bg-sky-50 text-sky-700 ring-sky-200"
                : "bg-emerald-50 text-emerald-700 ring-emerald-200",
            )}
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden />
            {validating ? "Validando…" : "Análisis en vivo"}
          </span>
        }
      />

      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat
          icon={<Type className="h-4 w-4" />}
          label="Palabras"
          value={words.toLocaleString("es-ES")}
        />
        <Stat
          icon={<ImageIcon className="h-4 w-4" />}
          label="Escenas"
          value={String(scenes)}
        />
        <Stat
          icon={<Clock3 className="h-4 w-4" />}
          label="Duración"
          value={durationSeconds ? formatDuration(durationSeconds) : "00:00"}
          tone={durationOk ? "ok" : "warn"}
        />
        <Stat
          icon={<Hash className="h-4 w-4" />}
          label="Neuronas"
          value={String(effective?.estimated_neurons ?? 0)}
        />
      </div>

      <div className="mt-4 flex flex-wrap gap-1.5">
        <Button
          size="sm"
          variant="secondary"
          icon={<ListTree className="h-3.5 w-3.5" />}
          onClick={() => insert(SNIPPETS.chapter)}
          disabled={disabled}
        >
          Capítulo
        </Button>
        <Button
          size="sm"
          variant="secondary"
          icon={<Quote className="h-3.5 w-3.5" />}
          onClick={() => insert(SNIPPETS.quote)}
          disabled={disabled}
        >
          Cita
        </Button>
        <Button
          size="sm"
          variant="secondary"
          icon={<Scissors className="h-3.5 w-3.5" />}
          onClick={() => insert(SNIPPETS.shortStart)}
          disabled={disabled}
        >
          Bloque Short
        </Button>
        <Button
          size="sm"
          variant="secondary"
          icon={<ImageIcon className="h-3.5 w-3.5" />}
          onClick={() => insert(SNIPPETS.prompt)}
          disabled={disabled}
        >
          Escena con prompt
        </Button>
        <Button
          size="sm"
          variant="ghost"
          onClick={() => onChange(TEMPLATE)}
          disabled={disabled}
        >
          Usar plantilla
        </Button>
      </div>

      <label className="mt-4 block">
        <span className="sr-only">Texto del guion</span>
        <TextArea
          ref={textareaRef}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          disabled={disabled}
          spellCheck
          style={{ minHeight }}
          className="font-mono text-[13px] leading-6"
          placeholder={`[CAPITULO: Introducción]\n\nPROMPT: descripción visual en inglés\nTEXTO: Narración en español.\n\n[CITA: "Texto" — Referencia 1:1]`}
          aria-label="Texto del guion"
        />
      </label>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-ink-400">
        <span>
          {value.length.toLocaleString("es-ES")} caracteres · ritmo estimado 148 ppm
        </span>
        <span className={durationOk ? "text-emerald-700" : "text-amber-700"}>
          {durationOk
            ? `Objetivo largo cumplido (${formatMinutes(durationSeconds)})`
            : `Faltan ${formatMinutes(Math.max(0, 570 - durationSeconds))} para 9.5 min`}
        </span>
      </div>

      {validateError ? (
        <div className="mt-4">
          <Alert tone="warning" title="Validación no disponible">
            {validateError}
          </Alert>
        </div>
      ) : null}

      {errors.length > 0 ? (
        <div className="mt-4 space-y-2">
          {errors.map((message) => (
            <Alert key={message} tone="error" title="Error de formato">
              {message}
            </Alert>
          ))}
        </div>
      ) : null}

      {warnings.length > 0 ? (
        <ul className="mt-4 space-y-1.5" aria-label="Advertencias del guion">
          {warnings.map((message) => (
            <li
              key={message}
              className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-900 ring-1 ring-amber-200"
            >
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 flex-none" aria-hidden />
              <span>{message}</span>
            </li>
          ))}
        </ul>
      ) : null}

      {effective && effective.chapters.length > 0 ? (
        <div className="mt-4">
          <p className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-ink-500">
            <ListTree className="h-3.5 w-3.5" aria-hidden /> Capítulos detectados
          </p>
          <div className="flex flex-wrap gap-1.5">
            {effective.chapters.map((chapter) => (
              <span
                key={`${chapter.scene_index}-${chapter.title}`}
                className="rounded-full bg-parchment-100 px-2.5 py-1 text-[11px] text-parchment-800 ring-1 ring-parchment-200"
              >
                {chapter.scene_index}. {chapter.title}
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </Card>
  );
}

function Stat({
  icon,
  label,
  value,
  tone = "default",
}: {
  icon: JSX.Element;
  label: string;
  value: string;
  tone?: "default" | "ok" | "warn";
}): JSX.Element {
  return (
    <div
      className={cx(
        "rounded-xl px-3 py-2 ring-1 ring-inset",
        tone === "ok"
          ? "bg-emerald-50/60 ring-emerald-200"
          : tone === "warn"
            ? "bg-amber-50/60 ring-amber-200"
            : "bg-parchment-50 ring-parchment-200",
      )}
    >
      <p className="flex items-center gap-1 text-[10px] uppercase tracking-wide text-ink-400">
        {icon} {label}
      </p>
      <p className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-ink-800">
        {value}
      </p>
    </div>
  );
}
