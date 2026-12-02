/**
 * Music Gym — Offline L3 / Standalone Golden Fallback Data
 * Exact alignment with contracts/db/schema_rls.sql, contracts/mei/golden-routine.mei,
 * and contracts/ENGINE_ABI.md curated 6-model Ollama catalog.
 * Used ONLY when network/backend is unreachable (PWA L3 offline mode).
 */

import type {
  AiRuntimeConfig,
  AuthUser,
  DemoPersona,
  OllamaModelInfo,
  ProgressSummary,
  RoutineDetail,
  RoutineManifest,
  RoutineSummary,
  TechnicalProfile,
} from '../types/api';

export const SEEDED_DEMO_PERSONAS: DemoPersona[] = [
  {
    user_id: '22222222-2222-4222-8222-222222222201',
    tenant_id: '11111111-1111-4111-8111-111111111101',
    tenant_name: 'Estudio Prof. Laura Méndez',
    email: 'lucia@musicgym.demo',
    display_name: 'Lucía Fernández',
    role: 'student',
    plan: 'teacher',
  },
  {
    user_id: '22222222-2222-4222-8222-222222222202',
    tenant_id: '11111111-1111-4111-8111-111111111101',
    tenant_name: 'Estudio Prof. Laura Méndez',
    email: 'laura@musicgym.demo',
    display_name: 'Prof. Laura Méndez',
    role: 'teacher',
    plan: 'teacher',
  },
  {
    user_id: '22222222-2222-4222-8222-222222222203',
    tenant_id: '11111111-1111-4111-8111-111111111102',
    tenant_name: 'Espacio Personal Tomás',
    email: 'tomas@musicgym.demo',
    display_name: 'Tomás Ríos',
    role: 'owner',
    plan: 'premium',
  },
  {
    user_id: '22222222-2222-4222-8222-222222222204',
    tenant_id: '11111111-1111-4111-8111-111111111100',
    tenant_name: 'Music Gym Plataforma',
    email: 'admin@musicgym.demo',
    display_name: 'Admin Gonzalo',
    role: 'platform_admin',
    plan: 'school',
  },
];

export const CURATED_OLLAMA_MODELS: OllamaModelInfo[] = [
  {
    name: 'qwen2.5:1.5b',
    installed: true,
    active: true,
    curated: true,
    recommended: true,
    size_gb: 1.0,
    ram_required_gb: 2.0,
    ram_badge: 'light',
    fits_host_ram: true,
    description: 'Recomendado por defecto: excelente JSON estructurado (plan.v1 / consulta.v1) en CPU.',
    digest: null,
    modified_at: null,
  },
  {
    name: 'llama3.2:1b',
    installed: false,
    active: false,
    curated: true,
    recommended: false,
    size_gb: 1.3,
    ram_required_gb: 1.8,
    ram_badge: 'ultra-light',
    fits_host_ram: true,
    description: 'Ultra liviano de Meta para latencia mínima en notebooks con poca RAM.',
    digest: null,
    modified_at: null,
  },
  {
    name: 'gemma3:1b',
    installed: false,
    active: false,
    curated: true,
    recommended: false,
    size_gb: 0.8,
    ram_required_gb: 1.5,
    ram_badge: 'ultra-light',
    fits_host_ram: true,
    description: 'Mínima huella de disco (0,8 GB) y memoria (1,5 GB), ideal para hardware modesto.',
    digest: null,
    modified_at: null,
  },
  {
    name: 'llama3.2:3b',
    installed: false,
    active: false,
    curated: true,
    recommended: false,
    size_gb: 2.0,
    ram_required_gb: 3.2,
    ram_badge: 'medium',
    fits_host_ram: true,
    description: 'Mayor comprensión de pedidos musicales en español rioplatense con 3B parámetros.',
    digest: null,
    modified_at: null,
  },
  {
    name: 'qwen2.5:3b',
    installed: false,
    active: false,
    curated: true,
    recommended: false,
    size_gb: 1.9,
    ram_required_gb: 3.2,
    ram_badge: 'medium',
    fits_host_ram: true,
    description: 'Alta fidelidad en esquemas estrictos y consultas teóricas F7 en modo Full Local.',
    digest: null,
    modified_at: null,
  },
  {
    name: 'phi3:mini',
    installed: false,
    active: false,
    curated: true,
    recommended: false,
    size_gb: 2.2,
    ram_required_gb: 3.8,
    ram_badge: 'medium',
    fits_host_ram: true,
    description: 'Modelo compacto de Microsoft orientado a razonamiento paso a paso.',
    digest: null,
    modified_at: null,
  },
];

