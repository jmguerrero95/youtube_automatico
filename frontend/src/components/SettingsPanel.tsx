import { useEffect, useState } from "react";
import {
  AudioLines,
  CheckCircle2,
  Cloud,
  KeyRound,
  Loader2,
  Mic2,
  Save,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
  Waves,
  XCircle,
} from "lucide-react";

import { api } from "@/api/client";
import type {
  AppSettings,
  SettingsUpdate,
  TestConnection,
  VoiceOption,
} from "@/api/types";
import {
  Alert,
  Button,
  Card,
  Field,
  SectionTitle,
  Select,
  TextArea,
  TextInput,
} from "@/components/ui";

const RATE_OPTIONS = ["-12%", "-8%", "-4%", "+0%", "+4%", "+8%", "+12%"];

export function SettingsPanel(): JSX.Element {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [tests, setTests] = useState<Record<string, TestConnection | "loading">>({});

  const [cfAccount, setCfAccount] = useState("");
  const [cfToken, setCfToken] = useState("");
  const [cfClear, setCfClear] = useState(false);
  const [provider, setProvider] = useState<"cloudflare" | "pollinations">("cloudflare");
  const [pollToken, setPollToken] = useState("");
  const [pollClear, setPollClear] = useState(false);
  const [voice, setVoice] = useState("es-CO-GonzaloNeural");
  const [rate, setRate] = useState("-4%");
  const [style, setStyle] = useState("");
  const [musicVolume, setMusicVolume] = useState(0.09);
  const [shortText, setShortText] = useState("");
  const [piperBin, setPiperBin] = useState("piper");
  const [piperModel, setPiperModel] = useState("");

  const applySettings = (value: AppSettings): void => {
    setSettings(value);
    setCfAccount(value.cf_account_id);
    setProvider(value.image_provider);
    setVoice(value.default_voice);
    setRate(value.default_rate);
    setStyle(value.visual_style);
    setMusicVolume(value.music_volume);
    setShortText(value.short_closing_text);
    setPiperBin(value.piper_bin);
    setPiperModel(value.piper_model);
  };

  const load = async (): Promise<void> => {
    setLoading(true);
    try {
      const [loadedSettings, loadedVoices] = await Promise.all([
        api.getSettings(),
        api.getVoices(),
      ]);
      applySettings(loadedSettings);
      setVoices(loadedVoices);
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : "No se pudo cargar la configuración",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const save = async (): Promise<void> => {
    setSaving(true);
    setError(null);
    setMessage(null);
    const payload: SettingsUpdate = {
      cf_account_id: cfAccount.trim(),
      image_provider: provider,
      default_voice: voice,
      default_rate: rate,
      visual_style: style,
      music_volume: musicVolume,
      short_closing_text: shortText,
      piper_bin: piperBin,
      piper_model: piperModel,
    };
    if (cfClear) payload.clear_cf_api_token = true;
    else if (cfToken.trim()) payload.cf_api_token = cfToken.trim();
    if (pollClear) payload.clear_pollinations_token = true;
    else if (pollToken.trim()) payload.pollinations_token = pollToken.trim();

    try {
      const updated = await api.updateSettings(payload);
      applySettings(updated);
      setCfToken("");
      setPollToken("");
      setCfClear(false);
      setPollClear(false);
      setMessage("Configuración guardada. Los secretos quedan enmascarados.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "No se pudo guardar");
    } finally {
      setSaving(false);
    }
  };

  const test = async (
    providerKey: "cloudflare" | "pollinations" | "edge-tts",
  ): Promise<void> => {
    setTests((current) => ({ ...current, [providerKey]: "loading" }));
    try {
      const result = await api.testProvider(providerKey);
      setTests((current) => ({ ...current, [providerKey]: result }));
    } catch (caught) {
      setTests((current) => ({
        ...current,
        [providerKey]: {
          ok: false,
          message: caught instanceof Error ? caught.message : "Error de conexión",
          details: {},
        },
      }));
    }
  };

  if (loading) {
    return (
      <Card className="flex items-center justify-center gap-2 p-12 text-sm text-ink-500">
        <Loader2 className="h-5 w-5 animate-spin" /> Cargando configuración…
      </Card>
    );
  }

  if (!settings) {
    return (
      <Alert tone="error" title="Configuración no disponible">
        {error ?? "No se pudo cargar la configuración del servidor."}
      </Alert>
    );
  }

  return (
    <div className="space-y-5">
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

      <Card className="p-5">
        <SectionTitle
          icon={<Cloud className="h-5 w-5" />}
          title="Cloudflare Workers AI"
          subtitle="FLUX.1 Schnell con 4 pasos. El token se guarda en SQLite y nunca se devuelve en claro."
          actions={
            <Button
              size="sm"
              variant="secondary"
              icon={<ShieldCheck className="h-3.5 w-3.5" />}
              onClick={() => void test("cloudflare")}
              loading={tests.cloudflare === "loading"}
            >
              Probar
            </Button>
          }
        />

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <Field label="Account ID" htmlFor="cf-account">
            <TextInput
              id="cf-account"
              value={cfAccount}
              onChange={(event) => setCfAccount(event.target.value)}
              placeholder="0123456789abcdef"
              autoComplete="off"
            />
          </Field>
          <Field
            label="API Token"
            htmlFor="cf-token"
            hint={
              settings.cf_api_token_configured
                ? `Configurado: ${settings.cf_api_token_masked ?? "••••"}`
                : "Aún no hay token configurado."
            }
          >
            <TextInput
              id="cf-token"
              type="password"
              value={cfToken}
              onChange={(event) => {
                setCfToken(event.target.value);
                if (event.target.value) setCfClear(false);
              }}
              placeholder={settings.cf_api_token_configured ? "•••••••• (sin cambios)" : "Token de Cloudflare"}
              autoComplete="new-password"
            />
          </Field>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-parchment-50 px-3 py-2 text-xs text-ink-500 ring-1 ring-parchment-200">
          <span className="inline-flex items-center gap-1.5">
            <KeyRound className="h-3.5 w-3.5" aria-hidden />
            {settings.cf_api_token_configured
              ? "Token almacenado y enmascarado."
              : "Sin token: se usará Pollinations si está configurado."}
          </span>
          {settings.cf_api_token_configured ? (
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={cfClear}
                onChange={(event) => {
                  setCfClear(event.target.checked);
                  if (event.target.checked) setCfToken("");
                }}
              />
              Borrar token al guardar
            </label>
          ) : null}
        </div>

        {tests.cloudflare && tests.cloudflare !== "loading" ? (
          <TestResult result={tests.cloudflare} />
        ) : null}
      </Card>

      <Card className="p-5">
        <SectionTitle
          icon={<Sparkles className="h-5 w-5" />}
          title="Proveedor de imágenes y respaldo"
          subtitle="Cloudflare es la vía principal; Pollinations evita interrumpir el render si falla."
        />

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <Field label="Proveedor activo" htmlFor="image-provider">
            <Select
              id="image-provider"
              value={provider}
              onChange={(event) => setProvider(event.target.value as "cloudflare" | "pollinations")}
            >
              <option value="cloudflare">Cloudflare FLUX.1 Schnell</option>
              <option value="pollinations">Pollinations FLUX</option>
            </Select>
          </Field>
          <Field
            label="Token de Pollinations"
            hint={
              settings.pollinations_token_configured
                ? `Configurado: ${settings.pollinations_token_masked ?? "••••"}`
                : "Opcional. Se usa como respaldo o proveedor alternativo."
            }
            htmlFor="poll-token"
          >
            <TextInput
              id="poll-token"
              type="password"
              value={pollToken}
              onChange={(event) => {
                setPollToken(event.target.value);
                if (event.target.value) setPollClear(false);
              }}
              placeholder={settings.pollinations_token_configured ? "•••••••• (sin cambios)" : "Token opcional"}
              autoComplete="new-password"
            />
          </Field>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <Button
            size="sm"
            variant="secondary"
            onClick={() => void test("pollinations")}
            loading={tests.pollinations === "loading"}
          >
            Probar Pollinations
          </Button>
          {settings.pollinations_token_configured ? (
            <label className="inline-flex items-center gap-1.5 text-xs text-ink-500">
              <input
                type="checkbox"
                checked={pollClear}
                onChange={(event) => {
                  setPollClear(event.target.checked);
                  if (event.target.checked) setPollToken("");
                }}
              />
              Borrar token al guardar
            </label>
          ) : null}
        </div>
        {tests.pollinations && tests.pollinations !== "loading" ? (
          <TestResult result={tests.pollinations} />
        ) : null}
      </Card>

      <Card className="p-5">
        <SectionTitle
          icon={<Mic2 className="h-5 w-5" />}
          title="Voz neuronal"
          subtitle="edge-tts en español. La voz cálida se normaliza con EQ y limitador."
          actions={
            <Button
              size="sm"
              variant="secondary"
              onClick={() => void test("edge-tts")}
              loading={tests["edge-tts"] === "loading"}
            >
              Probar voz
            </Button>
          }
        />

        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <Field label="Voz por defecto" htmlFor="default-voice">
            <Select id="default-voice" value={voice} onChange={(event) => setVoice(event.target.value)}>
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
          <Field label="Velocidad" htmlFor="default-rate" hint="Recomendado: -4 % para narración devocional.">
            <Select id="default-rate" value={rate} onChange={(event) => setRate(event.target.value)}>
              {RATE_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        {tests["edge-tts"] && tests["edge-tts"] !== "loading" ? (
          <TestResult result={tests["edge-tts"] as TestConnection} />
        ) : null}
      </Card>

      <Card className="p-5">
        <SectionTitle
          icon={<AudioLines className="h-5 w-5" />}
          title="Estilo visual, música y Shorts"
          subtitle="Estos valores se aplican a los proyectos nuevos; cada proyecto conserva los suyos."
        />

        <div className="mt-4 space-y-4">
          <Field label="Estilo visual" htmlFor="visual-style" hint="Se añade a cada prompt de imagen.">
            <TextArea
              id="visual-style"
              value={style}
              onChange={(event) => setStyle(event.target.value)}
              rows={4}
              className="text-xs"
            />
          </Field>

          <div className="grid gap-4 md:grid-cols-2">
            <Field
              label={`Volumen de música · ${Math.round(musicVolume * 100)} %`}
              htmlFor="music-volume"
              hint="El valor recomendado es 9 %."
            >
              <input
                id="music-volume"
                type="range"
                min={0}
                max={0.3}
                step={0.005}
                value={musicVolume}
                onChange={(event) => setMusicVolume(Number(event.target.value))}
                className="mt-2 w-full accent-gold-500"
              />
            </Field>
            <Field
              label="Texto de cierre del Short"
              htmlFor="short-closing"
              hint="Se muestra durante 3 segundos al final del vídeo vertical."
            >
              <TextInput
                id="short-closing"
                value={shortText}
                onChange={(event) => setShortText(event.target.value)}
              />
            </Field>
          </div>

          <div className="rounded-xl border border-parchment-200 bg-parchment-50 p-4">
            <p className="mb-2 flex items-center gap-1.5 text-sm font-medium text-ink-700">
              <Waves className="h-4 w-4" aria-hidden /> Resumen del estilo de audio
            </p>
            <ul className="grid gap-1 text-xs text-ink-500 sm:grid-cols-2">
              <li>• Highpass a 80 Hz y realce cálido a 180 Hz.</li>
              <li>• Compresor suave y limitador de picos.</li>
              <li>• Fades de 0.25 s en vídeo.</li>
              <li>• Música en bucle al {Math.round(musicVolume * 100)} % con fade final.</li>
            </ul>
          </div>
        </div>
      </Card>

      <Card className="p-5">
        <SectionTitle
          icon={<Mic2 className="h-5 w-5" />}
          title="Piper TTS opcional"
          subtitle="Respaldo local si edge-tts no está disponible. Requiere binario y modelo ONNX."
        />
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <Field label="Binario de Piper" htmlFor="piper-bin">
            <TextInput
              id="piper-bin"
              value={piperBin}
              onChange={(event) => setPiperBin(event.target.value)}
              placeholder="piper"
            />
          </Field>
          <Field
            label="Modelo ONNX"
            htmlFor="piper-model"
            hint={settings.piper_available ? "Piper detectado en el sistema." : "Piper no detectado; es opcional."}
          >
            <TextInput
              id="piper-model"
              value={piperModel}
              onChange={(event) => setPiperModel(event.target.value)}
              placeholder="/app/data/piper/es_ES-sharvard-medium.onnx"
            />
          </Field>
        </div>
      </Card>

      <div className="sticky bottom-4 z-10 flex justify-end">
        <Button
          size="lg"
          variant="gold"
          icon={<Save className="h-4 w-4" />}
          onClick={() => void save()}
          loading={saving}
        >
          Guardar configuración
        </Button>
      </div>
    </div>
  );
}

function TestResult({ result }: { result: TestConnection }): JSX.Element {
  return (
    <div
      className={
        result.ok
          ? "mt-3 flex items-start gap-2 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800 ring-1 ring-emerald-200"
          : "mt-3 flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800 ring-1 ring-red-200"
      }
    >
      {result.ok ? (
        <CheckCircle2 className="mt-0.5 h-4 w-4 flex-none" aria-hidden />
      ) : result.message.includes("no configurado") || result.message.includes("vacío") ? (
        <TriangleAlert className="mt-0.5 h-4 w-4 flex-none" aria-hidden />
      ) : (
        <XCircle className="mt-0.5 h-4 w-4 flex-none" aria-hidden />
      )}
      <span>{result.message}</span>
    </div>
  );
}
