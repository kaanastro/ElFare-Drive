"""Game mode for Forza Horizon 5/6: both hands hold an imaginary steering wheel.

Turn the wheel to steer. Grip it with both fists to accelerate, show both open
palms (a stop sign) to brake, or to reverse once the car stands still. One
open hand lifts off both pedals. Steering uses only the two palm centres, so
blurred or misread fingers can never jerk the car sideways.

With foot pedals (pedals.py) the hands only steer, so they may hold any
object as the wheel: the grip is ignored and gas and brake come from the feet.
"""
from dataclasses import dataclass
import json
from math import atan2, degrees, dist, exp, isfinite
import os
from pathlib import Path

LOCK = 60.          # degrees of wheel turn for full steering (adjustable)
LOCKS = (30., 120.)
DEADZONE = 4.       # degrees around the centre that steer nothing
# Share of the cubic term in the steering curve. With camera, model and
# streaming delay a linear wheel made every small correction too large: the
# car slid and spun. Now a quarter of the turn steers an eighth, the rest
# comes in the last part of the turn.
EXPO = .55
SMOOTH = .035       # seconds, steering smoothing against tracking jitter
# Gas left at full steering, as a driver eases off in a hard turn. Full
# throttle at full lock spins most cars around.
CORNER = .5
CORNERS = (.3, 1.)
EASE = .3           # seconds for the corner limit to take away all gas
FIST = 1.20         # mean fingertip-to-wrist distance, in palm lengths,
OPEN = 1.50         # below which a hand is a fist and above which it is open
REVERSE = 1.5     # s of brake after which the car is taken to reverse: steering flips
HOLD = .25          # a hand may drop out this long before all input is released
CONFIRM = 2         # frames in a row a new pedal must be seen
PRESS = {"gas": .35, "brake": .06}   # seconds from released to fully pressed
RELEASE = .05       # seconds from fully pressed to released
FOOT_ON = .15       # a foot pedal pressed this far sets the state
WRIST_SIZE = .08    # palm size assumed for a hand seen only by the body model


@dataclass(frozen=True)
class Drive:
    steer: float = 0.            # -1 full left .. +1 full right
    gas: float = 0.              # 0..1, right trigger
    brake: float = 0.            # 0..1, left trigger
    state: str = "missing"       # missing, one_hand, gas, brake or coast
    angle: float = 0.            # wheel turn in degrees, clockwise positive
    hands: tuple = ()            # (left, right) landmarks while the wheel is held
    grips: tuple = ("", "")      # "fist", "open" or "" (unclear) per hand
    feet: bool = False           # pedals came from the feet


@dataclass(frozen=True)
class Hand:
    points: tuple
    center: tuple                # palm centre, x scaled by the aspect ratio
    size: float                  # wrist to middle knuckle
    reach: float                 # mean fingertip distance from the wrist / size


def measure(points, aspect):
    if len(points) != 21 or not all(isfinite(c) for xyz in points for c in xyz):
        return None
    p = [(x*aspect, y, z*aspect) for x, y, z in points]
    size = dist(p[0], p[9])
    if size < .03:
        return None
    center = tuple(sum(p[i][j] for i in (0, 5, 9, 13, 17))/5 for j in (0, 1))
    # 3D distances hold whichever way the fist is turned to the camera.
    reach = sum(dist(p[i], p[0]) for i in (8, 12, 16, 20)) / 4 / size
    return Hand(tuple(points), center, size, reach)


def response(angle, lock=LOCK):
    """Steering -1..1 for a wheel turned angle degrees, full at lock."""
    x = min(1., max(0., abs(angle)-DEADZONE) / max(1., lock-DEADZONE))
    steer = (1-EXPO)*x + EXPO*x**3
    return steer if angle >= 0 else -steer


def _ramp(value, pressed, press, dt):
    if pressed:
        return min(1., value + dt/press)
    return max(0., value - dt/RELEASE)


