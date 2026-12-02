/**
 * Music Gym — es-AR Internationalization (Voseo, Intl formatting, Do-Re-Mi / C-D-E)
 * Rule: ALWAYS display "notas/s" (never raw "NPS").
 */

import type {
  HealthSemaphore,
  InstrumentType,
  NoteNaming,
  PhaseType,
  SkillLevel,
  Technique,
  TempoProfile,
  TuningName,
} from '../types/api';

const numberFmt1 = new Intl.NumberFormat('es-AR', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const numberFmt2 = new Intl.NumberFormat('es-AR', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const usdFmt = new Intl.NumberFormat('es-AR', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

export function formatNotasPorSegundo(nps: number): string {
  return `${numberFmt1.format(nps)} notas/s`;
}

export function formatDecimal(value: number, decimals: 1 | 2 = 1): string {
  return decimals === 2 ? numberFmt2.format(value) : numberFmt1.format(value);
}

export function formatUsd(amount: number): string {
  return usdFmt.format(amount);
}

export function formatMmSs(totalSeconds: number): string {
  const safe = Math.max(0, Math.round(totalSeconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

export function formatMinutes(totalSeconds: number): string {
  const mins = Math.round(totalSeconds / 60);
  return `${mins} min`;
}

export const TECHNIQUE_LABELS: Record<Technique, string> = {
  alt_picking: 'Púa alternada',
  subdiv_switch: 'Cambio de subdivisión',
  scales_3nps: 'Escalas 3 notas/cuerda',
  intervals: 'Secuencias de intervalos',
  chromatic: 'Cromáticos 1-2-3-4',
  string_skipping: 'Salto de cuerdas',
  sweep: 'Sweep picking',
  legato: 'Legato',
  chord_arpeggio: 'Arpegios y acordes',
  bass_fundamentals: 'Fundamentos de bajo',
};

export const PHASE_LABELS: Record<PhaseType, string> = {
  warmup: 'Entrada en calor',
  core: 'Núcleo técnico',
  cooldown: 'Vuelta a la calma',
};

export const PHASE_SHORT_LABELS: Record<PhaseType, string> = {
  warmup: 'CALOR',
  core: 'NÚCLEO',
  cooldown: 'CALMA',
};

export const INSTRUMENT_LABELS: Record<InstrumentType, string> = {
  guitar_6: 'Guitarra (6 cuerdas)',
  bass_4: 'Bajo eléctrico (4 cuerdas)',
};

export const TUNING_LABELS: Record<TuningName, string> = {
  E_standard: 'Mi estándar (E A D G B E)',
  Eb_standard: 'Mi♭ estándar (medio tono abajo)',
  D_standard: 'Re estándar (un tono abajo)',
  drop_D: 'Drop D (D A D G B E)',
  bass_4_standard: 'Bajo estándar (E A D G)',
};

export const LEVEL_LABELS: Record<SkillLevel, string> = {
  beginner: 'Inicial',
  intermediate: 'Intermedio',
  advanced: 'Avanzado',
};

export const TEMPO_PROFILE_LABELS: Record<TempoProfile, string> = {
  steady: 'Continuo',
  conservative: 'Conservador (60 / 70 / 80%)',
  standard: 'Estándar (70 / 84 / 100%)',
  challenge: 'Desafío (75 / 90 / 105%)',
};

export const SUBDIV_LABELS: Record<number, string> = {
  2: 'corcheas',
  3: 'tresillos',
  4: 'semicorcheas',
  6: 'seisillos',
};

export const SEMAPHORE_LABELS: Record<HealthSemaphore, { label: string; detail: string }> = {
  green: { label: 'Verde · Normal', detail: 'Sin alertas de molestia' },
  amber: { label: 'Ámbar · Precaución', detail: 'Alta intensidad restringida por regla' },
  red: { label: 'Rojo · Pausa preventiva', detail: 'Progresión congelada — sugerir consulta médica' },
};

const CDE_TO_DOREMI: Record<string, string> = {
  C: 'Do',
  D: 'Re',
  E: 'Mi',
  F: 'Fa',
  G: 'Sol',
  A: 'La',
  B: 'Si',
};

export function formatNoteName(note: string, naming: NoteNaming): string {
  if (naming === 'cde') return note;
  return note.replace(/^([A-G])([#b]{0,2})(.*)$/, (_match, letter: string, acc: string, rest: string) => {
    const solfege = CDE_TO_DOREMI[letter] ?? letter;
    return `${solfege}${acc}${rest}`;
  });
}

export function formatKeyName(key: string, naming: NoteNaming): string {
  return formatNoteName(key, naming);
}

export function formatRoleLabel(role: string): string {
  switch (role) {
    case 'student':
      return 'Músico / Alumno';
    case 'teacher':
      return 'Docente';
    case 'owner':
      return 'Músico Independiente';
    case 'school_admin':
      return 'Admin Escuela';
    case 'platform_admin':
      return 'Admin Plataforma';
    default:
      return role;
  }
}

export const AI_STAGE_COPY: Record<string, string> = {
  queued: 'En cola para procesar…',
  sanitizing: 'Interpretando tu objetivo…',
  interpreting: 'Interpretando tu objetivo…',
  searching: 'Buscando ejercicios compatibles…',
  planning: 'Armando propuesta con IA…',
  validating: 'Validando reglas determinísticas I1–I15…',
  rendering: 'Generando partitura MEI y tablatura…',
  completed: '¡Listo! Revisá la propuesta antes de aplicarla.',
  succeeded: '¡Listo! Revisá la propuesta antes de aplicarla.',
  degraded: 'Resuelto con plantilla determinística L2 (sin descontar cuota).',
  cancelled: 'Pedido cancelado — no se descontó cuota.',
};

export const UX_COPY = {
  aiVsRulesBanner:
    'Los tempos, tiempos y digitaciones los calcula el motor determinístico Music Gym con tu perfil; la IA solo propone selección y orden.',
  humanInTheLoop: 'Revisá los cambios antes de aplicarlos; podés desmarcar los que no quieras.',
  offlineAiNotice: 'La IA necesita conexión; tus rutinas, el metrónomo, la partitura y tu progreso funcionan igual.',
  nonPunitiveConsistency: 'Constancia semanal: el descanso planificado también entrena tus tendones.',
  medicalAdvisory:
    'Si la molestia sigue o empeora, consultá a un médico o kinesiólogo. Mientras tanto armamos sesiones suaves sin alta intensidad.',
  ley25326Privacy:
    'Ley 25.326: el puntaje numérico de dolor queda solo en tu dispositivo por defecto. Al docente solo llega un semáforo de salud si vos das consentimiento explícito.',
};
