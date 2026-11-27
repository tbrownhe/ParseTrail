"""Shared ownership, source proof and saved acknowledgments across account forms."""

from datetime import date
from threading import Event

from parsetrail.core.source_evidence import ObservationEvidence, SourceEvidence
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_account_anchors import V2AccountAnchors
from parsetrail.gui.v2_categories import V2CategoryDialog
from parsetrail.gui.v2_profile_jobs import ProfileJobs
from PySide6.QtCore import QCoreApplication, QEvent, Qt, QThread
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from shiboken6 import isValid

from . import test_v2_source_values as source_fixtures
from .test_v2_reporting_service_integration import _fresh_profile
from .v2_job_wait import wait_for_jobs


def test_source_anchor_and_category_reads_reuse_admitted_connection(qtbot, tmp_path, monkeypatch):
    profile = tmp_path / "source.db"
    source_fixtures.setup(profile, source_fixtures.samples.__wrapped__())
    owner = QWidget()
    qtbot.addWidget(owner)
    jobs = ProfileJobs(owner, profile, preferences_path=tmp_path / "explicit-preferences.json")
    qtbot.waitUntil(jobs.service.ready.done)
    jobs.service.ready.result()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("ordinary account form reopened a store or reconstructed full evidence")

    monkeypatch.setattr(V2ProfileStore, "open", forbidden)
    for method in ("load_import", "_iter_verified_imports", "_verified_saved_import"):
        monkeypatch.setattr(V2ProfileStore, method, forbidden)
    for model in (SourceEvidence, ObservationEvidence):
        for method in ("__init__", "model_validate", "model_validate_json"):
            monkeypatch.setattr(model, method, forbidden)
    anchors = V2AccountAnchors(profile, "target", owner, initial_tab="source_values")
    categories = V2CategoryDialog(profile, owner)
    try:
        wait_for_jobs(anchors)
        wait_for_jobs(categories)
        assert anchors.snapshot is not None, anchors.status.toolTip()
        assert anchors.snapshot.source_value_candidates[0].proof is not None
        assert categories._readable
        assert anchors.jobs.service is categories.jobs.service is jobs.service
    finally:
        anchors.close()
        categories.close()
        jobs.close()


