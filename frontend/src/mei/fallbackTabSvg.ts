/**
 * Music Gym — Graceful Dual Staff + TAB SVG Fallback Renderer
 * Paints immediately while Verovio 6.4.1 WASM initializes in the Web Worker (or in headless/test runs).
 * Uses the exact same note xml:ids (`note.note_id` and `note.tab_note_id`) so rAF cursor highlighting works identically!
 */

import type { InstrumentType, ManifestRound } from '../types/api';

function escapeXml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function buildFallbackDualSvg(
  round: ManifestRound,
  instrument: InstrumentType,
  showMode: 'dual' | 'tab' | 'staff'
): string {
  const stringCount = instrument === 'bass_4' ? 4 : 6;
  const stringLabels = instrument === 'bass_4' ? ['G', 'D', 'A', 'E'] : ['e', 'B', 'G', 'D', 'A', 'E'];
  const notes = round.notes;
  const noteCount = Math.max(1, notes.length);
  const leftPad = 68;
  const rightPad = 28;
  const stepX = Math.max(38, Math.min(62, Math.floor(780 / noteCount)));
  const width = Math.max(640, leftPad + noteCount * stepX + rightPad);

  const showStaff = showMode === 'dual' || showMode === 'staff';
  const showTab = showMode === 'dual' || showMode === 'tab';

  const staffTop = 28;
  const staffLineGap = 11;
  const staffHeight = staffLineGap * 4;
  const tabTop = showStaff ? staffTop + staffHeight + 44 : 28;
  const tabLineGap = 15;
  const tabHeight = tabLineGap * (stringCount - 1);
  const totalHeight = (showTab ? tabTop + tabHeight : staffTop + staffHeight) + 34;

  const parts: string[] = [];
  parts.push(
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${totalHeight}" width="100%" height="${totalHeight}" role="img" aria-label="Partitura y tablatura de ${escapeXml(round.label)}">`
  );

  // Repeat barlines
  const barEndX = width - rightPad + 8;
  const topY = showStaff ? staffTop : tabTop;
  const botY = showTab ? tabTop + tabHeight : staffTop + staffHeight;
  parts.push(
    `<line x1="${leftPad - 12}" y1="${topY}" x2="${leftPad - 12}" y2="${botY}" stroke="currentColor" stroke-width="2.5"/>`
  );
  parts.push(
    `<line x1="${barEndX}" y1="${topY}" x2="${barEndX}" y2="${botY}" stroke="currentColor" stroke-width="2.5"/>`
  );

  // Staff 1: Standard 5-line notation
  if (showStaff) {
    for (let i = 0; i < 5; i++) {
      const y = staffTop + i * staffLineGap;
      parts.push(
        `<line x1="${leftPad - 12}" y1="${y}" x2="${barEndX}" y2="${y}" stroke="currentColor" stroke-width="1" opacity="0.55"/>`
      );
    }
    const clefText = instrument === 'bass_4' ? 'F8↓' : 'G8↓';
    parts.push(
      `<text x="16" y="${staffTop + 28}" font-family="Lato, sans-serif" font-size="14" font-weight="900" fill="currentColor">${clefText}</text>`
    );
    parts.push(
      `<text x="44" y="${staffTop + 20}" font-family="Ubuntu Sans Mono, monospace" font-size="12" font-weight="700" fill="currentColor">${round.meter_count}/${round.meter_unit}</text>`
    );

    const minMidi = instrument === 'bass_4' ? 28 : 40;
    const maxMidi = instrument === 'bass_4' ? 56 : 74;

    notes.forEach((n, idx) => {
      const x = leftPad + idx * stepX + stepX * 0.45;
      const ratio = Math.max(0, Math.min(1, (n.midi - minMidi) / Math.max(1, maxMidi - minMidi)));
      const y = staffTop + staffHeight - ratio * staffHeight;
      const pickMark = n.artic === 'dnbow' ? '⊓' : n.artic === 'upbow' ? '∨' : n.artic === 'hammer' ? 'H' : n.artic === 'pull' ? 'P' : '';
      parts.push(
        `<g id="${escapeXml(n.note_id)}" class="note" data-qstamp="${n.qstamp}">` +
          `<ellipse cx="${x}" cy="${y.toFixed(1)}" rx="5.2" ry="3.8" transform="rotate(-18 ${x} ${y.toFixed(1)})" fill="currentColor"/>` +
          `<line x1="${(x + 4.8).toFixed(1)}" y1="${y.toFixed(1)}" x2="${(x + 4.8).toFixed(1)}" y2="${(y - 22).toFixed(1)}" stroke="currentColor" stroke-width="1.3"/>` +
          (pickMark
            ? `<text x="${x}" y="${staffTop - 7}" text-anchor="middle" font-family="Ubuntu Sans Mono, monospace" font-size="10" fill="currentColor" opacity="0.8">${pickMark}</text>`
            : '') +
          `</g>`
      );
    });
  }

  // Staff 2: Tablature (6-string guitar or 4-string bass)
  if (showTab) {
    for (let s = 0; s < stringCount; s++) {
      const y = tabTop + s * tabLineGap;
      parts.push(
        `<line x1="${leftPad - 12}" y1="${y}" x2="${barEndX}" y2="${y}" stroke="currentColor" stroke-width="1" opacity="0.5"/>`
      );
      parts.push(
        `<text x="20" y="${y + 4}" font-family="Ubuntu Sans Mono, monospace" font-size="11" font-weight="700" fill="currentColor" opacity="0.8">${stringLabels[s]}</text>`
      );
    }
    parts.push(
      `<text x="38" y="${tabTop + tabHeight / 2 + 4}" font-family="Lato, sans-serif" font-size="11" font-weight="900" fill="currentColor" opacity="0.7">TAB</text>`
    );

    notes.forEach((n, idx) => {
      const x = leftPad + idx * stepX + stepX * 0.45;
      const courseIdx = Math.max(0, Math.min(stringCount - 1, n.course - 1));
      const y = tabTop + courseIdx * tabLineGap;
      parts.push(
        `<g id="${escapeXml(n.tab_note_id)}" class="note tab-note" data-qstamp="${n.qstamp}">` +
          `<rect x="${(x - 10).toFixed(1)}" y="${(y - 8).toFixed(1)}" width="20" height="16" rx="3" fill="var(--surface-card, #ffffff)" opacity="0.92"/>` +
          `<text x="${x}" y="${(y + 4.5).toFixed(1)}" text-anchor="middle" font-family="Ubuntu Sans Mono, monospace" font-size="13" font-weight="700" fill="currentColor">${n.fret}</text>` +
          `</g>`
      );
    });
  }

  parts.push(`</svg>`);
  return parts.join('');
}
