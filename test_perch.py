"""Tests for the parts that need no desktop: python3 -B -m unittest test_perch"""

import os
import tempfile
import unittest
from unittest import mock

import apps
import motion
import perch  # noqa: F401  (a broken import must fail the tests)
import x11
import xcape

SUPER, E_KEY, SHIFT = 133, 26, 50


class Tap(unittest.TestCase):
    def setUp(self):
        self.held = False
        symbols = {SUPER: 0xFFEB, E_KEY: ord("e"), SHIFT: 0xFFE1}
        self.tap = x11.TapDetector(symbols.get, lambda _: self.held)

    def test_tap(self):
        self.assertTrue(self.tap.press(SUPER, 1000))
        self.assertTrue(self.tap.release(SUPER, 1100))

    def test_shortcut_is_not_a_tap(self):
        self.tap.press(SUPER, 1000)
        self.tap.press(E_KEY, 1050)
        self.tap.release(E_KEY, 1080)
        self.assertFalse(self.tap.release(SUPER, 1100))

    def test_key_held_first_is_not_a_tap(self):
        self.held = True
        self.tap.press(SUPER, 1000)
        self.assertFalse(self.tap.release(SUPER, 1100))

    def test_click_is_not_a_tap(self):
        self.tap.press(SUPER, 1000)
        self.tap.button()
        self.assertFalse(self.tap.release(SUPER, 1100))

    def test_long_hold_is_not_a_tap_even_with_repeats(self):
        self.tap.press(SUPER, 1000)
        self.tap.press(SUPER, 1900)
        self.assertFalse(self.tap.release(SUPER, 2000))


class Fake:
    def __init__(self, name, keywords=""):
        self.name, self.keywords, self.id = name, keywords, name + ".desktop"


class Search(unittest.TestCase):
    apps = [Fake("Mousepad", "text editor"), Fake("Root Terminal"), Fake("Terminal"), Fake("QTerminal")]

    def names(self, text):
        return [a.name for a in apps.search(self.apps, text)]

    def test_order(self):
        self.assertEqual(self.names("TERM"), ["Terminal", "Root Terminal", "QTerminal"])

    def test_keywords_and_words(self):
        self.assertEqual(self.names("editor"), ["Mousepad"])
        self.assertEqual(self.names("term root"), ["Root Terminal"])
        self.assertEqual(self.names("zzz"), [])
        self.assertEqual(len(self.names("  ")), 4)


class Motion(unittest.TestCase):
    def test_magnify(self):
        scales = motion.magnify([0, 50, 100, 400], 50)
        self.assertEqual(scales[1], 1 + motion.MAGNIFY)
        self.assertAlmostEqual(scales[0], scales[2])
        self.assertTrue(1 < scales[0] < scales[1])
        self.assertEqual(scales[3], 1)
        self.assertEqual(motion.magnify([0, 50], None), [1, 1])

    def test_spot_under_the_pointer_stays_put(self):
        resting = motion.edges([(10, 50), (60, 50)], 0, 120)
        grown = motion.edges([(0, 80), (80, 50)], -10, 150)
        shift = motion.keep_under(35, resting, grown)  # middle of the first icon
        self.assertEqual(0 + 40 + shift, 35)  # is still the middle of the first icon
        self.assertEqual(motion.keep_under(35, resting, resting), 0)

    def test_pops_up_after_a_dwell_and_once(self):
        reveal = motion.EdgeReveal()
        self.assertFalse(reveal.hidden(10.0, True, False))
        self.assertTrue(reveal.hidden(10.2, True, False))
        reveal.dismissed()
        self.assertFalse(reveal.hidden(11.0, True, False))  # still resting at the edge
        self.assertFalse(reveal.hidden(11.1, False, False))
        reveal.hidden(11.2, True, False)
        self.assertTrue(reveal.hidden(11.4, True, False))

    def test_never_pops_up_while_blocked_or_just_passing(self):
        reveal = motion.EdgeReveal()
        reveal.hidden(1.0, True, True)
        self.assertFalse(reveal.hidden(2.0, True, True))
        reveal.hidden(3.0, True, False)
        reveal.hidden(3.05, False, False)
        self.assertFalse(reveal.hidden(4.0, True, False))

    def test_drops_away_only_after_the_pointer_stays_away(self):
        reveal = motion.EdgeReveal()
        self.assertFalse(reveal.peeking(1.0, False, False))
        self.assertFalse(reveal.peeking(1.2, True, False))
        self.assertFalse(reveal.peeking(1.3, False, False))
        self.assertFalse(reveal.peeking(1.6, False, False))
        self.assertTrue(reveal.peeking(1.8, False, False))


