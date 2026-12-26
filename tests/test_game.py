"""Game mode: the imaginary steering wheel and the virtual controller."""
from math import cos, radians, sin
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

import gamepad
from game import Wheel, load_settings, measure, response, save_settings
from test_gestures import landmarks

ASPECT = 4/3


def held(angle=0., left="fist", right="fist", cx=.5, cy=.5, radius=.17, scale=1.):
    """Both hands on a wheel turned clockwise by angle degrees, mirrored frame."""
    a = radians(angle)
    hands = []
    for side, kind, flip in ((-1, left, True), (1, right, False)):
        hx, hy = cx + side*radius*cos(a)/ASPECT, cy + side*radius*sin(a)
        pts = []
        for x, y, z in landmarks(kind, x=0, y=0, flip=flip):
            x, y = x*ASPECT*scale, y*scale
            x, y = x*cos(a)-y*sin(a), x*sin(a)+y*cos(a)
            pts.append((hx + x/ASPECT, hy + y, z*scale))
        hands.append(pts)
    return hands


class Driving(unittest.TestCase):
    def setUp(self):
        self.wheel = Wheel()
        self.t = 5.

    def drive(self, hands, count=1, fps=30):
        for _ in range(count):
            d = self.wheel.update(hands, ASPECT, self.t)
            self.t += 1/fps
        return d


class Steering(Driving):
    def test_fist_and_open_hands(self):
        for flip in (False, True):
            self.assertLess(measure(landmarks("fist", flip=flip), ASPECT).reach, 1.)
            self.assertGreater(measure(landmarks("open", flip=flip), ASPECT).reach, 1.8)

    def test_turning_the_wheel_steers(self):
        for angle, steer in ((0, 0.), (3, 0.), (-3, 0.), (18, .121), (32, .294), (-32, -.294),
                             (46, .570), (60, 1.), (-60, -1.), (80, 1.), (-80, -1.)):
            self.wheel = Wheel()
            d = self.drive(held(angle), 6)
            self.assertAlmostEqual(d.steer, steer, delta=.01, msg=angle)
            self.assertAlmostEqual(d.angle, angle, delta=.5)

    def test_gentle_near_the_centre_firm_near_the_lock(self):
        # Small turns give fine control, the last part of the turn the rest:
        # a quarter of the way steers about an eighth, half way under a third.
        values = [response(a) for a in range(0, 61)]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[4], 0.)          # unevenly held hands steer nothing
        self.assertGreater(values[8], 0.)        # but a small correction does
        self.assertLess(response(4+56/4), .13)
        self.assertLess(response(4+56/2), .30)
        self.assertGreater(response(4+56*.9), .8)
        for a in (10, 30, 50):
            self.assertEqual(response(-a), -response(a))

    def test_anywhere_in_the_frame_and_any_size(self):
        for cx, cy, scale in ((.3, .4, 1.), (.7, .6, .7), (.5, .5, 1.3)):
            self.wheel = Wheel()
            d = self.drive(held(32, cx=cx, cy=cy, scale=scale), 6)
            self.assertAlmostEqual(d.steer, .294, delta=.01)
            self.assertEqual(d.state, "gas")

    def test_adjustable_lock(self):
        self.wheel = Wheel(lock=30)
        self.assertAlmostEqual(self.drive(held(30), 6).steer, 1., delta=.01)
        self.assertAlmostEqual(self.drive(held(-17), 6).steer, -.294, delta=.01)

    def test_turning_past_ninety_degrees_keeps_the_direction(self):
        for sign in (1, -1):
            self.wheel = Wheel()
            for angle in range(0, 160, 8):
                d = self.drive(held(sign*angle))
                self.assertGreaterEqual(sign*d.steer, 0., angle)
            self.assertEqual(d.steer, sign*1.)

    def test_tremor_is_smoothed(self):
        self.drive(held(10), 6)
        values = [self.drive(held(10 + (1.5 if i % 2 else -1.5))).steer for i in range(20)]
        self.assertLess(max(values)-min(values), .05)


