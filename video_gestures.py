"""Directional media gestures. All timings refer to capture timestamps.

Seek ("go away" flick): the open hand turns between its back and its palm,
twice: turn, turn back, turn again. The way the fingertips swing in the turns
that count says the direction: right is 5 seconds forward, left backward.
So the right hand seeks forward turning outward (photos: back of the hand,
fingers leaning left, to the palm, fingers up) and backward turning inward;
the left hand the other way round.
Skip: a fist with the thumb pointing sideways, pushed (or the thumb flicked)
twice that way. Next (right) or previous (left) video, once per thumb.
"""
from collections import deque

PALM = .25            # same as gestures.PALM: palm faces the camera

STROKE_GAP = 1.6      # both pushes within this many seconds
THUMB_REACH = .20     # thumb push, in hand lengths
FLICK_TURN = 30.      # degrees the hand turns in one flick (photos: ~65)
FLICK_FACE = .30      # ... showing this much more of its palm or its back
FLICK_SPAN = .60      # a turn takes at most this long
FLICK_LEAN = 20.      # back to the camera, fingers leaning this far: ready
FLICK_HOLD = .60      # the gesture stays on this long after a turn
AT_POSE = 10.         # degrees from where a turn started or ended
OPEN_PALM = .20       # facing: the palm side of a flick
PAUSE_SLACK = .08     # seconds: a longer bounce than pause means a return
HOLD = .40            # the pose may blur out of shape this long between pushes
MISREAD = .12         # a different pose this short is a misread frame
LOST = .30            # tracking may drop out this long during a gesture


class Pushes:
    """Counts pushes along one direction: a rise of `reach`, then a pull back."""
    def __init__(self, direction, pos, t, first=False):
        self.dir = direction
        self.seen = t
        self.odd = None
        self.done = False
        self.high = pos
        self.strokes = [t] if first else []
        # Unless the first push was already seen, it may start right away.
        self.armed = not first
        self.window = deque([(t, pos)]) if self.armed else deque()

    def misread(self, odd, t):
        """True to skip this frame, None to give up, False to use it."""
        if not odd:
            self.odd = None
            return False
        if self.odd is None:
            self.odd = t
        return True if t-self.odd <= MISREAD else None

    def push(self, pos, reach, t, count=True):
        """pos grows in the gesture's direction. True on the second push.

        Pushes made while count is false (cooldown) are not remembered.
        """
        if not self.armed:
            self.high = max(self.high, pos)
            if self.high-pos >= .45*reach:
                self.armed = True
                self.window = deque([(t, pos)])
            return False
        self.window.append((t, pos))
        while t-self.window[0][0] > .6:
            self.window.popleft()
        if pos-min(p for _, p in self.window) < reach:
            return False
        self.armed, self.high = False, pos
        self.window.clear()
        if not count:
            return False
        self.strokes = [s for s in self.strokes if t-s <= STROKE_GAP] + [t]
        if len(self.strokes) < 2:
            return False
        self.strokes = []
        return True


class Flicks:
    """Turns of the open hand between its back and its palm.

    Only the wrist and the knuckles are measured, which a turning hand keeps
    sharp while its fingers blur. A turn swings the fingertips right (+1,
    their angle falls) or left (-1) and shows more of the palm or the back.
    Flicking twice is turn, turn back, turn again, so the directions always
    alternate. Recorded: the hand pauses at the pose it flicks from (0.3 s)
    and bounces back from the pose it flicks to (0.1 s). That tells the
    flicks from the returns, however fast the hand turns.
    """
    def __init__(self):
        self.frames = deque()   # (t, tilt, facing, open) of the last 2 s
        self.turns = []         # (time, direction, palm shown, pause before)
        self.turned = -10.
        self.block = 0          # the last turn's direction, until it reverses
        self.far = 0.           # the furthest angle that turn reached

    def feed(self, tilt, facing, open_hand, t):
        """The direction of the turn completed on this frame, or 0."""
        self.frames.append((t, tilt, facing, open_hand))
        while t-self.frames[0][0] > 2.:
            self.frames.popleft()
        if self.block:
            self.far = (min if self.block > 0 else max)(self.far, tilt)
            if abs(tilt-self.far) >= FLICK_TURN/2:
                self.block = 0
        recent = [f for f in self.frames if f[0] >= max(self.turned, t-FLICK_SPAN)]
        if not any(f[3] for f in recent):
            return 0
        for d in (1, -1):
            if d == self.block:
                continue
            start = max(recent, key=lambda f: d*f[1])
            # Turned over: the palm shows at one end (recorded: never while
            # the back of the hand rocks to and fro).
            if (d*(start[1]-tilt) >= FLICK_TURN and abs(facing-start[2]) >= FLICK_FACE
                    and max(facing, start[2]) >= 0):
                return self._turn(d, facing > start[2], tilt, t)
        return 0

    def _turn(self, d, palm, tilt, t):
        # How long the hand stayed at the pose this turn set off from.
        since = [f for f in self.frames if f[0] >= self.turned]
        peak = max(d*f[1] for f in since)
        at = [f[0] for f in since if peak-d*f[1] <= AT_POSE]
        self.turns = [x for x in self.turns if t-x[0] <= STROKE_GAP]
        self.turns.append((t, d, palm, at[-1]-at[0]))
        self.turned, self.block, self.far = t, d, tilt
        return d

    def flicked(self):
        """The direction flicked twice in the last three turns, or 0."""
        if len(self.turns) < 3:
            return 0
        (first, x, a, _), (_, y, b, bounce), (_, z, c, pause) = self.turns[-3:]
        # Turned over and back: the palm shows, hides, shows (or the other way).
        if x != z or x == y or a != c or a == b:
            return 0
        # An open palm showed. Recorded: a fist shaken for a thumb skip blurs
        # into an open back of the hand, but its palm side stays a fist.
        palms = sum(1 for s, _, facing, open_hand in self.frames
                    if s >= first-FLICK_SPAN and facing >= OPEN_PALM and open_hand)
        if palms < 2:
            return 0
        # The hand stays at the pose it flicks from, not at where it lands.
        if bounce > pause+PAUSE_SLACK:
            return 0
        self.turns = []
        return x


