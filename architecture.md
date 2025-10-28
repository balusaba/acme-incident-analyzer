# Architecture & Design

> A small, auditable incident analyzer with **secure defaults**, **deterministic correlation**, and **optional LLM synthesis**. It runs fully offline by default and can be extended without changing core logic.

---

## 1) What This System Does (Executive Overview)

-   **Loads signals** (incidents, deploys, metrics) from files by default; optionally from **Splunk** and **Kubernetes**.
-   **Correlates** incidents with nearby deploys and local **metric spikes** to build compact, grounded _hints_.
-   **Synthesizes** an incident narrative and **prioritized next steps** via a provider-agnostic LLM layer (OpenAI, Anthropic, or Mock).
-   **Emits reports** as strict JSON + Markdown, and an **audit** map with timing and provider details (secrets redacted).

**Primary value:** cut time-to-first-explanation (MTR) by front-loading deterministic context so the LLM does _less guesswork_ and costs less.

---

## 2) Design Principles (Why It’s Built This Way)

-   **Hybrid (rules + LLM)**: do the cheap, reliable correlation first; let the LLM write the summary and action plan.
-   **Determinism first**: runs offline with a **Mock** provider to keep CI, demos, and reviews reproducible.
-   **Provider-agnostic**: swap/compare OpenAI and Anthropic via a thin router; **fallback** to Mock on failures.
-   **Secure defaults**: TLS verify **on** by default, timeouts, retry + jittered backoff, env-only secrets, redacted audit.
-   **Minimal dependencies**: `requests`, `pytest` (+ optional `ruff`, `mypy` in dev).

---

## 3) High-Level Flow (How It’s Wired)

```
    +---------------------------+
    |       Ingestion           |
    |  File / Splunk / K8s      |
    +--------------+------------+
                   |
                   v
        [ Canonical signals in memory ]
        incidents | deploys | metrics
                   |
                   v
    +--------------+--------------+
    |     IncidentAnalyzer         |
    |  - Deploy proximity (±W)     |
    |  - Spike: mean + 2σ (±W)     |
    |  - Compact LLM hints         |
    +--------------+--------------+
                   |
                   v
    +--------------+--------------+
    |    Provider Router (LLM)    |
    |  OpenAI | Anthropic | Mock  |
    |  'both' compare + merge     |
    +--------------+--------------+
                   |
                   v
    +--------------+--------------+
    |     Reporting (out/)        |
    |  report.json | report.md    |
    |  audit.json (redacted)      |
    +-----------------------------+
```

---

## 4) Component Reference (Files → Responsibilities)

-   **CLI & Orchestration**

    -   `src/main.py` — parses flags, loads data, optionally pulls Splunk/K8s, selects provider, runs analyzer, writes reports.

-   **Ingestion**

    -   `src/ingestion/file_adapter.py` — reads `.ndjson/.json/.json.gz/.csv`, infers category by filename (`incident|deploy|metric`), or merges a full `{incidents, deploys, metrics}` JSON.
    -   `src/ingestion/splunk_adapter.py` — minimal REST wrapper (`search_events(query, earliest, latest, limit)`), strict TLS, retries, returns list of events (mapped to **incidents**).
    -   `src/ingestion/k8s_adapter.py` — GETs metrics JSON from a gateway (`node_metrics()`), strict TLS, retries, merged into **metrics**.

-   **Correlation & Prompting**

    -   `src/analysis/incident_analyzer.py`
        -   Normalizes deploy windows and metric series (by service).
        -   **Deploy proximity**: incident time within ±`window-minutes` of a deploy interval.
        -   **Spike**: value at/near incident > `mean + 2σ` inside ±`window-minutes`.
        -   Builds **compact hints**: `[timestamp] svc=X id=Y near_deploy=yes/no metric_spike=yes/no`.
        -   Calls provider with a strict JSON **system prompt** and repairs outputs if needed.
        -   **Deterministically sorts** `next_steps` (impact desc, confidence desc).

-   **LLM Providers & Routing**

    -   `src/llm/providers.py`
        -   `OpenAIProvider`, `AnthropicProvider` in JSON mode, bounded by `TIMEOUT_SECONDS`.
        -   `MockProvider` returns a representative, deterministic JSON payload.
        -   `BothProvider` optionally compares/merges and emits a `provider_compare` map.
        -   `make_provider(pref)` selects based on `PROVIDER` and presence of keys.

-   **Reporting**

    -   `src/report/report.py` — writes:
        -   `out/report.json` — strict JSON result (with `provider_compare` and sorted `next_steps`).
        -   `out/report.md` — human summary (renders steps as `**action** (impact, confidence)`).
        -   `out/audit.json` — provider name, timestamps, counts, optional tokens; **env snapshot redacted**.

-   **Ops & CI**
    -   `.github/workflows/ci.yml` — Python 3.11, install, lint (byte-compile + optional `ruff`), unit + offline integration, upload `out/`.
    -   `ops/tasks.sh` — `unit` / `integ` / `analyze` / `all` helpers.
    -   `scripts/*` — `test`, `lint`, `run_cli`, `clean`.

---

## 5) Data Contracts (Canonical Shapes)

Inputs are coerced to these **in-memory** shapes:

```text
incidents: [{ timestamp: ISO8601, id|incident_id|name: str, service|component: str, ... }]
deploys:   [{ service|app: str, started_at: ISO8601, ended_at?: ISO8601, ... }]
metrics:   [{ service|name: str, timestamp: ISO8601, value: float, ... }]
```

