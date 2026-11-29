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
from PySide6.QtWidgets import QAbstractItemView
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, activate, choose_combo, enter_text
from .test_v2_import_account_review import assert_task_focus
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
    assert view.original_pane.isVisible() and view.pages.isVisible()
    assert view._original_open is not None  # No account choice is required to inspect the source.
    choose_combo(qtbot, view.account_choice, "__create_new_account__")
    enter_text(qtbot, view.name, "Public savings nickname")
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    assert view.content_splitter.orientation() == (Qt.Vertical if size[0] < 1180 else Qt.Horizontal)
    qtbot.waitUntil(lambda: view._original_open is not None and not view._original_open.pending)
    content = view._original_open.viewer
    assert isinstance(content, V2DocumentView) and content.ready
    assert content.pdf_view.pageMode() == QPdfView.PageMode.MultiPage
    assert content.pdf_view.pageSpacing() > 0
    assert_task_focus(qtbot, view, view.name)
    assert view.width() == size[0] and view.height() == size[1]
    qtbot.wait(150)  # Native PDF rasterization follows the document Ready signal.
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
    assert view.original_pane.isVisible() and view._original_open is not None
    assert view._original_open.viewer is not content
    assert view.account_choice.choice() is None
    view.finish_queue()


def test_resize_keeps_account_form_and_preserves_splitter_drafts(qtbot, tmp_path):
    from .test_v2_import_account_review_queue_states import requests

    first, _ = requests(tmp_path)
    view = V2ImportAccountReview()
    qtbot.addWidget(view)
    view.present(first)
    choose_combo(qtbot, view.account_choice, "__create_new_account__")
    enter_text(qtbot, view.name, "Resize retained nickname")
    view.content_splitter.setSizes([600, 450])
    view._splitter_moved()
    horizontal = view._split_ratios[Qt.Horizontal]
    view.resize(1050, 700)
    qtbot.waitUntil(lambda: view.content_splitter.orientation() == Qt.Vertical)
    assert view.pages.isVisible() and view.editor.isVisible() and view.original_pane.isVisible()
    assert (
        view.cancel_button.isVisible()
        and view.cancel_button.mapTo(view, view.cancel_button.rect().bottomRight()).y() < view.height()
    )
    view.resize(1280, 800)
    qtbot.waitUntil(lambda: view.content_splitter.orientation() == Qt.Horizontal)
    assert view._split_ratios[Qt.Horizontal] == horizontal
    view.groups.setCurrentCell(1, 0)
    view.groups.setCurrentCell(0, 0)
    assert view.name.text() == "Resize retained nickname"
    assert view._split_ratios[Qt.Horizontal] == horizontal
    view.finish_queue()


