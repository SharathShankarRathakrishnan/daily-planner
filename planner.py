import sys
import json
import re
import copy
import calendar
import tempfile
from datetime import datetime
from pathlib import Path

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QLabel, QPushButton, QScrollArea, QFrame,
    QDialog, QLineEdit, QComboBox, QShortcut,
    QSizePolicy, QSlider, QSpinBox
)
from PyQt5.QtCore import Qt, QEvent, QTimer
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtGui import (
    QFont, QColor, QPalette, QCursor, QPainter, QLinearGradient,
    QBrush, QPen, QPixmap, QKeySequence
)

# ── Combo-box arrow SVG (written once to temp so Qt can reference it) ─────────
def _make_arrow_path():
    p = Path(tempfile.gettempdir()) / "dp_down_arrow.svg"
    p.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 6">'
        '<path d="M0 0 L5 6 L10 0 Z" fill="#666666"/></svg>'
    )
    return str(p).replace("\\", "/")

_ARROW_PATH = _make_arrow_path()

# ── Default palette ───────────────────────────────────────────────────────────
DEFAULT_THEME = {
    "bg":       "#1a1a2e",
    "surface":  "#16213e",
    "surface2": "#0f3460",
    "accent":   "#e94560",
    "text":     "#eaeaea",
    "text_dim": "#8892a4",
    "border":   "#2a2a4a",
    # Category colours — stored alongside theme so users can customise them
    "cat_physical":  "#378ADD",
    "cat_career":    "#1D9E75",
    "cat_nutrition": "#BA7517",
    "cat_personal":  "#7F77DD",
    "cat_learning":  "#D4537E",
    "cat_winddown":  "#888780",
}

# Mutable at runtime — synced from T after every theme load/save
CAT_COLORS = {
    "physical":  "#378ADD",
    "career":    "#1D9E75",
    "nutrition": "#BA7517",
    "personal":  "#7F77DD",
    "learning":  "#D4537E",
    "winddown":  "#888780",
}
CAT_LABELS = {
    "physical":  "Physical",
    "career":    "Career",
    "nutrition": "Nutrition / Rest",
    "personal":  "Personal",
    "learning":  "Learning",
    "winddown":  "Wind-down",
}

SAVE_FILE  = Path.home() / ".daily_planner_schedule.json"
THEME_FILE = Path.home() / ".daily_planner_theme.json"

def load_theme():
    if THEME_FILE.exists():
        try:
            t = json.loads(THEME_FILE.read_text())
            return {**DEFAULT_THEME, **t}
        except Exception:
            pass
    return dict(DEFAULT_THEME)

def save_theme(t):
    tmp = THEME_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(t, indent=2))
    tmp.replace(THEME_FILE)

T = load_theme()
def th(k): return T[k]

def _sync_cat_colors():
    """Push T's cat_* entries into the live CAT_COLORS dict."""
    for cat in CAT_COLORS:
        key = f"cat_{cat}"
        if key in T:
            CAT_COLORS[cat] = T[key]

_sync_cat_colors()   # apply on startup

# ── Default schedule ──────────────────────────────────────────────────────────
def _default_week():
    """All days start empty — users build their own schedule."""
    return {str(wd): [] for wd in range(7)}

def load_schedule():
    if SAVE_FILE.exists():
        try:
            data = json.loads(SAVE_FILE.read_text())
            # Back-fill any weekday keys that are missing (e.g. first run after update)
            defaults = _default_week()
            for k in defaults:
                if k not in data:
                    data[k] = defaults[k]
            save_schedule(data)
            return data
        except Exception:
            pass
    data = _default_week()
    save_schedule(data)
    return data

def save_schedule(data):
    tmp = SAVE_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(SAVE_FILE)

def date_key(d):    return d.strftime("%Y-%m-%d")
def weekday_key(w): return str(w)

def get_blocks(data, d):
    dk = date_key(d)
    if dk in data:
        return data[dk]
    # Apply the weekday template only to today and future dates —
    # past dates with no explicit save should appear empty.
    if d >= datetime.today().date():
        return copy.deepcopy(data.get(weekday_key(d.weekday()), []))
    return []

def set_blocks(data, d, blocks):
    data[date_key(d)] = blocks
    save_schedule(data)

# ── Duration / time helpers ───────────────────────────────────────────────────
def parse_duration_minutes(dur_str):
    if not dur_str:
        return 30
    s = dur_str.lower().strip()
    hm = re.search(r'(\d+\.?\d*)\s*hr', s)
    mm = re.search(r'(\d+)\s*min', s)
    hours   = float(hm.group(1)) if hm else 0
    minutes = int(mm.group(1))   if mm else 0
    total   = int(hours * 60) + minutes
    return max(1, total)

def time_to_minutes(time_str):
    try:
        h, m = map(int, time_str.split(':'))
        return h * 60 + m
    except Exception:
        return 0

def minutes_to_time(mins):
    h, m = divmod(int(mins), 60)
    return f"{h % 24:02d}:{m:02d}"

# ── Timeline constants ────────────────────────────────────────────────────────
_TL_START   = 0             # 00:00 — show all 24 hours
_TL_END     = 24 * 60       # 24:00 (midnight)
_PX_PER_HR  = 200
_PX_PER_MIN = _PX_PER_HR / 60.0
_TL_H       = int((_TL_END - _TL_START) * _PX_PER_MIN)
_TIME_COL    = 52             # left column width for hour labels
_BLOCK_X     = _TIME_COL + 6
_SNAP_MIN    = 1
_MIN_BLOCK_H = 60             # minimum displayed pixel height for any block
_GAP_RATE    = 2.0            # px per minute for empty stretches between blocks


def _block_dur_min(block, k, visible):
    """Return the display duration (minutes) for block at index k in the visible list."""
    s = time_to_minutes(block["time"])
    if block.get("dur"):
        return min(parse_duration_minutes(block["dur"]), _TL_END - s)
    if k + 1 < len(visible):
        next_s = time_to_minutes(visible[k + 1][1]["time"])
        return max(15, min(next_s - s, _TL_END - s))
    return 60


def _build_piecewise_layout(visible, eff_start):
    """
    Build a piecewise time→y mapping so that:
      • each block occupies max(_MIN_BLOCK_H, natural_height) pixels
      • empty gaps between blocks are compressed to _GAP_RATE px/min
    Returns (t_breaks, y_breaks) — parallel float lists used by _t2y/_y2t.
    """
    segs = []          # list of (t_start, t_end, pixel_height)
    prev = eff_start
    for k, (i, block) in enumerate(visible):
        s = time_to_minutes(block["time"])
        d = _block_dur_min(block, k, visible)
        e = min(s + d, _TL_END)
        if s > prev:                                # gap before this block
            segs.append((prev, s, (s - prev) * _GAP_RATE))
        nat_h = d * _PX_PER_MIN
        segs.append((s, e, max(_MIN_BLOCK_H, nat_h)))
        prev = e
    if prev < _TL_END:                             # trailing empty time
        segs.append((prev, _TL_END, (_TL_END - prev) * _GAP_RATE))
    if not segs:                                   # fallback: no blocks at all
        segs.append((eff_start, _TL_END, (_TL_END - eff_start) * _PX_PER_MIN))
    t_breaks = [float(eff_start)]
    y_breaks = [0.0]
    for (t0, t1, h_px) in segs:
        t_breaks.append(float(t1))
        y_breaks.append(y_breaks[-1] + h_px)
    return t_breaks, y_breaks


