"""Native source-review presentation follows explicit defects and saved choices."""

from dataclasses import replace

import pytest
from parsetrail.core.format_recognition import candidate_from_evidence
from parsetrail.core.import_accounts import automatic_import_plan
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.source_evidence import SourceDisposition
from parsetrail.gui.batch_import import ImportAccountReviewRequest
from parsetrail.gui.import_account_review import ImportAccountReview
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts
from .test_import_automation import known_pdf as _known_pdf_fixture
from .test_import_automation import review_for

known_pdf = _known_pdf_fixture


def annotated_review(workspace, source, code):
    review = review_for(workspace, source)
    catalog = workspace.catalog_cache.load_current()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        evidence = store.load_import(store.source_ids()[0]).evidence
    # Only the public source-role fixture is modified. No source or store write.
    evidence = evidence.model_copy(
        update={
            "source_sha256": review.recognition.source_sha256,
            "payload": evidence.payload.model_copy(
                update={
                    "dispositions": (
                        *evidence.payload.dispositions,
                        SourceDisposition(
                            code=code,
                            location=evidence.payload.accounts[0].rows[0].fragments[0].location,
                            raw_values=("Public source fixture $3.00",),
                        ),
                    ),
                }
            ),
        }
    )
    definition = next(item for item in catalog.definitions if item.identity.parser_id == evidence.parser_id)
    candidate = candidate_from_evidence(definition, evidence, catalog)
    return replace(review, recognition=replace(review.recognition, candidates=(candidate,)))


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)], ids=["1050x700", "1280x800"])
@pytest.mark.parametrize("defect", [False, True], ids=["information", "explicit-defect"])
def test_explicit_always_shows_information_and_default_only_interrupts_for_defect(
    qtbot,
    qapp,
    known_pdf,
    journey_artifacts,
    size,
    defect,
):
    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    assert workspace.preferences().import_preview_mode == "when_needed"
    code = "source_total_mismatch" if defect else "unclassified_monetary_line"
    review = annotated_review(workspace, source, code)
    assert (automatic_import_plan(review) is None) is defect
    if not defect:
        # The user can still explicitly ask to inspect every import.
        workspace.set_import_preview_mode("always")
        review = replace(review, import_preview_mode=workspace.preferences().import_preview_mode)
        assert automatic_import_plan(review) is None
    before = workspace.profile_path.read_bytes()
    request = ImportAccountReviewRequest(source, review, 1, 1)
    # This disposable top-level is owned here and explicitly deleted on the GUI
    # thread; do not also register pytest-qt's later close/delete owner.
    view = ImportAccountReview(review.institutions)
    try:
        view.present(request)
        view.resize(*size)
        qtbot.waitUntil(lambda: view.pages.currentIndex() == 1 and view.import_button.isEnabled())
        assert view.preview_mode.currentData() == ("when_needed" if defect else "always")
        notice = view.preview.attention_notice.text()
        assert ("Requires review:" in notice) is defect
        assert "Informational:" in notice
        if defect:
            assert "disagrees with extracted activity" in notice
            assert "Preview required:" in view.status.text()
        qtbot.mouseClick(view.preview.details_toggle, Qt.LeftButton)
        assert code in view.preview.details.toPlainText()
        JourneyArtifacts(journey_artifacts, qapp, size).capture("source-review-policy", view)
        assert not request.decided.is_set()
        assert workspace.profile_path.read_bytes() == before
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        view.finish_queue()
        view.close()
        view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qtbot.waitUntil(lambda: not isValid(view))
