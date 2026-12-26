"""Pedals taught by showing them, on synthetic floor scenes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cv2
import numpy as np

import pedals

H, W = 240, 320
_rng = np.random.default_rng(7)
FLOOR = cv2.GaussianBlur(_rng.uniform(0, 255, (H, W)).astype(np.float32), (0, 0), 4)
FLOOR = np.clip((FLOOR - FLOOR.mean()) * 6 + 100, 30, 170)
BRAKE_AT, GAS_AT = (80, 160), (240, 160)       # object centres, x and y
OBJECT = (50, 40)                              # half width and half height


def scene(gas=0., brake=0., foot=40., axes=(44, 30), angle=0, gain=1., offset=0., shift=0, seed=0):
    """A BGR frame: floor, two light objects, a dark foot covering each pressed one."""
    image = FLOOR.copy()
    for x, y in (BRAKE_AT, GAS_AT):
        image[y-OBJECT[1]:y+OBJECT[1], x-OBJECT[0]:x+OBJECT[0]] = 210
    for amount, (x, y) in ((gas, GAS_AT), (brake, BRAKE_AT)):
        if amount > 0:
            size = (round(axes[0]*amount**.5), round(axes[1]*amount**.5))
            cv2.ellipse(image, (x, y), size, angle, 0, 360, foot, -1)
    if shift:
        image = np.roll(image, shift, axis=1)
    image = image*gain + offset + np.random.default_rng(seed).normal(0, 2, image.shape)
    gray = np.clip(image, 0, 255).astype(np.uint8)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def frames(count=30, seed=0, **kwargs):
    return [pedals.prepare(scene(seed=seed+i, **kwargs)) for i in range(count)]


def model():
    learned, message = pedals.learn(frames(seed=0), frames(seed=100, gas=1), frames(seed=200, brake=1), "test")
    assert learned is not None, message
    return learned


def settle(reader, count=12, t=0., **kwargs):
    """Feed the same pose for a while at 30 FPS; the last reading."""
    for i in range(count):
        reading = reader.feed(pedals.prepare(scene(seed=500+i, **kwargs)), t + i/30)
    return reading


class Learning(unittest.TestCase):
    def test_learns_two_regions(self):
        learned = model()
        h, w = learned.mask_gas.shape
        sx, sy = w/W, h/H
        for mask, (x, y) in ((learned.mask_gas, GAS_AT), (learned.mask_brake, BRAKE_AT)):
            ys, xs = np.nonzero(mask)
            self.assertGreater(len(xs), 0)
            self.assertAlmostEqual(xs.mean(), x*sx, delta=4)
            self.assertAlmostEqual(ys.mean(), y*sy, delta=4)
        self.assertFalse((learned.mask_gas & learned.mask_brake).any())

    def test_failed_lesson(self):
        learned, message = pedals.learn(frames(seed=0), frames(seed=100), frames(seed=200, brake=1), "test")
        self.assertIsNone(learned)
        self.assertIn("Gaz", message)
        learned, message = pedals.learn(frames(seed=0), frames(seed=100, gas=1), frames(seed=200), "test")
        self.assertIsNone(learned)
        self.assertIn("Fren", message)

    def test_save_load_roundtrip(self):
        learned = model()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "pedal.npz"
            learned.save(path)
            loaded = pedals.PedalModel.load(path)
            self.assertIsNotNone(loaded)
            for name in ("rest", "gas", "brake", "mask_gas", "mask_brake"):
                self.assertTrue(np.array_equal(getattr(loaded, name), getattr(learned, name)), name)
            self.assertAlmostEqual(loaded.noise, learned.noise)
            self.assertEqual(loaded.source, "test")
            self.assertIsNone(pedals.PedalModel.load(Path(folder) / "yok.npz"))

    def test_switch_setting(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "elfare" / "pedal.json"
            self.assertFalse(pedals.load_enabled(file))
            pedals.save_enabled(True, file)
            self.assertTrue(pedals.load_enabled(file))
            file.write_text("bozuk")
            self.assertFalse(pedals.load_enabled(file))


class Reading(unittest.TestCase):
    def setUp(self):
        self.reader = pedals.Pedals(model())

    def test_rest_gives_nothing(self):
        reading = settle(self.reader)
        self.assertEqual((reading.gas, reading.brake), (0., 0.))
        self.assertTrue(reading.ok)

    def test_foot_on_gas(self):
        reading = settle(self.reader, gas=1)
        self.assertGreater(reading.gas, .9)
        self.assertEqual(reading.brake, 0.)

    def test_foot_on_brake(self):
        reading = settle(self.reader, brake=1)
        self.assertGreater(reading.brake, .9)
        self.assertEqual(reading.gas, 0.)

    def test_half_press_is_partial(self):
        reading = settle(self.reader, gas=.5)
        self.assertGreater(reading.gas, .3)
        self.assertLess(reading.gas, .7)

    def test_brake_wins(self):
        reading = settle(self.reader, gas=1, brake=1)
        self.assertGreater(reading.brake, .9)
        self.assertEqual(reading.gas, 0.)

    def test_any_foot(self):
        reading = settle(self.reader, gas=1, foot=75, axes=(40, 34), angle=20)
        self.assertGreater(reading.gas, .6)

    def test_light_change_at_rest(self):
        reading = settle(self.reader, gain=1.3, offset=15)
        self.assertEqual((reading.gas, reading.brake), (0., 0.))
        self.assertTrue(reading.ok)

    def test_bright_light_that_washes_out_the_objects(self):
        reading = settle(self.reader, gain=1.6, offset=20)
        self.assertEqual((reading.gas, reading.brake), (0., 0.))
        reading = settle(self.reader, t=1., gas=1, gain=1.6, offset=20)
        self.assertGreater(reading.gas, .9)

    def test_light_change_while_pressing(self):
        reading = settle(self.reader, gas=1, gain=.8, offset=-10)
        self.assertGreater(reading.gas, .9)

    def test_camera_moved(self):
        reading = settle(self.reader, count=15, shift=10)
        self.assertEqual((reading.gas, reading.brake), (0., 0.))
        self.assertFalse(reading.ok)
        self.assertIn("kıpırdadı", reading.message)
        reading = settle(self.reader, t=1.)
        self.assertTrue(reading.ok)

    def test_stall(self):
        reading = settle(self.reader, gas=1)
        self.assertGreater(reading.gas, .9)
        self.assertGreater(self.reader.check(11/30 + .1).gas, .9)
        stalled = self.reader.check(11/30 + .3)
        self.assertEqual((stalled.gas, stalled.brake), (0., 0.))
        self.assertFalse(stalled.ok)


class Teaching(unittest.TestCase):
    def test_teaching_phases(self):
        lesson = pedals.Teaching(0.)
        seen, t, i = [], 0., 0
        while lesson.phase not in ("done", "failed") and t < 20:
            pose = {"gas": {"gas": 1}, "brake": {"brake": 1}}.get(lesson.phase, {})
            lesson.feed(pedals.prepare(scene(seed=i, **pose)), t)
            if not seen or seen[-1] != lesson.phase:
                seen.append(lesson.phase)
            self.assertTrue(lesson.prompt)
            self.assertGreaterEqual(lesson.progress, 0.)
            self.assertLessEqual(lesson.progress, 1.)
            t, i = t + 1/30, i + 1
        self.assertEqual(seen, ["rest", "gas", "brake", "done"])
        self.assertIsNotNone(lesson.model)
        self.assertAlmostEqual(t, 3 + 3.5 + 3.5, delta=.15)

    def test_countdown_before_capture(self):
        lesson = pedals.Teaching(0.)
        lesson.feed(pedals.prepare(scene()), .5)
        self.assertAlmostEqual(lesson.countdown, 1.5, delta=.01)


if __name__ == "__main__":
    unittest.main()
