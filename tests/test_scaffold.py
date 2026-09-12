import importlib
from pathlib import Path
import socket

import pytest

from baseball_app.cli import main
from baseball_core.layering import PACKAGE_DEPENDENCIES, validate_package_roots


def test_all_package_roots_are_inside_this_repository() -> None:
    root = Path(__file__).resolve().parents[1]
    package_roots = {name: root / "src" / name for name in PACKAGE_DEPENDENCIES}
    validate_package_roots(package_roots, root)


def test_installed_packages_resolve_to_this_repository() -> None:
    root = Path(__file__).resolve().parents[1]
    for package in PACKAGE_DEPENDENCIES:
        module = importlib.import_module(package)
        module_file = Path(module.__file__).resolve()
        assert module_file.is_relative_to(root / "src" / package)


def test_module_cli_help_works(capsys) -> None:
    with pytest.raises(SystemExit) as exit_status:
        main(["--help"])
    assert exit_status.value.code == 0
    assert "Local baseball analysis platform" in capsys.readouterr().out


def test_network_is_denied_by_the_test_fixture() -> None:
    with pytest.raises(RuntimeError, match="network access is denied"):
        socket.create_connection(("example.invalid", 443))


def test_platform_storage_fixture_is_isolated(platform_root: Path) -> None:
    assert platform_root.name == "mlb-platform"
    assert platform_root.is_dir()
