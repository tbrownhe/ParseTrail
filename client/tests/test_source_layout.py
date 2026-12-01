"""Keep source launches, package layout and retired runtime boundaries coherent."""

from __future__ import annotations

import ast
import re
from pathlib import Path

CLIENT = Path(__file__).resolve().parents[1]
REPOSITORY = CLIENT.parent
PACKAGE = CLIENT / "src/parsetrail"
RETIRED = {
    "parsetrail.build_plugins",
    "parsetrail.run_plugins_locally",
    "parsetrail.plugins",
    *(
        "parsetrail.core." + name
        for name in (
            "settings",
            "orm",
            "query",
            "initialize",
            "migrate",
            "plugin_loader",
            "plugin_manifest",
            "plugin_store",
            "plugin_manager",
            "interfaces",
            "ledger_store",
            "ledger_rebuild",
            "recovery_bundle",
            "auth",
        )
    ),
    "parsetrail.gui.main_window",
    "parsetrail.gui.bootstrap",
}


def test_current_modules_and_python_apis_have_neutral_names():
    # Stored SQL revisions/hash domains and genuine protocol versions are not
    # Python APIs. The frozen profile checks independently protect those bytes.
    paths = [*PACKAGE.rglob("*.py"), *(CLIENT / "scripts").glob("*.py")]
    problems = []
    for path in paths:
        if re.search(r"(?:^|_)v2(?:_|$)", path.stem):
            problems.append(str(path.relative_to(CLIENT)))
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name.startswith("V2") or re.search(r"(?:^|_)v2(?:_|$)", node.name):
                    problems.append(f"{path.name}:{node.lineno}:{node.name}")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                for name in names:
                    if any(name == retired or name.startswith(retired + ".") for retired in RETIRED):
                        problems.append(f"{path.name}:{node.lineno}:{name}")
    assert problems == []


def test_retired_runtime_and_copy_launchers_are_absent():
    for module in RETIRED:
        path = CLIENT / "src" / Path(*module.split("."))
        assert not path.with_suffix(".py").exists(), module
        assert not (path / "__init__.py").exists(), module
    for relative in (
        "client/migrations/env.py",
        "client/alembic.ini",
        "client/scripts/plugin_release.py",
        "devtools/v2_review_demo/pin_runtime.py",
        "devtools/v2_statement_pilot/prepare_pilot.py",
    ):
        assert not (REPOSITORY / relative).exists(), relative


def test_native_builders_ship_only_current_migration_resources():
    for name in ("build_client_win64.ps1", "build_client_macos.sh"):
        source = (CLIENT / name).read_text(encoding="utf-8")
        assert "core/migrations" in source.replace("\\", "/")
        assert '"migrations;migrations"' not in source
        assert '"migrations:migrations"' not in source
        assert "alembic.ini" not in source
        assert "v2_migrations" not in source
