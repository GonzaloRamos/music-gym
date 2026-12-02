# Music Gym — Deterministic Engine ABI & Cross-Layer Contract (`music_engine`)

> Authoritative interface contract for `music-mei-engine` (`engine/`), `backend-ai` (`backend/`), `frontend-ux` (`frontend/`), and `qa-verifier` (`tests/`).
> **ADR-15**: Canonical engine in pure Python (`engine/music_engine/`, installable via `pip install -e ./engine`) + lightweight TypeScript mirror (`frontend/src/engine/`) validated against `contracts/golden/engine_vectors.json`.

---

## 1. Python Package Layout & Public Exports (`music_engine`)

Installable package root: `engine/pyproject.toml` with package name `music_engine`, version `"1.0.0"`.

```python
from music_engine import (
    ENGINE_VERSION,                 # "1.0.0"
    # Models (Pydantic v2, extra="forbid")
    InstrumentSpec,
    TechnicalProfileSpec,
    ExerciseTemplateSpec,
    RoutineSpec,
    RoundSpec,
    ResolvedRoutine,                # {dsl, manifest, mei_xml, content_hash, violations, coverage_debt}
    InvariantViolation,             # {code, path, message}
    ProgressionInput,
    ProgressionOutput,              # {next_bpm_target, next_clean_nps, rule, explanation, pain_restricted, progression_frozen, semaphore, medical_advisory}
    TheoryAnswer,                   # {consulta, answer, answer_text_cde, answer_text_doremi}
    # Core Functions
    list_catalog_templates,         # () -> list[ExerciseTemplateSpec]
    list_preset_routines,           # (profile: TechnicalProfileSpec) -> list[dict]  (8 presets)
    build_template_routine,         # (constraints: dict, profile: TechnicalProfileSpec, slug: str | None = None) -> ResolvedRoutine  (L2 fallback)
    resolve_plan_v1,                # (plan: dict, candidates_by_handle: dict[str, ExerciseTemplateSpec], profile: TechnicalProfileSpec, base_routine: RoutineSpec | None = None) -> ResolvedRoutine
    apply_remix,                    # (routine: RoutineSpec, remix_req: dict, profile: TechnicalProfileSpec, catalog_by_id: dict) -> ResolvedRoutine
    validate_invariants,            # (routine: RoutineSpec, manifest: dict, mei_xml: str, profile: TechnicalProfileSpec) -> list[InvariantViolation]
    validate_mei_xml,               # (mei_xml: str, manifest: dict | None = None) -> list[InvariantViolation]  (I13, I14, I15)
    compute_mei_content_hash,       # (mei_xml: str) -> str  ("sha256:...")
    # Math & Fretboard Primitives (tested directly against engine_vectors.json)
    bpm_from_nps,                   # (clean_nps: float, stage_ratio: float, subdiv: int) -> int
    nps_from_bpm,                   # (bpm: int, subdiv: int) -> float
    note_duration_ms,               # (bpm: int, subdiv: int) -> float
    fret_position_mm,               # (scale_mm: float, fret: int) -> float
    fret_span_mm,                   # (scale_mm: float, fret_a: int, fret_b: int) -> float
    viterbi_finger,                 # (pitches_midi: list[int], tuning: dict[int, int], scale_mm: int = 648, frets: int = 22, max_span_mm: float = 110.0, preferred_fret: int = 5, allow_open: bool = False) -> tuple[list[tuple[int, int]], float]
    rescale_phase_durations,        # (rounds: list[dict], phase_budget_s: int) -> tuple[list[int], float, list[str]]
    quantize_block_cycles,          # (block_duration_s: float, countin_s: float, notes_per_cycle: int, bpm: int, subdiv: int) -> dict
    # Progression & Health Guardrail
    compute_progression,            # (inp: ProgressionInput) -> ProgressionOutput
    # F7 Theory Engine + Deterministic Fallback Parser
    solve_theory_query,             # (consulta: dict) -> TheoryAnswer
    parse_theory_question_deterministic,  # (question: str) -> dict  (consulta.v1)
    generate_f7_synthetic_dataset,  # (n: int = 200, seed: int = 42) -> list[dict]
    # Security / Pre-LLM Input Sanitizer (OWASP LLM01 / LLM02)
    sanitize_user_prompt,           # (raw: str, max_len: int = 600) -> dict  ({sanitized, pain_detected, extracted_minutes, extracted_bpm_goal, extracted_tuning, pii_redacted})
    verify_numeric_grounding,       # (text: str, allowed_numbers: set[float | int]) -> bool  (F3 coaching guardrail)
)
```

