from __future__ import annotations

from PySide6.QtWidgets import QDialog, QVBoxLayout, QPlainTextEdit, QPushButton, QHBoxLayout

class DiffDialog(QDialog):
    def __init__(self, diff_text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Diff Preview")
        self.resize(1000, 700)

        layout = QVBoxLayout()
        self.editor = QPlainTextEdit()
        self.editor.setReadOnly(True)
        self.editor.setPlainText(diff_text)
        layout.addWidget(self.editor)

        btns = QHBoxLayout()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        layout.addLayout(btns)

        self.setLayout(layout)
