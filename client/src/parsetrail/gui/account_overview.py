"""Data-only presentation of the selected account's distinct financial facts."""

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QGroupBox, QLabel, QMenu, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from parsetrail.gui.evidence_preview import _money


def account_amount(minor, kind, currency="USD"):
    if minor is None:
        return "Unknown"
    amount = -minor if kind == "liability" else minor
    return f"{currency} {_money(amount)}" + (" owed" if kind == "liability" else "")


class AccountOverview(QWidget):
    routeRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        cards = QGridLayout()
        cards.setVerticalSpacing(2)
        self.layout.addLayout(cards)
        self.fact_boxes, self.fact_labels = [], []
        for index, title in enumerate(("Observed balance / value", "Reviewed books", "Reviewed dated values")):
            box = QGroupBox(title, self)
            label = QLabel(box)
            label.setWordWrap(True)
            label.setTextFormat(Qt.PlainText)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            box_layout = QVBoxLayout(box)
            box_layout.setContentsMargins(8, 0, 8, 2)
            box_layout.addWidget(label)
            cards.addWidget(box, 0 if index == 0 else 1, 0 if index < 2 else 1, 1, 2 if index == 0 else 1)
            self.fact_boxes.append(box)
            self.fact_labels.append(label)
        self.facts = self.fact_labels[0]
        self.scope = QLabel(self)
        self.scope.setWordWrap(True)
        self.scope.setTextFormat(Qt.PlainText)
        self.layout.addWidget(self.scope)
        self.attention = QGroupBox("Scope and attention", self)
        self.attention_layout = QVBoxLayout(self.attention)
        self.layout.addWidget(self.attention)
        self.attention.hide()
        self.set_message("Select an account to inspect its balance, history and documents.")

    def set_message(self, message):
        self.facts.setText(message)
        self.fact_boxes[0].setTitle("Account overview")
        for box in self.fact_boxes[1:]:
            box.hide()
        self.scope.clear()
        self.scope.hide()
        self.attention.hide()

    def set_snapshot(self, snapshot):
        account = snapshot.account
        kind = getattr(account, "kind", "asset")

        def money(value):
            return account_amount(value, kind, snapshot.currency)

        scope = snapshot.tracking_scope.replace("_", " ")

        def values(label, points, status):
            if not points:
                return f"{label}: {status.replace('_', ' ').capitalize()}"
            rendered = [
                f"{money(point.debit_minor)} · {point.date.isoformat()} · {point.basis} · "
                f"{point.tracking_scope.replace('_', ' ')} · {point.status.replace('_', ' ')}"
                for point in points[:3]
            ]
            if len(points) > 3:
                rendered.append(f"{len(points)} observations; inspect the exact history table for all sources.")
            return f"{label}: {status.replace('_', ' ')}\n" + "\n".join(rendered)

        tangible = getattr(account, "product_type", "") == "tangible_asset"
        if tangible:
            lines = [
                f"Ownership: {snapshot.lifecycle_state.replace('_', ' ')}",
                f"Recorded ownership start / earliest evidence: {snapshot.ownership_start or 'Unknown'} · End (exclusive): {snapshot.ownership_end or 'Not recorded'}",
                "Recorded acquisition / funding dates: "
                + (", ".join(map(str, snapshot.acquisition_dates)) or "Unknown"),
                f"Recorded carrying cost: {money(snapshot.recorded_cost_minor)} · {snapshot.cost_qualification}",
                values("Entered value", snapshot.latest_observed, snapshot.observed_status),
                f"Estimated value at {snapshot.as_of}: {money(snapshot.estimated_value_minor)}",
                "Entered values, estimates and recorded cost are separate facts. Acquisition evidence does not establish an actual ownership date.",
            ]
        else:
            lines = [
                values("Latest observed balance / value", snapshot.latest_observed, snapshot.observed_status),
                "An observation describes its dated source; it does not establish today's balance or source review.",
                f"Reviewed book position through {snapshot.as_of}: {money(snapshot.position_debit_minor)} · {scope}",
                f"Opening: {snapshot.opening_status.replace('_', ' ')} · {snapshot.opening_date or 'Date unknown'}",
                f"Recorded journal movement (signed debit) through cutoff: {snapshot.currency} {_money(snapshot.recorded_debit_minor)}",
                values("Reviewed dated values", snapshot.latest_reviewed_values, snapshot.reviewed_value_status),
                f"Pending activity (all saved dates): {snapshot.pending_activity_all_dates}",
                f"Latest activity: {snapshot.latest_activity_date or 'Unknown'} · Source cutoff: {snapshot.latest_source_cutoff or 'Unknown'}",
                f"Account status: {snapshot.lifecycle_state.replace('_', ' ')} · {scope}",
            ]
        for box in self.fact_boxes:
            box.show()
        if tangible:
            titles = ("Entered and estimated values", "Recorded ownership / acquisition", "Recorded cost")
            points = snapshot.latest_observed
            entered = (
                "; ".join(f"{money(point.debit_minor)} · {point.date}" for point in points[:3]) if points else "Unknown"
            )
            if len(points) > 3:
                entered += f" · {len(points)} observations; see exact history table"
            review_required = any(item.code == "valuation_review_required" for item in snapshot.attention)
            rates = []
            for point in points[:3]:
                rate = point.annual_rate_basis_points
                text = (
                    "Unknown" if rate is None else f"{'-' if rate < 0 else ''}{abs(rate) // 100}.{abs(rate) % 100:02d}%"
                )
                if text not in rates:
                    rates.append(text)
            groups = (
                (
                    f"Entered: {entered} · {snapshot.observed_status.replace('_', ' ')}",
                    f"Estimated at {snapshot.as_of}: {money(snapshot.estimated_value_minor)}"
                    + (" · Review required: saved valuation is stale" if review_required else ""),
                    (
                        "Basis: "
                        + "; ".join(dict.fromkeys(point.basis.split(":", 1)[0] for point in points[:3]))
                        + " · Annual change: "
                        + ", ".join(rates)
                    )
                    if points
                    else "No eligible entered valuation through cutoff.",
                ),
                (
                    f"Start / earliest evidence: {snapshot.ownership_start or 'Unknown'}",
                    f"End (exclusive): {snapshot.ownership_end or 'Not recorded'} · {snapshot.lifecycle_state.replace('_', ' ')}",
                    "Acquisition / funding dates: "
                    + (", ".join(map(str, snapshot.acquisition_dates[:3])) or "Unknown"),
                ),
                (f"Recorded carrying cost: {money(snapshot.recorded_cost_minor)}", snapshot.cost_qualification),
            )
            self.scope.clear()
        else:
            titles = ("Latest observed balance / value", "Reviewed book position", "Reviewed dated values")
            groups = ((lines[0], lines[1]), (lines[2], lines[3], lines[4]), (lines[5],))
            self.scope.setText(" · ".join(lines[6:]))
        self.scope.setVisible(bool(self.scope.text()))
        for box, label, title, group in zip(self.fact_boxes, self.fact_labels, titles, groups, strict=True):
            box.setTitle(title)
            label.setText("\n".join(group))
        while self.attention_layout.count():
            item = self.attention_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for item in snapshot.attention[:1]:
            label = QLabel(item.message, self.attention)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            self.attention_layout.addWidget(label)
            if item.reference is not None:
                button = QPushButton("Inspect / review…", self.attention)
                button.setProperty("reference", item.reference)
                button.clicked.connect(self._attention_clicked)
                self.attention_layout.addWidget(button)
        other_actions = [item for item in snapshot.attention[1:] if item.reference is not None]
        if other_actions:
            button = QPushButton("More attention actions…", self.attention)
            menu = QMenu(button)
            for item in other_actions:
                action = menu.addAction(item.message[:85] + ("…" if len(item.message) > 85 else ""))
                action.setToolTip(item.message)
                action.setProperty("reference", item.reference)
                action.triggered.connect(self._attention_clicked)
            button.setMenu(menu)
            self.attention_layout.addWidget(button)
        if snapshot.coverage:
            counts = Counter(item.kind.replace("_", " ") for item in snapshot.coverage)
            label = QLabel(
                "Coverage: " + "; ".join(f"{count} {kind}" for kind, count in counts.items()), self.attention
            )
            label.setWordWrap(True)
            self.attention_layout.addWidget(label)
        if snapshot.coverage or len(snapshot.attention) > 1:
            toggle = QPushButton("Show coverage and attention details", self.attention)
            toggle.setCheckable(True)
            details = QPlainTextEdit(self.attention)
            details.setReadOnly(True)
            details.setMaximumHeight(145)
            details.setAccessibleName("Full account coverage and attention details")
            details.setPlainText(
                "\n".join(
                    [item.message for item in snapshot.attention]
                    + [
                        f"{item.kind.replace('_', ' ')}: {item.start or 'Unknown'} to {item.end or 'Unknown'} "
                        + ("(end exclusive)" if item.kind in {"gap", "ownership"} else "(printed endpoints inclusive)")
                        for item in snapshot.coverage
                    ]
                )
            )
            details.hide()
            toggle.toggled.connect(details.setVisible)
            self.attention_layout.addWidget(toggle)
            self.attention_layout.addWidget(details)
        self.attention.setVisible(bool(snapshot.attention or snapshot.coverage))

    def _attention_clicked(self):
        self.routeRequested.emit(self.sender().property("reference"))
