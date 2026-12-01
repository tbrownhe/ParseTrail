"""Editable-checkout startup preserves strict external public catalog trust."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail import main as main_module

from .scoped_preferences_helpers import isolated_preferences

REPOSITORY = Path(__file__).resolve().parents[2]


def _environment(root: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}}
    env.update(
        HOME=str(root),
        USERPROFILE=str(root),
        APPDATA=str(root),
        LOCALAPPDATA=str(root),
        XDG_CONFIG_HOME=str(root),
        XDG_DATA_HOME=str(root),
        XDG_CACHE_HOME=str(root),
        QT_QPA_PLATFORM="offscreen",
        PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
    )
    return env


def _entry(module: bool) -> list[str]:
    if module:
        return [sys.executable, "-m", "parsetrail"]
    return [str(Path(sysconfig.get_path("scripts")) / ("parsetrail.exe" if os.name == "nt" else "parsetrail"))]


@pytest.mark.parametrize("module", [False, True], ids=["console", "module"])
@pytest.mark.parametrize("from_repository", [False, True], ids=["unrelated-cwd", "repository-cwd"])
@pytest.mark.parametrize("argument,expected", [("--help", 0), ("--unknown", 2)])
def test_installed_entries_validate_without_pythonpath(tmp_path, module, from_repository, argument, expected):
    result = subprocess.run(
        [*_entry(module), argument],
        cwd=REPOSITORY if from_repository else tmp_path,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == expected, result.stderr
    assert "--catalog-trust" in result.stdout + result.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("from_repository", [False, True], ids=["unrelated-cwd", "repository-cwd"])
def test_checkout_cancel_has_no_configuration_writes_or_env_file_loading(tmp_path, from_repository):
    code = """
import importlib.abc, runpy, sys
from pathlib import Path
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'dotenv' or fullname.startswith('dotenv.'):
            raise AssertionError('Unexpected dotenv import')
