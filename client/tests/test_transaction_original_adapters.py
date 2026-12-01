"""Every transaction surface captures exact row provenance without changing a draft."""

from datetime import date
from types import SimpleNamespace as NS

import pytest
from parsetrail.core.original_navigation import OriginalDocumentRequest, OriginalJournalRequest
from parsetrail.core.profile_store import BindingCorrectionTarget, ProfileStore, SavedImport
from parsetrail.core.source_evidence import CsvCell, CsvRow
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui.account_binding_review import AccountBindingReview
from parsetrail.gui.asset_acquisition_history import AssetAcquisitionHistory
from parsetrail.gui.binding_correction import BindingCorrection
from parsetrail.gui.card_purchase_review import CardPurchaseReview
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.cash_movement import CashMovementDialog
from parsetrail.gui.csv_import_preview import CsvImportPreview
from parsetrail.gui.evidence_preview import EvidencePreview
from parsetrail.gui.global_review import GlobalReview, _Group
from parsetrail.gui.import_account_review import ImportAccountReview
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_funding_review import LoanFundingReview
from parsetrail.gui.loan_origination_review import LoanOriginationReview
from parsetrail.gui.loan_payment_review import LoanPaymentReview
from parsetrail.gui.ordinary_review import OrdinaryReviewMixin
from parsetrail.gui.original_navigation import _OriginalContextMenu
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.report_drilldown import ReviewedEntryDrilldown
from parsetrail.gui.reviewed_reports import ReviewedReportsDialog
from parsetrail.gui.settlement_review import SettlementReview
from parsetrail.gui.source_overlap_review import SourceOverlapReview
from parsetrail.gui.statement_summary_review import StatementSummaryReview
from parsetrail.gui.transfer_plan import (
    TransferManualReview,
    TransferPlanPage,
    TransferSelectionManifest,
    pair_original_requests,
)
from parsetrail.gui.transfer_review import TransferReview
from parsetrail.gui.transfer_workspace import TransferWorkspace
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences
from .test_multirow_review import workspace_rows
from .test_ordinary_review_async import DEFINITION


def movement(row_id, source="a" * 64):
    return NS(
        row_id=row_id, source_sha256=source, account_name="Long synthetic checking account", description="Printed row"
    )


@pytest.mark.parametrize(
    "surface, expected",
    [
        ("cash", 1),
        ("card", 1),
        ("register", 1),
        ("global", 1),
        ("transfer_workspace", 2),
        ("transfer_review", 4),
        ("transfer_plan", 1),
        ("settlement", 3),
        ("loan_payment", 4),
        ("loan_document", 1),
        ("loan_funding", 1),
        ("loan_origination", 1),
        ("acquisition", 1),
        ("summary", 1),
        ("binding", 1),
        ("report", 1),
        ("cash_report", 1),
        ("csv", 1),
        ("import_accounts", 1),
        ("evidence", 2),
        ("positions", 1),
        ("overlap", 1),
        ("binding_correction", 2),
    ],
)
def test_all_transaction_surfaces_install_shared_action(qtbot, tmp_path, monkeypatch, surface, expected):
    workspace, evidence, raw = workspace_rows(tmp_path)
    monkeypatch.setattr(ProfileJobs, "submit", lambda *_args, **_kwargs: None)
    # Construction coverage cannot trigger retained reads, writes or the owner's profile.
    source = evidence.source_sha256
    constructors = {
        "cash": lambda: CashActivityReview(
            workspace.profile_path,
            source,
            workspace=workspace,
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        ),
        "card": lambda: CardPurchaseReview(workspace, source),
        "register": lambda: CardPurchaseReview(workspace, source, register_mode=True),
        "global": lambda: GlobalReview(workspace),
        "transfer_workspace": lambda: TransferWorkspace(workspace),
        "transfer_review": lambda: TransferReview(workspace),
        "transfer_plan": lambda: TransferPlanPage(date_label=str, pair_details=str),
        "settlement": lambda: SettlementReview(workspace),
        "loan_payment": lambda: LoanPaymentReview(workspace),
        "loan_document": lambda: LoanDocumentReview(workspace, source),
        "loan_funding": lambda: LoanFundingReview(workspace, "synthetic-setup"),
        "loan_origination": lambda: LoanOriginationReview(workspace),
        "acquisition": lambda: AssetAcquisitionHistory(
            workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
        ),
        "summary": lambda: StatementSummaryReview(workspace, source),
        "binding": lambda: AccountBindingReview(
            workspace.profile_path,
            source,
            workspace=workspace,
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        ),
        "report": lambda: ReviewedEntryDrilldown(
            workspace.profile_path,
            "cash",
            start=date(2026, 10, 1),
            end=date(2026, 11, 1),
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        ),
        "cash_report": lambda: CashMovementDialog(
            workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
        ),
        "csv": CsvImportPreview,
        "import_accounts": ImportAccountReview,
        "evidence": lambda: EvidencePreview(SavedImport(raw, DEFINITION, evidence, ".csv")),
        "positions": lambda: ReviewedReportsDialog(
            workspace.profile_path,
            initial_tab=4,
            positions_only=True,
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        ),
        "overlap": lambda: SourceOverlapReview(
            workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
        ),
        "binding_correction": lambda: BindingCorrection(
            workspace.profile_path,
            BindingCorrectionTarget(source, "source", "Checking A", "opaque"),
            preferences_paths=isolated_preferences(workspace.preferences_paths),
        ),
    }
    view = constructors[surface]()
    qtbot.addWidget(view)
    adapters = view.findChildren(_OriginalContextMenu)
    assert len(adapters) == expected
    assert all(adapter.table.contextMenuPolicy() == Qt.CustomContextMenu for adapter in adapters)