---

## 2. Exact Mathematical & Algorithmic Definitions (Zero-Drift Parity)

### 2.1 Tempo & NPS
- `bpm_from_nps(clean_nps, stage_ratio, subdiv) = round(clean_nps * stage_ratio * 60.0 / subdiv)`
- `nps_from_bpm(bpm, subdiv) = round(bpm * subdiv / 60.0, 4)`
- `note_duration_ms(bpm, subdiv) = round(60000.0 / (bpm * subdiv), 3)`
- **4 Canonical Tempo Profiles** (all satisfy I4 `ratio(k+1)/ratio(k) <= 1.20` and overspeed `<= 1.05`, `<= 25%` of round):
  - `"steady"`: ratios `[0.60]` (WU) or `[0.55]` (CD), split `[1.00]`, label `["Continuo"]`
  - `"conservative"`: ratios `[0.60, 0.70, 0.80]`, split `[0.40, 0.35, 0.25]`, labels `["Lento", "A tempo", "Rápido"]`
  - `"standard"`: ratios `[0.70, 0.84, 1.00]`, split `[0.40, 0.35, 0.25]`, labels `["Lento", "A tempo", "Rápido"]`
  - `"challenge"`: ratios `[0.75, 0.90, 1.05]`, split `[0.40, 0.35, 0.25]`, labels `["Lento", "A tempo", "Rápido"]`

### 2.2 Fret Geometry & Tuning Convention
- MEI string `course` is **1-indexed from highest-pitched string to lowest-pitched string**:
  - `guitar_6` `E_standard`: `{1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40}` (`open_midi = [40, 45, 50, 55, 59, 64]`, `scale_mm = 648`, `frets = 22`)
  - `guitar_6` `Eb_standard`: `{1: 63, 2: 58, 3: 54, 4: 49, 5: 44, 6: 39}`
  - `guitar_6` `D_standard`: `{1: 62, 2: 57, 3: 53, 4: 48, 5: 43, 6: 38}`
  - `guitar_6` `drop_D`: `{1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 38}`
  - `bass_4` `bass_4_standard`: `{1: 43, 2: 38, 3: 33, 4: 28}` (`open_midi = [28, 33, 38, 43]`, `scale_mm = 864`, `frets = 22`)
- `fret_position_mm(L, n) = L * (1.0 - 2.0 ** (-n / 12.0))`
- `fret_span_mm(L, a, b) = 0.0` if `min(a, b) == 0` else `round(L * (2.0 ** (-min(a, b) / 12.0) - 2.0 ** (-max(a, b) / 12.0)), 2)`
- Playability limits (I8): `beginner <= 100 mm`, `intermediate <= 110 mm`, `advanced <= 125 mm`, and `|fret_b - fret_a| <= 6` (ignoring open strings `fret == 0`).

### 2.3 Canonical Sayegh-Inspired Viterbi Fingering (`O(n * k^2)`)
- Candidates for pitch `p`: all `(course, p - tuning[course])` with `0 <= fret <= frets`, iterated `course` descending (`6..1` or `4..1`).
- Anchor center: `anchor = preferred_fret + 1.5` (centers the 4-fret hand box `[preferred_fret .. preferred_fret+3]`).
- Emission cost:
  - `f == 0`: `0.2` if `allow_open` else `4.0`
  - `f > 0`: `1.5 * abs(f - anchor) + 0.1 * max(0, f - 15)`
