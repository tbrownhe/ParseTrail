"""Synthetic projections, overflow, keyboard details and native paint semantics."""

from dataclasses import replace

import pytest
from parsetrail.core.v2_review_presentation import KindColorOverride, ReviewPresentationSnapshot
from parsetrail.core.v2_transaction_tags import TaggedTransaction, TagKind, TagSnapshot, TransactionTag
from parsetrail.gui.v2_tag_badges import (
    TAG_BADGES_ROLE,
    TagBadge,
    TagBadgeDelegate,
    TagBadgeProjection,
    TagBadgeProjector,
    default_kind_color,
    readable_foreground,
)
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QImage, QPainter, QPalette, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableView


def snapshot():
    return TagSnapshot(
        "synthetic",
        (TagKind(1, "Travel", False), TagKind(2, "Project", False)),
        (
            TransactionTag(1, 1, "Shared", False),
            TransactionTag(2, 2, "Shared", False),
            TransactionTag(3, 1, "Long name " * 20, True),
        ),
        (TaggedTransaction(1, "a", (1, 2, 3)), TaggedTransaction(2, "b", (1,)), TaggedTransaction(3, "c", ())),
    )


def test_projection_retains_qualified_duplicates_archives_and_shown_member_coverage():
    projector = TagBadgeProjector(snapshot())
    one = projector.for_rows(("a",))
    assert len(one.badges) == 3
    assert "Travel / Shared" in one.accessible_text and "Project / Shared" in one.accessible_text
    assert "(archived)" in one.accessible_text
    group = projector.for_rows(("a", "b", "a"))
    assert group.shown_members == 2
    assert "Project / Shared (1/2)" in group.accessible_text
    assert "Travel / Shared (2/2)" in group.accessible_text
    assert projector.for_rows(("c",)).accessible_text == "Untagged"
    assert "unknown" in projector.for_rows(("missing",)).accessible_text
    assert TagBadgeProjector(None).for_rows(("a",)).state == "loading"
    assert TagBadgeProjector(None, state="unavailable").for_rows(("a",)).state == "unavailable"


@pytest.mark.usefixtures("journey_artifacts")
def test_whole_chips_reserve_overflow_and_never_elide_names(qapp):
    delegate = TagBadgeDelegate()
    metrics = QFontMetrics(qapp.font())
    projection = TagBadgeProjection(
        (
            TagBadge(1, "Travel", "Short"),
            TagBadge(2, "Project", "Shared"),
            TagBadge(3, "Hobby", "A very long label " * 30),
        )
    )
    narrow = delegate.chip_layout(projection, metrics, 110)
    assert narrow[-1][0].startswith("+")
    assert all(label in ("Short", "Shared", "+1", "+2", "+3") for label, _width, _badge in narrow)
    assert sum(width + 4 for _label, width, _badge in narrow) - 4 <= 110
    assert delegate.chip_layout(projection, metrics, 1)[0][0] == "+3"
    wide = delegate.chip_layout(projection, metrics, 5000)
    assert len(wide) == 3 and all(badge is not None for _label, _width, badge in wide)
    assert "…" not in wide[-1][0]


