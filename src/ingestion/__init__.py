"""Public API for the ingestion package.

Exposes the default offline-friendly FileAdapter and optional Splunk/K8s adapters.
Also re-exports BaseAdapter (abstract) when available. Import errors are guarded
so that partial environments (e.g., during early refactors) don’t crash imports.
"""

from __future__ import annotations

# Try to import the abstract/interface + HTTP helpers; provide guarded fallbacks
try:  # pragma: no cover - defensive import guard
    from .base import BaseAdapter, HttpConfig, get_with_retry  # type: ignore
except Exception:  # pragma: no cover
    # Minimal placeholder to avoid ImportErrors if BaseAdapter is not yet defined.
    class BaseAdapter:  # type: ignore
        """Placeholder BaseAdapter; real class should live in ingestion/base.py."""

        pass

    HttpConfig = None  # type: ignore

    def get_with_retry(*_args, **_kwargs):  # type: ignore
        raise RuntimeError(
            "ingestion.base.get_with_retry unavailable (base import failed)"
        )


# Concrete adapters (these depend on .base being importable in normal operation)
from .file_adapter import FileAdapter
from .splunk_adapter import SplunkAdapter
from .k8s_adapter import K8sAdapter

__all__ = [
    "BaseAdapter",
    "FileAdapter",
    "SplunkAdapter",
    "K8sAdapter",
    "HttpConfig",
    "get_with_retry",
]
