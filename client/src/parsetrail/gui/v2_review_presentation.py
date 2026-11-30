"""GUI-owned asynchronous presentation metadata and scoped publication."""

import weakref
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal
from shiboken6 import isValid

from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.core.v2_profile_service import ProfileCommitUncertain
from parsetrail.core.v2_review_presentation import ReviewPresentationPatch, canonical_layout
from parsetrail.gui.v2_gui_lifetime import clear_exception_tracebacks
from parsetrail.gui.v2_profile_jobs import ProfileJobs

_CONTROLLERS = weakref.WeakSet()


def publish_presentation(profile, snapshot):
    """Publish committed data on the GUI thread, without financial invalidation."""
    app = QCoreApplication.instance()
    if app is not None and QThread.currentThread() != app.thread():
        raise RuntimeError("presentation_publication_requires_gui_thread")
    profile = Path(profile).resolve()
    for controller in tuple(_CONTROLLERS):
        if (
            isValid(controller)
            and not controller._closed
            and controller.profile == profile
            and controller.snapshot is not None
        ):
            controller._accept(snapshot)


def _merge(prior, latest):
    if prior is None:
        return latest
    if latest is None:
        return prior
    layouts = {layout.family: layout for layout in prior.layouts}
    layouts.update((layout.family, layout) for layout in latest.layouts)
    colors = {color.kind_id: color for color in prior.kind_colors}
    colors.update((color.kind_id, color) for color in latest.kind_colors)
    return ReviewPresentationPatch(
        layouts=tuple(layouts.values()),
        show_kind_names=latest.show_kind_names if latest.show_kind_names is not None else prior.show_kind_names,
        kind_colors=tuple(colors.values()),
    )


def _matches(snapshot, patch):
    colors = {color.kind_id: color.color for color in snapshot.kind_colors}
    return (
        all(canonical_layout(snapshot.layout(layout.family)) == canonical_layout(layout) for layout in patch.layouts)
        and (patch.show_kind_names is None or snapshot.show_kind_names == patch.show_kind_names)
        and all(
            colors.get(color.kind_id) == (color.color.upper() if color.color else None) for color in patch.kind_colors
        )
    )


