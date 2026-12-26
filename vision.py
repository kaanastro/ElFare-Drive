"""Camera and MediaPipe worker. Only the most recent result is retained.

The camera is the computer's own (a V4L2 index) or the phone (phone.PhoneLink).
"""
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from queue import SimpleQueue, Empty
from framerate import FramePriority
from guard import same_person

MODEL = Path(__file__).resolve().parent / "model/hand_landmarker.task"


@dataclass
class Frame:
    at: float
    rgb: object
    points: tuple
    fps: float
    others: tuple = ()
    together: bool = False
    labels: tuple = ()             # ("Left"|"Right", score) for (points, *others)
    wrists: tuple = ()             # (x, y) hand positions from the body model


def landmarker():
    from mediapipe.tasks.python import vision, BaseOptions
    options = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL), delegate=BaseOptions.Delegate.CPU),
        running_mode=vision.RunningMode.VIDEO, num_hands=3,
        min_hand_detection_confidence=.60, min_hand_presence_confidence=.60,
        min_tracking_confidence=.55)
    return vision.HandLandmarker.create_from_options(options)


def body_model():
    from mediapipe.tasks.python import vision, BaseOptions
    options = vision.PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL.with_name("pose_landmarker_lite.task"))),
        running_mode=vision.RunningMode.IMAGE, num_poses=2)
    return vision.PoseLandmarker.create_from_options(options)


class CameraError(RuntimeError):
    """A camera problem the user can fix; its text is shown as it is."""


# Body landmarks of each hand: wrist, pinky and index knuckles.
HAND_MARKS = ((15, 17, 19), (16, 18, 20))
SEEN = .5


def pose_wrists(people):
    """Up to two (x, y) hand positions of the nearest person: the mean of the
    wrist, pinky and index points that the body model is sure of."""
    def shoulders(person):
        a, b = person[11], person[12]
        return ((a.x-b.x)**2 + (a.y-b.y)**2) ** .5

    people = [p for p in people if len(p) >= 21]
    if not people:
        return ()
    person = max(people, key=shoulders)
    found = []
    for marks in HAND_MARKS:
        sure = [person[i] for i in marks if person[i].visibility >= SEEN]
        if sure:
            found.append((sum(m.x for m in sure)/len(sure), sum(m.y for m in sure)/len(sure)))
    return tuple(found)


class PhoneSource:
    """The phone camera, read like cv2.VideoCapture: only frames not seen before."""

    def __init__(self, link, timeout=2., stop=None):
        self.link, self.timeout, self.stop, self.seq = link, timeout, stop, 0

    def read(self):
        if self.stop is None:
            frame = self.link.wait(self.seq, self.timeout)
        else:
            # Short waits, so switching cameras does not hang on a silent phone.
            end, frame = monotonic() + self.timeout, None
            while frame is None and not self.stop.is_set() and monotonic() < end:
                frame = self.link.wait(self.seq, .1)
        if frame is None:
            return False, None
        image, _, self.seq = frame
        return True, image

    def release(self):
        pass


def hands_in_frame(model, rgb, ms, bodies=None, wrists=None):
    import mediapipe as mp
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    result = model.detect_for_video(image, ms)
    hands = tuple(tuple((lm.x, lm.y, lm.z) for lm in hand) for hand in result.hand_landmarks)
    # Tested on the real camera: with this already mirrored frame MediaPipe
    # names the opposite hand. Swap so "Right" is the user's right hand.
    swap = {"Left": "Right", "Right": "Left"}
    labels = tuple((swap.get(c[0].category_name, ""), c[0].score) if c else ("", 0.)
                   for c in result.handedness)
    labels = (labels + (("", 0.),)*len(hands))[:len(hands)]
    together = False
    if len(hands) == 2 and bodies is not None:
        h, w = rgb.shape[:2]
        together = same_person(hands, bodies.detect(image).pose_landmarks, w/h)
    # An object held as a wheel can hide a hand from the hand model.
    found = pose_wrists(wrists.detect(image).pose_landmarks) if wrists is not None and len(hands) < 2 else ()
    return hands, together, labels, found


def detect(model, rgb, ms):
    hands, _, _, _ = hands_in_frame(model, rgb, ms)
    return hands[0] if hands else ()