export const DEFAULT_OFFLINE_USER: AuthUser = {
  ...SEEDED_DEMO_PERSONAS[0],
  locale: 'es-AR',
  note_naming: 'cde',
  ai_quota_used: 3,
  ai_quota_limit: 13,
};

export const DEFAULT_OFFLINE_PROFILE: TechnicalProfile = {
  instrument: 'guitar_6',
  tuning: 'E_standard',
  scale_mm: 648,
  frets: 22,
  level: 'intermediate',
  max_span_mm: 110,
  laterality: 'right',
  minutes_per_day: 30,
  weekly_goal_sessions: 3,
  clean_nps_by_technique: {
    alt_picking: 5.5,
    subdiv_switch: 5.0,
    scales_3nps: 5.2,
    intervals: 4.8,
    chromatic: 5.5,
    string_skipping: 4.5,
    sweep: 4.5,
    legato: 5.0,
    chord_arpeggio: 3.5,
    bass_fundamentals: 4.0,
  },
  pain_restricted: false,
  progression_frozen: false,
  pain_events_7d: 0,
  pain_share_consent: false,
};

export const GOLDEN_OFFLINE_MEI = `<?xml version="1.0" encoding="UTF-8"?>
<mei xmlns="http://www.music-encoding.org/ns/mei" meiversion="5.1">
 <meiHead>
  <altId type="content_hash">sha256:79ba7f3980e4293683918481848408e4f00ccb07e79724be89f2ba473468fccf</altId>
  <fileDesc><titleStmt><title>Music Gym · Express 10 Golden</title></titleStmt><pubStmt/></fileDesc>
  <encodingDesc><appInfo><application version="1.0.0"><name>mgym-engine</name></application></appInfo></encodingDesc>
 </meiHead>
 <music><body>
  <mdiv xml:id="wu" type="phase" label="Entrada en calor">
   <mdiv xml:id="r01" type="round" n="1" label="Cromático 1-2-3-4" attacca="true"><score>
    <scoreDef meter.count="4" meter.unit="4" midi.bpm="60"><staffGrp>
     <staffDef n="1" lines="5" clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"/>
     <staffDef n="2" lines="6" notationtype="tab.guitar"><tuning tuning.standard="guitar.standard"/></staffDef>
    </staffGrp></scoreDef>
    <section xml:id="r01-plan">
     <expansion xml:id="r01-exp" plist="#r01-t1 #r01-x1234 #r01-t2 #r01-x1234"/>
     <section xml:id="r01-t1" label="Lento"><scoreDef midi.bpm="60"/></section>
     <section xml:id="r01-t2" label="A tempo"><scoreDef midi.bpm="72"/></section>
     <section xml:id="r01-x1234" type="exercise">
      <measure xml:id="r01-x1234-m1" n="1" left="rptstart" right="rptend">
       <staff n="1"><layer n="1">
        <beam><note xml:id="r01-x1234-m1n1" dur="16" pname="a" oct="2" tab.course="6" tab.fret="5" artic="dnbow"/><note xml:id="r01-x1234-m1n2" dur="16" pname="a" oct="2" accid="s" tab.course="6" tab.fret="6" artic="upbow"/><note xml:id="r01-x1234-m1n3" dur="16" pname="b" oct="2" tab.course="6" tab.fret="7" artic="dnbow"/><note xml:id="r01-x1234-m1n4" dur="16" pname="c" oct="3" tab.course="6" tab.fret="8" artic="upbow"/></beam>
        <beam><note xml:id="r01-x1234-m1n5" dur="16" pname="d" oct="3" tab.course="5" tab.fret="5" artic="dnbow"/><note xml:id="r01-x1234-m1n6" dur="16" pname="d" oct="3" accid="s" tab.course="5" tab.fret="6" artic="upbow"/><note xml:id="r01-x1234-m1n7" dur="16" pname="e" oct="3" tab.course="5" tab.fret="7" artic="dnbow"/><note xml:id="r01-x1234-m1n8" dur="16" pname="f" oct="3" tab.course="5" tab.fret="8" artic="upbow"/></beam>
        <beam><note xml:id="r01-x1234-m1n9" dur="16" pname="g" oct="3" tab.course="4" tab.fret="5" artic="dnbow"/><note xml:id="r01-x1234-m1n10" dur="16" pname="g" oct="3" accid="s" tab.course="4" tab.fret="6" artic="upbow"/><note xml:id="r01-x1234-m1n11" dur="16" pname="a" oct="3" tab.course="4" tab.fret="7" artic="dnbow"/><note xml:id="r01-x1234-m1n12" dur="16" pname="a" oct="3" accid="s" tab.course="4" tab.fret="8" artic="upbow"/></beam>
        <beam><note xml:id="r01-x1234-m1n13" dur="16" pname="c" oct="4" tab.course="3" tab.fret="5" artic="dnbow"/><note xml:id="r01-x1234-m1n14" dur="16" pname="c" oct="4" accid="s" tab.course="3" tab.fret="6" artic="upbow"/><note xml:id="r01-x1234-m1n15" dur="16" pname="d" oct="4" tab.course="3" tab.fret="7" artic="dnbow"/><note xml:id="r01-x1234-m1n16" dur="16" pname="d" oct="4" accid="s" tab.course="3" tab.fret="8" artic="upbow"/></beam>
       </layer></staff>
       <staff n="2"><layer n="1">
        <tabGrp xml:id="r01-x1234-m1n1g" dur="16"><note xml:id="r01-x1234-m1n1t" tab.course="6" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n2g" dur="16"><note xml:id="r01-x1234-m1n2t" tab.course="6" tab.fret="6"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n3g" dur="16"><note xml:id="r01-x1234-m1n3t" tab.course="6" tab.fret="7"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n4g" dur="16"><note xml:id="r01-x1234-m1n4t" tab.course="6" tab.fret="8"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n5g" dur="16"><note xml:id="r01-x1234-m1n5t" tab.course="5" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n6g" dur="16"><note xml:id="r01-x1234-m1n6t" tab.course="5" tab.fret="6"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n7g" dur="16"><note xml:id="r01-x1234-m1n7t" tab.course="5" tab.fret="7"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n8g" dur="16"><note xml:id="r01-x1234-m1n8t" tab.course="5" tab.fret="8"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n9g" dur="16"><note xml:id="r01-x1234-m1n9t" tab.course="4" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n10g" dur="16"><note xml:id="r01-x1234-m1n10t" tab.course="4" tab.fret="6"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n11g" dur="16"><note xml:id="r01-x1234-m1n11t" tab.course="4" tab.fret="7"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n12g" dur="16"><note xml:id="r01-x1234-m1n12t" tab.course="4" tab.fret="8"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n13g" dur="16"><note xml:id="r01-x1234-m1n13t" tab.course="3" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n14g" dur="16"><note xml:id="r01-x1234-m1n14t" tab.course="3" tab.fret="6"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n15g" dur="16"><note xml:id="r01-x1234-m1n15t" tab.course="3" tab.fret="7"/></tabGrp>
        <tabGrp xml:id="r01-x1234-m1n16g" dur="16"><note xml:id="r01-x1234-m1n16t" tab.course="3" tab.fret="8"/></tabGrp>
       </layer></staff>
      </measure>
     </section>
    </section>
   </score></mdiv>
  </mdiv>
  <mdiv xml:id="core" type="phase" label="Núcleo técnico">
   <mdiv xml:id="r02" type="round" n="2" label="Escala La menor 3NPS" attacca="true"><score>
    <scoreDef meter.count="4" meter.unit="4" midi.bpm="84"><staffGrp>
     <staffDef n="1" lines="5" clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"/>
     <staffDef n="2" lines="6" notationtype="tab.guitar"><tuning tuning.standard="guitar.standard"/></staffDef>
    </staffGrp></scoreDef>
    <section xml:id="r02-plan">
     <expansion xml:id="r02-exp" plist="#r02-t1 #r02-s3nps #r02-t2 #r02-s3nps #r02-t3 #r02-s3nps"/>
     <section xml:id="r02-t1" label="Lento"><scoreDef midi.bpm="84"/></section>
     <section xml:id="r02-t2" label="A tempo"><scoreDef midi.bpm="100"/></section>
     <section xml:id="r02-t3" label="Rápido"><scoreDef midi.bpm="120"/></section>
     <section xml:id="r02-s3nps" type="exercise">
      <measure xml:id="r02-s3nps-m1" n="1" left="rptstart" right="rptend">
       <staff n="1"><layer n="1">
        <beam><note xml:id="r02-s3nps-m1n1" dur="16" pname="a" oct="2" tab.course="6" tab.fret="5" artic="dnbow"/><note xml:id="r02-s3nps-m1n2" dur="16" pname="b" oct="2" tab.course="6" tab.fret="7" artic="upbow"/><note xml:id="r02-s3nps-m1n3" dur="16" pname="c" oct="3" tab.course="6" tab.fret="8" artic="dnbow"/><note xml:id="r02-s3nps-m1n4" dur="16" pname="d" oct="3" tab.course="5" tab.fret="5" artic="upbow"/></beam>
        <beam><note xml:id="r02-s3nps-m1n5" dur="16" pname="e" oct="3" tab.course="5" tab.fret="7" artic="dnbow"/><note xml:id="r02-s3nps-m1n6" dur="16" pname="f" oct="3" tab.course="5" tab.fret="8" artic="upbow"/><note xml:id="r02-s3nps-m1n7" dur="16" pname="g" oct="3" tab.course="4" tab.fret="5" artic="dnbow"/><note xml:id="r02-s3nps-m1n8" dur="16" pname="a" oct="3" tab.course="4" tab.fret="7" artic="upbow"/></beam>
       </layer></staff>
       <staff n="2"><layer n="1">
        <tabGrp xml:id="r02-s3nps-m1n1g" dur="16"><note xml:id="r02-s3nps-m1n1t" tab.course="6" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n2g" dur="16"><note xml:id="r02-s3nps-m1n2t" tab.course="6" tab.fret="7"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n3g" dur="16"><note xml:id="r02-s3nps-m1n3t" tab.course="6" tab.fret="8"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n4g" dur="16"><note xml:id="r02-s3nps-m1n4t" tab.course="5" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n5g" dur="16"><note xml:id="r02-s3nps-m1n5t" tab.course="5" tab.fret="7"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n6g" dur="16"><note xml:id="r02-s3nps-m1n6t" tab.course="5" tab.fret="8"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n7g" dur="16"><note xml:id="r02-s3nps-m1n7t" tab.course="4" tab.fret="5"/></tabGrp>
        <tabGrp xml:id="r02-s3nps-m1n8g" dur="16"><note xml:id="r02-s3nps-m1n8t" tab.course="4" tab.fret="7"/></tabGrp>
       </layer></staff>
      </measure>
     </section>
    </section>
   </score></mdiv>
  </mdiv>
  <mdiv xml:id="cd" type="phase" label="Vuelta a la calma">
   <mdiv xml:id="r03" type="round" n="3" label="Arpegio Am add9" attacca="true"><score>
    <scoreDef meter.count="4" meter.unit="4" midi.bpm="60"><staffGrp>
     <staffDef n="1" lines="5" clef.shape="G" clef.line="2" clef.dis="8" clef.dis.place="below"/>
     <staffDef n="2" lines="6" notationtype="tab.guitar"><tuning tuning.standard="guitar.standard"/></staffDef>
    </staffGrp></scoreDef>
    <section xml:id="r03-plan">
     <expansion xml:id="r03-exp" plist="#r03-t1 #r03-arp9"/>
     <section xml:id="r03-t1" label="Continuo"><scoreDef midi.bpm="60"/></section>
     <section xml:id="r03-arp9" type="exercise">
      <measure xml:id="r03-arp9-m1" n="1" left="rptstart" right="rptend">
       <staff n="1"><layer n="1">
        <beam><note xml:id="r03-arp9-m1n1" dur="8" pname="a" oct="2" tab.course="5" tab.fret="0" artic="dnbow"/><note xml:id="r03-arp9-m1n2" dur="8" pname="e" oct="3" tab.course="4" tab.fret="2" artic="dnbow"/><note xml:id="r03-arp9-m1n3" dur="8" pname="b" oct="3" tab.course="3" tab.fret="4" artic="dnbow"/><note xml:id="r03-arp9-m1n4" dur="8" pname="c" oct="4" tab.course="2" tab.fret="1" artic="dnbow"/></beam>
        <beam><note xml:id="r03-arp9-m1n5" dur="8" pname="e" oct="4" tab.course="1" tab.fret="0" artic="upbow"/><note xml:id="r03-arp9-m1n6" dur="8" pname="c" oct="4" tab.course="2" tab.fret="1" artic="upbow"/><note xml:id="r03-arp9-m1n7" dur="8" pname="b" oct="3" tab.course="3" tab.fret="4" artic="upbow"/><note xml:id="r03-arp9-m1n8" dur="8" pname="e" oct="3" tab.course="4" tab.fret="2" artic="upbow"/></beam>
       </layer></staff>
       <staff n="2"><layer n="1">
        <tabGrp xml:id="r03-arp9-m1n1g" dur="8"><note xml:id="r03-arp9-m1n1t" tab.course="5" tab.fret="0"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n2g" dur="8"><note xml:id="r03-arp9-m1n2t" tab.course="4" tab.fret="2"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n3g" dur="8"><note xml:id="r03-arp9-m1n3t" tab.course="3" tab.fret="4"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n4g" dur="8"><note xml:id="r03-arp9-m1n4t" tab.course="2" tab.fret="1"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n5g" dur="8"><note xml:id="r03-arp9-m1n5t" tab.course="1" tab.fret="0"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n6g" dur="8"><note xml:id="r03-arp9-m1n6t" tab.course="2" tab.fret="1"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n7g" dur="8"><note xml:id="r03-arp9-m1n7t" tab.course="3" tab.fret="4"/></tabGrp>
        <tabGrp xml:id="r03-arp9-m1n8g" dur="8"><note xml:id="r03-arp9-m1n8t" tab.course="4" tab.fret="2"/></tabGrp>
       </layer></staff>
      </measure>
     </section>
    </section>
   </score></mdiv>
  </mdiv>
 </body></music>
</mei>`;

