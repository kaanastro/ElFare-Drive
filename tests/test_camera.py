"""Mode negotiation, wrists from the body model and the phone as a camera,
without a real capture device, OpenCV or MediaPipe."""
from types import SimpleNamespace
import unittest

from vision import PhoneSource, configure_camera, pose_wrists


class Camera:
    CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT, CAP_PROP_FPS = 3, 4, 5
    CAP_PROP_FOURCC, CAP_PROP_BUFFERSIZE = 6, 38

    def __init__(self, modes):
        self.values = {6: 1}
        self.modes = modes

    def VideoWriter_fourcc(self, *name):
        assert ''.join(name) == 'MJPG'
        return 2

    def set(self, key, value):
        if key == self.CAP_PROP_FPS:
            mode = self.values[6], self.values[3], self.values[4]
            value = min(value, self.modes.get(mode, 30))
        self.values[key] = value

    def get(self, key):
        return self.values[key]


class Modes(unittest.TestCase):
    def test_native_60(self):
        cap = Camera({(1, 640, 480): 60})
        configure_camera(cap, cap)
        self.assertEqual(cap.get(5), 60)
        self.assertEqual(cap.get(6), 1)

    def test_mjpeg_at_59_94(self):
        cap = Camera({(2, 1280, 720): 59.94})
        configure_camera(cap, cap)
        self.assertEqual(cap.get(5), 59.94)
        self.assertEqual(cap.get(6), 2)
        self.assertEqual(cap.get(4), 720)

    def test_prefer_native_when_rates_tie(self):
        cap = Camera({})
        configure_camera(cap, cap)
        self.assertEqual((cap.get(6), cap.get(3), cap.get(4), cap.get(5)), (1, 640, 480, 30))

    def test_best_available_rate(self):
        cap = Camera({(2, 640, 480): 50})
        configure_camera(cap, cap)
        self.assertEqual(cap.get(5), 50)
        self.assertEqual(cap.get(6), 2)


def body(points):
    """33 body landmarks; points maps an index to (x, y, visibility)."""
    marks = [SimpleNamespace(x=.5, y=.5, z=0., visibility=0.) for _ in range(33)]
    for i, (x, y, seen) in points.items():
        marks[i] = SimpleNamespace(x=x, y=y, z=0., visibility=seen)
    return marks


SHOULDERS = {11: (.4, .3, 1.), 12: (.6, .3, 1.)}


class Wrists(unittest.TestCase):
    def test_pose_wrists(self):
        person = body({**SHOULDERS, 15: (.30, .60, .9), 17: (.28, .64, .9), 19: (.32, .66, .9),
                       16: (.70, .60, .9), 18: (.72, .64, .2), 20: (.68, .66, .9)})
        left, right = sorted(pose_wrists([person]))
        self.assertAlmostEqual(left[0], .30)
        self.assertAlmostEqual(left[1], .6333, places=3)
        # The pinky is unsure: wrist and index only.
        self.assertAlmostEqual(right[0], .69)
        self.assertAlmostEqual(right[1], .63)

    def test_a_low_visibility_side_is_dropped(self):
        person = body({**SHOULDERS, 15: (.30, .60, .9), 17: (.28, .64, .9), 19: (.32, .66, .9),
                       16: (.70, .60, .1), 18: (.72, .64, .1), 20: (.68, .66, .1)})
        self.assertEqual(len(pose_wrists([person])), 1)
        self.assertEqual(pose_wrists([]), ())

    def test_the_nearest_person_drives(self):
        far = body({11: (.45, .2, 1.), 12: (.5, .2, 1.), 15: (.1, .5, 1.), 16: (.2, .5, 1.)})
        near = body({11: (.3, .3, 1.), 12: (.7, .3, 1.), 15: (.35, .7, 1.), 16: (.65, .7, 1.)})
        self.assertEqual(sorted(pose_wrists([far, near])), [(.35, .7), (.65, .7)])


class FakeLink:
    def __init__(self, frames):
        self.frames, self.asked = list(frames), []

    def wait(self, after, timeout):
        self.asked.append(after)
        frame = self.frames.pop(0)
        return frame if frame and frame[2] > after else None


class Phone(unittest.TestCase):
    def test_phone_source_reads_new_frames_only(self):
        first, second = object(), object()
        link = FakeLink([(first, 1., 1), (first, 1., 1), (second, 2., 2)])
        source = PhoneSource(link)
        self.assertEqual(source.read(), (True, first))
        self.assertEqual(source.read(), (False, None))
        self.assertEqual(source.read(), (True, second))
        self.assertEqual(link.asked, [0, 1, 1])
        source.release()

    def test_phone_source_stops_waiting_when_the_stream_stops(self):
        import threading
        import time

        class Silent:
            def wait(self, after, timeout):
                time.sleep(timeout)

        stop = threading.Event()
        threading.Timer(.15, stop.set).start()
        start = time.monotonic()
        self.assertEqual(PhoneSource(Silent(), timeout=5., stop=stop).read(), (False, None))
        self.assertLess(time.monotonic() - start, .5)
