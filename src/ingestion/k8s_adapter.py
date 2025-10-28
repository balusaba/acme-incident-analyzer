from __future__ import annotations

from typing import Any, Dict, Optional

from .base import HttpConfig, get_with_retry


class K8sAdapter:
    """
    Minimal Kubernetes metrics adapter (e.g., metrics-server or custom gateway).
    Uses bearer token if provided; defaults to strict TLS verify + retry.
    """

    def __init__(
        self,
        base_url: str,
        bearer: Optional[str] = None,
        *,
        timeout: float = 10.0,
        verify: Optional[bool] = True,
        retries: int = 3,
        backoff: float = 0.5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.bearer = bearer
        self.cfg = HttpConfig(timeout=timeout, verify=verify, retries=retries, backoff=backoff)

    def _headers(self) -> Dict[str, str]:
        h: Dict[str, str] = {}
        if self.bearer:
            h["Authorization"] = f"Bearer {self.bearer}"
        return h

    def _json_get(self, path: str) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        resp = get_with_retry(url, headers=self._headers(), cfg=self.cfg)
        try:
            return resp.json()
        except ValueError as e:
            raise RuntimeError(f"K8sAdapter: non-JSON response from {url}") from e

    # Example: fetch node metrics JSON from a metrics gateway
    def node_metrics(self) -> Any:
        return self._json_get("/apis/metrics.k8s.io/v1beta1/nodes")