class Windows(unittest.TestCase):
    def app(self, name, wm_class="", program=""):
        fake = Fake(name)
        fake.wm_class, fake.program = wm_class, program
        return fake

    def test_matching(self):
        found = [self.app("org.xfce.mousepad", program="mousepad"), self.app("google-chrome", program="chrome"),
                 self.app("some-script", program="python3"), self.app("qterminal-drop", program="qterminal"),
                 self.app("qterminal", program="qterminal")]
        index = apps.window_index(found)
        windows = [{"id": 1, "classes": ("mousepad", "Mousepad")}, {"id": 2, "classes": ("google-chrome", "Google-chrome")},
                   {"id": 3, "classes": ("python3", "Python3")}, {"id": 4, "classes": ("qterminal", "qterminal")},
                   {"id": 5, "classes": ()}]
        self.assertEqual(sorted(apps.group_windows(index, windows)),
                         ["google-chrome.desktop", "org.xfce.mousepad.desktop", "qterminal.desktop",
                          "window:5", "window:python3"])


class Pins(unittest.TestCase):
    def test_save_load_and_bad_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "new", "config.json")
            installed = [Fake("thunar")]
            with mock.patch.object(apps, "CONFIG", path):
                self.assertEqual(apps.load_pins(installed), ["thunar.desktop"])
                apps.save_pins(["a.desktop"])
                apps.save_setting("edge_reveal", False)  # does not disturb the pins
                self.assertFalse(apps.load_settings()["edge_reveal"])
                self.assertEqual(apps.load_pins(installed), ["a.desktop"])
                apps.save_pins([])
                self.assertEqual(apps.load_pins(installed), [])  # unpinning everything sticks
                with open(path, "w") as f:
                    f.write("[not json")
                self.assertEqual(apps.load_pins(installed), ["thunar.desktop"])


class Xcape(unittest.TestCase):
    def command(self, text):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, "autostart"))
            with open(os.path.join(folder, "autostart", xcape.AUTOSTART_NAME), "w") as f:
                f.write(text)
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}):
                return xcape.configured_command()

    def test_restores_what_the_desktop_would_run(self):
        self.assertEqual(self.command("[Desktop Entry]\nExec=xcape -e 'Super_L=Control_L|Escape'\n"),
                         ["xcape", "-e", "Super_L=Control_L|Escape"])

    def test_only_the_desktops_own_binding_matches(self):
        configured = ["xcape", "-e", "Super_L=Control_L|Escape"]
        as_running = ["xcape", "-e", "Super_L", "Control_L", "Escape"]
        self.assertEqual(xcape.words(configured), xcape.words(as_running))
        self.assertNotEqual(xcape.words(configured), xcape.words(["xcape", "-e", "Super_L=Alt_L|F1"]))

    def test_same_server(self):
        self.assertEqual(xcape.server(":0.0"), xcape.server(":0"))
        self.assertNotEqual(xcape.server(":99"), xcape.server(":0.0"))

    def test_respects_a_disabled_entry(self):
        self.assertIsNone(self.command("[Desktop Entry]\nHidden=true\nExec=xcape\n"))


if __name__ == "__main__":
    unittest.main()
