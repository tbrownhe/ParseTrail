"""Open a disposable six-row 2.0 account assignment review demo."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui.account_binding_review import review_accountless_export
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.profile_jobs import finish_profile_jobs
from PySide6.QtWidgets import QApplication

DEFINITION = Path(__file__).with_name("mohela-account-history-definition.json")
SOURCE = (
    b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
    b"Date,Description,Principal,Interest,Fees,Total,\n"
    b"10/01/2026,Payment,-$80.00,-$20.00,$0.00,-$100.00,\n"
    b"10/04/2026,Payment,-$60.00,-$15.00,$0.00,-$75.00,\n"
    b"10/08/2026,Payment,-$40.00,-$10.00,$0.00,-$50.00,\n"
    b"10/12/2026,Payment,-$96.00,-$24.00,$0.00,-$120.00,\n"
    b"10/16/2026,Payment,-$48.00,-$12.00,$0.00,-$60.00,\n"
    b"10/20/2026,Payment,-$72.00,-$18.00,$0.00,-$90.00,\n"
)


def main(argv: list[str] | None = None) -> int:
    from parsetrail.core.preferences import PreferencesPaths

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Open a disposable synthetic profile")
    args = parser.parse_args(argv)
    if not args.demo:
        parser.error("--demo is required")
    definition = DEFINITION.read_bytes()
    evidence = build_source_evidence(SOURCE, definition, suffix=".csv")
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix="parsetrail-v2-account-review-") as temporary:
        profile = Path(temporary) / "demo.db"
        with ProfileStore.create(profile) as store:
            store.import_source(SOURCE, definition, evidence, suffix=".csv")
            store.add_financial_account(FinancialAccount("loan-a", "Loan A", "liability", "mohela"))
            store.add_financial_account(FinancialAccount("loan-b", "Loan B", "liability", "mohela"))
        dialog = review_accountless_export(
            profile,
            evidence.source_sha256,
            preferences_paths=PreferencesPaths(
                profile=Path(temporary) / "preferences.json",
                application=(Path(temporary) / "preferences.json").with_name("app-settings.json"),
                local=(Path(temporary) / "preferences.json").with_name("machine-settings.json"),
            ),
        )
        try:
            exec_disposable(dialog)
        finally:
            # This standalone disposable demo owns the application jobs. Drain
            # canceled reads/confirmed writes before removing its temporary DB.
            finish_profile_jobs()
        app.processEvents()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
