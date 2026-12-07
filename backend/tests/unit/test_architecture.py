"""Module boundaries (NFR-12): modules use each other only through application services or domain types."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[2] / "app"
MODULES = sorted(p.name for p in (APP / "modules").iterdir() if p.is_dir() and not p.name.startswith("_"))
FRAMEWORKS = ("sqlalchemy", "fastapi", "starlette", "httpx", "anthropic", "psycopg")
# The shared authentication dependency is the users module's published API for other routers.
ALLOWED = {"app.modules.users.api.deps"}


def imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.append(node.module)
        elif isinstance(node, ast.Import):
            out += [a.name for a in node.names]
    return out


def files(module: str, layer: str | None = None) -> list[Path]:
    root = APP / "modules" / module / (layer or "")
    return sorted(root.rglob("*.py"))


pytestmark = pytest.mark.req("NFR-12")


@pytest.mark.parametrize("module", MODULES)
def test_no_reaching_into_other_modules(module):
    bad = []
    for f in files(module):
        for name in imports(f):
            parts = name.split(".")
            if (
                name.startswith("app.modules.")
                and len(parts) > 3
                and parts[2] != module
                and name not in ALLOWED
                and parts[3] not in ("application", "domain")
            ):
                bad.append(f"{f.relative_to(APP)} imports {name}")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("module", MODULES)
def test_domain_is_pure(module):
    bad = [
        f"{f.relative_to(APP)} imports {n}"
        for f in files(module, "domain")
        for n in imports(f)
        if n.split(".")[0] in FRAMEWORKS or ".infrastructure" in n or ".api" in n
    ]
    assert not bad, "\n".join(bad)


def test_shared_kernel_has_no_module_dependencies():
    bad = [
        f"{f.relative_to(APP)} imports {n}"
        for f in (APP / "shared" / "kernel").rglob("*.py")
        for n in imports(f)
        if n.startswith("app.modules") or n.split(".")[0] in FRAMEWORKS
    ]
    assert not bad, "\n".join(bad)


def test_every_module_has_the_four_layers():
    for module in MODULES:
        for layer in ("api", "application", "domain", "infrastructure"):
            assert (APP / "modules" / module / layer / "__init__.py").exists(), f"{module}/{layer} missing"
