#!/usr/bin/python3
"""Perch: a floating taskbar that pops up at the bottom of the screen.

Tap the Super (Win) key, or push the pointer against the bottom edge.

perch.py            start it, or open the Apps panel if it is already running
perch.py --hidden   start it without showing anything
perch.py --login    start it and show it for a moment (used at login)
perch.py --toggle   show or hide
perch.py --quit     close it and give Super back to the Whisker menu
"""

import fcntl
import math
import os
import signal
import socket
import sys
import time
import traceback

from PyQt5.QtCore import (QAbstractAnimation, QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF,
        QSocketNotifier, QStandardPaths, Qt, QTimer)
from PyQt5.QtGui import QColor, QCursor, QIcon, QPainter, QPainterPath, QPen, QRegion, QSessionManager
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QApplication, QLabel, QLineEdit, QMenu, QToolTip, QWidget

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import apps as catalogue  # noqa: E402
import motion  # noqa: E402
import x11  # noqa: E402
from widgets import (ACCENT, BOTTOM_MARGIN, Button, CELL_H, CELL_W, COLUMNS, DIM, DIVIDER_W, DOCK_H,
                     DOCK_ICON, DOCK_PAD, DOCK_SLOT, DockItem, Dots, GAP, HEADER_H, HOP, LINE,
                     LOGIN_SHOW, PAGE, PANEL_H, PANEL_W, POINTER, ROWS, SHADOW, SLIDE_MS, START_W,
                     STYLE, Stage, app_icon, run, tween, tile_icon)  # noqa: E402
import xcape  # noqa: E402

SERVER = f"perch-{os.getuid()}"
MORE = "more:"  # the dock item holding the windows there is no room for
ICON = os.path.join(HERE, "perch.svg")

