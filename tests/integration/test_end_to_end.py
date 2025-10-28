import json
import subprocess
import sys


def test_end_to_end_offline(tmp_path):
    """I run the analyzer with mock provider and validate the report structure."""
    outdir = tmp_path / "out"
    cmd = [
        sys.executable,
        "-m",
        "src.main",
        "analyze",
        "--inputs",
        "data",
        "--outdir",
        str(outdir),
        "--provider",
        "mock",
    ]

    # Run the CLI; capture output so I can surface it on failure.
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        # Helpful context for debugging CI failures.
        print("STDOUT:\n", proc.stdout)
        print("STDERR:\n", proc.stderr)
    assert proc.returncode == 0

    # Ensure the file exists before loading.
    jpath = outdir / "report.json"
    assert jpath.exists(), "expected out/report.json to exist"

    with jpath.open() as f:
        j = json.load(f)

    # Minimal schema assertions: these keys are always set by the analyzer.
    assert "summary" in j
    assert "incidents" in j
    assert "provider_compare" in j
