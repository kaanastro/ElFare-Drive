"""ElFare: deterministic gesture recognition. All durations are in seconds."""
from collections import deque
from dataclasses import dataclass
from video_gestures import VideoGestures
from math import atan2, degrees, dist, exp, hypot, isfinite, sqrt

# Signed palm orientation: +1 palm faces the camera, -1 back of the hand,
# around 0 the hand is seen edge-on. Only a palm facing the camera moves the
# pointer.
PALM = .25
# Left click: on the open hand only the index tip dips toward the camera and
# comes back up, like pressing a mouse button.
TAP_DEPTH = .22      # the tip reaches this share less far along the hand
TAP_TIME = .70       # and is back up within this long


@dataclass(frozen=True)
class Pose:
    palm: tuple[float, float]       # relative to mirrored frame
    move: bool                     # open palm
    grip: bool                     # thumb and index touching
    point: bool                    # only index extended
    size: float
    near: bool                     # wider threshold to keep an existing pinch
    scroll: bool
    thumb_up: bool
    fist: bool
    side: int = 0
    facing: float = 1.
    extended: int = 0              # straight fingers, thumb excluded
    thumb_x: float = 0.            # thumb tip, same units as size
    closed: bool = False           # four fingers folded
    lean: int = 0                  # extended thumb leans right (+1) or left (-1)
    tilt: float = 0.               # degrees the fingers lean left (+) or right (-)
    index: float = 0.              # index tip reach along the hand, in palm lengths
    middle: float = 0.             # the same for the middle finger
    others: bool = False           # middle, ring and little finger straight


class Handedness:
    """A tracked hand never changes side, MediaPipe's per-frame label may."""
    def __init__(self, memory=1.):
        self.memory = memory
        self.score, self.last = 0., -10.

    def update(self, label, score, t):
        if label not in ("Left", "Right"):
            return None
        value = score if label == "Right" else -score
        if t-self.last > .35:
            self.score = value
        else:
            self.score += (value-self.score) * (1-exp(-(t-self.last)/self.memory))
        self.last = t
        return "Right" if self.score >= 0 else "Left"