@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize("high_contrast", [False, True])
def test_badges_preserve_selected_and_staged_cell_background(qapp, journey_artifacts, selected, high_contrast):
    model = QStandardItemModel(1, 1)
    item = QStandardItem("Travel / Shared")
    item.setData(TagBadgeProjection((TagBadge(1, "Travel", "Shared"),)), TAG_BADGES_ROLE)
    staged = QColor("#fff0b3")
    item.setData(QBrush(staged), Qt.BackgroundRole)
    model.setItem(0, 0, item)
    delegate = TagBadgeDelegate(high_contrast=high_contrast)
    option = QStyleOptionViewItem()
    option.font = qapp.font()
    option.fontMetrics = QFontMetrics(option.font)
    option.rect = QRect(0, 0, 350, 32)
    option.state = QStyle.State_Enabled | (QStyle.State_Selected if selected else QStyle.State_None)
    option.palette = QPalette(qapp.palette())
    option.palette.setColor(QPalette.Highlight, QColor("#123456"))
    option.palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    image = QImage(350, 32, QImage.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    delegate.paint(painter, option, model.index(0, 0))
    painter.end()
    baseline = QImage(350, 32, QImage.Format_ARGB32)
    baseline.fill(QColor("white"))
    painter = QPainter(baseline)
    QStyledItemDelegate().paint(painter, option, model.index(0, 0))
    painter.end()
    assert image.pixelColor(340, 16) == baseline.pixelColor(340, 16)
    image.save(str(journey_artifacts / "selected-or-staged-badge.png"))
    if high_contrast:
        assert delegate._label(TagBadge(1, "Travel", "Shared"), TagBadgeProjection()) == "Travel / Shared"


def test_custom_light_and_dark_badges_choose_readable_foreground():
    assert readable_foreground(QColor("#ffffff")) == QColor("#000000")
    assert readable_foreground(QColor("#000000")) == QColor("#ffffff")
    assert default_kind_color(123) == default_kind_color(123)


def test_selected_same_name_badges_keep_kind_hues_and_system_text_contrast(qapp, journey_artifacts):
    projection = TagBadgeProjection((TagBadge(1, "Travel", "Shared"), TagBadge(2, "Project", "Shared")))
    colors = (QColor("#2563EB"), QColor("#C2410C"))
    style = ReviewPresentationSnapshot(
        "synthetic",
        1,
        "basis",
        (),
        False,
        tuple(KindColorOverride(index + 1, color.name().upper()) for index, color in enumerate(colors)),
    )
    model = QStandardItemModel(1, 1)
    item = QStandardItem(projection.accessible_text)
    item.setData(projection, TAG_BADGES_ROLE)
    model.setItem(0, 0, item)
    option = QStyleOptionViewItem()
    option.font = qapp.font()
    option.fontMetrics = QFontMetrics(option.font)
    option.rect = QRect(0, 0, 450, 32)
    option.state = QStyle.State_Enabled | QStyle.State_Selected | QStyle.State_Active
    option.palette = QPalette(qapp.palette())
    option.palette.setColor(QPalette.Base, QColor("white"))
    option.palette.setColor(QPalette.Text, QColor("black"))
    option.palette.setColor(QPalette.Highlight, QColor("#DCEBFA"))
    option.palette.setColor(QPalette.HighlightedText, QColor("white"))
    # Native Windows styles can draw a selection gradient rather than the
    # literal palette color. Preserve their actual outside-chip rendering.
    baseline = QImage(450, 32, QImage.Format_ARGB32)
    baseline.fill(QColor("white"))
    painter = QPainter(baseline)
    QStyledItemDelegate().paint(painter, option, model.index(0, 0))
    painter.end()
    for high_contrast in (False, True):
        delegate = TagBadgeDelegate(style_snapshot=style, high_contrast=high_contrast)
        image = QImage(450, 32, QImage.Format_ARGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        delegate.paint(painter, option, model.index(0, 0))
        painter.end()
        chips = delegate.chip_layout(projection, option.fontMetrics, 442)
        x = 4
        text_images = []
        for (label, width, badge), color in zip(chips, colors, strict=True):
            assert badge is not None
            if high_contrast:
                assert label == badge.qualified_name
            else:
                assert label == "Shared"
            chip_pixels = [image.pixelColor(px, py) for px in range(x + 1, x + width - 1) for py in range(5, 27)]
            assert (color in chip_pixels) is not high_contrast
            assert QColor("black") in chip_pixels and QColor("white") in chip_pixels
            text_images.append(image.copy(x + 7, 5, width - 14, 22))
            x += width + 4
        if not high_contrast:
            # Different cues do not recolor or reduce the same readable label.
            assert text_images[0] == text_images[1]
        assert image.pixelColor(440, 16) == baseline.pixelColor(440, 16)
        image.save(
            str(
                journey_artifacts
                / ("selected-kind-cues-system-contrast.png" if high_contrast else "selected-kind-cues.png")
            )
        )


@pytest.mark.usefixtures("journey_artifacts")
def test_style_snapshot_switches_kind_labels_without_changing_projection():
    projection = TagBadgeProjection((TagBadge(1, "Travel", "Shared"),))
    style = ReviewPresentationSnapshot("synthetic", 1, "basis", (), False, (KindColorOverride(1, "#123456"),))
    delegate = TagBadgeDelegate(style_snapshot=style, high_contrast=False)
    assert delegate._label(projection.badges[0], projection) == "Shared"
    delegate.set_style_snapshot(replace(style, show_kind_names=True))
    assert delegate._label(projection.badges[0], projection) == "Travel / Shared"


def test_mouse_and_keyboard_details_include_all_tags_and_are_disposed(qtbot, monkeypatch, journey_artifacts):
    table = QTableView()
    qtbot.addWidget(table)
    table.setEditTriggers(QTableView.NoEditTriggers)
    model = QStandardItemModel(1, 1, table)
    projection = TagBadgeProjector(snapshot()).for_rows(("a", "b"))
    item = QStandardItem(projection.accessible_text)
    item.setData(projection, TAG_BADGES_ROLE)
    item.setData(projection.accessible_text, Qt.AccessibleTextRole)
    item.setToolTip(projection.accessible_text)
    model.setItem(0, 0, item)
    table.setModel(model)
    delegate = TagBadgeDelegate(table)
    table.setItemDelegateForColumn(0, delegate)
    table.resize(300, 150)
    table.show()
    table.grab().save(str(journey_artifacts / "bounded-group-badges.png"))
    table.setCurrentIndex(model.index(0, 0))
    seen = []

    def inspect(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Project / Shared (1/2)" in text and "Travel / Shared (2/2)" in text
        assert "Long name" in text
        dialog.show()
        dialog.grab().save(str(journey_artifacts / "qualified-tag-details.png"))
        seen.append(dialog)
        return QDialog.Rejected

    monkeypatch.setattr(QDialog, "exec", inspect)
    qtbot.keyClick(table, Qt.Key_Return)
    qtbot.keyClick(table, Qt.Key_Space)
    rect = table.visualRect(model.index(0, 0))
    from PySide6.QtCore import QPoint

    qtbot.mouseClick(table.viewport(), Qt.LeftButton, pos=rect.topLeft() + QPoint(10, rect.height() // 2))
    assert len(seen) == 3
    assert table.indexWidget(model.index(0, 0)) is None
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert all(not isValid(dialog) for dialog in seen)


def test_badge_inspection_preserves_selection_and_modified_inputs_remain_row_selection(
    qtbot, monkeypatch, journey_artifacts
):
    from PySide6.QtCore import QPoint

    table = QTableView()
    qtbot.addWidget(table)
    table.setSelectionMode(QTableView.ExtendedSelection)
    table.setSelectionBehavior(QTableView.SelectRows)
    table.setEditTriggers(QTableView.NoEditTriggers)
    model = QStandardItemModel(3, 1, table)
    for row in range(3):
        item = QStandardItem(f"Transaction {row}")
        item.setData(TagBadgeProjection((TagBadge(1, "Travel", "Short"),)), TAG_BADGES_ROLE)
        model.setItem(row, 0, item)
    table.setModel(model)
    table.setColumnWidth(0, 240)
    table.setItemDelegateForColumn(0, TagBadgeDelegate(table))
    table.resize(320, 230)
    table.show()
    seen = []
    monkeypatch.setattr(QDialog, "exec", lambda dialog: seen.append(dialog) or QDialog.Rejected)
    table.selectRow(0)

    def point(row, x=10):
        rect = table.visualRect(model.index(row, 0))
        return rect.topLeft() + QPoint(x, rect.height() // 2)

    def selected():
        return {index.row() for index in table.selectionModel().selectedRows()}

    qtbot.mouseClick(table.viewport(), Qt.LeftButton, Qt.ControlModifier, pos=point(1))
    assert selected() == {0, 1} and not seen
    qtbot.keyClick(table, Qt.Key_Space, Qt.ControlModifier)
    assert not seen
    qtbot.mouseClick(table.viewport(), Qt.LeftButton, Qt.ShiftModifier, pos=point(2))
    assert 2 in selected() and not seen
    before = selected()
    qtbot.mouseClick(table.viewport(), Qt.LeftButton, pos=point(0))
    assert len(seen) == 1 and selected() == before
    qtbot.mouseClick(table.viewport(), Qt.LeftButton, pos=point(0, 200))
    assert len(seen) == 1 and selected() == {0}
    table.grab().save(str(journey_artifacts / "extended-selection-badges.png"))
