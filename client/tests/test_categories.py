"""Fresh-profile category authoring stays separate from journal posting."""

from __future__ import annotations

import os
from pathlib import Path

from parsetrail.core.profile_store import ProfileStore

from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences


def _settle(view):
    if hasattr(view, "jobs"):
        wait_for_jobs(view)


def test_category_dialog_adds_and_renames_without_posting(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.categories import CategoryDialog
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    profile = tmp_path / "fresh.db"
    with ProfileStore.create(profile):
        pass
    dialog = CategoryDialog(
        profile, preferences_paths=isolated_preferences(profile.with_name("synthetic-preferences.json"))
    )
    _settle(dialog)
    try:
        assert dialog.categories.count() == 1
        assert "Loan interest" in dialog.categories.item(0).text()
        assert not dialog.rename_button.isEnabled()
        dialog.begin_add()
        dialog.add_name.setText("Groceries")
        dialog.add_button.click()
        _settle(dialog)
        assert dialog.categories.count() == 2
        assert not dialog.rename_button.isEnabled()  # Unchanged saved name has no pending rename.
        dialog.rename_name.setText("Food")
        dialog.rename_button.click()
        _settle(dialog)
        assert dialog.categories.currentItem().text() == "Food (Expense)"
        dialog.begin_add()
        dialog.add_name.setText("Wages")
        dialog.add_kind.setCurrentIndex(1)
        dialog.add_button.click()
        _settle(dialog)
        assert dialog.categories.count() == 3
    finally:
        dialog.close()
        app.processEvents()
    with ProfileStore.open(profile, read_only=True) as store:
        assert [(category.name, category.kind) for category in store.category_accounts()] == [
            ("Food", "expense"),
            ("Loan interest", "expense"),
            ("Wages", "income"),
        ]
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
