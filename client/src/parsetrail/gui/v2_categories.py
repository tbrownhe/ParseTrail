"""Fresh 2.0 category authoring without automatic transaction interpretation."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from parsetrail.core.v2_builtin_categories import BUILTIN_CATEGORIES, builtin_category
from parsetrail.core.v2_profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.v2_profile_service import ProfileCommitUncertain
from parsetrail.core.v2_profile_store import ProfileFormatError
from parsetrail.gui.v2_cash_activity_review import _category_labels
from parsetrail.gui.v2_form_state import install_form_styles, set_field_state, set_status
from parsetrail.gui.v2_profile_jobs import ProfileJobs


class V2CategoryDialog(QDialog):
    """Author categories and effective-month budget targets in a fresh profile."""

    def __init__(
        self,
        profile: Path,
        parent=None,
        *,
        initial_month: date | None = None,
        selected_category_id: str | None = None,
        preferences_path=None,
    ):
        super().__init__(parent)
        install_form_styles(self)
        self.profile = profile
        self.jobs = ProfileJobs(self, profile, preferences_path=preferences_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        self.jobs.busy_changed.connect(self._busy_changed)
        self._readable = self._budget_ready = False
        self._initial_loading = True
        self._explicit_add = self._close_after_job = False
        self._saved_notice = ""
        self._budget_unavailable = False
        self._retry_category_id = selected_category_id
        self._category_accounts = ()
        self.setWindowTitle("Manage categories and budgets")
        self.resize(600, 570)
        self._adding = False
        layout = QVBoxLayout(self)
        heading = QLabel("Categories and monthly budgets")
        heading.setStyleSheet("font-size: 16px; font-weight: 600")
        layout.addWidget(heading)
        self.task_hint = QLabel()
        self.task_hint.setWordWrap(True)
        layout.addWidget(self.task_hint)
        self.categories = QListWidget()
        self.categories.setMaximumHeight(190)
        self.categories.currentItemChanged.connect(self._selected)
        layout.addWidget(self.categories)
        self.new_category_button = QPushButton("Add category…")
        self.new_category_button.clicked.connect(self.begin_add)
        layout.addWidget(self.new_category_button, alignment=Qt.AlignLeft)
        self.category_identity = QLabel()
        self.category_identity.setWordWrap(True)
        self.category_identity.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.category_identity)
        self.category_note = QLabel("Income categories do not appear in the monthly expense budget.")
        self.category_note.setWordWrap(True)
        layout.addWidget(self.category_note)
        self.add_panel = QGroupBox("Add a category")
        add_layout = QVBoxLayout(self.add_panel)
        builtin_row = QHBoxLayout()
        self.builtin = QComboBox()
        self.builtin.addItem("Choose an optional built-in category", None)
        for item in BUILTIN_CATEGORIES:
            self.builtin.addItem(f"{item.name} ({item.kind.title()}, built-in)", item.account_id)
        self.builtin.currentIndexChanged.connect(self._update_builtin)
        builtin_row.addWidget(self.builtin, 1)
        self.add_builtin_button = QPushButton("Add selected built-in")
        self.add_builtin_button.clicked.connect(self._add_builtin)
        builtin_row.addWidget(self.add_builtin_button)
        add_form = QFormLayout()
        self.add_name = QLineEdit()
        self.add_name.setMaxLength(200)
        add_form.addRow("Category name *", self.add_name)
        self.add_kind = QComboBox()
        self.add_kind.addItem("Expense", "expense")
        self.add_kind.addItem("Income", "income")
        add_form.addRow("Type *", self.add_kind)
        add_layout.addLayout(add_form)
        self.add_choice_status = QLabel()
        self.add_choice_status.setWordWrap(True)
        add_layout.addWidget(self.add_choice_status)
        self.add_button = QPushButton("Add category")
        self.add_button.clicked.connect(self._add)
        add_actions = QHBoxLayout()
        add_actions.addWidget(self.add_button)
        self.cancel_add_button = QPushButton("Cancel")
        self.cancel_add_button.clicked.connect(self._cancel_add)
        add_actions.addWidget(self.cancel_add_button)
        add_layout.addLayout(add_actions)
        add_layout.addLayout(builtin_row)
        layout.addWidget(self.add_panel)
        self.options_button = QPushButton("Category details and other options")
        self.options_button.setCheckable(True)
        self.options = QGroupBox("Other category options")
        options_layout = QVBoxLayout(self.options)
        self.identity_details = QLabel()
        self.identity_details.setWordWrap(True)
        self.identity_details.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        options_layout.addWidget(self.identity_details)
        rename_row = QHBoxLayout()
        self.rename_name = QLineEdit()
        self.rename_name.setMaxLength(200)
        self.rename_name.setPlaceholderText("Selected category name")
        rename_row.addWidget(self.rename_name)
        self.rename_button = QPushButton("Rename selected")
        self.rename_button.clicked.connect(self._rename)
        rename_row.addWidget(self.rename_button)
        layout.addLayout(rename_row)
        self.rename_explanation = QLabel()
        self.rename_explanation.setWordWrap(True)
        layout.addWidget(self.rename_explanation)
        budget_box = self.budget_box = QGroupBox("Monthly budget")
        budget_layout = QVBoxLayout(budget_box)
        budget_form = QFormLayout()
        self.budget_month = QDateEdit()
        self.budget_month.setCalendarPopup(True)
        self.budget_month.setDisplayFormat("yyyy-MM")
        chosen_month = initial_month or date.today()
        self.budget_month.setDate(QDate(chosen_month.year, chosen_month.month, 1))
        self.budget_month.dateChanged.connect(self._refresh_budget)
        budget_form.addRow("Effective month", self.budget_month)
        self.budget_amount = QLineEdit()
        self.budget_amount.setPlaceholderText("USD, for example 250.00")
        budget_form.addRow("Budget (USD)", self.budget_amount)
        budget_layout.addLayout(budget_form)
        budget_row = QHBoxLayout()
        self.budget_save = QPushButton("Save monthly budget")
        self.budget_save.clicked.connect(self._save_budget)
        budget_row.addWidget(self.budget_save)
        self.budget_clear = QPushButton("Remove budget from month")
        self.budget_clear.clicked.connect(lambda: self._save_budget(clear=True))
        options_layout.addWidget(self.budget_clear)
        budget_layout.addLayout(budget_row)
        self.budget_current = QLabel()
        budget_layout.addWidget(self.budget_current)
        budget_layout.addWidget(QLabel("Applies from this month until your next budget change. Spending is unchanged."))
        options_layout.addWidget(QLabel("Budget history"))
        self.budget_history = QListWidget()
        self.budget_history.setMaximumHeight(100)
        options_layout.addWidget(self.budget_history)
        layout.addWidget(budget_box)
        self.options_button.toggled.connect(self.options.setVisible)
        self.options.hide()
        layout.addWidget(self.options_button, alignment=Qt.AlignLeft)
        layout.addWidget(self.options)
        self.empty_space = QWidget(self)
        layout.addWidget(self.empty_space, 1)
        self.status = QLabel()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        self.retry_button = buttons.addButton("Retry current state", QDialogButtonBox.ActionRole)
        self.retry_button.setAutoDefault(False)
        self.retry_button.clicked.connect(self._retry_current_state)
        self.retry_button.hide()
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.add_name.textChanged.connect(self._update_cues)
        self.add_kind.currentIndexChanged.connect(self._update_cues)
        self.rename_name.textChanged.connect(self._update_cues)
        self.budget_amount.textChanged.connect(self._update_cues)
        self.setTabOrder(self.categories, self.add_name)
        self.setTabOrder(self.add_name, self.add_kind)
        self.setTabOrder(self.add_kind, self.add_button)
        self.setTabOrder(self.add_button, self.builtin)
        self.setTabOrder(self.builtin, self.add_builtin_button)
        self.setTabOrder(self.add_builtin_button, self.rename_name)
        self._saved_budget_draft = None
        self._budget_drafts = {}
        self._selected_category_id = None
        self.refresh(selected_id=selected_category_id)
        if self.categories.count() and self.categories.currentItem() is None and selected_category_id is None:
            self.categories.setCurrentRow(0)
        self._set_adding(self.categories.count() == 0)

    def begin_add(self) -> None:
        """Start a distinct add task; editing a saved category needs no new name."""
        self._explicit_add = True
        self.status.clear()
        self._set_adding(True)
        self.add_name.setFocus()

    def _cancel_add(self) -> None:
        self.add_name.clear()
        self._set_adding(False)

    def _set_adding(self, adding: bool) -> None:
        self._adding = adding
        self.empty_space.setVisible(self.categories.count() == 0)
        self.categories.setVisible(self.categories.count() > 0)
        self.task_hint.setText(
            "Create your first category to review income or spending."
            if self.categories.count() == 0
            else "Name the new category and choose its type."
            if adding
            else "Select a category to edit its monthly budget."
        )
        self.add_panel.setVisible(adding)
        self.new_category_button.setVisible(not adding)
        self.cancel_add_button.setVisible(self.categories.count() > 0)
        self.category_identity.setVisible(not adding)
        current = self.categories.currentItem()
        account = next(
            (
                category
                for category in getattr(self, "_category_accounts", ())
                if current is not None and category.id == current.data(Qt.UserRole)
            ),
            None,
        )
        self.budget_box.setVisible(not adding and account is not None and account.kind == "expense")
        self.category_note.setVisible(not adding and account is not None and account.kind == "income")
        self.options_button.setVisible(not adding and self.categories.currentItem() is not None)
        self.options.setVisible(not adding and self.options_button.isChecked())
        self._update_cues()

    def _update_cues(self, *_args) -> None:
        if not hasattr(self, "budget_clear"):
            return
        readable = getattr(self, "_readable", False) and not self.jobs.pending
        name = self.add_name.text().strip()
        adding = self._adding
        set_field_state(
            self.add_name,
            "neutral" if not adding else "ready" if name and readable else "required" if readable else "blocked",
        )
        set_field_state(self.add_kind, "neutral" if not adding else "ready" if readable else "blocked")
        self.add_button.setEnabled(readable and bool(name) and adding)
        set_field_state(self.add_button, "ready" if self.add_button.isEnabled() else "neutral")
        set_status(
            self.add_choice_status,
            "neutral" if not adding else "ready" if name and readable else "required" if readable else "blocked",
            ""
            if not adding
            else "Ready to add · Not saved. Transactions are unchanged."
            if name and readable
            else "Enter a category name."
            if readable
            else "Category state unavailable. Reopen this dialog to retry.",
        )
        item = self.categories.currentItem()
        original = item.data(Qt.UserRole + 1) if item else None
        editable = item is not None and not self.rename_name.isReadOnly() and readable
        rename = self.rename_name.text().strip()
        rename_state = (
            ("saved" if rename == original else "ready" if rename else "required") if editable else "readonly"
        )
        set_field_state(self.rename_name, rename_state)
        self.rename_button.setEnabled(editable and bool(rename) and rename != original)
        set_field_state(self.rename_button, "ready" if self.rename_button.isEnabled() else "neutral")
        entered = self.budget_amount.text().strip()
        valid = re.fullmatch(r"\$?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", entered) is not None
        parsed = Decimal(entered.lstrip("$").replace(",", "")) if valid else None
        valid = parsed is not None and parsed < 90_000_000_000_000  # Existing store budget bound, in USD.
        minor = int(parsed * 100) if valid else None
        saved = valid and self._saved_budget_draft == (item.data(Qt.UserRole), self._month(), minor) if item else False
        budget_state = (
            "blocked"
            if not readable or item is None
            else "optional"
            if not entered
            else "saved"
            if saved
            else "ready"
            if valid
            else "invalid"
        )
        set_field_state(
            self.budget_amount,
            budget_state,
            "Enter a nonnegative USD amount with at most two decimal places." if budget_state == "invalid" else "",
        )
        self.budget_save.setEnabled(readable and self._budget_ready and item is not None and valid and not saved)
        set_field_state(self.budget_save, "ready" if self.budget_save.isEnabled() else "neutral")
        self.budget_clear.setEnabled(readable and self._budget_ready and item is not None)

    def _selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None = None) -> None:
        category_id = current.data(Qt.UserRole) if current is not None else None
        if self._selected_category_id is not None and not self._budget_unavailable:
            self._budget_drafts[self._selected_category_id] = self.budget_amount.text()
        self._selected_category_id = category_id
        self.budget_amount.setText(self._budget_drafts.get(category_id, ""))
        builtin = builtin_category(category_id) if category_id else None
        self.rename_button.setEnabled(current is not None and builtin is None)
        self.rename_name.setReadOnly(builtin is not None)
        self.rename_explanation.setText(
            "Built-in category: its name and type are fixed."
            if builtin
            else "Rename this custom category here. Its stable identity and saved transactions are retained; the shared label updates."
            if current is not None
            else "Select a custom category to rename it."
        )
        self.rename_name.setText(current.data(Qt.UserRole + 1) if current is not None else "")
        account = next(
            (category for category in getattr(self, "_category_accounts", ()) if category.id == category_id), None
        )
        self.category_identity.setText(
            f"{account.name} · {account.kind.title()} · {'Standard category' if builtin else 'Custom category'}"
            if account
            else "Select a category to edit its budget."
        )
        self.identity_details.setText(
            f"Category ID: {category_id}\n"
            + (
                "Standard category: its name and type are fixed."
                if builtin
                else "Custom category: matching a standard name does not give it standard identity."
            )
            if category_id
            else ""
        )
        self.budget_month.setEnabled(current is not None and not self._budget_unavailable)
        self.budget_amount.setEnabled(current is not None and not self._budget_unavailable)
        self.budget_save.setEnabled(current is not None)
        self.budget_clear.setEnabled(current is not None)
        self._refresh_budget()
        self._update_cues()
        if hasattr(self, "options_button"):
            self._set_adding(self._adding)

    @staticmethod
    def _money(minor: int) -> str:
        return f"${minor // 100:,}.{minor % 100:02d}"

    def _month(self) -> date:
        selected = self.budget_month.date()
        return date(selected.year(), selected.month(), 1)

    def _refresh_budget(self, *_args) -> bool:
        item = self.categories.currentItem()
        self._budget_ready = False
        self.budget_history.clear()
        if item is None or not self._readable:
            self.budget_current.setText("Select a category to see its monthly budget.")
            self._update_cues()
            return False
        category_id, month = item.data(Qt.UserRole), self._month()
        self.budget_current.setText("Loading saved monthly budget...")
        self.jobs.submit(
            ("budget", category_id, month),
            CompoundCommand(
                "read_set",
                args=(
                    StoreCommand("category_budget_history", (category_id,)),
                    StoreCommand("category_budget_targets", (month,)),
                ),
            ),
        )
        self._update_cues()
        return True

    def _apply_budget(self, key, result):
        _, category_id, month = key
        item = self.categories.currentItem()
        if item is None or item.data(Qt.UserRole) != category_id or month != self._month():
            return
        history, targets = result
        target = next((target for target in targets if target.category_id == category_id), None)
        if target is None:
            self._failed(key, ValueError("category_budget_target_missing"))
            return
        self._budget_ready = True
        self._budget_unavailable = False
        self.budget_amount.setEnabled(True)
        self.budget_month.setEnabled(True)
        self.retry_button.hide()
        self._saved_budget_draft = (
            (category_id, month, target.amount_minor) if target.effective_month == month else None
        )
        for rate in history:
            amount = "No budget" if rate.amount_minor is None else self._money(rate.amount_minor)
            self.budget_history.addItem(f"{rate.effective_month:%Y-%m}: {amount}")
        if target.effective_month is None:
            self.budget_current.setText(f"No budget set for {month:%B %Y}")
        else:
            amount = "No budget" if target.amount_minor is None else self._money(target.amount_minor)
            self.budget_current.setText(f"{month:%Y-%m}: {amount} (effective {target.effective_month:%Y-%m})")
        self._update_cues()

    def _save_budget(self, *, clear: bool = False) -> None:
        item = self.categories.currentItem()
        if item is None or not self._budget_ready or self.jobs.pending:
            return
        try:
            amount_minor = None
            if not clear:
                entered = self.budget_amount.text().strip()
                if re.fullmatch(r"\$?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?", entered) is None:
                    raise ValueError("Enter a nonnegative USD amount with at most two decimal places.")
                amount_minor = int(Decimal(entered.lstrip("$").replace(",", "")) * 100)
        except ValueError as exc:
            QMessageBox.warning(self, "Budget was not saved", str(exc))
            return
        month, category_id = self._month(), item.data(Qt.UserRole)
        self._submit_write(
            ("write", "budget", category_id, clear, month),
            StoreCommand("set_category_budget_rate", (category_id, month, amount_minor)),
        )

    def refresh(self, selected_id: str | None = None) -> None:
        if self.jobs.writing:
            return
        if selected_id is None and self.categories.currentItem() is not None:
            selected_id = self.categories.currentItem().data(Qt.UserRole)
        self._readable = False
        self.jobs.submit(("categories", selected_id), StoreCommand("category_accounts"))
        self.status.setText((self._saved_notice + " " if self._saved_notice else "") + "Loading saved categories...")

    def _retry_current_state(self):
        if not self.jobs.pending:
            self.refresh(selected_id=self._retry_category_id)
        self._update_cues()

    def _apply_categories(self, accounts, selected_id):
        if self._selected_category_id is not None and not self._budget_unavailable:
            self._budget_drafts[self._selected_category_id] = self.budget_amount.text()
        self._readable = True
        self._category_accounts = accounts
        labels = _category_labels(accounts)
        self.categories.blockSignals(True)
        self.categories.clear()
        for account in accounts:
            item = QListWidgetItem(f"{labels[account.id]} ({account.kind.title()})")
            item.setToolTip(f"{item.text()}\nID: {account.id}")
            item.setData(Qt.UserRole, account.id)
            item.setData(Qt.UserRole + 1, account.name)
            self.categories.addItem(item)
            if account.id == selected_id:
                self.categories.setCurrentItem(item)
        if self.categories.count() and self.categories.currentItem() is None:
            self.categories.setCurrentRow(0)
        self.categories.blockSignals(False)
        self._selected(self.categories.currentItem())
        self._update_builtin()
        if self._initial_loading:
            self._initial_loading = False
            self._set_adding(
                self._explicit_add or not any(builtin_category(account.id) is None for account in accounts)
            )
        self.status.setText(self._saved_notice or f"{len(accounts)} categories; Transactions are unchanged.")

    def _submit_write(self, key, command):
        if self.jobs.pending or not self._readable:
            return
        if self.jobs.submit(key, CompoundCommand("category_change", (command,)), write=True):
            self.status.setText("Saving category changes...")
            self._update_cues()

    def _completed(self, key, result):
        if key[0] == "categories":
            self._apply_categories(result, key[1])
        elif key[0] == "budget":
            self._apply_budget(key, result)
        elif key[0] == "write":
            action, selected_id = key[1:3]
            if action in {"add", "builtin"}:
                self.add_name.clear()
                self._set_adding(False)
                self._saved_notice = "Category added. Ready to use in reviews; transactions are unchanged."
            elif action == "rename":
                self._saved_notice = "Category renamed. Transactions are unchanged."
            else:
                if key[3]:
                    self.budget_amount.clear()
                self._saved_notice = (
                    f"Budget {'removed' if key[3] else 'saved'} from {key[4]:%B %Y}. Transactions are unchanged."
                )
            self._apply_categories(result, selected_id)
            if self._close_after_job:
                self.reject()

    def _failed(self, key, exc):
        if key[0] == "write":
            self.status.setText("The requested change was not confirmed. " + str(exc))
            QMessageBox.warning(
                self,
                "Save outcome requires verification"
                if isinstance(exc, ProfileCommitUncertain)
                else "Category change was not saved",
                "Reload saved state and verify the change before retrying."
                if isinstance(exc, ProfileCommitUncertain)
                else str(exc),
            )
            self.refresh(selected_id=key[2])
            self._close_after_job = False
        else:
            self._retry_category_id = self._selected_category_id or self._retry_category_id
            if self._selected_category_id is not None and not self._budget_unavailable:
                self._budget_drafts[self._selected_category_id] = self.budget_amount.text()
            self._budget_unavailable = True
            self._budget_ready = False
            # A budget-only read failure does not undo a separately confirmed
            # category result. Integrity failures or unavailable category reads
            # invalidate that presentation as well.
            if key[0] != "budget" or isinstance(exc, ProfileFormatError):
                self._readable = False
                self._category_accounts = ()
                self.categories.clear()
            self.budget_history.clear()
            self.budget_amount.clear()
            self.budget_amount.setEnabled(False)
            self.budget_month.setEnabled(False)
            self._saved_budget_draft = None
            self.budget_current.setText("Monthly budget unavailable. Retry current state to reload.")
            self.status.setText(
                (self._saved_notice + " " if self._saved_notice else "")
                + (
                    "The budget view could not refresh. Retry current state; unsaved budget choices are retained."
                    if self._readable
                    else "Category state could not be read. Retry current state; unsaved budget choices are retained."
                )
            )
            self.retry_button.show()
        self._update_cues()
        self._update_builtin()

    def _busy_changed(self, _busy):
        self._update_cues()
        self._update_builtin()
        self.retry_button.setEnabled(not self.jobs.pending)

    def done(self, result):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed category change before closing...")
            return
        super().done(result)

    def close(self):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed category change before closing...")
            return False
        return super().close()

    def closeEvent(self, event):
        if not self.jobs.close():
            self._close_after_job = True
            self.status.setText("Finishing the confirmed category change before closing...")
            event.ignore()
            return
        super().closeEvent(event)

    def _update_builtin(self, *_args) -> None:
        if not hasattr(self, "add_builtin_button"):
            return
        included = {category.id for category in getattr(self, "_category_accounts", ())}
        available = any(item.account_id not in included for item in BUILTIN_CATEGORIES)
        self.builtin.setVisible(available)
        self.add_builtin_button.setVisible(available)
        account_id = self.builtin.currentData()
        self.add_builtin_button.setEnabled(
            bool(
                getattr(self, "_readable", False)
                and not self.jobs.pending
                and builtin_category(account_id) is not None
                and not any(category.id == account_id for category in self._category_accounts)
            )
        )
        set_field_state(
            self.builtin,
            "blocked"
            if not getattr(self, "_readable", False)
            else "ready"
            if self.add_builtin_button.isEnabled()
            else "saved"
            if account_id
            else "optional",
        )
        set_field_state(self.add_builtin_button, "ready" if self.add_builtin_button.isEnabled() else "neutral")

    def _add_builtin(self) -> None:
        account_id = self.builtin.currentData()
        if self.add_builtin_button.isEnabled() and builtin_category(account_id) is not None:
            self._submit_write(("write", "builtin", account_id), StoreCommand("ensure_builtin_category", (account_id,)))

    def _add(self) -> None:
        if not self.add_button.isEnabled():
            return
        account_id = "category:" + uuid4().hex
        self._submit_write(
            ("write", "add", account_id),
            StoreCommand(
                "add_category_account",
                (
                    account_id,
                    self.add_name.text().strip(),
                    self.add_kind.currentData(),
                ),
            ),
        )

    def _rename(self) -> None:
        item = self.categories.currentItem()
        if item is not None and self.rename_button.isEnabled():
            self._submit_write(
                ("write", "rename", item.data(Qt.UserRole)),
                StoreCommand("rename_category_account", (item.data(Qt.UserRole), self.rename_name.text())),
            )
