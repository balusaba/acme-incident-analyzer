from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable

SENSITIVE_KEYS = {
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SPLUNK_TOKEN",
    "K8S_BEARER",
    "K8S_TOKEN",
}


def _redact_env(env_like: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in env_like.items():
        out[k] = "***" if k in SENSITIVE_KEYS else v
    return out


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _md_list(items: Iterable[str]) -> str:
    return "\n".join(f"- {i}" for i in items)


def write_reports(result: Dict[str, Any], audit: Dict[str, Any], outdir: str | Path) -> None:
    """
    Writes:
      - out/report.json (model output)
      - out/report.md   (human-friendly)
      - out/audit.json  (metadata, with redaction if an 'env' map is present)
    """
    out = Path(outdir)
    _ensure_dir(out)

    # --- redact any env snapshot if the caller included it in audit ---
    if "env" in audit and isinstance(audit["env"], dict):
        audit["env"] = _redact_env(audit["env"])  # type: ignore[assignment]

    # --- JSON result ---
    with (out / "report.json").open("w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    # --- Audit JSON ---
    with (out / "audit.json").open("w", encoding="utf-8") as f:
        json.dump(audit, f, indent=2, ensure_ascii=False)

    # --- Markdown summary ---
    summary = result.get("summary", "")
    incidents = [str(x) for x in result.get("incidents", [])]
    services = [str(x) for x in result.get("impacted_services", [])]
    steps = result.get("next_steps", [])
    prov = result.get("provider_compare", {}) or {}
    prov_name = prov.get("provider", "unknown")
    prov_notes = prov.get("notes", "")

    steps_md = ""
    if isinstance(steps, list):
        parts = []
        for s in steps:
            if not isinstance(s, dict):
                continue
            action = s.get("action", "")
            impact = s.get("impact", "")
            conf = s.get("confidence", "")
            parts.append(f"- **{action}** (impact: {impact}, confidence: {conf})")
        steps_md = "\n".join(parts)

    md = f"""# Incident Analysis Report

**Summary**
{summary}

**Impacted Services**
{_md_list(services) if services else "N/A"}

**Incidents Considered**
{_md_list(incidents) if incidents else "N/A"}

**Prioritized Next Steps**
{steps_md if steps_md else "N/A"}

**Provider**
- {prov_name}
{f"  \n{prov_notes}" if prov_notes else ""}

"""
    with (out / "report.md").open("w", encoding="utf-8") as f:
        f.write(md)
