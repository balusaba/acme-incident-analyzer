from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import mean, pstdev
from typing import Any, Dict, Iterable, List, Optional, Tuple

ISO = "%Y-%m-%dT%H:%M:%S%z"

SYSTEM_PROMPT = (
    "You are an incident analyst. Respond with STRICT JSON ONLY that matches the provided schema. "
    "No markdown, no commentary, no code fences."
)

# Minimal schema contract (no external validator)
SCHEMA_REQUIRED_KEYS = {"summary", "incidents", "impacted_services", "next_steps", "provider_compare"}


def _parse_time(ts: str) -> datetime:
    # Accept ...Z and timezone-aware ISO strings
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        # final fallback: try without microseconds
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")


def _window_overlap(inc_t: datetime, start: datetime, end: datetime, pad: timedelta) -> bool:
    return (start - pad) <= inc_t <= (end + pad)


def _calc_spike(values: List[Tuple[datetime, float]], t: datetime, window: timedelta) -> bool:
    """Simple spike detector: value at time t is > mean+2*std in +/- window."""
    if not values:
        return False
    lo, hi = t - window, t + window
    win = [v for (ts, v) in values if lo <= ts <= hi]
    if len(win) < 3:
        return False
    m = mean(win)
    s = pstdev(win) if len(win) > 1 else 0.0
    threshold = m + 2 * s
    # Use the last value in the window as the 'at incident' proxy
    v_now = win[-1]
    return v_now > threshold


@dataclass
class CorrelatedIncident:
    id: str
    service: str
    at: datetime
    near_deploy: Optional[Dict[str, Any]]
    metric_spike: bool
    evidence: Dict[str, Any]


