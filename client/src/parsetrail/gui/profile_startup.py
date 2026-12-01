"""Explicit named-profile selection and local recent-profile discovery."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from parsetrail.core.app_state import load_state
from parsetrail.core.application_paths import default_profiles_directory, default_state_path
from parsetrail.core.profile_commands import ExternalCommand
from parsetrail.core.profile_store import ProfileFormatError
from parsetrail.core.workspace import Workspace
from parsetrail.gui.form_state import install_initial_focus
from parsetrail.gui.profile_jobs import window_write_pending
from parsetrail.gui.profile_request import run_file_request
from parsetrail.gui.workspace_admission import admit_workspace


def _failure(parent, error: Exception) -> None:
    messages = {
        "unsupported_profile_format": "Choose a current profile. Earlier pilot and 1.x files are kept unchanged.",
        "profile_destination_exists": "Choose a new file name. Existing profiles are never overwritten.",
        "profile_destination_parent_missing": "Choose an existing folder for the new profile.",
        "preferences_shape": "A settings file could not be read. Repair it before opening a profile; your profiles have not changed.",
    }
    message = (
        "Choose a new file name. Existing profiles are never overwritten."
        if isinstance(error, FileExistsError)
        else messages.get(str(error), str(error))
    )
    QMessageBox.warning(parent, "Profile was not selected", message)


def _profile_destination(parent, title: str, proposed: Path) -> Path | None:
    selected, _filter = QFileDialog.getSaveFileName(
        parent,
        title,
        str(proposed),
        "ParseTrail profiles (*.db);;All files (*)",
        options=QFileDialog.DontConfirmOverwrite,
    )
    if not selected:
        return None
    destination = Path(selected)
    if not destination.suffix:
        destination = destination.with_suffix(".db")
    if destination.suffix.lower() != ".db":
        QMessageBox.warning(parent, "Profile was not selected", "Choose a .db name for the new profile.")
        return None
    return destination


def _scoped_preferences(preferences_paths, profile):
    return preferences_paths.for_profile(profile) if preferences_paths is not None else None


def _verify_configuration(profile, catalog, trusted_keys, preferences_paths):
    workspace = Workspace(
        profile, catalog, trusted_keys=trusted_keys, preferences_paths=_scoped_preferences(preferences_paths, profile)
    )
    workspace.verify_local_configuration()
    return workspace


class NewProfileDialog(QDialog):
    """Collect a destination without creating folders before explicit acceptance."""

    def __init__(self, directory: Path, parent=None):
        super().__init__(parent)
        install_initial_focus(self)
        self.destination = None
        self.setWindowTitle("Create a profile")
        self.resize(610, 275)
        layout = QVBoxLayout(self)
        intro = QLabel("Give this profile a name. Its database, settings and Originals will share one folder.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.name = QLineEdit("My profile")
        self.name.setMaxLength(120)
        self.name.selectAll()
        form.addRow("Profile name", self.name)
        location = QHBoxLayout()
        self.directory = QLineEdit(str(directory))
        self.directory.setCursorPosition(0)
        location.addWidget(self.directory)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        location.addWidget(browse)
        form.addRow("Parent folder", location)
        self.preview = QLineEdit()
        self.preview.setReadOnly(True)
        form.addRow("Profile database", self.preview)
        layout.addLayout(form)
        self.validation = QLabel()
        self.validation.setWordWrap(True)
        layout.addWidget(self.validation)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.create_button = self.buttons.addButton("Create profile", QDialogButtonBox.AcceptRole)
        self.create_button.setDefault(True)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.name.textChanged.connect(self._validate)
        self.directory.textChanged.connect(self._validate)
        self._validate()

    def _browse(self):
        selected = QFileDialog.getExistingDirectory(self, "Choose the parent folder", self.directory.text())
        if selected:
            self.directory.setText(selected)

    def _validate(self):
        name, directory = self.name.text(), self.directory.text()
        reason = ""
        if not name or name != name.strip() or name.endswith("."):
            reason = "Enter a name without leading or trailing spaces or a trailing period."
        elif re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name in {".", ".."}:
            reason = "Use a folder name without path separators or reserved characters."
        elif re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", name.split(".")[0], re.IGNORECASE):
            reason = "Choose another name; Windows reserves this folder name."
        elif not directory or not Path(directory).is_absolute():
            reason = "Choose an absolute parent-folder path."
        destination = Path(directory) / name / "profile.db" if not reason else None
        if destination is not None and destination.exists():
            reason = "A profile already exists here. Choose another name or open that profile."
        self.destination = destination if not reason else None
        self.preview.setText(str(destination) if destination is not None else "")
        self.preview.setCursorPosition(len(self.preview.text()))
        self.preview.setToolTip(self.preview.text())
        self.validation.setText(reason or "Folders are created only when you choose Create profile.")
        self.create_button.setEnabled(self.destination is not None)

    def accept(self):
        self._validate()
        if self.destination is not None:
            super().accept()


def _new_profile_destination(parent, directory):
    dialog = NewProfileDialog(directory, parent)
    try:
        return dialog.destination if dialog.exec() == QDialog.Accepted else None
    finally:
        dialog.deleteLater()


def choose_new_workspace(parent, directory: Path, catalog: Path, *, trusted_keys=None, preferences_paths=None):
    destination = _new_profile_destination(parent, directory)
    if destination is None:
        return None
    try:
        workspace = _verify_configuration(destination, catalog, trusted_keys, preferences_paths)
        run_file_request(
            parent,
            destination,
            ExternalCommand("create_profile", (destination,), {"parents": True}),
            title="Creating fresh profile",
        )
        return workspace
    except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
        _failure(parent, exc)
        return None


def choose_open_workspace(parent, directory: Path, catalog: Path, *, trusted_keys=None, preferences_paths=None):
    selected, _filter = QFileDialog.getOpenFileName(
        parent,
        "Open a profile",
        str(directory),
        "ParseTrail profiles (*.db);;All files (*)",
        options=QFileDialog.ReadOnly,
    )
    if not selected:
        return None
    profile = Path(selected)
    if profile.suffix.lower() != ".db":
        QMessageBox.warning(parent, "Profile was not selected", "Choose a .db profile, or use Restore backup.")
        return None
    try:
        return _verify_configuration(profile, catalog, trusted_keys, preferences_paths)
    except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
        _failure(parent, exc)
        return None


def choose_restored_workspace(parent, directory: Path, catalog: Path, *, trusted_keys=None, preferences_paths=None):
    selected, _filter = QFileDialog.getOpenFileName(
        parent,
        "Restore a backup",
        str(directory),
        "ParseTrail backups (*.dbb *.db);;All files (*)",
        options=QFileDialog.ReadOnly,
    )
    if not selected:
        return None
    backup = Path(selected)
    destination = _profile_destination(
        parent, "Restore backup as a new profile", backup.with_name(backup.stem + "-restored.db")
    )
    if destination is None:
        return None
    try:
        workspace = _verify_configuration(destination, catalog, trusted_keys, preferences_paths)
        restored = run_file_request(
            parent,
            destination,
            ExternalCommand("snapshot", (backup, destination)),
            title="Restoring and checking backup",
        )
        assert restored == workspace.profile_path
        return workspace
    except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
        _failure(parent, exc)
        return None


class ProfileStartupDialog(QDialog):
    def __init__(self, catalog: Path, *, trusted_keys=None, preferences_paths=None, state_path=None, parent=None):
        super().__init__(parent)
        install_initial_focus(self)
        self.catalog = catalog
        self.trusted_keys = trusted_keys
        self.preferences_paths = preferences_paths
        self.state_path = state_path or default_state_path()
        self.workspace: Workspace | None = None
        self.profile_jobs = None
        self.setWindowTitle("Choose a profile")
        self.resize(660, 490)
        layout = QVBoxLayout(self)
        note = QLabel(
            "Open a recent profile, create a named profile, or restore a verified backup to a new file. "
            "Nothing opens automatically. Cancelling leaves your files unchanged."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.recent_profiles = QListWidget()
        self.recent_profiles.setAccessibleName("Recent profiles")
        self.recent_profiles.setTextElideMode(Qt.ElideMiddle)
        self.recent_profiles.setMaximumHeight(155)
        recent = load_state(self.state_path).state.recent_profiles
        for profile in recent:
            item = QListWidgetItem(profile.name + "\n" + profile.path)
            item.setToolTip(profile.path)
            item.setData(Qt.UserRole, profile.path)
            self.recent_profiles.addItem(item)
        self.open_recent_button = QPushButton("Open selected profile")
        self.open_recent_button.clicked.connect(self._open_recent)
        self.recent_profiles.currentRowChanged.connect(lambda row: self.open_recent_button.setEnabled(row >= 0))
        self.recent_profiles.itemActivated.connect(lambda _item: self._open_recent())
        self.open_recent_button.setEnabled(False)
        if recent:
            layout.addWidget(QLabel("Recent profiles"))
            layout.addWidget(self.recent_profiles)
            layout.addWidget(self.open_recent_button)
            self.recent_profiles.setCurrentRow(0)
        else:
            self.recent_profiles.hide()
            self.open_recent_button.hide()
        for attribute, text, chooser in (
            ("create_button", "Create a profile…", choose_new_workspace),
            ("open_button", "Open a profile…", choose_open_workspace),
            ("restore_button", "Restore backup as a new profile…", choose_restored_workspace),
        ):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, choose=chooser: self._choose(choose))
            setattr(self, attribute, button)
            layout.addWidget(button)
        privacy = QLabel(
            "Profiles and backups contain financial data and are not encrypted by ParseTrail. "
            "Profile settings travel with the profile folder. Application settings and installed statement formats "
            "are stored separately. "
            "After opening a profile, install a signed catalog to enable imports."
        )
        privacy.setWordWrap(True)
        layout.addWidget(privacy)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _choose(self, chooser) -> None:
        selected = chooser(
            self,
            default_profiles_directory(),
            self.catalog,
            trusted_keys=self.trusted_keys,
            preferences_paths=self.preferences_paths,
        )
        if selected is not None:
            self._admit(selected)

    def _open_recent(self):
        item = self.recent_profiles.currentItem()
        if item is None:
            return
        profile = Path(item.data(Qt.UserRole))
        if not profile.is_file():
            QMessageBox.warning(
                self,
                "Profile unavailable",
                "This profile has moved or is unavailable. Use Open a profile to locate it. "
                "No new profile was created.",
            )
            return
        try:
            workspace = _verify_configuration(profile, self.catalog, self.trusted_keys, self.preferences_paths)
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            _failure(self, exc)
            return
        self._admit(workspace)

    def _admit(self, selected):
        try:
            candidate = admit_workspace(selected, self)
        except (ProfileFormatError, sqlite3.Error, OSError, ValueError) as exc:
            if str(exc) != "profile_request_cancelled":
                _failure(self, exc)
            return
        if self.profile_jobs is not None:
            self.profile_jobs.close()
            self.profile_jobs.deleteLater()
        self.profile_jobs = candidate
        self.workspace = selected
        self.accept()

    def take_profile_jobs(self):
        controller, self.profile_jobs = self.profile_jobs, None
        if controller is not None:
            controller.transfer_owner(None)
        return controller

    def reject(self):
        if window_write_pending(self):
            return
        if self.profile_jobs is not None:
            self.profile_jobs.close()
            self.profile_jobs.deleteLater()
            self.profile_jobs = None
        super().reject()