class Pedals(Driving):
    def test_fists_accelerate_open_palms_brake_one_open_hand_coasts(self):
        d = self.drive(held(0), 18)
        self.assertEqual((d.state, d.gas, d.brake), ("gas", 1., 0.))
        d = self.drive(held(0, "open", "open"), 9)
        self.assertEqual((d.state, d.gas, d.brake), ("brake", 0., 1.))
        for left, right in (("open", "fist"), ("fist", "open")):
            d = self.drive(held(0, left, right), 9)
            self.assertEqual((d.state, d.gas, d.brake), ("coast", 0., 0.))

    def test_pedals_at_any_frame_rate(self):
        for fps in (15, 30, 60):
            self.wheel = Wheel()
            # Gas builds up over about a third of a second, like a pedal
            # pressed smoothly, so the wheels do not spin up at once.
            d = self.drive(held(0), round(.2*fps)+1, fps)
            self.assertLess(d.gas, .75, fps)
            d = self.drive(held(0), round(.3*fps), fps)
            self.assertEqual(d.gas, 1., fps)
            # Letting go and braking stay quick.
            d = self.drive(held(0, "open", "open"), round(.25*fps)+1, fps)
            self.assertEqual((d.gas, d.brake), (0., 1.), fps)

    def test_gas_eases_off_in_hard_turns(self):
        for angle, gas in ((0, 1.), (32, .920), (46, .785), (60, .5), (-60, .5), (90, .5)):
            self.wheel = Wheel()
            d = self.drive(held(angle), 30)
            self.assertAlmostEqual(d.gas, gas, delta=.01, msg=angle)
        self.wheel = Wheel(corner=1.)
        self.assertEqual(self.drive(held(60), 30).gas, 1.)
        self.wheel = Wheel(corner=.3)
        self.assertAlmostEqual(self.drive(held(60), 30).gas, .3, delta=.01)

    def test_throttle_never_drops_abruptly_while_turning(self):
        # A sudden lift in a corner throws the rear out as well.
        last = self.drive(held(0), 30).gas
        for angle in (60, 60, 60, 60, 60, 60, 60, 60, 60, 60, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0):
            gas = self.drive(held(angle)).gas
            self.assertLess(abs(gas-last), .12, angle)
            last = gas
        # Opening a hand still lets go of the gas at once.
        self.drive(held(0, "open", "fist"), 2)
        self.assertEqual(self.drive(held(0, "open", "fist"), 2).gas, 0.)

    def test_a_single_misread_frame_changes_nothing(self):
        self.drive(held(0), 18)
        for glitch in (("open", "fist"), ("open", "open"), ("fist", "open")):
            d = self.drive(held(0, *glitch))
            self.assertEqual((d.state, d.gas), ("gas", 1.))
            d = self.drive(held(0), 3)
            self.assertEqual((d.state, d.gas), ("gas", 1.))

    def test_half_closed_hand_keeps_its_last_reading(self):
        self.drive(held(0), 9)
        half = [[tuple(f+(o-f)*.5 for f, o in zip(a, b)) for a, b in zip(fist, palm)]
                for fist, palm in zip(held(0), held(0, "open", "open"))]
        for hand in half:
            self.assertTrue(1.2 < measure(hand, ASPECT).reach < 1.5)
        self.assertEqual(self.drive(half, 9).state, "gas")
        self.drive(held(0, "open", "open"), 9)
        self.assertEqual(self.drive(half, 9).state, "brake")

    def test_short_dropouts_are_bridged(self):
        self.drive(held(50), 9)
        d = self.drive([], 6)            # 0.2 s
        self.assertEqual(d.state, "gas")
        self.assertGreater(d.steer, .5)
        d = self.drive(held(50), 1)
        self.assertEqual(d.state, "gas")

    def test_lowering_the_hands_releases_everything(self):
        self.drive(held(30), 9)
        d = self.drive([], 9)
        self.assertEqual((d.state, d.steer, d.gas, d.brake), ("missing", 0., 0., 0.))
        self.drive(held(30), 9)
        d = self.drive(held(30)[:1], 9)
        self.assertEqual((d.state, d.steer, d.gas, d.brake), ("one_hand", 0., 0., 0.))
        # Back on the wheel: a fresh reading is needed before any pedal.
        d = self.drive(held(-50))
        self.assertEqual((d.state, d.gas), ("coast", 0.))
        self.assertLess(d.steer, -.5)

    def test_stray_or_overlapping_hands(self):
        stray = [(x*.45+.05, y*.45+.05, z) for x, y, z in held(0, "open", "open")[0]]
        d = self.drive(held(0) + [stray], 18)
        self.assertEqual((d.state, d.gas), ("gas", 1.))
        self.wheel = Wheel()
        d = self.drive(held(0, radius=.03), 9)
        self.assertEqual((d.state, d.gas), ("one_hand", 0.))

    def test_saved_settings(self):
        with TemporaryDirectory() as folder:
            file = Path(folder)/"elfare"/"game.json"
            self.assertEqual(load_settings(file), (60., .5))
            save_settings(75.4, .704, file)
            self.assertEqual(load_settings(file), (75., .7))
            for old in ('{"lock": 30}', '{"curve": 2, "lock": 500, "corner": .5}',
                        '{"curve": 2, "lock": 60, "corner": 2}', 'x'):
                file.write_text(old)
                self.assertEqual(load_settings(file), (60., .5), old)


