import fs from 'node:fs';
import path from 'node:path';
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import createVerovioModule from 'verovio/wasm';
import { VerovioToolkit } from 'verovio/esm';
import { GOLDEN_OFFLINE_MANIFEST } from '../api/demoFallback';
import { validateRoundsPreview } from '../engine';
import { formatMmSs, formatNotasPorSegundo, formatNoteName } from '../i18n/esAR';
import { buildFallbackDualSvg } from '../mei/fallbackTabSvg';
import { sanitizeVerovioSvg } from '../mei/sanitizeSvg';
import { ScoreViewport } from '../mei/ScoreViewport';

describe('DOMPurify SVG Security & Verovio 6.4.1 Golden MEI Render', () => {
  it('renders contracts/mei/golden-routine.mei round r01 with Verovio 6.4.1 (mdivXPathQuery + expandNever) and preserves dual note ids after DOMPurify', async () => {
    const meiPath = path.resolve(__dirname, '../../../contracts/mei/golden-routine.mei');
    const meiXml = fs.readFileSync(meiPath, 'utf-8');
    const vrvMod = await createVerovioModule();
    const tk = new VerovioToolkit(vrvMod);
    expect(tk.getVersion()).toMatch(/^6\.4\.1/);

    tk.setOptions({
      scale: 44,
      pageWidth: 1180,
      pageHeight: 1400,
      breaks: 'auto',
      footer: 'none',
      header: 'none',
      svgViewBox: true,
      expandNever: true,
      mdivXPathQuery: "//mdiv[@xml:id='r01']",
    });

    expect(tk.loadData(meiXml)).toBeTruthy();
    const rawSvg = tk.renderToSVG(1);
    const timemap = tk.renderToTimemap({ includeMeasures: true, includeRests: false });
    expect(Array.isArray(timemap)).toBe(true);
    expect((timemap as unknown[]).length).toBeGreaterThan(0);

    const sanitized = sanitizeVerovioSvg(rawSvg);
    expect(sanitized).toContain('<svg');
    expect(sanitized).toContain('r01-x1234-m1n1');
    expect(sanitized).toContain('r01-x1234-m1n1t');
    expect(sanitized).not.toContain('<script');

    // H14 CRITICAL: verify SMuFL <use xlink:href="#..."/> / <use href="#..."/> glyphs are preserved and match <defs> IDs!
    const useMatches = Array.from(
      sanitized.matchAll(/<use[^>]+(?:xlink:href|href)="#([A-Za-z0-9_.:-]+)"/g)
    );
    expect(useMatches.length).toBeGreaterThanOrEqual(10);
    const firstRefId = useMatches[0][1];
    expect(sanitized).toContain(`id="${firstRefId}"`);
  });

  it('strips malicious script, foreignObject, iframe, external/javascript <use> refs, and inline event handlers while keeping MEI note ids and safe internal <use href="#...">', () => {
    const hostileSvg = `
      <svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 200 100" onload="alert(1)">
        <defs><g id="E0A4-notehead"><ellipse cx="0" cy="0" rx="5" ry="4"/></g></defs>
        <script>window.__xss = true;</script>
        <foreignObject width="100" height="50"><body xmlns="http://www.w3.org/1999/xhtml"><img src=x onerror=alert(2)></body></foreignObject>
        <use xlink:href="javascript:alert(1)" x="0" y="0"/>
        <use href="https://evil.example/a.svg#x" x="0" y="0"/>
        <use xlink:href="data:image/svg+xml;base64,PHN2Zz4=" x="0" y="0"/>
        <a href="javascript:alert(3)"><text x="5" y="10">x</text></a>
        <g id="r01-x1234-m1n1" class="note" onclick="evil()"><use xlink:href="#E0A4-notehead" x="20" y="20"/></g>
        <g id="r01-x1234-m1n1t" class="note tab-note"><text x="20" y="60">5</text></g>
      </svg>
    `;
    const clean = sanitizeVerovioSvg(hostileSvg);
    expect(clean).not.toContain('<script');
    expect(clean).not.toContain('foreignObject');
    expect(clean).not.toContain('onload');
    expect(clean).not.toContain('onclick');
    expect(clean).not.toContain('onerror');
    expect(clean).not.toContain('javascript:');
    expect(clean).not.toContain('evil.example');
    expect(clean).not.toContain('data:image/svg');
    expect(clean).toContain('id="r01-x1234-m1n1"');
    expect(clean).toContain('id="r01-x1234-m1n1t"');
    expect(clean).toContain('#E0A4-notehead');
  });

  it('generates dual staff + TAB fallback SVG with matching note and tab_note ids', () => {
    const round = GOLDEN_OFFLINE_MANIFEST.rounds[0];
    const svg = sanitizeVerovioSvg(buildFallbackDualSvg(round, 'guitar_6', 'dual'));
    expect(svg).toContain('id="r01-x1234-m1n1"');
    expect(svg).toContain('id="r01-x1234-m1n1t"');
    expect(svg).toContain('TAB');
  });

  it('H16/H17: ScoreViewport renders beat-pulse above score, positions playhead over active note, and scales width with zoom controls [40..125]', async () => {
    (globalThis as unknown as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
    localStorage.removeItem('mgym.scoreZoom');
    const round = GOLDEN_OFFLINE_MANIFEST.rounds[0];

    const Harness: React.FC = () => {
      const [zoom, setZoom] = React.useState(75);
      const updateZoom = (next: number) => {
        setZoom(next);
        localStorage.setItem('mgym.scoreZoom', String(next));
      };
      return React.createElement(ScoreViewport, {
        meiXml: null,
        contentHash: GOLDEN_OFFLINE_MANIFEST.content_hash,
        round,
        instrument: 'guitar_6',
        effectiveBpm: 66,
        activeNoteId: round.notes[0].note_id,
        activeTabNoteId: round.notes[0].tab_note_id,
        layoutMode: 'page',
        notationView: 'dual',
        activeBeat: 2,
        isPlaying: true,
        flashAllBeats: true,
        scoreZoom: zoom,
        onChangeZoom: updateZoom,
      });
    };

    const host = document.createElement('div');
    document.body.appendChild(host);
    const root = createRoot(host);

    await act(async () => {
      root.render(React.createElement(Harness));
      await new Promise((r) => setTimeout(r, 30));
    });

    // H16: Beat pulse bar above score + active note highlight + visible playhead
    const pulse = host.querySelector('[data-testid="score-beat-pulse"]');
    expect(pulse).not.toBeNull();
    expect(pulse!.querySelectorAll('.score-beat-pip')).toHaveLength(4);
    expect(pulse!.querySelectorAll('.score-beat-pip.active')).toHaveLength(1);

    const playhead = host.querySelector<HTMLDivElement>('[data-testid="score-playhead-line"]');
    expect(playhead).not.toBeNull();
    expect(playhead!.style.opacity).toBe('1');
    expect(playhead!.style.transform).toContain('translate3d(');

    const activeNoteEl = host.querySelector(`[id="${round.notes[0].note_id}"]`);
    expect(activeNoteEl?.classList.contains('mgym-active-note')).toBe(true);

    // H17: Zoom controls scale .score-svg-host width & persist to localStorage
    const svgHost = host.querySelector<HTMLDivElement>('[data-testid="score-svg-host"]');
    const zoomVal = host.querySelector<HTMLButtonElement>('[data-testid="score-zoom-value"]');
    const zoomOut = host.querySelector<HTMLButtonElement>('[data-testid="score-zoom-out"]');
    const zoomIn = host.querySelector<HTMLButtonElement>('[data-testid="score-zoom-in"]');

    expect(zoomVal?.textContent).toBe('75%');
    expect(svgHost?.style.width).toBe('75%');

    await act(async () => {
      zoomOut!.click();
    });
    await act(async () => {
      zoomOut!.click();
    });
    expect(zoomVal?.textContent).toBe('55%');
    expect(svgHost?.style.width).toBe('55%');
    expect(localStorage.getItem('mgym.scoreZoom')).toBe('55');

    await act(async () => {
      zoomIn!.click();
    });
    expect(zoomVal?.textContent).toBe('65%');
    expect(svgHost?.style.width).toBe('65%');

    await act(async () => {
      zoomVal!.click();
    });
    expect(zoomVal?.textContent).toBe('75%');
    expect(localStorage.getItem('mgym.scoreZoom')).toBe('75');

    await act(async () => {
      root.unmount();
    });
    host.remove();
  });
});

describe('es-AR i18n formatting & client invariant checks', () => {
  it('formats notas/s in es-AR locale (never raw NPS) and converts C-D-E <-> Do-Re-Mi', () => {
    const formatted = formatNotasPorSegundo(4.2);
    expect(formatted).toContain('notas/s');
    expect(formatted).not.toMatch(/NPS/i);
    expect(formatMmSs(72)).toBe('1:12');
    expect(formatNoteName('D', 'doremi')).toBe('Re');
    expect(formatNoteName('Gb', 'doremi')).toBe('Solb');
    expect(formatNoteName('A7b9', 'doremi')).toBe('La7b9');
    expect(formatNoteName('D', 'cde')).toBe('D');
  });

  it('validates golden routine cleanly and flags I11 pain_restricted high-intensity violation', () => {
    const ok = validateRoundsPreview(
      GOLDEN_OFFLINE_MANIFEST.rounds,
      GOLDEN_OFFLINE_MANIFEST.total_duration_s,
      false
    );
    expect(ok).toHaveLength(0);

    const painViolations = validateRoundsPreview(
      GOLDEN_OFFLINE_MANIFEST.rounds,
      GOLDEN_OFFLINE_MANIFEST.total_duration_s,
      true
    );
    expect(painViolations.some((v) => v.code === 'I11_PAIN_SAFETY')).toBe(true);
  });
});
