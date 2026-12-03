/**
 * Music Gym — Dedicated Verovio 6.4.1 WASM Web Worker
 * Lazy-loads ONE round at a time via mdivXPathQuery with expandNever=true,
 * renders SVG + Timemap off the main thread so the UI and AudioWorklet never hitch.
 */

import createVerovioModule from 'verovio/wasm';
import { VerovioToolkit } from 'verovio/esm';

export interface VerovioRenderRequest {
  requestId: number;
  meiXml: string;
  roundId: string;
  layoutMode: 'page' | 'ribbon';
  pageWidth: number;
  scale: number;
}

export interface VerovioRenderResponse {
  requestId: number;
  ok: boolean;
  svg?: string;
  timemap?: Array<Record<string, unknown>>;
  pageCount?: number;
  version?: string;
  error?: string;
}

let toolkitPromise: Promise<VerovioToolkit> | null = null;

function getToolkit(): Promise<VerovioToolkit> {
  if (!toolkitPromise) {
    toolkitPromise = createVerovioModule().then((vrvModule) => new VerovioToolkit(vrvModule));
  }
  return toolkitPromise;
}

self.onmessage = async (event: MessageEvent<VerovioRenderRequest>) => {
  const req = event.data;
  if (!req || typeof req.meiXml !== 'string') return;

  try {
    const tk = await getToolkit();
    const safeRoundId = req.roundId.replace(/[^a-zA-Z0-9_-]/g, '');

    tk.setOptions({
      scale: req.scale || 44,
      pageWidth: req.layoutMode === 'ribbon' ? Math.max(2400, req.pageWidth * 2) : Math.max(1200, req.pageWidth),
      pageHeight: 1600,
      adjustPageHeight: true,
      pageMarginTop: 18,
      pageMarginBottom: 18,
      pageMarginLeft: 18,
      pageMarginRight: 18,
      breaks: req.layoutMode === 'ribbon' ? 'none' : 'auto',
      footer: 'none',
      header: 'none',
      svgViewBox: true,
      expandNever: true,
      mdivXPathQuery: safeRoundId ? `//mdiv[@xml:id='${safeRoundId}']` : '',
    });

    const loaded = tk.loadData(req.meiXml);
    if (!loaded) {
      throw new Error(`Verovio could not parse MEI for round ${safeRoundId}`);
    }

    const svg = tk.renderToSVG(1);
    const timemapRaw = tk.renderToTimemap({ includeMeasures: true, includeRests: false });
    const timemap = Array.isArray(timemapRaw) ? (timemapRaw as Array<Record<string, unknown>>) : [];

    const response: VerovioRenderResponse = {
      requestId: req.requestId,
      ok: true,
      svg,
      timemap,
      pageCount: tk.getPageCount(),
      version: tk.getVersion(),
    };
    self.postMessage(response);
  } catch (err) {
    const response: VerovioRenderResponse = {
      requestId: req.requestId,
      ok: false,
      error: err instanceof Error ? err.message : String(err),
    };
    self.postMessage(response);
  }
};
