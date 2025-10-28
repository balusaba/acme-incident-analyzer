from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, MutableMapping, Optional, Protocol

import requests

DEFAULT_UA = "kubiya-incident-analyzer/1.0"


@dataclass
class HttpConfig:
    """Basic HTTP knobs with safe defaults."""

    timeout: float = 10.0  # seconds
    verify: Optional[bool] = True  # None -> defaults to True
    retries: int = 3  # total attempts
    backoff: float = 0.5  # base backoff for exponential retry


class BaseAdapter(Protocol):
    """Minimal contract for ingestion adapters."""

    def load_all(self) -> Dict[str, List[Any]]:
        """
        Return the canonical shape:
          {"incidents": [...], "deploys": [...], "metrics": [...]}
        """
        ...


def _merge_headers(h: Optional[Mapping[str, str]]) -> MutableMapping[str, str]:
    out: MutableMapping[str, str] = {"User-Agent": DEFAULT_UA}
    if h:
        out.update(h)
    return out


def get_with_retry(
    url: str,
    *,
    headers: Optional[Mapping[str, str]] = None,
    params: Optional[Mapping[str, Any]] = None,
    cfg: Optional[HttpConfig] = None,
) -> requests.Response:
    """
    GET with exponential backoff, TLS verify on by default, and status checks.
    No external libs required.
    """
    cfg = cfg or HttpConfig()
    verify = True if cfg.verify is None else cfg.verify

    last_exc: Optional[BaseException] = None
    for attempt in range(cfg.retries):
        try:
            resp = requests.get(
                url,
                headers=_merge_headers(headers),
                params=params,
                timeout=cfg.timeout,
                verify=verify,
            )
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            last_exc = e
            if attempt == cfg.retries - 1:
                raise
            # jittered exponential backoff
            sleep_s = cfg.backoff * (2**attempt) + random.uniform(0, cfg.backoff / 5)
            time.sleep(sleep_s)
    # Should never get here
    raise RuntimeError(f"get_with_retry exhausted retries for {url}") from last_exc
