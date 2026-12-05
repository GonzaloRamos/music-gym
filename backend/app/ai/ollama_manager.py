"""H7 Dynamic Ollama Model Manager: curated catalog merge, strict allowlist, single-pull lock & SSE."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx

from app.core.config import Settings, get_settings
from app.core.errors import ProblemError

OLLAMA_MODEL_REGEX = re.compile(r"^[a-z0-9._-]+(:[a-z0-9._-]+)?$")

# Canonical curated 6-model low-resource catalog per contracts/ENGINE_ABI.md Sec 6
CURATED_OLLAMA_CATALOG: list[dict[str, Any]] = [
    {
        "name": "qwen2.5:1.5b",
        "recommended": True,
        "size_gb": 1.0,
        "ram_required_gb": 2.0,
        "ram_badge": "light",
        "description": "Modelo por defecto recomendado (JSON estructurado preciso, ideal CPU Stage 0).",
    },
    {
        "name": "llama3.2:1b",
        "recommended": False,
        "size_gb": 1.3,
        "ram_required_gb": 1.8,
        "ram_badge": "ultra-light",
        "description": "SLM ultra-liviano de Meta, muy baja latencia en hardware modesto.",
    },
    {
        "name": "gemma3:1b",
        "recommended": False,
        "size_gb": 0.8,
        "ram_required_gb": 1.5,
        "ram_badge": "ultra-light",
        "description": "Gemma 3 1B compacto de Google (<1 GB disco, mínimo consumo de RAM).",
    },
    {
        "name": "llama3.2:3b",
        "recommended": False,
        "size_gb": 2.0,
        "ram_required_gb": 3.2,
        "ram_badge": "medium",
        "description": "Mayor capacidad de seguimiento de instrucciones en español para equipos >=4 GB RAM.",
    },
    {
        "name": "qwen2.5:3b",
        "recommended": False,
        "size_gb": 1.9,
        "ram_required_gb": 3.2,
        "ram_badge": "medium",
        "description": "Excelente obediencia de esquemas JSON y consultas teóricas F7 en español.",
    },
    {
        "name": "phi3:mini",
        "recommended": False,
        "size_gb": 2.2,
        "ram_required_gb": 3.8,
        "ram_badge": "medium",
        "description": "Phi-3 Mini de Microsoft con sólido razonamiento lógico acotado.",
    },
]

CURATED_MODEL_NAMES = frozenset(m["name"] for m in CURATED_OLLAMA_CATALOG)


def validate_ollama_model_name(model: str, *, require_curated: bool = True) -> str:
    """Strictly validate Ollama tag against regex allowlist and curated catalog (H7)."""
    if not isinstance(model, str) or len(model) == 0 or len(model) > 64:
        raise ProblemError(
            status=422,
            code="OLLAMA_MODEL_NOT_ALLOWED",
            title="Nombre de modelo Ollama inválido",
            detail="El identificador del modelo excede los límites permitidos.",
        )
    if not OLLAMA_MODEL_REGEX.fullmatch(model) or ".." in model:
        raise ProblemError(
            status=422,
            code="OLLAMA_MODEL_NOT_ALLOWED",
            title="Nombre de modelo Ollama no permitido",
            detail=f"El modelo '{model}' no cumple con el patrón estricto de seguridad.",
        )
    if require_curated and model not in CURATED_MODEL_NAMES:
        raise ProblemError(
            status=422,
            code="OLLAMA_MODEL_NOT_ALLOWED",
            title="Modelo fuera del catálogo curado",
            detail=f"El modelo '{model}' no pertenece al catálogo curado de bajo recurso ({', '.join(sorted(CURATED_MODEL_NAMES))}).",
        )
    return model


def _ram_badge_for_gb(ram_gb: float) -> str:
    if ram_gb <= 1.8:
        return "ultra-light"
    if ram_gb <= 2.5:
        return "light"
    if ram_gb <= 4.5:
        return "medium"
    return "heavy"


class OllamaManager:
    """Queries live Ollama tags, merges curated catalog, and manages locked SSE model pulls."""

    def __init__(
        self,
        repo: Any,
        *,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._repo = repo
        self._settings = settings or get_settings()
        self._client = client

    async def probe_tags(self) -> tuple[bool, list[dict[str, Any]]]:
        """Fetch live installed tags from {OLLAMA_BASE_URL}/api/tags with short timeout."""
        base = (self._settings.ollama_base_url or "").strip().rstrip("/")
        if not base:
            return False, []
        url = f"{base}/api/tags"
        try:
            if self._client is not None:
                resp = await self._client.get(url, timeout=3.0)
            else:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                return True, list(data.get("models") or [])
            return False, []
        except Exception:
            return False, []

    async def is_reachable(self) -> bool:
        ok, _ = await self.probe_tags()
        return ok

    async def list_models(self) -> dict[str, Any]:
        """Return merged `ollama_models.v1` view (installed tags + curated low-resource catalog)."""
        cfg = await self._repo.get_ai_runtime_config()
        active_model = str(cfg.get("active_ollama_model", self._settings.ollama_default_model))
        lock_model = cfg.get("ollama_pull_lock_model")
        reachable, raw_tags = await self.probe_tags()

        installed_by_name: dict[str, dict[str, Any]] = {}
        for tag in raw_tags:
            name = str(tag.get("name", "")).strip()
            if not name:
                continue
            installed_by_name[name] = tag
            # Also match bare name without :latest
            if name.endswith(":latest"):
                installed_by_name[name[:-7]] = tag

        models_out: list[dict[str, Any]] = []
        seen: set[str] = set()
        host_ram = self._settings.host_ram_gb

        for item in CURATED_OLLAMA_CATALOG:
            name = item["name"]
            seen.add(name)
            tag_info = installed_by_name.get(name)
            installed = tag_info is not None
            size_gb = (
                round(float(tag_info["size"]) / (1024**3), 2)
                if tag_info and tag_info.get("size")
                else float(item["size_gb"])
            )
            ram_req = float(item["ram_required_gb"])
            models_out.append(
                {
                    "name": name,
                    "installed": installed,
                    "active": name == active_model,
                    "curated": True,
                    "recommended": bool(item["recommended"]),
                    "size_gb": size_gb,
                    "ram_required_gb": ram_req,
                    "ram_badge": item["ram_badge"],
                    "fits_host_ram": ram_req <= host_ram,
                    "description": item["description"],
                    "digest": str(tag_info.get("digest"))[:128] if tag_info and tag_info.get("digest") else None,
                    "modified_at": tag_info.get("modified_at") if tag_info else None,
                }
            )

        # Include any extra valid locally installed tags outside curated list
        for tag in raw_tags:
            name = str(tag.get("name", "")).strip()
            if not name or name in seen or not OLLAMA_MODEL_REGEX.fullmatch(name):
                continue
            seen.add(name)
            size_gb = round(float(tag.get("size") or 0) / (1024**3), 2)
            ram_req = round(max(1.2, size_gb * 1.5), 2)
            models_out.append(
                {
                    "name": name,
                    "installed": True,
                    "active": name == active_model,
                    "curated": False,
                    "recommended": False,
                    "size_gb": size_gb,
                    "ram_required_gb": ram_req,
                    "ram_badge": _ram_badge_for_gb(ram_req),
                    "fits_host_ram": ram_req <= host_ram,
                    "description": "Modelo instalado localmente en host Ollama.",
                    "digest": str(tag.get("digest"))[:128] if tag.get("digest") else None,
                    "modified_at": tag.get("modified_at"),
                }
            )

        pull_in_progress = None
        if lock_model:
            pull_in_progress = {
                "model": str(lock_model),
                "status": "pulling",
                "completed_bytes": 0,
                "total_bytes": 0,
                "pct": 0.0,
            }

        return {
            "schema_version": "ollama_models.v1",
            "ollama_reachable": reachable,
            "ollama_base_url": self._settings.ollama_base_url[:128],
            "active_model": active_model,
            "pull_in_progress": pull_in_progress,
            "models": models_out,
        }

    async def acquire_pull_lock_or_raise(self, model: str) -> None:
        validate_ollama_model_name(model, require_curated=True)
        acquired, current_holder = await self._repo.acquire_ollama_pull_lock(model)
        if not acquired:
            raise ProblemError(
                status=409,
                code="OLLAMA_PULL_IN_PROGRESS",
                title="Descarga de modelo Ollama ya en curso",
                detail=f"Ya hay una descarga activa para '{current_holder}'. Esperá a que finalice antes de iniciar otra.",
                retryable=True,
            )

    async def stream_pull_sse(
        self,
        *,
        model: str,
        actor_user_id: UUID,
        tenant_id: UUID,
    ) -> AsyncIterator[str]:
        """Stream live SSE progress from Ollama `/api/pull` and audit start/completion."""
        await self._repo.append_audit_log(
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            action="ollama.pull.started",
            payload={"model": model},
        )
        base = (self._settings.ollama_base_url or "").strip().rstrip("/")
        if not base:
            err_payload = {
                "model": model,
                "status": "error",
                "detail": "Ollama no está configurado en este entorno (OLLAMA_BASE_URL vacío).",
                "done": True,
            }
            yield f"event: error\ndata: {json.dumps(err_payload)}\n\n"
            await self._repo.release_ollama_pull_lock(model)
            await self._repo.append_audit_log(
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action="ollama.pull.failed",
                payload={"model": model, "error": "ollama_not_configured"},
            )
            return
        url = f"{base}/api/pull"
        succeeded = False
        error_msg: str | None = None
        try:
            if self._client is not None:
                async with self._client.stream(
                    "POST", url, json={"name": model, "stream": True}, timeout=None
                ) as resp:
                    async for chunk in self._iter_pull_response(resp, model):
                        yield chunk
                    succeeded = resp.status_code == 200
                    if not succeeded:
                        error_msg = f"Ollama HTTP {resp.status_code}"
            else:
                async with httpx.AsyncClient(timeout=None) as client:
                    async with client.stream(
                        "POST", url, json={"name": model, "stream": True}
                    ) as resp:
                        async for chunk in self._iter_pull_response(resp, model):
                            yield chunk
                        succeeded = resp.status_code == 200
                        if not succeeded:
                            error_msg = f"Ollama HTTP {resp.status_code}"

            if succeeded:
                await self._repo.ensure_model_endpoint(
                    model_key=f"ollama:{model}",
                    provider="ollama",
                    base_model=model,
                    license_name="open-weights",
                    status="active",
                )
                done_payload = {
                    "model": model,
                    "status": "success",
                    "completed": 0,
                    "total": 0,
                    "pct": 100.0,
                    "done": True,
                }
                yield f"event: completed\ndata: {json.dumps(done_payload)}\n\n"
            else:
                err_payload = {
                    "model": model,
                    "status": "error",
                    "detail": error_msg or "Ollama pull failed",
                    "done": True,
                }
                yield f"event: error\ndata: {json.dumps(err_payload)}\n\n"
        except Exception as exc:
            error_msg = f"{exc.__class__.__name__}: {str(exc)[:120]}"
            err_payload = {"model": model, "status": "error", "detail": error_msg, "done": True}
            yield f"event: error\ndata: {json.dumps(err_payload)}\n\n"
        finally:
            await self._repo.release_ollama_pull_lock(model)
            await self._repo.append_audit_log(
                tenant_id=tenant_id,
                actor_user_id=actor_user_id,
                action="ollama.pull.completed" if succeeded else "ollama.pull.failed",
                payload={"model": model, "error": error_msg},
            )

    async def _iter_pull_response(self, resp: httpx.Response, model: str) -> AsyncIterator[str]:
        if resp.status_code != 200:
            return
        async for line in resp.aiter_lines():
            if not line or not line.strip():
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            status = str(data.get("status", "pulling"))
            completed = int(data.get("completed") or 0)
            total = int(data.get("total") or 0)
            pct = round((completed * 100.0 / total), 1) if total > 0 else (100.0 if status == "success" else 0.0)
            ev = {
                "model": model,
                "status": status,
                "completed": completed,
                "total": total,
                "pct": min(100.0, max(0.0, pct)),
                "done": status == "success",
            }
            yield f"event: progress\ndata: {json.dumps(ev)}\n\n"
