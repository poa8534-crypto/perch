"""Stand in for the desktop's own "tap Super" binding while the dock runs.

Kali XFCE starts `xcape -e 'Super_L=Control_L|Escape'` at login, which opens the Whisker menu
when Super is tapped. We stop that process while the dock runs and start it again on quit.
Nothing on disk is changed, so a reboot without the dock behaves exactly as before.
"""

import configparser
import os
import re
import shlex
import signal
import subprocess

AUTOSTART_NAME = "xcape-super-key-bind.desktop"


def server(display):
    """":0.0" and ":0" are the same X server."""
    return display.rsplit(".", 1)[0] if "." in display.rsplit(":", 1)[-1] else display


def display_of(pid):
    """The X server a process was started on, if it can be told."""
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            for item in f.read().split(b"\0"):
                if item.startswith(b"DISPLAY="):
                    return server(item[8:].decode(errors="replace"))
    except OSError:
        pass
    return None


def words(args):
    """A command line in comparable form: xcape cuts its mapping apart in its own arguments."""
    if not args:
        return []
    rest = [w for a in args[1:] for w in re.split(r"[=|;]", a) if w]
    return [os.path.basename(args[0])] + rest


def running():
    """Process ids of this user's copies of the desktop's own Super binding, on this display."""
    command = configured_command()
    if not command:
        return []
    wanted = words(command)
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if os.stat(f"/proc/{name}").st_uid != os.getuid():
                continue
            with open(f"/proc/{name}/cmdline", "rb") as f:
                args = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if (words(args) == wanted and any("Super_" in w for w in wanted)
                and display_of(name) in (None, server(os.environ.get("DISPLAY", "")))):
            found.append(int(name))
    return found


def stop():
    for pid in running():
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def configured_command():
    """The command the desktop would run at login, or None if it would run nothing."""
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    folders = [config_home] + (os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")
    for folder in folders:
        path = os.path.join(folder, "autostart", AUTOSTART_NAME)
        if not os.path.exists(path):
            continue
        entry = configparser.ConfigParser(interpolation=None, strict=False)
        entry.read(path, encoding="utf-8")
        section = entry["Desktop Entry"] if "Desktop Entry" in entry else {}
        if section.get("Hidden", "false").lower() == "true" or not section.get("Exec"):
            return None
        return shlex.split(section["Exec"])
    return None


def restore():
    command = configured_command()
    if command and not running():
        try:
            subprocess.run(command, check=False, start_new_session=True, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        except (OSError, subprocess.TimeoutExpired) as e:
            print(f"Could not restart the old Super key binding: {e}")
