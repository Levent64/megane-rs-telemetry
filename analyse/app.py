"""Graphical interface (PySide6 + pyqtgraph) to analyze a track.

Run with:  python -m analyse [file.csv|file.txt]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QLinearGradient, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QFileDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QMainWindow, QMessageBox, QPushButton, QSplitter,
    QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .laps import FinishLine, Lap, auto_line, detect_laps, lap_path, line_at
from .loader import Track, load

# ---------------------------------------------------------------------------
# Look and feel
# ---------------------------------------------------------------------------
BG, PANEL, BORDER = "#0b0f14", "#121923", "#1f2a37"
TEXT, MUTED, ACCENT = "#e5e7eb", "#94a3b8", "#f97316"
BLUE, GREEN, PURPLE = "#3b82f6", "#22c55e", "#c084fc"   # purple = best lap

# Speed colours: blue (slow) -> green -> yellow -> orange (fast)
CMAP = pg.ColorMap(
    [0.0, 0.25, 0.5, 0.75, 1.0],
    [(59, 130, 246), (20, 184, 166), (34, 197, 94), (250, 204, 21), (249, 115, 22)],
)

STYLE = f"""
QMainWindow, QWidget#root {{ background: {BG}; }}
QLabel {{ color: {TEXT}; }}
QFrame#panel, QFrame#tile, QFrame#readout {{
    background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QLabel#title {{ font-size: 15px; font-weight: 700; letter-spacing: 2px; }}
QLabel#subtitle {{ color: {MUTED}; font-size: 12px; }}
QLabel#caption {{ color: {MUTED}; font-size: 11px; letter-spacing: 1px; }}
QLabel#value {{ font-size: 28px; font-weight: 700; }}
QLabel#unit {{ color: {MUTED}; font-size: 13px; }}
QLabel#readout_value {{ font-size: 16px; font-weight: 600; }}
QLabel#chip {{ background: {BORDER}; border-radius: 10px; padding: 3px 10px;
              font-size: 12px; font-weight: 700; }}
QPushButton {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER};
              border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:checked {{ background: {TEXT}; color: {BG}; }}
QTableWidget {{ background: {PANEL}; color: {TEXT}; border: none; gridline-color: {PANEL};
               selection-background-color: {BORDER}; selection-color: {TEXT}; }}
QTableWidget::item {{ padding: 2px 6px; border-bottom: 1px solid {BORDER}; }}
QHeaderView::section {{ background: {PANEL}; color: {MUTED}; border: none;
                       border-bottom: 1px solid {BORDER}; padding: 4px 6px;
                       font-size: 11px; letter-spacing: 1px; }}