# ── Custom colour picker ──────────────────────────────────────────────────────
class ColorPicker(QDialog):
    _GRAD_W = 296
    _GRAD_H = 200

    def __init__(self, initial="#ffffff", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pick Colour")
        self.setFixedWidth(340)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setStyleSheet(f"QDialog{{background:{th('surface')};color:{th('text')};font-size:13px;}}")

        self._h, self._s, self._v = 0, 0, 255
        c = QColor(initial)
        self._h = max(0, c.hsvHue())
        self._s = c.hsvSaturation()
        self._v = c.value()

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(14)

        # ── Gradient square ───────────────────────────────────────────────
        self.grad_lbl = QLabel()
        self.grad_lbl.setFixedSize(self._GRAD_W, self._GRAD_H)
        self.grad_lbl.setStyleSheet("border-radius:10px;")
        self.grad_lbl.setCursor(Qt.CrossCursor)
        self.grad_lbl.mousePressEvent = self._grad_click
        self.grad_lbl.mouseMoveEvent  = self._grad_click
        root.addWidget(self.grad_lbl, alignment=Qt.AlignHCenter)

        # ── Hue slider ────────────────────────────────────────────────────
        self.hue_slider = QSlider(Qt.Horizontal)
        self.hue_slider.setRange(0, 359)
        self.hue_slider.setValue(self._h)
        self.hue_slider.setFixedHeight(22)
        self.hue_slider.setStyleSheet(self._hue_slider_style())
        self.hue_slider.valueChanged.connect(self._hue_changed)
        root.addWidget(self.hue_slider)

        # ── Preview circle + hex input ────────────────────────────────────
        prev_row = QHBoxLayout(); prev_row.setSpacing(10)
        self.preview = QLabel()
        self.preview.setFixedSize(40, 40)
        self.preview.setStyleSheet("border-radius:20px;border:2px solid #e0e0e0;")
        prev_row.addWidget(self.preview)

        hash_lbl = QLabel("#")
        hash_lbl.setStyleSheet(f"color:{th('text_dim')};font-size:15px;font-weight:600;")
        prev_row.addWidget(hash_lbl)

        self.hex_edit = QLineEdit()
        self.hex_edit.setMaxLength(6)
        self.hex_edit.setPlaceholderText("e.g. FF6B35")
        self.hex_edit.setStyleSheet(f"""
            QLineEdit{{background:white;color:#1a1a2e;border:1.5px solid #e0e0e0;
                border-radius:8px;padding:7px 10px;font-size:13px;font-family:monospace;}}
            QLineEdit:focus{{border-color:{th('accent')};}}
        """)
        self.hex_edit.editingFinished.connect(self._hex_changed)
        prev_row.addWidget(self.hex_edit, stretch=1)
        root.addLayout(prev_row)

        # ── R / G / B spinboxes ───────────────────────────────────────────
        spin_style = f"""
            QSpinBox{{background:white;color:#1a1a2e;border:1.5px solid #e0e0e0;
                border-radius:8px;padding:6px 8px;font-size:13px;}}
            QSpinBox:focus{{border-color:{th('accent')};}}
            QSpinBox::up-button,QSpinBox::down-button{{width:0;height:0;border:none;}}
        """
        spin_row = QHBoxLayout(); spin_row.setSpacing(10)

        for label, attr in [("R","spin_r"),("G","spin_g"),("B","spin_b")]:
            col = QVBoxLayout(); col.setSpacing(3)
            cap = QLabel(label)
            cap.setAlignment(Qt.AlignCenter)
            cap.setStyleSheet(f"color:{th('text_dim')};font-size:11px;font-weight:700;"
                              f"letter-spacing:0.5px;")
            spin = QSpinBox()
            spin.setRange(0, 255)
            spin.setStyleSheet(spin_style)
            spin.setAlignment(Qt.AlignCenter)
            setattr(self, attr, spin)
            col.addWidget(cap)
            col.addWidget(spin)
            spin_row.addLayout(col)

        root.addLayout(spin_row)

        # ── Cancel / OK ───────────────────────────────────────────────────
        btn_row = QHBoxLayout(); btn_row.setSpacing(10)
        btn_row.addStretch()

        _cp_btn_ss = (
            f"QPushButton{{background:{th('accent')};color:white;"
            f"border-radius:8px;padding:8px 24px;font-size:13px;font-weight:600;"
            f"border:2px solid transparent;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}"
        )
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setStyleSheet(_cp_btn_ss)
        cancel_btn.clicked.connect(self.reject)

        ok_btn = QPushButton("OK")
        ok_btn.setStyleSheet(_cp_btn_ss)
        ok_btn.clicked.connect(self.accept)

        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)

        self._updating = False
        self.spin_r.valueChanged.connect(self._rgb_changed)
        self.spin_g.valueChanged.connect(self._rgb_changed)
        self.spin_b.valueChanged.connect(self._rgb_changed)
        self._update_all()

    def _hue_slider_style(self):
        stops = "".join(
            f"stop:{i/6:.2f} hsl({int(i*60)},100%,50%)," for i in range(7)
        ).rstrip(",")
        return f"""
            QSlider::groove:horizontal{{height:16px;border-radius:8px;
                background:qlineargradient(x1:0,y1:0,x2:1,y2:0,{stops});}}
            QSlider::handle:horizontal{{width:22px;height:22px;margin:-3px 0;
                border-radius:11px;background:white;border:2px solid #cccccc;}}
        """

    def _hue_changed(self, v):
        self._h = v; self._update_all()

    def _grad_click(self, ev):
        x = max(0, min(ev.x(), self._GRAD_W - 1))
        y = max(0, min(ev.y(), self._GRAD_H - 1))
        self._s = int(x / (self._GRAD_W - 1) * 255)
        self._v = int((1 - y / (self._GRAD_H - 1)) * 255)
        self._update_all()

    def _rgb_changed(self):
        if self._updating: return
        c = QColor(self.spin_r.value(), self.spin_g.value(), self.spin_b.value())
        self._h = max(0, c.hsvHue()); self._s = c.hsvSaturation(); self._v = c.value()
        self._updating = True
        self.hue_slider.setValue(self._h)
        self.hex_edit.setText(c.name()[1:].upper())
        self._draw_gradient(); self._update_preview()
        self._updating = False

    def _hex_changed(self):
        txt = self.hex_edit.text().strip().lstrip("#")
        if len(txt) == 6:
            try:
                c = QColor(f"#{txt}")
                if c.isValid():
                    self._h = max(0, c.hsvHue())
                    self._s = c.hsvSaturation(); self._v = c.value()
                    self._update_all()
            except Exception:
                pass

    def _update_all(self):
        self._updating = True
        c = QColor.fromHsv(self._h, self._s, self._v)
        self.spin_r.setValue(c.red()); self.spin_g.setValue(c.green()); self.spin_b.setValue(c.blue())
        self.hex_edit.setText(c.name()[1:].upper())
        self.hue_slider.setValue(self._h)
        self._draw_gradient(); self._update_preview()
        self._updating = False

    def _draw_gradient(self):
        W, H = self._GRAD_W, self._GRAD_H
        pm = QPixmap(W, H); p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        hue_color = QColor.fromHsv(self._h, 255, 255)
        g = QLinearGradient(0, 0, W, 0)
        g.setColorAt(0, QColor(255, 255, 255)); g.setColorAt(1, hue_color)
        p.fillRect(0, 0, W, H, QBrush(g))
        g2 = QLinearGradient(0, 0, 0, H)
        g2.setColorAt(0, QColor(0, 0, 0, 0)); g2.setColorAt(1, QColor(0, 0, 0, 255))
        p.fillRect(0, 0, W, H, QBrush(g2))
        # circle cursor
        cx = int(self._s / 255 * (W - 1))
        cy = int((1 - self._v / 255) * (H - 1))
        r = 7
        p.setPen(QPen(QColor(255, 255, 255), 2)); p.setBrush(Qt.NoBrush)
        p.drawEllipse(cx - r, cy - r, r * 2, r * 2)
        p.setPen(QPen(QColor(0, 0, 0, 80), 1))
        p.drawEllipse(cx - r - 1, cy - r - 1, r * 2 + 2, r * 2 + 2)
        p.end(); self.grad_lbl.setPixmap(pm)

    def _update_preview(self):
        c = QColor.fromHsv(self._h, self._s, self._v)
        self.preview.setStyleSheet(
            f"background:{c.name()};border-radius:20px;border:2px solid #e0e0e0;")

    def selected_color(self):
        return QColor.fromHsv(self._h, self._s, self._v).name()

