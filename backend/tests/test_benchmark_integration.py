"""Integration test: the benchmark script runs end-to-end with the mock engine."""

import json
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_benchmark_with_mock_engine(tmp_path):
    result = subprocess.run(
        [sys.executable, "scripts/benchmark.py",
         "--engine", "mock",
         "--repeats", "1",
         "--batch-sizes", "1,2",
         "--samples", "2",
         "--max-segments", "6",
         "--output-dir", str(tmp_path)],
        cwd=BACKEND_DIR, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Report saved to" in result.stdout

    reports = list(Path(tmp_path).glob("benchmark_mock_*.json"))
    assert reports, "benchmark JSON report was not written"
    data = json.loads(reports[0].read_text(encoding="utf-8"))
    assert data["engine"] == "mock"
    assert data["engine_info"]["loaded"] is True
    assert data["corpus"]["segments"] == 6
    assert len(data["batches"]) == 2
    assert {row["batch_size"] for row in data["batches"]} == {1, 2}
    assert data["batches"][0]["avg_latency_ms"] >= 0
    assert data["batches"][0]["segments_per_second"] > 0
    assert data["model_load"]["seconds"] >= 0
    assert data["samples"] and data["samples"][0]["en"]
    assert "cpu_count_logical" in data["system"]


def test_benchmark_requires_known_engine(tmp_path):
    result = subprocess.run(
        [sys.executable, "scripts/benchmark.py", "--engine", "bogus"],
        cwd=BACKEND_DIR, capture_output=True, text=True, timeout=60,
    )
    assert result.returncode != 0
