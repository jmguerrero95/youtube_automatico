# Católico Video Studio

Estudio local de producción para crear vídeos **whiteboard sobre pergamino** de 10+ minutos en 16:9 y Shorts verticales 9:16. Incluye guion por etiquetas, voz neuronal en español, imágenes FLUX con respaldo, subtítulos SRT, capítulos de YouTube, hoja de contacto para revisión y render final con FFmpeg.

- **Backend**: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 y SQLite.
- **Frontend**: React 18, TypeScript estricto, Vite, Tailwind CSS y Lucide.
- **Voz**: `edge-tts` 7.4.2 con voces `es-CO-GonzaloNeural`, `es-MX-JorgeNeural`, `es-ES-AlvaroNeural`, entre otras; ritmo recomendado `-4%`.
- **Imágenes**: Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell` (58 neuronas/imagen, 10.000 neuronas/día UTC) con respaldo Pollinations.
- **Vídeo**: `whiteboard-animator` real + FFmpeg. Canvas 1920×1080 y 1080×1920, limpieza de blancos, refuerzo de tinta, pergamino procedural, fades de 0.25 s, EQ cálido de voz, concatenación `-c copy` y música al 9%.
- **Despliegue**: un único contenedor aislado en el puerto **8095**, datos persistentes en `./data`, healthcheck en `/api/health` y usuario no-root.

## Inicio en 3 comandos

```bash
cp .env.example .env
docker compose build
docker compose up -d
```

Abra `http://localhost:8095`. La configuración de Cloudflare también puede introducirse desde **Configuración** dentro de la interfaz; los secretos se guardan en SQLite y se devuelven siempre enmascarados.

Verificación rápida:

```bash
curl -fsS http://localhost:8095/api/health | python3 -m json.tool
docker compose ps
```

Para detener el estudio:

```bash
docker compose down
```

Los archivos generados permanecen en `./data` aunque se elimine el contenedor.

## Requisitos

- Docker 24+ con Compose v2 (probado con Docker 29 y Compose v5).
- 2 GB de RAM libres como mínimo; 4 GB recomendados para vídeos largos.
- Conexión a Internet para `edge-tts` y Cloudflare/Pollinations.
- Opcional: Node 22 y Python 3.12 si desea ejecutar pruebas fuera de Docker.

No se necesita FFmpeg, Node ni Python en el host: la imagen incluye FFmpeg, FFprobe, fuentes DejaVu/Liberation, `edge-tts`, `whiteboard-animator` y el build de React.

## Configuración

Copie `.env.example` a `.env` y ajuste lo necesario:

```dotenv
STUDIO_PORT=8095
CF_ACCOUNT_ID=su_account_id
CF_API_TOKEN=su_api_token
IMAGE_PROVIDER=cloudflare
POLLINATIONS_TOKEN=
DEFAULT_VOICE=es-CO-GonzaloNeural
DEFAULT_RATE=-4%
MUSIC_VOLUME=0.09
DAILY_NEURON_LIMIT=10000
NEURONS_PER_IMAGE=58
```

Variables principales:

| Variable | Valor por defecto | Descripción |
| --- | --- | --- |
| `STUDIO_PORT` | `8095` | Puerto publicado en el host. |
| `STUDIO_UID` / `STUDIO_GID` | `1000` | UID/GID con el que corre el proceso dentro del contenedor. |
| `CF_ACCOUNT_ID` | vacío | Account ID de Cloudflare Workers AI. |
| `CF_API_TOKEN` | vacío | Token con permiso `Workers AI: Read`. |
| `IMAGE_PROVIDER` | `cloudflare` | `cloudflare` o `pollinations`. |
| `POLLINATIONS_TOKEN` | vacío | Token opcional de respaldo. |
| `DEFAULT_VOICE` | `es-CO-GonzaloNeural` | Voz edge-tts por defecto. |
| `DEFAULT_RATE` | `-4%` | Velocidad de narración. |
| `VISUAL_STYLE` | estilo tinta/papel | Sufijo aplicado a cada prompt. |
| `MUSIC_VOLUME` | `0.09` | Mezcla de música (9 %). |
| `DAILY_NEURON_LIMIT` | `10000` | Límite diario de Cloudflare. |
| `NEURONS_PER_IMAGE` | `58` | Coste estimado por imagen. |
| `MAX_UPLOAD_MB` | `200` | Tamaño máximo de música/pergamino/sello. |
| `PIPER_BIN` / `PIPER_MODEL` | `piper` / vacío | Respaldo TTS local opcional. |

### Cuota de Cloudflare

