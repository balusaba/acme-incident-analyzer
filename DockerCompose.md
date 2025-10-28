# Dockerized Demo — Quick Guide

## Docker Compose Demo

Run a **self-contained** demo with:

-   `mocks` service that **streams varied incidents/metrics** over HTTP (Splunk-ish & K8s-ish endpoints)
-   `analyzer` service that **re-analyzes every 20s**, storing **historical runs** and a `latest` symlink

### 1) Prerequisites

-   Docker Desktop (or Docker Engine) 20.10+
-   (Optional) API keys if you want live LLMs (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`)
    _Offline mock mode works without keys._

### 2) One-liner (recommended)

```bash
# From repo root
OUTDIR=./runs HIST_KEEP=20 docker compose up --build
```

-   `OUTDIR` — **must be set**; where analyzer writes outputs (host-mounted path recommended)
-   `HIST_KEEP` — how many historical runs to keep (default often 20); older runs pruned

Now watch:

-   **mocks** startup on `http://localhost:8000`
-   **analyzer** loop: every ~20s → writes to `./runs/run-YYYYMMDDTHHMMSSZ/` and updates `./runs/latest/`

### 3) Files you’ll see

```
runs/
  run-2025...Z/
    report.json      # strict JSON result
    report.md        # human summary
    audit.json       # timings, provider, redacted env
  run-...Z/
  latest -> run-2025...Z (symlink)
```

Open `runs/latest/report.md` in editor to follow the evolving story.

### 4) Common knobs (env)

Pass via `docker compose` or a `.env` file:

-   **Analyzer**

    -   `OUTDIR` — required output dir (e.g., `./runs`)
    -   `HIST_KEEP` — keep last N runs (e.g., `20`)
    -   `PROVIDER` — `auto|mock|openai|anthropic|both` (default: `auto`)
    -   `TIMEOUT_SECONDS` — HTTP timeouts to providers/adapters (default: `20`)
    -   `TEMPERATURE`, `MAX_TOKENS` — LLM tuning (defaults: `0.2`, `800`)
    -   `RUN_ID` — optional label appended to run folders (e.g., a ticket or branch)

-   **Mocks**

    -   `MOCK_MIN_EVENTS` — readiness threshold for the analyzer (e.g., `200`)
    -   `MOCK_VARIETY` — enable multiple, **distinct** log templates (on by default)
    -   Exposed at `http://mocks:8000` inside the Compose network

-   **Adapters (optional)**

    -   `SPLUNK_URL`, `SPLUNK_TOKEN`
    -   `K8S_METRICS_URL`, `K8S_BEARER`

### 5) Useful commands

```bash
# Tail logs
docker compose logs -f mocks analyzer

# Run analyzer once (one-shot) instead of the 20s loop
docker compose run --rm analyzer \
  python -m src.main analyze --inputs data --outdir /app/out --provider mock

# Stop + remove containers
docker compose down

# Full clean (containers, network, volumes)
docker compose down -v

# Remove run artifacts on host (history)
rm -rf runs/
```

> Tip: If compose mounts `./runs:/app/out`, set `OUTDIR=/app/out` inside the container, or just set `OUTDIR=./runs` at the host and let the compose file map it through.

### 6) Health & readiness

-   `mocks` exposes `/ready?min_events=<N>`; analyzer waits until mocks report enough events.
-   If analyzer starts **before** mocks are ready, it will retry on the next 20s cycle.

### 7) Troubleshooting

-   **`mkdir: cannot create directory ''`**
    `OUTDIR` is **empty**. Set it explicitly:

    ```bash
    OUTDIR=./runs docker compose up --build
    ```

-   **`dependency failed to start: container kubiya-mocks is unhealthy`**
    Ensure mocks healthcheck passes. Wait a few seconds; check logs:

    ```bash
    docker compose logs -f mocks
    ```

-   **Analyzer exits immediately**
    Confirm the analyzer command/entrypoint runs the 20s loop (or use the one-shot command above to verify).

-   **No live LLM output**
    You’re in mock/offline mode. Set keys and `PROVIDER=auto|both`:

    ```bash
    OPENAI_API_KEY=sk-... PROVIDER=auto OUTDIR=./runs docker compose up --build
    ```

### 8) What to demo

1. Watch `runs/latest/report.md` refresh every ~20s as mocks generate **varied** incidents/metrics.
2. Show **historical runs**:

    ```bash
    ls -1dt runs/run-* | head -3
    diff -u runs/run-<t1>/report.json runs/run-<t2>/report.json
    ```

3. Kill `mocks` briefly; analyzer still produces outputs (with whatever data it has), then recovers when mocks return.
