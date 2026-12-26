"""Hand selection, monocular distance and per-camera user preferences."""
from collections import deque
import json
from math import dist, hypot
import os
from pathlib import Path
from statistics import median


def same_person(hands, bodies, aspect):
    """Require two distinct, visible wrists of a single visible person."""
    if len(hands) != 2 or len(bodies) != 1:
        return False
    body = bodies[0]
    if any(min(body[i].visibility, body[i].presence) < .52 for i in (11, 12, 15, 16)):
        return False
    def close(hand, i):
        x, y, _ = hand[0]
        error = hypot((body[i].x-x)*aspect, body[i].y-y)
        return error < .105
    a, b = hands
    if hypot((a[0][0]-b[0][0])*aspect, a[0][1]-b[0][1]) < .12:
        return False
    return ((close(a, 15) and close(b, 16)) or (close(a, 16) and close(b, 15)))


def palm_ratio(pts, aspect):
    # Middle metacarpal in units of image width. Account for hand tilt.
    x, y, z = pts[0]
    a, b, c = pts[9]
    return hypot(x-a, (y-b)/aspect, z-c)


class Range:
    def __init__(self, index, directory=None):
        config = directory or Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config"))
        self.file = config / "elfare" / f"camera-{index}.json"
        self.limit, self.scale = 85, 8.3
        try:
            saved = json.loads(self.file.read_text())
            if 40 <= saved["limit"] <= 200 and 2 <= saved["scale"] <= 30:
                self.limit, self.scale = saved["limit"], saved["scale"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.reset()

    def reset(self):
        self.ratios = deque(maxlen=9)
        self.distance = self.anchor = None
        self.last, self.locked_until = -10., -10.

    def save(self):
        self.file.parent.mkdir(exist_ok=True, parents=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(limit=self.limit, scale=self.scale)))
        tmp.replace(self.file)

    def calibrate(self):
        if len(self.ratios) < 5:
            return False
        scale = median(self.ratios) * 70
        if not 2 <= scale <= 30:
            return False
        self.scale = scale
        self.save()
        return True

    def choose(self, hands, together, aspect, t):
        self.distance = None
        if len(hands) > 1 and (len(hands) != 2 or not together):
            self.locked_until = t + .5
        if t < self.locked_until:
            self.ratios.clear()
            return (), "crowd"
        if not hands:
            self.ratios.clear()
            return (), ""
        if t-self.last > .35:
            self.anchor = None
            self.ratios.clear()
        # Follow the same wrist across detection-order changes.
        selected = (min(hands, key=lambda h: dist(h[0][:2], self.anchor))
                    if self.anchor else max(hands, key=lambda h: palm_ratio(h, aspect)))
        wrist = selected[0][:2]
        if self.anchor and dist(wrist, self.anchor) > .22:
            self.ratios.clear()
            self.anchor = None
            return (), "changed"
        self.last, self.anchor = t, wrist
        ratio = palm_ratio(selected, aspect)
        if not .01 < ratio < 1:
            self.ratios.clear()
            return (), "far"
        self.ratios.append(ratio)
        self.distance = self.scale/median(self.ratios)
        # Stop on the first out-of-range sample. Require a stable return.
        if self.scale/ratio > self.limit or self.distance > self.limit:
            return (), "far"
        return selected, ""