"""


def num(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}"


def duration_text(seconds: float) -> str:
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def lap_text(seconds: float) -> str:
    """Lap time as m:ss.s  (e.g. 1:23.4)."""
    tenths = int(round(seconds * 10))
    m, rest = divmod(tenths, 600)
    return f"{m}:{rest / 10:04.1f}"


def round_number(x: float) -> float:
    """Round up to 1, 2 or 5 x 10^n (for a readable scale bar)."""
    power = 10 ** np.floor(np.log10(x))
    for k in (1, 2, 5, 10):
        if x <= k * power:
            return float(k * power)
    return float(10 * power)


# ---------------------------------------------------------------------------
# Small widgets
# ---------------------------------------------------------------------------
class Tile(QFrame):
    """A big number with its caption (e.g. DISTANCE  135 m)."""

    def __init__(self, caption: str, color: str = TEXT):
        super().__init__()
        self.setObjectName("tile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(2)
        label = QLabel(caption.upper())
        label.setObjectName("caption")
        row = QHBoxLayout()
        row.setSpacing(6)
        self._value = QLabel("–")
        self._value.setObjectName("value")
        self._value.setStyleSheet(f"color: {color};")
        self._unit = QLabel("")
        self._unit.setObjectName("unit")
        row.addWidget(self._value)
        row.addWidget(self._unit, 0, Qt.AlignBottom)
        row.addStretch()
        layout.addWidget(label)
        layout.addLayout(row)

    def set(self, value: str, unit: str = ""):
        self._value.setText(value)
        self._unit.setText(unit)


class Readout(QWidget):
    """A small caption / value pair in the selected-point bar."""

    def __init__(self, caption: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        label = QLabel(caption.upper())
        label.setObjectName("caption")
        self.value = QLabel("–")
        self.value.setObjectName("readout_value")
        layout.addWidget(label)
        layout.addWidget(self.value)


class SpeedBar(QWidget):
    """Colour legend: blue -> orange gradient with min and max speeds."""

    def __init__(self):
        super().__init__()
        self.vmin, self.vmax = 0.0, 1.0
        self.setFixedHeight(34)

    def set_range(self, vmin: float, vmax: float):
        self.vmin, self.vmax = vmin, vmax
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        gradient = QLinearGradient(0, 0, w, 0)
        for pos in (0, .25, .5, .75, 1):
            c = CMAP.map(pos, mode="byte")
            gradient.setColorAt(pos, QColor(int(c[0]), int(c[1]), int(c[2])))
        p.setBrush(gradient)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(0, 4, w, 8, 4, 4)
        p.setPen(QColor(MUTED))
        p.drawText(0, 16, w, 16, Qt.AlignLeft | Qt.AlignVCenter, f"{num(self.vmin)} km/h")
        p.drawText(0, 16, w, 16, Qt.AlignRight | Qt.AlignVCenter, f"{num(self.vmax)} km/h")


def panel(title: str, hint: str = "") -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    """Rounded frame with a title. Returns (frame, content layout, header layout)."""
    frame = QFrame()
    frame.setObjectName("panel")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    header = QHBoxLayout()
    label = QLabel(title.upper())
    label.setObjectName("caption")
    label.setStyleSheet(f"color: {TEXT}; font-weight: 700;")
    header.addWidget(label)
    if hint:
        sub = QLabel(hint)
        sub.setObjectName("subtitle")
        header.addWidget(sub)
    header.addStretch()
    layout.addLayout(header)
    return frame, layout, header


def plot_widget(**options) -> pg.PlotWidget:
    """A PlotWidget styled for this application."""
    pw = pg.PlotWidget(background=PANEL, **options)
    pw.setMenuEnabled(False)
    pw.getPlotItem().hideButtons()
    for name in ("left", "bottom"):
        axis = pw.getAxis(name)
        axis.setPen(pg.mkPen(MUTED))
        axis.setTextPen(pg.mkPen(MUTED))
    return pw


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Trip analysis")
        self.resize(1360, 860)
        self.setAcceptDrops(True)
        self.track: Track | None = None
        self.idx = 0
        self.locked = False
        self._updating = False   # avoids loops between the two vertical cursors
        self.line: FinishLine | None = None   # start/finish line
        self.manual_line = False              # True once the user placed the line by hand
        self.laps: list[Lap] = []
        self.crossings: list[float] = []      # times the line was crossed
        self.sel_lap: int | None = None       # index in self.laps of the highlighted lap
        self._map_marks: list = []            # items drawn on the map for the line / lap
        self._curve_marks: list = []          # same on the speed and altitude curves

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(12)

        main.addLayout(self._build_header())
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_empty_page())
        self.pages.addWidget(self._build_analysis_page())
        main.addWidget(self.pages, 1)

        QShortcut(QKeySequence.Open, self, activated=self.open_file)

    # ---- construction ------------------------------------------------------------
    def _build_header(self) -> QHBoxLayout:
        layout = QHBoxLayout()
        title = QLabel("TRIP ANALYSIS")
        title.setObjectName("title")
        self.chip = QLabel("")
        self.chip.setObjectName("chip")
        self.chip.hide()
        self.info = QLabel("")
        self.info.setObjectName("subtitle")
        button = QPushButton("Open…  (Ctrl+O)")
        button.clicked.connect(self.open_file)
        layout.addWidget(title)
        layout.addSpacing(10)
        layout.addWidget(self.chip)
        layout.addWidget(self.info)
        layout.addStretch()
        layout.addWidget(button)
        return layout

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addStretch()
        for text, name in (("Drop a file here", "value"),
                           ("STM32 CSV (hhmmss,lat,lon,speed) or GPS Logger TXT — or press Ctrl+O",
                            "subtitle")):
            label = QLabel(text)
            label.setObjectName(name)
            label.setAlignment(Qt.AlignCenter)
            layout.addWidget(label)
        layout.addStretch()
        return page

    def _build_analysis_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        # Summary tiles
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        self.tile_dist, self.tile_duration = Tile("Distance"), Tile("Duration")
        self.tile_mean, self.tile_max = Tile("Average speed"), Tile("Max speed", ACCENT)
        self.tile_laps, self.tile_best = Tile("Laps"), Tile("Best lap", PURPLE)
        for tile in (self.tile_dist, self.tile_duration, self.tile_mean, self.tile_max,
                     self.tile_laps, self.tile_best):
            tiles.addWidget(tile)
        layout.addLayout(tiles)

        # Selected-point bar
        bar = QFrame()
        bar.setObjectName("readout")
        bar_layout = QHBoxLayout(bar)
        bar_layout.setContentsMargins(16, 10, 16, 10)
        self.r_time, self.r_speed = Readout("Time"), Readout("Speed")
        self.r_dist, self.r_alt = Readout("Distance"), Readout("Altitude")
        self.r_pos = Readout("Position")
        self.r_state = QLabel("")
        self.r_state.setObjectName("subtitle")
        for r in (self.r_time, self.r_speed, self.r_dist, self.r_alt, self.r_pos):
            bar_layout.addWidget(r, 1)
        bar_layout.addWidget(self.r_state)
        layout.addWidget(bar)

        # Track map + curves
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        track_frame, track_layout, track_header = panel(
            "Track", "hover the track · click to lock · ← → to step")
        self.btn_auto = QPushButton("Auto line")
        self.btn_auto.setToolTip("Let the program choose the start/finish line")
        self.btn_auto.clicked.connect(self._auto_line)
        self.btn_line = QPushButton("Set start/finish")
        self.btn_line.setCheckable(True)
        self.btn_line.setToolTip("Then click on the track where the line should be")
        self.btn_line.toggled.connect(self._pick_mode_changed)
        track_header.addWidget(self.btn_auto)
        track_header.addWidget(self.btn_line)
        self.p_track = plot_widget()
        self.p_track.hideAxis("left")
        self.p_track.hideAxis("bottom")
        self.p_track.setAspectLocked(True)
        self.p_track.scene().sigMouseMoved.connect(self._hover_track)
        self.p_track.scene().sigMouseClicked.connect(self._click)
        self.speed_bar = SpeedBar()
        track_layout.addWidget(self.p_track, 1)
        track_layout.addWidget(self.speed_bar)

        # Lap table
        lap_header = QHBoxLayout()
        lap_title = QLabel("LAPS")
        lap_title.setObjectName("caption")
        lap_title.setStyleSheet(f"color: {TEXT}; font-weight: 700;")
        self.lap_hint = QLabel("")
        self.lap_hint.setObjectName("subtitle")
        lap_header.addWidget(lap_title)
        lap_header.addWidget(self.lap_hint)
        lap_header.addStretch()
        track_layout.addLayout(lap_header)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["LAP", "TIME", "Δ BEST", "AVG km/h", "MAX km/h"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)    # keep the arrow keys for the track cursor
        self.table.setFixedHeight(150)
        self.table.itemSelectionChanged.connect(self._lap_selected)
        track_layout.addWidget(self.table)
        split.addWidget(track_frame)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        speed_frame, speed_layout, speed_header = panel("Speed")
        self.btn_time, self.btn_dist = QPushButton("Time"), QPushButton("Distance")
        group = QButtonGroup(self)
        for b in (self.btn_time, self.btn_dist):
            b.setCheckable(True)
            group.addButton(b)
            speed_header.addWidget(b)
        self.btn_time.setChecked(True)
        group.buttonClicked.connect(lambda _: self._draw_curves())
        self.p_speed = plot_widget()
        self.p_speed.showGrid(x=False, y=True, alpha=0.12)
        self.p_speed.setLabel("left", "km/h")
        self.p_speed.scene().sigMouseMoved.connect(lambda pos: self._hover_curve(self.p_speed, pos))
        self.p_speed.scene().sigMouseClicked.connect(self._click)
        speed_layout.addWidget(self.p_speed, 1)
        right_layout.addWidget(speed_frame, 3)

        alt_frame, alt_layout, _ = panel("Altitude", "relative to start")
        self.alt_stack = QStackedWidget()
        self.p_alt = plot_widget()
        self.p_alt.showGrid(x=False, y=True, alpha=0.12)
        self.p_alt.setLabel("left", "m")
        self.p_alt.setXLink(self.p_speed)
        self.p_alt.scene().sigMouseMoved.connect(lambda pos: self._hover_curve(self.p_alt, pos))
        self.p_alt.scene().sigMouseClicked.connect(self._click)
        missing = QLabel("No altitude in this file.\n"
                         "(it needs a 5th column: altitude in tenths of a metre, from the GGA sentences)")
        missing.setObjectName("subtitle")
        missing.setAlignment(Qt.AlignCenter)
        self.alt_stack.addWidget(self.p_alt)
        self.alt_stack.addWidget(missing)
        alt_layout.addWidget(self.alt_stack, 1)
        right_layout.addWidget(alt_frame, 2)

        split.addWidget(right)
        split.setSizes([620, 680])
        layout.addWidget(split, 1)

        # One vertical cursor per curve, and the marker on the map
        self.line_speed = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(TEXT, width=1))
        self.line_alt = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(TEXT, width=1))
        self.line_speed.sigPositionChanged.connect(self._line_moved)
        self.line_alt.sigPositionChanged.connect(self._line_moved)
        self.marker = pg.ScatterPlotItem(size=15, symbol="o", pen=pg.mkPen("w", width=2.5),
                                         brush=pg.mkBrush(BLUE))
        return page

    # ---- loading -------------------------------------------------------------------
    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open a recording", "", "GPS data (*.csv *.txt);;All files (*)")
        if path:
            self.load_file(path)

    def load_file(self, path: str):
        try:
            track = load(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Unreadable file", f"{Path(path).name}\n\n{e}")
            return
        self.track = track
        self.idx = 0
        self.locked = False
        self.btn_line.setChecked(False)
        self.manual_line = False
        self.sel_lap = None
        self._apply_line(auto_line(track))
        self.chip.setText(track.source)
        self.chip.show()
        self.info.setText(f"{track.name} · {len(track.t)} points, {num(track.sample_rate)} Hz")
        total = track.total_distance
        if total < 10000:
            self.tile_dist.set(num(total, 0), "m")
        else:
            self.tile_dist.set(num(total / 1000, 2), "km")
        self.tile_duration.set(duration_text(track.duration))
        self.tile_mean.set(num(track.mean_speed), "km/h")
        self.tile_max.set(num(track.max_speed), "km/h")
        self.speed_bar.set_range(float(track.speed.min()), float(track.speed.max()))
        self._draw_track()
        self._draw_curves()
        self.pages.setCurrentIndex(1)
        self.select(0)

    # ---- drawing ---------------------------------------------------------------------
    def _draw_track(self):
        track, p = self.track, self.p_track
        p.clear()
        self._map_marks = []
        # dark outline so the coloured line stands out
        p.addItem(pg.PlotCurveItem(track.x, track.y,
                                   pen=pg.mkPen(BG, width=8, cap=Qt.RoundCap, join=Qt.RoundJoin)))
        # segments coloured by speed (grouped by colour to stay fast)
        v = track.speed
        seg = (v[:-1] + v[1:]) / 2
        vmin, vmax = float(v.min()), float(v.max())
        span = (vmax - vmin) or 1.0
        bins = 48
        klass = np.clip(((seg - vmin) / span * bins).astype(int), 0, bins - 1)
        for c in np.unique(klass):
            i = np.where(klass == c)[0]
            xs, ys = np.empty(2 * len(i)), np.empty(2 * len(i))
            xs[0::2], xs[1::2] = track.x[i], track.x[i + 1]
            ys[0::2], ys[1::2] = track.y[i], track.y[i + 1]
            color = CMAP.map((c + 0.5) / bins, mode="qcolor")
            item = pg.PlotCurveItem(xs, ys, connect="pairs",
                                    pen=pg.mkPen(color, width=4, cap=Qt.RoundCap))
            item.setZValue(2)          # above the lap highlight (z=1), below the line (z=5)
            p.addItem(item)
        # start (green) and finish (white square)
        p.addItem(pg.ScatterPlotItem([track.x[0]], [track.y[0]], size=13,
                                     brush=pg.mkBrush(GREEN), pen=pg.mkPen(BG, width=2)))
        p.addItem(pg.ScatterPlotItem([track.x[-1]], [track.y[-1]], size=13, symbol="s",
                                     brush=pg.mkBrush(TEXT), pen=pg.mkPen(BG, width=2)))
        self.marker.setZValue(10)
        p.addItem(self.marker)
        self._draw_map_marks()
        # scale bar
        extent = max(np.ptp(track.x), np.ptp(track.y), 1.0)
        scale = pg.ScaleBar(round_number(extent / 4), suffix="m",
                            pen=pg.mkPen(TEXT, width=2), brush=pg.mkBrush(TEXT))
        scale.setParentItem(p.getViewBox())
        scale.anchor((1, 1), (1, 1), offset=(-18, -14))
        p.getViewBox().autoRange(padding=0.12)

    def _draw_curves(self):
        track = self.track
        if track is None:
            return
        by_distance = self.btn_dist.isChecked()
        self.xaxis = track.distance if by_distance else track.t
        label = ("Distance", "m") if by_distance else ("Time", "s")
        self._curve_marks = []
        for plot in (self.p_speed, self.p_alt):
            plot.clear()
            plot.setLabel("bottom", *label)

        # speed
        fill = QColor(ACCENT)
        fill.setAlpha(55)
        self.p_speed.plot(self.xaxis, track.speed, pen=pg.mkPen(QColor(ACCENT), width=2),
                          fillLevel=0, brush=fill)
        imax = int(np.argmax(track.speed))
        self.p_speed.addItem(pg.ScatterPlotItem([self.xaxis[imax]], [track.speed[imax]], size=9,
                                                brush=pg.mkBrush(ACCENT), pen=pg.mkPen(BG, width=2)))
        text = pg.TextItem(f"max {num(track.max_speed)} km/h", color=TEXT, anchor=(0.5, 1.4))
        text.setPos(self.xaxis[imax], track.speed[imax])
        self.p_speed.addItem(text)
        self.p_speed.addItem(self.line_speed)
        self.p_speed.setYRange(0, max(track.max_speed * 1.25, 1), padding=0)
        self.p_speed.setXRange(float(self.xaxis[0]), float(self.xaxis[-1]), padding=0.01)

        # altitude
        if track.altitude is None:
            self.alt_stack.setCurrentIndex(1)
        else:
            self.alt_stack.setCurrentIndex(0)
            rel = track.altitude - track.altitude[0]
            fill = QColor(GREEN)
            fill.setAlpha(45)
            self.p_alt.plot(self.xaxis, rel, pen=pg.mkPen(QColor(GREEN), width=2),
                            fillLevel=0, brush=fill)
            self.p_alt.addItem(self.line_alt)
        self._draw_curve_marks()
        self._place_cursors()

    # ---- laps -----------------------------------------------------------------------------
    def _apply_line(self, line: FinishLine | None):
        """Detect the laps for this line and update the tiles and the table (no drawing)."""
        self.line = line
        self.sel_lap = None
        if line is None:
            self.laps, self.crossings = [], []
        else:
            self.laps, self.crossings = detect_laps(self.track, line)
        self._fill_laps()

    def _set_line(self, line: FinishLine | None, manual: bool):
        """Change the line after the file is loaded, and redraw what depends on it."""
        self.manual_line = manual
        self._apply_line(line)
        self._refresh_map_marks()
        self.p_track.getViewBox().autoRange(padding=0.12)   # make sure the whole line is visible
        self._draw_curves()

    def _auto_line(self):
        if self.track is not None:
            self.btn_line.setChecked(False)
            self._set_line(auto_line(self.track), manual=False)

    def _fill_laps(self):
        laps = self.laps
        self.table.blockSignals(True)
        self.table.setRowCount(len(laps))
        if not laps:
            self.tile_laps.set("0")
            self.tile_best.set("–")
            self.table.hide()
            self.lap_hint.setText(
                "No complete lap found. Press “Set start/finish”, then click a spot "
                "the track passes through at least twice.")
            self.table.blockSignals(False)
            return
        self.table.show()
        best = min(laps, key=lambda lap: lap.time)
        self.tile_laps.set(str(len(laps)))
        self.tile_best.set(lap_text(best.time))
        how = "line placed by you" if self.manual_line else "line placed automatically"
        self.lap_hint.setText(f"{how} · click a lap to highlight it")
        for row, lap in enumerate(laps):
            delta = "best" if lap is best else f"+{lap.time - best.time:.1f} s"
            cells = [str(lap.number), lap_text(lap.time), delta,
                     num(lap.mean_speed), num(lap.max_speed)]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter)
                if lap is best:
                    item.setForeground(QColor(PURPLE))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(row, col, item)
        self.table.clearSelection()
        self.table.blockSignals(False)

    def _lap_selected(self):
        rows = self.table.selectionModel().selectedRows()
        self.sel_lap = rows[0].row() if rows else None
        if self.sel_lap is not None and self.track is not None:
            lap = self.laps[self.sel_lap]
            self.select(int(np.searchsorted(self.track.t, lap.t_start)))
        self._refresh_map_marks()
        self._draw_curves()

    def _pick_mode_changed(self, on: bool):
        self.p_track.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.r_state.setText("▶ click on the track to place the start/finish line" if on else
                             ("● locked" if self.locked else ""))

    def _refresh_map_marks(self):
        for item in self._map_marks:
            self.p_track.removeItem(item)
        self._map_marks = []
        self._draw_map_marks()

    def _draw_map_marks(self):
        """Start/finish line and the selected lap, drawn on the map."""
        p, track = self.p_track, self.track
        if track is None:
            return

        def add(item, z):
            item.setZValue(z)
            p.addItem(item)
            self._map_marks.append(item)

        if self.sel_lap is not None:
            x, y = lap_path(track, self.laps[self.sel_lap])
            glow = QColor(PURPLE)
            glow.setAlpha(200)
            add(pg.PlotCurveItem(x, y, pen=pg.mkPen(glow, width=13, cap=Qt.RoundCap,
                                                    join=Qt.RoundJoin)), 1)
        line = self.line
        if line is None:
            return
        (ax, ay), (bx, by) = line.ends
        add(pg.PlotCurveItem([ax, bx], [ay, by], pen=pg.mkPen(TEXT, width=3)), 5)
        tick = line.half_width * 0.5          # short orange tick = direction of travel
        add(pg.PlotCurveItem([line.cx, line.cx + line.dx * tick],
                             [line.cy, line.cy + line.dy * tick],
                             pen=pg.mkPen(ACCENT, width=3)), 5)
        top = (ax, ay) if ay > by else (bx, by)       # label at the upper end of the line
        label = pg.TextItem("S/F", color=TEXT, anchor=(0.5, 1.1))
        label.setPos(*top)
        add(label, 6)

    def _draw_curve_marks(self):
        """Dashed vertical line at every crossing, and a shaded band for the selected lap."""
        track = self.track
        if track is None or self.line is None:
            return
        by_distance = self.btn_dist.isChecked()

        def to_axis(t):
            return float(np.interp(t, track.t, track.distance)) if by_distance else float(t)

        dashed = pg.mkPen(MUTED, width=1, style=Qt.DashLine)
        for plot in (self.p_speed, self.p_alt):
            for t in self.crossings:
                mark = pg.InfiniteLine(pos=to_axis(t), angle=90, movable=False, pen=dashed)
                mark.setZValue(-1)
                plot.addItem(mark)
                self._curve_marks.append(mark)
            if self.sel_lap is not None:
                lap = self.laps[self.sel_lap]
                band = QColor(PURPLE)
                band.setAlpha(45)
                region = pg.LinearRegionItem(values=(to_axis(lap.t_start), to_axis(lap.t_end)),
                                             movable=False, brush=band,
                                             pen=pg.mkPen(PURPLE, width=1))
                region.setZValue(-2)
                plot.addItem(region)
                self._curve_marks.append(region)

    # ---- selected point -----------------------------------------------------------------
    def select(self, i: int):
        track = self.track
        if track is None:
            return
        self.idx = int(np.clip(i, 0, len(track.t) - 1))
        i = self.idx
        self.marker.setData([track.x[i]], [track.y[i]])
        self._place_cursors()
        self.r_time.value.setText(duration_text(track.t[i]))
        self.r_speed.value.setText(f"{num(track.speed[i])} km/h")
        self.r_dist.value.setText(f"{num(track.distance[i], 0)} m")
        if track.altitude is not None:
            self.r_alt.value.setText(f"{track.altitude[i] - track.altitude[0]:+.1f} m")
        else:
            self.r_alt.value.setText("–")
        ns = "N" if track.lat[i] >= 0 else "S"
        ew = "E" if track.lon[i] >= 0 else "W"
        self.r_pos.value.setText(f"{abs(track.lat[i]):.5f}°{ns}  {abs(track.lon[i]):.5f}°{ew}")
        self.r_state.setText("● locked" if self.locked else "")

    def _place_cursors(self):
        if self.track is None or not hasattr(self, "xaxis"):
            return
        self._updating = True
        x = float(self.xaxis[self.idx])
        self.line_speed.setValue(x)
        self.line_alt.setValue(x)
        self._updating = False

    # ---- interaction ---------------------------------------------------------------------
    def _hover_track(self, pos):
        picking = self.btn_line.isChecked()
        if self.track is None or (self.locked and not picking):
            return
        vb = self.p_track.getViewBox()
        if not vb.sceneBoundingRect().contains(pos):
            return
        m = vb.mapSceneToView(pos)
        d = (self.track.x - m.x()) ** 2 + (self.track.y - m.y()) ** 2
        self.select(int(np.argmin(d)))

    def _hover_curve(self, plot, pos):
        if self.track is None or self.locked:
            return
        vb = plot.getViewBox()
        if not vb.sceneBoundingRect().contains(pos):
            return
        self.select(int(np.argmin(np.abs(self.xaxis - vb.mapSceneToView(pos).x()))))

    def _line_moved(self, line):
        if self._updating or self.track is None:
            return
        self.select(int(np.argmin(np.abs(self.xaxis - line.value()))))

    def _click(self, event):
        if self.track is None or event.button() != Qt.LeftButton:
            return
        if self.btn_line.isChecked():        # "Set start/finish" mode: the click places the line
            vb = self.p_track.getViewBox()
            if vb.sceneBoundingRect().contains(event.scenePos()):
                m = vb.mapSceneToView(event.scenePos())
                d = (self.track.x - m.x()) ** 2 + (self.track.y - m.y()) ** 2
                self.btn_line.setChecked(False)
                self._set_line(line_at(self.track, int(np.argmin(d))), manual=True)
            return
        self.locked = not self.locked
        self.r_state.setText("● locked" if self.locked else "")

    def keyPressEvent(self, e):
        if self.track is None:
            return super().keyPressEvent(e)
        step = 10 if e.modifiers() & Qt.ShiftModifier else 1
        if e.key() == Qt.Key_Right:
            self.select(self.idx + step)
        elif e.key() == Qt.Key_Left:
            self.select(self.idx - step)
        elif e.key() == Qt.Key_Home:
            self.select(0)
        elif e.key() == Qt.Key_End:
            self.select(len(self.track.t) - 1)
        else:
            super().keyPressEvent(e)

    # ---- drag and drop ---------------------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.load_file(urls[0].toLocalFile())


def main():
    pg.setConfigOptions(antialias=True, foreground=MUTED, background=PANEL)
    app = QApplication(sys.argv)
    app.setApplicationName("Trip analysis")
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.load_file(sys.argv[1])
    sys.exit(app.exec())
