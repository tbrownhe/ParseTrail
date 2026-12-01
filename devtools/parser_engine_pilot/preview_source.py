"""Open a read-only 2.0 evidence preview without touching a live profile."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui.evidence_preview import preview_saved_source
from PySide6.QtWidgets import QApplication

DEMO_SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Paycheck,$1200.00,$2200.00\n"
    b"10/02/2026,Checking A,Groceries,-$57.43,$2142.57\n"
    b"10/03/2026,Checking A,Transfer to savings,-$200.00,$1942.57\n"
    b"10/03/2026,Savings B,Transfer from checking,$200.00,$5200.00\n"
    b"\n"
    b"10/04/2026,Checking A,Coffee,-$4.00,Unavailable\n"
)
DEMO_DEFINITION = Path(__file__).parents[1] / "source_fixtures" / "synthetic-posted-cash-definition.json"


def main(argv: list[str] | None = None) -> int:
    from parsetrail.core.preferences import PreferencesPaths

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, help="Local source PDF or CSV, read-only")
    parser.add_argument("definition", nargs="?", type=Path, help="Checked-in 2.0 definition JSON")
    parser.add_argument("--demo", action="store_true", help="Open a synthetic example")
    args = parser.parse_args(argv)
    if args.demo:
        if args.source is not None or args.definition is not None:
            parser.error("--demo does not take file paths")
        source, definition, suffix = DEMO_SOURCE, DEMO_DEFINITION.read_bytes(), ".csv"
    else:
        if args.source is None or args.definition is None:
            parser.error("source and definition are required together")
        suffix = args.source.suffix.lower()
        if suffix not in {".csv", ".pdf"}:
            parser.error("source must be a CSV or PDF")
        source, definition = args.source.read_bytes(), args.definition.read_bytes()
    evidence = build_source_evidence(source, definition, suffix=suffix)
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix="parsetrail-v2-preview-") as temporary:
        profile = Path(temporary) / "preview.db"
        with ProfileStore.create(profile) as store:
            store.import_source(source, definition, evidence, suffix=suffix)
        dialog = preview_saved_source(
            profile,
            evidence.source_sha256,
            preferences_paths=PreferencesPaths(
                profile=Path(temporary) / "preferences.json",
                application=(Path(temporary) / "preferences.json").with_name("app-settings.json"),
                local=(Path(temporary) / "preferences.json").with_name("machine-settings.json"),
            ),
        )
        dialog.exec()
        app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
