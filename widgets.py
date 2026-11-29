"""The small pieces Perch is built from: sizes, colours, and the widgets that draw them."""

import os

from PyQt5.QtCore import QAbstractAnimation, QEasingCurve, QPointF, QRect, QRectF, Qt, QVariantAnimation
from PyQt5.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt5.QtWidgets import QAbstractButton, QWidget

COLUMNS, ROWS = 11, 5
PAGE = COLUMNS * ROWS
CELL_W, CELL_H, GRID_ICON = 64, 60, 36
PANEL_W = COLUMNS * CELL_W + 24
HEADER_H, FOOTER_H = 62, 40
PANEL_H = HEADER_H + ROWS * CELL_H + FOOTER_H
DOCK_H, DOCK_SLOT, DOCK_ICON = 58, 50, 34
START_W, DIVIDER_W, DOCK_PAD = 50, 13, 8
SHADOW = 16  # room around the cards for their shadow
POINTER = 11  # height of the triangle from the panel down to the start button
GAP = 4  # between the triangle's tip and the dock
BOTTOM_MARGIN = 14  # dock to the bottom of the screen
CELL_ZOOM = 1.22  # how much a grid icon grows under the pointer
HOP = 20  # height of the bounce when a dock icon is clicked
SLIDE_MS = 170
LOGIN_SHOW = 3.5  # seconds the dock stays up after login

INK, DIM, HOVER, SELECT, LINE = "#1f2328", "#7a808a", "#eef1f5", "#dbe7fb", "#d9dce1"
CLOVER, CLOVER_LIT = "#2f9e55", "#3cbf6a"
ACCENT = "#2f6fd6"
STYLE = f"""
QLineEdit {{ background: transparent; border: none; border-bottom: 1px solid #9aa0a8; border-radius: 0;
  color: {INK}; font-size: 14px; padding: 2px 0 3px 24px; selection-background-color: #2f6fd6;
  selection-color: white; }}
QLineEdit:focus {{ border-bottom: 2px solid #2f6fd6; }}
QLabel {{ background: transparent; color: {INK}; }}
QLabel#bubble {{ background: white; border: 1px solid {LINE}; border-radius: 8px; font-size: 12px; padding: 4px 9px; }}
QToolTip {{ background: white; color: {INK}; border: 1px solid {LINE}; padding: 4px 7px; }}
QMenu {{ background: white; color: {INK}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {SELECT}; }}
QMenu::item:disabled {{ color: {DIM}; }}
"""


def draw_clover(p, color):
    """A four-leaf clover centred on (0, 0), about 28 pixels across."""
    leaf = QPainterPath(QPointF(0, -0.8))  # one heart-shaped leaf, pointing up from the middle
    leaf.cubicTo(-3.5, -3.5, -9, -6.5, -7.6, -10.4)
    leaf.cubicTo(-6.4, -13.8, -1.6, -13.6, 0, -10.6)
    leaf.cubicTo(1.6, -13.6, 6.4, -13.8, 7.6, -10.4)
    leaf.cubicTo(9, -6.5, 3.5, -3.5, 0, -0.8)
    p.save()
    p.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap))
    p.setBrush(Qt.NoBrush)
    stem = QPainterPath(QPointF(0, 0))
    stem.quadTo(1.5, 8, 7, 13)
    p.drawPath(stem)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.rotate(45)
    for _ in range(4):
        p.drawPath(leaf)
        p.rotate(90)
    p.restore()


def tile_icon(text):
    """A grey tile with a letter, for what has no icon of its own.

    The theme's stand-ins are drawn for dark panels and all but vanish on white.
    """
    pixmap = QPixmap(128, 128)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#6b7380"))
    p.drawRoundedRect(QRectF(8, 8, 112, 112), 26, 26)
    font = p.font()
    font.setPixelSize(68)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor("white"))
    p.drawText(QRectF(8, 4, 112, 112), Qt.AlignCenter, text)
    p.end()
    return QIcon(pixmap)


def app_icon(name, label=""):
    if os.path.isabs(name):
        icon = QIcon(name)
    else:
        # Some launchers wrongly name the file ("foo.png") where a theme name belongs.
        stem, ext = os.path.splitext(name)
        icon = QIcon.fromTheme(stem if ext in (".png", ".svg", ".xpm") else name)
        if icon.isNull():
            path = os.path.join("/usr/share/pixmaps", name)
            if os.path.exists(path):
                icon = QIcon(path)
    if name == "application-x-executable" or icon.isNull() or icon.pixmap(48, 48).isNull():
        icon = tile_icon(label[:1].upper() or "?")
    return icon


