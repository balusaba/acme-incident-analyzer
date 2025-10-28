# mock_services/app.py
from __future__ import annotations

import asyncio
import os
import random
import string
from collections import deque
from datetime import datetime, timezone, timedelta
from typing import Any, Deque, Dict, List

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
import uvicorn

app = FastAPI(title="Kubiya Mock Signals")

# ---- Config ----
EVENT_RATE_PER_SEC = int(os.getenv("EVENT_RATE_PER_SEC", "12"))
MAX_EVENTS = int(os.getenv("MAX_EVENTS", "20000"))
SERVICES = [
    s.strip()
    for s in os.getenv(
        "SERVICES", "payments-service,checkout-service,fraud-service"
    ).split(",")
]
REGION = os.getenv("REGION", "us-east-1")
ENV = os.getenv("ENV", "prod")

# ---- State ----
events: Deque[Dict[str, Any]] = deque(maxlen=MAX_EVENTS)

# A few message templates to ensure easy differentiation
ERROR_TEMPLATES = [
    "[ERROR] timeout connecting to {host}:5432",
    "[ERROR] connection pool exhausted (pool={pool}, in_use={use})",
    "[ERROR] 5xx spike observed (rate={rate}/s)",
    "[ERROR] regex backtracking explosion on pattern '{pattern}'",
    "[ERROR] downstream dependency latency p95={p95}ms",
]
WARN_TEMPLATES = [
    "[WARN] elevated error rate detected ({val}%)",
    "[WARN] circuit breaker open; fallback enabled",
    "[WARN] CPU spike on node {node}: {cpu}%",
]
INFO_TEMPLATES = [
    "[INFO] deploy {version} completed",
    "[INFO] autoscale event: replicas={replicas}",
    "[INFO] processed {count} transactions in {mode} mode",
]

HOSTS = ["db01", "db-ro", "pgpool", "cache01"]
PATTERNS = ["^fraud.+$", "(merchant|partner).*", ".*(special|unicode).*"]
NODES = ["ip-10-0-1-21", "ip-10-0-1-34", "ip-10-0-2-11"]
VERSIONS = ["v1.41", "v1.42", "v2.0.1", "v2.1.0"]
MODES = ["normal", "bypass"]
SEVERITIES = ["SEV2", "SEV3"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _rid(prefix: str = "evt") -> str:
    return f"{prefix}-{''.join(random.choices(string.ascii_lowercase + string.digits, k=8))}"


def _an_event() -> Dict[str, Any]:
    svc = random.choice(SERVICES)
    sev = random.choice(SEVERITIES + ["SEV2", "SEV3", "SEV3"])  # bias to SEV2/3
    t = _now()
    msg_kind = random.choices(["ERROR", "WARN", "INFO"], weights=[6, 2, 1])[0]

    if msg_kind == "ERROR":
        tmpl = random.choice(ERROR_TEMPLATES)
        msg = tmpl.format(
            host=random.choice(HOSTS),
            pool=random.randint(40, 150),
            use=random.randint(40, 150),
            rate=random.randint(5, 50),
            pattern=random.choice(PATTERNS),
            p95=random.randint(250, 1200),
        )
    elif msg_kind == "WARN":
        tmpl = random.choice(WARN_TEMPLATES)
        msg = tmpl.format(
            val=round(random.uniform(0.5, 5.0), 2),
            node=random.choice(NODES),
            cpu=random.randint(70, 98),
        )
    else:
        tmpl = random.choice(INFO_TEMPLATES)
        msg = tmpl.format(
            version=random.choice(VERSIONS),
            replicas=random.randint(1, 12),
            count=random.randint(400, 2500),
            mode=random.choice(MODES),
        )

    # Splunk-like "event" we will later normalize in analyzer
    return {
        "id": _rid("evt"),
        "service": svc,
        "severity": sev,
        "timestamp": t.isoformat().replace("+00:00", "Z"),
        "message": msg,
        "env": ENV,
        "region": REGION,
        "namespace": f"prod-{svc.split('-')[0]}",
        "pod": f"{svc[:8]}-{_rid('pod')[:6]}",
        "k8s_container": svc.split("-")[0],
        "trace_id": _rid("trace"),
        "hostname": random.choice(["ip-10-0-1-21", "ip-10-0-1-34", "ip-10-0-2-11"]),
    }


async def _generator():
    # Warmup: produce a small backfill for immediate readiness
    for _ in range(EVENT_RATE_PER_SEC * 5):
        events.append(_an_event())

    # Continuous stream
    while True:
        for _ in range(EVENT_RATE_PER_SEC):
            events.append(_an_event())
        await asyncio.sleep(1.0)


@app.on_event("startup")
async def startup():
    asyncio.create_task(_generator())


@app.get("/ready")
async def ready(min_events: int = Query(60, ge=1)):
    return {"ready": len(events) >= min_events, "count": len(events)}


# --- Splunk-ish API ----------------------------------------------------------
# Mimic: GET /services/search/v2/jobs/export?search=...&earliest_time=...&latest_time=...&count=N
@app.get("/services/search/v2/jobs/export")
async def splunk_export(
    search: str = Query(""),
    earliest_time: str = Query(None),
    latest_time: str = Query(None),
    count: int = Query(200, ge=1, le=5000),
):
    # Simple filter: honor 'error'/'warn'/'info' tokens if present
    tokens = {t.lower() for t in search.split()}

    def _match(e: Dict[str, Any]) -> bool:
        msg = e.get("message", "").lower()
        ok = True
        if "error" in tokens:
            ok = ok and "[error]" in msg
        if "warn" in tokens:
            ok = ok and "[warn]" in msg
        if "info" in tokens:
            ok = ok and "[info]" in msg
        return ok

    # Time bound filter (best-effort)
    def _parse_iso(s: str) -> datetime:
        s = s or ""
        if s.endswith("Z"):
            s = s.replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(s)
        except Exception:
            return _now() - timedelta(minutes=30)

    lo = _parse_iso(earliest_time) if earliest_time else _now() - timedelta(minutes=30)
    hi = _parse_iso(latest_time) if latest_time else _now() + timedelta(minutes=1)

    filtered = [e for e in list(events)[-MAX_EVENTS:] if _match(e)]
    filtered = [
        e
        for e in filtered
        if lo <= datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) <= hi
    ]
    # Return newest first up to 'count'
    payload = {"results": list(reversed(filtered))[:count]}
    return JSONResponse(payload)


# --- K8s metrics gateway-ish -------------------------------------------------
# Mimic: GET /apis/metrics.k8s.io/v1beta1/nodes
@app.get("/apis/metrics.k8s.io/v1beta1/nodes")
async def k8s_nodes():
    # Produce a small set of node metrics with jitter
    now = _now().isoformat().replace("+00:00", "Z")
    nodes = []
    for node in NODES:
        cpu = random.randint(20, 95)
        mem = random.randint(30, 92)
        nodes.append(
            {
                "metadata": {"name": node},
                "timestamp": now,
                "window": "30s",
                "usage": {"cpu": f"{cpu}%", "memory": f"{mem}%"},
            }
        )
    return {
        "kind": "NodeMetricsList",
        "apiVersion": "metrics.k8s.io/v1beta1",
        "items": nodes,
    }


if __name__ == "__main__":
    uvicorn.run("app:app", host="0.0.0.0", port=8000)
