"""Ordinary ParseTrail startup and explicitly isolated diagnostics/workers."""

import os
import signal
import sys
from contextlib import suppress
from platform import system

RUNTIME_SMOKE_TEST_ARGUMENT = "--runtime-smoke-test"


def handle_signal(_signal, _frame):
    """Interrupt without importing legacy settings or its file logger."""
    raise SystemExit(0)


def run_runtime_smoke_test() -> int:
    """Native dependency/provenance operations, not financial acceptance."""
    from parsetrail.core.runtime_smoke import check_build_provenance, check_native_operations

    if getattr(sys, "frozen", False):
        check_build_provenance()
    for module_name in ("_socket", "socket", "multiprocessing", "parsetrail.core.credentials"):
        __import__(module_name)
    if system() in {"Windows", "Darwin"}:
        from parsetrail.core.credentials import credential_store

        if not credential_store.available:
            raise RuntimeError("No native OS credential backend is bundled")
    check_native_operations()
    return 0


def _isolated_runtime_smoke(staging_url=None) -> int:
    import tempfile
    from contextlib import ExitStack
    from pathlib import Path
    from unittest.mock import patch

    from parsetrail.core.offline_smoke import _deny_network
    from parsetrail.core.profile import normalize_staging_server_url

    if staging_url is not None:
        staging_url = normalize_staging_server_url(staging_url)
    keep = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
    env = {key: value for key, value in os.environ.items() if key.upper() in keep or key.startswith(("_PYI", "QT_"))}
    with tempfile.TemporaryDirectory(prefix="parsetrail-native-smoke-") as temporary, ExitStack() as patches:
        root = Path(temporary)
        env.update(
            HOME=temporary,
            USERPROFILE=temporary,
            APPDATA=str(root / "appdata"),
            XDG_CONFIG_HOME=str(root / "config"),
            XDG_DATA_HOME=str(root / "data"),
            XDG_CACHE_HOME=str(root / "cache"),
            PARSETRAIL_PROFILE="staging" if staging_url else "default",
        )
        if staging_url:
            env["PARSETRAIL_STAGING_SERVER_URL"] = staging_url
        patches.enter_context(patch.dict(os.environ, env, clear=True))
        attempts = []
        _deny_network(patches, attempts)
        result = run_runtime_smoke_test()
        if attempts:
            raise RuntimeError("Native dependency diagnostic attempted network access")
        return result


def create_application(argv):
    os.environ.setdefault("QT_API", "PySide6")
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
    if system() == "Windows":
        os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    from PySide6.QtWidgets import QApplication

    return QApplication(argv)


def _prepare_application(app):
    """Appearance uses a constant bundled asset, without legacy bootstrap imports."""
    from pathlib import Path

    from PySide6.QtGui import QIcon

    base = Path(sys._MEIPASS) if hasattr(sys, "_MEIPASS") else Path(__file__).resolve().parents[2]
    icon = base / "assets" / "parsetrail_128px.ico"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    with suppress(ImportError, OSError, RuntimeError):
        import pyi_splash  # type: ignore

        pyi_splash.close()


