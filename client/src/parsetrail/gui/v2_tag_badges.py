"""Immutable tag projections and one shared, widget-free review-cell renderer."""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QModelIndex, QPersistentModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
)
from shiboken6 import isValid

TAG_BADGES_ROLE = int(Qt.UserRole) + 51
KIND_COLORS = ("#2563eb", "#0f766e", "#9333ea", "#b45309", "#be185d", "#047857", "#475569", "#c2410c")


def default_kind_color(kind_id):
    return KIND_COLORS[(kind_id - 1) % len(KIND_COLORS)]


@dataclass(frozen=True)
class TagBadge:
    kind_id: int
    kind_name: str
    name: str
    archived: bool = False
    count: int = 1

    @property
    def qualified_name(self):
        return f"{self.kind_name} / {self.name}" + (" (archived)" if self.archived else "")


@dataclass(frozen=True)
class TagBadgeProjection:
    badges: tuple[TagBadge, ...] = ()
    state: str = "known"
    shown_members: int = 1

    @property
    def accessible_text(self):
        if self.state != "known":
            return "Loading tags…" if self.state == "loading" else "Tags unavailable; assignments are unknown."
        if not self.badges:
            return "Untagged" if self.shown_members == 1 else f"Untagged · {self.shown_members} shown transactions"
        if self.shown_members == 1:
            return "; ".join(badge.qualified_name for badge in self.badges)
        return f"Coverage over {self.shown_members} shown transactions: " + "; ".join(
            f"{badge.qualified_name} ({badge.count}/{self.shown_members})" for badge in self.badges
        )

    @property
    def sort_text(self):
        return self.accessible_text.casefold()


class TagBadgeProjector:
    """Index one admitted metadata snapshot, then project rows without reads."""

    def __init__(self, snapshot, *, state="loading"):
        self.snapshot = snapshot
        self.state = state
        self._badges = {}
        self._rows = {}
        if snapshot is not None:
            kinds = {kind.id: kind for kind in snapshot.kinds}
            self._badges = {
                tag.id: TagBadge(
                    tag.kind_id, kinds[tag.kind_id].name, tag.name, tag.archived or kinds[tag.kind_id].archived
                )
                for tag in snapshot.tags
            }
            self._rows = {row.row_id: row.tag_ids for row in snapshot.transactions}

    def for_rows(self, row_ids):
        ids = tuple(dict.fromkeys(row_ids))
        if self.snapshot is None:
            return TagBadgeProjection(state=self.state, shown_members=len(ids))
        if any(row_id not in self._rows for row_id in ids):
            return TagBadgeProjection(state="unavailable", shown_members=len(ids))
        coverage = Counter(tag_id for row_id in ids for tag_id in self._rows[row_id])
        if any(tag_id not in self._badges for tag_id in coverage):
            return TagBadgeProjection(state="unavailable", shown_members=len(ids))
        badges = tuple(
            TagBadge(b.kind_id, b.kind_name, b.name, b.archived, count)
            for b, count in sorted(
                ((self._badges[key], count) for key, count in coverage.items()),
                key=lambda item: (item[0].kind_name.casefold(), item[0].name.casefold()),
            )
        )
        return TagBadgeProjection(badges, shown_members=len(ids))


def projection_for_rows(snapshot, row_ids):
    return TagBadgeProjector(snapshot).for_rows(row_ids)


def _system_high_contrast():
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class HighContrast(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD), ("lpszDefaultScheme", wintypes.LPWSTR)]

    value = HighContrast()
    value.cbSize = ctypes.sizeof(value)
    return bool(
        ctypes.windll.user32.SystemParametersInfoW(0x42, value.cbSize, ctypes.byref(value), 0) and value.dwFlags & 1
    )


def readable_foreground(background):
    """Choose the greater WCAG contrast against the actual painted fill."""
    channels = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in background.getRgbF()[:3]]
    luminance = sum(v * weight for v, weight in zip(channels, (0.2126, 0.7152, 0.0722), strict=True))
    return QColor("#000000" if (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) else "#ffffff")


