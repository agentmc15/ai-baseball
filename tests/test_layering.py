from pathlib import Path

import pytest

from baseball_core.layering import (
    PACKAGE_DEPENDENCIES,
    LayerViolation,
    validate_import_graph,
    validate_package_roots,
)


def _package_roots(root: Path) -> dict[str, Path]:
    return {name: root / "src" / name for name in PACKAGE_DEPENDENCIES}


def test_repository_import_graph_is_valid() -> None:
    root = Path(__file__).resolve().parents[1]
    validate_import_graph(_package_roots(root), root)


def test_layer_checker_rejects_injected_cycle(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    for package in PACKAGE_DEPENDENCIES:
        package_root = root / "src" / package
        package_root.mkdir(parents=True)
        (package_root / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "baseball_core" / "bad_cycle.py").write_text(
        "import baseball_app\n", encoding="utf-8"
    )
    with pytest.raises(LayerViolation, match="baseball_core may not import baseball_app"):
        validate_import_graph(_package_roots(root), root)


def test_layer_checker_rejects_cross_repository_package_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    outside = tmp_path / "other-repository" / "baseball_app"
    for package in PACKAGE_DEPENDENCIES:
        package_root = root / "src" / package
        package_root.mkdir(parents=True)
        (package_root / "__init__.py").write_text("", encoding="utf-8")
    outside.mkdir(parents=True)
    (outside / "__init__.py").write_text("", encoding="utf-8")
    roots = _package_roots(root)
    roots["baseball_app"] = outside
    with pytest.raises(LayerViolation, match="escapes repository"):
        validate_package_roots(roots, root)


def test_layer_checker_rejects_wrong_in_repository_package_root(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    for package in PACKAGE_DEPENDENCIES:
        package_root = root / "src" / package
        package_root.mkdir(parents=True)
        (package_root / "__init__.py").write_text("", encoding="utf-8")
    roots = _package_roots(root)
    roots["baseball_app"] = root / "src" / "baseball_core"
    with pytest.raises(LayerViolation, match="wrong package root"):
        validate_package_roots(roots, root)


def test_layer_checker_rejects_illegal_cross_layer_import(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    for package in PACKAGE_DEPENDENCIES:
        package_root = root / "src" / package
        package_root.mkdir(parents=True)
        (package_root / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "mlb_engine" / "illegal.py").write_text(
        "from baseball_app import cli\n", encoding="utf-8"
    )
    with pytest.raises(LayerViolation, match="mlb_engine may not import baseball_app"):
        validate_import_graph(_package_roots(root), root)
