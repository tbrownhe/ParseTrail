"""Presentation of complete transfer groups and exact headless change manifests."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from parsetrail.core.original_navigation import OriginalRowRequest
from parsetrail.gui.evidence_preview import _money
from parsetrail.gui.form_state import install_form_styles, install_table_selection
from parsetrail.gui.original_navigation import install_original_navigation


def pair_key(pair):
    return pair.outgoing_id, pair.incoming_id


def side_dates(side):
    return "; ".join(
        str(value) + (f" ({provenance})" if provenance != "observed" else "")
        for value, provenance in (side.source_dates or ((side.posting_date, side.date_provenance),))
    )


def pair_description(pair, items):
    outgoing, incoming = items[pair.outgoing_id], items[pair.incoming_id]
    return f"{outgoing.account_name} → {incoming.account_name} · {_money(outgoing.gross_minor)}"


EFFECT_LABELS = {
    "link_existing": "Match existing records only",
    "record_one": "Record one side + match",
    "record_both": "Record both sides + match",
}


class TransferGroupReview(QDialog):
    """Stage a complete group's choice; no service mutation occurs here."""

    def __init__(self, plan, group, *, included=(), withdrawn=(), profile, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.setWindowTitle("Review transfer group")
        self.resize(820, 590)
        self.plan, self.group = plan, group
        self.action = None
        self.pairs, self.withdraw_link_ids = (), ()
        self.items = {item.id: item for item in plan.snapshot.items}
        links = {link.link_id: link for link in plan.snapshot.links}
        self.current = tuple(links[key] for key in group.current_link_ids)
        decisions = {decision.link_id: decision for decision in plan.decisions}
        self.protected_ids = {link.link_id for link in self.current if decisions[link.link_id].protected}
        protected_sides = {key for link in self.current if link.link_id in self.protected_ids for key in pair_key(link)}
        current_keys = {pair_key(link) for link in self.current}
        self.alternatives = tuple(
            pair
            for pair in plan.snapshot.candidates
            if pair_key(pair) in group.candidate_keys and pair_key(pair) not in current_keys
        )
        layout = QVBoxLayout(self)
        context = QLabel(group.explanation + "\nCurrent matches remain saved until you confirm a complete change.")
        context.setWordWrap(True)
        context.setTextFormat(Qt.PlainText)
        layout.addWidget(context)
        layout.addWidget(QLabel("Current saved matches · check Withdraw only for relationships you intend to replace"))
        self.current_table = self._table(("Withdraw", "Current saved match", "Dates", "Origin / protection"))
        for row, link in enumerate(self.current):
            self.current_table.insertRow(row)
            self._check(
                self.current_table, row, link.link_id in withdrawn, enabled=link.link_id not in self.protected_ids
            )
            if link.link_id in self.protected_ids:
                self.current_table.item(row, 0).setToolTip(
                    "Unpin to change this match. Confirm the unpin, then refresh this group."
                )
            decision = decisions.get(link.link_id)
            protection = "Protected" if decision and decision.protected else "Unpinned"
            origin = decision.origin.title() if decision else "Historical"
            for column, text in enumerate(
                (
                    pair_description(link, self.items),
                    "\n".join(side_dates(self.items[key]) for key in pair_key(link)),
                    f"{origin} · {protection}",
                ),
                1,
            ):
                self.current_table.setItem(row, column, QTableWidgetItem(text))
        install_original_navigation(self.current_table, self, self._current_originals, profile=profile)
        layout.addWidget(self.current_table, 1)
        layout.addWidget(QLabel("Connected alternatives · inclusion stages a choice; it does not record money"))
        self.alternative_table = self._table(("Include", "Alternative", "Dates", "Effect / qualification"))
        effects = dict(plan.pair_effects)
        for row, pair in enumerate(self.alternatives):
            self.alternative_table.insertRow(row)
            protected = bool(set(pair_key(pair)) & protected_sides)
            self._check(
                self.alternative_table, row, pair_key(pair) in included, enabled=pair.posting_allowed and not protected
            )
            qualification = EFFECT_LABELS.get(effects.get(pair_key(pair)), "Review source before recording")
            if not pair.automatic:
                qualification += " · unreviewed source, manual choice"
            if not pair.posting_allowed:
                qualification += " · accounting date permission required"
            if protected:
                qualification += " · Unpin to change this match"
            for column, text in enumerate(
                (
                    pair_description(pair, self.items),
                    "\n".join(side_dates(self.items[key]) for key in pair_key(pair)),
                    qualification,
                ),
                1,
            ):
                cell = QTableWidgetItem(text)
                cell.setToolTip(text)
                self.alternative_table.setItem(row, column, cell)
        install_original_navigation(self.alternative_table, self, self._alternative_originals, profile=profile)
        layout.addWidget(self.alternative_table, 2)
        originals = QLabel(
            "Original evidence: right-click or press Shift+F10 on a match or alternative to view either original."
        )
        originals.setWordWrap(True)
        layout.addWidget(originals)
        self.notice = QLabel(
            "Review the whole group. Retained matches and any waiting sides appear in the final confirmation."
        )
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.rejected.connect(self.reject)
        self.keep_button = buttons.addButton("Keep current", QDialogButtonBox.ActionRole)
        self.keep_button.setEnabled(bool(self.current))
        self.keep_button.clicked.connect(self._keep)
        self.pin_button = buttons.addButton("Pin current", QDialogButtonBox.ActionRole)
        self.pin_button.setEnabled(any(link.link_id not in self.protected_ids for link in self.current))
        self.pin_button.clicked.connect(self._pin)
        self.unpin_button = buttons.addButton("Prepare unpin", QDialogButtonBox.ActionRole)
        self.unpin_button.setEnabled(bool(self.protected_ids))
        self.unpin_button.setToolTip(
            "Confirm unpin separately, then refresh this group before preparing a replacement."
        )
        self.unpin_button.clicked.connect(self._unpin)
        self.stage_button = buttons.addButton("Stage changes", QDialogButtonBox.AcceptRole)
        self.stage_button.clicked.connect(self._stage)
        layout.addWidget(buttons)
        self.current_table.setMinimumHeight(120)
        self.alternative_table.setMinimumHeight(140)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._fit_rows)
        self.current_table.itemChanged.connect(self._validate_selection)
        self.alternative_table.itemChanged.connect(self._validate_selection)
        self._validate_selection()

    def showEvent(self, event):
        super().showEvent(event)
        self._resize_timer.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "_resize_timer"):
            self._resize_timer.start(0)

    def _fit_rows(self):
        self.current_table.resizeRowsToContents()
        self.alternative_table.resizeRowsToContents()

    def _table(self, headings):
        table = QTableWidget(0, len(headings), self)
        table.setHorizontalHeaderLabels(headings)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        install_table_selection(table)
        return table

    @staticmethod
    def _check(table, row, checked, *, enabled=True):
        cell = QTableWidgetItem()
        cell.setFlags(Qt.ItemIsSelectable | (Qt.ItemIsEnabled | Qt.ItemIsUserCheckable if enabled else Qt.NoItemFlags))
        cell.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        table.setItem(row, 0, cell)

    def _originals(self, pair):
        return tuple(
            OriginalRowRequest(row, context=self.items[key].account_name)
            for key in pair_key(pair)
            for row in self.items[key].row_ids
        )

    def _current_originals(self, index):
        return self._originals(self.current[index.row()])

    def _alternative_originals(self, index):
        return self._originals(self.alternatives[index.row()])

    def _keep(self):
        self.action = "keep"
        self.accept()

    def _pin(self):
        self.action = "pin"
        self.accept()

    def _unpin(self):
        self.action = "unpin"
        self.accept()

    def _stage(self):
        if not self._validate_selection():
            return
        self.action = "replace"
        self.accept()

    def _validate_selection(self, *_args):
        self.pairs = tuple(
            pair_key(pair)
            for row, pair in enumerate(self.alternatives)
            if self.alternative_table.item(row, 0).checkState() == Qt.Checked
        )
        self.withdraw_link_ids = tuple(
            link.link_id
            for row, link in enumerate(self.current)
            if self.current_table.item(row, 0).checkState() == Qt.Checked
        )
        if not self.pairs and not self.withdraw_link_ids:
            self.notice.setText(
                "Include an alternative or explicitly withdraw a current match, or choose Keep current."
                + (" Unpin to change a protected match; confirm the unpin first." if self.protected_ids else "")
            )
            self.stage_button.setEnabled(False)
            return False
        selected = tuple(pair for pair in self.current if pair.link_id not in self.withdraw_link_ids) + tuple(
            pair for pair in self.alternatives if pair_key(pair) in self.pairs
        )
        endpoints = [key for pair in selected for key in pair_key(pair)]
        if len(endpoints) != len(set(endpoints)):
            self.notice.setText(
                "A source side occurs in more than one selected match. Exclude the competing alternative or explicitly "
                "check Withdraw for the current saved relationship you intend to replace."
            )
            self.stage_button.setEnabled(False)
            return False
        self.notice.setText(
            "Compatible group choice prepared for review. Retained matches and waiting sides appear in the final confirmation."
        )
        self.stage_button.setEnabled(True)
        return True


