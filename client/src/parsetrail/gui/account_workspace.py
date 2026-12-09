"""One selected-account workspace with lazy, generation-scoped service reads."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QItemSelectionModel, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.account_products import account_product
from parsetrail.core.institutions import institution_label
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.gui.account_activity import AccountActivity
from parsetrail.gui.account_overview import AccountOverview
from parsetrail.gui.profile_jobs import ProfileJobs


class _ScrollSafeDateEdit(QDateEdit):
    """Page scrolling must never silently edit an inspection date."""

    def wheelEvent(self, event):
        event.ignore()


class AccountList(QListWidget):
    """Programmatic single-account navigation is explicit; native Ctrl/Shift works.

    QListWidget's default setCurrentRow selection command adds a row in Extended
    mode. Existing navigation callers intend to open one account. Native event
    handling still follows Qt's usual extended-selection interaction.
    """

    def setCurrentRow(self, row, command=QItemSelectionModel.ClearAndSelect):  # noqa: N802
        super().setCurrentRow(row, command)

    def setCurrentItem(self, item, command=QItemSelectionModel.ClearAndSelect):  # noqa: N802
        super().setCurrentItem(item, command)


class _AccountPicker(QDialog):
    def __init__(self, accounts, selected, parent):
        super().__init__(parent)
        self.setWindowTitle("Select accounts to compare")
        self.resize(520, 460)
        layout = QVBoxLayout(self)
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Find accounts; checked choices are retained")
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)
        self.list = QListWidget(self)
        self.list.setAccessibleName("Accounts to include in comparison")
        for key, label in accounts:
            item = QListWidgetItem(label, self.list)
            item.setData(Qt.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if key in selected else Qt.Unchecked)
        layout.addWidget(self.list, 1)
        self.note = QLabel("Choose up to 12 accounts. One account opens its detailed workspace.", self)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_ids(self):
        return tuple(
            self.list.item(i).data(Qt.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.Checked
        )

    def _accept(self):
        if len(self.selected_ids()) > 12:
            self.note.setText("Choose at most 12 accounts; all checked choices are retained while you adjust them.")
        else:
            self.accept()

    def _filter(self, text):
        words = text.casefold().split()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(not all(word in item.text().casefold() for word in words))


class AccountWorkspace(QWidget):
    routeRequested = Signal(object)
    selectionChanged = Signal()
    OVERVIEW, ACTIVITY, DOCUMENTS = range(3)

    def __init__(self, workspace, accounts_list, browser, parent=None):
        super().__init__(parent)
        self.workspace, self.accounts_list, self.browser = workspace, accounts_list, browser
        self.account_id = None
        self.selected_ids = ()
        self._selection_initialized = False
        self._refreshing_accounts = False
        self._comparison = None
        self._return_comparison = None
        self._comparison_window = None
        self._comparison_mode = "overlay"
        self._active = False
        self._generation = 0
        self._syncing = False
        self._overview = None
        self._loaded = {}
        self._requested_keys = {}
        self._bundle_failed_key = None
        self._chart = None
        self._offset = 0
        self._activity_selection = None
        self._account_kind = "asset"
        self._saved_selection = None
        self._presentation_path = workspace.presentation_path("accounts-workspace.json")
        self._closed = False
        self._make_jobs()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        selection = QHBoxLayout()
        self.select_accounts = QPushButton("Select accounts…", self)
        self.select_accounts.setAccessibleName("Select one or more accounts to compare")
        self.select_accounts.clicked.connect(self._pick_accounts)
        selection.addWidget(self.select_accounts)
        self.selection_count = QLabel("Select an account", self)
        selection.addWidget(self.selection_count, 1)
        self.clear_selection = QPushButton("Clear selection", self)
        self.clear_selection.clicked.connect(self._clear_selection)
        selection.addWidget(self.clear_selection)
        self.back_comparison = QPushButton("Back to comparison", self)
        self.back_comparison.clicked.connect(self._back_to_comparison)
        self.back_comparison.hide()
        selection.addWidget(self.back_comparison)
        layout.addLayout(selection)
        self.compact_row = QWidget(self)
        compact = QHBoxLayout(self.compact_row)
        compact.setContentsMargins(0, 0, 0, 0)
        compact.addWidget(QLabel("Account"))
        self.selector = QComboBox(self.compact_row)
        self.selector.setAccessibleName("Selected account workspace")
        self.selector.setEditable(True)
        self.selector.setInsertPolicy(QComboBox.NoInsert)
        self.selector.lineEdit().setPlaceholderText("Find and select an account")
        self.selector.completer().setCompletionMode(QCompleter.PopupCompletion)
        self.selector.completer().setFilterMode(Qt.MatchContains)
        self.selector.completer().setCaseSensitivity(Qt.CaseInsensitive)
        self.selector.setMinimumContentsLength(15)
        self.selector.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        compact.addWidget(self.selector, 1)
        selection.insertWidget(0, self.compact_row, 1)
        self.splitter = QSplitter(Qt.Horizontal, self)
        self.account_pane = QWidget(self.splitter)
        account_layout = QVBoxLayout(self.account_pane)
        account_layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit(self.account_pane)
        self.search.setPlaceholderText("Find an account")
        self.search.setAccessibleName("Find an account")
        self.search.setClearButtonEnabled(True)
        account_layout.addWidget(self.search)
        account_layout.addWidget(accounts_list, 1)
        self.content = QWidget(self.splitter)
        content = QVBoxLayout(self.content)
        content.setContentsMargins(0, 0, 0, 0)
        self.identity = QLabel("Select an account", self.content)
        self.identity.setTextFormat(Qt.PlainText)
        self.identity.setWordWrap(True)
        self.identity.setStyleSheet("font-size: 16px; font-weight: 600")
        content.addWidget(self.identity)
        header = QHBoxLayout()
        header.addWidget(QLabel("Inspect as of (inclusive)"))
        self.as_of = _ScrollSafeDateEdit(QDate.currentDate(), self.content)
        self.as_of.setDisplayFormat("yyyy-MM-dd")
        self.as_of.setCalendarPopup(True)
        self.as_of.setDateRange(QDate(1, 1, 1), QDate.currentDate())
        self.as_of.setAccessibleName("Inclusive account inspection cutoff")
        header.addWidget(self.as_of)
        self.today_button = QPushButton("Today", self.content)
        self.today_button.setToolTip("Inspect through today and update the selected chart range")
        self.today_button.clicked.connect(self._inspect_today)
        header.addWidget(self.today_button)
        header.addStretch()
        content.addLayout(header)
        self.header_actions = header
        self.retry = QPushButton("Refresh", self.content)
        self.retry.setAccessibleName("Refresh selected account")
        self.retry.clicked.connect(self.invalidate)
        self.header_actions.addWidget(self.retry)
        self.tabs = QTabWidget(self.content)
        self.tabs.setAccessibleName("Selected account views")
        self.overview_scroll = QScrollArea(self.tabs)
        self.overview_scroll.setWidgetResizable(True)
        self.overview_body = QWidget(self.overview_scroll)
        self.overview_layout = QVBoxLayout(self.overview_body)
        self.overview_layout.setContentsMargins(6, 3, 6, 3)
        self.overview_layout.setSpacing(3)
        self.overview = AccountOverview(self.overview_body)
        self.overview_layout.addWidget(self.overview)
        range_row = QHBoxLayout()
        self.range_label = QLabel("Chart from", self.overview_body)
        range_row.addWidget(self.range_label)
        self.range_start = _ScrollSafeDateEdit(QDate.currentDate().addYears(-1), self.overview_body)
        self.range_start.setDisplayFormat("yyyy-MM-dd")
        self.range_start.setCalendarPopup(True)
        self.range_start.setDateRange(QDate(1, 1, 1), QDate(9999, 12, 31))
        self.range_start.setAccessibleName("Chart start date; headline cutoff is unchanged")
        range_row.addWidget(self.range_start)
        self.range_preset = QComboBox(self.overview_body)
        for label, days in (
            ("Past year", 365),
            ("Past 3 months", 90),
            ("Past 5 years", 1825),
            ("All available dates", None),
            ("Custom", -1),
        ):
            self.range_preset.addItem(label, days)
        range_row.addWidget(self.range_preset)
        range_row.addStretch()
        content.addLayout(range_row)
        self.chart_host = QVBoxLayout()
        self.overview_layout.addLayout(self.chart_host)
        self.overview.layout.removeWidget(self.overview.attention)
        self.overview_layout.addWidget(self.overview.attention)
        self.overview_scroll.setWidget(self.overview_body)
        self.activity = AccountActivity(self.tabs)
        self.tabs.addTab(self.overview_scroll, "Overview")
        self.tabs.addTab(self.activity, "Activity")
        self.tabs.addTab(browser, "Documents")
        self.view_stack = QStackedWidget(self.content)
        self.view_stack.addWidget(self.tabs)
        content.addWidget(self.view_stack, 1)
        self.splitter.addWidget(self.account_pane)
        self.splitter.addWidget(self.content)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([210, 900])
        layout.addWidget(self.splitter, 1)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_presentation)
        self._read_timer = QTimer(self)
        self._read_timer.setSingleShot(True)
        self._read_timer.timeout.connect(self._load_active)
        self.selector.currentIndexChanged.connect(self._selected)
        accounts_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        accounts_list.itemSelectionChanged.connect(self._selection_changed)
        accounts_list.currentItemChanged.connect(self._sync_selector)
        self.search.textChanged.connect(self._filter_accounts)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.as_of.dateChanged.connect(self._cutoff_changed)
        self.range_start.dateChanged.connect(self._range_changed)
        self.range_preset.currentIndexChanged.connect(self._preset_changed)
        self.activity.pageRequested.connect(self._page_requested)
        self.activity.filterChanged.connect(self._filter_changed)
        self.activity.routeRequested.connect(self.routeRequested)
        self.overview.routeRequested.connect(self.routeRequested)
        self._read_presentation()

    def _make_jobs(self):
        self.jobs = {}
        for kind in ("overview", "history", "activity", "comparison"):
            controller = ProfileJobs(
                self, self.workspace.profile_path, preferences_paths=self.workspace.preferences_paths
            )
            controller.completed.connect(self._completed)
            controller.failed.connect(self._failed)
            self.jobs[kind] = controller

    def sync_accounts(self):
        item = self.accounts_list.currentItem()
        selected = (
            self.selected_ids
            if self._selection_initialized
            else ((item.data(Qt.UserRole),) if item else (self._saved_selection,) if self._saved_selection else ())
        )
        if not self._selection_initialized and not selected and self.accounts_list.count():
            selected = (self.accounts_list.item(0).data(Qt.UserRole),)
        self._syncing = True
        self.selector.clear()
        for row in range(self.accounts_list.count()):
            item = self.accounts_list.item(row)
            self.selector.addItem(item.text().replace("\n", " · "), item.data(Qt.UserRole))
            item.setSelected(item.data(Qt.UserRole) in selected)
            if selected and item.data(Qt.UserRole) == selected[0]:
                self.accounts_list.setCurrentItem(item, QItemSelectionModel.NoUpdate)
        index = self.selector.findData(selected[0] if len(selected) == 1 else None)
        self.selector.setCurrentIndex(index)
        if not selected:
            self.accounts_list.setCurrentRow(-1, QItemSelectionModel.NoUpdate)
        self._syncing = False
        self._refreshing_accounts = False
        self._apply_selection(tuple(selected), force=True)
        self._filter_accounts()

    def begin_account_refresh(self):
        self._refreshing_accounts = True

    def _account_names(self):
        return {
            self.accounts_list.item(i).data(Qt.UserRole): self.accounts_list.item(i).text().replace("\n", " · ")
            for i in range(self.accounts_list.count())
        }

    def _selection_changed(self):
        if not self._syncing and not self._refreshing_accounts:
            ids = tuple(
                self.accounts_list.item(i).data(Qt.UserRole)
                for i in range(self.accounts_list.count())
                if self.accounts_list.item(i).isSelected()
            )
            self._return_comparison = None
            self._apply_selection(ids)

    def set_selected_ids(self, identities, *, remember=False):
        self._syncing = True
        try:
            for i in range(self.accounts_list.count()):
                item = self.accounts_list.item(i)
                item.setSelected(item.data(Qt.UserRole) in identities)
                if identities and item.data(Qt.UserRole) == identities[0]:
                    self.accounts_list.setCurrentItem(item, QItemSelectionModel.NoUpdate)
            if not identities:
                self.accounts_list.setCurrentRow(-1)
        finally:
            self._syncing = False
        if not remember:
            self._return_comparison = None
        self._apply_selection(tuple(identities))

    def _clear_selection(self):
        self.set_selected_ids(())

    def _pick_accounts(self):
        names = self._account_names()
        for key in self.selected_ids:
            names.setdefault(key, key + " · currently unavailable")
        dialog = _AccountPicker(tuple(names.items()), self.selected_ids, self)
        try:
            if dialog.exec() == QDialog.Accepted:
                self.set_selected_ids(dialog.selected_ids())
        finally:
            dialog.deleteLater()

    def _apply_selection(self, identities, *, force=False):
        if identities == self.selected_ids and not force:
            return
        self.selected_ids = identities
        self._selection_initialized = True
        self.selection_count.setText(
            f"{len(identities)} account(s) selected"
            + (" · Ctrl/Shift-click to compare" if self.width() >= 1000 else "")
        )
        self.clear_selection.setEnabled(bool(identities))
        self.back_comparison.setVisible(self._return_comparison is not None)
        if len(identities) <= 1:
            self.view_stack.setCurrentWidget(self.tabs)
            if self._comparison is not None:
                self._comparison.dismiss_point_actions()
            item = next(
                (
                    self.accounts_list.item(i)
                    for i in range(self.accounts_list.count())
                    if identities and self.accounts_list.item(i).data(Qt.UserRole) == identities[0]
                ),
                None,
            )
            self._select_single_account(item)
        else:
            self.account_id = None
            self._generation += 1
            self._loaded.clear()
            self._requested_keys.clear()
            self.browser.set_active(False)
            if self._chart is not None:
                self._chart.dismiss_point_actions()
            for controller in self.jobs.values():
                controller.cancel_reads()
            comparison = self._ensure_comparison()
            comparison.set_loading(identities, self._account_names())
            self.identity.setText(f"Compare {len(identities)} accounts")
            self.view_stack.setCurrentWidget(comparison)
            self._schedule()
        self.selector.setEnabled(len(identities) <= 1)
        self.compact_row.setVisible(self.width() < 1000 and len(identities) <= 1)
        self.selectionChanged.emit()
        self._save_timer.start(250)

    def _ensure_comparison(self):
        if self._comparison is None:
            from parsetrail.gui.account_comparison import AccountComparison

            self._comparison = AccountComparison(self.view_stack)
            self._comparison.mode.setCurrentIndex(self._comparison.mode.findData(self._comparison_mode))
            self._comparison.routeRequested.connect(self.routeRequested)
            self._comparison.openAccountRequested.connect(self._open_comparison_account)
            self._comparison.presentationChanged.connect(self._comparison_presentation_changed)
            self.view_stack.addWidget(self._comparison)
        return self._comparison

    def _comparison_presentation_changed(self):
        self._comparison_window = self._comparison.visible_window()
        self._comparison_mode = self._comparison.mode.currentData()
        self._save_timer.start(250)

    def _open_comparison_account(self, identity):
        self._return_comparison = (
            self.selected_ids,
            self._comparison.visible_window(),
            self._comparison.mode.currentData(),
            self.as_of.date(),
            self.range_start.date(),
            self.range_preset.currentData(),
        )
        self.set_selected_ids((identity,), remember=True)
        self.tabs.setCurrentIndex(self.OVERVIEW)

    def _back_to_comparison(self):
        if self._return_comparison is None:
            return
        identities, window, mode, cutoff, start, preset = self._return_comparison
        controls = (self.as_of, self.range_start, self.range_preset)
        blocked = [control.blockSignals(True) for control in controls]
        try:
            self.as_of.setDate(cutoff)
            self.range_start.setDate(start)
            self.range_preset.setCurrentIndex(self.range_preset.findData(preset))
        finally:
            for control, previous in zip(controls, blocked, strict=True):
                control.blockSignals(previous)
        self._range_changed(custom=False)
        self._comparison_window, self._comparison_mode = window, mode
        self._return_comparison = None
        self.set_selected_ids(identities, remember=True)

    def _sync_selector(self, *_args):
        item = self.accounts_list.currentItem()
        previous = self._syncing
        self._syncing = True
        try:
            self.selector.setCurrentIndex(self.selector.findData(item.data(Qt.UserRole) if item else None))
        finally:
            self._syncing = previous

    def _selected(self, index):
        if self._syncing:
            return
        identity = self.selector.itemData(index)
        for row in range(self.accounts_list.count()):
            if self.accounts_list.item(row).data(Qt.UserRole) == identity:
                self.set_selected_ids((identity,))
                break

    def _filter_accounts(self, *_args):
        words = self.search.text().casefold().split()
        for row in range(self.accounts_list.count()):
            item = self.accounts_list.item(row)
            # Searching never implicitly changes the selected account.
            item.setHidden(not all(word in item.text().casefold() for word in words))

    def select_account(self, item):
        if self._syncing or self._refreshing_accounts:
            return
        selected = tuple(
            self.accounts_list.item(i).data(Qt.UserRole)
            for i in range(self.accounts_list.count())
            if self.accounts_list.item(i).isSelected()
        )
        self._apply_selection(selected)

    def _select_single_account(self, item):
        identity = item.data(Qt.UserRole) if item else None
        if item is not None and identity == self.account_id:
            tangible = item is not None and item.data(Qt.UserRole + 1) == "tangible_asset"
            self.browser.set_account(identity if not tangible else None, item.text().split("\n", 1)[0] if item else "")
            return
        self.account_id = identity
        self.overview_scroll.verticalScrollBar().setValue(0)
        self._saved_selection = identity
        self._generation += 1
        self._loaded.clear()
        self._requested_keys.clear()
        self._offset = 0
        self._overview = None
        for controller in self.jobs.values():
            controller.cancel_reads()
        tangible = item is not None and item.data(Qt.UserRole + 1) == "tangible_asset"
        self._account_kind = item.data(Qt.UserRole + 2) if item else "asset"
        self._activity_selection = None
        self.activity.set_kinds(
            ("acquisition", "valuation", "ownership")
            if tangible
            else (
                "source_activity",
                "investment_activity",
                "portfolio_observation",
                "journal",
                "dated_value",
                "lifecycle",
                "opening",
            )
        )
        if tangible and self.tabs.currentIndex() == self.DOCUMENTS:
            self.tabs.setCurrentIndex(self.OVERVIEW)
        self.tabs.setTabVisible(self.DOCUMENTS, not tangible)
        self.identity.setText(item.text().replace("\n", " · ") if item else "Select an account")
        self.overview.set_message(
            "Loading account facts…" if identity else "No account selected. Add an account from More to begin."
        )
        self.activity.set_loading("Select Activity to load this account." if identity else "No account selected.")
        if self._chart is not None:
            self._chart.clear()
        self.browser.set_account(identity if not tangible else None, item.text().split("\n", 1)[0] if item else "")
        self._schedule()
        self._save_timer.start(250)

    def set_active(self, active):
        self._active = active
        self.browser.set_active(active and len(self.selected_ids) <= 1 and self.tabs.currentIndex() == self.DOCUMENTS)
        if active:
            self._schedule()
        else:
            if self._chart is not None:
                self._chart.dismiss_point_actions()
            if self._comparison is not None:
                self._comparison.dismiss_point_actions()
            self._read_timer.stop()
            self._requested_keys.clear()
            for controller in self.jobs.values():
                controller.cancel_reads()

    def invalidate(self):
        if self._comparison is not None:
            self._comparison.set_loading(self.selected_ids, self._account_names())
        if self._chart is not None:
            self._chart.set_loading()
        self._generation += 1
        self._loaded.clear()
        self._requested_keys.clear()
        if self.account_id:
            self.overview.set_message("Refreshing account facts…")
            self.activity.status.setText("Refreshing account activity…")
        for controller in self.jobs.values():
            controller.cancel_reads()
        self._schedule()

    def _schedule(self):
        if self._active and not self._closed:
            self._read_timer.start(0)

    def _tab_changed(self, *_args):
        if self._chart is not None and self.tabs.currentIndex() != self.OVERVIEW:
            self._chart.dismiss_point_actions()
        self.browser.set_active(
            self._active and len(self.selected_ids) <= 1 and self.tabs.currentIndex() == self.DOCUMENTS
        )
        self._schedule()
        self._save_timer.start(250)

    def _cutoff_changed(self, *_args):
        self._preset_changed()
        self.invalidate()
        self._save_timer.start(250)

    def _inspect_today(self):
        # Refresh the limit for a window that has remained open past midnight.
        today = QDate.currentDate()
        self.as_of.setMaximumDate(today)
        self.as_of.setDate(today)

    def _preset_changed(self, *_args):
        preset = self.range_preset.currentData()
        if preset in (365, 90, 1825):
            cutoff = self.as_of.date()
            start = cutoff.addMonths(-3) if preset == 90 else cutoff.addYears(-1 if preset == 365 else -5)
            if not start.isValid() or start.year() < 1:
                start = QDate(1, 1, 1)
            self.range_start.blockSignals(True)
            self.range_start.setDate(start)
            self.range_start.blockSignals(False)
        self._range_changed(custom=False)

    def _history_start(self):
        return date.min if self.range_preset.currentData() is None else self.range_start.date().toPython()

    def _range_changed(self, *_args, custom=True):
        if self._chart is not None:
            self._chart.set_loading()
        if custom:
            self.range_preset.blockSignals(True)
            self.range_preset.setCurrentIndex(self.range_preset.findData(-1))
            self.range_preset.blockSignals(False)
        all_available = self.range_preset.currentData() is None
        self.range_start.setVisible(not all_available)
        self.range_label.setText("Chart range" if all_available else "Chart from")
        self._loaded.pop("history", None)
        self._loaded.pop("comparison", None)
        self._requested_keys.pop("comparison", None)
        self._comparison_window = None
        if self._comparison is not None:
            self._comparison.set_loading(self.selected_ids, self._account_names())
        self.jobs["comparison"].cancel_reads()
        self._requested_keys.pop("history", None)
        if self._requested_keys.pop("bundle", None) is not None:
            self.jobs["overview"].cancel_reads()
        self.jobs["history"].cancel_reads()
        self._schedule()
        self._save_timer.start(250)

    def _page_requested(self, offset):
        self._offset = offset
        self._loaded.pop("activity", None)
        self._requested_keys.pop("activity", None)
        self._schedule()

    def _filter_changed(self):
        self._page_requested(0)

    def _key(self, kind):
        return (
            kind,
            self._generation,
            self.selected_ids if kind == "comparison" else self.account_id,
            self.as_of.date().toPython(),
            self._history_start() if kind in ("history", "bundle", "comparison") else None,
            self._offset if kind == "activity" else None,
            self.activity.kind.currentData() if kind == "activity" else None,
        )

    def _submit(self, kind, command):
        key = self._key(kind)
        if kind == "overview" and self._requested_keys.get("bundle") == self._key("bundle"):
            return
        if self._loaded.get(kind) == key or self._requested_keys.get(kind) == key:
            return
        self._requested_keys[kind] = key
        self.jobs[kind].submit(key, command)

    def _load_active(self):
        if not self._active or self._closed:
            return
        cutoff = self.as_of.date().toPython()
        if len(self.selected_ids) > 1:
            comparison = self._ensure_comparison()
            if len(self.selected_ids) > 12:
                comparison.set_error(
                    "Choose at most 12 accounts for a readable comparison.", self.selected_ids, self._account_names()
                )
                return
            if self._history_start() > cutoff:
                comparison.set_error(
                    "Choose a chart start on or before the inspection cutoff.", self.selected_ids, self._account_names()
                )
                return
            self._submit(
                "comparison",
                StoreCommand(
                    "account_comparison_snapshot",
                    (self.selected_ids,),
                    {
                        "start": self._history_start(),
                        "end": cutoff + timedelta(days=1),
                        "as_of": cutoff,
                        "point_budget": 40000,
                    },
                ),
            )
            return
        if self.account_id is None:
            return
        tab = self.tabs.currentIndex()
        if tab == self.OVERVIEW:
            chart = self._ensure_chart()
            start = self._history_start()
            if start > cutoff:
                chart.set_error("Choose a chart start on or before the inspection cutoff.")
                self._submit(
                    "overview", StoreCommand("account_overview_snapshot", (self.account_id,), {"as_of": cutoff})
                )
                return
            bundle_key = self._key("bundle")
            if (
                self._loaded.get("overview") != self._key("overview")
                and self._loaded.get("history") != self._key("history")
                and self._bundle_failed_key != bundle_key
            ):
                if self._requested_keys.get("bundle") != bundle_key:
                    self.jobs["overview"].cancel_reads()
                    self.jobs["history"].cancel_reads()
                    self._requested_keys.pop("overview", None)
                    self._requested_keys.pop("history", None)
                    self._requested_keys["bundle"] = bundle_key
                    chart.set_loading()
                    self.jobs["overview"].submit(
                        bundle_key,
                        CompoundCommand(
                            "account_workspace_overview",
                            (self.account_id,),
                            {"as_of": cutoff, "start": start, "end": cutoff + timedelta(days=1), "point_budget": 10000},
                        ),
                    )
                return
            self._submit("overview", StoreCommand("account_overview_snapshot", (self.account_id,), {"as_of": cutoff}))
            if self._bundle_failed_key == bundle_key:
                return
            if self._loaded.get("history") != self._key("history"):
                chart.set_loading()
            self._submit(
                "history",
                StoreCommand(
                    "account_history_snapshot",
                    (self.account_id,),
                    {"start": start, "end": cutoff + timedelta(days=1), "as_of": cutoff, "point_budget": 10000},
                ),
            )
        elif tab == self.ACTIVITY:
            self._submit("overview", StoreCommand("account_overview_snapshot", (self.account_id,), {"as_of": cutoff}))
            if self._loaded.get("activity") != self._key("activity"):
                self._activity_selection = self.activity.selected_id() or self._activity_selection
                self.activity.set_loading()
            self._submit(
                "activity",
                StoreCommand(
                    "account_activity_page",
                    (self.account_id,),
                    {
                        "as_of": cutoff,
                        "offset": self._offset,
                        "limit": 100,
                        "kinds": self.activity.kind.currentData() or (),
                    },
                ),
            )
        else:
            self._submit("overview", StoreCommand("account_overview_snapshot", (self.account_id,), {"as_of": cutoff}))

    def _ensure_chart(self):
        if self._chart is None:
            from parsetrail.gui.account_charts import AccountHistoryChart

            self._chart = AccountHistoryChart(self.overview_body)
            self._chart.set_plot_height(180 if self.width() < 1000 else 240)
            self._chart.routeRequested.connect(self.routeRequested)
            self.chart_host.addWidget(self._chart)
        return self._chart

    def _completed(self, key, result):
        kind = key[0]
        if self._closed or key != self._key(kind) or not self._active:
            return
        self._requested_keys.pop(kind, None)
        if kind == "bundle":
            overview, history = result
            self._completed(self._key("overview"), overview)
            self._completed(self._key("history"), history)
            return
        self._loaded[kind] = key
        if kind == "comparison":
            self._ensure_comparison().mode.blockSignals(True)
            self._comparison.mode.setCurrentIndex(self._comparison.mode.findData(self._comparison_mode))
            self._comparison.mode.blockSignals(False)
            self._ensure_comparison().set_snapshot(result, window=self._comparison_window)
        elif kind == "overview":
            self._overview = result
            self.overview.set_snapshot(result)
            account = result.account
            product = account_product(account.product_type).label if account.product_type else account.kind.capitalize()
            institution = getattr(result, "institution_name", None) or institution_label(account.institution_key)
            self.identity.setText(f"{account.name} · {product} · {institution}")
            self.identity.setToolTip(
                f"Account {result.account_id} · {result.currency} · {result.tracking_scope.replace('_', ' ')}"
            )
        elif kind == "history":
            self._ensure_chart().set_snapshot(result, document_titles=self.browser.document_titles())
        else:
            self.activity.set_snapshot(
                result,
                kind=self._account_kind,
                currency=self._overview.currency if self._overview else "USD",
                selected_id=self._activity_selection,
            )

    def _failed(self, key, error):
        kind = key[0]
        if self._closed or key != self._key(kind) or not self._active:
            return
        self._loaded.pop(kind, None)
        self._requested_keys.pop(kind, None)
        if kind == "comparison":
            self._ensure_comparison().set_error(
                "Comparison unavailable: " + str(error), self.selected_ids, self._account_names()
            )
            return
        if kind == "bundle":
            self._bundle_failed_key = key
            self.overview.set_message("Loading account facts; optional history is unavailable…")
            self._ensure_chart().set_error(
                f"History unavailable: {error}. Refresh the account or change the chart range to retry."
            )
            self._submit(
                "overview",
                StoreCommand("account_overview_snapshot", (self.account_id,), {"as_of": self.as_of.date().toPython()}),
            )
            return
        message = f"{kind.capitalize()} unavailable: {error}. Switch tabs or inspect again to retry."
        if kind == "overview":
            self.overview.set_message(message)
        elif kind == "history":
            self._ensure_chart().set_error(message)
        else:
            self.activity.set_loading(message)

    def _read_presentation(self):
        state = {}
        try:
            path = Path(self._presentation_path)
            if not path.is_symlink() and path.stat().st_size <= 4096:
                saved = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    state = saved
        except (OSError, ValueError, TypeError):
            pass
        # Restore the complete presentation before any control can schedule a read
        # or turn a restored relative range into Custom. Always derive relative
        # starts, including when the preset's combo index did not change.
        controls = (self.tabs, self.as_of, self.range_start, self.range_preset)
        blocked = [control.blockSignals(True) for control in controls]
        try:
            self.as_of.setMaximumDate(QDate.currentDate())
            self._saved_selection = state.get("account") if isinstance(state.get("account"), str) else None
            identities = state.get("accounts")
            if (
                isinstance(identities, list)
                and len(identities) <= 100
                and all(isinstance(key, str) and key for key in identities)
            ):
                self.selected_ids = tuple(dict.fromkeys(identities))
                self._selection_initialized = True
            self._comparison_mode = (
                state.get("comparison_mode") if state.get("comparison_mode") in {"overlay", "stacked"} else "overlay"
            )
            window = state.get("comparison_window")
            if (
                isinstance(window, list)
                and len(window) == 2
                and all(type(n) in (float, int) for n in window)
                and window[0] < window[1]
            ):
                self._comparison_window = tuple(window)
            tab = state.get("tab", 0)
            self.tabs.setCurrentIndex(tab if type(tab) is int and 0 <= tab <= 2 else 0)
            for key, control in (("as_of", self.as_of), ("start", self.range_start)):
                try:
                    value = date.fromisoformat(state.get(key, ""))
                    control.setDate(QDate(value.year, value.month, value.day))
                except (ValueError, TypeError):
                    pass
            preset = state.get("preset", self.range_preset.currentData())
            index = self.range_preset.findData(preset)
            self.range_preset.setCurrentIndex(index if index >= 0 else self.range_preset.findData(-1))
        finally:
            for control, was_blocked in zip(controls, blocked, strict=True):
                control.blockSignals(was_blocked)
        saved_window = self._comparison_window
        self._preset_changed()
        self._comparison_window = saved_window

    def _save_presentation(self):
        path = Path(self._presentation_path)
        if path.is_symlink():
            return
        name = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(prefix="accounts-presentation-", suffix=".tmp", dir=path.parent)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(
                    {
                        "account": self.account_id,
                        "accounts": self.selected_ids,
                        "comparison_mode": self._comparison.mode.currentData()
                        if self._comparison
                        else self._comparison_mode,
                        "comparison_window": self._comparison.visible_window()
                        if self._comparison
                        else self._comparison_window,
                        "tab": self.tabs.currentIndex(),
                        "start": self.range_start.date().toPython().isoformat(),
                        "preset": self.range_preset.currentData(),
                        "as_of": self.as_of.date().toPython().isoformat(),
                    },
                    stream,
                )
            os.replace(name, path)
        except OSError:
            pass
        finally:
            if name is not None:
                Path(name).unlink(missing_ok=True)

    def shutdown(self):
        if self._chart is not None:
            self._chart.dismiss_point_actions()
        if self._comparison is not None:
            self._comparison.dismiss_point_actions()
        self._closed = True
        self._active = False
        self._read_timer.stop()
        self._save_timer.stop()
        self._save_presentation()
        for controller in self.jobs.values():
            controller.close()

    def set_workspace(self, workspace):
        if self._chart is not None:
            self._chart.clear()
        if self._comparison is not None:
            self._comparison.set_loading()
        for controller in self.jobs.values():
            controller.close()
            controller.deleteLater()
        self.workspace = workspace
        self._presentation_path = workspace.presentation_path("accounts-workspace.json")
        self._closed = False
        self.account_id = self._saved_selection = None
        self.selected_ids = ()
        self._selection_initialized = False
        self._return_comparison = None
        self._comparison_window = None
        self._generation += 1
        self._loaded.clear()
        self._requested_keys.clear()
        self._make_jobs()
        controls = (self.tabs, self.as_of, self.range_start, self.range_preset)
        blocked = [control.blockSignals(True) for control in controls]
        try:
            self.tabs.setCurrentIndex(self.OVERVIEW)
            self.as_of.setMaximumDate(QDate.currentDate())
            self.as_of.setDate(QDate.currentDate())
            self.range_preset.setCurrentIndex(0)
        finally:
            for control, was_blocked in zip(controls, blocked, strict=True):
                control.blockSignals(was_blocked)
        self.search.clear()
        self._read_presentation()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = self.width() < 1000
        self.compact_row.setVisible(stacked and len(self.selected_ids) <= 1)
        self.account_pane.setVisible(not stacked)
        self.browser.set_stacked(self.width() < 700)
        if self._chart is not None:
            self._chart.set_plot_height(180 if self.width() < 1000 else 240)