# ── Theme editor ──────────────────────────────────────────────────────────────
class ThemeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Customise Theme")
        self.setFixedWidth(380)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.temp = dict(T)
        self.setStyleSheet(f"QDialog{{background:{th('surface')};}} QLabel{{color:{th('text')};font-size:13px;}}")
        layout = QVBoxLayout(self); layout.setSpacing(10); layout.setContentsMargins(20,20,20,20)

        self.swatches = {}

        def _add_swatch_row(key, label):
            row = QHBoxLayout()
            lbl = QLabel(label); lbl.setMinimumWidth(160)
            swatch = QPushButton(); swatch.setFixedSize(100, 28)
            swatch.setCursor(QCursor(Qt.PointingHandCursor))
            self._set_swatch(swatch, self.temp[key])
            swatch.clicked.connect(lambda _, k=key, s=swatch: self._pick(k, s))
            self.swatches[key] = swatch
            row.addWidget(lbl); row.addStretch(); row.addWidget(swatch)
            layout.addLayout(row)

        # ── App theme colours ─────────────────────────────────────────────
        theme_lbl = QLabel("App Theme")
        theme_lbl.setStyleSheet(f"color:{th('text_dim')};font-size:11px;font-weight:700;letter-spacing:1px;")
        layout.addWidget(theme_lbl)
        for key, label in [
            ("bg",       "Background"),
            ("surface",  "Panel / Surface"),
            ("surface2", "Input / Button"),
            ("accent",   "Accent (today, hover)"),
            ("text",     "Primary Text"),
            ("text_dim", "Secondary Text"),
            ("border",   "Border"),
        ]:
            _add_swatch_row(key, label)

        # ── Category colours ──────────────────────────────────────────────
        sep = QFrame(); sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"color:{th('border')};margin:4px 0;")
        layout.addWidget(sep)
        cat_lbl = QLabel("Category Colors")
        cat_lbl.setStyleSheet(f"color:{th('text_dim')};font-size:11px;font-weight:700;letter-spacing:1px;")
        layout.addWidget(cat_lbl)
        for key, label in [
            ("cat_physical",  "Physical"),
            ("cat_career",    "Career"),
            ("cat_nutrition", "Nutrition / Rest"),
            ("cat_personal",  "Personal"),
            ("cat_learning",  "Learning"),
            ("cat_winddown",  "Wind-down"),
        ]:
            _add_swatch_row(key, label)

        _btn_ss = (
            f"QPushButton{{background:{th('accent')};color:white;border-radius:6px;"
            f"padding:5px 14px;border:2px solid transparent;font-size:12px;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}"
        )
        ok_btn     = QPushButton("OK")
        cancel_btn = QPushButton("Cancel")
        reset_btn  = QPushButton("Reset defaults")
        for b in (ok_btn, cancel_btn, reset_btn):
            b.setStyleSheet(_btn_ss)
            b.setCursor(QCursor(Qt.PointingHandCursor))
        ok_btn.clicked.connect(self.accept)
        cancel_btn.clicked.connect(self.reject)
        reset_btn.clicked.connect(self._reset)
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        btn_row.addWidget(reset_btn); btn_row.addStretch()
        btn_row.addWidget(ok_btn); btn_row.addWidget(cancel_btn)
        layout.addSpacing(4); layout.addLayout(btn_row)

    def _is_light(self, hex_color):
        h = hex_color.lstrip("#")
        r,g,b = int(h[0:2],16), int(h[2:4],16), int(h[4:6],16)
        return (r*299+g*587+b*114)/1000 > 128

    def _set_swatch(self, btn, color):
        fg = "#000" if self._is_light(color) else "#fff"
        btn.setText(color.upper())
        btn.setStyleSheet(f"""
            QPushButton{{background:{color};color:{fg};border-radius:6px;
                border:1px solid #555;font-size:11px;}}
            QPushButton:hover{{border:2px solid white;}}
        """)

    def _pick(self, key, swatch):
        dlg = ColorPicker(self.temp[key], self)
        if dlg.exec_() == QDialog.Accepted:
            self.temp[key] = dlg.selected_color()
            self._set_swatch(swatch, self.temp[key])

    def _reset(self):
        self.temp = dict(DEFAULT_THEME)
        for key, swatch in self.swatches.items():
            self._set_swatch(swatch, self.temp[key])
        # Also reset category colour swatches
        for cat in CAT_COLORS:
            key = f"cat_{cat}"
            if key in self.swatches:
                self._set_swatch(self.swatches[key], self.temp[key])

    def get_theme(self): return self.temp

