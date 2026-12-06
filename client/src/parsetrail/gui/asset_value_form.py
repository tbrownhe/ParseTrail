"""Shared independent asset value entry; persistence remains service-owned."""

from datetime import date
from decimal import Decimal, InvalidOperation

from PySide6.QtCore import QDate
from PySide6.QtWidgets import QDateEdit, QFormLayout, QGroupBox, QLabel, QLineEdit

from parsetrail.core.ordinary_changes import NewAssetValuation
from parsetrail.gui.form_state import set_field_state


def annual_rate(text):
    if not text.strip():
        return None
    try:
        percentage = Decimal(text.strip())
        if (
            not percentage.is_finite()
            or not -100 <= percentage <= 1000
            or percentage * 100 != (percentage * 100).to_integral_value()
        ):
            raise ValueError
        return int(percentage * 100)
    except (InvalidOperation, ValueError):
        raise ValueError("Enter an annual change from -100 to +1000 with at most two decimal places.") from None


def rate_text(basis_points):
    if basis_points is None:
        return "Unknown"
    value = Decimal(basis_points) / 100
    return f"{value:+.2f}%" if basis_points else "0.00% (flat)"


class AssetValueForm(QGroupBox):
    def __init__(self, parent=None, *, value_date=None):
        super().__init__("Add a dated value and annual change (optional)", parent)
        self.setCheckable(True)
        self.setChecked(False)
        form = QFormLayout(self)
        initial = value_date or date.today()
        self.value_date = QDateEdit(QDate(initial.year, initial.month, initial.day), self)
        self.value_date.setDisplayFormat("yyyy-MM-dd")
        self.value_date.setCalendarPopup(True)
        form.addRow("Value as of", self.value_date)
        self.amount = QLineEdit(self)
        self.amount.setPlaceholderText("Independent value, zero or more")
        form.addRow("Your value (USD)", self.amount)
        self.rate = QLineEdit(self)
        self.rate.setPlaceholderText("Blank unknown; -10 decline, +5 growth, 0 flat")
        form.addRow("Annual change (%)", self.rate)
        self.reason = QLineEdit("Initial Review", self)
        self.reason.setMaxLength(500)
        form.addRow("Valuation note", self.reason)
        for field, label in (
            (self.value_date, "Independent asset value date"),
            (self.amount, "Independent asset value in USD"),
            (self.rate, "Annual change in percent"),
            (self.reason, "Valuation note"),
        ):
            field.setAccessibleName(label)
        hint = QLabel(
            "A rate needs a dated starting value. Blank annual change leaves later value unknown; "
            "0 is flat, negative declines and positive grows. Range: -100% to +1000%.",
            self,
        )
        hint.setWordWrap(True)
        form.addRow(hint)

    def proposal(self):
        if self.isCheckable() and not self.isChecked():
            return None
        from parsetrail.gui.account_anchors import _typed_minor

        amount = _typed_minor(self.amount.text())
        if not 0 <= amount < 2**63:
            raise ValueError("Enter a supported asset value of zero or more.")
        rate = annual_rate(self.rate.text())
        if not self.reason.text().strip():
            raise ValueError("Enter a valuation note.")
        return NewAssetValuation(self.value_date.date().toPython(), amount, rate, self.reason.text().strip())

    def update_cues(self):
        from parsetrail.gui.account_anchors import _typed_minor

        enabled = not self.isCheckable() or self.isChecked()
        try:
            amount_ready = 0 <= _typed_minor(self.amount.text()) < 2**63
        except ValueError:
            amount_ready = False
        try:
            annual_rate(self.rate.text())
            rate_state = "ready" if self.rate.text().strip() else "optional"
        except ValueError:
            rate_state = "invalid"
        for field, state in (
            (self.amount, "ready" if amount_ready else "invalid" if self.amount.text().strip() else "required"),
            (self.rate, rate_state),
            (self.value_date, "ready"),
            (self.reason, "ready" if self.reason.text().strip() else "required"),
        ):
            set_field_state(field, state if enabled else "readonly")

    def reset(self):
        self.setChecked(False)
        self.amount.clear()
        self.rate.clear()
        self.reason.setText("Initial Review")
        self.value_date.setDate(QDate.currentDate())

    def load(self, point):
        """Explicitly edit the original point, never its projected amount or cost."""
        self.value_date.setDate(QDate(point.value_date.year, point.value_date.month, point.value_date.day))
        self.amount.setText(f"{point.amount_minor // 100}.{point.amount_minor % 100:02d}")
        self.rate.setText(
            "" if point.annual_rate_basis_points is None else str(Decimal(point.annual_rate_basis_points) / 100)
        )
        self.reason.setText(point.reason)
        self.setChecked(True)