- Transition cost `(c1, f1) -> (c2, f2)`:
  - `string_cost = 1.0 * abs(c2 - c1)`
  - `fret_diff = 0` if `(f1 == 0 or f2 == 0)` else `abs(f2 - f1)`
  - `stretch_pen = 1000.0` if `(f1 > 0 and f2 > 0 and (fret_diff > 6 or fret_span_mm(scale_mm, f1, f2) > max_span_mm))` else `0.0`
  - `transition = string_cost + 0.5 * fret_diff + stretch_pen`
- Deterministic tie-breaking: lexicographically smallest `(course, fret)` tuple.

### 2.4 Duration Rescaling & Largest-Remainder Quantization
- Phase quotas: Warmup `0.22` (min `120s`, range `17%–27%`), Cooldown `0.10` (min `60s`, range `7%–15%`), Core = remainder (`68%`).
- Given rounds `[(id, d_i, m_i, priority, locked)]` and `phase_budget_s = B`:
  1. While `sum(m_i) > B`: drop lowest-priority (highest `priority` number) unlocked round and append its `id` to `coverage_debt`.
  2. Compute `lambda = (B - sum(m_i)) / (sum(d_i) - sum(m_i))` (0.0 if denominator == 0).
  3. Raw `r_i = m_i + (d_i - m_i) * lambda`. Floor each `r_i`, then add `+1s` to the `B - sum(floor(r_i))` indices with largest fractional parts `(r_i - floor(r_i))` (tie-break by smallest index).
- Cycle quantization per stage block:
  - `cycle_s = notes_per_cycle * (60.0 / (bpm * subdiv))`
  - `passes = max(1, floor((block_duration_s - countin_s) / cycle_s))`
  - `actual_s = countin_s + passes * cycle_s`, `remainder_s = block_duration_s - actual_s`.

### 2.5 Progression & Ley 25.326 Health Guardrail
- Self-assessment mapping (H6): `{"clean": 0.95, "almost": 0.85, "dirty": 0.60}`.
- Precedence order:
  1. `pain_score >= 7`: `next_bpm = current_bpm`, `rule = "PAIN_SEVERE_MEDICAL_ADVISORY"`, `pain_restricted = True`, `progression_frozen = True`, `semaphore = "red"`, `medical_advisory = True`.
  2. `pain_score >= 3` and `pain_events_7d >= 2`: `next_bpm = current_bpm`, `rule = "PAIN_FREEZE_2_EVENTS_7D"`, `pain_restricted = True`, `progression_frozen = True`, `semaphore = "red"`, `medical_advisory = True`.
  3. `pain_score >= 3`: `next_bpm = current_bpm`, `rule = "PAIN_GUARDRAIL_STRIP_HIGH_INTENSITY"`, `pain_restricted = True`, `progression_frozen = False`, `semaphore = "amber"`, `medical_advisory = False`.
  4. `recent_scores[-1] < 0.60`: `next_bpm = max(30, round(current_bpm * 0.95))`, `rule = "DECREASE_5PCT_SINGLE_BELOW_60"`.
  5. `len(recent_scores) >= 2` and both `< 0.80`: `next_bpm = max(30, round(current_bpm * 0.95))`, `rule = "DECREASE_5PCT_CONSECUTIVE_BELOW_80"`.
  6. `len(recent_scores) >= 2` and both `>= 0.90` and `slow_stage_score >= 0.95`:
     - `raw_up = max(round(current_bpm * 1.03), current_bpm + 2)`
     - `weekly_cap = round(week_start_bpm * 1.10)`
     - If `raw_up > weekly_cap`: `next_bpm = min(300, weekly_cap)`, `rule = "INCREASE_CAPPED_10PCT_WEEKLY"`.
     - Else if `round(current_bpm * 1.03) < current_bpm + 2`: `next_bpm = min(300, current_bpm + 2)`, `rule = "INCREASE_MIN_2BPM"`.
     - Else: `next_bpm = min(300, raw_up)`, `rule = "INCREASE_3PCT"`.
  7. Otherwise: `next_bpm = current_bpm`, `rule = "HOLD_ACCURACY_BAND"`.

