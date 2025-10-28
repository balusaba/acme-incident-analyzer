from __future__ import annotations

import json
import os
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
SCHEMA_REQUIRED_KEYS = {
    "summary",
    "incidents",
    "impacted_services",
    "next_steps",
    "provider_compare",
}


# ------------------------------ time helpers ---------------------------------


def _parse_time(ts: str) -> datetime:
    """Accept ISO8601 with trailing Z or timezone offset."""
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        # final fallback: try without microseconds
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")


def _get_ts(obj: Dict[str, Any], *keys: str) -> datetime:
    """Best-effort timestamp extractor supporting multiple key names."""
    for k in keys:
        v = obj.get(k)
        if isinstance(v, str):
            return _parse_time(v)
    raise KeyError(f"no timestamp in {keys}")


def _window_overlap(
    inc_t: datetime, start: datetime, end: datetime, pad: timedelta
) -> bool:
    return (start - pad) <= inc_t <= (end + pad)


# ------------------------------ signal helpers --------------------------------


def _calc_spike(
    values: List[Tuple[datetime, float]], t: datetime, window: timedelta
) -> bool:
    """Simple spike detector: value at time t is > mean + 2*std in +/- window."""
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

    Public surface (kept small and test-friendly):
      - correlate(data: {incidents, deploys, metrics}) -> List[CorrelatedIncident]
      - build_prompt(correlated) -> (system_prompt, user_prompt)
      - run(...) -> (result, audit)  # supports both dict-form and explicit lists
    """

    def __init__(
        self,
        *,
        deploy_pad_min: int = 30,
        metric_win_min: int = 30,
        window_minutes: Optional[int] = None,
    ) -> None:
        # Support legacy ctor `IncidentAnalyzer(window_minutes=30)` used by unit tests.
        if window_minutes is not None:
            deploy_pad_min = window_minutes
            metric_win_min = window_minutes
        self.deploy_pad = timedelta(minutes=deploy_pad_min)
        self.metric_win = timedelta(minutes=metric_win_min)

    # ------------------------------ ingestion helpers -----------------------

    def _index_metrics(
        self, metrics: Iterable[Dict[str, Any]]
    ) -> Dict[str, List[Tuple[datetime, float]]]:
        by_svc: Dict[str, List[Tuple[datetime, float]]] = {}
        for m in metrics:
            svc = m.get("service") or m.get("name") or "unknown"
            ts = _get_ts(m, "timestamp", "ts", "time")
            # tolerate strings and numbers
            try:
                val = float(m.get("value"))
            except Exception:
                continue
            by_svc.setdefault(svc, []).append((ts, val))
        for svc in by_svc:
            by_svc[svc].sort(key=lambda x: x[0])
        return by_svc

    def _correlate_lists(
        self,
        incidents: Iterable[Dict[str, Any]],
        deploys: Iterable[Dict[str, Any]],
        metrics: Iterable[Dict[str, Any]],
    ) -> List[CorrelatedIncident]:
        # Normalize deploy windows (accept started_at/ended_at or single ts)
        deploy_norm: List[Tuple[str, datetime, datetime, Dict[str, Any]]] = []
        for d in deploys:
            svc = d.get("service") or d.get("app") or "unknown"
            # prefer started_at/ended_at, fall back to a single 'ts'
            if "started_at" in d or "ended_at" in d:
                start = _get_ts(d, "started_at")
                end = _get_ts(d, "ended_at", "started_at")
            else:
                t = _get_ts(d, "timestamp", "ts", "time")
                start = t
                end = t
            deploy_norm.append((svc, start, end, d))

        m_idx = self._index_metrics(metrics)
        out: List[CorrelatedIncident] = []

        for inc in incidents:
            inc_id = str(
                inc.get("id") or inc.get("incident_id") or inc.get("name") or "unknown"
            )
            svc = inc.get("service") or inc.get("component") or "unknown"
            t = _get_ts(inc, "timestamp", "ts", "time")

            near: Optional[Dict[str, Any]] = None
            for dsvc, s, e, raw in deploy_norm:
                if dsvc == svc and _window_overlap(t, s, e, self.deploy_pad):
                    near = raw
                    break

            spike = _calc_spike(m_idx.get(svc, []), t, self.metric_win)

            evidence = {"incident": inc, "deploy": near, "metric_spike": spike}
            out.append(CorrelatedIncident(inc_id, svc, t, near, spike, evidence))
        return out

    # Public: accept whole data dict (used by tests and main after normalization)
    def correlate(self, data: Dict[str, Any]) -> List[CorrelatedIncident]:
        inc = data.get("incidents") or []
        dep = data.get("deploys") or []
        met = data.get("metrics") or []
        return self._correlate_lists(inc, dep, met)

    # ------------------------------ prompt generation -----------------------

    def build_prompt(self, cor: List[CorrelatedIncident]) -> Tuple[str, str]:
        """
        Build (system_prompt, user_prompt). Keep user prompt compact for cost and determinism.

        Format intentionally contains:
          - 'Service: <name>' header (unit tests look for this)
          - explicit 'deploy <version>' when near a deploy
          - literal 'metric spike' token when a spike is detected
          - STRICT JSON instruction is in the system prompt
        """
        # Group lines by service for readability and determinism
        groups: Dict[str, List[str]] = {}
        for c in sorted(cor, key=lambda x: (x.service, x.at)):
            dep_txt = "no"
            if c.near_deploy:
                ver = (
                    c.near_deploy.get("version")
                    or c.near_deploy.get("build_id")
                    or "unknown"
                )
                dep_txt = f"deploy {ver}"
            spike_txt = "metric spike" if c.metric_spike else "no spike"
            line = f"[{c.at.isoformat()}] id={c.id} {dep_txt} {spike_txt}"
            groups.setdefault(c.service, []).append(line)

        lines: List[str] = []
        for svc in sorted(groups.keys()):
            lines.append(f"Service: {svc}")
            for ln in groups[svc]:
                lines.append(f"  - {ln}")

        user_prompt = (
            "You will analyze production incidents. Use the hints to form a concise summary, "
            "impacted services, and prioritized next steps. Respond with STRICT JSON.\n"
            "Hints:\n" + "\n".join(lines) + "\n\n"
            'JSON schema: {"summary": str, "incidents": [str], "impacted_services": [str], '
            '"next_steps": [{"action": str, "impact": number, "confidence": number}], '
            '"provider_compare": {"provider": str, "notes": str}}\n'
        )
        return SYSTEM_PROMPT, user_prompt

    # Backwards compatibility for older tests that call _build_prompt()
    def _build_prompt(self, cor: List[CorrelatedIncident]) -> str:
        _, user = self.build_prompt(cor)
        return user

    # ------------------------------ result hardening ------------------------

    def _normalize_result(
        self, data: Dict[str, Any], provider_name: str, provider_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Ensure required keys and shape; coerce next_steps to [{action, impact, confidence}]."""
        if not isinstance(data, dict):
            data = {}

        # required keys
        data.setdefault("summary", "")
        data.setdefault("incidents", [])
        data.setdefault("impacted_services", [])
        data.setdefault("next_steps", [])
        data.setdefault(
            "provider_compare", {"provider": provider_name, "notes": "single provider"}
        )

        # If provider_compare is absent or not dict, set a minimal one
        if not isinstance(data.get("provider_compare"), dict):
            data["provider_compare"] = {
                "provider": provider_name,
                "notes": "single provider",
            }

        # Coerce next_steps into [{action, impact, confidence}]
        steps = data.get("next_steps", [])
        normalized_steps: List[Dict[str, Any]] = []
        if isinstance(steps, list):
            for s in steps:
                if isinstance(s, dict):
                    action = s.get("action") or s.get("step") or s.get("todo") or ""
                    impact = float(s.get("impact", 0) or 0)
                    conf = float(s.get("confidence", 0) or 0)
                    if action:
                        normalized_steps.append(
                            {"action": action, "impact": impact, "confidence": conf}
                        )
                elif isinstance(s, str):
                    # deterministic defaults for offline/mock
                    normalized_steps.append(
                        {"action": s, "impact": 0.5, "confidence": 0.5}
                    )
        data["next_steps"] = normalized_steps
        return data

    def _prioritize(self, steps: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Deterministic ordering: by impact(desc) then confidence(desc)."""

        def score(s: Dict[str, Any]) -> Tuple[float, float]:
            return (float(s.get("impact", 0) or 0), float(s.get("confidence", 0) or 0))

        return sorted(steps, key=score, reverse=True)

    # ------------------------------ main entry ------------------------------

    def run(  # type: ignore[override]
        self,
        *args: Any,
        **kwargs: Any,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Flexible entrypoint. Supports:
          run(data: Dict[str, Any], provider: BaseProvider, now: datetime=None)
          run(incidents=[...], deploys=[...], metrics=[...], provider=BaseProvider, now=datetime)
        Returns (result, audit).
        """
        provider = kwargs.get("provider")
        now = kwargs.get("now") or datetime.now(timezone.utc)

        # Signature resolution
        if len(args) == 2 and isinstance(args[0], dict):
            data = args[0]
            provider = args[1] if provider is None else provider
            incidents = data.get("incidents") or []
            deploys = data.get("deploys") or []
            metrics = data.get("metrics") or []
        else:
            incidents = kwargs.get("incidents", args[0] if len(args) > 0 else [])
            deploys = kwargs.get("deploys", args[1] if len(args) > 1 else [])
            metrics = kwargs.get("metrics", args[2] if len(args) > 2 else [])
            # provider must be passed via kwargs in this form

        if provider is None or not hasattr(provider, "name"):
            raise ValueError(
                "provider is required and must expose name()/generate_json(...)"
            )

        # Correlate & prompt
        correlated = self._correlate_lists(incidents, deploys, metrics)
        sys_p, user_p = self.build_prompt(correlated)

        # Read model knobs from env
        try:
            temperature = float(os.getenv("TEMPERATURE", "0.2"))
        except Exception:
            temperature = 0.2
        try:
            max_tokens = int(float(os.getenv("MAX_TOKENS", "800")))
        except Exception:
            max_tokens = 800

        # Call provider in JSON mode (preferred path for all built-ins)
        try:
            data, pinfo = provider.generate_json(sys_p, user_p, temperature, max_tokens)  # type: ignore[attr-defined]
        except AttributeError:
            # Legacy shim: some providers may expose generate() returning raw text
            raw = provider.generate(sys_p, user_p)  # type: ignore[attr-defined]
            pinfo = {}
            # best-effort JSON repair (single-block extraction)
            t = raw.strip()
            if t.startswith("```"):
                t = t.strip("`")
            first = t.find("{")
            last = t.rfind("}")
            if first != -1 and last != -1:
                t = t[first : last + 1]
            try:
                data = json.loads(t)
            except Exception:
                data = {}

        # Normalize + prioritize
        pname = provider.name()
        result = self._normalize_result(
            data, pname, pinfo if isinstance(pinfo, dict) else {}
        )
        if isinstance(result.get("next_steps"), list):
            result["next_steps"] = self._prioritize(result["next_steps"])

        # Minimal audit (non-sensitive; reporting layer handles secret redaction)
        audit: Dict[str, Any] = {
            "provider": pname,
            "provider_compare": result.get("provider_compare", {"provider": pname}),
            "at": now.isoformat(),
            "counts": {
                "incidents": len(list(incidents)),
            },
            "hints_preview": user_p.splitlines()[-min(5, len(user_p.splitlines())) :],
        }

        # Merge provider metadata if available
        if isinstance(pinfo, dict):
            if "tokens" in pinfo:
                audit["tokens"] = pinfo["tokens"]
            if "latency_ms" in pinfo:
                audit["latency_ms"] = pinfo["latency_ms"]

        return result, audit
