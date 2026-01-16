from __future__ import annotations

from typing import Optional, Tuple

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QTextFormat, QTextCursor, QFont, QFontMetrics
from PySide6.QtWidgets import QPlainTextEdit, QWidget, QTextEdit


class LineNumberArea(QWidget):
    """
    A dedicated widget that paints line numbers for the attached CodeEditor.

    This widget delegates sizing and painting back to the editor to keep
    the responsibility centralized inside CodeEditor, while keeping this
    widget lightweight.
    """
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        # Width depends on digits; height is irrelevant (managed by parent/editor).
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        # Delegate painting to editor; keeps the actual logic in one place.
        self._editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    """
    A QPlainTextEdit-based code editor with:
      - line number area (like many IDEs),
      - current-line highlight,
      - helper method goto_line(line_no) for 1-based navigation.

    Behavior is intentionally simple and deterministic (MVP):
      - no syntax highlighting,
      - no code folding,
      - line numbers computed from blockCount().
    """

    # --- Visual defaults (kept explicit to ease future customization) ---
    _DEFAULT_FONT_FAMILY = "Consolas"
    _DEFAULT_FONT_SIZE = 10

    _LINE_NUMBER_BG = QColor(245, 245, 245)
    _LINE_NUMBER_FG = QColor(120, 120, 120)
    _CURRENT_LINE_BG = QColor(230, 240, 255)

    # Padding constants for line-number area
    _LN_LEFT_PADDING = 0
    _LN_RIGHT_PADDING = 5
    _LN_BASE_MARGIN = 10

    def __init__(self):
        super().__init__()

        # Create and attach the line-number side widget.
        self._line_number_area = LineNumberArea(self)

        # Connect editor signals to our handlers.
        self.blockCountChanged.connect(self._update_line_number_area_width)
        self.updateRequest.connect(self._update_line_number_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)

        # Initial layout updates
        self._update_line_number_area_width(0)
        self._highlight_current_line()

        # Apply a lightweight monospaced font for code-like appearance.
        self._apply_default_font()

    # -------------------------------------------------------------------------
    # Font & metrics helpers
    # -------------------------------------------------------------------------

    def _apply_default_font(self) -> None:
        """
        Apply a monospaced font. This preserves the original behavior but makes
        it explicit and easy to expand later (e.g., user-configurable fonts).
        """
        font = self.font()
        font.setFamily(self._DEFAULT_FONT_FAMILY)
        font.setPointSize(self._DEFAULT_FONT_SIZE)
        self.setFont(font)

    def _digit_count(self, n: int) -> int:
        """
        Returns the number of decimal digits in a positive integer.
        Always at least 1.
        """
        n = max(1, int(n))
        return len(str(n))

    def _digit_width(self, metrics: Optional[QFontMetrics] = None) -> int:
        """
        Compute the width of a single widest digit. We use '9' as a proxy.
        """
        m = metrics or self.fontMetrics()
        return m.horizontalAdvance("9")

    # -------------------------------------------------------------------------
    # Line number area geometry & update wiring
    # -------------------------------------------------------------------------

    def line_number_area_width(self) -> int:
        """
        Compute the pixel width needed to render line numbers.

        This depends on the number of digits in the current block count.
        """
        # Use blockCount() (Qt text blocks) to estimate max line number.
        blocks = max(1, self.blockCount())
        digits = self._digit_count(blocks)

        # A little base margin + digit width * digits.
        width = self._LN_BASE_MARGIN + self._digit_width() * digits
        return int(width)

    def _update_line_number_area_width(self, _):
        """
        Adjust editor viewport margins so the line number area has room.
        """
        ln_width = self.line_number_area_width()
        # left margin is ln_width; top/right/bottom remain 0.
        self.setViewportMargins(ln_width, 0, 0, 0)

    def _update_line_number_area(self, rect, dy):
        """
        Called by Qt when the editor scrolls/updates.

        We either scroll the line number area (fast path) or repaint the
        affected region (slow path), and if the whole viewport changed we
        recompute width.
        """
        if dy:
            # Vertical scrolling: shift the line number area together.
            self._line_number_area.scroll(0, dy)
        else:
            # Partial update: repaint only necessary region.
            self._line_number_area.update(
                0,
                rect.y(),
                self._line_number_area.width(),
                rect.height()
            )

        # If the entire viewport needs updating, line number width might change.
        if rect.contains(self.viewport().rect()):
            self._update_line_number_area_width(0)

    def resizeEvent(self, event):
        """
        Keep the line number area aligned to the editor height.
        """
        super().resizeEvent(event)

        # Align the line-number widget to the left of the editor content rect.
        cr = self.contentsRect()
        ln_width = self.line_number_area_width()
        self._line_number_area.setGeometry(QRect(cr.left(), cr.top(), ln_width, cr.height()))

    # -------------------------------------------------------------------------
    # Painting: line numbers
    # -------------------------------------------------------------------------

    def _visible_block_geometry(self) -> Tuple[int, int, int]:
        """
        Compute the geometry parameters needed to render line numbers:
        (block_number, top, bottom) for the first visible block.
        """
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()

        # Convert block geometry into viewport coordinates.
        top = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + int(self.blockBoundingRect(block).height())

        return block_number, top, bottom

    def _draw_line_number(
        self,
        painter: QPainter,
        top: int,
        height: int,
        number_text: str,
    ) -> None:
        """
        Draw a single line number right-aligned inside the line number area.
        """
        painter.setPen(self._LINE_NUMBER_FG)
        painter.drawText(
            self._LN_LEFT_PADDING,
            top,
            self._line_number_area.width() - self._LN_RIGHT_PADDING,
            height,
            Qt.AlignRight,
            number_text,
        )

    def line_number_area_paint_event(self, event):
        """
        Paint the line numbers for visible blocks.
        """
        painter = QPainter(self._line_number_area)

        # Background fill for the number gutter.
        painter.fillRect(event.rect(), self._LINE_NUMBER_BG)

        # Establish the starting visible block.
        block = self.firstVisibleBlock()
        block_number, top, bottom = self._visible_block_geometry()

        # Cache some metrics used for text drawing.
        fm = self.fontMetrics()
        text_height = fm.height()

        # Iterate blocks until we paint the visible region.
        # Condition matches the original behavior: draw while top <= bottom boundary.
        while block.isValid() and top <= event.rect().bottom():
            # Only draw for visible blocks that intersect the repaint rect.
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)  # display is 1-based
                self._draw_line_number(painter, top, text_height, number)

            # Advance to next block
            block = block.next()
            top = bottom
            bottom = top + int(self.blockBoundingRect(block).height())
            block_number += 1

    # -------------------------------------------------------------------------
    # Current-line highlight
    # -------------------------------------------------------------------------

    def _highlight_current_line(self):
        """
        Highlight the current line using QTextEdit.ExtraSelection.
        Preserves original behavior: highlight only when not read-only.
        """
        extra = []

        # Preserve existing logic: do not highlight in read-only mode.
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()

            # Full-width background highlight
            sel.format.setBackground(self._CURRENT_LINE_BG)
            sel.format.setProperty(QTextFormat.FullWidthSelection, True)

            # Current cursor, no selection
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()

            extra.append(sel)

        # Apply selections (overwrites previous extra selections)
        self.setExtraSelections(extra)

    # -------------------------------------------------------------------------
    # Navigation
    # -------------------------------------------------------------------------

    def goto_line(self, line_no: int):
        """
        Jump to a 1-based line number and center the cursor in the viewport.

        Behavior is preserved:
          - line_no <= 0 => no-op
          - sets cursor to the start and moves Down line_no-1 times
          - centerCursor() called at the end
        """
        if line_no <= 0:
            return

        cursor = self.textCursor()

        # Go to document start reliably.
        cursor.setPosition(0)

        # Move down (line_no is 1-based).
        # Keep explicit move operation reference to avoid enum binding confusion.
        down_op = cursor.MoveOperation.Down
        steps = line_no - 1

        # Guard: if file is smaller, Qt will stop moving; loop remains safe.
        for _ in range(steps):
            cursor.movePosition(down_op)

        self.setTextCursor(cursor)
        self.centerCursor()
