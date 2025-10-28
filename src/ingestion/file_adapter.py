from __future__ import annotations

import csv
import gzip
import io
import json
import os
import sys
from typing import Any, Dict, List, Optional

from .base import BaseAdapter


class FileAdapter(BaseAdapter):
    """Load signals from a file or directory using simple filename heuristics."""

    def __init__(self, path: str):
        self.path = path

    # Helpers
    def _open_text(self, p: str):
        """Open a file as text, supporting optional gzip compression."""
        if p.lower().endswith(".gz"):
            # Use TextIOWrapper to ensure correct decoding
            return io.TextIOWrapper(gzip.open(p, "rb"), encoding="utf-8")
        return open(p, "r", encoding="utf-8")

    def _read_file(self, p: str) -> Any:
        """Read a single file and return parsed Python objects.

        Returns:
            - list[dict] for NDJSON/CSV
            - dict or list for JSON (as-is)
            - [] for unsupported files
        """
        pl = p.lower()

        try:
            if pl.endswith(".ndjson") or pl.endswith(".ndjson.gz"):
                out: List[Dict[str, Any]] = []
                with self._open_text(p) as f:
                    for line in f:
                        s = line.strip()
                        if not s:
                            continue
                        try:
                            out.append(json.loads(s))
                        except Exception as e:
                            print(f"[warn] skip invalid NDJSON line in {p}: {e}", file=sys.stderr)
                return out

            if pl.endswith(".json") or pl.endswith(".json.gz"):
                with self._open_text(p) as f:
                    return json.load(f)

            if pl.endswith(".csv"):
                rows: List[Dict[str, Any]] = []
                with open(p, newline="", encoding="utf-8") as f:
                    for r in csv.DictReader(f):
                        rows.append(r)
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

    def _merge_full_shape(self, base: Dict[str, List[Any]], obj: Dict[str, Any]) -> bool:
        """If obj looks like a full-shape payload, merge it and return True."""
        keys = {"incidents", "deploys", "metrics"}
        if isinstance(obj, dict) and keys.issubset(obj.keys()):
            for k in keys:
                v = obj.get(k) or []
                base[k] += v if isinstance(v, list) else [v]
            return True
        return False

    # Public API
    def load_all(self) -> Dict[str, List[Any]]:
        """Load all signals from the given path and return the canonical shape."""
        base: Dict[str, List[Any]] = {"incidents": [], "deploys": [], "metrics": []}
        p = self.path

        if os.path.isdir(p):
            # Deterministic order for stable prompts
            for name in sorted(os.listdir(p)):
                full = os.path.join(p, name)
                if not os.path.isfile(full) or name.startswith("."):
                    continue

                data = self._read_file(full)
                # If JSON file carried the full shape, merge and continue.
                if isinstance(data, dict) and self._merge_full_shape(base, data):
                    continue

                cat = self._category_from_name(name)
                if cat:
                    base[cat] += data if isinstance(data, list) else [data]
                else:
                    # Unknown category -> skip silently (or log)
                    print(f"[info] skip unrecognized file (no category match): {name}", file=sys.stderr)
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

        return base
