"""OpenCode error/model/compaction transcript item helpers.
Extracted from ``workspace``; facade-routed."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _oc_error_text(value: Any) -> str:
    """A readable message from an OpenCode error value (str, dict or None)."""
    if isinstance(value, dict):
        message = value.get("message")
        if not message:
            body = value.get("response", {}).get("body") if isinstance(value.get("response"), dict) else None
            try:
                inner = json.loads(body) if isinstance(body, str) else None
                inner = inner.get("error") if isinstance(inner, dict) else None
                message = inner.get("message") if isinstance(inner, dict) else None
            except ValueError:
                message = None
        value = message or value.get("type") or value.get("name") or json.dumps(value, default=str)
    return str(value or "").strip()


def _oc_model_label(model: Any) -> str:
    if not isinstance(model, dict):
        return ""
    model_id = str(model.get("id") or model.get("modelID") or "")
    provider = str(model.get("providerID") or "")
    return f"{provider}/{model_id}" if provider and model_id else model_id


def _oc_model(model: Any) -> dict[str, str]:
    """Normalise the two OpenCode model shapes ({id, providerID} / {modelID, providerID})."""
    if not isinstance(model, dict):
        return {}
    model_id = str(model.get("id") or model.get("modelID") or "")
    if not model_id:
        return {}
    variant = str(model.get("variant") or "")
    return {"id": model_id, "provider": str(model.get("providerID") or ""),
            "variant": "" if variant == "default" else variant}


def _oc_error_item(error: Any, retry: Any = None) -> dict[str, Any]:
    """Transcript item for an OpenCode error: an ``error`` card, or a softer
    ``notice`` when the run was interrupted on purpose."""
    etype = str(error.get("type") or "") if isinstance(error, dict) else ""
    message = _oc_error_text(error) or "Unknown error"
    if etype == "aborted":
        return {"kind": "notice", "tone": "warn", "icon": "circle-stop",
                "label": "Interrupted",
                "detail": "" if message in ("Step interrupted", "aborted") else message}
    title = next((t for prefix, t in _facade()._OC_ERROR_TITLES if etype.startswith(prefix)), "Error")
    bits = [etype] if etype else []
    status = error.get("status") if isinstance(error, dict) else None
    if isinstance(status, int) and status >= 400:
        bits.append(f"HTTP {status}")
    if isinstance(retry, dict):
        try:
            bits.append(f"gave up after {int(retry.get('attempt') or 0)} attempts")
        except (TypeError, ValueError):
            pass
    return {"kind": "error", "title": title, "message": message, "meta": " · ".join(bits)}


def _oc_synthetic_notice(text: Any) -> Optional[dict[str, Any]]:
    """Synthetic messages worth surfacing (recoveries), skipping injected context."""
    text = str(text or "").strip()
    if not text or text.startswith("<") or text.startswith("Instructions from"):
        return None
    restarted = "server restarted" in text.lower()
    return {"kind": "notice", "tone": "warn" if restarted or "interrupted" in text.lower() else "info",
            "icon": "rotate-ccw", "label": "Server restarted · resumed" if restarted else "Resumed",
            "detail": text[:400]}


def _oc_compaction_item(data: dict[str, Any], text: Any = None) -> dict[str, Any]:
    tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
    bits = [str(data.get("reason") or "")]
    label = _oc_model_label(data.get("model"))
    if label:
        bits.append(label)
    try:
        if int(tokens.get("output") or 0):
            bits.append(f"{int(tokens['output'])} tok summary")
    except (TypeError, ValueError):
        pass
    summary = text if isinstance(text, str) else data.get("summary")
    return {"kind": "compaction", "summary": summary if isinstance(summary, str) else "",
            "meta": " · ".join(b for b in bits if b)}

