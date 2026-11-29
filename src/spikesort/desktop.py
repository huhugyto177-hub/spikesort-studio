"""Desktop reviewer. Launch with: python -m spikesort.desktop"""
from __future__ import annotations

import json
import os
import sys

os.environ.setdefault("QT_API", "pyside6")
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox,
    QDoubleSpinBox, QProgressBar, QPushButton, QSplitter, QStatusBar, QStyledItemDelegate,
    QTableWidget, QTableWidgetItem, QTabBar, QVBoxLayout, QWidget,
)

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from . import core, identifier

BG = "#0f1419"
PANEL = "#171d25"
INK = "#e7edf4"
MUTED = "#8b98a8"
LINE = "#2a3441"
GREY = "#94a3b8"
ACCENT = "#3b82f6"
WAVE_CAP = 200


def _qcolor(hex_color: str) -> QColor:
    return QColor(hex_color)


def _channel_number(name: str):
    digits = ""
    for char in reversed(str(name or "")):
        if char.isdigit():
            digits = char + digits
        elif digits:
            break
    return int(digits) if digits else None


class _UnitDelegate(QStyledItemDelegate):
    """Paint each unit row in the color stored on the item, including the selection."""

    def paint(self, painter, option, index):
        painter.save()
        bg = index.data(Qt.BackgroundRole)
        fg = index.data(Qt.ForegroundRole)
        if hasattr(bg, "color"):
            bg = bg.color()
        if hasattr(fg, "color"):
            fg = fg.color()
        if not isinstance(bg, QColor) or not bg.isValid():
            bg = QColor("#12181f")
        if not isinstance(fg, QColor) or not fg.isValid():
            fg = QColor(INK)
        painter.fillRect(option.rect, bg)
        painter.setPen(fg)
        painter.setFont(option.font)
        text = index.data(Qt.DisplayRole)
        painter.drawText(option.rect.adjusted(8, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft, "" if text is None else str(text))
        painter.restore()


class _Worker(QThread):
    ok = Signal(object)
    err = Signal(str)
    progress = Signal(float, str)

    def __init__(self, fn, tracked=False):
        super().__init__()
        self.fn = fn
        self.tracked = tracked

    def run(self):
        try:
            if self.tracked:
                self.ok.emit(self.fn(lambda frac, message: self.progress.emit(float(frac), str(message))))
            else:
                self.ok.emit(self.fn())
        except Exception as exc:
            self.err.emit(str(exc))


class _Plot(QWidget):
    """Dark panel that subclasses fill in paintEvent."""

    def __init__(self, title: str):
        super().__init__()
        self.title = title
        self.caption = ""
        self.setMinimumHeight(180)
        self.setAutoFillBackground(True)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(PANEL))
        p.setPen(QColor(MUTED))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(12, 18, self.title)
        if self.caption:
            p.drawText(12, self.height() - 10, self.caption)
        self.draw(p)
        p.end()

    def draw(self, painter: QPainter):
        pass

    def _plot_rect(self):
        return self.rect().adjusted(46, 28, -16, -28)


class WaveformView(_Plot):
    def __init__(self):
        super().__init__("Waveforms")
        self.packs = []
        self.selected = None
        self.y_zoom = 1.0
        self.ms = 0.8

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120.0
        shown = 0
        for uid, _color, waves in self.packs:
            if uid == self.selected:
                shown = len(waves)
        self.y_zoom = float(np.clip(self.y_zoom * (1.2 ** steps), 0.25, 32.0))
        self.caption = f"{self.ms:.2f} ms · {shown} waveforms · scroll zooms amplitude · ×{self.y_zoom:.2f}"
        self.update()

    def set_data(self, packs, selected, ms):
        self.packs = [(uid, color, list(waves)[:WAVE_CAP]) for uid, color, waves in packs]
        self.selected = selected
        self.ms = ms or 0.8
        shown = 0
        for uid, _color, waves in self.packs:
            if uid == selected:
                shown = len(waves)
        self.caption = f"{self.ms:.2f} ms · {shown} waveforms · scroll zooms amplitude · ×{self.y_zoom:.2f}"
        self.update()

    def draw(self, p: QPainter):
        rect = self._plot_rect()
        if not self.packs:
            p.setPen(QColor(MUTED))
            p.drawText(rect, Qt.AlignCenter, "Open a file and pick a channel")
            return
        chunks = [np.asarray(w, dtype=float).ravel() for _uid, _color, waves in self.packs for w in waves if len(w)]
        values = np.concatenate(chunks) if chunks else np.zeros(1)
        lo, hi = np.percentile(values, [2, 98]) if values.size else (-1, 1)
        if hi <= lo:
            hi = lo + 1
        mid = (lo + hi) / 2
        span = (hi - lo) / self.y_zoom
        lo, hi = mid - span / 2, mid + span / 2
        layers = [pack for pack in self.packs if pack[0] != self.selected]
        top = [pack for pack in self.packs if pack[0] == self.selected]
        for uid, color, waves in layers + top:
            pen = QPen(QColor(color))
            pen.setWidthF(1.6 if uid == self.selected else 1.0)
            p.setPen(pen)
            for wave in waves[:WAVE_CAP]:
                arr = np.asarray(wave, dtype=float)
                if arr.size < 2:
                    continue
                path = QPainterPath()
                x0 = rect.left()
                y0 = rect.bottom() - rect.height() * (arr[0] - lo) / (hi - lo)
                path.moveTo(x0, y0)
                for i, v in enumerate(arr[1:], start=1):
                    x = rect.left() + rect.width() * i / (arr.size - 1)
                    y = rect.bottom() - rect.height() * (v - lo) / (hi - lo)
                    path.lineTo(x, y)
                p.drawPath(path)
        p.setPen(QColor(MUTED))
        p.drawText(8, rect.top() + 12, f"{hi:.2f} mV")
        p.drawText(8, rect.bottom(), f"{lo:.2f} mV")
        p.drawText(rect.right() - 48, rect.bottom() + 16, f"{self.ms:.2f} ms")


