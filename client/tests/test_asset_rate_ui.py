"""Independent dated values survive draft correction and confirmed set save."""

from datetime import date
from threading import get_ident

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.asset_value_form import AssetValueForm
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.global_review import GlobalReview
from parsetrail.gui.tangible_assets import TangibleAssets
from parsetrail.gui.valuation_history import ValuationHistory
from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit, QPlainTextEdit
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import select, workspace
from .test_multirow_review import workspace_rows
from .test_valuation_history_ui import confirm_draft, select_revision


def use_button(dialog):
    return next(
        button
        for button in dialog.findChild(QDialogButtonBox).buttons()
        if dialog.findChild(QDialogButtonBox).buttonRole(button) == QDialogButtonBox.AcceptRole
    )


@pytest.mark.parametrize("text, expected", [("", None), ("0", 0), ("-12.34", -1234), ("+5.25", 525)])
def test_optional_signed_rate_requires_independent_value(qtbot, text, expected):
    form = AssetValueForm(value_date=date(2026, 10, 2))
    qtbot.addWidget(form)
    assert form.proposal() is None
    assert form.amount.text() == form.rate.text() == ""
    form.setChecked(True)
    form.rate.setText(text)
    with pytest.raises(ValueError, match="exact USD"):
        form.proposal()
    form.amount.setText("0.00")
    proposal = form.proposal()
    assert proposal.amount_minor == 0 and proposal.annual_rate_basis_points == expected
    assert proposal.value_date == date(2026, 10, 2)
    form.rate.setText("1.001")
    with pytest.raises(ValueError, match="two decimal"):
        form.proposal()


@pytest.mark.parametrize("scope", ["statement", "profile"])
@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_shared_draft_edit_cancel_hidden_reference_exact_confirmation_and_reopen(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope, size
):
    current, evidence, _raw = workspace_rows(tmp_path)
    ids = tuple(source_observation_reference(evidence, evidence.payload.rows[i].row_id) for i in (0, 2))
    view = own_views(
        GlobalReview(current)
        if scope == "profile"
        else CashActivityReview(
            current.profile_path,
            evidence.source_sha256,
            workspace=current,
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    panel = view if scope == "profile" else view.batch
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)
    dialog_lifetimes = []

    def watch_lifetime(dialog):
        destroyed = []
        assert dialog.thread() == qapp.thread()
        dialog.destroyed.connect(lambda: destroyed.append(get_ident()), Qt.DirectConnection)
        dialog_lifetimes.append((dialog, destroyed))

    select(view, ids[0])
    choose_combo(qtbot, view.purpose, "asset_purchase")

    def cancel_new(dialog):
        watch_lifetime(dialog)
        enter_text(qtbot, dialog.findChild(QLineEdit), "Canceled draft")
        qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton)

    modals.arm((QDialog, cancel_new))
    qtbot.mouseClick(view.categories_button if scope == "profile" else view.manage_categories_button, Qt.LeftButton)
    modals.finish()
    assert panel.asset_drafts == {} and not panel.staged

    def create(dialog):
        watch_lifetime(dialog)
        form = dialog.findChild(AssetValueForm)
        assert not form.isChecked() and form.amount.text() == form.rate.text() == ""
        assert form.value_date.date().toPython() == date.today()
        enter_text(qtbot, dialog.findChild(QLineEdit), "Camera equipment and long-lived accessories")
        qtbot.mouseClick(form, Qt.LeftButton, pos=QPoint(9, 9))
        form.value_date.setDate(QDate(2026, 10, 2))
        enter_text(qtbot, form.amount, "900.01")
        enter_text(qtbot, form.rate, "-10.25")
        artifacts.capture("01-independent-value-draft", dialog)
        qtbot.mouseClick(use_button(dialog), Qt.LeftButton)

    modals.arm((QDialog, create))
    qtbot.mouseClick(view.categories_button if scope == "profile" else view.manage_categories_button, Qt.LeftButton)
    modals.finish()
    asset_id = view.category.currentData()
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    select(view, ids[1])
    choose_combo(qtbot, view.purpose, "asset_purchase")
    choose_combo(qtbot, view.category, asset_id)
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert set(panel.staged) == set(ids)
    before = dict(panel.staged)
    search = view.search if scope == "profile" else view.navigation.search
    enter_text(qtbot, search, "Coffee")
    select(view, ids[0])
    # Re-edit must also be available when the profile editor is showing staged choices.
    if scope == "profile":
        view.purpose.setCurrentIndex(0)
    action = panel.view_asset_button
    assert action.isVisible() and action.isEnabled() and action.text() == "Value / annual change\u2026"
    selected_before = {
        item.row_id for item in (view.selected_items() if scope == "profile" else view.navigation.selected())
    }

    def cancel(dialog):
        watch_lifetime(dialog)
        form = dialog.findChild(AssetValueForm)
        assert form.amount.text() == "900.01" and form.rate.text() == "-10.25"
        enter_text(qtbot, form.rate, "99")
        qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel), Qt.LeftButton)

    modals.arm((QDialog, cancel))
    qtbot.mouseClick(action, Qt.LeftButton)
    modals.finish()
    assert panel.staged == before and panel.asset_drafts[asset_id].valuation.annual_rate_basis_points == -1025

    def edit(dialog):
        watch_lifetime(dialog)
        form = dialog.findChild(AssetValueForm)
        assert form.value_date.date().toPython() == date(2026, 10, 2)
        assert form.amount.text() == "900.01" and form.rate.text() == "-10.25"
        enter_text(qtbot, form.rate, "0")
        enter_text(qtbot, form.reason, "Independent flat estimate; purchase cost is separate")
        assert "2 staged purchases" in use_button(dialog).text()
        artifacts.capture("02-explicit-update-all-staged-references", dialog)
        qtbot.mouseClick(use_button(dialog), Qt.LeftButton)

    modals.arm((QDialog, edit))
    qtbot.mouseClick(action, Qt.LeftButton)
    modals.finish()
    assert set(panel.staged) == set(ids)
    assert {
        item.row_id for item in (view.selected_items() if scope == "profile" else view.navigation.selected())
    } == selected_before
    assert {selection.asset_account_id for selection in panel.staged.values()} == {asset_id}
    assert {selection.new_asset_valuation.annual_rate_basis_points for selection in panel.staged.values()} == {0}
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.tangible_asset_values() == ()
        assert asset_id not in {account.id for account in store.financial_accounts()}

    def confirm(dialog):
        watch_lifetime(dialog)
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert text.count("New asset:") == text.count("Independent value as of 2026-10-02: $900.01 USD") == 1
        assert text.count("Annual change: 0.00% (flat)") == 1
        assert "Independent flat estimate; purchase cost is separate" in text
        artifacts.capture("03-frozen-single-estimate-for-shared-asset", dialog)
        qtbot.mouseClick(use_button(dialog), Qt.LeftButton)

    modals.arm((QDialog, confirm))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        (point,) = store.tangible_asset_values()
        assert (point.account_id, point.amount_minor, point.annual_rate_basis_points) == (asset_id, 90001, 0)
        assert point.value_date == date(2026, 10, 2)
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 700
        assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone() == (1,)
        store.audit_profile()
    assets = own_views(TangibleAssets(current))
    assets.selected_account_id = asset_id
    assets.resize(*size)
    assets.show()
    wait_for_jobs(assets)
    assert assets.table.item(0, 3).text() == "0.00% (flat)"

    def inspect_history(dialog):
        watch_lifetime(dialog)
        wait_for_jobs(dialog)
        select_revision(dialog)
        qtbot.mouseClick(dialog.correct_button, Qt.LeftButton)
        assert dialog.form.amount.text() == "900.01" and dialog.form.rate.text() == "0"
        assert dialog.form.value_date.date().toPython() == date(2026, 10, 2)
        artifacts.capture("04-reopened-saved-rate-original-point", dialog)
        dialog.reject()

    modals.arm((ValuationHistory, inspect_history))
    qtbot.mouseClick(assets.edit_value_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: all(not isValid(dialog) for dialog, _destroyed in dialog_lifetimes))
    assert all(destroyed == [get_ident()] for _dialog, destroyed in dialog_lifetimes)


