/**
 * Music Gym — Verovio 6.4.1 Dual Staff + TAB Score Viewport (H14 + H16 + H17)
 * - Dedicated Web Worker (`verovio.worker.ts`) lazy-loading 1 round (`mdivXPathQuery`, `expandNever`)
 * - Mandatory DOMPurify sanitization preserving safe internal SMuFL <use href="#..."/>
 * - Pixel-accurate vertical playhead directly OVER the active note + TAB fret (with ResizeObserver)
 * - Compact visual Metronome Beat-Pulse Strip (`1 · 2 · 3 · 4`) right above the score
 * - Interactive Score/TAB Zoom control (40%–125%, default 75%) scaling cleanly without SVG re-render
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ZoomIn, ZoomOut } from 'lucide-react';
import { SUBDIV_LABELS } from '../i18n/esAR';
import type { InstrumentType, ManifestRound } from '../types/api';
import { offlineDb } from '../offline/db';
import { buildFallbackDualSvg } from './fallbackTabSvg';
import { sanitizeVerovioSvg } from './sanitizeSvg';
import type { VerovioRenderRequest, VerovioRenderResponse } from './verovio.worker';

export const SCORE_ZOOM_MIN = 40;
export const SCORE_ZOOM_MAX = 125;
export const SCORE_ZOOM_DEFAULT = 75;
export const SCORE_ZOOM_STEP = 10;

export interface ScoreViewportProps {
  meiXml: string | null;
  contentHash: string;
  round: ManifestRound;
  instrument: InstrumentType;
  effectiveBpm: number;
  activeNoteId: string | null;
  activeTabNoteId: string | null;
  layoutMode: 'page' | 'ribbon';
  notationView: 'dual' | 'tab' | 'staff';
  activeBeat?: number;
  isPlaying?: boolean;
  flashAllBeats?: boolean;
  scoreZoom?: number;
  onChangeZoom?: (nextZoom: number) => void;
}

function escapeSelectorId(id: string): string {
  if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') {
    return CSS.escape(id);
  }
  return id.replace(/([^\w-])/g, '\\$1');
}

let sharedWorker: Worker | null = null;
let workerSeq = 0;

function getVerovioWorker(): Worker | null {
  if (typeof window === 'undefined' || typeof Worker === 'undefined') return null;
  if (!sharedWorker) {
    try {
      sharedWorker = new Worker(new URL('./verovio.worker.ts', import.meta.url), {
        type: 'module',
      });
    } catch {
      return null;
    }
  }
  return sharedWorker;
}

export const ScoreViewport: React.FC<ScoreViewportProps> = ({
  meiXml,
  contentHash,
  round,
  instrument,
  effectiveBpm,
  activeNoteId,
  activeTabNoteId,
  layoutMode,
  notationView,
  activeBeat = 1,
  isPlaying = false,
  flashAllBeats = true,
  scoreZoom = SCORE_ZOOM_DEFAULT,
  onChangeZoom,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const playheadRef = useRef<HTMLDivElement | null>(null);
  const lastHighlightedRef = useRef<string[]>([]);

  const [verovioSvg, setVerovioSvg] = useState<string | null>(null);
  const [renderEngineLabel, setRenderEngineLabel] = useState<string>('Partitura y tablatura');
  const [workerLoading, setWorkerLoading] = useState<boolean>(false);

  const fallbackSvg = useMemo(() => {
    const raw = buildFallbackDualSvg(round, instrument, notationView);
    return sanitizeVerovioSvg(raw);
  }, [round, instrument, notationView]);

  // Render MEI round in Verovio 6.4.1 Web Worker for ALL notation views (dual / tab / staff)
  useEffect(() => {
    let cancelled = false;

    if (!meiXml) {
      setVerovioSvg(null);
      setRenderEngineLabel('Partitura y tablatura');
      return;
    }

    const cacheKey = `${contentHash}:${round.round_id}:${layoutMode}:v6.4.1-glyphs-v3`;

    const run = async () => {
      const cached = await offlineDb.getRender(cacheKey);
      if (!cancelled && cached?.svg) {
        setVerovioSvg(sanitizeVerovioSvg(cached.svg));
        setRenderEngineLabel(layoutMode === 'ribbon' ? 'Vista cinta' : 'Vista página');
        return;
      }

      const worker = getVerovioWorker();
      if (!worker) {
        setRenderEngineLabel('Partitura y tablatura');
        return;
      }

      setWorkerLoading(true);
      const requestId = ++workerSeq;

      const handleMessage = (ev: MessageEvent<VerovioRenderResponse>) => {
        if (ev.data?.requestId !== requestId) return;
        worker.removeEventListener('message', handleMessage);
        if (cancelled) return;
        setWorkerLoading(false);

        if (ev.data.ok && ev.data.svg) {
          const cleanSvg = sanitizeVerovioSvg(ev.data.svg);
          setVerovioSvg(cleanSvg);
          const ver = ev.data.version ?? '6.4.1';
          setRenderEngineLabel(layoutMode === 'ribbon' ? 'Cinta' : 'Página');
          void offlineDb.putRender({
            key: cacheKey,
            svg: cleanSvg,
            verovio_version: ver,
            updated_at: new Date().toISOString(),
          });
        } else {
          setVerovioSvg(null);
          setRenderEngineLabel('Partitura y tablatura');
        }
      };

      worker.addEventListener('message', handleMessage);
      const req: VerovioRenderRequest = {
        requestId,
        meiXml,
        roundId: round.round_id,
        layoutMode,
        pageWidth: 1200,
        scale: 44,
      };
      worker.postMessage(req);
    };

    void run();

    return () => {
      cancelled = true;
    };
  }, [meiXml, contentHash, round.round_id, layoutMode]);

  const displayedSvg = verovioSvg ?? fallbackSvg;

  // Dual-staff note highlighting ([id, id + "t"]) + pixel-accurate playhead over SVG staves
  const syncPlayheadGeometry = useCallback(() => {
    const container = containerRef.current;
    if (!container) return;

    for (const oldId of lastHighlightedRef.current) {
      const prevEl = container.querySelector<SVGElement>(`[id="${escapeSelectorId(oldId)}"]`);
      if (prevEl) prevEl.classList.remove('mgym-active-note');
    }

    const nextIds: string[] = [];
    if (activeNoteId) nextIds.push(activeNoteId);
    if (activeTabNoteId) nextIds.push(activeTabNoteId);
    else if (activeNoteId) nextIds.push(`${activeNoteId}t`);

    let anchorRect: DOMRect | null = null;
    for (const id of nextIds) {
      const el = container.querySelector<SVGElement>(`[id="${escapeSelectorId(id)}"]`);
      if (el) {
        el.classList.add('mgym-active-note');
        if (!anchorRect) {
          anchorRect = el.getBoundingClientRect();
        }
      }
    }
    lastHighlightedRef.current = nextIds;

    const playhead = playheadRef.current;
    if (!playhead) return;

    if (anchorRect && (anchorRect.width > 0 || anchorRect.height > 0)) {
      const containerRect = container.getBoundingClientRect();
      const svgEl = container.querySelector<SVGSVGElement>('svg');
      const svgRect = svgEl ? svgEl.getBoundingClientRect() : null;

      const x = anchorRect.left - containerRect.left + container.scrollLeft + anchorRect.width / 2;
      const top = svgRect
        ? Math.max(4, svgRect.top - containerRect.top + container.scrollTop)
        : 6;
      const height = svgRect && svgRect.height > 20
        ? Math.round(svgRect.height)
        : Math.max(120, container.clientHeight - 12);

      playhead.style.transform = `translate3d(${Math.max(4, Math.round(x))}px, ${Math.round(top)}px, 0)`;
      playhead.style.height = `${height}px`;
      playhead.style.opacity = isPlaying ? '1' : '0.72';

      const reducedMotion =
        typeof window !== 'undefined' &&
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      if (layoutMode === 'ribbon' && !reducedMotion && isPlaying) {
        const targetScroll = Math.max(0, x - container.clientWidth * 0.35);
        if (Math.abs(container.scrollLeft - targetScroll) > 60) {
          container.scrollTo({ left: targetScroll, behavior: 'smooth' });
        }
      }
    } else if (nextIds.length > 0) {
      // Headless / jsdom fallback when getBoundingClientRect() returns 0x0
      playhead.style.transform = 'translate3d(48px, 6px, 0)';
      playhead.style.height = '180px';
      playhead.style.opacity = isPlaying ? '1' : '0.72';
    } else {
      playhead.style.opacity = '0';
    }
  }, [activeNoteId, activeTabNoteId, isPlaying, layoutMode]);

  useEffect(() => {
    syncPlayheadGeometry();
    const raf = window.requestAnimationFrame(syncPlayheadGeometry);
    return () => window.cancelAnimationFrame(raf);
  }, [syncPlayheadGeometry, displayedSvg, scoreZoom, notationView]);

  // Re-align playhead cleanly on container resize (window resize or zoom change)
  useEffect(() => {
    const container = containerRef.current;
    if (!container || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      syncPlayheadGeometry();
    });
    ro.observe(container);
    return () => ro.disconnect();
  }, [syncPlayheadGeometry]);

  const clampedZoom = Math.max(SCORE_ZOOM_MIN, Math.min(SCORE_ZOOM_MAX, scoreZoom));
  const subdivLabel = SUBDIV_LABELS[round.subdiv] ?? `${round.subdiv}/pulso`;

  const stepZoom = (delta: number) => {
    if (!onChangeZoom) return;
    const next = Math.max(SCORE_ZOOM_MIN, Math.min(SCORE_ZOOM_MAX, clampedZoom + delta));
    onChangeZoom(next);
  };

  return (
    <div className="score-stage-wrap">
      <div className="score-engraved-header">
        <div className="row" style={{ gap: '0.55rem' }}>
          <span className="score-tempo-mark mono" data-testid="score-tempo-mark">
            ♩ = {effectiveBpm} BPM
          </span>
          <span className="score-meter-pill mono">
            Compás {round.meter_count}/{round.meter_unit}
          </span>
          <span className="badge badge-petrol">{subdivLabel}</span>
          <strong style={{ fontSize: '0.9rem', color: 'var(--ink)' }}>{round.label}</strong>
        </div>

        {/* Visual Metronome Beat-Pulse Strip directly above the score (H16) */}
        <div className="row" style={{ gap: '0.65rem' }}>
          <div
            className="score-beat-pulse-bar"
            data-testid="score-beat-pulse"
            aria-label={`Pulso del metrónomo: tiempo ${activeBeat} de ${round.meter_count}`}
          >
            {Array.from({ length: round.meter_count }, (_, idx) => {
              const beatNum = idx + 1;
              const lit = isPlaying && activeBeat === beatNum && (flashAllBeats || beatNum === 1);
              return (
                <span
                  key={beatNum}
                  className={`score-beat-pip mono ${lit ? 'active' : ''} ${beatNum === 1 ? 'accent' : ''}`}
                >
                  {beatNum}
                </span>
              );
            })}
          </div>

          {/* Interactive Score/TAB Zoom Controls (H17) */}
          {onChangeZoom && (
            <div className="score-zoom-controls" role="group" aria-label="Zoom de partitura">
              <button
                type="button"
                className="btn btn-sm score-zoom-btn"
                aria-label="Alejar partitura"
                data-testid="score-zoom-out"
                disabled={clampedZoom <= SCORE_ZOOM_MIN}
                onClick={() => stepZoom(-SCORE_ZOOM_STEP)}
                title="Alejar partitura (tecla -)"
              >
                <ZoomOut size={14} aria-hidden="true" />
              </button>
              <button
                type="button"
                className="btn btn-sm score-zoom-value mono"
                data-testid="score-zoom-value"
                onClick={() => onChangeZoom(SCORE_ZOOM_DEFAULT)}
                title="Restablecer zoom a 75% (tecla 0)"
              >
                {clampedZoom}%
              </button>
              <button
                type="button"
                className="btn btn-sm score-zoom-btn"
                aria-label="Acercar partitura"
                data-testid="score-zoom-in"
                disabled={clampedZoom >= SCORE_ZOOM_MAX}
                onClick={() => stepZoom(SCORE_ZOOM_STEP)}
                title="Acercar partitura (tecla +)"
              >
                <ZoomIn size={14} aria-hidden="true" />
              </button>
            </div>
          )}

          {workerLoading && (
            <span className="badge badge-petrol" aria-live="polite">
              Preparando…
            </span>
          )}
          {!workerLoading && (
            <span className="badge badge-petrol" style={{ fontSize: '0.72rem' }}>
              {renderEngineLabel}
            </span>
          )}
        </div>
      </div>

      <div
        className={`score-viewport notation-mode-${notationView}`}
        ref={containerRef}
        data-testid="score-viewport"
      >
        <div
          ref={playheadRef}
          className={`score-playhead-line ${isPlaying ? 'playing' : ''}`}
          data-testid="score-playhead-line"
          style={{ opacity: 0 }}
          aria-hidden="true"
        />
        {/* Sanitized strictly through DOMPurify (sanitizeVerovioSvg) */}
        <div
          className="score-svg-host"
          data-testid="score-svg-host"
          style={{ width: `${clampedZoom}%` }}
          dangerouslySetInnerHTML={{ __html: displayedSvg }}
        />
      </div>
    </div>
  );
};
