# Music Gym

**Entrenamiento instrumental por rutinas cronometradas con partitura y tablatura sincronizadas en tiempo real (MEI 5.1 + Verovio 6.4.1), motor musical determinístico y planificación asistida por IA híbrida o 100 % local.**

> Trabajo de Fin de Ciclo — **Entrega 2: Aplicación Real, Repositorio y Auditoría de Silicio**  
> Universidad Tecnológica Nacional (UTN FRBA · Centro de e-Learning) · Curso de Inteligencia Artificial para Programadores · Nivel 2: Desarrollo de Software en Co-Work.

---

## Aplicación en Vivo (Producción HTTPS · Render Free Tier)

| Recurso | Enlace Directo | Estado |
|---|---|---|
| **Aplicación Web (PWA)** | https://music-gym.onrender.com | Activa (HTTPS · Render Blueprint `render.yaml`) |
| **Documentación OpenAPI / Swagger** | https://music-gym.onrender.com/docs | Activa (35+ endpoints `/v1`) |
| **Salud y Readiness** | https://music-gym.onrender.com/readyz | Activa (PostgreSQL 16 + `FORCE RLS`) |
| **Expediente Técnico (PDF)** | `entrega2/Music_Gym_Entrega2_N2.pdf` | Versión 2.0 final verificada |

> *Nota operativa:* Al correr en Render Free Tier (`$0/mes`), el primer request tras inactividad puede demorar ~30–60 s en despertar la instancia; las siguientes solicitudes responden en ~300 ms. Para desplegar una instancia propia en 1 clic: `render.yaml` + `infra/Dockerfile.paas`.

### Guía rápida de evaluación en producción (5 minutos)

1. Abrir **https://music-gym.onrender.com** e ingresar con `lucia` / `Lucia2026!` (también acepta correo o **«Crear cuenta»**). Pulsar **«Tocar en Atril»** → **«Iniciar»** (partitura + TAB, cursor naranja, metrónomo, zoom `−`/`+`, **Modo Escenario**, **«Siento molestia»** y **«Finalizar»**).
2. En **Editor**, probar **«+ Agregar round»**, **«Editar»**, **«Eliminar»** y el **Asistente**.
3. En **Progreso y Teoría**, consultar `Dm7` para ver el diapasón y equivalencias.
4. Cerrar sesión e ingresar como `laura` / `Laura2026!` (**Panel Docente**: semáforo de bienestar sin dolor numérico) y luego como `tomas` / `Tomas2026!` (aislamiento total entre estudios).
5. Ingresar como `admin` / `Admin2026!` (**Administración**: Modo Local vs. Híbrido, Gestor Ollama, bóveda cifrada de clave Gemini, interruptor de emergencia y telemetría) y abrir **https://music-gym.onrender.com/docs** (OpenAPI 3.1).
6. En Render Free no corre Ollama local: sin clave Gemini el sistema opera con respaldo automático de plantillas (HTTP 200, costo `$0`); para activar Gemini en vivo, pegar una clave en la bóveda cifrada de Administración sin reiniciar.

---

## Arquitectura en una línea

**La IA propone; el motor determinístico dispone.**  
Ningún BPM, duración en segundos, nota, traste ni cálculo ergonómico que llega al atril proviene de un modelo probabilístico. Los modelos de IA (Google Gemini en modo híbrido o Ollama SLM en modo 100 % local) solo interpretan objetivos en lenguaje natural y emiten propuestas acotadas (`plan.v1`) sobre candidatos del catálogo; el motor musical valida las 15 invariantes pedagógicas/ergonómicas (`I1–I15`), calcula tempos y digitaciones óptimas (Viterbi) y emite una pieza completa en **MEI 5.1** renderizada en el navegador con **Verovio 6.4.1** y audio de precisión de muestra (`AudioWorklet`).

---

## Inicio rápido (Docker Compose · Etapa 0)

Requisitos: Docker 24+ y Docker Compose v2.

### 1. Modo completo con IA local contenerizada (Ollama + `qwen2.5:1.5b`)

```bash
cp .env.example .env
make up-ollama
make seed
```

Para descargar el modelo local por defecto en el contenedor o host Ollama:

```bash
docker compose --profile ollama exec ollama ollama pull qwen2.5:1.5b
# o en host Linux con Ollama local:
make ollama-pull
```

### 2. Modo estándar (API + Worker + PostgreSQL 16/pgvector + Caddy)

```bash
cp .env.example .env
# Opcional: configurar GEMINI_API_KEY en .env para habilitar la capa cloud híbrida
make up
make seed
```

Servicios expuestos por defecto en `http://localhost:8080`:

| Recurso | URL local | Descripción |
|---|---|---|
| Aplicación Web (PWA) | `http://localhost:8080/` | Landing page ejecutiva con Login above-the-fold, Inicio, Atril autocontenido sin scroll (Verovio SMuFL + AudioWorklet + Stage Mode), Editor de Rounds, Progreso y Teoría, Docente, Administración |
| Documentación OpenAPI / Swagger | `http://localhost:8080/docs` | Contrato OpenAPI 3.1 interactivo (35 endpoints `/v1`) |
| Health / Readiness | `http://localhost:8080/healthz` · `/readyz` | Estado de base de datos, versión del motor, modo IA activo y conectividad Ollama |

---

## Cuentas precargadas para evaluación

Las cuentas de prueba se siembran de forma idempotente con hashes **PBKDF2-SHA256** (100.000 iteraciones y sal por usuario). También está habilitado el registro libre de nuevos músicos (`POST /v1/auth/register`), que aprovisiona un tenant personal aislado.

| Usuario | Correo | Contraseña | Rol | Tenant | Propósito de evaluación |
|---|---|---|---|---|---|
| `lucia` | `lucia@musicgym.demo` | `Lucia2026!` | Músico (`owner`) | Tenant A | Inicio, Atril MEI/TAB, Editor CRUD de rounds, Progreso y Teoría |
| `laura` | `laura@musicgym.demo` | `Laura2026!` | Docente (`teacher`) | Tenant A | Panel Docente con asignaciones y semáforo de salud (sin detalle clínico) |
| `tomas` | `tomas@musicgym.demo` | `Tomas2026!` | Músico (`owner`) | Tenant B | Verificación de aislamiento multi-tenant (HTTP `404` cruzado frente a Lucía) |
| `admin` | `admin@musicgym.demo` | `Admin2026!` | Administrador (`platform_admin`) | Sistema | Consola de IA (Local vs. Híbrido), Gestor Ollama, FinOps, Kill Switch y Auditoría |

---

## Configuración de IA en vivo (ADR-16) y Gestor de Modelos Ollama (H7)

Desde **Administración → Configuración de IA** (cuenta `admin`), se puede conmutar en tiempo real sin reiniciar contenedores:

1. **Modo Local (`full_local`)**: ejecuta únicamente sobre **Ollama** (`qwen2.5:1.5b` por defecto) con respaldo automático a plantillas determinísticas (`L2`). Garantiza **cero egreso de datos** (`data_egress: false`) y **costo `$0.00`** por token.
2. **Modo Híbrido (`hybrid_gemini`)**: cascada con circuit breaker por proveedor:
   `gemini-2.5-flash` → `gemini-2.5-flash-lite` → `ollama:<modelo_activo>` → `deterministic:l2-template`.
3. **Gestor de Modelos Locales (H7)**:
   - `GET /v1/admin/ollama/models`: lista modelos instalados fusionados con un catálogo curado de bajo consumo (`qwen2.5:1.5b`, `llama3.2:1b`, `gemma3:1b`, `llama3.2:3b`, `qwen2.5:3b`, `phi3:mini`) e indicadores de RAM.
   - `POST /v1/admin/ollama/pull`: descarga bajo demanda con streaming SSE de progreso, validación estricta por expresión regular (`^[a-z0-9._-]+(:[a-z0-9._-]+)?$`) y bloqueo de descarga concurrente única.
4. **Bóveda cifrada write-only para API Key de Google Gemini (H12 · OWASP API3)**:
   - Permite configurar, probar (`POST /v1/admin/ai-config/gemini-key:test`) y revocar (`DELETE /v1/admin/ai-config/gemini-key`) la clave de Gemini directamente desde la Consola Admin sin acceso SSH ni reinicio de contenedores.
   - Se cifra en servidor con **AES-256-GCM** (HKDF-SHA256 desde `APP_SECRETS_KEY`, nonce aleatorio de 12 bytes por escritura) en `ai_provider_secret`, nunca se devuelve en claro ni se guarda en el navegador (solo pista enmascarada `AIza…XXXX`), se envía exclusivamente vía cabecera `x-goog-api-key` y audita cada cambio en `audit_log` con cadena SHA-256.
5. **Interruptor de emergencia (Kill Switch)**: fuerza modo determinístico `L2` instantáneamente y registra un evento inmutable en `audit_log`.

---

## Controles de Seguridad Implementados (OWASP)