def test_ordinary_proxy_targets_clicked_row_without_changing_batch():
    source = QStandardItemModel()
    for label in ("Zulu", "Alpha", "Middle"):
        source.appendRow(QStandardItem(label))
    from PySide6.QtCore import QSortFilterProxyModel

    proxy = QSortFilterProxyModel()
    proxy.setSourceModel(source)
    proxy.sort(0)
    owner = NS(
        navigation=NS(proxy=proxy), model=NS(rows=tuple(movement(str(i)) for i in range(3))), source_sha256="b" * 64
    )
    assert OrdinaryReviewMixin._original_request(owner, proxy.index(0, 0)).row_id == "1"
    assert OrdinaryReviewMixin._original_request(owner, proxy.index(2, 0)).row_id == "0"


def test_transfer_resolution_preserves_all_facts_and_all_settlement_receipts():
    left = NS(row_ids=("raw-1", "raw-2"), source_sha256="a" * 64, account_name="From")
    right = NS(row_ids=("raw-3",), source_sha256="b" * 64, account_name="To")
    assert [request.row_id for request in TransferWorkspace._side_original_requests(left)] == ["raw-1", "raw-2"]
    owner = NS(
        _prepared_rows=(NS(outgoing_id="left", incoming_id="right"),),
        _items={"left": left, "right": right},
        _side_original_requests=TransferWorkspace._side_original_requests,
    )
    index = NS(row=lambda: 0)
    assert [r.row_id for r in TransferWorkspace._prepared_original_requests(owner, index)] == [
        "raw-1",
        "raw-2",
        "raw-3",
    ]
    event = NS(settlement=NS(outgoing=movement("out"), incoming=(movement("in-1"), movement("in-2"))))
    assert [r.row_id for r in TransferReview._event_original_requests(NS(events=(event,)), index)] == [
        "out",
        "in-1",
        "in-2",
    ]
    pair = NS(outgoing=movement("out"), incoming=movement("in"))
    assert [r.row_id for r in pair_original_requests(pair)] == ["out", "in"]


