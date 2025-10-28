from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Any, Mapping, MutableMapping, Optional

import requests

DEFAULT_UA = "kubiya-incident-analyzer/1.0"


@dataclass
class HttpConfig:
    """Basic HTTP knobs with safe defaults."""

    timeout: float = 10.0  # seconds
    verify: Optional[bool] = True  # None -> defaults to True
    retries: int = 3  # total attempts (min 1 enforced in client)
    backoff: float = 0.5  # base backoff for exponential retry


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

    Retries:
      - Retries on any requests.RequestException (timeouts, connection errors,
        and non-2xx HTTP responses via raise_for_status()).
      - Enforces a minimum of 1 attempt even if cfg.retries <= 0.
      - Backoff: cfg.backoff * (2**attempt) + small jitter
    """
    cfg = cfg or HttpConfig()
    verify = True if cfg.verify is None else cfg.verify
    attempts = max(1, int(cfg.retries))

    last_exc: Optional[BaseException] = None
    for attempt in range(attempts):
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
            # On final attempt, re-raise
            if attempt == attempts - 1:
                raise
            # Jittered exponential backoff before next attempt
            sleep_s = cfg.backoff * (2**attempt) + random.uniform(0, cfg.backoff / 5.0)
            time.sleep(sleep_s)

    # Defensive: should never hit this due to the return/raise paths above.
    raise RuntimeError(f"get_with_retry exhausted retries for {url}") from last_exc