- **OWASP LLM01 (Prompt Injection):** Esquema cerrado `plan.v1` (`additionalProperties: false`, sin BPM/segundos/trastes libres), delimitación XML del input de usuario, tope de longitud (`≤600` chars) y validación estricta de invariantes `I1–I15` antes de persistir.
- **OWASP LLM02 (Fuga de PII / Datos Sensibles):** Redacción automática de correos, teléfonos, DNI y reportes de dolor antes de cualquier llamada a IA externa; los datos de dolor se almacenan solo en el dispositivo salvo consentimiento explícito y el docente ve únicamente un semáforo agregado (Ley 25.326).
- **OWASP API2 (Autenticación Rota):** Contraseñas obligatorias con PBKDF2-SHA256 + `hmac.compare_digest`, respuestas `401` uniformes anti-enumeración, tickets SSE de un solo uso (`?ticket=`, rechazando `?token=`), y `GET /v1/auth/personas` restringido a `platform_admin`.
- **OWASP API3 (Exposición de Secretos y Multi-Tenancy):** Bóveda write-only cifrada con AES-256-GCM (`ai_provider_secret`, HKDF-SHA256, solo `platform_admin`, cabecera `x-goog-api-key`, cero read-back en API/logs), secretos fuera de Git (`.env` en `.gitignore`), escaneo automático (`./infra/scripts/secret_scan.sh`), y PostgreSQL 16 con `ENABLE` y `FORCE ROW LEVEL SECURITY` sobre las 13 tablas de negocio con rol `mgym_app` sin `BYPASSRLS` (aislamiento HTTP `404` entre tenants).
- **OWASP API4 (DoS por Cuota / FinOps):** Rate limiting por IP/usuario con `429` + `Retry-After`, topes diarios/mensuales en USD (`ai_cost_ledger`), circuit breakers por proveedor y bitácora `audit_log` inmutable encadenada con SHA-256.
- **Integridad XML/MEI y SVG:** Parser `defusedxml` (anti-XXE), rechazo de etiquetas `<svg>`, `<graphic>`, `<fig>`, `<symbolTable>` y `<!DOCTYPE>`, sanitización `DOMPurify` en frontend con hook estricto `uponSanitizeAttribute` que habilita únicamente glifos SMuFL internos (`<use href="#...">`, regex `^#[A-Za-z0-9_.:-]+$`, bloqueando `javascript:`, `data:` y URLs externas) y cabeceras CSP estrictas en Caddy.

---

## Suite de Pruebas (445 tests automatizados)

```bash
# 1. Motor musical determinístico y emisor MEI 5.1 (348 tests)
make test-engine

# 2. Backend FastAPI, RLS, Auth PBKDF2, Gateway ADR-16, H7, bóveda H12 y modo PaaS H18 (49 tests)
make test-backend

# 3. Frontend React/TS, paridad del motor, DOMPurify SMuFL, Playhead/Zoom y H8–H17 (20 tests)
make test-frontend

# 4. Escaneo de secretos y bundle compilado
make secret-scan

# 5. Suite adversarial y E2E sobre el stack Docker en vivo (28 tests: RLS, OWASP, AI fallback, H12 vault, Verovio I13-I15, Chrome E2E)
make test-qa
```

---

## Estructura del Repositorio y Documentación de Entrega 2

```text
music-gym/
├── contracts/          # OpenAPI 3.1, JSON Schemas, DDL PG16+RLS, MEI 5.1 golden, vectores de paridad
├── engine/             # Motor musical canónico en Python (9 generadores, Viterbi, I1–I15, MEI 5.1, F7)
├── backend/            # API FastAPI + Worker asíncrono + Gateway ADR-16 + Gestor Ollama H7
├── frontend/           # PWA React 19 + Vite + Verovio 6.4.1 + AudioWorklet + Consola Admin
├── infra/              # Dockerfiles endurecidos, Caddyfile (CSP/SSE), scripts de RLS y secret_scan
├── tests/              # Auditoría adversarial independiente (RLS, OWASP, Verovio, E2E Chrome) y evidencias
├── entrega2/           # Expediente técnico Entrega 2 (fuente HTML/Mermaid, bitácora HITL y PDF)
│   ├── Music_Gym_Entrega2_N2.pdf
│   └── cowork/bitacora-hitl.md
├── docker-compose.yml
└── Makefile
```

Para regenerar el expediente técnico en PDF (requiere Google Chrome headless, Python 3 y `poppler-utils`):

```bash
make pdf
```

---

## Propiedad intelectual

La estructura del entrenamiento se inspira en el método de práctica por bloques cronometrados (*Chop Builder*), pero **este repositorio no incluye ni reproduce tablaturas, partituras, audio ni imágenes de material protegido por derechos de autor**. Todo ejercicio se genera algorítmicamente a partir de primitivas de teoría musical de dominio público con licencia trazable (`original` / `public_domain`).
