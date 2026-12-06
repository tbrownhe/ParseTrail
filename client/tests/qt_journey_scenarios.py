"""A complete disposable desktop journey driven through Qt mouse/keyboard events.

Fixtures create only an empty profile and an ephemeral fixture-signed catalog.
All imports, accounts, assignments, categories and journal decisions use the UI.
This is a scripted software test, not evidence of unfamiliar-person usability.
"""

from __future__ import annotations

import gc
import json
from datetime import date
from pathlib import Path
from threading import Event

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.data_catalog import key_id_for_public_key
from parsetrail.core.managed_originals_io import filesystem_path
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.categories import CategoryDialog
from parsetrail.gui.evidence_preview import EvidencePreview
from parsetrail.gui.import_account_review import ImportAccountReview
from parsetrail.gui.profile_startup import NewProfileDialog, ProfileStartupDialog
from parsetrail.gui.report_drilldown import ReviewedEntryDrilldown
from parsetrail.gui.workspace_help import GettingStarted
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThread, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QMessageBox,
    QPlainTextEdit,
)
from scripts.catalog_release import signed_catalog_bytes
from shiboken6 import isValid

from .documents_helpers import document_text
from .job_wait import wait_for_jobs
from .qt_account_import_helpers import confirm_new_import
from .qt_journey_helpers import (
    JourneyArtifacts,
    ModalSteps,
    choose_combo,
    click_button_menu,
    click_menu,
    click_table_text,
    close_dialog,
    enter_text,
    select_file,
)
from .scoped_preferences_helpers import isolated_preferences

SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Coffee,-$4.00,$996.00\n"
    b"10/02/2026,Checking A,Salary,$10.00,$1006.00\n"
    b"10/03/2026,Checking A,Tea pending,-$3.00,$1003.00\n"
)


@pytest.fixture(autouse=True)
def qt_file_dialogs(qapp):
    assert gc.isenabled()
    previous = qapp.testAttribute(Qt.AA_DontUseNativeDialogs)
    qapp.setAttribute(Qt.AA_DontUseNativeDialogs, True)
    yield
    assert gc.isenabled()
    qapp.setAttribute(Qt.AA_DontUseNativeDialogs, previous)


