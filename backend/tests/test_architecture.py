"""Import rules: modules never import each other; core never imports modules or the platform API."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app"


def _module_name(path: Path) -> str:
    parts = path.relative_to(APP.parent).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imported_modules(path: Path, module: str | None = None) -> set[str]:
    """Absolute names of everything a file imports (relative imports resolved)."""
    module = module or _module_name(path)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - node.level + 1]
                prefix = ".".join(base)
                target = f"{prefix}.{node.module}" if node.module else prefix
            else:
                target = node.module or ""
            names.add(target)
            names.update(f"{target}.{alias.name}" for alias in node.names)
    return names


def python_files(root: Path) -> list[Path]:
    return sorted(root.rglob("*.py"))


MODULE_KEYS = sorted(p.name for p in (APP / "modules").iterdir() if (p / "__init__.py").is_file())


@pytest.mark.parametrize("key", MODULE_KEYS)
def test_modules_do_not_import_each_other(key: str) -> None:
    others = [k for k in MODULE_KEYS if k != key]
    violations = [
        f"{path.relative_to(APP.parent)} imports {name}"
        for path in python_files(APP / "modules" / key)
        for name in imported_modules(path)
        if any(name == f"app.modules.{o}" or name.startswith(f"app.modules.{o}.") for o in others)
    ]
    assert not violations, violations


@pytest.mark.parametrize("key", MODULE_KEYS)
def test_modules_use_only_core(key: str) -> None:
    violations = [
        f"{path.relative_to(APP.parent)} imports {name}"
        for path in python_files(APP / "modules" / key)
        for name in imported_modules(path)
        if name.startswith(("app.platform", "app.main", "app.worker", "app.cli"))
    ]
    assert not violations, violations


def test_core_does_not_import_modules_or_platform() -> None:
    violations = [
        f"{path.relative_to(APP.parent)} imports {name}"
        for path in python_files(APP / "core")
        for name in imported_modules(path)
        if name.startswith(("app.modules", "app.platform", "app.main", "app.worker", "app.cli"))
    ]
    assert not violations, violations


def test_platform_does_not_import_modules() -> None:
    violations = [
        f"{path.relative_to(APP.parent)} imports {name}"
        for path in python_files(APP / "platform")
        for name in imported_modules(path)
        if name.startswith("app.modules")
    ]
    assert not violations, violations


def test_the_checker_resolves_absolute_and_relative_imports(tmp_path: Path) -> None:
    probe = tmp_path / "probe.py"
    lines = [
        "from app.modules.discovery import READ",
        "from ..other import module",
        "import app.core.db",
    ]
    probe.write_text("\n".join(lines), encoding="utf-8")
    names = imported_modules(probe, "app.modules.risk.probe")
    assert {"app.modules.discovery", "app.modules.other", "app.core.db"} <= names
