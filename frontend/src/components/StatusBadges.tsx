import React from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  WifiOff,
} from 'lucide-react';
import { SEMAPHORE_LABELS } from '../i18n/esAR';
import type { HealthSemaphore, InvariantViolation } from '../types/api';

export const HealthSemaphoreBadge: React.FC<{ semaphore: HealthSemaphore; showDetail?: boolean }> = ({
  semaphore,
  showDetail = false,
}) => {
  const info = SEMAPHORE_LABELS[semaphore];
  const cls =
    semaphore === 'green' ? 'badge-det' : semaphore === 'amber' ? 'badge-amber' : 'badge-red';
  const Icon =
    semaphore === 'green' ? CheckCircle2 : semaphore === 'amber' ? AlertTriangle : ShieldAlert;

  return (
    <span className={`badge ${cls}`} title={info.detail}>
      <Icon size={14} aria-hidden="true" />
      <span>{info.label}</span>
      {showDetail && <span>· {info.detail}</span>}
    </span>
  );
};

export const DegradationBadge: React.FC<{
  level: string;
  executionMode?: string;
  offline?: boolean;
}> = ({ level, executionMode, offline }) => {
  if (offline) {
    return (
      <span className="badge badge-petrol">
        <WifiOff size={13} aria-hidden="true" />
        Modo sin conexión
      </span>
    );
  }
  if (level === 'L2') {
    return (
      <span className="badge badge-det">
        <ShieldCheck size={13} aria-hidden="true" />
        Modo sin IA (plantillas base)
      </span>
    );
  }
  if (executionMode === 'full_local') {
    return (
      <span className="badge badge-blue">
        <Cpu size={13} aria-hidden="true" />
        Modo Local · Ollama ($0)
      </span>
    );
  }
  if (level === 'L1') {
    return (
      <span className="badge badge-amber">
        <AlertTriangle size={13} aria-hidden="true" />
        Respaldo ligero activo
      </span>
    );
  }
  return (
    <span className="badge badge-ai">
      <Sparkles size={13} aria-hidden="true" />
      Modo Híbrido (Gemini + respaldo local)
    </span>
  );
};

export const RulesSeal: React.FC<{
  violations: InvariantViolation[];
  totalSeconds: number;
  warmupPct: number;
  corePct: number;
  cooldownPct: number;
}> = ({ violations, totalSeconds, warmupPct, corePct, cooldownPct }) => {
  const ok = violations.length === 0;
  return (
    <div className={`callout ${ok ? 'det' : 'danger'}`} role="status" aria-live="polite">
      <div className="row-between">
        <strong className="row" style={{ gap: '0.4rem' }}>
          {ok ? <ShieldCheck size={18} aria-hidden="true" /> : <ShieldAlert size={18} aria-hidden="true" />}
          {ok ? 'Rutina equilibrada y lista para tocar' : `Ajustes recomendados (${violations.length})`}
        </strong>
        <span className="mono" style={{ fontSize: '0.82rem' }}>
          Total {Math.round(totalSeconds / 60)} min · Fases {Math.round(warmupPct)}/{Math.round(corePct)}/{Math.round(cooldownPct)}%
        </span>
      </div>
      {!ok && (
        <ul style={{ margin: '0.45rem 0 0', paddingLeft: '1.15rem', fontSize: '0.85rem' }}>
          {violations.map((v, idx) => (
            <li key={`${v.code}-${idx}`}>{v.message}</li>
          ))}
        </ul>
      )}
    </div>
  );
};
