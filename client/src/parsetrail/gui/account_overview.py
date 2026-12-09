"""Data-only presentation of the selected account's distinct financial facts."""

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.account_workspace import AccountWorkspaceReference
from parsetrail.gui.evidence_preview import _money


def account_amount(minor, kind, currency="USD"):
    if minor is None:
        return "Unknown"
    amount = -minor if kind == "liability" else minor
    return f"{currency} {_money(amount)}" + (" owed" if kind == "liability" else "")


def zero_reference_label(reference):
    if reference.origin == "structured":
        return f"{getattr(reference, 'source_format', None) or 'Export'} observed zero"
    return "Zero observed" if reference.origin == "statement" else "Reviewed zero"


class AccountOverview(QWidget):
    routeRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(2)
        self.closure_row = QWidget(self)
        closure_layout = QHBoxLayout(self.closure_row)
        closure_layout.setContentsMargins(0, 0, 0, 0)
        self.closure_summary = QLabel(self.closure_row)
        self.closure_summary.setWordWrap(True)
        self.closure_summary.setTextFormat(Qt.PlainText)
        self.closure_summary.setAccessibleName("Saved account closure status and later evidence")
        closure_layout.addWidget(self.closure_summary, 1)
        self.review_closure = QPushButton("Review closure…", self.closure_row)
        self.review_closure.clicked.connect(self._attention_clicked)
        closure_layout.addWidget(self.review_closure)
        self.layout.addWidget(self.closure_row)
        self.closure_row.hide()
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
            box_layout.setSpacing(2)
            box_layout.addWidget(label)
            cards.addWidget(box, 0 if index == 0 else 1, 0 if index < 2 else 1, 1, 2 if index == 0 else 1)
            self.fact_boxes.append(box)
            self.fact_labels.append(label)
        self.facts = self.fact_labels[0]
        self.balance_reference = QPushButton("Record balance reference…", self.fact_boxes[0])
        self.balance_reference.setAccessibleName("Record a dated balance reference for the selected account")
        self.balance_reference.setMaximumHeight(21)
        self.balance_reference.clicked.connect(self._attention_clicked)
        balance_actions = QHBoxLayout()
        balance_actions.addWidget(self.balance_reference)
        self.balance_details = QPushButton("Show balance reference details", self.fact_boxes[0])
        self.balance_details.setCheckable(True)
        self.balance_details.setMaximumHeight(21)
        balance_actions.addWidget(self.balance_details)
        balance_actions.addStretch()
        self.fact_boxes[0].layout().addLayout(balance_actions)
        self.balance_detail_text = QPlainTextEdit(self.fact_boxes[0])
        self.balance_detail_text.setReadOnly(True)
        self.balance_detail_text.setTabChangesFocus(True)
        self.balance_detail_text.setMaximumHeight(125)
        self.balance_detail_text.setAccessibleName("Reconstructed balance reference and qualifications")
        self.fact_boxes[0].layout().addWidget(self.balance_detail_text)
        self.balance_details.toggled.connect(self.balance_detail_text.setVisible)
        self.reviewed_values = QPushButton("Reviewed dated values…", self.fact_boxes[0])
        self.reviewed_values.setMaximumHeight(21)
        self.reviewed_values.clicked.connect(self._attention_clicked)
        balance_actions.insertWidget(2, self.reviewed_values)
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
        self.closure_row.hide()
        self.review_closure.setProperty("reference", None)
        self.facts.setText(message)
        self.fact_boxes[0].setTitle("Account overview")
        for box in self.fact_boxes[1:]:
            box.hide()
        self.scope.clear()
        self.scope.hide()
        self.attention.hide()
        for widget in (self.balance_reference, self.balance_details, self.balance_detail_text, self.reviewed_values):
            widget.hide()
        self.balance_reference.setProperty("reference", None)
        self.reviewed_values.setProperty("reference", None)

    def set_snapshot(self, snapshot):
        account = snapshot.account
        kind = getattr(account, "kind", "asset")
        closure = getattr(snapshot, "closure", None)
        closure_attention = getattr(snapshot, "closure_attention", ())
        self.closure_row.setVisible(closure is not None or bool(closure_attention))
        closure_text = (
            f"Closed · {closure.effective_date or 'date unknown'}"
            + (f" · {closure.date_basis}" if closure.effective_date else "")
            if closure
            else "Review account closure"
        )
        if closure:
            remaining = (
                "Remaining principal" if snapshot.tracking_scope == "principal_component" else "Remaining balance"
            )
            if closure.balance_choice == "observed_zero":
                zero = closure.zero_reference
                terminal = (
                    f"{zero_reference_label(zero)} on {zero.date}"
                    if zero is not None and closure.terminal_value_active
                    else "unknown; prior zero reference needs review"
                )
            else:
                terminal = (
                    "zero inferred" if closure.balance_choice == "zero" and closure.terminal_value_active else "unknown"
                )
            closure_text += f" · {remaining}: {terminal}"
            if closure.effective_date is None:
                closure_text += f" · Closed status known by {closure.status_as_of}"
        self.closure_summary.setText(closure_text + ("\n" + "\n".join(closure_attention) if closure_attention else ""))
        self.closure_summary.setStyleSheet(
            "background: #FFF4D6; color: #553A0D; padding: 4px;" if closure_attention else ""
        )
        self.review_closure.setProperty("reference", AccountWorkspaceReference("account_closure", snapshot.account_id))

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
            reconstruction = getattr(snapshot, "reconstruction", None)
            uncertainty_reference = reconstruction.uncertainty_reference if reconstruction else None
            source_limit = uncertainty_reference and uncertainty_reference.route == "activity"
            evidence_choice = uncertainty_reference and uncertainty_reference.route == "evidence_choices"
            anchors = reconstruction.anchor_points if reconstruction else ()
            amount = reconstruction.debit_minor if reconstruction else None
            reference = (
                f"Reference: {anchors[0].date} · "
                + {
                    "reviewed_value": "reviewed dated value",
                    "source_observed": "source observation",
                    "source_opening": "source period opening",
                    "opening_reference": "reviewed opening",
                }.get(anchors[0].series, "dated value")
                + (
                    f" · {len(anchors)} "
                    + (
                        "agreeing references"
                        if len({(point.date, point.debit_minor) for point in anchors}) == 1
                        else "supporting references"
                    )
                    if len(anchors) > 1
                    else ""
                )
                if anchors
                else "Reference: not available"
            )
            if reconstruction and amount is None:
                reference = (
                    "Source identity calculation reached its limit; saved decisions are retained"
                    if source_limit
                    else "Overlapping evidence needs a choice; category review is separate"
                    if evidence_choice
                    else "Source occurrence identity is unresolved; category review is separate"
                    if uncertainty_reference
                    else "Conflicting references; reconstruction unavailable"
                    if reconstruction.status == "conflict"
                    else "No eligible balance reference through cutoff"
                )
            titles = ("Reconstructed daily balance", "Latest observed balance / value", "Reviewed book position")
            primary = (
                f"{money(amount)} · as of {snapshot.as_of} · "
                + (
                    "principal only; excludes accrued interest / fees"
                    if snapshot.tracking_scope == "principal_component"
                    else scope
                ),
                reference + ". Parsed source evidence; carried through gaps.",
            )
            observed = snapshot.latest_observed
            observed_summary = (
                f"{money(observed[0].debit_minor)} · {observed[0].date} · {snapshot.observed_status.replace('_', ' ')}"
                + (f" · {len(observed)} observations" if len(observed) > 1 else "")
                if observed
                else "No imported balance observation"
            )
            groups = (
                primary,
                (observed_summary,),
                (f"{money(snapshot.position_debit_minor)} · opening {snapshot.opening_status.replace('_', ' ')}",),
            )
            self.scope.setText(
                f"Pending transaction reviews (all dates): {snapshot.pending_activity_all_dates} · Statement coverage through: {snapshot.latest_source_cutoff or 'Unknown'}"
            )
            detail_lines = [
                "End-of-day reconstruction from parsed source facts, independent of transaction categorization.",
                "References are independent dated facts; reconstruction does not change journals or opening-based books.",
                *[
                    f"Reference: {money(point.debit_minor)} · {point.date} · {point.basis} · {point.tracking_scope.replace('_', ' ')}"
                    for point in anchors
                ],
                *(reconstruction.qualifications if reconstruction else ("No reconstruction is available.",)),
                *[
                    f"Comparison at {item.reference.date}: {money(item.reference.debit_minor)}; "
                    f"reconstructed {money(item.reconstructed_debit_minor)}; "
                    f"difference (signed debit) {snapshot.currency} {_money(item.difference_debit_minor)}."
                    for item in (reconstruction.residuals if reconstruction else ())
                ],
                *[
                    f"Balance reference update {item.reference.date}: prior projection "
                    f"{money(item.reconstructed_debit_minor)}; new reference {money(item.reference.debit_minor)}; "
                    f"unexplained difference {money(item.difference_debit_minor)}. "
                    "Derived comparison only; no ledger entry changed."
                    for item in (reconstruction.reference_changes if reconstruction else ())
                    if item.difference_debit_minor
                ],
                *lines[2:5],
                lines[5],
                lines[0],
                *lines[7:],
            ]
            self.balance_detail_text.setPlainText("\n".join(detail_lines))
            self.balance_reference.setProperty(
                "reference",
                uncertainty_reference or AccountWorkspaceReference("balance_reference", snapshot.account_id),
            )
            self.balance_reference.setText(
                "Inspect source activity…"
                if source_limit
                else "Review evidence choices…"
                if evidence_choice
                else "Check possible repeated rows…"
                if uncertainty_reference
                else "Record balance reference…"
            )
            self.balance_reference.setAccessibleName(
                "Inspect source activity after the calculation limit"
                if source_limit
                else "Review overlapping evidence choices for this account"
                if evidence_choice
                else "Resolve possible repeated source rows for this account"
                if uncertainty_reference
                else "Record a dated balance reference for the selected account"
            )
            self.reviewed_values.setProperty("reference", AccountWorkspaceReference("dated_value", snapshot.account_id))
        self.balance_reference.setVisible(
            not tangible and (reconstruction is None or reconstruction.debit_minor is None)
        )
        self.balance_details.setVisible(not tangible)
        self.balance_detail_text.setVisible(not tangible and self.balance_details.isChecked())
        self.reviewed_values.setVisible(not tangible)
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
