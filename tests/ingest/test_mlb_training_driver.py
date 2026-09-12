import json
import runpy
from pathlib import Path

import pytest

from baseball_core.storage import LockUnavailableError, WriterLock

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/acquire_mlb_training_history.py"


def test_actual_march_checkpoint_requires_matching_scope_and_intact_raw(monkeypatch):
    namespace = runpy.run_path(str(SCRIPT))
    root = REPO / "var/mlb-platform"
    record = json.loads((root / "training/acquisition/mlb/2025-03.record.json").read_text())
    verify = namespace["verified_previous"]
    assert verify(root, record, start="2025-03-01", end="2025-03-31", season=2025)
    assert not verify(root, record, start="2025-04-01", end="2025-04-30", season=2025)
    manifest = json.loads((root / "mlb/snapshots" / record["snapshot_id"] / "manifest.json").read_text())
    raw = root / manifest["source_lineages"][0]["payload_path"]
    original = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: b"corrupted raw response" if path == raw else original(path))
    assert not verify(root, record, start="2025-03-01", end="2025-03-31", season=2025)


def test_outer_mlb_worker_excludes_other_source_driver_between_batches(tmp_path, monkeypatch):
    namespace = runpy.run_path(str(SCRIPT))
    acquire = namespace["acquire"]
    observed = []

    def previous(*args, **kwargs):
        with pytest.raises(LockUnavailableError):
            WriterLock(tmp_path, "t18_acquisition").acquire()
        observed.append(kwargs["start"])
        return True

    acquire.__globals__["verified_previous"] = previous
    base = tmp_path / "training/acquisition/mlb"
    base.mkdir(parents=True)
    for month in range(1, 13):
        (base / f"2025-{month:02d}.record.json").write_text(json.dumps({"snapshot_id": "cached"}))
    monkeypatch.setattr(namespace["subprocess"], "run", lambda *args, **kwargs: pytest.fail("unnecessary source request"))
    acquire(tmp_path, [2025])
    assert len(observed) == 12
    assert not (tmp_path / "locks/t18_acquisition.lock").exists()