def test_original_stays_open_for_existing_account_and_explicit_hide_survives_group_change(qtbot, tmp_path):
    from .test_v2_import_account_review_queue_states import account, requests

    first, _ = requests(tmp_path)
    view = V2ImportAccountReview()
    qtbot.addWidget(view)
    view.present(first)
    operation = view._original_open
    assert operation is not None and view.original_pane.isVisible()
    choose_combo(qtbot, view.account_choice, account().id)
    assert view._original_open is operation and view.original_pane.isVisible()
    qtbot.mouseClick(view.hide_original_button, Qt.LeftButton)
    view.groups.setCurrentCell(1, 0)
    assert not view.original_pane.isVisible() and view.pages.isVisible()
    qtbot.mouseClick(view.original_button, Qt.LeftButton)
    assert view.original_pane.isVisible() and view.pages.isVisible()
    view.finish_queue()


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_both_steps_keep_original_and_unclipped_account_context(qtbot, qapp, tmp_path, journey_artifacts, size):
    from PySide6.QtCore import QPoint, QRect

    from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

    workspace, paths = occu_workspace(tmp_path)
    paths[0].write_bytes(
        pdf_document(
            (
                text_page(
                    "Oregon Community Credit Union MemberNumber",
                    "FROM 01/01/26",
                    "TO 01/31/26",
                    "XXXXXX1234 - PRIMARY SAVINGS .",
                    "Previous Balance.................... $100.00",
                    "Ending Balance...................... $110.00",
                    "01/05 # Deposit $10.00 $110.00",
                    "XXXXXX5678 - REMARKABLE CHECKING .",
                    "Previous Balance.................... $200.00",
                    "Ending Balance...................... $195.00",
                    "01/10 # Payment ($5.00) $195.00",
                ),
                text_page("Public supporting page", "This page belongs to the same original."),
            )
        )
    )
    catalog = workspace.catalog_cache.load_current()
    with V2ProfileStore.open(workspace.profile_path) as store:
        recognition = recognize_catalog_source(paths[0].read_bytes(), catalog=catalog, suffix=".pdf")
        review = build_import_account_review(store, recognition, catalog)
    view = V2ImportAccountReview(workspace.institutions())
    qtbot.addWidget(view)
    view.resize(*size)
    view.present(ImportAccountReviewRequest(paths[0], review, 1, 1))
    activate(qtbot, view)
    qtbot.waitUntil(lambda: view._original_open is not None and not view._original_open.pending)
    content = view._original_open.viewer
    for row, nickname in enumerate(("Public savings", "Public checking")):
        view.groups.setCurrentCell(row, 0)
        choose_combo(qtbot, view.account_choice, "__create_new_account__")
        enter_text(qtbot, view.name, nickname)
        assert view.product.currentData() is not None
    qtbot.waitUntil(
        lambda: view.detected.height() >= view.detected.fontMetrics().height() and view.product.height() >= 20
    )
    qtbot.waitUntil(
        lambda: view.editor.rect().contains(QRect(view.detected.mapTo(view.editor, QPoint()), view.detected.size()))
    )
    view.accounts_scroll.ensureWidgetVisible(view.detected, 0, 4)
    viewport = view.accounts_scroll.viewport()
    qtbot.waitUntil(
        lambda: viewport.rect().contains(QRect(view.detected.mapTo(viewport, QPoint()), view.detected.size()))
    )
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture(f"unclipped-account-context-{size[0]}", view)
    content.find_text.setText("Balance")
    assert view.next_button.isEnabled()
    qtbot.mouseClick(view.next_button, Qt.LeftButton)
    assert view.pages.currentIndex() == 1 and view.original_pane.isVisible()
    assert view._original_open.viewer is content and content.find_text.text() == "Balance"
    assert_task_focus(qtbot, view, view.import_button)
    assert view.import_button.isEnabled()
    assert "automation" in view.scope.text()
    assert (
        view.preview.rows.model().rowCount() > 0
        and view.preview.rows.editTriggers() == QAbstractItemView.NoEditTriggers
    )
    view.preview.scroll.ensureWidgetVisible(view.preview.rows)
    qtbot.wait(150)
    artifacts.capture(f"review-and-original-{size[0]}", view)
    assert content.pdf_document.pageCount() == 2
    qtbot.waitUntil(lambda: not content._search_timer.isActive() and content.search_model.count() > 0)
    content.page.setValue(2)
    qtbot.waitUntil(lambda: content.pdf_view.pageNavigator().currentPage() == 1)
    qtbot.mouseClick(view.back_button, Qt.LeftButton)
    assert content.page.value() == 2 and view.original_pane.isVisible()
    qtbot.mouseClick(view.next_button, Qt.LeftButton)
    assert content.page.value() == 2 and view.original_pane.isVisible()
    alternate = (1280, 800) if size[0] < 1180 else (1050, 700)
    view.resize(*alternate)
    qtbot.waitUntil(lambda: not view._split_layout_timer.isActive())
    assert view.original_pane.isVisible() and view.preview.isVisible()
    assert_task_focus(qtbot, view, view.import_button)
    assert view._original_open.viewer is content and content.find_text.text() == "Balance"
    qtbot.mouseClick(view.hide_original_button, Qt.LeftButton)
    qtbot.mouseClick(view.back_button, Qt.LeftButton)
    assert view.name.text() == "Public checking" and not view.original_pane.isVisible()
    qtbot.mouseClick(view.next_button, Qt.LeftButton)
    assert not view.original_pane.isVisible()
    qtbot.mouseClick(view.original_button, Qt.LeftButton)
    assert view.original_pane.isVisible() and view._original_open.viewer is content
    view.finish_queue()


def test_geometry_maximize_and_splitter_state_survive_new_dialog(qtbot, tmp_path):
    state = tmp_path / "presentation.json"
    view = V2ImportAccountReview(presentation_path=state)
    qtbot.addWidget(view)
    view.resize(1100, 740)
    view.show()
    qtbot.waitUntil(view.isVisible)
    view._split_ratios = {Qt.Horizontal: 6200, Qt.Vertical: 5700}
    view.showMaximized()
    qtbot.waitUntil(view.isMaximized)
    view.finish_queue()
    restored = V2ImportAccountReview(presentation_path=state)
    qtbot.addWidget(restored)
    restored.show()
    qtbot.waitUntil(restored.isMaximized)
    assert restored._split_ratios == {Qt.Horizontal: 6200, Qt.Vertical: 5700}
    restored.showNormal()
    qtbot.waitUntil(lambda: not restored.isMaximized())
    available = restored.screen().availableGeometry()
    assert restored.width() == min(1100, available.width())
    assert restored.height() == min(740, available.height())
    restored.finish_queue()


def test_offscreen_or_invalid_presentation_restores_within_current_screen(qtbot, tmp_path):
    import json

    state = tmp_path / "presentation.json"
    state.write_text(
        json.dumps({"normal": [90000, 90000, 20000, 20000], "maximized": False, "horizontal": 4500, "vertical": 5200})
    )
    view = V2ImportAccountReview(presentation_path=state)
    qtbot.addWidget(view)
    assert view.screen().availableGeometry().contains(view.geometry())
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