class Wheel:
    def __init__(self, lock=LOCK, corner=CORNER):
        self.lock = lock
        self.corner = corner
        self.reset()

    def reset(self):
        self.drive = Drive()
        self.last = None             # time of the previous update
        self.seen = -10.             # last time both hands held the wheel
        self.centers = None          # (left, right) palm centres
        self.angle = None
        self.grips = ["", ""]
        self.pedal, self.candidate, self.count = "coast", "", 0
        self.gas = self.brake = 0.
        self.brake_from = None       # when the brake pedal went down
        self.steer = 0.              # steering before any reverse flip

    def _pair(self, hands, t):
        """The two largest hands, as (left, right) in the mirrored image."""
        if len(hands) < 2:
            return None
        a, b = sorted(hands, key=lambda h: h.size, reverse=True)[:2]
        # Another person's hand is smaller; overlapping hands hold no wheel.
        if a.size > 2*b.size or dist(a.center, b.center) < 1.2*a.size:
            return None
        if self.centers and t-self.seen <= HOLD:
            # Follow each hand, so a wheel turned past 90 degrees keeps its sign.
            left, right = self.centers
            if dist(a.center, left)+dist(b.center, right) > dist(a.center, right)+dist(b.center, left):
                a, b = b, a
            return a, b
        self.angle = None
        self.grips = ["", ""]
        self.pedal, self.candidate, self.count = "coast", "", 0
        return (a, b) if a.center[0] <= b.center[0] else (b, a)

    def update(self, hands, aspect, t, feet=None, wrists=()):
        """hands: landmark lists of every hand in a mirrored (selfie) frame.
        feet: (gas, brake) from the foot pedals, or None for hand pedals.
        wrists: up to two (x, y) hand positions from the body model; with foot
        pedals they stand in for hands the object hides."""
        dt = 0. if self.last is None else max(0., min(.1, t-self.last))
        self.last = t
        found = [h for h in (measure(p, aspect) for p in hands) if h]
        if feet is not None and len(found) < 2:
            found += _stand_ins(found, wrists, aspect)
        pair = self._pair(found, t)
        if pair is None:
            if t-self.seen <= HOLD:
                if feet is None:
                    return self.drive
                # A short dropout: the wheel stays where it was, the feet still count.
                d = self.drive
                return self._feet(feet, self.steer, t, dt, d.hands, d.state if not d.feet or
                                  d.state in ("missing", "one_hand") else None)
            gas, brake, brake_from = self.gas, self.brake, self.brake_from
            self.reset()
            self.last = t
            state = "one_hand" if found else "missing"
            if feet is None:
                self.drive = Drive(state=state)
                return self.drive
            self.gas, self.brake, self.brake_from = gas, brake, brake_from
            return self._feet(feet, 0., t, dt, (), state)
        left, right = pair
        self.seen = t
        self.centers = left.center, right.center
        (x0, y0), (x1, y1) = self.centers
        raw = degrees(atan2(y1-y0, x1-x0))
        if self.angle is None:
            self.angle = raw
        else:
            turn = (raw-self.angle+180) % 360 - 180
            self.angle = (self.angle + turn*(1-exp(-dt/SMOOTH)) + 180) % 360 - 180
        steer = self.steer = response(self.angle, self.lock)
        if feet is not None:
            return self._feet(feet, steer, t, dt, (left.points, right.points))
        # Between the two thresholds a hand keeps its last reading.
        for i, h in enumerate(pair):
            if h.reach < FIST:
                self.grips[i] = "fist"
            elif h.reach > OPEN:
                self.grips[i] = "open"
        pedal = ("gas" if self.grips == ["fist", "fist"] else
                 "brake" if self.grips == ["open", "open"] else "coast")
        if pedal == self.pedal:
            self.candidate, self.count = "", 0
        else:
            self.count = self.count+1 if pedal == self.candidate else 1
            self.candidate = pedal
            if self.count >= CONFIRM:
                self.pedal, self.candidate, self.count = pedal, "", 0
        if self.pedal == "gas":
            # Press smoothly, and follow the corner limit without a jolt:
            # a sudden lift in a turn also throws the rear out.
            limit = 1 - (1-self.corner)*abs(steer)**1.5
            if self.gas < limit:
                self.gas = min(limit, self.gas + dt/PRESS["gas"])
            else:
                self.gas = max(limit, self.gas - dt/EASE)
        else:
            self.gas = max(0., self.gas - dt/RELEASE)
        self.brake = _ramp(self.brake, self.pedal == "brake", PRESS["brake"], dt)
        # Held brake stops the car and Forza reverses. Flip the wheel then, so
        # turning right moves the car's nose right on the screen, as going forward.
        if self.pedal != "brake":
            self.brake_from = None
        elif self.brake_from is None:
            self.brake_from = t
        elif t - self.brake_from >= REVERSE:
            steer = -steer
        self.drive = Drive(steer, self.gas, self.brake, self.pedal, self.angle,
                           (left.points, right.points), tuple(self.grips))
        return self.drive

    def _feet(self, feet, steer, t, dt, hands, state=None):
        """Pedals from the feet; the hands, if any, only steer."""
        gas, brake = (min(1., max(0., float(v))) for v in feet)
        self.pedal = "brake" if brake >= FOOT_ON else "gas" if gas >= FOOT_ON else "coast"
        target = gas * (1 - (1-self.corner)*abs(steer)**1.5)
        if self.gas < target:
            self.gas = min(target, self.gas + dt/PRESS["gas"])
        elif gas < self.gas:
            self.gas = max(target, self.gas - dt/RELEASE)       # the foot came up
        else:
            self.gas = max(target, self.gas - dt/EASE)          # the corner limit eases it off
        if self.brake < brake:
            self.brake = min(brake, self.brake + dt/PRESS["brake"])
        else:
            self.brake = max(brake, self.brake - dt/RELEASE)
        if brake < .5:
            self.brake_from = None
        elif self.brake_from is None:
            self.brake_from = t
        elif t - self.brake_from >= REVERSE:
            steer = -steer
        self.drive = Drive(steer, self.gas, self.brake, state or self.pedal,
                           self.angle if hands else 0., hands, ("", ""), True)
        return self.drive


def _stand_ins(found, wrists, aspect):
    """Body-model wrists for the hands the hand model lost behind the object."""
    size = found[0].size if found else WRIST_SIZE
    extra = []
    for x, y in list(wrists)[:2]:
        center = (x*aspect, y)
        if not (isfinite(x) and isfinite(y)) or any(dist(center, h.center) < 1.2*h.size for h in found):
            continue
        extra.append(Hand(((x, y, 0.),)*21, center, size, 0.))
    if found:
        extra = sorted(extra, key=lambda h: dist(h.center, found[0].center))[-1:]
    return extra


def settings_file():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config")) / "elfare" / "game.json"


def load_settings(file=None):
    """(lock, corner). Settings of the earlier linear wheel are not reused."""
    try:
        saved = json.loads((file or settings_file()).read_text())
        lock, corner = float(saved["lock"]), float(saved["corner"])
        if saved.get("curve") == 2 and LOCKS[0] <= lock <= LOCKS[1] and CORNERS[0] <= corner <= CORNERS[1]:
            return lock, corner
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return LOCK, CORNER


def save_settings(lock, corner, file=None):
    file = file or settings_file()
    file.parent.mkdir(exist_ok=True, parents=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(curve=2, lock=round(lock), corner=round(corner, 2))))
    tmp.replace(file)