class ReviewPresentationController(QObject):
    snapshot_changed = Signal(object)
    failed = Signal(str)
    saved = Signal(object)
    discarded = Signal()

    def __init__(self, parent, profile, *, preferences_path=None):
        super().__init__(parent)
        self.profile = Path(profile).resolve()
        self.snapshot = None
        self.last_error = ""
        self._closed = False
        self._pending_patch = self._saving_patch = self._uncertain_patch = None
        self._retry = self._blocked = False
        self._profile_replaced = False
        self.jobs = ProfileJobs(self, self.profile, preferences_path=preferences_path)
        self.jobs.completed.connect(self._completed)
        self.jobs.failed.connect(self._failed)
        _CONTROLLERS.add(self)
        self.reload()

    def _notice(self, message):
        self.last_error = message
        self.failed.emit(message)

    def reload(self):
        if not self._closed and not self.jobs.writing:
            self.jobs.submit("read", StoreCommand("review_presentation_snapshot"))

    def _accept(self, snapshot):
        if self.snapshot is not None and self.snapshot.profile_id != snapshot.profile_id:
            self._blocked = True
            self._profile_replaced = True
            self._notice("This profile was replaced. Reopen the review before changing display settings.")
            return False
        if self.snapshot is not None and self.snapshot.revision > snapshot.revision:
            return True  # A newer publication already supplies the usable basis.
        if self.snapshot != snapshot:
            self.snapshot = snapshot
            self.snapshot_changed.emit(snapshot)
        return True

    def save_patch(self, patch):
        if self._profile_replaced:
            self._notice("This profile was replaced. Reopen the review before changing display settings.")
            return
        self._pending_patch = _merge(self._pending_patch, patch)
        # An explicit Apply starts a new attempt after a refusal. Uncertain
        # writes first require the read already requested below to reconcile.
        if self._uncertain_patch is None:
            self._blocked = False
            self._retry = False
        self._flush()

    def _flush(self):
        if self._closed or self._blocked or self.jobs.pending or self._pending_patch is None:
            return
        if self.snapshot is None:
            self.reload()
            return
        patch, self._pending_patch = self._pending_patch, None
        self._saving_patch = patch
        self.jobs.submit(
            "save",
            StoreCommand("patch_review_presentation", (patch,), {"expected_basis_sha256": self.snapshot.basis_sha256}),
            write=True,
        )

    def _completed(self, key, snapshot):
        if key == "save":
            outcome = getattr(self.jobs, "last_outcome", None)
            if outcome is not None and (not outcome.committed or not outcome.current):
                self._uncertain_patch, self._saving_patch = self._saving_patch, None
                self._blocked = True
                self._notice(
                    "Display settings need reconciliation with the current profile. Reloading current settings…"
                )
                self.reload()
                return
            self._saving_patch = None
            self._retry = False
            if (
                outcome is not None
                and outcome.committed
                and outcome.current
                and outcome.presentation_change is not None
            ):
                from parsetrail.gui.v2_document_browser import record_presentation_change

                record_presentation_change(self.profile, outcome.presentation_change, token=outcome.token)
            publish_presentation(self.profile, snapshot)
            self.last_error = ""
            self.saved.emit(snapshot)
        else:
            if not self._accept(snapshot):
                return
            if self._uncertain_patch is not None:
                uncertain, self._uncertain_patch = self._uncertain_patch, None
                if _matches(snapshot, uncertain):
                    self._blocked = False
                    self.last_error = ""
                    self.saved.emit(snapshot)
                else:
                    self._pending_patch = _merge(uncertain, self._pending_patch)
                    self._notice(
                        "The display save could not be confirmed. Saved settings were reloaded; review and Apply again, or discard the unsaved display choices."
                    )
        self._flush()

    def _failed(self, key, error):
        message = str(error)
        clear_exception_tracebacks(error)
        if key == "save" and isinstance(error, ProfileCommitUncertain):
            self._uncertain_patch, self._saving_patch = self._saving_patch, None
            self._blocked = True
            self._notice("Display settings may have been saved. Reloading current settings to confirm the outcome…")
            self.reload()
            return
        if key == "save":
            self._pending_patch = _merge(self._saving_patch, self._pending_patch)
            self._saving_patch = None
            if "stale" in message.casefold() and not self._retry:
                self._retry = True
                self.reload()
                return
        # Preserve intent, but never loop on a refused read or second stale save.
        self._blocked = True
        self._notice(f"Display settings need attention: {message}. Review and Apply again to retry.")

    def discard_pending(self):
        """Explicitly discard only refused optional intent, never an uncertain save."""
        if self.jobs.writing or self._uncertain_patch is not None or not self._blocked:
            return False
        if self.jobs.pending:
            self.jobs.cancel_reads()
        self._pending_patch = None
        self._saving_patch = None
        self._blocked = self._profile_replaced
        self._retry = False
        self.last_error = ""
        self.discarded.emit()
        return True

    @property
    def pending(self):
        return self.jobs.pending or self._pending_patch is not None or self._uncertain_patch is not None

    @property
    def blocked(self):
        return self._blocked

    @property
    def has_pending_intent(self):
        return self._pending_patch is not None or self._uncertain_patch is not None

    @property
    def can_discard_pending(self):
        return self._blocked and self._uncertain_patch is None and not self.jobs.writing

    def shutdown(self):
        return self.close()

    def close(self):
        if self._pending_patch is not None:
            self._flush()
        if self.jobs.writing or self._pending_patch is not None or self._uncertain_patch is not None:
            return False
        if not self.jobs.close():
            return False
        self._closed = True
        return True
