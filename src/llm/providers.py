from __future__ import annotations

import json
import os
from typing import Any, Dict, Tuple, Optional

import requests


JSONDict = Dict[str, Any]


# ---------------------------- Helpers ----------------------------------------


def _safe_json_loads(text: str) -> JSONDict:
    """Parse JSON content, with best-effort repair if providers add stray text.

    Strategy (conservative to avoid masking real errors):
      1) Try json.loads directly.
      2) Strip common code fences/backticks.
      3) Trim to the outermost {...} block if present.
      4) Fallback to {}.
    """
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8", errors="ignore")
        except Exception:
            text = str(text)

    t = text.strip()
    # Remove common markdown fences if a model ignored "STRICT JSON ONLY"
    if t.startswith("```"):
        # Remove leading/trailing backticks without being too smart
        t = t.strip("`").strip()

    # Try as-is first
    try:
        return json.loads(t)
    except Exception:
        pass

    # Best-effort: extract bracketed JSON object
    try:
        start = t.find("{")
        end = t.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(t[start : end + 1])
    except Exception:
        pass

    # Give the caller an empty dict; IncidentAnalyzer will harden result.
    return {}


def _conf(text: str) -> float:
    """Compute a tiny pseudo-confidence heuristic based on content length.

    Demo-only; real scoring should use provider-native scores or calibration.
    """
    n = max(0, min(1, 0.6 + (len(text) % 17) / 100.0))
    return round(n, 2)


def _extract_openai_content(resp_json: JSONDict) -> str:
    """Normalize OpenAI Responses/Chat Completions shapes to a single text."""
    # Responses API
    if "output_text" in resp_json:
        return resp_json.get("output_text", "") or ""
    # Chat Completions API
    try:
        return (
            resp_json.get("choices", [{}])[0].get("message", {}).get("content", "")
            or ""
        )
    except Exception:
        return ""


def _extract_openai_usage(resp_json: JSONDict) -> JSONDict:
    """Extract token usage if available."""
    usage = resp_json.get("usage", {}) or {}
    # Standard fields: prompt_tokens, completion_tokens, total_tokens
    out: JSONDict = {}
    if isinstance(usage, dict):
        if (
            "prompt_tokens" in usage
            or "completion_tokens" in usage
            or "total_tokens" in usage
        ):
            out = {
                "in": usage.get("prompt_tokens"),
                "out": usage.get("completion_tokens"),
                "total": usage.get("total_tokens"),
            }
    return out


def _extract_anthropic_content(resp_json: JSONDict) -> str:
    """Normalize Anthropic Messages API content list -> text."""
    try:
        blocks = resp_json.get("content", [])
        if blocks and isinstance(blocks, list):
            # Take first text block
            blk = blocks[0]
            if isinstance(blk, dict):
                # Newer SDKs: {"type": "text", "text": "..."}
                if "text" in blk:
                    return blk["text"] or ""
                # Older: same
    except Exception:
        pass
    return ""


def _extract_anthropic_usage(resp_json: JSONDict) -> JSONDict:
    """Extract Anthropic token usage if available."""
    usage = resp_json.get("usage", {}) or {}
    if isinstance(usage, dict):
        return {
            "in": usage.get("input_tokens"),
            "out": usage.get("output_tokens"),
            "total": (
                (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0)
            )
            if usage
            else None,
        }
    return {}


# ---------------------------- Provider base ----------------------------------


class BaseProvider:
    """Minimal interface that concrete providers implement."""

    def name(self) -> str:
        return "base"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[JSONDict, JSONDict]:
        """Return (structured_json, info_map)."""
        raise NotImplementedError


# ---------------------------- OpenAI -----------------------------------------


