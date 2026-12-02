/**
 * Music Gym — Verovio 6.4.1 Dual Staff + TAB Score Viewport
 * - Offloads Verovio WASM rendering to dedicated verovio.worker.ts
 * - Lazy-loads 1 round at a time via mdivXPathQuery + expandNever
 * - MANDATORY DOMPurify sanitization on EVERY SVG before DOM insertion
 * - Caches rendered SVG in IndexedDB (`renders` store)
 * - Syncs dual highlight ([noteId, noteId + "t"]) & vertical playhead via DOM refs (zero SVG re-render on tempo change!)
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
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
  activeNoteId,
  activeTabNoteId,
  layoutMode,
  notationView,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const playheadRef = useRef<HTMLDivElement | null>(null);
  const lastHighlightedRef = useRef<string[]>([]);

  const [verovioSvg, setVerovioSvg] = useState<string | null>(null);
  const [renderEngineLabel, setRenderEngineLabel] = useState<string>('Renderizador instantáneo SVG');
  const [workerLoading, setWorkerLoading] = useState<boolean>(false);

  const fallbackSvg = useMemo(() => {
    const raw = buildFallbackDualSvg(round, instrument, notationView);
    return sanitizeVerovioSvg(raw);
  }, [round, instrument, notationView]);

  // Render MEI round in Verovio 6.4.1 Web Worker when dual notation + MEI XML are available
  useEffect(() => {
    let cancelled = false;

    if (!meiXml || notationView !== 'dual') {
      setVerovioSvg(null);
      setRenderEngineLabel(
        notationView === 'tab'
          ? 'Vista solo tablatura (SVG determinístico)'
          : notationView === 'staff'
            ? 'Vista solo pentagrama (SVG determinístico)'
            : 'Vista preliminar SVG'
      );
      return;
    }

    const cacheKey = `${contentHash}:${round.round_id}:${layoutMode}:v6.4.1`;

    const run = async () => {
      const cached = await offlineDb.getRender(cacheKey);
      if (!cancelled && cached?.svg) {
        setVerovioSvg(sanitizeVerovioSvg(cached.svg));
        setRenderEngineLabel(`Verovio ${cached.verovio_version} (caché local)`);
        return;
      }

      const worker = getVerovioWorker();
      if (!worker) {
        setRenderEngineLabel('Vista determinística SVG (sin Web Worker)');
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
          setRenderEngineLabel(`Verovio ${ver} · MEI 5.1 (${layoutMode === 'ribbon' ? 'Cinta' : 'Página'})`);
          void offlineDb.putRender({
            key: cacheKey,
            svg: cleanSvg,
            verovio_version: ver,
            updated_at: new Date().toISOString(),
          });
        } else {
          setVerovioSvg(null);
          setRenderEngineLabel('Vista determinística SVG (respaldo)');
        }
      };

      worker.addEventListener('message', handleMessage);
      const req: VerovioRenderRequest = {
        requestId,
        meiXml,
        roundId: round.round_id,
        layoutMode,
        pageWidth: 1180,
        scale: 44,
      };
      worker.postMessage(req);
    };

    void run();

    return () => {
      cancelled = true;
    };
  }, [meiXml, contentHash, round.round_id, layoutMode, notationView]);

  const displayedSvg = verovioSvg && notationView === 'dual' ? verovioSvg : fallbackSvg;

  // Dual-staff note highlighting ([id, id + "t"]) + vertical playhead synced to cursor
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    // Clear previous active classes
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

    // Position vertical playhead over active note
    const playhead = playheadRef.current;
    if (playhead && anchorRect) {
      const containerRect = container.getBoundingClientRect();
      const x = anchorRect.left - containerRect.left + container.scrollLeft + anchorRect.width / 2;
      playhead.style.transform = `translateX(${Math.max(4, Math.round(x))}px)`;
      playhead.style.opacity = '1';

      // Ribbon auto-scroll (disabled when prefers-reduced-motion is set — uses page flip per WCAG 2.3.3)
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

  return (
    <div>
      <div className="row-between" style={{ marginBottom: '0.4rem' }}>
        <span className="section-label">
          PATRÓN · {round.label}
        </span>
        <span className="badge badge-petrol" aria-live="polite">
          {workerLoading ? 'Cargando Verovio 6.4.1…' : renderEngineLabel}
        </span>
      </div>
      <div className="score-viewport" ref={containerRef} data-testid="score-viewport">
        <div
          ref={playheadRef}
          className="score-playhead-line"
          style={{ opacity: 0 }}
          aria-hidden="true"
        />
        {/* Sanitized strictly through DOMPurify (sanitizeVerovioSvg) */}
        <div dangerouslySetInnerHTML={{ __html: displayedSvg }} />
      </div>
    </div>
  );
};