def test_saved_manual_value_ack_survives_failed_refresh_and_reopen(qtbot, tmp_path, monkeypatch):
    profile, preferences = _fresh_profile(tmp_path)
    anchors = V2AccountAnchors(profile, "cash", preferences_path=preferences)
    qtbot.addWidget(anchors)
    wait_for_jobs(anchors)
    original_write = V2ProfileStore.record_reviewed_dated_value
    original_read = V2ProfileStore.account_anchor_snapshot
    written = Event()

    def save(store, *args, **kwargs):
        result = original_write(store, *args, **kwargs)
        written.set()
        return result

    def read(store, *args, **kwargs):
        if written.is_set():
            raise ValueError("synthetic refresh refusal after a confirmed save")
        return original_read(store, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "record_reviewed_dated_value", save)
    monkeypatch.setattr(V2ProfileStore, "account_anchor_snapshot", read)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    anchors.value_amount.setText("0.00")
    anchors.value_date.setText("2026-11-01")
    anchors.value_reference.setText("Synthetic independent endpoint")
    anchors.value_reason.setText("Reviewed explicit zero; books remain unknown")
    anchors.value_ack.setChecked(True)
    anchors.value_save.click()
    wait_for_jobs(anchors)
    assert written.is_set()
    assert "action is recorded" in anchors.status.text() and "unavailable" in anchors.status.text()
    assert anchors.snapshot is None and not anchors.value_save.isEnabled()
    service = anchors.jobs.service
    anchors.close()
    qtbot.waitUntil(lambda: not service._thread.is_alive(), timeout=5000)
    assert service._store is None
    monkeypatch.setattr(V2ProfileStore, "account_anchor_snapshot", original_read)
    reopened = V2AccountAnchors(profile, "cash", preferences_path=preferences)
    qtbot.addWidget(reopened)
    wait_for_jobs(reopened)
    assert reopened.snapshot.latest_dated_value.amount_minor == 0
    assert reopened.snapshot.position_debit_minor is None
    reopened.close()
    with V2ProfileStore.open(profile, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_category_saved_list_survives_failed_budget_read(qtbot, tmp_path, monkeypatch):
    profile, preferences = _fresh_profile(tmp_path)
    dialog = V2CategoryDialog(profile, preferences_path=preferences)
    qtbot.addWidget(dialog)
    wait_for_jobs(dialog)
    original_add = V2ProfileStore.add_category_account
    original_targets = V2ProfileStore.category_budget_targets
    saved = Event()

    def add(store, *args, **kwargs):
        result = original_add(store, *args, **kwargs)
        saved.set()
        return result

    def targets(store, *args, **kwargs):
        if saved.is_set():
            raise ValueError("synthetic failed budget refresh")
        return original_targets(store, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "add_category_account", add)
    monkeypatch.setattr(V2ProfileStore, "category_budget_targets", targets)
    dialog.begin_add()
    dialog.add_name.setText("Campus meals")
    dialog.add_button.click()
    wait_for_jobs(dialog)
    assert saved.is_set() and dialog._readable
    assert "Campus meals" in dialog.categories.currentItem().text()
    assert any(category.name == "Campus meals" for category in dialog._category_accounts)
    assert "Category added" in dialog.status.text() and "could not refresh" in dialog.status.text()
    assert not dialog.budget_save.isEnabled()
    dialog.close()


def test_native_anchor_and_category_views_preserve_scope_and_sort(qtbot, tmp_path, journey_artifacts):
    profile, preferences = _fresh_profile(tmp_path)
    with V2ProfileStore.open(profile) as store:
        for day, amount in ((date(2026, 10, 1), 10_000), (date(2026, 10, 2), 900)):
            snapshot = store.account_anchor_snapshot("cash")
            store.record_reviewed_dated_value(
                "cash",
                amount_minor=amount,
                value_date=day,
                tracking_scope="account_total",
                reference="Synthetic independent valuation with a long review reference for readable details",
                reason="Exact nonposting observation",
                expected_basis_sha256=snapshot.basis_sha256,
            )
    anchors = V2AccountAnchors(profile, "cash", preferences_path=preferences, initial_tab="values")
    categories = V2CategoryDialog(profile, preferences_path=preferences, selected_category_id="expense:food")
    qtbot.addWidget(anchors)
    qtbot.addWidget(categories)
    try:
        wait_for_jobs(anchors)
        wait_for_jobs(categories)
        anchors.value_history.sortItems(2, Qt.AscendingOrder)
        assert anchors.value_history.item(0, 2).text() == "$9.00"
        assert anchors.value_history.item(1, 2).text() == "$100.00"
        assert "unknown" in anchors.books.text()
        for view, sizes, label in (
            (anchors, ((1080, 790), (900, 700)), "anchors"),
            (categories, ((600, 570), (800, 700)), "categories"),
        ):
            view.show()
            for width, height in sizes:
                view.resize(width, height)
                QApplication.processEvents()
                assert view.grab().save(str(journey_artifacts / f"{label}-{width}.png"))
                if view is anchors:
                    scroll = view.tabs.currentWidget()
                    scroll.ensureWidgetVisible(view.value_history)
                    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
                    QApplication.processEvents()
                    assert view.value_history.viewport().height() >= 70
                    assert view.grab().save(str(journey_artifacts / f"{label}-history-{width}.png"))
        anchors.profile_path.setFocus()
        anchors.profile_path.selectAll()
        assert anchors.profile_path.selectedText() == str(profile)
    finally:
        anchors.close()
        categories.close()


def test_confirmed_anchor_close_preserves_save_and_gui_disposal(qtbot, tmp_path, monkeypatch):
    profile, preferences = _fresh_profile(tmp_path)
    anchors = V2AccountAnchors(profile, "cash", preferences_path=preferences)
    categories = V2CategoryDialog(profile, preferences_path=preferences)
    wait_for_jobs(anchors)
    wait_for_jobs(categories)
    service = anchors.jobs.service
    entered, release = Event(), Event()
    original = V2ProfileStore.record_reviewed_dated_value

    def delayed(store, *args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "record_reviewed_dated_value", delayed)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    destroyed_on = []
    anchors.destroyed.connect(lambda: destroyed_on.append(QThread.currentThread()), Qt.DirectConnection)
    try:
        anchors.show()
        anchors.value_amount.setText("0")
        anchors.value_date.setText("2026-11-01")
        anchors.value_reference.setText("Synthetic closing endpoint")
        anchors.value_reason.setText("Reviewed explicit zero")
        anchors.value_ack.setChecked(True)
        anchors.value_save.click()
        qtbot.waitUntil(entered.is_set)
        assert not anchors.close() and anchors.isVisible()
        release.set()
        qtbot.waitUntil(lambda: not anchors.jobs.pending and not anchors.isVisible())
        assert "action is recorded" in anchors._saved_notice
        categories.close()
        qtbot.waitUntil(lambda: not service._thread.is_alive())
        assert service._store is None
        anchors.deleteLater()
        categories.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(anchors) and destroyed_on == [QApplication.instance().thread()]
    finally:
        release.set()
        if isValid(anchors):
            anchors.close()
        if isValid(categories):
            categories.close()
    with V2ProfileStore.open(profile, read_only=True) as store:
        assert store.account_anchor_snapshot("cash").latest_dated_value.amount_minor == 0
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