class TagBadgeDelegate(QStyledItemDelegate):
    """Whole single-line chips; activating the cell reveals all qualified names."""

    def __init__(self, parent=None, *, style_snapshot=None, high_contrast=None):
        super().__init__(parent)
        self.style_snapshot = style_snapshot
        self._kind_colors = {item.kind_id: item.color for item in getattr(style_snapshot, "kind_colors", ())}
        self._automatic_contrast = high_contrast is None
        self.high_contrast = _system_high_contrast() if high_contrast is None else high_contrast
        self._pressed_tag_index = None
        if isinstance(parent, QAbstractItemView):
            parent.installEventFilter(self)
            parent.viewport().installEventFilter(self)

    def set_style_snapshot(self, snapshot):
        self.style_snapshot = snapshot
        self._kind_colors = {item.kind_id: item.color for item in getattr(snapshot, "kind_colors", ())}
        view = self.parent()
        if isinstance(view, QAbstractItemView):
            view.viewport().update()

    def detach(self):
        """Stop native callbacks before the owning view releases the delegate."""
        view = self.parent()
        if isinstance(view, QAbstractItemView) and isValid(view):
            view.removeEventFilter(self)
            viewport = view.viewport()
            if isValid(viewport):
                viewport.removeEventFilter(self)
        self._pressed_tag_index = None

    def _label(self, badge, projection):
        show_kind = self.high_contrast or bool(getattr(self.style_snapshot, "show_kind_names", False))
        text = f"{badge.kind_name} / {badge.name}" if show_kind else badge.name
        if badge.archived:
            text += " (archived)"
        if projection.shown_members != 1:
            text += f" {badge.count}/{projection.shown_members}"
        return text

    def chip_layout(self, projection, metrics, width):
        """Return only fully fitting labels plus a reserved +N overflow chip."""
        labels = [self._label(badge, projection) for badge in projection.badges]
        widths = [metrics.horizontalAdvance(label) + 14 for label in labels]
        used, visible = 0, []
        for index, (label, chip_width) in enumerate(zip(labels, widths, strict=True)):
            remaining = len(labels) - index - 1
            reserve = metrics.horizontalAdvance(f"+{remaining}") + 18 if remaining else 0
            if used + chip_width + reserve > width:
                break
            visible.append((label, chip_width, projection.badges[index]))
            used += chip_width + 4
        hidden = len(labels) - len(visible)
        if hidden:
            label = f"+{hidden}"
            visible.append((label, metrics.horizontalAdvance(label) + 14, None))
        return tuple(visible)

    def paint(self, painter, option, index):
        projection = index.data(TAG_BADGES_ROLE)
        if not isinstance(projection, TagBadgeProjection):
            return super().paint(painter, option, index)
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        item.text = ""
        style = item.widget.style() if item.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, item, painter, item.widget)
        rect = option.rect.adjusted(4, 2, -4, -2)
        selected = bool(option.state & QStyle.State_Selected)
        group = (
            QPalette.Disabled
            if not option.state & QStyle.State_Enabled
            else QPalette.Active
            if option.state & QStyle.State_Active
            else QPalette.Inactive
        )
        text_color = option.palette.color(group, QPalette.HighlightedText if selected else QPalette.Text)
        painter.save()
        painter.setClipRect(rect)
        if projection.state != "known" or not projection.badges:
            painter.restore()
            item.text = (
                "Loading…"
                if projection.state == "loading"
                else "Unavailable"
                if projection.state != "known"
                else "Untagged"
            )
            style.drawControl(QStyle.CE_ItemViewItem, item, painter, item.widget)
            return
        else:
            x = rect.x()
            for text, width, badge in self.chip_layout(projection, option.fontMetrics, rect.width()):
                chip = QRect(x, rect.y(), width, rect.height())
                color = (
                    QColor(self._kind_colors.get(badge.kind_id, default_kind_color(badge.kind_id)))
                    if badge
                    else text_color
                )
                if selected or self.high_contrast:
                    # Native selection can be pale even when HighlightedText
                    # is white. Keep a readable system pair inside the chip.
                    fill = option.palette.color(group, QPalette.Base)
                    foreground = border = option.palette.color(group, QPalette.Text)
                else:
                    base = option.palette.color(QPalette.Base)
                    fill = QColor(
                        *(
                            round(base_component * 0.87 + component * 0.13)
                            for base_component, component in zip(base.getRgb()[:3], color.getRgb()[:3], strict=True)
                        )
                    )
                    foreground, border = readable_foreground(fill), color
                painter.setPen(border)
                painter.setBrush(fill)
                painter.drawRoundedRect(chip.adjusted(0, 1, -1, -1), 5, 5)
                if selected and not self.high_contrast and badge is not None:
                    # Keep the kind recognizable through ordinary selection.
                    # This fits inside the existing seven-pixel text padding.
                    painter.fillRect(QRect(chip.left() + 2, chip.top() + 5, 3, max(1, chip.height() - 10)), color)
                painter.setPen(foreground)
                painter.drawText(chip, Qt.AlignCenter, text)
                x += width + 4
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        return QSize(size.width(), max(size.height(), option.fontMetrics.height() + 8))

    def _details(self, index, parent):
        projection = index.data(TAG_BADGES_ROLE)
        if not isinstance(projection, TagBadgeProjection):
            return False
        dialog = QDialog(parent)
        dialog.setWindowTitle("Transaction tags")
        dialog.resize(540, 300)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit(dialog)
        details.setReadOnly(True)
        details.setTabChangesFocus(True)
        details.setAccessibleName("Full tag names and shown transaction coverage")
        details.setPlainText(projection.accessible_text.replace("; ", "\n"))
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, dialog)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        return True

    def _hit(self, option, projection, position):
        rect = option.rect.adjusted(4, 2, -4, -2)
        if not rect.contains(position):
            return False
        if projection.state != "known" or not projection.badges:
            text = (
                "Loading…"
                if projection.state == "loading"
                else "Unavailable"
                if projection.state != "known"
                else "Untagged"
            )
            return position.x() <= rect.x() + option.fontMetrics.horizontalAdvance(text)
        x = rect.x()
        for _text, width, _badge in self.chip_layout(projection, option.fontMetrics, rect.width()):
            if QRect(x, rect.y(), width, rect.height()).contains(position):
                return True
            x += width + 4
        return False

    def editorEvent(self, event, model, option, index):
        projection = index.data(TAG_BADGES_ROLE)
        if (
            event.type() == QEvent.MouseButtonRelease
            and event.button() == Qt.LeftButton
            and event.modifiers() == Qt.NoModifier
            and isinstance(projection, TagBadgeProjection)
            and self._hit(option, projection, event.position().toPoint())
        ):
            return self._details(index, option.widget)
        return super().editorEvent(event, model, option, index)

    def eventFilter(self, watched, event):
        # QObject teardown can dispatch a final event after Python instance
        # attributes have been cleared. There is no live interaction to handle.
        if not isValid(self) or not hasattr(self, "_automatic_contrast"):
            return False
        if self._automatic_contrast and event.type() in (QEvent.PaletteChange, QEvent.ApplicationPaletteChange):
            self.high_contrast = _system_high_contrast()
        view = self.parent()
        if isinstance(view, QAbstractItemView) and watched is view.viewport():
            if event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
                index = view.indexAt(event.position().toPoint())
                projection = index.data(TAG_BADGES_ROLE)
                option = QStyleOptionViewItem()
                option.initFrom(view)
                option.rect = view.visualRect(index)
                hit = isinstance(projection, TagBadgeProjection) and self._hit(
                    option, projection, event.position().toPoint()
                )
                if event.type() == QEvent.MouseButtonPress:
                    self._pressed_tag_index = None
                    if event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier and hit:
                        self._pressed_tag_index = QPersistentModelIndex(index)
                        return True
                elif self._pressed_tag_index is not None:
                    pressed, self._pressed_tag_index = self._pressed_tag_index, None
                    if (
                        event.button() == Qt.LeftButton
                        and event.modifiers() == Qt.NoModifier
                        and hit
                        and index == pressed
                    ):
                        self._details(QModelIndex(pressed), view)
                    return True
            return False
        if (
            event.type() == QEvent.KeyPress
            and event.modifiers() == Qt.NoModifier
            and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
        ):
            if self._details(watched.currentIndex(), watched):
                event.accept()
                return True
        if isinstance(watched, QAbstractItemView):
            return False
        return super().eventFilter(watched, event)
