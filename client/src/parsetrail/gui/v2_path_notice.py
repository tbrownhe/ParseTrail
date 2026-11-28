"""Show a copyable filesystem path without wrapping it inside prose."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

from parsetrail.gui.v2_gui_lifetime import exec_disposable


def show_data_locations(
    parent,
    profile: Path,
    catalog: Path,
    preferences: Path,
    *,
    originals: Path | None = None,
    import_settings: Path | None = None,
) -> None:
    """Show local data and independent managed files with copyable paths."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("2.0 data locations and privacy")
    layout = QVBoxLayout(dialog)
    locations = QFormLayout()
    paths = (
        ("Active financial profile", profile),
        ("Signed catalog cache", catalog),
        ("Global preferences", preferences),
    )
    if originals is not None:
        paths += (("Managed Originals folder", originals),)
    if import_settings is not None:
        paths += (("Local import settings", import_settings),)
    for label, path in paths:
        field = QLineEdit(str(path))
        field.setReadOnly(True)
        field.setCursorPosition(0)
        field.setMinimumWidth(480)
        locations.addRow(label, field)
    layout.addLayout(locations)
    details = QLabel(
        "The profile contains copies of imported source bytes, extracted evidence, accounts, categories, "
        "budgets and reviewed journal entries. ParseTrail does not encrypt the profile or its backups. "
        "A profile backup includes those stored source bytes, but not the separate signed catalog cache "
        "or preferences and local import settings. Separate managed original files are not part of the profile backup, and "
        "the embedded source bytes remain available even if those files move or disappear. Successful imports "
        "organize verified originals separately; failed, unsupported and skipped inputs stay untouched. "
        "Restoring a backup never replays intake-file deletion."
    )
    details.setWordWrap(True)
    layout.addWidget(details)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(dialog.accept)
    layout.addWidget(buttons)
    exec_disposable(dialog)


def show_path_notice(parent, title: str, summary: str, path: Path, detail: str) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    layout = QVBoxLayout(dialog)
    summary_label = QLabel(summary)
    summary_label.setWordWrap(True)
    layout.addWidget(summary_label)
    path_field = QLineEdit(str(path))
    path_field.setReadOnly(True)
    path_field.setCursorPosition(0)
    path_field.setMinimumWidth(480)
    layout.addWidget(path_field)
    detail_label = QLabel(detail)
    detail_label.setWordWrap(True)
    layout.addWidget(detail_label)
    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    buttons.rejected.connect(dialog.accept)
    layout.addWidget(buttons)
    exec_disposable(dialog)
