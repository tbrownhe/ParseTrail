"""Presentation reuse must preserve explicit scope and detached financial facts."""

from types import SimpleNamespace

from parsetrail.gui.v2_cash_activity_review import _ReviewModel
from parsetrail.gui.v2_review_navigation import ReviewNavigation
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QTableView, QWidget


def _cash_row(identifier, description, *, status="Ready for purpose review"):
    return SimpleNamespace(
        row_id=identifier,
        description=description,
        status=status,
        entry_key=None,
        date="2026-01-01",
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
