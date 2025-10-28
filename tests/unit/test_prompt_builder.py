from src.analysis.incident_analyzer import IncidentAnalyzer


def test_prompt_contains_signals():
    ia = IncidentAnalyzer(window_minutes=30)
    data = {
        "incidents": [
            {
                "service": "svc-a",
                "severity": "SEV2",
                "ts": "2025-10-14T09:41:00Z",
                "message": "error db timeout",
            }
        ],
        "deploys": [
            {
                "service": "svc-a",
                "ts": "2025-10-14T09:40:00Z",
                "version": "v1.42",
            }
        ],
        "metrics": [
            {
                "service": "svc-a",
                "metric": "errors",
                "value": 200,
                "spike": True,
                "ts": "2025-10-14T09:42:00Z",
            }
        ],
    }

    # Correlate inputs into compact evidence per service.
    sig = ia.correlate(data)

    # Build system + user prompts.
    sys_p, user_p = ia.build_prompt(sig)

    # Sanity: system prompt must instruct strict JSON output.
    assert "STRICT JSON" in sys_p

    # The user prompt should contain service grouping, deploy proximity, and metric spike.
    assert "svc-a" in user_p
    assert "deploy v1.42" in user_p
    assert "metric spike" in user_p

    # The service block format should be present.
    assert "Service: svc-a" in user_p
