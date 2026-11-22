"""Public original panes retain drafts and release bytes across queue transitions."""

import gc

import pytest
from parsetrail.core.v2_format_recognition import recognize_catalog_source
from parsetrail.core.v2_import_accounts import build_import_account_review
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_batch_import import ImportAccountReviewRequest
from parsetrail.gui.v2_document_viewer import QPdfView, V2DocumentView
from parsetrail.gui.v2_import_account_review import V2ImportAccountReview
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, activate, choose_combo, enter_text
from .test_v2_occu_batch_import import occu_workspace


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_embedded_original_no_focus_steal_group_drafts_and_batch_reset(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace, paths = occu_workspace(tmp_path)
    catalog = workspace.catalog_cache.load_current()
    requests = []
    with V2ProfileStore.open(workspace.profile_path) as store:
        for i, path in enumerate(paths):
            recognition = recognize_catalog_source(path.read_bytes(), catalog=catalog, suffix=".pdf")
            review = build_import_account_review(store, recognition, catalog)
            requests.append(ImportAccountReviewRequest(path, review, i + 1, 2))
    view = V2ImportAccountReview(workspace.institutions())
    qtbot.addWidget(view)
    view.resize(*size)
    view.present(requests[0])
    activate(qtbot, view)
    choose_combo(qtbot, view.account_choice, "__create_new_account__")
    enter_text(qtbot, view.name, "Public savings nickname")
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    if size[0] < 1180:
        assert not view.original_pane.isVisible() and view.pages.isVisible()
        artifacts.capture(f"account-form-first-{size[0]}", view)
        qtbot.mouseClick(view.original_button, Qt.LeftButton)
        assert not view.pages.isVisible()
    qtbot.waitUntil(lambda: view._original_open is not None and not view._original_open.pending)
    content = view._original_open.viewer
    assert isinstance(content, V2DocumentView) and content.ready
    assert content.pdf_view.pageMode() == QPdfView.PageMode.MultiPage
    assert content.pdf_view.pageSpacing() > 0
    if size[0] >= 1180:
        assert view.name.hasFocus()
    assert view.width() == size[0] and view.height() == size[1]
    artifacts.capture(f"original-pane-{size[0]}", view)
    qtbot.mouseClick(view.hide_original_button, Qt.LeftButton)
    assert view.pages.isVisible() and view.name.text() == "Public savings nickname"
    view.groups.setCurrentCell(1, 0)
    choose_combo(qtbot, view.account_choice, "__create_new_account__")
    enter_text(qtbot, view.name, "Public checking nickname")
    view.groups.setCurrentCell(0, 0)
    assert view.name.text() == "Public savings nickname"
    assert view._original_open.viewer is content
    view.wait_for_next(2, 2, paths[1])
    assert not view.original_pane.isVisible()
    assert content._saved is None and content.pdf_document.pageCount() == 0
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(content)
    gc.collect()
    view.present(requests[1])
    assert not view.original_pane.isVisible() and view._original_open is None
    assert view.account_choice.choice() is None
    view.finish_queue()


def test_continuous_pdf_scroll_updates_page_counter_without_jump_feedback(qtbot, qapp, monkeypatch):
    from .test_v2_document_viewer import saved_original

    requests = []
    go_to_page = V2DocumentView._go_to_page

    def track_jump(view, page):
        requests.append(page)
        return go_to_page(view, page)

    monkeypatch.setattr(V2DocumentView, "_go_to_page", track_jump)
    view = V2DocumentView(saved_original(), embedded=True)
    qtbot.addWidget(view)
    view.resize(650, 650)
    view.show()
    qtbot.waitUntil(lambda: view.ready)
    scroll = view.pdf_view.verticalScrollBar()
    assert scroll.maximum() > 0
    requests.clear()
    scroll.setValue(scroll.maximum())
    qtbot.waitUntil(lambda: view.page.value() == 2)
    qapp.processEvents()
    assert not requests and scroll.value() == scroll.maximum()
    view.page.setValue(1)
    assert view.pdf_view.pageNavigator().currentPage() == 0
    view.close()


def test_embedded_password_and_read_failure_never_steal_draft_focus_or_open_modal(qtbot, tmp_path, monkeypatch):
    import hashlib

    from parsetrail.gui import v2_original_document as original
    from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox, QVBoxLayout, QWidget

    from .test_v2_document_viewer import synthetic_pdf

    host = QDialog()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    nickname = QLineEdit("Public draft")
    layout.addWidget(nickname)
    target = QWidget()
    QVBoxLayout(target)
    layout.addWidget(target)
    host.show()
    activate(qtbot, host)
    nickname.setFocus()
    source = synthetic_pdf(password="public-password")
    path = tmp_path / "public-password.pdf"
    path.write_bytes(source)
    operation = original.open_selected_original(path, hashlib.sha256(source).hexdigest(), host, embedded_target=target)
    qtbot.waitUntil(lambda: operation.viewer is not None and operation.viewer.needs_password)
    assert nickname.hasFocus() and nickname.text() == "Public draft"
    content = operation.viewer
    content.password.setText("public-password")
    content.unlock.click()
    qtbot.waitUntil(lambda: not operation.pending)
    assert content.ready
    operation.cancel()
    assert content._saved is None
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args: pytest.fail("Embedded error opened a modal"))
    failed = original.open_selected_original(path, "0" * 64, host, embedded_target=target)
    qtbot.waitUntil(lambda: not failed.pending)
    assert failed.viewer is None and "changed" in failed.status


def test_original_preference_off_prevents_automatic_loading(qtbot, tmp_path):
    from dataclasses import replace

    from .test_v2_import_account_review_queue_states import requests

    first, _ = requests(tmp_path)
    first.review = replace(first.review, show_original_for_new_accounts=False)
    view = V2ImportAccountReview()
    qtbot.addWidget(view)
    view.present(first)
    choose_combo(qtbot, view.account_choice, "__create_new_account__")
    assert view._original_open is None and not view.original_pane.isVisible()
    emitted = []
    view.show_original_preference_changed.connect(emitted.append)
    view.show_original_for_new_accounts.setChecked(True)
    assert emitted == [True]
    qtbot.waitUntil(lambda: view._original_open is not None and not view._original_open.pending)
    view.finish_queue()