def run_workspace(argv: list[str]) -> int:
    """Default desktop path; parse all options before GUI/configuration imports."""
    import argparse
    import sqlite3
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Open a ParseTrail workspace")
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--catalog-cache", type=Path)
    parser.add_argument("--catalog-trust", type=Path, metavar="PATH", help="Public catalog trust store JSON file")
    parser.add_argument("--profile-settings", type=Path, help="Profile-specific settings JSON file")
    parser.add_argument("--app-settings", type=Path, help="Application-wide settings JSON file")
    parser.add_argument("--machine-settings", type=Path, help="Settings JSON file for this computer")
    parser.add_argument("--create-profile", action="store_true")
    args = parser.parse_args(argv)
    if args.create_profile and args.profile is None:
        parser.error("--create-profile requires --profile; omit both to use the chooser")
    if args.profile_settings is not None and args.profile is None:
        parser.error("--profile-settings requires --profile")
    previous_signal = signal.getsignal(signal.SIGINT)
    signal.signal(signal.SIGINT, handle_signal)
    try:
        from parsetrail.core.application_paths import (
            default_catalog_path,
            default_profiles_directory,
            default_public_trust_path,
            default_state_path,
        )
        from parsetrail.core.data_catalog import load_trusted_catalog_keys
        from parsetrail.core.preferences import PreferencesPaths, default_preferences_paths
        from parsetrail.core.release_trust import default_trust_store_path

        trust_path = args.catalog_trust
        if trust_path is None and default_public_trust_path().exists():
            trust_path = default_public_trust_path()
        trust_path = trust_path or default_trust_store_path()
        trusted_keys = load_trusted_catalog_keys(trust_path)
        from parsetrail.core.workspace import Workspace

        catalog = args.catalog_cache or default_catalog_path()
        preferences_paths = default_preferences_paths(
            args.profile or default_profiles_directory() / "profile.db",
            application=args.app_settings,
            local=args.machine_settings,
        )
        if args.profile_settings is not None:
            preferences_paths = PreferencesPaths(
                args.profile_settings, preferences_paths.application, preferences_paths.local
            ).resolved()
        state_path = default_state_path()
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance() or create_application(sys.argv[:1])
        _prepare_application(app)
        profile_jobs = None
        if args.profile is None:
            from PySide6.QtWidgets import QDialog

            from parsetrail.gui.profile_startup import ProfileStartupDialog

            startup = ProfileStartupDialog(
                catalog, trusted_keys=trusted_keys, preferences_paths=preferences_paths, state_path=state_path
            )
            if startup.exec() != QDialog.Accepted or startup.workspace is None:
                startup.deleteLater()
                return 0
            workspace = startup.workspace
            profile_jobs = startup.take_profile_jobs()
            startup.deleteLater()
        else:
            from parsetrail.core.profile_commands import ExternalCommand
            from parsetrail.gui.profile_request import run_file_request
            from parsetrail.gui.workspace_admission import admit_workspace

            workspace = Workspace(args.profile, catalog, trusted_keys=trusted_keys, preferences_paths=preferences_paths)
            workspace.verify_local_configuration()
            if args.create_profile:
                run_file_request(
                    None,
                    workspace.profile_path,
                    ExternalCommand("create_profile", (workspace.profile_path,)),
                    title="Creating fresh profile",
                )
            profile_jobs = admit_workspace(workspace)
        from parsetrail.gui.workspace_window import WorkspaceWindow

        window = WorkspaceWindow(workspace, profile_jobs=profile_jobs, state_path=state_path, trust_path=trust_path)
        window.show()
        return app.exec()
    except (OSError, ValueError, sqlite3.Error) as exc:
        if sys.stderr is not None:
            print(f"ParseTrail could not start: {exc}", file=sys.stderr)
        return 2
    finally:
        if "profile_jobs" in locals() and profile_jobs is not None:
            profile_jobs.close()
        if "app" in locals():
            from parsetrail.gui.profile_jobs import finish_profile_jobs

            finish_profile_jobs()
        signal.signal(signal.SIGINT, previous_signal)


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--parser-worker"]:
        if args[1:2] == ["structured-source"]:
            from parsetrail.core.structured_worker import main as worker_main

            return worker_main(args[2:])
        # Keep imports explicit so frozen analysis includes every worker entry.
        if args[1:2] == ["annotation-period"]:
            from parsetrail.core.pdf_annotation_worker import main as worker_main

            return worker_main(args[2:])
        if args[1:2] == ["xlsx-evidence"]:
            from parsetrail.core.xlsx_worker import main as worker_main

            return worker_main(args[2:])
        if args[1:2] == ["anchored-table"]:
            from parsetrail.core.anchored_table_worker import main as worker_main

            return worker_main(args[2:])
        if args[1:2] == ["wells-table"]:
            from parsetrail.core.wells_table_worker import main as worker_main

            return worker_main(args[2:])
        if args[1:2] == ["citi-table"]:
            from parsetrail.core.citi_table_worker import main as worker_main

            return worker_main(args[2:])
        if args[1:2] == ["citi-benefits"]:
            from parsetrail.core.citi_benefit_worker import main as worker_main

            return worker_main(args[2:])
        from parsetrail.core.pdf_text_worker import main as worker_main

        return worker_main(args[1:])
    if "--verify-fixtures" in args:
        from parsetrail.core.fixture_verification import main as fixture_main

        return fixture_main(args)
    if "--offline-session-smoke-test" in args:
        import argparse
        from pathlib import Path

        parser = argparse.ArgumentParser(
            description="Exercise a disposable ParseTrail workspace with every network attempt denied"
        )
        parser.add_argument(
            "--offline-session-smoke-test", choices=("fresh", "cached", "network-failure"), required=True
        )
        parser.add_argument("--offline-smoke-report", type=Path)
        selected = parser.parse_args(args)
        from parsetrail.core.offline_smoke import run_offline_session_smoke

        sys.argv[:] = sys.argv[:1]
        return run_offline_session_smoke(
            selected.offline_session_smoke_test, main, report_path=selected.offline_smoke_report
        )
    if RUNTIME_SMOKE_TEST_ARGUMENT in args:
        import argparse

        parser = argparse.ArgumentParser(description="Isolated native dependency diagnostic; not financial acceptance")
        parser.add_argument(RUNTIME_SMOKE_TEST_ARGUMENT, action="store_true", required=True)
        parser.add_argument(
            "--staging",
            metavar="HTTPS_API_URL",
            help="Explicit native-diagnostic credential-service context only; no network request",
        )
        selected = parser.parse_args(args)
        try:
            return _isolated_runtime_smoke(selected.staging)
        except (OSError, ValueError, RuntimeError) as exc:
            if sys.stderr is not None:
                print(f"Native runtime diagnostic failed: {exc}", file=sys.stderr)
            return 1
    return run_workspace(args)


if __name__ == "__main__":
    raise SystemExit(main())
