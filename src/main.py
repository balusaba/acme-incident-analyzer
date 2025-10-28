from __future__ import annotations

import argparse
import os
import sys
import time
import pathlib
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Iterable, List, Optional, Tuple

from src.ingestion.file_adapter import FileAdapter
from src.ingestion.splunk_adapter import SplunkAdapter
from src.ingestion.k8s_adapter import K8sAdapter
from src.analysis.incident_analyzer import (
    IncidentAnalyzer,
    _parse_time,
)  # _parse_time used for windowing
from src.llm.providers import make_provider
from src.report.report import write_reports


# ----------------------------- CLI -------------------------------------------


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the analyzer."""
    p = argparse.ArgumentParser(
        description="Kubiya Incident Analyzer CLI (hybrid correlation + LLM synthesis)"
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser(
        "analyze", help="Run analysis over inputs and write reports to --outdir"
    )
    a.add_argument(
        "--inputs",
        default="data/",
        help="Path to a file or directory with signals (default: data/)",
    )
    a.add_argument(
        "--outdir", default="out/", help="Output directory for reports (default: out/)"
    )
    a.add_argument(
        "--provider",
        default=os.getenv("PROVIDER", "auto"),
        help="Provider selection: mock|openai|anthropic|both|auto (default: env PROVIDER or 'auto')",
    )
    a.add_argument(
        "--window-minutes",
        type=int,
        default=30,
        help="Correlation window in minutes (default: 30)",
    )
    a.add_argument("--splunk-url", help="Splunk base URL (optional)")
    a.add_argument(
        "--splunk-token", help="Splunk token (env var recommended; will not be printed)"
    )
    a.add_argument("--splunk-query", help="Splunk search query (optional)")
    a.add_argument("--k8s-metrics-url", help="K8s metrics URL (optional)")
    a.add_argument(
        "--k8s-bearer",
        help="K8s bearer token (env var recommended; will not be printed)",
    )
    return p.parse_args()


# ----------------------------- helpers ---------------------------------------


def ensure_dir(path: str | pathlib.Path) -> None:
    """Create the output directory if it does not exist (idempotent)."""
    pathlib.Path(path).mkdir(parents=True, exist_ok=True)


def _counts(data: Dict[str, Any]) -> str:
    """Return a human-readable count summary for loaded signals."""
    i = len(data.get("incidents", []) or [])
    d = len(data.get("deploys", []) or [])
    m = len(data.get("metrics", []) or [])
    return f"{i} incidents, {d} deploys, {m} metrics"


def _merge_canonical(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    """Shallow merge canonical keys {incidents, deploys, metrics}."""
    for k in ("incidents", "deploys", "metrics"):
        if k in src and src[k]:
            dst[k] = (dst.get(k, []) or []) + (src[k] or [])


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _derive_time_bounds(data: Dict[str, Any], window_min: int) -> Tuple[str, str]:
    """
    Derive earliest/latest ISO strings for Splunk queries using the data window or 'now'.
    This is best-effort; safe for demos.
    """
    now = datetime.now(timezone.utc)
    all_ts: List[datetime] = []

    def take_ts(items: Iterable[Dict[str, Any]], key: str) -> None:
        for x in items:
            ts = x.get(key)
            if isinstance(ts, str):
                try:
                    all_ts.append(_parse_time(ts))
                except Exception:
                    # Skip unparseable timestamps; keep best-effort behavior.
                    pass

    # NOTE: all first-party data files use "timestamp"/"started_at"/"ended_at"
    take_ts(data.get("incidents") or [], "timestamp")
    take_ts(data.get("deploys") or [], "started_at")
    take_ts(data.get("deploys") or [], "ended_at")
    take_ts(data.get("metrics") or [], "timestamp")

    if all_ts:
        earliest = min(all_ts) - timedelta(minutes=window_min)
        latest = max(all_ts) + timedelta(minutes=window_min)
    else:
        earliest = now - timedelta(minutes=window_min)
        latest = now + timedelta(minutes=window_min)

    return _iso(earliest), _iso(latest)


def _get_env_float(name: str, default: float) -> float:
    """Read an env var as float with a safe default."""
    try:
        v = os.getenv(name, "")
        return float(v) if v else default
    except Exception:
        return default


def _env_snapshot() -> Dict[str, Any]:
    """Minimal env snapshot for audit; write_reports will redact sensitive keys."""
    keys = [
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_MODEL",
        "PROVIDER",
        "TIMEOUT_SECONDS",
        "TEMPERATURE",
        "MAX_TOKENS",
        "SPLUNK_TOKEN",
        "K8S_BEARER",
    ]
    return {k: os.getenv(k) for k in keys if k in os.environ}


# ----------------------------- main ------------------------------------------


def main() -> int:
    """CLI main. Returns an exit code."""
    args = parse_args()

    if args.cmd != "analyze":
        print("[error] no command provided", file=sys.stderr)
        return 2

    ensure_dir(args.outdir)

    # Ingestion: files first (offline-friendly, deterministic).
    ing = FileAdapter(args.inputs)
    data = ing.load_all()
    print(f"[info] loaded signals: {_counts(data)} from '{args.inputs}'")

    # Optional Splunk. Never print tokens.
    if args.splunk_url and args.splunk_token and args.splunk_query:
        try:
            spl = SplunkAdapter(
                base_url=args.splunk_url,
                token=args.splunk_token,
                timeout=_get_env_float("TIMEOUT_SECONDS", 10.0),
                verify=True,  # strict TLS by default
            )
            # Prefer typed method if present; else try a generic 'search'
            earliest, latest = _derive_time_bounds(data, args.window_minutes)
            try:
                # Our hardened adapter
                events = spl.search_events(
                    query=args.splunk_query, earliest=earliest, latest=latest, limit=200
                )
                # Normalize: append to incidents (best-effort demo mapping)
                if isinstance(events, list):
                    _merge_canonical(data, {"incidents": events})
                    print(f"[info] splunk: merged {len(events)} events into incidents")
                else:
                    print(
                        "[warn] splunk: search_events returned non-list; skipping merge",
                        file=sys.stderr,
                    )
            except AttributeError:
                # Fallback to older/original adapter shape if present
                if hasattr(spl, "search"):
                    res = spl.search(args.splunk_query)
                    if isinstance(res, dict):
                        _merge_canonical(data, res)
                        print(f"[info] splunk: merged {_counts(res)}")
                    else:
                        print(
                            "[warn] splunk.search did not return canonical dict; skipping merge",
                            file=sys.stderr,
                        )
                else:
                    print(
                        "[warn] splunk adapter has no supported search method; skipping",
                        file=sys.stderr,
                    )
        except Exception as e:
            print(f"[warn] splunk adapter failed: {e}", file=sys.stderr)

    # Optional K8s metrics (strict TLS by default).
    if args.k8s_metrics_url and args.k8s_bearer:
        try:
            k8s = K8sAdapter(
                base_url=args.k8s_metrics_url,
                bearer=args.k8s_bearer,
                timeout=_get_env_float("TIMEOUT_SECONDS", 10.0),
                verify=True,  # strict TLS by default
            )
            # Prefer hardened method
            merged = False
            try:
                if hasattr(k8s, "fetch"):
                    res = k8s.fetch()  # legacy shape: canonical dict
                    if isinstance(res, dict):
                        _merge_canonical(data, res)
                        print(f"[info] k8s: merged {_counts(res)}")
                        merged = True
                if not merged and hasattr(k8s, "node_metrics"):
                    metrics = k8s.node_metrics()
                    # Best-effort: if we get a dict/list, stash under metrics
                    if isinstance(metrics, (list, dict)):
                        _merge_canonical(
                            data,
                            {
                                "metrics": [metrics]
                                if isinstance(metrics, dict)
                                else metrics
                            },
                        )
                        n = len(metrics) if isinstance(metrics, list) else 1
                        print(f"[info] k8s: merged node metrics ({n})")
                        merged = True
                if not merged:
                    print(
                        "[warn] k8s adapter returned unsupported shape; skipping merge",
                        file=sys.stderr,
                    )
            except AttributeError:
                print(
                    "[warn] k8s adapter has no supported method; skipping",
                    file=sys.stderr,
                )
        except Exception as e:
            print(f"[warn] k8s adapter failed: {e}", file=sys.stderr)

    # Provider selection (auto chooses live providers when keys exist; else mock).
    provider = make_provider(args.provider)
    try:
        pname = provider.name()
    except Exception:
        pname = "unknown"
    print(f"[info] provider: {pname} (window={args.window_minutes}m)")

    # Analyze
    analyzer = IncidentAnalyzer(
        deploy_pad_min=args.window_minutes,
        metric_win_min=args.window_minutes,
    )
    start = time.time()

    # Split canonical dict for analyzer.run(...)
    incidents = data.get("incidents") or []
    deploys = data.get("deploys") or []
    metrics = data.get("metrics") or []

    result, audit = analyzer.run(
        incidents=incidents,
        deploys=deploys,
        metrics=metrics,
        provider=provider,
    )
    audit["timing_ms_total"] = int((time.time() - start) * 1000)
    # Optional env snapshot for audit (write_reports will redact secrets)
    audit["env"] = _env_snapshot()

    # Report
    write_reports(result, audit, args.outdir)
    out_json = str(pathlib.Path(args.outdir) / "report.json")
    out_md = str(pathlib.Path(args.outdir) / "report.md")
    out_audit = str(pathlib.Path(args.outdir) / "audit.json")
    print(f"[ok] wrote: {out_json}, {out_md}, {out_audit}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
