import { useEffect, useRef, useState } from "react";
import { Clipboard, Download, RefreshCw, ScrollText, TerminalSquare } from "lucide-react";

import { api } from "@/api/client";
import type { ProjectStatus } from "@/api/types";
import { Alert, Button, Card, SectionTitle, cx } from "@/components/ui";
import { isActive } from "@/lib/status";

const ACTIVE_STATUSES: ProjectStatus[] = [
  "queued",
  "generating_audio",
  "generating_images",
  "rendering",
];

export function LogsPanel({
  projectId,
  status,
}: {
  projectId: string;
  status: ProjectStatus;
}): JSX.Element {
  const [lines, setLines] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const activeRef = useRef(isActive(status));
  activeRef.current = isActive(status);

  const load = async (showSpinner = false): Promise<void> => {
    if (showSpinner) setLoading(true);
    try {
      const response = await api.getLogs(projectId, 500);
      setLines(response.lines);
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo leer el log");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(true);
    const timer = window.setInterval(() => {
      if (activeRef.current) void load(false);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [projectId]);

  const copy = async (): Promise<void> => {
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("El navegador no permitió copiar al portapapeles.");
    }
  };

  return (
    <Card className="overflow-hidden">
      <div className="border-b border-parchment-200 p-5 pb-4">
        <SectionTitle
          icon={<TerminalSquare className="h-5 w-5" />}
          title="Registro del proyecto"
          subtitle="Persistido en ./data/projects, con marcas de tiempo UTC."
          actions={
            <>
              <Button
                size="sm"
                variant="ghost"
                icon={<Clipboard className="h-3.5 w-3.5" />}
                onClick={() => void copy()}
                disabled={lines.length === 0}
              >
                {copied ? "Copiado" : "Copiar"}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={<RefreshCw className="h-3.5 w-3.5" />}
                onClick={() => void load(true)}
                loading={loading}
              >
                Actualizar
              </Button>
            </>
          }
        />
      </div>

      {error ? (
        <div className="p-4">
          <Alert tone="error">{error}</Alert>
        </div>
      ) : null}

      <div className="max-h-[460px] overflow-auto bg-ink-900 p-4 font-mono text-[11.5px] leading-5 text-parchment-100/90">
        {lines.length === 0 && !loading ? (
          <p className="flex items-center gap-2 py-6 text-center text-parchment-300/60">
            <ScrollText className="h-4 w-4" aria-hidden /> Sin registros todavía.
          </p>
        ) : (
          lines.map((line, index) => (
            <div
              key={`${index}-${line.slice(0, 20)}`}
              className={cx(
                "whitespace-pre-wrap break-words border-l-2 pl-2",
                line.includes("[ERROR]")
                  ? "border-red-400 text-red-200"
                  : line.includes("[WARNING]")
                    ? "border-amber-400 text-amber-200"
                    : "border-transparent",
              )}
            >
              {line}
            </div>
          ))
        )}
        {ACTIVE_STATUSES.includes(status) && loading ? (
          <p className="mt-2 text-parchment-300/60">Actualizando…</p>
        ) : null}
      </div>
    </Card>
  );
}

export function DownloadLink({
  url,
  filename,
}: {
  url: string;
  filename: string;
}): JSX.Element {
  return (
    <a
      href={url}
      download={filename}
      className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-ink-800 px-3 text-xs font-medium text-parchment-50 transition-colors hover:bg-ink-700"
    >
      <Download className="h-3.5 w-3.5" aria-hidden /> Descargar
    </a>
  );
}
