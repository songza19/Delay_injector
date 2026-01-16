from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Dict

import yaml
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QFileDialog, QMessageBox, QWidget, QHBoxLayout,
    QVBoxLayout, QPushButton, QTableWidget, QTableWidgetItem, QCheckBox, QLabel,
    QSplitter, QDialog
)

from app.models import Candidate, RefinedCandidate, DelaySpec
from app.util import read_text_file, write_text_file, file_sha256_text
from app.analysis.local_scanner import scan_candidates
from app.analysis.gemini_client import refine_with_gemini
from app.patch.injector import apply_delay_injection
from app.patch.diff import unified_diff
from app.patch.backup import make_backup

from .code_editor import CodeEditor
from .delay_dialog import DelayDialog
from .diff_dialog import DiffDialog

@dataclass
class _DocState:
    file_path: str = ""
    original_text: str = ""
    current_text: str = ""
    analyzed_hash: str = ""
    last_backup_path: str = ""

class MainWindow(QMainWindow):
    def __init__(self, config_path: str):
        super().__init__()
        self.setWindowTitle("Delay Injector Tool (MVP)")
        self.resize(1200, 800)

        self.config_path = config_path
        self.cfg = yaml.safe_load(open(config_path, "r", encoding="utf-8", errors="replace").read())

        self.state = _DocState()

        self.editor = CodeEditor()

        # Right panel
        self.candidate_table = QTableWidget()
        self.candidate_table.setColumnCount(6)
        self.candidate_table.setHorizontalHeaderLabels([
            "Use", "Line", "is_send", "confidence", "kind", "reason"
        ])
        self.candidate_table.cellClicked.connect(self._on_table_clicked)

        self.status_label = QLabel("Open a file to start.")
        self.status_label.setWordWrap(True)

        # Buttons
        self.btn_open = QPushButton("Open File")
        self.btn_analyze = QPushButton("Analyze (Local + Optional Gemini)")
        self.btn_delay = QPushButton("Insert Delay")
        self.btn_preview = QPushButton("Preview Diff")
        self.btn_save = QPushButton("Save (Backup + Write)")
        self.btn_reload = QPushButton("Reload from Disk")

        self.btn_open.clicked.connect(self.open_file)
        self.btn_reload.clicked.connect(self.reload_file)
        self.btn_analyze.clicked.connect(self.analyze_file)
        self.btn_delay.clicked.connect(self.insert_delay)
        self.btn_preview.clicked.connect(self.preview_diff)
        self.btn_save.clicked.connect(self.save_file)

        left_layout = QVBoxLayout()
        left_layout.addWidget(self.editor)

        left_container = QWidget()
        left_container.setLayout(left_layout)

        right_layout = QVBoxLayout()
        top_btns = QHBoxLayout()
        for b in [self.btn_open, self.btn_reload, self.btn_analyze, self.btn_delay, self.btn_preview, self.btn_save]:
            top_btns.addWidget(b)
        right_layout.addLayout(top_btns)
        right_layout.addWidget(self.candidate_table, 1)
        right_layout.addWidget(self.status_label)

        right_container = QWidget()
        right_container.setLayout(right_layout)

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left_container)
        splitter.addWidget(right_container)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        self.setCentralWidget(splitter)

        self._candidates: List[Candidate] = []
        self._refined: Dict[int, RefinedCandidate] = {}

    def _set_status(self, msg: str):
        self.status_label.setText(msg)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open Source File", "", "All Files (*.*)")
        if not path:
            return
        self._load_path(path)

    def reload_file(self):
        if not self.state.file_path:
            return
        self._load_path(self.state.file_path)

    def _load_path(self, path: str):
        text = read_text_file(path)
        self.state = _DocState(
            file_path=path,
            original_text=text,
            current_text=text,
            analyzed_hash="",
            last_backup_path="",
        )
        self.editor.setPlainText(text)
        self._candidates.clear()
        self._refined.clear()
        self._refresh_table()
        self._set_status(f"Loaded: {path}")

    def analyze_file(self):
        if not self.state.file_path:
            QMessageBox.warning(self, "No file", "Please open a file first.")
            return

        self.state.current_text = self.editor.toPlainText()
        self.state.analyzed_hash = file_sha256_text(self.state.current_text)

        # Local scan
        self._candidates = scan_candidates(self.state.file_path, self.state.current_text, self.config_path)

        refined_map: Dict[int, RefinedCandidate] = {}
        gemini_enabled = bool(self.cfg.get("gemini", {}).get("enabled_default", False))
        model = str(self.cfg.get("gemini", {}).get("model", "gemini-2.5-flash"))

        # Optional Gemini refine
        try:
            refined = refine_with_gemini(self._candidates, model_name=model, enabled=gemini_enabled)
        except Exception as e:
            refined = None
            self._set_status(f"Gemini refine failed; fallback to local candidates. Error: {e}")

        if refined is None:
            # fallback: treat all as is_send=false, user can still choose manually
            for c in self._candidates:
                refined_map[c.candidate_id] = RefinedCandidate(
                    candidate_id=c.candidate_id,
                    is_send=False,
                    insert_line=c.line_no,
                    confidence=0.0,
                    reason="(local candidate; Gemini disabled or unavailable)",
                    send_kind="unknown",
                )
        else:
            for r in refined:
                refined_map[r.candidate_id] = r

        self._refined = refined_map
        self._refresh_table()

        self._set_status(
            f"Analyze done. candidates={len(self._candidates)}. "
            f"Gemini={'ON' if gemini_enabled else 'OFF'} "
            f"(toggle in config.yaml: gemini.enabled_default)."
        )

    def _refresh_table(self):
        self.candidate_table.setRowCount(len(self._candidates))
        for row, c in enumerate(self._candidates):
            r = self._refined.get(c.candidate_id)

            cb = QCheckBox()
            cb.setChecked(False)
            self.candidate_table.setCellWidget(row, 0, cb)

            self.candidate_table.setItem(row, 1, QTableWidgetItem(str(c.line_no)))
            self.candidate_table.setItem(row, 2, QTableWidgetItem(str(r.is_send if r else "")))
            self.candidate_table.setItem(row, 3, QTableWidgetItem(f"{r.confidence:.2f}" if r else ""))
            self.candidate_table.setItem(row, 4, QTableWidgetItem(r.send_kind if r else ""))
            self.candidate_table.setItem(row, 5, QTableWidgetItem((r.reason[:120] + "…") if r and len(r.reason) > 120 else (r.reason if r else "")))

        self.candidate_table.resizeColumnsToContents()

    def _on_table_clicked(self, row: int, col: int):
        if row < 0 or row >= len(self._candidates):
            return
        c = self._candidates[row]
        self.editor.goto_line(c.line_no)

    def _selected_refined(self) -> List[RefinedCandidate]:
        selected: List[RefinedCandidate] = []
        for row, c in enumerate(self._candidates):
            w = self.candidate_table.cellWidget(row, 0)
            if isinstance(w, QCheckBox) and w.isChecked():
                r = self._refined.get(c.candidate_id)
                if r:
                    selected.append(r)
                else:
                    # fallback
                    selected.append(RefinedCandidate(
                        candidate_id=c.candidate_id,
                        is_send=False,
                        insert_line=c.line_no,
                        confidence=0.0,
                        reason="(no refined info)",
                        send_kind="unknown",
                    ))
        return selected

    def insert_delay(self):
        if not self.state.file_path:
            QMessageBox.warning(self, "No file", "Please open a file first.")
            return
        if not self._candidates:
            QMessageBox.warning(self, "No candidates", "Please analyze first.")
            return

        # 文件在分析后是否被编辑过：MVP 直接提示要求重新分析
        current_text = self.editor.toPlainText()
        if self.state.analyzed_hash and file_sha256_text(current_text) != self.state.analyzed_hash:
            QMessageBox.warning(
                self, "File changed",
                "The file content has changed since last analyze. Please re-run Analyze to avoid wrong line numbers."
            )
            return

        selected = self._selected_refined()
        if not selected:
            QMessageBox.warning(self, "No selection", "Please check at least one candidate row.")
            return

        dlg = DelayDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        spec: DelaySpec = dlg.get_spec()

        # apply patch (MVP: only C/C++)
        patch = apply_delay_injection(
            file_path=self.state.file_path,
            file_text=current_text,
            refined=selected,
            delay_spec=spec,
            config_path=self.config_path,
            only_send_true=False,  # 允许用户对“非 send”候选也注入（MVP 更灵活）
        )

        if patch.warnings:
            QMessageBox.information(self, "Warnings", "\n".join(patch.warnings[:12]))

        if patch.applied_count <= 0:
            QMessageBox.information(self, "No changes", "No injection applied (language unsupported or duplicates).")
            return

        self.editor.setPlainText(patch.new_text)
        self.state.current_text = patch.new_text
        self._set_status(f"Injected delays: {patch.applied_count}. helper_injected={patch.helper_injected}")

    def preview_diff(self):
        if not self.state.file_path:
            return
        cur = self.editor.toPlainText()
        diff_text = unified_diff(self.state.original_text, cur, self.state.file_path)
        dlg = DiffDialog(diff_text, self)
        dlg.exec()

    def save_file(self):
        if not self.state.file_path:
            return
        cur = self.editor.toPlainText()
        if cur == self.state.original_text:
            QMessageBox.information(self, "No changes", "Nothing to save.")
            return

        # backup then write
        try:
            backup_path = make_backup(self.state.file_path)
            write_text_file(self.state.file_path, cur)
            self.state.last_backup_path = backup_path
            self.state.original_text = cur
            self._set_status(f"Saved. Backup created: {backup_path}")
        except Exception as e:
            QMessageBox.critical(self, "Save failed", str(e))

def run_app():
    import sys
    app = QApplication(sys.argv)
    win = MainWindow(config_path="config.yaml")
    win.show()
    sys.exit(app.exec())
