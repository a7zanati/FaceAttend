from __future__ import annotations

import cv2
import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..i18n import T


def cv_to_qimage(img: np.ndarray) -> QImage:
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()


def cv_to_pixmap(img: np.ndarray, max_w=480) -> QPixmap:
    pm = QPixmap.fromImage(cv_to_qimage(img))
    return pm.scaledToWidth(max_w, Qt.SmoothTransformation) if pm.width() > max_w else pm


def paint_overlays(img: QImage, overlays, mirror: bool) -> QImage:
    """Draw face boxes + (Arabic-capable) labels with Qt (OpenCV cannot render Arabic)."""
    if mirror:
        img = img.mirrored(True, False)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    f = QFont("Segoe UI", max(12, img.width() // 60))
    f.setBold(True)
    p.setFont(f)
    W = img.width()
    for o in overlays:
        x, y, w, h = o.bbox
        if mirror:
            x = W - x - w
        b, g, r = o.color
        col = QColor(r, g, b)
        p.setPen(QPen(col, 4))
        p.drawRoundedRect(QRectF(x, y, w, h), 8, 8)
        if o.label:
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(o.label) + 16
            th = fm.height() + 8
            rect = QRectF(x + w / 2 - tw / 2, max(0, y - th - 4), tw, th)
            p.fillRect(rect, col)
            p.setPen(QColor("white"))
            p.drawText(rect, Qt.AlignCenter, o.label)
    p.end()
    return img


class Card(QFrame):
    def __init__(self, title: str, value: str = "0"):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        t = QLabel(title)
        t.setStyleSheet("background: transparent;")
        self.value = QLabel(value)
        self.value.setObjectName("cardValue")
        lay.addWidget(t)
        lay.addWidget(self.value)

    def set(self, v) -> None:
        self.value.setText(str(v))


class BarChart(QWidget):
    def __init__(self):
        super().__init__()
        self.data: list[tuple[str, int]] = []
        self.setMinimumHeight(220)

    def set_data(self, data) -> None:
        self.data = list(data)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.data:
            return
        w, h = self.width(), self.height()
        m = max([v for _, v in self.data] + [1])
        n = len(self.data)
        bw = w / (n * 1.6)
        for i, (lab, v) in enumerate(self.data):
            x = (i + 0.3) * w / n
            bh = (h - 50) * v / m
            p.fillRect(QRectF(x, h - 30 - bh, bw, bh), QColor("#2F5597"))
            p.setPen(self.palette().text().color())
            p.drawText(QRectF(x - 10, h - 28, bw + 20, 20), Qt.AlignCenter, lab)
            p.drawText(QRectF(x - 10, h - 50 - bh, bw + 20, 18), Qt.AlignCenter, str(v))


def make_table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    t.verticalHeader().setVisible(False)
    return t


def fill_table(t: QTableWidget, rows: list[list], ids: list | None = None) -> None:
    t.setRowCount(0)
    t.setRowCount(len(rows))
    for i, r in enumerate(rows):
        for j, v in enumerate(r):
            it = QTableWidgetItem("" if v is None else str(v))
            if j == 0 and ids is not None:
                it.setData(Qt.UserRole, ids[i])
            t.setItem(i, j, it)


def selected_id(t: QTableWidget):
    r = t.currentRow()
    if r < 0:
        return None
    it = t.item(r, 0)
    return it.data(Qt.UserRole) if it else None


def info(parent, text: str) -> None:
    QMessageBox.information(parent, T("معلومة", "Info"), text)


def error(parent, text: str) -> None:
    QMessageBox.critical(parent, T("خطأ", "Error"), text)


def confirm(parent, text: str) -> bool:
    return QMessageBox.question(parent, T("تأكيد", "Confirm"), text) == QMessageBox.Yes


def ask_text(parent, title: str, label: str, password=False) -> str | None:
    txt, ok = QInputDialog.getText(parent, title, label, QLineEdit.Password if password else QLineEdit.Normal)
    return txt if ok else None
