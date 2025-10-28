from src.analysis.incident_analyzer import IncidentAnalyzer
from src.llm.providers import MockProvider


def test_provider_compare_always_present():
    data = {"incidents": [], "deploys": [], "metrics": []}
    ia = IncidentAnalyzer()
    result, audit = ia.run(data, MockProvider())

    assert "provider_compare" in result
    assert "provider_compare" in audit
