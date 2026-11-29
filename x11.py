"""The few X11 calls Qt does not offer, through ctypes (no extra packages).

KeyWatcher sees every key and button press through XInput2 raw events. Raw events are only
observed, never grabbed, so shortcuts such as Super+E keep reaching whoever owns them.
"""

import ctypes
import ctypes.util
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_ulong, c_void_p

SUPER_KEYSYMS = (0xFFEB, 0xFFEC)  # Super_L, Super_R
ESCAPE_KEYSYM = 0xFF1B
TAP_LIMIT_MS = 600  # held longer than this is not a tap

_XI_RAW_KEY_PRESS, _XI_RAW_KEY_RELEASE, _XI_RAW_BUTTON_PRESS = 13, 14, 15
_GENERIC_EVENT, _CLIENT_MESSAGE = 35, 33


class _EventMask(ctypes.Structure):
    _fields_ = [("deviceid", c_int), ("mask_len", c_int), ("mask", POINTER(ctypes.c_ubyte))]


class _Cookie(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("extension", c_int), ("evtype", c_int), ("cookie", c_uint), ("data", c_void_p)]


class _RawEvent(ctypes.Structure):  # the start of XIRawEvent, as far as we read it
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("extension", c_int), ("evtype", c_int), ("time", c_ulong), ("deviceid", c_int),
                ("sourceid", c_int), ("detail", c_int)]


class _Event(ctypes.Union):
    _fields_ = [("type", c_int), ("cookie", _Cookie), ("pad", c_long * 24)]


_ERROR_HANDLER = ctypes.CFUNCTYPE(c_int, c_void_p, c_void_p)


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", c_int), ("serial", c_ulong), ("send_event", c_int), ("display", c_void_p),
                ("window", c_ulong), ("message_type", c_ulong), ("format", c_int), ("data", c_long * 5)]


def _load():
    x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    xi = ctypes.CDLL(ctypes.util.find_library("Xi") or "libXi.so.6")
    signatures = {
        "XOpenDisplay": (c_void_p, [c_char_p]),
        "XDefaultRootWindow": (c_ulong, [c_void_p]),
        "XQueryExtension": (c_int, [c_void_p, c_char_p, POINTER(c_int), POINTER(c_int), POINTER(c_int)]),
        "XConnectionNumber": (c_int, [c_void_p]),
        "XPending": (c_int, [c_void_p]),
        "XNextEvent": (c_int, [c_void_p, c_void_p]),
        "XGetEventData": (c_int, [c_void_p, c_void_p]),
        "XFreeEventData": (None, [c_void_p, c_void_p]),
        "XFlush": (c_int, [c_void_p]),
        "XQueryKeymap": (c_int, [c_void_p, c_char_p]),
        "XkbKeycodeToKeysym": (c_ulong, [c_void_p, ctypes.c_ubyte, c_uint, c_uint]),
        "XQueryPointer": (c_int, [c_void_p, c_ulong] + [POINTER(c_ulong)] * 2 + [POINTER(c_int)] * 4
                          + [POINTER(c_uint)]),
        "XInternAtom": (c_ulong, [c_void_p, c_char_p, c_int]),
        "XSendEvent": (c_int, [c_void_p, c_ulong, c_int, c_long, c_void_p]),
        "XSetErrorHandler": (c_void_p, [_ERROR_HANDLER]),
        "XGetWindowProperty": (c_int, [c_void_p, c_ulong, c_ulong, c_long, c_long, c_int, c_ulong,
                                       POINTER(c_ulong), POINTER(c_int), POINTER(c_ulong), POINTER(c_ulong),
                                       POINTER(c_void_p)]),
        "XFree": (c_int, [c_void_p]),
        "XDefaultScreen": (c_int, [c_void_p]),
        "XIconifyWindow": (c_int, [c_void_p, c_ulong, c_int]),
        "XGrabKeyboard": (c_int, [c_void_p, c_ulong, c_int, c_int, c_int, c_ulong]),
        "XUngrabKeyboard": (c_int, [c_void_p, c_ulong]),
    }
    for name, (result, args) in signatures.items():
        function = getattr(x, name)
        function.restype, function.argtypes = result, args
    xi.XIQueryVersion.argtypes = [c_void_p, POINTER(c_int), POINTER(c_int)]
    xi.XISelectEvents.argtypes = [c_void_p, c_ulong, POINTER(_EventMask), c_int]
    return x, xi


