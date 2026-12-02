import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import createVerovioModule from 'verovio/wasm';
import { VerovioToolkit } from 'verovio/esm';
import { GOLDEN_OFFLINE_MANIFEST } from '../api/demoFallback';
import { validateRoundsPreview } from '../engine';
import { formatMmSs, formatNotasPorSegundo, formatNoteName } from '../i18n/esAR';
import { buildFallbackDualSvg } from '../mei/fallbackTabSvg';
import { sanitizeVerovioSvg } from '../mei/sanitizeSvg';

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
  });
  it('strips malicious script, foreignObject, iframe and inline event handlers while keeping MEI note ids', () => {
    const hostileSvg = `
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100" onload="alert(1)">
        <script>window.__xss = true;</script>
        <foreignObject width="100" height="50"><body xmlns="http://www.w3.org/1999/xhtml"><img src=x onerror=alert(2)></body></foreignObject>
        <g id="r01-x1234-m1n1" class="note" onclick="evil()"><ellipse cx="20" cy="20" rx="5" ry="4"/></g>
        <g id="r01-x1234-m1n1t" class="note tab-note"><text x="20" y="60">5</text></g>
      </svg>
    `;
    const clean = sanitizeVerovioSvg(hostileSvg);
    expect(clean).not.toContain('<script');
    expect(clean).not.toContain('foreignObject');
    expect(clean).not.toContain('onload');
    expect(clean).not.toContain('onclick');
    expect(clean).not.toContain('onerror');
    expect(clean).toContain('id="r01-x1234-m1n1"');
    expect(clean).toContain('id="r01-x1234-m1n1t"');
  });

  it('generates dual staff + TAB fallback SVG with matching note and tab_note ids', () => {
    const round = GOLDEN_OFFLINE_MANIFEST.rounds[0];
    const svg = sanitizeVerovioSvg(buildFallbackDualSvg(round, 'guitar_6', 'dual'));
    expect(svg).toContain('id="r01-x1234-m1n1"');
    expect(svg).toContain('id="r01-x1234-m1n1t"');
    expect(svg).toContain('TAB');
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
