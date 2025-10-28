from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .base import HttpConfig, get_with_retry


class SplunkAdapter:
    """
    Minimal Splunk REST adapter with safe HTTP defaults.
    - Strict TLS verify by default, bounded timeouts, retries with backoff.
    - Returns *canonicalized* incidents to avoid downstream schema mismatches.
    - Designed to be a NO-OP in offline runs (only used when configured).

    Canonical incident shape produced here (per analyzer expectations):
      {
        "id": str,
        "service": str,                       # best-effort from common Splunk fields
        "severity": str,                      # best-effort; defaults to "INFO"
        "timestamp": "<ISO8601|_time>",       # uses event["timestamp"] or event["_time"]
        "message": str,                       # from "message" or "_raw" or "log"
        "raw": {...}                          # original event payload for auditability
      }
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = 10.0,
        verify: Optional[bool] = True,
        retries: int = 3,
        backoff: float = 0.5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.cfg = HttpConfig(
            timeout=timeout, verify=verify, retries=retries, backoff=backoff
        )

    # ---- internals ---------------------------------------------------------

    def _headers(self) -> Dict[str, str]:
        # Some Splunk deployments expect "Splunk <token>" rather than Bearer.
        # This adapter keeps "Bearer" to match the overall repo style; change if needed.
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }

    def _json_get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        resp = get_with_retry(url, headers=self._headers(), params=params, cfg=self.cfg)
        try:
            return resp.json()
        except ValueError as e:
            raise RuntimeError(f"SplunkAdapter: non-JSON response from {url}") from e

    # ---- canonicalization helpers -----------------------------------------

    @staticmethod
    def _pick_first(
        d: Dict[str, Any], keys: Tuple[str, ...], default: Any = None
    ) -> Any:
        for k in keys:
            if k in d and d[k] not in (None, ""):
                return d[k]
        return default

    def _canonicalize_events(self, data: Any) -> List[Dict[str, Any]]:
        """
        Convert Splunk search results into analyzer-ready incident dicts.
        Accepts either:
          - {"results": [ ... ]} or
          - [ ... ]   # already a list of events
        """
        if isinstance(data, dict) and "results" in data:
            events = data.get("results", [])
        elif isinstance(data, list):
            events = data
        else:
            events = []

        out: List[Dict[str, Any]] = []
        for idx, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue

            ts = self._pick_first(ev, ("timestamp", "_time", "time"))
            msg = self._pick_first(ev, ("message", "_raw", "log"), default="")
            sev = (
                str(self._pick_first(ev, ("severity", "level"), default="INFO")).upper()
                or "INFO"
            )
            service = self._pick_first(
                ev,
                (
                    "service",
                    "component",
                    "app",
                    "k8s_container",
                    "pod",
                    "sourcetype",
                    "source",
                ),
                default="unknown",
            )

            # Construct a stable-ish id if none provided
            _id = self._pick_first(ev, ("id", "event_id", "sid"))
            if not _id:
                _id = f"splunk-{idx}"

            out.append(
                {
                    "id": str(_id),
                    "service": str(service),
                    "severity": sev,
                    "timestamp": str(ts) if ts is not None else "",
                    "message": str(msg),
                    "raw": ev,  # keep raw for auditability
                }
            )
        return out

    # ---- public-ish API ----------------------------------------------------

    def search_events(
        self, query: str, earliest: str, latest: str, limit: int = 200
    ) -> List[Dict[str, Any]]:
        """
        Example search wrapper; adjust endpoint/params to your Splunk app if needed.

        NOTE: We return a *canonicalized* list suitable for direct merge into "incidents"
        so downstream analyzer logic never breaks on missing keys.
        """
        params = {
            "search": query,
            "earliest_time": earliest,
            "latest_time": latest,
            "output_mode": "json",
            "count": str(limit),
        }
        # Example endpoint for a Splunk app exposing a simple "search" HTTP API.
        data = self._json_get("/services/search/v2/jobs/export", params=params)
        return self._canonicalize_events(data)

    # Back-compat method if callers expect a dict with canonical keys
    def search(
        self,
        query: str,
        earliest: Optional[str] = None,
        latest: Optional[str] = None,
        limit: int = 200,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Legacy convenience returning full canonical shape:
          {"incidents": [ ...canonical incidents... ]}
        """
        # If explicit bounds are not provided, let Splunk side apply defaults.
        # Passing empty strings keeps param presence consistent if callers forward them.
        e = earliest if earliest is not None else ""
        l = latest if latest is not None else ""
        return {"incidents": self.search_events(query, e, l, limit=limit)}
