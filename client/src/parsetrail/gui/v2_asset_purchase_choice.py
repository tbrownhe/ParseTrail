"""Local asset destination proposals; only a confirmed service set creates assets."""

from collections import Counter
from dataclasses import dataclass, replace
from uuid import uuid4

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from parsetrail.core.v2_ordinary_changes import NewAssetValuation
from parsetrail.gui.v2_asset_value_form import AssetValueForm
from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_form_state import install_form_styles, set_field_state
from parsetrail.gui.v2_gui_lifetime import exec_disposable

ASSET_PURPOSES = frozenset({"asset_purchase", "asset_purchase_return"})


@dataclass(frozen=True)
class AssetDraft:
    name: str
    valuation: NewAssetValuation | None = None


def asset_labels(snapshot, drafts=None):
    labels = {asset.id: asset.name for asset in getattr(snapshot, "assets", ())}
    labels.update({identifier: draft.name for identifier, draft in (drafts or {}).items()})
    counts = Counter(name.casefold() for name in labels.values())
    numbered = Counter()
    for identifier, name in tuple(labels.items()):
        if counts[name.casefold()] > 1:
            numbered[name.casefold()] += 1
            labels[identifier] = f"{name} · separate asset {numbered[name.casefold()]}"
    return labels


def populate_destinations(combo, snapshot, purpose, drafts, previous=None):
    """Project the immutable service choices without selecting a new destination."""
    combo.clear()
    if purpose == "asset_purchase_return":
        combo.addItem("Choose original purchase", None)
        for acquisition in getattr(snapshot, "acquisitions", ()):
            if acquisition.status != "active" or acquisition.kind == "return" or acquisition.remaining_minor <= 0:
                continue
            combo.addItem(
                f"{acquisition.asset_name} · {acquisition.accounting_date} · "
                f"{_money(acquisition.remaining_minor)} remaining",
                acquisition.acquisition_id,
            )
    else:
        combo.addItem("Choose asset", None)
        labels = asset_labels(snapshot, drafts)
        existing = {asset.id for asset in getattr(snapshot, "assets", ())}
        for identifier, name in sorted(labels.items(), key=lambda item: (item[1].casefold(), item[0])):
            combo.addItem(name + (" · new in this review set" if identifier not in existing else ""), identifier)
    combo.setCurrentIndex(max(0, combo.findData(previous)))


def destination_fields(purpose, identifier, drafts):
    if purpose == "asset_purchase":
        draft = drafts.get(identifier)
        return {
            "asset_account_id": identifier,
            "new_asset_name": draft.name if draft is not None else None,
            "new_asset_valuation": draft.valuation if draft is not None else None,
        }
    if purpose == "asset_purchase_return":
        return {"return_acquisition_id": identifier}
    return {}


def saved_destination(capability):
    return (
        getattr(capability, "return_acquisition_id", None)
        if capability.purpose == "asset_purchase_return"
        else getattr(capability, "asset_account_id", None)
        if capability.purpose == "asset_purchase"
        else capability.category_id
    )


def asset_edit_target(purpose, destination, selected_ids, staged):
    if purpose in ASSET_PURPOSES:
        return destination
    if purpose is None and selected_ids:
        choices = [staged.get(identifier) for identifier in selected_ids]
        if all(choice is not None and choice.purpose == "asset_purchase" for choice in choices):
            targets = {choice.asset_account_id for choice in choices}
            if len(targets) == 1:
                return targets.pop()
    return None


def create_asset_draft(parent, drafts, *, identifier=None, staged=None):
    """Consume a local proposal; explicit edits update all existing references."""
    prior = drafts.get(identifier)
    affected = (
        {
            key: selection
            for key, selection in (staged or {}).items()
            if selection.purpose == "asset_purchase" and selection.asset_account_id == identifier
        }
        if prior is not None
        else {}
    )
    dialog = QDialog(parent)
    install_form_styles(dialog)
    dialog.setWindowTitle("Edit asset for review set" if prior is not None else "New asset for review set")
    dialog.resize(580, 450)
    layout = QVBoxLayout(dialog)
    note = QLabel(
        "Name the item or holding receiving this purchase. It is created only when you confirm "
        "the review set. Purchase cost does not establish its current value or earlier history."
    )
    note.setWordWrap(True)
    layout.addWidget(note)
    name = QLineEdit(dialog)
    name.setMaxLength(200)
    name.setAccessibleName("New asset nickname")
    name.setPlaceholderText("For example, Gold watch or Gold holdings")
    if prior is not None:
        name.setText(prior.name)
    layout.addWidget(name)
    value = AssetValueForm(dialog)
    if prior is not None and prior.valuation is not None:
        value.load(prior.valuation)
    layout.addWidget(value)
    status = QLabel(dialog)
    status.setWordWrap(True)
    layout.addWidget(status)
    if affected:
        impact = QLabel(
            f"Updating this draft replaces its name and estimate on all {len(affected)} already-staged "
            "purchases for this asset, including any hidden by filters. No transactions are added.",
            dialog,
        )
        impact.setWordWrap(True)
        layout.addWidget(impact)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel, dialog)
    use = buttons.addButton(
        f"Update draft and {len(affected)} staged purchases" if affected else "Use in review set",
        QDialogButtonBox.AcceptRole,
    )
    result = []

    def update():
        try:
            if not name.text().strip():
                raise ValueError("Enter an asset nickname.")
            value.proposal()
        except ValueError as error:
            use.setEnabled(False)
            status.setText(str(error))
        else:
            use.setEnabled(True)
            status.setText(
                "Value remains unknown." if not value.isChecked() else "Independent estimate ready for review."
            )
        set_field_state(name, "ready" if name.text().strip() else "required")
        value.update_cues()
        set_field_state(use, "ready" if use.isEnabled() else "neutral")

    def accept():
        result.append(AssetDraft(name.text().strip(), value.proposal()))
        dialog.accept()

    for field in (name, value.amount, value.rate, value.reason):
        field.textChanged.connect(update)
    value.value_date.dateChanged.connect(update)
    value.toggled.connect(update)
    use.clicked.connect(accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    update()
    if exec_disposable(dialog) != QDialog.Accepted:
        return None
    identifier = identifier if prior is not None else "tangible:" + uuid4().hex
    drafts[identifier] = result[0]
    for key, selection in affected.items():
        staged[key] = replace(selection, new_asset_name=result[0].name, new_asset_valuation=result[0].valuation)
    return identifier
