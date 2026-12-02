/**
 * Music Gym — Mandatory DOMPurify SVG Sanitizer (Security Invariant)
 * Every Verovio-rendered SVG MUST pass through sanitizeVerovioSvg() before touching the DOM.
 * Strips <script>, <foreignObject>, <iframe>, event handlers (onload, onclick, etc.),
 * and javascript: URIs while preserving MEI/Verovio note xml:id attributes for cursor sync.
 */

import DOMPurify from 'dompurify';

export function sanitizeVerovioSvg(rawSvg: string): string {
  if (!rawSvg) return '';
  return DOMPurify.sanitize(rawSvg, {
    USE_PROFILES: { svg: true, svgFilters: true },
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
      'xlink:href',
    ],
    ADD_ATTR: ['viewBox', 'preserveAspectRatio', 'id', 'class', 'data-id', 'data-n'],
  });
}
