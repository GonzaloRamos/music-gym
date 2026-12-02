"""OWASP XXE & MEI 5.1 XML Safety Guard (defusedxml + I15 tag/DTD prohibition + canonical hash)."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from defusedxml import ElementTree as DefusedET
from defusedxml.common import DefusedXmlException

MAX_MEI_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_MEI_NODES = 25_000

_FORBIDDEN_RAW_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"<!\s*DOCTYPE\b", re.IGNORECASE), "<!DOCTYPE> is forbidden (XXE/I15)"),
    (re.compile(r"<!\s*ENTITY\b", re.IGNORECASE), "<!ENTITY> is forbidden (XXE/I15)"),
    (re.compile(r"<\s*(?:[a-z0-9_-]+:)?svg\b", re.IGNORECASE), "<svg> is forbidden in MEI (I15)"),
    (re.compile(r"<\s*(?:[a-z0-9_-]+:)?graphic\b", re.IGNORECASE), "<graphic> is forbidden in MEI (I15)"),
    (re.compile(r"<\s*(?:[a-z0-9_-]+:)?fig\b", re.IGNORECASE), "<fig> is forbidden in MEI (I15)"),
    (re.compile(r"<\s*(?:[a-z0-9_-]+:)?symbolTable\b", re.IGNORECASE), "<symbolTable> is forbidden in MEI (I15)"),
    (re.compile(r"<\s*(?:[a-z0-9_-]+:)?script\b", re.IGNORECASE), "<script> is forbidden in MEI (I15)"),
]

_FORBIDDEN_LOCAL_TAGS = frozenset({"svg", "graphic", "fig", "symboltable", "script", "foreignobject"})
_ALTID_RE = re.compile(
    r'(<altId\b[^>]*\btype=["\']content_hash["\'][^>]*>)(.*?)(</altId>)',
    re.DOTALL,
)


@dataclass(slots=True)
class MeiSafetyResult:
    valid: bool
    violations: list[dict[str, str]]
    content_hash: str | None = None
    node_count: int = 0


def compute_canonical_mei_hash(mei_xml: str) -> str:
    """Compute canonical SHA-256 hash per contracts/ENGINE_ABI.md Sec. 4."""
    normalized = unicodedata.normalize("NFC", mei_xml)
    emptied = _ALTID_RE.sub(r"\1\3", normalized)
    digest = hashlib.sha256(emptied.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1].lower()
    return tag.lower()


def validate_mei_safety(
    mei_xml: str,
    *,
    max_bytes: int = MAX_MEI_BYTES,
    max_nodes: int = MAX_MEI_NODES,
    verify_hash: bool = True,
) -> MeiSafetyResult:
    """Strictly validate MEI XML against XXE, entity expansion, forbidden tags, size/node caps, and hash."""
    violations: list[dict[str, str]] = []
    if not isinstance(mei_xml, str) or not mei_xml.strip():
        return MeiSafetyResult(
            valid=False,
            violations=[{"code": "I15_MEI_SCHEMA_INTEGRITY", "path": "$", "message": "Empty MEI XML"}],
        )

    raw_bytes = mei_xml.encode("utf-8")
    if len(raw_bytes) > max_bytes:
        return MeiSafetyResult(
            valid=False,
            violations=[
                {
                    "code": "I15_MEI_SCHEMA_INTEGRITY",
                    "path": "$",
                    "message": f"MEI XML exceeds {max_bytes} byte limit",
                }
            ],
        )

    for pattern, msg in _FORBIDDEN_RAW_PATTERNS:
        if pattern.search(mei_xml):
            violations.append({"code": "I15_MEI_SCHEMA_INTEGRITY", "path": "xml", "message": msg})

    if violations:
        return MeiSafetyResult(valid=False, violations=violations)

    try:
        root = DefusedET.fromstring(
            raw_bytes,
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
    except (DefusedXmlException, Exception) as exc:
        return MeiSafetyResult(
            valid=False,
            violations=[
                {
                    "code": "I15_MEI_SCHEMA_INTEGRITY",
                    "path": "xml",
                    "message": f"XML parse/XXE safety failure: {exc.__class__.__name__}",
                }
            ],
        )

    if _local_name(root.tag) != "mei":
        violations.append(
            {
                "code": "I15_MEI_SCHEMA_INTEGRITY",
                "path": "root",
                "message": f"Root tag must be <mei>, got <{root.tag}>",
            }
        )

    node_count = 0
    embedded_hash: str | None = None
    for elem in root.iter():
        node_count += 1
        if node_count > max_nodes:
            violations.append(
                {
                    "code": "I15_MEI_SCHEMA_INTEGRITY",
                    "path": "xml",
                    "message": f"MEI XML exceeds node limit ({max_nodes})",
                }
            )
            break
        lname = _local_name(elem.tag)
        if lname in _FORBIDDEN_LOCAL_TAGS:
            violations.append(
                {
                    "code": "I15_MEI_SCHEMA_INTEGRITY",
                    "path": lname,
                    "message": f"Forbidden element <{lname}> in MEI document",
                }
            )
        if lname == "altid" and elem.attrib.get("type") == "content_hash":
            embedded_hash = (elem.text or "").strip()

    computed_hash = compute_canonical_mei_hash(mei_xml)
    if verify_hash and embedded_hash and embedded_hash != computed_hash:
        violations.append(
            {
                "code": "I15_MEI_SCHEMA_INTEGRITY",
                "path": "meiHead.altId",
                "message": f"Embedded content_hash {embedded_hash} does not match computed {computed_hash}",
            }
        )

    return MeiSafetyResult(
        valid=len(violations) == 0,
        violations=violations,
        content_hash=computed_hash,
        node_count=node_count,
    )
