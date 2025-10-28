# Kubiya Incident Analyzer (CLI)

An auditable, cost-aware, **hybrid** incident analyzer for EKS-style FinServ stacks.

-   **Ingestion:** file-based by default (`JSON/NDJSON`), optional **Splunk** and **K8s** adapters.
-   **Analysis:** deterministic correlation (deploy proximity + metric spikes) + compact **LLM synthesis** (OpenAI / Anthropic) with **Mock** fallback for full offline determinism.
-   **Outputs:** `out/report.json`, `out/report.md`, `out/audit.json` (with secret redaction).
-   **Hardened I/O:** strict TLS by default, timeouts, retry/backoff, explicit User-Agent.
-   **Minimal deps:** `requests`, `pytest` (dev: `ruff`, `mypy`).

---

## 1) Quickstart (Offline & Deterministic)

> Requires Python **3.11+** (macOS/Linux/WSL).  
> Offline mode uses the **Mock** provider—no API keys needed.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Run analysis with the bundled sample data
python -m src.main analyze --inputs data --outdir out
# or via helper
./ops/tasks.sh analyze
```

**Expected outputs** in `out/`:

-   `report.json` — strict JSON result (actions already **prioritized**)
-   `report.md` — human-friendly summary
-   `audit.json` — metadata (provider, timings, counts, optional env snapshot **redacted**)

---

## 2) Live LLMs (Optional)

If you want OpenAI and/or Anthropic:

```bash
export OPENAI_API_KEY=<redacted>        # optional
export ANTHROPIC_API_KEY=<redacted>     # optional

# Knobs (optional)
export PROVIDER="auto"   # mock|openai|anthropic|both|auto (default: auto)
export TIMEOUT_SECONDS=20
export TEMPERATURE=0.2
export MAX_TOKENS=800

python -m src.main analyze --inputs data --outdir out
```

**Provider routing:**

-   `auto`: choose live providers when keys exist; else **mock**.
-   `both`: compare providers when available; include a `provider_compare` section in outputs.
-   `openai` / `anthropic` / `mock`: force a specific provider.

---

## 3) Optional External Signals (Demo-Level)

### Splunk (strict TLS, timeouts, retry/backoff)

```bash
python -m src.main analyze \
  --inputs data \
  --outdir out \
  --splunk-url https://splunk.company \
  --splunk-token "$SPLUNK_TOKEN" \
  --splunk-query 'search index=prod error ...'
```

-   Uses `search_events(query, earliest, latest, limit=200)` internally.
-   Merges events into the **incidents** collection.
-   Time window is derived from local data (`--window-minutes`).

### Kubernetes Metrics (strict TLS)

```bash
python -m src.main analyze \
  --inputs data \
  --outdir out \
  --k8s-metrics-url https://metrics-gateway.company \
  --k8s-bearer "$K8S_TOKEN"
```

-   Attempts `fetch()` (canonical dict) or falls back to `node_metrics()`; merges into **metrics**.

---

## 4) CLI Usage & Flags

```bash
python -m src.main analyze \
  --inputs data/ \
  --outdir out/ \
  --provider auto \
  --window-minutes 30 \
  [--splunk-url URL --splunk-token TOKEN --splunk-query '...'] \
  [--k8s-metrics-url URL --k8s-bearer TOKEN]
```

-   `--window-minutes` sets both **deploy proximity padding** (±) and the **metric spike** window.
-   External adapters default to **TLS verify: True**, bounded timeouts, and retries.

---

## 5) Data Contracts & Compatibility

**Canonical shapes produced/consumed internally:**

```text
incidents: [{ timestamp: ISO8601, id|incident_id|name: str, service|component: str, ... }]
deploys:   [{ service|app: str, started_at: ISO8601, ended_at?: ISO8601, ... }]
metrics:   [{ service|name: str, timestamp: ISO8601, value: float, ... }]
```

### Using your data

-   File names guide categorization: names containing **incident**, **deploy**, **metric** are loaded into the respective collections.
-   JSON files that **already** contain `{incidents, deploys, metrics}` merge in as-is.

### Compatibility tips

If your files use alternate time keys (e.g., `ts`), prefer converting to canonical keys:

```bash
# Convert deploys.json with "ts" to started_at (no ended_at):
jq '[.[] | .started_at = .ts | del(.ts)]' data/deploys.json > /tmp/deploys.json && mv /tmp/deploys.json data/deploys.json

# Convert incidents.ndjson lines "ts" -> "timestamp"
jq -c '. | .timestamp = .ts | del(.ts)' data/incidents.ndjson > /tmp/incidents.ndjson && mv /tmp/incidents.ndjson data/incidents.ndjson

