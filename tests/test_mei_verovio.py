"""Live MEI 5.1 XML, Invariant I13/I14/I15, and Node 20 Verovio 6.4.1 Rendering Suite.

Fetches `/v1/routines/{id}/score` for all seeded routines on http://localhost:8080, validates:
- Draft 2020-12 `manifest.v1.json` conformance
- MEI 5.1 XML well-formedness via `defusedxml` (forbid DTD/entities/external)
- I15: Canonical Unicode NFC SHA-256 `content_hash` parity (`<altId>`, `RoutineDetail`, `ETag`) & zero forbidden tags
- I14: Exact dual-staff guitar/bass pitch parity (`MIDI(pname, accid, oct) == open_midi[course] + fret`)
- I13: Live Node 20 (`v20.19.5`) + `frontend/node_modules/verovio` (`6.4.1`) `renderToSVG` & `renderToTimemap` parity
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as DefusedET
import httpx
import pytest

from conftest import REPO_ROOT, assert_matches_schema

MEI_NS = "http://www.music-encoding.org/ns/mei"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
ALTID_RE = re.compile(r'(<altId\b[^>]*\btype=["\']content_hash["\'][^>]*>)(.*?)(</altId>)', re.DOTALL)

FORBIDDEN_TAGS = frozenset({"svg", "graphic", "fig", "symboltable", "script", "foreignobject"})
PNAME_TO_PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
ACCID_OFFSET = {"": 0, "n": 0, "s": 1, "ss": 2, "x": 2, "f": -1, "ff": -2}

STANDARD_TUNINGS: dict[str, dict[int, int]] = {
    "guitar.standard": {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40},
    "guitar.drop.D": {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 38},
    "bass.standard": {1: 43, 2: 38, 3: 33, 4: 28},
}


def _find_node20() -> str:
    candidates = [
        Path.home() / ".nvm/versions/node/v20.19.5/bin/node",
        Path("/usr/local/bin/node"),
    ]
    nvm_dir = Path.home() / ".nvm/versions/node"
    if nvm_dir.is_dir():
        for d in sorted(nvm_dir.glob("v20.*"), reverse=True):
            candidates.insert(0, d / "bin/node")
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return str(c)
    found = shutil.which("node")
    assert found, "Node 20 binary not found!"
    return found


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[1] if "}" in tag else tag


def _mei_note_to_midi(pname: str, oct_str: str, accid: str = "") -> int:
    pc = PNAME_TO_PC[pname.lower()]
    off = ACCID_OFFSET.get(accid.lower(), 0)
    return (int(oct_str) + 1) * 12 + pc + off


def _extract_tuning_map(mdiv_elem: Any) -> dict[int, int]:
    """Parse <tuning> from staffDef n='2' inside a round mdiv."""
    for sdef in mdiv_elem.iter(f"{{{MEI_NS}}}staffDef"):
        if sdef.attrib.get("n") == "2":
            tuning = sdef.find(f"{{{MEI_NS}}}tuning")
            if tuning is None:
                continue
            std = tuning.attrib.get("tuning.standard")
            if std and std in STANDARD_TUNINGS:
                return dict(STANDARD_TUNINGS[std])
            custom: dict[int, int] = {}
            for course in tuning.findall(f"{{{MEI_NS}}}course"):
                n = int(course.attrib["n"])
                custom[n] = _mei_note_to_midi(
                    course.attrib["pname"],
                    course.attrib["oct"],
                    course.attrib.get("accid") or course.attrib.get("accid.ges") or "",
                )
            if custom:
                return custom
    return dict(STANDARD_TUNINGS["guitar.standard"])


def _compute_canonical_hash(mei_xml: str) -> str:
    nfc = unicodedata.normalize("NFC", mei_xml)
    emptied = ALTID_RE.sub(r"\1\3", nfc, count=1)
    return "sha256:" + hashlib.sha256(emptied.encode("utf-8")).hexdigest()


def test_seeded_routines_mei51_i14_i15_and_verovio641_i13(
    http_client: httpx.Client,
    lucia_auth: dict,
) -> None:
    """Validate EVERY seeded preset routine's MEI 5.1 XML, I14 pitch/TAB parity, I15 hash/safety, and Verovio 6.4.1 I13."""
    list_resp = http_client.get("/v1/routines", headers=lucia_auth["headers"])
    assert list_resp.status_code == 200
    presets = [r for r in list_resp.json()["items"] if r.get("is_catalog_preset")]
    assert len(presets) >= 8, f"Expected >= 8 seeded presets, got {len(presets)}"

    node20 = _find_node20()
    verifier_script = Path(__file__).resolve().parent / "verovio_verify.mjs"
    assert verifier_script.is_file()

    # Check every preset routine (all 8 including guitar & bass `bajo-fundamentos-30`)
    checked_slugs: set[str] = set()
    for summary in presets:
        rid = summary["id"]
        slug = summary.get("slug") or rid
        checked_slugs.add(slug)

        detail_resp = http_client.get(f"/v1/routines/{rid}", headers=lucia_auth["headers"])
        assert detail_resp.status_code == 200, f"[{slug}] GET routine detail failed"
        detail = detail_resp.json()
        manifest = detail["manifest"]
        assert_matches_schema(manifest, "manifest.v1.json")

        score_resp = http_client.get(f"/v1/routines/{rid}/score", headers=lucia_auth["headers"])
        assert score_resp.status_code == 200, f"[{slug}] GET /score failed"
        assert "application/mei+xml" in score_resp.headers.get("content-type", "")
        mei_xml = score_resp.text

        # --- I15: Zero forbidden patterns/tags & exact canonical SHA-256 hash ---
        assert "<!DOCTYPE" not in mei_xml.upper(), f"[{slug}] DOCTYPE forbidden (I15)"
        assert "<!ENTITY" not in mei_xml.upper(), f"[{slug}] ENTITY forbidden (I15)"
        computed_hash = _compute_canonical_hash(mei_xml)
        assert computed_hash == detail["content_hash"], (
            f"[{slug}] content_hash mismatch: computed={computed_hash}, detail={detail['content_hash']}"
        )
        assert computed_hash in (score_resp.headers.get("etag") or ""), (
            f"[{slug}] ETag does not match content_hash: {score_resp.headers.get('etag')}"
        )

        # Conditional GET 304 check
        r304 = http_client.get(
            f"/v1/routines/{rid}/score",
            headers={**lucia_auth["headers"], "If-None-Match": score_resp.headers["etag"]},
        )
        assert r304.status_code == 304, f"[{slug}] Expected 304 on matching If-None-Match"

        # Parse with defusedxml
        root = DefusedET.fromstring(
            mei_xml.encode("utf-8"),
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
        assert root.tag == f"{{{MEI_NS}}}mei", f"[{slug}] Root must be MEI 5.1 <mei>"
        assert root.attrib.get("meiversion") == "5.1", f"[{slug}] Expected meiversion=5.1"

        embedded_hash = None
        for elem in root.iter():
            lname = _local_name(elem.tag).lower()
            assert lname not in FORBIDDEN_TAGS, f"[{slug}] I15 forbidden tag <{lname}> found"
            if lname == "altid" and elem.attrib.get("type") == "content_hash":
                embedded_hash = (elem.text or "").strip()
        assert embedded_hash == computed_hash, f"[{slug}] <altId> hash mismatch"

        # --- I14: Exact MIDI == open_midi[course] + fret for EVERY dual-staff note ---
        round_mdivs = [
            m for m in root.iter(f"{{{MEI_NS}}}mdiv") if m.attrib.get("type") == "round"
        ]
        assert len(round_mdivs) == len(manifest["rounds"]), (
            f"[{slug}] Round count mismatch: MEI={len(round_mdivs)}, manifest={len(manifest['rounds'])}"
        )

        total_notes_checked = 0
        for mdiv in round_mdivs:
            tuning_map = _extract_tuning_map(mdiv)
            staff1_notes: dict[str, int] = {}
            staff2_notes: dict[str, tuple[int, int]] = {}
            for staff in mdiv.iter(f"{{{MEI_NS}}}staff"):
                sn = staff.attrib.get("n")
                for note in staff.iter(f"{{{MEI_NS}}}note"):
                    nid = note.attrib.get(XML_ID)
                    if not nid:
                        continue
                    if sn == "1":
                        acc = note.attrib.get("accid") or note.attrib.get("accid.ges") or ""
                        staff1_notes[nid] = _mei_note_to_midi(note.attrib["pname"], note.attrib["oct"], acc)
                    elif sn == "2":
                        course = int(note.attrib["tab.course"])
                        fret = int(note.attrib["tab.fret"])
                        staff2_notes[nid] = (course, fret)

            assert len(staff1_notes) > 0, f"[{slug}] Round {mdiv.attrib.get(XML_ID)} has zero staff 1 notes"
            assert len(staff1_notes) == len(staff2_notes), (
                f"[{slug}] Dual-staff note count mismatch in {mdiv.attrib.get(XML_ID)}"
            )
            for nid, midi_pitch in staff1_notes.items():
                tab_id = f"{nid}t"
                assert tab_id in staff2_notes, f"[{slug}] Missing TAB mirror note {tab_id}"
                course, fret = staff2_notes[tab_id]
                assert course in tuning_map, f"[{slug}] Invalid tab.course={course} for tuning={tuning_map}"
                expected_midi = tuning_map[course] + fret
                assert midi_pitch == expected_midi, (
                    f"[{slug}] I14 PITCH/TAB MISMATCH on {nid}: staff1 MIDI={midi_pitch} != "
                    f"open[{course}]({tuning_map[course]}) + fret({fret}) = {expected_midi}"
                )
                total_notes_checked += 1
        assert total_notes_checked > 0

        # --- I13: Live Node 20 Verovio 6.4.1 renderToSVG + renderToTimemap parity ---
        proc = subprocess.run(
            [node20, str(verifier_script)],
            input=json.dumps({"mei_xml": mei_xml, "manifest": manifest}),
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"[{slug}] Verovio Node 20 verifier failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
        vrv_report = json.loads(proc.stdout)
        assert vrv_report["version"].startswith("6.4.1"), f"Expected Verovio 6.4.1, got {vrv_report['version']}"

        for rr in vrv_report["rounds"]:
            assert rr["loaded"] is True, f"[{slug}/{rr['round_id']}] Verovio loadData failed"
            assert rr["has_svg_root"] is True and rr["svg_len"] > 500, f"[{slug}/{rr['round_id']}] Empty/invalid SVG"
            assert rr["has_script_tag"] is False, f"[{slug}/{rr['round_id']}] <script> found in Verovio SVG"
            assert not rr["missing_svg_ids"], f"[{slug}/{rr['round_id']}] Missing note IDs in SVG: {rr['missing_svg_ids'][:5]}"
            assert rr["timemap_entries"] > 0, f"[{slug}/{rr['round_id']}] Empty Verovio timemap (I13)"
            assert rr["monotonic"] is True, f"[{slug}/{rr['round_id']}] Non-monotonic timemap timestamps (I13)"
            assert not rr["missing_timemap_ids"], (
                f"[{slug}/{rr['round_id']}] Manifest note IDs missing from Verovio timemap (I13): "
                f"{rr['missing_timemap_ids'][:5]}"
            )
            assert not rr["qstamp_mismatches"], (
                f"[{slug}/{rr['round_id']}] Verovio qstamp vs manifest.q timing drift (I13): "
                f"{rr['qstamp_mismatches'][:5]}"
            )

    assert "bajo-fundamentos-30" in checked_slugs, f"Expected bass preset checked, got {checked_slugs}"
