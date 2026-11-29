"""Monthly planning target for acquisitions, independent of expense categories."""

from datetime import date
from decimal import Decimal

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.gui.v2_account_anchors import _typed_minor
from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_form_state import install_form_styles, set_field_state
from parsetrail.gui.v2_profile_jobs import ProfileJobs


class V2AssetPurchaseBudget(QDialog):
    def __init__(self, profile, parent=None, *, month=None, preferences_path=None):
        super().__init__(parent)
        install_form_styles(self)
        self.setWindowTitle("Asset purchases budget")
        self.resize(540, 300)
        self.rates = None
        self.saved = False
        self._rendering = False
        layout = QVBoxLayout(self)
        explanation = QLabel(
            "Asset purchases count toward budget usage in their own group. They do not become expense postings. "
            "Card repayments and loan funding are not counted again."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        form = QFormLayout()
        current = month or date.today().replace(day=1)
        self.month = QDateEdit(QDate(current.year, current.month, 1), self)
        self.month.setDisplayFormat("yyyy-MM")
        self.month.setCalendarPopup(True)
        form.addRow("Effective month", self.month)
        self.amount = QLineEdit(self)
        self.amount.setPlaceholderText("Monthly target in USD")
        self.amount.setAccessibleName("Asset purchases monthly budget")
        form.addRow("Monthly budget (USD)", self.amount)
        layout.addLayout(form)
        self.current = QLabel("Reading current target…", self)
        self.current.setWordWrap(True)
        layout.addWidget(self.current)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.clear = QPushButton("Remove target from this month", self)
        self.clear.clicked.connect(self._clear)
        layout.addWidget(self.clear)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.save = buttons.addButton("Save budget", QDialogButtonBox.ActionRole)
        self.save.clicked.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.jobs = ProfileJobs(self, profile, preferences_path=preferences_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._update)
        self.month.dateChanged.connect(self._selected)
        self.amount.textChanged.connect(self._update)
        self.jobs.submit("history", StoreCommand("asset_purchase_budget_history"))

    def _month(self):
        value = self.month.date()
        return date(value.year(), value.month(), 1)

    def _completed(self, key, result):
        if key == "save":
            self.saved = True
            self.status.setText("Asset purchases budget saved. No financial entries were created.")
            self.jobs.submit("history", StoreCommand("asset_purchase_budget_history"))
            return
        self.rates = result
        self._selected()

    def _selected(self, *_args):
        if self.rates is None:
            return
        rate = next((rate for rate in reversed(self.rates) if rate.effective_month <= self._month()), None)
        self._rendering = True
        self.amount.setText(
            f"{Decimal(rate.amount_minor) / 100:.2f}" if rate is not None and rate.amount_minor is not None else ""
        )
        self._rendering = False
        self.current.setText(
            f"Current target: {_money(rate.amount_minor)} per month, effective {rate.effective_month:%Y-%m}."
            if rate is not None and rate.amount_minor is not None
            else "No asset-purchase target is set for this month."
        )
        self._update()

    def _update(self, *_args):
        if self._rendering:
            return
        ready = self.rates is not None and not self.jobs.pending
        valid = False
        try:
            valid = bool(self.amount.text().strip()) and _typed_minor(self.amount.text()) >= 0
        except ValueError:
            pass
        self.save.setEnabled(ready and valid)
        self.clear.setEnabled(ready)
        self.amount.setEnabled(ready)
        self.month.setEnabled(not self.jobs.pending)
        set_field_state(self.amount, "ready" if valid else "required")
        set_field_state(self.save, "ready" if self.save.isEnabled() else "neutral")

    def _save(self):
        if self.save.isEnabled():
            self.jobs.submit(
                "save",
                StoreCommand("set_asset_purchase_budget_rate", (self._month(), _typed_minor(self.amount.text()))),
                write=True,
            )

    def _clear(self):
        if self.clear.isEnabled():
            self.jobs.submit("save", StoreCommand("set_asset_purchase_budget_rate", (self._month(), None)), write=True)

    def _failed(self, _key, error):
        self.rates = None
        self.status.setText("Budget was not updated. Close and reopen it to retry. " + str(error))
        self._update()

    def reject(self):
        if self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            event.ignore()
            return
        super().closeEvent(event)
