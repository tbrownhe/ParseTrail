"""Presentation reuse must preserve explicit scope and detached financial facts."""

from collections import Counter
from datetime import date
from types import SimpleNamespace

from parsetrail.gui.v2_cash_activity_review import _ReviewModel
from parsetrail.gui.v2_global_review import ProfileReviewModel
from parsetrail.gui.v2_report_drilldown import _EntryModel
from parsetrail.gui.v2_review_navigation import ReviewNavigation
from parsetrail.gui.v2_transfer_workspace import V2TransferWorkspace
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QLabel, QTabBar, QTableView, QTableWidget, QWidget


def _cash_row(identifier, description, *, status="Ready for purpose review"):
    return SimpleNamespace(
        row_id=identifier,
        description=description,
        status=status,
        entry_key=None,
        date="2026-01-01",
        date_provenance="observed",
        amount_minor=-100,
        financial_account="Synthetic checking",
        tracking_scope="account_total",
        purpose=None,
        category_id=None,
    )


def test_filter_keeps_explicit_ids_and_focus_separate_without_selecting_new_rows(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = _ReviewModel((_cash_row("0", "alpha one"), _cash_row("1", "alpha two"), _cash_row("2", "beta")), owner)
    navigation = ReviewNavigation(owner, model, table)
    selection = table.selectionModel()
    selection.setCurrentIndex(navigation.proxy.index(0, 0), QItemSelectionModel.NoUpdate)
    navigation.select_ids(("0", "1"))
    # Staging has its own immutable-ID scope, including rows hidden by Find.
    model.set_staged({"0": object(), "1": object()}, {})
    navigation.search.setText("alpha")
    assert {row.row_id for row in navigation.selected()} == {"0", "1"}
    assert selection.currentIndex().data() == "2026-01-01"
    assert navigation.proxy.mapToSource(selection.currentIndex()).row() == 0
    table.sortByColumn(1, Qt.DescendingOrder)
    assert {row.row_id for row in navigation.selected()} == {"0", "1"}
    # Keep the deselected anchor only as focus, then preserve that distinction.
    navigation.select_ids(("1",))
    navigation.search.setText("alpha ")
    assert {row.row_id for row in navigation.selected()} == {"1"}
    assert navigation.proxy.mapToSource(selection.currentIndex()).row() == 0
    navigation.search.setText("beta")
    assert navigation.proxy.rowCount() == 1
    assert navigation.selected() == ()
    assert not selection.currentIndex().isValid()
    assert set(model.staged) == {"0", "1"}
    navigation.search.clear()
    assert navigation.selected() == ()
    navigation.search.setText("nothing matches")
    assert navigation.proxy.rowCount() == 0 and navigation.selected() == ()


def test_status_filter_drops_only_hidden_selection_without_selecting_replacement(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = _ReviewModel((_cash_row("ready", "alpha"), _cash_row("blocked", "beta", status="Needs account")), owner)
    navigation = ReviewNavigation(owner, model, table)
    navigation.select_ids(("ready", "blocked"))
    navigation.status_filter.setCurrentIndex(navigation.status_filter.findData("blocked"))
    assert {row.row_id for row in navigation.selected()} == {"blocked"}
    navigation.status_filter.setCurrentIndex(navigation.status_filter.findData("ready"))
    assert navigation.selected() == () and navigation.proxy.rowCount() == 1
    navigation.status_filter.setCurrentIndex(navigation.status_filter.findData("all"))
    assert navigation.selected() == ()


class _Visited:
    def __init__(self, values):
        self.values, self.visits = tuple(values), 0

    def __iter__(self):
        for value in self.values:
            self.visits += 1
            yield value


def test_transfer_tab_and_side_indexes_visit_each_edge_once():
    edges = _Visited(SimpleNamespace(outgoing_id=f"o{i}", incoming_id=f"i{i}") for i in range(1000))
    conflicts = _Visited(SimpleNamespace(outgoing_id=f"c{i}", incoming_id=f"d{i}") for i in range(1000))
    active = SimpleNamespace(outgoing_id="o0", incoming_id="i0", status="active")
    context = SimpleNamespace(
        snapshot=SimpleNamespace(items=(), candidates=edges, links=(active,)),
        plan=SimpleNamespace(conflicts=conflicts),
        tabs=SimpleNamespace(currentIndex=lambda: 1),
        _limit_reason=lambda: None,
    )
    V2TransferWorkspace._index_snapshot(context)
    assert edges.visits == conflicts.visits == 1000
    for i in range(1000):
        assert V2TransferWorkspace._in_tab(context, SimpleNamespace(id=f"c{i}", status="unmatched"))
        assert not V2TransferWorkspace._in_tab(context, SimpleNamespace(id=f"other{i}", status="unmatched"))
        assert context._candidates_by_side[f"o{i}"] == (edges.values[i],)
    assert edges.visits == conflicts.visits == 1000
    assert V2TransferWorkspace._link(context, SimpleNamespace(id="o0")) is active
    # A replacement result owns new indexes; prior sides/links cannot linger.
    context.plan = SimpleNamespace(conflicts=())
    context.snapshot = SimpleNamespace(items=(), candidates=(), links=())
    V2TransferWorkspace._index_snapshot(context)
    assert not context._candidates_by_side and not context._conflict_side_ids and not context._links_by_side


def test_transfer_prepared_union_is_built_once_and_manual_change_keeps_focus(qtbot):
    class CountSet(set):
        unions = 0

        def __ror__(self, other):
            self.unions += 1
            return set(other).union(self)

    owner = QWidget()
    qtbot.addWidget(owner)
    pairs = tuple(SimpleNamespace(outgoing_id=f"o{i}", incoming_id=f"i{i}") for i in range(1000))
    items = {
        identifier: SimpleNamespace(
            id=identifier,
            account_name=identifier,
            source_dates=(),
            posting_date="2026-01-01",
            date_provenance="observed",
            gross_minor=100,
        )
        for pair in pairs
        for identifier in (pair.outgoing_id, pair.incoming_id)
    }
    manual = CountSet()
    context = SimpleNamespace(
        plan=SimpleNamespace(ready_pairs=pairs[:-1], conflicts=(), missing_item_ids=()),
        snapshot=SimpleNamespace(candidates=pairs),
        _manual_pairs=manual,
        _included_pairs={("o0", "i0")},
        _items=items,
        prepared_counts=QLabel(owner),
        tabs=QTabBar(owner),
        _limit_reason=lambda: None,
        ready_table=QTableWidget(0, 5, owner),
        _update_batch_actions=lambda: None,
        _update_prepared_counts=lambda: None,
        _ready_selected=lambda: None,
    )
    V2TransferWorkspace._render_prepared(context)
    assert manual.unions == 1 and context.ready_table.rowCount() == 999
    context.ready_table.selectRow(500)
    manual.add(("o999", "i999"))
    V2TransferWorkspace._render_prepared(context)
    assert manual.unions == 2 and context.ready_table.rowCount() == 1000
    assert context.ready_table.currentRow() == 500
    assert context._included_pairs == {("o0", "i0")}


def test_group_cells_reuse_shown_aggregates_and_update_only_affected_counts(qapp):
    reads = Counter()

    class CountRow(SimpleNamespace):
        def __getattribute__(self, key):
            if not key.startswith("__"):
                reads[key] += 1
            return super().__getattribute__(key)

    rows = tuple(
        CountRow(
            row_id=str(i),
            description="Synthetic merchant",
            amount_minor=-100,
            financial_account="Synthetic checking",
            kind="cash",
            posting_date="2026-01-01",
            source_date="2026-01-01",
            row=SimpleNamespace(entry_key=None, purpose=None, category_id=None, status="Ready"),
        )
        for i in range(10000)
    )
    model = ProfileReviewModel()
    assert model.thread() == qapp.thread()
    try:
        model.replace(rows, grouped=True)
        prepared_order = model._sort_orders[(0, Qt.AscendingOrder)]
        reads.clear()
        for role in (Qt.DisplayRole, Qt.ToolTipRole, Qt.AccessibleTextRole):
            for column in range(7):
                assert model.data(model.index(0, column), role)
        assert not reads
        summary = model.nodes[0].values
        model.replace(rows, grouped=True, column=1)
        assert model.nodes[0].values is summary
        assert not reads["financial_account"] and not reads["amount_minor"]
        model.set_selected_ids({"0", "1"})
        model.staged = {"1": object(), "9999": object()}
        model.sync_staging()
        assert "2 of 10000 shown selected" in model.data(model.index(0, 6))
        assert "2 staged" in model.data(model.index(0, 6))
        model.replace(rows[:2], grouped=True)
        assert model._sort_orders[(0, Qt.AscendingOrder)] is prepared_order
        assert model.data(model.index(0, 2)) == "-$2.00 total"
        assert "2 of 2 shown selected" in model.data(model.index(0, 6))
        assert "1 staged" in model.data(model.index(0, 6))
        model.set_selected_ids({"1"})
        model.staged.clear()
        model.sync_staging()
        assert "1 of 2 shown selected" in model.data(model.index(0, 6))
        assert "0 staged" in model.data(model.index(0, 6))
    finally:
        model.deleteLater()


def test_report_cells_reuse_snapshot_indexes_and_discard_them_on_replacement(qapp):
    accounts = _Visited(SimpleNamespace(id=f"a{i}", name=f"Account {i}", kind="asset") for i in range(1000))
    sources = _Visited((f"row{i}", f"source{i}") for i in range(1000))
    effects = []
    entry = SimpleNamespace(
        key="entry",
        description="Synthetic entry",
        posting_date=date(2026, 1, 1),
        postings=(SimpleNamespace(account_id="a0"),),
    )

    def effect(_entry):
        effects.append(True)
        return -123

    result = SimpleNamespace(
        report=SimpleNamespace(accounts=accounts, source_rows=sources, resolution_items=()),
        entries=(entry,),
        effect_minor=effect,
    )
    model = _EntryModel()
    assert model.thread() == qapp.thread()
    try:
        model.replace(result)
        assert accounts.visits == sources.visits == 1000 and len(effects) == 1
        for _ in range(10):
            assert tuple(model.data(model.index(0, column)) for column in range(4)) == (
                "2026-01-01",
                "Synthetic entry",
                "-$1.23",
                "Account 0",
            )
        assert accounts.visits == sources.visits == 1000 and len(effects) == 1
        model.replace(None)
        assert model.rowCount() == 0 and not model.accounts and not model.source_rows and not model._display_rows
    finally:
        model.deleteLater()


def test_unchanged_modal_returns_preserve_inventory_and_reports_but_explicit_reload_reads(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.v2_profile_store import V2ProfileStore
    from parsetrail.gui.v2_account_anchors import V2AccountAnchors
    from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
    from PySide6.QtWidgets import QDialog

    from .test_v2_document_browser import _populated_workspace, wait_for_inventory
    from .test_v2_reports_responsiveness import wait_for_reports

    window = V2WorkspaceWindow(_populated_workspace(tmp_path))
    qtbot.addWidget(window)
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.REPORTS)
        reports = window._reports_view
        wait_for_reports(reports)
        positions = window._ensure_report_view(window.ACCOUNTS)
        wait_for_reports(positions)
        inventory, spending, values = window._document_summaries, reports.spending_report, positions.positions_report
        assert values is not None and values.accounts
        reads = []
        originals = {
            name: getattr(V2ProfileStore, name)
            for name in ("document_summaries", "reviewed_category_summary", "account_positions")
        }
        for name in originals:

            def read(store, *args, _name=name, **kwargs):
                reads.append(_name)
                return originals[_name](store, *args, **kwargs)

            monkeypatch.setattr(V2ProfileStore, name, read)

        def cancel(dialog):
            dialog.reject()
            return QDialog.Rejected

        monkeypatch.setattr(V2AccountAnchors, "exec", cancel)
        window._review_account_anchors()
        window._review_source_values()
        positions._open_selected_account_review()
        window.refresh(force=False)
        qtbot.wait(20)
        assert reads == []
        assert window._document_summaries is inventory
        assert reports.spending_report is spending and positions.positions_report is values
        window.refresh(force=True)
        wait_for_inventory(window)
        wait_for_reports(reports)
        assert reads.count("document_summaries") == reads.count("reviewed_category_summary") == 1
        assert positions.positions_report is None  # Hidden views defer their invalidated read.
        reads.clear()
        with V2ProfileStore.open(window.workspace.profile_path) as store:
            store.add_category_account("expense:new", "New synthetic category", "expense")
        window._refresh_changed_profile()
        wait_for_inventory(window)
        wait_for_reports(reports)
        assert "document_summaries" in reads and "reviewed_category_summary" in reads
    finally:
        window.close()
