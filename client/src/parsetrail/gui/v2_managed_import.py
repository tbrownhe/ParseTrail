"""Managed-import scope and settings; filesystem work stays in FileJobs."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.v2_profile_commands import ExternalCommand
from parsetrail.gui.v2_profile_jobs import FileJobs


def managed_import_policy():
    from parsetrail.core.v2_managed_originals import supports_intake_removal

    if supports_intake_removal():
        return "Successful imports move to Originals after saved copies are verified. Failed, unsupported and skipped files stay."
    return "Successful imports are copied to Originals after saving. Safe intake removal is unavailable on this platform, so removal stays pending. Failed, unsupported and skipped files stay."


def organization_summary(outcome, *, details=False):
    if outcome is None:
        return ""
    text = {
        "moved": "Original moved to Originals",
        "duplicate_removed": "Exact duplicate intake file removed; verified original retained",
        "already_in_place": "Original already in place; retained",
        "pending": "Saved · original organization pending. Use Import files… to select this intake file again; it is already saved",
    }[outcome.status]
    if outcome.reason:
        reason = {
            "originals_folder_changed": "The Originals destination changed; check Settings before retrying.",
            "profile_changed_after_import": "The profile context changed; reopen the profile before retrying.",
            "intake_identity_unavailable": "The input could not be safely identified for cleanup.",
            "intake_changed_since_import_started": "The input changed; check its current contents before retrying.",
            "intake_changed_during_filing": "The input changed during filing; check its current contents before retrying.",
        }.get(outcome.reason, "The managed copy or safe intake cleanup could not complete.")
        text += ". " + reason
        if details:
            text += "\nDetails: " + outcome.reason
    return text


def _copyable_path(path, name):
    field = QLineEdit(str(path))
    field.setReadOnly(True)
    field.setAccessibleName(name)
    field.setCursorPosition(0)
    field.setToolTip(str(path))
    return field


class OriginalsFolderDialog(QDialog):
    """Save a future-operation sidecar setting, outside financial commands."""

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        from parsetrail.core.v2_import_settings import ManagedImportSettings

        self.workspace = workspace
        self.snapshot = None
        self._default = workspace.managed_originals_path(ManagedImportSettings())
        self._use_default = True
        self.jobs = FileJobs(self, workspace.import_settings_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.setWindowTitle("Originals folder")
        self.resize(700, 280)
        layout = QVBoxLayout(self)
        description = QLabel(
            "Choose where future successful imports keep their separate original files. Existing files are not moved by this setting."
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addWidget(QLabel("Destination for future imports"))
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setAccessibleName("Originals folder for future imports")
        self.path.textEdited.connect(self._edited)
        row.addWidget(self.path, 1)
        self.browse = QPushButton("Browse...")
        self.browse.clicked.connect(self._browse)
        row.addWidget(self.browse)
        self.reset = QPushButton("Reset to default")
        self.reset.clicked.connect(self._reset)
        row.addWidget(self.reset)
        layout.addLayout(row)
        self.default_path = _copyable_path(self._default, "Default Originals folder beside the profile")
        layout.addWidget(QLabel("Default beside this profile"))
        layout.addWidget(self.default_path)
        self.state = QLabel("Loading current import settings...")
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.reload = QPushButton("Reload current settings")
        self.reload.clicked.connect(self._read)
        self.reload.hide()
        layout.addWidget(self.reload)
        layout.addStretch()
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_button = self.buttons.button(QDialogButtonBox.Save)
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._read()

    def _read(self):
        self.reload.hide()
        self.jobs.submit("read", ExternalCommand("read_import_settings", (self.workspace.import_settings_path,)))

    def _completed(self, key, snapshot):
        self.snapshot = snapshot
        if key == "save":
            self.accept()
            return
        self._use_default = snapshot.settings.managed_originals_directory is None
        self.path.setText(str(self.workspace.managed_originals_path(snapshot.settings)))
        self.path.setCursorPosition(0)
        self._update_state()

    def _failed(self, _key, error):
        self.snapshot = None
        self.state.setText(
            "Import settings unavailable or changed. Reload current settings before saving. " + str(error)
        )
        self.reload.show()

    def _busy(self, busy):
        ready = not busy and self.snapshot is not None
        for widget in (self.path, self.browse, self.reset):
            widget.setEnabled(ready)
        self.save_button.setEnabled(ready and bool(self.path.text().strip()))
        self.buttons.button(QDialogButtonBox.Cancel).setEnabled(not self.jobs.writing)

    def _edited(self):
        self._use_default = False
        self._update_state()

    def _update_state(self):
        self.state.setText(
            "Using the profile's default Originals folder."
            if self._use_default
            else "Custom destination; affects future imports only."
        )
        self.path.setToolTip(self.path.text())
        self.save_button.setEnabled(
            self.snapshot is not None and not self.jobs.pending and bool(self.path.text().strip())
        )

    def _browse(self):
        value = QFileDialog.getExistingDirectory(self, "Choose Originals folder", self.path.text())
        if value:
            self.path.setText(value)
            self._edited()

    def _reset(self):
        self._use_default = True
        self.path.setText(str(self._default))
        self._update_state()

    def _save(self):
        if self.snapshot is None or self.jobs.pending:
            return
        settings = replace(
            self.snapshot.settings, managed_originals_directory=None if self._use_default else self.path.text().strip()
        )
        self.jobs.submit(
            "save",
            ExternalCommand(
                "save_import_settings",
                (self.workspace.import_settings_path, settings),
                {"expected_fingerprint": self.snapshot.file_fingerprint},
            ),
            write=True,
        )
        self.state.setText("Saving Originals folder for future imports...")

    def done(self, result):
        if self.jobs.close():
            super().done(result)

    def closeEvent(self, event):
        if self.jobs.close():
            super().closeEvent(event)
        else:
            event.ignore()


class FolderImportDialog(QDialog):
    """One scope surface for picking, cancellable scanning and scan issues."""

    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.snapshot = None
        self.discovery = None
        self._cancel_pending = False
        self.jobs = FileJobs(self, workspace.import_settings_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy)
        self.setWindowTitle("Import folder")
        self.resize(720, 350)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Folder to import"))
        row = QHBoxLayout()
        self.root = QLineEdit()
        self.root.setAccessibleName("Selected import folder")
        self.root.setPlaceholderText("Choose a folder of statements or exports")
        self.root.textChanged.connect(self._scope_changed)
        row.addWidget(self.root, 1)
        self.browse = QPushButton("Browse...")
        self.browse.clicked.connect(self._browse)
        row.addWidget(self.browse)
        layout.addLayout(row)
        self.recursive = QCheckBox("Include subfolders")
        self.recursive.setChecked(True)
        self.recursive.toggled.connect(self._scope_changed)
        layout.addWidget(self.recursive)
        layout.addWidget(QLabel("Originals destination"))
        self.destination = _copyable_path("Loading import settings...", "Effective Originals destination")
        layout.addWidget(self.destination)
        policy = QLabel(managed_import_policy())
        policy.setWordWrap(True)
        layout.addWidget(policy)
        self.status = QLabel("Loading import settings...")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.issues = QPlainTextEdit()
        self.issues.setReadOnly(True)
        self.issues.setAccessibleName("Unreadable or skipped scan scope; select to copy")
        self.issues.setMaximumHeight(140)
        self.issues.hide()
        layout.addWidget(self.issues)
        self.reload = QPushButton("Reload current import settings")
        self.reload.clicked.connect(self._read)
        self.reload.hide()
        layout.addWidget(self.reload)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.import_button = self.buttons.addButton("Import", QDialogButtonBox.AcceptRole)
        self.import_button.clicked.connect(self._start)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.setTabOrder(self.root, self.browse)
        self.setTabOrder(self.browse, self.recursive)
        self.setTabOrder(self.recursive, self.destination)
        self.setTabOrder(self.destination, self.import_button)
        self._read()

    def _read(self):
        self.discovery = None
        self.reload.hide()
        self.jobs.submit("read", ExternalCommand("read_import_settings", (self.workspace.import_settings_path,)))

    def _scope_changed(self):
        self.discovery = None
        self.issues.hide()
        self.import_button.setText("Import")
        self.import_button.setEnabled(
            self.snapshot is not None and bool(self.root.text().strip()) and not self.jobs.pending
        )

    def _browse(self):
        value = QFileDialog.getExistingDirectory(self, "Choose folder to import", self.root.text())
        if value:
            self.root.setText(value)

    def _start(self):
        if self.jobs.pending or self.snapshot is None:
            return
        if self.discovery is not None:
            self.accept()
            return
        if self.recursive.isChecked() != self.snapshot.settings.include_import_subfolders:
            settings = replace(self.snapshot.settings, include_import_subfolders=self.recursive.isChecked())
            self.jobs.submit(
                "save",
                ExternalCommand(
                    "save_import_settings",
                    (self.workspace.import_settings_path, settings),
                    {"expected_fingerprint": self.snapshot.file_fingerprint},
                ),
                write=True,
            )
        else:
            self._scan()

    def _scan(self):
        self.jobs.submit(
            "scan",
            ExternalCommand(
                "discover_imports",
                (Path(self.root.text().strip()),),
                {"include_subfolders": self.recursive.isChecked()},
            ),
        )
        self.status.setText(
            "Finding supported files... Cancel waits for scanning to stop. No files have been imported or moved."
        )

    def _busy(self, busy):
        ready = not busy and self.snapshot is not None
        self.root.setEnabled(ready)
        self.browse.setEnabled(ready)
        self.recursive.setEnabled(ready)
        self.import_button.setEnabled(
            ready and bool(self.root.text().strip()) and (self.discovery is None or bool(self.discovery.paths))
        )
        self.buttons.button(QDialogButtonBox.Cancel).setEnabled(not self.jobs.writing and not self._cancel_pending)
        if not busy and self._cancel_pending:
            self.jobs.close()
            super().reject()

    def _completed(self, key, result):
        if self._cancel_pending:
            return
        if key in {"read", "save"}:
            self.snapshot = result
            self.destination.setText(str(self.workspace.managed_originals_path(result.settings)))
            self.destination.setToolTip(self.destination.text())
            self.destination.setCursorPosition(0)
            if key == "save":
                self._scan()
            else:
                self.recursive.setChecked(result.settings.include_import_subfolders)
                self.status.setText(
                    "Choose a folder, then Import. Scanning never follows directory links or junctions."
                )
            return
        self.discovery = result
        if result.cancelled:
            self.status.setText("Scanning canceled. No files imported or moved; choose Import to try again.")
            self.discovery = None
        elif result.issues:
            self.issues.setPlainText("\n".join(f"{issue.path}: {issue.reason}" for issue in result.issues))
            self.issues.show()
            self.status.setText(
                f"{len(result.paths)} supported files found; {len(result.issues)} scan issues. Scope is incomplete where noted. Unreadable and unsupported files stay untouched."
            )
            self.import_button.setText(f"Import {len(result.paths)} found files")
        elif result.paths:
            self.accept()
        else:
            self.status.setText(
                "No supported files found. Nothing was imported or moved. Choose another folder or change Include subfolders."
            )

    def _failed(self, key, error):
        self.discovery = None
        self.status.setText(
            f"{'Folder could not be scanned' if key == 'scan' else 'Import settings unavailable or changed'}. No files imported or moved. {error}"
        )
        if key != "scan":
            self.snapshot = None
            self.reload.show()

    def reject(self):
        if self.jobs.writing:
            return
        if self.jobs.pending:
            self._cancel_pending = True
            self.jobs.cancel_reads()
            self.buttons.button(QDialogButtonBox.Cancel).setEnabled(False)
            self.status.setText("Stopping scan safely... No files imported or moved.")
            return
        self.jobs.close()
        super().reject()

    def accept(self):
        if not self.jobs.pending and self.discovery is not None and self.discovery.paths:
            self.jobs.close()
            super().accept()

    def closeEvent(self, event):
        self.reject()
        if self.jobs.pending:
            event.ignore()
        else:
            event.accept()