class OpenAIProvider(BaseProvider):
    """Call OpenAI (Chat Completions or Responses API) and request JSON output."""

    def __init__(self) -> None:
        self.key = os.getenv("OPENAI_API_KEY")
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.base = os.getenv("OPENAI_API_BASE", "https://api.openai.com")
        self.path = os.getenv(
            "OPENAI_PATH", "/v1/chat/completions"
        )  # or "/v1/responses"

    def name(self) -> str:
        return "openai"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[JSONDict, JSONDict]:
        if not self.key:
            raise RuntimeError("OPENAI_API_KEY not set")

        headers = {
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }
        timeout = int(os.getenv("TIMEOUT_SECONDS", "20"))

        # Support both Chat Completions and Responses API; prefer JSON mode where supported.
        if self.path.endswith("/responses"):
            body = {
                "model": self.model,
                "temperature": temperature,
                "max_output_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "input": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
        else:
            body = {
                "model": self.model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }

        url = f"{self.base}{self.path}"
        r = requests.post(url, headers=headers, json=body, timeout=timeout)
        r.raise_for_status()
        j = r.json()

        content = _extract_openai_content(j)
        data = _safe_json_loads(content)

        info: JSONDict = {"openai": {"confidence": _conf(content)}}
        usage = _extract_openai_usage(j)
        if usage:
            info["openai"]["tokens"] = usage  # type: ignore[index]

        return data, info


# ---------------------------- Anthropic --------------------------------------


class AnthropicProvider(BaseProvider):
    """Call Anthropic (Messages API) and request JSON output."""

    def __init__(self) -> None:
        self.key = os.getenv("ANTHROPIC_API_KEY")
        self.model = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-latest")
        self.base = os.getenv("ANTHROPIC_API_BASE", "https://api.anthropic.com")
        self.path = os.getenv("ANTHROPIC_PATH", "/v1/messages")
        self.ver = os.getenv("ANTHROPIC_VERSION", "2023-06-01")

    def name(self) -> str:
        return "anthropic"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[JSONDict, JSONDict]:
        if not self.key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")

        headers = {
            "x-api-key": self.key,
            "anthropic-version": self.ver,
            "Content-Type": "application/json",
        }
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            "response_format": {"type": "json_object"},
        }

        url = f"{self.base}{self.path}"
        r = requests.post(
            url,
            headers=headers,
            json=body,
            timeout=int(os.getenv("TIMEOUT_SECONDS", "20")),
        )
        r.raise_for_status()
        jr = r.json()

        content = _extract_anthropic_content(jr)
        data = _safe_json_loads(content)

        info: JSONDict = {"anthropic": {"confidence": _conf(content)}}
        usage = _extract_anthropic_usage(jr)
        if usage:
            info["anthropic"]["tokens"] = usage  # type: ignore[index]

        return data, info


# ---------------------------- Mock -------------------------------------------


class MockProvider(BaseProvider):
    """Return a deterministic, representative JSON payload for offline mode."""

    def name(self) -> str:
        return "mock"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[JSONDict, JSONDict]:
        data: JSONDict = {
            "summary": "Spike in error rate for payments-service after deploy v1.42; DB connection pool saturation suspected.",
            "incidents": [
                {
                    "id": "mock-1",
                    "service": "payments-service",
                    "severity": "SEV2",
                    "likely_cause": "Deploy v1.42 increased DB connections; exceeded pool.",
                    "evidence": [
                        "[ERROR] timeout to db01",
                        "deploy v1.42 at 2025-10-14T09:40Z",
                    ],
                    "confidence": 0.74,
                    "suggested_actions": [
                        "Rollback to v1.41",
                        "Increase pool temporarily",
                        "Investigate slow queries",
                    ],
                }
            ],
            "impacted_services": ["payments-service"],
            # Strings are allowed; the analyzer hardens/normalizes and prioritizes if dicts are provided.
            "next_steps": [
                "Rollback and monitor error rate",
                "Add circuit breaker on DB calls",
            ],
        }
        return data, {"mock": {"confidence": 0.7}}

    # End MockProvider


# ---------------------------- Both / Auto compare ----------------------------


