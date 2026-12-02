/**
 * Music Gym QA — Node 20 Verovio 6.4.1 Live MEI Rendering & I13 Timing Parity Verifier.
 * Reads JSON payload on stdin: { mei_xml: string, manifest: object }
 * Uses frontend/node_modules/verovio (6.4.1) to verify:
 *   1. Verovio toolkit version starts with 6.4.1
 *   2. Every round renders cleanly via mdivXPathQuery + expandNever: true -> valid SVG
 *   3. Every manifest note_id and tab_note_id exists in the rendered SVG
 *   4. renderToTimemap({ includeMeasures: true, includeRests: false }) produces non-empty
 *      monotonic timing entries matching manifest note count & duration proportions (I13).
 */

import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const frontendModules = path.resolve(
  path.dirname(new URL(import.meta.url).pathname),
  '../frontend/node_modules/verovio'
);

const wasmMod = await import(pathToFileURL(path.join(frontendModules, 'dist/verovio-module.mjs')).href);
const esmMod = await import(pathToFileURL(path.join(frontendModules, 'dist/verovio.mjs')).href);

const createVerovioModule = wasmMod.default ?? wasmMod;
const VerovioToolkit = esmMod.VerovioToolkit ?? esmMod.default;

const rawInput = fs.readFileSync(0, 'utf-8');
const { mei_xml, manifest } = JSON.parse(rawInput);

const vrvMod = await createVerovioModule();
const tk = new VerovioToolkit(vrvMod);
const version = tk.getVersion();

const roundReports = [];
for (const rnd of manifest.rounds) {
  tk.setOptions({
    scale: 44,
    pageWidth: 1180,
    pageHeight: 1400,
    breaks: 'auto',
    footer: 'none',
    header: 'none',
    svgViewBox: true,
    expandNever: true,
    mdivXPathQuery: `//mdiv[@xml:id='${rnd.round_id}']`,
  });

  const loaded = tk.loadData(mei_xml);
  const svg = loaded ? tk.renderToSVG(1) : '';
  const timemap = loaded ? tk.renderToTimemap({ includeMeasures: true, includeRests: false }) : [];

  const missingNoteIds = [];
  for (const n of rnd.notes) {
    if (!svg.includes(`id="${n.note_id}"`)) missingNoteIds.push(n.note_id);
    if (!svg.includes(`id="${n.tab_note_id}"`)) missingNoteIds.push(n.tab_note_id);
  }

  // Extract unique note IDs & qstamp map appearing in Verovio timemap `on` arrays
  const timemapOnIds = new Set();
  const timemapQstampById = new Map();
  const onsetTimes = [];
  for (const ev of timemap) {
    if (Array.isArray(ev.on) && ev.on.length > 0) {
      onsetTimes.push(Number(ev.tstamp));
      for (const id of ev.on) {
        timemapOnIds.add(id);
        if (typeof ev.qstamp === 'number' && !timemapQstampById.has(id)) {
          timemapQstampById.set(id, ev.qstamp);
        }
      }
    }
  }

  // Verify monotonic non-decreasing timemap timestamps
  let monotonic = true;
  for (let i = 1; i < onsetTimes.length; i++) {
    if (onsetTimes[i] < onsetTimes[i - 1] - 1e-6) {
      monotonic = false;
      break;
    }
  }

  const missingTimemapIds = [];
  const qstampMismatches = [];
  for (const n of rnd.notes) {
    if (!timemapOnIds.has(n.note_id)) missingTimemapIds.push(n.note_id);
    if (!timemapOnIds.has(n.tab_note_id)) missingTimemapIds.push(n.tab_note_id);
    if (typeof n.q === 'number' && timemapQstampById.has(n.note_id)) {
      const qDiff = Math.abs(timemapQstampById.get(n.note_id) - n.q);
      if (qDiff > 0.05) {
        qstampMismatches.push({ note_id: n.note_id, manifest_q: n.q, verovio_qstamp: timemapQstampById.get(n.note_id) });
      }
    }
  }

  roundReports.push({
    round_id: rnd.round_id,
    loaded: Boolean(loaded),
    svg_len: svg.length,
    has_svg_root: svg.includes('<svg'),
    has_script_tag: /<script/i.test(svg),
    expected_notes: rnd.notes.length,
    missing_svg_ids: missingNoteIds,
    timemap_entries: timemap.length,
    timemap_on_count: timemapOnIds.size,
    missing_timemap_ids: missingTimemapIds,
    qstamp_mismatches: qstampMismatches,
    monotonic,
  });
}

process.stdout.write(JSON.stringify({ version, rounds: roundReports }));