def test_group_explicit_members_never_representative_or_current_selection():
    items = tuple(
        NS(
            row_id=str(i),
            source_sha256="a" * 64,
            row=NS(entry_key=None),
            description=f"Printed {i}",
            posting_date="2026-10-01",
            source_date=None,
        )
        for i in range(140)
    )
    index = NS(internalPointer=lambda: _Group("Many members", items))
    requests = GlobalReview._original_requests(NS(), index)
    assert len(requests) == 140  # Shared chooser selects a member before the bounded store request.
    assert [r.row_id for r in requests] == [str(i) for i in range(140)]


def _capture_sorted_table_menu(monkeypatch, table):
    from parsetrail.gui import original_navigation as navigation
    from PySide6.QtTest import QTest

    table.setCurrentCell(0, 0)
    table.selectRow(0)
    before = tuple(index.row() for index in table.selectionModel().selectedRows())
    adapter = table.findChild(_OriginalContextMenu)
    captured = []
    monkeypatch.setattr(
        navigation,
        "navigation_manager",
        lambda *_args, **_kwargs: NS(navigate=lambda _owner, requests, **_kw: captured.append(requests)),
    )
    index = table.model().index(1, 1)
    expected = adapter.request_for_index(index)
    point = table.visualRect(index).center()
    QTest.mousePress(table.viewport(), Qt.RightButton, pos=point)
    adapter.show_menu(point)
    next(action for action in adapter._menu.actions() if action.text() == "See in original document").trigger()
    assert captured[-1] == expected
    assert tuple(index.row() for index in table.selectionModel().selectedRows()) == before
    adapter._menu.close()
    QTest.mouseRelease(table.viewport(), Qt.RightButton, pos=point)
    QTest.keyClick(table, Qt.Key_Menu)
    next(action for action in adapter._menu.actions() if action.text() == "See in original document").trigger()
    assert captured[-1] == adapter.request_for_index(table.currentIndex())
    adapter._menu.close()
    assert tuple(index.row() for index in table.selectionModel().selectedRows()) == before


