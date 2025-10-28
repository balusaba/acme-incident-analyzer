import json
import subprocess
import sys
from pathlib import Path


def test_end_to_end_offline(tmp_path):
    """
    Run the analyzer with the mock provider and validate the artifact set + minimal schema.
    This test is intentionally offline/deterministic and does not require API keys.
    """
    # Compute repo root (tests/integration/ -> tests/ -> repo root)
    repo_root = Path(__file__).resolve().parents[2]
    data_dir = repo_root / "data"
    assert data_dir.exists(), "expected ./data directory to exist alongside repo"

    outdir = tmp_path / "out"

    cmd = [
        sys.executable,
        "-m",
        "src.main",
        "analyze",
        "--inputs",
        str(data_dir),
        "--outdir",
        str(outdir),
        "--provider",
        "mock",
    ]

    # Run the CLI from repo root so relative imports/paths are stable.
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=repo_root)
    if proc.returncode != 0:
        # Helpful context for debugging CI failures.
        print("===== STDOUT =====")
        print(proc.stdout)
        print("===== STDERR =====")
        print(proc.stderr)
    assert proc.returncode == 0, "CLI exited non-zero"

    # Ensure the artifacts exist before loading.
    jpath = outdir / "report.json"
    apath = outdir / "audit.json"
    mpath = outdir / "report.md"

    assert jpath.exists() and jpath.stat().st_size > 0, (
        "expected out/report.json to exist and be non-empty"
    )
    assert apath.exists() and apath.stat().st_size > 0, (
        "expected out/audit.json to exist and be non-empty"
    )
    assert mpath.exists() and mpath.stat().st_size > 0, (
        "expected out/report.md to exist and be non-empty"
    )

    # Load and validate minimal schema.
    with jpath.open(encoding="utf-8") as f:
        report = json.load(f)

    # Minimal schema assertions: keys are always present (either produced or defaulted).
    for key in (
        "summary",
        "incidents",
        "impacted_services",
        "next_steps",
        "provider_compare",
    ):
        assert key in report, f"report.json missing '{key}'"

    assert isinstance(report["incidents"], list), "'incidents' must be a list"
    assert isinstance(report["impacted_services"], list), (
        "'impacted_services' must be a list"
    )
    assert isinstance(report["next_steps"], list), "'next_steps' must be a list"
    assert isinstance(report["provider_compare"], dict), (
        "'provider_compare' must be an object"
    )

    # Lightweight audit checks.
    with apath.open(encoding="utf-8") as f:
        audit = json.load(f)
    assert "provider" in audit, "audit.json should include provider name"
    assert "at" in audit, "audit.json should include an ISO timestamp"