# Convert metrics.json entries "ts" -> "timestamp"
jq '[.[] | .timestamp = .ts | del(.ts)]' data/metrics.json > /tmp/metrics.json && mv /tmp/metrics.json data/metrics.json
```

> The analyzer prefers the **canonical keys**. Normalizing data upfront keeps prompts and results deterministic.

---

## 6) Outputs & Schema

-   `out/report.json` — strict JSON with **sorted** `next_steps` (impact desc, then confidence desc)
-   `out/report.md` — executive-friendly summary with prioritized actions
-   `out/audit.json` — provider/timing/(optional) token info; any included `env` map is **redacted**

**Effective result schema:**

```json
{
    "summary": "string",
    "incidents": ["string or object"],
    "impacted_services": ["string"],
    "next_steps": [{ "action": "string", "impact": 0.0, "confidence": 0.0 }],
    "provider_compare": { "provider": "string", "notes": "string" }
}
```

---

## 7) Architecture (at a glance)

```
        +------------------+       +-------------------------+
        |   FileAdapter    |       |  Splunk / K8s Adapters  |
        |  (JSON/NDJSON)   |       |  (TLS, retry/backoff)   |
        +---------+--------+       +------------+------------+
                  |                             |
                  v                             v
            [ Canonical Signals: incidents | deploys | metrics ]
                              |
                              v
                +------------------------------+
                |     IncidentAnalyzer         |
                |  - deploy proximity (±W)     |
                |  - spike: mean + 2σ (±W)     |
                |  - compact LLM prompt        |
                +---------------+--------------+
                                |
                                v
                 +-------------------------------+
                 |   Provider Router (auto/both) |
                 | OpenAI | Anthropic | Mock     |
                 +-------------------------------+
                                |
                                v
                 +-------------------------------+
                 |  Reports: JSON | Markdown     |
                 |  Audit (redacted env)         |
                 +-------------------------------+
```

---

## 8) Security & Compliance Posture

-   **Secrets** via environment only; never printed.
-   **Network** hardened: TLS verification **on** by default; timeouts + retries (jittered backoff); custom User-Agent.
-   **Auditability:** provider name, timings, optional tokens; env snapshot (if present) is **redacted** (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `SPLUNK_TOKEN`, `K8S_BEARER`, `K8S_TOKEN`).
-   **Least privilege:** use scoped read-only tokens; prefer short TTLs and OIDC where possible.

---

## 9) Testing

```bash
# Unit tests
pytest -q tests/unit

# Integration (offline E2E with Mock)
pytest -q tests/integration -k end_to_end

# Helpers:
./scripts/test.sh        # runs pytest (quiet by default)
./scripts/lint.sh        # byte-compile check (and ruff if configured in CI)
./tests/integration/run_integration.sh  # CLI smoke test with mock
```

**Targets:**

-   Python 3.11 (local + CI)
-   Deterministic integration test (`mock` provider) validates schema and artifacts

---

## 10) CI (GitHub Actions)

Workflow (`.github/workflows/ci.yml`) runs on push/PR:

-   Setup Python 3.11
-   Install deps (`requirements.txt`, optionally `requirements-dev.txt`)
-   Lint: byte-compile + `ruff` (if available)
-   Unit tests (required)
-   Integration test (offline E2E)
-   Generate and upload sample `out/` artifact

**Optional** (guarded by `AWS_ROLE_TO_ASSUME`): OIDC-based Terraform plan under `infra/terraform`.

---

## 11) Configuration (.env)

Use `.env` for convenience:

```bash
cp .env.example .env
set -a; source .env; set +a
```

Key variables:

-   `PROVIDER`, `OPENAI_API_KEY`, `OPENAI_MODEL`
-   `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`
-   `TIMEOUT_SECONDS`, `TEMPERATURE`, `MAX_TOKENS`
-   `SPLUNK_URL`, `SPLUNK_TOKEN`, `K8S_METRICS_URL`, `K8S_BEARER`

---

## 12) Project Structure (excerpt)

```
.
├─ data/                     # sample incidents/deploys/metrics
├─ src/
│  ├─ ingestion/             # file, splunk, k8s adapters (hardened HTTP)
│  ├─ analysis/              # IncidentAnalyzer (correlate + prioritize)
│  ├─ llm/                   # providers + router (OpenAI/Anthropic/Mock/Both)
│  └─ report/                # write_reports (JSON/MD + redaction)
├─ tests/                    # unit + offline E2E
├─ scripts/                  # test/lint/run helpers
├─ ops/tasks.sh              # convenience task runner
└─ .github/workflows/ci.yml
```

---

## 13) Troubleshooting

-   **Provider switched to mock:** no keys detected or API unreachable; see `audit.json`.
-   **Model returned non-JSON:** analyzer repairs common cases (code fences, extra text); check `report.json` and `audit.json`.
-   **TLS errors (internal CA):** install enterprise CA at OS level or use a corporate trust store; adapters do not disable TLS verification.
-   **Data not appearing:** confirm filenames include `incident` / `deploy` / `metric` or supply a single JSON containing all three keys.

---

## 14) One-Liners (Cheat Sheet)

```bash
# Clean outputs & caches
./scripts/clean.sh

# Full local cycle (unit + integ + sample analyze)
./ops/tasks.sh all

# Deterministic integration smoke test
./tests/integration/run_integration.sh --window-minutes 30

# Generate offline sample artifact (Mock)
python -m src.main analyze --inputs data --outdir out --provider mock
```