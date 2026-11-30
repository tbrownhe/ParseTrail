"""Readable document labels and isolated background inventory reads."""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot

from parsetrail.core.v2_institutions import Institution, institution_label
from parsetrail.core.v2_profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.v2_profile_service import ProfileCommandCancelled
from parsetrail.core.v2_profile_store import DocumentSummary
from parsetrail.gui.v2_gui_lifetime import clear_exception_tracebacks
from parsetrail.gui.v2_profile_jobs import ProfileJobs, finish_profile_jobs

_INVENTORY_READERS: set[DocumentInventoryWorker] = set()
_PRESENTATION_HINTS = OrderedDict()


def _raw_profile_revision(profile: Path) -> tuple:
    result = []
    for path in (profile, profile.with_name(profile.name + "-wal")):
        try:
            info = path.stat()
            result.append((info.st_size, info.st_mtime_ns, info.st_ino))
        except OSError:
            result.append(None)
    return tuple(result)


def profile_revision(profile: Path) -> tuple:
    """Financial-view freshness hint; cached presentation never grants authority."""
    revision = _raw_profile_revision(profile)
    try:
        entry = _PRESENTATION_HINTS.get(profile.resolve())
    except OSError:
        entry = None
    return entry[3] if entry is not None and entry[2] == revision else revision


def record_presentation_change(profile: Path, change, *, token) -> bool:
    """Normalize only a current, committed actor's verified display-only change.

    Callers must check the outcome's committed/current flags. The actor supplies
    a contiguous presentation-only interval, including out-of-order GUI delivery.
    Any unrecognized later file change retains its ordinary refresh behavior.
    This affects presentation hints only; store admission and tokens are unchanged.
    """
    from parsetrail.core.v2_profile_service import ProfileToken

    if type(token) is not ProfileToken or type(change) is not tuple or len(change) != 2:
        return False
    before, after = change
    for hint in (before, after):
        if type(hint) is not tuple or len(hint) != 2 or hint[0] is None:
            return False
        for item in hint:
            if item is not None and (
                type(item) is not tuple or len(item) != 3 or any(type(value) is not int for value in item)
            ):
                return False
    if before[0][2] != token.file_instance[1] or after[0][2] != token.file_instance[1]:
        return False
    try:
        profile = profile.resolve()
        info = profile.stat()
        if (info.st_dev, info.st_ino) != token.file_instance or _raw_profile_revision(profile) != after:
            return False
    except OSError:
        return False
    previous = _PRESENTATION_HINTS.get(profile)
    canonical = (
        previous[3]
        if previous is not None and previous[0] == token and before in (previous[1], previous[2])
        else before
    )
    _PRESENTATION_HINTS[profile] = token, before, after, canonical
    _PRESENTATION_HINTS.move_to_end(profile)
    while len(_PRESENTATION_HINTS) > 64:
        _PRESENTATION_HINTS.popitem(last=False)
    return True


def _finish_inventory_readers() -> None:
    finish_profile_jobs()
    for reader in tuple(_INVENTORY_READERS):
        reader._release()


class DocumentInventoryWorker(QObject):
    """GUI delivery adapter; the shared service owns the read connection."""

    finished = Signal()

    def __init__(self, profile: Path, generation: int, parent=None, *, preferences_path=None):
        # Registry retention owns this adapter through GUI-thread delivery even
        # when its requesting view has already been destroyed.
        super().__init__()
        self.profile = Path(profile)
        self.generation = generation
        self.result: tuple[DocumentSummary, ...] = ()
        self.accounts = ()
        self.revision = profile_revision(profile)
        self.error: Exception | None = None
        self._released = False
        self._cancel_requested = self._delivered = False
        self.jobs = None
        current = parent
        while preferences_path is None and current is not None:
            workspace = getattr(current, "workspace", None)
            preferences_path = getattr(workspace, "preferences_path", None)
            current = current.parent()
        self.preferences_path = preferences_path

    def start(self) -> None:
        _INVENTORY_READERS.add(self)
        self.finished.connect(self._release, Qt.QueuedConnection)
        QTimer.singleShot(0, self, self._start)

    @Slot()
    def _start(self):
        if self._released:
            return
        if self._cancel_requested:
            self._failed("inventory", ProfileCommandCancelled("inventory_cancelled"))
            return
        try:
            self.jobs = ProfileJobs(self, self.profile, preferences_path=self.preferences_path)
            self.jobs.completed.connect(self._completed)
            self.jobs.failed.connect(self._failed)
            self.jobs.busy_changed.connect(self._busy_changed)
            self.revision = profile_revision(self.profile)
            self.jobs.submit(
                "inventory",
                CompoundCommand(
                    "read_set",
                    args=(
                        StoreCommand("document_summaries"),
                        StoreCommand("active_financial_accounts"),
                    ),
                ),
            )
        except Exception as exc:
            self._failed("inventory", exc)

    def requestInterruption(self):
        self._cancel_requested = True
        if self.jobs is not None:
            self.jobs.cancel_reads()
            if not self.jobs.pending:
                self._busy_changed(False)
        return True

    @Slot(bool)
    def _busy_changed(self, busy):
        if self._cancel_requested and not busy and not self._delivered:
            self._failed("inventory", ProfileCommandCancelled("inventory_cancelled"))

    @Slot(object, object)
    def _completed(self, _key, result):
        self._delivered = True
        self.result, self.accounts = result
        self.finished.emit()

    @Slot(object, object)
    def _failed(self, _key, error):
        if self._delivered:
            return
        self._delivered = True
        clear_exception_tracebacks(error)
        self.error = error
        self.finished.emit()

    @Slot()
    def _release(self) -> None:
        if self._released:
            return
        self._released = True
        if self.jobs is not None:
            self.jobs.close()
        clear_exception_tracebacks(self.error)
        self.result, self.accounts, self.error = (), (), None
        _INVENTORY_READERS.discard(self)
        self.deleteLater()