class TransferChangeManifest(QDialog):
    """Render the exact effects authorized by the headless preview."""

    def __init__(self, preview, parent=None):
        super().__init__(parent)
        install_form_styles(self)
        self.setWindowTitle("Confirm transfer changes")
        self.resize(820, 590)
        layout = QVBoxLayout(self)
        summary = []
        for count, singular, plural in (
            (len(preview.pairs), "added match", "added matches"),
            (len(preview.withdraw_links), "withdrawn match", "withdrawn matches"),
            (len(preview.pin_link_ids), "match to pin", "matches to pin"),
            (len(preview.unpin_link_ids), "match to unpin", "matches to unpin"),
            (len(preview.keep_group_ids), "group to keep", "groups to keep"),
        ):
            if count:
                summary.append(f"{count} {singular if count == 1 else plural}")
        summary.append(
            f"{preview.new_entry_count} new source-side records"
            if preview.new_entry_count
            else "No new source-side records"
        )
        heading = QLabel(" · ".join(summary))
        heading.setWordWrap(True)
        layout.addWidget(heading)
        items = {item.id: item for item in preview.plan.snapshot.items}
        effects = dict(preview.plan.pair_effects)
        lines = [f"Note: {preview.reason}", ""]
        for title, links in (
            ("Withdraw these relationships (their recorded money remains)", preview.withdraw_links),
            ("Retain these saved relationships", preview.retained_links),
        ):
            lines.append(title)
            lines.extend("  " + pair_description(link, items) for link in links)
            if not links:
                lines.append("  None")
            lines.append("")
        lines.append("Add these matches")
        for pair in preview.pairs:
            lines.append(pair_description(pair, items))
            lines.append("  " + EFFECT_LABELS[effects[pair_key(pair)]])
            for key in pair_key(pair):
                item = items[key]
                lines.append(f"  {item.account_name} · {side_dates(item)} · {item.direction}")
        if not preview.pairs:
            lines.append("  None")
        lines.extend(("", "New source-side records against clearing"))
        for movement in preview.added_movements:
            provenance = getattr(movement, "date_provenance", "unknown")
            accounting_date = str(movement.posting_date) + (f" ({provenance})" if provenance != "observed" else "")
            lines.append(f"  {movement.account_name} · {accounting_date} · {_money(movement.amount_minor)}")
        if not preview.added_movements:
            lines.append("  None · existing financial entries remain unchanged")
        lines.extend(("", "Sides left waiting in the selected groups"))
        for key in preview.waiting_item_ids:
            item = items[key]
            lines.append(f"  {item.account_name} · {side_dates(item)} · {_money(item.gross_minor)}")
        if not preview.waiting_item_ids:
            lines.append("  None")
        saved = {link.link_id: link for link in preview.plan.snapshot.links}
        for title, selected in (
            ("Pin these saved matches (protect their chosen relationship)", preview.pin_link_ids),
            (
                "Unpin these saved matches (keep them saved; allow explicit replacement after refresh)",
                preview.unpin_link_ids,
            ),
        ):
            if selected:
                lines.extend(("", title))
                for key in selected:
                    link = saved[key]
                    lines.append("  " + pair_description(link, items))
                    lines.extend(
                        "    " + items[side].account_name + " · " + side_dates(items[side]) for side in pair_key(link)
                    )
        if preview.keep_group_ids:
            lines.extend(("", "Keep current matches and acknowledge the inspected evidence"))
            for group in preview.plan.groups:
                if group.group_id in preview.keep_group_ids:
                    for key in group.current_link_ids:
                        lines.append("  " + pair_description(saved[key], items))
                    lines.append("  " + group.explanation)
        lines.extend(
            (
                "",
                "Transfers and card repayments create no second expense. Each side keeps its source amount and qualified accounting date.",
                "The complete change is saved together. Cancel saves nothing and retains staged choices.",
            )
        )
        self.details = QPlainTextEdit(self)
        self.details.setReadOnly(True)
        self.details.setPlainText("\n".join(lines))
        layout.addWidget(self.details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.confirm_button = buttons.addButton("Confirm changes", QDialogButtonBox.AcceptRole)
        self.confirm_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