class BothProvider(BaseProvider):
    """Call multiple providers, compare results, and choose/merge conservatively."""

    def __init__(self, have_openai: bool, have_anthropic: bool) -> None:
        self.o = OpenAIProvider() if have_openai else None
        self.a = AnthropicProvider() if have_anthropic else None
        self.m = MockProvider()

    def name(self) -> str:
        return "both"

    def _call(
        self, p: BaseProvider, sp: str, up: str, t: float, mx: int
    ) -> Tuple[Optional[JSONDict], JSONDict]:
        try:
            return p.generate_json(sp, up, t, mx)
        except Exception as e:
            # Capture errors for comparison map; analyzer will still harden output.
            return None, {"error": str(e)}

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[JSONDict, JSONDict]:
        results: Dict[str, JSONDict] = {}
        compare: JSONDict = {}

        if self.o:
            oj, oinfo = self._call(
                self.o, system_prompt, user_prompt, temperature, max_tokens
            )
            if oj:
                results["openai"] = oj
            if isinstance(oinfo, dict):
                compare["openai"] = oinfo.get("openai", oinfo)

        if self.a:
            aj, ainfo = self._call(
                self.a, system_prompt, user_prompt, temperature, max_tokens
            )
            if aj:
                results["anthropic"] = aj
            if isinstance(ainfo, dict):
                compare["anthropic"] = ainfo.get("anthropic", ainfo)

        if not results:
            # Fall back to deterministic mock if nothing succeeded.
            mj, minfo = self.m.generate_json(
                system_prompt, user_prompt, temperature, max_tokens
            )
            pc = {
                "mock": minfo.get("mock", {}),
                "final_choice": "mock",
                "notes": "fallback to mock",
            }
            # Ensure provider_compare is present in final for downstream report expectations.
            final = dict(mj)
            final["provider_compare"] = pc
            return final, pc

        def _summ(o: JSONDict) -> str:
            return o.get("summary", "") or ""

        diffs = []
        if (
            "openai" in results
            and "anthropic" in results
            and _summ(results["openai"]) != _summ(results["anthropic"])
        ):
            diffs.append("summary differs")

        oconf = (
            compare.get("openai", {}).get("confidence", 0.0)
            if isinstance(compare.get("openai"), dict)
            else 0.0
        )
        aconf = (
            compare.get("anthropic", {}).get("confidence", 0.0)
            if isinstance(compare.get("anthropic"), dict)
            else 0.0
        )
        choice = "openai" if oconf >= aconf else "anthropic"
        final = results.get(choice)

        # If confidences are similar, merge conservatively where it helps.
        if (
            abs(float(oconf) - float(aconf)) < 0.05
            and "openai" in results
            and "anthropic" in results
        ):
            try:
                # Order-preserving de-duplication (deterministic):
                merged = dict(results["openai"])
                imp_o = results.get("openai", {}).get("impacted_services") or []
                imp_a = results.get("anthropic", {}).get("impacted_services") or []
                merged["impacted_services"] = list(dict.fromkeys([*imp_o, *imp_a]))
                final = merged
                choice = "merged"
            except Exception:
                # If anything goes sideways, keep the chosen result.
                pass

        pc = {
            "openai": {"confidence": oconf},
            "anthropic": {"confidence": aconf},
            "final_choice": choice,
            "diffs": diffs,
        }
        final = dict(final) if isinstance(final, dict) else {}
        # Ensure provider_compare is present in the model output for downstream report generation/tests.
        final["provider_compare"] = pc
        return final, pc


# ---------------------------- Factory ----------------------------------------


def make_provider(pref: str) -> BaseProvider:
    """Return a provider based on preference and available credentials.

    pref:
      - "openai" | "anthropic" | "mock": force a specific provider
      - "both" | "auto": compare when at least one live key is present, else mock
    """
    have_o = bool(os.getenv("OPENAI_API_KEY"))
    have_a = bool(os.getenv("ANTHROPIC_API_KEY"))

    if pref in ("openai", "anthropic", "mock"):
        return {
            "openai": OpenAIProvider,
            "anthropic": AnthropicProvider,
            "mock": MockProvider,
        }[pref]()

    if pref in ("both", "auto"):
        return BothProvider(have_o, have_a) if (have_o or have_a) else MockProvider()

    # Default: safest deterministic mode
    return MockProvider()