def document_title(summary: DocumentSummary, institutions: tuple[Institution, ...] = ()) -> str:
    names = summary.bound_account_names or summary.source_accounts
    account = ", ".join(names[:2])
    if len(names) > 2:
        account += f" +{len(names) - 2} more"
    if summary.institution_key:
        family = institution_label(summary.institution_key, institutions)
    else:
        families = (
            ("pdf_citicc_", "Citi card document"),
            ("pdf_capitaloneauto_", "Capital One Auto document"),
            ("pdf_fidelity401k_", "Fidelity retirement document"),
            ("pdf_fidelityhsa_", "Fidelity HSA document"),
            ("pdf_lendingclub", "LendingClub document"),
            ("pdf_occubank_", "OCCU bank document"),
            ("pdf_occucc_", "OCCU card document"),
            ("pdf_transamerica_", "Transamerica document"),
            ("pdf_usbankrei", "U.S. Bank card document"),
            ("pdf_vanguard_", "Vanguard document"),
            ("pdf_wfbankper_", "Wells Fargo bank document"),
            ("pdf_wfloanper_", "Wells Fargo loan document"),
            ("pdf_yamahafin_", "Yamaha financing document"),
            ("synchrony_", "Synchrony card document"),
            ("chase_card_", "Chase card document"),
            ("hsa_cash_", "HSA cash document"),
        )
        family = next((label for prefix, label in families if summary.parser_id.startswith(prefix)), None)
        if family is None:
            family = summary.parser_id.replace("_", " ").replace("-", " ")
            family = family.removesuffix(" definition").removesuffix(" pilot")
    return f"{account} · {family}" if account else family


def document_period(summary: DocumentSummary) -> str:
    kind = "Statement period" if summary.document_kind == "statement" else "Activity dates"
    start, end = summary.start, summary.end
    if start is None and end is None:
        return f"{kind} unknown"

    def endpoint(value, provenance):
        text = value.isoformat() if value else "unknown"
        if value and provenance in {"assumed", "derived"}:
            text += " (estimated)" if provenance == "assumed" else " (derived)"
        return text

    dates = f"{endpoint(start, summary.start_provenance)} – {endpoint(end, summary.end_provenance)}"
    return f"{kind}: {dates}"


def document_status(summary: DocumentSummary) -> str:
    if summary.unassigned_source_accounts:
        return f"{summary.unassigned_source_accounts} document account(s) need confirmation"
    if summary.unassigned_activity_rows:
        return f"{summary.unassigned_activity_rows} activity row(s) need an account"
    if summary.pending_loan_setups:
        return "Loan funding date not established"
    if summary.pending_summary_values:
        return (
            "Statement value needs review"
            if summary.pending_summary_values == 1
            else f"{summary.pending_summary_values} statement values need review"
        )
    if summary.reviewed_summary_values:
        return "Statement value recorded · summary review complete"
    if summary.pending_activity_rows:
        return f"{summary.pending_activity_rows} unallocated source row(s) · may include repeats"
    return "No activity pending · source checks are separate"


def document_account_association(summary: DocumentSummary) -> str:
    """Explain confirmed source/file/row decisions independently of allocation."""
    names = ", ".join(summary.bound_account_names)
    assigned = summary.assigned_row_count
    if summary.association_kind == "file":
        return f"Whole document assigned to {names} · {summary.row_count} rows"
    if summary.association_kind == "rows":
        if summary.association_complete:
            return (
                f"All {summary.row_count} rows assigned individually to {names}"
                if len(summary.associated_account_ids) == 1
                else f"All {summary.row_count} rows assigned across {len(summary.associated_account_ids)} accounts: {names}"
            )
        return (
            f"{assigned}/{summary.row_count} rows assigned · {summary.row_count - assigned} still need an account"
            + (f" · {names}" if names else "")
        )
    if summary.association_kind in {"source", "mixed"}:
        return f"Confirmed account associations: {names}" + (
            " · some account assignments still need review" if not summary.association_complete else ""
        )
    return (
        "No activity rows; account not established"
        if not summary.row_count
        else f"No row accounts assigned · {summary.row_count} rows need an account"
    )
