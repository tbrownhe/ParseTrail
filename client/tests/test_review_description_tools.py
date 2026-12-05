"""Clipboard targets, immutable options and truthful operation feedback."""

import threading

import pytest
from parsetrail.core.description_clustering import ClusterConfig
from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui import description_cluster_jobs as cluster_jobs
from parsetrail.gui import global_review as global_review_module
from parsetrail.gui.global_review import GlobalReview
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import finish_profile_jobs
from PySide6.QtCore import QCoreApplication, QEvent, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QDialogButtonBox, QSlider, QTableView
from shiboken6 import isValid

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_multirow_review import workspace_rows
from .test_workspace_window import DEFINITION, _workspace


@pytest.fixture
def opened_review(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(cluster_jobs, "_EXITING", False)
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    view.resize(1280, 800)
    view.show()
    wait_for_jobs(view)
    yield view
    cluster_jobs.finish_description_cluster_jobs()
    qtbot.waitUntil(view.shutdown, timeout=10000)
    view.close()
    view.deleteLater()
    finish_profile_jobs()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(view)


def test_copy_captures_full_clicked_text_before_refresh_and_preserves_selection(qtbot, qapp, journey_artifacts):
    owner = QDialog()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = QStandardItemModel(2, 1, table)
    original = "Synthetic booking " + "long reference " * 30
    model.setItem(0, 0, QStandardItem("Selected other row"))
    model.setItem(1, 0, QStandardItem(original))
    table.setModel(model)
    table.selectRow(0)
    owner.show()
    table.show()
    helper = install_original_navigation(
        table,
        owner,
        lambda i: OriginalRowRequest(str(i.row()), context=i.data()),
        descriptions_for_index=lambda i: (i.data(),),
    )
    point = table.visualRect(model.index(1, 0)).center()
    QTest.mousePress(table.viewport(), Qt.RightButton, pos=point)
    try:
        model.setData(model.index(1, 0), "Changed after press")
        helper.show_menu(point)
        action = next(a for a in helper._menu.actions() if a.text() == "Copy description")
        action.trigger()
        assert QApplication.clipboard().text() == original
        assert [i.row() for i in table.selectionModel().selectedRows()] == [0]
        helper._menu.close()
    finally:
        QTest.mouseRelease(table.viewport(), Qt.RightButton, pos=point)
    qtbot.wait(50)
    table.setCurrentIndex(model.index(0, 0))
    QTest.keyClick(table, Qt.Key_Menu)
    JourneyArtifacts(journey_artifacts, qapp, (900, 672)).capture("keyboard-copy-description-menu", helper._menu)
    next(a for a in helper._menu.actions() if a.text() == "Copy description").trigger()
    assert QApplication.clipboard().text() == "Selected other row"
    helper._menu.close()
    qtbot.wait(50)
    owner.close()
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(owner)


def test_blank_description_cannot_replace_clipboard(qtbot):
    owner = QDialog()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = QStandardItemModel(1, 1, table)
    model.setItem(0, 0, QStandardItem("Source transaction"))
    table.setModel(model)
    owner.show()
    table.show()
    helper = install_original_navigation(table, owner, lambda _i: None, descriptions_for_index=lambda _i: ("",))
    table.setCurrentIndex(model.index(0, 0))
    QApplication.clipboard().setText("Keep existing clipboard")
    QTest.keyClick(table, Qt.Key_Menu)
    action = next(a for a in helper._menu.actions() if a.text() == "Copy description")
    assert not action.isEnabled() and QApplication.clipboard().text() == "Keep existing clipboard"
    helper._menu.close()
    qtbot.wait(50)
    owner.close()
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(owner)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_matching_options_three_controls_remembered_and_selection_preserved(
    qapp, monkeypatch, opened_review, journey_artifacts, size
):
    view = opened_review
    view.resize(*size)
    index = view.model.index(0, 0)
    view.table.selectionModel().select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)
    selected = {item.row_id for item in view.selected_items()}
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)

    def options(dialog):
        sliders = dialog.findChildren(QSlider)
        checks = dialog.findChildren(QCheckBox)
        assert len(sliders) == 1 and len(checks) == 2
        assert sliders[0].maximum() == 6
        sliders[0].setValue(6)
        for control in checks:
            if "booking" in control.text():
                control.setChecked(False)
            else:
                control.setChecked(True)
        dialog.show()
        qapp.processEvents()
        artifacts.capture("matching-options-three-controls", dialog)
        assert dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).text() == "Apply options"
        return QDialog.Accepted

    monkeypatch.setattr(QDialog, "exec", options)
    view._matching_options()
    assert view._matching_preset == "very_broad" and not view._ignore_references and view._merchant_variants
    assert view._read_description_presentation() == (view._description_mode, "very_broad", False, True)
    assert {item.row_id for item in view.selected_items()} == selected