def camera(index):
    import cv2
    cap = cv2.VideoCapture(index, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap.release()
        raise CameraError("Kamera açılamadı. Kamerayı kullanan diğer uygulamaları kapatıp tekrar dene.")
    try:
        configure_camera(cap, cv2)
    except Exception:
        cap.release()
        raise
    return cap


def configure_camera(cap, cv):
    """Request 60, including cameras that need MJPEG for USB bandwidth."""
    native = int(cap.get(cv.CAP_PROP_FOURCC))
    mjpg = cv.VideoWriter_fourcc(*"MJPG")

    def request(codec, width, height):
        if codec and codec != int(cap.get(cv.CAP_PROP_FOURCC)):
            cap.set(cv.CAP_PROP_FOURCC, codec)
        cap.set(cv.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv.CAP_PROP_FPS, 60)
        return cap.get(cv.CAP_PROP_FPS)

    best, rate = None, -1
    for w, h in ((640, 480), (640, 360), (1280, 720)):
        for codec in dict.fromkeys((native, mjpg)):
            mode = codec, w, h
            actual = request(*mode)
            if actual > rate:
                best, rate = mode, actual
            if rate >= 59:
                break
        if rate >= 59:
            break
    if mode != best:
        request(*best)
    if rate <= 0:
        cap.set(cv.CAP_PROP_FPS, 30)
    # Allow the driver to fill the next buffer during inference.
    cap.set(cv.CAP_PROP_BUFFERSIZE, 2)


class Stream(Thread):
    def __init__(self, source):
        super().__init__(daemon=True)
        self.source = source           # V4L2 index or phone.PhoneLink
        self.fixed_fps = True
        self.can_adjust = False
        self.ignore_until = 0.
        # The body model tells one person's two hands from two people's. The
        # game mode always shows two hands and skips it to keep the frame rate.
        self.check_people = True
        # With foot pedals the hands may hold an object: ask the body model
        # where a hidden hand is.
        self.need_wrists = False
        self.stop = Event()
        self._frames = SimpleQueue()
        self.error = None

    def read(self):
        try:
            return self._frames.get_nowait()
        except Empty:
            return None

    def run(self):
        import traceback
        try:
            import cv2
            cv2.setNumThreads(1)
            with landmarker() as model, body_model() as bodies:
                if self.stop.is_set():
                    return
                local = isinstance(self.source, int)
                cap = camera(self.source) if local else PhoneSource(self.source, stop=self.stop)
                priority = FramePriority(self.source) if local else None
                lost = ("Kameradan görüntü alınamadı. Kamerayı kontrol et." if local else
                        "Telefon kamerasından görüntü gelmiyor. Telefonda ElFare Kamera açık mı, "
                        "aynı Wi-Fi'de mi?")
                try:
                    last_ms = -1
                    times = deque(maxlen=30)
                    while not self.stop.is_set():
                        if priority:
                            priority.set_fixed(self.fixed_fps)
                            self.can_adjust = priority.device is not None
                        ok, bgr = cap.read()
                        at = monotonic()
                        if self.stop.is_set():
                            break
                        if not ok or bgr is None:
                            raise CameraError(lost)
                        rgb = cv2.cvtColor(cv2.flip(bgr, 1), cv2.COLOR_BGR2RGB)
                        last_ms = max(last_ms+1, int(at*1000))
                        hands, together, labels, wrists = ((), False, (), ()) if at < self.ignore_until else (
                            hands_in_frame(model, rgb, last_ms, bodies if self.check_people else None,
                                           bodies if self.need_wrists else None))
                        points = hands[0] if hands else ()
                        times.append(at)
                        fps = (len(times)-1) / (at-times[0]) if len(times) > 1 else 0.
                        self.read()
                        self._frames.put(Frame(at, rgb, points, fps, hands[1:], together, labels, wrists))
                finally:
                    if priority:
                        priority.close()
                    cap.release()
        except Exception as e:
            traceback.print_exc()
            self.error = str(e) if isinstance(e, CameraError) else (
                "El modeli başlatılamadı. Kurulumu ve model dosyasını kontrol et.")
