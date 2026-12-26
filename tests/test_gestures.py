"""Replay synthetic hand landmarks without camera, model or mouse access."""
import unittest
from gestures import Gestures, classify
from pointer import Controller


def landmarks(kind="open", bend=False, x=.5, y=.5, flip=False):
    """Palm facing camera, tip tilted toward the viewer as the index folds."""
    pts = [(0., 0., 0.)] * 21
    pts[0] = (0, 1, 0)
    pts[1:5] = [(-.26, .75, 0), (-.45, .60, 0), (-.65, .4, 0),
                (-.8, .27, 0) if kind in ("open", "three") else (.04, .20, -.18)]
    for i, (xx, yy, length) in zip((5, 9, 13, 17), ((-.32, .05, .91), (0, 0, 1.1),
                                                      (.28, .08, .91), (.53, .20, .68))):
        pts[i] = xx, yy, 0
        extended = kind in ("open", "four", "grip", "near", "click", "close", "both") or (i==5 and kind not in ("fist", "thumb")) or (
            i==9 and kind in ("victory", "three"))
        if i == 5 and bend:
            pts[6:9] = [(xx, yy-.36, -.16), (xx, yy-.38, -.42), (xx, yy-.29, -.65)]
        elif extended:
            for j, fraction in enumerate((.43, .73, 1.), start=1):
                pts[i+j] = xx, yy-length*fraction, -.05*fraction
        else:
            pts[i+1:i+4] = [(xx, yy-.17, -.2), (xx, yy+.08, -.3), (xx, yy+.23, -.20)]
    if kind in ("grip", "near"):
        pts[6:9] = [(-.42, -.31, -.10), (-.51, -.34, -.27), (-.57, -.21, -.40)]
        pts[4] = (-.58, -.18 if kind=="grip" else .10, -.34)
    elif kind in ("click", "close", "both"):
        pts[10:13] = [(-.04, -.39, -.11), (-.11, -.33, -.34), (-.19, -.17, -.45)]
        pts[4] = (-.21, .14 if kind=="close" else -.12, -.40)
        if kind == "both":
            pts[8] = (-.25, -.15, -.41)
    elif kind == "thumb":
        pts[3:5] = [(-.68, -.08, -.07), (-.78, -.44, -.09)]
    return [(x+dx*(-.15 if flip else .15), y+dy*.2, z*.15) for dx, dy, z in pts]


def tapped(k, label=None, middle=False, **kwargs):
    """Open hand with only the index tip dipped toward the camera, k of the
    way to a fully bent finger (k=.35 is about 30 degrees). middle dips the
    middle finger the same way, as when the whole hand tips forward."""
    a, b = landmarks(**kwargs), landmarks(bend=True, **kwargs)
    pts = list(a)
    for i in (6, 7, 8):
        dip = [(q-p)*k for p, q in zip(a[i], b[i])]
        pts[i] = tuple(p+d for p, d in zip(a[i], dip))
        if middle:
            pts[i+4] = tuple(p+d for p, d in zip(a[i+4], dip))
    return classify(pts, hand=label)


def hand(*args, label=None, **kwargs):
    return classify(landmarks(*args, **kwargs), hand=label)


def palm(*args, flip=False, **kwargs):
    """Palm facing the camera. Without flip this is a right hand."""
    return hand(*args, flip=flip, label="Left" if flip else "Right", **kwargs)


def back(*args, flip=False, **kwargs):
    """Same image geometry, but the other hand: the back faces the camera."""
    return hand(*args, flip=flip, label="Right" if flip else "Left", **kwargs)