def _sub(a, b):
    return tuple(x-y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _cos(a, b):
    return _dot(a, b) / max(1e-8, sqrt(_dot(a, a)*_dot(b, b)))


def classify(points, aspect=4/3, hand=None):
    """21 normalized (x,y,z) image landmarks of a mirrored (selfie) frame.

    Depth has the same scale as x. hand is MediaPipe's "Left"/"Right" label;
    without it the palm side cannot be told from the back of the hand.
    """
    if len(points) != 21 or not all(isfinite(c) for xyz in points for c in xyz):
        return None
    p = [(x*aspect, y, z*aspect) for x, y, z in points]
    axis = _sub(p[9], p[0])
    across = _sub(p[5], p[17])
    size = dist(p[0], p[9])
    width = dist(p[5], p[17])
    if size < .035 or width < .022 or dist(p[0][:2], p[9][:2]) < .42*size:
        return None
    palm = tuple(sum(points[i][j] for i in (0, 5, 9, 13, 17))/5 for j in (0, 1))
    if not all(0 < c < 1 for c in palm):
        return None
    # In a mirrored frame a right palm puts the index knuckle left of the
    # little finger knuckle. The back of the hand and the other hand flip it.
    a, b = _sub(p[5], p[0])[:2], _sub(p[17], p[0])[:2]
    turn = (a[0]*b[1]-a[1]*b[0]) / max(1e-8, hypot(*a)*hypot(*b))
    facing = turn if hand == "Right" else -turn if hand == "Left" else abs(turn)
    extended = sum(dist(p[i], p[0]) > 1.42*size for i in (8, 12, 16, 20))
    # Wrist to middle knuckle, against the image's vertical.
    tilt = degrees(atan2(p[0][0]-p[9][0], p[0][1]-p[9][1]))
    # Edge-on palms and cropped wrists produce unreliable flexion estimates.
    # Keep the hand for the "go away" flick, but allow no pointer gesture.
    if dist(p[5][:2], p[17][:2]) < .38*width:
        return Pose(palm, False, False, False, size, False, False, False, False,
                    0, facing, extended, p[4][0], False, 0, tilt)

    def finger(i):
        reach = _dot(_sub(p[i+3], p[i]), axis) / (size*size)
        cosine = _cos(_sub(p[i+1], p[i]), _sub(p[i+3], p[i+1]))
        return reach, cosine

    index, middle, ring, little = (finger(i) for i in (5, 9, 13, 17))
    def up(f, length=.50):
        return f[0] > length and f[1] > .62
    def down(f):
        return f[0] < .31 or f[1] < .29

    thumb = _dot(_sub(p[4], p[5]), across) / (width*width)
    spread = up(middle) and up(ring, .43) and up(little, .30)
    folded = down(middle) and down(ring) and down(little)
    straight = up(index, .63)
    # Palm-relative distances work on both hands. Depth is noisier than x/y.
    def gap(tip):
        dx, dy, dz = _sub(p[4], p[tip])
        return hypot(dx, dy, .55*dz) / size

    index_gap, middle_gap = gap(8), gap(12)
    # A fist also puts tips near the thumb. Require a free finger for drag,
    # and a distinctly separate index for click. Reject three-tip contact.
    free = not folded and any(up(f, .31) for f in (middle, ring, little))
    near = free and index_gap < .39
    grip = free and index_gap <= .235 and middle_gap > .32
    point = folded and up(index) and index_gap > .45
    scroll = spread and straight and thumb < -.12 and not near
    closed = down(index) and folded
    thumb_up = (closed and thumb > .30 and p[2][1]-p[4][1] > .37*size
                and p[5][1]-p[4][1] > .24*size and p[3][1] > p[4][1])
    dx, dy, _ = _sub(p[4], p[2])
    # Recorded sideways thumbs tilt up to ~55 degrees and point partly at the
    # camera. Only a steeper thumb is the right-click thumbs-up.
    extended_thumb = (closed and dist(p[4][:2], p[9][:2]) > .58*size
                      and _cos(_sub(p[3], p[2]), _sub(p[4], p[3])) > .35)
    sideways = extended_thumb and abs(dx) > .28*size and abs(dx) > .62*abs(dy)
    side = (1 if dx > 0 else -1) if sideways else 0
    lean = (1 if dx > 0 else -1) if extended_thumb and abs(dx) > .12*size else 0
    thumb_up = thumb_up and not side
    fist = closed and thumb < .12 and not side
    palm_side = facing > PALM
    grip = grip and facing > 0
    move = spread and straight and thumb > .13 and not near and palm_side
    return Pose(palm, move, grip, point, size,
                near, scroll, thumb_up, fist, side, facing, extended, p[4][0], closed, lean,
                tilt, index[0], middle[0], spread)


@dataclass(frozen=True)
class Action:
    name: str
    delta: tuple[float, float] = (0., 0.)  # fraction of screen
    held: bool = False
    click: bool = False
    right: bool = False
    wheel: int = 0                # positive scrolls down
    pause: bool = False
    progress: float = 0.
    media: str = ""


class Gestures:
    """Relative control permits lifting/repositioning the hand without a jump."""
    def __init__(self):
        self.video = VideoGestures()
        self.last_seen = self.since = self.last_grip = -10.
        self.previous = None
        self.held = False
        self.candidate = ""
        self.rest_until = -1.
        self.center = self.scroll_y = None
        self.latched = ""
        self.unlatch_at = None
        self.reach = deque()      # (t, index, middle) of the open hand
        self.tap = None           # (t, index reach before, palm) while pressed

    def _still(self, p, t, kind, duration):
        # One event per hold. A brief wobble or dropped frame cannot re-fire it.
        if self.latched == kind:
            return Action(kind + "_done")
        if dist(p.palm, self.center) > max(.026, p.size*.22):
            self.center, self.since = p.palm, t
        progress = (t-self.since)/duration
        if progress < 1:
            return Action("ready_"+kind, progress=progress)
        self.latched = kind
        self.rest_until = t+.18
        return Action(kind, click=kind=="click", right=kind=="right", pause=kind=="pause")

    def _tap(self, p, t, allowed):
        """Click when the index dips and comes back up on a still open hand.

        Only the index: a hand tipped toward the camera shortens every finger,
        a bent middle finger does not count. The click comes as the finger
        rises, so a pinch that starts the same way never clicks.
        """
        if not (allowed and p.others and p.facing > PALM and not p.near):
            self.reach.clear()
            self.tap = None
            return None
        self.reach.append((t, p.index, p.middle))
        while t-self.reach[0][0] > .5:
            self.reach.popleft()
        if self.tap is None:
            index = max(r[1] for r in self.reach)
            middle = max(r[2] for r in self.reach)
            if (index >= .6 and p.index <= index*(1-TAP_DEPTH)
                    and p.middle >= middle*(1-TAP_DEPTH/2)):
                self.tap = t, index, p.palm
                return Action("ready_tap", progress=.5)
            return None
        start, index, palm = self.tap
        if t-start > TAP_TIME or dist(p.palm, palm) > .25*p.size:
            # Held down or moved: no click. Measure again from here.
            self.reach.clear()
            self.tap = None
            return None
        if p.index >= index*(1-TAP_DEPTH/2):
            # No rest after it: a quick second tap is a double click.
            self.tap = None
            return Action("click", click=True)
        return Action("ready_tap", progress=.5+.5*(t-start)/TAP_TIME)

    def _scroll(self, p, t):
        if t-self.since < .12:
            return Action("ready_scroll")
        # Only the vertical displacement matters. Never scroll at rest, even
        # if a previous frame crossed several notches or moved horizontally.
        y = p.palm[1]
        if self.scroll_y is None:
            self.scroll_y = y
        ticks = int((y-self.scroll_y)/.040)
        self.scroll_y += ticks*.040
        return Action("scroll", wheel=max(-2, min(2, ticks)))

    def _motion(self, point, dt, speed):
        if self.previous is None:
            self.previous = point
            return (0., 0.)
        dx, dy = _sub(point, self.previous)
        length = hypot(dx, dy)
        # A soft dead zone stops tremor. Higher speeds reduce smoothing.
        if length <= .0025:
            return (0., 0.)
        k = min(1., (length-.0025) / .033)
        alpha = (1-exp(-dt/(.080-.063*k))) * (1-.0025/length)
        dx, dy = dx*alpha, dy*alpha
        self.previous = self.previous[0]+dx, self.previous[1]+dy
        gain = speed * (.55+.65*k)
        return dx*2.55*gain, dy*2.8*gain

    def step(self, p, t, speed=1., paused=False, click_delay=.22):
        dt = max(.001, t-self.last_seen)
        if dt > .19 or (p and self.previous and dist(p.palm, self.previous) > .21):
            # A fast shake may jump; media gestures track their own gaps.
            latch, video = self.latched, self.video
            self.__init__()
            self.latched, self.video = latch, video
        if p is None:
            self.previous = None
            self.candidate = ""
            self.unlatch_at = None
            self.reach.clear()
            self.tap = None
            if t-self.last_grip >= .10:
                self.held = False
            return Action("missing", held=self.held)
        self.last_seen = t
        media = "" if paused or self.held else self.video.update(p, t)
        if media:
            kind = "video"
        elif p.fist:
            kind = "pause"
        elif paused:
            kind = "rest"
        elif p.grip or (self.held and p.near):
            kind = "grip"
        elif p.point:
            kind = "click"
        elif p.thumb_up:
            kind = "right"
        elif p.scroll:
            kind = "scroll"
        else:
            kind = "move" if p.move else "rest"
        # Ambiguous frames must never re-arm a left click.
        if kind == self.latched or (self.latched == "click" and kind == "rest"):
            self.unlatch_at = None
        elif self.latched:
            if self.unlatch_at is None:
                self.unlatch_at = t
            elif t-self.unlatch_at >= .16:
                self.latched, self.unlatch_at = "", None
        if kind != self.candidate:
            self.previous = self.scroll_y = None
            self.center = p.palm
            self.since, self.candidate = t, kind

        if kind == "grip":
            self.last_grip = t
            if t-self.since >= .12 and t >= self.rest_until:
                self.held = True
            if self.held:
                return Action("drag", self._motion(p.palm, dt, speed), held=True)
            return Action("ready_drag", progress=min(1., (t-self.since)/.12))
        if self.held:
            if t-self.last_grip < .09:
                return Action("drag", held=True)
            self.held = False
            self.rest_until = t+.10
            if kind == "click":
                self.latched = kind
            return Action("release")

        if kind == "video":
            if media in ("next", "previous", "forward", "backward"):
                return Action(media, media=media)
            return Action(media)
        if paused or kind in ("right", "scroll", "pause"):
            if kind == "pause":
                return self._still(p, t, "pause", 1.)
            if paused:
                return Action("paused")
            if kind == "right":
                return self._still(p, t, "right", .40)
            return self._scroll(p, t)
        tap = self._tap(p, t, kind in ("move", "rest") and t >= self.rest_until)
        if tap:
            return tap
        if t < self.rest_until:
            return Action("rest")
        if kind == "click":
            return self._still(p, t, kind, click_delay)
        if p.move and t-self.since >= .065:
            return Action("move", self._motion(p.palm, dt, speed))
        return Action("rest")
