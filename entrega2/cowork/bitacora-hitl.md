# Bitácora de Co-Work y Human-in-the-Loop (HITL) — Music Gym (Entrega 2, UTN FRBA)

Esta bitácora constituye la evidencia trazable y verificable de la **Sección 6 (Registro Crítico de Co-Work)** y de la **Sección 4 (Prueba con Usuario Real)** del expediente técnico de la Entrega 2 (`Music_Gym_Entrega2_N2.pdf`). Registra cronológicamente todas las decisiones humanas (**H1–H15**), citas textuales de la prueba con usuario real, desvíos arquitectónicos documentados (**ADR-15**, **ADR-16**), bugs críticos interceptados durante la auditoría de silicio y el historial progresivo de commits en el repositorio público `GonzaloRamos/music-gym`.

- **Fechas de sesión de implementación y auditoría:** 2 y 3 de diciembre de 2026.
- **Repositorio público:** `https://github.com/GonzaloRamos/music-gym`
- **Participantes:**
  - **Gonzalo Ramos** — Arquitecto de Software Senior, guitarrista, líder del proyecto y responsable humano de todas las decisiones de arquitectura, producto, seguridad, despliegue y pruebas de usabilidad real (roles Negocio, Lógica, Datos, UX y Cómputo).
  - **Orquestador Swarm (IA)** — Coordinación de fases, compuertas HITL (Gates #1–#4), control de propiedad exclusiva de archivos y síntesis.
  - **Agentes especialistas (IA en paralelo con fronteras estrictas de archivos):**
    - `rubric-analyst` (análisis de consigna Entrega 2 y auditoría del entorno local)
    - `plan-architect` (síntesis técnica de los informes `01–08` de Entrega 1 y diseño de fases)
    - `contracts-architect` (`contracts/**`: OpenAPI 3.1, JSON Schemas, DDL PG16+RLS, MEI 5.1 golden, vectores de paridad)
    - `music-mei-engine` (`engine/**`: motor musical determinístico en Python, 9 generadores, Viterbi, I1–I15, emisor MEI 5.1, F7)
    - `backend-ai` (`backend/**`: FastAPI, RLS PostgreSQL, Gateway ADR-16 Gemini→Ollama→L2, Gestor Ollama H7, OWASP, auth PBKDF2-SHA256)
    - `frontend-ux` (`frontend/**`: React 19 + Vite PWA, AudioWorklet, Verovio 6.4.1, Stage Mode, Editor CRUD, Consola Admin)
    - `infra-sec` (`infra/**`, `docker-compose.yml`, `Makefile`, commits secuenciales y `secret_scan.sh`)
    - `qa-verifier` (`tests/**`: auditoría adversarial independiente, RLS 404, OWASP LLM01/API2/API3/API4, Verovio I13–I15, E2E Chrome)
    - `docs-hitl` (`entrega2/**`, `README.md`: bitácora HITL, documentación pública y armado del expediente PDF)

---

## 1. Decisiones Human-in-the-Loop (H1–H15)

Cada decisión humana se registró en tiempo real en cuatro compuertas HITL antes de congelar contratos, antes de desplegar y durante la prueba real del producto sobre el entorno levantado en `http://localhost:8080`.

| ID | Fecha/Hora (ART) | Compuerta | Decisión / Aporte Humano (Gonzalo Ramos) | Efecto Verificable en Código y Commits |
|---|---|---|---|---|
| **H1** | 2026-12-02 13:56 | Gate #1 | Desplegar primero en **Docker Compose local** durante todo el desarrollo y QA adversarial, y volver antes de la entrega final para ejecutar el despliegue público HTTPS en PaaS (Gate #4). | Stack reproducible de 5 servicios (`postgres`, `api`, `worker`, `caddy`, `ollama`) en `docker-compose.yml` (`da96030`, `41a2870`). |
| **H2** | 2026-12-02 13:56 | Gate #1 (**ADR-16**) | Pivotear el proveedor cloud respecto de Entrega 1 (de Anthropic Claude a **Google Gemini**) y diseñar un **Panel de Configuración en vivo** que permita alternar entre **Modo Full Local (Ollama)** —cero egreso de datos y costo `$0.00`— y **Modo Híbrido** (`Gemini primario → Gemini fallback → Ollama local → Plantilla L2`). | `contracts/schemas/ai_config.v1.json` (`ff8b73b`), `backend/app/ai/router.py` (`ac2883b`), `frontend/src/features/admin/AdminConsoleView.tsx` (`6bba792`), verificado en `tests/test_ai_fallback_chain.py` (`0593242`). |
| **H3** | 2026-12-02 13:56 | Gate #1 | Crear un repositorio público limpio `GonzaloRamos/music-gym` separado de `entrega1/`, con **commits progresivos reales por hito** (nunca un commit único). | 11+ commits cronológicos verificables en `git log` desde `da96030` hasta `0be8195` (y siguientes). |
| **H4** | 2026-12-02 13:56 | Gate #1 (**ADR-15**) | Reemplazar el motor Rust→WASM (ADR-10 de Entrega 1, inviable en el host local sin `cargo`/`rustc`) por un **motor canónico en Python** (`engine/`) + **espejo liviano en TypeScript** (`frontend/`) validados contra vectores dorados compartidos (`contracts/golden/engine_vectors.json`). | `engine/music_engine/**` (`ae44b87`, 348 tests) y espejo TS (`6bba792`) con paridad 100 % en tempo, ergonomía de trastes, rescaling e invariantes. |
| **H5** | 2026-12-02 13:56 | Gate #1 | Alcance vertical completo para Entrega 2: Músico (Inicio + Atril Verovio 6.4.1 + AudioWorklet/sintetizador + Editor + Progreso/Teoría) + Panel Docente (semáforo de salud, sin detalle de dolor) + Consola Admin IA/FinOps/Auditoría. | Implementado de punta a punta en `backend/` (`ac2883b`) y `frontend/` (`6bba792`). |
| **H6** | 2026-12-02 13:56 | Gate #1 | Ratificación pedagógica y de catálogo: autoevaluación `Limpio=0,95 / Casi=0,85 / Sucio=0,60`, progresión `+3 % / −5 %`, tope `+10 %/semana`, reglas de dolor `≥3/10` y `≥7/10` (2 eventos en 7 días congelan progresión), conservar `bajo-fundamentos-30` en el catálogo de 8 rutinas, y realizar prueba con usuario real a cargo de Gonzalo. | Reglas implementadas en `engine/music_engine/progression.py` e `invariants.py` (`ae44b87`) y semillas en `backend/app/db/seed_data.py` (`ac2883b`). |
| **H7** | 2026-12-02 14:03 | Gate #1b | Elegir el SLM liviano `qwen2.5:1.5b` (0,92 GB, apto para CPU sin GPU) y agregar un **Gestor de Modelos Locales (Ollama) dentro de la UI de Administración**: listar modelos instalados + catálogo curado con etiquetas de RAM, activar modelo y descargar bajo demanda con progreso SSE y lista blanca estricta OWASP. | `GET /v1/admin/ollama/models` y `POST /v1/admin/ollama/pull` con regex allowlist `^[a-z0-9._-]+(:[a-z0-9._-]+)?$` y lock de descarga única (`ff8b73b`, `ac2883b`, `6bba792`). |
| **H8** | 2026-12-02 19:06 | Gate #3 *(Usuario real)* | **Cita textual:** *«El modo demo esta bien, pero no parece un producto final sino, exactamente eso una demo. Prefiero que tenga panel de login con contraseña / usuario y que cada usuario ya me cargue el perfil correspondiente.»* | Se eliminó el auto-login y la barra de cambio de personas; se creó `LoginView.tsx` con **Iniciar sesión**, **Crear cuenta** (`POST /v1/auth/register`) y **Cerrar sesión**. En backend: contraseñas obligatorias con **PBKDF2-SHA256** (100.000 iteraciones + sal aleatoria + `hmac.compare_digest`), respuesta uniforme `401` anti-enumeración y cierre de `GET /v1/auth/personas` solo a `platform_admin` (mitigando **OWASP API2**). Commit `06abbef`, verificado en `0be8195`. |
| **H9** | 2026-12-02 19:06 | Gate #3 *(Usuario real)* | **Cita textual:** *«También hay mucho texto de "esto es deterministico", "esto es IA": en un producto final no vas a tener ese tipo de aclaracion.»* | Se limpió toda la jerga interna de ingeniería (`determinístico`, `ADR-16`, `I1–I15`, `F7`, `Plantilla L2`, `PostgreSQL RLS`, carteles de `Ley 25.326`) en 11 pantallas de usuario final manteniendo el 100 % de las invariantes y garantías en código. Se agregó prueba automática anti-jerga en Vitest y en E2E Chrome. Commit `06abbef`, verificado en `0be8195`. |
| **H10** | 2026-12-02 19:09 | Gate #3 *(Usuario real)* | **Cita textual:** *«Necesito tambien alguna mana de poder editar y agregar rounds a las rutinas»* | Se implementó **CRUD completo de rounds** (`add_round`, `edit_round`, `remove_round`) en `engine/music_engine/rescaler.py`, endpoint `POST /v1/routines/{id}:remix` y panel inline en `EditorRemixView.tsx` con regeneración automática de MEI 5.1, protección de round bloqueado/último por fase (`422`) y «Deshacer». Commit `06abbef`, verificado en `0be8195`. |
| **H11** | 2026-12-02 19:34 | Gate #3b *(Usuario real)* | **Cita textual:** *«Tiene que ser mas user friendly la cuestión de seleccionar una practica e ir al atril. En este momento el scroll lo hace tedioso.»* | Rediseño ergonómico de `HomeView.tsx`, `AtrilPlayerView.tsx` y `EditorRemixView.tsx`: cabecera compacta above-the-fold con selector rápido + «Ir al Atril», filtros de duración (`Todas`, `≤20 min`, `30 min`, `60 min`), grilla de rutinas con botón directo **«Tocar en Atril»** en 1 clic y selector de rutina in-place dentro del Atril y del Editor (Heurísticas de Nielsen #7 Eficiencia y #8 Diseño minimalista). Commit `c1f39a2`, verificado en `4e42e41`. |
| **H12** | 2026-12-02 20:34 | Gate #3c *(Usuario real)* | **Cita textual:** *«Se puede configurar la api key desde la interfaz de manera segura sin entrar al servidor?»* | Bóveda **write-only cifrada con AES-256-GCM** en PostgreSQL (`ai_provider_secret`, clave derivada por HKDF-SHA256 desde `APP_SECRETS_KEY`, nonce aleatorio de 12 bytes `v1:...`), resolución en caliente (`ui_encrypted → env → none`) sin reiniciar `api`/`worker`, envío exclusivo por cabecera `x-goog-api-key` (nunca `?key=`), pista enmascarada `AIza…XXXX`, prueba en vivo `:test`, revocación `DELETE`, registro en `audit_log` SHA-256 y cero lectura/fuga verificada en PG, API, telemetría y logs (OWASP API3). Commit `6866f06`, verificado en `tests/test_secret_vault_h12.py`. |
| **H13** | 2026-12-03 10:36 | Gate #3d *(Usuario real)* | **Cita textual:** *«Hace una landing-page que muestre un poco el proyecto. Deja a la vista facil el login.»* | Se rediseñó `LoginView.tsx` y `global.css` como **Landing Page ejecutiva + Login siempre visible above-the-fold**: barra superior fija (`Cómo funciona`, `Para músicos`, `Para docentes`, «Ingresar» / «Crear cuenta»), hero dividido con propuesta de valor + tarjeta editorial de práctica (`Calor/Núcleo/Calma`, `70 → 84 → 100 BPM`, mini TAB SVG) a la izquierda y formulario `#login-card` visible sin scroll (`y < 750`) a la derecha, seguido de showcase conciso y pie minimalista, manteniendo cero jerga técnica H9. Commit `4d53123`, verificado en E2E Chrome (`01-login.png`, `00-landing-full.png`). |
| **H14** | 2026-12-03 11:15 | Gate #3e *(Usuario real — bug silencioso)* | **Cita textual:** *«Las visuales del atril, especificamente de las partituras, estan rotas. No se ve: compas, bpm, las figuras ritmicas en las notas, las cabeceras de las notas.»* | **Fallo silencioso crítico interceptado por el humano:** las 440 pruebas automatizadas pasaban en verde (validaban SVG crudo de Verovio, remoción de `<script>` y `width > 0`), pero `DOMPurify 3.2.4` tenía `'xlink:href'` en `FORBID_ATTR` y omitía `ADD_TAGS: ['use']`, eliminando silenciosamente TODOS los glifos musicales SMuFL `<use xlink:href="#..."/>` (clave de Sol, compás `4/4`, cabezas de nota, tresillos, púas); además el BPM inicial quedaba congelado en `60` en lugar de la etapa 1 (`66 BPM`). Corregido en `sanitizeSvg.ts` con `ADD_TAGS: ['use']` + hook estricto `uponSanitizeAttribute` que permite **únicamente** referencias internas `^#[A-Za-z0-9_.:-]+$` en `<use>` (manteniendo defensa XSS intacta), incremento de caché IndexedDB (`:v6.4.1-glyphs-v2`), cabecera grabada `♩ = BPM · Compás 4/4`, sincronización de BPM inicial y test de regresión DOM de glifos SMuFL. Commit `5b5079d`. |
| **H15** | 2026-12-03 11:15 | Gate #3e *(Usuario real — UX)* | **Cita textual:** *«Además, quiero que la pantalla sea autocontenida, los controles de las sesión estan abajo y tengo que scrollear. La partitura/tab tiene que ser el centro y los controles anexos»* | Rediseño del Atril a una grilla autocontenida `100dvh` sin scroll (`scrollHeight <= 910` en `1440×900`): se oculta el `NavShell` global al ingresar al Atril, la partitura + tablatura ocupa el centro (~75 % del área), un riel lateral compacto (`295px`) muestra temporizador/BPM/escalera/velocidad y el dock inferior fijo mantiene siempre visibles los controles (`Iniciar`, `Repetir etapa`, `Siguiente round`, `Siento molestia`, `Finalizar`). Commit `5b5079d`, verificado en `03-atril-player.png` y `04-atril-stage-mode.png`. |

---

## 2. Desvíos Arquitectónicos Documentados (Entrega 1 → Entrega 2)

1. **ADR-15 · Motor musical canónico en Python + espejo liviano en TypeScript (reemplaza temporalmente ADR-10 Rust/WASM en Etapa 0):**
   - *Motivo:* La auditoría de entorno detectó ausencia de toolchain Rust (`cargo`/`rustc`) en el host de desarrollo y priorizó velocidad de entrega verificable en Etapa 0 sin sacrificar determinismo.
   - *Garantía de paridad:* Tanto `engine/music_engine` (Python 3.12 en contenedor) como `frontend/src/engine/` (TypeScript) validan contra el mismo archivo `contracts/golden/engine_vectors.json` (tempo, ergonomía de trastes, progresión y rescaling). El paquete Python permanece desacoplado de FastAPI para permitir su futura compilación a WASM en Etapa 1 sin tocar contratos HTTP.
2. **ADR-16 · Gateway multi-modo con conmutación en vivo (Full Local Ollama vs. Híbrido Gemini) y Gestor de Modelos H7:**
   - *Motivo:* Decisión humana **H2** y **H7**. Permite operar 100 % sin nube (`full_local`, `data_egress=false`, costo `$0.00`) o con cascada resiliente `gemini-2.5-flash → gemini-2.5-flash-lite → ollama:qwen2.5:1.5b → deterministic:l2-template`, además de administrar y descargar SLMs desde la UI sin acceso SSH.

---

## 3. Fallos Críticos Interceptados y Resiliencia Operativa en Co-Work

La auditoría adversarial en vivo (`qa-verifier`) y las pruebas de usuario real detectaron problemas concretos que hubieran comprometido producción si se hubiera aceptado el primer código generado por IA sin revisión:

1. **Tormenta de requests en el arranque del frontend (`#31`, commit `4676bf2`):**
   - *Fallo silencioso:* `refreshOutboxCount` en `frontend/src/offline/useOnlineStatus.ts` no estaba memoizada con `useCallback`, lo que invalidaba en cada render el `useEffect` de bootstrap en `AppContext.tsx` y disparaba un bucle infinito de llamadas HTTP al backend.
   - *Corrección:* Memoización estricta + guarda de montaje único + test de regresión en `frontend/src/__tests__/apiAndOffline.test.ts`.
2. **Condición de carrera `403 Forbidden` al cambiar de rol (`#34`, commit `9df02f9`):**
   - *Fallo de concurrencia:* Al alternar desde una vista privilegiada hacia otra de menor privilegio, efectos pendientes de hidratación disparaban consultas a `/v1/admin/*` o `/v1/teachers/*` con el token anterior/siguiente produciendo errores `403` en consola.
   - *Corrección:* Cancelación/guarda de rol activo en `App.tsx`, `AdminConsoleView.tsx`, `TeacherPanelView.tsx` y `AppContext.tsx`, logrando **0 errores de consola y 0 requests fallidos** en E2E Chrome.
3. **Brecha real de autenticación OWASP API2 detectada por el humano (`H8`, commit `06abbef`):**
   - *Hallazgo:* El flujo inicial de demo con auto-login y endpoint público `/v1/auth/personas` facilitaba la demostración pero violaba el principio de autenticación robusta en producción.
   - *Corrección:* Autenticación obligatoria por contraseña con PBKDF2-SHA256, comparación en tiempo constante (`hmac.compare_digest`), mensaje `401` uniforme anti-enumeración y restricción de `/v1/auth/personas` a `platform_admin`.
4. **Bug silencioso de sanitización SVG que borró la notación musical pese a 440 tests en verde (`H14`, commit `5b5079d`):**
   - *Fallo silencioso:* Tanto el test de Verovio (sobre SVG crudo) como el de DOMPurify (bloqueo de `<script>`) y el E2E (`<svg>` con `width > 0`) estaban en verde, pero al abrir el Atril como músico real, Gonzalo detectó que faltaban clave, compás `4/4`, cabezas de nota, figuras rítmicas y BPM. La causa raíz era `DOMPurify 3.2.4` borrando `<use xlink:href="#..."/>` (todos los glifos SMuFL de Verovio 6.4.1) junto con un BPM inicial desincronizado (`60` frente a `66 BPM`).
   - *Corrección:* `ADD_TAGS: ['use']` + hook `uponSanitizeAttribute` que solo autoriza fragmentos locales `^#[A-Za-z0-9_.:-]+$` en `<use>` (bloqueando `javascript:`, `data:` y URLs externas), bust de caché IndexedDB (`:v6.4.1-glyphs-v2`), sincronización de BPM desde `passes[0]` y nueva aserción E2E/unitaria que exige `>= 10` glifos `<use>` válidos vinculados a `<defs>`.
5. **Resiliencia operativa del enjambre (16:07 ART):**
   - *Incidente:* Durante la ejecución de QA, cuotas de modelos de terceros asignados a algunos agentes auxiliares se agotaron.
   - *Resolución:* El coordinador migró dinámicamente los agentes afectados a modelos Gemini sin perder contexto ni código, completando la fase de QA con **0 defectos abiertos**.

---

## 4. Historial Progresivo de Commits (Evidencia Verificable en Git)

| # | Commit SHA | Fecha / Hora (ART) | Mensaje de Commit | Alcance |
|---|---|---|---|---|
| 1 | `da96030` | 2026-12-02 14:24 | `chore: initialize repository structure, gitignore, env template, and Stage 0 infra baseline` | `infra/`, `docker-compose.yml`, `Makefile`, `.env.example` |
| 2 | `ff8b73b` | 2026-12-02 14:35 | `feat(contracts): freeze OpenAPI 3.1, JSON schemas, PostgreSQL RLS DDL, and MEI 5.1 golden vectors` | `contracts/` |
| 3 | `ae44b87` | 2026-12-02 14:56 | `feat(engine): implement deterministic music theory, 9 generators, Viterbi fingering, I1-I15 solver, MEI 5.1 emitter, and F7 theory solver` | `engine/` (342→348 tests) |
| 4 | `6bba792` | 2026-12-02 14:57 | `feat(frontend): build React PWA, AudioWorklet synth, Verovio 6.4.1 MEI/TAB player, and ADR-16/H7 AI Config console` | `frontend/` |
| 5 | `ac2883b` | 2026-12-02 15:04 | `feat(backend): implement FastAPI monolith, PG16 RLS, ADR-16 Gemini->Ollama->L2 gateway, H7 Ollama manager, and OWASP controls` | `backend/` |
| 6 | `41a2870` | 2026-12-02 15:11 | `chore(infra): add dockerignore filters, scoped Swagger CSP, and optional Compose ollama profile` | `infra/`, `docker-compose.yml`, `Makefile` |
| 7 | `4676bf2` | 2026-12-02 15:22 | `fix(frontend): memoize refreshOutboxCount and guard mount bootstrap against loop` | `frontend/` (Bug #31) |
| 8 | `9df02f9` | 2026-12-02 15:26 | `fix(frontend): prevent unauthorized 403 race during persona view switch` | `frontend/` (Bug #34) |
| 9 | `0593242` | 2026-12-02 16:08 | `test(qa): add live RLS 404, OWASP LLM01, ADR-16/H7 fallback, MEI/Verovio, and Playwright E2E suites` | `tests/` + evidencia empírica |
| 10 | `06abbef` | 2026-12-02 19:20 | `feat(hitl): add password login/register, strip technical jargon, and add round CRUD editor` | `engine/`, `backend/`, `frontend/` (H8, H9, H10) |
| 11 | `0be8195` | 2026-12-02 19:28 | `test(hitl): verify H8 password auth/API2, H9 clean copy, and H10 round CRUD with fresh E2E screenshots` | `tests/` (26/26 live PASS) |
| 12 | `c1f39a2` | 2026-12-02 19:39 | `feat(hitl): compact above-the-fold Home practice launch and in-place Atril routine switcher (H11)` | `frontend/` (18/18 Vitest PASS) |
| 13 | `4e42e41` | 2026-12-02 19:41 | `test(hitl): verify H11 above-the-fold practice launch and refresh Home/Atril screenshots` | `tests/` + capturas frescas |
| 14 | `79ea605` | 2026-12-02 19:44 | `docs(entrega2): add verified HITL bitácora (H1-H11), README, and Entrega 2 PDF draft` | `README.md`, `entrega2/` |
| 15 | `6866f06` | 2026-12-02 20:44 | `feat(hitl): add AES-256-GCM write-only Gemini API key vault in Admin console (H12)` | `.env.example`, `docker-compose.yml`, `backend/`, `frontend/` |
| 16 | `1b09f82` | 2026-12-02 20:48 | `docs(hitl): add H12 encrypted Gemini vault OWASP proof, bitácora, and refreshed PDF` | `tests/`, `entrega2/`, `README.md` |
| 17 | `4d53123` | 2026-12-03 10:40 | `feat(hitl): add executive landing page with always-visible above-the-fold login (H13)` | `frontend/` (19/19 Vitest PASS) |
| 18 | `8c275c7` | 2026-12-03 10:43 | `docs(hitl): verify H13 executive landing page with E2E screenshots, bitácora, and refreshed PDF` | `tests/`, `entrega2/`, `README.md` |
| 19 | `5b5079d` | 2026-12-03 11:23 | `fix(hitl): restore Verovio SMuFL glyphs in DOMPurify sanitizer and redesign zero-scroll score-centered Atril (H14/H15)` | `frontend/` (19/19 Vitest PASS) |
| 20+ | *(en curso)* | 2026-12-03 11:28+ | Evidencia H14/H15 (`tests/`, `entrega2/`, `README.md`) y despliegue público HTTPS Gate #4 | `tests/`, `entrega2/`, `README.md` |