def test_grouping_activity_animates_until_worker_stops_and_cancellation_is_truthful(
    qtbot, qapp, monkeypatch, opened_review, journey_artifacts
):
    view = opened_review
    started, release = threading.Event(), threading.Event()
    configs = []

    def calculate(future, inputs, config, _cancellation):
        configs.append(config)
        started.set()
        try:
            assert release.wait(5)
            from parsetrail.core.description_clustering import cluster_descriptions

            future.set_result(cluster_descriptions(inputs, config, cancelled=None))
        except Exception as error:
            future.set_exception(error)

    monkeypatch.setattr(cluster_jobs, "_calculate", calculate)
    view.descriptions.setCurrentIndex(view.descriptions.findData("similar"))
    qtbot.waitUntil(started.is_set)
    assert type(configs[0]) is ClusterConfig
    assert "Preparing similar" in view.activity.label.text() and view.activity.bar.isVisible()
    height = view.activity.height()
    ticks = []
    timer = QTimer(view)
    timer.setInterval(10)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start()
    qtbot.waitUntil(lambda: len(ticks) >= 5)
    JourneyArtifacts(journey_artifacts, qapp, (1280, 800)).capture("grouping-working-indicator", view)
    try:
        view._grouping_action()
        assert "cancellation" in view.activity.label.text()
    finally:
        release.set()
    qtbot.waitUntil(lambda: not view.cluster_jobs.pending)
    timer.stop()
    assert not view.activity.bar.isVisible() and view.activity.height() == height
    assert view._cluster_result is None and view.model.rowCount() > 0


def test_loading_checking_and_saving_use_real_job_phases(opened_review):
    view = opened_review
    view._activity_phase = "Saving 2000 reviewed transactions…"
    view._update_activity()
    assert not view.activity.bar.isVisible()  # a label alone cannot invent work
    view.refresh()
    assert "Loading review data" in view.activity.label.text()
    wait_for_jobs(view)
    assert not view.activity.bar.isVisible()


