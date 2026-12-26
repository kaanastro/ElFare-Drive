"""Foot pedals taught by showing them.

A camera on the floor looks at the feet. The user shows three poses: feet off
the pedals, the gas pressed, the brake pressed. The parts of the picture that
change for each pedal become its mask; how far a new frame moves from the rest
picture inside a mask is that pedal's value. Anything works as a pedal (two
objects to step on, or simply the right and the left foot) and either foot can
press, because only the change is learnt.
"""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path

import cv2
import numpy as np

SIZE = (128, 96)                 # width, height of the working picture
CAPTURE = 1.                     # seconds of frames kept for each pose
STEPS = (("rest", 2.), ("gas", 2.5), ("brake", 2.5))
NOISE_FLOOR = 2.
MIN_PART = .004                  # smaller pieces of a mask are dropped
MIN_MASK = .006                  # a pedal mask must cover this much of the picture
MIN_FULL = 15.                   # and change this much on average when pressed
DEAD = (.2, .8)
SMOOTH = .04                     # seconds, exponential smoothing
BRAKE_CUTS_GAS = .3
STALL = .25
MOVED_FOR = .3
PROMPTS = {
    "rest": "Ayaklarını pedallardan çek, öyle bekle",
    "gas": "Gaza bas ve basılı tut",
    "brake": "Frene bas ve basılı tut",
}
MOVED = "Pedal kamerası kıpırdadı. Yerine koy ya da pedalları yeniden öğret."
NO_PICTURE = "Pedal kamerasından görüntü gelmiyor"


def model_file():
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home()/".config")) / "elfare" / "pedal.npz"


def load_enabled(file=None):
    """Whether the foot pedals were switched on."""
    try:
        return bool(json.loads((file or model_file().with_name("pedal.json")).read_text()).get("enabled"))
    except (OSError, ValueError, AttributeError):
        return False


def save_enabled(on, file=None):
    file = file or model_file().with_name("pedal.json")
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"enabled": bool(on)}))
    tmp.replace(file)


def prepare(image, rgb=False):
    """The small blurred gray picture every step works on: float32, 96x128."""
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY if rgb else cv2.COLOR_BGR2GRAY)
    if image.shape[1::-1] != SIZE:
        image = cv2.resize(image, SIZE, interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(image.astype(np.float32), (5, 5), 0)


def exposure(current, reference, region):
    """Gain and offset that bring current to reference's exposure, fitted on
    the pixels that should not change. Phone cameras change exposure when a
    dark foot comes into view."""
    x, y = reference[region], current[region]
    usable = (x > 4) & (x < 251) & (y > 4) & (y < 251)
    x, y = x[usable], y[usable]
    if x.size < 100:
        return 1., 0.
    gain, offset = 1., 0.
    for _ in range(2):
        if x.std() < 6:
            gain, offset = float(np.median(y) / max(1., float(np.median(x)))), 0.
        else:
            gain = float(np.cov(x, y, bias=True)[0, 1] / x.var())
            offset = float(y.mean() - gain*x.mean())
        miss = np.abs(y - (gain*x + offset))
        keep = miss < max(6., 2.5*float(np.median(miss)))
        if keep.all() or keep.sum() < 100:
            break
        x, y = x[keep], y[keep]
    gain = min(2.5, max(.4, gain))
    return gain, offset


def _normal(current, reference, region):
    gain, offset = exposure(current, reference, region)
    return (current - offset) / gain


def _clean(mask):
    """Open and close, then drop pieces under MIN_PART of the picture."""
    kernel = np.ones((3, 3), np.uint8)
    m = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_OPEN, kernel)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    keep = np.zeros(count, bool)
    keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= MIN_PART * m.size
    return keep[labels]


def _still(changed):
    """Where nothing moves in any pose: used for exposure and for camera moves."""
    return ~cv2.dilate(changed.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)


@dataclass
class PedalModel:
    rest: np.ndarray
    gas: np.ndarray
    brake: np.ndarray
    mask_gas: np.ndarray
    mask_brake: np.ndarray
    noise: float
    source: str

    def save(self, path=None):
        path = Path(path or model_file())
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp.npz")
        np.savez_compressed(tmp, rest=self.rest, gas=self.gas, brake=self.brake,
                            mask_gas=self.mask_gas, mask_brake=self.mask_brake,
                            noise=np.float32(self.noise), source=np.array(self.source))
        tmp.replace(path)

    @classmethod
    def load(cls, path=None):
        try:
            with np.load(Path(path or model_file()), allow_pickle=False) as data:
                shape = SIZE[::-1]
                pictures = [data[k].astype(np.float32) for k in ("rest", "gas", "brake")]
                masks = [data[k].astype(bool) for k in ("mask_gas", "mask_brake")]
                if any(p.shape != shape for p in pictures + masks):
                    return None
                return cls(*pictures, *masks, float(data["noise"]), str(data["source"]))
        except (OSError, KeyError, ValueError, TypeError):
            return None


