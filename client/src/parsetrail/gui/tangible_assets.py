"""Named tangible assets and independent, optional nonposting value estimates."""

from datetime import date
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_store import FinancialAccount
from parsetrail.gui.account_anchors import _typed_minor
from parsetrail.gui.asset_value_form import AssetValueForm, annual_rate, rate_text
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, set_field_state, set_status
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.profile_jobs import ProfileJobs


class _ValueItem(QTableWidgetItem):
    def __init__(self, text, value):
        super().__init__(text)
        self.setData(Qt.UserRole, value)
        self.setToolTip(text)

    def __lt__(self, other):
        left, right = self.data(Qt.UserRole), other.data(Qt.UserRole)
        return (left is not None, left or 0) < (right is not None, right or 0)


class TangibleAssets(QDialog):
    """One-shot dialog, disposed by its caller; financial mutations stay in services."""

    def __init__(
        self, workspace=None, parent=None, *, profile_path=None, preferences_paths=None, value_date=None, as_of=None
    ):
        if (workspace is None) == (profile_path is None):
            raise ValueError("Provide a workspace or an explicit profile path.")
        if workspace is None and preferences_paths is None:
            raise ValueError("An explicit profile path requires its preferences path.")
        super().__init__(parent)
        install_form_styles(self)
        self.workspace = workspace
        self.profile_path = Path(workspace.profile_path if workspace is not None else profile_path)
        self.preferences_paths = workspace.preferences_paths if workspace is not None else preferences_paths
        self._as_of = as_of
        self.selected_account_id = None
        self._accounts = {}
        self._values = {}
        self._failure_notice = None
        self._success_notice = None
        self._saving_estimate = False
        self._rendering = False
        self._acquisitions = None
        self.jobs = ProfileJobs(self, self.profile_path, preferences_paths=self.preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.setWindowTitle("Tangible assets")
        self.resize(880, 620)
        layout = QVBoxLayout(self)
        explanation = QLabel(
            "Name an asset such as a vehicle, precious metals, home or equipment. An optional value estimate stays separate from financing, book balances and spending."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        if as_of is not None:
            scope = QLabel(
                f"Saved values through {as_of.isoformat()}; estimates are calculated at that date. "
                "Later points are outside this scope; absent points remain Unknown, not zero.",
                self,
            )
            scope.setWordWrap(True)
            layout.addWidget(scope)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            (
                "Asset nickname",
                "Value date",
                "Entered value",
                "Annual change",
                f"Estimated at {as_of.isoformat()}" if as_of is not None else "Estimated value today",
                "Recorded purchase cost",
            )
        )
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setMinimumHeight(100)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in (1, 2, 3, 4, 5):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._table_selected)
        layout.addWidget(self.table, 1)
        self.history_button = QPushButton("View recorded purchases…", self)
        self.history_button.clicked.connect(self._history)
        layout.addWidget(self.history_button)
        ownership_actions = QHBoxLayout()
        self.asset_history_button = QPushButton("View asset history…", self)
        self.asset_history_button.clicked.connect(self._asset_history)
        self.gift_button = QPushButton("Record gift received…", self)
        self.gift_button.clicked.connect(self._gift)
        self.disposition_button = QPushButton("Record ownership end…", self)
        self.disposition_button.clicked.connect(self._disposition)
        for button in (self.asset_history_button, self.gift_button, self.disposition_button):
            ownership_actions.addWidget(button)
        ownership_actions.addStretch()
        layout.addLayout(ownership_actions)
        form = QFormLayout()
        self.account = QComboBox()
        self.account.setAccessibleName("Tangible asset")
        self.account.setMinimumContentsLength(25)
        self.account.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.account.currentIndexChanged.connect(self._selected)
        form.addRow("Asset", self.account)
        self.name = QLineEdit()
        self.name.setMaxLength(200)
        self.name.setPlaceholderText("For example, Family vehicle or Gold coins")
        form.addRow("New asset nickname", self.name)
        self._identity_form = form
        layout.addLayout(form)
        self.edit_value_button = QPushButton("Valuation history…", self)
        self.edit_value_button.setToolTip(
            "Add, correct or withdraw independent value observations, including future dates."
        )
        self.edit_value_button.clicked.connect(self._edit_saved_value)
        layout.addWidget(self.edit_value_button)
        self.valuation = AssetValueForm(self, value_date=value_date)
        self.value_date = self.valuation.value_date
        self.amount = self.valuation.amount
        self.rate = self.valuation.rate
        self.reason = self.valuation.reason
        self.value_date.dateChanged.connect(self._input_changed)
        layout.addWidget(self.valuation)
        self.valuation.toggled.connect(self._input_changed)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        layout.addWidget(self.status)
        self.save = QPushButton("Create asset")
        self.save.clicked.connect(self._save)
        layout.addWidget(self.save)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for field in (self.name, self.amount, self.rate, self.reason):
            field.textChanged.connect(self._input_changed)
        self.refresh()

    @property
    def selected_account_id(self):
        """Last saved asset, or caller-provided initial selection, for modal callers."""
        return self._saved_account_id

    @selected_account_id.setter
    def selected_account_id(self, account_id):
        self._saved_account_id = account_id
        self._view_account_id = account_id

    def refresh(self):
        today = self._as_of or date.today()

        read = CompoundCommand(
            "read_set",
            (
                StoreCommand("financial_accounts"),
                StoreCommand("tangible_asset_values", kwargs={"as_of": today}),
                StoreCommand("acquisition_snapshot", kwargs={"as_of": today}),
            ),
        )

        self.jobs.submit("snapshot", read)

    def _completed(self, key, result):
        if key != "snapshot":
            result = self._pending_account_id
        if key == "snapshot":
            self._rendering = True
            accounts, values, self._acquisitions = result
            accounts = tuple(a for a in accounts if a.product_type == "tangible_asset")
            current = self._view_account_id
            self._accounts = {account.id: account for account in accounts}
            self.account.blockSignals(True)
            self.account.clear()
            self.account.addItem("Create a new tangible asset…", None)
            for account in accounts:
                self.account.addItem(account.name, account.id)
            self.account.setCurrentIndex(max(0, self.account.findData(current)))
            self.account.blockSignals(False)
            by_account = {value.account_id: value for value in values}
            self._values = by_account
            totals = {item.asset_account_id: item for item in self._acquisitions.totals}
            recorded = {item.asset_account_id for item in self._acquisitions.acquisitions if item.status == "active"}
            self.table.setSortingEnabled(False)
            self.table.setRowCount(len(accounts))
            for index, account in enumerate(accounts):
                value = by_account.get(account.id)
                items = [QTableWidgetItem(account.name)]
                if value is None:
                    items += [
                        QTableWidgetItem("Unknown"),
                        _ValueItem("Unknown", None),
                        _ValueItem("Unknown", None),
                        _ValueItem("Unknown", None),
                    ]
                else:
                    items += [
                        QTableWidgetItem(str(value.value_date)),
                        _ValueItem(_money(value.amount_minor), value.amount_minor),
                        _ValueItem(rate_text(value.annual_rate_basis_points), value.annual_rate_basis_points),
                        _ValueItem(
                            _money(value.estimated_minor) if value.estimated_minor is not None else "Unknown",
                            value.estimated_minor,
                        ),
                    ]
                total = totals.get(account.id)
                cost = total.recorded_cost_minor if total is not None and account.id in recorded else None
                items.append(_ValueItem(_money(cost) if cost is not None else "No recorded purchases", cost))
                items[5].setToolTip(
                    "Recorded acquisition amounts only. Prior cost and complete acquisition history may be unknown; this is not current value."
                )
                if total is not None and total.valuation_review_required:
                    items[4] = _ValueItem("Review after return", None)
                for column, item in enumerate(items):
                    item.setData(Qt.UserRole + 1, account.id)
                    item.setToolTip(
                        "Recorded acquisition amounts only. Prior cost and complete acquisition history may be unknown; this is not current value."
                        if column == 5
                        else "A purchase return changed this holding; review remaining ownership and current value."
                        if column == 4 and total is not None and total.valuation_review_required
                        else item.text()
                    )
                    if column == 4 and value is not None and value.estimated_minor is None:
                        item.setToolTip(
                            "No estimate before the entered value date."
                            if value.as_of < value.value_date
                            else "No annual change entered; later value is unknown."
                            if value.annual_rate_basis_points is None
                            else "The estimate is outside the supported date or amount range."
                        )
                    elif value is None and self._as_of is not None and column in (1, 2, 3, 4):
                        item.setToolTip(
                            f"No saved independent estimate on or before {self._as_of.isoformat()}. "
                            "A later estimate may exist; unknown is not zero."
                        )
                    if column in (2, 3, 4, 5):
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(index, column, item)
            self.table.setSortingEnabled(True)
            self._view_account_id = self.account.currentData()
            self._sync_selection()
            self._rendering = False
        else:
            self._failure_notice = None
            self.selected_account_id = result
            self.reason.setText("Initial Review")
            self.valuation.setChecked(False)
            self._success_notice = (
                "Estimate saved. No journal entry or budget expense was created."
                if self._saving_estimate
                else "Asset saved. Value unknown; add an estimate whenever you have one."
            )
            self.status.setText(self._success_notice)
            self.refresh()

    def _table_selected(self):
        if self._rendering or self.jobs.writing:
            return
        selected = self.table.selectedItems()
        if selected:
            self.account.setCurrentIndex(self.account.findData(selected[0].data(Qt.UserRole + 1)))

    def _selected(self, *_args):
        if self._rendering:
            return
        self._success_notice = None
        if self._view_account_id != self.account.currentData():
            self.valuation.reset()
        self._view_account_id = self.account.currentData()
        self._sync_selection()

    def _sync_selection(self):
        # Sorting/repopulation can move rows. Restore the explicit identity only
        # after sorting, without feeding population signals back into the editor.
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            self.table.setCurrentCell(-1, -1)
            if self._view_account_id is not None:
                for row in range(self.table.rowCount()):
                    if self.table.item(row, 0).data(Qt.UserRole + 1) == self._view_account_id:
                        self.table.setCurrentCell(row, 0)
                        self.table.selectRow(row)
                        break
        creating = self.account.currentData() is None
        self.name.setEnabled(creating and not self.jobs.writing)
        self.history_button.setEnabled(not creating and not self.jobs.pending)
        self.edit_value_button.setEnabled(not creating and not self.jobs.pending)
        self.valuation.setVisible(creating)
        self.save.setVisible(creating)
        self.name.setVisible(creating)
        self._identity_form.setRowVisible(self.name, creating)
        self._update()

    def _history(self):
        account_id = self.account.currentData()
        if account_id is None or self.jobs.pending:
            return
        from parsetrail.gui.asset_acquisition_history import AssetAcquisitionHistory

        exec_disposable(
            AssetAcquisitionHistory(
                self.profile_path, self, asset_account_id=account_id, preferences_paths=self.preferences_paths
            )
        )

    def _asset_history(self):
        self._open_asset_event()

    def _gift(self):
        self._open_asset_event("gift")

    def _disposition(self):
        self._open_asset_event("sale")

    def _open_asset_event(self, kind=None):
        if self.jobs.pending:
            return
        from parsetrail.gui.asset_disposition import open_asset_event

        if open_asset_event(
            self.profile_path,
            self,
            preferences_paths=self.preferences_paths,
            kind=kind,
            asset_account_id=self.account.currentData(),
        ):
            self.refresh()

    def _inputs(self):
        creating = self.account.currentData() is None
        if not creating:
            raise ValueError("Open Valuation history to add, correct or withdraw an independent observation.")
        if creating and not self.name.text().strip():
            raise ValueError("Enter a nickname for the asset.")
        if not self.valuation.isChecked():
            return None, None
        point = self.valuation.proposal()
        return point.amount_minor, point.annual_rate_basis_points

    def _annual_rate(self):
        return annual_rate(self.rate.text())

    def _edit_saved_value(self):
        account = self._accounts.get(self._view_account_id)
        if account is not None and not self.jobs.pending:
            from parsetrail.gui.valuation_history import ValuationHistory

            dialog = ValuationHistory(
                self.profile_path,
                self,
                account_id=account.id,
                account_name=account.name,
                preferences_paths=self.preferences_paths,
                as_of=self._as_of,
            )
            try:
                dialog.exec()
                changed = dialog.changed
            finally:
                dialog.deleteLater()
            if changed:
                self.refresh()

    def _input_changed(self, *_args):
        self._failure_notice = None
        self._success_notice = None
        self._update()

    def _update(self, *_args):
        creating = self.account.currentData() is None
        self.save.setText(
            "Create asset and save estimate"
            if creating and self.valuation.isChecked()
            else "Create asset"
            if creating
            else "Save new dated estimate"
        )
        try:
            self._inputs()
            ready = not self.jobs.pending
        except ValueError as error:
            ready = False
            if not self.jobs.pending:
                self.status.setText(str(error))
        else:
            if not self.jobs.pending:
                self.status.setText(
                    "Ready to save the independent estimate. No journal entry or budget expense will be created."
                    if self.valuation.isChecked()
                    else "Ready to create the named asset. Its value remains unknown."
                )
        if self._failure_notice is not None:
            self.status.setText(self._failure_notice)
        elif self._success_notice is not None:
            self.status.setText(self._success_notice)
        elif (
            self._acquisitions is not None
            and self.account.currentData() in self._acquisitions.valuation_review_required
        ):
            self.status.setText(
                "A purchase return changed this holding. Review its remaining ownership and enter a current value; an older estimate is not treated as its current value."
            )
        self.save.setEnabled(ready)
        self._update_cues()

    def _update_cues(self):
        creating = self.account.currentData() is None
        estimate = self.valuation.isChecked()
        set_field_state(self.account, "optional" if creating else "saved")
        set_field_state(self.name, "readonly" if not creating else "ready" if self.name.text().strip() else "required")
        if not estimate:
            amount_state = rate_state = note_state = date_state = "readonly"
        else:
            amount_state = "required" if not self.amount.text().strip() else "invalid"
            try:
                if _typed_minor(self.amount.text()) >= 0:
                    amount_state = "ready"
            except ValueError:
                pass
            try:
                self._annual_rate()
                rate_state = "ready" if self.rate.text().strip() else "optional"
            except ValueError:
                rate_state = "invalid"
            note_state = "ready" if self.reason.text().strip() else "required"
            date_state = "ready" if self.value_date.date().isValid() else "invalid"
        for field, state in (
            (self.amount, amount_state),
            (self.rate, rate_state),
            (self.reason, note_state),
            (self.value_date, date_state),
        ):
            set_field_state(field, state)
        set_field_state(self.save, "ready" if self.save.isEnabled() else "neutral")
        states = (self.name.property("formState"), amount_state, rate_state, note_state, date_state)
        state = (
            "blocked"
            if self._failure_notice
            else "saved"
            if self._success_notice
            else "loading"
            if self.jobs.pending
            else "required"
            if "required" in states
            else "invalid"
            if "invalid" in states
            else "ready"
            if self.save.isEnabled()
            else "neutral"
        )
        set_status(self.status, state, self.status.text())

    def _save(self):
        try:
            amount, rate = self._inputs()
        except ValueError as error:
            self.status.setText(str(error))
            return
        account_id = self.account.currentData()
        self._success_notice = None
        self._saving_estimate = amount is not None
        value_date, reason = self.value_date.date().toPython(), self.reason.text().strip()
        if account_id is None:
            account = FinancialAccount(
                "tangible:" + uuid4().hex, self.name.text().strip(), "asset", None, product_type="tangible_asset"
            )
            self._pending_account_id = account.id
            write = (
                StoreCommand("add_financial_account", (account,))
                if amount is None
                else StoreCommand(
                    "create_tangible_asset",
                    (account,),
                    {
                        "value_date": value_date,
                        "amount_minor": amount,
                        "annual_rate_basis_points": rate,
                        "reason": reason,
                    },
                )
            )
        else:
            self._pending_account_id = account_id
            write = StoreCommand(
                "set_tangible_asset_value",
                (account_id,),
                {"value_date": value_date, "amount_minor": amount, "annual_rate_basis_points": rate, "reason": reason},
            )

        self.jobs.submit("save", write, write=True)

    def _busy(self, busy):
        for button in (self.asset_history_button, self.gift_button, self.disposition_button):
            button.setEnabled(not busy)
        for field in (self.account, self.table, self.name, self.valuation):
            field.setEnabled(not self.jobs.writing)
        self.edit_value_button.setEnabled(not busy and self._view_account_id in self._accounts)
        self.name.setEnabled(self.account.currentData() is None and not self.jobs.writing)
        if busy:
            self.save.setEnabled(False)
        else:
            self._update()

    def _failed(self, _key, error):
        self._failure_notice = "The asset was not saved. Inspect the entered details and retry. " + str(error)
        self._update()

    def reject(self):
        if self.jobs.writing:
            self.status.setText("Finishing the confirmed save before closing.")
            return
        self.jobs.close()
        super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
