from __future__ import annotations

import csv
import gzip
import io
import json
import os
import sys
from typing import Any, Dict, List, Optional, Iterable, Mapping

from .base import BaseAdapter


class FileAdapter(BaseAdapter):
    """Load signals from a file or directory using simple filename heuristics.

    Improvements vs prior:
      - Supports .ndjson, .ndjson.gz, .jsonl, .jsonl.gz
      - Adds a lightweight normalization pass to provide canonical keys expected downstream:
          * incidents: add "timestamp" if only "ts" exists
          * deploys:   add "started_at" (from "ts") when missing; ensure "ended_at" exists
          * metrics:   add "timestamp" if only "ts" exists
      - Keeps original keys (non-destructive) to avoid breaking callers/tests.
      - Deterministic directory read order for stable prompts/tests.
    """

    def __init__(self, path: str):
        self.path = path

    # --------------------------- helpers ---------------------------------

    def _open_text(self, p: str):
        """Open a file as text, supporting optional gzip compression."""
        if p.lower().endswith(".gz"):
            # Use TextIOWrapper to ensure correct decoding
            return io.TextIOWrapper(gzip.open(p, "rb"), encoding="utf-8")
        return open(p, "r", encoding="utf-8")

    def _read_file(self, p: str) -> Any:
        """Read a single file and return parsed Python objects.

        Returns:
            - list[dict] for NDJSON/JSONL/CSV
            - dict or list for JSON (as-is)
            - [] for unsupported files
        """
        pl = p.lower()

        try:
            # NDJSON / JSONL (optionally gzipped)
            if pl.endswith((".ndjson", ".ndjson.gz", ".jsonl", ".jsonl.gz")):
                out: List[Dict[str, Any]] = []
                with self._open_text(p) as f:
                    for line in f:
                        s = line.strip()
                        if not s:
                            continue
                        try:
                            obj = json.loads(s)
                            # only keep dict or wrap scalars to avoid upstream surprises
                            out.append(obj if isinstance(obj, dict) else {"value": obj})
                        except Exception as e:
                            print(
                                f"[warn] skip invalid NDJSON line in {p}: {e}",
                                file=sys.stderr,
                            )
                return out

            # JSON / JSON.GZ
            if pl.endswith((".json", ".json.gz")):
                with self._open_text(p) as f:
                    return json.load(f)

            # CSV
            if pl.endswith(".csv"):
                rows: List[Dict[str, Any]] = []
                with open(p, newline="", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        rows.append(dict(r))
                return rows

        except FileNotFoundError:
            print(f"[warn] file not found: {p}", file=sys.stderr)
        except json.JSONDecodeError as e:
            print(f"[warn] invalid JSON in {p}: {e}", file=sys.stderr)
        except Exception as e:
            print(f"[warn] error reading {p}: {e}", file=sys.stderr)

        # Unsupported extension or failure -> empty result
        return []

    @staticmethod
    def _category_from_name(name: str) -> Optional[str]:
        """Infer category from filename."""
        n = name.lower()
        if "incident" in n:
            return "incidents"
        if "deploy" in n:
            return "deploys"
        if "metric" in n:
            return "metrics"
        return None

    def _merge_full_shape(
        self, base: Dict[str, List[Any]], obj: Dict[str, Any]
    ) -> bool:
        """If obj looks like a full-shape payload, merge it and return True."""
        keys = {"incidents", "deploys", "metrics"}
        if isinstance(obj, dict) and keys.issubset(obj.keys()):
            for k in keys:
                v = obj.get(k) or []
                base[k] += v if isinstance(v, list) else [v]
            return True
        return False

    # ---------------------- normalization helpers ------------------------

    @staticmethod
    def _normalize_incident(d: Dict[str, Any]) -> None:
        # Provide canonical "timestamp" without removing original "ts"
        if "timestamp" not in d and "ts" in d:
            d["timestamp"] = d["ts"]

    @staticmethod
    def _normalize_deploy(d: Dict[str, Any]) -> None:
        # Provide canonical deploy window fields
        if "started_at" not in d and "ts" in d:
            d["started_at"] = d["ts"]
        # If no explicit ended_at, treat as point-in-time window start
        if "ended_at" not in d and "started_at" in d:
            d["ended_at"] = d["started_at"]

    @staticmethod
    def _normalize_metric(d: Dict[str, Any]) -> None:
        if "timestamp" not in d and "ts" in d:
            d["timestamp"] = d["ts"]

    def _normalize_collections(self, base: Dict[str, List[Any]]) -> None:
        """Non-destructive normalization for downstream analyzers (adds fields if missing)."""
        for inc in base.get("incidents", []) or []:
            if isinstance(inc, dict):
                self._normalize_incident(inc)
        for dep in base.get("deploys", []) or []:
            if isinstance(dep, dict):
                self._normalize_deploy(dep)
        for met in base.get("metrics", []) or []:
            if isinstance(met, dict):
                self._normalize_metric(met)

    # --------------------------- public API ------------------------------

    def load_all(self) -> Dict[str, List[Any]]:
        """Load all signals from the given path and return the canonical shape."""
        base: Dict[str, List[Any]] = {"incidents": [], "deploys": [], "metrics": []}
        p = self.path

        if os.path.isdir(p):
            # Deterministic order for stable prompts/tests
            for name in sorted(os.listdir(p)):
                full = os.path.join(p, name)
                if not os.path.isfile(full) or name.startswith("."):
                    continue

                data = self._read_file(full)
                # If JSON carried the full shape, merge and continue.
                if isinstance(data, dict) and self._merge_full_shape(base, data):
                    continue

                cat = self._category_from_name(name)
                if cat:
                    base[cat] += data if isinstance(data, list) else [data]
                else:
                    # Unknown category -> skip silently (informational log)
                    print(
                        f"[info] skip unrecognized file (no category match): {name}",
                        file=sys.stderr,
                    )
        else:
            # Single file input
            data = self._read_file(p)
            # Try to infer category from the file name
            cat = self._category_from_name(os.path.basename(p))
            if isinstance(data, dict) and self._merge_full_shape(base, data):
                pass  # merged
            elif cat:
                base[cat] += data if isinstance(data, list) else [data]
            else:
                # Historical behavior: default to incidents for single-file paths
                base["incidents"] += data if isinstance(data, list) else [data]

        # Add canonical fields where helpful; do not remove original ones.
        self._normalize_collections(base)
        return base
