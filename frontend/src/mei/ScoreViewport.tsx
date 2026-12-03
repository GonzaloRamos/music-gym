/**
 * Music Gym — Verovio 6.4.1 Dual Staff + TAB Score Viewport
 * - Offloads Verovio WASM rendering to dedicated verovio.worker.ts
 * - Lazy-loads 1 round at a time via mdivXPathQuery + expandNever
 * - MANDATORY DOMPurify sanitization (preserving safe internal SMuFL <use href="#..."/>)
 * - Caches rendered SVG in IndexedDB (`renders` store, cache-busted v6.4.1-glyphs-v2)
 * - Uses real Verovio SVG across all 3 notation views (dual / tab / staff)
 * - Syncs dual highlight ([noteId, noteId + "t"]) & vertical playhead via DOM refs (zero SVG re-render on tempo change)
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { SUBDIV_LABELS } from '../i18n/esAR';
import type { InstrumentType, ManifestRound } from '../types/api';
import { offlineDb } from '../offline/db';
import { buildFallbackDualSvg } from './fallbackTabSvg';
import { sanitizeVerovioSvg } from './sanitizeSvg';
import type { VerovioRenderRequest, VerovioRenderResponse } from './verovio.worker';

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

    const cacheKey = `${contentHash}:${round.round_id}:${layoutMode}:v6.4.1-glyphs-v2`;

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
          setRenderEngineLabel(layoutMode === 'ribbon' ? 'Partitura + TAB · Cinta' : 'Partitura + TAB · Página');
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
        pageWidth: 1280,
        scale: 52,
      };
      worker.postMessage(req);
    };

    void run();

    return () => {
      cancelled = true;
    };
  }, [meiXml, contentHash, round.round_id, layoutMode]);

  const displayedSvg = verovioSvg ?? fallbackSvg;

  // Dual-staff note highlighting ([id, id + "t"]) + vertical playhead synced to cursor
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    for (const oldId of lastHighlightedRef.current) {
      const prevEl = container.querySelector<SVGElement>(`[id="${CSS.escape(oldId)}"]`);
      if (prevEl) prevEl.classList.remove('mgym-active-note');
    }

    const nextIds: string[] = [];
    if (activeNoteId) nextIds.push(activeNoteId);
    if (activeTabNoteId) nextIds.push(activeTabNoteId);
    else if (activeNoteId) nextIds.push(`${activeNoteId}t`);

    let anchorRect: DOMRect | null = null;
    for (const id of nextIds) {
      const el = container.querySelector<SVGElement>(`[id="${CSS.escape(id)}"]`);
      if (el) {
        el.classList.add('mgym-active-note');
        if (!anchorRect) {
          anchorRect = el.getBoundingClientRect();
        }
      }
    }
    lastHighlightedRef.current = nextIds;

    const playhead = playheadRef.current;
    if (playhead && anchorRect) {
      const containerRect = container.getBoundingClientRect();
      const x = anchorRect.left - containerRect.left + container.scrollLeft + anchorRect.width / 2;
      playhead.style.transform = `translateX(${Math.max(4, Math.round(x))}px)`;
      playhead.style.opacity = '1';

      const reducedMotion =
        typeof window !== 'undefined' &&
        window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      if (layoutMode === 'ribbon' && !reducedMotion) {
        const targetScroll = Math.max(0, x - container.clientWidth * 0.35);
        if (Math.abs(container.scrollLeft - targetScroll) > 60) {
          container.scrollTo({ left: targetScroll, behavior: 'smooth' });
        }
      }
    } else if (playhead) {
      playhead.style.opacity = '0';
    }
  }, [activeNoteId, activeTabNoteId, displayedSvg, layoutMode]);

  const subdivLabel = SUBDIV_LABELS[round.subdiv] ?? `${round.subdiv}/pulso`;
  const viewLabel =
    notationView === 'dual' ? 'Pentagrama + TAB' : notationView === 'tab' ? 'Solo TAB' : 'Solo Pentagrama';

  return (
    <div className="score-stage-wrap">
      <div className="score-engraved-header">
        <div className="row" style={{ gap: '0.6rem' }}>
          <span className="score-tempo-mark mono" data-testid="score-tempo-mark">
            ♩ = {effectiveBpm} BPM
          </span>
          <span className="score-meter-pill mono">
            Compás {round.meter_count}/{round.meter_unit}
          </span>
          <span className="badge badge-petrol">{subdivLabel}</span>
          <strong style={{ fontSize: '0.94rem', color: 'var(--ink)' }}>{round.label}</strong>
        </div>
        <span className="badge badge-petrol" aria-live="polite">
          {workerLoading ? 'Preparando partitura…' : `${viewLabel} · ${renderEngineLabel}`}
        </span>
      </div>

      <div
        className={`score-viewport notation-mode-${notationView}`}
        ref={containerRef}
        data-testid="score-viewport"
      >
        <div
          ref={playheadRef}
          className="score-playhead-line"
          style={{ opacity: 0 }}
          aria-hidden="true"
        />
        {/* Sanitized strictly through DOMPurify (sanitizeVerovioSvg) */}
        <div
          className="score-svg-host"
          dangerouslySetInnerHTML={{ __html: displayedSvg }}
        />
      </div>
    </div>
  );
};
