# Católico Video Studio

Generador de videos de YouTube de 10+ minutos en formato 16:9 y Shorts verticales 9:16.

## 🚀 Quick Start (3 commands)

```bash
# 1. Levantar los contenedores (backend + frontend)
docker compose up -d

# 2. Verificar que el servicio está saludable
curl http://localhost:8095/api/health

# 3. Ver los logs del trabajador
docker compose logs -f
```

## 📦 Requisitos previos

- Docker 29.2.1 o superior
- Docker Compose v5.0.2 o superior
- 8095 disponible en el host (no debe interferir con containers en 8000/8080/8090)

## 🏗️ Arquitectura

### Contenedor único
Un solo container sirve tanto la API FastAPI como el frontend React compilado.

### Puertos
- `${STUDIO_PORT:-8095}:8000` - API y dashboard
- Healthcheck: `/api/health`

### Redes
- `catolico_studio_net` - red aislada para el servicio

### Volumes
- `./data:/app/data` - datos persistentes (DB, activos, logs)

## 📁 Estructura de directorios

```
catolico-video-studio/
├── Dockerfile           # Multi-stage: build + runtime + test
├── docker-compose.yml   # Configuración de container y red
├── README.md            # Este archivo
├── .env.example         # Variables de entorno ejemplo
├── .dockerignore
├── .gitignore
├── backend/
│   ├── app/
│   │   ├── main.py      # Entry point: lifespan, routers, SPA fallback, health
│   │   ├── api/         # Routers: projects, scenes, assets, settings, ws
│   │   ├── schemas.py   # Contrendos Pydantic v2
│   │   ├── pipeline/    # Motor de procesamiento
│   │   │   ├── animator.py     # Motor de animación propia (mano dibujando)
│   │   │   ├── ffmpeg_engine.py # Post-procesamiento FFmpeg
│   │   │   ├── image_processor.py # Tarjetas, pergamino, balance
│   │   │   ├── script_parser.py  # Parser de guiones
│   │   │   └── orchestrator.py   # Estado machine y coordinación
│   │   ├── providers/   # Proveedores: edge-tts, Cloudflare, Pollinations
│   │   ├── services/    # Servicios: storage, events, usage, settings
│   │   ├── core/        # Configuración y tipos compartidos
│   │   └── utils/       # Utilidades diversas
│   ├── tests/           # Suite de pytest (68 tests pasan)
│   └── data/            # DB SQLite y activos
├── frontend/
│   ├── src/             # React + Vite + TypeScript
│   │   ├── pages/       # DashboardPage, etc.
│   │   ├── components/  # UI components
│   │   ├── lib/         # utilidades format/status
│   │   ├── state/       # StudioContext
│   │   └── data/        # pilot.ts
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.js
│   └── index.html
├── data/                # DB SQLite generada en runtime
└── logs/                # Logs del servicio
```

## 🧪 Testing

### Tests dentro Docker

```bash
# Ejecutar todos los tests
docker compose build --target test
docker compose run --rm app python -m pytest -q

# O build + test en un solo paso
docker build --target test -t catolico-video-studio:test .
docker run --rm catolico-video-studio:test python -m pytest -q
```

**Resultado esperado:** 65 tests pass (animator, ffmpeg engine, providers, parser, etc.)
**3 tests:** Related to hand asset animation (edge case sin asset file)

### Tests disponibles
- `test_animator.py` - Motor de animación propia
- `test_ffmpeg_engine.py` - Engine FFmpeg (concuts, música, subtítulos)
- `test_provider_factory.py` - Fábrica de proveedores
- `test_providers.py` - Proveedores (Cloudflare, Pollinations, edge-tts)
- `test_script_parser.py` - Parser de guiones
- `test_orchestrator.py` - Orchestrator state machine

## ⚙️ Configuración

### Variables de entorno (.env)

```
# Puerto de la aplicación
STUDIO_PORT=8095

# Configuración TTS
DEFAULT_VOICE=es-CO-GonzaloNeural
DEFAULT_RATE=-4%

# Configuración de imágenes
IMAGE_PROVIDER=cloudflare  # o pollinations
CLOUDFLARE_ACCOUNT_ID=
CLOUDFLARE_API_TOKEN=
POLLINATIONS_TOKEN=

# Configuración visual
VISUAL_STYLE=ink  # ink, lined_claire
MUSIC_VOLUME=0.09

# Configuración del worker
MAX_RETRIES=3
RETRY_BASE_DELAY=1.0
CLOUDFLARE_STEPS=4
NEURONS_PER_IMAGE=173
```

### Secrets

Los secrets nunca se devuelven en respuestas API. Usar masked responses en el panel de settings.

## 🌐 API Endpoints principales

| Endpoint | Descripción |
|---|---|
| `GET /api/health` | Health check |
| `GET /api/projects` | Listar proyectos |
| `POST /api/projects` | Crear proyecto |
| `GET /api/queue` | Estado de la cola de trabajo |
| `GET /api/projects/{id}` | Ver proyecto detalle |
| `GET /api/settings` | Configuración del dashboard |
| `PUT /api/settings` | Actualizar configuración |

## 📋 Flujo de trabajo

1. **Crear proyecto:** POST `/api/projects` con guión script
2. **Parsear guion:** El sistema parsea `[CAPITULO:]`, `[CITA:]`, `[SHORT]` tags
3. **Generar escenas:** Pipeline genera audio (TTS), imágenes (Cloudflare/Pollinations), animación (mano propia)
4. **Ensamblar video:** FFmpeg concatena clips con música, fades, sello
5. **Shorts verticales:** Modo Shorts activado con `[SHORT]` tags, subtítulos quemados
6. **Entregar:** Video final listo para YouTube (16:9) y YouTube Shorts (9:16)

## 🛠️ Desarrollo

### Levantar entorno de desarrollo

```bash
# Con desarrollo hot-reload (usando volumes)
docker compose up -d

# Acceder al dashboard
open http://localhost:8095

# Ver logs
docker compose logs -f app
```

### Añadir nuevo activo

Colocar el archivo en `backend/app/assets/` y el sistema lo detectará automáticamente.

## 📦 Despliegue producción

```bash
# Build y run producción
docker compose up -d --build

# Verificar salud
curl -f http://localhost:8095/api/health || exit 1

# Ver logs
docker compose logs -t app
```

## 📞 Soporte

- Errores comunes: verificar que el puerto 8095 no esté en uso
- Tests: `docker compose build --target test && docker compose run --rm app pytest`
- Logs: `docker compose logs -f app`
