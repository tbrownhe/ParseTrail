"""Statement search scopes project actual cells without widening review authority."""

from types import SimpleNamespace

import pytest
from parsetrail.gui.card_purchase_review import _CardRowsModel
from parsetrail.gui.cash_activity_review import _ReviewModel
from parsetrail.gui.review_navigation import ReviewNavigation
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication, QTableView, QVBoxLayout, QWidget
from shiboken6 import isValid


def _row(identifier, description, account="Synthetic REI card", *, amount=-1200, reviewed=False):
    return SimpleNamespace(
        row_id=identifier,
        description=description,
        financial_account=account,
        amount_minor=amount,
        date="2026-12-01",
        source_date="2026-12-01",
        posting_candidate="2026-12-01",
        date_provenance="observed",
        tracking_scope="account_total",
        entry_key="saved-entry" if reviewed else None,
        status="Reviewed" if reviewed else "Ready for purpose review",
        purpose="expense" if reviewed else None,
        category_id=None,
    )


@pytest.fixture(params=(_ReviewModel, _CardRowsModel), ids=("cash", "card"))
def statement_navigation(request, qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.setWindowTitle("Synthetic statement transaction search")
    layout = QVBoxLayout(host)
    table = QTableView(host)
    rows = (
        _row("merchant", "REI hiking boots"),
        _row("account-only", "Grocery market", amount=-995),
        _row("other-account", "rei gift card", "Synthetic checking", amount=-2500),
        _row("reviewed", "REI refund", reviewed=True),
    )
    model = request.param(rows, host)
    navigation = ReviewNavigation(host, model, table)
    layout.addWidget(navigation)
    layout.addWidget(table)
    yield host, model, table, navigation
    navigation.detach()
    host.close()
    host.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(host)


def _visible(navigation):
    return tuple(
        navigation.model.rows[navigation.proxy.mapToSource(navigation.proxy.index(index, 0)).row()].row_id
        for index in range(navigation.proxy.rowCount())
    )


def _field(navigation, identifier):
    index = navigation.search_field.findData(identifier)
    assert index >= 0
    navigation.search_field.setCurrentIndex(index)


def test_description_default_and_actual_column_choices(statement_navigation):
    _host, model, _table, navigation = statement_navigation
    assert navigation.search_field.currentData() == "description"
    assert tuple(navigation.search_field.itemData(i) for i in range(navigation.search_field.count())) == (
        *model.COLUMN_IDS,
        None,
    )
    assert tuple(navigation.search_field.itemText(i) for i in range(model.columnCount())) == tuple(model.HEADERS)
    navigation.search.setText("REI")
    assert _visible(navigation) == ("merchant", "other-account")
    navigation.search.setText(" HIKING rei ")
    assert _visible(navigation) == ("merchant",)
    navigation.search.setText("rei synthetic")
    assert _visible(navigation) == ()
    _field(navigation, "account")
    assert _visible(navigation) == ("merchant", "account-only")
    assert navigation.search.placeholderText() == "Search account"
    _field(navigation, None)
    assert _visible(navigation) == ("merchant", "account-only", "other-account")
    navigation.search.clear()
    assert len(_visible(navigation)) == 3
    navigation.status_filter.setCurrentIndex(navigation.status_filter.findData("reviewed"))
    navigation.search.setText("rei")
    assert _visible(navigation) == ("reviewed",)


def test_field_switch_keeps_only_visible_explicit_ids_and_hidden_staging(statement_navigation):
    _host, model, table, navigation = statement_navigation
    _field(navigation, None)
    navigation.search.setText("rei")
    navigation.select_ids(("merchant", "account-only"))
    model.set_staged({"account-only": object()}, {"account-only": "Synthetic staged choice"})
    table.sortByColumn(model.COLUMN_IDS.index("source_amount"), Qt.DescendingOrder)
    _field(navigation, "description")
    assert tuple(row.row_id for row in navigation.selected()) == ("merchant",)
    assert tuple(model.staged) == ("account-only",)
    assert table.horizontalHeader().sortIndicatorSection() == model.COLUMN_IDS.index("source_amount")
    assert _visible(navigation) == ("merchant", "other-account")
    _field(navigation, "account")
    assert tuple(row.row_id for row in navigation.selected()) == ("merchant",)
    assert _visible(navigation) == ("account-only", "merchant")
    navigation.search.setText("does not exist")
    assert navigation.selected() == ()
    navigation.search.clear()
    assert navigation.selected() == ()
    assert tuple(model.staged) == ("account-only",)


def test_fields_use_formatted_cells_and_compose_with_status_and_tags(statement_navigation):
    _host, _model, _table, navigation = statement_navigation
    _field(navigation, "source_amount")
    navigation.search.setText("-$9.95")
    assert _visible(navigation) == ("account-only",)
    navigation.proxy.tag_accepts = lambda row_id: row_id != "account-only"
    navigation._filter()
    assert _visible(navigation) == ()
    navigation.proxy.tag_accepts = None
    _field(navigation, "state")
    navigation.search.setText("Ready review")
    assert len(_visible(navigation)) == 3
    navigation.status_filter.setCurrentIndex(navigation.status_filter.findData("reviewed"))
    assert _visible(navigation) == ()
    navigation.search.setText("Reviewed")
    assert _visible(navigation) == ("reviewed",)


def test_reveal_clears_query_and_status_without_changing_field(statement_navigation):
    _host, _model, _table, navigation = statement_navigation
    _field(navigation, "account")
    navigation.search.setText("missing account")
    assert navigation.reveal_row("reviewed")
    QApplication.processEvents()
    assert navigation.search.text() == ""
    assert navigation.search_field.currentData() == "account"
    assert navigation.status_filter.currentData() == "all"
    assert tuple(row.row_id for row in navigation.selected()) == ("reviewed",)


def test_narrow_native_layout_and_keyboard_search(statement_navigation, qtbot, journey_artifacts):
    host, _model, table, navigation = statement_navigation
    host.resize(900, 400)
    host.show()
    host.activateWindow()
    table.setFocus()
    QApplication.processEvents()
    qtbot.waitUntil(host.isActiveWindow)
    qtbot.keyClick(table, Qt.Key_F, Qt.ControlModifier)
    qtbot.waitUntil(navigation.search.hasFocus)
    assert navigation.search_field.accessibleName() == "Source transaction search field"
    assert navigation.search_field.focusPolicy() == Qt.WheelFocus
    assert navigation.search.width() >= 200
    assert navigation.search_field.width() >= navigation.search_field.sizeHint().width()
    assert navigation.rect().contains(navigation.next_button.geometry())
    assert host.width() == 900
    table.resizeColumnsToContents()
    assert host.grab().save(str(journey_artifacts / "statement-search-description-900.png"))
    navigation.search.setText("rei")
    _field(navigation, "account")
    assert host.grab().save(str(journey_artifacts / "statement-search-account-900.png"))
