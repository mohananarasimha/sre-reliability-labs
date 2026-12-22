"""Verify the recovery report uses complete client timelines."""

# ruff: noqa: S101
import json
import subprocess
import sys
from pathlib import Path

import pytest

SUMMARIZER = Path(__file__).with_name("summarize.py")


def _summarize(tmp_path, seconds, *, empty_second=None):
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({
        "policy": "naive",
        "run_id": 1,
        "start_epoch": 100,
        "trigger_epoch": 101,
        "trigger_at_s": 1,
        "trigger_extra_ms": 300,
        "trigger_seconds": 1,
        "duration_s": 8,
    }))
    client = tmp_path / "client.jsonl"
    rows = [{"start_epoch": 100}]
    for sec in seconds:
        count = int(sec != empty_second)
        rows.append({"sec": sec, "ok": count, "total": count, "late": 0})
    client.write_text("".join(json.dumps(row) + "\n" for row in rows))
    stats = tmp_path / "stats.jsonl"
    stats.touch()
    out = tmp_path / "summary.json"
    result = subprocess.run(  # noqa: S603 - fixed local script and test fixture paths
        [
            sys.executable, str(SUMMARIZER), "--meta", str(meta),
            "--client", str(client),
            "--stats", str(stats), "--out", str(out),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result, out


def test_complete_timeline_reports_recovery(tmp_path):
    result, out = _summarize(tmp_path, reversed(range(8)))
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text())["recovered_at_s"] == 2


def test_empty_bucket_is_not_success(tmp_path):
    result, out = _summarize(tmp_path, range(8), empty_second=4)
    assert result.returncode == 0, result.stderr
    assert json.loads(out.read_text())["recovered_at_s"] is None


@pytest.mark.parametrize(
    "seconds",
    [[0, 1, 2, 3, 5, 6, 7], [0, 1, 2, 3, 3, 5, 6, 7], [0, 1, 2, 3, 4, 5, 6, 8]],
    ids=["gap", "duplicate", "out-of-range"],
)
def test_invalid_timeline_does_not_publish_summary(tmp_path, seconds):
    result, out = _summarize(tmp_path, seconds)
    assert result.returncode == 2
    assert "exactly one bucket for each second" in result.stderr
    assert not out.exists()
