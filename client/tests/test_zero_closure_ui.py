"""Already-supported zero closes without searching or fabricating a dated balance."""

from datetime import date

import pytest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.account_closure import AccountClosure
from PySide6.QtCore import QDate, Qt

from .qt_journey_helpers import JourneyArtifacts
from .test_account_anchors import value
from .test_account_closure_ui import closure_workspace, dialog_for, dispose_dialog, finish, protected


def value_rows(profile):
    with ProfileStore.open(profile, read_only=True) as store:
        return tuple(store.connection.execute("SELECT * FROM AccountDatedValues ORDER BY value_id"))


def choose_zero_details(qtbot, view, *, basis="unknown"):
    view.closed_confirmation.setChecked(True)
    view.date_basis.setCurrentIndex(view.date_basis.findData(basis))
    if basis != "unknown":
        view.effective_date.setDate(QDate(2026, 3, 15))
    view.reason.setText("The account is closed; its last statement already reports zero")
    qtbot.mouseClick(view.next, Qt.LeftButton)
    finish(qtbot, view)
    assert view.preview is not None, view.status.toolTip()


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_reported_zero_skips_search_records_unknown_date_without_new_value(
    qtbot, qapp, tmp_path, journey_artifacts, monkeypatch, size
):
    workspace = closure_workspace(tmp_path)
    before, balances = protected(workspace.profile_path), value_rows(workspace.profile_path)
    searches = []

    def unexpected_search(*_args, **_kwargs):
        searches.append(True)
        raise AssertionError("A supported zero needs no payoff search")

    monkeypatch.setattr(ProfileStore, "search_account_closure_evidence", unexpected_search)
    view = dialog_for(qtbot, workspace, "other-checking")
    view.resize(*size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    try:
        assert view._zero_mode and view.tabs.currentIndex() == AccountClosure.DETAILS
        assert not view.tabs.isTabVisible(AccountClosure.FIND)
        assert "Zero observed on 2026-02-28" in view.zero_fact.text()
        assert not view.closed_confirmation.isChecked() and not view.next.isEnabled()
        view.tabs.setCurrentIndex(AccountClosure.REVIEW)
        assert view.tabs.currentIndex() == AccountClosure.DETAILS
        view.date_basis.setCurrentIndex(view.date_basis.findData("unknown"))
        assert not view.effective_date.isVisible()
        artifacts.capture("01-existing-zero-details", view)
        assert (view.width(), view.height()) == size
        choose_zero_details(qtbot, view)
        assert view.preview.request.effective_date is None
        assert view.preview.request.balance_choice == "observed_zero"
        assert view.preview.status_as_of == date.today()
        review = {
            view.review_table.item(i, 0).text(): view.review_table.item(i, 1).text()
            for i in range(view.review_table.rowCount())
        }
        assert review["Actual closure date"] == "Unknown"
        assert "2026-02-28" in review["Existing zero"]
        assert "no new inferred balance" in review["Balance treatment"]
        artifacts.capture("02-zero-closure-review", view)
        assert (view.width(), view.height()) == size
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert view.saved
    finally:
        dispose_dialog(qtbot, view)
    assert not searches
    assert protected(workspace.profile_path) == before
    assert value_rows(workspace.profile_path) == balances
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        current = store.account_closure_snapshot("other-checking").current
        assert current.effective_date is None and current.status_as_of == date.today()
        assert current.zero_reference.date == date(2026, 2, 28)
        assert current.terminal_value_id is None
        store.audit_profile()
    from parsetrail.gui.account_anchors import AccountAnchors

    from .job_wait import wait_for_jobs

    anchors = AccountAnchors(
        workspace.profile_path,
        "other-checking",
        initial_tab="tracking",
        preferences_paths=workspace.preferences_paths,
    )
    try:
        anchors.show()
        wait_for_jobs(anchors)
        assert "actual closure date unknown" in anchors.lifecycle_state.text()
        assert "closed status known by" in anchors.lifecycle_details.toPlainText()
    finally:
        dispose_dialog(qtbot, anchors)


def test_known_closure_date_is_independent_of_zero_and_corrects_unknown(qtbot, tmp_path):
    workspace = closure_workspace(tmp_path)
    balances = value_rows(workspace.profile_path)
    first = dialog_for(qtbot, workspace, "other-checking")
    try:
        choose_zero_details(qtbot, first)
        qtbot.mouseClick(first.confirm, Qt.LeftButton)
        finish(qtbot, first)
    finally:
        dispose_dialog(qtbot, first)
    view = dialog_for(qtbot, workspace, "other-checking")
    try:
        assert "date unknown" in view.saved_context.text()
        assert not view.closed_confirmation.isChecked()
        choose_zero_details(qtbot, view, basis="known")
        assert view.preview.request.effective_date == date(2026, 3, 15)
        assert view.preview.snapshot.zero_reference.date == date(2026, 2, 28)
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert view.saved
    finally:
        dispose_dialog(qtbot, view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        frame = store.account_closure_snapshot("other-checking")
        assert frame.current.effective_date == date(2026, 3, 15)
        assert len(frame.history) == 2
    assert value_rows(workspace.profile_path) == balances


def test_changed_zero_refuses_save_and_reload_restores_normal_review(qtbot, tmp_path):
    workspace = closure_workspace(tmp_path)
    view = dialog_for(qtbot, workspace, "other-checking")
    try:
        choose_zero_details(qtbot, view)
        with ProfileStore.open(workspace.profile_path) as store:
            value(store, account="other-checking", amount=100, day=date(2026, 3, 1))
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert not view.saved and view.preview is None
        assert view.reason.text() and view.closed_confirmation.isChecked()
        qtbot.mouseClick(view.reload_button, Qt.LeftButton)
        finish(qtbot, view)
        assert not view._zero_mode and view.tabs.isTabVisible(AccountClosure.FIND)
        assert view.reason.text()
    finally:
        dispose_dialog(qtbot, view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.account_closure_snapshot("other-checking").current is None
