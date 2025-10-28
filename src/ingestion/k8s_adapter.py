from __future__ import annotations

from typing import Any, Dict, List, Optional

from .base import HttpConfig, get_with_retry


class K8sAdapter:
    """
    Minimal Kubernetes metrics adapter (e.g., metrics-server or a custom gateway).
    - Uses bearer token if provided.
    - Strict TLS verify + retry/backoff via HttpConfig.
    - Exposes both raw node metrics and a CANONICAL metrics list the analyzer can consume.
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
        self.cfg = HttpConfig(
            timeout=timeout, verify=verify, retries=retries, backoff=backoff
        )

    # ----------------------------- internals ------------------------------

    def _headers(self) -> Dict[str, str]:
        h: Dict[str, str] = {"Accept": "application/json"}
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

    # ----------------------------- public API -----------------------------

    # Raw node metrics (as returned by metrics.k8s.io)
    def node_metrics(self) -> Any:
        """
        Returns the raw NodeMetricsList document, e.g.:
          {
            "items": [
              {"metadata": {"name": "ip-1-2-3-4"}, "timestamp": "...Z", "usage": {"cpu": "12345n", "memory": "1234Ki"}},
              ...
            ]
          }
        """
        return self._json_get("/apis/metrics.k8s.io/v1beta1/nodes")

    # Canonical metrics for the analyzer (list of dicts with: service|name, timestamp, value)
    def metrics(self) -> List[Dict[str, Any]]:
        """
        Converts node metrics into analyzer-friendly points:
          [
            {"service": "node/<name>", "metric": "cpu_cores",    "timestamp": "<iso8601>", "value": <float cores>},
            {"service": "node/<name>", "metric": "memory_bytes", "timestamp": "<iso8601>", "value": <float bytes>}
          ]
        """
        data = self.node_metrics()
        items = data.get("items", []) if isinstance(data, dict) else []
        out: List[Dict[str, Any]] = []
        for it in items:
            try:
                meta = it.get("metadata", {}) if isinstance(it, dict) else {}
                name = meta.get("name", "unknown")
                ts = it.get("timestamp") or it.get("window")  # prefer timestamp
                usage = it.get("usage", {}) or {}

                cpu_s = str(usage.get("cpu", "0"))
                mem_s = str(usage.get("memory", "0"))

                cpu_cores = _cpu_to_cores(cpu_s)
                mem_bytes = _mem_to_bytes(mem_s)

                if ts:
                    out.append(
                        {
                            "service": f"node/{name}",
                            "metric": "cpu_cores",
                            "timestamp": ts,
                            "value": float(cpu_cores),
                        }
                    )
                    out.append(
                        {
                            "service": f"node/{name}",
                            "metric": "memory_bytes",
                            "timestamp": ts,
                            "value": float(mem_bytes),
                        }
                    )
            except Exception:
                # Best-effort; skip malformed items rather than fail the run.
                continue
        return out

    # Legacy, used by src/main.py if present. Returns full canonical shape.
    def fetch(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        Legacy convenience: return {"metrics": <canonical list>} so the main() merge path
        can consume it directly when checking hasattr(k8s, "fetch").
        """
        return {"metrics": self.metrics()}


# ----------------------------- unit helpers -----------------------------


def _cpu_to_cores(cpu: str) -> float:
    """
    Convert Kubernetes CPU quantity to cores.
      - "1000m"  => 1.0
      - "250m"   => 0.25
      - "500n"   => 5e-7
      - "2"      => 2.0
    """
    cpu = cpu.strip().lower()
    try:
        if cpu.endswith("m"):  # millicores
            return float(cpu[:-1]) / 1000.0
        if cpu.endswith("n"):  # nanocores
            return float(cpu[:-1]) / 1_000_000_000.0
        # plain number => cores
        return float(cpu)
    except Exception:
        return 0.0


def _mem_to_bytes(mem: str) -> float:
    """
    Convert Kubernetes memory quantity to bytes.
      - "1234Ki" => 1234 * 1024
      - "512Mi"  => 512 * 1024^2
      - "2Gi"    => 2 * 1024^3
      - "2048"   => 2048.0 (already bytes)
    """
    mem = mem.strip()
    SUFFIX = {
        "ki": 1024,
        "mi": 1024**2,
        "gi": 1024**3,
        "ti": 1024**4,
        "pi": 1024**5,
        "ei": 1024**6,
        "k": 1000,
        "m": 1000**2,
        "g": 1000**3,
        "t": 1000**4,
        "p": 1000**5,
        "e": 1000**6,
    }
    try:
        lower = mem.lower()
        for suf, mul in SUFFIX.items():
            if lower.endswith(suf):
                return float(lower[: -len(suf)]) * mul
        return float(lower)  # assume already bytes
    except Exception:
        return 0.0
