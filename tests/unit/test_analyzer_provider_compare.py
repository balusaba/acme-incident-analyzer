from src.analysis.incident_analyzer import IncidentAnalyzer
from src.llm.providers import MockProvider


def test_provider_compare_always_present():
    """
    Minimal contract check:
    - provider_compare MUST be present in the model result
    - audit MUST record provider name (mock in this case)
    """
    ia = IncidentAnalyzer()

    result, audit = ia.run(
        incidents=[],
        deploys=[],
        metrics=[],
        provider=MockProvider(),
    )

    assert "provider_compare" in result, "result must include provider_compare map"
    assert isinstance(result["provider_compare"], dict), (
        "provider_compare must be an object/dict"
    )

    # Audit should at least carry the provider name.
    assert audit.get("provider") == "mock", "audit must record provider name 'mock'"
