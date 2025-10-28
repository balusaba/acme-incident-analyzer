```mermaid
%% diagram.mmd — end-to-end view (Sources → Ingestion → Correlate/Analyze → LLM → Reporting → (optional) S3 + CI)
%% Solid arrows = data flow; Dashed arrows = behavior (timeouts/retries/TLS/fallback/redaction)

flowchart TB

  %% ======================
  %% Sources
  %% ======================
  subgraph Sources
    direction TB
    F[Files: NDJSON, JSON, CSV]
    S[Splunk API optional]
    K[K8s Metrics API optional]
  end

  %% ======================
  %% Ingestion
  %% ======================
  subgraph Ingestion
    direction TB
    IA[FileAdapter<br/>src/ingestion/file_adapter.py]
    SA[SplunkAdapter<br/>src/ingestion/splunk_adapter.py]
    KA[K8sAdapter<br/>src/ingestion/k8s_adapter.py]
  end

  %% ======================
  %% Correlate & Prompt
  %% ======================
  subgraph Analyze
    direction TB
    G[Group by service and time window]
    D[Deploy proximity ± window-minutes]
    SP[Metric spike mean + 2σ]
    PB[Prompt builder with strict JSON hints]
  end

  %% ======================
  %% LLM Layer
  %% ======================
  subgraph LLM
    direction TB
    RTR[Router: make_provider<br/>src/llm/providers.py]
    B[BothProvider compare or merge]
    O[OpenAIProvider]
    A[AnthropicProvider]
    M[MockProvider deterministic]
  end

  %% ======================
  %% Reporting / Outputs
  %% ======================
  subgraph Reporting
    direction TB
    WR[write_reports<br/>src/report/report.py]
    J[report.json]
    MD[report.md]
    AU[audit.json]
    RDX[Redaction of env keys]
  end

  %% ======================
  %% Optional Artifact Store
  %% ======================
  subgraph ArtifactStore
    direction TB
    BKT[S3 bucket optional<br/>infra/terraform]
  end

  %% ======================
  %% CI
  %% ======================
  subgraph CI
    direction LR
    L[compileall + ruff]
    U[Unit tests]
    I[Integration offline E2E]
    GEN[Generate sample out/]
    TF[Terraform plan OIDC, optional]
    UP[Upload out/ artifact]
  end

  %% ======================
  %% Data Flow
  %% ======================
  F --> IA --> G
  S --> SA --> G
  K --> KA --> G
  G --> D --> SP --> PB

  PB --> RTR
  RTR -->|choose| B
  RTR -->|choose| O
  RTR -->|choose| A
  RTR -->|fallback| M

  B --> WR
  O --> WR
  A --> WR
  M --> WR

  WR --> J
  WR --> MD
  WR --> AU
  WR -. redacts env .-> RDX

  J --> BKT
  MD --> BKT
  AU --> BKT

  %% CI pipeline
  L --> U --> I --> GEN --> UP
  I --> TF

  %% ======================
  %% Behavior (dashed)
  %% ======================
  SA -. timeouts/retries/TLS verify .-> S
  KA -. timeouts/retries/TLS verify .-> K
  B  -. compare/merge & fallback .-> O
  B  -. compare/merge & fallback .-> A
  B  -. fallback .-> M

```

---

### What this file is + relations to other files

-   **What:** A Mermaid diagram showing the complete architecture and execution path of the Kubiya Incident Analyzer.
-   **How it relates:**

    -   **Ingestion:** `file_adapter.py`, `splunk_adapter.py`, `k8s_adapter.py`
    -   **Analyzer:** `src/analysis/incident_analyzer.py` (groups incidents, checks deploy proximity & spikes, builds strict-JSON prompt)
    -   **LLM:** `src/llm/providers.py` (router `make_provider`, `BothProvider`, `OpenAIProvider`, `AnthropicProvider`, `MockProvider`)
    -   **Reporting:** `src/report/report.py` (`write_reports` produces `report.json`, `report.md`, `audit.json` and redacts env keys)
    -   **Optional S3:** `infra/terraform` demo bucket for artifacts
    -   **CI:** `.github/workflows/ci.yml` with compile/ruff, unit, integration (Mock), sample artifact, optional OIDC Terraform plan
