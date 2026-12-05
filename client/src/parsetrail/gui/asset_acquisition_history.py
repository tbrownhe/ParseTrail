"""Source-linked recorded asset cost, kept distinct from independent valuations."""

from datetime import date, timedelta

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from shiboken6 import isValid

from parsetrail.core.original_navigation import OriginalDocumentRequest, OriginalJournalRequest, OriginalRowRequest
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.original_document import open_original_document
from parsetrail.gui.original_navigation import install_original_navigation
from parsetrail.gui.profile_jobs import ProfileJobs


class AssetAcquisitionHistory(QDialog):
    def __init__(self, profile, parent=None, *, asset_account_id=None, start=None, end=None, preferences_paths=None):
        super().__init__(parent)
        self.setWindowTitle("Recorded asset purchases")
        self.resize(920, 570)
        self.snapshot = None
        self.selected = ()
        self.original_open = None
        self._close_requested = False
        self.asset_account_id, self.start, self.end = asset_account_id, start, end
        self.as_of = end - timedelta(days=1) if end is not None else date.today()
        layout = QVBoxLayout(self)
        self.summary = QLabel("Reading recorded asset cost…", self)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 6, self)
        install_original_navigation(
            self.table, self, self._original_request, profile=profile, preferences_paths=preferences_paths
        )
        self.table.setHorizontalHeaderLabels(
            ("Accounting date", "Asset", "Funding account", "Recorded cost change", "Interpretation", "State")
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAccessibleName("Recorded asset acquisition history")
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in ((0, 115), (1, 190), (2, 145), (3, 140), (4, 145)):
            self.table.setColumnWidth(column, width)
        self.table.itemSelectionChanged.connect(self._selected)
        layout.addWidget(self.table, 1)
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(130)
        self.details.setAccessibleName("Acquisition source and cost qualifications")
        layout.addWidget(self.details)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.original_button = buttons.addButton("View original…", QDialogButtonBox.ActionRole)
        self.original_button.clicked.connect(self._original)
        self.original_button.setEnabled(False)
        self.asset_history_button = buttons.addButton("View sale / loss / gift history…", QDialogButtonBox.ActionRole)
        self.asset_history_button.clicked.connect(self._asset_history)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.submit(
            "snapshot",
            CompoundCommand(
                "read_set",
                (
                    StoreCommand(
                        "acquisition_snapshot",
                        kwargs={"asset_account_id": asset_account_id, "start": start, "end": end, "as_of": self.as_of},
                    ),
                    StoreCommand("financial_accounts"),
                ),
            ),
        )

    def _loaded(self, _key, result):
        snapshot, accounts = result
        names = {account.id: account.name for account in accounts}
        self.snapshot = snapshot
        self.selected = snapshot.acquisitions
        self.table.setRowCount(len(self.selected))
        for index, acquisition in enumerate(self.selected):
            values = (
                str(acquisition.accounting_date),
                acquisition.asset_name,
                names.get(acquisition.source_account_id, acquisition.source_account_id or "Financing allocation"),
                _money(acquisition.amount_minor),
                {"purchase": "Purchase", "return": "Purchase return", "financed": "Financed allocation"}.get(
                    acquisition.kind, acquisition.kind
                ),
                "Active · after cutoff"
                if acquisition.status == "active" and acquisition.accounting_date > self.as_of
                else "Active"
                if acquisition.status == "active"
                else "Retained history · replaced/withdrawn",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 3:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(index, column, item)
        if self.selected:
            self.table.selectRow(0)
        active = tuple(
            acquisition
            for acquisition in self.selected
            if acquisition.status == "active" and acquisition.accounting_date <= self.as_of
        )
        scope = next((asset.name for asset in snapshot.assets if asset.id == self.asset_account_id), "All assets")
        period = f" · {self.start} through {self.end - timedelta(days=1)}" if self.start and self.end else ""
        self.summary.setText(
            f"{scope}{period} · as of {self.as_of} · {len(active)} active acquisition records · net recorded cost change {_money(sum(a.amount_minor for a in active))}. "
            "This is recorded purchase cost, not current value or proof that earlier acquisition history is complete."
        )
        self.status.setText(
            "A purchase return needs a fresh ownership/value review. Older estimates may no longer describe the holding."
            if snapshot.valuation_review_required
            else "Original evidence and replaced or withdrawn interpretations remain available in history."
        )

    def _asset_history(self):
        if self.jobs.pending:
            return
        from parsetrail.gui.asset_disposition import open_asset_event

        open_asset_event(
            self.jobs.profile,
            self,
            preferences_paths=self.jobs.preferences_paths,
            asset_account_id=self.asset_account_id,
        )

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self.details.clear()
            self.original_button.setEnabled(False)
            return
        acquisition = self.selected[rows[0].row()]
        qualification = (
            "Partial cost; remainder unknown."
            if acquisition.cost_qualification == "partial"
            else acquisition.cost_qualification.replace("_", " ")
        )
        self.details.setPlainText(
            f"{acquisition.asset_name}\nCost qualification: {qualification}\n"
            f"Remaining recorded refundable cost: {_money(acquisition.remaining_minor)}\n"
            f"Source observation: {acquisition.source_row_id or 'Confirmed financing allocation; inspect its origination history'}\n"
            f"Original document SHA-256: {self._source(acquisition) or 'Unavailable'}\n"
            f"Saved journal: {acquisition.entry_key}"
        )
        opening = self.original_open is not None and isValid(self.original_open) and self.original_open.pending
        self.original_button.setEnabled(self._source(acquisition) is not None and not self.jobs.pending and not opening)

    def _original_request(self, index):
        item = self.selected[index.row()]
        if item.source_row_id:
            return OriginalRowRequest(item.source_row_id, item.source_sha256, item.asset_name)
        if item.entry_key:
            return OriginalJournalRequest(item.entry_key, item.asset_name + "; Financing evidence")
        if item.source_sha256:
            return OriginalDocumentRequest(
                item.source_sha256, item.asset_name + "; Financing evidence; transaction location unknown"
            )
        return None

    @staticmethod
    def _source(acquisition):
        return acquisition.source_sha256

    def _original(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows or self.jobs.pending:
            return
        source = self._source(self.selected[rows[0].row()])
        if source is not None:
            self.original_button.setEnabled(False)
            self.original_open = open_original_document(
                self.jobs.profile, source, parent=self, preferences_paths=self.jobs.preferences_paths
            )
            self.original_open.status_changed.connect(self.status.setText)
            self.original_open.finished.connect(self._original_finished)

    def _original_finished(self, _success):
        if self._close_requested:
            QTimer.singleShot(0, self, self.reject)
        else:
            self._selected()

    def _cancel_original(self):
        operation = self.original_open
        if operation is not None and isValid(operation):
            operation.cancel()
            return not operation.pending
        return True

    def _failed(self, _key, error):
        self.status.setText("Recorded asset purchases could not be loaded. Close and retry. " + str(error))

    def reject(self):
        self._close_requested = True
        if self._cancel_original() and self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        self._close_requested = True
        if not self._cancel_original() or not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
