from pathlib import Path
from src.ingestion.file_adapter import FileAdapter


def test_file_adapter_loads_sample():
    """
    Contract-level checks for FileAdapter:
    - returns canonical keys: incidents, deploys, metrics
    - each is a list (possibly empty)
    - with the provided repo samples, each collection is non-empty and dict-shaped
    - normalized field presence is validated:
        incidents: timestamp, service
        deploys:   service, started_at (ended_at optional)
        metrics:   timestamp, value
    """
    # Resolve repo-root /data to avoid CWD pitfalls in various runners
    data_dir = Path(__file__).resolve().parents[2] / "data"
    f = FileAdapter(str(data_dir))
    data = f.load_all()

    # Canonical keys must exist.
    assert {"incidents", "deploys", "metrics"} <= set(data.keys())

    # Each collection should be a list (even if empty).
    assert isinstance(data["incidents"], list)
    assert isinstance(data["deploys"], list)
    assert isinstance(data["metrics"], list)

    # Incidents: non-empty, dict-shaped, normalized keys present
    assert len(data["incidents"]) > 0
    assert isinstance(data["incidents"][0], dict)
    assert "service" in data["incidents"][0]
    assert "timestamp" in data["incidents"][0]

    # Deploys: non-empty, dict-shaped, normalized keys present
    assert len(data["deploys"]) > 0
    assert isinstance(data["deploys"][0], dict)
    assert "service" in data["deploys"][0]
    assert "started_at" in data["deploys"][0]
    # ended_at may be present or synthesized upstream; don't hard-fail here.

    # Metrics: non-empty, dict-shaped, normalized keys present
    assert len(data["metrics"]) > 0
    assert isinstance(data["metrics"][0], dict)
    assert "timestamp" in data["metrics"][0]
    assert "value" in data["metrics"][0]