def test_overlap_sorted_pair_actions_include_every_retained_group_member(qtbot, tmp_path, monkeypatch):
    from .test_source_overlap_dialog import _profile

    path = tmp_path / "overlap-originals.db"
    _profile(path, amounts=(-400, -500), variants=("A", "B", "C"))
    with ProfileStore.open(path) as store:
        pair = store.source_overlap_inventory().candidates[0]
        store.record_source_overlap_review(
            pair.left.row_id,
            pair.right.row_id,
            decision="repeat",
            retained_row_id=pair.left.row_id,
            expected_basis_sha256=pair.basis_sha256,
            reason="Synthetic retained group",
        )
    view = SourceOverlapReview(path, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    view.state_filter.setCurrentIndex(view.state_filter.findData("all"))
    assert any(len(pair.left_group_row_ids) > 1 or len(pair.right_group_row_ids) > 1 for pair in view.candidates)
    view.table.sortItems(2, Qt.AscendingOrder)
    view.reason.setText("Preserved overlap review draft")
    with ProfileStore.open(path) as store:
        for visual_row in range(view.table.rowCount()):
            index = view.table.model().index(visual_row, 6)
            pair = view.candidates[index.data(Qt.UserRole)]
            expected = {pair.left.row_id, pair.right.row_id, *pair.left_group_row_ids, *pair.right_group_row_ids}
            requests = view._original_requests(index)
            assert {request.row_id for request in requests} == expected
            assert len(requests) == len(expected)
            result = store.transaction_original_targets(requests)
            assert not result.unavailable and {target.row_id for target in result.targets} == expected
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    _capture_sorted_table_menu(monkeypatch, view.table)
    assert view.reason.text() == "Preserved overlap review draft"


def test_binding_correction_sorted_rows_and_relationships_keep_exact_source_ids(qtbot, tmp_path, monkeypatch):
    from .test_source_overlap_dialog import _profile

    path = tmp_path / "binding-originals.db"
    sources = _profile(path, amounts=(-400, -500))
    with ProfileStore.open(path) as store:
        for day in ("2026-10-01", "2026-10-02"):
            pair = next(pair for pair in store.source_overlap_inventory().candidates if pair.left.source_date == day)
            store.record_source_overlap_review(
                pair.left.row_id,
                pair.right.row_id,
                decision="distinct",
                retained_row_id=None,
                expected_basis_sha256=pair.basis_sha256,
                reason="Synthetic relationship context",
            )
    target = BindingCorrectionTarget(sources[0].source_sha256, "source", "Checking A", "opaque")
    view = BindingCorrection(path, target, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    assert view.rows_table.rowCount() == 2 and view.affected_table.rowCount() == 2
    assert view.history_table.findChild(_OriginalContextMenu) is None
    view.rows_table.sortItems(1, Qt.DescendingOrder)
    view.affected_table.sortItems(1, Qt.DescendingOrder)
    view.reason.setText("Preserved binding correction draft")
    with ProfileStore.open(path) as store:
        for visual_row in range(view.rows_table.rowCount()):
            index = view.rows_table.model().index(visual_row, 2)
            request = view._row_original_request(index)
            assert request.row_id == index.data(Qt.UserRole)
            result = store.transaction_original_targets((request,))
            assert not result.unavailable and {target.row_id for target in result.targets} == {request.row_id}
        for visual_row in range(view.affected_table.rowCount()):
            index = view.affected_table.model().index(visual_row, 4)
            _label, left, right, _detail = index.data(Qt.UserRole)
            requests = view._affected_original_requests(index)
            assert {request.row_id for request in requests} == {left, right}
            result = store.transaction_original_targets(requests)
            assert not result.unavailable and {target.row_id for target in result.targets} == {left, right}
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    _capture_sorted_table_menu(monkeypatch, view.rows_table)
    view.tabs.setCurrentIndex(1)
    _capture_sorted_table_menu(monkeypatch, view.affected_table)
    assert view.reason.text() == "Preserved binding correction draft"


def test_reports_use_journal_identity_including_derived_loan_links():
    entry = NS(key="entry-with-many-allocations-and-loan-links", description="Reviewed correction")
    index = NS(row=lambda: 0)
    first = ReviewedEntryDrilldown._original_request(NS(model=NS(result=NS(entries=(entry,)))), index)
    second = CashMovementDialog._original_request(NS(report=NS(rows=(NS(entry=entry),))), index)
    assert first == second == OriginalJournalRequest(entry.key, entry.description)


def test_account_position_history_clicked_and_keyboard_source_actions(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.gui import original_navigation as navigation
    from PySide6.QtTest import QTest

    from .test_reports_responsiveness import wait_for_reports

    workspace, evidence, _raw = workspace_rows(tmp_path)
    raw_row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(workspace.profile_path) as store:
        key = store.post_reviewed_cash_category(raw_row, "expense:food", reason="Reviewed synthetic groceries")
        store.add_category_account("expense:travel", "Travel", "expense")
        store.correct_reviewed_cash_category(key, "expense:travel", reason="Corrected synthetic category")
    view = ReviewedReportsDialog(
        workspace.profile_path,
        initial_tab=4,
        positions_only=True,
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    qtbot.addWidget(view)
    view.show()
    wait_for_reports(view)
    account = next(i for i, row in enumerate(view.positions_model.rows) if row.account_id == "cash")
    view.positions_table.setCurrentIndex(view.positions_model.index(account, 0))
    view.show_history.setChecked(True)
    assert len(view.history_model.rows) == 3
    view.history_table.setCurrentIndex(view.history_model.index(0, 0))
    before = tuple(index.row() for index in view.history_table.selectionModel().selectedRows())
    adapter = view.history_table.findChild(_OriginalContextMenu)
    captured = []
    monkeypatch.setattr(
        navigation,
        "navigation_manager",
        lambda *_args, **_kwargs: NS(navigate=lambda _owner, requests, **_kw: captured.append(requests)),
    )
    clicked = view.history_model.index(1, 1)
    point = view.history_table.visualRect(clicked).center()
    QTest.mousePress(view.history_table.viewport(), Qt.RightButton, pos=point)
    adapter.show_menu(point)
    next(action for action in adapter._menu.actions() if action.text() == "See in original document").trigger()
    assert captured[-1].entry_id == view.history_model.rows[1].entry_key
    assert tuple(index.row() for index in view.history_table.selectionModel().selectedRows()) == before
    adapter._menu.close()
    QTest.mouseRelease(view.history_table.viewport(), Qt.RightButton, pos=point)
    QTest.keyClick(view.history_table, Qt.Key_Menu)
    next(action for action in adapter._menu.actions() if action.text() == "See in original document").trigger()
    assert captured[-1].entry_id == view.history_model.rows[0].entry_key
    adapter._menu.close()
    assert not view.inspect_button.isEnabled()  # Existing aggregate-only drilldown semantics.
    with ProfileStore.open(workspace.profile_path) as store:
        for row in view.history_model.rows:
            result = store.transaction_original_targets((OriginalJournalRequest(row.entry_key, row.description),))
            assert result.targets and not result.unavailable
            assert {target.row_id for target in result.targets} == {raw_row}


@pytest.mark.parametrize("include_bank", [False, True])
def test_real_loan_preview_principal_interest_and_clearing_map_exact_raw_proof(tmp_path, include_bank):
    from .test_loan_payments import PREFERENCES, _profile

    path = tmp_path / "loan-preview.db"
    bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        preview = store.loan_payment_preview(bank if include_bank else None, rows, preferences=PREFERENCES)
        position = 0
        for entry_index, entry in enumerate(preview.entries):
            expected = bank if include_bank and entry_index == 0 else rows[entry_index - int(include_bank)]
            for _posting in entry.postings:
                requests = LoanPaymentReview._preview_original_requests(
                    NS(preview=preview), NS(row=lambda position=position: position)
                )
                assert [request.row_id for request in requests] == [expected]
                result = store.transaction_original_targets(requests)
                assert result.targets and not result.unavailable
                assert {target.row_id for target in result.targets} == {expected}
                position += 1


def test_multiple_component_preview_zero_principal_uses_only_its_own_proof(tmp_path):
    from parsetrail.core.wells_loan_lines import parse_wells_loan

    from devtools.parser_engine_pilot import test_wells_loan_lines as wells

    from .test_loan_payments import PREFERENCES, _profile

    path = tmp_path / "multiple-components.db"
    evidence = parse_wells_loan(wells.DEFINITION, wells.lines())
    _bank, rows = _profile(
        path, amount=2100, evidence=evidence, definition=wells.DEFINITION, raw=b"%PDF-synthetic-loan"
    )
    with ProfileStore.open(path) as store:
        preview = store.loan_payment_preview(None, rows, preferences=PREFERENCES)
        assert len(preview.manifest.components) > 1
        assert any(proof.principal_minor == 0 for proof in preview.manifest.components)
        position = 0
        for entry, proof in zip(preview.entries, preview.manifest.components, strict=True):
            for _posting in entry.postings:
                requests = LoanPaymentReview._preview_original_requests(
                    NS(preview=preview), NS(row=lambda position=position: position)
                )
                assert [request.row_id for request in requests] == [proof.row_id]
                targets = store.transaction_original_targets(requests)
                assert targets.targets and not targets.unavailable
                position += 1


def test_real_settlement_preview_fee_and_clearing_keep_their_source_leg(tmp_path):
    from .test_settlements import PREFS, fee, profile

    path = tmp_path / "settlement-preview.db"
    _evidence, outgoing, incoming = profile(path, receipts=(("10/03/2026", "6000"), ("10/05/2026", "3000")))
    with ProfileStore.open(path) as store:
        snapshot = store.settlement_review_snapshot(preferences=PREFS)
        preview = store.preview_reviewed_settlement(
            outgoing,
            incoming,
            fees=(fee(outgoing, 1000),),
            preferences=PREFS,
            expected_basis_sha256=snapshot.basis_sha256,
        )
        position = 0
        for entry, expected in zip(preview.entries, (outgoing, *incoming), strict=True):
            for _posting in entry.postings:
                requests = SettlementReview._preview_original_requests(
                    NS(preview=preview), NS(row=lambda position=position: position)
                )
                assert [request.row_id for request in requests] == [expected]
                result = store.transaction_original_targets(requests)
                assert result.targets and not result.unavailable
                position += 1


@pytest.mark.parametrize("include_downpayment", [False, True])
def test_financed_acquisition_uses_retained_journal_sources(tmp_path, include_downpayment):
    from .test_origination import origination_profile, preview

    path = tmp_path / "financed.db"
    bank, row = origination_profile(path)
    with ProfileStore.open(path) as store:
        snapshot = store.origination_snapshot()
        owner = NS(rows={item.row_id: item for item in snapshot.rows}, source_row=NS(itemData=lambda _index: row))
        request = LoanOriginationReview._original_request(owner, NS(row=lambda: 0))
        original = store.transaction_original_targets((request,))
        assert original.targets and not original.unavailable
        store.post_loan_origination(
            preview(
                store, row, bank if include_downpayment else None, value=1500000 if include_downpayment else 1000000
            )
        )
        acquisition = store.acquisition_snapshot().acquisitions[0]
        assert acquisition.source_row_id is None
        request = AssetAcquisitionHistory._original_request(NS(selected=(acquisition,)), NS(row=lambda: 0))
        assert isinstance(request, OriginalJournalRequest)
        result = store.transaction_original_targets((request,))
        assert not result.unavailable
        assert {target.row_id for target in result.targets} == ({row, bank} if include_downpayment else {row})


def test_loans_use_raw_component_bank_funding_and_historical_members():
    row = movement("component")
    bank = movement("bank")
    index = NS(row=lambda: 0)
    assert LoanPaymentReview._component_original_request(NS(rows=(row,)), index).row_id == "component"
    assert LoanDocumentReview._original_request(NS(rows=(row,)), index).row_id == "component"
    assert LoanFundingReview._original_request(NS(receipts=(NS(movement=bank),)), index).row_id == "bank"
    owner = NS(
        selected_event=NS(manifest=NS(components=(row, movement("second")), bank=bank)),
        history_source=NS(itemData=lambda _i: "a" * 64),
    )
    assert [r.row_id for r in LoanPaymentReview._history_original_requests(owner, index)] == [
        "component",
        "second",
        "bank",
    ]


def test_summary_synthetic_and_financed_asset_missing_locator_remain_explicit(qtbot):
    table = QTableWidget(2, 1)
    qtbot.addWidget(table)
    for i, row_id in enumerate((None, "actual-summary-row")):
        item = QTableWidgetItem("Opening" if i == 0 else "Printed change")
        item.setData(Qt.UserRole, row_id)
        table.setItem(i, 0, item)
    owner = NS(table=table, source_sha256="a" * 64)
    assert StatementSummaryReview._original_request(owner, table.model().index(0, 0)) is None
    assert StatementSummaryReview._original_request(owner, table.model().index(1, 0)).row_id == "actual-summary-row"
    item = NS(source_row_id=None, entry_key=None, source_sha256="a" * 64, asset_name="Financed vehicle")
    request = AssetAcquisitionHistory._original_request(NS(selected=(item,)), NS(row=lambda: 0))
    assert isinstance(request, OriginalDocumentRequest) and "location unknown" in request.context
    item.entry_key = "retained-financing-entry"
    request = AssetAcquisitionHistory._original_request(NS(selected=(item,)), NS(row=lambda: 0))
    assert request == OriginalJournalRequest(item.entry_key, "Financed vehicle; Financing evidence")


def test_csv_preimport_exact_record_cells_dynamic_request_and_cancel(qtbot, tmp_path):
    preview = CsvImportPreview()
    qtbot.addWidget(preview)
    locations = (CsvRow(kind="csv_row", row=4), CsvCell(kind="csv_cell", row=4, column=3))
    row = NS(
        locations=locations,
        description="Quoted multiline record",
        row_id="test-row",
        source_account=None,
        date=NS(iso="2026-10-01", raw="10/01/2026", provenance="observed"),
        amount=NS(minor=-400, raw="-$4.00", provenance="observed"),
        running_balance=None,
    )
    preview.rows_model.replace((row,))
    request = NS(
        path=tmp_path / "selected.csv", recognition=NS(source_sha256="a" * 64), decided=NS(is_set=lambda: False)
    )
    preview.request = request
    targets = preview._original_targets(preview.rows_model.index(0, 0))
    assert tuple(t.location for t in targets) == locations
    assert all(t.primary_location == locations[0] for t in targets)
    assert all(t.printed_description == "Quoted multiline record" for t in targets)
    row.description = "Excerpted description…"
    assert all(t.printed_description is None for t in preview._original_targets(preview.rows_model.index(0, 0)))
    adapter = preview.findChild(_OriginalContextMenu)
    assert adapter.selected_path() == request.path and adapter.expected_sha256() == "a" * 64
    request.decided = NS(is_set=lambda: True)
    assert preview._original_targets(preview.rows_model.index(0, 0)) is None
    preview.request = None  # Teardown cannot finish a fake import request.


def test_evidence_retains_distinct_locations_in_one_document(qtbot):
    raw = b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,Checking A,Coffee,-$4.00,$996.00\n"
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    view = EvidencePreview(SavedImport(raw, DEFINITION, evidence, ".csv"))
    qtbot.addWidget(view)
    targets = view._original_targets(view.rows_model.index(0, 0))
    assert len(targets) > 1
    assert all(target.source_sha256 == evidence.source_sha256 for target in targets)
    assert len({target.location.model_dump_json() for target in targets}) == len(targets)
    assert all(target.primary_location == evidence.payload.rows[0].fragments[0].location for target in targets)
    assert all(target.printed_description == "Coffee" for target in targets)


def test_global_context_menu_deselects_clicked_not_focused(qtbot, tmp_path, monkeypatch):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    monkeypatch.setattr(ProfileJobs, "submit", lambda *_args, **_kwargs: None)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    items = tuple(NS(row_id=str(i)) for i in range(3))
    view.selected_items = lambda: items
    captured = []
    view._select_ids = lambda ids: captured.append(ids)
    view._selected = lambda: None
    from PySide6.QtWidgets import QMenu

    menu = QMenu(view)
    view._original_context_actions(menu, NS(internalPointer=lambda: items[1]))
    action = next(action for action in menu.actions() if action.text() == "Deselect transaction")
    action.trigger()
    assert captured == [{"0", "2"}]


def test_binding_and_statement_summary_runtime_ids_resolve_without_reparsing(qtbot, tmp_path):
    from .test_account_binding_review import DEFINITION as BINDING_DEFINITION
    from .test_account_binding_review import SOURCE as BINDING_SOURCE
    from .test_statement_summary_review import prepared

    profile = tmp_path / "binding.db"
    evidence = build_source_evidence(BINDING_SOURCE, BINDING_DEFINITION, suffix=".csv")
    with ProfileStore.create(profile) as store:
        store.import_source(BINDING_SOURCE, BINDING_DEFINITION, evidence, suffix=".csv")
    binding = AccountBindingReview(
        profile, evidence.source_sha256, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    qtbot.addWidget(binding)
    wait_for_jobs(binding)
    assert binding.model.rowCount()
    request = binding._original_request(binding.model.index(0, 0))
    with ProfileStore.open(profile) as store:
        targets = store.transaction_original_targets((request,))
        assert targets.targets and not targets.unavailable
    summary_path = tmp_path / "summary.db"
    evidence = prepared(summary_path)
    with ProfileStore.open(summary_path) as store:
        snapshot = store.statement_summary_snapshot(evidence.source_sha256)
        row = snapshot.sections[0].rows[0]
        table = QTableWidget(1, 1)
        qtbot.addWidget(table)
        item = QTableWidgetItem("Actual printed summary change")
        item.setData(Qt.UserRole, row.row_id)
        table.setItem(0, 0, item)
        request = StatementSummaryReview._original_request(
            NS(table=table, source_sha256=evidence.source_sha256), table.model().index(0, 0)
        )
        targets = store.transaction_original_targets((request,))
        assert targets.targets and not targets.unavailable
        assert all(target.location.page is not None for target in targets.targets)


def test_manual_and_manifest_pair_tables_capture_constructor_pairs(qtbot):
    from parsetrail.core.transfer_planning import pair_key, plan_transfers, select_transfer_plan

    from .test_transfer_planning import _movement, _snapshot

    snapshot = _snapshot((_movement("out", 0, "from", -100),), (_movement("in", 1, "to", 100),))
    plan = plan_transfers(snapshot)
    pair = plan.ready_pairs[0]
    page = TransferPlanPage(date_label=str, pair_details=str)
    qtbot.addWidget(page)
    page.set_plan(plan, note_limit=100)
    selection = select_transfer_plan(plan, (pair_key(pair),))
    manifest = TransferSelectionManifest(
        selection, page.row_lookup(), scope="Synthetic", reason="Review", date_label=str, pair_details=str
    )
    manual = TransferManualReview(
        (pair,), pair_key(pair), scope="Synthetic", explanation="Both sources", date_label=str, pair_details=str
    )
    for dialog in (manifest, manual):
        qtbot.addWidget(dialog)
        adapter = dialog.findChild(_OriginalContextMenu)
        requests = adapter.request_for_index(dialog.table.model().index(0, 0))
        assert [request.row_id for request in requests] == [pair.outgoing.row_id, pair.incoming.row_id]
        assert dialog.result() == 0  # Inspecting never confirms a pair.


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_actual_review_proxy_context_and_keyboard_preserve_draft(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    from parsetrail.gui import original_navigation as navigation
    from PySide6.QtTest import QTest

    assert qapp is not None
    workspace, evidence, _raw = workspace_rows(tmp_path)
    view = CashActivityReview(
        workspace.profile_path,
        evidence.source_sha256,
        workspace=workspace,
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    qtbot.addWidget(view)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    proxy = view.navigation.proxy
    proxy.sort(2, Qt.DescendingOrder)
    selected = view.table.selectionModel()
    selected.setCurrentIndex(proxy.index(0, 0), QItemSelectionModel.NoUpdate)
    for row in (0, 2):
        selected.select(proxy.index(row, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
    qtbot.wait(30)
    before_ids = tuple(row.row_id for row in view.navigation.selected())
    before_reason = view.reason.toPlainText() if hasattr(view.reason, "toPlainText") else view.reason.text()
    clicked = proxy.index(1, 1)
    expected = view.model.rows[proxy.mapToSource(clicked).row()].row_id
    captured = []
    monkeypatch.setattr(
        navigation,
        "navigation_manager",
        lambda *_args, **_kwargs: NS(navigate=lambda _owner, requests, **_kw: captured.append(requests)),
    )
    adapter = view.table.findChild(_OriginalContextMenu)
    point = view.table.visualRect(clicked).center()
    QTest.mousePress(view.table.viewport(), Qt.RightButton, pos=point)
    adapter.show_menu(point)
    assert tuple(row.row_id for row in view.navigation.selected()) == before_ids
    assert expected not in before_ids
    view.grab().save(str(journey_artifacts / "ordinary-context-origin.png"))
    adapter._menu.grab().save(str(journey_artifacts / "ordinary-row-menu.png"))
    action = next(action for action in adapter._menu.actions() if action.text() == "See in original document")
    action.trigger()
    assert captured[-1].row_id == expected
    adapter._menu.close()
    qtbot.wait(20)
    QTest.mouseRelease(view.table.viewport(), Qt.RightButton, pos=point)
    QTest.keyClick(view.table, Qt.Key_Menu)
    menu = adapter._menu
    next(action for action in menu.actions() if action.text() == "See in original document").trigger()
    current = view.model.rows[proxy.mapToSource(view.table.currentIndex()).row()].row_id
    assert captured[-1].row_id == current
    menu.close()
    assert tuple(row.row_id for row in view.navigation.selected()) == before_ids
    assert (view.reason.toPlainText() if hasattr(view.reason, "toPlainText") else view.reason.text()) == before_reason