class VideoGestures:
    def __init__(self):
        self.last = -10.
        self.cooldown = -1.
        self.closed_at = -10.
        self.thumb = None
        self.flick = Flicks()

    def update(self, pose, t):
        if t-self.last > LOST:
            self.thumb = None
            self.flick = Flicks()
        self.last = t
        # The flick sees every frame: a blurred flick may pass for a thumb.
        thumb, flick = self._thumb(pose, t), self._flick(pose, t)
        if flick in ("forward", "backward") and thumb not in ("next", "previous"):
            return flick
        return thumb or flick

    def _status(self, gesture, names):
        if self.last < self.cooldown or gesture.done:
            return "video_wait"
        return names[0] if gesture.dir > 0 else names[1]

    def _thumb(self, pose, t):
        side, g = pose.side, self.thumb
        if side and (g is None or side != g.dir):
            # The thumb came out of a fist: that is the first push already.
            first = t-self.closed_at <= .45 and t >= self.cooldown
            g = self.thumb = Pushes(side, pose.thumb_x*side, t, first)
        elif g is None:
            if pose.closed and not side:
                self.closed_at = t
            return ""
        # A sideways thumb drifting steeper still belongs to the same gesture.
        same = side == g.dir or pose.lean == g.dir
        if not side:
            odd = (pose.move or pose.point or pose.scroll or pose.grip
                   or (pose.thumb_up and not same) or pose.extended >= 3)
            skip = g.misread(odd, t)
            if skip is None or t-g.seen > HOLD:
                self.thumb = None
                if pose.closed:
                    self.closed_at = t
                return ""
            if skip:
                # Recorded: one frame read as a raised index mid-push.
                return self._status(g, ("thumb_right", "thumb_left"))
        g.odd = None
        if same:
            g.seen = t
        elif pose.closed:
            self.closed_at = t
        # One skip per thumb: skipping two videos needs a fresh thumb.
        if g.push(pose.thumb_x*g.dir, THUMB_REACH*pose.size, t,
                  t >= self.cooldown and not g.done):
            g.done = True
            self.cooldown = t+.8
            return "next" if g.dir > 0 else "previous"
        return self._status(g, ("thumb_right", "thumb_left"))

    def _flick(self, pose, t):
        f = self.flick
        turn = 0
        if abs(pose.tilt) <= 120:
            open_hand = pose.extended >= 3 and not (pose.closed or pose.side)
            turn = f.feed(pose.tilt, pose.facing, open_hand, t)
        if turn and t < self.cooldown:
            f.turns = []
        elif turn:
            flicked = f.flicked()
            if flicked:
                self.cooldown = t+.25
                return "forward" if flicked > 0 else "backward"
        # Back to the camera with the fingers leaning: ready to flick out.
        ready = pose.extended >= 3 and pose.facing < PALM and abs(pose.tilt) >= FLICK_LEAN
        return self._flick_status(t-f.turned <= FLICK_HOLD or ready, t)

    def _flick_status(self, on, t):
        if not on:
            return ""
        return "video_wait" if t < self.cooldown else "flick"
