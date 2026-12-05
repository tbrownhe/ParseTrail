"""A fixed-size operation strip; real progress is intentionally unspecified."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QProgressBar, QVBoxLayout, QWidget


class ReviewActivity(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        self.label = QLabel(self)
        self.label.setTextFormat(Qt.PlainText)
        self.label.setAccessibleName("Review operation in progress")
        layout.addWidget(self.label)
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.bar.setAccessibleName("Review operation working")
        layout.addWidget(self.bar)
        self.setFixedHeight(self.fontMetrics().height() + 7)
        self.set_message("")

    def set_message(self, message):
        self.label.setText(message)
        self.label.setToolTip(message)
        self.label.setVisible(bool(message))
        self.bar.setVisible(bool(message))
