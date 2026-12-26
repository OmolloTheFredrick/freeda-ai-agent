"""Provider and model resolution for the local-qwen client.

Extracted methods of ``LocalLMClient`` — each keeps ``self`` as its first
parameter, and cross-method calls resolve through the facade delegates so
monkeypatching the class keeps working."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _active_provider(self) -> _facade()._Provider:
    if self._forced_provider is not None:
        return self._forced_provider
    if self._explicit_base_url and self._explicit_model:
        return _facade()._Provider("explicit", self._explicit_base_url,
                         self._explicit_api_key or "lm-studio", self._explicit_model)
    brain = self._brain_provider("base")
    if brain is not None:
        return brain
    name, cfg, model = _facade()._active_provider_from_config()
    base_url = (self._explicit_base_url or cfg.get("baseUrl") or "").rstrip("/")
    api_key = self._explicit_api_key or cfg.get("apiKey") or "lm-studio"
    model_id = self._explicit_model or model
    if name == "opencode":
        model = (model_id or _facade()._opencode_model_from_env_file()
                 or (os.environ.get("FREEDA_OPENCODE_MODEL") or "").strip()
                 or _facade()._opencode_model_from_config() or "opencode/beam-free")
        return _facade()._Provider("opencode", "opencode", api_key, model)
    if not base_url:
        raise _facade().APIError(
            f"pyclaw.json selects provider '{name}' but it has no baseUrl. "
            "Run `pyclaw-use <provider>` or edit ~/.pyclaw/pyclaw.json."
        )
    if not model_id:
        raise _facade().APIError(
            f"pyclaw.json selects provider '{name}' but has no model. "
            "Run `pyclaw-use <provider> <model>`."
        )
    return _facade()._Provider(name, base_url, api_key, model_id)


def _brain_candidate(self, brain: str) -> Optional[Any]:
    """The active candidate from a configured brain, or None.

    Returns None when no ``brains`` block is configured, so callers keep
    their existing pyclaw.json behaviour.
    """
    mod = _facade()._load_brains()
    if mod is None:
        return None
    try:
        # Same ordering the chat loop walks and the Model widget reports.
        pick = getattr(mod, "upcoming", None) or mod.current
        return pick(brain)
    except Exception:  # noqa: BLE001 - never let config break a turn
        return None


def _candidate_provider(self, cand: Any, brain: str = "") -> _facade()._Provider:
    """Turn one chain candidate into the ``_Provider`` that runs it.

    The ``code`` brain (and any candidate naming the ``opencode``
    provider) still runs *through* OpenCode: its candidate names the model
    OpenCode should use, written as ``provider/model``.
    """
    brain = brain or getattr(cand, "brain", "")
    if cand.provider == "opencode" or (brain == "code" and not _facade()._code_native()):
        # C1: a code brain always ran *through* OpenCode. With the native
        # flag (C2) a non-opencode code candidate runs directly instead, so
        # PyClaw's own loop can serve the code turn.
        prefix = f"{cand.provider}/"
        model = cand.model if cand.model.startswith(prefix) else f"{prefix}{cand.model}"
        return _facade()._Provider("opencode", "opencode", "none", model)
    model = cand.model
    mod = _facade()._load_brains()
    if mod is not None:
        try:
            model = mod.resolve_candidate_model(model, cand.base_url)
        except Exception:  # noqa: BLE001 - never let alias lookup break a turn
            pass
    return _facade()._Provider(cand.provider, cand.base_url, cand.api_key, model)


def _brain_provider(self, brain: str) -> Optional[_facade()._Provider]:
    """Resolve a brain to its currently-active provider."""
    cand = self._brain_candidate(brain)
    if cand is None:
        return None
    return self._candidate_provider(cand, brain)


def _tokenharbor_provider(self) -> _facade()._Provider:
    base_url, api_key, model = _facade()._tokenharbor_config()
    return _facade()._Provider("tokenharbor", base_url, api_key, model)


def _opencode_provider(self) -> _facade()._Provider:
    if self._forced_provider is not None:
        return self._forced_provider

    # The project .env is what `freeda code-brain` edits and should win
    # over a shell environment captured before that change.
    model = _facade()._opencode_model_from_env_file()
    if not model:
        model = (os.environ.get("FREEDA_OPENCODE_MODEL") or "").strip()
    if model:
        return _facade()._Provider("opencode", "opencode", "none", model)

    # Preserve configured code-brain fallback chains when no explicit
    # persisted model is selected.
    brain = self._brain_provider("code")
    if brain is not None:
        return _facade()._Provider("opencode", "opencode", "none", brain.model)

    # Also honor OpenCode's own selected model when no Freeda code brain
    # chain or explicit model is configured.
    model = _facade()._opencode_model_from_config() or ""
    if not model:
        model = "opencode/beam-free"
    # The "opencode" base_url is the marker agent.py uses to route to the
    # `opencode run` CLI. Without it a model id like
    # "tokenharbor/deepseek-v4.1-flash:free" is not recognised as OpenCode
    # and gets sent to the PyClaw/OpenAI loop with an empty base URL.
    return _facade()._Provider("opencode", "opencode", "none", model)


def _provider_for_route(self, plan: _facade().Route) -> _facade()._Provider:
    if self._forced_provider is not None:
        return self._forced_provider
    if plan.provider == "opencode":
        return self._opencode_provider()
    # Base and think brains are resolved from their chains; a plain
    # "active"/tokenharbor route still honours pyclaw.json.
    brain = self._brain_provider(plan.brain)
    if brain is not None:
        return brain
    if plan.provider == "tokenharbor":
        return self._tokenharbor_provider()
    return self._active_provider()


def _is_opencode(self, prov: _facade()._Provider) -> bool:
    if prov.name == "opencode" or prov.base_url == "opencode":
        return True
    if not prov.base_url and prov.model.lower().startswith("opencode/"):
        return True
    return False


def _model_config(self, prov: _facade()._Provider, max_tokens: Optional[int] = None,
                  agent_mode: bool = False) -> Any:
    fa = _facade()._agent()
    allowed = set(fa.model_fields())
    values: dict[str, Any] = {
        "provider": self.provider,
        "model_id": prov.model,
        "api_key": prov.api_key,
        "base_url": prov.base_url,
        "temperature": self.temperature,
    }
    if agent_mode:
        env_tokens = os.environ.get("FREEDA_MAX_TOKENS")
        limit = int(env_tokens) if env_tokens else max_tokens
    else:
        limit = max_tokens if max_tokens is not None else self.max_tokens
    if limit is not None and (not allowed or "max_tokens" in allowed):
        values["max_tokens"] = limit
    if allowed:
        values = {k: v for k, v in values.items() if k in allowed}
    env_name = "TOKENHARBOR_MODEL_EXTRA" if prov.name == "tokenharbor" else "FREEDA_MODEL_EXTRA"
    extra = os.environ.get(env_name)
    if extra:
        try:
            values.update(json.loads(extra))
        except json.JSONDecodeError as exc:
            raise _facade().APIError(f"{env_name} is not valid JSON: {exc}") from exc
    try:
        return fa.ModelConfig(**values)
    except Exception as exc:
        raise _facade().APIError(f"invalid ModelConfig {sorted(values)}: {type(exc).__name__}: {exc}") from exc


def list_models(self, prov: Optional[_facade()._Provider] = None) -> list[dict[str, Any]]:
    prov = prov or self._active_provider()
    if prov.name == "opencode":
        raise _facade().APIError("The active provider is opencode; it does not expose /models.")
    # Some providers (notably tokenharbor) authenticate /models too, so the
    # key must be sent or the listing 401s before any chat request is made.
    headers = {"Accept": "application/json"}
    if prov.api_key:
        headers["Authorization"] = f"Bearer {prov.api_key}"
    request = urllib.request.Request(f"{prov.base_url}/models", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=min(self.timeout, 10)) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise _facade().APIError(f"{prov.name} HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise _facade().APIError(
            f"Could not reach {prov.name} at {prov.base_url}. "
            "Check the server and the baseUrl in pyclaw.json."
        ) from exc
    models = data.get("data", [])
    if not isinstance(models, list):
        raise _facade().APIError(f"Unexpected /models response from {prov.name}: {data!r}")
    return models


def _resolve_model(self, prov: Optional[_facade()._Provider] = None) -> str:
    prov = prov or self._active_provider()
    if prov.name == "opencode":
        return prov.model
    if prov.name == "mlx":
        if (time.monotonic() - self._models_checked < 60
                and self._models_checked_name == prov.name):
            return prov.model
        try:
            models = self.list_models(prov)
        except _facade().APIError:
            return prov.model
        available = [str(item.get("id", "")) for item in models
                     if isinstance(item, dict) and item.get("id")]
        self._models_checked = time.monotonic()
        self._models_checked_name = prov.name
        if not available:
            print(f"[{prov.name}] /v1/models returned no models; "
                  f"using configured {prov.model!r}", flush=True)
            return prov.model
        if prov.model not in available:
            print(f"[{prov.name}] Configured model {prov.model!r} is not in "
                  f"{available!r}; keeping the configured ID.", flush=True)
        return prov.model
    if (time.monotonic() - self._models_checked < 60
            and self._models_checked_name == prov.name):
        return prov.model
    try:
        models = self.list_models(prov)
    except _facade().APIError as exc:
        # A provider that does not expose /models (or protects it) must not
        # block the turn; the chat request will validate the model itself.
        print(f"[{prov.name}] could not list models ({exc}); "
              f"using configured {prov.model!r}.", flush=True)
        return prov.model
    available = [str(item.get("id", "")) for item in models
                 if isinstance(item, dict) and item.get("id")]
    self._models_checked = time.monotonic()
    self._models_checked_name = prov.name
    if not available:
        return prov.model
    if prov.model not in available:
        print(f"[{prov.name}] Configured model {prov.model!r} is not in "
              f"{available!r}; keeping the configured ID.")
    return prov.model

