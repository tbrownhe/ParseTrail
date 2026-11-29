"""Exact tagged posting drilldown; the service supplies every monetary effect."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import QAbstractItemView, QDialog, QDialogButtonBox, QHeaderView, QTableView, QVBoxLayout

from parsetrail.core.v2_original_navigation import OriginalJournalRequest
from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_original_navigation import install_original_navigation
from parsetrail.gui.v2_profile_request import run_profile_request
from parsetrail.gui.v2_transaction_tags import TagReviewBar, _label, tag_labels


class _TaggedPostingModel(QAbstractTableModel):
    HEADERS = ("Accounting date", "Description", "Category", "Net reviewed amount", "Tags")

    def __init__(self, report, parent=None):
        super().__init__(parent)
        self.report = report
        self.labels = tag_labels(report)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.report.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        return self.HEADERS[section] if orientation == Qt.Horizontal and role == Qt.DisplayRole else None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self.report.rows[index.row()]
        if role == Qt.UserRole:
            return (
                row.accounting_date.isoformat(),
                row.description.casefold(),
                row.category_name.casefold(),
                row.amount_minor,
                ("; ".join(self.labels[i] for i in row.tag_ids) or "Untagged").casefold(),
            )[index.column()]
        if role == Qt.TextAlignmentRole and index.column() == 3:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return (
                row.accounting_date.isoformat(),
                row.description,
                row.category_name,
                _money(row.amount_minor),
                "; ".join(self.labels[i] for i in row.tag_ids) or "Untagged",
            )[index.column()]
        return None


class V2TaggedReportDrilldown(QDialog):
    def __init__(self, profile, report, parent=None, *, preferences_path=None, category_id=None):
        super().__init__(parent)
        self.profile, self.report, self.preferences_path = profile, report, preferences_path
        self.category_id = category_id
        self.changed = False
        self.setWindowTitle("Tag-filtered reviewed entries")
        self.resize(1040, 660)
        layout = QVBoxLayout(self)
        layout.addWidget(_label(f"{report.kind.title()} · {report.start} inclusive to {report.end} exclusive · USD"))
        self.scope = _label(report.filter_summary)
        layout.addWidget(self.scope)
        self.total = _label(
            f"{len(report.rows)} category posting effects · Net reviewed {report.kind}: {_money(report.total_minor)}"
        )
        layout.addWidget(self.total)
        self.qualifications = _label(self._qualification())
        layout.addWidget(self.qualifications)
        self.model = _TaggedPostingModel(report, self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.UserRole)
        self.table = QTableView()
        self.table.setAccessibleName("Exact matching tagged category posting effects")
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setTabKeyNavigation(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for column in (0, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(4, 240)
        install_original_navigation(
            self.table, self, self._original, profile=profile, preferences_path=preferences_path
        )
        layout.addWidget(self.table, 1)
        self.tag_bar = TagReviewBar(self, profile, preferences_path=preferences_path)
        self.tag_bar.filters.hide()
        self.tag_bar.snapshot_loaded.connect(self._selection)
        self.tag_bar.selection_requested.connect(self._selection)
        self.tag_bar.metadata_changed.connect(self._tags_saved)
        self.table.selectionModel().selectionChanged.connect(self._selection)
        layout.addWidget(self.tag_bar)
        self.status = _label(
            "Select matching rows to edit tags. Multiple category effects may refer to the same transaction; tags are saved once per selected transaction."
        )
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _original(self, index):
        row = self.report.rows[self.proxy.mapToSource(index).row()]
        return OriginalJournalRequest(row.entry_key, row.description)

    def _selection(self, *_args):
        if self.tag_bar.snapshot is None:
            return
        rows = tuple(
            self.report.rows[self.proxy.mapToSource(index).row()]
            for index in self.table.selectionModel().selectedRows()
        )
        ids = {transaction_id for row in rows for transaction_id in row.transaction_ids}
        labels = {
            transaction_id: f"{row.accounting_date} · {row.description} · {row.category_name} · Category effect {_money(row.amount_minor)}"
            for row in rows
            for transaction_id in row.transaction_ids
        }
        self.tag_bar.selection(
            tuple(row.row_id for row in self.tag_bar.snapshot.transactions if row.transaction_id in ids),
            {
                row.row_id: labels[row.transaction_id]
                for row in self.tag_bar.snapshot.transactions
                if row.transaction_id in ids
            },
        )

    def _tags_saved(self):
        self.changed = True
        try:
            self.report = run_profile_request(
                self,
                self.profile,
                StoreCommand(
                    "tagged_category_report",
                    kwargs={
                        "kind": self.report.kind,
                        "start": self.report.start,
                        "end": self.report.end,
                        "tag_filter": self.report.tag_filter,
                        "category_id": self.category_id,
                    },
                ),
                preferences_path=self.preferences_path,
            )
            self.model.beginResetModel()
            self.model.report = self.report
            self.model.labels = tag_labels(self.report)
            self.model.endResetModel()
            self.scope.setText(self.report.filter_summary)
            self.qualifications.setText(self._qualification())
            self.total.setText(
                f"{len(self.report.rows)} matching category posting effects · Net reviewed {self.report.kind}: {_money(self.report.total_minor)}"
            )
            self.status.setText("Tags saved. Matching rows refreshed; select rows explicitly for another edit.")
        except Exception as exc:
            self.table.setEnabled(False)
            self.tag_bar.edit.setEnabled(False)
            self.status.setText(
                f"Tags were saved, but matching rows could not be refreshed: {exc}. Close and reopen this report."
            )

    def _qualification(self):
        report = self.report
        return (
            " ".join(report.qualifications)
            + f" Matching pending transactions: {report.pending_transaction_count} in this period; {report.undated_pending_transaction_count} with unknown dates. Pending tags do not add posted money. Source and tagging coverage may be incomplete."
        )

    def done(self, result):
        self.tag_bar.shutdown()
        super().done(result)