def signed_catalog(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    definition = Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    (definitions / "cash-definition.json").write_bytes(definition.read_bytes())
    catalog, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    return catalog, signature, {key_id_for_public_key(public): public}


@pytest.fixture
def empty_workspace(tmp_path):
    catalog, signature, trusted_keys = signed_catalog(tmp_path)
    workspace = Workspace.create(
        tmp_path / "fresh.db",
        tmp_path / "catalog",
        trusted_keys=trusted_keys,
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    workspace.catalog_cache.activate(catalog, signature)
    source = tmp_path / "Checking-October.csv"
    source.write_bytes(SOURCE)
    return workspace, source


def ready(qtbot, window):
    qtbot.waitUntil(lambda: not window.inventory_pending and not window.profile_jobs.pending, timeout=15000)


def review_ready(qtbot, window):
    from parsetrail.gui.cash_activity_review import CashActivityReview

    qtbot.waitUntil(lambda: window.findChild(CashActivityReview) is not None, timeout=10000)
    review = window.findChild(CashActivityReview)
    qtbot.waitUntil(lambda: not review.review_pending, timeout=15000)
    return review


def assert_books(profile, *, entries, corrections=0, pending=3):
    with ProfileStore.open(profile, read_only=True) as store:
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (entries,)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalCorrections").fetchone() == (corrections,)
        summaries = store.document_summaries()
        assert summaries[0].pending_activity_rows == pending


def accept_first_import(qtbot, dialog, artifacts):
    """Use the real first-import preference confirmation before any decoding."""
    assert dialog.first_import
    qtbot.waitUntil(lambda: dialog.save.isEnabled() and dialog._managed_destination is not None, timeout=15000)
    profile = dialog.workspace.profile_path
    before = profile.read_bytes()
    artifacts.capture("00-first-import-choices", dialog)
    qtbot.mouseClick(dialog.save, Qt.LeftButton)
    assert dialog.workspace.preferences().import_intro_profiles
    assert profile.read_bytes() == before
    with ProfileStore.open(profile, read_only=True) as store:
        assert store.source_ids() == () and store.financial_accounts() == ()
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def close_journey(qtbot, window, artifacts):
    from parsetrail.gui.profile_jobs import _JOBS, _SERVICES, finish_profile_jobs

    service = window.profile_jobs.service
    assert window.thread() == QThread.currentThread()
    window.close()
    qtbot.waitUntil(lambda: not service._thread.is_alive(), timeout=15000)
    finish_profile_jobs()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not _JOBS and not _SERVICES and gc.isenabled()
    (artifacts.directory / "cleanup.json").write_text(
        json.dumps({"gc_enabled": True, "jobs": 0, "services": 0, "window_owned_on_gui_thread": True}),
        encoding="utf-8",
    )


def prepare_close(qtbot, _window):
    """A failed assertion may leave a draft; discard only during test teardown."""

    # pytest-qt deletes the native owner after close(), even if close refused
    # while an asynchronous display save was pending. Keep this test-owned
    # window alive until its writes finish, then acknowledge its exact prompt.
    # A previously requested deferred close must not race the drain and open a
    # modal under a parent already scheduled for native deletion.
    _window._close_after_job = _window._close_after_import = False
    _window._close_retry_timer.stop()

    def ready_to_close():
        ready = True
        for view in (_window._review_widget, _window._global_review):
            columns = getattr(view, "columns", None)
            if columns is not None:
                if columns.presentation.can_discard_pending:
                    columns.presentation.discard_pending()
                ready = columns.prepare_close() and ready
        return ready and not _window._write_in_progress()

    qtbot.waitUntil(ready_to_close, timeout=15000)

    def discard():
        modal = QApplication.activeModalWidget()
        if (
            isinstance(modal, QMessageBox)
            and modal.parentWidget() is _window
            and modal.windowTitle() == "Leave this review?"
            and modal.button(QMessageBox.Yes) is not None
        ):
            qtbot.mouseClick(modal.button(QMessageBox.Yes), Qt.LeftButton)

    QTimer.singleShot(0, _window, discard)


def test_fresh_start_installs_signed_formats_and_reopens_empty_profile(
    qtbot, qapp, tmp_path, journey_artifacts, request
):
    owned = []

    def dispose_owned():
        from parsetrail.gui.profile_jobs import finish_profile_jobs

        remaining = [view for view in owned if isValid(view)]
        for view in remaining:
            view.close()
        if remaining:
            finish_profile_jobs()
            for view in remaining:
                if isValid(view):
                    view.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    request.addfinalizer(dispose_owned)
    catalog, signature, trusted_keys = signed_catalog(tmp_path)
    release = tmp_path / "public-synthetic-release"
    release.mkdir()
    (release / "catalog.json").write_bytes(catalog)
    (release / "catalog.sig").write_bytes(signature)
    profile, cache, preferences = (
        tmp_path / "New profile" / "profile.db",
        tmp_path / "installed-formats",
        tmp_path / "choices.json",
    )
    startup = ProfileStartupDialog(
        cache, trusted_keys=trusted_keys, preferences_paths=isolated_preferences(preferences)
    )
    owned.append(startup)
    startup.show()
    modals = ModalSteps(qtbot)

    def choose_named_profile(dialog):
        enter_text(qtbot, dialog.name, profile.parent.name)
        enter_text(qtbot, dialog.directory, str(profile.parent.parent))
        assert dialog.destination == profile and dialog.create_button.isEnabled()
        qtbot.mouseClick(dialog.create_button, Qt.LeftButton)

    modals.arm((NewProfileDialog, choose_named_profile))
    qtbot.mouseClick(startup.create_button, Qt.LeftButton)
    modals.finish()
    assert startup.result() == QDialog.Accepted and startup.workspace.profile_path == profile
    workspace = startup.workspace
    window = WorkspaceWindow(workspace, profile_jobs=startup.take_profile_jobs())
    owned.append(window)
    window.resize(1050, 700)
    window.show()
    ready(qtbot, window)
    assert not cache.exists() and not preferences.exists()
    assert not window.import_button.isEnabled() and window.install_catalog_button.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    artifacts.capture("01-fresh-start-needs-statement-formats", window)
    modals.arm((QFileDialog, lambda dialog: select_file(qtbot, dialog, release)))
    qtbot.mouseClick(window.install_catalog_button, Qt.LeftButton)
    modals.finish()
    ready(qtbot, window)
    assert "Verified catalog release 1" in window.catalog_label.text()
    assert window.import_button.isEnabled() and not preferences.exists()
    assert workspace.catalog_cache.load_current().release_sequence == 1
    with ProfileStore.open(profile, read_only=True) as store:
        assert store.source_ids() == () and store.financial_accounts() == ()
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    artifacts.capture("02-installed-formats-empty-profile", window)
    service = window.profile_jobs.service
    window.close()
    qtbot.waitUntil(lambda: not service._thread.is_alive(), timeout=15000)
    reopened = WorkspaceWindow(
        Workspace.open(profile, cache, trusted_keys=trusted_keys, preferences_paths=isolated_preferences(preferences))
    )
    owned.append(reopened)
    reopened.resize(1050, 700)
    reopened.show()
    ready(qtbot, reopened)
    assert reopened.sources.model().rowCount() == 0 and reopened.import_button.isEnabled()
    assert "Verified catalog release 1" in reopened.catalog_label.text()
    artifacts.capture("03-reopened-empty-profile-with-installed-formats", reopened)
    destroyed = []
    gui = QThread.currentThread()
    for view in (startup, window, reopened):
        view.destroyed.connect(lambda: destroyed.append(QThread.currentThread() == gui), Qt.DirectConnection)
    service = reopened.profile_jobs.service
    reopened.close()
    qtbot.waitUntil(lambda: not service._thread.is_alive(), timeout=15000)
    for view in (startup, window, reopened):
        view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not any(isValid(view) for view in (startup, window, reopened))
    assert destroyed == [True, True, True]
    assert gc.isenabled()
    (artifacts.directory / "cleanup.json").write_text(
        json.dumps({"gc_enabled": True, "destroyed_on_gui_thread": destroyed}), encoding="utf-8"
    )


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050x700", "1280x800"])
def test_empty_profile_to_reviewed_spending_correction_and_recovery(
    qtbot, qapp, empty_workspace, tmp_path, journey_artifacts, size
):
    workspace, source = empty_workspace
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda widget: prepare_close(qtbot, widget))
    window.resize(*size)
    window.show()
    assert window.inventory_pending and "Loading" in window.inventory_status.text()
    artifacts.capture("00-loading-document-inventory", window, settle=False)
    ready(qtbot, window)
    assert window.sources.model().rowCount() == 0
    assert "Import" in window.inventory_status.text()
    assert not window.review_document_button.isEnabled()
    artifacts.capture("01-empty-profile", window)

    modals.arm((QFileDialog, lambda dialog: qtbot.keyClick(dialog, Qt.Key_Escape)))
    qtbot.mouseClick(window.import_button, Qt.LeftButton)
    modals.finish()
    assert window.sources.model().rowCount() == 0
    modals.arm(
        (QFileDialog, lambda dialog: select_file(qtbot, dialog, source)),
        (GettingStarted, lambda dialog: accept_first_import(qtbot, dialog, artifacts)),
        (ImportAccountReview, lambda dialog: confirm_new_import(qtbot, dialog)),
    )
    qtbot.mouseClick(window.import_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
    ready(qtbot, window)
    assert window.sources.model().rowCount() == 1
    assert "2026-10-01" in document_text(window)
    assert "2026-10-03" in document_text(window)
    assert "review" in window.review_document_button.text().lower()
    assert_books(workspace.profile_path, entries=0)
    assert not source.exists()
    assert [filesystem_path(path).read_bytes() for path in workspace.managed_originals_path().rglob("*.csv")] == [
        SOURCE
    ]
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        source_id = store.source_ids()[0]
        original_evidence = store.load_import(source_id).evidence
        assert len(store.financial_accounts()) == 1
        assert store.financial_accounts()[0].product_type == "checking"
        assert store.source_account_bindings(source_id)[0].ledger_account_id is not None
    artifacts.capture("02-imported-and-assigned-pending-review", window)
    qtbot.mouseClick(window.review_document_button, Qt.LeftButton)
    ready(qtbot, window)
    review = review_ready(qtbot, window)
    assert "Everyday checking" in window.review_document_selector.currentText()
    assert "2026-10-01" in window.review_document_selector.currentText()
    assert not review.action_button.isEnabled()
    artifacts.capture("05-assigned-blocked-no-purpose-category", window)

    click_table_text(qtbot, review.table, "Coffee")
    choose_combo(qtbot, review.purpose, "expense")
    enter_text(qtbot, review.batch.reason, "Draft retained while managing categories")
    assert review.manage_categories_button.isEnabled()

    def author_categories(dialog):
        wait_for_jobs(dialog)
        for name, kind in (("Food", "expense"), ("Travel", "expense"), ("Salary", "income")):
            if not dialog.add_panel.isVisible():
                qtbot.mouseClick(dialog.new_category_button, Qt.LeftButton)
            enter_text(qtbot, dialog.add_name, name)
            choose_combo(qtbot, dialog.add_kind, kind)
            qtbot.mouseClick(dialog.add_button, Qt.LeftButton)
            wait_for_jobs(dialog)
        assert dialog.categories.count() == 4
        assert any(
            dialog.categories.item(index).data(Qt.UserRole) == "builtin:loan-interest"
            for index in range(dialog.categories.count())
        )
        close_dialog(qtbot, dialog)

    modals.arm((CategoryDialog, author_categories))
    qtbot.mouseClick(review.manage_categories_button, Qt.LeftButton)
    modals.finish()
    ready(qtbot, window)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        category_ids = {category.name: category.id for category in store.category_accounts()}
    review = review_ready(qtbot, window)
    assert review.batch.reason.text() == "Draft retained while managing categories"
    assert review.purpose.currentData() == "expense"
    artifacts.capture("06-ready-for-review", window)
    choose_combo(qtbot, review.category, category_ids["Food"])
    qtbot.mouseClick(review.batch.stage_button, Qt.LeftButton)
    staged = dict(review.batch.staged)
    assert len(staged) == 1
    modals.arm((CategoryDialog, lambda dialog: close_dialog(qtbot, dialog)))
    qtbot.mouseClick(review.manage_categories_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not review.review_pending, timeout=15000)
    assert review.batch.staged == staged
    assert review.batch.reason.text() == "Draft retained while managing categories"
    assert review.category.currentData() == category_ids["Food"]
    assert_books(workspace.profile_path, entries=0)
    artifacts.capture("06-category-manager-cancel-keeps-staged-choices", window)
    click_button_menu(qtbot, review.batch.options_button, review.batch.clear_action)

    def confirm_staged(expected, *, accept=True, screenshot=None):
        def interact(dialog):
            text = dialog.findChild(QPlainTextEdit).toPlainText()
            assert all(value in text for value in expected), text
            if screenshot:
                artifacts.capture(screenshot, dialog)
            buttons = dialog.findChild(QDialogButtonBox)
            button = (
                next(button for button in buttons.buttons() if button.text() == "Confirm and save set")
                if accept
                else buttons.button(QDialogButtonBox.Cancel)
            )
            qtbot.mouseClick(button, Qt.LeftButton)

        return interact

    for description, purpose, category, expected_amount in (
        ("Coffee", "expense", "Food", "$4.00"),
        ("Salary", "income", "Salary", "$10.00"),
    ):
        click_table_text(qtbot, review.table, description)
        choose_combo(qtbot, review.purpose, purpose)
        choose_combo(qtbot, review.category, category_ids[category])
        enter_text(qtbot, review.batch.reason, f"Reviewed {description} from original statement")
        assert review.batch.stage_button.isEnabled()
        assert not review.action_button.isVisible()
        if purpose == "expense":
            click_table_text(qtbot, review.table, description)
            qtbot.keyClick(review.table, Qt.Key_Tab)
            assert qapp.focusWidget() is review.batch.action
            qtbot.keyClick(review.batch.action, Qt.Key_Tab)
            assert qapp.focusWidget() is review.purpose
            qtbot.keyClick(review.purpose, Qt.Key_Tab)
            assert qapp.focusWidget() is review.category
            qtbot.keyClick(review.category, Qt.Key_Tab)
            assert qapp.focusWidget() is review.manage_categories_button
            qtbot.keyClick(review.manage_categories_button, Qt.Key_Tab)
            assert qapp.focusWidget() is review.batch.reason
            qtbot.keyClick(review.batch.reason, Qt.Key_Tab)
            assert qapp.focusWidget() is review.batch.stage_button
        if purpose == "expense":
            qtbot.keyClick(review.batch.stage_button, Qt.Key_Space)
        else:
            qtbot.mouseClick(review.batch.stage_button, Qt.LeftButton)
        assert len(review.batch.staged) == 1
        assert_books(
            workspace.profile_path, entries=0 if purpose == "expense" else 1, pending=3 if purpose == "expense" else 2
        )
        modals.arm(
            (
                QDialog,
                confirm_staged(
                    [description, expected_amount, "Everyday checking", "2026-10-0"], screenshot=f"07-confirm-{purpose}"
                ),
            )
        )
        qtbot.mouseClick(review.batch.preview_button, Qt.LeftButton)
        modals.finish()
        qtbot.waitUntil(lambda: not review.review_pending, timeout=15000)
        ready(qtbot, window)
        assert "Saved 1 transaction changes" in review.operation_status.text()
    assert_books(workspace.profile_path, entries=2, pending=1)
    artifacts.capture("08-two-reviewed-one-pending", window)

    # Evidence opens from the actual review button and remains source-only.
    def inspect_evidence(dialog):
        assert dialog.rows_model.rowCount() == 3
        assert dialog.rows_model.data(dialog.rows_model.index(0, 4)) == "Coffee"
        assert "row" in str(dialog.rows_model.data(dialog.rows_model.index(0, 7))).lower()
        artifacts.capture("09-source-evidence", dialog)
        close_dialog(qtbot, dialog)

    modals.arm((EvidencePreview, inspect_evidence))
    qtbot.mouseClick(review.preview_source_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not review.review_pending, timeout=15000)
    assert_books(workspace.profile_path, entries=2, pending=1)

    qtbot.mouseClick(window.document_spending_button, Qt.LeftButton)
    reports = window._reports_view
    qtbot.waitUntil(lambda: not reports.reports_pending, timeout=15000)
    assert reports.start.date().toPython() == date(2026, 10, 1)
    assert reports.end.date().toPython() == date(2026, 10, 4)
    assert "$4.00" in reports.total.text()
    assert "All profile accounts" in window.report_context.text()
    assert "1" in reports.qualification.text() and "pending" in reports.qualification.text()
    artifacts.capture("10-reviewed-spending-with-pending-limit", window)
    qtbot.mouseClick(reports.end.lineEdit(), Qt.LeftButton)
    for _ in range(20):
        if reports.end.currentSection() == QDateTimeEdit.DaySection:
            break
        qtbot.keyClick(reports.end, Qt.Key_Right)
    assert reports.end.currentSection() == QDateTimeEdit.DaySection
    for _ in range(11):
        qtbot.keyClick(reports.end, Qt.Key_Up)
    qtbot.waitUntil(lambda: not reports.reports_pending, timeout=15000)
    assert reports.end.date().toPython() == date(2026, 10, 15)
    artifacts.capture("10-edited-report-dates-retained-for-correction", window)
    click_table_text(qtbot, reports.table, "Food")

    def open_correction(dialog):
        wait_for_jobs(dialog)
        assert dialog.model.rowCount() == 1
        assert "Coffee" in dialog.model.data(dialog.model.index(0, 1))
        assert "Everyday checking" in dialog.source.currentText()
        artifacts.capture("11-inspect-exact-reviewed-entry", dialog)
        qtbot.mouseClick(dialog.review_source_button, Qt.LeftButton)

    modals.arm((ReviewedEntryDrilldown, open_correction))
    qtbot.mouseClick(reports.inspect_button, Qt.LeftButton)
    modals.finish()
    review = review_ready(qtbot, window)
    assert review.navigation.status_filter.currentData() == "all"
    assert review.navigation.current().description == "Coffee"
    assert not (review.operation_status.isVisible() and "Income posted" in review.operation_status.text())
    choose_combo(qtbot, review.purpose, "keep_saved_type")
    choose_combo(qtbot, review.category, category_ids["Travel"])
    enter_text(qtbot, review.reason, "Correct Food to Travel while retaining purpose")
    assert review.purpose.currentData() == "keep_saved_type"
    qtbot.mouseClick(review.batch.stage_button, Qt.LeftButton)
    correction = dict(review.batch.staged)
    modals.arm((QDialog, confirm_staged(["Food", "Travel", "$0.00", "saved date preserved"], accept=False)))
    qtbot.mouseClick(review.batch.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(review)
    assert review.batch.staged == correction
    assert review.reason.text() == "Correct Food to Travel while retaining purpose"
    assert review.category.currentData() == category_ids["Travel"]
    assert_books(workspace.profile_path, entries=2, pending=1)
    artifacts.capture("12-cancelled-correction-retains-draft", window)
    modals.arm(
        (
            QDialog,
            confirm_staged(
                ["Food", "Travel", "$0.00", "saved date preserved"], screenshot="12-confirm-category-correction"
            ),
        )
    )
    qtbot.mouseClick(review.batch.preview_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not review.review_pending, timeout=15000)
    ready(qtbot, window)
    assert_books(workspace.profile_path, entries=4, corrections=1, pending=1)
    qtbot.mouseClick(window.back_to_report_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not reports.reports_pending, timeout=15000)
    assert reports.tabs.currentIndex() == 0
    assert reports.start.date().toPython() == date(2026, 10, 1)
    assert reports.end.date().toPython() == date(2026, 10, 15)
    assert "$4.00" in reports.total.text()
    totals = {row.category_id: row.amount_minor for row in reports.model.rows}
    assert totals[category_ids["Food"]] == 0 and totals[category_ids["Travel"]] == 400
    artifacts.capture("12-corrected-spending-retains-report-dates", window)
    qtbot.mouseClick(reports.tabs.tabBar(), Qt.LeftButton, pos=reports.tabs.tabBar().tabRect(3).center())
    qtbot.waitUntil(lambda: not reports.reports_pending, timeout=15000)
    assert "$10.00" in reports.total.text()
    artifacts.capture("13-income-retained-after-expense-correction", window)

    recovered = tmp_path / "Recovered-original.csv"
    modals.arm(
        (QFileDialog, lambda dialog: select_file(qtbot, dialog, recovered)),
        (QDialog, lambda dialog: close_dialog(qtbot, dialog)),
    )
    click_menu(qtbot, window, "Profile", "Save selected source original")
    modals.finish()
    ready(qtbot, window)
    assert recovered.read_bytes() == SOURCE
    backup = tmp_path / "reviewed-backup.dbb"
    modals.arm(
        (QFileDialog, lambda dialog: select_file(qtbot, dialog, backup)),
        (QDialog, lambda dialog: close_dialog(qtbot, dialog)),
    )
    click_menu(qtbot, window, "Profile", "Back up current profile")
    modals.finish()
    ready(qtbot, window)
    assert backup.is_file()
    restored = tmp_path / "Restored-review.db"
    modals.arm(
        (QFileDialog, lambda dialog: select_file(qtbot, dialog, backup)),
        (QFileDialog, lambda dialog: select_file(qtbot, dialog, restored)),
    )
    click_menu(qtbot, window, "Profile", "Restore backup as new profile")
    modals.finish()
    ready(qtbot, window)
    assert window.workspace.profile_path == restored
    assert_books(restored, entries=4, corrections=1, pending=1)
    with ProfileStore.open(restored, read_only=True) as store:
        assert store.load_import(source_id).evidence == original_evidence
        assert store.load_import(source_id).source == SOURCE
    artifacts.capture("14-restored-profile-keeps-source-and-review", window)
    service = window.profile_jobs.service
    window.close()
    qtbot.waitUntil(lambda: not service._thread.is_alive(), timeout=15000)
    reopened = WorkspaceWindow(
        Workspace.open(
            restored,
            workspace.catalog_cache.root,
            trusted_keys=workspace.catalog_cache.trusted_keys,
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        )
    )
    qtbot.addWidget(reopened, before_close_func=lambda widget: prepare_close(qtbot, widget))
    reopened.resize(*size)
    reopened.show()
    ready(qtbot, reopened)
    assert reopened.sources.model().rowCount() == 1 and "Review 1 row" in document_text(reopened)
    assert_books(restored, entries=4, corrections=1, pending=1)
    artifacts.capture("15-reopened-restored-profile", reopened)
    close_journey(qtbot, reopened, artifacts)


def test_refused_import_can_retry_without_losing_source_or_creating_entries(
    qtbot, qapp, empty_workspace, tmp_path, journey_artifacts
):
    workspace, valid_source = empty_workspace
    unsupported = tmp_path / "Unsupported-layout.csv"
    unsupported.write_bytes(b"Unsupported,Columns\nsynthetic,example\n")
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    modals = ModalSteps(qtbot)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda widget: prepare_close(qtbot, widget))
    window.resize(1050, 700)
    window.show()
    ready(qtbot, window)

    def acknowledge_refusal(dialog):
        assert dialog.windowTitle() == "Import failed"
        assert "does not match an installed statement format" in dialog.text()
        assert "try again" in dialog.text()
        assert "Details: catalog_no_match" in dialog.text()
        artifacts.capture("01-refused-import-explains-recovery", dialog)
        qtbot.mouseClick(dialog.button(QMessageBox.Ok), Qt.LeftButton)

    modals.arm(
        (QFileDialog, lambda dialog: select_file(qtbot, dialog, unsupported)),
        (GettingStarted, lambda dialog: accept_first_import(qtbot, dialog, artifacts)),
        (QMessageBox, acknowledge_refusal),
    )
    qtbot.mouseClick(window.import_button, Qt.LeftButton)
    modals.finish()
    ready(qtbot, window)
    assert window.sources.model().rowCount() == 0 and window.import_button.isEnabled()
    assert window.install_catalog_button.isEnabled()
    assert window.add_financial_account_action.isEnabled()
    assert "no new source saved" in window.status.text()
    assert unsupported.read_bytes() == b"Unsupported,Columns\nsynthetic,example\n"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.source_ids() == ()
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    artifacts.capture("02-refused-import-ready-to-retry", window)

    for attempt in range(2):
        if attempt:
            # A separately downloaded intake copy of the exact saved original.
            assert not valid_source.exists()
            valid_source.write_bytes(SOURCE)
        steps = [(QFileDialog, lambda dialog: select_file(qtbot, dialog, valid_source))]
        if attempt == 0:
            steps.append((ImportAccountReview, lambda dialog: confirm_new_import(qtbot, dialog)))
        modals.arm(*steps)
        qtbot.mouseClick(window.import_button, Qt.LeftButton)
        modals.finish()
        if attempt == 0:
            qtbot.waitUntil(
                lambda: window.import_worker is None or window.progress is not None and window.progress.isVisible()
            )
            if window.import_worker is not None:
                artifacts.capture("03-importing-source-with-cancel-action", window.progress, settle=False)
        qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
        ready(qtbot, window)
        assert window.sources.model().rowCount() == 1
        assert_books(workspace.profile_path, entries=0)
    assert "already saved" in window.status.text()
    assert not valid_source.exists()
    assert [filesystem_path(path).read_bytes() for path in workspace.managed_originals_path().rglob("*.csv")] == [
        SOURCE
    ]
    artifacts.capture("04-exact-retry-keeps-one-source-pending", window)
    close_journey(qtbot, window, artifacts)


def test_cancel_in_flight_import_restores_recovery_actions(
    qtbot, qapp, empty_workspace, journey_artifacts, monkeypatch
):
    from PySide6.QtWidgets import QPushButton

    workspace, source = empty_workspace
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    original_import = workspace.import_file
    started, release = Event(), Event()

    def pause_before_decoding(path, *, service, cancelled, review_import=None, expected_originals_root=None):
        # Hold only the pre-decoder test boundary; the real importer receives
        # the actual worker cancellation flag and performs its normal refusal.
        started.set()
        while not cancelled() and not release.wait(0.01):
            pass
        return original_import(
            path,
            service=service,
            cancelled=cancelled,
            review_import=review_import,
            expected_originals_root=expected_originals_root,
        )

    monkeypatch.setattr(workspace, "import_file", pause_before_decoding)
    modals = ModalSteps(qtbot)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window, before_close_func=lambda widget: prepare_close(qtbot, widget))
    window.resize(1050, 700)
    window.show()
    ready(qtbot, window)
    try:
        modals.arm(
            (QFileDialog, lambda dialog: select_file(qtbot, dialog, source)),
            (GettingStarted, lambda dialog: accept_first_import(qtbot, dialog, artifacts)),
        )
        qtbot.mouseClick(window.import_button, Qt.LeftButton)
        modals.finish()
        qtbot.waitUntil(started.is_set, timeout=15000)
        assert not window.install_catalog_button.isEnabled()
        artifacts.capture("01-in-flight-import-with-cancel", window.progress)
        cancel = next(button for button in window.progress.findChildren(QPushButton) if "Cancel" in button.text())
        qtbot.mouseClick(cancel, Qt.LeftButton)
        qtbot.waitUntil(lambda: window.import_worker is None, timeout=15000)
        ready(qtbot, window)
        assert "cancelled" in window.status.text()
        assert window.install_catalog_button.isEnabled()
        assert window.add_financial_account_action.isEnabled()
        assert window.import_button.isEnabled()
        assert source.read_bytes() == SOURCE
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert store.source_ids() == ()
            assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
        artifacts.capture("02-cancelled-import-recovery-actions-restored", window)
        release.set()
        modals.arm(
            (QFileDialog, lambda dialog: select_file(qtbot, dialog, source)),
            (ImportAccountReview, lambda dialog: confirm_new_import(qtbot, dialog)),
        )
        qtbot.mouseClick(window.import_button, Qt.LeftButton)
        modals.finish()
        qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
        ready(qtbot, window)
        assert window.sources.model().rowCount() == 1
        assert_books(workspace.profile_path, entries=0)
        assert not source.exists()
        source.write_bytes(SOURCE)
        modals.arm((QFileDialog, lambda dialog: select_file(qtbot, dialog, source)))
        qtbot.mouseClick(window.import_button, Qt.LeftButton)
        modals.finish()
        qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
        ready(qtbot, window)
        assert "already saved" in window.status.text()
        assert window.sources.model().rowCount() == 1 and not source.exists()
        assert [filesystem_path(path).read_bytes() for path in workspace.managed_originals_path().rglob("*.csv")] == [
            SOURCE
        ]
        assert_books(workspace.profile_path, entries=0)
        artifacts.capture("03-restarted-import-and-exact-duplicate", window)
        close_journey(qtbot, window, artifacts)
    finally:
        release.set()
