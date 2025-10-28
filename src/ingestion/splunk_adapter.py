from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import HttpConfig, get_with_retry


class SplunkAdapter:
    """
    Minimal Splunk REST adapter with safe HTTP defaults.
    Designed to be NO-OP in your offline runs; only used when configured.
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
        self.cfg = HttpConfig(timeout=timeout, verify=verify, retries=retries, backoff=backoff)

    # ---- internals ---------------------------------------------------------

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def _json_get(self, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        resp = get_with_retry(url, headers=self._headers(), params=params, cfg=self.cfg)
        try:
            return resp.json()
        except ValueError as e:
            raise RuntimeError(f"SplunkAdapter: non-JSON response from {url}") from e

    # ---- public-ish API ----------------------------------------------------

    def search_events(self, query: str, earliest: str, latest: str, limit: int = 200) -> List[Dict[str, Any]]:
        """
        Example search wrapper; your pipelines likely never call this during offline tests.
        Adjust endpoint/params to your Splunk deployment if you wire this up for real.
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
        # Normalize to a list of events
        if isinstance(data, dict) and "results" in data:
            return data["results"]  # type: ignore[return-value]
        if isinstance(data, list):
            return data
        return []