def test_real_preview_save_and_followup_read_have_continuous_truthful_activity(
    qtbot, qapp, monkeypatch, opened_review, journey_artifacts
):
    view = opened_review
    index = view.model.index(0, 0)
    view.table.selectionModel().select(index, QItemSelectionModel.Select | QItemSelectionModel.Rows)
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view._stage()
    assert len(view.staged) == 1
    check_started, check_release = threading.Event(), threading.Event()
    save_started, save_release = threading.Event(), threading.Event()
    read_started, read_release = threading.Event(), threading.Event()
    original_preview = ProfileStore.preview_ordinary_changes
    original_post = ProfileStore.post_ordinary_changes
    original_read = ProfileStore.ordinary_change_snapshot
    previews = []
    show = view._show_preview
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1280, 800))

    def checking(store, *args, **kwargs):
        check_started.set()
        assert check_release.wait(5)
        return original_preview(store, *args, **kwargs)

    def posting(store, *args, **kwargs):
        save_started.set()
        assert save_release.wait(5)
        return original_post(store, *args, **kwargs)

    def reading(store, *args, **kwargs):
        read_started.set()
        assert read_release.wait(5)
        return original_read(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "preview_ordinary_changes", checking)
    monkeypatch.setattr(view, "_show_preview", previews.append)
    try:
        view._preview()
        qtbot.waitUntil(check_started.is_set)
        assert "Checking 1 staged" in view.activity.label.text() and view.activity.bar.isVisible()
        check_release.set()
        wait_for_jobs(view)
        assert len(previews) == 1 and len(view.staged) == 1
        monkeypatch.setattr(global_review_module, "confirm_changes", lambda *_args, **_kwargs: True)
        monkeypatch.setattr(ProfileStore, "post_ordinary_changes", posting)
        monkeypatch.setattr(ProfileStore, "ordinary_change_snapshot", reading)
        show(previews[0])
        qtbot.waitUntil(save_started.is_set)
        assert "Saving 1 reviewed" in view.activity.label.text() and view.activity.bar.isVisible()
        artifacts.capture("saving-reviewed-set-working", view)
        save_release.set()
        qtbot.waitUntil(read_started.is_set)
        assert "Saved. Updating remaining" in view.activity.label.text()
        assert not view.staged and view.activity.bar.isVisible()
        assert "no unsaved changes" in view.summary.text() and "not saved" not in view.summary.text()
        assert "Changes saved. Updating" in view.stage_status.text()
        artifacts.capture("saved-updating-remaining-working", view)
        read_release.set()
        wait_for_jobs(view)
        assert not view.activity.bar.isVisible() and not view.staged
        with ProfileStore.open(view.workspace.profile_path, read_only=True) as store:
            assert len(store._active_journal_entries()) == 1
            store.audit_profile()
    finally:
        check_release.set()
        save_release.set()
        read_release.set()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_airbnb_groups_preserve_original_variants_and_explicit_selection(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace = _workspace(tmp_path)
    descriptions = (
        "AIRBNB *HM1ABC2DEF3 415-800-5959 CA",
        "AIRBNB *TA9ABCDEF 415-800-5959 CA",
        "AIRBNB HMXYZABCDE 4158005959 CA",
        "AIRBNB HM1ABC2XYZ3 AIRBNB.COM CA 12345678",
    )
    raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        + "".join(f"10/0{i + 1}/2026,Checking A,{text},-$40.00,Unavailable\n" for i, text in enumerate(descriptions))
    ).encode()
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Synthetic travel checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        store.add_category_account("expense:travel", "Travel", "expense")
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    try:
        wait_for_jobs(view)
        view.table.selectionModel().select(
            view.model.index(0, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows
        )
        selected = {item.row_id for item in view.selected_items()}
        view.descriptions.setCurrentIndex(view.descriptions.findData("similar"))
        qtbot.waitUntil(lambda: view._cluster_result is not None, timeout=15000)
        qtbot.waitUntil(lambda: not view.cluster_jobs.pending)
        assert len(view._cluster_result.groups) == 1 and view.model.rowCount() == 1
        assert {item.row_id for item in view.selected_items()} == selected
        group = view.model.index(0, 0)
        assert set(view._original_descriptions(group)) == set(descriptions)
        assert len(view._cluster_result.groups[0].member_ids) == 4
        view.table.expand(group)
        JourneyArtifacts(journey_artifacts, qapp, size).capture("airbnb-originals-grouped", view)
        view._matching_preset = "very_broad"
        view._merchant_variants = True
        view._grouping_changed()
        qtbot.waitUntil(lambda: view._cluster_result is not None)
        assert {item.row_id for item in view.selected_items()} == selected
    finally:
        qtbot.waitUntil(view.shutdown, timeout=10000)
        qtbot.waitUntil(lambda: not cluster_jobs._TASKS, timeout=10000)
        view.close()
        view.deleteLater()
        finish_profile_jobs()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(view)