> File adapters accept alternate keys in the raw files but the analyzer expects **canonical** keys internally. Normalize as needed (see README for `jq` one-liners).

**Output schema (effective):**

```json
{
    "summary": "string",
    "incidents": ["string or object"],
    "impacted_services": ["string"],
    "next_steps": [{ "action": "string", "impact": 0.0, "confidence": 0.0 }],
    "provider_compare": { "provider": "string", "notes": "string" }
}
```

-   `next_steps` are **pre-sorted**.
-   `provider_compare` content varies by provider (Mock/OpenAI/Anthropic/Both); the analyzer guarantees the key exists (fills minimal defaults if needed).

---

## 6) Provider Selection & Behavior

-   `PROVIDER=mock|openai|anthropic|both|auto`

    -   `mock` — deterministic offline.
    -   `openai` / `anthropic` — force a specific live provider.
    -   `both` — call both (if keys present), **compare/merge conservatively**, attach `provider_compare`.
    -   `auto` — like `both` if any live key is present; otherwise **mock**.

-   **Error handling**: provider errors get captured in comparison metadata; analyzer still returns a hardened result.

---

## 7) Security & Compliance (Controls)

-   **Secrets via env only**; never printed; **redacted** in `audit.json`:

    -   `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `SPLUNK_TOKEN`, `K8S_BEARER`, `K8S_TOKEN`.

-   **Network hardening** (in adapters):

    -   TLS verify **on** by default, configurable.
    -   Timeouts, retries with **jittered exponential backoff**.
    -   Explicit `User-Agent` (`kubiya-incident-analyzer/1.0`).

-   **Least privilege**:

    -   Scope Splunk/K8s tokens read-only; prefer short TTLs or OIDC.

-   **Data handling**:

    -   Local outputs by default; optional demo Terraform creates a **private S3 bucket** (SSE-S3, versioning, public-access block) for artifacts.

---

## 8) Observability (What You Can See)

-   Structured console lines with prefixes: `[info]`, `[warn]`, `[ok]`.
-   `audit.json` includes:

    -   `provider`, `at` (UTC), `counts` (incidents), optional `tokens`, `latency_ms` (if exposed), and an **env snapshot (redacted)**.

-   Deterministic **hints preview** included for debugging prompt grounding.

---

## 9) Failure Modes & Mitigations

| Failure                     | Early Signal                                      | Mitigation                                                          | Result                                      |
| --------------------------- | ------------------------------------------------- | ------------------------------------------------------------------- | ------------------------------------------- |
| Provider timeout / non-JSON | `audit.json` provider info, empty/partial content | JSON-mode requests, output repair, **Mock fallback**                | Report still produced                       |
| Data schema mismatch        | Missing keys in logs, empty merges                | Normalize to canonical keys; adapter skips unknowns with warnings   | Partial but valid analysis                  |
| TLS / network errors        | Exceptions from adapters                          | Strict TLS + retries; configurable timeouts                         | Optional sources skipped, offline continues |
| Spike false positives       | Unstable metrics                                  | Simple heuristic (mean+2σ); window size tuned by `--window-minutes` | Conservative hints                          |

---

## 10) Cost & Performance

-   **Cost control**: Small prompts, **temperature=0.2**, moderate `MAX_TOKENS`, hybrid approach (less LLM work).
-   **Performance**:

    -   O(N log N) sorting of metric series per service.
    -   Fixed-window spike calculation over a filtered subset.
    -   Short HTTP timeouts with bounded retries.

---

## 11) Extensibility (How to Add Without Breaking)

-   **New source** → add an adapter under `src/ingestion/` that returns the canonical dict and call it from `src/main.py`.
-   **New provider** → implement `BaseProvider.generate_json(...)`, wire into `make_provider`.
-   **Richer reports** → extend `src/report/report.py`; JSON is the source of truth.

---

## 12) CI/CD (What Runs Automatically)

-   GitHub Actions (`.github/workflows/ci.yml`):

    -   Python setup, install deps.
    -   Lint (byte-compile; `ruff` if present).
    -   **Unit tests** and **offline integration** (Mock).
    -   Upload `out/` sample artifact.
    -   Optional OIDC + Terraform **plan** (guarded by `AWS_ROLE_TO_ASSUME`).

---

## 13) Known Limitations (Deliberate Simplifications)

-   No heavyweight JSON-schema validator (keeps deps tiny).
-   Spike detection is intentionally light; not a generalized anomaly engine.
-   Adapters are demo-thin (pagination/backpressure/custom CA bundles can be added in production).
-   Confidence values in `BothProvider` use a simple heuristic when provider signals are absent.

---

## 14) Example End-to-End (Narrated)

1. `src/main.py` loads `data/` via `FileAdapter`, prints counts.
2. If configured, pulls **Splunk** (`search_events`) and **K8s** (`node_metrics`), merges into canonical dict.
3. `IncidentAnalyzer.run(...)`:

    - Normalizes times, indexes metrics by service, evaluates **deploy proximity** and **spikes**.
    - Builds compact **hints** and calls the **provider router**.
    - Repairs output to strict JSON; sorts **next_steps**.

4. `report/report.py` writes:

    - `report.json` (strict), `report.md` (exec-friendly), `audit.json` (with **redacted** env).

You now have artifacts for handover, tickets, or CTR (Change/Task/Runbook) follow-ups.

---
