from __future__ import annotations

"""
Report writer for the incident analyzer.

Emits three artifacts:
  - out/report.json  : raw model output (strict JSON contract)
  - out/report.md    : human-friendly summary with prioritized actions
  - out/audit.json   : audit metadata with sensitive env keys redacted
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Tuple

# Explicit sensitive keys plus pattern-based fallback for safety.
SENSITIVE_KEYS = {
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SPLUNK_TOKEN",
    "K8S_BEARER",
    "K8S_TOKEN",
}
# Any env var whose name contains these substrings (case-insensitive) will be redacted.
_REDACT_SUBSTRINGS = ("KEY", "TOKEN", "SECRET", "PASSWORD")


def _redact_env(env_like: Dict[str, Any]) -> Dict[str, Any]:
    """Redact sensitive env values; conservative default."""
    out: Dict[str, Any] = {}
    for k, v in env_like.items():
        ku = k.upper()
        if k in SENSITIVE_KEYS or any(p in ku for p in _REDACT_SUBSTRINGS):
            out[k] = "***"
        else:
            out[k] = v
    return out


def _ensure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)


def _md_list(items: Iterable[str]) -> str:
    return "\n".join(f"- {i}" for i in items)


def _fmt_provider(prov: Dict[str, Any]) -> Tuple[str, str]:
    """
    Normalize provider_compare into (label, details).
    Supports both simple {"provider","notes"} and richer compare maps with confidences/diffs.
    """
    if not isinstance(prov, dict):
        return "unknown", ""

    # Simple shape (e.g., MockProvider)
    if "provider" in prov:
        return str(prov.get("provider", "unknown")), str(prov.get("notes", "")).strip()

    # Rich compare shape (BothProvider)
    choice = str(prov.get("final_choice", "unknown"))
    details: list[str] = []
    oc = prov.get("openai", {}).get("confidence", None)
    ac = prov.get("anthropic", {}).get("confidence", None)
    diffs = prov.get("diffs", None)

    if oc is not None:
        details.append(f"openai.conf={oc}")
    if ac is not None:
        details.append(f"anthropic.conf={ac}")
    if diffs:
        try:
            details.append(f"diffs: {', '.join(map(str, diffs))}")
        except Exception:
            pass

    return choice, " | ".join(details)


def write_reports(
    result: Dict[str, Any], audit: Dict[str, Any], outdir: str | Path
) -> None:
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
    summary = str(result.get("summary", "") or "")
    incidents_raw = result.get("incidents", []) or []
    services_raw = result.get("impacted_services", []) or []
    steps_raw = result.get("next_steps", []) or []
    prov = result.get("provider_compare", {}) or {}

    incidents = [str(x) for x in incidents_raw]
    services = [str(x) for x in services_raw]

    # Provider block normalization
    prov_name, prov_details = _fmt_provider(prov if isinstance(prov, dict) else {})

    # Steps block normalization; support both dict steps and (legacy) string steps
    steps_lines: list[str] = []
    if isinstance(steps_raw, list):
        for s in steps_raw:
            if isinstance(s, dict):
                action = s.get("action", "")
                impact = s.get("impact", "")
                conf = s.get("confidence", "")
                steps_lines.append(
                    f"- **{action}** (impact: {impact}, confidence: {conf})"
                )
            elif isinstance(s, str):
                steps_lines.append(f"- **{s}**")
    steps_md = "\n".join(steps_lines)

    generated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    md = f"""# Incident Analysis Report

**Generated At (UTC):** {generated_at}

**Summary**
{summary if summary else "N/A"}

**Impacted Services**
{_md_list(services) if services else "N/A"}

**Incidents Considered**
{_md_list(incidents) if incidents else "N/A"}

**Prioritized Next Steps**
{steps_md if steps_md else "N/A"}

**Provider**
- {prov_name}
{("  " + chr(10) + prov_details) if prov_details else ""}

"""
    with (out / "report.md").open("w", encoding="utf-8") as f:
        f.write(md)
