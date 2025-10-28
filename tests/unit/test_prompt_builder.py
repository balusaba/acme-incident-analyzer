from src.analysis.incident_analyzer import IncidentAnalyzer, SYSTEM_PROMPT
from src.llm.providers import MockProvider


def test_prompt_contains_signals():
    """
    Verifies that:
      - SYSTEM_PROMPT explicitly demands STRICT JSON.
      - The analyzer's audit contains a hints preview with service + deploy proximity flags.
      - The run path produces a minimal, well-formed result with provider_compare.
    Notes:
      - Spike detection uses a mean+2σ heuristic; with a single sample it will NOT flag a spike.
        So we assert the presence of the 'metric_spike=' token rather than forcing 'yes'.
    """
    ia = IncidentAnalyzer(deploy_pad_min=30, metric_win_min=30)

    incidents = [
        {
            "id": "evt-1",
            "service": "svc-a",
            "severity": "SEV2",
            "timestamp": "2025-10-14T09:41:00Z",
            "message": "error db timeout",
        }
    ]
    deploys = [
        {
            "service": "svc-a",
            "version": "v1.42",
            "started_at": "2025-10-14T09:40:00Z",
            # ended_at optional; analyzer will treat as point-in-time windowed by deploy_pad_min
        }
    ]
    metrics = [
        {
            "service": "svc-a",
            "metric": "errors",
            "value": 200.0,
            "timestamp": "2025-10-14T09:42:00Z",
        }
    ]

    # Execute full run with the MockProvider (deterministic, offline).
    result, audit = ia.run(
        incidents=incidents,
        deploys=deploys,
        metrics=metrics,
        provider=MockProvider(),
    )

    # Sanity: system prompt must instruct strict JSON output.
    assert "STRICT JSON" in SYSTEM_PROMPT

    # Hints preview should reflect service, deploy proximity, and include a metric_spike token.
    hints_text = "\n".join(audit.get("hints_preview", []))
    assert "svc-a" in hints_text
    assert (
        "near_deploy=yes" in hints_text
    )  # incident is within pad window of the deploy
    assert (
        "metric_spike=" in hints_text
    )  # presence is enough; may be 'no' with single sample

    # Minimal schema keys should be present in the result.
    assert "summary" in result
    assert "impacted_services" in result
    assert "next_steps" in result
    assert "provider_compare" in result