El dashboard muestra imágenes restantes, neuronas consumidas y hora de reinicio UTC. Cada imagen FLUX.1 Schnell con `steps: 4` se contabiliza como **58 neuronas**. El límite gratuito es **10.000 neuronas/día**; al agotarse, el pipeline usa Pollinations automáticamente. Si Cloudflare no tiene credenciales, Pollinations se usa como proveedor efectivo: con token emplea la API oficial y sin token usa el endpoint público (límite aproximado de una imagen cada 45 segundos). En el modo anónimo, el logotipo que imprime la API Classic se elimina con una pasada de textura local antes de limpiar el fondo. El cuerpo enviado a Cloudflare es exactamente:

```json
{"prompt": "...", "steps": 4}
```

## Flujo de trabajo

1. **Panel**: cree un proyecto, cargue el guion piloto o pegue el suyo. El editor valida en vivo palabras, escenas, duración estimada, neuronas y advertencias.
2. **Guion**: use `[CAPITULO: …]`, `[CITA: "…" — Referencia]`, `[SHORT]…[/SHORT]`, `PROMPT:` y `TEXTO:`.
3. **Producción**: elija voz, velocidad, estilo visual, música, pergamino, sello y si desea pausa para revisión.
4. **Cola**: seleccione varios proyectos y enlácelos en orden FIFO. Solo se ejecuta un trabajo pesado a la vez.
5. **Revisión visual**: al terminar las imágenes, se muestra la hoja de contacto numerada. Puede editar prompt/narración, regenerar una escena o aprobar el render.
6. **Entregables**: descargue el MP4 16:9, el Short 9:16, el SRT, los capítulos para YouTube y la hoja de contacto. El log persistente está disponible en la misma pestaña.

### Formato de guion

Los bloques se separan con una línea en blanco:

```text
[CAPITULO: Introducción]

PROMPT: An ancient open scroll, black ink illustration, pure white background
TEXTO: En el silencio de la mañana, una historia antigua vuelve a nosotros.

[CITA: "Yo estoy con vosotros todos los días" — Mateo 28:20]

[SHORT]
PROMPT: A lamp shining in the darkness, black ink
TEXTO: Hay una luz que ninguna noche puede apagar.
[/SHORT]
```

Reglas:

- `PROMPT:` es opcional. Si falta, se genera un prompt estable a partir de la narración, sin traducirla.
- `[CITA: …]` sin `TEXTO:` crea una placa tipográfica silenciosa de 4.5 s.
- `[CITA: …]` con `TEXTO:` usa la voz para leer la narración.
- `[SHORT]` activa el modo Short de forma pegajosa hasta `[/SHORT]` o `[FIN SHORT]`.
- La estimación usa **148 palabras/minuto**; por debajo de **570 s (9.5 min)** aparece una advertencia.
- Cada escena normal consume una imagen. Las citas no consumen imagen.

Hay un ejemplo completo de 4 escenas largas, cita y Short en [`backend/examples/pilot_script.txt`](backend/examples/pilot_script.txt). También puede cargarlo desde el diálogo **Nuevo proyecto → Cargar guion piloto**.

## Arquitectura

```text
catolico-video-studio/
├── backend/
│   ├── app/
│   │   ├── api/            # REST + WebSocket (/api/ws/events)
│   │   ├── pipeline/       # parser, audio, imágenes, animación, FFmpeg
│   │   ├── providers/      # edge-tts, Piper, Cloudflare, Pollinations
│   │   ├── services/       # cola, eventos, storage, ajustes, cuota
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   └── main.py
│   ├── tests/              # suite pytest
│   └── examples/
├── frontend/               # React + TypeScript + Vite + Tailwind
├── docker/entrypoint.sh
├── data/                   # persistente: SQLite, activos, proyectos
├── Dockerfile              # etapas: frontend-build, backend-base, test, runtime
└── docker-compose.yml      # proyecto y red aislados
```

### Persistencia y caché

```text
data/
├── studio.db
├── assets/                 # música, pergaminos, sellos
├── projects/<uuid>/
│   ├── audio/              # MP3 y SRT por escena
│   ├── images/             # imágenes limpias 16:9 y 9:16
│   ├── animations/
│   ├── clips/
│   └── deliver/            # MP4 final, Short, SRT, capítulos, hoja
└── tmp/
```

Las claves de caché son SHA-256 de los insumos relevantes:

- **Audio**: texto + voz + velocidad.
- **Imagen**: prompt + estilo visual + proveedor.
- **Animación**: hash de imagen + duración.

Regenerar una escena conserva las demás cachés. Reanudar tras una pausa, un error o un reinicio del contenedor reutiliza todo lo ya generado.

### Máquina de estados