def palm(points):
    """Palm centre of a hand in the mirrored frame, as the body model gives a wrist."""
    return tuple(sum(points[i][j] for i in (0, 5, 9, 13, 17))/5 for j in (0, 1))


class Feet(Driving):
    """Holding an object as the wheel, pedals pressed with the feet."""

    def drive(self, hands, count=1, fps=30, feet=(0., 0.), wrists=()):
        for _ in range(count):
            d = self.wheel.update(hands, ASPECT, self.t, feet=feet, wrists=wrists)
            self.t += 1/fps
        return d

    def test_feet_gas_with_fists_or_open_hands(self):
        for grip in ("fist", "open"):
            self.wheel = Wheel()
            self.drive(held(0, grip, grip), feet=(1., 0.))
            d = self.drive(held(0, grip, grip), 9, feet=(1., 0.))
            self.assertGreater(d.gas, .7)
            self.assertLess(d.gas, 1.)
            d = self.drive(held(0, grip, grip), 3, feet=(1., 0.))
            self.assertEqual((d.gas, d.brake, d.state), (1., 0., "gas"))
            self.assertTrue(d.feet)
            self.assertEqual(d.grips, ("", ""))
        d = self.drive(held(0), 6, feet=(0., 0.))
        self.assertEqual((d.gas, d.brake, d.state), (0., 0., "coast"))
        self.assertFalse(Wheel().update(held(0), ASPECT, 1.).feet)

    def test_partial_feet_and_quick_release(self):
        d = self.drive(held(0), 20, feet=(.4, 0.))
        self.assertAlmostEqual(d.gas, .4)
        d = self.drive(held(0), 2, feet=(0., 0.))
        self.assertEqual(d.gas, 0.)

    def test_feet_brake_and_reverse_flip(self):
        d = self.drive(held(32), 6, feet=(0., 1.))
        self.assertEqual((d.state, d.brake), ("brake", 1.))
        self.assertGreater(d.steer, .2)
        d = self.drive(held(32), 45, feet=(0., 1.))
        self.assertLess(d.steer, -.2)
        d = self.drive(held(32), feet=(0., .3))
        self.assertEqual(d.state, "brake")
        self.assertGreater(d.steer, .2)

    def test_corner_limit_applies_to_feet(self):
        d = self.drive(held(60), 30, feet=(1., 0.))
        self.assertAlmostEqual(d.gas, .5, delta=.01)
        d = self.drive(held(60), 30, feet=(.6, 0.))
        self.assertAlmostEqual(d.gas, .3, delta=.01)

    def test_hands_lost_keeps_feet(self):
        self.drive(held(32), 10, feet=(1., 0.))
        d = self.drive([], 10, feet=(1., 0.))
        self.assertEqual((d.state, d.steer, d.gas), ("missing", 0., 1.))
        d = self.drive([], 3, feet=(0., 1.))
        self.assertEqual((d.gas, d.brake), (0., 1.))
        d = self.drive(held(32)[:1], 3, feet=(0., 0.))
        self.assertEqual((d.state, d.steer, d.brake), ("one_hand", 0., 0.))

    def test_short_dropout_keeps_the_wheel_and_follows_the_feet(self):
        self.drive(held(32), 10, feet=(0., 0.))
        d = self.drive([], 4, feet=(0., 1.))
        self.assertAlmostEqual(d.steer, .294, delta=.01)
        self.assertEqual(d.brake, 1.)

    def test_wrists_complete_the_pair(self):
        left, right = held(32)
        d = self.drive([right], 6, wrists=(palm(left), palm(right)))
        self.assertAlmostEqual(d.steer, .294, delta=.02)
        self.assertEqual(len(d.hands), 2)
        d = self.drive([], 6, wrists=(palm(left), palm(right)))
        self.assertAlmostEqual(d.steer, .294, delta=.02)
        d = self.drive([right], 9, wrists=(palm(right),))
        self.assertEqual(d.state, "one_hand")

    def test_wrists_ignored_without_feet(self):
        left, right = held(32)
        d = Driving.drive(self, [right], 6)
        for _ in range(6):
            d = self.wheel.update([right], ASPECT, self.t, wrists=(palm(left), palm(right)))
            self.t += 1/30
        self.assertEqual(d.state, "one_hand")