---

## 3. Canonical 8 Generators & 8 Preset Routines (IP-Clean)

### Generators (`template_id@version`)
| Template | Technique | Phase Default | Primary Hand | High Load |
|---|---|---|---|---|
| `repeated-notes@1` | `alt_picking` / `subdiv_switch` | `warmup` | `right` | `false` |
| `perm-1234@1` | `chromatic` | `warmup` / `core` | `left` | `false` |
| `scale-3nps@1` | `scales_3nps` | `core` | `both` | `true` |
| `interval-seq@1` | `intervals` | `core` | `both` | `false` |
| `string-skip@1` | `string_skipping` | `core` | `right` | `true` |
| `sweep-triad@1` | `sweep` | `core` | `right` | `true` |
| `legato-cell@1` | `legato` | `core` | `left` | `true` |
| `arp-chords@1` | `chord_arpeggio` | `cooldown` | `both` | `false` |
| `bass-simandl@1` | `bass_fundamentals` | `warmup` / `core` / `cooldown` | `both` | `false` |

### 8 Preset Routines (Seeded per tenant, H6 keeps `bajo-fundamentos-30`)
1. `tecnica-total-60` (60 min, intermediate, guitar_6)
2. `express-15` (15 min, beginner+, guitar_6)
3. `express-20-pua` (20 min, beginner+, guitar_6)
4. `legato-lab-30` (30 min, intermediate, guitar_6)
5. `sweep-ladder-30` (30 min, advanced, guitar_6)
6. `saltos-30` (30 min, intermediate, guitar_6)
7. `bajo-fundamentos-30` (30 min, beginner-intermediate, `bass_4` `bass_4_standard` 864mm)
8. `descarga-30` (30 min, all levels, guitar_6, `conservative` 60/70/80 deload)

---

## 4. Canonical MEI 5.1 Serialization & Hashing (ADR-13, I13–I15)

- Root: `<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.1">`
- Structure: `<meiHead>` (`<altId type="content_hash">`, `<fileDesc>`, `<encodingDesc><appInfo><application version="1.0.0"><name>mgym-engine</name></application></appInfo></encodingDesc>`) + `<music><body><mdiv type="phase"><mdiv type="round" attacca="true"><score>...</score></mdiv></mdiv></body></music>`.
- Single-source notation: Staff 1 (`clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"` for guitar; `clef.shape="F" clef.line="4" clef.dis="8" clef.dis.place="below"` for bass) carries `@pname`, sounding `@oct`, `@accid`/`@accid.ges`, `@tab.course`, `@tab.fret`, `@artic`. Staff 2 (`notationtype="tab.guitar"`, `<tuning>`) carries derived `<tabGrp><note xml:id="{nid}t" tab.course="..." tab.fret="..."/></tabGrp>`.
- Tempo ladder encoded ONLY in `<expansion plist="#r01-t1 #r01-ex ..."/>` referencing `<section xml:id="r01-t1"><scoreDef midi.bpm="..."/></section>`. Visible text in `<dir staff="1" tstamp="1" place="above">`.
- **Canonical Hash (`compute_mei_content_hash`)**:
  1. Normalize string to Unicode NFC (`unicodedata.normalize("NFC", xml)`).
  2. Replace inner text of `<altId type="content_hash">...</altId>` with empty string `<altId type="content_hash"></altId>`.
  3. Compute `"sha256:" + hashlib.sha256(normalized_empty.encode("utf-8")).hexdigest()`.
  4. Re-insert digest into `<altId type="content_hash">sha256:...</altId>`.
