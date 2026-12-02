"""Shared tag authoring and filtering. Services own all metadata transactions."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from uuid import uuid4

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.review_presentation import KindColorOverride, ReviewPresentationPatch
from parsetrail.core.transaction_tags import TagFilter
from parsetrail.gui.gui_lifetime import clear_exception_tracebacks
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.profile_request import run_profile_request
from parsetrail.gui.review_presentation import ReviewPresentationController
from parsetrail.gui.tag_badges import KIND_COLORS, default_kind_color


def tag_labels(snapshot):
    kinds = {kind.id: kind for kind in snapshot.kinds}
    return {
        tag.id: f"{kinds[tag.kind_id].name} / {tag.name}"
        + (" (archived)" if tag.archived or kinds[tag.kind_id].archived else "")
        for tag in snapshot.tags
    }


def filter_summary(snapshot, predicate):
    labels = tag_labels(snapshot)
    kinds = {kind.id: kind.name for kind in snapshot.kinds}
    parts = []
    if predicate.include_tag_ids:
        parts.append(
            f"Include {predicate.include_mode.title()}: "
            + ", ".join(labels.get(i, str(i)) for i in predicate.include_tag_ids)
        )
    if predicate.exclude_tag_ids:
        parts.append("Exclude: " + ", ".join(labels.get(i, str(i)) for i in predicate.exclude_tag_ids))
    if predicate.exclude_kind_ids:
        parts.append("No tag of kind: " + ", ".join(kinds.get(i, str(i)) for i in predicate.exclude_kind_ids))
    if predicate.untagged:
        parts.append("Untagged only")
    return " · ".join(parts) or "All tags · no tag limits"


def matches_tags(tag_ids, snapshot, predicate):
    """Project a verified metadata snapshot; never calculate financial effects."""
    assigned = set(tag_ids)
    included = set(predicate.include_tag_ids)
    if predicate.untagged and assigned:
        return False
    if included and not (included <= assigned if predicate.include_mode == "all" else included & assigned):
        return False
    if assigned & set(predicate.exclude_tag_ids):
        return False
    excluded = set(predicate.exclude_kind_ids)
    return not any(tag.id in assigned and tag.kind_id in excluded for tag in snapshot.tags)


def _label(text):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return label


def _table(headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setTabKeyNavigation(False)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
    for column in range(1, len(headers)):
        table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
    table.verticalHeader().hide()
    return table


class _TagContextLabel(QLabel):
    """One bounded line, with full context in the tooltip and accessible text."""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self._full_text = text
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full_text = text
        self.setToolTip(text)
        self.setAccessibleDescription(text)
        self._elide()

    def _elide(self):
        super().setText(
            self.fontMetrics().elidedText(self._full_text, Qt.ElideRight, max(0, self.contentsRect().width()))
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class TagFilterDialog(QDialog):
    def __init__(self, snapshot, predicate=TagFilter(), parent=None):
        super().__init__(parent)
        self.snapshot = snapshot
        self.predicate = predicate
        self.setWindowTitle("Filter by tags")
        self.resize(700, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(_label("Tag limits apply together. Archived tags remain available for historical analysis."))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search kinds or tags")
        self.search.setAccessibleName("Search tag filters")
        layout.addWidget(self.search)
        form = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItem("Any included tag", "any")
        self.mode.addItem("All included tags", "all")
        self.mode.setCurrentIndex(max(0, self.mode.findData(predicate.include_mode)))
        form.addRow("Include match", self.mode)
        self.untagged = QCheckBox("Untagged transactions only")
        self.untagged.setChecked(predicate.untagged)
        form.addRow(self.untagged)
        layout.addLayout(form)
        self.table = _table(("Kind / Tag", "Filter"))
        self.table.setAccessibleName("Tag filter choices")
        self.choices = {}
        labels = tag_labels(snapshot)
        for tag in sorted(snapshot.tags, key=lambda tag: labels[tag.id].casefold()):
            row = self.table.rowCount()
            self.table.insertRow(row)
            label = QTableWidgetItem(labels[tag.id])
            label.setToolTip(labels[tag.id])
            self.table.setItem(row, 0, label)
            choice = QComboBox()
            choice.setAccessibleName(f"Filter {labels[tag.id]}")
            for label, key in (("No limit", "none"), ("Include", "include"), ("Exclude", "exclude")):
                choice.addItem(label, key)
            choice.setCurrentIndex(
                1 if tag.id in predicate.include_tag_ids else 2 if tag.id in predicate.exclude_tag_ids else 0
            )
            self.table.setCellWidget(row, 1, choice)
            self.choices[tag.id] = choice
        layout.addWidget(self.table, 1)
        self.kind_table = _table(("Kind", "No tag of this kind"))
        self.kind_table.setAccessibleName("Exclude tag kinds")
        self.kind_table.setMaximumHeight(155)
        self.kind_checks = {}
        for kind in sorted(snapshot.kinds, key=lambda kind: kind.name.casefold()):
            row = self.kind_table.rowCount()
            self.kind_table.insertRow(row)
            self.kind_table.setItem(row, 0, QTableWidgetItem(kind.name + (" (archived)" if kind.archived else "")))
            check = QCheckBox("Exclude kind")
            check.setAccessibleName(f"No tag of kind {kind.name}")
            check.setChecked(kind.id in predicate.exclude_kind_ids)
            self.kind_table.setCellWidget(row, 1, check)
            self.kind_checks[kind.id] = check
        layout.addWidget(self.kind_table)
        layout.addWidget(
            _label(
                "Excluding Travel does not establish complete baseline spending. Tagging and source coverage may be incomplete."
            )
        )
        self.validation = _label("")
        self.validation.setAccessibleName("Tag filter validation")
        layout.addWidget(self.validation)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply = buttons.button(QDialogButtonBox.Ok)
        self.apply.setText("Apply filters")
        clear = buttons.addButton("Clear limits", QDialogButtonBox.ResetRole)
        clear.clicked.connect(self._clear)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.untagged.toggled.connect(self._validate)
        self.mode.currentIndexChanged.connect(self._validate)
        for choice in self.choices.values():
            choice.currentIndexChanged.connect(self._validate)
        for check in self.kind_checks.values():
            check.toggled.connect(self._validate)
        self._validate()
        self.search.textChanged.connect(self._search)
        self.search.setFocus()

    def _search(self, text):
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, text.casefold() not in self.table.item(row, 0).text().casefold())

    def _clear(self):
        for choice in self.choices.values():
            choice.setCurrentIndex(0)
        for check in self.kind_checks.values():
            check.setChecked(False)
        self.untagged.setChecked(False)
        self.mode.setCurrentIndex(0)

    def accept(self):
        if not self._validate():
            return
        self.predicate = TagFilter(
            tuple(i for i, choice in self.choices.items() if choice.currentData() == "include"),
            self.mode.currentData(),
            tuple(i for i, choice in self.choices.items() if choice.currentData() == "exclude"),
            tuple(i for i, check in self.kind_checks.items() if check.isChecked()),
            self.untagged.isChecked(),
        ).canonical()
        super().accept()

    def _validate(self, *_args):
        included = {identifier for identifier, choice in self.choices.items() if choice.currentData() == "include"}
        excluded_kinds = {identifier for identifier, check in self.kind_checks.items() if check.isChecked()}
        blocked = {tag.id for tag in self.snapshot.tags if tag.id in included and tag.kind_id in excluded_kinds}
        text = ""
        if included and self.untagged.isChecked():
            text = "Untagged cannot match included tags. Clear included tags or Untagged."
        elif included and (bool(blocked) if self.mode.currentData() == "all" else included <= blocked):
            text = "Included tags conflict with No tag of kind. Clear the conflicting kind exclusions or included tags."
        self.validation.setText(text)
        self.apply.setEnabled(not text)
        return not text


class _SavedTagsUnavailable(Exception):
    """A committed action must never be presented as an unsaved failure."""


class _TagRequestDialog(QDialog):
    def __init__(self, profile, snapshot, parent=None, *, preferences_paths=None):
        super().__init__(parent)
        self.profile, self.snapshot = profile, snapshot
        self.preferences_paths = preferences_paths
        self.changed = False
        self.current_available = True
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)

    def request(self, method, args=(), kwargs=None, *, write=False):
        outcome = run_profile_request(
            self,
            self.profile,
            StoreCommand(method, args, kwargs or {}),
            write=write,
            preferences_paths=self.preferences_paths,
            title="Saving tags" if write else "Checking tags",
            progress_delay=150,
            controller=self.jobs,
            return_outcome=write,
        )
        if not write:
            return outcome
        if outcome.committed:
            self.changed = True
        if not outcome.current:
            try:
                snapshot = self.request("tag_snapshot")
            except Exception as exc:
                self.current_available = False
                raise _SavedTagsUnavailable(str(exc)) from exc
            return replace(outcome.value, snapshot=snapshot)
        return outcome.value

    def done(self, result):
        if not self.jobs.close():
            return
        super().done(result)

    def _error(self, exc):
        if isinstance(exc, _SavedTagsUnavailable):
            self.status.setText(
                "Tags were saved. Current tag state is unavailable; editing is disabled. Reload tags to reconcile the current state before another change."
            )
            self.table.setEnabled(False)
            self.save.setEnabled(False)
            for name in ("manage", "create", "new_kind", "new_tag"):
                control = getattr(self, name, None)
                if control is not None:
                    control.setEnabled(False)
            if isinstance(getattr(self, "move", None), QPushButton):
                self.move.setEnabled(False)
            clear_exception_tracebacks(exc)
            return
        reason = {
            "tag_name_conflict": "A tag with this name already exists in this kind.",
            "tag_kind_name_conflict": "A kind with this name already exists.",
            "tag_name_invalid": "Enter a nonempty name within the length limit, without control characters.",
            "tag_basis_stale": "Tags changed since this view was loaded.",
            "tag_preview_changed": "The selected tag state changed after the preview.",
            "tag_archived": "An archived tag cannot be newly assigned.",
            "tag_kind_archived": "Restore the kind before assigning its tags.",
        }.get(str(exc), str(exc))
        self.status.setText(
            f"Tags were not confirmed saved. {reason} Your choices are retained. Reload tags, check the current state and retry."
        )
        self.status.setToolTip(str(exc))
        clear_exception_tracebacks(exc)


class TagManager(_TagRequestDialog):
    """Each definition Save is explicit; closing does not roll it back."""

    def __init__(self, profile, snapshot, parent=None, *, preferences_paths=None):
        super().__init__(profile, snapshot, parent, preferences_paths=preferences_paths)
        self.setWindowTitle("Manage tags and kinds")
        self.resize(760, 650)
        self._pending_style = {}
        self.presentation = ReviewPresentationController(self, profile, preferences_paths=preferences_paths)
        self.presentation.snapshot_changed.connect(self._style_loaded)
        self.presentation.failed.connect(self._style_failed)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label(
                "Kinds organize tags; they do not change accounting categories. Each Save below takes effect immediately."
            )
        )
        self.table = _table(("Kind / Tag", "Status"))
        self.table.setAccessibleName("Saved tags and kinds")
        layout.addWidget(self.table, 1)
        self.table.itemSelectionChanged.connect(self._selected)
        actions = QHBoxLayout()
        self.new_kind = QPushButton("New kind")
        self.new_tag = QPushButton("New tag")
        self.new_kind.clicked.connect(lambda: self._new("kind"))
        self.new_tag.clicked.connect(lambda: self._new("tag"))
        actions.addWidget(self.new_kind)
        actions.addWidget(self.new_tag)
        layout.addLayout(actions)
        form = QFormLayout()
        self.definition_form = form
        self.type_label = _label("New tag")
        form.addRow("Editing", self.type_label)
        self.name = QLineEdit()
        self.name.setMaxLength(200)
        self.name.setAccessibleName("Tag or kind name")
        form.addRow("Name *", self.name)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Kind for new tag or move destination")
        form.addRow("Kind *", self.kind)
        self.archived = QCheckBox("Archived · retain assignments and historical filters")
        form.addRow(self.archived)
        color_row = QHBoxLayout()
        self.kind_color = QComboBox()
        self.kind_color.setAccessibleName("Badge color for selected kind")
        self.kind_color.addItem("Default color", None)
        for name, color in zip(
            ("Blue", "Teal", "Purple", "Amber", "Pink", "Green", "Slate", "Orange"), KIND_COLORS, strict=True
        ):
            swatch = QPixmap(14, 14)
            swatch.fill(QColor(color))
            self.kind_color.addItem(QIcon(swatch), f"{name} {color.upper()}", color.upper())
        color_row.addWidget(self.kind_color, 1)
        self.custom_color = QPushButton("Custom…")
        self.custom_color.clicked.connect(self._custom_color)
        color_row.addWidget(self.custom_color)
        self.save_color = QPushButton("Save kind color")
        self.save_color.clicked.connect(self._save_color)
        color_row.addWidget(self.save_color)
        self.reset_color = QPushButton("Reset")
        self.reset_color.setAccessibleName("Reset selected kind to default badge color")
        self.reset_color.clicked.connect(self._reset_color)
        color_row.addWidget(self.reset_color)
        form.addRow("Kind badge color", color_row)
        self.show_kind_names = QCheckBox("Show kind names in all transaction badges")
        self.show_kind_names.clicked.connect(self._save_kind_names)
        form.addRow(self.show_kind_names)
        layout.addLayout(form)
        self.status = _label("")
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.save = buttons.addButton("Save definition", QDialogButtonBox.ActionRole)
        self.save.clicked.connect(self._save)
        self.move = buttons.addButton("Move to kind…", QDialogButtonBox.ActionRole)
        self.move.clicked.connect(self._move)
        reload_button = buttons.addButton("Reload tags", QDialogButtonBox.ActionRole)
        reload_button.clicked.connect(self._reload)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._editing = ("tag", None)
        self._populate()
        self._new("tag")

    def done(self, result):
        if not self.presentation.shutdown():
            self.status.setText("Finishing the display style save. Close again after the saved result appears.")
            return
        super().done(result)

    def _style_loaded(self, snapshot):
        self.show_kind_names.setChecked(snapshot.show_kind_names)
        self.show_kind_names.setEnabled(True)
        self._style_selection()
        colors = {item.kind_id: item.color for item in snapshot.kind_colors}
        satisfied = [
            key
            for key, value in self._pending_style.items()
            if (snapshot.show_kind_names if key == "show_kind_names" else colors.get(key)) == value
        ]
        for key in satisfied:
            self._pending_style.pop(key)
        if satisfied and not self._pending_style:
            self.status.setText("Display style saved. Tag assignments, financial choices and notes are preserved.")

    def _style_failed(self, reason):
        if self.presentation.snapshot is None:
            self.status.setText(f"Display styles unavailable. {reason} Use Reload tags to retry.")
        else:
            self.status.setText(f"Display style was not confirmed saved. {reason} Your tag choices remain available.")

    def _style_selection(self):
        type_, identifier = self._editing
        snapshot = self.presentation.snapshot
        enabled = type_ == "kind" and identifier is not None and snapshot is not None
        for control in (self.kind_color, self.custom_color, self.save_color, self.reset_color):
            control.setEnabled(enabled)
        self.show_kind_names.setEnabled(snapshot is not None)
        if not enabled:
            self.kind_color.setCurrentIndex(0)
            self.kind_color.setToolTip("Select a saved Kind to edit its badge color.")
            return
        color = next((item.color for item in snapshot.kind_colors if item.kind_id == identifier), None)
        self._set_color(color)
        self.kind_color.setToolTip(
            f"Default: {default_kind_color(identifier).upper()}. Color follows this kind when it is renamed or archived."
        )

    def _set_color(self, color):
        index = self.kind_color.findData(color)
        if index < 0:
            self.kind_color.addItem(f"Custom {color}", color)
            index = self.kind_color.count() - 1
        self.kind_color.setCurrentIndex(index)

    def _custom_color(self):
        identifier = self._editing[1]
        dialog = QColorDialog(QColor(self.kind_color.currentData() or default_kind_color(identifier)), self)
        dialog.setWindowTitle("Kind badge color")
        try:
            if dialog.exec() == QDialog.Accepted:
                self._set_color(dialog.selectedColor().name().upper())
        finally:
            dialog.deleteLater()

    def _save_color(self):
        type_, identifier = self._editing
        if type_ != "kind" or identifier is None:
            return
        current = self.presentation.snapshot
        saved = (
            next((item.color for item in current.kind_colors if item.kind_id == identifier), None) if current else None
        )
        if current is not None and saved == self.kind_color.currentData() and not self.presentation.pending:
            self.status.setText("This kind's badge color is already saved.")
            return
        self._pending_style[identifier] = self.kind_color.currentData()
        self.status.setText("Saving kind badge color…")
        self.presentation.save_patch(
            ReviewPresentationPatch(kind_colors=(KindColorOverride(identifier, self.kind_color.currentData()),))
        )

    def _reset_color(self):
        self.kind_color.setCurrentIndex(0)
        self._save_color()

    def _save_kind_names(self):
        self._pending_style["show_kind_names"] = self.show_kind_names.isChecked()
        self.status.setText("Saving badge labels…")
        self.presentation.save_patch(ReviewPresentationPatch(show_kind_names=self.show_kind_names.isChecked()))

    def _populate(self):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.kind.clear()
        for kind in sorted(self.snapshot.kinds, key=lambda kind: kind.name.casefold()):
            if not kind.archived:
                self.kind.addItem(kind.name, kind.id)
        labels = tag_labels(self.snapshot)
        definitions = [("kind", kind, kind.name) for kind in self.snapshot.kinds]
        definitions += [("tag", tag, labels[tag.id]) for tag in self.snapshot.tags]
        for type_, item, label in sorted(definitions, key=lambda item: (item[0], item[2].casefold())):
            row = self.table.rowCount()
            self.table.insertRow(row)
            cell = QTableWidgetItem(("Kind: " if type_ == "kind" else "") + label)
            cell.setData(Qt.UserRole, (type_, item.id))
            cell.setToolTip(cell.text())
            self.table.setItem(row, 0, cell)
            self.table.setItem(row, 1, QTableWidgetItem("Archived" if item.archived else "Active"))
        self.table.blockSignals(False)

    def _new(self, type_):
        self.table.clearSelection()
        self._editing = (type_, None)
        self.type_label.setText("New kind" if type_ == "kind" else "New tag")
        self.name.setMaxLength(80 if type_ == "kind" else 120)
        self.name.clear()
        self.archived.setChecked(False)
        self.kind.setEnabled(type_ == "tag")
        self.definition_form.setRowVisible(self.kind, type_ == "tag")
        self.move.setEnabled(False)
        self.status.setText("Names must be unique within their kind; kind names must be unique in the profile.")
        self.name.setFocus()
        self._style_selection()

    def _selected(self):
        cells = self.table.selectedItems()
        if not cells:
            return
        type_, identifier = self.table.item(cells[0].row(), 0).data(Qt.UserRole)
        self._editing = (type_, identifier)
        item = next(
            item for item in (self.snapshot.kinds if type_ == "kind" else self.snapshot.tags) if item.id == identifier
        )
        self.type_label.setText("Saved kind" if type_ == "kind" else "Saved tag")
        self.name.setMaxLength(80 if type_ == "kind" else 120)
        self.name.setText(item.name)
        self.archived.setChecked(item.archived)
        self.kind.setEnabled(type_ == "tag")
        self.definition_form.setRowVisible(self.kind, type_ == "tag")
        if type_ == "tag":
            index = self.kind.findData(item.kind_id)
            if index < 0:
                kind = next(k for k in self.snapshot.kinds if k.id == item.kind_id)
                self.kind.addItem(kind.name + " (archived)", kind.id)
                index = self.kind.count() - 1
            self.kind.setCurrentIndex(index)
        self.move.setEnabled(type_ == "tag")
        self.status.setText(
            "Renaming or archiving preserves all saved assignments. Use Move to kind for a separate historical-filter preview."
        )
        self._style_selection()

    def _saved(self, result):
        self.snapshot = result.snapshot
        self.changed = True
        self._populate()
        self._new("tag")
        self.status.setText("Definition saved. Saved transaction memberships are retained.")

    def _save(self):
        type_, identifier = self._editing
        if not self.name.text().strip():
            self.status.setText("Enter a name before saving.")
            self.name.setFocus()
            return
        if type_ == "tag" and identifier is not None:
            original = next(tag for tag in self.snapshot.tags if tag.id == identifier)
            if original.kind_id != self.kind.currentData():
                self.status.setText(
                    "Use Move to kind… to preview how historical kind filters will change. Rename and archive are saved separately."
                )
                return
        kwargs = {
            "archived": self.archived.isChecked(),
            "expected_basis_sha256": self.snapshot.basis_sha256,
            "request_id": uuid4().hex,
        }
        args = (
            (identifier, self.name.text())
            if type_ == "kind"
            else (identifier, self.kind.currentData(), self.name.text())
        )
        try:
            self._saved(
                self.request("save_tag_kind" if type_ == "kind" else "save_transaction_tag", args, kwargs, write=True)
            )
        except Exception as exc:
            self._error(exc)

    def _move(self):
        type_, identifier = self._editing
        if type_ != "tag" or identifier is None:
            return
        try:
            preview = self.request(
                "preview_tag_kind_move",
                (identifier, self.kind.currentData()),
                {"expected_basis_sha256": self.snapshot.basis_sha256},
            )
            kinds = {kind.id: kind.name for kind in self.snapshot.kinds}
            label = tag_labels(self.snapshot)[identifier]
            text = (
                f"Move {label} to kind {kinds[preview.to_kind_id]}?\n\n"
                f"{preview.affected_transaction_count} assigned transactions, including {preview.posted_transaction_count} posted transactions, keep the same tag. "
                f"Reports that filter by either kind ({kinds[preview.from_kind_id]} or {kinds[preview.to_kind_id]}) will change, including historical 'No tag of kind' filters. Financial entries do not change."
            )
            if (
                QMessageBox.question(
                    self, "Move tag to another kind?", text, QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Cancel
                )
                != QMessageBox.Save
            ):
                return
            self._saved(self.request("move_transaction_tag", (preview,), {"request_id": uuid4().hex}, write=True))
        except Exception as exc:
            self._error(exc)

    def _reload(self):
        try:
            if not self.presentation.pending:
                self.presentation.reload()
            self.snapshot = self.request("tag_snapshot")
            self.current_available = True
            self.table.setEnabled(True)
            self.save.setEnabled(True)
            self.new_kind.setEnabled(True)
            self.new_tag.setEnabled(True)
            self._populate()
            self._new("tag")
            self.status.setText("Current tags loaded. Select a definition to edit it.")
        except Exception as exc:
            self._error(exc)


class CreateTag(_TagRequestDialog):
    """Create a definition directly; assignment remains a separate confirmed save."""

    def __init__(self, profile, snapshot, parent=None, *, preferences_paths=None):
        super().__init__(profile, snapshot, parent, preferences_paths=preferences_paths)
        self.setWindowTitle("Create tag")
        self.resize(470, 230)
        layout = QVBoxLayout(self)
        layout.addWidget(
            _label("Create a saved tag, then choose Add in the editor to assign it to the selected transactions.")
        )
        self.table = QWidget(self)
        form = QFormLayout(self.table)
        self.name = QLineEdit()
        self.name.setMaxLength(120)
        self.name.setAccessibleName("New tag name")
        form.addRow("Name *", self.name)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Kind for new tag")
        for kind in sorted(snapshot.kinds, key=lambda item: item.name.casefold()):
            if not kind.archived:
                self.kind.addItem(kind.name, kind.id)
        form.addRow("Kind *", self.kind)
        layout.addWidget(self.table)
        self.status = _label("")
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, self)
        self.save = buttons.addButton("Create tag", QDialogButtonBox.AcceptRole)
        self.save.clicked.connect(self._save)
        self.save.setEnabled(bool(self.kind.count()))
        if not self.kind.count():
            self.status.setText("Create or restore a kind in Manage tags and kinds before creating a tag.")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.name.setFocus()

    def _save(self):
        if not self.name.text().strip():
            self.status.setText("Enter a tag name before creating it.")
            self.name.setFocus()
            return
        try:
            result = self.request(
                "save_transaction_tag",
                (None, self.kind.currentData(), self.name.text()),
                {"expected_basis_sha256": self.snapshot.basis_sha256, "request_id": uuid4().hex},
                write=True,
            )
            self.snapshot = result.snapshot
            self.changed = True
            self.accept()
        except Exception as exc:
            self._error(exc)


class EditTransactionTags(_TagRequestDialog):
    def __init__(
        self, profile, snapshot, transaction_ids, parent=None, *, preferences_paths=None, selection_labels=None
    ):
        super().__init__(profile, snapshot, parent, preferences_paths=preferences_paths)
        self.transaction_ids = tuple(sorted(set(transaction_ids)))
        self._transaction_id_set = frozenset(self.transaction_ids)
        self._member_rows = tuple(
            row for row in snapshot.transactions if row.transaction_id in self._transaction_id_set
        )
        self._selection_labels = dict(selection_labels or {})
        self._members_prepared = False
        self.setWindowTitle("Add/remove transaction tags")
        self.resize(760, 580)
        layout = QVBoxLayout(self)
        self.scope = _label(f"{len(self.transaction_ids)} explicitly selected transactions · tag metadata only")
        self.scope.setStyleSheet("font-weight: 600; font-size: 15px")
        layout.addWidget(self.scope)
        self.member_toggle = QPushButton(f"Selected transactions ({len(self.transaction_ids)})")
        self.member_toggle.setCheckable(True)
        self.members = QPlainTextEdit()
        self.members.setReadOnly(True)
        self.members.setTabChangesFocus(True)
        self.members.setAccessibleName("Exact transactions receiving tag changes")
        self.members.setMaximumHeight(130)
        self.members.hide()
        self.member_toggle.toggled.connect(self._show_members)
        layout.addWidget(self.member_toggle)
        layout.addWidget(self.members)
        layout.addWidget(
            _label(
                "Choose Add or Remove for each tag. Keep preserves it. Other tags, financial choices and notes remain unchanged. Pending tags do not contribute posted money."
            )
        )
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search kinds or tags")
        self.search.setAccessibleName("Search tags to add or remove")
        layout.addWidget(self.search)
        self.table = _table(("Kind / Tag", "Selected coverage", "Change"))
        self.table.setAccessibleName("Tag changes for exact selected transactions")
        layout.addWidget(self.table, 1)
        self.choices = {}
        self.status = _label("Choose tag changes, then Save tags to review the exact result.")
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.save = buttons.addButton("Save tags", QDialogButtonBox.AcceptRole)
        self.save.clicked.connect(self._save)
        self.create = buttons.addButton("Create tag…", QDialogButtonBox.ActionRole)
        self.create.clicked.connect(self._create)
        self.manage = buttons.addButton("Manage tags and kinds…", QDialogButtonBox.ActionRole)
        self.manage.clicked.connect(self._manage)
        self.reload_button = buttons.addButton("Reload tags", QDialogButtonBox.ActionRole)
        self.reload_button.clicked.connect(self._reload)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.search.textChanged.connect(self._search)
        self._populate()
        self.search.setFocus()

    def _show_members(self, visible):
        if visible and not self._members_prepared:
            self.members.setPlainText(
                "\n\n".join(
                    self._selection_labels.get(row.transaction_id, "Selected transaction")
                    + f"\nTransaction reference: {row.transaction_id}; source row: {row.row_id}"
                    for row in self._member_rows
                )
            )
            self._members_prepared = True
        self.members.setVisible(visible)

    def _populate(self):
        operations = {i: choice.currentData() for i, choice in self.choices.items()}
        self.choices = {}
        self.table.setRowCount(0)
        coverage = Counter(
            tag_id
            for row in self.snapshot.transactions
            if row.transaction_id in self._transaction_id_set
            for tag_id in row.tag_ids
        )
        kinds = {kind.id: kind for kind in self.snapshot.kinds}
        labels = tag_labels(self.snapshot)
        for tag in sorted(self.snapshot.tags, key=lambda tag: labels[tag.id].casefold()):
            archived = tag.archived or kinds[tag.kind_id].archived
            if archived and not coverage[tag.id] and operations.get(tag.id) != "remove":
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            label = QTableWidgetItem(labels[tag.id])
            label.setToolTip(labels[tag.id])
            self.table.setItem(row, 0, label)
            item = QTableWidgetItem(f"{coverage[tag.id]} of {len(self.transaction_ids)}")
            item.setData(Qt.UserRole, coverage[tag.id])
            self.table.setItem(row, 1, item)
            choice = QComboBox()
            choice.setAccessibleName(f"Change {labels[tag.id]}")
            choice.addItem("Keep", "keep")
            if not archived:
                choice.addItem("Add", "add")
            choice.addItem("Remove", "remove")
            choice.setCurrentIndex(max(0, choice.findData(operations.get(tag.id, "keep"))))
            self.table.setCellWidget(row, 2, choice)
            self.choices[tag.id] = choice
        if not self.table.rowCount():
            self.status.setText("No assignable tags yet. Create a tag to begin.")
        else:
            self.status.setText("Choose tag changes, then Save tags to review the exact result.")
        self._search(self.search.text())

    def _search(self, text):
        for row in range(self.table.rowCount()):
            self.table.setRowHidden(row, text.casefold() not in self.table.item(row, 0).text().casefold())

    def _manage(self):
        dialog = TagManager(self.profile, self.snapshot, self, preferences_paths=self.preferences_paths)
        try:
            dialog.exec()
            self.changed |= dialog.changed
            if dialog.current_available:
                self.snapshot = dialog.snapshot
                self._populate()
            else:
                self.current_available = False
                self._error(_SavedTagsUnavailable())
        finally:
            dialog.deleteLater()

    def _create(self):
        dialog = CreateTag(self.profile, self.snapshot, self, preferences_paths=self.preferences_paths)
        try:
            dialog.exec()
            self.changed |= dialog.changed
            if dialog.current_available:
                self.snapshot = dialog.snapshot
                self._populate()
                if dialog.changed:
                    self.status.setText("Tag created. Choose Add, then Save tags to confirm its assignment.")
            else:
                self.current_available = False
                self._error(_SavedTagsUnavailable())
        finally:
            dialog.deleteLater()

    def _reload(self):
        try:
            self.snapshot = self.request("tag_snapshot")
            self.current_available = True
            self.table.setEnabled(True)
            self.save.setEnabled(True)
            self.manage.setEnabled(True)
            self.create.setEnabled(True)
            self._populate()
            self.status.setText(
                "Current coverage loaded. Your Add / Remove choices are retained; review them before saving again."
            )
        except Exception as exc:
            self._error(exc)

    def _save(self):
        add = tuple(i for i, choice in self.choices.items() if choice.currentData() == "add")
        remove = tuple(i for i, choice in self.choices.items() if choice.currentData() == "remove")
        if not add and not remove:
            self.status.setText("Choose Add or Remove for at least one tag.")
            return
        try:
            preview = self.request(
                "preview_transaction_tags",
                (self.transaction_ids,),
                {"add_tag_ids": add, "remove_tag_ids": remove, "expected_basis_sha256": self.snapshot.basis_sha256},
            )
            labels = tag_labels(self.snapshot)
            text = (
                f"Save tags for exactly {len(preview.transaction_ids)} selected transactions?\n\n"
                + ("Add: " + ", ".join(labels[i] for i in add) + "\n" if add else "")
                + ("Remove: " + ", ".join(labels[i] for i in remove) + "\n" if remove else "")
                + f"\n{preview.changed_transaction_count} transactions change; {len(preview.transaction_ids) - preview.changed_transaction_count} already match. "
                f"{preview.added_count} memberships added; {preview.removed_count} removed. Other memberships and financial entries are preserved."
            )
            if (
                QMessageBox.question(
                    self, "Save transaction tags?", text, QMessageBox.Save | QMessageBox.Cancel, QMessageBox.Cancel
                )
                != QMessageBox.Save
            ):
                self.status.setText("Tag save canceled. Your choices remain available.")
                return
            result = self.request("apply_transaction_tags", (preview,), {"request_id": uuid4().hex}, write=True)
            self.snapshot = result.snapshot
            self.changed = True
            self.status.setText(f"Tags saved for {len(result.changed_transaction_ids)} changed transactions.")
            self.accept()
        except Exception as exc:
            self._error(exc)


class TagReviewBar(QWidget):
    """An independently owned metadata read leaves financial review drafts alone."""

    filter_changed = Signal()
    metadata_changed = Signal()
    snapshot_loaded = Signal()
    selection_requested = Signal()

    def __init__(self, parent, profile, *, preferences_paths=None, source_sha256=None):
        super().__init__(parent)
        self.profile, self.preferences_paths = profile, preferences_paths
        self.source_sha256 = source_sha256
        self.snapshot = None
        self.metadata_state = "loading"
        self.predicate = TagFilter()
        self.selected_row_ids = ()
        self._selection_labels = {}
        self._by_row = {}
        self._generation = 0
        self.jobs = ProfileJobs(self, profile, preferences_paths=preferences_paths)
        self.jobs.completed.connect(self._loaded)
        self.jobs.failed.connect(self._failed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.edit = QPushButton("Add/remove tags…")
        self.edit.clicked.connect(self._edit)
        self.edit.setEnabled(False)
        layout.addWidget(self.edit)
        self.filters = QPushButton("Filter tags…")
        self.filters.clicked.connect(self._filter)
        self.filters.setEnabled(False)
        layout.addWidget(self.filters)
        self.context = _TagContextLabel("Loading tags…")
        self.context.setAccessibleName("Selected transaction tags and tag filter scope")
        layout.addWidget(self.context, 1)
        self.reload()

    def reload(self, *_args):
        self._generation += 1
        self.jobs.submit(self._generation, StoreCommand("tag_snapshot", kwargs={"source_sha256": self.source_sha256}))

    def _loaded(self, key, snapshot):
        if key != self._generation:
            return
        self.set_snapshot(snapshot)

    def set_snapshot(self, snapshot):
        self.snapshot = snapshot
        self.metadata_state = "known"
        self._by_row = {row.row_id: row for row in snapshot.transactions}
        self._projection_predicate = None
        self.filters.setEnabled(True)
        self.selection(self.selected_row_ids)
        self.snapshot_loaded.emit()
        if self.predicate != TagFilter():
            self.filter_changed.emit()

    def _failed(self, key, exc):
        if key != self._generation:
            clear_exception_tracebacks(exc)
            return
        self.snapshot = None
        self.metadata_state = "unavailable"
        self._by_row = {}
        self.context.setText(
            f"Tags unavailable: {exc}. Tag filters are temporarily unavailable; all financial rows are retained. Reload the review to retry."
        )
        self.edit.setEnabled(False)
        self.filters.setEnabled(False)
        self.snapshot_loaded.emit()
        self.filter_changed.emit()
        clear_exception_tracebacks(exc)

    def selection(self, row_ids, labels=None):
        self.selected_row_ids = tuple(row_ids)
        self._selection_labels = (
            labels
            if labels is not None
            else {row_id: self._selection_labels[row_id] for row_id in row_ids if row_id in self._selection_labels}
        )
        ids = [self._by_row[row_id] for row_id in row_ids if row_id in self._by_row]
        self.edit.setEnabled(bool(ids) and len(ids) == len(row_ids) and self.snapshot is not None)
        if self.snapshot is None:
            return
        coverage = Counter(tag_id for row in ids for tag_id in row.tag_ids)
        labels = tag_labels(self.snapshot)
        # Coverage leads so it survives a narrow navigation row; kind-qualified
        # names and complete filter scope remain in the full tooltip.
        lines = [f"({count}/{len(ids)}) {labels[tag_id]}" for tag_id, count in sorted(coverage.items())]
        selected = "; ".join(lines) if lines else "Untagged" if ids else "Select transactions to edit tags"
        scope = filter_summary(self.snapshot, self.predicate)
        self.context.setText(selected + (" · " + scope if self.predicate != TagFilter() else ""))
        self.context.setToolTip(selected + "\n" + scope)
        self.filters.setText("Filter tags (active)…" if self.predicate != TagFilter() else "Filter tags…")

    def reset_filter(self):
        """Clear only the local predicate; saved tags and cached facts stay intact."""
        if self.predicate == TagFilter():
            return
        self.predicate = TagFilter()
        self._projection_predicate = None
        self.selection(self.selected_row_ids)
        self.filter_changed.emit()

    def accepts(self, row_id):
        if self.snapshot is None or self.predicate == TagFilter():
            return True
        if self._projection_predicate != self.predicate:
            predicate = self.predicate
            included = set(predicate.include_tag_ids)
            excluded_kinds = set(predicate.exclude_kind_ids)
            excluded_tags = set(predicate.exclude_tag_ids) | {
                tag.id for tag in self.snapshot.tags if tag.kind_id in excluded_kinds
            }
            self._matching_row_ids = set()
            for row in self.snapshot.transactions:
                assigned = set(row.tag_ids)
                if predicate.untagged and assigned or assigned & excluded_tags:
                    continue
                if included and not (included <= assigned if predicate.include_mode == "all" else included & assigned):
                    continue
                self._matching_row_ids.add(row.row_id)
            self._projection_predicate = predicate
        return row_id in self._matching_row_ids

    def _filter(self):
        if self.snapshot is None:
            return
        dialog = TagFilterDialog(self.snapshot, self.predicate, self)
        try:
            if dialog.exec() == QDialog.Accepted:
                self.predicate = dialog.predicate
                self.selection(self.selected_row_ids)
                self.filter_changed.emit()
        finally:
            dialog.deleteLater()

    def _edit(self):
        # Capture the adapter's actual explicit selection at the action boundary.
        # Presentation notifications may have been blocked during restoration.
        self.selection_requested.emit()
        ids = tuple(self._by_row[i].transaction_id for i in self.selected_row_ids if i in self._by_row)
        if not ids or len(ids) != len(self.selected_row_ids):
            return
        labels = {
            self._by_row[row_id].transaction_id: label
            for row_id, label in self._selection_labels.items()
            if row_id in self._by_row
        }
        dialog = EditTransactionTags(
            self.profile, self.snapshot, ids, self, preferences_paths=self.preferences_paths, selection_labels=labels
        )
        try:
            dialog.exec()
            if dialog.changed:
                if dialog.current_available:
                    self.set_snapshot(dialog.snapshot)
                else:
                    self.snapshot = None
                    self.metadata_state = "unavailable"
                    self._by_row = {}
                    self.edit.setEnabled(False)
                    self.filters.setEnabled(False)
                    self.context.setText(
                        "Tags were saved. Tag filters are temporarily unavailable; all financial rows are retained while current tags load…"
                    )
                    self.filter_changed.emit()
                    self.snapshot_loaded.emit()
                    self.reload()
                self.metadata_changed.emit()
        finally:
            dialog.deleteLater()

    def shutdown(self):
        return self.jobs.close()
