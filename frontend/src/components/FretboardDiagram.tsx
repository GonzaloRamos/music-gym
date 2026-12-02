/**
 * Music Gym — Precision SVG Fretboard Visualizer
 * Used in F7 Music Theory Query helper and calibration/round previews.
 * Supports 6-string guitar & 4-string bass, highlights root vs chord/scale tones, colorblind-safe.
 */

import React from 'react';
import type { InstrumentType, NoteNaming } from '../types/api';
import { formatNoteName } from '../i18n/esAR';

export interface FretDot {
  course: number; // 1 = highest-pitched string, N = lowest-pitched string
  fret: number;
  label?: string;
  isRoot?: boolean;
}

interface FretboardDiagramProps {
  instrument: InstrumentType;
  dots: FretDot[];
  noteNaming: NoteNaming;
  maxFret?: number;
  title?: string;
}

export const FretboardDiagram: React.FC<FretboardDiagramProps> = ({
  instrument,
  dots,
  noteNaming,
  maxFret = 15,
  title = 'Posiciones en el diapasón',
}) => {
  const stringCount = instrument === 'bass_4' ? 4 : 6;
  const labels = instrument === 'bass_4' ? ['G', 'D', 'A', 'E'] : ['E', 'B', 'G', 'D', 'A', 'E'];
  const leftPad = 48;
  const fretW = 46;
  const topPad = 24;
  const rowGap = 24;
  const width = leftPad + (maxFret + 1) * fretW + 16;
  const height = topPad + (stringCount - 1) * rowGap + 34;
  const inlayFrets = new Set([3, 5, 7, 9, 12, 15]);

  return (
    <div style={{ overflowX: 'auto' }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        width="100%"
        style={{ minWidth: 520, maxHeight: 220, display: 'block' }}
        role="img"
        aria-label={title}
      >
        {/* Neck background */}
        <rect
          x={leftPad}
          y={topPad - 8}
          width={maxFret * fretW}
          height={(stringCount - 1) * rowGap + 16}
          rx={4}
          fill="var(--surface-elevated)"
          stroke="var(--line-strong)"
        />

        {/* Nut */}
        <line
          x1={leftPad}
          y1={topPad - 8}
          x2={leftPad}
          y2={topPad + (stringCount - 1) * rowGap + 8}
          stroke="var(--ink)"
          strokeWidth={4}
        />

        {/* Frets + inlay markers */}
        {Array.from({ length: maxFret }, (_, idx) => {
          const fretNum = idx + 1;
          const x = leftPad + fretNum * fretW;
          const midX = x - fretW / 2;
          const midY = topPad + ((stringCount - 1) * rowGap) / 2;
          return (
            <g key={fretNum}>
              <line
                x1={x}
                y1={topPad - 8}
                x2={x}
                y2={topPad + (stringCount - 1) * rowGap + 8}
                stroke="var(--line-strong)"
                strokeWidth={1.3}
              />
              {inlayFrets.has(fretNum) && (
                <circle
                  cx={midX}
                  cy={midY}
                  r={fretNum === 12 ? 5 : 3.5}
                  fill="var(--line-strong)"
                  opacity={0.45}
                />
              )}
              <text
                x={midX}
                y={topPad + (stringCount - 1) * rowGap + 24}
                textAnchor="middle"
                fontFamily="Ubuntu Sans Mono, monospace"
                fontSize={11}
                fill="var(--muted)"
              >
                {fretNum}
              </text>
            </g>
          );
        })}

        {/* Strings */}
        {labels.map((lbl, idx) => {
          const y = topPad + idx * rowGap;
          const thickness = 1 + idx * 0.35;
          return (
            <g key={idx}>
              <line
                x1={leftPad}
                y1={y}
                x2={leftPad + maxFret * fretW}
                y2={y}
                stroke="var(--ink-secondary)"
                strokeWidth={thickness}
                opacity={0.7}
              />
              <text
                x={18}
                y={y + 4}
                textAnchor="middle"
                fontFamily="Ubuntu Sans Mono, monospace"
                fontSize={11}
                fontWeight={700}
                fill="var(--muted)"
              >
                {formatNoteName(lbl, noteNaming)}
              </text>
            </g>
          );
        })}

        {/* Highlighted note dots */}
        {dots
          .filter((d) => d.course >= 1 && d.course <= stringCount && d.fret >= 0 && d.fret <= maxFret)
          .map((d, idx) => {
            const y = topPad + (d.course - 1) * rowGap;
            const x = d.fret === 0 ? leftPad - 13 : leftPad + (d.fret - 0.5) * fretW;
            const fill = d.isRoot ? 'var(--ai-orange)' : 'var(--petrol)';
            return (
              <g key={`${d.course}-${d.fret}-${idx}`}>
                <circle cx={x} cy={y} r={10} fill={fill} stroke="var(--surface-card)" strokeWidth={1.6} />
                <text
                  x={x}
                  y={y + 3.8}
                  textAnchor="middle"
                  fontFamily="Ubuntu Sans Mono, monospace"
                  fontSize={9.5}
                  fontWeight={700}
                  fill="#ffffff"
                >
                  {d.label ? formatNoteName(d.label, noteNaming) : String(d.fret)}
                </text>
              </g>
            );
          })}
      </svg>
    </div>
  );
};