@pytest.mark.parametrize("rate", [None, -1234, 0, 525])
def test_saved_rate_display_edit_preserves_original_point_and_modal_identity(qtbot, tmp_path, own_views, rate):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        store.create_tangible_asset(
            FinancialAccount("tangible:watch", "Watch", "asset", None, product_type="tangible_asset"),
            value_date=date(2025, 1, 2),
            amount_minor=12345,
            annual_rate_basis_points=rate,
            reason="Original independent estimate",
        )
        store.add_financial_account(
            FinancialAccount("tangible:unknown", "Unknown value asset", "asset", None, product_type="tangible_asset")
        )
    view = own_views(TangibleAssets(current))
    view.selected_account_id = "tangible:watch"
    view.show()
    wait_for_jobs(view)
    row = next(row for row in range(view.table.rowCount()) if view.table.item(row, 0).text() == "Watch")
    assert view.table.item(row, 3).text() == (
        "Unknown" if rate is None else "0.00% (flat)" if rate == 0 else "-12.34%" if rate < 0 else "+5.25%"
    )
    assert not view.valuation.isChecked()
    modals = ModalSteps(qtbot)

    def inspect_history(dialog):
        wait_for_jobs(dialog)
        select_revision(dialog)
        qtbot.mouseClick(dialog.correct_button, Qt.LeftButton)
        assert dialog.form.amount.text() == "123.45"
        assert dialog.form.value_date.date().toPython() == date(2025, 1, 2)
        assert dialog.form.rate.text() == ("" if rate is None else str(rate / 100).removesuffix(".0"))
        assert dialog.form.reason.text() == "Original independent estimate"
        dialog.reject()

    modals.arm((ValuationHistory, inspect_history))
    qtbot.mouseClick(view.edit_value_button, Qt.LeftButton)
    modals.finish()
    view.account.setCurrentIndex(view.account.findData("tangible:unknown"))
    assert not view.valuation.isChecked() and view.amount.text() == view.rate.text() == ""
    assert not view.save.isEnabled() and view.selected_account_id == "tangible:watch"
    view.account.setCurrentIndex(view.account.findData("tangible:watch"))
    assert not view.valuation.isChecked()

    def correct_history(dialog):
        wait_for_jobs(dialog)
        select_revision(dialog)
        qtbot.mouseClick(dialog.correct_button, Qt.LeftButton)
        enter_text(qtbot, dialog.form.rate, "-5.25")
        confirm_draft(qtbot, dialog)
        dialog.reject()

    modals.arm((ValuationHistory, correct_history))
    qtbot.mouseClick(view.edit_value_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert view.selected_account_id == "tangible:watch" and view.account.currentData() == "tangible:watch"
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        (point,) = store.tangible_asset_values()
        assert (point.value_date, point.amount_minor, point.annual_rate_basis_points) == (date(2025, 1, 2), 12345, -525)
    view.account.setCurrentIndex(view.account.findData("tangible:unknown"))
    assert view.selected_account_id == "tangible:watch" and view.edit_value_button.isEnabled()