`draft → queued → generating_audio → generating_images → awaiting_review → rendering → completed`

Estados adicionales: `paused`, `cancelled`, `error`. La cola persiste en SQLite y se recupera al arrancar. Un `asyncio.Lock` global impide dos renders simultáneos.

## API principal

| Método | Ruta | Uso |
| --- | --- | --- |
| `GET` | `/api/health` | Salud de Python, FFmpeg, FFprobe, SQLite y escritura de datos. |
| `GET` | `/api/projects` | Lista de proyectos. |
| `POST` | `/api/projects` | Crea un proyecto. |
| `POST` | `/api/projects/validate` | Valida un guion sin guardarlo. |
| `POST` | `/api/projects/batch/queue` | Encola un lote FIFO. |
| `POST` | `/api/projects/{id}/start` | Inicia la producción. |
| `POST` | `/api/projects/{id}/pause` | Pausa en el siguiente punto seguro. |
| `POST` | `/api/projects/{id}/resume` | Reanuda desde caché. |
| `POST` | `/api/projects/{id}/approve` | Aprueba la revisión visual. |
| `GET` | `/api/projects/{id}/deliverables` | Lista entregables. |
| `GET` | `/api/queue` | Estado del worker y la cola. |
| `GET/PUT` | `/api/settings` | Configuración enmascarada / actualización. |
| `GET` | `/api/settings/usage` | Cuota diaria de Cloudflare. |
| `POST` | `/api/settings/test/{provider}` | Prueba Cloudflare, Pollinations o edge-tts. |
| `GET` | `/api/assets` | Biblioteca de activos. |
| `WS` | `/api/ws/events` | Snapshot, progreso, logs, cuota y cola en vivo. |

La documentación interactiva está en `http://localhost:8095/docs`.

## Pruebas y verificación

### Backend (pytest, dentro de Docker)

```bash
docker build --target test -t catolico-video-studio:test .
docker run --rm catolico-video-studio:test python -m pytest -q
```

La suite cubre: parser de guion, procesamiento de imágenes, animador, motor FFmpeg real, proveedores con mocks HTTP, orquestador completo, API REST, WebSocket, cuota, compresión de audio con silencio, pergamino, citas y Shorts.

### Frontend (Vitest + TypeScript)

```bash
cd frontend
npm ci
npm test
npm run typecheck
npm run build
```

Incluye pruebas de `ScriptEditor`, `ContactSheetReview` y `NeuronQuotaBadge`.

### Suite completa con Compose

```bash
docker compose --profile test run --rm test
docker compose build
docker compose up -d
curl -fsS http://localhost:8095/api/health
```

## Operación

- **Puerto**: solo se publica `8095` en el host (`${STUDIO_PORT:-8095}:8000`). El nombre de proyecto Compose es `catolico-video-studio` y la red dedicada es `catolico_studio_net`.
- **Contenedor**: `catolico-video-studio-app`.
- **Usuario**: el entrypoint ajusta UID/GID con `STUDIO_UID`/`STUDIO_GID` (1000 por defecto) y cede privilegios con `gosu`.
- **Reinicio**: `restart: unless-stopped`; los proyectos interrumpidos se reencolan al arrancar.
- **Logs**: rotación `json-file` de 10 MB × 3. El log de cada proyecto está en `data/projects/<uuid>/`.
- **Limpieza**: desde **Entregables → Limpiar temporales** se eliminan clips, animaciones e imágenes intermedias conservando MP4/SRT/capítulos/hoja y la caché de voz.

## Solución de problemas

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| `degraded` en `/api/health` | FFmpeg/FFprobe ausentes o `data/` no escribible | Use la imagen Docker; revise permisos de `./data` y `STUDIO_UID`. |
| Error 429 de Cloudflare | Cuota diaria agotada | Espere al reinicio UTC o cambie `IMAGE_PROVIDER=pollinations`. |
| La voz falla | Sin Internet o voz no disponible | Pruebe **Configuración → Probar voz**; configure Piper como respaldo. |
| Imágenes con fondo gris | Estilo visual demasiado complejo | Mantenga el sufijo de blanco puro y evite prompts con textura. |
| El Short supera 60 s | Bloque `[SHORT]` demasiado largo | Reduzca la narración marcada entre `[SHORT]` y `[/SHORT]`. |
| Render lento | Un solo worker y vídeos largos | Es intencional para proteger la RAM; use la cola por lotes. |

## Licencia y uso

Proyecto local de uso personal. Respete las licencias de `edge-tts`, `whiteboard-animator`, FFmpeg, Cloudflare Workers AI y Pollinations, así como los derechos de las Escrituras y materiales que utilice.
