from src.ingestion.file_adapter import FileAdapter


def test_file_adapter_loads_sample():
    f = FileAdapter("data")
    data = f.load_all()

    # Canonical keys must exist.
    assert {"incidents", "deploys", "metrics"} <= set(data.keys())

    # Each collection should be a list (even if empty).
    assert isinstance(data["incidents"], list)
    assert isinstance(data["deploys"], list)
    assert isinstance(data["metrics"], list)

    # With the provided repo samples, incidents should be non-empty and dict-shaped.
    assert len(data["incidents"]) > 0
    assert isinstance(data["incidents"][0], dict)
    assert "service" in data["incidents"][0]
