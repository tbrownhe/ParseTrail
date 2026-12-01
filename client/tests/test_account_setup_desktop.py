"""Fixed-schema setup previews metadata and requires explicit conflict skips."""

from parsetrail.core.account_setup import export_setup
from parsetrail.core.institutions import Institution
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.account_setup import AccountSetupImport
from PySide6.QtCore import QPoint, Qt

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_asset_purchase_desktop import own_views as own_views


def source_setup(path):
    with ProfileStore.create(path) as store:
        store.register_institution(Institution("testbank", "Public synthetic bank"))
        store.add_financial_account(
            FinancialAccount(
                "cash:checking", "Everyday checking", "asset", "testbank", "1234567890", product_type="checking"
            )
        )
        store.add_financial_account(
            FinancialAccount("cash:saving", "Savings", "asset", "testbank", "9876543210", product_type="savings")
        )
        return export_setup(store)


def target(tmp_path):
    path = tmp_path / "target.db"
    with ProfileStore.create(path):
        pass
    preferences = tmp_path / "preferences.json"
    save_preferences(isolated_preferences(preferences), Preferences())
    return Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(preferences)
    )


def test_preview_masks_numbers_imports_only_metadata_and_reimport_is_noop(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    content = source_setup(tmp_path / "source.db")
    workspace = target(tmp_path)
    dialog = own_views(AccountSetupImport(workspace, content))
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog.table.rowCount() == 2 and dialog.confirm.isEnabled()
    assert "1234567890" not in dialog.details.toPlainText()
    assert "7890" in dialog.details.toPlainText()
    qtbot.mouseClick(dialog.reveal, Qt.LeftButton, pos=QPoint(8, dialog.reveal.height() // 2))
    assert dialog.reveal.isChecked()
    assert "1234567890" in dialog.details.toPlainText()
    qtbot.mouseClick(dialog.reveal, Qt.LeftButton, pos=QPoint(8, dialog.reveal.height() // 2))
    JourneyArtifacts(journey_artifacts, qapp, (1000, 650)).capture("01-account-setup-masked-preview", dialog)
    qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.import_result is not None
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert {account.id for account in store.financial_accounts()} == {"cash:checking", "cash:saving"}
        for table in ("Sources", "JournalEntries", "TangibleAssetValues", "CategoryBudgetRates"):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    before = workspace.profile_path.read_bytes()
    repeated = own_views(AccountSetupImport(workspace, content))
    repeated.show()
    wait_for_jobs(repeated)
    assert all(entry.status == "already_present" for entry in repeated.preview.accounts)
    qtbot.mouseClick(repeated.confirm, Qt.LeftButton)
    wait_for_jobs(repeated)
    assert repeated.import_result.added_account_ids == ()
    assert workspace.profile_path.read_bytes() == before


def test_conflict_cannot_overwrite_and_explicit_skip_adds_other_account(qtbot, tmp_path, own_views):
    content = source_setup(tmp_path / "source.db")
    workspace = target(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        store.register_institution(Institution("testbank", "Public synthetic bank"))
        store.add_financial_account(
            FinancialAccount(
                "cash:checking", "My existing nickname", "asset", "testbank", "1234567890", product_type="checking"
            )
        )
    dialog = own_views(AccountSetupImport(workspace, content))
    dialog.show()
    wait_for_jobs(dialog)
    assert any(entry.status == "conflict" for entry in dialog.preview.accounts)
    assert not dialog.confirm.isEnabled()
    qtbot.mouseClick(dialog.skip_conflicts, Qt.LeftButton, pos=QPoint(8, dialog.skip_conflicts.height() // 2))
    assert dialog.confirm.isEnabled()
    qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.import_result.skipped_account_ids == ("cash:checking",)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        accounts = {account.id: account for account in store.financial_accounts()}
        assert accounts["cash:checking"].name == "My existing nickname"
        assert accounts["cash:saving"].name == "Savings"
