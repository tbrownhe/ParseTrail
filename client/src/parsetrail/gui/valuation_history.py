"""Explicit independent valuation drafts; all financial decisions stay in core."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.gui.asset_value_form import AssetValueForm, rate_text
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, set_field_state, set_status
from parsetrail.gui.gui_lifetime import exec_disposable
from parsetrail.gui.profile_jobs import ProfileJobs


class _SortItem(QTableWidgetItem):
    def __init__(self, text, key):
        super().__init__(text)
        self.setData(Qt.UserRole, key)

    def __lt__(self, other):
        a, b = self.data(Qt.UserRole), other.data(Qt.UserRole)
        return (a is not None, a or 0) < (b is not None, b or 0)


def _point_text(point, qualification=""):
    if point is None:
        return "Excluded from this scope" if qualification.startswith("Outside confirmed ownership") else "Unknown"
    estimate = "Unknown" if point.estimated_minor is None else _money(point.estimated_minor)
    return (
        f"{estimate} USD; observation {point.value_date}, entered {_money(point.amount_minor)} USD; "
        f"annual change {rate_text(point.annual_rate_basis_points)}"
    )


def _revision_text(point):
    return (
        f"Value date: {point.value_date}\nEntered value: {_money(point.amount_minor)} USD\n"
        f"Annual change: {rate_text(point.annual_rate_basis_points)}\nNote: {point.reason}"
    )


class ValuationHistory(QDialog):
    """One selected asset, immutable history and a separately confirmed draft."""

    def __init__(self, profile, parent=None, *, account_id, account_name, preferences_paths, as_of=None):
        super().__init__(parent)
        install_form_styles(self)
        self.account_id, self.account_name = account_id, account_name
        self.as_of = as_of or date.today()
        self.snapshot = None
        self._rows = {}
        self._mode = None
        self._target = None
        self._baseline = None
        self._rendering = False
        self._notice = None
        self._notice_state = "neutral"
        self._pending_write = None
        self.changed = False
        self.setWindowTitle("Valuation history — " + account_name)
        self.resize(1000, 740)
        root = QVBoxLayout(self)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget(self.scroll)
        layout = QVBoxLayout(body)
        self.summary = QLabel("Reading valuation history…", body)
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.summary)
        hint = QLabel(
            "All value dates, including dates after this scope and disposed assets, appear below. "
            "Valuations do not change purchase cost, journals, spending or ownership.",
            body,
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 5, body)
        self.table.setAccessibleName("All valuation revisions; select one to inspect or correct")
        self.table.setHorizontalHeaderLabels(("Value date", "Entered USD", "Annual change", "Status", "Scope"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setMinimumHeight(140)
        self.table.setMaximumHeight(270)
        for column in range(4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selected)
        layout.addWidget(self.table)
        self.details = QPlainTextEdit(body)
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Full valuation note and retained provenance")
        self.details.setMinimumHeight(95)
        self.details.setMaximumHeight(145)
        layout.addWidget(self.details)
        self.comparison_toggle = QPushButton("Compare observations (optional)…", body)
        self.comparison_toggle.setCheckable(True)
        self.comparison_toggle.setAutoDefault(False)
        layout.addWidget(self.comparison_toggle)
        self.comparison = QWidget(body)
        self.comparison.setVisible(False)
        self.comparison_toggle.toggled.connect(self.comparison.setVisible)
        compare_layout = QVBoxLayout(self.comparison)
        choices = QHBoxLayout()
        self.compare_first = QComboBox(self.comparison)
        self.compare_second = QComboBox(self.comparison)
        self.compare_first.setAccessibleName("First active observation for comparison")
        self.compare_second.setAccessibleName("Second active observation for comparison")
        for field in (self.compare_first, self.compare_second):
            field.setMinimumContentsLength(15)
            field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            choices.addWidget(field, 1)
            field.currentIndexChanged.connect(self._compare)
        compare_layout.addLayout(choices)
        self.comparison_result = QLabel("Choose two distinct active observations explicitly.", self.comparison)
        self.comparison_result.setWordWrap(True)
        compare_layout.addWidget(self.comparison_result)
        self.use_comparison = QPushButton("Use rounded rate in draft only", self.comparison)
        self.use_comparison.setAutoDefault(False)
        self.use_comparison.clicked.connect(self._use_comparison)
        compare_layout.addWidget(self.use_comparison)
        self._comparison_rate = None
        layout.addWidget(self.comparison)
        actions = QHBoxLayout()
        self.add_button = QPushButton("Add valuation", body)
        self.correct_button = QPushButton("Correct selected…", body)
        self.withdraw_button = QPushButton("Withdraw selected…", body)
        self.copy_button = QPushButton("Add using details", body)
        self.add_button.clicked.connect(lambda: self._start("add"))
        self.correct_button.clicked.connect(lambda: self._start("correct"))
        self.withdraw_button.clicked.connect(lambda: self._start("withdraw"))
        self.copy_button.clicked.connect(lambda: self._start("copy"))
        for button in (self.add_button, self.correct_button, self.withdraw_button, self.copy_button):
            button.setAutoDefault(False)
            actions.addWidget(button)
        layout.addLayout(actions)
        self.mode_label = QLabel(body)
        self.mode_label.setWordWrap(True)
        layout.addWidget(self.mode_label)
        self.form = AssetValueForm(body, value_date=self.as_of)
        self.form.setCheckable(False)
        self.form.setChecked(True)
        self.form.setTitle("Unsaved valuation")
        layout.addWidget(self.form)
        self.withdraw_reason = QLineEdit(body)
        self.withdraw_reason.setMaxLength(500)
        self.withdraw_reason.setPlaceholderText("Required: why this observation should be withdrawn")
        self.withdraw_reason.setAccessibleName("Withdrawal reason")
        layout.addWidget(self.withdraw_reason)
        layout.addStretch()
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        self.review_button = buttons.addButton("Review before saving…", QDialogButtonBox.ActionRole)
        self.cancel_draft_button = buttons.addButton("Cancel draft", QDialogButtonBox.ActionRole)
        self.reload_button = buttons.addButton("Reload history", QDialogButtonBox.ActionRole)
        for button in buttons.buttons():
            button.setAutoDefault(False)
        self.review_button.clicked.connect(self._review)
        self.cancel_draft_button.clicked.connect(self._cancel_draft)
        self.reload_button.clicked.connect(self._reload)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.form.value_date.dateChanged.connect(self._edited)
        for field in (self.form.amount, self.form.rate, self.form.reason, self.withdraw_reason):
            field.textChanged.connect(self._edited)
        self._update()
        self.refresh()

    def refresh(self):
        self.jobs.submit(
            "history",
            CompoundCommand(
                "read_set",
                (
                    StoreCommand("tangible_asset_value_history", (self.account_id,), {"as_of": self.as_of}),
                    StoreCommand("tangible_asset_values", kwargs={"as_of": self.as_of}),
                    StoreCommand("acquisition_snapshot", kwargs={"as_of": self.as_of}),
                ),
            ),
        )

    def _selected_revision(self):
        selected = self.table.selectedItems()
        return self._rows.get(selected[0].data(Qt.UserRole + 1)) if selected else None

    def _selected(self):
        selected = self._selected_revision()
        if selected is None:
            self.details.setPlainText(
                "Select a valuation to inspect its note and history. No observation is selected automatically."
            )
        else:
            observation, revision = selected
            related = tuple(a for a in self.snapshot.actions if a.observation_id == observation.observation_id)
            history = "\n".join(f"{a.created_at} · {a.action}: {a.reason}" for a in related)
            self.details.setPlainText(
                _revision_text(revision) + f"\nStatus: {revision.status}\nRecorded: {revision.created_at}\n"
                f"Provenance: {revision.provenance}\nQualification: {observation.qualification or 'None'}\n"
                f"Observation: {observation.observation_id}; revision: {revision.revision_id}\n"
                f"Replaces revision: {revision.prior_revision_id or 'None'}\n{history}"
            )
        self._update()

    def _completed(self, key, result):
        if key == "history":
            self.snapshot, values, acquisitions = result
            point = next((p for p in values if p.account_id == self.account_id), None)
            total = next((t for t in acquisitions.totals if t.asset_account_id == self.account_id), None)
            cost = _money(total.recorded_cost_minor) + " USD" if total is not None else "No recorded purchases"
            qualification = (
                " Review after purchase return is required."
                if (self.account_id in acquisitions.valuation_review_required)
                else ""
            )
            self.summary.setText(
                f"{self.account_name}\nEstimate as of {self.as_of}: {_point_text(point, self.snapshot.qualification)}.{qualification}\n"
                f"{self.snapshot.qualification}\n"
                f"Recorded purchase cost: {cost}. Earlier cost history may be incomplete."
            )
            self._rendering = True
            selected = self._selected_revision()
            selected_id = selected[1].revision_id if selected else None
            self._rows = {r.revision_id: (o, r) for o in self.snapshot.observations for r in o.revisions}
            self.table.setSortingEnabled(False)
            self.table.clearSelection()
            self.table.setRowCount(len(self._rows))
            for row, (observation, revision) in enumerate(self._rows.values()):
                columns = (
                    _SortItem(str(revision.value_date), revision.value_date.toordinal()),
                    _SortItem(_money(revision.amount_minor), revision.amount_minor),
                    _SortItem(rate_text(revision.annual_rate_basis_points), revision.annual_rate_basis_points),
                    QTableWidgetItem(revision.status.title()),
                    QTableWidgetItem(
                        "Replaced by correction; retained for history"
                        if revision.status == "corrected"
                        else "Withdrawn observation; retained for history"
                        if revision.status == "withdrawn"
                        else "After as of"
                        if revision.value_date > self.as_of
                        else observation.qualification or "Within date scope"
                    ),
                )
                for column, item in enumerate(columns):
                    item.setData(Qt.UserRole + 1, revision.revision_id)
                    item.setToolTip(item.text())
                    if column in (1, 2):
                        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.table.setItem(row, column, item)
            self.table.setSortingEnabled(True)
            self.table.sortItems(0, Qt.DescendingOrder)
            self.table.setCurrentCell(-1, -1)
            if selected_id in self._rows:
                for row in range(self.table.rowCount()):
                    if self.table.item(row, 0).data(Qt.UserRole + 1) == selected_id:
                        self.table.selectRow(row)
                        break
            self._rendering = False
            self._populate_comparison()
            self._selected()
        elif key == "preview":
            self._confirm_preview(result)
        elif key == "retry_basis":
            # Refresh only the service admission token; the frozen financial
            # command keeps its original guarded revision and durable request.
            self.jobs.submit("save", self._pending_write, write=True)
        elif key == "save":
            self.changed = True
            self._pending_write = None
            self._clear_draft()
            self._notice = (
                "Saved. The original and all corrections remain in history. No journal or purchase cost changed."
            )
            self._notice_state = "saved"
            self.refresh()
        self._update()

    def _state(self):
        return (
            self.form.value_date.date().toPython(),
            self.form.amount.text(),
            self.form.rate.text(),
            self.form.reason.text(),
            self.withdraw_reason.text(),
        )

    def _populate_comparison(self):
        first, second = self.compare_first.currentData(), self.compare_second.currentData()
        for combo, identity in ((self.compare_first, first), (self.compare_second, second)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Choose an active observation…", None)
            for _observation, revision in self._rows.values():
                if revision.status == "active" and revision.eligible:
                    combo.addItem(f"{revision.value_date} · {_money(revision.amount_minor)} USD", revision.revision_id)
            combo.setCurrentIndex(max(0, combo.findData(identity)))
            combo.blockSignals(False)
        self._compare()

    def _compare(self, *_args):
        self._comparison_rate = None
        self.use_comparison.setEnabled(False)
        first, second = self.compare_first.currentData(), self.compare_second.currentData()
        if first is None or second is None:
            self.comparison_result.setText(
                "Choose two distinct active observations explicitly. This compares observations, not a saved projection policy."
            )
            return
        from parsetrail.core.asset_values import observed_annualized_change

        try:
            a, b = self._rows[first][1], self._rows[second][1]
            rate = observed_annualized_change(a, b)
        except ValueError as error:
            self.comparison_result.setText("Comparison unavailable: " + str(error))
            return
        days = (b.value_date - a.value_date).days
        # Presentation stays bounded even for a valid extreme one-day ratio.
        # The core owns the observed calculation; the ordinary form validates
        # whether its rounded result can be used as a projection rate.
        if not Decimal(-10000) <= rate <= Decimal(100000):
            self.comparison_result.setText(
                f"Observed annualized change is outside the supported projection-rate range (-100% to +1000%). "
                f"{days} days; 365.2425-day year basis. It cannot be used in a draft."
            )
            return
        rounded = int(rate.to_integral_value(rounding=ROUND_HALF_UP))
        self._comparison_rate = rounded
        self.comparison_result.setText(
            f"Observed annualized change: {rate / 100:+.4f}% over {days} days (365.2425-day year basis). "
            f"Rounded draft rate: {rate_text(rounded)}. No projection policy has been saved."
        )
        self.use_comparison.setEnabled(self._mode in ("add", "correct") and not self.jobs.pending)

    def _use_comparison(self):
        if self._comparison_rate is not None and self._mode in ("add", "correct") and not self.jobs.pending:
            self.form.rate.setText(str(Decimal(self._comparison_rate) / 100))
            QTimer.singleShot(0, self, self._reveal_editor)

    def _reveal_editor(self):
        # Show/hide changes settle in Qt's layout before choosing a scroll
        # position. Context ownership cancels this action with the dialog.
        if self._mode is not None and not self.jobs.pending:
            self.scroll.ensureWidgetVisible(self.withdraw_reason if self._mode == "withdraw" else self.form)

    def _dirty(self):
        return self._mode is not None and self._state() != self._baseline

    def _discard_allowed(self):
        if not self._dirty():
            return True
        message = QMessageBox(self)
        message.setWindowTitle("Unsaved valuation draft")
        message.setText("Discard this unsaved valuation draft?")
        message.setStandardButtons(QMessageBox.Discard | QMessageBox.Cancel)
        message.button(QMessageBox.Cancel).setText("Keep editing")
        message.button(QMessageBox.Discard).setText("Discard draft")
        message.setDefaultButton(QMessageBox.Cancel)
        return exec_disposable(message) == QMessageBox.Discard

    def _start(self, mode):
        if self.jobs.pending or not self._discard_allowed():
            return
        selected = self._selected_revision()
        if mode != "add" and selected is None:
            return
        if mode in ("correct", "withdraw") and selected[1].status != "active":
            return
        self._rendering = True
        self._mode = "add" if mode == "copy" else mode
        self._target = selected[1] if mode in ("correct", "withdraw") else None
        self.form.reset()
        self.form.setChecked(True)
        self.form.reason.clear()
        self.withdraw_reason.clear()
        if mode in ("copy", "correct"):
            self.form.load(selected[1])
        self._notice = None
        self._pending_write = None
        self._baseline = self._state()
        self._rendering = False
        self._update()
        QTimer.singleShot(0, self, self._reveal_editor)
        (self.withdraw_reason if mode == "withdraw" else self.form.value_date).setFocus()

    def _clear_draft(self):
        self._mode = self._target = self._baseline = None
        self._pending_write = None

    def _cancel_draft(self):
        if not self.jobs.pending and self._discard_allowed():
            self._clear_draft()
            self._notice = None
            self._update()

    def _reload(self):
        if not self.jobs.pending and self._discard_allowed():
            self._clear_draft()
            self._notice = None
            self.refresh()

    def _edited(self, *_args):
        if not self._rendering:
            self._notice = None
            self._pending_write = None
            self._update()

    def _proposal(self):
        if self._mode == "withdraw":
            reason = self.withdraw_reason.text().strip()
            if not reason:
                raise ValueError("Enter a withdrawal reason.")
            return {"reason": reason}
        point = self.form.proposal()
        return {
            "value_date": point.value_date,
            "amount_minor": point.amount_minor,
            "annual_rate_basis_points": point.annual_rate_basis_points,
            "reason": point.reason,
        }

    def _review(self):
        if self.jobs.pending or self._mode is None:
            return
        if self._pending_write is not None:
            # An unconfirmed delivery must reuse the exact durable request,
            # including its proof and idempotency key. A second Add must never
            # be inferred from a retry click.
            self.jobs.submit(
                "retry_basis", StoreCommand("tangible_asset_value_history", (self.account_id,), {"as_of": self.as_of})
            )
            return
        try:
            fields = self._proposal()
        except ValueError as error:
            self._notice, self._notice_state = str(error), "invalid"
            self._update()
            return
        self.jobs.submit(
            "preview",
            StoreCommand(
                "preview_tangible_asset_value",
                (self.account_id,),
                {
                    "action": self._mode,
                    "observation_id": self._target.observation_id if self._target else None,
                    "as_of": self.as_of,
                    **fields,
                },
            ),
        )

    def _confirm_preview(self, preview):
        if self._target and (preview.expected_revision_id, preview.expected_version) != (
            self._target.revision_id,
            self._target.version,
        ):
            self._notice = "This observation changed since you selected it. Your draft is retained. Reload history and review the current revision before saving."
            self._notice_state = "blocked"
            return
        fields = self._proposal()
        text = f"{self.account_name}\n{self._mode.title()} valuation\n\n"
        if self._target:
            text += "Selected original\n" + _revision_text(self._target) + "\n\n"
        if self._mode == "withdraw":
            text += (
                "Withdrawal reason: "
                + fields["reason"]
                + "\n\nExcludes this observation from valuation calculations. The original remains in history.\n"
            )
        else:
            point = self.form.proposal()
            text += "Proposed observation\n" + _revision_text(point) + "\n\n"
            if self._mode == "correct":
                text += "Replaces this observation for valuation calculations. The original remains in history. Other active observations remain unchanged.\n"
        text += (
            f"\nBefore, as of {self.as_of}: {_point_text(preview.before, preview.qualification)}"
            + (" · Review after purchase return required" if preview.before_valuation_review_required else "")
            + f"\nAfter, as of {self.as_of}: {_point_text(preview.after, preview.qualification)}"
            + (" · Review after purchase return required" if preview.after_valuation_review_required else "")
            + "\n"
            f"Qualification: {preview.qualification}\n\nNo journals, purchase cost or ownership dates change."
        )
        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm " + self._mode + " valuation")
        dialog.resize(720, 580)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit(text, dialog)
        details.setReadOnly(True)
        details.setAccessibleName("Valuation change and resulting estimate")
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, dialog)
        save = buttons.addButton(
            {"add": "Save observation", "correct": "Save correction", "withdraw": "Withdraw observation"}[self._mode],
            QDialogButtonBox.AcceptRole,
        )
        save.setAutoDefault(False)
        buttons.button(QDialogButtonBox.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if exec_disposable(dialog) != QDialog.Accepted:
            return
        kwargs = {
            **fields,
            "expected_profile_revision": preview.history.profile_revision,
            "expected_history_sha256": preview.history.proof_sha256,
            "request_id": uuid4().hex,
        }
        if self._target:
            kwargs.update(expected_revision_id=preview.expected_revision_id, expected_version=preview.expected_version)
        identifier = self._target.observation_id if self._target else self.account_id
        command = StoreCommand(self._mode + "_tangible_asset_value", (identifier,), kwargs)
        self._pending_write = command
        self.jobs.submit("save", command, write=True)

    def _busy(self, _busy):
        self._update()

    def _update(self):
        busy = self.jobs.pending if hasattr(self, "jobs") else True
        retry = self._pending_write is not None
        selected = self._selected_revision()
        active = selected is not None and selected[1].status == "active"
        self.add_button.setEnabled(self.snapshot is not None and not busy and not retry)
        self.correct_button.setEnabled(active and not busy and not retry)
        self.withdraw_button.setEnabled(active and not busy and not retry)
        self.copy_button.setEnabled(selected is not None and not busy and not retry)
        self.table.setEnabled(not busy)
        self.comparison.setEnabled(not busy and not retry)
        self.comparison_toggle.setEnabled(not busy and not retry)
        self.use_comparison.setEnabled(
            self._comparison_rate is not None and self._mode in ("add", "correct") and not busy and not retry
        )
        self.form.setVisible(self._mode in ("add", "correct"))
        self.form.setEnabled(not busy and not retry)
        self.withdraw_reason.setVisible(self._mode == "withdraw")
        self.withdraw_reason.setEnabled(not busy and not retry)
        label = (
            "Unsaved correction of " + str(self._target.value_date) + " observation. Its date is freely editable."
            if self._mode == "correct"
            else "Unsaved withdrawal of "
            + str(self._target.value_date)
            + " observation. Enter a reason, then review the fallback estimate."
            if self._mode == "withdraw"
            else "Unsaved new observation. Add records another independent dated value."
            if self._mode == "add"
            else "Select an observation to correct or withdraw, or add a new valuation."
        )
        self.mode_label.setText(label)
        ready = False
        message = label
        if self._mode:
            try:
                self._proposal()
                ready = True
            except ValueError as error:
                message = str(error)
        self.form.update_cues()
        set_field_state(self.withdraw_reason, "ready" if self.withdraw_reason.text().strip() else "required")
        self.review_button.setEnabled(ready and not busy)
        self.review_button.setText("Retry confirmed save" if retry else "Review before saving…")
        self.cancel_draft_button.setEnabled(self._mode is not None and not busy)
        self.reload_button.setEnabled(not busy)
        set_field_state(self.review_button, "ready" if ready and not busy else "neutral")
        set_status(
            self.status,
            "loading" if busy else self._notice_state if self._notice else "ready" if ready else "neutral",
            "Finishing confirmed save…"
            if getattr(self, "jobs", None) and self.jobs.writing
            else "Loading…"
            if busy
            else self._notice or message,
        )

    def _failed(self, key, error):
        self._notice = (
            "Save was refused or could not be confirmed. Your draft is retained. Retry confirmed save reuses the exact request; reload history to inspect saved results. "
            if key == "save"
            else "Valuation history or preview could not be loaded. Your draft is retained. "
        ) + str(error)
        self._notice_state = "blocked"
        self._update()

    def reject(self):
        if self.jobs.writing:
            set_status(self.status, "loading", "Finishing the confirmed save before closing.")
            return
        if self._discard_allowed() and self.jobs.close():
            super().reject()

    def closeEvent(self, event):
        if self.jobs.writing or not self._discard_allowed() or not self.jobs.close():
            event.ignore()
            return
        event.accept()
