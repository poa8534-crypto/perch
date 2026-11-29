#!/usr/bin/python3
"""Add Perch to the app menu, with its icon, and to login (all in your home folder, no root).

install.py          install and start it now
install.py remove   stop it, remove it from menu and login, give Super back to Whisker
"""

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAM = os.path.join(HERE, "perch.py")
DATA_HOME = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
CONFIG_HOME = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
MENU = os.path.join(DATA_HOME, "applications", "perch.desktop")
ICON = os.path.join(DATA_HOME, "icons", "hicolor", "scalable", "apps", "perch.svg")
AUTOSTART = os.path.join(CONFIG_HOME, "autostart", "perch.desktop")


def entry(arguments, extra=""):
    quoted = PROGRAM.replace("\\", "\\\\\\\\").replace('"', '\\\\"').replace("%", "%%")
    quoted = quoted.replace("`", "\\\\`").replace("$", "\\\\$")
    return ("[Desktop Entry]\nType=Application\nName=Perch\nGenericName=Taskbar\n"
            "Comment=Floating taskbar: tap the Win key or touch the bottom edge\n"
            f'Exec=/usr/bin/python3 "{quoted}"{arguments}\n'
            "Icon=perch\nTerminal=false\nCategories=Utility;\nKeywords=dock;taskbar;launcher;\n" + extra)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    if sys.argv[1:] == ["remove"]:
        subprocess.run([sys.executable, PROGRAM, "--quit"], check=False)
        for path in (MENU, ICON, AUTOSTART):
            if os.path.exists(path):
                os.remove(path)
        print("Perch removed from the menu and from login. Tapping Win opens the Whisker menu again.\n"
              f"Delete {HERE} to remove the program, and {CONFIG_HOME}/perch for your settings.")
        return 0
    if sys.argv[1:]:
        print(__doc__.strip())
        return 2
    os.makedirs(os.path.dirname(ICON), exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "perch.svg"), ICON)
    write(MENU, entry(" --apps"))
    write(AUTOSTART, entry(" --login", "OnlyShowIn=XFCE;\n"))
    subprocess.Popen([sys.executable, PROGRAM, "--login"], start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=os.path.expanduser("~"))
    print(f"Installed:\n  {MENU}\n  {ICON}\n  {AUTOSTART}\nTap the Win key, or push the pointer to the bottom edge.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
