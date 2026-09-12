import json
import subprocess
from pathlib import Path

from baseball_app.legacy import check_manifest, sha256_file


def _track(root: Path, relative_path: str) -> str:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(root), "add", relative_path], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "baseline"], check=True)
    return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


def _manifest(baseline_commit: str, files: list[dict[str, object]], required_paths: list[str]) -> dict[str, object]:
    return {"format_version": 2, "baseline_commit": baseline_commit, "required_paths": required_paths, "files": files}


def _prior_plan_entry(root: Path) -> dict[str, object]:
    plan = root / "tasks/kits/minor-league-mlb-projection-platform/PLAN.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("prior kit\n", encoding="utf-8")
    return {"path": "tasks/kits/minor-league-mlb-projection-platform/PLAN.md", "sha256": sha256_file(plan), "tracked": False, "category": "prior-kit"}


def test_checked_in_legacy_inventory_is_current() -> None:
    root = Path(__file__).resolve().parents[1]
    assert check_manifest(root / "docs" / "legacy_inventory.json", root) == []


def test_legacy_check_detects_a_changed_file(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    artifact = root / "scripts" / "legacy.py"
    artifact.parent.mkdir()
    artifact.write_text("original\n", encoding="utf-8")
    baseline = _track(root, "scripts/legacy.py")
    prior_plan = _prior_plan_entry(root)
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(_manifest(baseline, [{"path": "scripts/legacy.py", "sha256": sha256_file(artifact), "tracked": True, "category": "legacy-script"}, prior_plan], ["scripts/legacy.py", "tasks/kits/minor-league-mlb-projection-platform/PLAN.md"])), encoding="utf-8")
    artifact.write_text("changed\n", encoding="utf-8")
    assert check_manifest(manifest, root) == ["hash changed: scripts/legacy.py"]


def test_legacy_check_rejects_empty_manifest(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "legacy.py").write_text("original\n", encoding="utf-8")
    baseline = _track(root, "scripts/legacy.py")
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(_manifest(baseline, [], [])), encoding="utf-8")
    assert check_manifest(manifest, root) == ["manifest files must be a non-empty list"]


def test_legacy_check_rejects_omitted_required_file(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    artifact = root / "scripts" / "legacy.py"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("original\n", encoding="utf-8")
    baseline = _track(root, "scripts/legacy.py")
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps(_manifest(baseline, [{"path": "scripts/other.py", "sha256": "0" * 64, "tracked": False, "category": "legacy-script"}], [])), encoding="utf-8")
    assert "manifest required_paths does not match the frozen legacy scope" in check_manifest(manifest, root)


def test_legacy_check_rejects_duplicate_and_escaping_entries(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    manifest = root / "manifest.json"
    entry = {"path": "../outside", "sha256": "0" * 64, "tracked": False, "category": "legacy-script"}
    baseline = "0" * 40
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
    (root / "README").write_text("baseline\n", encoding="utf-8")
    baseline = _track(root, "README")
    manifest.write_text(json.dumps(_manifest(baseline, [entry, entry], ["tasks/kits/minor-league-mlb-projection-platform/PLAN.md"])), encoding="utf-8")
    failures = check_manifest(manifest, root)
    assert "path escapes repository: ../outside" in failures
    assert "manifest contains duplicate path: ../outside" in failures