def learn(rest, gas, brake, source):
    """A model from the frames of the three poses, or None and what went wrong."""
    for name, shown in (("Dinlenme", rest), ("Gaz", gas), ("Fren", brake)):
        if not shown:
            return None, f"{name} sırasında görüntü gelmedi, tekrar dene"
    R = np.median(np.stack(rest), axis=0).astype(np.float32)
    G = np.median(np.stack(gas), axis=0).astype(np.float32)
    B = np.median(np.stack(brake), axis=0).astype(np.float32)
    steps = [float(np.abs(a - b).mean()) for a, b in zip(rest, rest[1:])]
    noise = max(NOISE_FLOOR, float(np.mean(steps)) if steps else 0.)
    limit = max(12., 4*noise)
    # Exposure may differ between the poses: fit it where nothing moved.
    still = _still((np.abs(G - R) > limit) | (np.abs(B - R) > limit))
    G, B = _normal(G, R, still), _normal(B, R, still)
    dG, dB, dGB = np.abs(G - R), np.abs(B - R), np.abs(G - B)
    if ((dG > limit) | (dB > limit)).mean() > .45:
        return None, "Görüntü baştan sona değişti; kamerayı sabitle, tekrar dene"
    # A pixel that looks the same with either pedal pressed (say, the spot a
    # foot leaves) cannot tell the pedals apart.
    raw_gas, raw_brake = (dG > limit) & (dGB > limit), (dB > limit) & (dGB > limit)
    mask_gas, mask_brake = _clean(raw_gas), _clean(raw_brake)
    both = mask_gas & mask_brake
    mask_gas &= ~both | (dG >= dB)
    mask_brake &= ~both | (dB > dG)
    for name, mask, change in (("Gaz", mask_gas, dG), ("Fren", mask_brake, dB)):
        if mask.mean() < MIN_MASK or float(change[mask].mean()) < MIN_FULL:
            return None, f"{name} hareketi görünmedi, tekrar dene"
    return PedalModel(R, G, B, mask_gas, mask_brake, noise, source), "Pedallar öğrenildi"


@dataclass(frozen=True)
class Reading:
    gas: float
    brake: float
    ok: bool
    message: str


def _dead(value):
    low, high = DEAD
    return min(1., max(0., (value - low) / (high - low)))


class Pedals:
    """Reads the pedals from each new frame of the pedal camera."""

    def __init__(self, model):
        self.model = model
        self.still = _still(model.mask_gas | model.mask_brake |
                            (np.abs(model.gas - model.rest) > max(12., 4*model.noise)) |
                            (np.abs(model.brake - model.rest) > max(12., 4*model.noise)))
        if self.still.sum() < 200:
            self.still = np.zeros_like(self.still)
        self.taught = [(mask, (pose - model.rest)[mask])
                       for mask, pose in ((model.mask_gas, model.gas), (model.mask_brake, model.brake))]
        self.limit = max(10., 4*model.noise)
        self.smooth = [0., 0.]
        self.last = None
        self.moved_since = None
        self.reading = Reading(0., 0., False, NO_PICTURE)

    def _value(self, change, mask, taught, unclipped):
        # Washed-out pixels say nothing about the foot: compare the others only.
        usable = unclipped[mask]
        if usable.mean() < .3:
            return 0.
        seen, taught = change[mask][usable], taught[usable]
        full = float(np.abs(taught).mean())
        value = (float(np.abs(seen).mean()) - self.model.noise) / max(1e-6, full - self.model.noise)
        # The change must look like the taught press, not like a shadow or flicker.
        similar = float(seen @ taught) / max(1e-6, float(np.linalg.norm(seen) * np.linalg.norm(taught)))
        return min(1., max(0., value)) * min(1., max(0., (similar - .3) / .4))

    def feed(self, small, t):
        model = self.model
        if self.still.any():
            current = _normal(small, model.rest, self.still)
        else:
            current = small
        change = current - model.rest
        moved = bool(self.still.any()) and float(np.abs(change[self.still]).mean()) > self.limit
        if moved:
            self.moved_since = t if self.moved_since is None else self.moved_since
            self.smooth = [0., 0.]
        else:
            self.moved_since = None
            dt = 1/30 if self.last is None else min(.5, max(0., t - self.last))
            a = 1 - math.exp(-dt / SMOOTH)
            unclipped = (small > 3) & (small < 250)
            for i, (mask, taught) in enumerate(self.taught):
                self.smooth[i] += a * (self._value(change, mask, taught, unclipped) - self.smooth[i])
        self.last = t
        gas, brake = _dead(self.smooth[0]), _dead(self.smooth[1])
        if brake > BRAKE_CUTS_GAS:
            gas = 0.
        steady = self.moved_since is None or t - self.moved_since < MOVED_FOR
        self.reading = Reading(gas, brake, steady, "" if steady else MOVED)
        return self.reading

    def check(self, t):
        """The last reading, or zeros when the pedal camera has stopped."""
        if self.last is None or t - self.last > STALL:
            self.smooth = [0., 0.]
            return Reading(0., 0., False, NO_PICTURE)
        return self.reading


class Teaching:
    """Walks the user through the three poses and learns the model."""

    def __init__(self, t, source=""):
        self.source = source
        self.start = self.phase_start = t
        self.index = 0
        self.frames = {name: [] for name, _ in STEPS}
        self.model = None
        self.message = ""
        self.countdown = STEPS[0][1]
        self.progress = 0.
        self.result = None

    @property
    def phase(self):
        return self.result or STEPS[self.index][0]

    @property
    def prompt(self):
        if self.result == "done":
            return "Pedallar öğrenildi"
        if self.result == "failed":
            return self.message
        return PROMPTS[self.phase]

    @property
    def capturing(self):
        return self.result is None and self.countdown <= 0

    def feed(self, small, t):
        if self.result:
            return
        name, wait = STEPS[self.index]
        elapsed = t - self.phase_start
        self.countdown = max(0., wait - elapsed)
        if elapsed >= wait:
            self.frames[name].append(small)
        total = sum(w + CAPTURE for _, w in STEPS)
        self.progress = min(1., max(0., (t - self.start) / total))
        if elapsed < wait + CAPTURE:
            return
        self.index += 1
        self.phase_start = t
        if self.index < len(STEPS):
            self.countdown = STEPS[self.index][1]
            return
        self.index -= 1
        self.model, self.message = learn(self.frames["rest"], self.frames["gas"],
                                         self.frames["brake"], self.source)
        self.result = "done" if self.model else "failed"
        self.progress = 1.