class Dock(QWidget):
    def __init__(self, xlib):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.xlib = xlib
        self.setWindowTitle("Perch")
        self.setWindowIcon(QIcon(ICON))
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self.stage = Stage(self)
        self.apps, self.by_id, self.icons, self.stamp = [], {}, {}, None
        self.pins, self.matches = [], []
        self.page, self.selected = 0, 0
        self.arrows = False  # the highlight has been asked for with the keyboard
        self.panel_open = False
        self.problem = ""
        self.items, self.index, self.active_key = [], {}, None
        self.seen = []  # running, unpinned apps in the order they first appeared
        self.dock = QRect()
        self.progress = 0.0  # how far the dock has slid up, 0..1
        self.sliding = tween(self, SLIDE_MS, self.place_slide)
        self.sliding.finished.connect(self.finish_dismiss)  # does nothing unless closing
        self.closing = False
        self.peek = False  # popped up by the pointer: has not taken the keyboard
        self.hold_until = 0.0
        self.anchor = None  # where the pointer is, so magnified icons stay under it
        self.last_active, self.desktop = 0, 0
        self.last_pointer = None
        self.edge_reveal = catalogue.load_settings().get("edge_reveal", True) is not False
        self.reveal = motion.EdgeReveal()
        self.ticks = 0

        self.leaving = QTimer(self)  # lets a bounce be seen before the dock goes
        self.leaving.setSingleShot(True)
        self.leaving.timeout.connect(self.dismiss)
        self.magnifier = QTimer(self)
        self.magnifier.setInterval(16)
        self.magnifier.timeout.connect(self.magnify_step)
        self.watcher = QTimer(self)
        self.watcher.setInterval(60)
        self.watcher.timeout.connect(self.watch)

        self.start = Button(self.stage, symbol="start")
        self.start.setAccessibleName("Apps")
        self.start.clicked.connect(lambda: self.set_panel(not self.panel_open))
        self.start.setContextMenuPolicy(Qt.CustomContextMenu)
        self.start.customContextMenuRequested.connect(self.start_menu)

        self.title = QLabel("Apps", self.stage)
        self.title.setStyleSheet("font-size: 16px; font-weight: 600;")
        self.search = QLineEdit(self.stage)
        self.search.setPlaceholderText("Search")
        self.search.setAccessibleName("Search apps")
        self.search.setContextMenuPolicy(Qt.NoContextMenu)
        self.search.textChanged.connect(self.filter)
        self.search.installEventFilter(self)
        self.close_button = Button(self.stage, symbol="close")
        self.close_button.setAccessibleName("Close the Apps panel")
        self.close_button.setToolTip("Close")
        self.close_button.clicked.connect(lambda: self.set_panel(False))
        self.cells = []
        for _ in range(PAGE):
            cell = Button(self.stage)
            cell.grows = True
            cell.clicked.connect(lambda _, b=cell: self.launch(b.app))
            cell.setContextMenuPolicy(Qt.CustomContextMenu)
            cell.customContextMenuRequested.connect(lambda at, b=cell: self.app_menu(b, at))
            cell.installEventFilter(self)
            self.cells.append(cell)
        self.cell_set = set(self.cells)
        self.dots = Dots(self.stage, self.go_to_page)
        self.status = QLabel(self.stage)
        self.empty = QLabel("No apps match", self.stage)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet(f"color: {DIM}; font-size: 14px;")

        self.bubble = QLabel(self.stage)
        self.bubble.setObjectName("bubble")
        self.bubble.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.bubble.hide()

        self.refresh_apps()
        self.place()
        self.set_panel(False)
        self.watcher.start()

    # ---- contents

    def icon_for(self, app):
        key = (app.icon, app.name[:1])
        if key not in self.icons:
            self.icons[key] = app_icon(app.icon, app.name)
        return self.icons[key]

    def refresh_apps(self):
        """Read the launchers again if any were installed or removed since last time."""
        stamp = catalogue.stamp()
        if stamp != self.stamp:
            self.stamp = stamp
            self.apps = catalogue.installed()
            self.by_id = {a.id: a for a in self.apps}
            self.icons.clear()
        self.pins = [p for p in catalogue.load_pins(self.apps) if p in self.by_id]
        self.index = catalogue.window_index(self.apps, self.pins)
        self.refresh_windows()
        self.filter()

    def window_icon(self, key, app):
        if app:
            return self.icon_for(app)
        name = key.split(":", 1)[-1]
        if name not in self.icons:
            self.icons[name] = app_icon(name, name)
        return self.icons[name]

    def refresh_windows(self):
        """Match the dock's icons to what is pinned and what is running."""
        windows = []
        if self.xlib:
            own = int(self.winId())
            windows = [w for w in self.xlib.windows() if w["id"] != own]
        groups = catalogue.group_windows(self.index, windows)
        self.seen = [k for k in self.seen if k in groups] + [k for k in groups if k not in self.seen]
        screen = QApplication.primaryScreen()
        room = max(1, ((screen.geometry().width() if screen else 1280) - 400) // DOCK_SLOT)
        keys = self.pins + [k for k in self.seen if k not in self.pins]
        if len(keys) > room:  # the last place stands for everything that does not fit
            keys, rest = keys[:room - 1] + [MORE], keys[room - 1:]
            groups[MORE] = [w for k in rest for w in groups.get(k, [])]

        old = {item.key: item for item in self.items}
        changed = keys != [item.key for item in self.items]
        if changed:
            for key, item in old.items():
                if key not in keys:
                    item.button.hide()
                    item.button.deleteLater()
            self.items = [old.get(k) or self.new_item(k) for k in keys]
        for item in self.items:
            item.windows = groups.get(item.key, [])
            if item.key == MORE:
                item.name = f"{len(item.windows)} more windows"
            if item.app:  # the launchers may have been read again
                item.app = self.by_id.get(item.key, item.app)
                item.button.show_app(item.app, self.icon_for(item.app))
        if self.xlib:
            self.desktop = self.xlib.current_desktop()
            active = self.xlib.active_window()
            if active != int(self.winId()):  # while we have the keyboard, remember who had it
                self.last_active = active
        front = next((w for w in windows if w["id"] == self.last_active and not w["minimized"]
                      and self.here(w)), None)
        self.active_key = next((i.key for i in self.items if front in i.windows), None) if front else None
        if changed:
            self.layout_dock()
        self.stage.update()

    def here(self, window):
        """Is the window on the workspace being looked at?"""
        return window["desktop"] in (None, self.desktop, 0xFFFFFFFF)

    def new_item(self, key):
        app = self.by_id.get(key)
        button = Button(self.stage, DOCK_ICON)
        item = DockItem(key, app, button)
        button.app = app
        button.setIcon(tile_icon("…") if key == MORE else self.window_icon(key, app))
        button.setAccessibleName(item.name)
        button.clicked.connect(lambda _, i=item: self.press_item(i))
        button.middle = lambda i=item: self.launch(i.app, button=i.button)
        button.setContextMenuPolicy(Qt.CustomContextMenu)
        button.customContextMenuRequested.connect(lambda at, i=item: self.app_menu(i.button, at, i))
        button.show()
        return item

    def press_item(self, item):
        """Click: open it, bring it forward, or tuck it away if it is already in front."""
        self.refresh_windows()
        if item.key == MORE:
            self.app_menu(item.button, QPoint(0, 0), item)
            return
        if not item.windows:
            self.launch(item.app, button=item.button)
            return
        if item.key == self.active_key:
            self.xlib.minimize(self.last_active)
        else:  # prefer a window here; otherwise activating takes us to its workspace
            nearby = [w for w in item.windows if self.here(w)]
            self.xlib.activate((nearby or item.windows)[-1]["id"])
        self.dismiss()

    def filter(self, *_):
        self.matches = catalogue.search(self.apps, self.search.text())
        self.page = self.selected = 0
        self.arrows = False
        self.problem = ""
        self.show_page()

    def pages(self):
        return max(1, -(-len(self.matches) // PAGE))

    def show_page(self):
        first = self.page * PAGE
        shown = self.matches[first:first + PAGE]
        for i, cell in enumerate(self.cells):
            app = shown[i] if i < len(shown) else None
            cell.show_app(app, self.icon_for(app) if app else None)
            if not self.panel_open:
                cell.hide()
        self.dots.show_pages(self.page, self.pages())
        self.empty.setVisible(self.panel_open and not self.matches)
        self.mark()

    def mark(self):
        """Highlight the app Enter would start, and name it, while searching or using arrows."""
        active = self.arrows or bool(self.search.text().strip())
        first = self.page * PAGE
        for i, cell in enumerate(self.cells):
            cell.selected = active and first + i == self.selected
            cell.update()
        name = self.matches[self.selected].name if active and self.selected < len(self.matches) else ""
        self.say(self.problem or name)

    def say(self, text):
        style = f"color: {'#c4314b' if self.problem else DIM}; font-size: 12px;"
        if self.status.styleSheet() != style:
            self.status.setStyleSheet(style)
        metrics = self.status.fontMetrics()
        self.status.setText(metrics.elidedText(text, Qt.ElideRight, self.status.width()))

    def go_to_page(self, page):
        page = max(0, min(page, self.pages() - 1))
        if page != self.page:
            self.page = page
            self.selected = page * PAGE
            self.show_page()

    def move_selection(self, by):
        if not self.matches:
            return
        if not self.arrows and not self.search.text().strip():
            self.arrows = True  # the first arrow press only reveals the highlight
        else:
            self.arrows = True
            self.selected = max(0, min(self.selected + by, len(self.matches) - 1))
        if self.selected // PAGE != self.page:
            self.page = self.selected // PAGE
            self.show_page()
        else:
            self.mark()

    # ---- actions

    def bounce(self, button):
        def step(t):
            button.hop = t
            self.layout_dock()

        run(tween(button, 360, step, QEasingCurve.Linear), 0, 1, QAbstractAnimation.DeleteWhenStopped)

    def launch(self, app, action=None, button=None):
        if not app:
            return
        problem = app.launch(action)
        if problem:
            self.set_panel(True)
            self.problem = f"Could not open {app.name}: {problem}"
            self.say(self.problem)
        elif button:
            self.bounce(button)
            self.leaving.start(380)
        else:
            self.dismiss()

    def app_menu(self, button, at, item=None):
        app = item.app if item else button.app
        name = item.name if item else app.name if app else ""
        if not name:
            return
        if not item:
            item = next((i for i in self.items if i.app and i.app.id == app.id), None)
        menu = QMenu(self)
        menu.addAction(name.replace("&", "&&")).setEnabled(False)
        menu.addSeparator()
        windows = item.windows if item else []
        mixed = item is not None and item.key == MORE
        for window in reversed(windows if mixed else windows[-8:]):
            title = menu.fontMetrics().elidedText(window["title"] or name, Qt.ElideRight, 320)
            menu.addAction(title.replace("&", "&&"), lambda w=window["id"]: (self.xlib.activate(w), self.dismiss()))
        if windows:
            menu.addSeparator()
        if app:
            for key, label in app.actions():
                menu.addAction(label.replace("&", "&&"), lambda k=key: self.launch(app, k))
            menu.addAction("Open another" if windows else "Open", lambda: self.launch(app))
            menu.addSeparator()
            if app.id in self.pins:
                index = self.pins.index(app.id)
                menu.addAction("Unpin from dock", lambda: self.set_pins([p for p in self.pins if p != app.id]))
                if item and button is item.button:
                    for text, to in (("Move left", index - 1), ("Move right", index + 1)):
                        action = menu.addAction(text, lambda to=to: self.move_pin(app.id, to))
                        action.setEnabled(0 <= to < len(self.pins))
            else:
                action = menu.addAction("Pin to dock", lambda: self.set_pins(self.pins + [app.id]))
                action.setEnabled(len(self.pins) < catalogue.MAX_PINNED)
        if windows and not mixed:  # "close all" on a mixed bag would be a trap
            menu.addSeparator()
            ids = [w["id"] for w in windows]
            menu.addAction("Close all windows" if len(ids) > 1 else "Close window",
                           lambda: [self.xlib.close_window(w) for w in ids])
        self.bubble.hide()
        menu.exec_(button.mapToGlobal(at))
        menu.deleteLater()

    def move_pin(self, app_id, to):
        pins = [p for p in self.pins if p != app_id]
        pins.insert(to, app_id)
        self.set_pins(pins)

    def set_pins(self, pins):
        self.pins = [p for p in pins if p in self.by_id]
        problem = ""
        try:
            catalogue.save_pins(self.pins)
        except OSError as e:
            problem = f"Could not save pinned apps: {e.strerror}"
        page, selected, arrows = self.page, self.selected, self.arrows
        self.index = catalogue.window_index(self.apps, self.pins)
        self.refresh_windows()
        self.layout_dock()
        self.set_panel(self.panel_open)
        # Redrawing the panel starts it from the top: put the user back where they were.
        self.page, self.selected, self.arrows = min(page, self.pages() - 1), selected, arrows
        self.problem = problem
        self.show_page()

    def start_menu(self, at):
        menu = QMenu(self)
        edge = menu.addAction("Pop up at the bottom edge")
        edge.setCheckable(True)
        edge.setChecked(self.edge_reveal)
        edge.toggled.connect(self.set_edge_reveal)
        menu.addSeparator()
        menu.addAction("Quit Perch (until next login)", QApplication.quit)
        self.bubble.hide()
        menu.exec_(self.start.mapToGlobal(at))
        menu.deleteLater()

    def set_edge_reveal(self, on):
        self.edge_reveal = on
        try:
            catalogue.save_setting("edge_reveal", on)
        except OSError as e:
            print(f"Could not save the setting: {e.strerror}", file=sys.stderr)

    # ---- layout and painting

    def dock_width(self, scales=None):
        widths = sum(DOCK_SLOT * s for s in scales) if scales else DOCK_SLOT * len(self.items) + START_W
        gaps = DIVIDER_W + (DIVIDER_W if self.loose_from() is not None else 0)
        return round(DOCK_PAD * 2 + gaps + widths)

    def loose_from(self):
        """Index of the first running, unpinned icon, which a divider sets apart."""
        found = next((n for n, item in enumerate(self.items) if item.key not in self.pins), None)
        return found if found else None

    def buttons(self):
        return [self.start] + [item.button for item in self.items]

    def positions(self, scales, anchor=None):
        """(left, width) of each dock button, and the dock's own left and width.

        Centred, unless an anchor is given: then whatever rests under that x stays under it
        while the icons around it grow.
        """
        width = self.dock_width(scales)
        left = (self.width() - width) / 2
        x, found, loose = left + DOCK_PAD, [], self.loose_from()
        for n, scale in enumerate(scales):
            if loose is not None and n == loose + 1:
                x += DIVIDER_W
            size = (START_W if n == 0 else DOCK_SLOT) * scale
            found.append((x, size))
            x += size + (DIVIDER_W if n == 0 else 0)
        if anchor is not None:
            resting, rest_left, rest_width = self.positions([1.0] * len(scales))
            shift = motion.keep_under(anchor, motion.edges(resting, rest_left, rest_width),
                                      motion.edges(found, left, width))
            found, left = [(at + shift, size) for at, size in found], left + shift
        return found, left, width

    def layout_dock(self):
        """Put the dock's buttons where their current sizes and bounces say."""
        buttons = self.buttons()
        places, left, width = self.positions([b.zoom for b in buttons], self.anchor)
        top = SHADOW + PANEL_H + POINTER + GAP
        self.dock = QRect(round(left), top, round(width), DOCK_H)
        floor = top + (DOCK_H + DOCK_SLOT) // 2
        for button, (x, size) in zip(buttons, places):
            height = round(DOCK_SLOT * button.zoom)
            lift = round(HOP * abs(math.sin(math.pi * 2 * button.hop)) * (1 - button.hop / 2)) if button.hop < 1 else 0
            button.setGeometry(round(x), floor - height - lift, round(x + size) - round(x), height)
        self.update_mask()
        self.stage.update()

    def place(self):
        """Span the bottom of the main screen; only the cards themselves take clicks."""
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        height = SHADOW + PANEL_H + POINTER + GAP + DOCK_H + BOTTOM_MARGIN
        self.setFixedSize(area.width(), height)
        self.stage.resize(area.width(), height)
        self.move(area.x(), area.y() + area.height() - height)

        self.panel = QRect((area.width() - PANEL_W) // 2, SHADOW, PANEL_W, PANEL_H)
        self.layout_dock()

        left, top = self.panel.x(), self.panel.y()
        self.title.setGeometry(left + 22, top + 16, 90, 30)
        self.search.setGeometry(left + (PANEL_W - 240) // 2, top + 17, 240, 28)
        self.close_button.setGeometry(left + PANEL_W - 50, top + 14, 34, 34)
        for i, cell in enumerate(self.cells):
            cell.setGeometry(left + 12 + i % COLUMNS * CELL_W, top + HEADER_H + i // COLUMNS * CELL_H,
                             CELL_W, CELL_H)
        self.empty.setGeometry(left, top + HEADER_H, PANEL_W, ROWS * CELL_H)
        footer = top + HEADER_H + ROWS * CELL_H
        self.status.setGeometry(left + 22, footer + 4, 220, 28)
        self.dots.setGeometry(left + 250, footer + 4, PANEL_W - 500, 28)

    def set_panel(self, is_open):
        self.panel_open = is_open
        if not is_open:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        for widget in (self.title, self.search, self.close_button, self.status):
            widget.setVisible(is_open)
        self.filter()
        self.dots.setVisible(is_open and self.pages() > 1)
        if is_open:
            self.search.setFocus()
        else:
            self.setFocus()
        if is_open and self.isVisible():
            self.peek = False  # someone is using it: it stays until dismissed, with the keyboard
            self.xlib.focus(int(self.winId()))
        self.place_slide(self.progress)

    def update_mask(self):
        """Clicks outside the cards must reach whatever is underneath."""
        region = QRegion(self.dock.adjusted(-8, -6, 8, 10))
        for button in self.buttons():
            if button.zoom > 1 or 0 < button.hop < 1:
                region += QRegion(button.geometry())
        if not self.bubble.isHidden():
            region += QRegion(self.bubble.geometry())
        if self.panel_open:
            region += QRegion(self.panel.adjusted(-8, -6, 8, POINTER + 2))
        region.translate(0, self.stage.y())
        region &= QRegion(self.rect())
        self.setMask(region if not region.isEmpty() else QRegion(0, self.height() - 1, 1, 1))

    def card(self, p, path):
        for spread in range(8, 0, -1):  # a soft shadow from stacked faint outlines
            p.setPen(QPen(QColor(20, 30, 50, 5), spread * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path.translated(0, 2))
        p.setPen(QPen(QColor(0, 0, 0, 28), 1))
        p.setBrush(QColor("white"))
        p.drawPath(path)

    def paint(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        dock = QPainterPath()
        dock.addRoundedRect(QRectF(self.dock), 12, 12)
        self.card(p, dock)
        p.setPen(QPen(QColor(LINE), 1))
        loose = self.loose_from()
        before = [self.start] + ([self.items[loose - 1].button] if loose is not None else [])
        for button in before:
            x = button.geometry().x() + button.width() + DIVIDER_W / 2
            p.drawLine(QPointF(x, self.dock.y() + 14), QPointF(x, self.dock.bottom() - 13))
        p.setPen(Qt.NoPen)
        for item in self.items:  # a dot for running, a bar for the one in front
            if item.windows:
                front = item.key == self.active_key
                size = 14 if front else 5
                x = item.button.geometry().x() + item.button.width() / 2
                p.setBrush(QColor(ACCENT if front else "#9aa0a8"))
                p.drawRoundedRect(QRectF(x - size / 2, self.dock.bottom() - 6, size, 4), 2, 2)
        if not self.panel_open:
            return
        panel = QPainterPath()
        panel.addRoundedRect(QRectF(self.panel), 10, 10)
        resting, _, _ = self.positions([1.0] * len(self.buttons()))
        tip_x = round(resting[0][0] + resting[0][1] / 2)
        tip_x = max(self.panel.x() + 24, min(tip_x, self.panel.right() - 24))
        base = self.panel.y() + self.panel.height() - 1
        triangle = QPainterPath(QPointF(tip_x - POINTER, base))
        triangle.lineTo(tip_x, base + POINTER)
        triangle.lineTo(tip_x + POINTER, base)
        triangle.closeSubpath()
        self.card(p, panel.united(triangle))
        # magnifying glass in the search field
        s = self.search.geometry()
        c = QPointF(s.x() + 10, s.y() + 12)
        p.setPen(QPen(QColor(DIM), 1.6, Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, 4.5, 4.5)
        p.drawLine(c + QPointF(-3.3, 3.3), c + QPointF(-6.5, 6.5))

    # ---- showing, hiding and the pointer

    def shown(self):
        return self.isVisible() and not self.closing

    def open(self, timestamp=0, panel=False, peek=False):
        self.leaving.stop()
        if not self.isVisible():
            self.progress = 0.0
            self.bubble.hide()
            self.anchor = self.last_pointer = None
            for button in self.buttons():
                button.zoom, button.hop = 1.0, 1.0
        self.winId()  # make sure there is a window to set properties on
        was_open = self.shown()
        self.closing = False
        self.peek = peek
        if not was_open:
            self.refresh_apps()
            self.place()
        self.set_panel(panel)
        if not self.isVisible():
            # Not WA_ShowWithoutActivating: Qt only reads that when it first creates the window.
            self.windowHandle().setProperty("_q_showWithoutActivating", peek)
            self.place_slide(0.0)
            self.show()
        self.raise_()
        if peek:
            self.xlib.stick(int(self.winId()))
        else:
            self.xlib.focus(int(self.winId()), timestamp)
            self.activateWindow()
        self.slide(1.0)

    def place_slide(self, progress):
        self.progress = progress
        travel = self.height() if self.panel_open else self.height() - SHADOW - PANEL_H + 60
        self.stage.move(0, round((1 - progress) * travel))
        self.update_mask()

    def slide(self, to):
        run(self.sliding, self.progress, to)

    def dismiss(self):
        self.leaving.stop()
        self.reveal.dismissed()
        if not self.shown():
            return
        self.closing = True
        self.bubble.hide()
        QToolTip.hideText()
        if QApplication.activePopupWidget():
            QApplication.activePopupWidget().close()
        self.slide(0.0)

    def finish_dismiss(self):
        if self.closing:
            self.closing = False
            self.magnifier.stop()
            self.hide()

    def toggle(self, timestamp=0):
        if self.shown() and not self.peek:
            self.dismiss()
        else:
            self.open(timestamp)

    def near(self, x, y):
        """Is the pointer (screen coordinates) on or just around the dock?"""
        local = QPoint(x, y) - self.pos()
        zone = self.dock.adjusted(-30, -50, 30, BOTTOM_MARGIN + 2)  # down to the screen edge
        return zone.contains(local) or (self.panel_open and self.panel.adjusted(-20, -20, 20, 40).contains(local))

    def watch(self):
        """Follow the pointer: pop up at the bottom edge, drop away again, start magnifying."""
        primary = QApplication.primaryScreen()
        if not self.xlib or primary is None:  # no screen for a moment while monitors change
            return
        pointer = QCursor.pos()  # Qt's units, which differ from X pixels when scaling is on
        x, y = pointer.x(), pointer.y()
        mask = self.xlib.pointer()[2]
        now = time.monotonic()
        screen = primary.geometry()
        self.watcher.setInterval(60 if self.shown() else 100)
        if not self.shown():
            at_edge = self.edge_reveal and y >= screen.bottom() - 1 and screen.left() <= x <= screen.right()
            held = bool(mask & 0x1F00)  # something is being dragged
            blocked = held or (at_edge and (QApplication.activePopupWidget() is not None
                                            or self.xlib.fullscreen_active()))
            if self.reveal.hidden(now, at_edge, blocked):
                self.open(peek=True)
            return
        self.ticks += 1
        if self.ticks % 12 == 0 and not QApplication.activePopupWidget():
            self.refresh_windows()
        near = self.near(x, y)
        row = near and y - self.y() >= self.dock.y() - 40  # the icons, not the panel above them
        if row and pointer != self.last_pointer and not self.magnifier.isActive() \
                and not QApplication.activePopupWidget():
            self.magnifier.start()
        if self.peek:
            blocked = QApplication.activePopupWidget() is not None or now < self.hold_until
            if self.reveal.peeking(now, near, blocked):
                self.dismiss()

    def magnify_step(self):
        """One frame of the icons swelling towards the pointer, or settling back."""
        if QApplication.activePopupWidget() or not self.isVisible() or QApplication.primaryScreen() is None:
            self.magnifier.stop()
            return
        pointer = QCursor.pos()
        local = pointer - self.pos() - QPoint(0, self.stage.y())
        buttons = self.buttons()
        resting, left, width = self.positions([1.0] * len(buttons))
        top = self.dock.y()
        over = (self.shown() and left - 10 <= local.x() <= left + width + 10
                and top - 30 <= local.y() <= self.height())
        centres = [at + size / 2 for at, size in resting]
        targets = motion.magnify(centres, local.x() if over else None)
        if over:
            self.anchor = local.x()
        settled = True
        for button, target in zip(buttons, targets):
            button.zoom = motion.approach(button.zoom, target)
            settled = settled and button.zoom == target
        under = next((n for n, b in enumerate(buttons) if over and b.x() <= local.x() < b.x() + b.width()), None)
        self.name_bubble(under)
        self.layout_dock()
        for button in buttons:
            button.update()
        still = pointer == self.last_pointer
        self.last_pointer = pointer
        if settled and (still or not over):
            self.magnifier.stop()

    def name_bubble(self, n):
        """Name the dock icon under the pointer, in a little label above it."""
        if n is None:
            self.bubble.hide()
            return
        button = self.buttons()[n]
        text = self.items[n - 1].name if n else "Apps"
        if self.bubble.text() != text:
            self.bubble.setText(text)
        self.bubble.adjustSize()
        x = button.x() + (button.width() - self.bubble.width()) // 2
        self.bubble.move(x, button.y() - self.bubble.height() - 4)
        self.bubble.show()
        self.bubble.raise_()

    def closeEvent(self, event):  # Alt+F4 only hides
        event.ignore()
        self.dismiss()

    def changeEvent(self, event):
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            QTimer.singleShot(150, self.hide_if_left)
        super().changeEvent(event)

    def hide_if_left(self):
        """Another window took over (Alt+Tab, a shortcut opening something): get out of the way."""
        if self.shown() and not self.peek and not self.isActiveWindow() and not QApplication.activePopupWidget():
            self.dismiss()

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.KeyPress:
            return self.key(event)
        if watched in self.cell_set and event.type() == QEvent.Enter and watched.app and not self.problem:
            self.say(watched.app.name)
        elif watched in self.cell_set and event.type() == QEvent.Leave:
            self.mark()
        return False

    def key(self, event):
        """Keys that mean something to the dock. True if used up."""
        key = event.key()
        if key == Qt.Key_Escape:
            self.dismiss()
        elif not self.panel_open:
            return False
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            if self.selected < len(self.matches):
                self.launch(self.matches[self.selected])
        elif key in (Qt.Key_PageDown, Qt.Key_PageUp):
            self.go_to_page(self.page + (1 if key == Qt.Key_PageDown else -1))
        elif key in (Qt.Key_Down, Qt.Key_Up):
            self.move_selection(COLUMNS if key == Qt.Key_Down else -COLUMNS)
        elif key in (Qt.Key_Right, Qt.Key_Left, Qt.Key_Tab, Qt.Key_Backtab):
            self.move_selection(1 if key in (Qt.Key_Right, Qt.Key_Tab) else -1)
        else:
            return False
        return True

    def keyPressEvent(self, event):
        if self.key(event):
            return
        text = event.text()
        plain = not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)
        if not self.panel_open and plain and text.isprintable() and text.strip():
            self.set_panel(True)  # just start typing to search
            self.search.setText(text)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.angleDelta().x()
        if self.panel_open and delta and self.panel.contains(event.pos()):
            self.go_to_page(self.page + (-1 if delta > 0 else 1))


class SuperKey:
    """Turns raw X events into dock actions."""

    def __init__(self, xlib, dock):
        self.xlib, self.dock = xlib, dock
        self.tap = x11.TapDetector(xlib.keysym, xlib.others_down)
        self.was_visible = False
        self.notifier = QSocketNotifier(xlib.watch(), QSocketNotifier.Read)
        self.notifier.activated.connect(self.read)

    def read(self, *_):
        for kind, detail, stamp in self.xlib.read():
            if kind == "press":
                if self.tap.press(detail, stamp):
                    # Remember now: something grabbing the keyboard may hide us before release.
                    self.was_visible = self.dock.shown() and not self.dock.peek
            elif kind == "release":
                if self.tap.release(detail, stamp):
                    if self.was_visible:
                        self.dock.dismiss()
                    elif self.dock.shown() or not self.xlib.keyboard_grabbed():
                        self.dock.open(stamp)
            else:
                self.tap.button()
                if detail in (1, 2, 3):
                    self.clicked_somewhere()

    def clicked_somewhere(self):
        """Hide on a click outside, including places that never take the focus (the panel)."""
        dock = self.dock
        if not dock.shown() or QApplication.activePopupWidget():
            return
        inside = dock.mask().translated(dock.geometry().topLeft())
        if not inside.contains(QCursor.pos()):
            dock.dismiss()


def runtime_folder():
    """A folder private to this user, the same however we were started."""
    return QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation)


def socket_path():
    return os.path.join(runtime_folder(), SERVER + ".sock")


def send(word):
    """Hand a command to the copy already running. False if there is none."""
    link = QLocalSocket()
    link.connectToServer(socket_path())
    if not link.waitForConnected(500):
        return False
    link.write(word.encode() + b"\n")
    link.waitForBytesWritten(500)
    link.disconnectFromServer()
    return True


def main(argv):
    words = {"--hidden": "hidden", "--login": "login", "--toggle": "toggle", "--apps": "apps", "--quit": "quit"}
    if len(argv) > 2 or (len(argv) == 2 and argv[1] not in words):
        print(__doc__.strip())
        return 0 if argv[1:] in (["-h"], ["--help"]) else 2
    word = words[argv[1]] if len(argv) == 2 else ""  # "" is a plain start

    # We draw without OpenGL; not loading it saves about 90 MB. Set only while Qt starts, so
    # that the programs we launch do not inherit it.
    ours = "QT_XCB_GL_INTEGRATION" not in os.environ
    if ours:
        os.environ["QT_XCB_GL_INTEGRATION"] = "none"
    app = QApplication(argv[:1])
    app.setApplicationName("perch")
    app.setDesktopFileName("perch")
    app.setQuitOnLastWindowClosed(False)
    app.setFallbackSessionManagementEnabled(False)
    # The autostart entry starts us; the session manager must not start a second copy.
    app.saveStateRequest.connect(lambda manager: manager.setRestartHint(QSessionManager.RestartNever))

    # Only the copy holding the lock may run; any other passes its command on and leaves.
    # The kernel drops the lock however we die, so it can never be left over.
    lock = open(os.path.join(runtime_folder(), SERVER + ".lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        for _ in range(30):  # the other copy may still be starting
            if send(word or "apps"):
                return 0
            time.sleep(0.1)
        print("Perch is already running but not responding.", file=sys.stderr)
        return 1
    if word == "quit":
        xcape.restore()  # in case an earlier copy was killed before it could
        return 0

    os.chdir(os.path.expanduser("~"))  # programs we start should begin at home
    app.setStyle("Fusion")  # a light look of our own, whatever the desktop theme
    app.setStyleSheet(STYLE)
    xlib = x11.X11()
    dock = Dock(xlib)
    dock.winId()  # Qt decides about OpenGL when the first window is made
    if ours:
        del os.environ["QT_XCB_GL_INTEGRATION"]

    def command(what):
        if what == "toggle":
            dock.toggle()
        elif what == "apps":
            dock.open(panel=True)
        elif what == "login" and not dock.shown():  # show that it is there
            dock.open(peek=True)
            dock.hold_until = time.monotonic() + LOGIN_SHOW
        elif what == "quit":
            app.quit()

    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(socket_path())
    if not server.listen(socket_path()):
        print(f"Cannot listen for commands: {server.errorString()}", file=sys.stderr)
        return 1

    def connected():
        link = server.nextPendingConnection()
        link.setParent(server)

        def read():
            while link.canReadLine():
                command(bytes(link.readLine()).decode(errors="replace").strip())

        link.readyRead.connect(read)
        link.disconnected.connect(link.deleteLater)
        read()

    server.newConnection.connect(connected)

    # Signals only wake Python between Qt events, so route them through a socket.
    waker, sleeper = socket.socketpair()
    waker.setblocking(False)
    signal.set_wakeup_fd(waker.fileno())
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda *_: None)
    signals = QSocketNotifier(sleeper.fileno(), QSocketNotifier.Read)
    signals.activated.connect(lambda *_: app.quit())

    # PyQt ends the process on an unhandled error, which would leave the Win key dead.
    # Report it and carry on instead.
    sys.excepthook = traceback.print_exception
    app.primaryScreenChanged.connect(lambda _: dock.place() if dock.isVisible() else None)

    key = SuperKey(xlib, dock)  # take over Super only once everything else works
    xcape.stop()
    # At login the desktop may start xcape after us, so keep looking.
    keeper = QTimer()
    keeper.timeout.connect(xcape.stop)
    keeper.start(3000)
    QTimer.singleShot(60000, keeper.stop)

    if word:
        QTimer.singleShot(0, lambda: command(word))
    try:
        return app.exec_()
    finally:
        keeper.stop()
        key.notifier.setEnabled(False)
        server.close()
        xcape.restore()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
