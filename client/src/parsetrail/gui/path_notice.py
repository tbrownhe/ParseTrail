"""Show a copyable filesystem path without wrapping it inside prose."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.preferences import PreferencesPaths
from parsetrail.gui.gui_lifetime import exec_disposable


def _copy_path(path: str, _checked=False) -> None:
    QApplication.clipboard().setText(path)


def show_data_locations(
    parent,
    profile: Path,
    catalog: Path,
    preferences: PreferencesPaths,
    *,
    originals: Path | None = None,
    import_settings: Path | None = None,
    state: Path | None = None,
    trust: Path | None = None,
) -> None:
    """Show local data and independent managed files with copyable paths."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("Data locations and privacy")
    dialog.resize(780, 580)
    layout = QVBoxLayout(dialog)
    locations = QFormLayout()
    locations.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    locations.setRowWrapPolicy(QFormLayout.WrapLongRows)
    paths = (
        ("Active financial profile", profile),
        ("Profile settings", preferences.profile),
        ("Application settings", preferences.application),
        ("This computer's settings", preferences.local),
        ("Installed statement formats", catalog),
    )
    if originals is not None:
        paths += (("Managed Originals folder", originals),)
    if import_settings is not None and import_settings != preferences.profile:
        paths += (("Profile filing settings", import_settings),)
    if state is not None:
        paths += (("Recent profiles and window position", state),)
    if trust is not None:
        paths += (("Catalog public trust", trust),)
    for label, path in paths:
        full_path = str(path)
        field = QLineEdit(full_path)
        field.setReadOnly(True)
        field.setCursorPosition(len(full_path))
        field.setMinimumWidth(0)
        field.setAccessibleName(label + " path")
        field.setToolTip(full_path)
        copy = QPushButton("Copy path")
        copy.setObjectName("copyPathButton")
        copy.setAccessibleName("Copy " + label + " path")
        copy.setToolTip("Copy the complete path, including any hidden portion.")
        copy.clicked.connect(partial(_copy_path, full_path))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(field, 1)
        row.addWidget(copy)
        locations.addRow(label, row)
    layout.addLayout(locations)
    details = QLabel(
        "The profile contains copies of imported source bytes, extracted evidence, accounts, categories, "
        "budgets and reviewed journal entries. ParseTrail does not encrypt the profile or its backups. "
        "A profile backup includes those stored source bytes, but not the separate installed statement formats "
        "or settings files. With ParseTrail closed, copy the complete profile folder to retain its settings "
        "and managed Originals too. "
        "Separate managed original files are not part of the database backup, and "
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