class Replay(unittest.TestCase):
    def setUp(self):
        self.g = Gestures()
        self.t = 10.
        self.results = []

    def frames(self, p, count=1, fps=30):
        for _ in range(count):
            self.results.append(self.g.step(p, self.t))
            self.t += 1/fps
        return self.results[-1]

    @property
    def clicks(self):
        return sum(a.click for a in self.results)

    def test_both_hands(self):
        for flip in (True, False):
            self.assertTrue(hand(flip=flip).move)
            self.assertTrue(hand("grip", flip=flip).grip)
            self.assertFalse(hand("three", flip=flip).grip)
            self.assertFalse(hand("victory", flip=flip).grip)
            self.assertTrue(hand("thumb", flip=flip).thumb_up)
            self.assertTrue(hand("four", flip=flip).scroll)
            self.assertTrue(hand("fist", flip=flip).fist)
            self.assertFalse(hand("four", flip=flip).move)
            self.assertFalse(hand("fist", flip=flip).move)
            self.assertTrue(hand("single", flip=flip).point)
            for pose in ("grip", "fist", "thumb", "four", "open", "victory", "click"):
                self.assertFalse(hand(pose, flip=flip).point)

    def test_only_palm_moves_pointer(self):
        for flip in (True, False):
            self.assertGreater(palm(flip=flip).facing, .25)
            self.assertLess(back(flip=flip).facing, -.25)
            self.assertTrue(palm(flip=flip).move)
            self.assertFalse(back(flip=flip).move)
            self.assertFalse(back("grip", flip=flip).grip)
            self.assertEqual(back(flip=flip).extended, 4)
            self.assertEqual(back("fist", flip=flip).extended, 0)
        self.frames(back(), 5)
        for i in range(10):
            self.frames(back(x=.5+i*.01))
        self.assertFalse(any(any(a.delta) for a in self.results))
        self.frames(palm(), 5)
        self.assertGreater(self.frames(palm(x=.54)).delta[0], 0)

    def test_handedness_label_is_smoothed(self):
        from gestures import Handedness
        h = Handedness()
        self.assertEqual(h.update("Right", .9, 0.), "Right")
        for i in range(1, 6):
            self.assertEqual(h.update("Left", .8, i/30), "Right")
        self.assertEqual(h.update("Left", .8, 1.), "Left")
        self.assertIsNone(h.update("", 0., 1.1))

    def test_old_v_sign_is_neutral(self):
        self.frames(hand("victory"), 25)
        self.assertTrue(all(a.name=="rest" for a in self.results))

    def test_pinch_hysteresis(self):
        self.frames(hand("near"), 10)
        self.assertFalse(any(a.held for a in self.results))
        self.assertTrue(self.frames(hand("grip"), 7).held)
        self.assertTrue(self.frames(hand("near"), 8).held)
        self.assertFalse(self.frames(hand("open"), 5).held)
        self.assertEqual(self.clicks, 0)

    def test_pinch_cancels_partial_click_and_does_not_click_on_release(self):
        self.frames(hand(), 8)
        self.frames(hand("click"), 3)
        self.frames(hand("grip"), 10)
        self.frames(hand("click"), 10)
        self.frames(hand(), 4)
        self.assertEqual(self.clicks, 0)

    def test_short_contacts_and_fist_ignore(self):
        for _ in range(2):
            self.frames(hand("grip"), 2)
            self.frames(hand(), 5)
        self.frames(hand("fist"), 18)
        self.assertFalse(any(a.held or a.click or a.right or a.pause for a in self.results))

    def test_right_click_once_per_hold(self):
        self.frames(hand("thumb"), 9)
        self.assertFalse(any(a.right for a in self.results))
        self.frames(hand("thumb"), 40)
        self.frames(None, 3)
        self.frames(hand("thumb"), 25)
        self.assertEqual(sum(a.right for a in self.results), 1)
        self.frames(hand(), 10)
        self.frames(hand("thumb"), 20)
        self.assertEqual(sum(a.right for a in self.results), 2)
        self.assertFalse(any(a.click or a.held or a.pause for a in self.results))

    def test_no_moving_thumb_right_click(self):
        for i in range(30):
            self.frames(hand("thumb", y=.26+i*.015))
        self.assertFalse(any(a.right for a in self.results))

    def test_scroll_vertical_only_and_still_pointer(self):
        self.frames(hand("four"), 6)
        self.frames(hand("four", x=.59, y=.49), 4)
        self.assertFalse(any(a.wheel for a in self.results))
        self.assertEqual(self.frames(hand("four", y=.44)).wheel, -1)
        self.assertEqual(self.frames(hand("four", y=.44), 5).wheel, 0)
        self.assertEqual(self.frames(hand("four", y=.52)).wheel, 1)
        self.assertFalse(any(any(a.delta) or a.held or a.click for a in self.results))
        self.frames(hand(), 6)
        self.assertFalse(any(self.results[-1].delta))

    def test_grip_to_scroll_releases_before_scrolling(self):
        self.frames(hand("grip"), 8)
        self.frames(hand("four"), 8)
        a = self.frames(hand("four", y=.56))
        self.assertTrue(a.wheel and not a.held)
        self.assertFalse(any(a.held and a.wheel for a in self.results))

    def test_missing_and_invalid(self):
        self.assertIsNone(classify(()))
        self.assertIsNone(classify([(0., 0., 0.)]*21))
        self.assertIsNone(classify([(float("nan"), 0., 0.)]*21))

    def test_relative_move_and_recenter(self):
        self.assertEqual(self.frames(hand(), 5).delta, (0., 0.))
        a = self.frames(hand(x=.54, y=.48))
        self.assertGreater(a.delta[0], 0.)
        self.assertLess(a.delta[1], 0.)
        self.assertFalse(a.held)
        self.frames(hand("fist"), 4)
        self.assertEqual(self.frames(hand(x=.32), 5).delta, (0., 0.))

    def test_hold_debounce_drag_release(self):
        self.frames(hand(), 4)
        self.assertFalse(self.frames(hand("grip"), 4).held)
        self.assertTrue(self.frames(hand("grip"), 4).held)
        a = self.frames(hand("grip", x=.54))
        self.assertTrue(a.held and a.delta[0] > 0.)
        self.assertTrue(self.frames(None).held)
        self.assertTrue(self.frames(hand("grip")).held)
        self.assertFalse(self.frames(hand(), 4).held)
        self.assertEqual(self.clicks, 0)

    def test_loss_and_frame_gap_release(self):
        self.frames(hand("grip"), 10)
        self.assertFalse(self.frames(None, 5).held)
        self.assertTrue(self.frames(hand("grip"), 10).held)
        self.t += .3
        self.assertFalse(self.frames(hand("grip")).held)

    def test_single_click_and_no_repeat_after_noise(self):
        self.frames(hand(), 6)
        self.assertEqual(self.frames(hand("single", x=.51), 4).name, "ready_click")
        self.assertEqual(self.clicks, 0)
        self.assertEqual(self.frames(hand("single", x=.52), 95).name, "click_done")
        for noise in (hand(), None, hand("victory")):
            self.frames(noise, 3)
            self.frames(hand("single"), 25)
        self.assertEqual(self.clicks, 1)
        self.assertFalse(any(a.held or any(a.delta) or a.wheel for a in self.results))

    def test_two_separate_clicks(self):
        for fps in (10, 30, 60):
            with self.subTest(fps=fps):
                self.setUp()
                for _ in range(2):
                    self.frames(hand("single"), fps, fps)
                    self.frames(hand(), fps//2, fps)
                self.assertEqual(self.clicks, 2)

    def tap(self, depth=.5, fps=30, down=.12, hold=.08, up=.12, **kwargs):
        """Dip the index to depth and back on a still open hand."""
        n = lambda secs: max(1, round(secs*fps))
        ks = ([depth*i/n(down) for i in range(1, n(down)+1)] + [depth]*n(hold)
              + [depth*(1-i/n(up)) for i in range(1, n(up)+1)])
        for k in ks:
            self.frames(tapped(k, **kwargs), fps=fps)

    def test_index_tap_clicks_once(self):
        for fps in (15, 30, 60):
            for depth in (.35, .5, 1.):
                with self.subTest(fps=fps, depth=depth):
                    self.setUp()
                    self.frames(hand(), 10, fps)
                    self.tap(depth, fps)
                    self.frames(hand(), 10, fps)
                    self.assertEqual(self.clicks, 1)
                    self.assertFalse(any(a.held or a.right or a.wheel or a.media
                                         for a in self.results))

    def test_double_tap_and_frozen_pointer(self):
        self.frames(hand(), 10)
        for _ in range(2):
            self.tap()
            self.frames(hand(), 3)
        self.assertEqual(self.clicks, 2)
        # The pointer stays put while the finger is down.
        self.assertFalse(any(any(a.delta) for a in self.results
                             if a.name in ("ready_tap", "click")))

    def test_slight_wiggle_held_finger_or_moving_hand_do_not_click(self):
        cases = {"wiggle": lambda: self.tap(.2),
                 "held": lambda: self.tap(.6, hold=1.),
                 "moving": lambda: [self.frames(tapped(k, x=.5+i*.03))
                                    for i, k in enumerate((.2, .4, .6, .6, .4, .2, 0))]}
        for name, make in cases.items():
            with self.subTest(name):
                self.setUp()
                self.frames(hand(), 10)
                make()
                self.frames(hand(), 10)
                self.assertEqual(self.clicks, 0)

    def test_tap_needs_the_open_palm_and_only_the_index(self):
        for show in (lambda k: tapped(k, label="Left"),          # back of the hand
                     lambda k: tapped(k, middle=True)):            # hand tipped
            self.setUp()
            for k in [0.]*10 + [.2, .4, .6, .4, .2, 0.] + [0.]*10:
                self.frames(show(k))
            self.assertEqual(self.clicks, 0)

    def test_old_middle_pinch_does_nothing(self):
        for _ in range(2):
            self.frames(hand(), 5)
            self.frames(hand("click"), 20)
            self.frames(hand(), 5)
        self.assertFalse(any(a.click or a.held or a.right or a.pause for a in self.results))

    def test_moving_index_does_not_click(self):
        for i in range(25):
            self.frames(hand("single", y=.26+i*.015))
        self.assertEqual(self.clicks, 0)

    def test_point_on_drag_release_is_suppressed(self):
        self.frames(hand("grip"), 10)
        self.frames(hand("single"), 20)
        self.assertEqual(self.clicks, 0)
        self.frames(hand(), 8)
        self.frames(hand("single"), 10)
        self.assertEqual(self.clicks, 1)

    def test_overlapping_tips_do_not_start_either_action(self):
        self.frames(hand(), 5)
        self.frames(hand("both"), 20)
        self.frames(hand(), 5)
        self.assertFalse(any(a.held or a.click for a in self.results))

    def test_adjustable_wait(self):
        for delay, count in ((.12, 1), (.42, 0)):
            g = Gestures()
            self.assertEqual(sum(g.step(hand("single"), i/30, click_delay=delay).click
                                 for i in range(8)), count)

    def test_switch_or_loss_cancels_pending_click(self):
        for interruption in (None, hand("grip"), hand("fist"), hand("four"),
                             hand("both"), hand("thumb")):
            with self.subTest(interruption=interruption):
                self.setUp()
                self.frames(hand(), 5)
                self.frames(hand("single"), 5)
                self.frames(interruption, 3)
                self.frames(hand("single"), 5)
                self.frames(hand(), 3)
                self.assertEqual(self.clicks, 0)

    def test_stalled_stream_never_clicks(self):
        self.frames(hand(), 6)
        self.frames(hand("single"), 6)
        self.t += .25
        self.frames(hand(), 4)
        self.assertEqual(self.clicks, 0)


class FakeMouse:
    def __init__(self):
        self.held = self.panic = False
        self.sent = []

    def send(self, action):
        self.sent.append(action)
        self.held = action.held

    def button(self, state):
        self.held = state

    def escape(self):
        return self.panic


class Safety(unittest.TestCase):
    def test_two_steps_preserve_distance_and_cancel_on_stop(self):
        c, other = Controller(), Controller()
        for i in range(5):
            c.feed(hand(), i/30)
            other.feed(hand(), i/30)
        c.feed(hand(x=.54), 5/30, smooth=True)
        other.feed(hand(x=.54), 5/30)
        self.assertLess(c.preview[0], other.preview[0])
        self.assertTrue(c.finish_motion())
        self.assertAlmostEqual(c.preview[0], other.preview[0])
        self.assertFalse(c.finish_motion())
        c.feed(hand(x=.56), 6/30, smooth=True)
        c.switch()
        self.assertFalse(c.finish_motion())

    def test_preview_never_emits_input(self):
        pointer = FakeMouse()
        c = Controller(pointer)
        for i in range(10):
            c.feed(hand("grip", x=.45+i*.01), i/30)
        self.assertTrue(c.action.held)
        self.assertGreater(c.preview[0], .5)
        self.assertFalse(pointer.sent)

    def test_pause_is_latched_and_blocks_every_output(self):
        mouse = FakeMouse()
        c = Controller(mouse)
        c.switch(True)
        for i in range(80):
            c.feed(hand("fist"), i/30)
        self.assertTrue(c.paused and c.live)
        count = len(mouse.sent)
        for i in range(80, 140):
            c.feed(hand("thumb" if i<110 else "grip"), i/30)
        self.assertEqual(len(mouse.sent), count)
        for i in range(140, 180):
            c.feed(hand("fist"), i/30)
        self.assertFalse(c.paused)
        self.assertTrue(c.live)
        for i in range(180, 195):
            c.feed(hand("grip"), i/30)
        self.assertTrue(mouse.held)
        for i in range(195, 235):
            c.feed(hand("fist"), i/30)
        self.assertTrue(c.paused and not mouse.held)
        mouse.panic = True
        self.assertEqual(c.check(235/30), "paused")
        self.assertFalse(c.live or c.paused)

    def test_preview_fist_never_arms_desktop(self):
        mouse = FakeMouse()
        c = Controller(mouse)
        for i in range(110):
            c.feed(hand("open" if 40<=i<60 else "fist"), i/30)
        self.assertFalse(c.live or c.paused or mouse.sent)

    def test_mode_change_clears_pending_click(self):
        mouse = FakeMouse()
        c = Controller(mouse)
        for i in range(15):
            c.feed(hand("open" if i<7 else "single"), i/30)
        c.switch(True)
        for i in range(15, 24):
            c.feed(hand(), i/30)
        self.assertFalse(any(a.click for a in mouse.sent))

    def test_timeout_escape_and_pause(self):
        for reason in ("paused", "timeout", "manual"):
            pointer = FakeMouse()
            c = Controller(pointer)
            c.switch(True)
            for i in range(10):
                c.feed(hand("grip"), i/30)
            self.assertTrue(pointer.held)
            if reason == "manual":
                c.switch()
            else:
                pointer.panic = reason == "paused"
                self.assertEqual(c.check(.33 if pointer.panic else .65), reason)
            self.assertFalse(c.live or pointer.held)
            self.assertFalse(c.feed(hand("grip"), .8).held)


if __name__ == "__main__":
    unittest.main()
