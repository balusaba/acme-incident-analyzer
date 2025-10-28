from __future__ import annotations

import json
import os
from typing import Any, Dict, Tuple, Optional

import requests


# Helpers

def _safe_json_loads(text: str) -> Dict[str, Any]:
    """parse JSON content, with a best-effort repair if providers add stray text.

    Strategy:
      1) Try json.loads directly.
      2) Fallback: trim to the outermost {...} block if present.

   Keep this conservative to avoid hiding real errors.
    """
    try:
        return json.loads(text)
    except Exception:
        pass

    # Best-effort: extract bracketed JSON
    try:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
    except Exception:
        pass

    # Give the caller an empty dict; the analyzer will harden the result.
    return {}


def _conf(text: str) -> float:
    """compute a tiny pseudo-confidence heuristic based on content length.

    This is demo-only and intentionally simple; real scoring would use
    calibration metrics or provider-native scores.
    """
    n = max(0, min(1, 0.6 + (len(text) % 17) / 100.0))
    return round(n, 2)


# Provider base

class BaseProvider:
    """am a minimal interface that concrete providers implement."""

    def name(self) -> str:
        return "base"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Return (structured_json, info_map)."""
        raise NotImplementedError


# OpenAI

class OpenAIProvider(BaseProvider):
    """call OpenAI (Chat Completions or Responses API) and request JSON output."""

    def __init__(self) -> None:
        self.key = os.getenv("OPENAI_API_KEY")
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.base = os.getenv("OPENAI_API_BASE", "https://api.openai.com")
        self.path = os.getenv("OPENAI_PATH", "/v1/chat/completions")  # or "/v1/responses"

    def name(self) -> str:
        return "openai"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        if not self.key:
            raise RuntimeError("OPENAI_API_KEY not set")
        headers = {"Authorization": f"Bearer {self.key}"}
        timeout = int(os.getenv("TIMEOUT_SECONDS", "20"))

        # Support both Chat Completions and Responses API; prefer JSON mode.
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

        if self.path.endswith("/responses"):
            content = j.get("output_text", "")
        else:
            content = j.get("choices", [{}])[0].get("message", {}).get("content", "")

        data = _safe_json_loads(content)
        return data, {"openai": {"confidence": _conf(content)}}


# Anthropic

class AnthropicProvider(BaseProvider):
    """call Anthropic (Messages API) and request JSON output."""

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
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        if not self.key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")

        headers = {
            "x-api-key": self.key,
            "anthropic-version": self.ver,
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
        r = requests.post(url, headers=headers, json=body, timeout=int(os.getenv("TIMEOUT_SECONDS", "20")))
        r.raise_for_status()
        jr = r.json()
        content = ""
        try:
            # Anthropic returns a list of content blocks; Pull the first text block.
            content = jr["content"][0]["text"]
        except Exception:
            content = ""

        data = _safe_json_loads(content)
        return data, {"anthropic": {"confidence": _conf(content)}}


# Mock

class MockProvider(BaseProvider):
    """return a deterministic, representative JSON payload for offline mode."""

    def name(self) -> str:
        return "mock"

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        data = {
            "summary": "Spike in error rate for payments-service after deploy v1.42; DB connection pool saturation suspected.",
            "incidents": [
                {
                    "id": "mock-1",
                    "service": "payments-service",
                    "severity": "SEV2",
                    "likely_cause": "Deploy v1.42 increased DB connections; exceeded pool.",
                    "evidence": ["[ERROR] timeout to db01", "deploy v1.42 at 2025-10-14T09:40Z"],
                    "confidence": 0.74,
                    "suggested_actions": ["Rollback to v1.41", "Increase pool temporarily", "Investigate slow queries"],
                }
            ],
            "impacted_services": ["payments-service"],
            "next_steps": ["Rollback and monitor error rate", "Add circuit breaker on DB calls"],
        }
        return data, {"mock": {"confidence": 0.7}}


# Both / Auto compare

class BothProvider(BaseProvider):
    """call multiple providers, compare results, and choose/merge conservatively."""

    def __init__(self, have_openai: bool, have_anthropic: bool) -> None:
        self.o = OpenAIProvider() if have_openai else None
        self.a = AnthropicProvider() if have_anthropic else None
        self.m = MockProvider()

    def name(self) -> str:
        return "both"

    def _call(
        self, p: BaseProvider, sp: str, up: str, t: float, mx: int
    ) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        try:
            return p.generate_json(sp, up, t, mx)
        except Exception as e:
            # Capture errors for comparison map; the analyzer will still harden output.
            return None, {"error": str(e)}

    def generate_json(
        self, system_prompt: str, user_prompt: str, temperature: float, max_tokens: int
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        results: Dict[str, Dict[str, Any]] = {}
        compare: Dict[str, Any] = {}

        if self.o:
            oj, oinfo = self._call(self.o, system_prompt, user_prompt, temperature, max_tokens)
            if oj:
                results["openai"] = oj
            if isinstance(oinfo, dict):
                compare["openai"] = oinfo.get("openai", oinfo)

        if self.a:
            aj, ainfo = self._call(self.a, system_prompt, user_prompt, temperature, max_tokens)
            if aj:
                results["anthropic"] = aj
            if isinstance(ainfo, dict):
                compare["anthropic"] = ainfo.get("anthropic", ainfo)

        if not results:
            # Fall back to deterministic mock if nothing succeeded.
            mj, minfo = self.m.generate_json(system_prompt, user_prompt, temperature, max_tokens)
            pc = {"mock": minfo.get("mock", {}), "final_choice": "mock", "notes": "fallback to mock"}
            return mj, pc

        def _summ(o: Dict[str, Any]) -> str:
            return o.get("summary", "")

        diffs = []
        if "openai" in results and "anthropic" in results and _summ(results["openai"]) != _summ(results["anthropic"]):
            diffs.append("summary differs")

        oconf = compare.get("openai", {}).get("confidence", 0.0)
        aconf = compare.get("anthropic", {}).get("confidence", 0.0)
        choice = "openai" if oconf >= aconf else "anthropic"
        final = results.get(choice)

        # If confidences are similar, merge conservatively where it helps.
        if abs(oconf - aconf) < 0.05 and "openai" in results and "anthropic" in results:
            merged = dict(final or {})
            try:
                inc_o = results["openai"].get("incidents", [])
                inc_a = results["anthropic"].get("incidents", [])
                merged["incidents"] = inc_o if len(inc_o) >= len(inc_a) else inc_a
                merged["impacted_services"] = list(
                    {
                        *results["openai"].get("impacted_services", []),
                        *results["anthropic"].get("impacted_services", []),
                    }
                )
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
        final["provider_compare"] = pc
        return final, pc


# Factory

def make_provider(pref: str) -> BaseProvider:
    """Return a provider based on preference and available credentials.

    pref:
      - "openai" | "anthropic" | "mock": force a specific provider
      - "both" | "auto": compare when at least one live key is present, else mock
    """
    have_o = bool(os.getenv("OPENAI_API_KEY"))
    have_a = bool(os.getenv("ANTHROPIC_API_KEY"))

    if pref in ("openai", "anthropic", "mock"):
        return {"openai": OpenAIProvider, "anthropic": AnthropicProvider, "mock": MockProvider}[pref]()

    if pref in ("both", "auto"):
        return BothProvider(have_o, have_a) if (have_o or have_a) else MockProvider()

    # Default: safest deterministic mode
    return MockProvider()