class HistView(_Plot):
    def __init__(self, title):
        super().__init__(title)
        self.centers = []
        self.heights = []
        self.errors = []
        self.zero_at = None
        self.mark_at = None
        self.bar_color = ACCENT
        self.x_scroll = False
        self.view_lo = None
        self.view_hi = None

    def set_bars(self, centers, heights, errors=None, caption="", zero_at=None, color=ACCENT, mark_at=None, x_scroll=False):
        self.centers = list(centers)
        self.heights = list(heights)
        self.errors = list(errors or [])
        self.caption = caption
        self.zero_at = zero_at
        self.mark_at = mark_at
        self.bar_color = color
        self.x_scroll = x_scroll
        if x_scroll:
            self.view_lo = 0.0
            self.view_hi = 0.05
        else:
            self.view_lo = None
            self.view_hi = None
        self.update()

    def _x_bounds(self):
        if self.view_lo is not None and self.view_hi is not None and self.view_hi > self.view_lo:
            return float(self.view_lo), float(self.view_hi)
        if len(self.centers) > 1:
            return float(self.centers[0]), float(self.centers[-1])
        return 0.0, 1.0

    def wheelEvent(self, event):
        if not self.x_scroll or len(self.centers) < 2:
            return
        steps = event.angleDelta().y() / 120.0
        if not steps:
            return
        lo, hi = self._x_bounds()
        span = max(0.004, (hi - lo) * (1.25 ** (-steps)))
        span = min(span, max(0.05, float(self.centers[-1]) * 1.05))
        self.view_lo = 0.0
        self.view_hi = span
        self.caption = f"0–{span * 1000:.0f} ms · scroll widens the time axis"
        event.accept()
        self.update()

    def draw(self, p: QPainter):
        rect = self._plot_rect()
        if not self.heights:
            p.setPen(QColor(MUTED))
            p.drawText(rect, Qt.AlignCenter, "No events in this window")
            return
        peak = max(self.heights) or 1
        if self.errors:
            peak = max(peak, max(h + e for h, e in zip(self.heights, self.errors)) or 1)
        x0, x1 = self._x_bounds()
        span = (x1 - x0) or 1

        def xy(i, value):
            if len(self.centers) > 1:
                x = rect.left() + rect.width() * (self.centers[i] - x0) / span
            else:
                x = rect.left() + rect.width() * i / max(1, len(self.heights) - 1)
            y = rect.bottom() - rect.height() * (value / peak)
            return x, y

        fill = QColor(self.bar_color)
        fill.setAlpha(110)
        path = QPainterPath()
        origin_x, _origin_y = xy(0, 0)
        path.moveTo(origin_x, rect.bottom())
        for i, height in enumerate(self.heights):
            path.lineTo(*xy(i, height))
        path.lineTo(*xy(len(self.heights) - 1, 0))
        path.closeSubpath()
        p.setClipRect(rect)
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawPath(path)
        pen = QPen(QColor(self.bar_color))
        pen.setWidthF(1.6)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for i in range(1, len(self.heights)):
            p.drawLine(*[int(v) for v in xy(i - 1, self.heights[i - 1])], *[int(v) for v in xy(i, self.heights[i])])
        if self.zero_at is not None and self.centers:
            x = rect.left() + rect.width() * (self.zero_at - x0) / span
            mark = QPen(QColor("#f8fafc"))
            mark.setStyle(Qt.DashLine)
            p.setPen(mark)
            p.drawLine(int(x), rect.top(), int(x), rect.bottom())
        if self.mark_at is not None and x0 <= self.mark_at <= x1:
            x = rect.left() + rect.width() * (self.mark_at - x0) / span
            mark = QPen(QColor("#f8fafc"))
            mark.setStyle(Qt.DashLine)
            p.setPen(mark)
            p.drawLine(int(x), rect.top(), int(x), rect.bottom())
            p.drawText(int(x) + 4, rect.top() + 14, "2 ms")
        p.setClipping(False)
        p.setPen(QColor(MUTED))
        p.drawText(8, rect.top() + 12, f"{peak:.2f}")
        p.drawText(rect.left(), rect.bottom() + 16, f"{x0:.3f}s")
        p.drawText(rect.right() - 52, rect.bottom() + 16, f"{x1:.3f}s")


class TraceView(_Plot):
    def __init__(self):
        super().__init__("Continuous")
        self.times = []
        self.values = []

    def set_trace(self, times, values, caption):
        self.times = list(times or [])
        self.values = list(values or [])
        self.caption = caption
        self.update()

    def draw(self, p: QPainter):
        rect = self._plot_rect()
        if len(self.values) < 2:
            p.setPen(QColor(MUTED))
            p.drawText(rect, Qt.AlignCenter, "Pick a continuous stream")
            return
        lo = min(self.values)
        hi = max(self.values)
        if hi <= lo:
            hi = lo + 1
        path = QPainterPath()
        span = self.times[-1] - self.times[0] or 1
        for index, (t, value) in enumerate(zip(self.times, self.values)):
            x = rect.left() + rect.width() * (t - self.times[0]) / span
            y = rect.bottom() - rect.height() * (value - lo) / (hi - lo)
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        pen = QPen(QColor(ACCENT))
        pen.setWidthF(1.4)
        p.setPen(pen)
        p.drawPath(path)
        p.setPen(QColor(MUTED))
        p.drawText(8, rect.top() + 12, f"{hi:.3f}")
        p.drawText(8, rect.bottom(), f"{lo:.3f}")
        p.drawText(rect.left(), rect.bottom() + 16, f"{self.times[0]:.2f}s")
        p.drawText(rect.right() - 52, rect.bottom() + 16, f"{self.times[-1]:.2f}s")


