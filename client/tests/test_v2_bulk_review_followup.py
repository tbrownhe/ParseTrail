"""Compatible work queues, atomic occurrence decisions and committed refreshes."""

from threading import Event

import pytest
from parsetrail.core.v2_ordinary_batch import OrdinaryCategorySelection
from parsetrail.core.v2_profile_review import ProfileReviewGroup
from parsetrail.core.v2_profile_store import FinancialAccount, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.gui.v2_document_browser import DocumentInventoryWorker, profile_revision
from parsetrail.gui.v2_form_state import READY_FILL, REQUIRED_FILL, SELECTION_FILL, SELECTION_TEXT, STAGED_FILL
from parsetrail.gui.v2_global_review import V2GlobalReview
from parsetrail.gui.v2_source_overlap_review import V2SourceOverlapReview
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit, QWidget

from .qt_journey_helpers import JourneyArtifacts, ModalSteps, close_dialog, enter_text
from .test_v2_document_browser import wait_for_inventory
from .test_v2_ordinary_review_async import DEFINITION
from .test_v2_workspace_window import _workspace
from .v2_institution_helpers import add_test_financial_account
from .v2_job_wait import wait_for_jobs


def followup_workspace(tmp_path, *, repeats=False):
    workspace = _workspace(tmp_path)
    rows = (
        (
            "Checking A",
            "cash:a",
            "Everyday checking",
            (("10/01", "Harbor Cafe", -400), ("10/02", "Overdraft", -1500), ("10/03", "Harbor Cafe", 200)),
        ),
        (
            "Checking B",
            "cash:b",
            "Reserve checking",
            (("10/10", "Harbor Cafe", -500), ("10/03", "Overdraft", 1500), ("10/11", "Harbor Cafe", -600)),
        ),
    )
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:food", "Food", "expense")
        for identity, account_id, name, movements in rows:
            add_test_financial_account(store, FinancialAccount(account_id, name, "asset", "synthetic"))
            content = "Date,Account,Description,Amount,ReportedBalance\n"
            for day, description, minor in movements:
                content += f"{day}/2026,{identity},{description},{'-' if minor < 0 else ''}${abs(minor) // 100}.{abs(minor) % 100:02},$1000.00\n"
            raw = content.encode()
            evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
            store.import_source(raw, DEFINITION, evidence, suffix=".csv")
            store.bind_source_account(evidence.source_sha256, identity, "opaque", account_id)
        if repeats:
            for variant in ("original", "export"):
                content = "Date,Account,Description,Amount,ReportedBalance\n"
                for number, minor in enumerate((1100, 1200, 1300), 20):
                    content += (
                        f"10/{number}/2026,Checking A,Possible repeat {variant} {number},-${minor // 100}.00,$1000.00\n"
                    )
                raw = content.encode()
                evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
                store.import_source(raw, DEFINITION, evidence, suffix=".csv")
                store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash:a")
    return workspace