sys.meta_path.insert(0, Guard())
import parsetrail.main as entry
assert Path(entry.__file__).resolve() == Path(sys.argv.pop(1)).resolve()
from PySide6.QtWidgets import QDialog
from parsetrail.gui.profile_startup import ProfileStartupDialog
ProfileStartupDialog.exec = lambda self: QDialog.Rejected
runpy.run_module('parsetrail', run_name='__main__')
"""
    # A local .env is deliberately unusable; no startup path should load it.
    (tmp_path / ".env").write_text("PARSETRAIL_PROFILE=invalid\nQT_QPA_PLATFORM=invalid\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            code,
            str(Path(main_module.__file__)),
            "--catalog-cache",
            str(tmp_path / "catalog"),
            "--app-settings",
            str(tmp_path / "preferences.json"),
        ],
        cwd=REPOSITORY if from_repository else tmp_path,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert {item.name for item in tmp_path.iterdir()} == {".env"}


def _trust_file(path: Path) -> tuple[Ed25519PrivateKey, dict[str, bytes]]:
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    digest = hashlib.sha256(public).hexdigest()[:32]
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "keys": [
                    {
                        "key_id": "plugin-ed25519-" + digest,
                        "public_key": base64.b64encode(public).decode(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    return private, {"data-ed25519-" + digest: public}


@pytest.mark.parametrize(
    "payload", [None, "{", '{"schema_version":1,"keys":[]}', '{"schema_version":1,"keys":[],"unexpected":true}']
)
def test_bad_explicit_trust_refuses_before_gui(tmp_path, monkeypatch, capsys, payload):
    trust = tmp_path / "trust.json"
    if payload is not None:
        trust.write_text(payload, encoding="utf-8")
    monkeypatch.setattr(main_module, "create_application", lambda *_: pytest.fail("Invalid trust opened Qt"))
    assert main_module.run_workspace(["--catalog-trust", str(trust)]) == 2
    assert "could not start" in capsys.readouterr().err
    assert {item.name for item in tmp_path.iterdir()} == ({"trust.json"} if payload is not None else set())


def test_explicit_trust_reaches_chooser(tmp_path, monkeypatch, qapp):
    import parsetrail.gui.profile_startup as startup_module
    from PySide6.QtWidgets import QDialog

    trust = tmp_path / "public-keys.json"
    _, expected = _trust_file(trust)
    seen = []
    assert qapp is not None

    class CancelledStartup:
        workspace = None

        def __init__(self, catalog, *, trusted_keys, preferences_paths, state_path):
            seen.append((catalog, trusted_keys, preferences_paths.application))

        def exec(self):
            return QDialog.Rejected

        def deleteLater(self):
            pass

    monkeypatch.setattr(startup_module, "ProfileStartupDialog", CancelledStartup)
    assert (
        main_module.run_workspace(
            [
                "--catalog-trust",
                str(trust),
                "--catalog-cache",
                str(tmp_path / "catalog"),
                "--app-settings",
                str(tmp_path / "preferences.json"),
            ]
        )
        == 0
    )
    assert seen == [(tmp_path / "catalog", expected, tmp_path / "preferences.json")]


@pytest.mark.parametrize("default_locations", [False, True], ids=["explicit-config", "profile-only-defaults"])
def test_explicit_profile_verifies_existing_catalog_with_selected_trust(tmp_path, monkeypatch, qapp, default_locations):
    import parsetrail.gui.workspace_admission as admission_module
    import parsetrail.gui.workspace_window as window_module
    from parsetrail.core.data_catalog import CatalogError
    from parsetrail.core.workspace import Workspace
    from scripts.catalog_release import signed_catalog_bytes

    trust = tmp_path / "public-keys.json"
    private, expected = _trust_file(trust)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / "cash-definition.json").write_bytes(
        (REPOSITORY / "devtools/source_fixtures/synthetic-posted-cash-definition.json").read_bytes()
    )
    snapshot, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    workspace = Workspace.create(
        tmp_path / "profile.db",
        tmp_path / "catalog",
        trusted_keys=expected,
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    workspace.catalog_cache.activate(snapshot, signature)
    before = workspace.profile_path.read_bytes()
    seen = []

    class Window:
        def __init__(self, selected, *, profile_jobs, state_path, trust_path):
            seen.append(selected)

        def show(self):
            pass

    monkeypatch.setattr(admission_module, "admit_workspace", lambda selected: None)
    monkeypatch.setattr(window_module, "WorkspaceWindow", Window)
    monkeypatch.setattr(qapp, "exec", lambda: 0)
    arguments = [
        "--profile",
        str(workspace.profile_path),
        "--catalog-cache",
        str(workspace.catalog_cache.root),
        "--app-settings",
        str(workspace.preferences_paths.application),
    ]
    if default_locations:
        from parsetrail.core import application_paths

        monkeypatch.setattr(application_paths, "default_catalog_path", lambda: workspace.catalog_cache.root)
        monkeypatch.setattr(application_paths, "default_public_trust_path", lambda: trust)
        arguments = ["--profile", str(workspace.profile_path)]
    assert (
        main_module.run_workspace(arguments if default_locations else [*arguments, "--catalog-trust", str(trust)]) == 0
    )
    assert len(seen) == 1 and seen[0].catalog_cache.trusted_keys == expected
    assert seen[0].catalog_cache.load_current().snapshot == snapshot
    assert workspace.profile_path.read_bytes() == before

    other_trust = tmp_path / "unrelated-keys.json"
    _trust_file(other_trust)
    assert main_module.run_workspace([*arguments, "--catalog-trust", str(other_trust)]) == 2
    assert len(seen) == 1 and workspace.profile_path.read_bytes() == before
    with pytest.raises(CatalogError, match="untrusted_key"):
        Workspace(workspace.profile_path, workspace.catalog_cache.root, trusted_keys={}).verify_local_configuration()


def test_real_bounded_child_uses_editable_checkout_without_pythonpath(tmp_path):
    code = """
import importlib.abc, json, sys
from pathlib import Path
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('PySide6', 'parsetrail.gui')):
            raise AssertionError('Worker imported Qt')
sys.meta_path.insert(0, Guard())
import parsetrail.core.pdf_text_worker as worker
assert Path(worker.__file__).resolve() == Path(sys.argv[1]).resolve()
from parsetrail.core.runtime_smoke import _sample_pdf
from parsetrail.core.worker_limits import run_worker
result = run_worker('pdf_text_simple', _sample_pdf(), output_limit=1024 * 1024)
assert json.loads(result)['pages'] == ['ParseTrail smoke']
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(Path(main_module.__file__).parent / "core/pdf_text_worker.py")],
        cwd=tmp_path,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert list(tmp_path.iterdir()) == []
