from __future__ import annotations

"""
Public API surface for the LLM providers package.

Re-exports the concrete providers and the factory so callers can do:
    from src.llm import make_provider, OpenAIProvider, AnthropicProvider, MockProvider, BothProvider

Notes
-----
- We attempt to keep __version__ in sync with the package root (src/__init__.py).
- Using __all__ avoids Ruff/F401 (“imported but unused”) while making exports explicit.
"""

from .providers import (
    BaseProvider,
    OpenAIProvider,
    AnthropicProvider,
    MockProvider,
    BothProvider,
    make_provider,
)

__all__ = (
    "BaseProvider",
    "OpenAIProvider",
    "AnthropicProvider",
    "MockProvider",
    "BothProvider",
    "make_provider",
)

# Keep version aligned with the top-level package version when available.
try:
    from .. import __version__ as _pkg_version  # type: ignore

    __version__ = _pkg_version
except Exception:
    # Fallback to a local literal if the parent import is unavailable during partial installs.
    __version__ = "0.1.0"