function buildPasses(
  stagePrefix: string,
  stages: Array<{ id: string; label: 'Lento' | 'A tempo' | 'Rápido' | 'Continuo'; ratio: number; bpm: number; passes: number; subdiv: number }>,
  beatsPerPass: number,
  pieceOffset: number
) {
  const out = [];
  let t = 0;
  let idx = 0;
  for (const st of stages) {
    const dur = (beatsPerPass * 60) / st.bpm;
    for (let k = 0; k < st.passes; k++) {
      out.push({
        pass_index: idx++,
        stage_id: `${stagePrefix}-${st.id}`,
        stage_label: st.label,
        stage_ratio: st.ratio,
        bpm: st.bpm,
        nps: Number(((st.bpm * st.subdiv) / 60).toFixed(2)),
        t0_s: Number(t.toFixed(3)),
        t1_s: Number((t + dur).toFixed(3)),
        piece_t0_s: Number((pieceOffset + t).toFixed(3)),
        piece_t1_s: Number((pieceOffset + t + dur).toFixed(3)),
        beats: beatsPerPass,
      });
      t += dur;
    }
  }
  return out;
}

export const GOLDEN_OFFLINE_MANIFEST: RoutineManifest = {
  schema_version: 'manifest.v1',
  engine_version: '1.0.0',
  content_hash: 'sha256:79ba7f3980e4293683918481848408e4f00ccb07e79724be89f2ba473468fccf',
  routine_title: 'Express 10 · Rutina Golden Offline',
  key: 'A',
  instrument: {
    type: 'guitar_6',
    tuning_name: 'E_standard',
    open_midi: [40, 45, 50, 55, 59, 64],
    scale_mm: 648,
    frets: 22,
  },
  total_duration_s: 600,
  phase_breakdown: {
    warmup_s: 132,
    core_s: 408,
    cooldown_s: 60,
    warmup_pct: 22,
    core_pct: 68,
    cooldown_pct: 10,
  },
  rounds: [
    {
      round_id: 'r01',
      slot: 1,
      phase: 'warmup',
      label: 'Cromático 1-2-3-4',
      technique: 'chromatic',
      exercise_id: 'r01-x1234',
      template_ref: 'perm-1234@1',
      license: 'original',
      subdiv: 4,
      meter_count: 4,
      meter_unit: 4,
      beats_per_pass: 4,
      locked: false,
      high_intensity: false,
      primary_hand: 'left',
      start_s: 0,
      duration_s: 132,
      harmony_chords: [{ degree: 'i', symbol: 'Am', midi_notes: [45, 52, 57, 60] }],
      passes: buildPasses(
        'r01',
        [
          { id: 't1', label: 'Lento', ratio: 0.6, bpm: 60, passes: 18, subdiv: 4 },
          { id: 't2', label: 'A tempo', ratio: 0.72, bpm: 72, passes: 18, subdiv: 4 },
        ],
        4,
        0
      ),
      notes: [
        { note_id: 'r01-x1234-m1n1', tab_note_id: 'r01-x1234-m1n1t', qstamp: 0.0, qdur: 0.25, midi: 45, course: 6, fret: 5, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n2', tab_note_id: 'r01-x1234-m1n2t', qstamp: 0.25, qdur: 0.25, midi: 46, course: 6, fret: 6, finger: 2, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n3', tab_note_id: 'r01-x1234-m1n3t', qstamp: 0.5, qdur: 0.25, midi: 47, course: 6, fret: 7, finger: 3, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n4', tab_note_id: 'r01-x1234-m1n4t', qstamp: 0.75, qdur: 0.25, midi: 48, course: 6, fret: 8, finger: 4, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n5', tab_note_id: 'r01-x1234-m1n5t', qstamp: 1.0, qdur: 0.25, midi: 50, course: 5, fret: 5, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n6', tab_note_id: 'r01-x1234-m1n6t', qstamp: 1.25, qdur: 0.25, midi: 51, course: 5, fret: 6, finger: 2, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n7', tab_note_id: 'r01-x1234-m1n7t', qstamp: 1.5, qdur: 0.25, midi: 52, course: 5, fret: 7, finger: 3, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n8', tab_note_id: 'r01-x1234-m1n8t', qstamp: 1.75, qdur: 0.25, midi: 53, course: 5, fret: 8, finger: 4, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n9', tab_note_id: 'r01-x1234-m1n9t', qstamp: 2.0, qdur: 0.25, midi: 55, course: 4, fret: 5, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n10', tab_note_id: 'r01-x1234-m1n10t', qstamp: 2.25, qdur: 0.25, midi: 56, course: 4, fret: 6, finger: 2, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n11', tab_note_id: 'r01-x1234-m1n11t', qstamp: 2.5, qdur: 0.25, midi: 57, course: 4, fret: 7, finger: 3, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n12', tab_note_id: 'r01-x1234-m1n12t', qstamp: 2.75, qdur: 0.25, midi: 58, course: 4, fret: 8, finger: 4, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n13', tab_note_id: 'r01-x1234-m1n13t', qstamp: 3.0, qdur: 0.25, midi: 60, course: 3, fret: 5, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n14', tab_note_id: 'r01-x1234-m1n14t', qstamp: 3.25, qdur: 0.25, midi: 61, course: 3, fret: 6, finger: 2, artic: 'upbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n15', tab_note_id: 'r01-x1234-m1n15t', qstamp: 3.5, qdur: 0.25, midi: 62, course: 3, fret: 7, finger: 3, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r01-x1234-m1n16', tab_note_id: 'r01-x1234-m1n16t', qstamp: 3.75, qdur: 0.25, midi: 63, course: 3, fret: 8, finger: 4, artic: 'upbow', measure_n: 1 },
      ],
    },
    {
      round_id: 'r02',
      slot: 2,
      phase: 'core',
      label: 'Escala La menor 3NPS',
      technique: 'scales_3nps',
      exercise_id: 'r02-s3nps',
      template_ref: 'scale-3nps@1',
      license: 'original',
      subdiv: 4,
      meter_count: 4,
      meter_unit: 4,
      beats_per_pass: 4,
      locked: false,
      high_intensity: true,
      primary_hand: 'both',
      start_s: 132,
      duration_s: 408,
      harmony_chords: [
        { degree: 'i', symbol: 'Am7', midi_notes: [45, 52, 55, 60] },
        { degree: 'iv', symbol: 'Dm7', midi_notes: [50, 53, 57, 60] },
      ],
      passes: buildPasses(
        'r02',
        [
          { id: 't1', label: 'Lento', ratio: 0.7, bpm: 84, passes: 56, subdiv: 4 },
          { id: 't2', label: 'A tempo', ratio: 0.84, bpm: 100, passes: 60, subdiv: 4 },
          { id: 't3', label: 'Rápido', ratio: 1.0, bpm: 120, passes: 52, subdiv: 4 },
        ],
        4,
        132
      ),
      notes: [
        { note_id: 'r02-s3nps-m1n1', tab_note_id: 'r02-s3nps-m1n1t', qstamp: 0.0, qdur: 0.25, midi: 45, course: 6, fret: 5, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n2', tab_note_id: 'r02-s3nps-m1n2t', qstamp: 0.25, qdur: 0.25, midi: 47, course: 6, fret: 7, finger: 3, artic: 'upbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n3', tab_note_id: 'r02-s3nps-m1n3t', qstamp: 0.5, qdur: 0.25, midi: 48, course: 6, fret: 8, finger: 4, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n4', tab_note_id: 'r02-s3nps-m1n4t', qstamp: 0.75, qdur: 0.25, midi: 50, course: 5, fret: 5, finger: 1, artic: 'upbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n5', tab_note_id: 'r02-s3nps-m1n5t', qstamp: 1.0, qdur: 0.25, midi: 52, course: 5, fret: 7, finger: 3, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n6', tab_note_id: 'r02-s3nps-m1n6t', qstamp: 1.25, qdur: 0.25, midi: 53, course: 5, fret: 8, finger: 4, artic: 'upbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n7', tab_note_id: 'r02-s3nps-m1n7t', qstamp: 1.5, qdur: 0.25, midi: 55, course: 4, fret: 5, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r02-s3nps-m1n8', tab_note_id: 'r02-s3nps-m1n8t', qstamp: 1.75, qdur: 0.25, midi: 57, course: 4, fret: 7, finger: 3, artic: 'upbow', measure_n: 1 },
      ],
    },
    {
      round_id: 'r03',
      slot: 3,
      phase: 'cooldown',
      label: 'Arpegio Am add9',
      technique: 'chord_arpeggio',
      exercise_id: 'r03-arp9',
      template_ref: 'arp-chords@1',
      license: 'original',
      subdiv: 2,
      meter_count: 4,
      meter_unit: 4,
      beats_per_pass: 4,
      locked: false,
      high_intensity: false,
      primary_hand: 'both',
      start_s: 540,
      duration_s: 60,
      harmony_chords: [{ degree: 'i(add9)', symbol: 'Am(add9)', midi_notes: [45, 52, 59, 60, 64] }],
      passes: buildPasses(
        'r03',
        [{ id: 't1', label: 'Continuo', ratio: 0.55, bpm: 60, passes: 15, subdiv: 2 }],
        4,
        540
      ),
      notes: [
        { note_id: 'r03-arp9-m1n1', tab_note_id: 'r03-arp9-m1n1t', qstamp: 0.0, qdur: 0.5, midi: 45, course: 5, fret: 0, finger: 0, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n2', tab_note_id: 'r03-arp9-m1n2t', qstamp: 0.5, qdur: 0.5, midi: 52, course: 4, fret: 2, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n3', tab_note_id: 'r03-arp9-m1n3t', qstamp: 1.0, qdur: 0.5, midi: 59, course: 3, fret: 4, finger: 3, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n4', tab_note_id: 'r03-arp9-m1n4t', qstamp: 1.5, qdur: 0.5, midi: 60, course: 2, fret: 1, finger: 1, artic: 'dnbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n5', tab_note_id: 'r03-arp9-m1n5t', qstamp: 2.0, qdur: 0.5, midi: 64, course: 1, fret: 0, finger: 0, artic: 'upbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n6', tab_note_id: 'r03-arp9-m1n6t', qstamp: 2.5, qdur: 0.5, midi: 60, course: 2, fret: 1, finger: 1, artic: 'upbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n7', tab_note_id: 'r03-arp9-m1n7t', qstamp: 3.0, qdur: 0.5, midi: 59, course: 3, fret: 4, finger: 3, artic: 'upbow', measure_n: 1 },
        { note_id: 'r03-arp9-m1n8', tab_note_id: 'r03-arp9-m1n8t', qstamp: 3.5, qdur: 0.5, midi: 52, course: 4, fret: 2, finger: 1, artic: 'upbow', measure_n: 1 },
      ],
    },
  ],
};

export const GOLDEN_OFFLINE_ROUTINE: RoutineDetail = {
  id: '00000000-0000-4000-8000-000000000001',
  version_id: '00000000-0000-4000-8000-000000000002',
  version: 1,
  etag: '"offline-v1"',
  title: 'Express 10 · Rutina Golden Offline',
  source: 'template',
  degraded: false,
  degraded_reason: null,
  rationale: 'Rutina determinística precargada en el dispositivo para práctica sin conexión (L3).',
  content_hash: GOLDEN_OFFLINE_MANIFEST.content_hash,
  score_url: '/v1/routines/00000000-0000-4000-8000-000000000001/score',
  dsl: {},
  manifest: GOLDEN_OFFLINE_MANIFEST,
};

export const OFFLINE_ROUTINE_SUMMARIES: RoutineSummary[] = [
  {
    id: GOLDEN_OFFLINE_ROUTINE.id,
    slug: 'express-10-golden',
    title: GOLDEN_OFFLINE_ROUTINE.title,
    version: 1,
    total_seconds: 600,
    key: 'A',
    instrument: 'guitar_6',
    source: 'template',
    degraded: false,
    is_catalog_preset: true,
    updated_at: new Date().toISOString(),
  },
];

export const OFFLINE_PROGRESS_SUMMARY: ProgressSummary = {
  weekly_sessions_completed: 2,
  weekly_goal: 3,
  wildcard_available: true,
  consistency_weeks: 4,
  clean_nps_by_technique: DEFAULT_OFFLINE_PROFILE.clean_nps_by_technique,
  history: [
    { date: '2026-11-18', technique: 'alt_picking', clean_nps: 5.0, bpm_target: 75 },
    { date: '2026-11-22', technique: 'alt_picking', clean_nps: 5.2, bpm_target: 78 },
    { date: '2026-11-28', technique: 'alt_picking', clean_nps: 5.5, bpm_target: 83 },
    { date: '2026-11-25', technique: 'scales_3nps', clean_nps: 4.9, bpm_target: 74 },
    { date: '2026-12-01', technique: 'scales_3nps', clean_nps: 5.2, bpm_target: 78 },
  ],
  missing_families: ['string_skipping', 'sweep'],
};

export const OFFLINE_AI_CONFIG: AiRuntimeConfig = {
  schema_version: 'ai_config.v1',
  execution_mode: 'hybrid_gemini',
  active_ollama_model: 'qwen2.5:1.5b',
  gemini_primary_model: 'gemini-2.5-flash',
  gemini_fallback_model: 'gemini-2.5-flash-lite',
  kill_switch_active: false,
  kill_switch_reason: null,
  degradation_override: 'auto',
  monthly_budget_usd: 10,
  daily_budget_usd: 1,
  effective_level: 'L2',
  gemini_api_key_configured: false,
  ollama_reachable: false,
  active_fallback_chain: ['deterministic_l2'],
  updated_at: new Date().toISOString(),
  updated_by: 'offline-fallback',
};
