"""Local asset destination proposals; only a confirmed service set creates assets."""

from collections import Counter
from uuid import uuid4

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QVBoxLayout

from parsetrail.gui.v2_evidence_preview import _money
from parsetrail.gui.v2_gui_lifetime import exec_disposable

ASSET_PURPOSES = frozenset({"asset_purchase", "asset_purchase_return"})


def asset_labels(snapshot, drafts=None):
    labels = {asset.id: asset.name for asset in getattr(snapshot, "assets", ())}
    labels.update(drafts or {})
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
        return {"asset_account_id": identifier, "new_asset_name": drafts.get(identifier)}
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


def create_asset_draft(parent, drafts):
    """Consume a nickname on the GUI thread, without a persistent mutation."""
    dialog = QDialog(parent)
    dialog.setWindowTitle("New asset for review set")
    dialog.resize(460, 190)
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
    layout.addWidget(name)
    buttons = QDialogButtonBox(QDialogButtonBox.Cancel, dialog)
    use = buttons.addButton("Use in review set", QDialogButtonBox.AcceptRole)
    use.setEnabled(False)
    name.textChanged.connect(lambda text: use.setEnabled(bool(text.strip())))
    result = []

    def accept():
        result.append(name.text().strip())
        dialog.accept()

    use.clicked.connect(accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if exec_disposable(dialog) != QDialog.Accepted:
        return None
    identifier = "tangible:" + uuid4().hex
    drafts[identifier] = result[0]
    return identifier
