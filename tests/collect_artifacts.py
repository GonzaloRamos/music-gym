"""Empirical Evidence Artifact Collector for Music Gym (Entrega 2 Sec. 3.2 & Sec. 7 Bonus).

Generates:
1. tests/artifacts/live_telemetry_logs.txt
   - Real redacted JSON stdout logs from `docker compose logs api worker`
   - Real live snapshots from GET /readyz, GET /v1/admin/ai-config, GET /v1/admin/ollama/models,
     GET /v1/admin/telemetry, and GET /v1/admin/audit-log.
2. tests/artifacts/ollama_bonus_capture.txt
   - Exact live local Ollama CLI execution (`ollama run qwen2.5:1.5b`) answering a real
     Music Gym data-model question in Spanish (`routine_version`, `plan.v1`, `Dm7` enharmonics),
     with wall-clock timing and model metadata (`ollama list`).
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from conftest import ARTIFACTS_DIR, BASE_URL, REPO_ROOT, login_persona

REDACT_PATTERNS = [
    (re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE), "Bearer [REDACTED_JWT]"),
    (re.compile(r"AI" + r"za[0-9A-Za-z_-]{35}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"sk-" + r"(?:ant-|proj-|live-|test-)?[0-9A-Za-z_-]{20,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"postgresql(?:\+psycopg)?://[^@\s]+@"), "postgresql://[REDACTED_CREDENTIALS]@"),
    (re.compile(r"(?:password|secret|token)\s*[:=]\s*['\"]?[^\s'\",}]+", re.IGNORECASE), "[REDACTED_SECRET]"),
]


def _redact(text: str) -> str:
    out = text
    for pat, repl in REDACT_PATTERNS:
        out = pat.sub(repl, out)
    return out


def collect_live_telemetry_logs() -> Path:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ARTIFACTS_DIR / "live_telemetry_logs.txt"

    sections: list[str] = [
        "# Music Gym — Live Server Telemetry & Fallback Traces (Entrega 2 Sec. 3.2)",
        f"# Captured at: {datetime.now(timezone.utc).isoformat()}",
        f"# Stack Base URL: {BASE_URL}",
        "",
    ]

    with httpx.Client(base_url=BASE_URL, timeout=30.0) as client:
        admin = login_persona(client, "admin")
        for label, path, hdrs in (
            ("GET /readyz", "/readyz", {}),
            ("GET /v1/admin/ai-config", "/v1/admin/ai-config", admin["headers"]),
            ("GET /v1/admin/ollama/models", "/v1/admin/ollama/models", admin["headers"]),
            ("GET /v1/admin/telemetry", "/v1/admin/telemetry", admin["headers"]),
            ("GET /v1/admin/audit-log?limit=25", "/v1/admin/audit-log?limit=25", admin["headers"]),
        ):
            r = client.get(path, headers=hdrs)
            sections.append(f"=== {label} (HTTP {r.status_code}) ===")
            try:
                sections.append(json.dumps(r.json(), indent=2, ensure_ascii=False))
            except Exception:
                sections.append(r.text)
            sections.append("")

    # Capture structured JSON stdout logs from live api and worker containers
    for svc in ("api", "worker"):
        proc = subprocess.run(
            ["docker", "compose", "logs", "--no-color", "--tail=120", svc],
            cwd=str(REPO_ROOT),
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        sections.append(f"=== docker compose logs --tail=120 {svc} (rc={proc.returncode}) ===")
        sections.append(proc.stdout or proc.stderr)
        sections.append("")

    redacted = _redact("\n".join(sections))
    out_path.write_text(redacted, encoding="utf-8")
    return out_path


def collect_ollama_bonus_capture() -> Path:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = ARTIFACTS_DIR / "ollama_bonus_capture.txt"

    prompt = (
        "Respondé en español conciso (máximo 10 líneas) sobre la arquitectura de Music Gym: "
        "1) ¿Por qué la tabla `routine_version` guarda versiones inmutables vinculadas a `mei_piece` por `content_hash`? "
        "2) ¿Por qué el esquema `plan.v1` prohíbe que el LLM emita BPM, segundos o trastes numéricos? "
        "3) Para el acorde Dm7 (D-F-A-C), mencioná su equivalente con las mismas clases de altura (F6/D) y por qué "
        "en Music Gym ese cálculo lo resuelve el motor determinístico F7 y no el texto libre del modelo."
    )

    list_proc = subprocess.run(
        ["ollama", "list"],
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )

    cmd = ["ollama", "run", "qwen2.5:1.5b", prompt]
    t0 = time.perf_counter()
    run_proc = subprocess.run(
        cmd,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    lines = [
        "# Music Gym — Bonus Local SLM (Ollama qwen2.5:1.5b) CLI Capture (Entrega 2 Sec. 7)",
        f"# Captured at: {datetime.now(timezone.utc).isoformat()}",
        f"# Wall-clock latency: {elapsed_ms} ms (exit code: {run_proc.returncode})",
        "",
        "=== Command 1: ollama list ===",
        list_proc.stdout.strip() or list_proc.stderr.strip(),
        "",
        "=== Command 2: ollama run qwen2.5:1.5b \"<Music Gym data-model prompt>\" ===",
        f"Prompt:\n{prompt}",
        "",
        "=== Model Output (100% local, zero cloud egress, $0.00) ===",
        run_proc.stdout.strip(),
        "",
    ]
    if run_proc.stderr.strip():
        lines.extend(["=== Stderr ===", run_proc.stderr.strip(), ""])

    out_path.write_text("\n".join(lines), encoding="utf-8")
    if run_proc.returncode != 0 or not run_proc.stdout.strip():
        raise RuntimeError(f"Ollama CLI bonus capture failed (rc={run_proc.returncode}): {run_proc.stderr}")
    return out_path


if __name__ == "__main__":
    import sys

    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode in ("all", "ollama"):
        p = collect_ollama_bonus_capture()
        print(f"Wrote {p} ({p.stat().st_size} bytes)")
    if mode in ("all", "telemetry"):
        p = collect_live_telemetry_logs()
        print(f"Wrote {p} ({p.stat().st_size} bytes)")