class IncidentAnalyzer:
    """
    Correlates incidents to deploy windows & metric spikes, asks provider for synthesis,
    and returns a dict that matches the strict schema. Prioritization is deterministic.
    """

    def __init__(self, *, deploy_pad_min: int = 30, metric_win_min: int = 30) -> None:
        self.deploy_pad = timedelta(minutes=deploy_pad_min)
        self.metric_win = timedelta(minutes=metric_win_min)

    # ------------------------------ ingestion helpers -----------------------

    def _index_metrics(self, metrics: Iterable[Dict[str, Any]]) -> Dict[str, List[Tuple[datetime, float]]]:
        by_svc: Dict[str, List[Tuple[datetime, float]]] = {}
        for m in metrics:
            svc = m.get("service") or m.get("name") or "unknown"
            ts = _parse_time(m["timestamp"])
            val = float(m["value"])
            by_svc.setdefault(svc, []).append((ts, val))
        for svc in by_svc:
            by_svc[svc].sort(key=lambda x: x[0])
        return by_svc

    def _correlate(
        self,
        incidents: Iterable[Dict[str, Any]],
        deploys: Iterable[Dict[str, Any]],
        metrics: Iterable[Dict[str, Any]],
    ) -> List[CorrelatedIncident]:
        deploy_norm: List[Tuple[str, datetime, datetime, Dict[str, Any]]] = []
        for d in deploys:
            svc = d.get("service") or d.get("app") or "unknown"
            start = _parse_time(d["started_at"])
            end = _parse_time(d.get("ended_at") or d["started_at"])
            deploy_norm.append((svc, start, end, d))

        m_idx = self._index_metrics(metrics)
        out: List[CorrelatedIncident] = []

        for inc in incidents:
            inc_id = str(inc.get("id") or inc.get("incident_id") or inc.get("name") or "unknown")
            svc = inc.get("service") or inc.get("component") or "unknown"
            t = _parse_time(inc["timestamp"])

            near: Optional[Dict[str, Any]] = None
            for (dsvc, s, e, raw) in deploy_norm:
                if dsvc == svc and _window_overlap(t, s, e, self.deploy_pad):
                    near = raw
                    break

            spike = _calc_spike(m_idx.get(svc, []), t, self.metric_win)

            evidence = {"incident": inc, "deploy": near, "metric_spike": spike}
            out.append(CorrelatedIncident(inc_id, svc, t, near, spike, evidence))
        return out

    # ------------------------------ generation ------------------------------

    def _build_prompt(self, cor: List[CorrelatedIncident]) -> str:
        """
        Build a compact user prompt. Keep it small for cost and determinism.
        """
        lines = []
        for c in cor:
            dep = "yes" if c.near_deploy else "no"
            spike = "yes" if c.metric_spike else "no"
            lines.append(
                f"[{c.at.isoformat()}] svc={c.service} id={c.id} near_deploy={dep} metric_spike={spike}"
            )
        prompt = (
            "You will analyze production incidents. Use the hints to form a concise summary, "
            "impacted services, and prioritized next steps. Respond with STRICT JSON.\n"
            "Hints:\n" + "\n".join(lines) + "\n\n"
            'JSON schema: {"summary": str, "incidents": [str], "impacted_services": [str], '
            '"next_steps": [{"action": str, "impact": number, "confidence": number}], '
            '"provider_compare": {"provider": str, "notes": str}}\n'
        )
        return prompt

    def _safe_json_loads(self, text: str) -> Dict[str, Any]:
        """
        Try to coerce provider output into JSON without external libs.
        """
        # Common fence removal
        t = text.strip()
        if t.startswith("```"):
            t = t.strip("`")
        # Heuristic: take first {...} block if extra chatter exists
        first = t.find("{")
        last = t.rfind("}")
        if first != -1 and last != -1:
            t = t[first : last + 1]
        data = json.loads(t)
        if not SCHEMA_REQUIRED_KEYS.issubset(set(data.keys())):
            # Add missing keys minimally to satisfy contract
            data.setdefault("summary", "")
            data.setdefault("incidents", [])
            data.setdefault("impacted_services", [])
            data.setdefault("next_steps", [])
            data.setdefault("provider_compare", {"provider": "unknown", "notes": ""})
        return data

    def _prioritize(self, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Deterministic ordering: by impact(desc) then confidence(desc)."""
        def score(s: Dict[str, Any]) -> Tuple[float, float]:
            return (float(s.get("impact", 0) or 0), float(s.get("confidence", 0) or 0))
        return sorted(steps, key=score, reverse=True)

    # ------------------------------ main entry ------------------------------

    def run(
        self,
        *,
        incidents: Iterable[Dict[str, Any]],
        deploys: Iterable[Dict[str, Any]],
        metrics: Iterable[Dict[str, Any]],
        provider: Any,
        now: Optional[datetime] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Returns (result, audit). Caller writes reports.
        `provider` must expose `generate(system_prompt: str, user_prompt: str) -> str`
        and `name() -> str`. If it optionally provides token/latency info, we add it to audit.
        """
        now = now or datetime.now(timezone.utc)
        correlated = self._correlate(incidents, deploys, metrics)
        prompt = self._build_prompt(correlated)

        raw = provider.generate(SYSTEM_PROMPT, prompt)
        result = self._safe_json_loads(raw)

        # Prioritize next steps deterministically
        if isinstance(result.get("next_steps"), list):
            result["next_steps"] = self._prioritize(result["next_steps"])

        # Minimal audit (non-sensitive; reporting will redact env later if present)
        audit: Dict[str, Any] = {
            "provider": provider.name() if hasattr(provider, "name") else "unknown",
            "at": now.isoformat(),
            "counts": {
                "incidents": len(list(incidents)),
            },
            "hints_preview": prompt.splitlines()[-min(5, len(prompt.splitlines())) :],
        }

        # Optional: merge provider metadata if available (tokens/timings)
        if hasattr(provider, "last_meta"):
            try:
                meta = provider.last_meta()  # e.g., {"tokens": {"in":..,"out":..}, "latency_ms": ..}
                if isinstance(meta, dict):
                    audit.update({k: v for k, v in meta.items() if k in ("tokens", "latency_ms")})
            except Exception:
                pass

        return result, audit