def select_all(view):
    for index in range(view.model.rowCount()):
        view.table.selectionModel().select(
            view.model.index(index, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows
        )


def stage_cafe(view):
    view.search.setText("Harbor Cafe")
    select_all(view)
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view._stage()


def accept_dialog(dialog):
    dialog.deleteLater()
    return QDialog.Accepted


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_new_category_is_available_before_full_refresh_and_filters_precede_tabs(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    from parsetrail.gui.v2_categories import V2CategoryDialog

    workspace = followup_workspace(tmp_path)
    view = V2GlobalReview(workspace)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    stage_cafe(view)
    staged = dict(view.staged)
    selected = {item.row_id for item in view.selected_items()}
    entered, release = Event(), Event()
    original = V2ProfileStore.profile_review_snapshot

    def held(store, *args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(store, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "profile_review_snapshot", held)
    modals = ModalSteps(qtbot)

    def add(dialog):
        wait_for_jobs(dialog)
        assert dialog.add_kind.currentData() == "expense" and dialog.add_panel.isVisible()
        enter_text(qtbot, dialog.add_name, "Campus meals")
        qtbot.mouseClick(dialog.add_button, Qt.LeftButton)
        close_dialog(qtbot, dialog)

    modals.arm((V2CategoryDialog, add))
    try:
        qtbot.mouseClick(view.categories_button, Qt.LeftButton)
        modals.finish()
        qtbot.waitUntil(entered.is_set)
        assert "Campus meals" in view.category.currentText()
        created = view.category.currentData()
        assert created is not None
        assert view.staged == staged and {item.row_id for item in view.selected_items()} == selected
        assert view.purpose.currentData() == "expense" and not view.stage_button.isEnabled()
        view.date_toggle.setChecked(True)
        qapp.processEvents()
        assert view.search.geometry().bottom() < view.extra_filters.geometry().top()
        assert view.extra_filters.geometry().bottom() < view.queue_tabs.geometry().top()
        assert view.queue_tabs.geometry().bottom() < view.table.geometry().top()
        JourneyArtifacts(journey_artifacts, qapp, size).capture("new-category-before-refresh-and-filter-order", view)
    finally:
        release.set()
    wait_for_jobs(view)
    assert view.category.currentData() == created and view.staged == staged
    modals.arm((V2CategoryDialog, lambda dialog: close_dialog(qtbot, dialog)))
    qtbot.mouseClick(view.categories_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert view.category.currentData() == created and view.staged == staged
    assert view.shutdown()


@pytest.mark.parametrize("repeat_state", ["none", "pending", "reviewed"])
def test_global_repeat_action_remains_available_for_history_without_implying_a_block(
    qtbot, tmp_path, monkeypatch, repeat_state
):
    from parsetrail.core.v2_source_overlap_batch import SourceOverlapSelection

    workspace = followup_workspace(tmp_path, repeats=repeat_state != "none")
    if repeat_state == "reviewed":
        with V2ProfileStore.open(workspace.profile_path) as store:
            inventory = store.source_overlap_inventory()
            preview = store.preview_source_overlap_batch(
                tuple(
                    SourceOverlapSelection(pair.left.row_id, pair.right.row_id, "distinct")
                    for pair in inventory.candidates
                ),
                reason="Separate purchases checked against their source evidence",
                expected_basis_sha256=inventory.basis_sha256,
                expected_profile_sha256=inventory.profile_sha256,
            )
            store.post_source_overlap_batch(preview)
    view = V2GlobalReview(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    pending = repeat_state == "pending"
    view.search.setText("Possible repeat" if pending else "Harbor Cafe")
    if pending:
        view.queue_tabs.setCurrentIndex(view._queue_keys.index("attention"))
    view.table.selectionModel().select(view.model.index(0, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
    assert len(view.selected_items()) == 1
    selected = view.selected_items()[0]
    assert view.repeat_button.isVisible() and view.repeat_button.isEnabled()
    assert view.repeat_button.property("formState") == ("ready" if pending else "neutral")
    opened = []

    def inspect(dialog):
        opened.append(dialog)
        wait_for_jobs(dialog)
        assert dialog.search.text() == view.search.text()
        assert dialog.focus_row_id == (selected.row_id if pending else None)
        assert dialog.focus_requires_review == pending
        assert "required comparison" not in dialog.summary.text()
        if repeat_state == "reviewed":
            dialog.search.clear()
            dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("reviewed"))
            assert dialog.table.rowCount() == 3
            assert not dialog.reason.text() and dialog.decision.currentData() is None
        dialog.reject()
        dialog.deleteLater()
        return QDialog.Rejected

    monkeypatch.setattr("parsetrail.gui.v2_global_review.exec_disposable", inspect)
    view.repeat_button.click()
    assert len(opened) == 1
    assert view.shutdown()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_compatible_tabs_keep_one_set_with_readable_selection_and_required_choices(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace = followup_workspace(tmp_path)
    view = V2GlobalReview(workspace)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    view.search.setText("Harbor Cafe")
    select_all(view)
    assert len(view.selected_items()) == 3
    assert view.purpose.findData("expense") >= 0 and view.purpose.findData("income") == -1
    assert view.purpose.property("formState") == view.category.property("formState") == "required"
    for group in (QPalette.Active, QPalette.Inactive):
        assert view.table.palette().color(group, QPalette.Highlight).name() == SELECTION_FILL.lower()
        assert view.table.palette().color(group, QPalette.HighlightedText).name() == SELECTION_TEXT.lower()
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    assert view.purpose.property("formState") == view.category.property("formState") == "ready"
    assert view.stage_button.property("formState") == "ready"
    view._stage()
    assert len(view.staged) == 3
    staged = dict(view.staged)
    assert view.model.data(view.model.index(0, 0), Qt.BackgroundRole).name() == STAGED_FILL.lower()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("compatible-cafe-outlays-staged", view)
    view.queue_tabs.setCurrentIndex(view._queue_keys.index("receipts"))
    assert view.model.rowCount() == 1 and "3 hidden" in view.summary.text()
    select_all(view)
    assert view.purpose.findData("expense_refund") >= 0 and view.purpose.findData("expense") == -1
    view.queue_tabs.setCurrentIndex(view._queue_keys.index("outlays"))
    assert len(view.selected_items()) == 3 and view.staged == staged
    # Returning to staged rows displays the saved local proposal in the table;
    # the neutral editor requires an explicit new choice before replacing it.
    assert all(choice.category_id == "expense:food" for choice in view.staged.values())
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert not view.stage_button.isEnabled()
    view._clear()
    view.search.setText("Overdraft")
    select_all(view)
    view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
    assert view.category.property("formState") == "neutral"
    view._stage()
    view.queue_tabs.setCurrentIndex(view._queue_keys.index("receipts"))
    select_all(view)
    view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
    view._stage()
    assert len(view.staged) == 2 and "1 hidden" in view.summary.text()
    artifacts.capture("both-transfer-directions-in-one-set", view)
    view._clear()
    assert view.shutdown()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_repeat_select_all_common_reason_cancel_then_one_atomic_confirmation(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace = followup_workspace(tmp_path, repeats=True)
    owner = QWidget()
    owner.workspace = workspace
    qtbot.addWidget(owner)
    dialog = V2SourceOverlapReview(workspace.profile_path, owner)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog.table.rowCount() == 3
    dialog.select_all.click()
    assert len(dialog.selected_pairs()) == 3
    assert dialog.decision.property("formState") == dialog.reason_choices.property("formState") == "required"
    assert dialog.table.item(0, 0).background().color().name() == REQUIRED_FILL.lower()
    dialog.decision.setCurrentIndex(dialog.decision.findData("distinct"))
    dialog.reason_choices.setCurrentText("Separate purchases")
    assert dialog.save_button.isEnabled() and dialog.save_button.property("formState") == "ready"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("three-repeat-decisions-one-common-reason", dialog)
    assert dialog.save_button.isEnabled(), (
        dialog.decision.currentData(),
        dialog.reason.text(),
        dialog.jobs.pending,
        len(dialog.selected_pairs()),
    )
    modals = ModalSteps(qtbot)

    def inspect(preview, accept):
        text = preview.findChild(QPlainTextEdit).toPlainText()
        assert "Separate purchases" in text and text.count("Decision:") == 3
        artifacts.capture("exact-repeat-set-preview", preview)
        buttons = preview.findChild(QDialogButtonBox)
        button = (
            next(item for item in buttons.buttons() if item.text() == "Confirm selected decisions")
            if accept
            else buttons.button(QDialogButtonBox.Cancel)
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, lambda preview: inspect(preview, False)))
    dialog.save_button.click()
    qtbot.waitUntil(lambda: not modals.steps or not dialog.jobs.pending, timeout=10000)
    assert not modals.steps, (dialog.status.text(), dialog.status.toolTip())
    modals.finish()
    wait_for_jobs(dialog)
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone()[0] == 0
    modals.arm((QDialog, lambda preview: inspect(preview, True)))
    dialog.save_button.click()
    modals.finish()
    wait_for_jobs(dialog)
    assert dialog.saved_changes and dialog.table.rowCount() == 0
    assert dialog.summary.text() == "3 candidate pair(s) in profile inventory."
    assert dialog.selected_count.text() == "0 selected · 0 shown"
    assert "No journal entries changed" in dialog.status.text()
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("reviewed"))
    assert dialog.table.rowCount() == 3
    assert dialog.table.item(0, 0).background().color().name() == READY_FILL.lower()
    assert not dialog.reason.text()
    artifacts.capture("reviewed-repeat-decisions-green", dialog)
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone()[0] == 3
        assert not store._active_journal_entries()
    dialog.reject()


def test_committed_rows_leave_pending_while_the_verified_refresh_is_delayed(qtbot, tmp_path, monkeypatch):
    workspace = followup_workspace(tmp_path)
    view = V2GlobalReview(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    stage_cafe(view)
    committed_ids = frozenset(view.staged)
    entered, release = Event(), Event()
    original = V2ProfileStore.profile_review_snapshot
    reads = []

    def delayed(store, *args, **kwargs):
        result = original(store, *args, **kwargs)
        reads.append(result.basis_sha256)
        entered.set()
        assert release.wait(10)
        return result

    monkeypatch.setattr(V2ProfileStore, "profile_review_snapshot", delayed)
    monkeypatch.setattr("parsetrail.gui.v2_global_review.exec_disposable", accept_dialog)
    try:
        view._preview()
        qtbot.waitUntil(entered.is_set, timeout=10000)
        assert view._saved_rows == committed_ids
        assert not committed_ids & {item.row_id for item in view._visible_items()}
        assert "Saved 3" in view.status.text() and "Updating" in view.status.text()
        assert not view.stage_button.isEnabled() and not view.preview_button.isEnabled()
    finally:
        release.set()
    wait_for_jobs(view)
    assert len(reads) == 1 and not view._saved_rows
    assert all(item.row.entry_key is not None for item in view.snapshot.rows if item.row_id in committed_ids)
    assert view.shutdown()


def test_precommit_snapshot_cannot_render_after_an_external_commit(qtbot, tmp_path, monkeypatch):
    workspace = followup_workspace(tmp_path)
    view = V2GlobalReview(workspace)
    qtbot.addWidget(view)
    wait_for_jobs(view)
    old_basis = view.snapshot.basis_sha256
    target = next(
        item for item in view.snapshot.rows if item.description == "Harbor Cafe" and item.amount_minor == -400
    )
    entered = Event()
    original_snapshot = V2ProfileStore.profile_review_snapshot
    original_delivery = view._completed
    reads, rendered, held = [], [], []

    def snapshot(store, *args, **kwargs):
        result = original_snapshot(store, *args, **kwargs)
        reads.append(result.basis_sha256)
        return result

    def delayed_delivery(key, result):
        if isinstance(key, tuple) and key[0] == "snapshot" and not held:
            # The service has ended its read transaction. Delay only GUI delivery
            # so an outside connection can really commit before this renders.
            held.append((key, result))
            entered.set()
            return
        original_delivery(key, result)

    monkeypatch.setattr(V2ProfileStore, "profile_review_snapshot", snapshot)
    view.jobs.completed.disconnect(view._completed)
    view.jobs.completed.connect(delayed_delivery)
    view.model.modelReset.connect(lambda: rendered.append(view.snapshot.basis_sha256))
    view.refresh()
    qtbot.waitUntil(entered.is_set)
    with V2ProfileStore.open(workspace.profile_path) as store:
        group = ProfileReviewGroup(
            target.source_sha256,
            target.kind,
            (OrdinaryCategorySelection(target.row_id, "expense:food", "expense"),),
        )
        preview = store.preview_profile_review_batch(
            (group,),
            reason="External confirmed review",
            expected_basis_sha256=old_basis,
            expected_profile_sha256=view.snapshot.profile_sha256,
            preferences=workspace.preferences(),
        )
        store.post_profile_review_batch(preview)
    original_delivery(*held[0])
    wait_for_jobs(view)
    assert len(reads) == 2 and reads[0] == old_basis and reads[1] != old_basis
    assert rendered and old_basis not in rendered
    assert target.row_id not in {item.row_id for item in view._visible_items()}
    assert view.shutdown()


def test_late_inventory_cannot_regress_revision_or_restart_a_current_queue_read(qtbot, tmp_path, monkeypatch):
    workspace = followup_workspace(tmp_path)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    wait_for_jobs(view)
    entered = Event()
    original_inventory = DocumentInventoryWorker._completed
    original_snapshot = V2ProfileStore.profile_review_snapshot
    starts, reads, held = [], [], []

    def inventory(worker, key, result):
        starts.append(worker.revision)
        if len(starts) == 1:
            # Hold immutable delivery data on the GUI thread, leaving the one
            # service connection free for the competing refresh command.
            held.append((worker, key, result))
            entered.set()
            return
        original_inventory(worker, key, result)

    def snapshot(store, *args, **kwargs):
        result = original_snapshot(store, *args, **kwargs)
        reads.append(result.basis_sha256)
        return result

    monkeypatch.setattr(DocumentInventoryWorker, "_completed", inventory)
    monkeypatch.setattr(V2ProfileStore, "profile_review_snapshot", snapshot)
    window.refresh()
    qtbot.waitUntil(entered.is_set)
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:later", "External category", "expense")
    view.refresh()
    wait_for_jobs(view)
    assert any(category.id == "expense:later" for category in view.snapshot.categories)
    original_inventory(*held[0])
    wait_for_inventory(window)
    wait_for_jobs(view)
    assert len(starts) == 2 and len(reads) == 1
    assert window._inventory_revision == profile_revision(workspace.profile_path)
    assert window.close()