# ── Block dialog ──────────────────────────────────────────────────────────────
class BlockDialog(QDialog):
    def __init__(self, block=None, parent=None, force_title=None, is_add=False):
        super().__init__(parent)
        self._should_delete = False
        self._is_add = is_add
        self.setWindowTitle(force_title or ("Edit Block" if block else "Add Block"))
        self.setFixedWidth(420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.setStyleSheet(f"""
            QDialog{{background:{th('surface')};}}
            QLabel{{color:{th('text_dim')};font-size:11px;font-weight:600;
                    letter-spacing:0.5px;text-transform:uppercase;}}
            QLineEdit,QComboBox{{
                background:white;color:#1a1a2e;
                border:1.5px solid #e0e0e0;border-radius:8px;
                padding:8px 12px;font-size:13px;}}
            QLineEdit:focus,QComboBox:focus{{border-color:{th('accent')};}}
            QLineEdit::placeholder{{color:#aaaaaa;}}
            QComboBox::drop-down{{
                subcontrol-origin:padding;subcontrol-position:center right;
                width:30px;border-left:1.5px solid #e0e0e0;
                border-top-right-radius:7px;border-bottom-right-radius:7px;
                background:white;}}
            QComboBox::down-arrow{{
                image:url({_ARROW_PATH});width:10px;height:6px;}}
            QComboBox QAbstractItemView{{
                background:white;color:#1a1a2e;border:1px solid #e0e0e0;
                selection-background-color:{th('accent')};selection-color:white;}}
        """)
        layout = QVBoxLayout(self); layout.setSpacing(6); layout.setContentsMargins(24,24,24,24)

        def row(lbl, w):
            layout.addSpacing(6)
            layout.addWidget(QLabel(lbl)); layout.addWidget(w)

        self.time_edit  = QLineEdit(block["time"]  if block else ""); self.time_edit.setPlaceholderText("e.g. 09:00")
        self.title_edit = QLineEdit(block["title"] if block else ""); self.title_edit.setPlaceholderText("Block title")
        self.note_edit  = QLineEdit(block["note"]  if block else ""); self.note_edit.setPlaceholderText("Optional note")
        self.dur_edit   = QLineEdit(block["dur"]   if block else ""); self.dur_edit.setPlaceholderText("e.g. 1 hr  /  30 min  /  1.5 hrs  /  1 hr 30 min")

        row("Time", self.time_edit); row("Title", self.title_edit)
        row("Note", self.note_edit); row("Duration", self.dur_edit)

        self.cat_combo = QComboBox()
        for key, label in CAT_LABELS.items():
            self.cat_combo.addItem(label, key)
        if block:
            idx = list(CAT_LABELS.keys()).index(block.get("cat","winddown"))
            self.cat_combo.setCurrentIndex(idx)
        row("Category", self.cat_combo)

        # Delete button only available when editing an existing block (not on add-retry)
        if block and not self._is_add:
            layout.addSpacing(6)
            del_btn = QPushButton("Delete Block")
            del_btn.setCursor(QCursor(Qt.PointingHandCursor))
            del_btn.setStyleSheet(f"""
                QPushButton{{background:{th('surface2')};color:#e06060;border-radius:6px;
                    padding:6px 18px;border:1px solid #7a2020;font-size:13px;}}
                QPushButton:hover{{background:#c0392b;color:white;border-color:#c0392b;}}
            """)
            del_btn.clicked.connect(self._confirm_delete)
            layout.addWidget(del_btn)

        _btn_ss = (
            f"QPushButton{{background:{th('accent')};color:white;border-radius:6px;"
            f"padding:6px 18px;border:2px solid transparent;font-size:13px;min-width:72px;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}"
        )
        ok_btn     = QPushButton("OK")
        cancel_btn = QPushButton("Cancel")
        ok_btn.setCursor(QCursor(Qt.PointingHandCursor))
        cancel_btn.setCursor(QCursor(Qt.PointingHandCursor))
        ok_btn.setStyleSheet(_btn_ss)
        cancel_btn.setStyleSheet(_btn_ss)
        ok_btn.clicked.connect(self._try_accept)
        cancel_btn.clicked.connect(self.reject)
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        btn_row.addStretch(); btn_row.addWidget(ok_btn); btn_row.addWidget(cancel_btn)
        layout.addSpacing(6); layout.addLayout(btn_row)

    def _try_accept(self):
        """Validate inputs before accepting the dialog."""
        time_str = self.time_edit.text().strip()
        try:
            parts = time_str.split(':')
            if len(parts) != 2:
                raise ValueError
            h, m = int(parts[0]), int(parts[1])
            if not (0 <= h <= 23 and 0 <= m <= 59):
                raise ValueError
        except (ValueError, AttributeError):
            self._show_input_error("Please enter a valid time in HH:MM format (e.g. 09:30).")
            return
        if not self.title_edit.text().strip():
            self._show_input_error("Please enter a title for this block.")
            return
        dur_str = self.dur_edit.text().strip()
        if not dur_str:
            self._show_input_error("Please enter a duration for this block.")
            return
        if parse_duration_minutes(dur_str) > 24 * 60:
            self._show_input_error(
                "Duration cannot exceed 24 hours.<br>"
                "Blocks are contained within a single day."
            )
            return
        self.accept()

    def _show_input_error(self, msg):
        dlg = QDialog(self)
        dlg.setWindowTitle("Invalid Input")
        dlg.setMinimumWidth(300)
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setStyleSheet(
            f"QDialog{{background:{th('surface')};}} "
            f"QLabel{{color:{th('text')};font-size:13px;background:transparent;border:none;}}"
        )
        lyt = QVBoxLayout(dlg); lyt.setContentsMargins(20,16,20,16); lyt.setSpacing(12)
        lyt.addWidget(QLabel(msg))
        _ss = (
            f"QPushButton{{background:{th('surface2')};color:{th('text')};border-radius:6px;"
            f"padding:6px 20px;border:1px solid {th('border')};font-size:13px;}}"
            f"QPushButton:hover{{background:{th('accent')};border-color:{th('accent')};}}"
        )
        ok = QPushButton("OK"); ok.setStyleSheet(_ss)
        ok.setCursor(QCursor(Qt.PointingHandCursor))
        ok.clicked.connect(dlg.accept)
        row = QHBoxLayout(); row.addStretch(); row.addWidget(ok)
        lyt.addLayout(row)
        dlg.exec_()

    def _confirm_delete(self):
        title   = self.title_edit.text().strip() or "this block"
        _btn_ss = (
            f"QPushButton{{background:{th('surface2')};color:{th('text')};border-radius:6px;"
            f"padding:6px 18px;border:1px solid {th('border')};font-size:13px;min-width:72px;}}"
            f"QPushButton:hover{{background:{th('accent')};border-color:{th('accent')};}}"
        )
        dlg = QDialog(self)
        dlg.setWindowTitle("Delete Block")
        dlg.setMinimumWidth(320)
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setStyleSheet(
            f"QDialog{{background:{th('surface')};}} "
            f"QLabel{{color:{th('text')};font-size:13px;background:transparent;border:none;}}"
        )
        lyt = QVBoxLayout(dlg); lyt.setContentsMargins(20,20,20,20); lyt.setSpacing(14)
        lyt.addWidget(QLabel(f'Delete "<b>{title}</b>"?'))
        yes = QPushButton("Delete"); no = QPushButton("Cancel")
        yes.setStyleSheet(
            f"QPushButton{{background:#7a2020;color:{th('text')};border-radius:6px;"
            f"padding:6px 18px;border:1px solid #c0392b;font-size:13px;min-width:72px;}}"
            f"QPushButton:hover{{background:#c0392b;color:white;border-color:#c0392b;}}"
        )
        no.setStyleSheet(_btn_ss)
        yes.setCursor(QCursor(Qt.PointingHandCursor))
        no.setCursor(QCursor(Qt.PointingHandCursor))
        yes.clicked.connect(dlg.accept); no.clicked.connect(dlg.reject)
        row = QHBoxLayout(); row.setSpacing(8)
        row.addStretch(); row.addWidget(yes); row.addWidget(no)
        lyt.addLayout(row)
        if dlg.exec_() == QDialog.Accepted:
            self._should_delete = True
            self.reject()

    def get_block(self):
        return {
            "time":  self.time_edit.text().strip(),
            "title": self.title_edit.text().strip(),
            "note":  self.note_edit.text().strip(),
            "dur":   self.dur_edit.text().strip(),
            "cat":   self.cat_combo.currentData(),
            "done":  False,
        }

# ── Timeline block widget ─────────────────────────────────────────────────────
class TimelineBlock(QFrame):
    def __init__(self, block, idx, on_edit, on_toggle_done, on_drag_end, is_today=False, is_editable=True, parent=None):
        super().__init__(parent)
        self.block           = block
        self.idx             = idx
        self._on_edit        = on_edit
        self._on_toggle_done = on_toggle_done
        self._on_drag_end    = on_drag_end
        self._is_editable        = is_editable
        self._drag_start_y       = None
        self._drag_start_block_y = None
        self._dragging           = False

        color = CAT_COLORS.get(block["cat"], "#888")
        done  = block.get("done", False)

        self.setStyleSheet(
            f"TimelineBlock{{background:{th('surface2')};border-radius:6px;"
            f"border-left:4px solid {color};}}"
            f"QLabel{{background:transparent;border:none;}}"
        )
        self.setCursor(QCursor(Qt.SizeVerCursor if is_editable else Qt.ArrowCursor))

        lyt = QVBoxLayout(self)
        lyt.setContentsMargins(8, 4, 54, 4)
        lyt.setSpacing(1)

        time_lbl = QLabel(block["time"])
        time_lbl.setStyleSheet(f"color:{th('text_dim')};font-size:10px;")
        lyt.addWidget(time_lbl)

        title_lbl = QLabel(("✓  " if done else "") + block["title"])
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet(
            f"color:{'#4caf50' if done else th('text')};font-size:12px;font-weight:600;"
            + ("text-decoration:line-through;" if done else "")
        )
        lyt.addWidget(title_lbl)

        if block["note"]:
            note_lbl = QLabel(block["note"])
            note_lbl.setWordWrap(True)
            note_lbl.setStyleSheet(f"color:{th('text_dim')};font-size:10px;")
            lyt.addWidget(note_lbl)

        lyt.addStretch()

        # Overlay action buttons — positioned in resizeEvent
        self._edit_btn = QPushButton("✏", self)
        self._edit_btn.setFixedSize(22, 22)
        self._edit_btn.setCursor(QCursor(Qt.PointingHandCursor))
        self._edit_btn.setToolTip("Edit / Delete")
        self._edit_btn.setStyleSheet(
            f"QPushButton{{background:{th('surface')};color:{th('text_dim')};"
            f"border-radius:4px;border:none;font-size:11px;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;}}"
        )
        self._edit_btn.clicked.connect(lambda: self._on_edit(self.idx))

        done_icon  = "↺" if done else "✓"
        done_hover = th("accent") if done else "#4caf50"
        self._done_btn = QPushButton(done_icon, self)
        self._done_btn.setFixedSize(22, 22)
        self._done_btn.setCursor(QCursor(Qt.PointingHandCursor))
        self._done_btn.setToolTip("Mark undone" if done else "Mark done")
        self._done_btn.setStyleSheet(
            f"QPushButton{{background:{th('surface')};color:{th('text_dim')};"
            f"border-radius:4px;border:none;font-size:11px;}}"
            f"QPushButton:hover{{background:{done_hover};color:white;}}"
        )
        self._done_btn.clicked.connect(lambda: self._on_toggle_done(self.idx))
        if not is_today:
            self._done_btn.setVisible(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._edit_btn.move(self.width() - 26, 4)
        self._done_btn.move(self.width() - 50, 4)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._is_editable:
            self._drag_start_y       = e.globalY()
            self._drag_start_block_y = self.y()
            self._dragging           = False
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_start_y is None:
            return
        delta = e.globalY() - self._drag_start_y
        if not self._dragging and abs(delta) > 6:
            self._dragging = True
        if self._dragging:
            new_y     = self._drag_start_block_y + delta
            parent_h  = self.parent().height() if self.parent() else _TL_H
            new_y     = max(0, min(new_y, parent_h - self.height()))
            self.move(self.x(), new_y)
            self.raise_()

    def mouseReleaseEvent(self, e):
        if self._dragging and e.button() == Qt.LeftButton:
            canvas     = self.parent()
            tl_start   = getattr(canvas, '_tl_start', _TL_START)
            total_mins = canvas._y2t(self.y()) if hasattr(canvas, '_y2t') \
                         else tl_start + self.y() / _PX_PER_MIN
            snapped    = round(total_mins / _SNAP_MIN) * _SNAP_MIN
            snapped    = max(tl_start, min(int(snapped), _TL_END - _SNAP_MIN))
            self._on_drag_end(self.idx, minutes_to_time(snapped))
        self._drag_start_y       = None
        self._drag_start_block_y = None
        self._dragging           = False
        super().mouseReleaseEvent(e)


# ── Timeline canvas ───────────────────────────────────────────────────────────
class TimelineCanvas(QWidget):
    def __init__(self, on_resize=None, parent=None):
        super().__init__(parent)
        self._on_resize = on_resize
        self._tl_start  = _TL_START   # updated per-day in _refresh_blocks
        self._is_today  = False        # controls whether the "now" line is drawn
        self._t_breaks  = []           # piecewise layout time breakpoints (minutes)
        self._y_breaks  = []           # piecewise layout y breakpoints (pixels)
        self.setFixedHeight(_TL_H)

    def _t2y(self, t_min):
        """Convert absolute time (minutes) → canvas y-coordinate using piecewise layout."""
        ts, ys = self._t_breaks, self._y_breaks
        if len(ts) < 2:
            return int((t_min - self._tl_start) * _PX_PER_MIN)
        t = float(max(ts[0], min(t_min, ts[-1])))
        for i in range(len(ts) - 1):
            if ts[i] <= t <= ts[i + 1]:
                span = ts[i + 1] - ts[i]
                frac = (t - ts[i]) / span if span else 0.0
                return int(ys[i] + frac * (ys[i + 1] - ys[i]))
        return int(ys[-1])

    def _y2t(self, y_px):
        """Convert canvas y-coordinate → absolute time (minutes) using piecewise layout."""
        ts, ys = self._t_breaks, self._y_breaks
        if len(ys) < 2:
            return self._tl_start + y_px / _PX_PER_MIN
        y = float(max(ys[0], min(y_px, ys[-1])))
        for i in range(len(ys) - 1):
            if ys[i] <= y <= ys[i + 1]:
                span = ys[i + 1] - ys[i]
                frac = (y - ys[i]) / span if span else 0.0
                return ts[i] + frac * (ts[i + 1] - ts[i])
        return float(ts[-1])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._on_resize:
            self._on_resize()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(th('bg')))
        p.setFont(QFont("Segoe UI", 8))
        tl_start = self._tl_start
        for h in range(tl_start // 60, _TL_END // 60 + 1):
            y = self._t2y(h * 60)
            p.setPen(QPen(QColor(th('border')), 1))
            p.drawLine(_TIME_COL, y, self.width(), y)
            if h < _TL_END // 60:
                p.setPen(QColor(th('text_dim')))
                p.drawText(0, y + 2, _TIME_COL - 4, 20,
                           Qt.AlignRight | Qt.AlignTop,
                           f"{h:02d}:00")
        # ── "Now" indicator (today only) ────────────────────────────────────────
        if self._is_today:
            now     = datetime.today()
            now_min = now.hour * 60 + now.minute
            if tl_start <= now_min < _TL_END:
                ny = self._t2y(now_min)
                p.setPen(QPen(QColor(th('accent')), 2))
                p.drawLine(_TIME_COL, ny, self.width(), ny)
                p.setBrush(QBrush(QColor(th('accent'))))
                p.setPen(Qt.NoPen)
                p.drawEllipse(_TIME_COL - 5, ny - 4, 9, 9)

        p.end()

# ── Side panel ────────────────────────────────────────────────────────────────
class SidePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.schedule_data  = load_schedule()
        self.current_date   = None
        self._is_open       = False
        self._pending_blocks = None   # unsaved working copy for the open day
        self._dirty          = False  # True when pending differs from last save

        # Always reserve 380 px — calendar size never changes (Change 1)
        self.setFixedWidth(380)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"SidePanel{{background:{th('bg')};}}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # All schedule UI lives in _content; hidden until a day is selected
        self._content = QWidget()
        self._content.setObjectName("panelContent")
        self._content.setStyleSheet(
            f"QWidget#panelContent{{background:{th('surface')};"
            f"border-left:1px solid {th('border')};}}"
        )
        self._content.setVisible(False)

        cl = QVBoxLayout(self._content)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(10)

        # Header row
        hdr = QHBoxLayout()
        self.title_lbl = QLabel("Schedule")
        self.title_lbl.setTextInteractionFlags(Qt.NoTextInteraction)  # no selection highlight
        self.title_lbl.setStyleSheet(
            f"color:{th('text')};font-size:18px;font-weight:700;"
            f"background:{th('surface')};border:none;"
        )
        hdr.addWidget(self.title_lbl)
        hdr.addStretch()

        self._save_btn = QPushButton("Save")
        self._save_btn.setFixedHeight(28)
        self._save_btn.setCursor(QCursor(Qt.PointingHandCursor))
        self._save_btn.setStyleSheet(
            f"QPushButton{{background:{th('accent')};color:white;border-radius:6px;"
            f"padding:0 14px;font-size:12px;font-weight:600;border:2px solid transparent;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}"
        )
        self._save_btn.clicked.connect(self._save_blocks)
        hdr.addWidget(self._save_btn)
        hdr.addSpacing(6)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(QCursor(Qt.PointingHandCursor))
        close_btn.setStyleSheet(
            f"QPushButton{{background:{th('surface2')};color:{th('text_dim')};"
            f"border-radius:14px;font-size:13px;border:none;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;}}"
        )
        close_btn.clicked.connect(self._request_close)
        hdr.addWidget(close_btn)
        cl.addLayout(hdr)

        day_row = QHBoxLayout()
        day_row.setContentsMargins(0, 0, 0, 0)
        day_row.setSpacing(8)
        self.day_lbl = QLabel("")
        self.day_lbl.setTextInteractionFlags(Qt.NoTextInteraction)
        self.day_lbl.setStyleSheet(
            f"color:{th('text_dim')};font-size:12px;"
            f"background:{th('surface')};border:none;"
        )
        self._today_badge = QLabel("Today")
        self._today_badge.setStyleSheet(
            f"color:white;background:{th('accent')};border-radius:8px;"
            f"padding:2px 8px;font-size:11px;font-weight:600;"
        )
        self._today_badge.setVisible(False)
        day_row.addWidget(self.day_lbl)
        day_row.addWidget(self._today_badge)
        day_row.addStretch()
        cl.addLayout(day_row)

        sep = QFrame(); sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet(f"color:{th('border')};")
        cl.addWidget(sep)

        self._add_btn = QPushButton("＋  Add Block")
        self._add_btn.setCursor(QCursor(Qt.PointingHandCursor))
        self._add_btn.setStyleSheet(
            f"QPushButton{{background:{th('surface2')};color:{th('text')};border-radius:8px;"
            f"padding:7px;font-size:13px;border:1px solid {th('border')};}}"
            f"QPushButton:hover{{background:{th('accent')};border-color:{th('accent')};}}"
        )
        self._add_btn.clicked.connect(self._add_block)
        cl.addWidget(self._add_btn)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setStyleSheet(
            f"QScrollArea{{border:none;background:transparent;}}"
            f"QScrollBar:vertical{{width:10px;background:white;border-radius:5px;margin:0;}}"
            f"QScrollBar::handle:vertical{{background:{th('accent')};border-radius:5px;min-height:24px;}}"
            f"QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{{height:0;}}"
            f"QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{{background:none;}}"
        )
        self._canvas = TimelineCanvas(on_resize=self._reposition_blocks)
        self._scroll.setWidget(self._canvas)
        cl.addWidget(self._scroll, 1)

        outer.addWidget(self._content, 1)

        # Repaint the "now" line every minute while today is open
        self._now_timer = QTimer(self)
        self._now_timer.timeout.connect(self._tick_now_line)
        self._now_timer.start(60_000)

    def open_panel(self):
        self._is_open = True
        self._content.setVisible(True)

    def close_panel(self):
        self._is_open        = False
        self.current_date    = None
        self._pending_blocks = None
        self._canvas._is_today = False
        self._content.setVisible(False)
        self._set_dirty(False)

    def toggle(self, d, weekday):
        MONTHS = ["","January","February","March","April","May","June",
                  "July","August","September","October","November","December"]
        DAYS   = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]

        if self._is_open and self.current_date == d:
            # Same day — close the panel (with unsaved-changes guard)
            if self._dirty and not self._confirm(
                "Unsaved Changes", "Close without saving?"):
                return
            self.close_panel()
            return

        # Switching to a different day while unsaved changes exist
        if self._is_open and self._dirty:
            old_day = DAYS[self.current_date.weekday()] if self.current_date else "this day"
            if not self._confirm(
                "Unsaved Changes",
                f"You have unsaved changes for <b>{old_day}</b>.<br>"
                f"Discard them and switch days?"
            ):
                return

        self.current_date    = d
        self._pending_blocks = copy.deepcopy(get_blocks(self.schedule_data, d))
        self.title_lbl.setText(DAYS[weekday])
        self.day_lbl.setText(f"{MONTHS[d.month]} {d.day}, {d.year}")
        self._today_badge.setVisible(d == datetime.today().date())
        # Hide "Add Block" and "Save" for dates that have already passed
        _future = d >= datetime.today().date()
        self._add_btn.setVisible(_future)
        self._save_btn.setVisible(_future)
        self._set_dirty(False)
        self._refresh_blocks()
        self.open_panel()

    def _request_close(self):
        """Close button handler — prompts if there are unsaved changes."""
        if self._dirty and not self._confirm(
            "Unsaved Changes", "Close without saving?"):
            return
        self.close_panel()

    def _set_dirty(self, dirty):
        self._dirty = dirty
        base = (
            f"QPushButton{{background:{th('accent')};color:white;border-radius:6px;"
            f"padding:0 14px;font-size:12px;font-weight:600;"
            f"border:2px solid {'white' if dirty else 'transparent'};}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}"
        )
        self._save_btn.setStyleSheet(base)

    def _tick_now_line(self):
        """Called every minute to keep the now-line accurate."""
        if self._canvas._is_today:
            self._canvas.update()

    # ── Block width helper ────────────────────────────────────────────────────
    def _block_w(self):
        w = self._canvas.width()
        if w < _BLOCK_X + 20:
            w = 380 - 32   # fallback before layout resolves
        return max(40, w - _BLOCK_X - 8)

    # ── Rebuild all blocks on the timeline canvas ─────────────────────────────
    def _refresh_blocks(self):
        # Preserve scroll position across the rebuild
        _sb = self._scroll.verticalScrollBar()
        _saved = _sb.value()

        for child in list(self._canvas.findChildren(TimelineBlock)):
            child.hide()
            child.deleteLater()
        if not self.current_date:
            return
        blocks = self._pending_blocks if self._pending_blocks is not None else []
        # Filter to blocks before midnight
        visible = [
            (i, b) for i, b in enumerate(blocks)
            if time_to_minutes(b["time"]) < _TL_END
        ]

        # Start from the first block's time; fall back to midnight if the day is empty
        if visible:
            eff_start = time_to_minutes(visible[0][1]["time"])
        else:
            eff_start = _TL_START
        eff_start = max(0, min(eff_start, _TL_END - 60))

        today       = datetime.today().date()
        is_today    = (self.current_date == today)
        is_editable = (self.current_date >= today)

        # Build piecewise layout — blocks get their natural or minimum height;
        # empty stretches are compressed so the timeline is never excessively tall.
        t_breaks, y_breaks = _build_piecewise_layout(visible, eff_start)
        self._canvas._tl_start = eff_start
        self._canvas._is_today = is_today
        self._canvas._t_breaks = t_breaks
        self._canvas._y_breaks = y_breaks
        total_h = max(1, int(y_breaks[-1]) + 1)
        self._canvas.setFixedHeight(total_h)
        self._canvas.update()

        bw = self._block_w()
        for k, (i, block) in enumerate(visible):
            start_min = time_to_minutes(block["time"])
            dur_min   = _block_dur_min(block, k, visible)
            y         = self._canvas._t2y(start_min)
            y_end     = self._canvas._t2y(min(start_min + dur_min, _TL_END))
            h         = max(_MIN_BLOCK_H, y_end - y)
            blk = TimelineBlock(
                block, i,
                on_edit=self._edit_block,
                on_toggle_done=self._toggle_done,
                on_drag_end=self._drag_end,
                is_today=is_today,
                is_editable=is_editable,
                parent=self._canvas,
            )
            blk.move(_BLOCK_X, y)
            blk.resize(bw, h - 2)
            blk.show()


        # Restore scroll position once Qt has finished laying out the new widgets
        QTimer.singleShot(0, lambda: _sb.setValue(_saved))

    # Adjust block widths when scroll area resizes
    def _reposition_blocks(self):
        bw = self._block_w()
        if bw <= 0:
            return
        for child in self._canvas.findChildren(TimelineBlock):
            child.resize(bw, child.height())

    # ── Block actions ─────────────────────────────────────────────────────────
    def _btn_ss(self):
        return (
            f"QPushButton{{background:{th('accent')};color:white;border-radius:6px;"
            f"padding:6px 20px;border:2px solid transparent;font-size:13px;min-width:72px;}}"
            f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}"
        )

    def _dlg_base(self, title):
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.setMinimumWidth(340)
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setStyleSheet(
            f"QDialog{{background:{th('surface')};}} "
            f"QLabel{{color:{th('text')};font-size:13px;background:transparent;border:none;}}"
        )
        return dlg

    def _warn(self, title, html):
        """One-button info/warning popup."""
        dlg = self._dlg_base(title)
        lyt = QVBoxLayout(dlg); lyt.setContentsMargins(20,20,20,20); lyt.setSpacing(14)
        lbl = QLabel(html); lbl.setWordWrap(True); lyt.addWidget(lbl)
        ok = QPushButton("OK"); ok.setStyleSheet(self._btn_ss())
        ok.clicked.connect(dlg.accept)
        row = QHBoxLayout(); row.addStretch(); row.addWidget(ok)
        lyt.addLayout(row)
        dlg.exec_()

    def _confirm(self, title, html):
        """Yes / No dialog — returns True on Yes."""
        dlg = self._dlg_base(title)
        lyt = QVBoxLayout(dlg); lyt.setContentsMargins(20,20,20,20); lyt.setSpacing(14)
        lbl = QLabel(html); lbl.setWordWrap(True); lyt.addWidget(lbl)
        yes = QPushButton("Yes"); no = QPushButton("No")
        for b in (yes, no): b.setStyleSheet(self._btn_ss())
        yes.clicked.connect(dlg.accept); no.clicked.connect(dlg.reject)
        row = QHBoxLayout(); row.setSpacing(8)
        row.addStretch(); row.addWidget(yes); row.addWidget(no)
        lyt.addLayout(row)
        return dlg.exec_() == QDialog.Accepted

    def _drag_end(self, idx, new_time):
        blocks = self._pending_blocks
        if blocks is None or idx >= len(blocks):
            self._refresh_blocks()
            return

        block    = blocks[idx]
        old_time = block["time"]

        # No real movement — restore visual position silently
        if new_time == old_time:
            self._refresh_blocks()
            return

        new_min = time_to_minutes(new_time)
        new_end = new_min + parse_duration_minutes(block.get("dur", ""))

        # ── Conflict check ─────────────────────────────────────────────────
        for j, other in enumerate(blocks):
            if j == idx:
                continue
            o_start = time_to_minutes(other["time"])
            o_end   = o_start + parse_duration_minutes(other.get("dur", ""))
            if o_start <= new_min < o_end:
                self._warn(
                    "Time Conflict",
                    f'<b>{other["title"]}</b> is already running at {new_time}.<br>'
                    f'Cannot move <b>{block["title"]}</b> here.'
                )
                self._refresh_blocks()
                return
            if new_min < o_start < new_end:
                self._warn(
                    "Duration Overlap",
                    f'Moving <b>{block["title"]}</b> to {new_time} would overlap '
                    f'with <b>{other["title"]}</b> at <b>{other["time"]}</b>.'
                )
                self._refresh_blocks()
                return

        # ── Confirmation ───────────────────────────────────────────────────
        if not self._confirm(
            "Move Block",
            f'Move <b>{block["title"]}</b><br>'
            f'from &nbsp;<b>{old_time}</b>&nbsp; to &nbsp;<b>{new_time}</b>?'
        ):
            self._refresh_blocks()
            return

        blocks[idx]["time"] = new_time
        blocks.sort(key=lambda b: b["time"])
        self._set_dirty(True)
        self._refresh_blocks()

    def _add_block(self):
        prefill = None           # becomes the last-entered values after a conflict
        while True:
            dlg = BlockDialog(block=prefill, parent=self, force_title="Add Block", is_add=True)
            if dlg.exec_() != QDialog.Accepted:
                return
            block = dlg.get_block()
            if not block["title"]:
                return

            blocks = self._pending_blocks
            if blocks is None:
                return
            new_start = time_to_minutes(block["time"])
            new_end   = new_start + parse_duration_minutes(block["dur"])

            conflict = None
            for other in blocks:
                o_start = time_to_minutes(other["time"])
                o_end   = o_start + parse_duration_minutes(other.get("dur", ""))

                # Case 1: chosen start time lands inside an existing block
                if o_start <= new_start < o_end:
                    conflict = (
                        "Time Conflict",
                        f'An event is already taking place at <b>{block["time"]}</b>.<br><br>'
                        f'<b>{other["title"]}</b> runs from '
                        f'<b>{minutes_to_time(o_start)}</b> to <b>{minutes_to_time(o_end)}</b>.'
                    )
                    break

                # Case 2: start is free but duration overlaps the next block
                if new_start < o_start < new_end:
                    conflict = (
                        "Duration Overlap",
                        f'A {block["dur"] or "30 min"} block starting at <b>{block["time"]}</b> '
                        f'would overlap with <b>{other["title"]}</b> at <b>{other["time"]}</b>.<br><br>'
                        f'Please shorten the duration or pick an earlier start time.'
                    )
                    break

            if conflict:
                self._warn(*conflict)
                prefill = block   # re-open with the same values so user only fixes the issue
                continue

            blocks.append(block)
            blocks.sort(key=lambda b: b["time"])
            self._set_dirty(True)
            self._refresh_blocks()
            return

    def _edit_block(self, idx):
        blocks = self._pending_blocks
        if blocks is None or idx >= len(blocks):
            return
        done        = blocks[idx].get("done", False)
        prefill     = blocks[idx]          # start with the existing block's values
        while True:
            dlg    = BlockDialog(block=prefill, parent=self)
            result = dlg.exec_()

            if getattr(dlg, '_should_delete', False):
                del blocks[idx]
                self._set_dirty(True)
                self._refresh_blocks()
                return

            if result != QDialog.Accepted:
                return

            new_block        = dlg.get_block()
            new_block["done"] = done
            new_start = time_to_minutes(new_block["time"])
            new_end   = new_start + parse_duration_minutes(new_block["dur"])

            conflict = None
            for j, other in enumerate(blocks):
                if j == idx:
                    continue
                o_start = time_to_minutes(other["time"])
                o_end   = o_start + parse_duration_minutes(other.get("dur", ""))
                if o_start <= new_start < o_end:
                    conflict = (
                        "Time Conflict",
                        f'An event is already at <b>{new_block["time"]}</b>.<br><br>'
                        f'<b>{other["title"]}</b> runs from '
                        f'<b>{minutes_to_time(o_start)}</b> to <b>{minutes_to_time(o_end)}</b>.'
                    )
                    break
                if new_start < o_start < new_end:
                    conflict = (
                        "Duration Overlap",
                        f'A {new_block["dur"] or "30 min"} block at <b>{new_block["time"]}</b> '
                        f'would overlap with <b>{other["title"]}</b> at <b>{other["time"]}</b>.'
                    )
                    break

            if conflict:
                self._warn(*conflict)
                prefill = new_block   # re-open with what the user just typed
                continue

            blocks[idx] = new_block
            blocks.sort(key=lambda b: b["time"])
            self._set_dirty(True)
            self._refresh_blocks()
            return

    def _toggle_done(self, idx):
        blocks = self._pending_blocks
        if blocks and idx < len(blocks):
            blocks[idx]["done"] = not blocks[idx].get("done", False)
            self._set_dirty(True)
            self._refresh_blocks()

    def _save_blocks(self):
        if self._pending_blocks is None or not self.current_date:
            return
        DAYS = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
        day_name   = DAYS[self.current_date.weekday()]
        date_label = (f"{self.current_date.strftime('%B')} "
                      f"{self.current_date.day}, {self.current_date.year}")

        dlg = self._dlg_base("Save Changes")
        lyt = QVBoxLayout(dlg)
        lyt.setContentsMargins(20, 20, 20, 20)
        lyt.setSpacing(10)

        lyt.addWidget(QLabel("Apply these changes to:"))
        lyt.addSpacing(4)

        _choice_ss = (
            f"QPushButton{{background:{th('surface2')};color:{th('text')};border-radius:8px;"
            f"padding:10px 16px;font-size:13px;border:1px solid {th('border')};text-align:left;}}"
            f"QPushButton:hover{{background:{th('accent')};border-color:{th('accent')};color:white;}}"
        )

        day_btn = QPushButton(f"  This {day_name} only  —  {date_label}")
        all_btn = QPushButton(f"  All {day_name}s  (upcoming)")
        for b in (day_btn, all_btn):
            b.setStyleSheet(_choice_ss)
            b.setCursor(QCursor(Qt.PointingHandCursor))

        result = [None]
        def choose(v):
            result[0] = v
            dlg.accept()

        day_btn.clicked.connect(lambda: choose('day'))
        all_btn.clicked.connect(lambda: choose('all'))
        lyt.addWidget(day_btn)
        lyt.addWidget(all_btn)
        lyt.addSpacing(4)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setStyleSheet(self._btn_ss())
        cancel_btn.setCursor(QCursor(Qt.PointingHandCursor))
        cancel_btn.clicked.connect(dlg.reject)
        cancel_row = QHBoxLayout()
        cancel_row.addStretch()
        cancel_row.addWidget(cancel_btn)
        lyt.addLayout(cancel_row)

        if dlg.exec_() != QDialog.Accepted or result[0] is None:
            return

        if result[0] == 'day':
            set_blocks(self.schedule_data, self.current_date, self._pending_blocks)
        else:
            # Update weekday template; strip done flags so the template is clean
            template = copy.deepcopy(self._pending_blocks)
            for b in template:
                b["done"] = False
            self.schedule_data[str(self.current_date.weekday())] = template
            save_schedule(self.schedule_data)
        self._set_dirty(False)

