"""Explicit, scoped same-account statement identity review over worker snapshots."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.institutions import institution_label
from parsetrail.core.original_navigation import OriginalDocumentRequest
from parsetrail.core.profile_commands import CompoundCommand
from parsetrail.gui.account_charts import _amount
from parsetrail.gui.account_consolidation import _account_label, _label
from parsetrail.gui.csv_import_preview import _ExplicitDecisionButton
from parsetrail.gui.form_state import install_form_styles, install_table_selection, set_field_state, set_status
from parsetrail.gui.original_navigation import navigate_to_original
from parsetrail.gui.profile_jobs import ProfileJobs


def _masked(identity):
    return "ending " + identity[-4:] if identity else "Not established"


def _origin(alias):
    return {
        "authored_full": "Account metadata",
        "authored_alias": "Entered identity",
        "retained_source": "Retained statement",
        "imported_configuration": "Imported configuration claim",
    }[alias.provenance_kind]


def _table(headers):
    table = QTableWidget(0, len(headers))
    install_table_selection(table)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setTabKeyNavigation(False)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    table.setMinimumHeight(115)
    return table


def _rows(table, rows):
    table.setRowCount(len(rows))
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            cell = QTableWidgetItem(str(value))
            cell.setToolTip(str(value))
            table.setItem(row, column, cell)
    table.resizeRowsToContents()


def _fit_rows(table, maximum):
    table.setFixedHeight(
        min(maximum, table.horizontalHeader().height() + sum(table.rowHeight(i) for i in range(table.rowCount())) + 4)
    )


class AccountContinuity(QDialog):
    """Disposable GUI-owned jobs; confirmed writes finish before disposal.

    The service owns all admission, compatibility and atomicity. The optional
    workspace configuration contains data-only catalog paths/public trust.
    """

    continued = Signal(str)

    def __init__(self, profile, account_id=None, parent=None, *, preferences_paths=None, workspace_config=None):
        super().__init__(parent)
        self.profile = Path(profile)
        self.preferences_paths = preferences_paths
        self.workspace_config = workspace_config
        self._preferred = account_id
        self.accounts = self.history = self.approved_aliases = ()
        self.snapshot = self.continuity_result = None
        self._rendering = self._close_pending = False
        self._history_rows = ()
        self.setWindowTitle("Same account, different statement identity")
        self.resize(900, 700)
        install_form_styles(self)
        layout = QVBoxLayout(self)
        title = _label("One actual account, two ParseTrail records")
        title.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(title)
        layout.addWidget(
            _label(
                "Use this for a continuing account whose statement identity changed. Separate accounts connected by a payment or rollover belong in Transfers."
            )
        )
        self.tabs = QTabWidget(self)
        layout.addWidget(self.tabs, 1)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget(scroll)
        review = QVBoxLayout(body)
        form = QFormLayout()
        self.keep, self.absorb = QComboBox(body), QComboBox(body)
        for combo in (self.keep, self.absorb):
            combo.setMinimumContentsLength(24)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.keep.setAccessibleName("Use this record in account lists")
        self.absorb.setAccessibleName("Other record of the same account")
        form.addRow("Use this record in account lists *", self.keep)
        form.addRow("Other record *", self.absorb)
        review.addLayout(form)
        self.scope = _label(
            "Choose both records. Matching amounts or numbers support review; they do not prove account identity."
        )
        review.addWidget(self.scope)
        self.boundaries = _table(
            ("Record / institution", "Statement dates", "Available boundary balances", "Product / scope")
        )
        self.boundaries.setAccessibleName("Account evidence and source balances")
        self.boundaries.setMaximumHeight(145)
        review.addWidget(self.boundaries)
        evidence = QHBoxLayout()
        self.source_choice = QComboBox(body)
        self.source_choice.setAccessibleName("Statement original to inspect")
        self.source_choice.setMinimumContentsLength(20)
        self.source_choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        evidence.addWidget(self.source_choice, 1)
        self.original_button = QPushButton("See original", body)
        self.original_button.setAutoDefault(False)
        self.original_button.clicked.connect(self._open_original)
        evidence.addWidget(self.original_button)
        review.addLayout(evidence)
        self.boundaries.itemSelectionChanged.connect(self._source_selection)
        review.addWidget(_label("Exact statement contexts authorized for this continuing account"))
        self.aliases = _table(
            ("Institution", "Statement identity", "Form", "Kind / product", "Currency", "Scope", "Origin")
        )
        self.aliases.setAccessibleName("Exact approved statement identity contexts")
        self.aliases.setMaximumHeight(165)
        review.addWidget(self.aliases)
        review.addWidget(
            _label(
                "These exact contexts remain separate. Other accounts or products at either institution are not authorized. Normal import validation and abbreviated-number safeguards still apply."
            )
        )
        self.blockers = _label()
        self.blockers.setAccessibleName("Prerequisites and recovery")
        review.addWidget(self.blockers)
        reasons = QFormLayout()
        self.reference, self.reason = QLineEdit(body), QLineEdit(body)
        self.reference.setPlaceholderText("For example: reviewed statement dates or bank notice")
        self.reason.setPlaceholderText("Explain why these are one continuing account")
        for field in (self.reference, self.reason):
            field.setMaxLength(500)
            field.textChanged.connect(self._update_actions)
        reasons.addRow("Supporting reference *", self.reference)
        reasons.addRow("Reason *", self.reason)
        review.addLayout(reasons)
        review.addStretch()
        scroll.setWidget(body)
        self.tabs.addTab(scroll, "Review same account")
        history_panel = QWidget(self.tabs)
        history_layout = QVBoxLayout(history_panel)
        history_layout.addWidget(
            _label(
                "Previously approved identities for the selected continuing record. Select a row for its review reason and supporting reference."
            )
        )
        self.history_table = _table(("Approved", "Institution", "Statement identity", "Product / scope", "Origin"))
        self.history_table.setAccessibleName("Approved identity history")
        history_layout.addWidget(self.history_table, 1)
        self.history_details = _label("No identities have been approved for this record.")
        history_layout.addWidget(self.history_details)
        self.history_original = QPushButton("See retained statement", history_panel)
        self.history_original.setAutoDefault(False)
        self.history_original.setEnabled(False)
        self.history_original.setToolTip(
            "Available for a statement-backed context. Entered metadata and configuration claims do not supply a statement original."
        )
        self.history_original.clicked.connect(self._open_history_original)
        history_layout.addWidget(self.history_original, 0, Qt.AlignLeft)
        self.history_table.itemSelectionChanged.connect(self._history_selected)
        self.tabs.addTab(history_panel, "Approved identities")
        self.same_account = QCheckBox("I confirm these records are the same account", self)
        self.same_account.setAccessibleName(
            "I reviewed these statements and confirm these records are one underlying account; no funds moved between them"
        )
        self.same_account.toggled.connect(self._update_actions)
        layout.addWidget(self.same_account)
        self.review_attestation = _label(
            "I reviewed these statements and confirm these records are one underlying account; no funds moved between them."
        )
        layout.addWidget(self.review_attestation)
        self.limit = _label(
            "The other record leaves ordinary account choices; its sources and saved accounting remain. No one-click undo: later work may depend on this decision. Recover from a prior backup if needed. Cash/card account-total records only; loans and rollovers are outside this workflow."
        )
        layout.addWidget(self.limit)
        self.status = _label("Loading accounts…")
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.action_button = _ExplicitDecisionButton("Confirm same account")
        self.action_button.clicked.connect(self._save)
        actions.addWidget(self.action_button)
        self.reload_button = QPushButton("Reload", self)
        self.reload_button.setAutoDefault(False)
        self.reload_button.clicked.connect(self.reload)
        actions.addWidget(self.reload_button)
        actions.addStretch()
        self.close_button = _ExplicitDecisionButton("Cancel")
        self.close_button.clicked.connect(self.reject)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        self.jobs = ProfileJobs(self, self.profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.keep.currentIndexChanged.connect(self._keep_changed)
        self.absorb.currentIndexChanged.connect(self._pair_changed)
        self.reload()

    def _catalog_kwargs(self):
        return {"workspace": self.workspace_config} if self.workspace_config is not None else {}

    def reload(self):
        if self.jobs.writing:
            return
        self.snapshot = None
        self.same_account.setChecked(False)
        self.jobs.submit(
            "accounts", CompoundCommand("account_continuity_accounts", (self.keep.currentData() or self._preferred,))
        )

    def _keep_changed(self, *_args):
        if self._rendering:
            return
        previous = self.absorb.currentData()
        self._rendering = True
        self.absorb.clear()
        self.absorb.addItem("Choose the other record…", None)
        for account in self.accounts:
            if account.id != self.keep.currentData():
                self.absorb.addItem(_account_label(account), account.id)
                self.absorb.setItemData(self.absorb.count() - 1, _account_label(account), Qt.ToolTipRole)
        self.absorb.setCurrentIndex(max(0, self.absorb.findData(previous)))
        self._rendering = False
        self._render_history()
        self._pair_changed()

    def _pair_changed(self, *_args):
        if self._rendering or self.jobs.writing:
            return
        self.snapshot = None
        self.same_account.setChecked(False)
        self.boundaries.setRowCount(0)
        self.aliases.setRowCount(0)
        self.source_choice.clear()
        self.blockers.clear()
        kept, other = self.keep.currentData(), self.absorb.currentData()
        if kept and other:
            self.scope.setText("Checking the selected statements and saved accounting…")
            self.jobs.cancel_reads()
            self.jobs.submit(
                ("preview", kept, other),
                CompoundCommand("account_continuity_snapshot", (kept, other), self._catalog_kwargs()),
            )
        else:
            self.jobs.cancel_reads()
            self.status.setText(
                "Choose both records to review. Previously approved identities are available in the next tab."
            )
            self._update_actions()

    def _loaded(self, key, result):
        if key == "accounts":
            self.accounts, selected, self.history, self.approved_aliases = result
            self._rendering = True
            self.keep.clear()
            self.keep.addItem("Choose the continuing record…", None)
            for account in self.accounts:
                self.keep.addItem(_account_label(account), account.id)
                self.keep.setItemData(self.keep.count() - 1, _account_label(account), Qt.ToolTipRole)
            self.keep.setCurrentIndex(max(0, self.keep.findData(selected)))
            self._rendering = False
            self._keep_changed()
            if len(self.accounts) < 2 and self._history_rows:
                self.tabs.setCurrentIndex(1)
        elif key[0] == "preview" and key[1:] == (self.keep.currentData(), self.absorb.currentData()):
            self.snapshot = result
            self._render_snapshot()
        elif key[0] == "save":
            self.continuity_result = result
            self.history = (*self.history, result)
            self.approved_aliases = (
                *self.approved_aliases,
                *(
                    replace(alias, continuity_id=result.consolidation_id, canonical_account_id=result.kept_account_id)
                    for alias in self.snapshot.retained_aliases
                ),
            )
            self._render_history()
            self.same_account.setChecked(False)
            self.status.setText(
                "Saved. Use the continuing record in account lists. Its prior statement identities and source history are retained."
            )
            self.close_button.setText("Close")
            self.continued.emit(key[1])
            if self._close_pending:
                self.accept()
        self._update_actions()

    def _render_snapshot(self):
        snapshot = self.snapshot
        accounts = {a.id: a for a in (snapshot.kept_account, snapshot.absorbed_account)}
        rows = []
        for boundary in snapshot.boundaries:
            account = accounts.get(boundary.account_id)
            currencies = {
                alias.currency for alias in snapshot.retained_aliases if alias.member_account_id == boundary.account_id
            }
            currency = next(iter(currencies)) if len(currencies) == 1 else "Currency not established"
            name = account.name if account else "Retained member record"
            institution = (
                institution_label(account.institution_key)
                if account and account.institution_key
                else "Institution not established"
            )
            dates = f"First: {boundary.first_source_date or 'Unknown'}\nLast: {boundary.last_source_date or 'Unknown'}"
            if boundary.undated_source_count:
                dates += f"\nUndated documents: {boundary.undated_source_count}"
            balances = []
            for label, sources, opening in (
                ("First opening", boundary.first_sources, True),
                ("Latest closing", boundary.last_sources, False),
            ):
                values = tuple(
                    dict.fromkeys(
                        _amount(
                            s.opening_minor if opening else s.closing_minor,
                            s.currency or (currency + " (account context)"),
                            1,
                        )
                        + " · "
                        + s.tracking_scope.replace("_", " ")
                        for s in sources
                    )
                )
                balances.append(label + ": " + ("; ".join(values) if values else "Unknown"))
            rows.append(
                (
                    name + "\n" + institution,
                    dates,
                    "\n".join(balances),
                    (account.product_type or "Unknown product")
                    + " · "
                    + currency
                    + " · "
                    + account.tracking_scope.replace("_", " ")
                    if account
                    else "See exact contexts below",
                )
            )
        _rows(self.boundaries, rows)
        _fit_rows(self.boundaries, 230)
        if rows:
            self.boundaries.selectRow(0)
        _rows(self.aliases, [self._alias_values(alias) for alias in snapshot.retained_aliases])
        _fit_rows(self.aliases, 190)
        recovery = ""
        if snapshot.blockers:
            recovery = "\nCancel and correct the named conflict, then reload this pair."
            if any("opening" in item.lower() or "dated values" in item.lower() for item in snapshot.blockers):
                recovery += " In Accounts → More → Reviewed openings, dated values and closure…, correct or withdraw the conflicting decision."
            recovery += " Separate loans, rollovers or genuine transfers cannot be joined here."
        self.blockers.setText("\n".join((*snapshot.blockers, *snapshot.warnings)) + recovery)
        set_field_state(self.blockers, "blocked" if snapshot.blockers else "readonly")
        self.scope.setText(
            f"Continue as {snapshot.kept_account.name}; hide {snapshot.absorbed_account.name} from ordinary choices. {snapshot.source_count} documents and {snapshot.journal_entry_count} journal entries retained. Source balances use debit-side signs; account currency is labelled where the source does not name one. Balances do not prove identity."
        )
        self.status.setText(
            "Resolve the prerequisites above before confirming."
            if snapshot.blockers
            else "Review both statements, complete the reference and reason, then confirm the same-account statement."
        )

    @staticmethod
    def _alias_values(alias):
        return (
            institution_label(alias.institution_key),
            _masked(alias.source_identity),
            alias.source_identity_form.replace("_", " "),
            alias.kind + " / " + alias.product_type,
            alias.currency,
            alias.tracking_scope.replace("_", " "),
            _origin(alias),
        )

    def _source_selection(self):
        self.source_choice.clear()
        row = self.boundaries.currentRow()
        if self.snapshot is not None and 0 <= row < len(self.snapshot.boundaries):
            boundary = self.snapshot.boundaries[row]
            seen = set()
            for label, sources in (("First", boundary.first_sources), ("Latest", boundary.last_sources)):
                for source in sources:
                    if source.source_sha256 in seen:
                        continue
                    seen.add(source.source_sha256)
                    self.source_choice.addItem(
                        f"{label} statement · {_masked(source.source_identity)} · {source.period_end or source.period_start or 'Date unknown'}",
                        source.source_sha256,
                    )
        self.original_button.setEnabled(self.source_choice.count() > 0 and not self.jobs.writing)

    def _open_original(self):
        source = self.source_choice.currentData()
        if source and not self.jobs.writing:
            navigate_to_original(
                self,
                (OriginalDocumentRequest(source, "Same-account statement identity review"),),
                profile=self.profile,
                preferences_paths=self.preferences_paths,
            )

    def _render_history(self):
        self._history_rows = tuple(
            a for a in self.approved_aliases if a.canonical_account_id == self.keep.currentData()
        )
        records = {r.consolidation_id: r for r in self.history}
        _rows(
            self.history_table,
            [
                (
                    records[a.continuity_id].created_at[:10],
                    institution_label(a.institution_key),
                    _masked(a.source_identity),
                    a.product_type + " · " + a.tracking_scope.replace("_", " "),
                    _origin(a),
                )
                for a in self._history_rows
            ],
        )
        self.history_details.setText(
            "Select an approved context for its full review details."
            if self._history_rows
            else "No identities have been approved for this record."
        )

    def _tab_changed(self, *_args):
        review = self.tabs.currentIndex() == 0
        for field in (self.same_account, self.review_attestation, self.limit, self.action_button):
            field.setVisible(review)
        self.close_button.setText("Cancel" if review and self.continuity_result is None else "Close")
        self._update_actions()
        if self._history_rows:
            self.history_table.selectRow(0)

    def _history_selected(self):
        row = self.history_table.currentRow()
        if not 0 <= row < len(self._history_rows):
            self.history_original.setEnabled(False)
            return
        alias = self._history_rows[row]
        self.history_original.setEnabled(bool(alias.source_sha256) and not self.jobs.writing)
        record = next(r for r in self.history if r.consolidation_id == alias.continuity_id)
        self.history_details.setText(
            f"{institution_label(alias.institution_key)} · {_masked(alias.source_identity)} · {alias.source_identity_form.replace('_', ' ')} · {alias.kind} / {alias.product_type} · {alias.currency} · {alias.tracking_scope.replace('_', ' ')}\nOrigin: {_origin(alias)}\nReason: {record.reason}\nReference: {record.reference}"
        )

    def _open_history_original(self):
        row = self.history_table.currentRow()
        if 0 <= row < len(self._history_rows) and not self.jobs.writing:
            source = self._history_rows[row].source_sha256
            if source:
                navigate_to_original(
                    self,
                    (OriginalDocumentRequest(source, "Approved same-account statement identity"),),
                    profile=self.profile,
                    preferences_paths=self.preferences_paths,
                )

    def _update_actions(self, *_args):
        if not hasattr(self, "jobs"):
            return
        busy, saved = self.jobs.pending, self.continuity_result is not None
        for control in (self.keep, self.absorb, self.reference, self.reason):
            control.setEnabled(not self.jobs.writing and not saved)
        self.same_account.setEnabled(
            not busy and not saved and self.snapshot is not None and not self.snapshot.blockers
        )
        self.reload_button.setEnabled(not busy and not saved)
        self.close_button.setEnabled(not self.jobs.writing)
        self.original_button.setEnabled(self.source_choice.count() > 0 and not self.jobs.writing)
        row = self.history_table.currentRow()
        self.history_original.setEnabled(
            bool(0 <= row < len(self._history_rows) and self._history_rows[row].source_sha256) and not self.jobs.writing
        )
        for field in (self.reference, self.reason):
            set_field_state(field, "readonly" if saved else "ready" if field.text().strip() else "required")
        for field in (self.keep, self.absorb):
            set_field_state(field, "readonly" if saved else "ready" if field.currentData() else "required")
        set_field_state(
            self.same_account, "readonly" if saved else "ready" if self.same_account.isChecked() else "required"
        )
        ready = (
            not busy
            and not saved
            and self.snapshot is not None
            and not self.snapshot.blockers
            and self.same_account.isChecked()
            and self.reason.text().strip()
            and self.reference.text().strip()
        )
        self.action_button.setEnabled(bool(ready))
        set_field_state(self.action_button, "ready" if ready else "neutral")
        self.action_button.setText("Saved" if saved else "Confirm same account")
        if self.tabs.currentIndex() == 1 and not busy:
            set_status(
                self.status,
                "readonly",
                "Approved identity history is retained. No new approval is being saved."
                if self._history_rows
                else "No approved identities for this record.",
            )
        elif not busy and not saved and self.snapshot is not None and not self.snapshot.blockers:
            missing = []
            if not self.reference.text().strip():
                missing.append("supporting reference")
            if not self.reason.text().strip():
                missing.append("reason")
            if not self.same_account.isChecked():
                missing.append("same-account confirmation")
            if missing:
                set_status(self.status, "required", "Complete: " + ", ".join(missing) + ".")
            else:
                set_status(self.status, "ready", "Ready to confirm the exact same-account identities shown above.")

    def _busy(self, busy):
        if busy:
            set_status(
                self.status,
                "loading",
                "Saving the confirmed identity decision…" if self.jobs.writing else "Checking account history…",
            )
        self._update_actions()

    def _save(self):
        if not self.action_button.isEnabled() or self.snapshot is None:
            return
        kwargs = {
            **self._catalog_kwargs(),
            "expected_basis_sha256": self.snapshot.basis_sha256,
            "expected_profile_sha256": self.snapshot.profile_sha256,
            "reason": self.reason.text().strip(),
            "reference": self.reference.text().strip(),
            "attest_same_underlying_account": True,
        }
        pair = self.keep.currentData(), self.absorb.currentData()
        self.jobs.submit(("save", *pair), CompoundCommand("approve_account_continuity", pair, kwargs), write=True)

    def _failed(self, key, error):
        self.snapshot = None
        self.same_account.setChecked(False)
        self.status.setText(
            "Not saved. Reload this pair and review its current evidence before confirming again. Your reason and reference are retained."
        )
        self.status.setToolTip(str(error))
        self._update_actions()
        if self._close_pending:
            self.reject()

    def reject(self):
        if not self.jobs.close():
            self._close_pending = True
            self.status.setText("Finishing the confirmed save before closing…")
            return
        super().reject()

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_pending = True
            event.ignore()
            return
        super().closeEvent(event)
