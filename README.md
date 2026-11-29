<p align="center">
  <img src="perch.svg" width="96" alt="Perch icon">
</p>

# Perch

A floating taskbar for XFCE on X11 that stays out of the way until you want it.
Tap the Win (Super) key, or push the pointer against the bottom of the screen.
Needs `python3-pyqt5` and `python3-gi`.

**Tested on one machine only:** Kali Linux with XFCE on X11 and a single screen. It does not work
on Wayland. A reboot, several monitors and changing the screen resolution have not been tested.

![The dock with the icon under the pointer enlarged and named](screenshots/dock.png)

![The Apps panel with search and pages](screenshots/apps.png)

## Install

    sudo apt install python3-pyqt5 python3-gi
    git clone https://github.com/poa8534-crypto/perch.git ~/perch
    python3 ~/perch/install.py

Adds Perch and its icon to the app menu and starts it at every login (all in your home folder,
no root). Keep the folder where it is: the entries point into it.

## Use

| Do | Get |
|---|---|
| Push the pointer to the bottom edge | the dock pops up without taking the keyboard; it drops away when you move off |
| Tap Win | show or hide the dock |
| Point at the dock | icons swell, with the app's name above |
| Click a dock icon | open it; if running, bring it forward; if already in front, minimise it |
| Middle-click a dock icon | open another one |
| Right-click an icon | its windows, extra actions, pin or unpin, move, close |
| Click the start button, or just start typing after Win | the Apps panel |
| Type, then Enter | search and open the highlighted app |
| Arrows, Tab / page dots, wheel, Page Up/Down | move the highlight / change page |
| × | close the Apps panel, keeping the dock |
| Esc, click elsewhere, switch window | hide everything |
| Right-click the start button | switch the bottom-edge pop-up on or off, or quit |

A dot under an icon means it is running; a blue bar marks the one in front. Running apps that
are not pinned appear after a second divider; if there is not room for all of them, the last
icon lists the rest. The edge does not pop up over a full-screen window
or while you are dragging something.

Settings are saved in `~/.config/perch/config.json`.

## The Win key

Kali XFCE normally runs `xcape` so that tapping Win opens the Whisker menu. Perch stops that
process while it runs and starts it again when it quits. No system or desktop setting is
changed. Whisker stays available from the panel and with Ctrl+Esc. On a desktop without that
`xcape` entry nothing is stopped.

While another program holds the whole keyboard (a virtual machine, remote desktop, some games),
tapping Win is ignored.

Super shortcuts (Win+E, Win+R, Win+D ...) keep working: Perch only watches key events and never
grabs them. A tap counts only if nothing else was pressed or clicked and Win was held under
0.6 s. Watching means it sees every key press, as xcape did; it records and sends nothing.

## Turn off or uninstall

    python3 ~/perch/perch.py --quit     # off until next login
    python3 ~/perch/install.py remove   # off for good

Then delete `~/perch` and `~/.config/perch` if you like. If Perch is ever killed hard
(`kill -9`) and Win does nothing, run the `--quit` line to bring the old binding back.

## Tests

    cd ~/perch && python3 -B -m unittest test_perch

## Licence

Perch is free software under the [GNU General Public License, version 3](LICENSE) or later. It is
provided without any warranty.
