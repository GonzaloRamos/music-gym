/**
 * Music Gym — Security-Hardened DOMPurify SVG Sanitizer for Verovio 6.4.1
 *
 * Verovio 6.4.1 renders all SMuFL glyphs (clefs, time signatures, noteheads,
 * flags, accidentals, pick strokes) via <use xlink:href="#..."/> referencing
 * <defs> inside the same SVG document.
 *
 * Security invariant:
 * - Strips <script>, <foreignObject>, <iframe>, <object>, <embed>, and all on* event handlers.
 * - Allows `href` / `xlink:href` ONLY on `<use>` elements AND ONLY when the value
 *   strictly matches `^#[A-Za-z0-9_.:-]+$` (same-document fragment reference).
 * - Blocks ALL `javascript:`, `data:`, `http://`, `https://`, `//`, and external URIs!
 */

import DOMPurify from 'dompurify';

const SAFE_FRAGMENT_RE = /^#[A-Za-z0-9_.:-]+$/;

let hookInstalled = false;

function ensureSvgUseFragmentHook(): void {
  if (hookInstalled) return;
  hookInstalled = true;

  DOMPurify.addHook('uponSanitizeAttribute', (node, data) => {
    const attrName = data.attrName.toLowerCase();
    if (attrName !== 'href' && attrName !== 'xlink:href') return;

    const tagName = node.tagName ? node.tagName.toLowerCase() : '';
    const value = (data.attrValue ?? '').trim();

    if (tagName === 'use' && SAFE_FRAGMENT_RE.test(value)) {
      data.keepAttr = true;
      data.forceKeepAttr = true;
      return;
    }

    // Reject any non-<use> href or any external / javascript: / data: URI
    data.keepAttr = false;
    data.forceKeepAttr = false;
    data.attrValue = '';
  });
}

export function sanitizeVerovioSvg(rawSvg: string): string {
  if (!rawSvg) return '';
  ensureSvgUseFragmentHook();

  const cleaned = DOMPurify.sanitize(rawSvg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    ADD_TAGS: ['use'],
    FORBID_TAGS: [
      'script',
      'foreignObject',
      'iframe',
      'object',
      'embed',
      'audio',
      'video',
      'link',
      'meta',
    ],
    FORBID_ATTR: [
      'onload',
      'onerror',
      'onclick',
      'onmouseover',
      'onfocus',
      'onanimationstart',
    ],
    ADD_ATTR: [
      'viewBox',
      'preserveAspectRatio',
      'id',
      'class',
      'data-id',
      'data-n',
      'href',
      'xlink:href',
      'xmlns:xlink',
    ],
  });

  // Also mirror safe internal xlink:href="#..." to SVG2 href="#..." on <use> for universal rendering
  return cleaned.replace(
    /<use([^>]*?)\sxlink:href="(#[A-Za-z0-9_.:-]+)"(?![^>]*\shref=)/g,
    '<use$1 xlink:href="$2" href="$2"'
  );
}