def tween(owner, ms, step, curve=QEasingCurve.OutCubic):
    """An animation that calls step(value) as it runs. Keep it and run() it again."""
    animation = QVariantAnimation(owner)
    animation.setDuration(ms)
    animation.setEasingCurve(curve)
    animation.valueChanged.connect(step)
    return animation


def run(animation, start, end, policy=QAbstractAnimation.KeepWhenStopped):
    animation.stop()
    animation.setStartValue(float(start))
    animation.setEndValue(float(end))
    animation.start(policy)


class Button(QAbstractButton):
    """A flat square button that draws an app icon or a simple symbol, and can grow."""

    def __init__(self, parent, icon_size=GRID_ICON, symbol=""):
        super().__init__(parent)
        self.icon_size, self.symbol = icon_size, symbol
        self.app = None
        self.selected = False
        self.zoom = 1.0
        self.hop = 0.0  # 0..1 through a bounce
        self.grows = False  # grows by itself under the pointer (the dock sizes its own)
        self.growing = None
        self.middle = None  # what a middle click does
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)  # the keyboard stays in the search field
        self.setAttribute(Qt.WA_Hover)

    def show_app(self, app, icon=None):
        self.app = app
        if app:
            self.setIcon(icon)
            self.setAccessibleName(app.name)
        self.setVisible(app is not None)
        self.update()

    def grow_to(self, zoom):
        if not self.growing:
            self.growing = tween(self, 130, self.set_zoom)
        run(self.growing, self.zoom, zoom)

    def set_zoom(self, zoom):
        self.zoom = zoom
        self.update()

    def enterEvent(self, event):
        if self.grows:
            self.grow_to(CELL_ZOOM)
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self.grows:
            self.grow_to(1.0)
        super().leaveEvent(event)

    def hideEvent(self, event):
        if self.grows:
            if self.growing:
                self.growing.stop()
            self.zoom = 1.0
        super().hideEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MiddleButton and self.middle and self.rect().contains(event.pos()):
            self.middle()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        if self.selected or (self.underMouse() and not self.icon_size == DOCK_ICON):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(SELECT if self.selected else HOVER))
            p.drawRoundedRect(area, 8, 8)
        c = area.center()
        if self.symbol == "start":
            p.translate(c)
            p.scale(self.zoom, self.zoom)
            draw_clover(p, QColor(CLOVER_LIT if self.underMouse() else CLOVER))
        elif self.symbol == "close":
            p.setPen(QPen(QColor(INK), 1.5, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(c + QPointF(-4.5, -4.5), c + QPointF(4.5, 4.5))
            p.drawLine(c + QPointF(4.5, -4.5), c + QPointF(-4.5, 4.5))
        elif not self.icon().isNull():
            size = round(self.icon_size * self.zoom) - (2 if self.isDown() else 0)
            target = QRect(0, 0, size, size)
            target.moveCenter(self.rect().center())
            self.icon().paint(p, target)


class DockItem:
    """One icon in the dock: a pinned app, or something that is running."""

    def __init__(self, key, app, button):
        self.key, self.app, self.button = key, app, button
        self.windows = []  # bottom of the stack first
        self.name = app.name if app else key.split(":", 1)[-1].capitalize()


class Stage(QWidget):
    """Holds everything visible, so that all of it can slide up and down together."""

    def __init__(self, dock):
        super().__init__(dock)
        self.dock = dock

    def paintEvent(self, _):
        self.dock.paint(QPainter(self))


class Dots(QWidget):
    """One dot per page; click to jump. Many pages are squeezed closer together."""

    def __init__(self, parent, chosen):
        super().__init__(parent)
        self.pages, self.page, self.chosen = 1, 0, chosen
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Pages")

    def step(self):
        return min(16, self.width() / max(1, self.pages))

    def left(self):
        return (self.width() - self.step() * self.pages) / 2

    def show_pages(self, page, pages):
        self.page, self.pages = page, pages
        self.setVisible(pages > 1)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for i in range(self.pages):
            p.setBrush(QColor(INK if i == self.page else "#c3c8d0"))
            p.drawEllipse(QPointF(self.left() + self.step() * (i + 0.5), self.height() / 2), 3.5, 3.5)

    def mousePressEvent(self, event):
        page = int((event.x() - self.left()) // self.step())
        if 0 <= page < self.pages:
            self.chosen(page)