- **Security (I15)**: Reject ANY XML containing `<!DOCTYPE`, `<!ENTITY`, `<svg`, `<fig`, `<graphic`, or `<symbolTable`.

---

## 5. TypeScript Frontend Mirror Contract (`frontend/src/engine/`)

`frontend/src/engine/` MUST implement and unit-test against `contracts/golden/engine_vectors.json`:
1. `cursorLookup(passes, notes, tAudibleS, manualFactor)` -> `{ passIndex, stageLabel, bpm, qstamp, activeNoteId, activeTabNoteId }`
   - Scales effective timeline by `effectiveT = tAudibleS * manualFactor` (binary search over `passes` where `t0_s <= effectiveT < t1_s`; compute `q = (effectiveT - pass.t0_s) * pass.bpm / 60.0`; select latest note with `note.qstamp <= q`).
   - Manual tempo changes NEVER re-render Verovio SVG — they only change `manualFactor`!
2. `bpmFromNps(cleanNps, stageRatio, subdiv)` & `noteDurationMs(bpm, subdiv)`.
3. `fretSpanMm(scaleMm, fretA, fretB)`.
4. `rescalePhaseDurations(rounds, phaseBudgetS)` (offline remix preview parity).
5. `computeProgressionPreview(input)` (instant post-session feedback even offline in L3!).

---

## 6. Cross-Service Stage 0 Operational Conventions

- **Ports**: Host Caddy `:8080` (`/` SPA, `/v1/*`, `/docs`, `/openapi.json`, `/healthz`, `/readyz` -> `api:8000`); Vite dev `:5173`; Host Ollama `http://host.docker.internal:11434`.
- **PostgreSQL RLS Worker Claim Pattern**:
  - Worker claims `ai_job` via `SELECT ... FROM ai_job WHERE status='queued' ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1` inside a TX with `set_config('app.role', 'platform_admin', true)`.
  - Worker then processes all business reads/writes inside a separate TX with `set_config('app.role', '', true)` and `set_config('app.tenant_id', str(job.tenant_id), true)` under role `mgym_app` (`NOBYPASSRLS`).
- **Curated Ollama Low-Resource Catalog (H7)**:
  1. `qwen2.5:1.5b` (DEFAULT, recommended, `1.0 GB` disk, `2.0 GB` RAM, badge `light`)
  2. `llama3.2:1b` (`1.3 GB`, `1.8 GB` RAM, badge `ultra-light`)
  3. `gemma3:1b` (`0.8 GB`, `1.5 GB` RAM, badge `ultra-light`)
  4. `llama3.2:3b` (`2.0 GB`, `3.2 GB` RAM, badge `medium`)
  5. `qwen2.5:3b` (`1.9 GB`, `3.2 GB` RAM, badge `medium`)
  6. `phi3:mini` (`2.2 GB`, `3.8 GB` RAM, badge `medium`)
  - Regex allowlist: `^[a-z0-9._-]+(:[a-z0-9._-]+)?$` + single-pull DB lock in `ai_runtime_config.ollama_pull_lock_model`.
- **Fallback Chain (ADR-16)**:
  - `execution_mode == "full_local"`: `[ollama:<active_ollama_model>, deterministic_l2]` (ZERO external cloud requests!).
  - `execution_mode == "hybrid_gemini"`: `[gemini:<primary>, gemini:<fallback>, ollama:<active_ollama_model>, deterministic_l2]`.
  - If `kill_switch_active == true` or `degradation_override == "L2"`: `[deterministic_l2]`.
  - If `degradation_override == "L1"` and `hybrid_gemini`: skips primary Gemini -> `[gemini:<fallback>, ollama:<active_ollama_model>, deterministic_l2]`.