class FakePad(gamepad.Gamepad):
    def _open(self, path):
        self.calls, self.data = [], []
        return 7

    def _ioctl(self, request, arg):
        self.calls.append((request, arg))

    def _write(self, data):
        self.data.append(data)

    def _close(self):
        self.closed = True


def events(data):
    return [gamepad.EVENT.unpack_from(data, i)[2:] for i in range(0, len(data), gamepad.EVENT.size)]


class Controller(unittest.TestCase):
    def test_kernel_request_numbers(self):
        self.assertEqual(gamepad.UI_DEV_CREATE, 0x5501)
        self.assertEqual(gamepad.UI_DEV_DESTROY, 0x5502)
        self.assertEqual(gamepad.UI_DEV_SETUP, 0x405c5503)
        self.assertEqual(gamepad.UI_ABS_SETUP, 0x401c5504)
        self.assertEqual(gamepad.UI_SET_EVBIT, 0x40045564)
        self.assertEqual(gamepad.UI_SET_KEYBIT, 0x40045565)
        self.assertEqual(gamepad.UI_SET_ABSBIT, 0x40045567)
        self.assertEqual(gamepad.EVENT.size, 24)

    def test_looks_like_an_xbox_360_pad(self):
        pad = FakePad()
        requests = [r for r, _ in pad.calls]
        self.assertEqual(requests[-2:], [gamepad.UI_DEV_SETUP, gamepad.UI_DEV_CREATE])
        keys = [a for r, a in pad.calls if r == gamepad.UI_SET_KEYBIT]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(len(keys), 11)
        setup = dict(pad.calls)[gamepad.UI_DEV_SETUP]
        self.assertEqual(len(setup), 92)
        self.assertEqual(struct.unpack_from("4H", setup), (3, 0x045e, 0x028e, 0x0114))
        self.assertTrue(setup[8:].startswith(b"Microsoft X-Box 360 pad\0"))
        axes = {struct.unpack("Hxx6i", a)[0]: struct.unpack("Hxx6i", a)[2:4]
                for r, a in pad.calls if r == gamepad.UI_ABS_SETUP}
        self.assertEqual(axes[gamepad.ABS_X], (-32768, 32767))
        self.assertEqual(axes[gamepad.ABS_Z], (0, 255))
        self.assertEqual(axes[gamepad.ABS_RZ], (0, 255))
        self.assertEqual(len(axes), 8)

    def test_only_changes_are_written(self):
        pad = FakePad()
        pad.send(0., 0., 0.)
        self.assertEqual(pad.data, [])
        pad.send(-.5, 1., 0.)
        self.assertEqual(events(pad.data[-1]), [(3, 0, -16384), (3, 5, 255), (0, 0, 0)])
        pad.send(-.5, 1., 0.)
        self.assertEqual(len(pad.data), 1)
        pad.send(2., 0., .5)
        self.assertEqual(events(pad.data[-1]), [(3, 0, 32767), (3, 5, 0), (3, 2, 128), (0, 0, 0)])

    def test_close_releases_everything(self):
        pad = FakePad()
        pad.send(.3, 1., 0.)
        pad.close()
        self.assertEqual(events(pad.data[-1]), [(3, 0, 0), (3, 5, 0), (0, 0, 0)])
        self.assertEqual(pad.calls[-1][0], gamepad.UI_DEV_DESTROY)
        self.assertTrue(pad.closed)
        pad.send(1., 1., 1.)
        pad.close()
        self.assertEqual(len(pad.data), 2)

    def test_without_permission(self):
        class Denied(gamepad.Gamepad):
            def _open(self, path):
                raise PermissionError(13, "Permission denied")
        with self.assertRaises(gamepad.GamepadError) as caught:
            Denied()
        self.assertIn("KumandaIzni.sh", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
