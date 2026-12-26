from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from dataclasses import replace
import unittest
from guard import Range, same_person
from gestures import Gestures, classify
from media import plan
from physical import MouseActivity
from pointer import Controller
from test_gestures import back, hand, landmarks, palm, FakeMouse


def thumb(sign, dx=0., fold=False):
    pts = landmarks("fist", flip=sign > 0)
    if not fold:
        pts[3:5] = [(.5+sign*.115, .61, -.01), (.5+sign*.17, .61, -.02)]
    return classify([(x+dx, y, z) for x, y, z in pts], hand="Right")


# Landmarks read off the user's screenshots (pixels of the mirrored preview):
# photo 1, back of the right hand to the camera, fingers leaning left, and
# photo 4, the same hand turned outward, palm to the camera, fingers up.
START = [(330, 248), (326, 182), (293, 120), (252, 82), (239, 46),
         (247, 125), (172, 90), (128, 72), (92, 60),
         (231, 155), (152, 121), (101, 100), (63, 86),
         (219, 190), (146, 158), (100, 135), (68, 118),
         (210, 228), (150, 200), (115, 180), (87, 162)]
END = [(220, 290), (187, 242), (193, 182), (212, 138), (221, 102),
       (246, 134), (273, 82), (295, 51), (315, 26),
       (268, 143), (301, 82), (325, 44), (349, 16),
       (286, 162), (318, 104), (340, 72), (360, 44),
       (299, 188), (326, 145), (344, 118), (360, 93)]


def turn(k, mirror=False, dx=0.):
    """k=0 is photo 1, k=1 photo 4, in between the hand is turning.
    mirror: the same flick done by the left hand, to the other side."""
    pts = []
    for (ax, ay), (bx, by) in zip(START, END):
        x, y = ((ax+(bx-ax)*k)+75)/640+dx, ((ay+(by-ay)*k)+80)/480
        pts.append((1-x if mirror else x, y, 0.))
    return classify(pts, hand="Left" if mirror else "Right")


def flicks(count, mirror=False, fps=30, out=.2, back=.25, pause=.2, inward=False):
    """count flicks from a rest: turn quickly, come back, pause, as recorded.
    Outward: photo 1 to photo 4 and back. Inward: photo 4 to photo 1."""
    def ramp(a, b, secs):
        n = max(1, round(secs*fps))
        return [a+(b-a)*i/n for i in range(1, n+1)]
    rest, other = (1., 0.) if inward else (0., 1.)
    seq = [rest]*round(.3*fps)
    for i in range(count):
        seq += ramp(rest, other, out) + ramp(other, rest, back)
        seq += [rest]*round((pause if i < count-1 else .4)*fps)
    return [turn(k, mirror) for k in seq]


def jabs(sign, count, reach=.05):
    out = [thumb(sign)]*8
    for _ in range(count):
        out += [thumb(sign, sign*reach*k/4) for k in (1, 2, 3, 4, 3, 2, 1, 0)]
    return out + [thumb(sign)]*30