# ── Day button ────────────────────────────────────────────────────────────────
class DayButton(QPushButton):
    def __init__(self, day_num, is_today=False, is_other=False):
        super().__init__(str(day_num))
        self.setMinimumSize(68, 64)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        if is_today:
            s = (f"QPushButton{{background:{th('accent')};color:white;border-radius:10px;"
                 f"font-size:16px;font-weight:700;border:none;}}"
                 f"QPushButton:hover{{background:{th('accent')};color:white;border:2px solid white;}}")
        elif is_other:
            s = (f"QPushButton{{background:transparent;color:{th('border')};border-radius:10px;"
                 f"font-size:16px;border:none;}}"
                 f"QPushButton:hover{{background:{th('surface2')};color:{th('text_dim')};}}")
        else:
            s = (f"QPushButton{{background:transparent;color:{th('text')};border-radius:10px;"
                 f"font-size:16px;border:1px solid {th('border')};}}"
                 f"QPushButton:hover{{background:{th('surface2')};color:{th('text')};border-color:{th('border')};}}")
        self.setStyleSheet(s)

# ── Calendar ──────────────────────────────────────────────────────────────────
# ── Month-nav button (QPainter chevron so it's always pixel-perfect centred) ──
class _NavButton(QPushButton):
    def __init__(self, left=True, parent=None):
        super().__init__("", parent)
        self._left = left
        self.setFixedSize(40, 40)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setStyleSheet(
            f"QPushButton{{background:{th('surface')};border-radius:10px;"
            f"border:1px solid {th('border')};}}"
            f"QPushButton:hover{{background:{th('surface2')};}}"
        )

    def paintEvent(self, event):
        super().paintEvent(event)          # draws background + border from stylesheet
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() // 2, self.height() // 2
        arm, reach = 6, 4                  # chevron half-height / half-width
        p.setPen(QPen(QColor(th('text')), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        if self._left:
            p.drawLine(cx + reach, cy - arm, cx - reach, cy)
            p.drawLine(cx - reach, cy,       cx + reach, cy + arm)
        else:
            p.drawLine(cx - reach, cy - arm, cx + reach, cy)
            p.drawLine(cx + reach, cy,       cx - reach, cy + arm)
        p.end()


class CalendarWidget(QWidget):
    def __init__(self, panel, parent=None):
        super().__init__(parent)
        self.panel      = panel
        _now            = datetime.today()
        self.year       = _now.year
        self.month      = _now.month
        self._last_date = _now.date()
        self._build()

        # Check every minute whether the date has rolled over
        self._day_timer = QTimer(self)
        self._day_timer.timeout.connect(self._check_day_change)
        self._day_timer.start(60_000)

    def _build(self):
        vbox = QVBoxLayout(self); vbox.setContentsMargins(24,24,24,16); vbox.setSpacing(14)

        nav = QHBoxLayout()
        self.prev_btn = _NavButton(left=True)
        self.next_btn = _NavButton(left=False)
        self.prev_btn.clicked.connect(self._prev); self.next_btn.clicked.connect(self._next)
        self.month_lbl = QLabel(); self.month_lbl.setAlignment(Qt.AlignCenter)
        self.month_lbl.setStyleSheet(f"color:{th('text')};font-size:22px;font-weight:700;")
        nav.addWidget(self.prev_btn); nav.addStretch()
        nav.addWidget(self.month_lbl); nav.addStretch()
        nav.addWidget(self.next_btn); vbox.addLayout(nav)

        dow = QHBoxLayout(); dow.setSpacing(6)
        for d in ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"]:
            l = QLabel(d); l.setAlignment(Qt.AlignCenter)
            l.setStyleSheet(f"color:{th('text_dim')};font-size:13px;font-weight:600;")
            dow.addWidget(l)
        vbox.addLayout(dow)

        self.grid = QGridLayout(); self.grid.setSpacing(6); self.grid.setContentsMargins(0,0,0,0)
        self.grid_wrap = QWidget(); self.grid_wrap.setLayout(self.grid)
        self.grid_wrap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        vbox.addWidget(self.grid_wrap, 1)
        self._refresh()

    def _check_day_change(self):
        today = datetime.today().date()
        if today != self._last_date:
            self._last_date = today
            self._refresh()

    def _refresh(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget(): item.widget().deleteLater()
        MONTHS = ["","January","February","March","April","May","June",
                  "July","August","September","October","November","December"]
        self.month_lbl.setText(f"{MONTHS[self.month]} {self.year}")
        today = datetime.today()
        for row, week in enumerate(calendar.Calendar(6).monthdatescalendar(self.year, self.month)):
            for col, d in enumerate(week):
                is_today = (d.day==today.day and d.month==today.month and d.year==today.year)
                is_other = d.month != self.month
                btn = DayButton(d.day, is_today, is_other)
                def handler(_, dd=d): self.panel.toggle(dd, dd.weekday())
                btn.clicked.connect(handler)
                self.grid.addWidget(btn, row, col)

    def _prev(self):
        self.month -= 1
        if self.month < 1: self.month=12; self.year-=1
        self._refresh()

    def _next(self):
        self.month += 1
        if self.month > 12: self.month=1; self.year+=1
        self._refresh()

# ── Legend ────────────────────────────────────────────────────────────────────
class Legend(QWidget):
    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self); row.setContentsMargins(24,0,24,16); row.setSpacing(14)
        for cat, label in CAT_LABELS.items():
            dot = QLabel("●"); dot.setStyleSheet(f"color:{CAT_COLORS[cat]};font-size:14px;")
            lbl = QLabel(label); lbl.setStyleSheet(f"color:{th('text_dim')};font-size:12px;")
            row.addWidget(dot); row.addWidget(lbl)
        row.addStretch()

# ── Main window ───────────────────────────────────────────────────────────────
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Daily Planner")
        self.setMinimumSize(600, 620); self.resize(960, 700)
        self._apply_bg()

        central = QWidget(); self.setCentralWidget(central)
        root = QVBoxLayout(central); root.setContentsMargins(0,0,0,0); root.setSpacing(0)

        topbar = QHBoxLayout(); topbar.setContentsMargins(24,20,24,4)
        title_lbl = QLabel("📅  Daily Planner")
        title_lbl.setStyleSheet(f"color:{th('text')};font-size:24px;font-weight:800;")
        topbar.addWidget(title_lbl); topbar.addStretch()
        theme_btn = QPushButton("🎨  Theme"); theme_btn.setCursor(QCursor(Qt.PointingHandCursor))
        theme_btn.setStyleSheet(f"""
            QPushButton{{background:{th('surface')};color:{th('text')};border-radius:8px;
                padding:7px 14px;font-size:13px;border:1px solid {th('border')};}}
            QPushButton:hover{{background:{th('surface2')};border-color:{th('accent')};}}
        """)
        theme_btn.clicked.connect(self._open_theme); topbar.addWidget(theme_btn)
        root.addLayout(topbar)

        sub = QLabel("Click any day to view your schedule  •  click again to close")
        sub.setStyleSheet(f"color:{th('text_dim')};font-size:12px;padding:0 24px 12px 24px;")
        root.addWidget(sub)

        # Calendar + panel side-by-side; panel is always 380 px (Change 1)
        body = QHBoxLayout(); body.setContentsMargins(0,0,0,0); body.setSpacing(0)
        self.panel = SidePanel(central)

        left = QWidget(); left.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lv = QVBoxLayout(left); lv.setContentsMargins(0,0,0,0); lv.setSpacing(0)
        self.cal = CalendarWidget(self.panel)
        lv.addWidget(self.cal, 1); lv.addWidget(Legend())

        body.addWidget(left, 1); body.addWidget(self.panel, 0)
        root.addLayout(body, 1)

        # Escape closes the side panel
        esc = QShortcut(QKeySequence("Escape"), self)
        esc.activated.connect(self.panel._request_close)

    def _apply_bg(self):
        p = QPalette(); p.setColor(QPalette.Window, QColor(th('bg')))
        self.setPalette(p); self.setStyleSheet(f"background:{th('bg')};")

    def _open_theme(self):
        dlg = ThemeDialog(self)
        if dlg.exec_() == QDialog.Accepted:
            T.update(dlg.get_theme()); save_theme(T); _sync_cat_colors()
            info = QDialog(self)
            info.setWindowTitle("Theme saved")
            info.setMinimumWidth(320)
            info.setWindowFlags(info.windowFlags() & ~Qt.WindowContextHelpButtonHint)
            info.setStyleSheet(
                f"QDialog{{background:{th('surface')};}} "
                f"QLabel{{color:{th('text')};font-size:13px;background:transparent;border:none;}}"
            )
            lyt = QVBoxLayout(info); lyt.setContentsMargins(20,20,20,20); lyt.setSpacing(14)
            lyt.addWidget(QLabel("Theme saved!\nRestart the app to apply all changes."))
            ok = QPushButton("OK")
            ok.setStyleSheet(
                f"QPushButton{{background:{th('surface2')};color:{th('text')};border-radius:6px;"
                f"padding:6px 20px;border:1px solid {th('border')};font-size:13px;}}"
                f"QPushButton:hover{{background:{th('accent')};border-color:{th('accent')};}}"
            )
            ok.setCursor(QCursor(Qt.PointingHandCursor))
            ok.clicked.connect(info.accept)
            row = QHBoxLayout(); row.addStretch(); row.addWidget(ok)
            lyt.addLayout(row)
            info.exec_()

    def closeEvent(self, event):
        if self.panel._dirty:
            DAYS = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
            day  = DAYS[self.panel.current_date.weekday()] if self.panel.current_date else "today"
            keep = self.panel._confirm(
                "Unsaved Changes",
                f"You have unsaved changes for <b>{day}</b>.<br>"
                f"Close anyway and discard them?"
            )
            if not keep:
                event.ignore()
                return
        event.accept()

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            if self.isFullScreen():
                self.setWindowTitle("")
            else:
                self.setWindowTitle("Daily Planner")
        super().changeEvent(event)

_INSTANCE_KEY = "DailyPlannerSingleInstance"

if __name__ == "__main__":
    app = QApplication(sys.argv)

    # ── Single-instance guard ─────────────────────────────────────────────
    # Try to reach an already-running instance first.
    _probe = QLocalSocket()
    _probe.connectToServer(_INSTANCE_KEY)
    if _probe.waitForConnected(500):
        # Another instance is alive — ask it to come to the front and quit.
        _probe.write(b"raise")
        _probe.waitForBytesWritten(500)
        _probe.disconnectFromServer()
        sys.exit(0)

    # We are the primary instance — own the named server.
    QLocalServer.removeServer(_INSTANCE_KEY)   # clean up any stale socket file
    _server = QLocalServer()
    _server.listen(_INSTANCE_KEY)

    app.setFont(QFont("Segoe UI", 10))
    win = MainWindow()
    win.show()

    def _on_second_instance():
        conn = _server.nextPendingConnection()
        if conn:
            conn.waitForReadyRead(300)
        # Bring the window to the front regardless of what was sent.
        win.setWindowState(win.windowState() & ~Qt.WindowMinimized)
        win.raise_()
        win.activateWindow()

    _server.newConnection.connect(_on_second_instance)

    sys.exit(app.exec_())
