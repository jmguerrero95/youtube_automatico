import { useEffect, useRef, useState } from "react";
import {
  AudioLines,
  FileImage,
  Library,
  Loader2,
  Plus,
  ScrollText,
  Stamp,
  Trash2,
  Upload,
} from "lucide-react";

import { api } from "@/api/client";
import type { Asset, AssetKind } from "@/api/types";
import {
  Alert,
  Button,
  Card,
  Field,
  SectionTitle,
  Select,
  TextInput,
  cx,
} from "@/components/ui";
import { formatBytes, formatDateTime } from "@/lib/format";

const KIND_META: Record<
  AssetKind,
  { label: string; icon: JSX.Element; accept: string; hint: string }
> = {
  music: {
    label: "Música",
    icon: <AudioLines className="h-4 w-4" />,
    accept: ".mp3,.wav,.m4a,.aac,.ogg",
    hint: "MP3, WAV, M4A, AAC u OGG. Se mezcla al 9 %.",
  },
  parchment: {
    label: "Pergamino",
    icon: <ScrollText className="h-4 w-4" />,
    accept: ".png,.jpg,.jpeg",
    hint: "Textura 16:9 en PNG o JPG.",
  },
  seal: {
    label: "Sello",
    icon: <Stamp className="h-4 w-4" />,
    accept: ".png",
    hint: "PNG con transparencia para la esquina inferior derecha.",
  },
};

export function AssetsPanel(): JSX.Element {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [loading, setLoading] = useState(true);
  const [kind, setKind] = useState<AssetKind>("music");
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const load = async (): Promise<void> => {
    setLoading(true);
    try {
      setAssets(await api.listAssets());
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudieron cargar los activos");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const upload = async (): Promise<void> => {
    if (!file) {
      setError("Seleccione un archivo.");
      return;
    }
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const asset = await api.uploadAsset(file, kind, name);
      setName("");
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      setMessage(`Activo “${asset.name}” subido correctamente.`);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo subir el activo");
    } finally {
      setBusy(false);
    }
  };

  const createParchment = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const asset = await api.createDefaultParchment();
      setMessage(`Pergamino integrado listo: ${asset.name}.`);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo crear el pergamino");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (asset: Asset): Promise<void> => {
    if (!window.confirm(`¿Eliminar el activo “${asset.name}”?`)) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await api.deleteAsset(asset.id);
      setMessage(`Activo “${asset.name}” eliminado.`);
      await load();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo eliminar el activo");
    } finally {
      setBusy(false);
    }
  };

  const meta = KIND_META[kind];

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <SectionTitle
          icon={<Upload className="h-5 w-5" />}
          title="Subir un activo"
          subtitle="Los archivos se guardan en ./data/assets y nunca salen de su equipo."
          actions={
            <Button
              variant="secondary"
              size="sm"
              icon={<Plus className="h-3.5 w-3.5" />}
              onClick={() => void createParchment()}
              loading={busy}
            >
              Crear pergamino integrado
            </Button>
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

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <Field label="Tipo de activo" htmlFor="asset-kind">
            <Select
              id="asset-kind"
              value={kind}
              onChange={(event) => setKind(event.target.value as AssetKind)}
            >
              {(Object.keys(KIND_META) as AssetKind[]).map((value) => (
                <option key={value} value={value}>
                  {KIND_META[value].label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Nombre visible" htmlFor="asset-name" hint="Opcional; se usa el nombre del archivo.">
            <TextInput
              id="asset-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder={meta.label}
              maxLength={240}
            />
          </Field>
        </div>

        <div className="mt-4">
          <Field label="Archivo" hint={meta.hint} htmlFor="asset-file">
            <input
              ref={fileRef}
              id="asset-file"
              type="file"
              accept={meta.accept}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              className="block w-full cursor-pointer rounded-lg border border-dashed border-parchment-300 bg-parchment-50 px-3 py-6 text-sm text-ink-500 file:mr-3 file:rounded-md file:border-0 file:bg-ink-800 file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-white"
            />
          </Field>
          {file ? (
            <p className="mt-1 text-xs text-ink-500">
              {file.name} · {formatBytes(file.size)}
            </p>
          ) : null}
        </div>

        <div className="mt-4 flex justify-end">
          <Button
            variant="primary"
            icon={<Upload className="h-4 w-4" />}
            onClick={() => void upload()}
            loading={busy}
            disabled={!file}
          >
            Subir activo
          </Button>
        </div>
      </Card>

      <Card className="p-5">
        <SectionTitle
          icon={<Library className="h-5 w-5" />}
          title="Biblioteca"
          subtitle={`${assets.length} activos disponibles para los proyectos.`}
          actions={
            <Button size="sm" variant="secondary" onClick={() => void load()} disabled={loading}>
              Actualizar
            </Button>
          }
        />

        {loading ? (
          <div className="flex items-center justify-center gap-2 py-10 text-sm text-ink-500">
            <Loader2 className="h-5 w-5 animate-spin" /> Cargando activos…
          </div>
        ) : assets.length === 0 ? (
          <p className="mt-4 rounded-xl border border-dashed border-ink-200 px-4 py-10 text-center text-sm text-ink-400">
            Aún no hay activos. Suba música, un pergamino o un sello.
          </p>
        ) : (
          <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {assets.map((asset) => {
              const info = KIND_META[asset.kind];
              return (
                <article
                  key={asset.id}
                  className="overflow-hidden rounded-xl bg-white ring-1 ring-ink-100"
                >
                  <div className="flex h-32 items-center justify-center bg-gradient-to-br from-parchment-100 to-parchment-200">
                    {asset.kind === "music" ? (
                      <div className="flex w-full flex-col items-center gap-2 px-4">
                        <AudioLines className="h-7 w-7 text-parchment-700" aria-hidden />
                        <audio
                          controls
                          preload="none"
                          src={asset.url}
                          className="h-8 w-full"
                          aria-label={`Reproducir ${asset.name}`}
                        />
                      </div>
                    ) : (
                      <img
                        src={asset.url}
                        alt={asset.name}
                        className={cx(
                          "max-h-28 max-w-full object-contain p-2",
                          asset.kind === "seal" ? "drop-shadow-md" : "",
                        )}
                        loading="lazy"
                      />
                    )}
                  </div>
                  <div className="p-3">
                    <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide text-parchment-600">
                      {info.icon}
                      {info.label}
                    </div>
                    <p className="mt-0.5 truncate text-sm font-medium text-ink-800">
                      {asset.name}
                    </p>
                    <p className="mt-0.5 text-[11px] text-ink-400">
                      {formatBytes(asset.size_bytes)} · {formatDateTime(asset.created_at)}
                    </p>
                    <div className="mt-2 flex justify-end">
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<Trash2 className="h-3.5 w-3.5" />}
                        onClick={() => void remove(asset)}
                        disabled={busy}
                      >
                        Eliminar
                      </Button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </Card>

      <Card className="flex items-start gap-3 p-4 text-xs text-ink-500">
        <FileImage className="mt-0.5 h-4 w-4 flex-none text-parchment-600" aria-hidden />
        <p>
          El pergamino integrado se genera de forma procedural con ruido cálido y vetas
          sutiles. Puede reemplazarlo por una textura propia sin perder los proyectos.
        </p>
      </Card>
    </div>
  );
}
