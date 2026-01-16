from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QSpinBox, QDoubleSpinBox, QPushButton, QWidget, QFormLayout
)

from app.models import DelaySpec

class DelayDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Delay Settings")

        self.type_combo = QComboBox()
        self.type_combo.addItems(["fixed", "uniform", "lognormal"])

        # Widgets
        self.fixed_us = QSpinBox()
        self.fixed_us.setRange(0, 10_000_000)
        self.fixed_us.setValue(500)

        self.min_us = QSpinBox()
        self.min_us.setRange(0, 10_000_000)
        self.min_us.setValue(100)

        self.max_us = QSpinBox()
        self.max_us.setRange(0, 10_000_000)
        self.max_us.setValue(5_000)

        self.mu = QDoubleSpinBox()
        self.mu.setRange(-1000.0, 1000.0)
        self.mu.setDecimals(4)
        self.mu.setValue(6.0)

        self.sigma = QDoubleSpinBox()
        self.sigma.setRange(0.0001, 1000.0)
        self.sigma.setDecimals(4)
        self.sigma.setValue(0.8)

        self.clamp_min_us = QSpinBox()
        self.clamp_min_us.setRange(0, 10_000_000)
        self.clamp_min_us.setValue(100)

        self.clamp_max_us = QSpinBox()
        self.clamp_max_us.setRange(0, 10_000_000)
        self.clamp_max_us.setValue(20_000)

        layout = QVBoxLayout()
        form = QFormLayout()
        form.addRow(QLabel("Delay type"), self.type_combo)
        layout.addLayout(form)

        self.panel = QWidget()
        self.panel_form = QFormLayout(self.panel)
        layout.addWidget(self.panel)

        btns = QHBoxLayout()
        ok = QPushButton("OK")
        cancel = QPushButton("Cancel")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        layout.addLayout(btns)

        self.setLayout(layout)

        self.type_combo.currentTextChanged.connect(self._rebuild_panel)
        self._rebuild_panel(self.type_combo.currentText())

    def _rebuild_panel(self, t: str):
        # clear
        while self.panel_form.rowCount():
            self.panel_form.removeRow(0)

        if t == "fixed":
            self.panel_form.addRow("fixed_us", self.fixed_us)
        elif t == "uniform":
            self.panel_form.addRow("min_us", self.min_us)
            self.panel_form.addRow("max_us", self.max_us)
        elif t == "lognormal":
            self.panel_form.addRow("mu", self.mu)
            self.panel_form.addRow("sigma", self.sigma)
            self.panel_form.addRow("clamp_min_us", self.clamp_min_us)
            self.panel_form.addRow("clamp_max_us", self.clamp_max_us)

    def get_spec(self) -> DelaySpec:
        t = self.type_combo.currentText()
        if t == "fixed":
            return DelaySpec(delay_type="fixed", fixed_us=int(self.fixed_us.value()))
        if t == "uniform":
            return DelaySpec(delay_type="uniform", min_us=int(self.min_us.value()), max_us=int(self.max_us.value()))
        return DelaySpec(
            delay_type="lognormal",
            mu=float(self.mu.value()),
            sigma=float(self.sigma.value()),
            clamp_min_us=int(self.clamp_min_us.value()),
            clamp_max_us=int(self.clamp_max_us.value()),
        )