class Video(unittest.TestCase):
    def media(self, poses, fps=30, paused=False):
        g = Gestures()
        seq = [g.step(p, i/fps, paused=paused) for i, p in enumerate(poses)]
        return [a.media for a in seq if a.media], seq

    def test_photo_poses(self):
        start, end = turn(0), turn(1)
        self.assertLess(start.facing, -.5)          # back of the hand
        self.assertAlmostEqual(start.tilt, 47, delta=3)
        self.assertGreater(end.facing, .25)         # palm, moves the pointer
        self.assertAlmostEqual(end.tilt, -18, delta=3)
        self.assertTrue(end.move and not start.move)
        self.assertGreaterEqual(start.extended, 3)
        mirrored = turn(0, mirror=True)
        self.assertLess(mirrored.facing, -.5)
        self.assertAlmostEqual(mirrored.tilt, -47, delta=3)

    def test_two_turns_seek_by_fingertip_direction(self):
        # Right hand: outward swings the fingertips right, inward left. The
        # left hand mirrors both.
        for fps in (15, 30, 60):
            for mirror in (False, True):
                for inward in (False, True):
                    with self.subTest(fps=fps, mirror=mirror, inward=inward):
                        media, seq = self.media(flicks(2, mirror, fps, inward=inward), fps)
                        self.assertEqual(media, ["backward" if mirror != inward else "forward"])
                        self.assertFalse(any(a.click or a.right or a.wheel or a.held
                                             for a in seq))

    def test_slower_or_smaller_turns(self):
        for inward in (False, True):
            self.assertEqual(self.media(flicks(2, out=.4, back=.4, pause=.3, inward=inward))[0],
                             ["backward" if inward else "forward"])
        # Quick flicks with no pause keep their direction too.
        for inward in (False, True):
            self.assertEqual(self.media(flicks(2, out=.15, back=.15, pause=0, inward=inward))[0],
                             ["backward" if inward else "forward"])
        # Turning only two thirds of the way, about 45 degrees.
        seq = [0.]*6 + [.25, .5, .7, .5, .25, 0., 0., 0., .25, .5, .7] + [.7]*10
        self.assertEqual(self.media([turn(k) for k in seq])[0], ["forward"])

    def test_one_turn_or_small_wobble_does_not_seek(self):
        wobble = [0.]*6 + [.1, .2, .1, 0.]*6 + [0.]*10
        for poses in (flicks(1), flicks(1, True), flicks(1, inward=True),
                      [turn(k) for k in wobble], [turn(0)]*60):
            self.assertFalse(self.media(poses)[0])

    def test_holding_on_seeks_again(self):
        self.assertEqual(self.media(flicks(4))[0], ["forward", "forward"])
        self.assertEqual(self.media(flicks(4, inward=True))[0], ["backward", "backward"])

    def test_from_the_pointer_into_an_outward_flick(self):
        # Palm (pointer) turned in to the start pose, a pause, two flicks out:
        # the first turn in only gets ready, it is no inward flick.
        out = [turn(1.)]*15 + [turn(k) for k in (.7, .4, 0.)] + [turn(0.)]*10
        self.assertEqual(self.media(out + flicks(2)[9:])[0], ["forward"])

    def test_returning_to_the_pointer_after_flicks(self):
        # The turn back to the palm after flicking out is no inward flick.
        out = flicks(2) + [turn(k) for k in (.3, .6, 1.)] + [palm(x=.5+i*.01) for i in range(20)]
        self.assertEqual(self.media(out)[0], ["forward"])

    def test_pointer_palm_and_waves_never_seek(self):
        for make in (palm, back, hand):
            for sign in (-1, 1):
                out = [make(x=.5+sign*.4*abs(((i % 16)-8)/8)) for i in range(60)]
                self.assertFalse(self.media(out)[0])
        # One flick ending on the palm: soon the palm moves the pointer again.
        out = [turn(k) for k in [0.]*6 + [.25, .5, .75, 1.]]
        media, seq = self.media(out + [palm(x=.5+i*.01) for i in range(40)])
        self.assertFalse(media)
        self.assertTrue(any(any(a.delta) for a in seq[-15:]))

    def test_flicks_right_after_a_thumb(self):
        # A real shaken thumb fist is in test_recorded; here the hand opens
        # after a thumb push and flicks.
        out = jabs(1, 1)[:-30] + flicks(2)
        self.assertEqual(self.media(out)[0], ["forward"])

    def test_blurred_mid_turn(self):
        # Mid-turn the fingers blur: read as a fist, a sideways thumb or lost.
        for how in ("fist", "thumb", "drop"):
            for inward in (False, True):
                out = []
                for p in flicks(2, inward=inward):
                    if -.35 < p.facing < .35:
                        p = (None if how == "drop" else
                             replace(p, extended=0, closed=True, move=False,
                                     fist=how == "fist", side=how == "thumb"))
                    out.append(p)
                with self.subTest(how=how, inward=inward):
                    self.assertEqual(self.media(out)[0], ["backward" if inward else "forward"])

    def test_two_thumb_pushes(self):
        for sign in (-1, 1):
            a = thumb(sign)
            self.assertEqual(a.side, sign)
            self.assertFalse(a.fist or a.thumb_up)
            media, seq = self.media(jabs(sign, 2))
            self.assertEqual(media, ["next" if sign > 0 else "previous"])
            self.assertFalse(any(a.click or a.right or a.pause or any(a.delta) for a in seq))
            # Holding on after the skip, or pushing again at once, is ignored.
            self.assertEqual(self.media(jabs(sign, 3))[0], media)

    def test_one_push_or_small_wiggle_does_nothing(self):
        for poses in (jabs(1, 1), jabs(-1, 1), jabs(1, 3, reach=.012), [thumb(1)]*60):
            self.assertFalse(self.media(poses)[0])

    def test_two_thumb_flicks(self):
        for sign in (-1, 1):
            out = [thumb(sign)]*6 + [thumb(sign, fold=True)]*4 + [thumb(sign)]*6
            out += [thumb(sign, fold=True)]*4 + [thumb(sign)]*30
            self.assertEqual(self.media(out)[0], ["next" if sign > 0 else "previous"])

    def test_short_dropout_between_pushes(self):
        seq = jabs(1, 1)[:-30] + [None]*6 + jabs(1, 1)[8:]
        self.assertEqual(self.media(seq)[0], ["next"])

    def test_tilted_and_small_pushes(self):
        for sign in (-1, 1):
            pts = landmarks("fist", flip=sign > 0)
            pts[3:5] = [(.5+sign*.10, .58, -.01), (.5+sign*.14, .55, -.02)]  # ~35 deg up
            tilted = classify(pts, hand="Right")
            self.assertEqual(tilted.side, sign)
            self.assertEqual(self.media(jabs(sign, 2, reach=.032))[0],
                             ["next" if sign > 0 else "previous"])

    def test_unrelated_or_late_pulses(self):
        gaps = ([hand("fist")]*5, [None]*12, [hand()]*6, [hand("victory")]*40, [thumb(1)]*50)
        for gap, end in zip(gaps, (-1, 1, 1, 1, 1)):
            seq = jabs(1, 1)[:-30] + gap + jabs(end, 1)[8:]
            self.assertFalse(self.media(seq)[0])


