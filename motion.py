"""The arithmetic behind the movement: how big icons get, and when the dock pops up.

Nothing here touches the screen, so it can all be tested without one.
"""

import math

MAGNIFY = 0.6  # the icon under the pointer grows by this much
REACH = 120  # pixels either side over which neighbours grow too
DWELL = 0.12  # seconds at the bottom edge before the dock pops up
LINGER = 0.45  # seconds away from the dock before it slides back down


def magnify(centres, pointer_x):
    """Scale for each icon, from its resting centre and the pointer (None: no pointer)."""
    scales = []
    for centre in centres:
        away = None if pointer_x is None else abs(pointer_x - centre)
        if away is None or away >= REACH:
            scales.append(1.0)
        else:
            scales.append(1.0 + MAGNIFY * (1 + math.cos(math.pi * away / REACH)) / 2)
    return scales


def edges(places, left, width):
    """The boundaries of a row, left to right, from (left, width) pairs."""
    return [left] + [e for at, size in places for e in (at, at + size)] + [left + width]


def keep_under(x, resting, grown):
    """How far to slide the grown row so that the spot resting at x is still at x."""
    x = max(resting[0], min(x, resting[-1]))
    for n in range(1, len(resting)):
        if x <= resting[n]:
            span = resting[n] - resting[n - 1]
            part = (x - resting[n - 1]) / span if span else 0
            return x - (grown[n - 1] + part * (grown[n] - grown[n - 1]))
    return 0


def approach(value, target, step=0.35):
    """Move part of the way to the target; arrive once close enough."""
    value += (target - value) * step
    return target if abs(target - value) < 0.005 else value


class EdgeReveal:
    """Decides, from where the pointer is, when to pop the dock up and put it away."""

    def __init__(self):
        self.since = None  # when the current wait started
        self.armed = True  # the pointer must leave the edge before it can pop up again

    def hidden(self, now, at_edge, blocked):
        """Call while hidden. True when it is time to show."""
        if not at_edge:
            self.armed, self.since = True, None
            return False
        if blocked or not self.armed:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        if now - self.since < DWELL:
            return False
        self.armed, self.since = False, None
        return True

    def peeking(self, now, near, blocked):
        """Call while popped up by the pointer. True when it is time to hide."""
        if near or blocked:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        if now - self.since < LINGER:
            return False
        self.since = None
        return True

    def dismissed(self):
        """The dock was put away some other way: do not pop straight back up."""
        self.armed, self.since = False, None
