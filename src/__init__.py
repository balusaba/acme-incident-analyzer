"""
Top-level package namespace for the Kubiya Incident Analyzer.

Exposes the primary public API so callers can do:
    from src import IncidentAnalyzer, make_provider, write_reports, __version__
"""

from __future__ import annotations

# Package version (PEP 440). Keep in sync until versioning is centralized.
__version__ = "0.1.0"

# Re-export commonly used entry points for convenience
# (no heavy side effects; these modules only define classes/functions).
from .analysis.incident_analyzer import IncidentAnalyzer
from .llm.providers import make_provider
from .report.report import write_reports

__all__ = [
    "__version__",
    "IncidentAnalyzer",
    "make_provider",
    "write_reports",
]