class Guards(unittest.TestCase):
    def test_body(self):
        a,b=landmarks(x=.25),landmarks(x=.75)
        person=[SimpleNamespace(x=0.,y=0.,visibility=.9,presence=.9) for _ in range(33)]
        person[15].x,person[15].y=a[0][:2]
        person[16].x,person[16].y=b[0][:2]
        self.assertTrue(same_person([b,a],[person],4/3))
        for bodies in ([],[person,person]):
            self.assertFalse(same_person([a,b],bodies,4/3))
        person[16].x=.5
        self.assertFalse(same_person([a,b],[person],4/3))
        person[16].x=.75
        person[16].visibility=.1
        self.assertFalse(same_person([a,b],[person],4/3))

    def test_continuity_and_block(self):
        a,b=landmarks(x=.25),landmarks(x=.75)
        r=Range(0,Path('/nonexistent'))
        self.assertEqual(r.choose([a],False,4/3,1)[0],a)
        self.assertEqual(r.choose([b,a],True,4/3,1.05)[0],a)
        self.assertEqual(r.choose([a,b],False,4/3,1.1)[1],"crowd")
        self.assertEqual(r.choose([a],False,4/3,1.3)[1],"crowd")
        self.assertEqual(r.choose([a],False,4/3,1.65)[0],a)
        self.assertEqual(r.choose([a,b,a],True,4/3,1.7)[1],"crowd")

    def test_range_and_calibration(self):
        with TemporaryDirectory() as temp:
            r=Range(0,Path(temp))
            self.assertEqual(r.limit,85)
            a=landmarks()
            far=[(.5+(x-.5)*.5,.5+(y-.5)*.5,z*.5) for x,y,z in a]
            for i in range(10):
                self.assertEqual(r.choose([a],False,4/3,i/30)[0],a)
            self.assertTrue(r.calibrate())
            self.assertEqual(r.choose([far],False,4/3,.34)[1],"far")
            r.limit=155
            r.save()
            r=Range(0,Path(temp))
            self.assertEqual(r.limit,155)
            self.assertEqual(r.choose([far],False,4/3,.45)[0],far)
            self.assertAlmostEqual(r.distance,140)

    def test_inhibit_during_drag(self):
        for reason in ("crowd","far","manual"):
            c=Controller(FakeMouse())
            c.switch(True)
            for i in range(12):
                c.feed(hand("grip",x=.4+i*.005),i/30,True)
            self.assertTrue(c.pointer.held)
            c.inhibit(reason)
            self.assertFalse(c.pointer.held or c.finish_motion())
            self.assertTrue(c.live)
            self.assertEqual(c.status(.5),reason)
            self.assertFalse(c.feed(hand("grip"),.52).held)

    def test_mouse_priority(self):
        m=MouseActivity.__new__(MouseActivity)
        m.virtual={4}
        m.buttons=set()
        m.until=0
        m.observe(4,17,0,1)
        self.assertEqual(m.until,0)
        m.observe(8,17,0,1)
        self.assertEqual(m.until,2.25)
        m.observe(8,15,1,2)
        self.assertTrue(m.buttons)
        m.observe(8,16,1,6)
        self.assertFalse(m.buttons)
        self.assertEqual(m.until,7.25)


class Routing(unittest.TestCase):
    def setUp(self):
        self.name="org.mpris.MediaPlayer2.chromium.instance2"
        self.p=dict(PlaybackStatus="Playing",CanControl=True,CanSeek=True,
                    CanGoNext=True,CanGoPrevious=True,Metadata={"xesam:title":"Sample"})
        self.active="Sample - YouTube - Google Chrome"

    def test_actions(self):
        for cmd,method,arg in (("forward","Seek",5000000),("backward","Seek",-5000000),
                               ("next","Next",None),("previous","Previous",None)):
            self.assertEqual(plan([(self.name,self.p)],cmd,self.active),(self.name,method,arg))
        self.p["CanGoNext"]=False
        self.assertEqual(plan([(self.name,self.p)],"next",self.active)[2],"shift+n")
        self.assertIsNone(plan([(self.name,self.p)],"next","Other - YouTube"))

    def test_unsupported_or_ambiguous(self):
        player=(self.name,self.p)
        self.assertIsNone(plan([player,player],"forward",self.active))
        self.assertIsNone(plan([player],"forward",""))
        self.assertIsNone(plan([player],"forward","Sample - YouTube Music"))
        self.p["Metadata"]={"xesam:url":"file:///test.mp4"}
        self.assertEqual(plan([player],"forward","")[1],"Seek")
        self.p["PlaybackStatus"]="Paused"
        self.assertIsNone(plan([player],"previous",""))