class TapDetector:
    """Decides whether Super was tapped alone. Feed it every press and release.

    keysym_of(keycode) gives the key's symbol; others_down(keycode) says whether anything
    else (another key or a mouse button) is being held.
    """

    def __init__(self, keysym_of, others_down):
        self.keysym_of, self.others_down = keysym_of, others_down
        self.key = None  # keycode of the Super press still in the running
        self.since = 0

    def press(self, keycode, time):
        """True if this press starts a possible tap."""
        if keycode == self.key:
            return False  # repeat: keep the first press time
        if self.keysym_of(keycode) in SUPER_KEYSYMS and not self.others_down(keycode):
            self.key, self.since = keycode, time
            return True
        self.key = None
        return False

    def button(self):
        self.key = None

    def release(self, keycode, time):
        """True if this release completes a tap."""
        if keycode != self.key:
            return False
        self.key = None
        return time - self.since <= TAP_LIMIT_MS


class X11:
    def __init__(self):
        self.x, self.xi = _load()
        # One connection only for incoming events, one for questions and requests, so that
        # a question never swallows an event the socket notifier is still waiting for.
        self.events = self.x.XOpenDisplay(None)
        self.display = self.x.XOpenDisplay(None)
        if not self.events or not self.display:
            raise OSError("cannot open the X display")
        self.root = self.x.XDefaultRootWindow(self.display)
        # Another program's window can vanish while we ask about it. Xlib's default answer to
        # that is to end our process, so ignore such errors instead.
        self._ignore_errors = _ERROR_HANDLER(lambda display, error: 0)
        self.x.XSetErrorHandler(self._ignore_errors)
        self._atoms = {}

    def keysym(self, keycode):
        return self.x.XkbKeycodeToKeysym(self.display, keycode, 0, 0)

    def pointer(self):
        """(x, y, mask) of the pointer on the screen."""
        root, child = c_ulong(), c_ulong()
        x, y, wx, wy, mask = c_int(), c_int(), c_int(), c_int(), c_uint()
        self.x.XQueryPointer(self.display, self.root, byref(root), byref(child), byref(x), byref(y),
                             byref(wx), byref(wy), byref(mask))
        return x.value, y.value, mask.value

    def others_down(self, keycode):
        keys = ctypes.create_string_buffer(32)
        self.x.XQueryKeymap(self.display, keys)
        held = any(keys.raw[code // 8] >> (code % 8) & 1 for code in range(8, 256) if code != keycode)
        return held or bool(self.pointer()[2] & 0x1F00)  # buttons 1-5

    def watch(self):
        """Ask for raw key and button events. Returns the file descriptor to wait on."""
        opcode, event, error = c_int(), c_int(), c_int()
        if not self.x.XQueryExtension(self.events, b"XInputExtension", byref(opcode), byref(event), byref(error)):
            raise OSError("the X server has no XInput extension")
        self.opcode = opcode.value
        major, minor = c_int(2), c_int(2)  # 2.1+ delivers raw events even during other grabs
        if self.xi.XIQueryVersion(self.events, byref(major), byref(minor)) != 0:
            raise OSError("XInput 2 is not available")
        bits = (ctypes.c_ubyte * 4)()
        for kind in (_XI_RAW_KEY_PRESS, _XI_RAW_KEY_RELEASE, _XI_RAW_BUTTON_PRESS):
            bits[kind >> 3] |= 1 << (kind & 7)
        mask = _EventMask(1, len(bits), bits)  # 1 = XIAllMasterDevices
        self.xi.XISelectEvents(self.events, self.root, byref(mask), 1)
        self.x.XFlush(self.events)
        return self.x.XConnectionNumber(self.events)

    def read(self):
        """Yield (kind, detail, time) for each waiting event; kind is press, release or button."""
        kinds = {_XI_RAW_KEY_PRESS: "press", _XI_RAW_KEY_RELEASE: "release", _XI_RAW_BUTTON_PRESS: "button"}
        event = _Event()
        while self.x.XPending(self.events):
            self.x.XNextEvent(self.events, byref(event))
            cookie = event.cookie
            if event.type != _GENERIC_EVENT or cookie.extension != self.opcode:
                continue
            if not self.x.XGetEventData(self.events, byref(cookie)):
                continue
            kind = kinds.get(cookie.evtype)
            if kind:
                raw = ctypes.cast(cookie.data, POINTER(_RawEvent)).contents
                found = (kind, raw.detail, raw.time)
            self.x.XFreeEventData(self.events, byref(cookie))
            if kind:
                yield found

    def _atom(self, name):
        if name not in self._atoms:
            self._atoms[name] = self.x.XInternAtom(self.display, name.encode(), 0)
        return self._atoms[name]

    def _property(self, window, name):
        """A window property: a list of numbers, or bytes for text. None if it is not there."""
        kind, size, count, left, data = c_ulong(), c_int(), c_ulong(), c_ulong(), c_void_p()
        status = self.x.XGetWindowProperty(self.display, window, self._atom(name), 0, 4096, 0, 0,
                                           byref(kind), byref(size), byref(count), byref(left), byref(data))
        if status != 0 or not data.value:
            return None
        try:
            if size.value == 32:  # Xlib hands these out as C longs
                return list(ctypes.cast(data, POINTER(c_ulong))[:count.value])
            if size.value == 8:
                return ctypes.string_at(data, count.value)
            return None
        finally:
            self.x.XFree(data)

    # ---- other programs' windows

    def windows(self):
        """Normal application windows, bottom of the stack first, as dictionaries."""
        stack = self._property(self.root, "_NET_CLIENT_LIST_STACKING") or []
        skip_types = {self._atom("_NET_WM_WINDOW_TYPE_" + t) for t in ("DOCK", "DESKTOP", "SPLASH", "NOTIFICATION")}
        found = []
        for window in stack:
            state = self._property(window, "_NET_WM_STATE") or []
            if self._atom("_NET_WM_STATE_SKIP_TASKBAR") in state:
                continue
            if skip_types.intersection(self._property(window, "_NET_WM_WINDOW_TYPE") or []):
                continue
            classes = (self._property(window, "WM_CLASS") or b"").split(b"\0")
            title = self._property(window, "_NET_WM_NAME") or self._property(window, "WM_NAME") or b""
            found.append({"id": window,
                          "classes": tuple(c.decode("utf-8", "replace") for c in classes if c),
                          "title": title.decode("utf-8", "replace"),
                          "desktop": (self._property(window, "_NET_WM_DESKTOP") or [None])[0],
                          "minimized": self._atom("_NET_WM_STATE_HIDDEN") in state})
        return found

    def active_window(self):
        return (self._property(self.root, "_NET_ACTIVE_WINDOW") or [0])[0]

    def current_desktop(self):
        return (self._property(self.root, "_NET_CURRENT_DESKTOP") or [0])[0]

    def keyboard_grabbed(self):
        """Is another program holding the whole keyboard (a VM, remote desktop, lock screen)?"""
        result = self.x.XGrabKeyboard(self.display, self.root, 0, 1, 1, 0)
        if result == 0:  # it was free: give it straight back
            self.x.XUngrabKeyboard(self.display, 0)
        self.x.XFlush(self.display)
        return result in (1, 4)  # AlreadyGrabbed, GrabFrozen

    def fullscreen_active(self):
        """Is the window in use covering the whole screen (a game, a video)?"""
        active = self._property(self.root, "_NET_ACTIVE_WINDOW")
        if not active or not active[0]:
            return False
        return self._atom("_NET_WM_STATE_FULLSCREEN") in (self._property(active[0], "_NET_WM_STATE") or [])

    def activate(self, window, time=0):
        self._tell_window_manager(window, "_NET_ACTIVE_WINDOW", 2, time)

    def minimize(self, window):
        self.x.XIconifyWindow(self.display, window, self.x.XDefaultScreen(self.display))
        self.x.XFlush(self.display)

    def close_window(self, window):
        """Ask politely, as the title bar's close button does."""
        self._tell_window_manager(window, "_NET_CLOSE_WINDOW", 0, 2)

    def _tell_window_manager(self, window, message, *data):
        event = _Event()
        client = ctypes.cast(byref(event), POINTER(_ClientMessage)).contents
        client.type, client.window, client.format = _CLIENT_MESSAGE, window, 32
        client.message_type = self._atom(message)
        for i, value in enumerate(data):
            client.data[i] = value
        # SubstructureRedirect | SubstructureNotify
        self.x.XSendEvent(self.display, self.root, 0, 1 << 20 | 1 << 19, byref(event))
        self.x.XFlush(self.display)

    def stick(self, window):
        """Show our window on every workspace and keep it out of window lists."""
        self._tell_window_manager(window, "_NET_WM_DESKTOP", 0xFFFFFFFF, 2)
        self._tell_window_manager(window, "_NET_WM_STATE", 1, self._atom("_NET_WM_STATE_SKIP_TASKBAR"),
                                  self._atom("_NET_WM_STATE_SKIP_PAGER"), 2)

    def focus(self, window, time=0):
        """Give our window the keyboard.

        Source 2 ("pager") is honoured even though the user was working in another program.
        """
        self.stick(window)
        self.activate(window, time)
