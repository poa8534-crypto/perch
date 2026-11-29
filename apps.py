"""Installed applications, search, settings, and which window belongs to which app."""

import json
import os
import warnings

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                      "perch", "config.json")
MAX_PINNED = 14
# One of each, taking the first that is installed, until the user pins their own.
DEFAULT_PINS = (
    ("thunar.desktop", "org.gnome.Nautilus.desktop"),
    ("qterminal.desktop", "xfce4-terminal.desktop", "org.gnome.Terminal.desktop"),
    ("firefox-esr.desktop", "firefox.desktop", "google-chrome.desktop", "chromium.desktop"),
    ("org.xfce.mousepad.desktop", "org.gnome.TextEditor.desktop"),
    ("org.xfce.ristretto.desktop", "org.gnome.eog.desktop"),
    ("mate-calc.desktop", "org.gnome.Calculator.desktop"),
    ("xfce-settings-manager.desktop", "org.gnome.Settings.desktop"),
)


class App:
    def __init__(self, info):
        self.info = info
        self.id = info.get_id()
        self.name = info.get_display_name() or info.get_name() or self.id
        get = getattr(info, "get_generic_name", lambda: None)
        words = list(getattr(info, "get_keywords", lambda: [])() or [])
        words += [get() or "", os.path.basename(info.get_executable() or ""), self.id[:-len(".desktop")]]
        self.keywords = " ".join(words).casefold()
        self.description = info.get_description() or ""
        icon = info.get_icon()
        self.icon = icon.to_string() if icon else ""
        self.wm_class = (getattr(info, "get_startup_wm_class", lambda: None)() or "").casefold()
        self.program = os.path.basename(info.get_executable() or "").casefold()

    def launch(self, action=None):
        """Start the program, or one of its extra actions. Returns "" or an error message."""
        try:
            if action:
                self.info.launch_action(action, None)
            else:
                self.info.launch([], None)
        except GLib.Error as e:
            return e.message
        return ""

    def actions(self):
        """(key, label) of the launcher's extra actions, such as "New Private Window"."""
        keys = getattr(self.info, "list_actions", lambda: [])()
        return [(k, self.info.get_action_name(k)) for k in keys]


# Programs that start other programs: their name says nothing about the window.
LAUNCHERS = {"sh", "bash", "zsh", "env", "python", "python3", "perl", "ruby", "java", "node", "sudo",
             "pkexec", "exo-open", "xdg-open", "gtk-launch", "x-terminal-emulator", "flatpak", "snap"}


def window_index(apps, preferred=()):
    """Lower-case window class -> app. Better clues win, then pinned apps."""
    index = {}
    ordered = sorted(apps, key=lambda a: a.id not in preferred)
    clues = (lambda a: [a.wm_class],
             lambda a: [a.id[:-len(".desktop")].casefold()],
             lambda a: [a.id[:-len(".desktop")].casefold().split(".")[-1]],
             lambda a: [] if a.program in LAUNCHERS else [a.program])
    for clue in clues:
        for app in ordered:
            for key in clue(app):
                if key:
                    index.setdefault(key, app)
    return index


def group_windows(index, windows):
    """Split windows by owner: {app id or "window:<class>": [windows, bottom of stack first]}."""
    groups = {}
    for window in windows:
        names = [c.casefold() for c in window["classes"]]
        app = next((index[n] for n in reversed(names) if n in index), None)
        key = app.id if app else "window:" + (names[-1] if names else str(window["id"]))
        groups.setdefault(key, []).append(window)
    return groups


def installed():
    """Every application the desktop's own menu would show, sorted by name."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        found = [App(i) for i in Gio.AppInfo.get_all() if i.should_show() and i.get_id()]
    ours = "perch.desktop"
    return sorted((a for a in found if a.id != ours), key=lambda a: (a.name.casefold(), a.id))


def data_folders():
    homes = [GLib.get_user_data_dir()] + list(GLib.get_system_data_dirs())
    return [os.path.join(h, "applications") for h in homes]


def stamp():
    """Changes whenever a launcher is added, removed or replaced."""
    times = []
    for folder in data_folders():
        for root, _, _ in os.walk(folder):
            try:
                times.append((root, os.stat(root).st_mtime_ns))
            except OSError:
                pass
    return tuple(times)


def search(apps, text):
    """Apps matching every word, best first: name start, word start, inside name, keywords."""
    words = text.casefold().split()
    if not words:
        return list(apps)
    query = " ".join(words)
    ranked = []
    for app in apps:
        name = app.name.casefold()
        if not all(w in name or w in app.keywords for w in words):
            continue
        if name.startswith(query):
            rank = 0
        elif any(part.startswith(words[0]) for part in name.split()):
            rank = 1
        elif all(w in name for w in words):
            rank = 2
        else:
            rank = 3
        ranked.append((rank, name, app.id, app))
    return [r[-1] for r in sorted(ranked, key=lambda r: r[:3])]


def default_pins(apps):
    have = {a.id for a in apps}
    return [found for choices in DEFAULT_PINS if (found := next((c for c in choices if c in have), None))]


def load_settings():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            found = json.load(f)
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(name, value):
    settings = load_settings()
    settings[name] = value
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG + ".new", "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
    os.replace(CONFIG + ".new", CONFIG)


def load_pins(apps):
    pins = load_settings().get("pinned")
    if isinstance(pins, list):
        return [p for p in pins if isinstance(p, str)][:MAX_PINNED]
    return default_pins(apps)


def save_pins(pins):
    save_setting("pinned", pins)