class PcaView(QWidget):
    def __init__(self):
        super().__init__()
        self.fig = Figure(figsize=(5, 4), facecolor=BG)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.ax = None
        self.mode = "3D"
        self._units = []
        self._selected = None
        self._title = ""
        self._unit_key = None
        self._drag = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.canvas)
        self.canvas.mpl_connect("scroll_event", self._scroll)
        self.canvas.mpl_connect("button_press_event", self._press)
        self.canvas.mpl_connect("button_release_event", self._release)
        self.canvas.mpl_connect("motion_notify_event", self._drag_move)

    def _style(self):
        ax = self.ax
        ax.tick_params(colors=MUTED, labelsize=7)
        ax.set_facecolor(PANEL)
        ax.grid(True, color=LINE)
        axes = [ax.xaxis, ax.yaxis]
        if self.mode == "3D":
            axes.append(ax.zaxis)
        for axis in axes:
            axis.label.set_color(MUTED)
            if self.mode == "3D":
                axis.pane.set_facecolor((0.09, 0.11, 0.14, 1))
                axis.pane.set_edgecolor(LINE)
        if self.mode == "2D":
            for spine in ax.spines.values():
                spine.set_color(LINE)

    def _limits(self):
        if self.ax is None:
            return None
        zlim = self.ax.get_zlim() if self.mode == "3D" and hasattr(self.ax, "get_zlim") else None
        return (self.ax.get_xlim(), self.ax.get_ylim(), zlim)

    def _apply_limits(self, limits):
        if not limits or self.ax is None:
            return
        self.ax.set_xlim(limits[0])
        self.ax.set_ylim(limits[1])
        if limits[2] is not None and self.mode == "3D":
            self.ax.set_zlim(limits[2])

    def _scroll(self, event):
        if self.ax is None or event.inaxes != self.ax:
            return
        limits = self._limits()
        factor = 0.85 if event.button == "up" else 1.18

        def zoom(pair, center):
            lo, hi = pair
            if center is None:
                center = (lo + hi) / 2.0
            return (center - (center - lo) * factor, center + (hi - center) * factor)

        self._apply_limits((
            zoom(limits[0], event.xdata if self.mode == "2D" else None),
            zoom(limits[1], event.ydata if self.mode == "2D" else None),
            zoom(limits[2], None) if limits[2] is not None else None,
        ))
        self.canvas.draw_idle()

    def _press(self, event):
        if event.button != 1 or self.ax is None or event.inaxes != self.ax:
            return
        self._drag = {"x": event.x, "y": event.y, "limits": self._limits()}

    def _release(self, _event):
        self._drag = None

    def _drag_move(self, event):
        if not self._drag or self.ax is None:
            return
        dx = event.x - self._drag["x"]
        dy = event.y - self._drag["y"]
        width = max(1.0, self.ax.bbox.width)
        height = max(1.0, self.ax.bbox.height)
        xlim, ylim, zlim = self._drag["limits"]
        if self.mode == "3D" and zlim is not None:
            self.ax.get_proj()
            basis = np.vstack([self.ax._view_u, self.ax._view_v, self.ax._view_w]).astype(float)
            basis = -basis / np.asarray(self.ax._box_aspect, dtype=float) * float(self.ax._dist)
            projected = basis.T @ np.array([dx / width, dy / height, 0.0])
            spans = np.array([xlim[1] - xlim[0], ylim[1] - ylim[0], zlim[1] - zlim[0]], dtype=float)
            delta = projected * spans
            self.ax.set_xlim(xlim[0] + delta[0], xlim[1] + delta[0])
            self.ax.set_ylim(ylim[0] + delta[1], ylim[1] + delta[1])
            self.ax.set_zlim(zlim[0] + delta[2], zlim[1] + delta[2])
        else:
            span_x = xlim[1] - xlim[0]
            span_y = ylim[1] - ylim[0]
            self.ax.set_xlim(xlim[0] - dx / width * span_x, xlim[1] - dx / width * span_x)
            self.ax.set_ylim(ylim[0] - dy / height * span_y, ylim[1] - dy / height * span_y)
        self.canvas.draw_idle()

    def show_units(self, units, selected, title, mode=None, highlight=None):
        next_mode = mode or self.mode
        key = (next_mode, tuple(unit["unit_id"] for unit in units))
        saved = self._limits() if key == self._unit_key else None
        self._unit_key = key
        if mode:
            self.mode = mode
        self._units = units
        self._selected = selected
        self._title = title
        highlighted = set(highlight or [])
        if selected:
            highlighted.add(selected)
        self.fig.clear()
        if self.mode == "3D":
            self.ax = self.fig.add_subplot(111, projection="3d", facecolor=PANEL)
            try:
                self.ax.mouse_init(rotate_btn=3, pan_btn=[], zoom_btn=[])
            except Exception:
                pass
        else:
            self.ax = self.fig.add_subplot(111, facecolor=PANEL)
        self._style()
        ax = self.ax
        ax.set_title(title, color=INK, fontsize=9, loc="left")
        ax.set_xlabel("PC1")
        ax.set_ylabel("PC2")
        if self.mode == "3D":
            ax.set_zlabel("PC3")
        ordered = [unit for unit in units if unit["unit_id"] not in highlighted]
        ordered += [unit for unit in units if unit["unit_id"] in highlighted and unit["unit_id"] != selected]
        ordered += [unit for unit in units if unit["unit_id"] == selected]
        for unit in ordered:
            pts = np.asarray(unit.get("points") or [], dtype=float)
            if pts.size == 0:
                continue
            if pts.ndim == 1 or pts.shape[1] < 3:
                pts = np.atleast_2d(pts)
                if pts.shape[1] < 3:
                    pts = np.pad(pts, ((0, 0), (0, 3 - pts.shape[1])))
            chosen = unit["unit_id"] in highlighted
            focused = unit["unit_id"] == selected
            color = unit.get("draw_color") or unit.get("color") or GREY
            size = 36 if focused else (22 if chosen else 8)
            alpha = 1.0 if chosen else 0.22
            edge = "white" if chosen else color
            width = 0.8 if chosen else 0.0
            if self.mode == "3D":
                ax.scatter(
                    pts[:, 0], pts[:, 1], pts[:, 2], s=size, c=color, alpha=alpha,
                    depthshade=False, edgecolors=edge, linewidths=width,
                )
                if focused and len(pts):
                    center = pts.mean(axis=0)
                    ax.scatter([center[0]], [center[1]], [center[2]], s=90, facecolors="none", edgecolors=color, linewidths=1.4)
                    ax.text(center[0], center[1], center[2], unit.get("name") or unit["unit_id"], color=color, fontsize=8)
            else:
                ax.scatter(pts[:, 0], pts[:, 1], s=size, c=color, alpha=alpha, edgecolors=edge, linewidths=width)
                if focused and len(pts):
                    center = pts.mean(axis=0)
                    ax.scatter([center[0]], [center[1]], s=100, facecolors="none", edgecolors=color, linewidths=1.4)
                    ax.annotate(unit.get("name") or unit["unit_id"], (center[0], center[1]), color=color, fontsize=8)
        if saved:
            self._apply_limits(saved)
        self.fig.tight_layout()
        self.canvas.draw_idle()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SpikeSort Studio")
        self.resize(1440, 900)
        self.recording_id = None
        self.sorting_id = None
        self.units = []
        self.channel = None
        self.selected = None
        self.events = []
        self._workers = []
        self._view = None
        self._channel_token = 0
        self._trace_token = 0
        self._train_token = 0
        self._streams = []
        self._syncing_check = False
        self.agent_url = ""
        self._build()
        self._refresh_identifiers()
        self._status("Open a Plexon file to review units.")

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)

        bar = QHBoxLayout()
        self.path_label = QLabel("No file")
        self.path_label.setStyleSheet(f"color:{MUTED}")
        open_btn = QPushButton("Open")
        open_btn.clicked.connect(self.open_file)
        folder_btn = QPushButton("Open folder")
        folder_btn.setToolTip("SpikeGLX, Open Ephys, Neuralynx, Tucker-Davis, or Alpha Omega directory")
        folder_btn.clicked.connect(self.open_folder)
        demo_btn = QPushButton("Demo")
        demo_btn.clicked.connect(self.open_demo)
        self.train_btn = QPushButton("Train identifier")
        self.train_btn.clicked.connect(self.train_identifier)
        self.apply_btn = QPushButton("Apply identifier")
        self.apply_btn.clicked.connect(self.apply_identifier)
        export_btn = QPushButton("Export")
        export_btn.clicked.connect(self.export)
        for widget in (open_btn, folder_btn, demo_btn, self.train_btn, self.apply_btn, export_btn):
            bar.addWidget(widget)
        bar.addWidget(self.path_label, 1)
        outer.addLayout(bar)
        prog = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.progress_label = QLabel("")
        self.progress_label.setStyleSheet(f"color:{MUTED}")
        prog.addWidget(self.progress, 1)
        prog.addWidget(self.progress_label, 2)
        outer.addLayout(prog)

        split = QSplitter()
        self.channels = QTableWidget(0, 6)
        self.channels.setObjectName("channels")
        self.channels.setHorizontalHeaderLabels(["Channel", "Good", "MUA", "Noise", "Units", "Waveforms"])
        self.channels.verticalHeader().setVisible(False)
        self.channels.setSelectionBehavior(QTableWidget.SelectRows)
        self.channels.setSelectionMode(QTableWidget.SingleSelection)
        self.channels.setEditTriggers(QTableWidget.NoEditTriggers)
        self.channels.setShowGrid(True)
        header = self.channels.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        header.setMinimumSectionSize(48)
        self.channels.setMinimumWidth(400)
        self.channels.itemSelectionChanged.connect(self._on_channel_table)
        split.addWidget(self._card("Channels", self.channels))

        center = QSplitter(Qt.Vertical)
        top = QSplitter()
        self.pca = PcaView()
        pca_panel = QWidget()
        pca_col = QVBoxLayout(pca_panel)
        pca_col.setContentsMargins(0, 0, 0, 0)
        pca_bar = QHBoxLayout()
        self.pca_tabs = QTabBar()
        self.pca_tabs.setObjectName("pcaTabs")
        self.pca_tabs.setDrawBase(False)
        self.pca_tabs.setExpanding(False)
        self.pca_tabs.addTab("2D")
        self.pca_tabs.addTab("3D")
        self.pca_tabs.setCurrentIndex(1)
        self.pca_tabs.currentChanged.connect(lambda _index: self._set_pca_mode())
        pca_bar.addWidget(self.pca_tabs)
        pca_bar.addStretch(1)
        pca_col.addLayout(pca_bar)
        pca_col.addWidget(self.pca, 1)
        self.waves = WaveformView()
        top.addWidget(self._card("PCA", pca_panel))
        top.addWidget(self._card("Waveforms", self.waves))
        top.setSizes([560, 460])
        bottom = QSplitter()
        self.peth = HistView("Event-aligned activity")
        self.isi = HistView("ISI")
        peth_wrap = QWidget()
        peth_col = QVBoxLayout(peth_wrap)
        peth_col.setContentsMargins(0, 0, 0, 0)
        self.event_box = QComboBox()
        self.event_box.currentIndexChanged.connect(self._refresh_peth)
        peth_col.addWidget(self.event_box)
        peth_col.addWidget(self.peth, 1)
        bottom.addWidget(self._card("PETH", peth_wrap))
        bottom.addWidget(self._card("ISI", self.isi))
        signal = QWidget()
        signal_col = QVBoxLayout(signal)
        signal_col.setContentsMargins(0, 0, 0, 0)
        signal_row = QHBoxLayout()
        self.stream_box = QComboBox()
        self.stream_box.setToolTip("Continuous stream: LFP, wideband, or high-pass")
        self.stream_box.currentIndexChanged.connect(self._stream_changed)
        self.cont_channel = QComboBox()
        self.cont_channel.setToolTip("Channel inside the continuous stream")
        self.cont_channel.currentIndexChanged.connect(self._read_trace)
        self.trace_start = QDoubleSpinBox()
        self.trace_stop = QDoubleSpinBox()
        for box in (self.trace_start, self.trace_stop):
            box.setDecimals(3)
            box.setRange(0, 1e9)
            box.setSuffix(" s")
            box.editingFinished.connect(self._read_trace)
        self.trace_start.setToolTip("Start of the trace, in seconds")
        self.trace_stop.setToolTip("End of the trace, in seconds")
        self.trace_stop.setValue(2)
        signal_row.addWidget(self.stream_box, 2)
        signal_row.addWidget(self.cont_channel, 1)
        signal_row.addWidget(self.trace_start)
        signal_row.addWidget(self.trace_stop)
        signal_col.addLayout(signal_row)
        self.trace = TraceView()
        signal_col.addWidget(self.trace, 1)
        self.trace.setMinimumHeight(140)
        center.addWidget(top)
        center.addWidget(bottom)
        center.setStretchFactor(0, 54)
        center.setStretchFactor(1, 32)
        center.setSizes([540, 320])
        split.addWidget(center)
        self.center_split = center

        side = QWidget()
        side_col = QVBoxLayout(side)
        side_col.setContentsMargins(0, 0, 0, 0)
        self.counts = QLabel("0 units")
        self.counts.setObjectName("section")
        side_col.addWidget(self.counts)
        ident = QLabel("Identifier")
        ident.setObjectName("section")
        side_col.addWidget(ident)
        id_row = QHBoxLayout()
        self.identifier_box = QComboBox()
        self.identifier_box.setToolTip("Saved identifiers")
        self.identifier_box.currentTextChanged.connect(self._pick_identifier)
        self.identifier_name = QLineEdit()
        self.identifier_name.setPlaceholderText("Name")
        self.identifier_name.setToolTip("Type a name, then Save")
        save_id = QPushButton("Save")
        save_id.setToolTip("Save the current identifier under this name")
        save_id.clicked.connect(self._save_identifier_as)
        id_row.addWidget(self.identifier_box, 1)
        id_row.addWidget(self.identifier_name, 1)
        id_row.addWidget(save_id)
        side_col.addLayout(id_row)
        self.train_channel = QCheckBox("Train on this channel")
        self.train_channel.setToolTip("Use every waveform and label on this channel to update the identifier")
        self.train_channel.toggled.connect(self._train_channel_toggled)
        side_col.addWidget(self.train_channel)
        self.train_hint = QLabel("Check this to update the selected identifier from this channel.")
        self.train_hint.setObjectName("hint")
        self.train_hint.setWordWrap(True)
        side_col.addWidget(self.train_hint)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Unit", "Spikes", "Hz", "Label"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setItemDelegate(_UnitDelegate(self.table))
        self.table.setFocusPolicy(Qt.StrongFocus)
        self.table.itemSelectionChanged.connect(self._on_table)
        side_col.addWidget(self.table, 1)
        labels = QHBoxLayout()
        for name in ("good", "mua", "noise"):
            btn = QPushButton(name.capitalize())
            btn.clicked.connect(lambda _=False, n=name: self._label(n))
            labels.addWidget(btn)
        side_col.addLayout(labels)
        combine = QPushButton("Combine selected")
        combine.setToolTip("Shift+click rows, then combine those units into one")
        combine.clicked.connect(self._combine)
        side_col.addWidget(combine)
        combine_hint = QLabel("Shift+click to select more than one unit.")
        combine_hint.setObjectName("hint")
        combine_hint.setWordWrap(True)
        side_col.addWidget(combine_hint)
        right = QSplitter(Qt.Vertical)
        right.addWidget(self._card("Units", side))
        right.addWidget(self._card("LFP", signal))
        right.setStretchFactor(0, 54)
        right.setStretchFactor(1, 32)
        right.setSizes([540, 320])
        right.splitterMoved.connect(lambda *_args: self._match_split(right, center))
        center.splitterMoved.connect(lambda *_args: self._match_split(center, right))
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([460, 700, 420])
        self._matching_split = False
        outer.addWidget(split, 1)
        self.setStatusBar(QStatusBar())
        self._style()

    def _match_split(self, source, other):
        if self._matching_split:
            return
        self._matching_split = True
        other.setSizes(source.sizes())
        self._matching_split = False

    def _card(self, title, body):
        frame = QFrame()
        frame.setObjectName("card")
        col = QVBoxLayout(frame)
        col.setContentsMargins(8, 8, 8, 8)
        head = QLabel(title)
        head.setObjectName("head")
        col.addWidget(head)
        col.addWidget(body, 1)
        return frame

    def _style(self):
        self.setStyleSheet(f"""
            QMainWindow, QWidget {{ background: {BG}; color: {INK}; font-family: "Segoe UI"; font-size: 12px; }}
            QFrame#card {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 8px; }}
            QLabel#head, QLabel#section {{ color: {INK}; font-size: 13px; font-weight: 600; }}
            QLabel#hint {{ color: {MUTED}; font-size: 11px; }}
            QPushButton {{ background: #1e2936; color: {INK}; border: 1px solid {LINE}; border-radius: 6px; padding: 7px 12px; }}
            QPushButton:hover {{ background: #263445; border-color: #3b4a5c; }}
            QTabBar#pcaTabs::tab {{ background: #12181f; color: {MUTED}; border: 1px solid {LINE}; padding: 4px 16px; margin: 0; }}
            QTabBar#pcaTabs::tab:first {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
            QTabBar#pcaTabs::tab:last {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; border-left: none; }}
            QTabBar#pcaTabs::tab:selected {{ background: {ACCENT}; color: #ffffff; border-color: {ACCENT}; }}
            QTabBar#pcaTabs::tab:hover:!selected {{ background: #263445; color: {INK}; }}
            QListWidget, QTableWidget, QComboBox, QLineEdit {{ background: #12181f; color: {INK}; border: 1px solid {LINE}; border-radius: 6px; padding: 4px; }}
            QComboBox QAbstractItemView {{ background: #12181f; color: {INK}; selection-background-color: #1d4ed8; }}
            QCheckBox {{ color: {INK}; spacing: 8px; padding: 4px 0; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #94a3b8; border-radius: 4px; background: #0f1419; }}
            QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
            QHeaderView::section {{ background: #12181f; color: {MUTED}; border: none; padding: 6px; }}
            QTableWidget::item {{ border: none; outline: none; }}
            QTableWidget::item:selected, QTableWidget::item:focus {{ background: transparent; border: none; outline: none; }}
            QTableWidget#channels {{ gridline-color: #2a3548; }}
            QTableWidget#channels::item:selected {{ background: {ACCENT}; color: #ffffff; }}
            QProgressBar {{ background: #12181f; border: 1px solid {LINE}; border-radius: 4px; min-height: 14px; }}
            QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
            QStatusBar {{ color: {MUTED}; }}
        """)

    def _status(self, text):
        self.statusBar().showMessage(text)

    def _run(self, fn, done, tracked=False):
        worker = _Worker(fn, tracked=tracked)
        self._workers.append(worker)
        if tracked:
            worker.progress.connect(self._report)
        worker.ok.connect(done)
        worker.err.connect(self._fail)
        worker.finished.connect(lambda: self._workers.remove(worker) if worker in self._workers else None)
        worker.start()

    def _report(self, frac, message):
        self.progress.setRange(0, 1000)
        self.progress.setVisible(True)
        self.progress.setValue(int(max(0.0, min(1.0, float(frac))) * 1000))
        self.progress_label.setText(message)
        self._status(message)

    def _busy(self, message):
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.progress_label.setText(message)
        self._status(message)

    def _idle(self):
        self.progress.setRange(0, 1000)
        self.progress.setValue(1000)
        self.progress.setVisible(False)
        self.progress_label.setText("")

    def _fail(self, msg):
        self._idle()
        self._status(msg)
        self._sync_channel_check()
        QMessageBox.warning(self, "SpikeSort Studio", msg)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open recording", "D:\\",
            "Electrophysiology (*.plx *.pl2 *.nwb *.rhd *.rhs *.ns1 *.ns2 *.ns3 *.ns4 *.ns5 *.ns6 *.nev *.ncs *.abf *.smr *.smrx *.edf *.nex *.nex5 *.h5 *.hdf5 *.raw *.brw *.nix *.rec *.set *.mda *.bin *.meta);;All files (*.*)",
        )
        if path:
            self._load(path, "auto")

    def open_folder(self):
        path = QFileDialog.getExistingDirectory(
            self, "Open recording folder", "D:\\",
        )
        if path:
            self._load(path, "auto")

    def open_demo(self):
        self._load("synthetic://demo", "synthetic")

    def _load(self, path, fmt):
        self._status("Opening… a large Plexon file takes several minutes.")
        self.path_label.setText(path)
        self._report(0.01, "Opening the file")

        def work(report):
            core.begin_load()
            try:
                return self._load_work(path, fmt, report)
            finally:
                core.end_load()

        self._run(work, self._opened, tracked=True)

    def _load_work(self, path, fmt, report):
        rec = core.load_recording_with_progress(path, fmt, report)
        report(0.97, "Reading spike snippets stored in the file")
        snip = core.import_existing_spikes(rec["id"]) if fmt != "synthetic" else None
        if snip is None:
            sorting = next(s for s in core.SORTINGS.values() if s.recording_id == rec["id"])
            snip = {"sorting_id": sorting.id}
        report(0.98, "Identifying units on each channel")
        summary = core.auto_label_units(snip["sorting_id"], progress=report)
        if identifier.load_identifier():
            report(0.995, "Applying the saved identifier")
            identifier.apply_identifier(snip["sorting_id"])
        else:
            identifier.apply_teacher(snip["sorting_id"])
        events = core.list_events(rec["id"])
        units = core.list_units(snip["sorting_id"])
        return {
            "recording": rec, "sorting_id": snip["sorting_id"],
            "events": events, "units": units, "identified": summary,
        }

    def _opened(self, payload):
        self.recording_id = payload["recording"]["id"]
        self.sorting_id = payload["sorting_id"]
        self.units = payload["units"]
        self.events = payload["events"]
        self.event_box.blockSignals(True)
        self.event_box.clear()
        if self.events:
            for event in self.events:
                self.event_box.addItem(f"{event['name']}  ({event['n_events']})", event["index"])
        else:
            self.event_box.addItem("No TTL / event channel", -1)
        self.event_box.blockSignals(False)
        names = []
        for unit in self.units:
            channel = unit.get("channel") or core._channel_of(core.SORTINGS[self.sorting_id], unit["unit_id"])
            unit["channel"] = channel
            if channel not in names:
                names.append(channel)
        self._fill_channels()
        self._fill_table()
        rec = payload["recording"]
        core.publish_session(self.recording_id, self.sorting_id, self.agent_url or None, self.units)
        self._set_streams(core.list_continuous(self.recording_id))
        goods = sum(1 for unit in self.units if unit.get("label") == "good")
        self._status(
            f"{Path(rec['path']).name} · {rec['num_channels']} ch · {rec['sampling_frequency']:.0f} Hz · "
            f"{goods} good · {len(self.units)} units · {len(self.events)} event channels · "
            f"{len(self._streams)} continuous streams"
        )
        self._idle()
        if self.channels.rowCount():
            lead = self.channels.item(max(0, self.channels.currentRow()), 0)
            name = lead.data(Qt.UserRole) if lead is not None else None
            if name:
                self._on_channel(name)

    def _fill_table(self):
        shown = [u for u in self.units if self.channel in (None, "all", u.get("channel"))]
        self.table.blockSignals(True)
        self.table.setRowCount(len(shown))
        goods = sum(1 for u in self.units if u.get("label") == "good")
        self.counts.setText(f"{goods} good · {len(self.units)} units")
        for row, unit in enumerate(shown):
            rate = unit.get("firing_rate_hz")
            label = unit.get("label") or ""
            prob = unit.get("probability_good")
            if unit.get("label_source") == "teacher":
                label = f"{label} · saved" if label else "saved"
                if prob is not None:
                    label = f"{label} {prob:.2f}"
            elif prob is not None:
                label = f"{label} {prob:.2f}"
            values = [
                unit.get("name") or unit["unit_id"],
                str(unit.get("n_spikes", "")),
                "" if rate is None else f"{rate:.2f}",
                label,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, unit["unit_id"])
                self.table.setItem(row, col, item)
        self.table.blockSignals(False)
        self.table.resizeColumnsToContents()
        self._paint_rows()

    def _paint_rows(self):
        if not hasattr(self, "table"):
            return
        picked = set(self._selected_ids()) if self.table.rowCount() else set()
        if self.selected:
            picked.add(self.selected)
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            lead = self.table.item(row, 0)
            if lead is None:
                continue
            unit_id = lead.data(Qt.UserRole)
            color = QColor(self._display_color(unit_id))
            marked = unit_id in picked
            for col in range(self.table.columnCount()):
                cell = self.table.item(row, col)
                if cell is None:
                    continue
                if marked:
                    cell.setBackground(color)
                    cell.setForeground(QColor("#0b1220"))
                else:
                    cell.setBackground(QColor("#12181f"))
                    cell.setForeground(color if col in (0, 3) else QColor(INK))
        self.table.blockSignals(False)

    def _fill_channels(self):
        keep = self.channel
        groups = {}
        order = []
        for unit in self.units:
            name = unit.get("channel") or "all"
            if name not in groups:
                order.append(name)
                groups[name] = []
            groups[name].append(unit)
        self.channels.blockSignals(True)
        self.channels.setRowCount(len(order) or 1)
        chosen = 0
        for row, name in enumerate(order or ["all"]):
            units = groups.get(name, [])
            counts = {"good": 0, "mua": 0, "noise": 0}
            for unit in units:
                label = unit.get("label")
                if label in counts:
                    counts[label] += 1
            waveforms = sum(int(unit.get("n_spikes") or 0) for unit in units)
            values = [name, counts["good"], counts["mua"], counts["noise"], len(units), f"{waveforms:,}"]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setData(Qt.UserRole, name)
                if col:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.channels.setItem(row, col, item)
            if name == keep:
                chosen = row
        if self.channels.rowCount():
            self.channels.setCurrentCell(chosen, 0)
        self.channels.blockSignals(False)
        self._paint_channels()

    def _paint_channels(self):
        for row in range(self.channels.rowCount()):
            lead = self.channels.item(row, 0)
            selected = lead is not None and lead.data(Qt.UserRole) == self.channel
            for col in range(self.channels.columnCount()):
                cell = self.channels.item(row, col)
                if cell is None:
                    continue
                if selected:
                    cell.setBackground(QColor(ACCENT))
                    cell.setForeground(QColor("#ffffff"))
                else:
                    cell.setBackground(QColor("#12181f"))
                    cell.setForeground(QColor(INK))

    def _on_channel_table(self):
        row = self.channels.currentRow()
        if row < 0:
            return
        lead = self.channels.item(row, 0)
        if lead is None:
            return
        name = lead.data(Qt.UserRole)
        if name == self.channel:
            self._paint_channels()
            return
        self._on_channel(name)

    def _on_channel(self, name):
        if not name or not self.sorting_id:
            return
        self.channel = name
        self._paint_channels()
        self._fill_table()
        self._follow_lfp(name)
        self._set_train_box(False)
        self._sync_channel_hint()
        self._busy(f"Reading {name}…")
        sorting_id = self.sorting_id
        channel = name
        self._channel_token += 1
        token = self._channel_token

        def work():
            pca = core.channel_pca(sorting_id, channel)
            sorting = core.SORTINGS[sorting_id]
            ids = [u for u in sorting.unit_ids if core._channel_of(sorting, u) == channel]
            previews = [core.unit_preview(sorting_id, uid, max_waveforms=WAVE_CAP) for uid in ids]
            return {"pca": pca, "previews": previews, "token": token}

        self._run(work, self._cache_channel)

    def _cache_channel(self, payload):
        if payload.get("token") != self._channel_token:
            return
        self._view = payload
        self._idle()
        self._show_channel(payload)

    def _show_channel(self, payload):
        labels = {u["unit_id"]: u.get("label") for u in self.units}
        units = payload["pca"]["units"]
        if not self.selected or self.selected not in {u["unit_id"] for u in units}:
            self.selected = units[0]["unit_id"] if units else None
        picked = set(self._selected_ids())
        if self.selected:
            picked.add(self.selected)
        for unit in units:
            unit["draw_color"] = self._display_color(unit["unit_id"], labels.get(unit["unit_id"]))
        mode = self._pca_mode()
        if mode == "2D":
            title = f"PC1 {payload['pca'].get('pc1_var', 0)}%   PC2 {payload['pca'].get('pc2_var', 0)}%"
        else:
            title = (
                f"PC1 {payload['pca'].get('pc1_var', 0)}%   "
                f"PC2 {payload['pca'].get('pc2_var', 0)}%   "
                f"PC3 {payload['pca'].get('pc3_var', 0)}%"
            )
        self.pca.show_units(units, self.selected, title, mode, picked)
        self._paint_rows()
        packs = []
        ms = 0.8
        for preview in payload["previews"]:
            color = self._display_color(preview["unit_id"], labels.get(preview["unit_id"]))
            packs.append((preview["unit_id"], color, preview["waveforms"]))
            if preview.get("waveform_ms"):
                ms = preview["waveform_ms"]
        self.waves.set_data(packs, self.selected, ms)
        self._show_isi()
        self._refresh_peth()

    def _pca_mode(self):
        return self.pca_tabs.tabText(self.pca_tabs.currentIndex())

    def _set_pca_mode(self):
        if self._view:
            self._show_channel(self._view)

    def _on_table(self):
        item = self.table.currentItem()
        if item is None or not self._view:
            return
        self.selected = item.data(Qt.UserRole)
        self._paint_rows()
        self._show_channel(self._view)

    def _selected_unit(self):
        return next((u for u in self.units if u["unit_id"] == self.selected), None)

    def _display_color(self, unit_id, label=None):
        """Color shared by the PCA cloud, the unit list, and the plots.

        A good unit keeps its own color. Noise and every other label are grey.
        """
        if not unit_id:
            return GREY
        if label is None:
            unit = next((u for u in self.units if u["unit_id"] == unit_id), None)
            label = (unit or {}).get("label")
        if label == "good":
            return core._unit_color(unit_id)
        return GREY

    def _show_isi(self):
        if not self.sorting_id or not self.selected:
            return
        isi = core._isi_histogram(core.SORTINGS[self.sorting_id].spike_trains.get(self.selected, []), max_ms=200.0)
        counts = isi["counts"]
        centers = [(i + 0.5) * isi["bin_ms"] / 1000.0 for i in range(len(counts))]
        self.isi.set_bars(
            centers, counts, caption="0–50 ms · dashed line at 2 ms · scroll widens the time axis",
            color=self._display_color(self.selected), mark_at=0.002, x_scroll=True,
        )

    def _refresh_peth(self):
        if not self.sorting_id or not self.selected:
            return
        index = self.event_box.currentData()
        if index is None or int(index) < 0:
            self.peth.set_bars([], [], caption="This file has no TTL events")
            return
        sorting_id, unit_id, event_index = self.sorting_id, self.selected, int(index)

        def work():
            return core.unit_peth(sorting_id, unit_id, event_index, pre_s=1.0, post_s=2.0, bin_s=0.01)

        self._run(work, self._show_peth)

    def _show_peth(self, peth):
        name = self.event_box.currentText()
        self.peth.set_bars(
            peth["centers_s"], peth.get("rate_hz") or peth["mean_count"],
            errors=peth.get("sem_count"),
            caption=f"all {peth.get('n_spikes', 0):,} spikes · {peth['n_events']} events · 10 ms",
            zero_at=0.0,
            color=self._display_color(peth.get("unit_id") or self.selected),
        )

    def _label(self, label):
        if not self.sorting_id or not self.selected:
            return
        ids = self._selected_ids() or [self.selected]
        core.label_units(self.sorting_id, ids, label)
        wanted = set(ids)
        for unit in self.units:
            if unit["unit_id"] in wanted:
                unit["label"] = label
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            lead = self.table.item(row, 0)
            if lead is None or lead.data(Qt.UserRole) not in wanted:
                continue
            cell = self.table.item(row, 3)
            if cell is not None:
                cell.setText(label)
        self.table.blockSignals(False)
        goods = sum(1 for unit in self.units if unit.get("label") == "good")
        self.counts.setText(f"{goods} good · {len(self.units)} units")
        self._fill_channels()
        if self._view:
            self._show_channel(self._view)
        else:
            self._paint_rows()

    def train_identifier(self):
        if not self.sorting_id:
            self._status("Open a file first.")
            return
        self._status("Training the recurrent identifier…")
        sorting_id = self.sorting_id
        self._run(lambda: identifier.train_identifier(sorting_id), self._trained)

    def _trained(self, card):
        held = card.get("held_out_good_agreement")
        self._status(
            f"Identifier saved · {card['n']} units · loss {card['train_loss']} · held-out {held}"
        )
        QMessageBox.information(
            self, "Identifier saved",
            f"Saved {card['file']}\n{card['n']} labeled waveforms · held-out agreement {held}",
        )

    def apply_identifier(self):
        if not self.sorting_id:
            return
        sorting_id = self.sorting_id

        def work():
            result = identifier.apply_identifier(sorting_id)
            return {"units": core.list_units(sorting_id), "detail": result.get("detail") or {}, "result": result}

        self._run(work, self._applied)

    def _applied(self, payload):
        self.units = payload["units"]
        self._stamp_model(payload.get("detail") or {})
        self._fill_channels()
        self._fill_table()
        if self._view:
            self._show_channel(self._view)
        manual = payload["result"].get("n_manual", 0)
        self._status(f"Identifier applied. {manual} saved manual labels kept. Other units use the current weights.")

    def _refresh_identifiers(self):
        catalog = identifier.list_identifiers()
        self.identifier_box.blockSignals(True)
        current = self.identifier_name.text().strip()
        self.identifier_box.clear()
        self.identifier_box.addItems(catalog.get("names") or [])
        active = current or catalog.get("active")
        if active:
            index = self.identifier_box.findText(active)
            if index >= 0:
                self.identifier_box.setCurrentIndex(index)
            self.identifier_name.setText(active)
        self.identifier_box.blockSignals(False)

    def _pick_identifier(self, name):
        if not name:
            return
        self.identifier_name.setText(name)
        try:
            identifier.activate(name)
        except Exception as exc:
            self._status(str(exc))
            return
        self._sync_channel_hint()
        self._status(f"Identifier {name}")

    def _save_identifier_as(self):
        name = self.identifier_name.text().strip()
        if not name:
            self._status("Type a name, then save the identifier.")
            return
        try:
            card = identifier.save_as(name)
        except Exception as exc:
            QMessageBox.warning(self, "SpikeSort Studio", str(exc))
            return
        self._refresh_identifiers()
        self._status(f"Saved identifier {card['name']}")

    def _set_train_box(self, checked):
        if not hasattr(self, "train_channel"):
            return
        self._syncing_check = True
        self.train_channel.blockSignals(True)
        self.train_channel.setChecked(bool(checked))
        self.train_channel.blockSignals(False)
        self._syncing_check = False
        self.train_channel.update()

    def _sync_channel_check(self):
        """A channel change always clears the box. The hint says whether it was trained before."""
        self._set_train_box(False)
        self._sync_channel_hint()

    def _sync_channel_hint(self):
        if not hasattr(self, "train_hint"):
            return
        name = self.identifier_name.text().strip() or identifier.active_name() or "identifier"
        try:
            used = identifier.channels_used(name)
        except Exception:
            used = []
        if self.channel and self.channel in used:
            self.train_hint.setText(f"{self.channel} is already in {name}. Check the box to update it again.")
        else:
            self.train_hint.setText("Check this to update the selected identifier from this channel.")

    def _train_channel_toggled(self, checked):
        if self._syncing_check or not self.sorting_id or not self.channel:
            return
        self._train_token += 1
        token = self._train_token
        name = self.identifier_name.text().strip() or "identifier"
        channel = self.channel
        sorting_id = self.sorting_id
        self._busy(f"Updating {name} from {channel}…")

        def work():
            if checked:
                card = identifier.include_channel(sorting_id, channel, name)
            else:
                card = identifier.exclude_channel(channel, name)
            sorting = core.SORTINGS[sorting_id]
            before = {uid: sorting.labels.get(uid) for uid in sorting.unit_ids}
            applied = identifier.apply_identifier(sorting_id)
            changed = sum(1 for uid, label in applied["labels"].items() if before.get(uid) != label)
            return {
                "card": card, "token": token, "channel": channel, "changed": changed,
                "manual": applied.get("n_manual", 0),
                "units": core.list_units(sorting_id), "detail": applied.get("detail") or {},
            }

        self._run(work, self._identifier_updated)

    def _stamp_model(self, detail):
        for unit in self.units:
            info = detail.get(unit["unit_id"]) or {}
            if not info:
                continue
            unit["label"] = info.get("label", unit.get("label"))
            unit["label_source"] = info.get("source")
            unit["probability_good"] = info.get("probability_good")

    def _identifier_updated(self, payload):
        card = payload["card"]
        self._idle()
        self._refresh_identifiers()
        if payload.get("token") != self._train_token or payload.get("channel") != self.channel:
            self._set_train_box(False)
        self._sync_channel_hint()
        if payload.get("units"):
            self.units = payload["units"]
            self._stamp_model(payload.get("detail") or {})
            self._fill_channels()
            self._fill_table()
            if self._view:
                self._show_channel(self._view)
        changed = payload.get("changed", 0)
        manual = payload.get("manual", 0)
        if changed:
            self._status(f"{card.get('name')} updated. {changed} units relabeled. {manual} saved manual labels kept.")
        else:
            self._status(
                f"{card.get('name')} weights updated from {payload.get('channel')}. "
                f"No label changed: {manual} units keep your saved manual labels, and the others stayed on the same side of the threshold. "
                f"The score next to each label is the new probability."
            )

    def _selected_ids(self):
        ids = []
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.isSelected():
                ids.append(item.data(Qt.UserRole))
        return ids

    def _combine(self):
        ids = self._selected_ids()
        if len(ids) < 2:
            self._status("Select two or more units on this channel, then combine them.")
            return
        sorting_id = self.sorting_id

        def work():
            result = core.combine_units(sorting_id, ids)
            return result, core.list_units(sorting_id)

        self._run(work, self._combined)

    def _combined(self, payload):
        result, units = payload
        self.units = units
        self.selected = result["unit_id"]
        self._fill_table()
        self._view = None
        if self.channel:
            self._on_channel(self.channel)
        self._status(f"Combined into {result['unit_id']} · {result['n_spikes']} spikes")

    def export(self):
        if not self.sorting_id:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Export")
        dialog.setMinimumWidth(460)
        form = QVBoxLayout(dialog)
        form.setSpacing(8)
        title = QLabel("Export spike times")
        title.setObjectName("section")
        form.addWidget(title)
        note = QLabel("Timestamps are always included. Noise, waveforms, PCA, and LFP stay out until you check them.")
        note.setWordWrap(True)
        note.setObjectName("hint")
        form.addWidget(note)
        form.addWidget(QLabel("Format"))
        formats = QComboBox()
        formats.addItems(["Excel (.xlsx)", "MATLAB (.mat)", "CSV", "JSON", "NumPy folder", "Phy folder"])
        form.addWidget(formats)
        noise = QCheckBox("Include noise units")
        waves = QCheckBox("Include every waveform")
        waves.setToolTip("Writes all snippets for each exported unit, not a sample")
        pca = QCheckBox("Include PCA values for each unit")
        pca.setToolTip("Adds the PC1, PC2, and PC3 centroid of each unit")
        lfp_box = QCheckBox("Include LFP")
        lfp_box.setToolTip("Adds the low-pass continuous traces for the time range. A long recording is downsampled.")
        for box in (noise, waves, pca, lfp_box):
            form.addWidget(box)
        sorting = core.SORTINGS[self.sorting_id]
        rec = core.RECORDINGS.get(sorting.recording_id)
        duration = float(rec.duration_s) if rec else 0.0
        form.addWidget(QLabel(f"Time range in seconds. The whole recording is 0 – {duration:.3f}."))
        time_row = QHBoxLayout()
        start_box = QDoubleSpinBox()
        end_box = QDoubleSpinBox()
        for box in (start_box, end_box):
            box.setDecimals(3)
            box.setRange(0, max(duration, 0.001))
            box.setSuffix(" s")
        start_box.setValue(0)
        end_box.setValue(duration)
        start_box.setToolTip("First spike time to include")
        end_box.setToolTip("Last spike time to include")
        time_row.addWidget(QLabel("From"))
        time_row.addWidget(start_box)
        time_row.addWidget(QLabel("to"))
        time_row.addWidget(end_box)
        form.addLayout(time_row)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addWidget(buttons)
        if dialog.exec() != QDialog.Accepted:
            return
        choice = formats.currentText()
        include_noise = noise.isChecked()
        include_waveforms = waves.isChecked()
        include_pca = pca.isChecked()
        include_lfp = lfp_box.isChecked()
        t_start = float(start_box.value())
        t_end = float(end_box.value())
        kind = {
            "Excel (.xlsx)": ("xlsx", "xlsx"),
            "MATLAB (.mat)": ("mat", "mat"),
            "CSV": ("csv", "csv"),
            "JSON": ("json", "json"),
        }.get(choice)
        sorting_id = self.sorting_id
        stem = core.export_stem(sorting_id)
        folder = Path(rec.path).parent if rec and rec.path and not str(rec.path).startswith("synthetic") else Path.home()
        if kind is None:
            parent = QFileDialog.getExistingDirectory(self, "Export folder", str(folder))
            if not parent:
                return
            fmt = "phy" if "Phy" in choice else "npy"
            path = str(Path(parent) / stem)
        else:
            fmt, suffix = kind
            path, _ = QFileDialog.getSaveFileName(self, "Export", str(folder / f"{stem}.{suffix}"))
        if not path:
            return
        self._busy("Writing the export…")
        self._run(
            lambda: core.export_sorting(
                sorting_id, fmt, path, include_noise, include_waveforms, include_pca, t_start, t_end, include_lfp
            ),
            lambda res: self._idle() or self._status(
                f"Wrote {res['exported_to']} · {res['n_units']} units · "
                f"{'entire recording' if res.get('t_start') is None else str(res['t_start']) + '–' + str(res['t_end']) + ' s'}"
            ),
        )

    def _set_streams(self, streams):
        self._streams = list(streams or [])
        self.stream_box.blockSignals(True)
        self.cont_channel.blockSignals(True)
        self.stream_box.clear()
        for spec in self._streams:
            self.stream_box.addItem(
                f"{spec['name']}   {spec['kind']}   {spec['sampling_frequency']:.0f} Hz",
                spec["index"],
            )
        self.stream_box.blockSignals(False)
        self.cont_channel.blockSignals(False)
        if self._streams:
            self._stream_changed()
        else:
            self.trace.set_trace([], [], "This file has no continuous stream")

    def _follow_lfp(self, spike_channel):
        """Show the continuous channel with the same electrode number as the spike channel."""
        target = _channel_number(spike_channel)
        if target is None or not self._streams:
            return
        current = self.stream_box.currentIndex()
        order = [current] if current >= 0 else []
        order += [i for i, spec in enumerate(self._streams) if spec.get("kind") == "lfp" and i not in order]
        order += [i for i in range(len(self._streams)) if i not in order]
        for stream_index in order:
            names = self._streams[stream_index].get("channels") or []
            match = next((name for name in names if _channel_number(name) == target), None)
            if match is None:
                continue
            if self.stream_box.currentIndex() != stream_index:
                self.stream_box.blockSignals(True)
                self.stream_box.setCurrentIndex(stream_index)
                self.stream_box.blockSignals(False)
                self._fill_stream_channels(match, reset_time=True)
                return
            found = self.cont_channel.findText(match)
            if found >= 0 and self.cont_channel.currentIndex() != found:
                self.cont_channel.setCurrentIndex(found)
            elif found >= 0:
                self._read_trace()
            return

    def _stream_changed(self):
        self._fill_stream_channels(None, reset_time=True)

    def _fill_stream_channels(self, preferred, reset_time):
        index = self.stream_box.currentIndex()
        if index < 0 or index >= len(self._streams):
            return
        spec = self._streams[index]
        self.cont_channel.blockSignals(True)
        self.cont_channel.clear()
        for name in spec.get("channels") or []:
            self.cont_channel.addItem(name)
        if self.cont_channel.count() == 0:
            self.cont_channel.addItem("0")
        if preferred:
            found = self.cont_channel.findText(preferred)
            if found >= 0:
                self.cont_channel.setCurrentIndex(found)
        self.cont_channel.blockSignals(False)
        duration = float(spec.get("duration_s") or 0)
        self.trace_start.blockSignals(True)
        self.trace_stop.blockSignals(True)
        self.trace_start.setRange(0, max(duration, 0))
        self.trace_stop.setRange(0, max(duration, 0))
        if reset_time or self.trace_stop.value() <= self.trace_start.value():
            self.trace_start.setValue(0)
            self.trace_stop.setValue(min(2.0, duration) if duration else 2.0)
        self.trace_start.blockSignals(False)
        self.trace_stop.blockSignals(False)
        self._read_trace()

    def _read_trace(self):
        if not self.recording_id or not self._streams:
            return
        index = self.stream_box.currentIndex()
        if index < 0:
            return
        spec = self._streams[index]
        channel = self.cont_channel.currentText() or 0
        start = float(self.trace_start.value())
        stop = float(self.trace_stop.value())
        self._trace_token += 1
        token = self._trace_token
        recording_id = self.recording_id

        def work():
            data = core.read_continuous(recording_id, spec["index"], channel, start, stop, max_points=2000)
            data["token"] = token
            return data

        self._run(work, self._show_trace)

    def _show_trace(self, data):
        if data.get("token") != self._trace_token:
            return
        units = data.get("units") or ""
        self.trace.set_trace(
            data.get("times_s") or [],
            data.get("values") or [],
            f"{data.get('stream')} · {data.get('channel')} · {data.get('kind')} · {data.get('sampling_frequency'):.0f} Hz {units}",
        )


def main():
    from . import agent_api
    port = agent_api.start()
    app = QApplication(sys.argv)
    app.setApplicationName("SpikeSort Studio")
    window = MainWindow()
    if port:
        window.agent_url = f"http://127.0.0.1:{port}"
        window.setWindowTitle(f"SpikeSort Studio   ·   agent {window.agent_url}")
        window._status(f"Agents use {window.agent_url}   ·   Open a file to review units.")
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
